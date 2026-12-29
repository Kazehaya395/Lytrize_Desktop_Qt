"""Regression tests for R229: KPI vertical centering, empty delta gap removal, and slicer title alignment."""

from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestKpiVerticalCenterAndSlicerAlignR229(unittest.TestCase):
    def test_kpi_css_uses_vertical_center_and_hides_empty_delta(self):
        src = (ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(
            ".kpi{{height:100%;width:100%;padding:5px;row-gap:0;display:flex;flex-direction:column;justify-content:center;overflow:hidden;min-width:0;min-height:0}}",
            src,
        )
        self.assertIn(".kpi-delta:empty{{display:none}}", src)
        self.assertIn(".kpi:not([data-ly-nostyle-pad]){padding:3px 6px !important}", src)
        self.assertIn(".kpi:not([data-ly-nostyle-pad]){padding:2px 6px !important}", src)

    def test_export_html_emits_kpi_center_and_slicer_align_flag(self):
        from modules.echarts_export import board_to_html

        doc = {
            "version": 1,
            "canvas": {"width": 1200, "height": 800},
            "objects": [
                    {
                        "id": "kpi-0",
                        "kind": "kpi",
                        "geometry": {"x": 0.0, "y": 0.0, "w": 0.25, "h": 110.0},
                        "properties": {
                            "index": 0,
                            "label": "MAX TEMP",
                            "value": "41.20",
                            "style": {
                                "val_align": "center",
                                "label_align": "center",
                                "pad": 13,
                                "gap": 13,
                            },
                        },
                    },
                    {
                        "id": "slicer-0",
                        "kind": "slicer",
                        "geometry": {"x": 0.3, "y": 0.0, "w": 0.25, "h": 110.0},
                        "properties": {
                            "index": 0,
                            "uid": "slicer-city",
                            "column": "city",
                            "label": "City",
                            "widget": "dropdown",
                            "values": ["Amsterdam", "Berlin"],
                            "style": {"label_align": "center"},
                        },
                    },
            ],
        }
        html = board_to_html(doc, editor=True)
        self.assertIn("justify-content:center", html)
        self.assertIn(".kpi-delta:empty{display:none}", html)
        self.assertIn('class="slicer-title" style="text-align:center" data-ly-nostyle-align="1"', html)
        self.assertIn("slicerLabelAlign", html)

    def test_report_editor_sync_slicers_preserves_align_nostyle_flag(self):
        src = (ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("titleNode.style.textAlign = sLabelAlign;", src)
        self.assertIn("titleNode.setAttribute('data-ly-nostyle-align', '1');", src)
        self.assertIn("titleNode.removeAttribute('data-ly-nostyle-align');", src)

    def test_slicer_dialog_has_dedicated_alignment_row(self):
        src = (ROOT / "desktop" / "widgets" / "slicer_dialog.py").read_text(encoding="utf-8")
        self.assertIn('"Alignment", align_w', src)
        self.assertIn('align_lay.addWidget(QLabel("Title:"))', src)
        self.assertIn("align_lay.addWidget(self.cb_label_align, 1)", src)


if __name__ == "__main__":
    unittest.main()
