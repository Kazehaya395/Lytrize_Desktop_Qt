"""Regression tests for R187: heavy GIF drag performance and chart ink on light cards."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from modules import echarts_export, report_editor
from services.board_history import BoardHistory


class TestBoardHistoryMediaInterning(unittest.TestCase):
    def test_heavy_gif_is_interned_fast_and_restored_verbatim(self) -> None:
        gif_uri = "data:image/gif;base64," + ("R0lGODlhAQABAIAAAP///wAA" * 80000)  # ~1.92 MB
        self.assertGreater(len(gif_uri), 1_500_000)

        hist = BoardHistory(max_steps=100, max_memory_steps=8, coalesce_ms=0.0, use_disk_cache=True)
        try:
            t0 = time.monotonic()
            for step in range(30):
                snap = {
                    "tile_geometry": {"chart_1": {"x": 0.1 + step * 0.01, "y": 40 + step, "w": 0.5, "h": 360}},
                    "story_cards": [{"id": "card_1", "image_uri": gif_uri}],
                    "pages": {
                        "active": "p1",
                        "pages": [{"id": "p1", "name": "Solar"}],
                        "page_cards": {"p1": [{"id": "card_1", "image_uri": gif_uri}]},
                        "page_themes": {"p1": {"ex_bg": "#4aa3a2", "ex_card": "#ffffff", "ex_tab_image": gif_uri}},
                    },
                    "kpis": [],
                    "slicers": [],
                    "chart_notes": {},
                    "charts": [],
                }
                self.assertTrue(hist.record(snap, label=f"Move {step}", now=float(step)))
            elapsed = time.monotonic() - t0

            # With content-addressed interning, 30 snapshots stay tiny instead of ~170 MB.
            self.assertLess(hist.total_bytes - hist.media_pool_bytes, 250_000)
            self.assertLess(hist.total_bytes, len(gif_uri) + 250_000)
            self.assertEqual(len(hist._media_pool), 1)
            self.assertLess(elapsed, 5.0)
            self.assertGreater(hist.disk_entry_count, 0)

            # Undo across both RAM and disk-spilled entries must hydrate the exact GIF verbatim.
            current = {"tile_geometry": {"chart_1": {"x": 0.9, "y": 500, "w": 0.5, "h": 360}}}
            restored = None
            for _ in range(25):
                restored = hist.undo(current)
                self.assertIsNotNone(restored)
                current = restored
            assert restored is not None
            self.assertEqual(restored["story_cards"][0]["image_uri"], gif_uri)
            self.assertEqual(restored["pages"]["page_cards"]["p1"][0]["image_uri"], gif_uri)
            self.assertEqual(restored["pages"]["page_themes"]["p1"]["ex_tab_image"], gif_uri)

            # Redo restores verbatim too.
            redone = hist.redo(current)
            self.assertIsNotNone(redone)
            assert redone is not None
            self.assertEqual(redone["story_cards"][0]["image_uri"], gif_uri)

            hist.clear()
            self.assertEqual(len(hist._media_pool), 0)
        finally:
            hist.close()


class TestReportEditorCompositorDrag(unittest.TestCase):
    def test_free_and_grid_editor_js_syntax_and_compositor_hooks(self) -> None:
        js_free = report_editor.editor_js(mode="free")
        js_grid = report_editor.editor_js(mode="grid")

        self.assertIn("contain: layout style;", report_editor.EDITOR_CSS)
        self.assertIn("will-change: transform;", report_editor.EDITOR_CSS)
        self.assertIn("requestAnimationFrame(applyDragFrame)", js_free)
        self.assertIn("translate3d(", js_free)
        self.assertIn("overlapHit(el, rectOverride)", js_free)
        self.assertIn("d.mode !== 'move' || !FREE", js_free)

        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed in this environment")
        with tempfile.TemporaryDirectory() as tmp:
            for name, code in (("free.js", js_free), ("grid.js", js_grid)):
                scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", code)
                body = "\n".join(sc for sc in scripts if sc.strip())
                self.assertTrue(body.strip())
                p = Path(tmp) / name
                p.write_text(body, encoding="utf-8")
                res = subprocess.run([node, "--check", str(p)], capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, f"JS syntax error in {name}: {res.stderr}")


class TestChartInkOnLightCardOverDarkCanvas(unittest.TestCase):
    def test_chart_tile_html_and_injection_emit_card_theme(self) -> None:
        sample_model = {
            "schema_version": 1,
            "kind": "chart",
            "uid": "chart_temp",
            "chart_type": "time_series",
            "title": "Temperature Variation",
            "data": {"x": ["Jan", "Feb"], "series": [{"id": "s0", "name": "max_temp_c", "values": [4.9, 6.07]}]},
            "display": {},
        }
        obj = {
            "id": "chart_temp",
            "kind": "chart",
            "geometry": {"x": 40, "y": 40, "w": 640, "h": 360},
            "properties": {"chart_model": sample_model, "z_index": 10},
        }

        html_light, _ = echarts_export.chart_tile_html(obj, "0", 1600.0, 10, card_bg="#ffffff")
        self.assertIn('data-ly-card-theme="light"', html_light)

        html_dark, _ = echarts_export.chart_tile_html(obj, "0", 1600.0, 10, card_bg="#1b2245")
        self.assertIn('data-ly-card-theme="dark"', html_dark)

        frags = echarts_export.chart_fragments_for_injection(
            [("chart_temp", "Temperature Variation", sample_model)],
            {"chart_temp": {"x": 0.1, "y": 40, "w": 0.5, "h": 360}},
            state={"ex_card": "#ffffff"},
        )
        self.assertIsNotNone(frags)
        assert frags is not None
        self.assertIn('data-ly-card-theme="light"', frags[0]["html"])

        # Live style application must redraw charts when card or canvas background changes.
        style_js = (BACKEND / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("window.__lytrizeDrawChart(k,true)", style_js)

    def test_adapter_uses_card_luminance_over_dark_canvas_theme(self) -> None:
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

function makeNode(attrs, classes, bg, parent) {
  return {
    parentElement: parent || null,
    classList: { contains: (c) => (classes || []).indexOf(c) >= 0 },
    getAttribute: (k) => (attrs && Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    __bg: bg || 'rgba(0, 0, 0, 0)',
  };
}

const sandbox = {
  window: {},
  getComputedStyle: (n) => ({ backgroundColor: (n && n.__bg) || 'rgba(0, 0, 0, 0)' }),
  console,
};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);

const adapter = sandbox.LytrizeEChartsAdapter;
const model = {
  schema_version: 1,
  kind: 'chart',
  uid: 'chart_temp',
  chart_type: 'time_series',
  title: 'Temperature Variation',
  data: {
    x: ['January', 'February', 'March'],
    series: [{ name: 'max_temp_c', values: [4.9, 6.07, 11.81] }],
  },
  display: { theme_mode: 'light', show_data_labels: true },
  legend: { show: true },
  typography: {},
};

// 1. Teal/dark canvas (html data-ly-theme-mode="dark") + white card (data-ly-card-theme="light")
const htmlDark = makeNode({ 'data-ly-theme-mode': 'dark' }, [], 'rgb(74, 163, 162)', null);
const cardLightAttr = makeNode({ 'data-ly-card-theme': 'light' }, ['tile', 'chart-card'], 'rgb(255, 255, 255)', htmlDark);
const root1 = makeNode({}, ['chart'], 'rgba(0, 0, 0, 0)', cardLightAttr);
const opt1 = adapter.buildOption(model, 600, 320, root1);

// 2. Teal/dark canvas + white card WITHOUT data-ly-card-theme attribute (computed bg must still win!)
const cardLightComputed = makeNode({}, ['tile', 'chart-card'], 'rgb(255, 255, 255)', htmlDark);
const root2 = makeNode({}, ['chart'], 'rgba(0, 0, 0, 0)', cardLightComputed);
const opt2 = adapter.buildOption(model, 600, 320, root2);

// 3. Dark card on light canvas
const htmlLight = makeNode({ 'data-ly-theme-mode': 'light' }, [], 'rgb(248, 250, 252)', null);
const cardDark = makeNode({ 'data-ly-card-theme': 'dark' }, ['tile', 'chart-card'], 'rgb(27, 34, 69)', htmlLight);
const root3 = makeNode({}, ['chart'], 'rgba(0, 0, 0, 0)', cardDark);
const opt3 = adapter.buildOption(model, 600, 320, root3);

// 4. Transparent card on dark canvas falls back to dark canvas theme
const cardTrans = makeNode({}, ['tile', 'chart-card'], 'rgba(0, 0, 0, 0)', htmlDark);
const root4 = makeNode({}, ['chart'], 'rgba(0, 0, 0, 0)', cardTrans);
const opt4 = adapter.buildOption(model, 600, 320, root4);

function pick(opt) {
  const t = Array.isArray(opt.title) ? opt.title[0] : opt.title;
  const x = Array.isArray(opt.xAxis) ? opt.xAxis[0] : opt.xAxis;
  const leg = Array.isArray(opt.legend) ? opt.legend[0] : opt.legend;
  const s = (opt.series && opt.series[0]) || {};
  return {
    title: t && t.textStyle && t.textStyle.color,
    xAxis: x && x.axisLabel && x.axisLabel.color,
    legend: leg && leg.textStyle && leg.textStyle.color,
    label: s.label && s.label.color,
  };
}

console.log(JSON.stringify({ c1: pick(opt1), c2: pick(opt2), c3: pick(opt3), c4: pick(opt4) }));
"""
        run = subprocess.run([node, "-e", harness, str(adapter_path)], capture_output=True, text=True)
        self.assertEqual(run.returncode, 0, f"Node harness failed: {run.stderr}")
        out = json.loads(run.stdout.strip())

        for case_name in ("c1", "c2"):
            self.assertEqual(out[case_name]["title"], "#111827", f"{case_name} title should be dark ink")
            self.assertEqual(out[case_name]["xAxis"], "#111827", f"{case_name} xAxis should be dark ink")
            self.assertEqual(out[case_name]["legend"], "#111827", f"{case_name} legend should be dark ink")
            self.assertEqual(out[case_name]["label"], "#111827", f"{case_name} label should be dark ink")

        for case_name in ("c3", "c4"):
            self.assertEqual(out[case_name]["title"], "#f8fafc", f"{case_name} title should be light ink")
            self.assertEqual(out[case_name]["xAxis"], "#f8fafc", f"{case_name} xAxis should be light ink")
            self.assertEqual(out[case_name]["legend"], "#f8fafc", f"{case_name} legend should be light ink")
            self.assertEqual(out[case_name]["label"], "#f8fafc", f"{case_name} label should be light ink")


if __name__ == "__main__":
    unittest.main()
