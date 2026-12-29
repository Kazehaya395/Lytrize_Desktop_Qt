"""R201 regression tests for Bubble, Lollipop, Pareto, Pace, and Parliament/Waffle charts."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
import struct

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestNewChartsR201(unittest.TestCase):
    """Verify icons, catalog registration, ECharts adapter, and live filter recomputation."""

    def test_visual_lab_icons_exist_and_rgba(self):
        for fname in ("Pace Chart.png", "Parliament Waffle.png"):
            p = REPO_ROOT / "backend" / "assets" / "Icons" / "Visual Lab" / fname
            self.assertTrue(p.is_file(), f"Missing icon: {p}")
            raw = p.read_bytes()
            self.assertEqual(raw[:8], b"\x89PNG\r\n\x1a\n", f"Not a PNG file: {p}")
            width, height, _bit_depth, color_type = struct.unpack(">IIBB", raw[16:26])
            self.assertEqual(color_type, 6, f"Expected RGBA PNG (color_type=6), got {color_type}")
            self.assertGreaterEqual(width, 128)
            self.assertGreaterEqual(height, 128)

    def test_icon_registry_and_catalog_entries(self):
        reg = (REPO_ROOT / "desktop" / "widgets" / "icon_registry.py").read_text(encoding="utf-8")
        self.assertIn('"analysis.pace_chart": "Visual Lab/Pace Chart.png"', reg)
        self.assertIn('"analysis.waffle_chart": "Visual Lab/Parliament Waffle.png"', reg)
        self.assertIn('"pace_chart": "analysis.pace_chart"', reg)
        self.assertIn('"waffle_chart": "analysis.waffle_chart"', reg)

        svc = (REPO_ROOT / "backend" / "services" / "analysis_service.py").read_text(encoding="utf-8")
        self.assertIn('"name": "Scatter / Bubble"', svc)
        self.assertIn('"id": "pace_chart"', svc)
        self.assertIn('"id": "waffle_chart"', svc)
        self.assertIn('("bar_style", "bar_style", "scalar")', svc)
        self.assertIn('("pareto_mode", "pareto_mode", "scalar")', svc)

        init_py = (REPO_ROOT / "desktop" / "widgets" / "analysis_settings" / "__init__.py").read_text(encoding="utf-8")
        self.assertIn("_REGISTRY['pace_chart'] = PaceChartSettings", init_py)
        self.assertIn("_REGISTRY['waffle_chart'] = WaffleChartSettings", init_py)

    def test_adapter_renders_all_five_chart_modes_in_node(self):
        adapter_path = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
        js_harness = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync({json.dumps(str(adapter_path))}, 'utf8');
const sandbox = {{ window: {{}}, console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, isFinite, isNaN, parseInt, parseFloat }};
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
const buildOption = sandbox.window.LytrizeEChartsAdapter && sandbox.window.LytrizeEChartsAdapter.buildOption;
if (typeof buildOption !== 'function') throw new Error('buildOption not exported');

const fakeRoot = {{ clientWidth: 640, clientHeight: 420 }};

// 1. Bubble chart
const bubbleOpt = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'scatter_plot',
  title: 'Revenue vs Growth',
  display: {{
    x_title: 'Revenue', y_title: 'Growth', size_title: 'Headcount',
    subtitle: 'Bubble size = Headcount', size_by_value: true, bubble_scale: 'large',
    legend: {{ show: true }}, palette: ['#2563eb', '#10b981']
  }},
  data: {{
    dimensions: ['Revenue', 'Growth', 'Category', 'Headcount'],
    series: [{{ id: 'SaaS', name: 'SaaS', type: 'scatter', values: [[100, 45, 20, 420], [200, 60, 30, 880]] }}]
  }}
}}, fakeRoot);
if (bubbleOpt.title.subtext !== 'Bubble size = Headcount') throw new Error('Bubble subtext missing');
const bSize = bubbleOpt.series[0].symbolSize([100, 45, 20, 420]);
if (Math.abs(bSize - 26.4) > 0.2) throw new Error('Bubble large scale wrong: ' + bSize);
const bTip = bubbleOpt.tooltip.formatter({{ seriesName: 'SaaS', value: [100, 45, 20, 420], seriesIndex: 0 }});
if (!bTip.includes('420')) throw new Error('Bubble tooltip should show raw size 420, got: ' + bTip);

// 2. Lollipop + Pareto on Categorical
const lolliParetoOpt = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'categorical',
  title: 'Pareto: Sales by Region',
  display: {{
    orientation: 'vertical', bar_style: 'lollipop', pareto_mode: true, pareto_80_line: true,
    dual_axis: true, dual_axis_orientation: 'y', y2_title: 'Cumulative %',
    legend: {{ show: true }}, labels: {{ show: true }}
  }},
  data: {{
    dimensions: ['Region'],
    series: [
      {{ id: 'sales', name: 'Sales', type: 'bar', values: [['West', 500], ['East', 300], ['South', 200]] }},
      {{ id: 'pareto-cum-pct', name: 'Cumulative %', type: 'line', axis: 1, values: [['West', 50], ['East', 80], ['South', 100]] }}
    ]
  }}
}}, fakeRoot);
const stemBar = lolliParetoOpt.series.find(s => s.type === 'bar');
const dotHead = lolliParetoOpt.series.find(s => s.type === 'scatter');
const paretoLine = lolliParetoOpt.series.find(s => s.type === 'line');
if (!stemBar || stemBar.barWidth !== 3) throw new Error('Lollipop stem barWidth != 3');
if (!dotHead || dotHead.data.length !== 3) throw new Error('Lollipop dot head series missing');
if (!paretoLine || !paretoLine.markLine || paretoLine.markLine.data[0].yAxis !== 80) throw new Error('Pareto 80% markLine missing');
if (lolliParetoOpt.yAxis[1].max !== 100) throw new Error('Pareto right Y axis max != 100');

// 3. Pace Chart
const paceOpt = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'pace_chart',
  title: 'Pace Chart: Revenue by KPI',
  display: {{ pace_tolerance: 5, legend: {{ show: true }}, labels: {{ show: true }} }},
  data: {{
    dimensions: ['KPI'],
    series: [{{ id: 'rev', name: '% of Goal', type: 'bar', values: [['KPI 1', 70], ['KPI 2', 70], ['KPI 3', 88]] }}],
    pace_items: [
      {{ name: 'KPI 1', actual: 70, goal: 100, actual_pct: 70, expected_pct: 60, status: 'On Pace' }},
      {{ name: 'KPI 2', actual: 70, goal: 100, actual_pct: 70, expected_pct: 80, status: 'Behind Pace' }},
      {{ name: 'KPI 3', actual: 88, goal: 100, actual_pct: 88, expected_pct: 90, status: 'Slightly Behind Pace' }}
    ]
  }}
}}, fakeRoot);
if (paceOpt.series.length !== 4) throw new Error('Pace chart should have 3 status bar series + 1 custom tick series');
if (paceOpt.series[0].markLine.data[0].xAxis !== 100) throw new Error('Pace GOAL markLine missing');
if (paceOpt.series[3].type !== 'custom' || paceOpt.series[3].data.length !== 3) throw new Error('Pace tick series invalid');

// 4. Parliament / Waffle Chart
const waffleOpt = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'waffle_chart',
  title: 'Parliament: Seats by Party',
  display: {{ legend: {{ show: true }}, labels: {{ show: true }} }},
  data: {{
    dimensions: ['Party'],
    series: [{{ id: 'seats', name: 'Seats', type: 'scatter', values: [['Party A', 60], ['Party B', 40]] }}],
    waffle_groups: [
      {{ name: 'Party A', value: 60, pct: 60, dots: 3, points: [[-0.8, 0.2], [-0.5, 0.6], [-0.1, 0.9]] }},
      {{ name: 'Party B', value: 40, pct: 40, dots: 2, points: [[0.4, 0.7], [0.8, 0.2]] }}
    ],
    waffle_meta: {{ layout: 'parliament', total_dots: 5, total_value: 100, metric_name: 'Seats', bounds: {{ xmin: -1.12, xmax: 1.12, ymin: -0.14, ymax: 1.12 }} }}
  }}
}}, fakeRoot);
if (waffleOpt.series.length !== 2 || waffleOpt.series[0].type !== 'scatter') throw new Error('Waffle scatter series missing');
if (waffleOpt.xAxis.show !== false || waffleOpt.yAxis.show !== false) throw new Error('Waffle axes should be hidden');
console.log('ALL_ADAPTER_CHECKS_PASS');
"""
        proc = subprocess.run(["node", "-e", js_harness], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node harness failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}")
        self.assertIn("ALL_ADAPTER_CHECKS_PASS", proc.stdout)

    def test_live_filter_js_syntax(self):
        lf_path = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_live_filter.js"
        proc = subprocess.run(["node", "--check", str(lf_path)], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
