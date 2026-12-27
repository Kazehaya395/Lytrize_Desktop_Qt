"""Round 152 regression tests (Batch 2: B-12, B-13, B-14, B-16, B-21)."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestBatch2SecurityR152(unittest.TestCase):
    def test_auth_store_no_fd_double_close_on_write_error(self):
        from backend.services.cloud_connectors.auth_store import LocalTokenStore

        closed_fds: list[int] = []
        orig_close = os.close

        def _spy_close(fd: int):
            closed_fds.append(fd)
            return orig_close(fd)

        class _FailWriter:
            def __init__(self, real_fh):
                self._fh = real_fh

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                self._fh.close()
                return False

            def write(self, _data):
                raise OSError("simulated disk full")

        orig_fdopen = os.fdopen
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "test.key"
            with patch("os.fdopen", side_effect=lambda fd, mode: _FailWriter(orig_fdopen(fd, mode))), \
                 patch("os.close", side_effect=_spy_close):
                with self.assertRaises(OSError):
                    LocalTokenStore._write_owner_only_bytes(target, b"secret")
            # os.close must NOT have been called manually after os.fdopen succeeded
            self.assertEqual(closed_fds, [])

    def test_echarts_export_safe_css_url_blocks_injection(self):
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        # Extract Python _safe_css_url
        import re
        ns: dict = {"re": re}
        start = src.index("_SAFE_DATA_IMAGE_URI_RE =")
        end = src.index("\n# Print stylesheet:")
        exec(src[start:end], ns)
        _safe_css_url = ns["_safe_css_url"]

        self.assertEqual(_safe_css_url(""), "none")
        self.assertEqual(_safe_css_url("javascript:alert(1)"), "none")
        self.assertEqual(_safe_css_url("data:image/png;base64,AA==;background:red"), "none")
        self.assertEqual(_safe_css_url("data:image/png;base64,iVBORw0KGgo="), "url('data:image/png;base64,iVBORw0KGgo=')")
        self.assertEqual(_safe_css_url("https://example.com/a.png');background:red"), "none")

        # Also verify JS safeCssUrl in _LIVE_STYLE_JS via Node.js (evaluating actual Python string literal)
        import ast
        tree = ast.parse(src)
        live_js = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "_LIVE_STYLE_JS":
                        live_js = ast.literal_eval(node.value)
        self.assertIsInstance(live_js, str)
        self.assertIn("function safeCssUrl(u)", live_js)
        js_check = r"""
const liveJs = process.argv[1];
const m = liveJs.match(/function safeCssUrl\(u\)\{[^\n]+\}/);
if (!m) throw new Error("safeCssUrl not found");
const fn = new Function(m[0] + "\nreturn safeCssUrl;")();
if (fn('javascript:alert(1)') !== 'none') throw new Error("allowed javascript:");
if (fn('data:image/png;base64,AA==")') !== 'none') throw new Error("allowed paren breakout");
if (!fn('data:image/png;base64,iVBORw0KGgo=').startsWith('url("data:image/png;base64,')) throw new Error("rejected valid png");
console.log("CSS_URL_OK");
"""
        proc = subprocess.run(
            ["node", "-e", js_check, live_js],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        self.assertIn("CSS_URL_OK", proc.stdout)

    def test_story_card_image_size_cap_and_magic_bytes(self):
        src = (ROOT / "desktop/widgets/story_card_dialog.py").read_text(encoding="utf-8")
        ns: dict = {"Path": Path, "Optional": object}
        import base64
        ns["base64"] = base64
        start = src.index("_MAX_STORY_IMAGE_BYTES =")
        end = src.index("\nclass StoryCardDialog(")
        exec(src[start:end], ns)
        _encode_image_file = ns["_encode_image_file"]

        with tempfile.TemporaryDirectory() as td:
            # Valid PNG
            png = Path(td) / "ok.png"
            png.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
            uri = _encode_image_file(png)
            self.assertTrue(uri.startswith("data:image/png;base64,"))

            # Disguised non-image renamed .png
            fake = Path(td) / "fake.png"
            fake.write_bytes(b"#!/bin/sh\nrm -rf /\n")
            with self.assertRaises(ValueError):
                _encode_image_file(fake)

            # Empty file
            empty = Path(td) / "empty.png"
            empty.write_bytes(b"")
            with self.assertRaises(ValueError):
                _encode_image_file(empty)

    def test_csv_formula_neutralization(self):
        src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")
        ns: dict = {"Any": object}
        start = src.index("_CSV_FORMULA_PREFIXES =")
        end = src.index("\nclass UploadPage(")
        exec(src[start:end], ns)
        _neutralize = ns["_neutralize_csv_cell"]

        self.assertEqual(_neutralize("=CMD|' /C calc'!A0"), "'=CMD|' /C calc'!A0")
        self.assertEqual(_neutralize("+SUM(A1:A2)"), "'+SUM(A1:A2)")
        self.assertEqual(_neutralize("-2+3+cmd|' /C calc'!A0"), "'-2+3+cmd|' /C calc'!A0")
        self.assertEqual(_neutralize("@SUM(1,2)"), "'@SUM(1,2)")
        # Plain negative numbers & normal text stay untouched
        self.assertEqual(_neutralize("-42.5"), "-42.5")
        self.assertEqual(_neutralize("North Region"), "North Region")
        self.assertEqual(_neutralize(123.45), 123.45)

    def test_gitignore_present_and_tracks_tests(self):
        gi = ROOT / ".gitignore"
        self.assertTrue(gi.is_file())
        lines = [ln.strip() for ln in gi.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
        self.assertNotIn("tests/", lines)
        self.assertNotIn("tests", lines)


if __name__ == "__main__":
    unittest.main()
