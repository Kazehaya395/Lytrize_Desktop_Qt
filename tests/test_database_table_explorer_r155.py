"""Round 155 regression tests: GUI Table Explorer, PostgreSQL catalog browsing,
empty-table Test connection probe, and bundled connectorx dependency.
"""

from __future__ import annotations

import ast
import sqlite3
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class _FakePolarsFrame:
    """Minimal Polars-DataFrame-like object exposing ``iter_rows()``."""

    def __init__(self, rows: list[tuple]) -> None:
        self._rows = list(rows)

    def iter_rows(self):
        return iter(self._rows)


class _FakePolarsModule:
    """Stub ``polars`` module for testing PostgresSource without polars installed."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple, dict]] = []
        self.next_rows: list[tuple] = []
        self.raise_error: Exception | None = None

    def read_database_uri(self, sql: str, uri: str, **kwargs):
        self.calls.append(("read_database_uri", (sql, uri), dict(kwargs)))
        if self.raise_error is not None:
            raise self.raise_error
        return _FakePolarsFrame(self.next_rows)

    def read_database(self, sql: str, connection, **kwargs):
        self.calls.append(("read_database", (sql, connection), dict(kwargs)))
        if self.raise_error is not None:
            raise self.raise_error
        return _FakePolarsFrame(self.next_rows)


def _load_dialog_helpers() -> dict:
    """Extract and execute pure helper functions from database_dialog.py without PySide6."""
    src = (ROOT / "desktop/widgets/database_dialog.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    ns: dict = {}
    wanted_assigns = {"_DEFAULT_SCHEMAS"}
    wanted_funcs = {"_table_identifier", "_format_table_entry", "_filter_table_entries"}
    selected = []
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id in wanted_assigns:
                    selected.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name in wanted_funcs:
            selected.append(node)
    mod = ast.Module(body=selected, type_ignores=[])
    ast.fix_missing_locations(mod)
    exec(compile(mod, "database_dialog_helpers", "exec"), ns)
    return ns


class TestPostgresCatalogBrowseR155(unittest.TestCase):
    """Verify PostgreSQL schema/table browsing and credential redaction."""

    def _make_pg_source(self, fake_pl: _FakePolarsModule, **kwargs):
        from services import data_source as ds
        import plugins.postgres as pg

        with mock.patch.object(ds, "pl", fake_pl), mock.patch.dict(sys.modules, {"polars": fake_pl}):
            return pg.PostgresSource(**kwargs)

    def test_connector_advertises_schema_browse_capability(self) -> None:
        import plugins.postgres as pg

        self.assertIn("schema_browse", pg.CONNECTOR.capabilities)
        self.assertIn("sql_pushdown", pg.CONNECTOR.capabilities)

    def test_supports_schema_browse_and_list_schemas(self) -> None:
        from services import data_source as ds

        fake_pl = _FakePolarsModule()
        fake_pl.next_rows = [("analytics",), ("public",)]
        src = self._make_pg_source(
            fake_pl,
            uri="postgresql://postgres:secret@localhost:5432/my_database?sslmode=prefer",
            query="SELECT 1",
            engine="connectorx",
        )
        self.assertTrue(src.supports_schema_browse())

        with mock.patch.object(ds, "pl", fake_pl), mock.patch.dict(sys.modules, {"polars": fake_pl}):
            schemas = src.list_schemas()

        self.assertEqual(schemas, ["analytics", "public"])
        self.assertEqual(len(fake_pl.calls), 1)
        fn_name, (sql, uri), kwargs = fake_pl.calls[0]
        self.assertEqual(fn_name, "read_database_uri")
        self.assertIn("information_schema.tables", sql)
        self.assertIn("'pg_catalog'", sql)
        self.assertEqual(kwargs, {"engine": "connectorx"})
        self.assertIn("localhost:5432/my_database", uri)

    def test_list_tables_normalizes_types_and_escapes_schema_filter(self) -> None:
        from services import data_source as ds

        fake_pl = _FakePolarsModule()
        fake_pl.next_rows = [
            ("public", "my_table_name", "BASE TABLE"),
            ("analytics", "daily_sleep", "VIEW"),
            ("analytics", "mv_summary", "MATERIALIZED VIEW"),
        ]
        src = self._make_pg_source(
            fake_pl,
            uri="postgresql://postgres:pw@localhost:5432/my_database",
            query="SELECT 1",
        )
        with mock.patch.object(ds, "pl", fake_pl), mock.patch.dict(sys.modules, {"polars": fake_pl}):
            tables = src.list_tables()

        self.assertEqual(
            tables,
            [
                {"schema": "public", "name": "my_table_name", "type": "table"},
                {"schema": "analytics", "name": "daily_sleep", "type": "view"},
                {"schema": "analytics", "name": "mv_summary", "type": "view"},
            ],
        )

        # Filtered query must safely escape single quotes
        fake_pl.calls.clear()
        fake_pl.next_rows = []
        with mock.patch.object(ds, "pl", fake_pl), mock.patch.dict(sys.modules, {"polars": fake_pl}):
            src.list_tables(schema="evil' OR '1'='1")

        _, (filtered_sql, _), _ = fake_pl.calls[0]
        self.assertIn("WHERE table_schema = 'evil'' OR ''1''=''1'", filtered_sql)

    def test_list_tables_redacts_password_in_error(self) -> None:
        from services import data_source as ds

        fake_pl = _FakePolarsModule()
        fake_pl.raise_error = RuntimeError(
            "could not connect to postgresql://postgres:SuperSecret99@localhost:5432/my_database"
        )
        src = self._make_pg_source(
            fake_pl,
            uri="postgresql://postgres:SuperSecret99@localhost:5432/my_database",
            query="SELECT 1",
        )
        with mock.patch.object(ds, "pl", fake_pl), mock.patch.dict(sys.modules, {"polars": fake_pl}):
            with self.assertRaises(ds.DataSourceError) as ctx:
                src.list_tables()

        msg = str(ctx.exception)
        self.assertNotIn("SuperSecret99", msg)
        self.assertIn("***@", msg)

    def test_sqlite_list_tables_real_database(self) -> None:
        from services import data_source as ds

        fake_pl = _FakePolarsModule()
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sample.db"
            con = sqlite3.connect(str(db_path))
            try:
                con.execute("CREATE TABLE sleep_data (id INTEGER, mins INTEGER)")
                con.execute("CREATE TABLE users (id INTEGER, name TEXT)")
                con.execute("CREATE VIEW v_sleep AS SELECT id, mins FROM sleep_data")
                con.commit()
            finally:
                con.close()

            with mock.patch.object(ds, "pl", fake_pl):
                src = ds.SqlSource(uri=f"sqlite:///{db_path}", query="SELECT 1")
                self.assertTrue(src.supports_schema_browse())
                self.assertEqual(src.list_schemas(), ["main"])
                tables = src.list_tables()

        self.assertEqual(
            tables,
            [
                {"schema": "main", "name": "sleep_data", "type": "table"},
                {"schema": "main", "name": "users", "type": "table"},
                {"schema": "main", "name": "v_sleep", "type": "view"},
            ],
        )


class TestDatabaseDialogTableExplorerR155(unittest.TestCase):
    """Verify DatabaseDialog table explorer helpers, AST lifecycle, and test-connection fix."""

    def test_table_identifier_and_formatting_helpers(self) -> None:
        ns = _load_dialog_helpers()
        table_ident = ns["_table_identifier"]
        format_entry = ns["_format_table_entry"]
        filter_entries = ns["_filter_table_entries"]

        self.assertEqual(
            table_ident({"schema": "public", "name": "my_table_name", "type": "table"}),
            "my_table_name",
        )
        self.assertEqual(
            table_ident({"schema": "main", "name": "orders", "type": "table"}),
            "orders",
        )
        self.assertEqual(
            table_ident({"schema": "analytics", "name": "daily_sleep", "type": "view"}),
            "analytics.daily_sleep",
        )
        self.assertEqual(table_ident({"schema": "public", "name": ""}), "")

        self.assertEqual(
            format_entry({"schema": "public", "name": "my_table_name", "type": "table"}),
            "my_table_name  (table)",
        )
        self.assertEqual(
            format_entry({"schema": "analytics", "name": "daily_sleep", "type": "view"}),
            "analytics.daily_sleep  (view)",
        )

        entries = [
            {"schema": "public", "name": "my_table_name", "type": "table"},
            {"schema": "analytics", "name": "daily_sleep", "type": "view"},
            {"schema": "billing", "name": "invoices", "type": "table"},
        ]
        self.assertEqual(len(filter_entries(entries, "")), 3)
        self.assertEqual(
            [e["name"] for e in filter_entries(entries, "sleep")],
            ["daily_sleep"],
        )
        self.assertEqual(
            [e["name"] for e in filter_entries(entries, "billing")],
            ["invoices"],
        )
        self.assertEqual(
            [e["name"] for e in filter_entries(entries, "view")],
            ["daily_sleep"],
        )

    def test_dialog_ast_has_table_explorer_and_clean_worker_retirement(self) -> None:
        src = (ROOT / "desktop/widgets/database_dialog.py").read_text(encoding="utf-8")
        tree = ast.parse(src)

        def _find_method(cls_name: str, method_name: str) -> str:
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef) and node.name == cls_name:
                    for item in node.body:
                        if isinstance(item, ast.FunctionDef) and item.name == method_name:
                            return ast.get_source_segment(src, item) or ""
            raise AssertionError(f"{cls_name}.{method_name} not found")

        on_browse = _find_method("DatabaseDialog", "_on_browse_tables")
        retire_tables = _find_method("DatabaseDialog", "_retire_tables_worker")
        done_src = _find_method("DatabaseDialog", "done")
        on_test = _find_method("DatabaseDialog", "_on_test")
        clicked = _find_method("DatabaseDialog", "_on_table_item_clicked")
        dbl_clicked = _find_method("DatabaseDialog", "_on_table_item_double_clicked")
        worker_run = _find_method("_ListTablesWorker", "run")

        # Worker lifecycle: parent=None, detached & retired cleanly
        self.assertIn("_ListTablesWorker(spec, parent=None)", on_browse)
        self.assertNotIn("_ListTablesWorker(spec, parent=self)", on_browse)
        self.assertIn("_retire_tables_worker()", on_browse)
        self.assertIn("retire_worker(", retire_tables)
        self.assertIn("_retire_tables_worker()", done_src)
        self.assertIn("_retire_test_worker()", done_src)

        # Worker calls list_tables() and redacts errors
        self.assertIn("source.list_tables()", worker_run)
        self.assertIn("_redact(str(exc))", worker_run)

        # Test connection works even when table field is empty
        self.assertIn("_connection_spec()", on_test)

        # Clicking selects table; double-clicking selects & loads
        self.assertIn("self.le_table.setText(ident)", clicked)
        self.assertIn("self._on_load()", dbl_clicked)

    def test_connectorx_declared_in_requirements_and_pyproject(self) -> None:
        req = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        self.assertIn("connectorx>=0.4.0", req)
        self.assertIn('"connectorx>=0.4.0"', pyproject)


if __name__ == "__main__":
    unittest.main()
