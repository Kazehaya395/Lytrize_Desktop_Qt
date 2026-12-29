"""Regression tests for R194 A-Z 19-chart audit fixes."""
from __future__ import annotations

import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
ADAPTER_JS = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
WEB_VIEW_PY = ROOT / "desktop" / "widgets" / "echarts_web_view.py"
EXPORT_PY = ROOT / "backend" / "modules" / "echarts_export.py"
CATEGORICAL_PY = ROOT / "desktop" / "widgets" / "analysis_settings" / "categorical.py"


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout.strip())


class TestAll19ChartsAuditFixesR194(unittest.TestCase):
    def test_board_canvas_preserves_all_data_labels_and_zero_values(self):
        script = f"""
const fs = require("fs");
const vm = require("vm");
const sb = {{ window: {{}}, console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, isFinite, isNaN, parseFloat, parseInt }};
sb.window = sb;
sb.document = {{ createElement: () => ({{ style: {{}}, setAttribute: () => {{}}, appendChild: () => {{}}, innerHTML: "" }}), body: {{ style: {{}} }} }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(ADAPTER_JS))}, "utf8"), sb);
const Adapter = sb.LytrizeEChartsAdapter;
const fakeRoot = {{ clientWidth: 480, clientHeight: 320, closest: () => null, style: {{}} }};
const cats20 = Array.from({{length: 20}}, (_, i) => ["Country" + (i + 1), i === 19 ? 0 : (15 - i * 0.6)]);

function checkCount(chart_type, seriesType) {{
  const m = {{
    schema_version: 1, kind: "chart", uid: "u", chart_type, title: "Test",
    data: {{ dimensions: ["country", "val"], series: [{{ id: "s1", name: "val", type: seriesType, values: cats20 }}] }},
    recipe: {{ version: 1, chart_type, config: {{}}, layout: {{ show_value_labels: true, label_position: "auto" }}, typography: {{ family: "Inter" }} }},
    display: {{ theme_mode: "light", labels: {{ show: true, position: "auto", font_size: 11 }}, show_grid: true, bar_gap: 0.28 }}
  }};
  const opt = Adapter.buildOption(m, 480, 320, fakeRoot);
  const s0 = opt.series[0];
  let shown = 0;
  for (let i = 0; i < cats20.length; i++) {{
    const out = s0.label.formatter({{ dataIndex: i, value: cats20[i][1] }});
    if (out !== "" && out != null) shown++;
  }}
  const zeroOut = s0.label.formatter({{ dataIndex: 19, value: 0 }});
  return {{ shown, pos: s0.label.position, zeroOut }};
}}

console.log(JSON.stringify({{
  categorical: checkCount("categorical", "bar"),
  distribution: checkCount("distribution", "bar"),
  time_series: checkCount("time_series", "line"),
  line_area: checkCount("line_area", "line")
}}));
"""
        res = _run_node(script)
        for family in ("categorical", "distribution", "time_series", "line_area"):
            self.assertEqual(res[family]["shown"], 20, f"{family} dropped labels on Board Canvas")
            self.assertEqual(res[family]["pos"], "top", f"{family} failed to map 'auto' to 'top'")
            self.assertEqual(res[family]["zeroOut"], "0", f"{family} hid zero value label")

    def test_inside_label_position_uses_hide_overlap_only(self):
        script = f"""
const fs = require("fs");
const vm = require("vm");
const sb = {{ window: {{}}, console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, isFinite, isNaN, parseFloat, parseInt }};
sb.window = sb;
sb.document = {{ createElement: () => ({{ style: {{}}, setAttribute: () => {{}}, appendChild: () => {{}}, innerHTML: "" }}), body: {{ style: {{}} }} }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(ADAPTER_JS))}, "utf8"), sb);
const Adapter = sb.LytrizeEChartsAdapter;
const m = {{
  schema_version: 1, kind: "chart", uid: "u", chart_type: "categorical", title: "Test",
  data: {{ dimensions: ["c", "v"], series: [{{ id: "s1", name: "v", type: "bar", values: [["A", 10], ["B", 20]] }}] }},
  recipe: {{ version: 1, chart_type: "categorical", config: {{}}, layout: {{ show_value_labels: true, label_position: "inside" }}, typography: {{ family: "Inter" }} }},
  display: {{ theme_mode: "light", labels: {{ show: true, position: "inside" }} }}
}};
const opt = Adapter.buildOption(m, 600, 320, {{ closest: () => null, style: {{}} }});
console.log(JSON.stringify({{ pos: opt.series[0].label.position, layout: opt.series[0].labelLayout }}));
"""
        res = _run_node(script)
        self.assertEqual(res["pos"], "inside")
        self.assertEqual(res["layout"], {"hideOverlap": True})

    def test_per_chart_fixes_sunburst_sankey_calendar_funnel_pie_heatmap(self):
        script = f"""
const fs = require("fs");
const vm = require("vm");
const sb = {{ window: {{}}, console, Math, Number, String, Array, Object, Boolean, Date, RegExp, JSON, isFinite, isNaN, parseFloat, parseInt }};
sb.window = sb;
sb.document = {{ createElement: () => ({{ style: {{}}, setAttribute: () => {{}}, appendChild: () => {{}}, innerHTML: "" }}), body: {{ style: {{}} }} }};
vm.runInNewContext(fs.readFileSync({json.dumps(str(ADAPTER_JS))}, "utf8"), sb);
const Adapter = sb.LytrizeEChartsAdapter;
const root = {{ closest: () => null, style: {{}} }};

const sbOpt = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "s", chart_type: "sunburst", title: "SB",
  data: {{ tree: [{{ name: "All", value: 10, children: [{{ name: "A", value: 10 }}] }}] }},
  recipe: {{}}, display: {{ theme_mode: "light", sunburst_label_rotate: "horizontal", sunburst_node_click: "false" }}
}}, 480, 320, root);

const skOpt = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "k", chart_type: "sankey", title: "SK",
  data: {{ sankey: {{ nodes: [{{name:"A"}},{{name:"B"}}], links: [{{source:"A",target:"B",value:5}}], total_flow: 5 }} }},
  recipe: {{}}, display: {{ theme_mode: "light", sankey_orient: "horizontal" }}
}}, 480, 320, root);

const calTop = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "c1", chart_type: "calendar_heatmap", title: "Cal",
  data: {{ calendar: {{ range: "2025", values: [["2025-01-01", 5]] }} }},
  recipe: {{}}, display: {{ theme_mode: "light", show_colorbar: true, colorbar_position: "top" }}
}}, 480, 320, root);
const calBot = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "c2", chart_type: "calendar_heatmap", title: "Cal",
  data: {{ calendar: {{ range: "2025", values: [["2025-01-01", 5]] }} }},
  recipe: {{}}, display: {{ theme_mode: "light", show_colorbar: true, colorbar_position: "bottom" }}
}}, 480, 320, root);

const fnOut = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "f", chart_type: "funnel", title: "Fn",
  data: {{ funnel_stages: [{{name:"S1", value:100}}, {{name:"S2", value:0}}] }},
  recipe: {{}}, display: {{ theme_mode: "light", funnel_label_position: "outside", labels: {{ show: true }} }}
}}, 480, 320, root);

const pieSm = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "p", chart_type: "pie_chart", title: "Pie",
  data: {{ series: [{{ id: "p", name: "P", type: "pie", values: [["A", 50], ["B", 50]] }}] }},
  recipe: {{}}, display: {{ theme_mode: "light", labels: {{ show: true, position: "outside" }} }}
}}, 340, 220, root);

const hmSm = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "h", chart_type: "matrix_heatmap", title: "HM",
  data: {{ series: [{{ id: "h", name: "V", type: "heatmap", values: [["A", "A", 0]] }}] }},
  recipe: {{ chart_type: "matrix_heatmap" }},
  display: {{ theme_mode: "light", heatmap_rows: ["A"], heatmap_columns: ["A"], labels: {{}} }}
}}, 340, 220, root);

const legMode = Adapter.buildOption({{
  schema_version: 1, kind: "chart", uid: "l", chart_type: "line_area", title: "L",
  data: {{ series: [{{id:"a",name:"A",type:"line",values:[["x",1]]}},{{id:"b",name:"B",type:"line",values:[["x",2]]}}] }},
  recipe: {{ layout: {{ legend_itemclick: "toggleothers" }} }},
  display: {{ theme_mode: "light", legend: {{ show: true, click: "single" }} }}
}}, 480, 320, root);

console.log(JSON.stringify({{
  sbRotate: sbOpt.series[0].label.rotate,
  sbRing1Rotate: sbOpt.series[0].levels[1].label.rotate,
  sbNodeClick: sbOpt.series[0].nodeClick,
  skRight: skOpt.series[0].right,
  calTopY: calTop.calendar.top,
  calBotY: calBot.calendar.top,
  fnWidth: fnOut.series[0].width,
  fnZeroLbl: fnOut.series[0].label.formatter({{ name: "S2", data: {{ funnelStage: {{ name: "S2", value: 0 }} }} }}),
  piePos: pieSm.series[0].label.position,
  pieMinAngle: pieSm.series[0].minShowLabelAngle,
  hmShow: hmSm.series[0].label.show,
  hmZero: hmSm.series[0].label.formatter({{ value: [0, 0, 0] }}),
  legSelectedMode: legMode.legend.selectedMode
}}));
"""
        res = _run_node(script)
        self.assertEqual(res["sbRotate"], 0)
        self.assertEqual(res["sbRing1Rotate"], 0)
        self.assertIs(res["sbNodeClick"], False)
        self.assertGreaterEqual(res["skRight"], 44)
        self.assertGreater(res["calTopY"], res["calBotY"])
        self.assertEqual(res["fnWidth"], "60%")
        self.assertIn("S2", res["fnZeroLbl"])
        self.assertEqual(res["piePos"], "outside")
        self.assertLessEqual(res["pieMinAngle"], 6)
        self.assertIs(res["hmShow"], True)
        self.assertEqual(res["hmZero"], "0")
        self.assertIs(res["legSelectedMode"], True)

    def test_host_merge_and_categorical_legend_controls(self):
        wv = WEB_VIEW_PY.read_text(encoding="utf-8")
        self.assertIn("lg.position||''", wv)
        self.assertIn("lb.position||''", wv)
        self.assertIn("replaceMerge:['series','graphic','legend','visualMap','calendar']", wv)

        ex = EXPORT_PY.read_text(encoding="utf-8")
        self.assertIn("replaceMerge:['series','graphic','legend','visualMap','calendar']", ex)
        self.assertIn("chart.on('legendselectchanged'", ex)

        cat = CATEGORICAL_PY.read_text(encoding="utf-8")
        self.assertIn("'_cb_legclick'", cat)
        self.assertIn("'_cb_legpos'", cat)


if __name__ == "__main__":
    unittest.main()
