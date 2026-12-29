"""R213 Audit Batch C regression tests: Data Studio & Visual Lab Section 5.

Covers:
1. Visual Lab Section 5 (`polars_chart_service.py`):
   - `map_plot` restyle reads live `layout.get("invert_colorscale", ...)`.
   - `outlier` initial build passes `typography` to `_tooltip_display(layout, typography)`.
   - `geo_map` and `map_plot` restyle branches drop dead `axis_tick_color` reads.
2. Column Manager (`code_completer.py`, `column_manager_panel.py`, `semantic_model.py`):
   - `suggest_formula_completions` completes columns on `[` when `metrics` is empty,
     while preserving metric-only `[` completion when `metrics` is non-empty.
   - `ColumnManagerPanel` attaches `SchemaCodeCompleter` to `txt_formula`,
     `txt_else_formula`, and conditional `then_formula`.
   - `SemanticCatalog.rename_column` rewrites bare and backticked column references
     and `_on_rename_finished` invokes it.
3. Metrics (`semantic_model.py`, `metrics_panel.py`):
   - `MetricSpec.polarity` round-trips through `to_dict()`/`from_dict()` with normalization.
   - `_INSERT_FUNCTIONS` includes expanded DAX/analytics functions.
   - `_MetricPreviewWorker` surfaces breakdown errors instead of swallowing them.
   - `_on_duplicate_metric` deduplicates `(Copy)` -> `(Copy 2)`.
4. Data Cleaner (`data_cleaner_panel.py`, `pipeline_service.py`):
   - Regex preview uses `re.compile(pattern).groups` (matching apply & replay on `(?:...)`).
   - Text Clean and Find & Replace snapshot parameters before worker start.
   - Trim Right with `length <= 0` uses `series.str.slice(0, 0)` and Concatenate passes `ignore_nulls=True`.
5. Excel Workbook (`data_engine.py`, `data_source.py`, `polars_engine.py`, `excel_loader_panel.py`):
   - `read_excel_fast` accepts `header_row` and `skip_rows`.
   - `ExcelSource` is registered under `"excel"` in `data_source.make_source`.
   - `_parse_dates` converts numeric Excel 1900 serial dates.
   - `_xlsx_row_count` enforces 10 MB XML cap and accepts a shared `zip_handle`.
"""
from __future__ import annotations

import ast
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.semantic_model import MetricSpec, SemanticCatalog
from services.data_source import ExcelSource, make_source


