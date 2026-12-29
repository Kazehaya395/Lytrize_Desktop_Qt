"""Round 181 regression tests for Audit Batch 2 (S2 stability, tooltips and threading)."""

from __future__ import annotations

import ast
import importlib
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


class TestAuditBatch2S2R181(unittest.TestCase):
    def test_f11_story_card_tooltip_calls_build_option_and_adapter_exposes_it(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertNotIn("LytrizeEChartsAdapter.toOption", src)
        self.assertIn("LytrizeEChartsAdapter.buildOption(model", src)

        adapter_path = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
        node_script = (
            "const fs = require('fs');"
            "global.window = global;"
            "global.document = { createElement: () => ({ getContext: () => null }) };"
            f"eval(fs.readFileSync({json.dumps(str(adapter_path))}, 'utf8'));"
            "const a = global.window.LytrizeEChartsAdapter;"
            "const out = {"
            "  hasBuildOption: typeof a.buildOption === 'function',"
            "  hasToOption: typeof a.toOption === 'function',"
            "  opt: a.buildOption({schema_version:1, kind:'chart', chart_type:'categorical', title:'T', data:{dimensions:['x'], series:[{name:'v', type:'bar', values:[['A',10],['B',20]]}]}}, 460, 300, null)"
            "};"
            "console.log(JSON.stringify({hasBuildOption: out.hasBuildOption, hasToOption: out.hasToOption, hasSeries: Array.isArray(out.opt && out.opt.series)}));"
        )
        proc = subprocess.run(
            ["node", "-e", node_script],
            capture_output=True,
            text=True,
            check=True,
        )
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload["hasBuildOption"])
        self.assertFalse(payload["hasToOption"])
        self.assertTrue(payload["hasSeries"])

    def test_f13_no_qthread_parent_self_in_target_pages(self) -> None:
        targets = [
            ROOT / "desktop" / "pages" / "dashboard_page.py",
            ROOT / "desktop" / "pages" / "excel_loader_panel.py",
            ROOT / "desktop" / "pages" / "profile_page.py",
            ROOT / "desktop" / "pages" / "upload_page.py",
        ]
        worker_names = {
            "ReportInputsWorker",
            "ReportPreviewWorker",
            "SlicerPushdownWorker",
            "ExportWorker",
            "_SessionAutoLoadWorker",
            "ExcelMergeWorker",
            "SessionRefreshLoadWorker",
            "SessionRefreshApplyWorker",
            "_ComposedCloudValidateWorker",
            "ImportWorker",
        }
        violations: list[str] = []
        for path in targets:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func_name = (
                    node.func.id
                    if isinstance(node.func, ast.Name)
                    else (node.func.attr if isinstance(node.func, ast.Attribute) else "")
                )
                if func_name not in worker_names:
                    continue
                for kw in node.keywords:
                    if kw.arg == "parent" and isinstance(kw.value, ast.Name) and kw.value.id == "self":
                        violations.append(f"{path.name}:{node.lineno} {func_name}(parent=self)")
                if func_name == "ImportWorker" and len(node.args) >= 2:
                    if isinstance(node.args[1], ast.Name) and node.args[1].id == "self":
                        violations.append(f"{path.name}:{node.lineno} ImportWorker(..., self)")
        self.assertEqual(violations, [])

    def test_f16_report_canvas_invalidate_active_digest(self) -> None:
        src = (ROOT / "desktop" / "widgets" / "report_canvas.py").read_text(encoding="utf-8")
        self.assertIn("def invalidate_active_digest(self)", src)
        self.assertIn('cur.last_html_digest = ""', src)
        self.assertIn('self._last_html_digest = ""', src)

    def test_f17_sync_engine_imports_headless_without_pyside6(self) -> None:
        mod = importlib.import_module("services.cloud_connectors.sync_engine")
        self.assertFalse(mod.should_notify_only(size_bytes=1024, row_count=100))
        self.assertTrue(mod.should_notify_only(size_bytes=mod.LARGE_FILE_BYTES + 1, row_count=0))
        self.assertTrue(mod.should_notify_only(size_bytes=0, row_count=mod.LARGE_ROW_COUNT + 1))
        backoff = mod.compute_backoff_seconds(60, 3, retry_after=120, jitter_ratio=0.0)
        self.assertGreaterEqual(backoff, 120)
        self.assertLessEqual(backoff, mod.MAX_BACKOFF_SECONDS)

    def test_f21_no_two_arg_qtimer_singleshot_in_desktop(self) -> None:
        violations: list[str] = []
        for path in sorted((ROOT / "desktop").rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "singleShot"
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "QTimer"
                ):
                    if len(node.args) == 2 and not node.keywords:
                        violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(violations, [])


if __name__ == "__main__":
    unittest.main()
