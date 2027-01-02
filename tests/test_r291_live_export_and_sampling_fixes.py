"""Behavioral regression tests for R291 live HTML export fallback and downsampling badge."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class TestR291LiveExportAndSampling(unittest.TestCase):
    def test_point_sampling_badge_rendered_in_adapter_subtitle(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        js = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('backend/assets/echarts/lytrize_adapter.js', 'utf8');
const ctx = { console, document: {}, navigator: {} };
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.runInNewContext(src, ctx);
const adapter = ctx.window.LytrizeEChartsAdapter;
const model1 = {
  schema_version: 1,
  kind: 'chart',
  chart_type: 'time_series',
  title: 'amt over trans_date_trans_time',
  data: { dimensions: ['trans_date_trans_time'], series: [{ id: 's0', name: 'amt', type: 'line', values: [['2019-01-01', 10], ['2020-06-21', 20]] }] },
  display: { point_sampling: { downsampled: true, original_points: 1296675, displayed_points: 4000 } }
};
const opt1 = adapter.buildOption(model1, 800, 420);
const model2 = Object.assign({}, model1, { display: Object.assign({ subtitle: 'Avg' }, model1.display) });
const opt2 = adapter.buildOption(model2, 800, 420);
console.log(JSON.stringify({ sub1: opt1.title && opt1.title.subtext, sub2: opt2.title && opt2.title.subtext }));
"""
        proc = subprocess.run(
            ["node", "-e", js],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["sub1"], "Showing 4,000 of 1,296,675 points (downsampled)")
        self.assertEqual(out["sub2"], "Avg \u00b7 Showing 4,000 of 1,296,675 points (downsampled)")

    def test_live_export_inline_worker_fallback_filters_date_slicer_without_web_worker(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        import modules.echarts_export as ee

        # Ensure CSP compliance: no eval / new Function in _LIVE_UPDATE_JS
        self.assertNotIn("new Function", ee._LIVE_UPDATE_JS)
        self.assertNotIn("eval(", ee._LIVE_UPDATE_JS)

        live_script = ee._LIVE_UPDATE_JS.replace("<script>", "").replace("</script>", "").replace("__WORKER_SOURCE__", '""')
        runner = r"""
const fs = require('fs');
const vm = require('vm');
const lfSrc = fs.readFileSync('backend/assets/echarts/lytrize_live_filter.js', 'utf8');
const liveSrc = process.env.LIVE_SRC;

const payloadObj = {
  columns: ['trans_date_trans_time', 'amt'],
  rows: [
    ['2019-01-15T10:00:00', '2019-04-15T10:00:00', '2019-05-15T10:00:00', '2019-07-15T10:00:00', '2020-02-15T10:00:00', '2020-05-15T10:00:00'],
    [10, 20, 30, 40, 50, 60]
  ],
  dtypes: { trans_date_trans_time: 'datetime', amt: 'number' },
  total_rows: 6
};
const metaObj = {
  slicers: [{
    uid: 'sl-1', column: 'trans_date_trans_time', widget: 'slider', kind: 'range', scope: 'report',
    spec: { kind: 'range', column: 'trans_date_trans_time', bounds_kind: 'datetime', min: '2019-01-01', max: '2020-06-21', low: '2019-06-08', high: '2020-03-23' }
  }],
  kpis: [], specs: {}, pages: {}, total_rows: 6, n_columns: 2, pushdown: false
};
const modelsObj = {
  '0': {
    uid: 'c1', chart_type: 'time_series',
    data: { dimensions: ['trans_date_trans_time'], series: [{ id: 's0', name: 'amt', type: 'line', values: [] }] },
    recipe: { config: { x: 'trans_date_trans_time', y: 'amt', date_part: 'Month Name', agg: 'mean' } }
  }
};

// Mock DOM inputs for the temporal slider
const lowInput = {
  type: 'range', value: String(Date.parse('2019-06-08T00:00:00Z')),
  min: String(Date.parse('2019-01-01T00:00:00Z')), max: String(Date.parse('2020-06-21T00:00:00Z')),
  dataset: { lyUid: 'sl-1' },
  getAttribute(k) {
    return ({ 'data-ly-slicer': '0', 'data-ly-uid': 'sl-1', 'data-ly-role': 'low', 'data-ly-epoch': '1' })[k] || null;
  }
};
const highInput = {
  type: 'range', value: String(Date.parse('2020-03-23T00:00:00Z')),
  min: String(Date.parse('2019-01-01T00:00:00Z')), max: String(Date.parse('2020-06-21T00:00:00Z')),
  dataset: { lyUid: 'sl-1' },
  getAttribute(k) {
    return ({ 'data-ly-slicer': '0', 'data-ly-uid': 'sl-1', 'data-ly-role': 'high', 'data-ly-epoch': '1' })[k] || null;
  }
};

let painted = null;
const els = {
  'lytrize-data': { textContent: JSON.stringify(payloadObj), getAttribute() { return null; } },
  'lytrize-live-meta': { textContent: JSON.stringify(metaObj) },
  'chart-models': { textContent: JSON.stringify(modelsObj) },
  'ly-live-banner': { textContent: '' }
};
const ctx = {
  console, setTimeout, clearTimeout,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  URL: { createObjectURL: () => 'blob:null/blocked' },
  Blob: function () {},
  // Simulate Brave/Chrome file:// throwing SecurityError on blob Worker
  Worker: function () { throw new Error('SecurityError: file:// worker blocked'); },
  document: {
    readyState: 'complete',
    getElementById: (id) => els[id] || null,
    querySelectorAll: (sel) => sel === '[data-ly-slicer]' ? [lowInput, highInput] : [],
    querySelector: () => null,
    addEventListener: () => {}
  },
  addEventListener: () => {},
  __lytrizeApplyModel: (key, model) => { painted = { key, model }; }
};
ctx.window = ctx;
ctx.self = ctx;
ctx.globalThis = ctx;

vm.runInNewContext(lfSrc, ctx);
vm.runInNewContext(liveSrc, ctx);

setTimeout(() => {
  console.log(JSON.stringify({
    selected: ctx.__lytrizeLastFilterResult && ctx.__lytrizeLastFilterResult.selected,
    series: painted && painted.model && painted.model.data && painted.model.data.series[0].values
  }));
}, 220);
"""
        env = dict(os.environ, LIVE_SRC=live_script)
        proc = subprocess.run(
            ["node", "-e", runner],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["selected"], 2)
        self.assertEqual(out["series"], [["February", 50], ["July", 40]])


if __name__ == "__main__":
    unittest.main()
