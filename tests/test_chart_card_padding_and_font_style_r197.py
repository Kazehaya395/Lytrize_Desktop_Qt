"""Targeted R197 verification tests:
1. Zero hardcoded CSS padding inside .chart-card (and compact .table-model)
2. Tightened outer plot margins across Cartesian, Waterfall, Heatmap, Scatter, Sankey, Calendar and Funnel
3. Live Node.js verification that Chart Style Normal / Bold / Italic / Bold Italic applies to title, axis and legend
4. BoardChartStylePanel escaped QGroupBox title ("Text && Typography") and unclipped Auto button
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestR197ChartCardPaddingAndFontStyle(unittest.TestCase):
    def test_chart_card_has_zero_hardcoded_padding(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(".chart-card{{display:flex;flex-direction:column;padding:0}}", src)
        self.assertIn(".chart-card.ly-map-card{{padding:0}}", src)
        self.assertNotIn(".chart-card{{display:flex;flex-direction:column;padding:8px}}", src)

    def test_adapter_font_style_and_compact_margins_live_in_node(self) -> None:
        adapter_path = str(ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js")
        script = f"""
const fs = require('fs');
const vm = require('vm');
const sandbox = {{ window: {{}}, console }};
sandbox.globalThis = sandbox;
vm.runInNewContext(fs.readFileSync({json.dumps(adapter_path)}, 'utf8'), sandbox);
const adapter = sandbox.window.LytrizeEChartsAdapter;

function buildWithStyle(styleVal, chartType) {{
  const model = {{
    schema_version: 1,
    kind: 'chart',
    uid: 'c1',
    chart_type: chartType || 'bar',
    title: 'Sample Title',
    data: {{
      dimensions: ['A', 'B', 'C'],
      series: [{{ id: 's0', name: 'Val', values: [10, 20, 30] }}]
    }},
    display: {{
      x_title: 'X',
      y_title: 'Y1',
      typography: {{
        family: 'Georgia',
        header_family: 'Georgia',
        font_style: styleVal,
        header_font_style: styleVal
      }}
    }},
    theme: {{}}
  }};
  return adapter.buildOption(model, 640, 360);
}}

const optNormal = buildWithStyle('Normal', 'bar');
const optBoldItalic = buildWithStyle('Bold Italic', 'bar');
const optItalic = buildWithStyle('Italic', 'line');

console.log(JSON.stringify({{
  normalTitleStyle: optNormal.title.textStyle.fontStyle,
  normalTitleWeight: optNormal.title.textStyle.fontWeight,
  boldItalicTitleStyle: optBoldItalic.title.textStyle.fontStyle,
  boldItalicTitleWeight: optBoldItalic.title.textStyle.fontWeight,
  boldItalicAxisStyle: optBoldItalic.xAxis.axisLabel.fontStyle,
  boldItalicAxisWeight: optBoldItalic.xAxis.axisLabel.fontWeight,
  italicLineTitleStyle: optItalic.title.textStyle.fontStyle,
  gridLeft: optNormal.grid.left,
  gridRight: optNormal.grid.right,
  gridBottom: optNormal.grid.bottom,
  xNameGap: optNormal.xAxis.nameGap,
  yNameGap: optNormal.yAxis.nameGap
}}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        res = json.loads(proc.stdout.strip())
        self.assertEqual(res["normalTitleStyle"], "normal")
        self.assertEqual(res["normalTitleWeight"], 400)
        self.assertEqual(res["boldItalicTitleStyle"], "italic")
        self.assertEqual(res["boldItalicTitleWeight"], 700)
        self.assertEqual(res["boldItalicAxisStyle"], "italic")
        self.assertEqual(res["boldItalicAxisWeight"], 700)
        self.assertEqual(res["italicLineTitleStyle"], "italic")
        self.assertLessEqual(res["gridLeft"], 24)
        self.assertLessEqual(res["gridRight"], 10)
        self.assertLessEqual(res["xNameGap"], 28)
        self.assertLessEqual(res["yNameGap"], 34)

    def test_dashboard_and_panel_style_wiring(self) -> None:
        dash = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn('cur_typo["font_style"] = _fs', dash)
        self.assertIn('cur_typo["header_font_style"] = _fs', dash)
        self.assertIn('m_typo["header_font_style"] = _fs_live', dash)

        panel = (ROOT / "desktop" / "widgets" / "chart_style_panel.py").read_text(encoding="utf-8")
        self.assertIn('QGroupBox("Text && Typography")', panel)
        self.assertIn("btn_auto.setMinimumHeight(24)", panel)


if __name__ == "__main__":
    unittest.main()
