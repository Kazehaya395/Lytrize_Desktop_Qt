"""Round 153 regression tests (Batch 3: B-05, B-06, B-07, B-08, B-17)."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestBatch3StabilityR153(unittest.TestCase):
    def test_upload_page_cancel_workers_retires_top_level_workers_and_reenables_sync(self):
        src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        cancel_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "cancel_workers"
        )
        cancel_src = ast.get_source_segment(src, cancel_fn) or ""
        for attr in ("_import_worker", "_cloud_read_worker", "_compose_worker", "_db_worker"):
            self.assertIn(attr, cancel_src)
        self.assertIn("retire_worker", cancel_src)

        fail_fn = next(
            n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_on_import_failed"
        )
        fail_src = ast.get_source_segment(src, fail_fn) or ""
        self.assertIn("btn_sync_now.setEnabled(True)", fail_src)

    def test_profile_page_defines_cancel_workers(self):
        src = (ROOT / "desktop/pages/profile_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        cancel_fn = next(
            (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "cancel_workers"),
            None,
        )
        self.assertIsNotNone(cancel_fn)
        cancel_src = ast.get_source_segment(src, cancel_fn) or ""
        for attr in (
            "_refresh_load_worker",
            "_refresh_apply_worker",
            "_cloud_sync_worker",
            "_cloud_compose_worker",
            "_cloud_validate_worker",
        ):
            self.assertIn(attr, cancel_src)
        self.assertIn("retire_worker", cancel_src)

    def test_cloud_import_dialog_overrides_done_to_retire_workers(self):
        src = (ROOT / "desktop/widgets/cloud_import_dialog.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        done_fn = next(
            (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "done"),
            None,
        )
        self.assertIsNotNone(done_fn)
        done_src = ast.get_source_segment(src, done_fn) or ""
        self.assertIn("_finish_worker(cancel=True)", done_src)
        self.assertIn("_wait_retiring_workers()", done_src)

    def test_dashboard_page_singleshot_timers_bind_self_receiver(self):
        src = (ROOT / "desktop/pages/dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("QTimer.singleShot(1200, self, lambda: self._capture_png(safe_file))", src)
        self.assertIn(
            'QTimer.singleShot(3500, self, lambda: self.data_notice.setVisible(False) if "up to date" in self.data_notice.text() else None)',
            src,
        )


if __name__ == "__main__":
    unittest.main()
