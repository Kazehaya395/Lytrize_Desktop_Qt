"""Regression tests for R193: chart font and theme sync across Visual Lab and Board Canvas."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


class TestChartFontThemeSyncR193(unittest.TestCase):
    """Verify contrast-aware chart ink and theme sync across cards and modes."""

    def test_hex_card_theme_parses_hex_rgb_and_named_colors(self):
        from modules.echarts_export import _hex_card_theme

        self.assertEqual(_hex_card_theme("#ffffff"), "light")
        self.assertEqual(_hex_card_theme("#fff"), "light")
        self.assertEqual(_hex_card_theme("white"), "light")
        self.assertEqual(_hex_card_theme("rgb(255, 255, 255)"), "light")
        self.assertEqual(_hex_card_theme("rgba(248, 250, 252, 0.95)"), "light")
        self.assertEqual(_hex_card_theme("#1a1a1d"), "dark")
        self.assertEqual(_hex_card_theme("black"), "dark")
        self.assertEqual(_hex_card_theme("rgb(16, 26, 53)"), "dark")
        self.assertEqual(_hex_card_theme("rgba(0, 0, 0, 0)"), "")
        self.assertEqual(_hex_card_theme(""), "")

    def test_board_to_html_emits_card_theme_without_report_style_and_per_page(self):
        from modules.board_model import make_board
        from modules.echarts_export import board_to_html

        model = {
            "schema_version": 1,
            "kind": "chart",
            "uid": "c-r193",
            "chart_type": "categorical",
            "title": "Mean max_temp_c by city",
            "data": {
                "dimensions": ["Rome", "Athens"],
                "series": [{"id": "s0", "name": "max_temp_c", "values": [23.1, 22.9]}],
            },
            "display": {
                "theme_mode": "dark",
                "text_color": "auto",
                "palette_mode": "auto",
                "typography": {
                    "header_color": "auto",
                    "axis_tick_color": "auto",
                    "axis_title_color": "auto",
                },
            },
        }
        board_light = make_board(
            [{
                "id": "c-r193",
                "kind": "chart",
                "geometry": {"x": 0, "y": 0, "w": 800, "h": 400},
                "properties": {"chart_model": model, "visible": True, "z_index": 1},
            }],
            style={
                "background": "#4ea9ac",
                "card": "#ffffff",
                "border": "#d4dbe7",
                "text": "#1e293b",
                "accent": "#2563eb",
            },
            background={"color": "#4ea9ac", "image_data_uri": ""},
        )

        # Single-page without report_style must still emit data-ly-card-theme="light"
        html_no_rs = board_to_html(board_light, editor=True, report_style=None)
        m1 = re.search(r'<section class="tile chart-card[^>]*>', html_no_rs)
        self.assertIsNotNone(m1)
        self.assertIn('data-ly-card-theme="light"', m1.group(0))

        # Multi-page with light page override over dark global report_style
        html_mp = board_to_html(
            None,
            editor=False,
            report_style={"ex_bg": "#0f0f10", "ex_card": "#1a1a1d", "ex_text": "#e4e4e7"},
            pages=[{
                "id": "p1",
                "name": "Overview",
                "document": board_light,
                "theme": {"ex_bg": "#4ea9ac", "ex_card": "#ffffff"},
            }],
        )
        m2 = re.search(r'<section class="tile chart-card[^>]*>', html_mp)
        self.assertIsNotNone(m2)
        self.assertIn('data-ly-card-theme="light"', m2.group(0))

    def test_adapter_contrast_and_theme_sync_in_node(self):
        adapter_js = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"
        script = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const sandbox = {
  window: {}, console, Math, Number, String, Array, Object, Boolean, RegExp, Date,
  JSON, isFinite, isNaN, parseInt, parseFloat,
};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const adapter = sandbox.window.LytrizeEChartsAdapter;

function relLum(hex) {
  const h = hex.replace('#', '');
  const rgb = [parseInt(h.slice(0,2),16), parseInt(h.slice(2,4),16), parseInt(h.slice(4,6),16)];
  const ch = rgb.map(v => { const c = v/255; return c <= 0.03928 ? c/12.92 : Math.pow((c+0.055)/1.055, 2.4); });
  return 0.2126*ch[0] + 0.7152*ch[1] + 0.0722*ch[2];
}
function ratio(hexA, hexB) {
  const a = relLum(hexA), b = relLum(hexB);
  return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
}

function makeRoot({ cardTheme, cardInlineBg, cardCompBg, docTheme }) {
  const htmlEl = {
    getAttribute: (k) => k === 'data-ly-theme-mode' ? (docTheme || null) : null,
    parentElement: null,
  };
  const cardEl = {
    classList: { contains: (c) => c === 'tile' || c === 'chart-card' },
    style: { backgroundColor: cardInlineBg || '' },
    getAttribute: (k) => k === 'data-ly-card-theme' ? (cardTheme || null) : null,
    parentElement: htmlEl,
    _bg: cardCompBg || 'rgba(0, 0, 0, 0)',
  };
  const rootEl = {
    classList: { contains: (c) => c === 'chart' },
    style: { backgroundColor: '' },
    getAttribute: () => null,
    parentElement: cardEl,
    _bg: 'rgba(0, 0, 0, 0)',
  };
  sandbox.getComputedStyle = (el) => ({ backgroundColor: el._bg || 'rgba(0, 0, 0, 0)' });
  return rootEl;
}

const baseModel = () => ({
  schema_version: 1,
  kind: 'chart',
  uid: 'c1',
  chart_type: 'categorical',
  title: 'Mean max_temp_c by city',
  data: {
    dimensions: ['Rome', 'Athens', 'Lisbon'],
    series: [
      { id: 's0', name: 'max_temp_c', values: [23.1, 22.9, 22.6] },
      { id: 's1', name: 'min_temp_c', values: [12.1, 11.9, 11.6] },
    ],
  },
  display: {
    theme_mode: 'dark',
    text_color: 'auto',
    palette_mode: 'auto',
    legend: { show: true, position: 'top' },
    typography: {
      header_color: 'auto',
      axis_tick_color: 'auto',
      axis_title_color: 'auto',
      legend_item_color: 'auto',
      tooltip_color: 'auto',
    },
  },
});

// 1. Dark-mode chart on white card with stale data-ly-card-theme="dark" but inline #ffffff
const m1 = baseModel();
const opt1 = adapter.buildOption(m1, 520, 340, makeRoot({
  cardTheme: 'dark', cardInlineBg: '#ffffff', cardCompBg: 'rgb(26, 26, 29)', docTheme: 'dark',
}));

// 2. Dark preset unmapped pastel colors (#eafaf5, #b8c6e6, #eef3f8) on white card
const m2 = baseModel();
m2.display.typography.header_color = '#eafaf5';
m2.display.typography.axis_tick_color = '#b8c6e6';
m2.display.typography.axis_title_color = '#eef3f8';
m2.display.typography.legend_item_color = '#f7f3e8';
const opt2 = adapter.buildOption(m2, 520, 340, makeRoot({
  cardTheme: 'light', cardInlineBg: '#ffffff', cardCompBg: 'rgb(255, 255, 255)', docTheme: 'dark',
}));

// 3. Light-mode dark inks (#111827, #3f2e10) on dark card (#1a1a1d)
const m3 = baseModel();
m3.display.theme_mode = 'light';
m3.display.typography.header_color = '#111827';
m3.display.typography.axis_tick_color = '#3f2e10';
m3.display.typography.legend_item_color = '#0f172a';
const opt3 = adapter.buildOption(m3, 520, 340, makeRoot({
  cardTheme: 'dark', cardInlineBg: '#1a1a1d', cardCompBg: 'rgb(26, 26, 29)', docTheme: 'light',
}));

// 4. Intentional chromatic user colors survive untouched on white card
const m4 = baseModel();
m4.display.typography.header_color = '#4f46e5';
m4.display.typography.axis_tick_color = '#dc2626';
const opt4 = adapter.buildOption(m4, 520, 340, makeRoot({
  cardTheme: 'light', cardInlineBg: '#ffffff', cardCompBg: 'rgb(255, 255, 255)', docTheme: 'dark',
}));

console.log(JSON.stringify({
  c1: {
    title: opt1.title.textStyle.color,
    xAxis: opt1.xAxis.axisLabel.color,
    legend: opt1.legend.textStyle.color,
    bar0: opt1.color[0],
    titleContrast: ratio(opt1.title.textStyle.color, '#ffffff'),
  },
  c2: {
    title: opt2.title.textStyle.color,
    xAxis: opt2.xAxis.axisLabel.color,
    legend: opt2.legend.textStyle.color,
    titleContrast: ratio(opt2.title.textStyle.color, '#ffffff'),
    axisContrast: ratio(opt2.xAxis.axisLabel.color, '#ffffff'),
    legendContrast: ratio(opt2.legend.textStyle.color, '#ffffff'),
  },
  c3: {
    title: opt3.title.textStyle.color,
    xAxis: opt3.xAxis.axisLabel.color,
    legend: opt3.legend.textStyle.color,
    bar0: opt3.color[0],
    titleContrast: ratio(opt3.title.textStyle.color, '#1a1a1d'),
    axisContrast: ratio(opt3.xAxis.axisLabel.color, '#1a1a1d'),
  },
  c4: {
    title: opt4.title.textStyle.color,
    xAxis: opt4.xAxis.axisLabel.color,
  },
}));
"""
        proc = subprocess.run(
            ["node", "-e", script, str(adapter_js)],
            capture_output=True, text=True, check=True,
        )
        res = json.loads(proc.stdout)

        # Case 1: inline white beats stale data-ly-card-theme="dark" and uses light palette
        self.assertGreaterEqual(res["c1"]["titleContrast"], 4.5)
        self.assertEqual(res["c1"]["bar0"], "#4f46e5")

        # Case 2: unmapped dark-preset colors remapped to high contrast on white card
        self.assertGreaterEqual(res["c2"]["titleContrast"], 4.5)
        self.assertGreaterEqual(res["c2"]["axisContrast"], 4.5)
        self.assertGreaterEqual(res["c2"]["legendContrast"], 4.5)

        # Case 3: dark inks remapped to high contrast on dark card and uses dark palette
        self.assertGreaterEqual(res["c3"]["titleContrast"], 4.5)
        self.assertGreaterEqual(res["c3"]["axisContrast"], 4.5)
        self.assertEqual(res["c3"]["bar0"], "#818cf8")

        # Case 4: intentional chromatic user colors survive untouched
        self.assertEqual(res["c4"]["title"], "#4f46e5")
        self.assertEqual(res["c4"]["xAxis"], "#dc2626")

    def test_analysis_page_syncs_bridge_theme_mode_on_toggle(self):
        src = (ROOT / "desktop" / "pages" / "analysis_page.py").read_text(encoding="utf-8")
        self.assertIn('stored_charts = self.bridge.get("charts", []) or []', src)
        self.assertIn('disp["theme_mode"] = norm_mode', src)


if __name__ == "__main__":
    unittest.main()
