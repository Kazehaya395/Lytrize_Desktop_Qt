"""Regression tests for R189 Phase 2: LTTB downsampling, ECharts fast paths and lazy mounting."""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from modules import echarts_export
from services.downsampling import DEFAULT_MAX_LINE_POINTS, downsample_chart_model, lttb_indices


class TestLTTBDownsamplingR189(unittest.TestCase):
    def test_lttb_indices_preserves_endpoints_and_spike_fast(self) -> None:
        n = 50_000
        ys = [math.sin(i * 0.01) * 10.0 for i in range(n)]
        ys[25_000] = 500.0  # Prominent spike that LTTB must retain

        t0 = time.monotonic()
        idxs = lttb_indices(ys, 2000)
        elapsed = time.monotonic() - t0

        self.assertEqual(len(idxs), 2000)
        self.assertEqual(idxs[0], 0)
        self.assertEqual(idxs[-1], n - 1)
        self.assertEqual(idxs, sorted(set(idxs)))
        self.assertIn(25_000, idxs)
        self.assertLess(elapsed, 2.0)

    def test_downsample_chart_model_synchronizes_multiseries_and_respects_opt_out(self) -> None:
        n = 10_000
        s1 = [[f"t{i}", float(i % 100)] for i in range(n)]
        s2 = [[f"t{i}", float((i * 3) % 100)] for i in range(n)]
        model = {
            "schema_version": 1,
            "kind": "chart",
            "uid": "ts_big",
            "chart_type": "time_series",
            "title": "High-Freq Telemetry",
            "data": {
                "series": [
                    {"id": "s1", "name": "Temp", "type": "line", "values": s1},
                    {"id": "s2", "name": "Load", "type": "line", "values": s2},
                ]
            },
            "display": {},
        }

        reduced = downsample_chart_model(model, max_points=1000)
        self.assertEqual(len(reduced["data"]["series"][0]["values"]), 1000)
        self.assertEqual(len(reduced["data"]["series"][1]["values"]), 1000)
        self.assertEqual(reduced["display"]["downsampled_from"], n)
        # Original model is untouched.
        self.assertEqual(len(model["data"]["series"][0]["values"]), n)
        # Timestamps stay synchronized across series.
        self.assertEqual(
            [p[0] for p in reduced["data"]["series"][0]["values"]],
            [p[0] for p in reduced["data"]["series"][1]["values"]],
        )

        # Opt-out via display.downsample=False
        opt_out = dict(model, display={"downsample": False})
        self.assertIs(downsample_chart_model(opt_out, max_points=1000), opt_out)

        # Non-line chart types are untouched.
        scatter = dict(model, chart_type="scatter_plot")
        self.assertIs(downsample_chart_model(scatter, max_points=1000), scatter)


class TestEChartsFastPathsAndLazyMountR189(unittest.TestCase):
    def test_chart_tile_html_downsamples_and_export_has_lazy_mount_hooks(self) -> None:
        n = DEFAULT_MAX_LINE_POINTS + 2000
        big_vals = [[f"d{i}", float(i)] for i in range(n)]
        model = {
            "schema_version": 1,
            "kind": "chart",
            "uid": "ts_export",
            "chart_type": "time_series",
            "title": "Dense Export",
            "data": {"series": [{"id": "s0", "name": "v", "type": "line", "values": big_vals}]},
            "display": {},
        }
        obj = {
            "id": "ts_export",
            "kind": "chart",
            "geometry": {"x": 0, "y": 0, "w": 640, "h": 360},
            "properties": {"chart_model": model},
        }
        _, rendered = echarts_export.chart_tile_html(obj, "0", 1600.0, 10, card_bg="#ffffff")
        self.assertIsNotNone(rendered)
        assert rendered is not None
        self.assertEqual(len(rendered["data"]["series"][0]["values"]), DEFAULT_MAX_LINE_POINTS)

        src = (BACKEND / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("ptCount<1500", src)
        self.assertIn("IntersectionObserver", src)
        self.assertIn("window.__lytrizeDrawAllNow=flushAllLazyCharts;", src)
        self.assertIn("beforeprint", src)

    def test_adapter_auto_enables_fast_paths_on_dense_charts(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        adapter_path = BACKEND / "assets" / "echarts" / "lytrize_adapter.js"
        syntax = subprocess.run([node, "--check", str(adapter_path)], capture_output=True, text=True)
        self.assertEqual(syntax.returncode, 0, syntax.stderr)

        harness = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const sandbox = { window: {}, console };
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);
const adapter = sandbox.LytrizeEChartsAdapter;

const denseScatterVals = Array.from({ length: 3500 }, (_, i) => [i, (i * 7) % 100]);
const scatterOpt = adapter.buildOption({
  schema_version: 1, kind: 'chart', uid: 'sc1', chart_type: 'scatter_plot', title: 'Big Scatter',
  data: { series: [{ id: 's0', name: 'Pts', values: denseScatterVals }] },
  display: {},
}, 600, 360, null);

const denseLineVals = Array.from({ length: 3500 }, (_, i) => ['t' + i, i % 50]);
const lineOpt = adapter.buildOption({
  schema_version: 1, kind: 'chart', uid: 'ln1', chart_type: 'time_series', title: 'Big Line',
  data: { series: [{ id: 's0', name: 'Trend', type: 'line', values: denseLineVals }] },
  display: {},
}, 600, 360, null);

const smallLineVals = Array.from({ length: 12 }, (_, i) => ['m' + i, i * 2]);
const smallOpt = adapter.buildOption({
  schema_version: 1, kind: 'chart', uid: 'ln2', chart_type: 'time_series', title: 'Small Line',
  data: { series: [{ id: 's0', name: 'Small', type: 'line', values: smallLineVals }] },
  display: {},
}, 600, 360, null);

console.log(JSON.stringify({
  scatterAnim: scatterOpt.animation,
  scatterLarge: scatterOpt.series[0].large,
  scatterProg: scatterOpt.series[0].progressive,
  lineAnim: lineOpt.animation,
  lineSampling: lineOpt.series[0].sampling,
  lineShowSymbol: lineOpt.series[0].showSymbol,
  lineProg: lineOpt.series[0].progressive,
  smallAnim: smallOpt.animation,
  smallSampling: smallOpt.series[0].sampling || null,
  smallShowSymbol: smallOpt.series[0].showSymbol,
}));
"""
        run = subprocess.run([node, "-e", harness, str(adapter_path)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, f"Node harness failed: {run.stderr}")
        out = json.loads(run.stdout.strip())

        self.assertFalse(out["scatterAnim"])
        self.assertTrue(out["scatterLarge"])
        self.assertEqual(out["scatterProg"], 4000)

        self.assertFalse(out["lineAnim"])
        self.assertEqual(out["lineSampling"], "lttb")
        self.assertFalse(out["lineShowSymbol"])
        self.assertEqual(out["lineProg"], 4000)

        self.assertTrue(out["smallAnim"])
        self.assertIsNone(out["smallSampling"])
        self.assertTrue(out["smallShowSymbol"])


if __name__ == "__main__":
    unittest.main()
