"""R214 regression tests: Formula value/QLineEdit autocomplete & Metrics preview resize/clear.

Covers:
1. String & boolean comparison RHS value completion (`SUM_IF(city=amster`,
   `city == "Amster`, `is_active = t`, `city = `).
2. Function-call context (`if(`) triggers column/function suggestions.
3. `SchemaCodeCompleter` supports both `QPlainTextEdit` and `QLineEdit`.
4. `ColumnManagerPanel._attach_formula_completer` wires a real provider callable
   with cached distinct string values and boolean columns.
5. `MetricsPanel` unlocks preview splitter resizing (`_tbl_preview.setMinimumHeight(0)`,
   `setChildrenCollapsible(True)`) and provides a `Clear Preview` action.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from desktop.widgets.code_completer import (
    extract_token_at_cursor,
    suggest_formula_completions,
)


class TestFormulaAutocompleteAndMetricsPreviewR214(unittest.TestCase):
    def setUp(self) -> None:
        self.columns = [
            ("city", "`city`", "text"),
            ("country", "`country`", "text"),
            ("max_temp_c", "`max_temp_c`", "num"),
            ("is_holiday", "`is_holiday`", "bool"),
        ]
        self.functions = [
            ("IF()", "IF(cond, then_val, else_val)"),
            ("SUM_IF(, )", "Conditional sum"),
            ("UPPER()", "Uppercase text"),
        ]
        self.col_values = {
            "city": ["Amsterdam", "Athens", "Belgrade", "Innsbruck", "London", "Rome", "Vienna"],
            "country": ["Austria", "Greece", "Italy", "The Netherlands", "United Kingdom"],
        }

    def test_string_column_value_completion_unquoted_and_quoted(self) -> None:
        tok, rlen = extract_token_at_cursor("SUM_IF(city=amster", mode="formula")
        self.assertEqual((tok, rlen), ("amster", 6))

        items = suggest_formula_completions(
            "SUM_IF(city=amster",
            columns=self.columns,
            functions=self.functions,
            column_values=self.col_values,
        )
        self.assertTrue(items)
        self.assertEqual(items[0].label, '"Amsterdam"')
        self.assertEqual(items[0].insert_text, '"Amsterdam"')
        self.assertEqual(items[0].category, "Value")

        # Quoted partial value replaces opening quote + fragment cleanly (no double quote)
        tok2, rlen2 = extract_token_at_cursor('IF(`city` == "Amster', mode="formula")
        self.assertEqual((tok2, rlen2), ('"Amster', 7))
        items2 = suggest_formula_completions(
            'IF(`city` == "Amster',
            columns=self.columns,
            functions=self.functions,
            column_values=self.col_values,
        )
        self.assertEqual(items2[0].insert_text, '"Amsterdam"')

        # Empty RHS after `=` lists values for that column
        items_empty = suggest_formula_completions(
            "SUM_IF(city=",
            columns=self.columns,
            functions=self.functions,
            column_values=self.col_values,
        )
        self.assertEqual(items_empty[0].insert_text, '"Amsterdam"')
        self.assertGreaterEqual(len(items_empty), 5)

    def test_boolean_column_value_completion(self) -> None:
        items = suggest_formula_completions(
            "IF(is_holiday = t",
            columns=self.columns,
            functions=self.functions,
            bool_columns=["is_holiday"],
        )
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].insert_text, "True")
        self.assertEqual(items[0].category, "Bool")

        items_all = suggest_formula_completions(
            "IF(is_holiday == ",
            columns=self.columns,
            functions=self.functions,
            bool_columns=["is_holiday"],
        )
        self.assertEqual([i.insert_text for i in items_all], ["False", "True"])

    def test_after_open_paren_suggests_columns_and_functions(self) -> None:
        items = suggest_formula_completions(
            "if(",
            columns=self.columns,
            functions=self.functions,
            column_values=self.col_values,
        )
        self.assertGreaterEqual(len(items), len(self.columns))
        labels = [i.label for i in items]
        self.assertIn("city", labels)

    def test_qlineedit_support_and_column_manager_wiring(self) -> None:
        cc_src = (REPO_ROOT / "desktop" / "widgets" / "code_completer.py").read_text(encoding="utf-8")
        self.assertIn("self._is_line_edit = isinstance(editor, QLineEdit)", cc_src)
        self.assertIn("def _text_before_cursor(self)", cc_src)
        self.assertIn("def _popup_anchor_points(self)", cc_src)
        self.assertIn('stripped_tail.endswith(("(", ",", "="))', cc_src)

        cm_src = (REPO_ROOT / "desktop" / "pages" / "column_manager_panel.py").read_text(encoding="utf-8")
        self.assertNotIn("set_formula_schema", cm_src)
        self.assertIn("SchemaCodeCompleter(line_edit, _provider, mode=\"formula\", parent=line_edit)", cm_src)
        self.assertIn("def _formula_value_catalog(self)", cm_src)

    def test_metrics_panel_resizable_preview_and_clear_button(self) -> None:
        mp_src = (REPO_ROOT / "desktop" / "pages" / "metrics_panel.py").read_text(encoding="utf-8")
        self.assertIn("self._tbl_preview.setMinimumHeight(0)", mp_src)
        self.assertIn("right_splitter.setChildrenCollapsible(True)", mp_src)
        self.assertIn('self._btn_clear_preview = QPushButton("Clear Preview")', mp_src)
        self.assertIn("def _on_clear_preview(self) -> None:", mp_src)
        self.assertIn("def _formula_value_catalog(self)", mp_src)


if __name__ == "__main__":
    unittest.main()
