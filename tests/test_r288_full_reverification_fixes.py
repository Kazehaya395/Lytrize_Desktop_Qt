"""R288/R289 full line-by-line reverification test suite (REVERIFICATION_REPORT_R286.md)."""

from __future__ import annotations

import datetime
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

try:
    import polars as pl
    _HAS_POLARS = True
except ImportError:
    pl = None  # type: ignore[assignment]
    _HAS_POLARS = False

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR288FullReverificationFixes(unittest.TestCase):
    # --- Batch A: REL & Journal ---
    def test_rel06_rel08_packaging_and_python_bounds(self):
        ps1 = (ROOT / "build_exe.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$MakeInstaller = $false", ps1)
        self.assertNotIn("[switch]$MakeInstaller = $true", ps1)

        deb = (ROOT / "build_deb.sh").read_text(encoding="utf-8")
        self.assertNotIn("hicolor/scalable/apps", deb)
        rpm = (ROOT / "build_rpm.sh").read_text(encoding="utf-8")
        self.assertNotIn("hicolor/scalable/apps", rpm)
        spec = (ROOT / "rpm_packaging/lytrize.spec").read_text(encoding="utf-8")
        self.assertNotIn("scalablexscalable", spec)
        pyproj = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn('requires-python = ">=3.11,<3.14"', pyproj)

    # --- Batch B: Security (SEC-01..SEC-10) ---
    def test_sec01_duckdb_sandbox_bypass_and_false_positives(self):
        from services.derived_table_service import validate_readonly_sql

        # Blocked bypass vectors
        for bad_sql in [
            "SELECT * FROM $$read_csv('/etc/passwd')$$",
            'SELECT U&"test" FROM t',
            "SELECT * FROM '/etc/passwd'",
            "SELECT * FROM t JOIN '/tmp/secret.parquet' ON 1=1",
            "SELECT * FROM read_json_objects('/etc/passwd')",
            "SELECT * FROM read_csv_objects('/etc/passwd')",
            "SELECT * FROM duckdb_settings()",
            "SELECT * FROM duckdb_secrets()",
            "SELECT * FROM read/*comment*/_csv('/etc/passwd')",
            "SELECT * FROM scan_csv_auto('/etc/passwd')",
        ]:
            with self.assertRaises(ValueError, msg=f"Should block: {bad_sql}"):
                validate_readonly_sql(bad_sql)

        # Legitimate quoted column names should NOT false-positive
        for good_sql in [
            'SELECT "install", "load", "glob", "read_csv" FROM orders',
            "SELECT region, SUM(sales) FROM orders GROUP BY region",
        ]:
            validate_readonly_sql(good_sql)

        duck_src = (ROOT / "plugins/duckdb.py").read_text(encoding="utf-8")
        self.assertIn("SET lock_configuration = true", duck_src)

    def test_sec02_databricks_backslash_escaping(self):
        src = (ROOT / "plugins/databricks.py").read_text(encoding="utf-8")
        self.assertIn('cat_param.replace("\\\\", "\\\\\\\\").replace("\'", "\'\'")', src)

    def test_sec03_secret_redaction_fragments_pem_and_nested_json(self):
        from services.data_source import _redact as redact_secret_text

        s1 = redact_secret_text("https://db.example.com/app#access_token=tok123&refresh_token=ref456")
        self.assertNotIn("tok123", s1)
        self.assertNotIn("ref456", s1)

        pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEF\n-----END PRIVATE KEY-----"
        s2 = redact_secret_text(pem)
        self.assertNotIn("MIIEvQIBADANBgkqhkiG9w0BAQEF", s2)

        js = '{"private_key_id":"pk_999","client_secret":"cs_888","host":"ok"}'
        s3 = redact_secret_text(js)
        self.assertNotIn("pk_999", s3)
        self.assertNotIn("cs_888", s3)
        self.assertIn("ok", s3)

    def test_sec05_css_asset_url_hardening(self):
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(r"lytrize-asset://(?!//)[A-Za-z0-9._/-]+", src)

    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_sec07_dc11_date_add_unary_minus_and_date_diff_exact_units(self):
        from services.expression_engine import compile_formula

        df = pl.DataFrame({"d": [datetime.date(2024, 6, 15)], "x": [10.0]})
        # Valid negative offsets must work (R289 regression guard)
        expr_d, _, _ = compile_formula("DATE_ADD([d], -5, 'days')", df)
        self.assertEqual(df.select(expr_d.alias("v"))["v"].to_list(), [datetime.date(2024, 6, 10)])
        expr_m, _, _ = compile_formula("DATE_ADD([d], -12, 'months')", df)
        self.assertEqual(df.select(expr_m.alias("v"))["v"].to_list(), [datetime.date(2023, 6, 15)])

        # Extreme out-of-range offsets must raise ValueError cleanly (no Rust PanicException)
        with self.assertRaises(ValueError):
            compile_formula("DATE_ADD([d], -99999999, 'years')", df)
        with self.assertRaises(ValueError):
            compile_formula("DATE_DIFF([d], [d], 'seconds_foo')", df)
        # Valid exact unit still works
        expr, _, _ = compile_formula("DATE_DIFF([d], [d], 'seconds')", df)
        self.assertIsNotNone(expr)
        # Numeric literal as group-by column rejected (DC-30)
        with self.assertRaises(ValueError):
            compile_formula("SUM([x], 123)", df)

    def test_sec08_sec10_dpapi_postgres_ssl_and_export_webview(self):
        cred_src = (ROOT / "backend/services/db_credential_store.py").read_text(encoding="utf-8")
        self.assertIn("CryptProtectData", cred_src)
        self.assertIn("DPAPI:", cred_src)

        pg_src = (ROOT / "plugins/postgres.py").read_text(encoding="utf-8")
        self.assertIn('default_ssl="require"', pg_src)

        exp_src = (ROOT / "desktop/widgets/report_exporter.py").read_text(encoding="utf-8")
        self.assertIn("def _harden_export_webview", exp_src)
        self.assertIn("LocalContentCanAccessRemoteUrls", exp_src)

    # --- Batch C: Data Correctness (DC-02..DC-30) ---
    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_dc04_64bit_int_range_filter_precision(self):
        from services.filter_service import apply_specs
        from services.polars_engine import PolarsDataset

        big_a = 9007199254740992
        big_b = 9007199254740993
        df = pl.DataFrame({"id": [big_a, big_b]}).with_columns(pl.col("id").cast(pl.Int64))
        spec = [{"column": "id", "kind": "range", "low": big_b, "high": big_b}]

        out = apply_specs(df, spec)
        self.assertEqual(out["id"].to_list(), [big_b])

        ds = PolarsDataset(df.lazy(), "mem", "rev1")
        out_ds = ds.apply_filter_specs(spec).frame.collect()
        self.assertEqual(out_ds["id"].to_list(), [big_b])

    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_dc05_dc10_strict_numeric_parse_and_pow_guard(self):
        from services.expression_engine import compile_formula

        df = pl.DataFrame({
            "s": ["Order #123", "SKU-42", "Q1", "12.34.56", "1,2345", "1,23,456", "42.5", "nan", "inf"],
            "a": [10.0, 2.0, 0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            "b": [400.0, 3.0, -1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
        })
        expr, _, _ = compile_formula("NUM([s])", df)
        vals = df.select(expr.alias("v"))["v"].to_list()
        self.assertIsNone(vals[0])  # Order #123
        self.assertIsNone(vals[1])  # SKU-42
        self.assertIsNone(vals[2])  # Q1
        self.assertIsNone(vals[3])  # 12.34.56
        self.assertIsNone(vals[4])  # 1,2345
        self.assertEqual(vals[5], 123456.0)  # Indian grouping
        self.assertEqual(vals[6], 42.5)
        self.assertIsNone(vals[7])  # nan
        self.assertIsNone(vals[8])  # inf

        pow_expr, _, _ = compile_formula("[a] ^ [b]", df)
        pvals = df.select(pow_expr.alias("p"))["p"].to_list()
        self.assertIsNone(pvals[0])  # 10**400 -> inf -> None
        self.assertEqual(pvals[1], 8.0)
        self.assertIsNone(pvals[2])  # 0**-1 -> inf -> None

    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_dc07_dc08_leading_zero_and_non_date_serial_guard(self):
        from services.polars_engine import _detect_leading_zero_columns

        # 2000 normal rows then 100 leading-zero ZIP codes -> detected within 5000-row scan
        rows = [["10001"] for _ in range(2000)] + [["01234"] for _ in range(100)]
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as tf:
            tf.write("zip\n")
            for r in rows:
                tf.write(r[0] + "\n")
            tmp_path = tf.name
        try:
            detected = _detect_leading_zero_columns(tmp_path)
            self.assertIn("zip", detected)
        finally:
            os.unlink(tmp_path)

    def test_dc14_kpi_unit_rollover_and_non_finite_guard(self):
        from modules.kpi_units import shorten

        self.assertEqual(shorten(73937969, "K"), "73.94M")
        self.assertEqual(shorten(73937969, "B"), "73.94M")
        self.assertEqual(shorten(999960, "K"), "1.00M")
        self.assertEqual(shorten(9999600, "K"), "10.00M")
        self.assertEqual(shorten(float("nan"), "auto"), "")
        self.assertEqual(shorten(float("inf"), "auto"), "")

    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_dc23_kpi_winning_category_populated(self):
        from services.kpi_service import calc_kpi

        dfc = pl.DataFrame({"cat": ["A", "B", "B"], "val": [10.0, 20.0, 30.0]})
        top = calc_kpi(dfc, "top_cat", group_col="cat", metric_col="val")
        self.assertEqual(top.get("_winning_category"), "B")
        bot = calc_kpi(dfc, "bottom_cat", group_col="cat", metric_col="val")
        self.assertEqual(bot.get("_winning_category"), "A")

    @unittest.skipUnless(_HAS_POLARS, "polars not installed")
    def test_dc26_join_key_neg_zero_and_large_int_float(self):
        from services.dataset_composer import _align_join_keys

        left = pl.DataFrame({"k": [0, 10**16]}).lazy()
        right = pl.DataFrame({"k": [-0.0, 1e16]}).lazy()
        l_out, r_out = _align_join_keys(left, right, "k", "k")
        self.assertEqual(l_out.collect()["k"].to_list(), ["0", "10000000000000000"])
        self.assertEqual(r_out.collect()["k"].to_list(), ["0", "10000000000000000"])

    def test_r289_static_regression_guards(self):
        fs = (ROOT / "backend/services/filter_service.py").read_text(encoding="utf-8")
        self.assertIn("def _to_exact_int(", fs)

        pe = (ROOT / "backend/services/polars_engine.py").read_text(encoding="utf-8")
        self.assertIn("col_dt = result.schema.get(column)", pe)
        self.assertNotIn("col_dt = result.schema.get(col)", pe)

        ee = (ROOT / "backend/services/expression_engine.py").read_text(encoding="utf-8")
        self.assertIn("def _extract_int_literal(", ee)

        ks = (ROOT / "backend/services/kpi_service.py").read_text(encoding="utf-8")
        self.assertIn("_LAST_WINNING_CATEGORY.set(str(category)", ks)

        dc = (ROOT / "backend/services/dataset_composer.py").read_text(encoding="utf-8")
        self.assertIn('.str.replace(r"^-0$", "0")', dc)

    def test_dc_js_live_filter_parity(self):
        js_path = ROOT / "backend/assets/echarts/lytrize_live_filter.js"
        if shutil.which("node"):
            res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
        js_src = js_path.read_text(encoding="utf-8")
        self.assertIn("outlier_count", js_src)
        self.assertIn("dayfirst", js_src)

    # --- Batch D: Qt Stability & Memory (QT-01..QT-14) ---
    def test_qt01_board_history_media_pool_disk_spill(self):
        from services.board_history import BoardHistory

        hist = BoardHistory(max_steps=10, max_bytes=200_000, max_memory_bytes=20_000, coalesce_ms=0.0)
        try:
            blob1 = "data:image/png;base64," + ("A" * 16_000)
            blob2 = "data:image/png;base64," + ("B" * 16_000)
            hist.record({"widgets": [{"id": "w1", "bg_image": blob1}]})
            hist.record({"widgets": [{"id": "w2", "bg_image": blob2}]})
            self.assertLessEqual(hist._memory_bytes(), 20_000)
            snap = hist.undo({"widgets": [{"id": "w3"}]})
            self.assertIsNotNone(snap)
            self.assertEqual(snap["widgets"][0]["bg_image"], blob2)
        finally:
            hist.close()

    def test_qt05_qt09_qt12_qt14_source_guards(self):
        gd = (ROOT / "desktop/widgets/gdrive_browser_dialog.py").read_text(encoding="utf-8")
        self.assertIn("def accept(self) -> None:", gd)
        self.assertIn('"picked", "cancelled", "progress_changed", "finished_ok"', gd)

        ms = (ROOT / "desktop/widgets/msgraph_browser_dialog.py").read_text(encoding="utf-8")
        self.assertIn("self._list_gen", ms)
        self.assertIn('self._finish_worker("_dl_worker", cancel=True)', ms)

        dp = (ROOT / "desktop/pages/dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("_slicer_bounds_lock", dp)
        self.assertIn("_LazyModelProxy", dp)

        ptb = (ROOT / "desktop/widgets/page_tab_bar.py").read_text(encoding="utf-8")
        self.assertNotIn('if is_active and not val and str(btn_style.get(k) or "").strip():', ptb)

    # --- Batch E: Docs & Website (DOC-02..DOC-30) ---
    def test_docs_r288_parity(self):
        plug = (ROOT / "docs/WRITING_DATABASE_PLUGINS.md").read_text(encoding="utf-8")
        self.assertIn("LYTRIZE_ALLOW_WORLD_WRITABLE_PLUGINS=1", plug)
        self.assertIn("filters: Optional[list[tuple[str, str, Any]]] = None", plug)
        self.assertIn("con.sql(sql).pl()", plug)

        dev = (ROOT / "docs/DEVELOPER_GUIDE.md").read_text(encoding="utf-8")
        self.assertNotIn("chart_display.py", dev)
        self.assertIn("higher_better", dev)

        fmg = (ROOT / "docs/FORMULA_AND_METRICS_GUIDE.md").read_text(encoding="utf-8")
        self.assertNotIn("PREVIOUSYEAR", fmg)
        self.assertIn("DATE_ADD", fmg)

        ug = (ROOT / "docs/website/user-guide.html").read_text(encoding="utf-8")
        self.assertIn("IFERROR", ug)
        self.assertIn("DATE_DIFF", ug)

        about = (ROOT / "docs/website/about.html").read_text(encoding="utf-8")
        self.assertIn("Comic Neue", about)
        self.assertIn("Comic Relief", about)

        icons = (ROOT / "docs/ICON_INVENTORY.md").read_text(encoding="utf-8")
        self.assertIn("85 registered logical keys", icons)
        self.assertIn("analysis.pace_chart", icons)
        self.assertIn("analysis.waffle_chart", icons)


if __name__ == "__main__":
    unittest.main()
