"""R290 Wave 1 behavioral tests for confirmed S1/S2 production audit blockers.

Covers:
- AUD-01: JS live-filter UTC date parsing (no US->DMY flip, no Feb-31 rollover,
          strided full-column dayfirst detection and cache key isolation)
- AUD-02: Story dynamic _compute_rank ignores float NaN group keys
- AUD-03: CSV formula sanitization handles leading whitespace/newlines and column headers
- AUD-05: Safe liveness guards around .isRunning() in CloudImportDialog & CombineDatasetsDialog
- AUD-06: UploadPage.cancel_workers retires self._retiring_workers from stop_cloud_sync()
- SEC-05: Inline JS safeCssUrl rejects CSS injection & double-slash lytrize-asset URIs
"""
from __future__ import annotations

import ast
import json
import math
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def _extract_upload_csv_helpers():
    src = (ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
    tree = ast.parse(src, filename="upload_page.py")
    nodes = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            if any(isinstance(t, ast.Name) and t.id == "_CSV_FORMULA_PREFIXES" for t in node.targets):
                nodes.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in ("_neutralize_csv_cell", "_sanitize_df_for_csv"):
            nodes.append(node)
    import logging
    ns = {"Any": object, "log": logging.getLogger("test_r290")}
    exec(compile(ast.Module(body=nodes, type_ignores=[]), "upload_page.py", "exec"), ns)
    return ns["_neutralize_csv_cell"], ns["_sanitize_df_for_csv"]


class TestR290Wave1AuditFixes(unittest.TestCase):
    def test_aud01_js_date_parsing_no_flip_no_rollover_strided_sample(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        js_path = ROOT / "backend" / "assets" / "echarts" / "lytrize_live_filter.js"
        script = f"""
const fs = require('fs');
const src = fs.readFileSync({json.dumps(str(js_path))}, 'utf8');
const patched = src.replace(
  /\\}}\\)\\([^)]+\\);\\s*$/,
  '\\nglobal.__parseDateUtcMs = _parseDateUtcMs; global.__parseDateColumn = parseDateColumn;\\n}})(typeof self !== "undefined" ? self : global);'
);
var window = global, self = global;
eval(patched);
const feb31 = global.__parseDateUtcMs('02/31/2026', false);
const apr31 = global.__parseDateUtcMs('31/04/2026', true);
const validDmy = global.__parseDateUtcMs('15/03/2026', true);
const col = Array.from({{length: 600}}, () => '01/03/2026').concat(['15/03/2026']);
const cache = {{store: {{}}}};
const outAuto = global.__parseDateColumn(cache, 'd', col, col.length, undefined);
const outExplicitFalse = global.__parseDateColumn(cache, 'd', col, col.length, false);
console.log(JSON.stringify({{
  feb31IsNaN: Number.isNaN(feb31),
  apr31IsNaN: Number.isNaN(apr31),
  validDmyIso: new Date(validDmy).toISOString(),
  autoRow0Iso: new Date(outAuto[0]).toISOString(),
  explicitFalseRow0Iso: new Date(outExplicitFalse[0]).toISOString(),
}}));
"""
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout.strip())
        self.assertTrue(res["feb31IsNaN"], "Impossible calendar date 02/31/2026 must return NaN instead of rolling over")
        self.assertTrue(res["apr31IsNaN"], "Impossible calendar date 31/04/2026 must return NaN instead of rolling over")
        self.assertEqual(res["validDmyIso"], "2026-03-15T00:00:00.000Z")
        self.assertEqual(res["autoRow0Iso"], "2026-03-01T00:00:00.000Z", "Strided sampling must detect DMY signal at row 600")
        self.assertEqual(res["explicitFalseRow0Iso"], "2026-01-03T00:00:00.000Z", "Explicit dayfirst=false must not hit undefined cache entry")

    def test_aud02_story_dynamic_rank_ignores_nan_group(self) -> None:
        from services.story_dynamic_service import _compute_rank

        rows = [
            {"region": float("nan"), "sales": 9999.0},
            {"region": "East", "sales": 100.0},
            {"region": "West", "sales": 250.0},
        ]
        top_k, top_v = _compute_rank("region", "sales", "sum", is_top=True, rows=rows)
        self.assertEqual((top_k, top_v), ("West", 250.0))

    def test_aud03_csv_formula_neutralization_whitespace_newline_and_headers(self) -> None:
        import pandas as pd

        neutralize, sanitize_df = _extract_upload_csv_helpers()
        self.assertEqual(neutralize(" =cmd|'/C calc'!A0"), "' =cmd|'/C calc'!A0")
        self.assertEqual(neutralize("\n=1+1"), "'\n=1+1")
        self.assertEqual(neutralize("  +SUM(A1:A2)"), "'  +SUM(A1:A2)")
        self.assertEqual(neutralize("-42.5"), "-42.5")
        self.assertEqual(neutralize("normal"), "normal")

        df = pd.DataFrame({"=BAD_HDR": [" =1+1", "ok"], "Safe": ["\n@cmd", "-12.5"]})
        out = sanitize_df(df)
        self.assertEqual(list(out.columns), ["'=BAD_HDR", "Safe"])
        self.assertEqual(out["'=BAD_HDR"].tolist(), ["' =1+1", "ok"])
        self.assertEqual(out["Safe"].tolist(), ["'\n@cmd", "-12.5"])

    def test_aud05_dialog_isrunning_guards(self) -> None:
        for rel, method_name in (
            ("desktop/widgets/cloud_import_dialog.py", "_on_cancel"),
            ("desktop/widgets/combine_dialog.py", "_on_add_database_source"),
            ("desktop/widgets/combine_dialog.py", "_start_model_table_load"),
        ):
            src = (ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            fn_node = next(
                (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == method_name),
                None,
            )
            self.assertIsNotNone(fn_node, f"Missing {method_name} in {rel}")
            seg = ast.get_source_segment(src, fn_node) or ""
            # Must either guard with RuntimeError / shiboken6.isValid or delegate to worker_is_running
            has_guard = (
                "RuntimeError" in seg
                or "isValid" in seg
                or "worker_is_running" in seg
            )
            self.assertTrue(has_guard, f"{rel}:{method_name} has unguarded .isRunning()")

    def test_aud06_upload_page_cancel_workers_retires_retiring_workers(self) -> None:
        src = (ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src, filename="upload_page.py")
        fn_node = next(
            (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "cancel_workers"),
            None,
        )
        self.assertIsNotNone(fn_node)
        seg = ast.get_source_segment(src, fn_node) or ""
        self.assertIn("_retiring_workers", seg)

    def test_sec05_js_safe_css_url_blocks_css_injection(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        py_src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        # Extract the inline JS safeCssUrl definition from echarts_export.py
        marker = "function safeCssUrl(u){"
        idx = py_src.find(marker)
        self.assertGreater(idx, 0, "safeCssUrl not found in echarts_export.py")
        line_end = py_src.find("\n", idx)
        raw_js_line = py_src[idx:line_end].strip()
        # Unescape Python string double-backslashes to match runtime JS emitted in HTML
        js_fn = raw_js_line.replace("\\\\", "\\")
        script = f"""
{js_fn}
console.log(JSON.stringify({{
  validAsset: safeCssUrl("lytrize-asset://abc_123/img.png"),
  validData: safeCssUrl("data:image/png;base64,iVBORw0KGgo="),
  braceInject: safeCssUrl("lytrize-asset://a }} body{{color:red}}"),
  doubleSlash: safeCssUrl("lytrize-asset:////evil.com/x.png"),
  dotDot: safeCssUrl("lytrize-asset://../secret.png"),
}}));
"""
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["validAsset"], 'url("lytrize-asset://abc_123/img.png")')
        self.assertTrue(res["validData"].startswith('url("data:image/png;base64,'))
        self.assertEqual(res["braceInject"], "none")
        self.assertEqual(res["doubleSlash"], "none")
        self.assertEqual(res["dotDot"], "none")


if __name__ == "__main__":
    unittest.main()
