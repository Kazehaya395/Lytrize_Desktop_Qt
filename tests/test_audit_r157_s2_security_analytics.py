"""Round 157 regression tests: CSS color validation in echarts_export, JS aggr()
NaN/Infinity handling, Polars n_unique() NaN/null exclusion, ContextVar thread-safe
KPI unit formatting, structured has_other dual-metric tail, and lazy/streaming collect.
"""

from __future__ import annotations

import ast
import subprocess
import sys
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestAuditR157S2SecurityAnalytics(unittest.TestCase):
    """Verify every S2 security and analytics fix in Round 157."""

    def test_s2_safe_css_color_blocks_css_injection(self) -> None:
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        ns: dict = {"re": __import__("re")}
        selected = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "_SAFE_CSS_COLOR_RE":
                        selected.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name == "_safe_css_color":
                selected.append(node)
        mod = ast.Module(body=selected, type_ignores=[])
        ast.fix_missing_locations(mod)
        exec(compile(mod, "safe_css_color_r157", "exec"), ns)
        safe_css_color = ns["_safe_css_color"]

        self.assertEqual(safe_css_color("#2563eb"), "#2563eb")
        self.assertEqual(safe_css_color("rgba(37, 99, 235, 0.25)"), "rgba(37, 99, 235, 0.25)")
        self.assertEqual(safe_css_color("transparent"), "transparent")
        # CSS injection attempts must be rejected
        self.assertEqual(safe_css_color("red; background:url(javascript:alert(1))"), "")
        self.assertEqual(safe_css_color("#fff} body{display:none"), "")
        self.assertEqual(safe_css_color("expression(alert(1))"), "")
        self.assertIn('_safe_css_color(ptheme.get("ex_accent")', src)
        self.assertIn('_safe_css_color(ptheme.get("ex_tab_text")', src)

    def test_s2_js_aggr_ignores_nan_and_infinity(self) -> None:
        js_path = ROOT / "backend/assets/echarts/lytrize_live_filter.js"
        script = f"""
const fs = require('fs');
const src = fs.readFileSync({str(js_path)!r}, 'utf8');
const fnStart = src.indexOf('function isMissing(v)');
const fnEnd = src.indexOf('function sortP(');
if (fnStart < 0 || fnEnd < 0) throw new Error('aggr slice not found');
function strVal(v) {{ return (v === null || v === undefined || (typeof v === 'number' && !isFinite(v))) ? '' : String(v); }}
function numVal(v) {{ const n = Number(v); return isFinite(n) ? n : null; }}
eval(src.slice(fnStart, fnEnd));
const payload = {{
  columns: ['cat', 'val'],
  rows: [
    ['A', 'A', 'A', 'A', NaN, Infinity],
    [10, NaN, Infinity, 20, 5, 6]
  ]
}};
const idx = [0, 1, 2, 3, 4, 5];
const countRes = aggr(payload, idx, 'cat', 'val', 'count');
const nuniqRes = aggr(payload, idx, 'cat', 'val', 'nunique');
console.log(JSON.stringify({{ countRes, nuniqRes }}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True,
            text=True,
            check=True,
        )
        import json
        out = json.loads(proc.stdout.strip())
        # NaN and Infinity categories are dropped; only 'A' remains with 2 finite metric values (10, 20)
        self.assertEqual(out["countRes"], [["A", 2]])
        self.assertEqual(out["nuniqRes"], [["A", 2]])

    def test_s2_kpi_current_unit_uses_thread_safe_contextvar(self) -> None:
        src = (ROOT / "backend/services/kpi_service.py").read_text(encoding="utf-8")
        self.assertIn("from contextvars import ContextVar", src)
        self.assertIn('_CURRENT_UNIT: ContextVar[str] = ContextVar("kpi_current_unit", default="auto")', src)
        self.assertIn("_CURRENT_UNIT.get()", src)
        self.assertIn("_CURRENT_UNIT.reset(", src)
        self.assertNotIn("global _CURRENT_UNIT", src)

    def test_s2_nunique_excludes_nan_and_null_in_python(self) -> None:
        kpi_src = (ROOT / "backend/services/kpi_service.py").read_text(encoding="utf-8")
        chart_src = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")

        kpi_tree = ast.parse(kpi_src)
        kpi_nu = next(
            ast.get_source_segment(kpi_src, n) or ""
            for n in kpi_tree.body
            if isinstance(n, ast.FunctionDef) and n.name == "_kpi_nunique"
        )
        self.assertIn("fill_nan(None)", kpi_nu)
        self.assertIn("drop_nulls().n_unique()", kpi_nu)

        chart_tree = ast.parse(chart_src)
        adv_agg = next(
            ast.get_source_segment(chart_src, n) or ""
            for n in chart_tree.body
            if isinstance(n, ast.FunctionDef) and n.name == "_resolve_adv_agg"
        )
        self.assertIn("fill_nan(None)", adv_agg)
        self.assertIn("drop_nulls().n_unique()", adv_agg)

    def test_s2_structured_has_other_flag_and_dual_metric_tail(self) -> None:
        pe_src = (ROOT / "backend/services/polars_engine.py").read_text(encoding="utf-8")
        cs_src = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn('"has_other": has_other', pe_src)
        self.assertIn('model.get("data", {}).get("has_other")', cs_src)
        self.assertIn("secondary_values[other_label] = tail_val", cs_src)
        self.assertNotIn('"Other (" in str(values[-1][0])', cs_src)

    def test_s2_lazy_multihop_join_and_streaming_coerce(self) -> None:
        rm_src = (ROOT / "backend/services/relationship_model.py").read_text(encoding="utf-8")
        dt_src = (ROOT / "backend/services/derived_table_service.py").read_text(encoding="utf-8")
        self.assertIn("prev_schema = prev_lf.collect_schema()", rm_src)
        self.assertNotIn("work_df = work.collect()\n            prev_df = prev_lf.collect()", rm_src)
        self.assertIn('frame.collect(engine="streaming")', dt_src)


if __name__ == "__main__":
    unittest.main()
