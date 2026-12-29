"""Round 208 behavioral regression tests: Sunburst inner radius, Funnel inline
Segments tooltip & smooth color spread, Calendar Heatmap title gap, and Pace /
Waffle Value size & color typography wiring."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"


def _run_node(js_body: str) -> dict:
    script = (
        f"const fs = require('fs');\n"
        f"global.window = global;\n"
        f"eval(fs.readFileSync({json.dumps(str(ADAPTER))}, 'utf8'));\n"
        f"const adapter = window.LytrizeEChartsAdapter;\n"
        + js_body
    )
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout.strip())


class TestVisualLabPolishR208(unittest.TestCase):
    def test_sunburst_inner_radius_opens_hole_and_clamps_safely(self) -> None:
        out = _run_node(r"""
const base = {
  schema_version: 1, kind: 'chart', chart_type: 'sunburst',
  title: 'Avg(max_temp_c): city / country',
  data: {
    tree: [{name: 'All', value: 100, children: [
      {name: 'Italy', value: 40, children: [{name: 'Rome', value: 40}]},
      {name: 'Spain', value: 60, children: [{name: 'Madrid', value: 60}]}
    ]}]
  },
  display: {theme_mode: 'light', sunburst_inner_radius: 25}
};
const opt25 = adapter.buildOption(base, 640, 420);
const opt0 = adapter.buildOption(Object.assign({}, base, {display: {theme_mode: 'light', sunburst_inner_radius: 0}}), 640, 420);
const opt70Compact = adapter.buildOption(Object.assign({}, base, {display: {theme_mode: 'light', sunburst_inner_radius: 70}}), 200, 160);
console.log(JSON.stringify({
  r25: opt25.series[0].radius,
  lvl1_25: opt25.series[0].levels[1],
  r0: opt0.series[0].radius,
  lvl1_0_label_show: opt0.series[0].levels[1].label && opt0.series[0].levels[1].label.show,
  r70_compact: opt70Compact.series[0].radius,
}));
""")
        self.assertEqual(out["r25"][0], "25%")
        self.assertEqual(out["lvl1_25"]["r0"], "25%")
        self.assertEqual(out["lvl1_25"]["r"], "25%")
        self.assertFalse(out["lvl1_25"]["label"]["show"])
        self.assertEqual(out["r0"][0], "0%")
        self.assertIsNone(out.get("lvl1_0_label_show"))
        inner_c = float(out["r70_compact"][0].rstrip("%"))
        outer_c = float(out["r70_compact"][1].rstrip("%"))
        self.assertLessEqual(inner_c, outer_c - 12.0 + 1e-6)

    def test_funnel_inline_single_segment_and_smooth_color_spread(self) -> None:
        out = _run_node(r"""
const stages = [];
for (let i = 0; i < 18; i++) {
  stages.push({
    name: 'City ' + (i + 1),
    value: 20000 - i * 800,
    segments: i === 0 ? {Portugal: 16140} : {A: 500, B: 300}
  });
}
const pal = ['#14532d', '#166534', '#15803d', '#22c55e', '#86efac', '#dcfce7'];
const optAuto = adapter.buildOption({
  schema_version: 1, kind: 'chart', chart_type: 'funnel',
  title: 'Funnel: Sum(max_temp_c) by city',
  data: {funnel_stages: stages},
  display: {theme_mode: 'light', palette: pal, color_spread: 'auto'}
}, 720, 460);
const optCycle = adapter.buildOption({
  schema_version: 1, kind: 'chart', chart_type: 'funnel',
  title: 'Funnel: Sum(max_temp_c) by city',
  data: {funnel_stages: stages},
  display: {theme_mode: 'light', palette: pal, color_spread: 'cycle'}
}, 720, 460);
const tip1 = optAuto.tooltip.formatter({data: optAuto.series[0].data[0]});
const tip2 = optAuto.tooltip.formatter({data: optAuto.series[0].data[1]});
const autoColors = optAuto.series[0].data.map(d => d.itemStyle.color);
const cycleColors = optCycle.series[0].data.map(d => d.itemStyle.color);
console.log(JSON.stringify({
  tip1,
  tip2,
  uniqueAuto: new Set(autoColors).size,
  uniqueCycle: new Set(cycleColors).size,
  firstAuto: autoColors[0],
  lastAuto: autoColors[autoColors.length - 1]
}));
""")
        self.assertIn("Segments:</span> Portugal: 16.14K", out["tip1"])
        self.assertNotIn("Segments:</span><br/>", out["tip1"])
        self.assertIn("Segments:</span><br/>&nbsp;&nbsp;A:", out["tip2"])
        self.assertEqual(out["uniqueAuto"], 18)
        self.assertEqual(out["uniqueCycle"], 6)
        self.assertEqual(out["firstAuto"], "#14532d")
        self.assertEqual(out["lastAuto"], "#dcfce7")

    def test_calendar_heatmap_reserves_month_label_gap_below_title(self) -> None:
        out = _run_node(r"""
