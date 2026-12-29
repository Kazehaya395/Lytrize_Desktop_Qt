"""desktop/widgets/report_canvas.py -- the live dashboard canvas.

The dashboard is not an approximation of the exported report. It *is* the
report: ``services.export_service.build_export_report`` output, loaded into a
QWebEngineView. Every control on the page already writes into the HTML, so
there is nothing to wire per-setting and, more importantly, no second renderer
that could disagree with the file the user eventually gets.

Why this is shaped like Executive Matrix / web BI tools
---------------------------------------------------------
All three keep exactly one canvas and never swap the renderer; what they toggle
is the editing CHROME. the model-filter "View" button hides selection outlines and
handles over an unchanged canvas. web BI tools has no preview mode at all --
its canvas is always the real report. That is the model here:

* **Edit board** adds the ``.ly-editing`` class to ``<body>`` (grips, handles,
  outlines, hover toolbar, inline notes).
* **Preview** removes it. Same DOM, same pixels as the saved file. Switching is
  one CSS class, so the two modes cannot drift -- there is nothing to drift,
  because there is only one document.

Bridge protocol
---------------
The overlay talks to Qt over QWebChannel -- the same mechanism PlotlyWebView
already uses, inverted. JS proposes, Python disposes:

===============  ==========================  ================================
JS calls         Python does                 meaning
===============  ==========================  ================================
geometryChanged  validate, clamp, persist,   JS PROPOSED a placement; Python
                 re-render once              is the authority on what is legal
notesChanged     store note, re-render        text committed on blur
actionRequested  run the page's own handler   per-card buttons live in the page
slicerChanged    store the selection,         a slicer control was used; a
                 whole-report slicer re-runs every
                 all charts, a per-chart one only its target
editingReady     mark the bridge usable       JS finished wiring up
===============  ==========================  ================================

A drag therefore never regenerates anything mid-gesture: only a CSS ghost
outline moves, and the report is rebuilt once, on release.
"""

from __future__ import annotations

import hashlib
import os
import re
import logging
import tempfile
import threading
from pathlib import Path
from typing import Optional

from PySide6.QtCore import QEvent, QObject, QRunnable, QThreadPool, QTimer, Qt, QUrl, Signal, Slot
from PySide6.QtWidgets import QLabel, QStackedWidget, QVBoxLayout, QWidget


log = logging.getLogger(__name__)

# One report file per content digest, so a re-render only rewrites the small
# HTML and the browser still sees a genuinely new URL (a reload to the SAME url
# is served from cache and silently shows the previous report).
def _resolve_report_dir() -> Path:
    """Return an unpredictable, owner-only (0o700 on POSIX) staging directory cleaned on exit."""
    import atexit
    import shutil

    path = Path(tempfile.mkdtemp(prefix="lytrize_canvas_"))
    try:
        if os.name != "nt":
            os.chmod(path, 0o700)
    except OSError:
        pass
    atexit.register(shutil.rmtree, str(path), True)
    return path


_REPORT_DIR = _resolve_report_dir()


def _js_string(text: str) -> str:
    """Encode *text* as a JavaScript string literal.

    ``json.dumps`` of a Python str produces a valid JS literal, and escaping
    the separators keeps a payload containing "</script" from terminating
    anything. Used to hand the interactive dataset to the live page without
    ever building the payload as a Python object tree.
    """
    import json
    return json.dumps(text).replace("</", "<\\/")


# Name of the dataset file the live document FETCHES after it has loaded.
#
# A fixed name, rewritten in place. Reusing one file keeps the report directory
# from growing by ~57 MB per render, and the digest of what was last written is
# remembered so an unchanged payload is not written a second time -- a board
# that is only being re-arranged reuses the rows already on disk.
_DATA_FILE = "lytrize-live-data.json"
_WRITTEN_PAYLOAD = {"digest": "", "size": 0}
_WRITE_LOCK = threading.Lock()
_MAX_CACHED_HTML_FILES = 10
_MAX_PAGE_SLOTS = 3
_ASSET_SCHEME_INSTALLED = False
_ASSET_SCHEME_HANDLER_REF = None


