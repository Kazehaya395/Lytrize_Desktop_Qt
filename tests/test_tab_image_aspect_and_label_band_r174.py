"""Regression tests for R174:
1. Page tab button images preserve full aspect ratio (KeepAspectRatio / contain)
   with zero clipping.
2. Image-bearing tab buttons place label text in a separate Top or Bottom band
   outside the image area (controlled by Vertical align), while regular
   non-image buttons keep their existing 9-way alignment behavior.
"""

from __future__ import annotations

from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestTabImageAspectAndLabelBandR174(unittest.TestCase):
    def test_qt_tab_button_uses_keep_aspect_ratio_and_separate_label_band(self) -> None:
        src = (REPO_ROOT / "desktop" / "widgets" / "page_tab_bar.py").read_text(encoding="utf-8")
        paint_pos = src.index("def paintEvent(self, event)")
        paint_end = src.index("class _PageTabBar", paint_pos)
        paint_slice = src[paint_pos:paint_end]

        self.assertIn("Qt.KeepAspectRatio,", paint_slice)
        self.assertNotIn("KeepAspectRatioByExpanding", paint_slice)
        self.assertIn("separate_text_rect", paint_slice)
        self.assertIn('if valign == "top":', paint_slice)
        self.assertIn("elidedText(", paint_slice)

    def test_html_export_renders_separate_media_and_label_for_image_tabs(self) -> None:
        from modules.echarts_export import _paged_boards_html

        img_uri = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        per_page = [
            {
                "id": "solar",
                "name": "Solar",
                "height": 900,
                "tiles": [],
                "theme": {"ex_accent": "#22c55e", "ex_tab_image": img_uri, "ex_tab_image_opacity": 100},
            },
            {
                "id": "plain",
                "name": "Plain",
                "height": 900,
                "tiles": [],
                "theme": {"ex_accent": "#3b82f6", "ex_tab_image": ""},
            },
            {
                "id": "icon_only",
                "name": " ",
                "height": 900,
                "tiles": [],
                "theme": {"ex_accent": "#f59e0b", "ex_tab_image": img_uri, "ex_tab_image_opacity": 100},
            },
        ]
        board_style = {"accent": "#22c55e", "text": "#0f172a", "border": "#cbd5e1", "card": "#ffffff"}

        # Default / bottom vertical align
        html_bot = _paged_boards_html(
            per_page,
            "",
            raw_style={"ex_tab_style": "underline", "ex_tab_valign": "bottom"},
            board_style=board_style,
            board_background="#ffffff",
        )
        self.assertIn('class="ly-tab has-img has-img-bottom on"', html_bot)
        self.assertIn('<span class="ly-tab-media" aria-hidden="true"></span><span class="ly-tab-label">Solar</span>', html_bot)
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="solar"] .ly-tab-media{', html_bot)
        self.assertIn("background-size:contain;", html_bot)
        # Plain non-image tab remains regular .ly-tab without has-img or .ly-tab-media
        self.assertIn('class="ly-tab" role="tab" data-ly-page="plain"', html_bot)
        # Blank-name image-only tab omits .ly-tab-label so media uses full height
        self.assertIn('data-ly-page="icon_only" aria-label="Page 3" aria-selected="false"><span class="ly-tab-media" aria-hidden="true"></span></button>', html_bot)

        # Top vertical align places label above image via has-img-top (column-reverse)
        html_top = _paged_boards_html(
            per_page,
            "",
            raw_style={"ex_tab_style": "underline", "ex_tab_valign": "top"},
            board_style=board_style,
            board_background="#ffffff",
        )
        self.assertIn('class="ly-tab has-img has-img-top on"', html_top)
        self.assertIn(".ly-tab.has-img-top{flex-direction:column-reverse;}", html_top)


if __name__ == "__main__":
    unittest.main()
