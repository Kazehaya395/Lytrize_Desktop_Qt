"""R202 regression tests for all five user-reported chart fixes."""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestR202ChartFixes(unittest.TestCase):
    """Verify Scatter/Bubble, Lollipop/Bar gap, Pace Chart, and Parliament/Waffle fixes."""

    def test_scatter_tooltip_fields_no_per_category_series_spam(self):
        cd_src = (REPO_ROOT / "backend" / "chart_display.py").read_text(encoding="utf-8")
        # Ensure scatter branch uses semantic encodings instead of looping series_list
        start = cd_src.index("elif is_scatter:")
        end = cd_src.index('elif ctype == "radial_gauge":', start)
        block = cd_src[start:end]
        self.assertNotIn("f\"Series {idx}\"", block)
        self.assertIn('"__group__"', block)
        self.assertIn('"__size__"', block)

    def test_pace_and_waffle_extract_dimension_and_no_undefined_op(self):
        pcs = (REPO_ROOT / "backend" / "services" / "polars_chart_service.py").read_text(encoding="utf-8")
        p_start = pcs.index('elif kind == "pace_chart":')
        w_start = pcs.index('elif kind == "waffle_chart":', p_start)
        w_end = pcs.index("\n    else:\n        return None", w_start)
        pace_block = pcs[p_start:w_start]
        waffle_block = pcs[w_start:w_end]

        self.assertIn('dimension = config.get("x") or config.get("x_cols")', pace_block)
        self.assertNotIn("if op ==", pace_block)
        self.assertNotIn("and op ==", pace_block)
        self.assertIn("if operation ==", pace_block)

        self.assertIn('dimension = config.get("x") or config.get("x_cols")', waffle_block)

    def test_scatter_bubble_mode_and_size_col_not_dropped(self):
        pcs = (REPO_ROOT / "backend" / "services" / "polars_chart_service.py").read_text(encoding="utf-8")
        sc_start = pcs.index("def build_scatter_chart(")
        sc_block = pcs[sc_start:sc_start + 5500]
        self.assertNotIn("size_col not in (x_col, y_col)", sc_block)
        self.assertIn("is_bubble_mode", sc_block)
        self.assertIn("x_is_cat", sc_block)

        sp = (REPO_ROOT / "desktop" / "widgets" / "analysis_settings" / "scatter_plot.py").read_text(encoding="utf-8")
        self.assertIn("SCATTER_MODES", sp)
        self.assertIn("Bubble (aggregated)", sp)
        self.assertIn("_refresh_x_choices", sp)

    def test_adapter_bar_gap_lollipop_2d_dots_and_bubble_category_x_in_node(self):
        adapter_path = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
        js_harness = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync({json.dumps(str(adapter_path))}, 'utf8');
const sandbox = {{ window: {{}}, console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, isFinite, isNaN, parseInt, parseFloat }};
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
const buildOption = sandbox.window.LytrizeEChartsAdapter.buildOption;
const fakeRoot = {{ clientWidth: 1000, clientHeight: 420 }};

// 1. Bars with explicit bar_gap must NOT clamp barMaxWidth to 48
const barOpt = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'categorical', title: 'Sales',
  display: {{ orientation: 'vertical', bar_style: 'bars', bar_gap: 0.6 }},
  data: {{ dimensions: ['City'], series: [{{ id: 's1', name: 'Sales', type: 'bar', values: [['Rome', 20], ['Paris', 15]] }}] }}
}}, fakeRoot);
if (barOpt.series[0].barMaxWidth !== undefined) throw new Error('barMaxWidth should be undefined when bar_gap is set');
if (barOpt.series[0].barCategoryGap !== '60%') throw new Error('barCategoryGap mismatch: ' + barOpt.series[0].barCategoryGap);

// 2. Lollipop vertical: 2D scatter coordinates [cat, val] + label formatting
const lolliV = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'categorical', title: 'Lollipop V',
  display: {{ orientation: 'vertical', bar_style: 'lollipop', bar_gap: 0.2, labels: {{ show: true }} }},
  data: {{ dimensions: ['City'], series: [{{ id: 's1', name: 'Temp', type: 'bar', values: [['Rome', 23.3], ['Athens', 21.1]] }}] }}
}}, fakeRoot);
const dotsV = lolliV.series.find(s => s.type === 'scatter');
if (!dotsV || !Array.isArray(dotsV.data[0].value) || dotsV.data[0].value[0] !== 'Rome' || dotsV.data[0].value[1] !== 23.3) {{
  throw new Error('Vertical lollipop dot coordinates invalid: ' + JSON.stringify(dotsV && dotsV.data[0]));
}}
if (dotsV.label.formatter({{ value: ['Rome', 23.3] }}) !== '23.3') {{
  throw new Error('Vertical lollipop label formatter failed');
}}

// 3. Lollipop horizontal: 2D scatter coordinates [val, cat]
const lolliH = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'categorical', title: 'Lollipop H',
  display: {{ orientation: 'horizontal', bar_style: 'lollipop', bar_gap: 0.6, labels: {{ show: true }} }},
  data: {{ dimensions: ['City'], series: [{{ id: 's1', name: 'Temp', type: 'bar', values: [['Rome', 23.3], ['Athens', 21.1]] }}] }}
}}, fakeRoot);
const dotsH = lolliH.series.find(s => s.type === 'scatter');
if (!dotsH || dotsH.data[0].value[0] !== 23.3 || dotsH.data[0].value[1] !== 'Rome') {{
  throw new Error('Horizontal lollipop dot coordinates invalid');
}}
if (dotsH.symbolSize !== 13 || dotsV.symbolSize !== 13) {{
  throw new Error('Lollipop dot size should stay crisp and fixed at 13px');
}}

// 4. Bubble mode with Dimension (category) X axis
const bubCat = buildOption({{
  schema_version: 1, kind: 'chart', chart_type: 'scatter_plot', title: 'Bubble by City',
  display: {{
    x_title: 'city', y_title: 'max_temp_c', size_title: 'radiation',
    subtitle: 'Bubble size = radiation', size_by_value: true,
    x_is_category: true, x_categories: ['Rome', 'Paris']
  }},
  data: {{
    dimensions: ['city', 'max_temp_c', 'radiation'],
    series: [
      {{ id: 'Rome', name: 'Rome', type: 'scatter', values: [['Rome', 23.3, 28, 520]] }},
      {{ id: 'Paris', name: 'Paris', type: 'scatter', values: [['Paris', 18.1, 16, 310]] }}
    ]
  }}
}}, fakeRoot);
if (bubCat.xAxis.type !== 'category' || bubCat.xAxis.data[0] !== 'Rome') {{
  throw new Error('Bubble categorical xAxis not rendered');
}}
if (bubCat.series[0].data[0][0] !== 'Rome') {{
  throw new Error('Bubble categorical string X coordinate stripped');
}}
console.log('R202_ADAPTER_CHECKS_PASS');
"""
        proc = subprocess.run(["node", "-e", js_harness], capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 0, f"Node failed:\n{proc.stderr}")
        self.assertIn("R202_ADAPTER_CHECKS_PASS", proc.stdout)


if __name__ == "__main__":
    unittest.main()
