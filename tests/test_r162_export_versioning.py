"""Round 162 regression tests for versioned Recipe export and Metrics Pack version-ceiling warnings."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
for _p in (str(BACKEND_DIR), str(REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)


class TestExportVersioningR162(unittest.TestCase):
    def test_applied_steps_panel_exports_versioned_recipe_and_surfaces_warnings(self) -> None:
        asp = (REPO_ROOT / "desktop/widgets/applied_steps_panel.py").read_text(encoding="utf-8")
        self.assertIn("pipe.to_recipe_json()", asp)
        self.assertIn("last_import_warnings", asp)
        self.assertIn("Recipe Compatibility Note", asp)

    def test_metrics_pack_warns_on_future_version_while_still_importing(self) -> None:
        from services.semantic_model import SemanticCatalog

        future_pack = {
            "format": SemanticCatalog.PACK_FORMAT,
            "version": SemanticCatalog.PACK_VERSION + 5,
            "metrics": [
                {"name": "Revenue", "formula": "SUM(Sales.Amount)", "future_field": True},
            ],
        }
        cat, warnings = SemanticCatalog.from_pack_dict(future_pack)
        self.assertEqual(len(cat), 1)
        self.assertIsNotNone(cat.get_by_name("Revenue"))
        self.assertTrue(
            any("newer Lytrize version" in w for w in warnings),
            f"Expected newer-version warning, got: {warnings}",
        )

    def test_metrics_pack_v1_has_no_version_warning(self) -> None:
        from services.semantic_model import SemanticCatalog

        v1_pack = {
            "format": SemanticCatalog.PACK_FORMAT,
            "version": SemanticCatalog.PACK_VERSION,
            "metrics": [
                {"name": "Margin", "formula": "DIVIDE(SUM(Profit), SUM(Sales), 0)"},
            ],
        }
        cat, warnings = SemanticCatalog.from_pack_dict(v1_pack)
        self.assertEqual(len(cat), 1)
        self.assertEqual(warnings, [])


if __name__ == "__main__":
    unittest.main()
