"""Regression tests for R198:
1. lytrize-asset:// QWebEngineUrlScheme registration before MainWindow/QApplication.
2. Visual Lab resets Layout & Typography when switching to a fresh analysis type.
3. Board Canvas 'Analysis Background' redesign (per-card dynamic click selection,
   'Card type' & 'All chart cards' dropdown purged).
4. Per-KPI background image & opacity in KpiDialog, echarts_export.py and report_editor.py.
"""

from __future__ import annotations

import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR198SchemeRegistration(unittest.TestCase):
    def test_register_scheme_precedes_main_window_and_qapplication(self) -> None:
        src = (ROOT / "desktop" / "app.py").read_text(encoding="utf-8")
        idx_scheme = src.find('QWebEngineUrlScheme(b"lytrize-asset")')
        idx_reg = src.find("QWebEngineUrlScheme.registerScheme(_scheme)")
        idx_mw = src.find("from desktop.main_window import MainWindow")
        idx_qapp = src.find("app = QApplication(sys.argv)")
        self.assertGreater(idx_scheme, 0)
        self.assertGreater(idx_reg, idx_scheme)
        self.assertLess(idx_reg, idx_mw, "registerScheme must run before importing MainWindow/QtWebEngine")
        self.assertLess(idx_reg, idx_qapp, "registerScheme must run before constructing QApplication")
        self.assertIn("log.warning", src[idx_reg:idx_mw])


class TestR198VisualLabDesignReset(unittest.TestCase):
    def test_fresh_analysis_resets_layout_and_typography(self) -> None:
        src = (ROOT / "desktop" / "pages" / "analysis_page.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(src.count("self.config_panel.prefill_layout({})"), 3)
        self.assertGreaterEqual(src.count("self.config_panel.prefill_typography({})"), 3)


class TestR198AnalysisBackgroundRedesign(unittest.TestCase):
    def setUp(self) -> None:
        self.src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")

    def test_section_renamed_and_dropdowns_purged(self) -> None:
        self.assertIn('"Analysis Background"', self.src)
        self.assertNotIn('"Card Backgrounds"', self.src)
        self.assertNotIn("self.card_image_group", self.src)
        self.assertNotIn("self.card_image_target.", self.src)
        self.assertNotIn('"All chart cards"', self.src)
        self.assertNotIn("_refresh_chart_image_targets", self.src)

    def test_selected_card_dynamic_indicator_and_per_uid_storage(self) -> None:
        self.assertIn('"Selected card", self.lbl_selected_card_bg', self.src)
        self.assertIn("None (click a chart card)", self.src)
        self.assertIn("self._sync_card_image_controls()", self.src)
        # chart-select must sync both Notes Typography and Analysis Background
        idx_cs = self.src.find('elif action == "chart-select":')
        self.assertGreater(idx_cs, 0)
        block = self.src[idx_cs:idx_cs + 320]
        self.assertIn("_sync_notes_typography_controls", block)
        self.assertIn("_sync_card_image_controls", block)
        # _apply_live_style uses _active_selected_chart_uid
        idx_live = self.src.find('style["ex_chart_image_target"] = target')
        self.assertGreater(idx_live, 0)
        self.assertIn("self._active_selected_chart_uid()", self.src[idx_live - 120:idx_live])


class TestR198KpiBackgroundImage(unittest.TestCase):
    def test_kpi_dialog_has_background_image_controls(self) -> None:
        src = (ROOT / "desktop" / "widgets" / "kpi_dialog.py").read_text(encoding="utf-8")
        self.assertIn('"bg_image"', src)
        self.assertIn('"bg_image_opacity"', src)
        self.assertIn("self.btn_pick_bg_img", src)
        self.assertIn("self.btn_clear_bg_img", src)
        self.assertIn("self.sl_bg_opacity", src)
        self.assertIn("def _pick_bg_image", src)
        self.assertIn("def _clear_bg_image", src)
        self.assertIn("def _on_bg_opacity_changed", src)

    def test_echarts_export_renders_kpi_bg_image(self) -> None:
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn('_optional_image_uri(kpi_style.get("bg_image"), "kpi background")', src)
        self.assertIn("kpi_bg_opacity", src)
        self.assertIn("--tile-image:url('{safe_kpi_bg}')", src)

    def test_report_editor_sync_kpis_applies_and_clears_bg_image(self) -> None:
        src = (ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("var kpiBgImage = String(kpiStyle.bg_image || '').trim();", src)
        self.assertIn("var kpiBgOpacity = kpiStyle.bg_image_opacity;", src)
        self.assertIn("card.style.setProperty('--tile-image', 'url(\"' + kpiBgImage", src)
        self.assertIn("card.style.removeProperty('--tile-image');", src)


if __name__ == "__main__":
    unittest.main()
