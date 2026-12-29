"""Targeted R196 verification tests:
1. Dropdown slicer <select> value color preservation in applyStyle()
2. Duplicated slicer UID regeneration (same-page & defensive dedup)
3. Per-chart Notes Typography initial HTML + live applyStyle() + BoardHistory Undo/Redo
4. Per-chart BoardChartStylePanel (native color pickers, live background/border/text, Visual Lab sync)
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class _DummyBridge:
    def __init__(self, initial=None):
        self._store = dict(initial or {})

    def get(self, key, default=None):
        return self._store.get(key, default)

    def set(self, key, value):
        self._store[key] = value


class TestR196BoardSlicersNotesAndChartStyle(unittest.TestCase):
    def test_dropdown_slicer_nostyle_guard_in_echarts_export(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("if(!ctrl.hasAttribute('data-ly-nostyle-color')&&!bodyNoCol)", src)
        self.assertIn("function _slicerCardThemeIsLight(node)", src)
        self.assertIn("function _slicerOptColors(ctrl)", src)

    def test_duplicate_slicer_always_regenerates_uid(self) -> None:
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        fn_start = src.index("def _on_duplicate_slicer(")
        fn_body = src[fn_start:fn_start + 1200]
        uid_pos = fn_body.index('cloned["uid"] = f"slicer-{uuid.uuid4().hex[:8]}"')
        if_pos = fn_body.index("if target_pid == active_pid:")
        self.assertLess(uid_pos, if_pos, "cloned['uid'] must be regenerated BEFORE same-page branch")
        self.assertIn("seen_uids: set[str] = set()", src)

    def test_chart_tile_html_emits_inline_note_style_and_card_style(self) -> None:
        from backend.modules.echarts_export import chart_tile_html

        obj = {
            "id": "chart-1",
            "properties": {
                "notes": "Key insight note",
                "chart_model": {
                    "schema_version": 1,
                    "kind": "chart",
                    "uid": "chart-1",
                    "chart_type": "bar",
                    "title": "Demo Bar",
                    "data": {
                        "dimensions": ["A", "B"],
                        "series": [{"id": "s0", "name": "Val", "values": [10, 20]}],
                    },
                    "display": {},
                    "theme": {},
                },
            },
            "geometry": {"x": 0.0, "y": 0.0, "w": 0.5, "h": 300.0},
        }
        html, _model = chart_tile_html(
            obj,
            key="0",
            width=1200.0,
            card_bg="#ffffff",
            note_style={
                "background_mode": "custom",
                "bg": "#fffbeb",
                "bg_opacity": 50,
                "border": "#f59e0b",
                "color": "#111827",
                "size": 14,
                "font": "Inter",
                "style": "Bold Italic",
            },
            card_style={
                "bg_mode": "custom",
                "bg_color": "#1e293b",
                "bg_opacity": 80,
                "border_mode": "custom",
                "border_color": "#38bdf8",
                "border_width": 2,
                "radius": 14,
            },
        )
        self.assertIn('data-note-uid="chart-1"', html)
        self.assertIn("background-color:rgba(255,251,235,0.500)", html)
        self.assertIn("border:1px solid #f59e0b", html)
        self.assertIn("color:#111827", html)
        self.assertIn("font-weight:700", html)
        self.assertIn("font-style:italic", html)
        self.assertIn("background-color:rgba(30,41,59,0.800)", html)
        self.assertIn("border:2px solid #38bdf8", html)
        self.assertIn("border-radius:14px", html)
        self.assertIn('data-ly-nostyle-bg="1"', html)
        self.assertIn('data-ly-nostyle-bd="1"', html)
        self.assertIn('data-ly-nostyle-radius="1"', html)
        self.assertIn('data-ly-card-theme="dark"', html)

    def test_board_history_captures_notes_and_chart_card_styles(self) -> None:
        from backend.services.board_history import capture_board_snapshot, is_geometry_only_delta

        bridge = _DummyBridge({
            "charts": [],
            "kpis": [],
            "slicers": [],
            "story_cards": [],
            "chart_notes": {},
            "tile_geometry": {},
            "ex_notes_font": "Inter",
            "ex_notes_size": 12,
            "ex_notes_color": "#111111",
            "ex_not_bg": "#ffffff",
            "ex_not_bg_opacity": 100,
            "ex_not_bd": "#cccccc",
            "ex_chart_note_styles": {"c1": {"color": "#000000", "bg_opacity": 0}},
            "ex_chart_card_styles": {"c1": {"bg_mode": "transparent", "border_mode": "none"}},
        })
        snap1 = capture_board_snapshot(bridge)
        self.assertEqual(snap1["ex_chart_note_styles"]["c1"]["bg_opacity"], 0)
        self.assertEqual(snap1["ex_chart_card_styles"]["c1"]["bg_mode"], "transparent")

        bridge.set("ex_chart_card_styles", {"c1": {"bg_mode": "custom", "bg_color": "#0f172a"}})
        snap2 = capture_board_snapshot(bridge)
        self.assertFalse(is_geometry_only_delta(snap1, snap2))

    def test_report_editor_replaces_note_style_with_chart_style_and_emits_selection(self) -> None:
        src = (ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("act('chart-style')", src)
        self.assertNotIn("act('note-style')", src)
        self.assertIn("bridge.actionRequested(selUid, 'chart-select')", src)

    def test_board_chart_style_panel_has_color_pickers_and_visual_lab_sync(self) -> None:
        panel_src = (ROOT / "desktop" / "widgets" / "chart_style_panel.py").read_text(encoding="utf-8")
        tree = ast.parse(panel_src)
        classes = {n.name for n in tree.body if isinstance(n, ast.ClassDef)}
        self.assertIn("BoardChartStylePanel", classes)
        self.assertIn("QColorDialog.getColor", panel_src)
        self.assertIn("chart_style_changed = Signal(dict)", panel_src)

        dash_src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("def _open_board_chart_style(self, uid: str)", dash_src)
        self.assertIn("def _sync_notes_typography_controls(self)", dash_src)
        self.assertIn('"ex_chart_note_styles", "ex_chart_card_styles"', dash_src)
        self.assertNotIn('"ex_note_styles"', dash_src)

    def test_report_editor_js_syntax_valid_in_node(self) -> None:
        from backend.modules import report_editor as re_mod
        import re
        raw = re_mod.editor_js()
        blocks = re.findall(r"<script[^>]*>(.*?)</script>", raw, flags=re.S)
        js = "\n".join(b for b in blocks if b.strip())
        self.assertTrue(js)
        proc = subprocess.run(
            ["node", "--check"],
            input=js,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)


if __name__ == "__main__":
    unittest.main()