def _ensure_asset_scheme_handler(profile) -> bool:
    """Install the lytrize-asset:// QWebEngineUrlSchemeHandler once on *profile*."""
    global _ASSET_SCHEME_INSTALLED, _ASSET_SCHEME_HANDLER_REF
    if _ASSET_SCHEME_INSTALLED:
        return True
    if profile is None:
        return False
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice
        from PySide6.QtWebEngineCore import QWebEngineUrlRequestJob, QWebEngineUrlSchemeHandler
        from services.media_asset_store import SCHEME, get_media_asset_store

        class _LytrizeAssetSchemeHandler(QWebEngineUrlSchemeHandler):
            def requestStarted(self, job) -> None:  # noqa: N802
                try:
                    url = job.requestUrl()
                    name = (url.path().lstrip("/") or url.host()).strip()
                    resolved = get_media_asset_store().resolve_asset(name)
                    if resolved is None:
                        job.fail(QWebEngineUrlRequestJob.Error.UrlNotFound)
                        return
                    raw, mime = resolved
                    buf = QBuffer(job)
                    buf.setData(QByteArray(raw))
                    buf.open(QIODevice.OpenModeFlag.ReadOnly)
                    job.reply(mime.encode("ascii"), buf)
                except Exception:
                    try:
                        job.fail(QWebEngineUrlRequestJob.Error.RequestFailed)
                    except Exception:
                        pass

        handler = _LytrizeAssetSchemeHandler(profile)
        profile.installUrlSchemeHandler(SCHEME.encode("ascii"), handler)
        _ASSET_SCHEME_HANDLER_REF = handler
        _ASSET_SCHEME_INSTALLED = True
        return True
    except Exception:
        log.debug("lytrize-asset:// scheme handler not installed", exc_info=True)
        return False


