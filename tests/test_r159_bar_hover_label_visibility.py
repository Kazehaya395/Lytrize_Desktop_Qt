"""Regression tests for R159: bar/line value labels disappearing on hover.

Root cause (Apache ECharts 5/6 issue #20282):
When a chart is first painted with ``label.show = false`` (the default in
Visual Lab) and then updated via ``setOption(..., {notMerge: false,
replaceMerge: ['series', 'graphic']})`` when the user enables value labels,
ECharts retains the stale ``emphasis.ignore = true`` state on existing bar and
line label elements unless ``emphasis.label.show`` is explicitly synchronized
with ``label.show``.  Additionally, on dense charts where ``labelLayout:
{hideOverlap: true}`` marks overlapped labels with ``emphasis.ignore = false``,
toggling value labels back OFF via merge can leave ghost labels on hover unless
``structSigOf`` triggers a clean ``notMerge: true`` redraw.
"""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
ADAPTER_JS = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
ECHARTS_JS = REPO_ROOT / "backend" / "assets" / "echarts" / "echarts.min.js"
WEB_VIEW_PY = REPO_ROOT / "desktop" / "widgets" / "echarts_web_view.py"


class TestR159BarHoverLabelVisibility(unittest.TestCase):
    """Verify bar/line labels stay visible on hover across live toggles."""

    def test_struct_sig_includes_label_visibility_flags(self) -> None:
        src = WEB_VIEW_PY.read_text(encoding="utf-8")
        self.assertIn("(d.labels&&d.labels.show)?1:0", src)
        self.assertIn("d.primary_show_value_labels", src)
        self.assertIn("d.secondary_show_value_labels", src)
        self.assertIn("if(!canMerge && hasPainted){ chart.clear(); }", src)

    @unittest.skipUnless(shutil.which("node"), "Node.js is required to execute ECharts runtime tests")
    def test_echarts_runtime_bar_and_line_hover_labels(self) -> None:
        script = r"""
const fs = require('fs');
const vm = require('vm');
const echarts = require(process.argv[1]);
const adapterCode = fs.readFileSync(process.argv[2], 'utf8');

const sandbox = { window: {}, console, Math, Date, isFinite, Number, String, Array, Object };
sandbox.window = sandbox;
vm.runInNewContext(adapterCode, sandbox);
const adapter = sandbox.LytrizeEChartsAdapter;

function makeCategoricalModel(showLabels, count) {
  const cats = Array.from({ length: count }, (_, i) => 'Country' + i);
  return {
    schema_version: 1,
    kind: 'chart',
    chart_type: 'categorical',
    title: 'Sum min_temp_c by country & Mean mean_temp_c',
    display: { dual_axis: true, theme: 'light', labels: { show: showLabels }, responsive: false },
    recipe: { layout: { label_position: 'top' } },
    data: {
      categories: cats,
      series: [
        { id: 'min_temp_c', name: 'min_temp_c', type: 'bar', axis: 0, values: cats.map((c, i) => [c, 10600 - i * 200]) },
        { id: 'mean_temp_c', name: 'Mean mean_temp_c', type: 'line', axis: 1, style: { dash: 'dashed' }, values: cats.map((c, i) => [c, 18.5 - i * 0.4]) },
      ],
    },
  };
}

// 1. Adapter option invariant: emphasis.label.show mirrors label.show
const optOn = adapter.buildOption(makeCategoricalModel(true, 4), 1100, 380, null);
const optOff = adapter.buildOption(makeCategoricalModel(false, 4), 1100, 380, null);

// 2. Runtime ECharts 6.1.0 test: false -> true merge keeps hovered bar & line labels visible
const chart = echarts.init(null, null, { renderer: 'svg', ssr: true, width: 1100, height: 380 });
chart.setOption(optOff, { notMerge: true });
chart.setOption(optOn, { notMerge: false, replaceMerge: ['series', 'graphic'] });

let barEl = chart.getZr().storage.getDisplayList().find(
  el => el.type === 'rect' && el.getTextContent && el.getTextContent() && el.getTextContent().style.text
);
barEl.useStates(['emphasis']);
const barHoverIgnoreAfterOn = barEl.getTextContent().ignore;
barEl.useStates([]);

let lineEl = chart.getZr().storage.getDisplayList().find(
  el => el.type !== 'rect' && el.getTextContent && el.getTextContent() && el.getTextContent().style.text === '18.5'
);
let lineHoverIgnoreAfterOn = null;
if (lineEl) {
  lineEl.useStates(['emphasis']);
  lineHoverIgnoreAfterOn = lineEl.getTextContent().ignore;
  lineEl.useStates([]);
}

// 3. Runtime test: true -> false merge keeps hovered bar labels hidden
chart.setOption(optOff, { notMerge: false, replaceMerge: ['series', 'graphic'] });
barEl = chart.getZr().storage.getDisplayList().find(
  el => el.type === 'rect' && el.getTextContent && el.getTextContent() && el.getTextContent().style.text
);
barEl.useStates(['emphasis']);
const barHoverIgnoreAfterOff = barEl.getTextContent().ignore;
barEl.useStates([]);
chart.dispose();

// 4b. Dense hideOverlap with chart.clear() + notMerge: true (exact echarts_web_view.py path)
const denseChart = echarts.init(null, null, { renderer: 'svg', ssr: true, width: 420, height: 300 });
denseChart.setOption(adapter.buildOption(makeCategoricalModel(true, 20), 420, 300, null), { notMerge: true });
denseChart.clear();
denseChart.setOption(adapter.buildOption(makeCategoricalModel(false, 20), 420, 300, null), { notMerge: true });
const denseRects = denseChart.getZr().storage.getDisplayList().filter(
  el => el.type === 'rect' && el.getTextContent && el.getTextContent()
);
let denseGhostOnHover = 0;
for (const r of denseRects) {
  r.useStates(['emphasis']);
  if (!r.getTextContent().ignore) denseGhostOnHover++;
  r.useStates([]);
}
denseChart.dispose();

// 5. Waterfall wf-base keeps emphasis.disabled === true untouched
const wfOpt = adapter.buildOption({
  schema_version: 1,
  kind: 'chart',
  chart_type: 'waterfall',
  title: 'Waterfall',
  display: { theme: 'light', labels: { show: true } },
  data: {
    categories: ['Start', 'Up', 'End'],
    series: [{ id: 'wf', name: 'WF', values: [['Start', 100], ['Up', 40], ['End', 140]] }],
  },
}, 800, 360, null);
const wfBase = wfOpt.series.find(s => s.id === 'wf-base');
const wfInc = wfOpt.series.find(s => s.id === 'wf-increase');

console.log(JSON.stringify({
  barOptOnEmph: optOn.series[0].emphasis && optOn.series[0].emphasis.label && optOn.series[0].emphasis.label.show,
  lineOptOnEmph: optOn.series[1].emphasis && optOn.series[1].emphasis.label && optOn.series[1].emphasis.label.show,
  barOptOffEmph: optOff.series[0].emphasis && optOff.series[0].emphasis.label && optOff.series[0].emphasis.label.show,
  barHoverIgnoreAfterOn,
  lineHoverIgnoreAfterOn,
  barHoverIgnoreAfterOff,
  denseGhostOnHover,
  wfBaseDisabled: wfBase && wfBase.emphasis && wfBase.emphasis.disabled,
  wfIncEmphShow: wfInc && wfInc.emphasis && wfInc.emphasis.label && wfInc.emphasis.label.show,
}));
"""
        proc = subprocess.run(
            ["node", "-e", script, str(ECHARTS_JS), str(ADAPTER_JS)],
            capture_output=True,
            text=True,
            check=True,
        )
        res = json.loads(proc.stdout.strip())
        self.assertIs(res["barOptOnEmph"], True)
        self.assertIs(res["lineOptOnEmph"], True)
        self.assertIs(res["barOptOffEmph"], False)
        self.assertIs(res["barHoverIgnoreAfterOn"], False)
        if res["lineHoverIgnoreAfterOn"] is not None:
            self.assertIs(res["lineHoverIgnoreAfterOn"], False)
        self.assertIs(res["barHoverIgnoreAfterOff"], True)
        self.assertEqual(res["denseGhostOnHover"], 0)
        self.assertIs(res["wfBaseDisabled"], True)
        self.assertIs(res["wfIncEmphShow"], True)


if __name__ == "__main__":
    unittest.main()
