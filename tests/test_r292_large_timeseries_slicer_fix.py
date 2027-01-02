"""Regression tests for R292 large time-series HTML date slicer stack overflow fix."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestR292LargeTimeSeriesSlicerFix(unittest.TestCase):
    def test_adapter_build_option_no_stack_overflow_on_150k_points(self) -> None:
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
const vals = new Array(150000);
for (let i = 0; i < vals.length; i++) vals[i] = ['p' + i, (i % 1000) * 1.5];
const model = {
  schema_version: 1,
  kind: 'chart',
  chart_type: 'time_series',
  title: 'amt over trans_date_trans_time',
  data: { dimensions: ['trans_date_trans_time'], series: [{ id: 's0', name: 'amt', type: 'line', values: vals }] },
  display: {}
};
const opt = adapter.buildOption(model, 800, 420);
console.log(JSON.stringify({ seriesLen: opt.series[0].data.length }));
"""
        proc = subprocess.run(["node", "-e", js], cwd=str(ROOT), capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertEqual(out["seriesLen"], 150000)

    def test_live_filter_raw_time_series_downsamples_and_preserves_spikes(self) -> None:
        if not shutil.which("node"):
            self.skipTest("node not installed")
        js = r"""
const fs = require('fs');
const vm = require('vm');
const src = fs.readFileSync('backend/assets/echarts/lytrize_live_filter.js', 'utf8');
const ctx = { console };
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.runInNewContext(src, ctx);
const LF = ctx.LytrizeLiveFilter;

const n = 25000;
const dates = new Array(n);
const amts = new Array(n);
const baseMs = Date.parse('2019-01-01T00:00:00Z');
for (let i = 0; i < n; i++) {
  dates[i] = new Date(baseMs + i * 1800000).toISOString().slice(0, 19);
  amts[i] = 50 + (i % 100);
}
amts[12345] = 28999;
amts[12346] = -5;

const payload = {
  columns: ['trans_date_trans_time', 'amt'],
  rows: [dates, amts],
  dtypes: { trans_date_trans_time: 'datetime', amt: 'number' },
  total_rows: n
};
const slicer = {
  uid: 'sl-1', column: 'trans_date_trans_time', widget: 'slider', kind: 'range', scope: 'report',
  spec: { kind: 'range', column: 'trans_date_trans_time', bounds_kind: 'datetime', min: '2019-01-01', max: '2020-06-21' }
};
const sel = { 'sl-1': { low: '2019-05-05 00:00:00', high: '2020-01-26 00:00:00' } };
const idx = LF.filterRowIndexes(payload, [slicer], sel, 'c1', {}, null);
const model = {
  schema_version: 1, kind: 'chart', uid: 'c1', chart_type: 'time_series',
  data: { dimensions: ['trans_date_trans_time'], series: [{ id: 's0', name: 'amt', type: 'line', values: [] }] },
  recipe: { config: { x: 'trans_date_trans_time', y: 'amt', date_part: 'None', agg: 'Avg' } }
};
const out = LF.rebuildModel(model, payload, idx, payload);
const vals = out.data.series[0].values;
let maxV = -Infinity, minV = Infinity;
for (let i = 0; i < vals.length; i++) {
  if (vals[i][1] > maxV) maxV = vals[i][1];
  if (vals[i][1] < minV) minV = vals[i][1];
}
console.log(JSON.stringify({ idxLen: idx.length, outLen: vals.length, maxV, minV }));
"""
        proc = subprocess.run(["node", "-e", js], cwd=str(ROOT), capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertGreater(out["idxLen"], 10000)
        self.assertLessEqual(out["outLen"], 4002)
        self.assertEqual(out["maxV"], 28999)
        self.assertEqual(out["minV"], -5)


if __name__ == "__main__":
    unittest.main()
