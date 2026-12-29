"""services/media_asset_store.py -- Content-addressed session media store and optimizer.

Eliminates multi-MB base64 data: URIs from live QWebEngineView HTML documents by
storing decoded media once in a session-scoped temp directory and serving them
through the ``lytrize-asset://`` custom URL scheme. Standalone HTML exports
remain 100% self-contained (or can call ``inline_html_assets()`` to re-inline).

Zero Qt imports so the full asset store and media optimizer are unit-testable
headlessly.
"""
from __future__ import annotations

import atexit
import base64
from collections import OrderedDict
import hashlib
import io
import re
import tempfile
import threading
from pathlib import Path
from typing import Optional

SCHEME = "lytrize-asset"

_DATA_IMAGE_URI_RE = re.compile(
    r"data:image/(png|jpe?g|gif|webp|svg\+xml|bmp);base64,([A-Za-z0-9+/=]+)",
    re.IGNORECASE,
)
_ASSET_URL_RE = re.compile(
    r"lytrize-asset://(?:media/)?([0-9a-f]{16,64}\.(?:png|jpg|gif|webp|svg|bmp))",
    re.IGNORECASE,
)
_SAFE_ASSET_NAME_RE = re.compile(
    r"^[0-9a-f]{16,64}\.(?:png|jpg|gif|webp|svg|bmp)$",
    re.IGNORECASE,
)

_EXT_BY_SUBTYPE = {
    "png": "png",
    "jpeg": "jpg",
    "jpg": "jpg",
    "gif": "gif",
    "webp": "webp",
    "svg+xml": "svg",
    "bmp": "bmp",
}
_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "bmp": "image/bmp",
}


def optimize_uploaded_media(
    raw: bytes,
    mime: str,
    *,
    max_dim: int = 1280,
    gif_transcode_bytes: int = 1_500_000,
    static_resize_bytes: int = 2_000_000,
) -> tuple[bytes, str]:
    """Shrink oversized animated GIFs to animated WebP and cap huge static images.

    Always falls back cleanly to ``(raw, mime)`` if Pillow is unavailable, if the
    image cannot be decoded or if the optimized result is not strictly smaller.
    """
    if not raw:
        return raw, mime
    low_mime = str(mime or "").strip().lower()
    if low_mime not in ("image/gif", "image/png", "image/jpeg", "image/webp", "image/bmp"):
        return raw, mime

    try:
        from PIL import Image, ImageSequence
    except Exception:
        return raw, mime

    try:
        with Image.open(io.BytesIO(raw)) as img:
            w, h = img.size
            n_frames = int(getattr(img, "n_frames", 1) or 1)
            is_animated = n_frames > 1

            if low_mime == "image/gif" and (len(raw) > gif_transcode_bytes or max(w, h) > max_dim):
                scale = min(1.0, float(max_dim) / float(max(w, h))) if max(w, h) > max_dim else 1.0
                target_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
                frames = []
                durations = []
                for frame in ImageSequence.Iterator(img):
                    dur = int(frame.info.get("duration", img.info.get("duration", 80)) or 80)
                    durations.append(max(20, dur))
                    rgba = frame.convert("RGBA")
                    if scale < 1.0:
                        rgba = rgba.resize(target_size, Image.Resampling.LANCZOS)
                    frames.append(rgba)
                if frames:
                    out = io.BytesIO()
                    loop = int(img.info.get("loop", 0) or 0)
                    frames[0].save(
                        out,
                        format="WEBP",
                        save_all=is_animated,
                        append_images=frames[1:] if is_animated else [],
                        duration=durations if is_animated else durations[0],
                        loop=loop,
                        quality=80,
                        method=4,
                        minimize_size=True,
                    )
                    candidate = out.getvalue()
                    if candidate and len(candidate) < len(raw):
                        return candidate, "image/webp"

            elif not is_animated and len(raw) > static_resize_bytes and max(w, h) > max_dim:
                scale = float(max_dim) / float(max(w, h))
                target_size = (max(1, int(round(w * scale))), max(1, int(round(h * scale))))
                resized = img.resize(target_size, Image.Resampling.LANCZOS)
                out = io.BytesIO()
                if low_mime == "image/jpeg":
                    resized.convert("RGB").save(out, format="JPEG", quality=86, optimize=True)
                    out_mime = "image/jpeg"
                elif low_mime == "image/webp":
                    resized.save(out, format="WEBP", quality=84, method=4)
                    out_mime = "image/webp"
                else:
                    resized.save(out, format="PNG", optimize=True)
                    out_mime = "image/png"
                candidate = out.getvalue()
                if candidate and len(candidate) < len(raw):
                    return candidate, out_mime
    except Exception:
        return raw, mime

    return raw, mime