const opt = adapter.buildOption({
  schema_version: 1, kind: 'chart', chart_type: 'calendar_heatmap',
  title: 'Daily Avg(max_temp_c) (date)',
  data: {calendar: {range: ['2025-01-01', '2026-12-09'], values: [['2025-01-01', 10], ['2025-06-01', 27]]}},
  display: {theme_mode: 'light', show_colorbar: true, colorbar_position: 'bottom'},
  recipe: {typography: {header_size: 20, value_label_size: 12}}
}, 900, 380);
console.log(JSON.stringify({
  calTop: opt.calendar.top,
  calBottom: opt.calendar.bottom
}));
""")
        self.assertGreaterEqual(out["calTop"], 58)
        self.assertGreaterEqual(out["calBottom"], 40)

    def test_pace_and_waffle_respect_value_size_and_color(self) -> None:
        out = _run_node(r"""
const paceOpt = adapter.buildOption({
  schema_version: 1, kind: 'chart', chart_type: 'pace_chart',
  title: 'Pace',
  data: {pace_items: [{name: 'North', actual: 85, goal: 100, actual_pct: 85, expected_pct: 75}]},
  display: {theme_mode: 'light', labels: {show: true, font_size: 11}},
  recipe: {typography: {value_label_size: 16, value_label_size_explicit: true, value_label_color: '#1d4ed8'}}
}, 640, 360);
const waffleOpt = adapter.buildOption({
  schema_version: 1, kind: 'chart', chart_type: 'waffle_chart',
  title: 'Parliament',
  data: {
    waffle_groups: [{name: 'A', count: 60, value: 60, pct: 60, points: [[0, 0.5]]}],
    waffle_meta: {layout: 'parliament', total_dots: 100, total_value: 100, metric_name: 'Seats'}
  },
  display: {theme_mode: 'light'},
  recipe: {typography: {value_label_size: 20, value_label_size_explicit: true, value_label_color: '#dc2626'}}
}, 640, 360);
const centerGraphic = (waffleOpt.graphic || []).find(g => g.id === 'ly-waffle-center');
console.log(JSON.stringify({
  paceFontSize: paceOpt.series[0].label.fontSize,
  paceColor: paceOpt.series[0].label.color,
  waffleFont: centerGraphic && centerGraphic.style.font,
  waffleFill: centerGraphic && centerGraphic.style.fill
}));
""")
        self.assertEqual(out["paceFontSize"], 16)
        self.assertEqual(out["paceColor"], "#1d4ed8")
        self.assertIn("20px", out["waffleFont"])
        self.assertEqual(out["waffleFill"], "#dc2626")

    def test_webview_struct_sig_and_settings_titles(self) -> None:
        wv = (ROOT / "desktop/widgets/echarts_web_view.py").read_text(encoding="utf-8")
        self.assertIn("d.sunburst_inner_radius||0", wv)
        self.assertIn("d.sunburst_sort||''", wv)
        self.assertIn("d.color_spread||''", wv)

        adv = (ROOT / "desktop/widgets/analysis_settings/advanced.py").read_text(encoding="utf-8")
        for title in ("Node labels", "Slice labels", "Calendar labels", "Stage labels", "Center total", "Gauge value"):
            self.assertIn(f'_value_section_title = "{title}"', adv)
        self.assertIn('"color_spread"', adv)

        pcs = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn('"color_spread":', pcs)


if __name__ == "__main__":
    unittest.main()
