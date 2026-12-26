"""Regression tests for Round 149 (K-2): DuckDB 2.x compatibility in plugins/duckdb.py."""
from __future__ import annotations

import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class _FakeLazyFrame:
    def __init__(self, sql: str):
        self.sql = sql


class _FakePolarsDF:
    def __init__(self, sql: str):
        self.sql = sql

    def lazy(self) -> _FakeLazyFrame:
        return _FakeLazyFrame(self.sql)


class _DuckDB2Relation:
    """Models DuckDB 2.x DuckDBPyRelation returned by con.sql(...), which supports .pl()."""

    def __init__(self, sql: str):
        self._sql = sql

    def pl(self) -> _FakePolarsDF:
        return _FakePolarsDF(self._sql)


class _DuckDB2Connection:
    """Models DuckDB 2.x DuckDBPyConnection where con.execute(...) has NO .pl() method."""

    def __init__(self):
        self.executed: list[str] = []
        self.sql_queries: list[str] = []
        self.closed = False

    def execute(self, sql: str, params=None):
        self.executed.append(sql)
        return self

    def sql(self, query: str) -> _DuckDB2Relation:
        self.sql_queries.append(query)
        return _DuckDB2Relation(query)

    def interrupt(self) -> None:
        pass

    def close(self) -> None:
        self.closed = True


class TestDuckDB2xCompatR149(unittest.TestCase):
    """Verify DuckDBSource uses con.sql(...).pl() so DuckDB 1.x and 2.x both work."""

    def test_read_uses_relation_pl_compatible_with_duckdb_2x(self) -> None:
        from plugins.duckdb import DuckDBSource

        fake_con = _DuckDB2Connection()
        fake_duckdb = types.ModuleType("duckdb")
        fake_duckdb.connect = lambda *a, **kw: fake_con

        with tempfile.NamedTemporaryFile(suffix=".duckdb") as tf:
            with mock.patch("services.data_source._require_polars"), mock.patch.dict(sys.modules, {"duckdb": fake_duckdb}):
                src = DuckDBSource(uri=f"duckdb:///{tf.name}", table="sales")
                df = src._read()

        self.assertIsInstance(df, _FakePolarsDF)
        self.assertIn("SET enable_external_access = false", fake_con.executed)
        self.assertEqual(len(fake_con.sql_queries), 1)
        self.assertIn("sales", fake_con.sql_queries[0])
        self.assertTrue(fake_con.closed)

    def test_aggregate_frame_uses_relation_pl_and_returns_lazy_on_duckdb_2x(self) -> None:
        from plugins.duckdb import DuckDBSource

        fake_con = _DuckDB2Connection()
        fake_duckdb = types.ModuleType("duckdb")
        fake_duckdb.connect = lambda *a, **kw: fake_con

        with tempfile.NamedTemporaryFile(suffix=".duckdb") as tf:
            with mock.patch("services.data_source._require_polars"), mock.patch.dict(sys.modules, {"duckdb": fake_duckdb}):
                src = DuckDBSource(uri=f"duckdb:///{tf.name}", table="sales")
                lf = src.aggregate_frame("region", "sum", "amt")

        self.assertIsNotNone(lf, "aggregate_frame must not silently fall back to None on DuckDB 2.x")
        self.assertIsInstance(lf, _FakeLazyFrame)
        self.assertIn("SET enable_external_access = false", fake_con.executed)
        self.assertEqual(len(fake_con.sql_queries), 1)
        self.assertIn("GROUP BY", fake_con.sql_queries[0].upper())
        self.assertTrue(fake_con.closed)


if __name__ == "__main__":
    unittest.main()