class MediaAssetStore:
    """Content-addressed session-scoped disk store for ``lytrize-asset://`` URLs."""

    def __init__(
        self,
        *,
        max_entries: int = 128,
        max_bytes: int = 128 * 1024 * 1024,
    ) -> None:
        self._lock = threading.RLock()
        self._dir_obj: Optional[tempfile.TemporaryDirectory[str]] = None
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(1024, int(max_bytes))
        self._index: OrderedDict[str, tuple[Path, str, int]] = OrderedDict()
        self._total_bytes = 0
        self._uri_cache: OrderedDict[str, str] = OrderedDict()
        self._closed = False
        atexit.register(self.close)

    def _evict_if_needed(self) -> None:
        """Evict least-recently-used temp files when entry or byte caps are exceeded."""
        while (
            len(self._index) > self._max_entries
            or self._total_bytes > self._max_bytes
        ) and len(self._index) > 1:
            ev_name, (ev_path, _ev_mime, ev_size) = self._index.popitem(last=False)
            self._total_bytes = max(0, self._total_bytes - ev_size)
            try:
                ev_path.unlink(missing_ok=True)
            except OSError:
                pass
            ev_url = f"{SCHEME}://media/{ev_name}"
            stale_keys = [k for k, v in self._uri_cache.items() if v == ev_url]
            for k in stale_keys:
                self._uri_cache.pop(k, None)
        max_uri_cache = max(16, self._max_entries * 2)
        while len(self._uri_cache) > max_uri_cache:
            self._uri_cache.popitem(last=False)

    def _ensure_dir(self) -> Optional[Path]:
        if self._closed:
            return None
        if self._dir_obj is None:
            try:
                self._dir_obj = tempfile.TemporaryDirectory(prefix="lytrize_media_assets_")
            except OSError:
                return None
        return Path(self._dir_obj.name)

    def store_bytes(self, raw: bytes, mime: str) -> Optional[str]:
        """Write *raw* bytes once under its SHA-256 name and return ``lytrize-asset://...``."""
        if not raw:
            return None
        subtype = str(mime or "").strip().lower().removeprefix("image/")
        ext = _EXT_BY_SUBTYPE.get(subtype)
        if not ext:
            return None
        norm_mime = _MIME_BY_EXT[ext]
        digest = hashlib.sha256(raw).hexdigest()
        name = f"{digest}.{ext}"
        with self._lock:
            if name in self._index:
                self._index.move_to_end(name)
                return f"{SCHEME}://media/{name}"
            base = self._ensure_dir()
            if base is None:
                return None
            target = base / name
            try:
                target.write_bytes(raw)
            except OSError:
                return None
            size = len(raw)
            self._index[name] = (target, norm_mime, size)
            self._total_bytes += size
            self._evict_if_needed()
            return f"{SCHEME}://media/{name}"

    def store_data_uri(self, uri: str) -> Optional[str]:
        """Decode a ``data:image/...;base64,...`` URI and return its ``lytrize-asset://`` URL."""
        if not isinstance(uri, str) or not uri.startswith("data:"):
            return None
        uri_key = hashlib.sha1(uri.encode("utf-8", errors="ignore")).hexdigest()
        with self._lock:
            cached = self._uri_cache.get(uri_key)
            if cached is not None:
                asset_name = cached.rsplit("/", 1)[-1]
                if asset_name in self._index:
                    self._index.move_to_end(asset_name)
                    self._uri_cache.move_to_end(uri_key)
                    return cached
                self._uri_cache.pop(uri_key, None)
        m = _DATA_IMAGE_URI_RE.fullmatch(uri.strip())
        if not m:
            return None
        subtype = m.group(1).lower()
        ext = _EXT_BY_SUBTYPE.get(subtype)
        if not ext:
            return None
        try:
            raw = base64.b64decode(m.group(2), validate=False)
        except Exception:
            return None
        url = self.store_bytes(raw, _MIME_BY_EXT[ext])
        if url:
            with self._lock:
                self._uri_cache[uri_key] = url
                self._uri_cache.move_to_end(uri_key)
                self._evict_if_needed()
        return url

    def resolve_asset(self, url_or_name: str) -> Optional[tuple[bytes, str]]:
        """Resolve a ``lytrize-asset://<name>`` URL or bare filename to ``(bytes, mime)``."""
        raw_name = str(url_or_name or "").strip()
        prefix = f"{SCHEME}://"
        if raw_name.lower().startswith(prefix):
            raw_name = raw_name[len(prefix):]
        if raw_name.lower().startswith("media/"):
            raw_name = raw_name[len("media/"):]
        raw_name = raw_name.split("?", 1)[0].split("#", 1)[0].strip("/")
        if not _SAFE_ASSET_NAME_RE.match(raw_name):
            return None
        with self._lock:
            entry = self._index.get(raw_name)
            if entry is not None:
                self._index.move_to_end(raw_name)
        if entry is None:
            return None
        path, mime, _size = entry
        try:
            return path.read_bytes(), mime
        except OSError:
            return None

    def externalize_html_assets(self, html: str, *, min_len: int = 4096) -> str:
        """Replace large base64 ``data:image/...`` URIs in *html* with ``lytrize-asset://`` URLs."""
        if not html or "data:image/" not in html:
            return html

        def _replace(match: re.Match[str]) -> str:
            full = match.group(0)
            if len(full) < min_len:
                return full
            url = self.store_data_uri(full)
            return url if url else full

        return _DATA_IMAGE_URI_RE.sub(_replace, html)

    def externalize_html_to_dir(
        self,
        html: str,
        target_dir: str | Path,
        *,
        subdir: str = "media",
        min_len: int = 4096,
    ) -> str:
        """Write large base64 ``data:image/...`` URIs into *target_dir/subdir* and use relative URLs.

        Relative file URLs (``media/<sha256>.<ext>``) load natively alongside
        ``report_<digest>.html`` from ``file://`` in QWebEngineView on both
        Windows and Linux with zero custom-scheme or DNS-host edge cases.
        """
        if not html or "data:image/" not in html:
            return html
        media_dir = Path(target_dir) / subdir
        try:
            media_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return html

        def _replace(match: re.Match[str]) -> str:
            full = match.group(0)
            if len(full) < min_len:
                return full
            subtype = match.group(1).lower()
            ext = _EXT_BY_SUBTYPE.get(subtype)
            if not ext:
                return full
            try:
                raw = base64.b64decode(match.group(2), validate=False)
            except Exception:
                return full
            if not raw:
                return full
            digest = hashlib.sha256(raw).hexdigest()
            fname = f"{digest}.{ext}"
            fpath = media_dir / fname
            if not fpath.exists():
                tmp = fpath.with_suffix(f".{threading.get_ident():x}.tmp")
                try:
                    tmp.write_bytes(raw)
                    tmp.replace(fpath)
                except OSError:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    return full
            return f"{subdir}/{fname}"

        return _DATA_IMAGE_URI_RE.sub(_replace, html)

    def inline_html_assets(self, html: str) -> str:
        """Convert any ``lytrize-asset://`` URLs in *html* back to portable base64 data URIs."""
        if not html or f"{SCHEME}://" not in html:
            return html

        def _replace(match: re.Match[str]) -> str:
            name = match.group(1)
            resolved = self.resolve_asset(name)
            if resolved is None:
                return match.group(0)
            raw, mime = resolved
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:{mime};base64,{b64}"

        return _ASSET_URL_RE.sub(_replace, html)

    def clear(self) -> None:
        with self._lock:
            for path, _, _ in self._index.values():
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            self._index.clear()
            self._total_bytes = 0
            self._uri_cache.clear()

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.clear()
            if self._dir_obj is not None:
                try:
                    self._dir_obj.cleanup()
                except OSError:
                    pass
                self._dir_obj = None
        try:
            atexit.unregister(self.close)
        except Exception:
            pass


_GLOBAL_STORE: Optional[MediaAssetStore] = None
_GLOBAL_LOCK = threading.Lock()


def get_media_asset_store() -> MediaAssetStore:
    """Return the process-wide session ``MediaAssetStore`` singleton."""
    global _GLOBAL_STORE
    with _GLOBAL_LOCK:
        if _GLOBAL_STORE is None or _GLOBAL_STORE._closed:
            _GLOBAL_STORE = MediaAssetStore()
        return _GLOBAL_STORE
