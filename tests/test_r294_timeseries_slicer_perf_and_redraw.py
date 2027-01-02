"""R294 regression tests for time-series slicer latency and raw dense redraw."""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class TestR294TimeSeriesSlicerPerfAndRedraw(unittest.TestCase):
    """Verify R294 JS fast paths, dense redraw guard and Polars query optimizations."""

    def test_js_fast_parse_and_ts_aggr_accuracy_and_speed(self):
        script = r"""
global.window = global;
global.self = global;
require('./backend/assets/echarts/lytrize_live_filter.js');
const LF = global.LytrizeLiveFilter;

// 1. Test sorted & unsorted raw date series (>4000 pts) with spikes preserved.
const N = 200000;
const dates = new Array(N);
const vals = new Array(N);
const startMs = Date.UTC(2019, 0, 1, 0, 0, 0);
for (let i = 0; i < N; i++) {
  const d = new Date(startMs + i * 240000);
  dates[i] = d.toISOString().slice(0, 19).replace('T', ' ');
  vals[i] = (i % 50) + 1;
}
vals[12345] = 99999;
vals[150000] = -88888;

const payload = {
  columns: ['ts', 'amt'],
  rows: [dates, vals],
  dtypes: { ts: 'datetime', amt: 'number' },
  total_rows: N,
  truncated: false,
};
const slicers = [{
  uid: 's1',
  column: 'ts',
  widget: 'slider',
  kind: 'range',
  scope: 'report',
  low: dates[0],
  high: dates[N - 1],
}];
const sel = { s1: { low: dates[10000], high: dates[180000] } };

const modelNone = {
  schema_version: 1,
  kind: 'chart',
  uid: 'c1',
  chart_type: 'time_series',
  title: 'amt over ts',
  data: { dimensions: ['ts'], series: [{ id: 'amt', name: 'amt', type: 'line', values: [] }] },
  recipe: { version: 1, chart_type: 'time_series', config: { x_cols: ['ts'], y_cols: ['amt'], agg: 'mean', date_part: null }, layout: {}, typography: {} },
  display: { orientation: 'vertical', x_title: 'ts', y_title: 'amt', legend: { show: false } },
};
const modelMonth = JSON.parse(JSON.stringify(modelNone));
modelMonth.recipe.config.date_part = 'month_name';

const t0 = Date.now();
const idx = LF.filterRowIndexes(payload, slicers, sel, 'c1', Object.create(null), null);
const t1 = Date.now();
const outNone = LF.rebuildModel(modelNone, payload, idx, payload);
const t2 = Date.now();
const outMonth = LF.rebuildModel(modelMonth, payload, idx, payload);
const t3 = Date.now();

const noneVals = outNone.data.series[0].values;
let maxV = -Infinity, minV = Infinity;
for (let i = 0; i < noneVals.length; i++) {
  if (noneVals[i][1] > maxV) maxV = noneVals[i][1];
  if (noneVals[i][1] < minV) minV = noneVals[i][1];
}

// 2. Test unsorted small raw date series (<4000 pts) preserves chronological order.
const smallPay = {
  columns: ['ts', 'amt'],
  rows: [['2020-03-01 10:00:00', '2020-01-01 08:00:00', '2020-02-01 09:00:00'], [30, 10, 20]],
  dtypes: { ts: 'datetime', amt: 'number' },
  total_rows: 3,
  truncated: false,
};
const smallOut = LF.rebuildModel(modelNone, smallPay, [0, 1, 2], smallPay);

console.log(JSON.stringify({
  filtered: idx.length,
  filterMs: t1 - t0,
  noneMs: t2 - t1,
  monthMs: t3 - t2,
  noneCount: noneVals.length,
  maxV,
  minV,
  monthCount: outMonth.data.series[0].values.length,
  smallOrder: smallOut.data.series[0].values.map(p => p[1]),
}));
"""
        proc = subprocess.run(
            ["node", "-e", script],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
        res = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertGreater(res["filtered"], 150000)
        self.assertLessEqual(res["noneCount"], 4002)
        self.assertEqual(res["maxV"], 99999)
        self.assertEqual(res["minV"], -88888)
        self.assertGreaterEqual(res["monthCount"], 1)
        self.assertLessEqual(res["monthCount"], 12)
        self.assertEqual(res["smallOrder"], [10, 20, 30])
        self.assertLess(res["noneMs"], 500)
        self.assertLess(res["monthMs"], 500)

    def test_echarts_export_forces_clean_redraw_for_dense_series(self):
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(
            "var canMerge=!forceFresh&&!!chart.__lytrizeHasPainted&&chart.__lytrizeStructSig===nextSig&&ptCount<2500;",
            src,
        )

    def test_polars_raw_timeseries_single_collect_and_iso_fast_path(self):
        pcs = (ROOT / "backend/services/polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn('pl.col("__pos").gather(pl.col("__metric").arg_min()).first().alias("__lo_pos")', pcs)
        self.assertIn('pl.col("__pos").gather(pl.col("__metric").arg_max()).first().alias("__hi_pos")', pcs)
        pe = (ROOT / "backend/services/polars_engine.py").read_text(encoding="utf-8")
        self.assertIn("if iso_only:", pe)
        dp = (ROOT / "desktop/pages/dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("SlicerPushdownWorker failed (token=%s): %s", dp)


if __name__ == "__main__":
    unittest.main()
