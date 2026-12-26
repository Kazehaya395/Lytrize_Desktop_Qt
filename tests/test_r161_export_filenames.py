"""Round 161 regression tests for context-aware export filenames (recipe, metrics pack, blueprint, backup)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for _p in (str(BACKEND_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class _DummyBridge:
    def __init__(self, **data):
        self._data = data

    def get(self, key: str, default=None):
        return self._data.get(key, default)


class TestExportFilenamesR161(unittest.TestCase):
    def test_recipe_filename_uses_table_then_dataset_then_session_then_fallback(self) -> None:
        from services.export_filenames import suggest_export_filename

        # Active table wins in multi-table models
        b1 = _DummyBridge(active_table="Sales Orders", file_name="raw.csv", editing_session_name="Q4")
        self.assertEqual(suggest_export_filename("recipe", b1), "Sales_Orders_recipe.json")

        # Generic 'default' active_table falls through to file_name stem
        b2 = _DummyBridge(active_table="default", file_name="/tmp/data/eu_weather_2026.parquet")
        self.assertEqual(suggest_export_filename("recipe", b2), "eu_weather_2026_recipe.json")

        # Session name fallback when no table or file_name
        b3 = _DummyBridge(editing_session_name="Monthly KPIs!")
        self.assertEqual(suggest_export_filename("recipe", b3), "Monthly_KPIs_recipe.json")

        # Empty fallback
        self.assertEqual(suggest_export_filename("recipe", _DummyBridge()), "lytrize_recipe.json")
        self.assertEqual(suggest_export_filename("recipe", None), "lytrize_recipe.json")

    def test_metrics_pack_filename(self) -> None:
        from services.export_filenames import suggest_export_filename

        b1 = _DummyBridge(editing_session_name="Finance 2026", file_name="ledger.csv")
        self.assertEqual(suggest_export_filename("metrics_pack", b1), "Finance_2026_metrics.lysemantic.json")

        b2 = _DummyBridge(file_name="sales_data.xlsx")
        self.assertEqual(suggest_export_filename("metrics_pack", b2), "sales_data_metrics.lysemantic.json")

        self.assertEqual(suggest_export_filename("metrics_pack", _DummyBridge()), "metrics_pack.lysemantic.json")

    def test_blueprint_filename_falls_back_to_dataset_stem(self) -> None:
        from services.export_filenames import suggest_export_filename

        b1 = _DummyBridge(editing_session_name="Exec Board", dash_title="Other", file_name="x.csv")
        self.assertEqual(suggest_export_filename("blueprint", b1), "Exec_Board.lytrize-blueprint.json")

        b2 = _DummyBridge(dash_title="EU Energy Insights", file_name="weather.csv")
        self.assertEqual(suggest_export_filename("blueprint", b2), "EU_Energy_Insights.lytrize-blueprint.json")

        b3 = _DummyBridge(file_name="historical_weather_data.csv")
        self.assertEqual(
            suggest_export_filename("blueprint", b3),
            "historical_weather_data.lytrize-blueprint.json",
        )

        self.assertEqual(
            suggest_export_filename("blueprint", _DummyBridge()),
            "lytrize_dashboard.lytrize-blueprint.json",
        )

    def test_backup_filename_includes_date(self) -> None:
        from services.export_filenames import suggest_export_filename

        self.assertEqual(
            suggest_export_filename("backup", _DummyBridge(), today="2026-12-26"),
            "lytrize_backup_2026-12-26.lybackup",
        )

    def test_path_traversal_and_unsafe_chars_sanitized(self) -> None:
        from services.export_filenames import suggest_export_filename

        b = _DummyBridge(file_name="../../etc/passwd.csv")
        out = suggest_export_filename("recipe", b)
        self.assertNotIn("/", out)
        self.assertNotIn("..", out)
        self.assertEqual(out, "passwd_recipe.json")

    def test_ui_callers_wired_to_suggest_export_filename(self) -> None:
        asp = (REPO_ROOT / "desktop/widgets/applied_steps_panel.py").read_text(encoding="utf-8")
        self.assertIn('suggest_export_filename("recipe", self.bridge)', asp)

        mp = (REPO_ROOT / "desktop/pages/metrics_panel.py").read_text(encoding="utf-8")
        self.assertIn('suggest_export_filename("metrics_pack", self.bridge)', mp)

        pp = (REPO_ROOT / "desktop/pages/profile_page.py").read_text(encoding="utf-8")
        self.assertIn('suggest_export_filename("backup", self.bridge)', pp)
        self.assertIn('suggest_export_filename("blueprint", self.bridge)', pp)


if __name__ == "__main__":
    unittest.main()
