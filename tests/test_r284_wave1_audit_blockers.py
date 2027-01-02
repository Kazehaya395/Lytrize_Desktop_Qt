"""Headless regression tests for R284 Wave 1 production audit blockers."""
from __future__ import annotations

import ast
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND = os.path.join(ROOT, "backend")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
if BACKEND not in sys.path:
    sys.path.insert(0, BACKEND)


class TestWave1SecurityAndRuntime(unittest.TestCase):
    def test_sec01_derived_table_blocks_quoted_file_functions(self):
        from services.derived_table_service import validate_readonly_sql

        for bad in (
            'SELECT * FROM "read_csv"(\'/etc/hosts\')',
            'SELECT * FROM "READ_PARQUET"(\'/tmp/a.parquet\')',
            "SELECT * FROM `read_csv_auto`('/etc/passwd')",
            'SELECT * FROM "glob"(\'/etc/*\')',
        ):
            with self.assertRaises(ValueError, msg=f"Should reject: {bad}"):
                validate_readonly_sql(bad)

        # Normal quoted column/table names still allowed
        self.assertIn("SELECT", validate_readonly_sql('SELECT "delete_flag", "total" FROM "orders"'))

    def test_sec01_duckdb_plugin_blocks_quoted_file_functions(self):
        from plugins.duckdb import _validate_duckdb_query
        from services.data_source import DataSourceError

        for bad in (
            'SELECT * FROM "read_csv"(\'/etc/hosts\')',
            "SELECT * FROM `read_parquet`('/tmp/x.parquet')",
            'SELECT * FROM "sqlite_scan"(\'x.db\', \'t\')',
        ):
            with self.assertRaises(DataSourceError, msg=f"Should reject: {bad}"):
                _validate_duckdb_query(bad)

        # Benign SQL passes
        _validate_duckdb_query('SELECT "col_a" FROM "my_table" WHERE note = \'read_csv\'')

    def test_rel04_duckdb_fallback_uses_con_sql(self):
        with open(os.path.join(ROOT, "backend/services/derived_table_service.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn('con.sql(normalized_sql)', src)

    def test_sec02_databricks_quote_ident_escapes_backticks(self):
        from plugins.databricks import _quote_ident

        self.assertEqual(_quote_ident("main"), "`main`")
        self.assertEqual(_quote_ident("a`b"), "`a``b`")
        self.assertEqual(_quote_ident("cat\x00;DROP"), "`cat;DROP`")

    def test_sec03_redact_and_sensitive_keys(self):
        from services.data_source import _redact
        from services.db_credential_store import _SENSITIVE_FIELD_KEYS

        uri = "bigquery://proj/ds?credentials_path=/secret/key.json&pat=abc123&client_secret=xyz"
        red = _redact(uri)
        self.assertNotIn("/secret/key.json", red)
        self.assertNotIn("abc123", red)
        self.assertNotIn("xyz", red)

        inline = '{"type":"service_account","private_key":"-----BEGIN KEY-----abc-----END KEY-----"}'
        self.assertNotIn("BEGIN KEY", _redact(inline))

        for k in ("credentials_path", "keyfile", "api_key", "pat", "client_secret"):
            self.assertIn(k, _SENSITIVE_FIELD_KEYS)

    def test_sec05_safe_css_url_blocks_svg_http_file(self):
        from modules.echarts_export import _safe_css_url

        self.assertEqual(_safe_css_url("https://evil.example/a.png"), "none")
        self.assertEqual(_safe_css_url("http://evil.example/a.png"), "none")
        self.assertEqual(_safe_css_url("file:///etc/passwd"), "none")
        self.assertEqual(_safe_css_url("data:image/svg+xml;base64,PHN2Zz4="), "none")
        self.assertTrue(_safe_css_url("data:image/png;base64,iVBORw0KGgo=").startswith("url('data:image/png;base64,"))
        self.assertEqual(_safe_css_url("lytrize-asset://tile/123"), "url('lytrize-asset://tile/123')")


class TestWave1DataAndQt(unittest.TestCase):
    def test_dc04_filter_service_preserves_64bit_int(self):
        with open(os.path.join(ROOT, "backend/services/filter_service.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def _to_exact_int(", src)
        self.assertNotIn("coerced = [int(float(v)) for v in coerced]", src)

    def test_dc08_polars_engine_guards_excel_serial_date(self):
        with open(os.path.join(ROOT, "backend/services/polars_engine.py"), "r", encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("if dtype.is_numeric() and _looks_like_date_col:", src)

    def test_qt01_board_history_counts_media_pool_bytes(self):
        from services.board_history import BoardHistory

        hist = BoardHistory(max_steps=50, max_bytes=20000, use_disk_cache=False)
        blob1 = "data:image/png;base64," + ("A" * 12000)
        blob2 = "data:image/png;base64," + ("B" * 12000)
        hist.record({"img": blob1}, label="step1")
        self.assertGreaterEqual(hist.media_pool_bytes, 12000)
        self.assertGreaterEqual(hist.total_bytes, 12000)
        hist.record({"img": blob2}, label="step2")
        # Trimming should evict old entry + prune blob1 so total_bytes stays bounded
        self.assertLessEqual(hist.total_bytes, 20000)
        self.assertEqual(len(hist._media_pool), 1)

    def test_qt02_to_qt05_and_rel02_rel03_contracts(self):
        checks = {
            "desktop/pages/column_manager_panel.py": ["def _start_transform_worker(", "worker.finished.connect(worker.deleteLater)"],
            "desktop/pages/dtype_transformer_panel.py": ["self._apply_gen", "w.finished.connect(w.deleteLater)"],
            "backend/services/cloud_connectors/sync_engine.py": ["self._probe_gen", 'for sig_name in ("unchanged", "changed"'],
            "desktop/widgets/gdrive_browser_dialog.py": ["self._list_gen", 'for sig_name in ("items_loaded", "failed"'],
            "desktop/widgets/msgraph_browser_dialog.py": ["self._wait_retired_workers()", 'for sig_name in ("items_loaded", "failed"'],
            "desktop/widgets/database_dialog.py": ["QTimer.singleShot(0, self,"],
            "desktop/pages/upload_page.py": ["_pending_theme_mode", "def showEvent("],
        }
        for rel, needles in checks.items():
            with open(os.path.join(ROOT, rel), "r", encoding="utf-8") as fh:
                txt = fh.read()
            ast.parse(txt, filename=rel)
            for needle in needles:
                self.assertIn(needle, txt, f"{needle!r} missing from {rel}")


if __name__ == "__main__":
    unittest.main()