def _prune_old_report_files(keep_path: Path) -> None:
    """Keep disk bounded in _REPORT_DIR by pruning stale digest HTML files."""
    try:
        candidates = sorted(
            (p for p in _REPORT_DIR.glob("report_*.html") if p != keep_path),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in candidates[_MAX_CACHED_HTML_FILES - 1:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass


class _ReportWriteSignals(QObject):
    # page_id, html, local path, payload digest ("" when nothing was written)
    # -- the error case is an empty path, exactly as before.
    written = Signal(str, str, str, str)


class _ReportWriteTask(QRunnable):
    """Write a rendered report away from the Qt UI thread."""

    def __init__(self, html: str, payload_text: str,
                 signals: _ReportWriteSignals,
                 page_id: str = "overview",
                 html_digest: str = "") -> None:
        """Initialize the instance and its state."""
        super().__init__()
        self.page_id = str(page_id or "overview")
        self.html = html
        self.html_digest = html_digest or hashlib.sha1(
            html.encode("utf-8", errors="ignore")
        ).hexdigest()
        self.payload_text = payload_text or ""
        self.payload_digest = ""
        self.signals = signals

    def run(self) -> None:
        """Run the widget."""
        try:
            _REPORT_DIR.mkdir(parents=True, exist_ok=True)
            if os.name != "nt":
                try:
                    os.chmod(_REPORT_DIR, 0o700)
                except OSError:
                    pass
            # The dataset goes in a sibling file the loaded page FETCHES. Not a
            # literal in the document (the parser would build a ~51 MB text
            # token before the first card can paint: 2.0 s to first paint at
            # 1.3 M rows) and not a runJavaScript argument either (handing 51 MB
            # over that way measured 2 s on its own). Fetching costs ~110 ms and
            # happens after the board is up.
            if self.payload_text:
                data_path = _REPORT_DIR / _DATA_FILE
                digest = hashlib.sha1(
                    self.payload_text.encode("utf-8")).hexdigest()
                with _WRITE_LOCK:
                    if (digest != _WRITTEN_PAYLOAD["digest"]
                            or not data_path.exists()):
                        temporary = data_path.with_suffix(f".{id(self):x}.tmp")
                        temporary.write_text(self.payload_text, encoding="utf-8")
                        temporary.replace(data_path)
                        _WRITTEN_PAYLOAD["digest"] = digest
                self.payload_digest = digest
            # Keep verified inline data:image/... URIs intact in the live
            # report_<digest>.html document. Rewriting them to custom-scheme or
            # relative file:// paths caused broken <img> icons in QtWebEngine 6
            # on full set_report() rebuilds (page copy, KPI/slicer add). Drag
            # smoothness and memory are protected by GPU translate3d +
            # freezeAnimatedMedia(), BoardHistory SHA-1 interning, ingest WebP
            # optimization, and LifecycleState.Frozen on hidden tabs.
            render_html = self.html
            digest = self.html_digest[:12]
            path = _REPORT_DIR / f"report_{digest}.html"
            if not path.exists():
                temporary = path.with_suffix(f".{id(self):x}.tmp")
                temporary.write_text(render_html, encoding="utf-8")
                temporary.replace(path)
            _prune_old_report_files(path)
            if os.name != "nt":
                for _p in (path, _REPORT_DIR / _DATA_FILE):
                    try:
                        if _p.exists():
                            os.chmod(_p, 0o600)
                    except OSError:
                        pass
            try:
                self.signals.written.emit(self.page_id, self.html_digest, str(path),
                                          self.payload_digest)
            except RuntimeError:
                pass
        except OSError as exc:
            try:
                self.signals.written.emit(self.page_id, self.html_digest, "", str(exc))
            except RuntimeError:
                pass


class _ReportBridge(QObject):
    """Qt side of the editor overlay's QWebChannel.

    Deliberately dumb: it validates and forwards, and owns no state of its own.
    The page decides the geometry and the page stays the single renderer -- this
    object only decides what is legal and tells the page when to re-render.
    """

    geometry_changed = Signal(str, dict)
    notes_changed = Signal(str, str)
    action_requested = Signal(str, str)
    slicer_changed = Signal(str, str)     # index, raw payload JSON
    history_requested = Signal(str)       # 'undo' | 'redo' (mouse Back/Forward side buttons)
    editing_ready = Signal()

    def __init__(self, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._pending_reveal = ""
        self._ready = False

    @Slot(str, str)
    def geometryChanged(self, uid: str, geometry_json: str) -> None:  # noqa: N802
        """JS proposed a placement. Emit it; the page clamps and persists.

        The raw JSON string arrives rather than an object because QWebChannel
        only marshals primitives reliably across the boundary.
        """
        import json
        try:
            geom = json.loads(geometry_json)
        except (ValueError, TypeError):
            log.debug("bad geometry payload from canvas: %r", geometry_json)
            return
        if not isinstance(geom, dict) or not uid:
            return
        self.geometry_changed.emit(str(uid), geom)

    @Slot(str, str)
    def notesChanged(self, uid: str, text: str) -> None:  # noqa: N802
        """Perform notes changed."""
        if uid:
            self.notes_changed.emit(str(uid), str(text))

    @Slot(str, str)
    def actionRequested(self, uid: str, action: str) -> None:  # noqa: N802
        """Perform action requested."""
        if uid:
            self.action_requested.emit(str(uid), str(action))

    @Slot(str, str)
    def slicerChanged(self, index: str, payload: str) -> None:  # noqa: N802
        """A slicer control was used.

        The RAW JSON string is forwarded rather than parsed here: this object
        "validates and forwards, and owns no state of its own", and the shape
        of a selection is the page's business -- it is what decides which
        slice of the payload is a range and which is a list of values.
        """
        if index != "":
            self.slicer_changed.emit(str(index), str(payload))

    @Slot()
    def editingReady(self) -> None:  # noqa: N802
        """JS has connected over the bridge.

        Until this fires, every emit from the page is silently dropped, which is
        why the canvas does not reload the document before it arrives.
        """
        self._ready = True
        self.editing_ready.emit()


class _CanvasPageSlot:
    """One keep-alive QWebEngineView + QWebChannel bridge for a dashboard page."""

    __slots__ = (
        "page_id",
        "view",
        "bridge",
        "channel",
        "last_html_digest",
        "loading",
        "pending_edit_mode",
        "pending_payload_name",
        "pending_payload_digest",
        "pending_reveal",
        "render_crash_reloads",
    )

    def __init__(self, page_id: str, view, bridge: _ReportBridge, channel) -> None:
        self.page_id = str(page_id or "overview")
        self.view = view
        self.bridge = bridge
        self.channel = channel
        self.last_html_digest = ""
        self.loading = False
        self.pending_edit_mode: Optional[bool] = None
        self.pending_payload_name = ""
        self.pending_payload_digest = ""
        self.pending_reveal = ""
        self.render_crash_reloads = 0


class ReportCanvas(QWidget):
    """The dashboard surface: the exported report, live and editable in place.

    Keeps a bounded LRU stack of live per-page QWebEngineView slots so switching
    between already-loaded pages is an instant widget flip (< 5 ms) instead of
    tearing down Chromium, re-parsing ECharts, and re-decoding GIFs/images.
    Hidden page views are frozen via QWebEnginePage.LifecycleState.Frozen so
    background GIFs and animations use zero CPU.

    Emits ``geometry_changed``/``notes_changed``/``action_requested``/
    ``slicer_changed`` for the page to act on; it never stores anything itself.
    """

    geometry_changed = Signal(str, dict)
    notes_changed = Signal(str, str)
    action_requested = Signal(str, str)
    slicer_changed = Signal(str, str)     # index, raw payload JSON
    history_requested = Signal(str)       # 'undo' | 'redo'

    def __init__(self, parent=None) -> None:
        """Initialize the instance and its state."""
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._editing = True
        self._pending_edit_mode: Optional[bool] = None
        self._last_html: Optional[str] = None
        self._last_html_digest: str = ""
        self._loading = False
        self._pending_payload_name = ""
        self._pending_payload_digest = ""
        self._pending_reveal = ""
        self._active_page_id: str = "overview"
        self._max_page_slots: int = _MAX_PAGE_SLOTS
        self._page_slots: dict[str, _CanvasPageSlot] = {}
        self._stack: Optional[QStackedWidget] = None
        self._webengine_available: bool = False
        self._write_signals = _ReportWriteSignals(self)
        self._write_signals.written.connect(self._on_report_written)

        self._bridge = _ReportBridge(self)
        self._view = None
        self._channel = None
        self._fallback: Optional[QLabel] = None
        try:
            from PySide6.QtWebChannel import QWebChannel  # noqa: F401
            from PySide6.QtWebEngineCore import QWebEngineSettings  # noqa: F401
            from PySide6.QtWebEngineWidgets import QWebEngineView  # noqa: F401

            self._webengine_available = True
            self._stack = QStackedWidget(self)
            self._layout.addWidget(self._stack)
            slot = self._create_slot(self._active_page_id)
            self._page_slots[self._active_page_id] = slot
            self._stack.addWidget(slot.view)
            self._stack.setCurrentWidget(slot.view)
            self._bind_active_slot(slot)
        except ImportError:
            log.info("QWebEngine not available; report canvas disabled")
            self._fallback = QLabel(
                "The live dashboard preview needs QtWebEngine, which this "
                "build does not have.\n\n"
                "HTML and PNG export still work.")
            self._fallback.setAlignment(Qt.AlignCenter)
            self._fallback.setWordWrap(True)
            self._fallback.setProperty("class", "faint")
            self._layout.addWidget(self._fallback)

    def _create_slot(self, page_id: str) -> _CanvasPageSlot:
        """Create a dedicated QWebEngineView + QWebChannel bridge for *page_id*."""
        from PySide6.QtWebChannel import QWebChannel
        from PySide6.QtWebEngineCore import QWebEngineSettings
        from PySide6.QtWebEngineWidgets import QWebEngineView

        pid = str(page_id or "overview")
        view = QWebEngineView(self._stack or self)
        _ensure_asset_scheme_handler(view.page().profile())
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,
            False,
        )
        view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls,
            True,
        )
        try:
            from desktop.gpu_bootstrap import get_gpu_diagnostics
            hw_on = get_gpu_diagnostics().get("effective_mode", "gpu") != "software"
            view.settings().setAttribute(
                QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled,
                hw_on,
            )
            view.settings().setAttribute(
                QWebEngineSettings.WebAttribute.WebGLEnabled,
                True,
            )
        except Exception:
            pass
        bridge = _ReportBridge(self)
        bridge.geometry_changed.connect(
            lambda uid, geom, p=pid: self._forward_if_active(p, self.geometry_changed, uid, geom))
        bridge.notes_changed.connect(
            lambda uid, text, p=pid: self._forward_if_active(p, self.notes_changed, uid, text))
        bridge.action_requested.connect(
            lambda uid, action, p=pid: self._forward_if_active(p, self.action_requested, uid, action))
        bridge.slicer_changed.connect(
            lambda idx, payload, p=pid: self._forward_if_active(p, self.slicer_changed, idx, payload))
        bridge.history_requested.connect(
            lambda kind, p=pid: self._forward_if_active(p, self.history_requested, kind))

        channel = QWebChannel(view.page())
        channel.registerObject("bridge", bridge)
        view.page().setWebChannel(channel)
        view.loadFinished.connect(lambda ok, p=pid: self._on_slot_load_finished(p, ok))
        view.renderProcessTerminated.connect(
            lambda status, code, p=pid: self._on_slot_render_process_terminated(p, status, code))
        view.installEventFilter(self)
        for _child in view.findChildren(QObject):
            try:
                _child.installEventFilter(self)
            except Exception:
                pass
        return _CanvasPageSlot(pid, view, bridge, channel)

    def _forward_if_active(self, page_id: str, sig, *args) -> None:
        if str(page_id) == self._active_page_id:
            sig.emit(*args)

    def _bind_active_slot(self, slot: _CanvasPageSlot) -> None:
        """Point legacy single-view attributes at *slot* for full compatibility."""
        self._active_page_id = slot.page_id
        self._view = slot.view
        self._bridge = slot.bridge
        self._channel = slot.channel
        self._loading = slot.loading
        self._last_html_digest = slot.last_html_digest
        self._pending_edit_mode = slot.pending_edit_mode
        self._pending_payload_name = slot.pending_payload_name
        self._pending_payload_digest = slot.pending_payload_digest
        self._pending_reveal = slot.pending_reveal

    def _active_slot(self) -> Optional[_CanvasPageSlot]:
        return self._page_slots.get(self._active_page_id)

    def invalidate_active_digest(self) -> None:
        """Force the next render for the active page slot to reload HTML."""
        cur = self._active_slot()
        if cur is not None:
            cur.last_html_digest = ""
        self._last_html_digest = ""

    @staticmethod
    def _set_view_lifecycle(view, active: bool) -> None:
        if view is None:
            return
        try:
            from PySide6.QtWebEngineCore import QWebEnginePage
            page = view.page()
            target = (
                QWebEnginePage.LifecycleState.Active
                if active
                else QWebEnginePage.LifecycleState.Frozen
            )
            if page.lifecycleState() != target:
                page.setLifecycleState(target)
        except Exception:
            pass

    def _dispose_slot(self, slot: _CanvasPageSlot) -> None:
        try:
            if self._stack is not None and slot.view is not None:
                self._stack.removeWidget(slot.view)
        except Exception:
            pass
        try:
            if slot.view is not None:
                slot.view.stop()
                slot.view.setParent(None)
                slot.view.deleteLater()
        except Exception:
            pass
        try:
            if slot.bridge is not None:
                slot.bridge.deleteLater()
        except Exception:
            pass

    def _evict_lru_slots(self) -> None:
        while len(self._page_slots) > self._max_page_slots:
            victim_pid = next(
                (pid for pid in self._page_slots if pid != self._active_page_id),
                None,
            )
            if victim_pid is None:
                break
            victim = self._page_slots.pop(victim_pid, None)
            if victim is not None:
                self._dispose_slot(victim)

    def activate_page(self, page_id: str) -> bool:
        """Switch the visible canvas slot to *page_id* in O(1) without reloading.

        Returns True when *page_id* already has a rendered document ready to
        display immediately, False when the caller should build/load it.
        """
        pid = str(page_id or "overview")
        if not self._webengine_available or self._stack is None:
            self._active_page_id = pid
            return False
        prev_slot = self._page_slots.get(self._active_page_id)
        if pid == self._active_page_id and prev_slot is not None:
            self._page_slots[pid] = self._page_slots.pop(pid)
            self._set_view_lifecycle(prev_slot.view, True)
            return bool(prev_slot.last_html_digest) and not prev_slot.loading

        # Freeze the outgoing page so background GIFs/charts consume zero CPU.
        if prev_slot is not None and not prev_slot.loading:
            self._set_view_lifecycle(prev_slot.view, False)

        slot = self._page_slots.get(pid)
        if slot is None:
            slot = self._create_slot(pid)
            self._page_slots[pid] = slot
            self._stack.addWidget(slot.view)
            has_rendered = False
        else:
            # Touch LRU order
            self._page_slots[pid] = self._page_slots.pop(pid)
            has_rendered = bool(slot.last_html_digest) and not slot.loading

        self._stack.setCurrentWidget(slot.view)
        self._bind_active_slot(slot)
        self._set_view_lifecycle(slot.view, True)
        self._evict_lru_slots()
        if has_rendered:
            # Keep Edit/Preview chrome consistent if toggled on another page.
            self.set_editing(self._editing)
        return has_rendered

    def drop_page(self, page_id: str) -> None:
        """Dispose the cached view slot for a deleted page."""
        pid = str(page_id or "")
        if not pid or pid not in self._page_slots:
            return
        if pid == self._active_page_id:
            slot = self._page_slots[pid]
            slot.last_html_digest = ""
            self._last_html_digest = ""
            return
        slot = self._page_slots.pop(pid, None)
        if slot is not None:
            self._dispose_slot(slot)

    def clear_page_cache(self) -> None:
        """Dispose all inactive page slots and invalidate the active slot digest."""
        for pid in list(self._page_slots.keys()):
            if pid != self._active_page_id:
                slot = self._page_slots.pop(pid, None)
                if slot is not None:
                    self._dispose_slot(slot)
        cur = self._active_slot()
        if cur is not None:
            cur.last_html_digest = ""
        self._last_html_digest = ""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        """Intercept mouse Back/Forward side buttons on QWebEngineView and dynamic children."""
        try:
            etype = event.type()
            if etype == QEvent.Type.ChildAdded:
                child = event.child()
                if child is not None and child.isWidgetType():
                    child.installEventFilter(self)
            elif etype == QEvent.Type.MouseButtonPress:
                btn = event.button()
                if btn == Qt.MouseButton.BackButton:
                    self.history_requested.emit("undo")
                    return True
                if btn == Qt.MouseButton.ForwardButton:
                    self.history_requested.emit("redo")
                    return True
        except Exception:
            pass
        return super().eventFilter(obj, event)

    def is_available(self) -> bool:
        """False when QtWebEngine is missing; the caller falls back."""
        return self._view is not None

    @property
    def has_webview(self) -> bool:
        """Whether a real QWebEngineView backs this canvas."""
        return self._view is not None

    def is_ready(self) -> bool:
        """True after the current report document has installed its scripts."""
        slot = self._active_slot()
        if slot is not None:
            return (slot.view is not None and slot.bridge._ready
                    and not slot.loading)
        return (self._view is not None and self._bridge._ready
                and not self._loading)

    def remember_reveal(self, selector: str) -> None:
        """Remember a card to re-highlight after the next document load."""
        val = str(selector or "")
        self._pending_reveal = val
        slot = self._active_slot()
        if slot is not None:
            slot.pending_reveal = val

    def _ensure_page_active(self) -> None:
        if self._view is None:
            return
        self._set_view_lifecycle(self._view, True)

    def run_js(self, script: str, callback=None) -> None:
        """Evaluate JS in the active report document, if there is one."""
        if self._view is not None:
            self._ensure_page_active()
            if callable(callback):
                self._view.page().runJavaScript(script, callback)
            else:
                self._view.page().runJavaScript(script)

    def set_report(self, html: str, payload_text: str = "",
                   page_id: Optional[str] = None) -> None:
        """Show *html* as the dashboard for *page_id* (defaults to active page)."""
        if self._view is None:
            return
        pid = str(page_id or self._active_page_id or "overview")
        slot = self._page_slots.get(pid)
        if slot is None:
            slot = self._active_slot()
            if slot is None:
                return
            pid = slot.page_id
        html_digest = hashlib.sha1(html.encode("utf-8", errors="ignore")).hexdigest()
        if html_digest == slot.last_html_digest:
            return
        slot.last_html_digest = html_digest
        if pid == self._active_page_id:
            self._last_html_digest = html_digest
            self._last_html = ""
        try:
            from PySide6.QtWebEngineCore import QWebEngineSettings
            online_imagery = 'name="lytrize-online-imagery" content="true"' in html
            slot.view.settings().setAttribute(
                QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls,
                online_imagery,
            )
        except Exception:
            log.debug("could not update online basemap permission", exc_info=True)
        slot.loading = True
        slot.pending_payload_name = _DATA_FILE if payload_text else ""
        if pid == self._active_page_id:
            self._loading = True
            self._pending_payload_name = slot.pending_payload_name
        QThreadPool.globalInstance().start(
            _ReportWriteTask(
                html,
                payload_text,
                self._write_signals,
                page_id=pid,
                html_digest=html_digest,
            )
        )

    def _on_slot_render_process_terminated(self, page_id: str, status, exit_code: int) -> None:
        """Auto-recover on abnormal WebEngine termination and notify the GPU crash-loop guard."""
        is_normal = False
        try:
            from PySide6.QtWebEngineCore import QWebEnginePage
            norm = getattr(
                getattr(QWebEnginePage, "RenderProcessTerminationStatus", None),
                "NormalTerminationStatus",
                None,
            )
            if norm is not None and status == norm:
                is_normal = True
        except Exception:
            pass
        if not is_normal and "normal" in str(status).lower():
            is_normal = True
        if is_normal:
            return
        log.warning(
            "ReportCanvas render process terminated abnormally (page=%s, status=%s, exit_code=%s)",
            page_id,
            status,
            exit_code,
        )
        try:
            from desktop.gpu_bootstrap import record_gpu_crash
            record_gpu_crash(f"report_canvas_render_process_terminated:{status}:{exit_code}")
        except Exception:
            log.debug("gpu_bootstrap.record_gpu_crash failed", exc_info=True)
        slot = self._page_slots.get(str(page_id))
        if slot is not None and slot.render_crash_reloads < 2 and slot.view is not None:
            slot.render_crash_reloads += 1
            slot.last_html_digest = ""
            if str(page_id) == self._active_page_id:
                self._last_html_digest = ""
            QTimer.singleShot(250, slot.view, slot.view.reload)

    def _on_report_written(self, page_id: str, html_or_digest: str, path: str, payload_digest: str) -> None:
        """Load only the most recent report for *page_id* after its file write completes."""
        slot = self._page_slots.get(str(page_id))
        if slot is None:
            return
        if (
            len(html_or_digest) == 40
            and all(ch in "0123456789abcdefABCDEF" for ch in html_or_digest)
        ):
            cur_digest = html_or_digest.lower()
        else:
            cur_digest = hashlib.sha1(html_or_digest.encode("utf-8", errors="ignore")).hexdigest()
        if cur_digest != slot.last_html_digest:
            return
        if not path:
            slot.loading = False
            if str(page_id) == self._active_page_id:
                self._loading = False
            log.error("could not write report canvas file: %s", payload_digest)
            return
        slot.pending_payload_digest = payload_digest or ""
        if str(page_id) == self._active_page_id:
            self._pending_payload_digest = slot.pending_payload_digest
        if slot.view is not None:
            self._set_view_lifecycle(slot.view, True)
            slot.view.load(QUrl.fromLocalFile(path))

    def _write(self, html: str) -> Optional[Path]:
        """Write the report to a digest-named file and return its path."""
        try:
            _REPORT_DIR.mkdir(parents=True, exist_ok=True)
        except OSError:
            log.exception("could not create report canvas directory")
            return None
        digest = hashlib.sha1(html.encode("utf-8")).hexdigest()[:12]
        path = _REPORT_DIR / f"report_{digest}.html"
        try:
            path.write_text(html, encoding="utf-8")
        except OSError:
            log.exception("could not write report canvas file")
            return None
        return path

    # -- Edit / Preview -----------------------------------------------------

    def set_editing(self, on: bool) -> None:
        """Toggle the editing chrome on the active page view."""
        on = bool(on)
        self._editing = on
        slot = self._active_slot()
        view = slot.view if slot is not None else self._view
        if view is None:
            return
        is_loading = slot.loading if slot is not None else self._loading
        if is_loading:
            if slot is not None:
                slot.pending_edit_mode = on
            self._pending_edit_mode = on
            return
        self._set_view_lifecycle(view, True)
        view.page().runJavaScript(
            f"window.lySetEditing && window.lySetEditing({str(on).lower()});")

    def is_editing(self) -> bool:
        """Return whether editing."""
        return self._editing

    def set_tiling(self, on: bool) -> None:
        """Toggle Hyprland-style interactive tiling mode on the active page view."""
        on = bool(on)
        self._tiling = on
        slot = self._active_slot()
        view = slot.view if slot is not None else self._view
        if view is None:
            return
        is_loading = slot.loading if slot is not None else self._loading
        if is_loading:
            return
        self._set_view_lifecycle(view, True)
        view.page().runJavaScript(
            f"window.__lytrizeSetTilingMode && window.__lytrizeSetTilingMode({str(on).lower()});")

    def _attach_payload_to_view(self, view, name: str, digest: str = "") -> None:
        """Point *view*'s loaded document at its dataset sidecar and let it fetch."""
        if view is None or not name:
            return
        url = name + (f"?v={digest}" if digest else "")
        script = (
            "(function(){var x=new XMLHttpRequest();x.open('GET',%s,true);"
            "x.onload=function(){if(x.status&&x.status!==200)return;"
            "window.__lytrizeAttachPayload&&window.__lytrizeAttachPayload(x.responseText);};"
            "x.onerror=function(){};x.send();})()" % _js_string(url))
        view.page().runJavaScript(script)

    def _attach_payload(self, name: str, digest: str = "") -> None:
        self._attach_payload_to_view(self._view, name, digest)

    def _on_slot_load_finished(self, page_id: str, ok: bool) -> None:
        """Handle loadFinished for a specific page slot."""
        slot = self._page_slots.get(str(page_id))
        if slot is None:
            return
        slot.loading = False
        if str(page_id) == self._active_page_id:
            self._loading = False
        if ok and slot.pending_payload_name:
            digest = slot.pending_payload_digest
            slot.pending_payload_digest = ""
            if str(page_id) == self._active_page_id:
                self._pending_payload_digest = ""
            self._attach_payload_to_view(slot.view, slot.pending_payload_name, digest)
        if not ok:
            log.warning("report canvas failed to load (page=%s)", page_id)
            return
        mode = (slot.pending_edit_mode
                if slot.pending_edit_mode is not None else self._editing)
        slot.pending_edit_mode = None
        if str(page_id) == self._active_page_id:
            self._pending_edit_mode = None
        tiling_on = bool(getattr(self, "_tiling", False))
        slot.view.page().runJavaScript(
            "window.lySetEditing && window.lySetEditing(%s);"
            "window.__lytrizeSetTilingMode && window.__lytrizeSetTilingMode(%s);"
            % ("true" if mode else "false", "true" if tiling_on else "false"))
        pending = slot.pending_reveal
        if pending:
            slot.pending_reveal = ""
            if str(page_id) == self._active_page_id:
                self._pending_reveal = ""
            slot.view.page().runJavaScript(
                "window.__lytrizeRevealNew && "
                f"window.__lytrizeRevealNew({_js_string(str(pending))});")
        if str(page_id) != self._active_page_id:
            # Slot finished loading in the background after the user already
            # switched away; freeze it until revisited.
            self._set_view_lifecycle(slot.view, False)
        if not getattr(self, "_gpu_renderer_probed", False):
            self._gpu_renderer_probed = True
            self._probe_runtime_gpu_renderer()

    def _probe_runtime_gpu_renderer(self) -> None:
        if self._view is None:
            return
        probe_js = (
            "(function(){try{var c=document.createElement('canvas');"
            "var gl=c.getContext('webgl')||c.getContext('experimental-webgl');"
            "if(!gl)return '';var ext=gl.getExtension('WEBGL_debug_renderer_info');"
            "return ext?String(gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)||''):"
            "String(gl.getParameter(gl.RENDERER)||'');}catch(e){return '';}})()"
        )
        def _on_res(val) -> None:
            if val:
                try:
                    from desktop.gpu_bootstrap import record_runtime_renderer
                    record_runtime_renderer(str(val))
                except Exception:
                    pass
        try:
            self._view.page().runJavaScript(probe_js, _on_res)
        except Exception:
            pass

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        slot = self._active_slot()
        if slot is not None and not slot.loading:
            self._set_view_lifecycle(slot.view, False)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        slot = self._active_slot()
        if slot is not None:
            self._set_view_lifecycle(slot.view, True)
