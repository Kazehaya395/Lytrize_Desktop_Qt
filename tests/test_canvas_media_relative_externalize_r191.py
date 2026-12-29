"""Regression tests for R191: GIF rendering on duplicated pages via relative media/ files."""
from __future__ import annotations

import base64
import re
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from services.media_asset_store import SCHEME, MediaAssetStore


class TestCanvasMediaRelativeExternalizeR191(unittest.TestCase):
    def test_externalize_html_to_dir_writes_relative_media_files_once(self) -> None:
        raw_gif = b"GIF89a" + (b"\x01\x00\x01\x00\x80\x00\x00" * 4000)
        uri = "data:image/gif;base64," + base64.b64encode(raw_gif).decode("ascii")
        html = f'<html><body><img class="story-bg" src="{uri}"><img src="{uri}"></body></html>'

        store = MediaAssetStore()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_dir = Path(tmp)
                out_html = store.externalize_html_to_dir(html, tmp_dir, subdir="media")
                self.assertNotIn("data:image/gif;base64,", out_html)
                matches = re.findall(r"media/[0-9a-f]{64}\.gif", out_html)
                self.assertEqual(len(matches), 2)
                self.assertEqual(matches[0], matches[1])

                disk_file = tmp_dir / matches[0]
                self.assertTrue(disk_file.is_file())
                self.assertEqual(disk_file.read_bytes(), raw_gif)
        finally:
            store.close()

    def test_scheme_url_uses_short_valid_host_under_dns_63_char_limit(self) -> None:
        raw_gif = b"GIF89a" + (b"\x00\x01\x02\x03" * 2000)
        store = MediaAssetStore()
        try:
            url = store.store_bytes(raw_gif, "image/gif")
            self.assertIsNotNone(url)
            assert url is not None
            parsed = urlparse(url)
            self.assertEqual(parsed.scheme, SCHEME)
            self.assertEqual(parsed.hostname, "media")
            self.assertLessEqual(len(parsed.hostname or ""), 63)
            resolved = store.resolve_asset(url)
            self.assertIsNotNone(resolved)
            assert resolved is not None
            self.assertEqual(resolved[0], raw_gif)
            self.assertEqual(resolved[1], "image/gif")
        finally:
            store.close()

    def test_csp_allows_file_images_and_report_canvas_uses_relative_externalize(self) -> None:
        ee_src = (BACKEND / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("data: blob: file: lytrize-asset:", ee_src)

        rc_src = (ROOT / "desktop" / "widgets" / "report_canvas.py").read_text(encoding="utf-8")
        self.assertIn("render_html = self.html", rc_src)
        self.assertNotIn("externalize_html_to_dir(", rc_src)
        self.assertIn("'self' data: blob: file: lytrize-asset:", ee_src)
        self.assertNotIn("externalize_html_assets(", rc_src)


if __name__ == "__main__":
    unittest.main()
