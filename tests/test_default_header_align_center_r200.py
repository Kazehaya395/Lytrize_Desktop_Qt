"""Regression tests for R200:
Verify default_typo_opts()['header_align'], _clamp_halign default and
statistical.py _halign_key fallback all default to 'center'.
"""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR200DefaultHeaderAlignCenter(unittest.TestCase):
    def test_chart_display_defaults_to_center(self) -> None:
        from chart_display import _clamp_halign, default_layout_opts, default_typo_opts
        self.assertEqual(default_typo_opts()["header_align"], "center")
        self.assertEqual(default_layout_opts()["title_align"], "center")
        self.assertEqual(_clamp_halign(None), "center")
        self.assertEqual(_clamp_halign("invalid"), "center")
        self.assertEqual(_clamp_halign("left"), "left")
        self.assertEqual(_clamp_halign("right"), "right")

    def test_statistical_halign_key_fallback_is_center(self) -> None:
        src = (ROOT / "desktop" / "widgets" / "analysis_settings" / "statistical.py").read_text(encoding="utf-8")
        self.assertIn("return text if text in HALIGNS else 'center'", src)
        self.assertNotIn("return text if text in HALIGNS else 'left'", src)


if __name__ == "__main__":
    unittest.main()
