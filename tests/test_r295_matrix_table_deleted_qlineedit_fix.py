"""R295 regression test: MatrixTableSettings.prefill_layout guards deleted QLineEdit."""
from __future__ import annotations

import ast
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]
MATRIX_TABLE_PATH = REPO_ROOT / "desktop" / "widgets" / "analysis_settings" / "matrix_table.py"


class TestR295MatrixTableDeletedQLineEditFix(unittest.TestCase):
    def test_prefill_layout_guards_le_hdr_labels_against_deleted_qt_object(self) -> None:
        src = MATRIX_TABLE_PATH.read_text(encoding="utf-8")
        tree = ast.parse(src)
        cls_node = next(
            n for n in tree.body
            if isinstance(n, ast.ClassDef) and n.name == "MatrixTableSettings"
        )
        prefill_fn = next(
            n for n in cls_node.body
            if isinstance(n, ast.FunctionDef) and n.name == "prefill_layout"
        )
        # Verify _le_hdr_labels is initialized in _build()
        self.assertIn('"_le_hdr_labels"', src)
        # Verify le_hl.blockSignals / setText in prefill_layout is wrapped in a Try block
        found_guarded = False
        for node in ast.walk(prefill_fn):
            if isinstance(node, ast.Try):
                seg = ast.get_source_segment(src, node) or ""
                if "le_hl.blockSignals" in seg and "le_hl.setText" in seg:
                    found_guarded = True
                    break
        self.assertTrue(
            found_guarded,
            "MatrixTableSettings.prefill_layout must wrap le_hl.blockSignals/setText in try/except",
        )


if __name__ == "__main__":
    unittest.main()
