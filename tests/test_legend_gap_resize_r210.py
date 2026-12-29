"""Regression tests for R210: X-Y axis chart legend gap stays tight when resizing cards."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ADAPTER_JS = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"


def _run_node(script: str) -> dict:
    harness = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync({json.dumps(str(ADAPTER_JS))}, 'utf8');
const sandbox = {{ window: {{}}, console }};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const adapter = sandbox.window.LytrizeEChartsAdapter;
{script}
"""
    proc = subprocess.run(
        ["node", "-e", harness],
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    return json.loads(proc.stdout.strip().splitlines()[-1])


class TestLegendGapResizeR210(unittest.TestCase):
    def test_pace_chart_gap_does_not_inflate_on_narrow_cards(self) -> None:
        out = _run_node(r"""
const items = [];
const vals = [];
for (let i = 0; i < 18; i++) {
  items.push({name: 'City ' + (i + 1), actual: 20, goal: 25, actual_pct: 75, expected_pct: 74, status: 'On Pace'});
  vals.push(['City ' + (i + 1), 75]);
}
const model = {
  schema_version: 1,
  kind: 'chart',
  chart_type: 'pace_chart',
  title: 'Pace Chart: Avg(mean_temp_c) by city',
  data: {
    dimensions: ['city'],
    series: [{id: 'm', name: '% of Goal', type: 'bar', values: vals}],
    pace_items: items
  },
  display: {theme_mode: 'dark', legend: {show: true, position: 'top center'}}
};
const widths = [760, 500, 420, 340];
const res = {};
for (const w of widths) {
  const opt = adapter.buildOption(model, w, 360);
  res[w] = {
    gridTop: opt.grid.top,
    legH: opt.legend.height,
    legType: opt.legend.type
  };
}
console.log(JSON.stringify(res));
""")
        # At 760, 500 and 420 the 3 Pace legend items fit on 1 row -> gridTop stays tight (<= 66)
        self.assertLessEqual(out["760"]["gridTop"], 66)
        self.assertLessEqual(out["500"]["gridTop"], 66)
        self.assertLessEqual(out["420"]["gridTop"], 66)
        # Shrinking from 760 -> 420 -> 340 must NEVER widen the gap
        self.assertLessEqual(out["420"]["gridTop"], out["760"]["gridTop"])
        self.assertLessEqual(out["340"]["gridTop"], out["760"]["gridTop"])

    def test_single_series_line_and_scatter_do_not_count_data_points_as_legend(self) -> None:
        out = _run_node(r"""
const pts = [];
for (let i = 0; i < 120; i++) pts.push(['2026-01-' + (i + 1), i * 1.5]);
const lineModel = {
  schema_version: 1, kind: 'chart', chart_type: 'line_area',
  title: 'Revenue Trend',
  data: {categories: pts.map(p => p[0]), series: [{name: 'Revenue', type: 'line', values: pts.map(p => p[1])}]},
  display: {theme_mode: 'dark', legend: {show: true, position: 'top center'}}
};
const scatterModel = {
  schema_version: 1, kind: 'chart', chart_type: 'scatter_plot',
  title: 'Temp vs Sales',
  data: {series: [{name: 'Orders', type: 'scatter', values: pts.map((_, i) => [i, i * 2])}]},
  display: {theme_mode: 'dark', legend: {show: true, position: 'top center'}}
};
const l700 = adapter.buildOption(lineModel, 700, 360);
const l430 = adapter.buildOption(lineModel, 430, 360);
const s430 = adapter.buildOption(scatterModel, 430, 360);
console.log(JSON.stringify({
  l700Top: l700.grid.top, l700Type: l700.legend.type,
  l430Top: l430.grid.top, l430Type: l430.legend.type,
  s430Top: s430.grid.top, s430Type: s430.legend.type,
}));
""")
        self.assertEqual(out["l700Type"], "plain")
        self.assertEqual(out["l430Type"], "plain")
        self.assertEqual(out["s430Type"], "plain")
        self.assertLessEqual(out["l430Top"], 68)
        self.assertLessEqual(out["s430Top"], 68)
        self.assertEqual(out["l430Top"], out["l700Top"])

    def test_scroll_horizontal_legend_collapses_to_single_row_band(self) -> None:
        out = _run_node(r"""
const series = [];
for (let i = 0; i < 14; i++) {
  series.push({name: 'Region ' + (i + 1), type: 'line', values: [10, 20, 30]});
}
const model = {
  schema_version: 1, kind: 'chart', chart_type: 'line_area',
  title: 'Multi-Region Trend',
  data: {categories: ['Q1', 'Q2', 'Q3'], series},
  display: {theme_mode: 'dark', legend: {show: true, position: 'top center'}}
};
const opt = adapter.buildOption(model, 460, 360);
console.log(JSON.stringify({
  legType: opt.legend.type,
  legH: opt.legend.height,
  gridTop: opt.grid.top
}));
""")
        self.assertEqual(out["legType"], "scroll")
        self.assertLessEqual(out["legH"], 30)
        self.assertLessEqual(out["gridTop"], 70)


if __name__ == "__main__":
    unittest.main()
