"""services/board_history.py -- Headless undo/redo history stack for Board Canvas edits.

Stores deep-copied JSON snapshots of dashboard state (tile geometry, multi-page
layout, KPIs, slicers, story cards, chart notes and chart roster) with 300ms
coalescing for rapid keyboard nudges or drag adjustments.

Recent snapshots stay hot in RAM for instant undo/redo while older snapshots
spill automatically to compressed temporary files in a session-scoped cache
directory that is erased on ``clear()``, ``close()`` or app exit. Zero Qt
imports so the full undo/redo engine is unit-testable headlessly.
"""
from __future__ import annotations

import atexit
import copy
import hashlib
import json
import os
import tempfile
import time
import zlib
from pathlib import Path
from typing import Any, Callable, Optional

_SENTINEL_DISK = "__disk_path__"
_MEDIA_REF_KEY = "__ly_media_ref__"
_MEDIA_INTERN_MIN_LEN = 4096


def _intern_media(value: Any, pool: dict[str, str]) -> Any:
    """Clone container structure while replacing large data: URIs with compact refs.

    Heavy animated GIFs and high-res background images can be 5 to 25 MB each
    and appear in both ``story_cards`` and ``pages.page_cards`` / ``page_themes``.
    Interning them by SHA-1 keeps every undo snapshot a few kilobytes and avoids
    multi-second JSON serialization pauses on every card drag or resize.
    """
    if isinstance(value, str):
        if len(value) >= _MEDIA_INTERN_MIN_LEN and value.startswith("data:"):
            digest = hashlib.sha1(value.encode("utf-8", errors="surrogatepass")).hexdigest()
            if digest not in pool:
                pool[digest] = value
            return {_MEDIA_REF_KEY: digest}
        return value
    if isinstance(value, dict):
        if len(value) == 1 and _MEDIA_REF_KEY in value:
            return dict(value)
        return {k: _intern_media(v, pool) for k, v in value.items()}
    if isinstance(value, list):
        return [_intern_media(v, pool) for v in value]
    if isinstance(value, tuple):
        return [_intern_media(v, pool) for v in value]
    return copy.deepcopy(value)


def _hydrate_media(value: Any, pool: dict[str, str], disk_pool: Optional[dict[str, tuple[str, int]]] = None) -> Any:
    """Restore interned media references back to their original data: URIs."""
    if isinstance(value, dict):
        if len(value) == 1 and _MEDIA_REF_KEY in value:
            digest = value[_MEDIA_REF_KEY]
            if digest in pool:
                return pool[digest]
            if disk_pool and digest in disk_pool:
                dpath, _raw_len = disk_pool[digest]
                try:
                    return zlib.decompress(Path(dpath).read_bytes()).decode("utf-8")
                except Exception:
                    return ""
            return ""
        return {k: _hydrate_media(v, pool, disk_pool) for k, v in value.items()}
    if isinstance(value, list):
        return [_hydrate_media(v, pool, disk_pool) for v in value]
    return value


