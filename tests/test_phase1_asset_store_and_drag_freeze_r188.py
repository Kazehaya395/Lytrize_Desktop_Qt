"""Regression tests for R188 Phase 1: lytrize-asset:// store, GIF optimizer and drag freeze."""
from __future__ import annotations

import base64
import io
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from modules import echarts_export, report_editor
from services.media_asset_store import (
    SCHEME,
    MediaAssetStore,
    optimize_uploaded_media,
)


class TestMediaAssetStoreR188(unittest.TestCase):
    def test_externalize_resolve_inline_and_cleanup(self) -> None:
        raw_gif = b"GIF89a" + (b"\x01\x00\x01\x00\x80\x00\x00" * 5000)
        b64 = base64.b64encode(raw_gif).decode("ascii")
        data_uri = f"data:image/gif;base64,{b64}"
        html = f'<html><body><img src="{data_uri}"><div style="background:url({data_uri})"></div></body></html>'

        store = MediaAssetStore()
        try:
            ext_html = store.externalize_html_assets(html)
            self.assertNotIn("data:image/gif;base64,", ext_html)
            self.assertIn(f"{SCHEME}://", ext_html)
            self.assertLess(len(ext_html), 500)

            # Deduplication: both occurrences resolve to the exact same asset URL.
            urls = re.findall(rf"{SCHEME}://media/[0-9a-f]+\.gif", ext_html)
            self.assertEqual(len(urls), 2)
            self.assertEqual(urls[0], urls[1])

            # Resolve exact bytes & MIME type.
            resolved = store.resolve_asset(urls[0])
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(resolved[0], raw_gif)
            self.assertEqual(resolved[1], "image/gif")

            # Reject path traversal and invalid names.
            self.assertIsNone(store.resolve_asset(f"{SCHEME}://../etc/passwd"))
            self.assertIsNone(store.resolve_asset("not-a-hash.gif"))

            # Round-trip back to self-contained HTML for standalone export.
            inlined = store.inline_html_assets(ext_html)
            self.assertEqual(inlined, html)

            cache_dir = Path(store._dir_obj.name) if store._dir_obj else None
            self.assertIsNotNone(cache_dir)
            assert cache_dir is not None
            self.assertTrue(cache_dir.exists())
        finally:
            store.close()
        self.assertFalse(cache_dir.exists())

    def test_optimize_uploaded_media_handles_heavy_gif_gracefully(self) -> None:
        try:
            from PIL import Image
        except Exception:
            # Without Pillow installed, optimizer must pass through untouched.
            raw = b"GIF89a123456"
            out, mime = optimize_uploaded_media(raw, "image/gif", gif_transcode_bytes=1)
            self.assertEqual((out, mime), (raw, "image/gif"))
            return

        # Build a 2-frame synthetic GIF larger than max_dim to exercise WebP transcoding.
        f1 = Image.new("RGBA", (320, 240), (74, 163, 162, 255))
        f2 = Image.new("RGBA", (320, 240), (37, 99, 235, 255))
        buf = io.BytesIO()
        f1.save(buf, format="GIF", save_all=True, append_images=[f2], duration=100, loop=0)
        gif_bytes = buf.getvalue()

        out_bytes, out_mime = optimize_uploaded_media(
            gif_bytes, "image/gif", max_dim=160, gif_transcode_bytes=1
        )
        self.assertTrue(len(out_bytes) <= len(gif_bytes))
        self.assertIn(out_mime, ("image/webp", "image/gif"))


class TestPhase1WiringAndDragFreezeR188(unittest.TestCase):
    def test_csp_and_css_url_allow_lytrize_asset_scheme(self) -> None:
        url = f"{SCHEME}://0123456789abcdef0123456789abcdef.webp"
        self.assertEqual(echarts_export._safe_css_url(url), f"url('{url}')")
        src = (BACKEND / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("data: blob: file: lytrize-asset:", src)
        self.assertIn("https?|file|lytrize-asset", src)

    def test_scheme_registered_before_qapplication_and_handler_wired(self) -> None:
        app_src = (ROOT / "desktop" / "app.py").read_text(encoding="utf-8")
        idx_scheme = app_src.find('QWebEngineUrlScheme(b"lytrize-asset")')
        idx_qapp = app_src.find("app = QApplication(sys.argv)")
        self.assertGreater(idx_scheme, 0)
        self.assertGreater(idx_qapp, idx_scheme)

        rc_src = (ROOT / "desktop" / "widgets" / "report_canvas.py").read_text(encoding="utf-8")
        self.assertIn("_ensure_asset_scheme_handler(view.page().profile())", rc_src)
        self.assertIn("render_html = self.html", rc_src)
        self.assertNotIn("externalize_html_to_dir(", rc_src)

    def test_report_editor_drag_freeze_hooks_and_js_syntax(self) -> None:
        js_free = report_editor.editor_js(mode="free")
        js_grid = report_editor.editor_js(mode="grid")
        self.assertIn("freezeAnimatedMedia();", js_free)
        self.assertIn("unfreezeAnimatedMedia();", js_free)
        self.assertIn(".ly-gif-freeze", report_editor.EDITOR_CSS)

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        with tempfile.TemporaryDirectory() as tmp:
            for name, code in (("free.js", js_free), ("grid.js", js_grid)):
                scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", code)
                body = "\n".join(sc for sc in scripts if sc.strip())
                p = Path(tmp) / name
                p.write_text(body, encoding="utf-8")
                res = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"JS syntax error in {name}: {res.stderr}")


if __name__ == "__main__":
    unittest.main()
