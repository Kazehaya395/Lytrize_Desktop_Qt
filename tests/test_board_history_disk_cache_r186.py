"""Regression tests for R186: BoardHistory disk spill cache and raised limits."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from services.board_history import BoardHistory  # noqa: E402


class TestBoardHistoryDiskCacheR186(unittest.TestCase):
    def test_spill_to_disk_and_full_undo_redo_roundtrip(self):
        hist = BoardHistory(
            max_steps=100,
            coalesce_ms=0.0,
            max_bytes=16 * 1024 * 1024,
            max_memory_steps=4,
            max_memory_bytes=1024 * 1024,
            use_disk_cache=True,
        )
        try:
            for i in range(15):
                hist.record({"step": i, "payload": "x" * 200}, label=f"Step {i}", now=float(i))
            self.assertGreater(hist.disk_entry_count, 0)
            self.assertLessEqual(hist.memory_entry_count, 4)

            cache_dir = Path(hist._cache_dir_obj.name)
            self.assertTrue(cache_dir.is_dir())

            # Undo all 15 steps and verify exact order including spilled entries
            current = {"step": 15, "payload": "current"}
            restored = []
            while hist.can_undo:
                target = hist.undo(current)
                self.assertIsNotNone(target)
                restored.append(target["step"])
                current = target
            self.assertEqual(restored, list(range(14, -1, -1)))

            # Redo all 15 steps back to the end
            redone = []
            while hist.can_redo:
                target = hist.redo(current)
                self.assertIsNotNone(target)
                redone.append(target["step"])
                current = target
            self.assertEqual(redone, list(range(1, 16)))

            # clear() removes spilled files immediately
            hist.clear()
            self.assertEqual(hist.disk_entry_count, 0)
            self.assertEqual(list(cache_dir.glob("*.json.zlib")), [])
        finally:
            hist.close()
        self.assertFalse(cache_dir.exists())

    def test_dashboard_page_uses_raised_limits(self):
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("max_steps=1000", src)
        self.assertIn("max_bytes=512 * 1024 * 1024", src)
        self.assertIn("max_memory_steps=24", src)
        self.assertIn("max_memory_bytes=64 * 1024 * 1024", src)
        self.assertIn("use_disk_cache=True", src)


if __name__ == "__main__":
    unittest.main()
