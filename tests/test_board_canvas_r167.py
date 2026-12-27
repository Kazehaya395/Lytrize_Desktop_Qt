"""tests/test_board_canvas_r167.py -- Regression & feature tests for Round 167.

Covers:
1. BoardHistory capturing and restoring story_cards + undo/redo repaint wiring.
2. Story dynamic text resolver (metrics, preset top/bottom/agg, safe formulas)
   and tooltip-bound chart hide/restore helpers.
3. KPI label_font_style / value_font_style in export HTML and live JS.
4. KPI / Slicer user-resized height preservation across full reloads.
5. 1-click Copy / Duplicate (same-page + cross-page) for KPIs, Slicers,
   Story Cards and Charts (including Visual Lab insertion right after source).
6. Story Card Hover Tooltip (text with BG transparency + Visual from Visual Lab).
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (str(ROOT), str(ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)


class _DummyBridge:
    def __init__(self, initial=None):
        self._data = dict(initial or {})

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self._data[key] = value


class TestBoardHistoryStoryCardsR167(unittest.TestCase):
    def test_capture_and_delta_include_story_cards(self):
        from services.board_history import (
            BoardHistory,
            capture_board_snapshot,
            is_geometry_only_delta,
        )

        bridge = _DummyBridge({
            "charts": [],
            "kpis": [{"label": "Cities", "value": "21"}],
            "slicers": [],
            "story_cards": [{"uid": "card_abc12345", "title": "Intro", "text": "Hello"}],
            "tile_geometry": {"card_abc12345": {"x": 0.0, "y": 0.0, "w": 0.4, "h": 200.0}, "__mode__": "free"},
        })
        before = capture_board_snapshot(bridge)
        self.assertIn("story_cards", before)
        self.assertEqual(len(before["story_cards"]), 1)

        hist = BoardHistory()
        hist.record(before, label="Remove story card")

        # Simulate deleting the story card
        bridge.set("story_cards", [])
        after = capture_board_snapshot(bridge)
        self.assertEqual(after["story_cards"], [])
        self.assertFalse(
            is_geometry_only_delta(before, after),
            "Deleting a story card must NOT be treated as a geometry-only delta",
        )

        restored = hist.undo(after)
        self.assertIsNotNone(restored)
        self.assertEqual(len(restored["story_cards"]), 1)
        self.assertEqual(restored["story_cards"][0]["uid"], "card_abc12345")


class TestStoryDynamicServiceR167(unittest.TestCase):
    def test_tooltip_bound_chart_uids_hide_and_restore(self):
        from services.story_dynamic_service import tooltip_bound_chart_uids

        cards = [
            {"uid": "card_1", "tooltip": {"mode": "chart", "chart_uid": "ch_101", "bg_opacity": 85}},
            {"uid": "card_2", "tooltip": {"mode": "text", "text": "Notes", "chart_uid": "ch_999"}},
            {"uid": "card_3"},
        ]
        self.assertEqual(tooltip_bound_chart_uids(cards), {"ch_101"})
        # Removing card_1 releases ch_101
        self.assertEqual(tooltip_bound_chart_uids(cards[1:]), set())

    def test_resolve_dynamic_tokens_agg_top_bottom_and_metric(self):
        from services.story_dynamic_service import resolve_dynamic_text

        rows = [
            {"city": "Seville", "solar": 6.8, "temp": 39.5},
            {"city": "Seville", "solar": 6.4, "temp": 37.5},
            {"city": "Berlin", "solar": 3.1, "temp": 24.0},
            {"city": "Madrid", "solar": 5.9, "temp": 42.3},
        ]

        text = (
            "Best solar: {{top:city by solar agg=mean}} | "
            "Peak temp city: {{top_name:city by temp agg=max}} "
            "({{agg:max(temp)}} C) | "
            "Lowest solar: {{bottom_name:city by solar agg=mean}} | "
            "Metric: {{metric:Total_Solar}}"
        )
        out = resolve_dynamic_text(
            text,
            rows=rows,
            metric_evaluator=lambda name: "22.2" if name == "Total_Solar" else None,
        )
        self.assertIn("Seville", out)
        self.assertIn("Madrid", out)
        self.assertIn("42.3", out)
        self.assertIn("Berlin", out)
        self.assertIn("22.2", out)

    def test_resolve_dynamic_formula_blocks_unsafe_code(self):
        from services.story_dynamic_service import resolve_dynamic_text

        rows = [{"a": 10, "b": 5}, {"a": 20, "b": 15}]
        safe = resolve_dynamic_text("Sum ratio: {{formula:sum(a) / sum(b)}}", rows=rows)
        self.assertIn("1.5", safe)

        unsafe = resolve_dynamic_text("Bad: {{formula:__import__('os').system('echo pwn')}}", rows=rows)
        self.assertNotIn("pwn", unsafe)
        self.assertIn("--", unsafe)

    def test_resolve_story_cards_preserves_raw_template(self):
        from services.story_dynamic_service import resolve_story_cards

        rows = [{"city": "Seville", "solar": 6.6}]
        cards = [{
            "uid": "card_1",
            "title": "Top: {{top_name:city by solar agg=mean}}",
            "text": "Solar max {{agg:max(solar)}}",
            "tooltip": {"mode": "text", "text": "Best is {{top:city by solar agg=mean}}"},
        }]
        res = resolve_story_cards(cards, rows=rows)
        self.assertEqual(res[0]["title"], "Top: {{top_name:city by solar agg=mean}}")
        self.assertEqual(res[0]["_resolved_title"], "Top: Seville")
        self.assertIn("6.6", res[0]["_resolved_text"])
        self.assertIn("Seville", res[0]["tooltip"]["_resolved_text"])


class TestKpiFontStyleAndExportR167(unittest.TestCase):
    def test_kpi_font_style_and_preserved_height_in_export(self):
        from modules.board_model import make_board, make_board_object
        from modules.echarts_export import board_to_html

        kpi_obj = make_board_object(
            "kpi:0",
            "kpi",
            {"x": 40.0, "y": 40.0, "w": 240.0, "h": 70.0},
            {
                "index": 0,
                "label": "Cities",
                "value": "21",
                "style": {
                    "label_font_style": "italic",
                    "value_font_style": "bold_italic",
                    "val_size": 14,
                },
            },
        )
        board = make_board([kpi_obj], metadata={"width": 1600, "height": 900})
        html = board_to_html(board, editor=True)
        self.assertIn("font-style:italic", html)
        self.assertIn("font-weight:700", html)
        self.assertIn('data-ly-nostyle-fstyle="1"', html)
        # User-resized compact height (70px) must not be inflated to a larger default
        self.assertIn("height:70px", html)

    def test_story_card_hover_tooltip_text_and_chart_rendering(self):
        from modules.board_model import make_board, make_board_object
        from modules.echarts_export import board_to_html

        txt_obj = make_board_object(
            "card_tip_txt",
            "story",
            {"x": 40.0, "y": 40.0, "w": 360.0, "h": 180.0},
            {
                "uid": "card_tip_txt",
                "title": "Solar Summary",
                "text": "Hover for details",
                "tooltip": {
                    "mode": "text",
                    "text": "Long note <script>alert(1)</script> with 6.6 avg",
                    "bg_color": "#0f172a",
                    "bg_opacity": 80,
                },
            },
        )
        vis_obj = make_board_object(
            "card_tip_vis",
            "story",
            {"x": 440.0, "y": 40.0, "w": 360.0, "h": 180.0},
            {
                "uid": "card_tip_vis",
                "title": "City Chart Trigger",
                "text": "Hover to view chart",
                "tooltip": {
                    "mode": "chart",
                    "chart_uid": "ch_hidden_1",
                    "bg_color": "#111827",
                    "bg_opacity": 92,
                    "width": 480,
                    "height": 320,
                    "_chart_model": {
                        "schema_version": 1,
                        "kind": "chart",
                        "chart_type": "bar",
                        "title": "Hidden Solar Chart",
                        "data": {"categories": ["Seville", "Madrid"], "series": [{"name": "Solar", "data": [6.6, 5.9]}]},
                    },
                },
            },
        )
        board = make_board([txt_obj, vis_obj], metadata={"width": 1600, "height": 900})
        html = board_to_html(board, editor=True)
        self.assertIn("ly-story-tooltip", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)
        self.assertIn("ly-tip-chart", html)
        self.assertIn("Hidden Solar Chart", html)
        self.assertIn("__lytrizeBindStoryTooltips", html)


class TestEditorButtonsAndShortcutsR167(unittest.TestCase):
    def test_report_editor_has_duplicate_buttons_and_ctrl_z_forwarder(self):
        editor_src = (ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        for action in ("kpi-duplicate", "slicer-duplicate", "story-duplicate", "chart-duplicate"):
            self.assertIn(action, editor_src, f"Missing hover button action {action}")
        self.assertIn("historyRequested", editor_src)
        self.assertIn("label_font_style", editor_src)
        self.assertIn("value_font_style", editor_src)
        self.assertIn("__lytrizeBindStoryTooltips", editor_src)

    def test_dashboard_page_wires_duplicate_undo_and_tooltip_hooks(self):
        dp_src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        for token in (
            "_on_duplicate_kpi",
            "_on_duplicate_slicer",
            "_on_duplicate_story_card",
            "_on_duplicate_chart",
            "_pick_copy_target_page",
            "_prepare_story_cards_for_render",
            "tooltip_bound_chart_uids",
            'self.bridge.set("story_cards", copy.deepcopy(snap.get("story_cards") or []))',
        ):
            self.assertIn(token, dp_src, f"Missing expected wiring {token} in dashboard_page.py")


    def test_kpi_duplicate_uses_bare_digit_key_and_preview_auto_aligns_left(self):
        dp_src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        # _current_geometry reads KPI tiles strictly by bare digit key str(new_idx)
        self.assertIn("stored[str(new_idx)] = new_g", dp_src)
        self.assertIn("tg[str(new_idx)] = new_g", dp_src)
        self.assertNotIn('stored[f"kpi:{new_idx}"] = new_g', dp_src)
        self.assertNotIn('tg[f"kpi:{new_idx}"] = new_g', dp_src)

        kd_src = (ROOT / "desktop" / "widgets" / "kpi_dialog.py").read_text(encoding="utf-8")
        self.assertIn('str(ov.get("val_align") or "left")', kd_src)
        self.assertIn('str(ov.get("label_align") or "left")', kd_src)

    def test_story_card_dialog_has_synced_radius_and_padding_on_text_tab(self):
        sc_src = (ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for token in ("self.spn_text_radius", "self.spn_text_padding", "_on_radius_changed", "_on_padding_changed"):
            self.assertIn(token, sc_src, f"Missing {token} in story_card_dialog.py")

    def test_story_card_and_tooltip_font_family_and_style_render_in_export(self):
        from modules.board_model import make_board, make_board_object
        from modules.echarts_export import board_to_html

        obj = make_board_object(
            "card_font_1",
            "story",
            {"x": 20.0, "y": 20.0, "w": 360.0, "h": 160.0},
            {
                "uid": "card_font_1",
                "title": "Climate Indicator",
                "text": "Mean solar radiation",
                "font_family": "Georgia",
                "title_font_style": "bold_italic",
                "font_style": "italic",
                "tooltip": {
                    "mode": "text",
                    "text": "Detailed hover breakdown",
                    "bg_color": "#0f172a",
                    "bg_opacity": 88,
                    "font_family": "Roboto",
                    "font_style": "bold",
                    "font_size": 15,
                },
            },
        )
        html = board_to_html(make_board([obj]), editor=True)
        self.assertIn("font-family:'Georgia',sans-serif", html)
        self.assertIn("font-weight:700;font-style:italic", html)
        self.assertIn("font-family:'Roboto',sans-serif", html)
        self.assertIn("font-size:15px", html)

        sc_src = (ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for tok in ("cmb_font_family", "cmb_title_font_style", "cmb_body_font_style", "cmb_tip_font_family", "cmb_tip_font_style"):
            self.assertIn(tok, sc_src)

    def test_story_card_dialog_has_live_text_previews_on_text_and_tooltip_tabs(self):
        sc_src = (ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for tok in (
            "_story_preview_box",
            "lbl_story_prev_title",
            "lbl_story_prev_body",
            "_tip_preview_box",
            "lbl_tip_prev_body",
            "_refresh_story_preview",
            "_refresh_tip_preview",
        ):
            self.assertIn(tok, sc_src, f"Missing {tok} in story_card_dialog.py")

if __name__ == "__main__":
    unittest.main()