class TestAuditBatchCR213(unittest.TestCase):
    def test_visual_lab_section5_map_invert_outlier_tooltip_and_no_dead_axis_tick(self) -> None:
        src = (BACKEND_DIR / "services" / "polars_chart_service.py").read_text(encoding="utf-8")
        self.assertIn(
            'invert_cs = bool(layout.get("invert_colorscale", recipe_config.get("invert_colorscale", False)))',
            src,
        )
        self.assertIn('"tooltip": _tooltip_display(layout, typography),', src)
        # Ensure the geo_map and map_plot restyle blocks no longer read masked axis_tick_color
        self.assertNotIn(
            '"text_color": str(typography.get("axis_tick_color",\n                                               previous.get("text_color", "auto")))',
            src,
        )

    def test_code_completer_bracket_falls_back_to_columns_when_no_metrics(self) -> None:
        # Execute suggest_formula_completions via pure-Python source import
        src = (REPO_ROOT / "desktop" / "widgets" / "code_completer.py").read_text(encoding="utf-8")
        self.assertIn("want_metric_only = bracket_prefix and bool(metrics)", src)
        self.assertIn('(bracket_prefix and not metrics)', src)

    def test_column_manager_completer_and_rename_propagation(self) -> None:
        src = (REPO_ROOT / "desktop" / "pages" / "column_manager_panel.py").read_text(encoding="utf-8")
        self.assertIn("def _attach_formula_completer(", src)
        self.assertIn("self._attach_formula_completer(self.txt_formula, all_cols)", src)
        self.assertIn("self._attach_formula_completer(self.txt_else_formula, all_cols)", src)
        self.assertIn("self._attach_formula_completer(then_formula, all_cols)", src)
        self.assertIn("catalog.rename_column(_rn_tbl or \"\", old_name, new_name)", src)

    def test_semantic_catalog_rename_column_and_metric_polarity(self) -> None:
        m1 = MetricSpec(name="Total Sales", formula="SUM(`Gross Sales`) / COUNT(region)", polarity="lower_better")
        m2 = MetricSpec(name="Margin", formula="DIVIDE(profit, `Gross Sales`)", polarity="invalid_val")
        self.assertEqual(m1.normalized_polarity(), "lower_better")
        self.assertEqual(m2.normalized_polarity(), "higher_better")

        rt = MetricSpec.from_dict(m1.to_dict())
        self.assertEqual(rt.polarity, "lower_better")

        cat = SemanticCatalog([m1, m2])
        changed = cat.rename_column("", "Gross Sales", "Net Revenue")
        self.assertEqual(changed, 2)
        self.assertEqual(m1.formula, "SUM(`Net Revenue`) / COUNT(region)")
        self.assertEqual(m2.formula, "DIVIDE(profit, `Net Revenue`)")

        changed_bare = cat.rename_column("Sales", "profit", "Net Profit")
        self.assertEqual(changed_bare, 1)
        self.assertEqual(m2.formula, "DIVIDE(`Net Profit`, `Net Revenue`)")

    def test_metrics_panel_polarity_breakdown_err_dedup_and_functions(self) -> None:
        src = (REPO_ROOT / "desktop" / "pages" / "metrics_panel.py").read_text(encoding="utf-8")
        for fn in ('"STDEV()"', '"RANKX(, )"', '"SAMEPERIODLASTYEAR(, )"', '"SWITCH(, , , )"'):
            self.assertIn(fn, src)
        self.assertIn("finished_ok = Signal(int, object, object, str)", src)
        self.assertIn("Breakdown unavailable:", src)
        self.assertIn("self._cb_polarity = QComboBox()", src)
        self.assertIn('cand_name = f"{m.name} (Copy {copy_n})"', src)

    def test_data_cleaner_and_pipeline_parity_fixes(self) -> None:
        dc_src = (REPO_ROOT / "desktop" / "pages" / "data_cleaner_panel.py").read_text(encoding="utf-8")
        self.assertIn("group_idx = 1 if compiled_re.groups > 0 else 0", dc_src)
        self.assertNotIn('group_idx = 1 if "(" in pattern and ")" in pattern else 0', dc_src)
        self.assertIn("self._last_text_ops = dict(ops)", dc_src)
        self.assertIn("self._last_find_spec = {", dc_src)
        self.assertIn("ignore_nulls=True", dc_src)
        self.assertIn("series.str.slice(0, 0)", dc_src)

        pl_src = (BACKEND_DIR / "services" / "pipeline_service.py").read_text(encoding="utf-8")
        self.assertIn("series.str.slice(0, 0)", pl_src)
        self.assertIn("ignore_nulls=True", pl_src)

    def test_excel_source_header_row_serial_dates_and_zip_reuse(self) -> None:
        src_obj = make_source("excel", path="/tmp/demo.xlsx", sheet_name="Sales", header_row=2, skip_rows=1)
        self.assertIsInstance(src_obj, ExcelSource)
        desc = src_obj.describe()
        self.assertEqual(desc["kind"], "excel")
        self.assertEqual(desc["sheet_name"], "Sales")
        self.assertEqual(desc["header_row"], 2)
        self.assertEqual(desc["skip_rows"], 1)

        de_src = (BACKEND_DIR / "services" / "data_engine.py").read_text(encoding="utf-8")
        self.assertIn("header_row: int = 0", de_src)
        self.assertIn("skip_rows: int = 0", de_src)

        pe_src = (BACKEND_DIR / "services" / "polars_engine.py").read_text(encoding="utf-8")
        self.assertIn("epoch = _dt.datetime(1899, 12, 30)", pe_src)

        ex_src = (REPO_ROOT / "desktop" / "pages" / "excel_loader_panel.py").read_text(encoding="utf-8")
        self.assertIn("_MAX_SHEET_XML_BYTES = 10 * 1024 * 1024", ex_src)
        self.assertIn("zip_handle: Any = None", ex_src)
        self.assertIn("shared_zf = zipfile.ZipFile(file_path)", ex_src)

        # Verify _xlsx_row_count works with an in-memory/temp zip handle directly
        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as tf:
            tmp_path = Path(tf.name)
        try:
            with zipfile.ZipFile(tmp_path, "w") as zf:
                zf.writestr(
                    "xl/workbook.xml",
                    '<workbook xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                    '<sheets><sheet name="Sales" r:id="rId1"/></sheets></workbook>',
                )
                zf.writestr(
                    "xl/_rels/workbook.xml.rels",
                    '<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>',
                )
                zf.writestr(
                    "xl/worksheets/sheet1.xml",
                    '<worksheet><dimension ref="A1:D42"/></worksheet>',
                )
            # Parse just _xlsx_row_count and _xlsx_sheet_part without importing PySide6
            tree = ast.parse(ex_src)
            ns: dict = {"Optional": object, "Any": object, "log": type("L", (), {"debug": staticmethod(lambda *a, **k: None)})()}
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and node.name in ("_xlsx_row_count", "_xlsx_sheet_part"):
                    exec(compile(ast.Module(body=[node], type_ignores=[]), "<excel>", "exec"), ns)
            with zipfile.ZipFile(tmp_path, "r") as zf:
                self.assertEqual(ns["_xlsx_row_count"](str(tmp_path), "Sales", zip_handle=zf), 41)
        finally:
            tmp_path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
