"""Regression tests for R199:
1. Safe chart-card UID lookup (fixes CSS SyntaxError on digit-prefixed UUIDs)
   and immediate forceFresh=true repaint on Chart Style Text & Typography edits.
2. Live __lytrizeApplyModel keeps models[key] in sync so redraws never revert.
3. Analysis Background first-try repaint (lytrize-asset:// live externalization,
   ::before reflow invalidation, stretch fit mapping, BoardHistory undo).
4. Default chart title alignment set to 'center' across all chart builders,
   adapter, table view and Visual Lab Typography picker.
"""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR199ChartStyleAndBackground(unittest.TestCase):
    def test_dashboard_safe_uid_selector_and_force_fresh(self) -> None:
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertNotIn("querySelector('.chart-card[data-uid='+", src)
        self.assertIn("document.querySelectorAll('.chart-card[data-uid]')", src)
        self.assertIn("window.__lytrizeApplyModel(k,{m_json},true)", src)

    def test_dashboard_live_bg_externalization_and_undo(self) -> None:
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("get_media_asset_store().store_data_uri", src)
        self.assertIn('self._record_board_undo("Set chart background image"', src)
        self.assertIn('self._record_board_undo("Clear chart background image"', src)
        self.assertIn('self._record_board_undo("Chart background appearance"', src)

    def test_chart_style_panel_escapes_reset_ampersand(self) -> None:
        src = (ROOT / "desktop" / "widgets" / "chart_style_panel.py").read_text(encoding="utf-8")
        self.assertIn('"Reset to board && Visual Lab defaults"', src)
        self.assertNotIn('"Reset to board & Visual Lab defaults"', src)

    def test_echarts_export_apply_model_sync_and_bg_repaint(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        idx_am = src.find("window.__lytrizeApplyModel=function(key,model,forceFresh){")
        self.assertGreater(idx_am, 0)
        self.assertIn("models[key]=model;", src[idx_am:idx_am + 220])
        self.assertIn("el.style.setProperty('--tile-image','none');void el.offsetWidth;el.style.setProperty('--tile-image',cssUrl);", src)
        self.assertIn("oFit==='stretch'?'100% 100%'", src)


class TestR199DefaultCenterTitleAlign(unittest.TestCase):
    def test_adapter_defaults_title_left_to_center_live_in_node(self) -> None:
        adapter_js = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
        script = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, parseFloat, parseInt, isNaN, isFinite, Set, Map, Intl }};
ctx.window = ctx;
ctx.globalThis = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync({json.dumps(str(adapter_js))}, 'utf8'), ctx);
const A = ctx.LytrizeEChartsAdapter;
const mDefault = {{
  schema_version: 1, kind: 'chart', uid: 'c1', chart_type: 'bar',
  title: 'Mean max_temp_c by city',
  data: {{ dimensions: ['Rome', 'Athens'], series: [{{ id: 's0', name: 'temp', values: [23, 22] }}] }},
  display: {{}},
  theme: {{ mode: 'light' }},
}};
const mLeft = JSON.parse(JSON.stringify(mDefault));
mLeft.display = {{ title_align: 'left' }};
const oDef = A.buildOption(mDefault, 600, 360);
const oLeft = A.buildOption(mLeft, 600, 360);
console.log(JSON.stringify({{
  defaultLeft: oDef.title && oDef.title.left,
  explicitLeft: oLeft.title && oLeft.title.left,
}}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            capture_output=True, text=True, check=True,
        )
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["defaultLeft"], "center")
        self.assertEqual(res["explicitLeft"], "left")

    def test_python_defaults_are_center(self) -> None:
        cd = (ROOT / "backend" / "chart_display.py").read_text(encoding="utf-8")
        self.assertIn('"title_align": "center"', cd)
        pcs = (ROOT / "backend" / "services" / "polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn('def _header_align(value, default="center"):', pcs)
        ee = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn('display.get("title_align", "center")', ee)
        ntv = (ROOT / "desktop" / "widgets" / "native_table_view.py").read_text(encoding="utf-8")
        self.assertIn('display.get("title_align", "center")', ntv)
        st = (ROOT / "desktop" / "widgets" / "analysis_settings" / "statistical.py").read_text(encoding="utf-8")
        self.assertIn('self._typo_opts.get("header_align", "center")', st)
        self.assertIn("self._typo_opts.get('header_align', 'center')", st)


if __name__ == "__main__":
    unittest.main()
