"""Regression tests for R172:
1. Page tab button background images must never leak onto other page buttons
   (in Qt _PageTabBar, on '+' new page creation, and in multi-page HTML export).
2. Multi-page switching uses bounded keep-alive per-page WebEngine slots in
   ReportCanvas and fast per-page render fingerprinting in DashboardPage.
"""

from __future__ import annotations

import ast
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPageTabImageIsolationR172(unittest.TestCase):
    """Verify per-page tab button background images never leak across buttons."""

    def test_paged_boards_html_does_not_leak_active_tab_image_to_other_pages(self) -> None:
        from modules.echarts_export import _paged_boards_html

        img_overview = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        per_page = [
            {
                "id": "overview",
                "name": "Overview",
                "height": 900,
                "tiles": [],
                "theme": {
                    "ex_accent": "#22c55e",
                    "ex_tab_image": img_overview,
                    "ex_tab_image_opacity": 45,
                },
            },
            {
                "id": "p2",
                "name": "Page 2",
                "height": 900,
                "tiles": [],
                "theme": {
                    "ex_accent": "#3b82f6",
                    "ex_tab_image": "",
                },
            },
            {
                "id": "p3",
                "name": "Page 3",
                "height": 900,
                "tiles": [],
                # Page 3 omits ex_tab_image completely (e.g. legacy or untouched page)
                "theme": {"ex_accent": "#64748b"},
            },
        ]
        raw_style = {
            "ex_tab_style": "segmented",
            "ex_tab_image": img_overview,
            "ex_tab_image_opacity": 45,
        }
        board_style = {"accent": "#22c55e", "text": "#0f172a", "border": "#cbd5e1", "card": "#ffffff"}
        html = _paged_boards_html(
            per_page, "", raw_style=raw_style, board_style=board_style, board_background="#ffffff"
        )
        # No global .ly-tab::before rule leaking overview's image to every button
        self.assertNotIn('.ly-tab::before{content:""', html)
        # Overview gets its image
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="overview"] .ly-tab-media{', html)
        self.assertIn(img_overview, html)
        # Page 2 and Page 3 explicitly clear any background image
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="p2"]::before{background-image:none !important;opacity:0;}', html)
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="p3"]::before{background-image:none !important;opacity:0;}', html)

    def test_paged_boards_html_preserves_legacy_global_image_when_no_page_themes(self) -> None:
        from modules.echarts_export import _paged_boards_html

        img_global = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        per_page = [
            {"id": "overview", "name": "Overview", "height": 900, "tiles": []},
            {"id": "p2", "name": "Page 2", "height": 900, "tiles": []},
        ]
        raw_style = {"ex_tab_style": "pills", "ex_tab_image": img_global, "ex_tab_image_opacity": 45}
        board_style = {"accent": "#4f46e5", "text": "#0f172a", "border": "#cbd5e1", "card": "#ffffff"}
        html = _paged_boards_html(
            per_page, "", raw_style=raw_style, board_style=board_style, board_background="#ffffff"
        )
        self.assertIn('.ly-tab::before{content:""', html)
        self.assertIn(img_global, html)

    def test_qt_button_config_for_clears_active_image_for_inactive_pages(self) -> None:
        # Execute _button_config_for directly via AST extraction so this runs
        # cleanly in headless environments without PySide6 installed.
        tab_path = REPO_ROOT / "desktop" / "widgets" / "page_tab_bar.py"
        tree = ast.parse(tab_path.read_text(encoding="utf-8"))
        fn_node = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "_PageTabBar":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "_button_config_for":
                        fn_node = item
                        break
        self.assertIsNotNone(fn_node)
        mod = ast.Module(body=[fn_node], type_ignores=[])
        ns: dict = {}
        exec(compile(mod, str(tab_path), "exec"), ns)
        fn = ns["_button_config_for"]

        class _StubBar:
            _accent = "#22c55e"
            _active_pid = "overview"
            _tab_style = {
                "ex_tab_style": "segmented",
                "ex_tab_image": "data:image/png;base64,SOLAR",
                "ex_tab_image_name": "solar.png",
                "ex_tab_image_opacity": 45,
            }
            _page_themes = {
                "overview": {
                    "ex_accent": "#22c55e",
                    "ex_tab_image": "data:image/png;base64,SOLAR",
                    "ex_tab_image_name": "solar.png",
                },
                "p2": {
                    "ex_accent": "#3b82f6",
                    "ex_tab_image": "",
                    "ex_tab_image_name": "",
                },
                # p3 omits ex_tab_image completely
                "p3": {
                    "ex_accent": "#64748b",
                },
                # p4 has its own distinct image
                "p4": {
                    "ex_accent": "#f59e0b",
                    "ex_tab_image": "data:image/png;base64,WIND",
                    "ex_tab_image_name": "wind.png",
                },
            }

        bar = _StubBar()
        _, st_ov = fn(bar, "overview")
        _, st_p2 = fn(bar, "p2")
        _, st_p3 = fn(bar, "p3")
        _, st_p4 = fn(bar, "p4")
        _, st_missing = fn(bar, "p_missing")

        self.assertEqual(st_ov["ex_tab_image"], "data:image/png;base64,SOLAR")
        self.assertEqual(st_p2["ex_tab_image"], "")
        self.assertEqual(st_p3["ex_tab_image"], "")
        self.assertEqual(st_p4["ex_tab_image"], "data:image/png;base64,WIND")
        self.assertEqual(st_missing["ex_tab_image"], "")

    def test_page_action_add_clears_tab_image_on_new_page(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        add_pos = dash_src.index("def _page_action_add(self)")
        add_slice = dash_src[add_pos : add_pos + 1800]
        self.assertIn('new_theme["ex_tab_image"] = ""', add_slice)
        self.assertIn('new_theme["ex_tab_image_name"] = ""', add_slice)


class TestFastPageSwitchingR172(unittest.TestCase):
    """Verify bounded keep-alive page view stack and instant switch cache hooks."""

    def test_report_canvas_has_keepalive_page_slot_api_and_lru_cap(self) -> None:
        rc_path = REPO_ROOT / "desktop" / "widgets" / "report_canvas.py"
        src = rc_path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        methods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "ReportCanvas":
                methods = {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
        self.assertIn("activate_page", methods)
        self.assertIn("drop_page", methods)
        self.assertIn("clear_page_cache", methods)
        self.assertIn("_evict_lru_slots", methods)
        self.assertIn("_MAX_PAGE_SLOTS = 3", src)
        self.assertIn("QWebEnginePage.LifecycleState.Frozen", src)

    def test_dashboard_page_compact_hash_summarizes_large_media_blobs(self) -> None:
        dash_path = REPO_ROOT / "desktop" / "pages" / "dashboard_page.py"
        tree = ast.parse(dash_path.read_text(encoding="utf-8"))
        fn_node = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "DashboardPage":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "_compact_hash_value":
                        fn_node = item
                        break
        self.assertIsNotNone(fn_node)

        class DashboardPage:
            pass

        mod = ast.Module(body=[fn_node], type_ignores=[])
        ns = {"DashboardPage": DashboardPage}
        exec(compile(mod, str(dash_path), "exec"), ns)
        DashboardPage._compact_hash_value = staticmethod(ns["_compact_hash_value"])

        big_gif = "data:image/gif;base64," + ("A" * 50000) + "END"
        big_gif_2 = "data:image/gif;base64," + ("A" * 50000) + "ZZZ"
        s1 = DashboardPage._compact_hash_value({"bg_image": big_gif, "title": "Hero"})
        s2 = DashboardPage._compact_hash_value({"bg_image": big_gif_2, "title": "Hero"})
        self.assertTrue(s1["bg_image"].startswith("__blob__:"))
        self.assertLess(len(s1["bg_image"]), 200)
        self.assertNotEqual(s1["bg_image"], s2["bg_image"])

    def test_switch_page_uses_keepalive_cache_and_immediate_regen_on_miss(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        sw_pos = dash_src.index("def _switch_page(self, pid: str)")
        sw_end = dash_src.index("def _page_action_add(self)", sw_pos)
        sw_slice = dash_src[sw_pos:sw_end]
        self.assertIn("canvas.activate_page(pid)", sw_slice)
        self.assertIn("self._page_render_sigs.get(pid)", sw_slice)
        self.assertIn("self._schedule_regen(immediate=True)", sw_slice)


if __name__ == "__main__":
    unittest.main()