def _collect_media_refs(value: Any, refs: Optional[set[str]] = None) -> set[str]:
    """Collect all interned media digest keys referenced anywhere inside *value*."""
    out = refs if refs is not None else set()
    if isinstance(value, dict):
        if _SENTINEL_DISK in value:
            disk_refs = value.get("_media_refs")
            if isinstance(disk_refs, (list, tuple, set)):
                out.update(str(r) for r in disk_refs if r)
            return out
        if len(value) == 1 and _MEDIA_REF_KEY in value:
            digest = value[_MEDIA_REF_KEY]
            if isinstance(digest, str) and digest:
                out.add(digest)
            return out
        for v in value.values():
            _collect_media_refs(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _collect_media_refs(v, out)
    return out


class BoardHistory:
    """Bounded undo/redo snapshot stack with optional session-scoped disk spill cache."""

    def __init__(
        self,
        max_steps: int = 1000,
        coalesce_ms: float = 300.0,
        max_bytes: int = 512 * 1024 * 1024,
        *,
        max_memory_steps: int = 24,
        max_memory_bytes: int = 64 * 1024 * 1024,
        use_disk_cache: bool = True,
    ) -> None:
        self._max_steps = max(5, int(max_steps))
        self._coalesce_s = max(0.0, float(coalesce_ms) / 1000.0)
        self._max_bytes = max(4096, int(max_bytes))
        self._max_memory_steps = max(1, min(self._max_steps, int(max_memory_steps)))
        self._max_memory_bytes = max(4096, min(self._max_bytes, int(max_memory_bytes)))
        self._use_disk_cache = bool(use_disk_cache)

        # Each entry is either a live snapshot dict or {_SENTINEL_DISK: str, "_label": str}
        self._undo: list[dict[str, Any]] = []
        self._redo: list[dict[str, Any]] = []
        self._undo_sizes: list[int] = []
        self._redo_sizes: list[int] = []
        self._last_ts: float = 0.0
        self._last_coalesce_key: Optional[str] = None
        self._applying: bool = False

        self._cache_dir_obj: Optional[tempfile.TemporaryDirectory[str]] = None
        self._seq: int = 0
        self._closed: bool = False
        self._media_pool: dict[str, str] = {}
        self._media_disk_pool: dict[str, tuple[str, int]] = {}
        if self._use_disk_cache:
            atexit.register(self.close)

    @property
    def is_applying(self) -> bool:
        return self._applying

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def media_pool_ram_bytes(self) -> int:
        return sum(len(v) for v in self._media_pool.values())

    @property
    def media_pool_bytes(self) -> int:
        return self.media_pool_ram_bytes + sum(sz for _, sz in self._media_disk_pool.values())

    @property
    def total_bytes(self) -> int:
        return sum(self._undo_sizes) + sum(self._redo_sizes) + self.media_pool_bytes

    @property
    def memory_entry_count(self) -> int:
        return sum(1 for e in self._undo if _SENTINEL_DISK not in e) + sum(
            1 for e in self._redo if _SENTINEL_DISK not in e
        )

    @property
    def disk_entry_count(self) -> int:
        return sum(1 for e in self._undo if _SENTINEL_DISK in e) + sum(
            1 for e in self._redo if _SENTINEL_DISK in e
        )

    def _ensure_cache_dir(self) -> Optional[Path]:
        if not self._use_disk_cache or self._closed:
            return None
        if self._cache_dir_obj is None:
            try:
                self._cache_dir_obj = tempfile.TemporaryDirectory(
                    prefix="lytrize_board_history_"
                )
            except OSError:
                return None
        return Path(self._cache_dir_obj.name)

    @staticmethod
    def _estimate_bytes(snapshot: dict[str, Any]) -> int:
        """Fast O(structure) JSON byte estimator without allocating a full JSON string."""
        total = 0
        stack: list[Any] = [snapshot]
        while stack:
            obj = stack.pop()
            if obj is None:
                total += 4
            elif isinstance(obj, bool):
                total += 5
            elif isinstance(obj, (int, float)):
                total += 8
            elif isinstance(obj, str):
                total += len(obj) + 2
            elif isinstance(obj, (list, tuple)):
                n = len(obj)
                total += 2 + n
                if n > 64:
                    # Sample first 16 items for large homogeneous primitive arrays (e.g. chart series)
                    sample = obj[:16]
                    if all(isinstance(x, (int, float, bool, type(None))) for x in sample):
                        total += n * 8
                        continue
                    if all(isinstance(x, str) for x in sample):
                        avg_len = sum(len(x) + 2 for x in sample) // len(sample)
                        total += n * avg_len
                        continue
                stack.extend(obj)
            elif isinstance(obj, dict):
                total += 2 + len(obj) * 2
                for k, v in obj.items():
                    total += len(str(k)) + 2
                    stack.append(v)
            else:
                total += 16
        return total

    @staticmethod
    def _remove_disk_entry(entry: dict[str, Any]) -> None:
        raw_path = entry.get(_SENTINEL_DISK)
        if not raw_path:
            return
        try:
            Path(str(raw_path)).unlink(missing_ok=True)
        except OSError:
            pass

    def _spill_entry(self, entry: dict[str, Any]) -> Optional[tuple[dict[str, Any], int]]:
        """Serialize *entry* to a compressed temp file and return (stub, stored_bytes)."""
        if _SENTINEL_DISK in entry:
            return None
        cache_dir = self._ensure_cache_dir()
        if cache_dir is None:
            return None
        self._seq += 1
        target = cache_dir / f"snap_{self._seq}.json.zlib"
        try:
            raw = json.dumps(entry, separators=(",", ":"), default=str).encode("utf-8")
            compressed = zlib.compress(raw, level=1)
            target.write_bytes(compressed)
        except Exception:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
            return None
        stub = {
            _SENTINEL_DISK: str(target),
            "_label": entry.get("_label", "Board edit"),
            "_media_refs": sorted(_collect_media_refs(entry)),
        }
        return stub, len(compressed)

    def _materialize_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Return a snapshot dict from RAM or by reading and deleting its temp cache file."""
        raw_path = entry.get(_SENTINEL_DISK)
        if not raw_path:
            return entry
        path = Path(str(raw_path))
        try:
            data = zlib.decompress(path.read_bytes())
            loaded = json.loads(data.decode("utf-8"))
            if isinstance(loaded, dict):
                return loaded
        except Exception:
            pass
        finally:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass
        return {"_label": entry.get("_label", "Board edit")}

    def _memory_bytes(self) -> int:
        total = 0
        for e, sz in zip(self._undo, self._undo_sizes):
            if _SENTINEL_DISK not in e:
                total += sz
        for e, sz in zip(self._redo, self._redo_sizes):
            if _SENTINEL_DISK not in e:
                total += sz
        return total + self.media_pool_ram_bytes

    def _spill_excess_memory(self) -> None:
        if not self._use_disk_cache or self._closed:
            return
        # Keep the newest snapshots in RAM; spill oldest in-memory entries first.
        def _spill_from(stack: list[dict[str, Any]], sizes: list[int], protect_tail: int) -> None:
            limit = max(0, len(stack) - protect_tail)
            for i in range(limit):
                if (
                    self.memory_entry_count <= self._max_memory_steps
                    and self._memory_bytes() <= self._max_memory_bytes
                ):
                    return
                if _SENTINEL_DISK in stack[i]:
                    continue
                spilled = self._spill_entry(stack[i])
                if spilled is not None:
                    stack[i], sizes[i] = spilled

        if (
            self.memory_entry_count > self._max_memory_steps
            or self._memory_bytes() > self._max_memory_bytes
        ):
            _spill_from(self._redo, self._redo_sizes, protect_tail=2)
            _spill_from(self._undo, self._undo_sizes, protect_tail=2)
            if self._memory_bytes() > self._max_memory_bytes and self._media_pool:
                cache_dir = self._ensure_cache_dir()
                if cache_dir is not None:
                    for digest in list(self._media_pool.keys()):
                        if self._memory_bytes() <= self._max_memory_bytes:
                            break
                        blob = self._media_pool[digest]
                        target = cache_dir / f"media_{digest}.zlib"
                        try:
                            compressed = zlib.compress(blob.encode("utf-8"), level=1)
                            target.write_bytes(compressed)
                            self._media_disk_pool[digest] = (str(target), len(blob))
                            del self._media_pool[digest]
                        except Exception:
                            pass

    def _drop_entry(self, stack: list[dict[str, Any]], sizes: list[int], index: int) -> None:
        entry = stack.pop(index)
        sizes.pop(index)
        self._remove_disk_entry(entry)

    def _clear_stack(self, stack: list[dict[str, Any]], sizes: list[int]) -> None:
        for entry in stack:
            self._remove_disk_entry(entry)
        stack.clear()
        sizes.clear()

    def _trim_stacks(self, *, protect: str = "undo") -> None:
        if len(self._undo) > self._max_steps:
            drop = len(self._undo) - self._max_steps
            for entry in self._undo[:drop]:
                self._remove_disk_entry(entry)
            del self._undo[:drop]
            del self._undo_sizes[:drop]
        if len(self._redo) > self._max_steps:
            drop = len(self._redo) - self._max_steps
            for entry in self._redo[:drop]:
                self._remove_disk_entry(entry)
            del self._redo[:drop]
            del self._redo_sizes[:drop]

        self._spill_excess_memory()
        self._prune_media_pool()

        while self.total_bytes > self._max_bytes:
            if protect == "undo":
                if self._redo:
                    self._drop_entry(self._redo, self._redo_sizes, 0)
                elif len(self._undo) > 1:
                    self._drop_entry(self._undo, self._undo_sizes, 0)
                else:
                    break
            else:
                if self._undo:
                    self._drop_entry(self._undo, self._undo_sizes, 0)
                elif len(self._redo) > 1:
                    self._drop_entry(self._redo, self._redo_sizes, 0)
                else:
                    break
            self._prune_media_pool()

    def _prune_media_pool(self) -> None:
        """Drop interned media blobs no longer referenced by any undo or redo entry."""
        if not self._media_pool:
            return
        live_refs: set[str] = set()
        for entry in self._undo:
            _collect_media_refs(entry, live_refs)
        for entry in self._redo:
            _collect_media_refs(entry, live_refs)
        stale = [digest for digest in self._media_pool if digest not in live_refs]
        for digest in stale:
            del self._media_pool[digest]
        stale_disk = [digest for digest in self._media_disk_pool if digest not in live_refs]
        for digest in stale_disk:
            dpath, _ = self._media_disk_pool.pop(digest)
            try:
                Path(dpath).unlink(missing_ok=True)
            except OSError:
                pass

    def clear(self) -> None:
        self._clear_stack(self._undo, self._undo_sizes)
        self._clear_stack(self._redo, self._redo_sizes)
        self._media_pool.clear()
        self._media_disk_pool.clear()
        self._last_ts = 0.0
        self._last_coalesce_key = None

    def close(self) -> None:
        """Delete any spilled session cache files and remove the temp directory."""
        if self._closed:
            return
        self._closed = True
        try:
            self.clear()
        finally:
            if self._cache_dir_obj is not None:
                try:
                    self._cache_dir_obj.cleanup()
                except OSError:
                    pass
                self._cache_dir_obj = None
        try:
            atexit.unregister(self.close)
        except Exception:
            pass

    def _clone(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        return _intern_media(snapshot, self._media_pool)

    def _hydrate(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        return _hydrate_media(snapshot, self._media_pool)

    @staticmethod
    def _fingerprint(snapshot: dict[str, Any]) -> str:
        # Compare structural keys only (ignore label metadata).
        body = {k: v for k, v in (snapshot or {}).items() if k != "_label"}
        return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str)

    def record(
        self,
        before_snapshot: dict[str, Any],
        label: str = "Board edit",
        *,
        coalesce_key: Optional[str] = None,
        now: Optional[float] = None,
    ) -> bool:
        """Record the state *before* a mutation so Undo restores it.

        When *coalesce_key* matches the previous entry within ``coalesce_ms``
        (e.g. rapid arrow-key nudges on the same card), keep the original
        pre-gesture snapshot so a single Undo reverts the whole gesture.
        """
        if self._applying or not isinstance(before_snapshot, dict):
            return False
        ts = time.monotonic() if now is None else float(now)
        if (
            coalesce_key
            and self._undo
            and self._last_coalesce_key == coalesce_key
            and (ts - self._last_ts) <= self._coalesce_s
        ):
            self._last_ts = ts
            self._clear_stack(self._redo, self._redo_sizes)
            return False

        entry = self._clone(before_snapshot)
        entry["_label"] = str(label or "Board edit")
        self._undo.append(entry)
        self._undo_sizes.append(self._estimate_bytes(entry))
        self._clear_stack(self._redo, self._redo_sizes)
        self._trim_stacks(protect="undo")
        self._last_ts = ts
        self._last_coalesce_key = coalesce_key
        return True

    def undo(self, current_snapshot: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Pop the previous snapshot and push *current_snapshot* onto the redo stack."""
        if not self._undo:
            return None
        raw_target = self._undo.pop()
        if self._undo_sizes:
            self._undo_sizes.pop()
        target = self._materialize_entry(raw_target)
        hydrated = self._hydrate(target)
        redo_entry = self._clone(current_snapshot)
        redo_entry["_label"] = target.get("_label", "Board edit")
        self._redo.append(redo_entry)
        self._redo_sizes.append(self._estimate_bytes(redo_entry))
        self._trim_stacks(protect="redo")
        self._last_coalesce_key = None
        return hydrated

    def redo(self, current_snapshot: dict[str, Any]) -> Optional[dict[str, Any]]:
        """Pop the next snapshot from redo and push *current_snapshot* onto undo."""
        if not self._redo:
            return None
        raw_target = self._redo.pop()
        if self._redo_sizes:
            self._redo_sizes.pop()
        target = self._materialize_entry(raw_target)
        hydrated = self._hydrate(target)
        undo_entry = self._clone(current_snapshot)
        undo_entry["_label"] = target.get("_label", "Board edit")
        self._undo.append(undo_entry)
        self._undo_sizes.append(self._estimate_bytes(undo_entry))
        self._trim_stacks(protect="undo")
        self._last_coalesce_key = None
        return hydrated

    def run_applying(self, fn: Callable[[], Any]) -> Any:
        """Execute *fn* while suppressing recursive history recording."""
        prev = self._applying
        self._applying = True
        try:
            return fn()
        finally:
            self._applying = prev


def _copy_chart_model(model: Any) -> Any:
    """Copy a chart model dict while avoiding element-by-element deepcopy on large primitive data arrays."""
    if not isinstance(model, dict):
        return model
    out: dict[str, Any] = {}
    for k, v in model.items():
        if k == "data" and isinstance(v, dict):
            data_copy: dict[str, Any] = {}
            for dk, dv in v.items():
                if dk == "series" and isinstance(dv, list):
                    ser_copy = []
                    for s in dv:
                        if isinstance(s, dict):
                            sc = {}
                            for sk, sv in s.items():
                                if sk in ("values", "x", "y", "z", "sizes", "labels") and isinstance(sv, list):
                                    # Shallow-copy primitive arrays instead of recursive deepcopy
                                    if not sv or isinstance(sv[0], (int, float, str, bool, type(None))):
                                        sc[sk] = list(sv)
                                    else:
                                        sc[sk] = copy.deepcopy(sv)
                                else:
                                    sc[sk] = copy.deepcopy(sv)
                            ser_copy.append(sc)
                        else:
                            ser_copy.append(copy.deepcopy(s))
                    data_copy[dk] = ser_copy
                elif dk in ("dimensions", "categories", "labels", "dates", "x", "y") and isinstance(dv, list):
                    if not dv or isinstance(dv[0], (int, float, str, bool, type(None))):
                        data_copy[dk] = list(dv)
                    else:
                        data_copy[dk] = copy.deepcopy(dv)
                else:
                    data_copy[dk] = copy.deepcopy(dv)
            out[k] = data_copy
        else:
            out[k] = copy.deepcopy(v)
    return out


def capture_board_snapshot(bridge: Any) -> dict[str, Any]:
    """Capture a JSON-safe snapshot of the current Board Canvas state."""
    from services import page_state

    charts_raw = list(bridge.get("charts", []) or [])
    charts_snap = []
    for entry in charts_raw:
        if not isinstance(entry, (list, tuple)) or len(entry) < 3:
            continue
        uid, title, model = entry[0], entry[1], entry[2]
        charts_snap.append({
            "uid": uid,
            "title": title,
            "model": _copy_chart_model(model) if isinstance(model, dict) else model,
            "chart_type": bridge.get(f"chart_type_{uid}", ""),
            "chart_meta": copy.deepcopy(bridge.get(f"chart_meta_{uid}", {}) or {}),
        })

    pages_obj = page_state.assemble_from_bridge(bridge.get)
    tile_geom = copy.deepcopy(bridge.get("tile_geometry", {}) or {})
    notes_style = {
        k: copy.deepcopy(bridge.get(k))
        for k in (
            "ex_notes_font", "ex_notes_style", "ex_notes_size",
            "ex_notes_color", "ex_not_bg", "ex_not_bg_opacity", "ex_not_bd",
        )
    }
    return {
        "tile_geometry": tile_geom,
        "pages": copy.deepcopy(pages_obj),
        "kpis": copy.deepcopy(bridge.get("kpis", []) or []),
        "slicers": copy.deepcopy(bridge.get("slicers", []) or []),
        "story_cards": copy.deepcopy(bridge.get("story_cards", []) or []),
        "chart_notes": copy.deepcopy(bridge.get("chart_notes", {}) or {}),
        "notes_style": notes_style,
        "ex_chart_note_styles": copy.deepcopy(bridge.get("ex_chart_note_styles", {}) or {}),
        "ex_chart_card_styles": copy.deepcopy(bridge.get("ex_chart_card_styles", {}) or {}),
        "charts": charts_snap,
    }


def is_geometry_only_delta(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Return True if *a* and *b* differ only in tile_geometry / page_geometry."""
    if not isinstance(a, dict) or not isinstance(b, dict):
        return False
    for key in ("kpis", "slicers", "story_cards", "chart_notes",
                "notes_style", "ex_chart_note_styles", "ex_chart_card_styles"):
        if a.get(key) != b.get(key):
            return False
    a_uids = [c.get("uid") for c in (a.get("charts") or [])]
    b_uids = [c.get("uid") for c in (b.get("charts") or [])]
    if a_uids != b_uids:
        return False
    ap = dict(a.get("pages") or {})
    bp = dict(b.get("pages") or {})
    if ap.get("active") != bp.get("active") or ap.get("pages") != bp.get("pages"):
        return False
    for pkey in ("chart_pages", "page_kpis", "page_slicers", "page_cards", "page_themes"):
        if ap.get(pkey) != bp.get(pkey):
            return False
    return True
