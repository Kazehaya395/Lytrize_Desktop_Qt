"""Regression tests for R176: all image opacity defaults set to 100%."""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ImageOpacityDefaultsR176Tests(unittest.TestCase):
    def test_export_service_defaults_all_image_opacities_to_100(self) -> None:
        src = (ROOT / "backend" / "services" / "export_service.py").read_text(encoding="utf-8")
        for key in (
            "ex_bg_image_opacity",
            "ex_chart_image_opacity",
            "ex_kpi_image_opacity",
            "ex_title_image_opacity",
            "ex_card_image_opacity",
            "ex_tab_image_opacity",
        ):
            self.assertIn(f'"{key}": 100', src)
        self.assertNotIn('"ex_bg_image_opacity": 35', src)
        self.assertNotIn('"ex_tab_image_opacity": 45', src)
        self.assertNotIn('theme.get("ex_card_image_opacity", 35)', src)
        self.assertNotIn('theme.get("ex_chart_image_opacity", 35)', src)
        self.assertNotIn('theme.get("ex_kpi_image_opacity", 35)', src)
        self.assertNotIn('theme.get("ex_title_image_opacity", 35)', src)

    def test_page_state_fallback_theme_defaults_to_100(self) -> None:
        from services import page_state

        self.assertEqual(page_state._FALLBACK_THEME_DEFAULTS["ex_bg_image_opacity"], 100)
        self.assertEqual(page_state._FALLBACK_THEME_DEFAULTS["ex_tab_image_opacity"], 100)

    def test_echarts_export_fallbacks_all_default_to_100(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn('raw_style.get("ex_bg_image_opacity", 100)', src)
        self.assertIn('style.get("card_image_opacity", 100)', src)
        self.assertIn('override.get("opacity", 100)', src)
        self.assertIn('override.opacity==null?100:override.opacity', src)
        self.assertIn('_int("ex_tab_image_opacity", 100, 0, 100)', src)
        self.assertIn('ptheme.get("ex_tab_image_opacity") if ptheme.get("ex_tab_image_opacity") is not None else 100', src)
        self.assertIn('props.get("image_opacity", 100) if props.get("image_opacity") is not None else 100', src)
        self.assertNotIn("0.35", src)

    def test_desktop_widgets_and_dialogs_default_image_opacity_to_100(self) -> None:
        dp = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertNotIn('_image_opacity", 35)', dp)
        self.assertNotIn('config.get("opacity", 35)', dp)
        self.assertNotIn('or 45))', dp)

        tb = (ROOT / "desktop" / "widgets" / "page_tab_bar.py").read_text(encoding="utf-8")
        self.assertIn('ts.get("ex_tab_image_opacity") if ts.get("ex_tab_image_opacity") is not None else 100', tb)

        sc = (ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        self.assertIn("self.sld_opacity.setValue(100)", sc)
        self.assertIn('self.lbl_opacity = QLabel("100%")', sc)
        self.assertIn('e.get("image_opacity", 100) if e.get("image_opacity") is not None else 100', sc)

        sl = (ROOT / "desktop" / "widgets" / "slicer_dialog.py").read_text(encoding="utf-8")
        self.assertIn('else 100', sl)

    def test_echarts_export_story_and_tab_render_100_percent_by_default(self) -> None:
        from modules import echarts_export

        img_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        story_html = echarts_export.story_tile_html(
            {"uid": "card_1", "image_uri": img_uri},
            {"x": 0, "y": 0, "w": 300, "h": 200},
        )
        self.assertIn("opacity:1.00", story_html)

        tab_ui = echarts_export._tab_ui({"ex_tab_image": img_uri}, {}, "#0f172a")
        self.assertAlmostEqual(tab_ui["image_opacity"], 1.0, places=2)


if __name__ == "__main__":
    unittest.main()
