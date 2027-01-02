"""Round 156 regression tests: S1 GoogleDriveImportWorker._interactive,
Windows PyInstaller connectorx bundling, DatabaseDialog browse-button recovery,
UploadPage retiring-cloud drain, import-mode race guard, and fail-closed CSV sanitizer.
"""

from __future__ import annotations

import ast
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def _method_source(rel_path: str, cls_name: str, method_name: str) -> str:
    src = (ROOT / rel_path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == method_name:
                    return ast.get_source_segment(src, item) or ""
    raise AssertionError(f"{cls_name}.{method_name} not found in {rel_path}")


class TestAuditR156S1AndS2StabilityPackaging(unittest.TestCase):
    """Verify every S1 and S2 fix in Round 156."""

    def test_s1_google_drive_import_worker_initializes_interactive(self) -> None:
        init_src = _method_source(
            "desktop/widgets/cloud_import_dialog.py",
            "GoogleDriveImportWorker",
            "__init__",
        )
        run_src = _method_source(
            "desktop/widgets/cloud_import_dialog.py",
            "GoogleDriveImportWorker",
            "run",
        )
        self.assertIn("interactive: bool = True", init_src)
        self.assertIn("self._interactive = bool(interactive)", init_src)
        self.assertIn("interactive=self._interactive", run_src)

    def test_s2_windows_pyinstaller_bundles_connectorx(self) -> None:
        spec = (ROOT / "Lytrize.spec").read_text(encoding="utf-8")
        ps1 = (ROOT / "build_exe.ps1").read_text(encoding="utf-8")
        self.assertIn("'connectorx'", spec)
        self.assertIn("'--collect-all', 'connectorx'", ps1)

    def test_s2_database_dialog_reenables_browse_tables_on_clear(self) -> None:
        clear_src = _method_source(
            "desktop/widgets/database_dialog.py",
            "DatabaseDialog",
            "_clear_table_explorer",
        )
        self.assertIn("_retire_tables_worker()", clear_src)
        self.assertIn("self.btn_browse_tables.setEnabled(True)", clear_src)

    def test_s2_upload_page_drains_retiring_cloud_workers(self) -> None:
        cancel_src = _method_source(
            "desktop/pages/upload_page.py",
            "UploadPage",
            "cancel_workers",
        )
        finish_src = _method_source(
            "desktop/pages/upload_page.py",
            "UploadPage",
            "_finish_cloud_sync_worker",
        )
        mw_close = _method_source(
            "desktop/main_window.py",
            "MainWindow",
            "closeEvent",
        )
        self.assertIn('"_retiring_cloud_workers"', cancel_src)
        self.assertIn("retire_worker(w)", finish_src)
        self.assertIn('"_retiring_cloud_workers"', mw_close)

    def test_s2_upload_page_prevents_concurrent_import_mode_race(self) -> None:
        start_src = _method_source(
            "desktop/pages/upload_page.py",
            "UploadPage",
            "_start_file_import",
        )
        fin_src = _method_source(
            "desktop/pages/upload_page.py",
            "UploadPage",
            "_on_import_finished",
        )
        self.assertIn("self.btn_combine.setEnabled(False)", start_src)
        self.assertIn("self.btn_db.setEnabled(False)", start_src)
        self.assertIn("self._import_worker._import_mode = self._pending_import_mode", start_src)
        self.assertIn('getattr(worker, "_import_mode", None)', fin_src)

    def test_s2_csv_sanitizer_fails_closed_on_error(self) -> None:
        src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        fn_node = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_sanitize_df_for_csv"
        )
        fn_src = ast.get_source_segment(src, fn_node) or ""
        self.assertIn("raise RuntimeError(", fn_src)
        self.assertNotIn("except Exception:\n            return df", fn_src)

        # Runtime verification: a broken polars-like object must raise, not return unsanitized
        ns: dict = {}
        wanted = {"_CSV_FORMULA_PREFIXES", "_neutralize_csv_cell", "_sanitize_df_for_csv"}
        selected = [
            n
            for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in wanted)
            or (
                isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id in wanted for t in n.targets)
            )
        ]
        import logging
        ns["Any"] = object
        ns["log"] = logging.getLogger("test_r156")
        mod = ast.Module(body=selected, type_ignores=[])
        ast.fix_missing_locations(mod)
        exec(compile(mod, "csv_sanitizer_r156", "exec"), ns)

        try:
            import polars as _pl
            _utf8_dtype = _pl.Utf8
        except Exception:
            _utf8_dtype = "Utf8"

        class _BrokenPolarsDF:
            schema = {"a": _utf8_dtype}
            def write_csv(self, *_args, **_kwargs):
                pass
            def with_columns(self, *_args, **_kwargs):
                raise ValueError("boom")

        with self.assertRaises(RuntimeError):
            ns["_sanitize_df_for_csv"](_BrokenPolarsDF())


if __name__ == "__main__":
    unittest.main()
