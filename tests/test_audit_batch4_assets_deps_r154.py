"""Round 154 regression tests (B-15 flattened fonts, B-20 python-dateutil, B-19 line Top-N notice)."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestBatch4AssetsDepsTopNR154(unittest.TestCase):
    def test_fonts_directory_flattened(self):
        fonts_dir = ROOT / "backend/assets/fonts"
        self.assertFalse((fonts_dir / "fonts").exists(), "Nested backend/assets/fonts/fonts/ should be removed")
        self.assertTrue((fonts_dir / "Inter-Variable.ttf").is_file())
        self.assertTrue((fonts_dir / "NotoEmoji-Variable.ttf").is_file())

    def test_python_dateutil_declared_in_manifests(self):
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        pyp = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("python-dateutil>=2.8.0", req)
        self.assertIn('"python-dateutil>=2.8.0"', pyp)

    def test_line_chart_discloses_top_n_truncation(self):
        src = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn('_truncated_top_n = True', src)
        self.assertIn('(Top {top_n})', src)


if __name__ == "__main__":
    unittest.main()
