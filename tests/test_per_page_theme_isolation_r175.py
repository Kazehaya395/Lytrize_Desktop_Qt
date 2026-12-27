"""Regression tests for R175 per-page theme isolation across page switches."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_PAGE = ROOT / "desktop" / "pages" / "dashboard_page.py"
REPORT_CANVAS = ROOT / "desktop" / "widgets" / "report_canvas.py"


def _method_source(path: Path, class_name: str, method_name: str) -> str:
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == class_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == method_name:
                    lines = src.splitlines()
                    return "\n".join(lines[item.lineno - 1 : item.end_lineno])
    raise AssertionError(f"{class_name}.{method_name} not found in {path}")


class PerPageThemeIsolationR175Tests(unittest.TestCase):
    def test_switch_page_activates_canvas_before_widget_sync_and_skips_live_kpi_js(self) -> None:
        src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_switch_page")
        idx_apply = src.index("page_state.apply_to_bridge(")
        idx_activate = src.index("canvas.activate_page(pid)")
        idx_sync_widgets = src.index("self._sync_style_widgets_from_bridge()")
        self.assertLess(idx_apply, idx_activate)
        self.assertLess(idx_activate, idx_sync_widgets)
        # Must NOT call _refresh_kpis() during page switch (which runs _sync_kpis_live
        # and _apply_live_style JS against the canvas).
        self.assertNotIn("self._refresh_kpis()", src)
        self.assertIn("self._sync_kpi_selector()", src)
        # Cache-hit fast path must keep _last_board_context in sync with active page.
        self.assertIn("self._last_board_context = self._board_shell_context()", src)
        # Page switch passes theme_defaults so missing keys reset cleanly.
        self.assertIn("theme_defaults=dict(_STYLE_DEFAULTS)", src)

    def test_sync_widgets_updates_preset_gallery_selection(self) -> None:
        src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_sync_widgets_from_style")
        self.assertIn('getattr(self, "preset_gallery", None)', src)
        self.assertIn("gallery.select(preset_name)", src)
        self.assertIn("gallery.clear()", src)

    def test_preset_selected_and_reset_scope_chart_themes_to_active_page(self) -> None:
        preset_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_on_preset_selected")
        self.assertIn("self._active_page_charts()", preset_src)
        self.assertNotIn('self.bridge.get("charts"', preset_src)

        reset_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_on_reset_style")
        self.assertIn("self._active_page_charts()", reset_src)
        self.assertNotIn('self.bridge.set("ex_chart_themes", {})', reset_src)

        restore_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_restore_theme_prev_items")
        self.assertIn("active_pid", restore_src)
        self.assertIn("if isinstance(pk, dict) and active_pid in pk:", restore_src)
        self.assertIn("if isinstance(ps, dict) and active_pid in ps:", restore_src)

    def test_live_js_theme_and_style_mutations_invalidate_active_html_digest(self) -> None:
        rc_src = _method_source(REPORT_CANVAS, "ReportCanvas", "invalidate_active_digest")
        self.assertIn('cur.last_html_digest = ""', rc_src)
        self.assertIn('self._last_html_digest = ""', rc_src)

        live_style = _method_source(DASHBOARD_PAGE, "DashboardPage", "_apply_live_style")
        self.assertIn("invalidate_active_digest", live_style)

        live_theme = _method_source(DASHBOARD_PAGE, "DashboardPage", "_apply_theme_live")
        self.assertIn("invalidate_active_digest", live_theme)

    def test_page_state_round_trip_preserves_independent_page_themes(self) -> None:
        from services import page_state

        store: dict = {
            "active_page": "solar",
            "pages": [
                {"id": "solar", "name": "Solar"},
                {"id": "wind", "name": "Wind"},
            ],
            "page_themes": {
                "solar": {
                    "ex_preset": "Solar Flare",
                    "ex_bg": "#1e1208",
                    "ex_accent": "#f97316",
                    "ex_tab_active_bg": "#f97316",
                    "ex_chart_themes": {"c_solar": "Solar Flare"},
                },
                "wind": {
                    "ex_preset": "Aurora Bright",
                    "ex_bg": "#ffffff",
                    "ex_accent": "#0d9488",
                    "ex_tab_active_bg": "#0d9488",
                    "ex_chart_themes": {"c_wind": "Aurora Bright"},
                },
            },
            "ex_preset": "Solar Flare",
            "ex_bg": "#1e1208",
            "ex_accent": "#f97316",
            "ex_tab_active_bg": "#f97316",
            "ex_chart_themes": {"c_solar": "Solar Flare"},
        }

        def getter(key, default=None):
            return store.get(key, default)

        def setter(key, value):
            store[key] = value

        # Switch Solar -> Wind
        snap = page_state.assemble_from_bridge(getter)
        snap["active"] = "wind"
        page_state.apply_to_bridge(setter, snap)
        self.assertEqual(store["ex_preset"], "Aurora Bright")
        self.assertEqual(store["ex_bg"], "#ffffff")
        self.assertEqual(store["ex_tab_active_bg"], "#0d9488")

        # Switch Wind -> Solar
        snap2 = page_state.assemble_from_bridge(getter)
        snap2["active"] = "solar"
        page_state.apply_to_bridge(setter, snap2)
        self.assertEqual(store["ex_preset"], "Solar Flare")
        self.assertEqual(store["ex_bg"], "#1e1208")
        self.assertEqual(store["ex_tab_active_bg"], "#f97316")

        # Switch Solar -> Wind again
        snap3 = page_state.assemble_from_bridge(getter)
        snap3["active"] = "wind"
        page_state.apply_to_bridge(setter, snap3)
        self.assertEqual(store["ex_preset"], "Aurora Bright")
        self.assertEqual(store["ex_bg"], "#ffffff")
        self.assertEqual(store["ex_tab_active_bg"], "#0d9488")

    def test_apply_to_bridge_resets_missing_theme_keys_instead_of_bleeding_outgoing_theme(self) -> None:
        from services import page_state

        store: dict = {
            "active_page": "solar",
            "pages": [
                {"id": "solar", "name": "Solar"},
                {"id": "wind", "name": "Wind"},
            ],
            "page_themes": {
                "solar": {
                    "ex_preset": "Solar Flare",
                    "ex_bg": "#1e1208",
                    "ex_bg_image": "data:image/png;base64,AAA",
                    "ex_tab_active_bg": "#f97316",
                },
                # Wind has only a custom tab color and no canvas theme yet.
                "wind": {
                    "ex_tab_active_bg": "#0d9488",
                },
            },
            "ex_preset": "Solar Flare",
            "ex_bg": "#1e1208",
            "ex_bg_image": "data:image/png;base64,AAA",
            "ex_tab_active_bg": "#f97316",
        }

        defaults = {"ex_bg": "#f8fafc", "ex_preset": "", "ex_bg_image": ""}
        snap = page_state.assemble_from_bridge(store.get)
        snap["active"] = "wind"
        page_state.apply_to_bridge(store.__setitem__, snap, theme_defaults=defaults)

        # Wind must keep its tab color and get clean defaults for unset keys,
        # never inheriting Solar's Solar Flare theme or background image.
        self.assertEqual(store["ex_tab_active_bg"], "#0d9488")
        self.assertEqual(store["ex_bg"], "#f8fafc")
        self.assertEqual(store["ex_preset"], "")
        self.assertEqual(store["ex_bg_image"], "")


if __name__ == "__main__":
    unittest.main()
