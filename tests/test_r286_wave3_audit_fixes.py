"""Regression tests for R286 (Wave 3) remaining audit fixes (DC, QT, DOC)."""
import ast
import json
import math
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_python_func(rel_path: str, func_name: str):
    """Extract and exec a standalone pure-Python function when Polars is absent."""
    src = (ROOT / rel_path).read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == func_name:
            seg = ast.get_source_segment(src, node)
            from typing import Any as _Any, Optional as _Optional
            ns = {"re": re, "math": math, "Any": _Any, "Optional": _Optional}
            exec(compile(seg, str(ROOT / rel_path), "exec"), ns)
            return ns[func_name]
    raise AssertionError(f"Function {func_name} not found in {rel_path}")


class TestR286Wave3AuditFixes(unittest.TestCase):
    def test_dc05_python_and_js_locale_numeric_parser(self):
        # Find the scalar numeric parser in filter_service.py (works headless without Polars)
        fs_src = (ROOT / "backend/services/filter_service.py").read_text(encoding="utf-8")
        tree = ast.parse(fs_src)
        fn_name = None
        for node in tree.body:
            if isinstance(node, ast.FunctionDef):
                seg = ast.get_source_segment(fs_src, node) or ""
                if "DC-05: Strict shared locale-aware numeric parser" in seg:
                    fn_name = node.name
                    break
        self.assertIsNotNone(fn_name, "DC-05 scalar parser not found in filter_service.py")
        py_parse = _load_python_func("backend/services/filter_service.py", fn_name)

        cases = [
            ("1,2345", 1.2345),
            ("1 234,56", 1234.56),
            ("1.234.567", 1234567.0),
            ("1,234.56-", -1234.56),
            ("(1,234.56)", -1234.56),
            ("EUR 1.234,56", 1234.56),
            ("-$1,234.50", -1234.5),
        ]
        for raw, expected in cases:
            got = py_parse(raw)
            self.assertIsNotNone(got, f"Python failed to parse {raw!r}")
            self.assertAlmostEqual(got, expected, places=4, msg=f"Python mismatch for {raw!r}")

        # Verify JS numVal() matches 1:1 via node
        js_src = (ROOT / "backend/assets/echarts/lytrize_live_filter.js").read_text(encoding="utf-8")
        start = js_src.index("function numVal(v)")
        end = js_src.index("function normStr(v)")
        fn_code = js_src[start:end]
        node_script = fn_code + "\nconsole.log(JSON.stringify(" + json.dumps([c[0] for c in cases]) + ".map(numVal)));"
        res = subprocess.run(["node", "-e", node_script], capture_output=True, text=True, check=True)
        js_vals = json.loads(res.stdout.strip())
        for (raw, expected), got in zip(cases, js_vals):
            self.assertIsNotNone(got, f"JS failed to parse {raw!r}")
            self.assertAlmostEqual(got, expected, places=4, msg=f"JS mismatch for {raw!r}")

    def test_dc12_multiseries_downsampling_preserves_series1_spike(self):
        import sys
        sys.path.insert(0, str(ROOT / "backend"))
        from services.downsampling import downsample_chart_model

        n = 500
        s0 = [10.0] * n
        s1 = [1.0] * n
        s1[250] = 9999.0
        model = {
            "chart_type": "line",
            "data": {
                "x": list(range(n)),
                "series": [
                    {"id": "a", "name": "A", "values": s0},
                    {"id": "b", "name": "B", "values": s1},
                ],
            },
            "display": {},
        }
        out = downsample_chart_model(model, max_points=60)
        vals1 = out["data"]["series"][1]["values"]
        self.assertIn(9999.0, vals1)
        self.assertEqual(out["display"]["downsampled_from"], n)

    def test_dc28_slicer_preserves_empty_and_whitespace_values(self):
        ss = (ROOT / "backend/services/slicer_service.py").read_text(encoding="utf-8")
        self.assertIn("DC-28: Preserve explicit empty strings", ss)
        self.assertIn('spec["values"] = [str(p) for p in picked if p is not None]', ss)

    def test_dc02_story_dynamic_nan_and_empty_missing_contract(self):
        import sys
        sys.path.insert(0, str(ROOT / "backend"))
        from services.story_dynamic_service import _compute_agg

        vals = [1.0, float("nan"), None, "", "A", "a"]
        self.assertEqual(_compute_agg("count", vals), 3.0)
        self.assertEqual(_compute_agg("nunique", vals), 3.0)

    def test_dc07_detect_leading_zero_columns(self):
        import sys
        sys.path.insert(0, str(ROOT / "backend"))
        from services.polars_engine import _detect_leading_zero_columns

        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as tf:
            tf.write("zip,amount,sku\n02134,100,00501\n10001,200,99999\n")
            tmp_path = Path(tf.name)
        try:
            cols = _detect_leading_zero_columns(tmp_path)
            self.assertEqual(cols, ["sku", "zip"])
        finally:
            os.unlink(tmp_path)

    def test_dc10_js_eval_pure_arith_and_div_by_zero(self):
        js_src = (ROOT / "backend/assets/echarts/lytrize_live_filter.js").read_text(encoding="utf-8")
        start = js_src.index("function _evalPureArith(expr)")
        end = js_src.index("function kpiMain(")
        fn_code = js_src[start:end]
        script = fn_code + "\nconsole.log(JSON.stringify([_evalPureArith('(100 / 4) * 2'), _evalPureArith('10 / 0')]));"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(res.stdout.strip())
        self.assertEqual(out[0], 50)
        self.assertIsNone(out[1])

    def test_dc17_js_parse_date_utc_dayfirst(self):
        js_src = (ROOT / "backend/assets/echarts/lytrize_live_filter.js").read_text(encoding="utf-8")
        start = js_src.index("function _parseDateUtcMs(raw, dayfirst)")
        end = js_src.index("function parseDateColumn(")
        fn_code = js_src[start:end]
        script = fn_code + "\nconsole.log(JSON.stringify([new Date(_parseDateUtcMs('05/03/2024', true)).toISOString(), new Date(_parseDateUtcMs('25/03/2024', false)).toISOString()]));"
        res = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(res.stdout.strip())
        self.assertEqual(out[0], "2024-03-05T00:00:00.000Z")
        self.assertEqual(out[1], "2024-03-25T00:00:00.000Z")

    def test_dc_contracts_present_in_source(self):
        rm = (ROOT / "backend/services/relationship_model.py").read_text(encoding="utf-8")
        self.assertIn("_is_non_additive", rm)
        self.assertIn("_base_non_unique", rm)

        pcs = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn("DC-06: Drop pairwise nulls BEFORE ranking", pcs)
        self.assertIn("DC-19: Divide outlier % by finite valid", pcs)

        dc = (ROOT / "backend/services/dataset_composer.py").read_text(encoding="utf-8")
        self.assertIn("DC-26: Pairing Int64/UInt64 with Float64", dc)
        self.assertIn("1:N fan-out possible with dedupe_dim=False", dc)

        js = (ROOT / "backend/assets/echarts/lytrize_live_filter.js").read_text(encoding="utf-8")
        for marker in ["DC-06:", "DC-18:", "DC-19:", "DC-20:", "DC-23:", "_winning_category"]:
            self.assertIn(marker, js)

    def test_qt09_qt10_and_doc_website_fixes(self):
        dp = (ROOT / "desktop/pages/dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("_schedule_async_slicer_bounds", dp)
        self.assertIn("_schedule_async_row_count", dp)

        sb = (ROOT / "desktop/session_bridge.py").read_text(encoding="utf-8")
        self.assertIn("QT-10:", sb)

        fmg = (ROOT / "docs/FORMULA_AND_METRICS_GUIDE.md").read_text(encoding="utf-8")
        self.assertIn("Alias for `COALESCE(expr, fallback)`", fmg)

        dg = (ROOT / "docs/DEVELOPER_GUIDE.md").read_text(encoding="utf-8")
        self.assertIn("14 entries; parser rewrites `IFERROR` -> `COALESCE`", dg)
        self.assertIn("optional-Qt", dg)

        dh = (ROOT / "docs/website/developer-guide.html").read_text(encoding="utf-8")
        self.assertIn("desktop/pages/profile_page.py", dh)
        self.assertIn("sync_engine.py", dh)

        mb = (ROOT / "docs/MAP_BOUNDARIES.md").read_text(encoding="utf-8")
        for asset in ("admin1-50m.geojson", "countries-110m.geojson", "cities_gazetteer.json"):
            self.assertIn(asset, mb)

        pc = (ROOT / ".agent-skills/PROJECT_CONTEXT.md").read_text(encoding="utf-8")
        self.assertNotIn("backend/charts/", pc)
        self.assertNotIn("`packaging/`", pc)
        self.assertIn("Guarded Optional-Qt", pc)

        ljs = (ROOT / "docs/website/assets/js/layout.js").read_text(encoding="utf-8")
        self.assertIn("escHtml(cfg.name)", ljs)
        mjs = (ROOT / "docs/website/assets/js/main.js").read_text(encoding="utf-8")
        self.assertNotIn('onclick="event.stopPropagation()"', mjs)
        self.assertIn("heroCaption.textContent =", mjs)


if __name__ == "__main__":
    unittest.main()
