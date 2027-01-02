"""R290 Wave 2 regression tests for S3/S4 audit items and R280 restyle_tree parity.

Covers:
- AUD-08: Unknown time-series granularity branch records point_sampling metadata when capped at 4000
- AUD-10: ADDON_CATALOG pyarrow version specs align with requirements.txt / pyproject.toml
- AUD-11: PROJECT_CONTEXT.md references real backend/chart_display.py and backend/font_bundle.py paths
- R280: analysis_settings/base.py restyle_tree() caches sec_css/lbl_css and skips redundant setStyleSheet()
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR290Wave2AuditFixes(unittest.TestCase):
    def test_aud08_timeseries_unknown_granularity_surfaces_point_sampling(self) -> None:
        src = (ROOT / "backend" / "services" / "polars_chart_service.py").read_text(encoding="utf-8")
        anchor = "# An unknown saved granularity should behave like raw dates rather"
        idx = src.index(anchor)
        block = src[idx : idx + 700]
        self.assertIn("_raw_sampling_info", block)
        self.assertIn('"downsampled": True', block)
        self.assertIn('"original_points": int(total_raw)', block)

    def test_aud10_addon_catalog_pyarrow_bound_aligned(self) -> None:
        from services.addon_manager import ADDON_CATALOG

        for aid, spec in ADDON_CATALOG.items():
            for pkg in spec.pip_packages:
                if pkg.startswith("pyarrow"):
                    self.assertEqual(pkg, "pyarrow>=18.0.0", f"{aid} has mismatched pyarrow bound: {pkg}")

    def test_aud11_project_context_optional_qt_paths_exist(self) -> None:
        ctx = (ROOT / ".agent-skills" / "PROJECT_CONTEXT.md").read_text(encoding="utf-8")
        self.assertNotIn("backend/services/chart_display.py", ctx)
        self.assertNotIn("backend/modules/font_bundle.py", ctx)
        for rel in (
            "backend/services/cloud_connectors/sync_engine.py",
            "backend/chart_display.py",
            "backend/font_bundle.py",
        ):
            self.assertIn(rel, ctx)
            self.assertTrue((ROOT / rel).is_file(), f"Expected file {rel} to exist")

    def test_r280_restyle_tree_batches_qss_styles(self) -> None:
        src = (ROOT / "desktop" / "widgets" / "analysis_settings" / "base.py").read_text(encoding="utf-8")
        self.assertIn("sec_css = group_label_style()", src)
        self.assertIn("if w.styleSheet() != sec_css:", src)
        self.assertIn("if w.styleSheet() != lbl_css:", src)


if __name__ == "__main__":
    unittest.main()
