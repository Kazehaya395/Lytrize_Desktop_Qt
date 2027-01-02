"""R299 regression test: ensure static top-of-tab helper banners stay purged from Visual Lab settings."""
from __future__ import annotations

from pathlib import Path
import unittest


SETTINGS_DIR = Path(__file__).resolve().parents[1] / "desktop" / "widgets" / "analysis_settings"

BANNED_SNIPPETS = (
    "Live Preview",
    "changes appear instantly on the chart",
    "All selections are live",
    "Charts are live -- Generate re-renders",
    "Select columns to display side-by-side",
    "\u2728",
)


class TestR299PurgeStaticHelperBanners(unittest.TestCase):
    def test_no_static_top_of_tab_helper_banners_in_analysis_settings(self) -> None:
        py_files = sorted(SETTINGS_DIR.glob("*.py"))
        self.assertGreaterEqual(len(py_files), 12)
        for path in py_files:
            src = path.read_text(encoding="utf-8")
            for snippet in BANNED_SNIPPETS:
                self.assertNotIn(
                    snippet,
                    src,
                    f"Unexpected static helper banner {snippet!r} found in {path.name}",
                )


if __name__ == "__main__":
    unittest.main()
