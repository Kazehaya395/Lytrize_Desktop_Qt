"""Regression tests for R177: sidebar width clipping and chart copy axis consistency."""
from __future__ import annotations

import ast
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_PAGE = ROOT / "desktop" / "pages" / "dashboard_page.py"
ECHARTS_WEB_VIEW = ROOT / "desktop" / "widgets" / "echarts_web_view.py"
LYTRIZE_ADAPTER = ROOT / "backend" / "assets" / "echarts" / "lytrize_adapter.js"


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


class SidebarClipAndChartCopyR177Tests(unittest.TestCase):
    def test_left_sidebar_scroll_content_and_image_rows_prevent_horizontal_clipping(self) -> None:
        left_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_build_left_panel")
        self.assertIn("content.setMinimumWidth(0)", left_src)
        self.assertIn("content.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)", left_src)
        self.assertIn(
            "self.story_selector.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)",
            left_src,
        )

        tab_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_build_page_tabs_section")
        self.assertIn("tab_img_v = QVBoxLayout(tab_img_row)", tab_src)
        self.assertIn("self.lbl_tab_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)", tab_src)
        self.assertIn('QPushButton("Choose...")', tab_src)

        typo_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_build_typography_group")
        self.assertIn("t_img_v = QVBoxLayout(t_img_row)", typo_src)
        self.assertIn("self.lbl_title_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)", typo_src)

        bg_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_build_background_section")
        self.assertIn("self.lbl_bg_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)", bg_src)

        card_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_build_card_image_section")
        self.assertIn("self.lbl_card_image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)", card_src)

    def test_duplicate_chart_updates_cloned_model_uid(self) -> None:
        dup_src = _method_source(DASHBOARD_PAGE, "DashboardPage", "_on_duplicate_chart")
        self.assertIn('src_model["uid"] = new_uid', dup_src)

    def test_adapter_explicitly_sets_non_compact_split_number_and_webview_tracks_tier(self) -> None:
        adapter_src = LYTRIZE_ADAPTER.read_text(encoding="utf-8")
        self.assertIn("axis.splitNumber = isCompact ? (isTight ? 3 : 4) : 5;", adapter_src)

        wv_src = ECHARTS_WEB_VIEW.read_text(encoding="utf-8")
        self.assertIn("const respTier =", wv_src)
        self.assertIn('structSigOf(model) + "@@" + respTier', wv_src)


if __name__ == "__main__":
    unittest.main()
