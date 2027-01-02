"""Verification tests for Track 1 (R232): Data Warehouse Add-Ons & Local Encrypted Credentials."""

from __future__ import annotations

import ast
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
for p in (str(REPO_ROOT), str(REPO_ROOT / "backend")):
    if p not in sys.path:
        sys.path.insert(0, p)


class _MiniSeries:
    def __init__(self, values: list):
        self._values = list(values)

    def to_list(self) -> list:
        return list(self._values)


class _MiniSchema:
    def __init__(self, cols: list[str]):
        self._cols = list(cols)
    def names(self) -> list[str]:
        return list(self._cols)

class _MiniLazyFrame:
    def __init__(self, df: "_MiniDataFrame"):
        self._df = df

    def collect_schema(self) -> _MiniSchema:
        return _MiniSchema(self._df.columns)

    def with_row_index(self, name: str = "_ly_row_id", offset: int = 0) -> "_MiniLazyFrame":
        return self

    def collect(self) -> "_MiniDataFrame":
        return self._df


class _MiniDataFrame:
    def __init__(self, data=None, schema=None, orient="row"):
        if isinstance(data, dict):
            self.columns = list(data.keys())
            lengths = [len(v) for v in data.values()]
            n = lengths[0] if lengths else 0
            self._rows = [tuple(data[c][i] for c in self.columns) for i in range(n)]
        elif data is None:
            self.columns = list(schema or [])
            self._rows = []
        else:
            self.columns = list(schema or [])
            self._rows = [tuple(r) for r in data]

    @property
    def height(self) -> int:
        return len(self._rows)

    def __getitem__(self, col: str) -> _MiniSeries:
        idx = self.columns.index(col)
        return _MiniSeries([r[idx] for r in self._rows])

    def iter_rows(self, named: bool = False):
        if not named:
            return iter(self._rows)
        return (dict(zip(self.columns, r)) for r in self._rows)

    def lazy(self) -> _MiniLazyFrame:
        return _MiniLazyFrame(self)


def _install_mini_polars_if_missing():
    """Provide a minimal in-memory polars shim when running in stdlib-only CI."""
    try:
        import polars  # noqa: F401
        return None
    except ImportError:
        fake = types.ModuleType("polars")
        fake.DataFrame = _MiniDataFrame  # type: ignore[attr-defined]
        fake.LazyFrame = _MiniLazyFrame  # type: ignore[attr-defined]
        fake.from_arrow = lambda tbl: tbl  # type: ignore[attr-defined]
        sys.modules["polars"] = fake
        from services import data_source as ds
        ds.pl = fake
        return fake


class _FakeArrowCursor:
    """Minimal DB-API cursor supporting both Arrow fetch and tuple fetch."""

    def __init__(self, rows: list[tuple], cols: list[str], *, arrow_method: str = "fetch_arrow_all"):
        self._rows = rows
        self._cols = cols
        self.description = [(c,) for c in cols]
        self.executed: list[str] = []
        self._arrow_method = arrow_method

    def execute(self, sql: str) -> None:
        self.executed.append(sql)

    def fetchall(self):
        return list(self._rows)

    def close(self) -> None:
        pass


class _FakeConn:
    def __init__(self, cursor: _FakeArrowCursor):
        self._cursor = cursor
        self.closed = False

    def cursor(self):
        return self._cursor

    def close(self) -> None:
        self.closed = True


class TestDbCredentialStore(unittest.TestCase):
    def test_encrypted_roundtrip_and_zero_keyring(self) -> None:
        from services import db_credential_store as store

        src_text = (REPO_ROOT / "backend" / "services" / "db_credential_store.py").read_text(encoding="utf-8")
        self.assertNotIn("import keyring", src_text)

        with tempfile.TemporaryDirectory() as tmp:
            fake_db = Path(tmp) / "lytrize.db"
            with mock.patch.dict(os.environ, {"LYTRIZE_DB_PATH": str(fake_db)}):
                store.save_profile(
                    "Prod Snowflake",
                    "snowflake",
                    {
                        "host": "xy12345.us-east-1",
                        "user": "analyst",
                        "password": "SuperSecretPassword!99",
                        "database": "SALES",
                        "extra": {"warehouse": "COMPUTE_WH", "schema": "PUBLIC"},
                    },
                )
                cred_file = store.credentials_path()
                self.assertTrue(cred_file.is_file())
                raw_bytes = cred_file.read_bytes()
                self.assertNotIn(b"SuperSecretPassword!99", raw_bytes)
                self.assertNotIn(b"COMPUTE_WH", raw_bytes)

                if os.name == "posix":
                    self.assertEqual(cred_file.stat().st_mode & 0o777, 0o600)

                listed = store.list_profiles(kind="snowflake")
                self.assertEqual(len(listed), 1)
                self.assertEqual(listed[0]["name"], "Prod Snowflake")
                self.assertEqual(listed[0]["fields"]["password"], "***")

                loaded = store.load_profile("Prod Snowflake")
                self.assertIsNotNone(loaded)
                self.assertEqual(loaded["fields"]["password"], "SuperSecretPassword!99")
                self.assertEqual(loaded["fields"]["extra"]["warehouse"], "COMPUTE_WH")

                self.assertTrue(store.delete_profile("Prod Snowflake"))
                self.assertIsNone(store.load_profile("Prod Snowflake"))


class TestAddonManager(unittest.TestCase):
    def test_isolated_addon_activation_and_uninstall(self) -> None:
        from services import addon_manager as am

        self.assertIn("snowflake", am.ADDON_CATALOG)
        self.assertIn("databricks", am.ADDON_CATALOG)

        with tempfile.TemporaryDirectory() as tmp:
            fake_db = Path(tmp) / "lytrize.db"
            with mock.patch.dict(os.environ, {"LYTRIZE_DB_PATH": str(fake_db)}):
                target = am.addon_dir("databricks")
                pkg = target / "databricks"
                pkg.mkdir(parents=True, exist_ok=True)
                (pkg / "__init__.py").write_text("", encoding="utf-8")
                (pkg / "sql.py").write_text("def connect(**kw): return None\n", encoding="utf-8")

                am.activate_installed_addons()
                st = am.addon_status("databricks")
                self.assertTrue(st["ready"])
                self.assertTrue(st["installed_locally"])

                self.assertTrue(am.uninstall_addon("databricks"))
                self.assertFalse(target.exists())


class TestWarehousePlugins(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._shim = _install_mini_polars_if_missing()

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._shim is not None:
            sys.modules.pop("polars", None)
            from services import data_source as ds
            ds.pl = None

    def test_plugins_discover_cleanly_without_failures(self) -> None:
        from services.connector_plugins import load_connector_plugins

        res = load_connector_plugins()
        self.assertEqual(res.failures, [], f"Unexpected plugin failures: {res.failures}")
        kinds = set(res.kinds)
        self.assertTrue({"postgres", "duckdb", "snowflake", "databricks"}.issubset(kinds))

    def test_snowflake_uri_and_mocked_queries(self) -> None:
        from services.connector_plugins import compose_uri, load_connector_plugins
        from services import data_source as ds

        res = load_connector_plugins()
        spec = next(s for s in res.specs if s.kind == "snowflake")
        self.assertEqual(spec.addon_id, "snowflake")
        self.assertIn("schema_browse", spec.capabilities)
        self.assertTrue(any(f["key"] == "warehouse" for f in spec.extra_fields))

        uri = compose_uri(
            spec,
            host="xy12345.us-east-1",
            port=0,
            database="ANALYTICS",
            user="alice",
            password="p@ss word",
            sslmode="",
            extra={"warehouse": "COMPUTE_WH", "schema": "PUBLIC", "role": "ANALYST"},
        )
        self.assertTrue(uri.startswith("snowflake://alice:p%40ss%20word@xy12345.us-east-1/ANALYTICS?"))
        self.assertIn("warehouse=COMPUTE_WH", uri)
        self.assertIn("role=ANALYST", uri)

        cur = _FakeArrowCursor([("Berlin", 21.5), ("Paris", 23.0)], ["city", "temp_c"])
        src = ds.make_source("snowflake", uri=uri, connection=_FakeConn(cur), table="weather", limit=10)
        df = src.lazy_frame().collect()
        self.assertEqual(df.height, 2)
        self.assertIn("city", df.columns)

        cur_s = _FakeArrowCursor([("2026-01-01", "PUBLIC"), ("2026-01-01", "INFORMATION_SCHEMA")], ["created_on", "name"])
        src_s = ds.make_source("snowflake", uri=uri, connection=_FakeConn(cur_s), query="SELECT 1")
        self.assertEqual(src_s.list_schemas(), ["PUBLIC"])

        cur_t = _FakeArrowCursor([("2026-01-01", "ORDERS", "PUBLIC")], ["created_on", "name", "schema_name"])
        src_t = ds.make_source("snowflake", uri=uri, connection=_FakeConn(cur_t), query="SELECT 1")
        tables = src_t.list_tables("PUBLIC")
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["qualified"], "ANALYTICS.PUBLIC.ORDERS")

    def test_databricks_uri_and_mocked_queries(self) -> None:
        from services.connector_plugins import compose_uri, load_connector_plugins
        from services import data_source as ds

        res = load_connector_plugins()
        spec = next(s for s in res.specs if s.kind == "databricks")
        self.assertEqual(spec.addon_id, "databricks")
        self.assertEqual(spec.auth_mode, "token")
        self.assertIn("schema_browse", spec.capabilities)
        self.assertTrue(any(f["key"] == "http_path" for f in spec.extra_fields))

        uri = compose_uri(
            spec,
            host="adb-12345.12.azuredatabricks.net",
            port=0,
            database="",
            user="",
            password="dapi_secret_token",
            sslmode="",
            extra={"http_path": "/sql/1.0/warehouses/abc", "catalog": "main", "schema": "sales"},
        )
        self.assertIn("databricks://token:dapi_secret_token@adb-12345.12.azuredatabricks.net", uri)
        self.assertIn("http_path=/sql/1.0/warehouses/abc", uri)
        self.assertIn("catalog=main", uri)
        self.assertIn("schema=sales", uri)

        cur = _FakeArrowCursor([("North", 5000), ("South", 3200)], ["region", "revenue"])
        src = ds.make_source("databricks", uri=uri, connection=_FakeConn(cur), table="orders", limit=10)
        df = src.lazy_frame().collect()
        self.assertEqual(df.height, 2)
        self.assertIn("revenue", df.columns)

        cur_t = _FakeArrowCursor([("sales", "orders", False)], ["database", "tableName", "isTemporary"])
        src_t = ds.make_source("databricks", uri=uri, connection=_FakeConn(cur_t), query="SELECT 1")
        tables = src_t.list_tables("sales")
        self.assertEqual(len(tables), 1)
        self.assertEqual(tables[0]["qualified"], "main.sales.orders")

    def test_database_dialog_ast_methods_exist(self) -> None:
        tree = ast.parse((REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8"))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DatabaseDialog")
        methods = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
        expected = {
            "_rebuild_extra_fields",
            "_extra_values",
            "_refresh_driver_banner",
            "_retire_addon_worker",
            "_on_install_addon",
            "_on_addon_progress",
            "_on_addon_finished",
            "_refresh_saved_profiles",
            "_on_saved_profile_selected",
            "_on_save_profile",
            "_on_delete_profile",
        }
        self.assertTrue(expected.issubset(methods), f"Missing methods: {expected - methods}")




class TestDatabricksR251UxAndQuoting(unittest.TestCase):
    def test_databricks_backtick_quoting_and_3part_table_identifier(self) -> None:
        from plugins.databricks import _compose_databricks_uri, _parse_databricks_uri, DatabricksSource

        # Blank catalog + non-empty schema must NOT leak schema into catalog
        uri = _compose_databricks_uri(
            host="https://dbc-4bb2477c-8b4f.cloud.databricks.com/",
            port=0,
            database="",
            user="",
            password="dapi_test_token",
            sslmode="",
            extra={"http_path": "/sql/1.0/warehouses/abc123", "catalog": "", "schema": "default"},
        )
        parsed = _parse_databricks_uri(uri)
        self.assertEqual(parsed["server_hostname"], "dbc-4bb2477c-8b4f.cloud.databricks.com")
        self.assertNotIn("catalog", parsed)
        self.assertEqual(parsed["schema"], "default")

        # 3-part Unity Catalog identifier uses backticks (zero ANSI double-quote syntax errors)
        with mock.patch("services.data_source._require_polars", return_value=None):
            ds = DatabricksSource(
                uri=uri,
                table="eu_cilmate_project.eu_weather_open_meteo.historical_weather_data_parquet",
                limit=500000,
            )
            eff = ds.effective_query()
            self.assertIn("`eu_cilmate_project`.`eu_weather_open_meteo`.`historical_weather_data_parquet`", eff)
            self.assertNotIn('"eu_weather_open_meteo"', eff)
            self.assertIn("LIMIT 500000", eff)

    def test_databricks_list_tables_auto_discovers_catalogs_when_catalog_and_schema_blank(self) -> None:
        from plugins.databricks import _compose_databricks_uri, DatabricksSource

        uri = _compose_databricks_uri(
            host="dbc-4bb2477c-8b4f.cloud.databricks.com",
            port=0,
            database="",
            user="",
            password="dapi_test_token",
            sslmode="",
            extra={"http_path": "/sql/1.0/warehouses/abc123", "catalog": "", "schema": ""},
        )

        class _FakeFrame:
            def __init__(self, cols, rows):
                self.columns = cols
                self._rows = rows
                self.height = len(rows)

            def __getitem__(self, col):
                idx = self.columns.index(col)
                class _Col:
                    def __init__(self, vals):
                        self._vals = vals
                    def to_list(self):
                        return list(self._vals)
                return _Col([r[idx] for r in self._rows])

            def iter_rows(self, named=False):
                if named:
                    return [dict(zip(self.columns, r)) for r in self._rows]
                return list(self._rows)

        with mock.patch("services.data_source._require_polars", return_value=None):
            ds = DatabricksSource(uri=uri, query="SELECT 1", connection=object())

            def _fake_exec(sql_text, *, conn=None):
                if sql_text == "SHOW CATALOGS":
                    return _FakeFrame(["catalog"], [["system"], ["eu_cilmate_project"]])
                if sql_text == "SHOW SCHEMAS IN `eu_cilmate_project`":
                    return _FakeFrame(["databaseName"], [["information_schema"], ["eu_weather_open_meteo"]])
                if sql_text == "SHOW TABLES IN `eu_cilmate_project`.`eu_weather_open_meteo`":
                    return _FakeFrame(
                        ["database", "tableName", "isTemporary"],
                        [["eu_weather_open_meteo", "historical_weather_data_parquet", False]],
                    )
                return _FakeFrame(["col"], [])

            with mock.patch.object(ds, "_execute_to_polars", side_effect=_fake_exec):
                tables = ds.list_tables()
                self.assertEqual(len(tables), 1)
                self.assertEqual(
                    tables[0]["qualified"],
                    "eu_cilmate_project.eu_weather_open_meteo.historical_weather_data_parquet",
                )

    def test_database_dialog_and_upload_page_r251_ux_contracts(self) -> None:
        dd_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        for token in (
            "btn_copy_table",
            "btn_query_table",
            "btn_preview",
            "class _PreviewWorker",
            "def prefill_from_spec(",
            "def _on_copy_selected_table(",
            "def _on_query_selected_table(",
            "def _on_preview(",
        ):
            self.assertIn(token, dd_src)

        up_src = (REPO_ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
        self.assertIn("btn_edit_query", up_src)
        self.assertIn("def _on_edit_db_query(", up_src)

    def test_r252_compact_table_headers_and_resizable_clearable_preview(self) -> None:
        theme_src = (REPO_ROOT / "desktop" / "theme.py").read_text(encoding="utf-8")
        self.assertIn("HEADER_FONT_PT = 10", theme_src)
        self.assertIn("QHeaderView::section:vertical", theme_src)
        self.assertIn("font-weight: 400; font-size: 9pt;", theme_src)

        model_src = (REPO_ROOT / "desktop" / "widgets" / "dataframe_model.py").read_text(encoding="utf-8")
        self.assertIn("QFont.Weight.DemiBold", model_src)
        self.assertIn("QFont.Weight.Normal", model_src)
        self.assertNotIn('QFont("Inter", 10, QFont.Weight.Bold)', model_src)

        dlg_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertNotIn("tbl_preview.setMaximumHeight(", dlg_src)
        self.assertIn("btn_clear_preview", dlg_src)
        self.assertIn("def _on_clear_preview(", dlg_src)
        self.assertIn('df = df.drop("__ly_row_id")', dlg_src)

    def test_r253_databricks_list_tables_single_query_and_single_session(self) -> None:
        from plugins.databricks import DatabricksSource

        class _InfoSchemaCursor:
            def __init__(self) -> None:
                self.queries: list[str] = []
                self.description = []

            def execute(self, sql: str) -> None:
                self.queries.append(sql)
                if "system.information_schema.tables" in sql:
                    self._rows = [
                        ("eu_cilmate_project", "eu_weather_open_meteo", "historical_weather_data_parquet", "MANAGED"),
                        ("samples", "accuweather", "forecast_daily_calendar_metric", "VIEW"),
                    ]
                    self.description = [
                        ("table_catalog",), ("table_schema",), ("table_name",), ("table_type",),
                    ]
                else:
                    self._rows = []
                    self.description = []

            def fetchall(self):
                return self._rows

            def close(self) -> None:
                pass

        class _CountingConn:
            def __init__(self, cur) -> None:
                self._cur = cur
                self.closed = 0

            def cursor(self):
                return self._cur

            def close(self) -> None:
                self.closed += 1

        class _FakePolarsFrame:
            def __init__(self, rows, schema=None, orient="row"):
                self.columns = list(schema or [])
                self._rows = list(rows or [])
                self.height = len(self._rows)

            def iter_rows(self, named=False):
                if named:
                    return [dict(zip(self.columns, r)) for r in self._rows]
                return list(self._rows)

        class _FakePolarsMod:
            DataFrame = _FakePolarsFrame

        cur = _InfoSchemaCursor()
        conn = _CountingConn(cur)
        with mock.patch("services.data_source._require_polars", return_value=None),              mock.patch("plugins.databricks._require_polars", return_value=None),              mock.patch.dict(sys.modules, {"polars": _FakePolarsMod()}):
            src = DatabricksSource(
                uri="databricks://token:dapi_tok@dbc-test.cloud.databricks.com?http_path=/sql/1.0/warehouses/xyz",
                query="SELECT 1",
            )
            with mock.patch.object(src, "_connect", return_value=conn) as m_connect:
                tables = src.list_tables()
        self.assertEqual(m_connect.call_count, 1)
        self.assertEqual(conn.closed, 1)
        self.assertEqual(len(cur.queries), 1)
        self.assertEqual(len(tables), 2)
        self.assertEqual(tables[0]["qualified"], "eu_cilmate_project.eu_weather_open_meteo.historical_weather_data_parquet")
        self.assertEqual(tables[0]["type"], "table")
        self.assertEqual(tables[1]["qualified"], "samples.accuweather.forecast_daily_calendar_metric")
        self.assertEqual(tables[1]["type"], "view")

    def test_r254_chart_option_keys_excluded_from_required_columns_and_databricks_db_kind(self) -> None:
        cs_tree = ast.parse((REPO_ROOT / "backend" / "services" / "chart_service.py").read_text(encoding="utf-8"))
        opt_keys = set()
        for node in cs_tree.body:
            if isinstance(node, ast.Assign):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name) and tgt.id == "_OPTION_CONFIG_KEYS":
                        opt_keys = set(ast.literal_eval(node.value.args[0]))
        expected_options = {
            "bar_style", "pareto_mode", "area_mode", "chart_mode",
            "goal_mode", "goal_value", "pace_mode", "pace_pct",
            "sort_dir", "target_agg", "target_mode", "target_value",
            "total_dots", "waffle_layout",
        }
        self.assertTrue(expected_options.issubset(opt_keys), f"Missing option keys: {expected_options - opt_keys}")

        sr_src = (REPO_ROOT / "backend" / "services" / "session_refresh_service.py").read_text(encoding="utf-8")
        self.assertIn('"databricks"', sr_src)

    def test_r255_dashboard_refresh_preserves_tiling_floating_geometry_and_title(self) -> None:
        dp_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("def _sync_live_layout_to_saved_session(", dp_src)
        self.assertIn("self._sync_live_layout_to_saved_session(sid)", dp_src)
        self.assertIn('self.bridge.set("tile_geometry", merged_live_geom)', dp_src)
        # Ensure apply_to_bridge in refresh() is followed by _sync_page_layout_mode_toggle()
        idx_apply = dp_src.rfind('page_state.apply_to_bridge(self.bridge.set,')
        self.assertGreater(idx_apply, 0)
        tail = dp_src[idx_apply:idx_apply + 900]
        self.assertIn("self._sync_page_layout_mode_toggle()", tail)
        self.assertIn("self._sync_page_title_toggle()", tail)
        self.assertIn("saved_tiles_fallback", dp_src[idx_apply - 200:idx_apply + 500])

    def test_r256_snowflake_pretest_hardening(self) -> None:
        from plugins.snowflake import (
            CONNECTOR,
            SnowflakeSource,
            _clean_account,
            _compose_snowflake_uri,
            _parse_snowflake_uri,
            _sf_show_ident,
        )

        # 1. Account normalization strips https://, trailing paths and .snowflakecomputing.com
        self.assertEqual(_clean_account("https://xy12345.us-east-1.snowflakecomputing.com/console"), "xy12345.us-east-1")
        self.assertEqual(_clean_account("myorg-myacct.SNOWFLAKECOMPUTING.COM/"), "myorg-myacct")

        # 2. Optional database & schema + SSO (empty password) URI composition and parsing
        uri = _compose_snowflake_uri(
            host="https://xy12345.us-east-1.snowflakecomputing.com",
            port=0,
            database="",
            user="alice",
            password="",
            sslmode="",
            extra={"warehouse": "COMPUTE_WH", "schema": "", "authenticator": "externalbrowser"},
        )
        self.assertEqual(uri, "snowflake://alice@xy12345.us-east-1?warehouse=COMPUTE_WH&authenticator=externalbrowser")
        parsed = _parse_snowflake_uri(uri)
        self.assertEqual(parsed["account"], "xy12345.us-east-1")
        self.assertEqual(parsed["user"], "alice")
        self.assertEqual(parsed["warehouse"], "COMPUTE_WH")
        self.assertEqual(parsed["authenticator"], "externalbrowser")
        # Also auto-defaults to externalbrowser when both password and Auth mode are blank
        sso_auto = _parse_snowflake_uri("snowflake://alice@xy12345.us-east-1?warehouse=COMPUTE_WH")
        self.assertEqual(sso_auto["authenticator"], "externalbrowser")
        self.assertNotIn("database", parsed)
        self.assertNotIn("schema", parsed)
        self.assertNotIn("password", parsed)

        # Schema default is blank (optional)
        schema_field = [f for f in CONNECTOR.extra_fields if f["key"] == "schema"][0]
        self.assertEqual(schema_field.get("default"), "")
        self.assertEqual(_sf_show_ident("my_db"), "my_db")
        self.assertEqual(_sf_show_ident("MyMixedDb"), '"MyMixedDb"')
        self.assertEqual(CONNECTOR.host_label, "Account identifier")
        self.assertEqual(CONNECTOR.user_label, "Login name")

        # 3. Single-session list_tables() returns 3-part qualified tables & views
        class _FakePolarsFrame:
            def __init__(self, rows, schema=None, orient="row", infer_schema_length=None):
                self.columns = list(schema or [])
                self._rows = list(rows or [])
                self.height = len(self._rows)

            def iter_rows(self, named=False):
                if named:
                    return [dict(zip(self.columns, r)) for r in self._rows]
                return list(self._rows)

        class _FakePolarsMod:
            DataFrame = _FakePolarsFrame

        class _SfCursor:
            def __init__(self) -> None:
                self.queries: list[str] = []
                self.description = []
                self._rows = []

            def execute(self, sql: str) -> None:
                self.queries.append(sql)
                if sql == "SHOW TABLES IN ACCOUNT":
                    self._rows = [
                        ("2026-01-01", "WEATHER_DATA", "EU_CLIMATE", "RAW"),
                        ("2026-01-01", "INTERNAL_TBL", "SNOWFLAKE", "ACCOUNT_USAGE"),
                    ]
                    self.description = [("created_on",), ("name",), ("database_name",), ("schema_name",)]
                elif sql == "SHOW VIEWS IN ACCOUNT":
                    self._rows = [("2026-01-01", "DAILY_SUMMARY_V", "EU_CLIMATE", "ANALYTICS")]
                    self.description = [("created_on",), ("name",), ("database_name",), ("schema_name",)]
                elif 'SELECT * FROM "eu_climate"."raw"."weather_data"' in sql:
                    raise RuntimeError("002003 (42S02): SQL compilation error: Object does not exist")
                elif 'SELECT * FROM "EU_CLIMATE"."RAW"."WEATHER_DATA"' in sql:
                    self._rows = [("Berlin", 18.5)]
                    self.description = [("CITY",), ("TEMP_C",)]
                else:
                    self._rows = []
                    self.description = []

            def fetchall(self):
                return self._rows

            def close(self) -> None:
                pass

        class _CountingConn:
            def __init__(self, cur) -> None:
                self._cur = cur
                self.closed = 0

            def cursor(self):
                return self._cur

            def close(self) -> None:
                self.closed += 1

        cur = _SfCursor()
        conn = _CountingConn(cur)
        with mock.patch("services.data_source._require_polars", return_value=None), \
             mock.patch("plugins.snowflake._require_polars", return_value=None), \
             mock.patch.dict(sys.modules, {"polars": _FakePolarsMod()}):
            src = SnowflakeSource(
                uri="snowflake://alice:secret@xy12345.us-east-1?warehouse=COMPUTE_WH",
                query="SELECT 1",
            )
            with mock.patch.object(src, "_connect", return_value=conn) as m_connect:
                tables = src.list_tables()
            self.assertEqual(m_connect.call_count, 1)
            self.assertEqual(conn.closed, 1)
            self.assertEqual(len(tables), 2)
            self.assertEqual(tables[0]["qualified"], "EU_CLIMATE.RAW.WEATHER_DATA")
            self.assertEqual(tables[0]["type"], "table")
            self.assertEqual(tables[1]["qualified"], "EU_CLIMATE.ANALYTICS.DAILY_SUMMARY_V")
            self.assertEqual(tables[1]["type"], "view")

            # 4. Lowercase direct table auto-retries with uppercase-quoted identifiers
            tbl_src = SnowflakeSource(
                uri="snowflake://alice:secret@xy12345.us-east-1?warehouse=COMPUTE_WH",
                table="eu_climate.raw.weather_data",
                limit=20,
            )
            with mock.patch.object(tbl_src, "_connect", return_value=conn):
                df = tbl_src._read()
            self.assertEqual(df.height, 1)
            self.assertEqual(df.columns, ["CITY", "TEMP_C"])

        # 5. DatabaseDialog Edit Query prefill matches string itemData and Snowflake placeholders
        dlg_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertIn('item_kind = cspec if isinstance(cspec, str) else getattr(cspec, "kind", "")', dlg_src)
        self.assertIn('if spec.kind == "snowflake" and "warehouse" not in extra_ph:', dlg_src)
        sr_src = (REPO_ROOT / "backend" / "services" / "session_refresh_service.py").read_text(encoding="utf-8")
        self.assertIn('"snowflake"', sr_src)

    def test_r257_bigquery_addon_and_plugin(self) -> None:
        from services.addon_manager import ADDON_CATALOG
        from services.connector_plugins import compose_uri, load_connector_plugins
        from plugins.bigquery import (
            BigQuerySource,
            _clean_project,
            _compose_bigquery_uri,
            _parse_bigquery_uri,
        )

        # 1. Registered in ADDON_CATALOG and discovered cleanly without failures
        self.assertIn("bigquery", ADDON_CATALOG)
        self.assertEqual(ADDON_CATALOG["bigquery"].check_modules, ("google.cloud.bigquery",))
        res = load_connector_plugins()
        self.assertEqual(res.failures, [])
        spec = next(s for s in res.specs if s.kind == "bigquery")
        self.assertEqual(spec.addon_id, "bigquery")
        self.assertEqual(spec.auth_mode, "keypair")
        self.assertIn("schema_browse", spec.capabilities)

        # 2. Project cleanup, URI composition & parsing (Service Account JSON & ADC)
        self.assertEqual(
            _clean_project("https://console.cloud.google.com/bigquery?project=my-gcp-project-123"),
            "my-gcp-project-123",
        )
        uri = compose_uri(
            spec,
            host="my-gcp-project",
            port=0,
            database="",
            user="",
            password="",
            sslmode="",
            extra={"credentials_path": "/tmp/sa-key.json", "dataset": "sales_ds", "location": "US"},
        )
        self.assertEqual(uri, "bigquery://my-gcp-project/sales_ds?credentials_path=/tmp/sa-key.json&location=US")
        parsed = _parse_bigquery_uri(uri)
        self.assertEqual(parsed["project"], "my-gcp-project")
        self.assertEqual(parsed["dataset"], "sales_ds")
        self.assertEqual(parsed["credentials_path"], "/tmp/sa-key.json")
        self.assertEqual(parsed["location"], "US")

        # Optional dataset & credentials (ADC mode)
        adc_uri = _compose_bigquery_uri(
            host="bigquery-public-data",
            port=0,
            database="",
            user="",
            password="",
            sslmode="",
            extra={},
        )
        self.assertEqual(adc_uri, "bigquery://bigquery-public-data")

        # 3. Hyphenated 3-part table identifier & backtick quoting
        class _FakePolarsFrame:
            def __init__(self, rows, schema=None, orient="row", infer_schema_length=None):
                self.columns = list(schema or [])
                self._rows = list(rows or [])
                self.height = len(self._rows)

        class _FakePolarsMod:
            DataFrame = _FakePolarsFrame

        class _FakeField:
            def __init__(self, name: str) -> None:
                self.name = name

        class _FakeRowIter:
            def __init__(self, rows, cols) -> None:
                self._rows = rows
                self.schema = [_FakeField(c) for c in cols]

            def __iter__(self):
                return iter(self._rows)

        class _FakeJob:
            def __init__(self, rows, cols) -> None:
                self._iter = _FakeRowIter(rows, cols)

            def result(self):
                return self._iter

        class _FakeDs:
            def __init__(self, dataset_id: str) -> None:
                self.dataset_id = dataset_id

        class _FakeTbl:
            def __init__(self, project: str, dataset_id: str, table_id: str, table_type: str) -> None:
                self.project = project
                self.dataset_id = dataset_id
                self.table_id = table_id
                self.table_type = table_type

        class _FakeBqClient:
            def __init__(self) -> None:
                self.project = "bigquery-public-data"
                self.queries: list[str] = []
                self.closed = 0

            def query(self, sql: str):
                self.queries.append(sql)
                return _FakeJob([("Hamlet", 1600)], ["word", "word_count"])

            def list_datasets(self):
                return [_FakeDs("samples")]

            def list_tables(self, ds_ref: str):
                return [
                    _FakeTbl("bigquery-public-data", "samples", "shakespeare", "TABLE"),
                    _FakeTbl("bigquery-public-data", "samples", "top_words_v", "VIEW"),
                ]

            def close(self) -> None:
                self.closed += 1

        client = _FakeBqClient()
        with mock.patch("services.data_source._require_polars", return_value=None), \
             mock.patch("plugins.bigquery._require_polars", return_value=None), \
             mock.patch.dict(sys.modules, {"polars": _FakePolarsMod()}):
            src = BigQuerySource(
                uri="bigquery://bigquery-public-data",
                table="bigquery-public-data.samples.shakespeare",
                limit=20,
            )
            self.assertEqual(
                src.effective_query(),
                "SELECT * FROM (SELECT * FROM `bigquery-public-data`.`samples`.`shakespeare`) AS ly_limited LIMIT 20",
            )
            with mock.patch.object(src, "_connect", return_value=client) as m_conn:
                tables = src.list_tables()
                df = src._read()
            self.assertEqual(m_conn.call_count, 2)  # 1 for list_tables, 1 for _read
            self.assertEqual(len(tables), 2)
            self.assertEqual(tables[0]["qualified"], "bigquery-public-data.samples.shakespeare")
            self.assertEqual(tables[0]["type"], "table")
            self.assertEqual(tables[1]["qualified"], "bigquery-public-data.samples.top_words_v")
            self.assertEqual(tables[1]["type"], "view")
            self.assertEqual(df.height, 1)
            self.assertEqual(df.columns, ["word", "word_count"])

        # 4. DatabaseDialog keypair auth + file browse picker wired
        dlg_text = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertIn('is_keypair_auth = auth_mode == "keypair"', dlg_text)
        self.assertIn("def _on_browse_extra_file(", dlg_text)
        sr_src = (REPO_ROOT / "backend" / "services" / "session_refresh_service.py").read_text(encoding="utf-8")
        self.assertIn('"bigquery"', sr_src)

    def test_r260_html_error_sanitization_and_status_height_guard(self) -> None:
        from plugins.snowflake import SnowflakeSource
        from services.data_source import DataSourceError

        html_err = (
            "250001 (08001): Failed to login: External browser SSO failed: "
            "HTTP 404 Not Found from Snowflake: <!DOCTYPE html><html><head><title>File not Found</title>"
            "<style>.ErrorContainer { width: 650px; }</style></head><body>404</body></html>"
        )

        class _BoomConnector:
            @staticmethod
            def connect(**kwargs):
                raise RuntimeError(html_err)

        class _FakeSfMod:
            connector = _BoomConnector

        with mock.patch("services.data_source._require_polars", return_value=None), \
             mock.patch("plugins.snowflake._require_polars", return_value=None), \
             mock.patch.dict(sys.modules, {"snowflake": _FakeSfMod, "snowflake.connector": _BoomConnector}):
            src = SnowflakeSource(uri="snowflake://user@SC04969", query="SELECT 1")
            with self.assertRaises(DataSourceError) as ctx:
                src._connect()
        msg = str(ctx.exception)
        self.assertNotIn("<style>", msg)
        self.assertNotIn("<!DOCTYPE", msg)
        self.assertIn("ORGNAME-ACCOUNTNAME", msg)

        dlg_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertIn("def _clean_status_text(", dlg_src)
        self.assertIn("self.lbl_status.setMaximumHeight(56)", dlg_src)
        self.assertIn("self.lbl_status.setTextFormat(Qt.PlainText)", dlg_src)

    def test_r261_table_identifier_preserves_3part_snowflake_and_bigquery(self) -> None:
        dlg_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        tree = ast.parse(dlg_src)
        fn_node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_table_identifier")
        ns = {"_DEFAULT_SCHEMAS": frozenset({"", "public", "main"})}
        exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "<test>", "exec"), ns)
        fn = ns["_table_identifier"]

        # Snowflake (database + PUBLIC schema must keep full 3-part name)
        self.assertEqual(
            fn({"database": "EU_CLIMATE_PROJECT", "schema": "PUBLIC", "name": "EU_WEATHER_DATA"}),
            "EU_CLIMATE_PROJECT.PUBLIC.EU_WEATHER_DATA",
        )
        # BigQuery (project + dataset + table)
        self.assertEqual(
            fn({"project": "bigquery-public-data", "schema": "samples", "name": "shakespeare"}),
            "bigquery-public-data.samples.shakespeare",
        )
        # Databricks (catalog + schema + table)
        self.assertEqual(
            fn({"catalog": "eu_cilmate_project", "schema": "eu_weather", "name": "weather"}),
            "eu_cilmate_project.eu_weather.weather",
        )
        # Postgres (no top-level catalog/db -> public collapses to bare table)
        self.assertEqual(
            fn({"schema": "public", "name": "orders"}),
            "orders",
        )

    def test_r262_vault_refresh_syncs_live_bridge_and_hides_internal_row_id(self) -> None:
        pp_src = (REPO_ROOT / "desktop" / "pages" / "profile_page.py").read_text(encoding="utf-8")
        self.assertIn("self.bridge.set_df(refreshed_df, reset_pipeline=False)", pp_src)
        self.assertIn('refreshed_df = refreshed_df.drop("__ly_row_id")', pp_src)

        up_src = (REPO_ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
        self.assertIn('vis_cols = sum(1 for c in df.columns if c != "__ly_row_id")', up_src)
        self.assertIn('df = df.drop("__ly_row_id")', up_src)


    def test_r265_unify_database_integration_hooks(self) -> None:
        dlg_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertIn('accept_label: str = "Load into Lytrize"', dlg_src)
        self.assertIn("self._accept_label", dlg_src)

        cb_src = (REPO_ROOT / "desktop" / "widgets" / "combine_dialog.py").read_text(encoding="utf-8")
        for expected in (
            "class _DbTableFetchWorker",
            'self.btn_add_db = QPushButton("Database")',
            'DatabaseDialog(self, accept_label="Add to Unify")',
            "def _on_add_database_source",
            "db_ref: Optional[dict[str, Any]] = None",
            'spec["db_sources"] = db_sources',
            "self._retire_db_fetch_worker()",
        ):
            self.assertIn(expected, cb_src)

    def test_r265_serialize_compose_spec_redacts_db_sources(self) -> None:
        from services.session_refresh_service import _serialize_compose_spec

        raw = {
            "mode": "model",
            "sources": [
                {
                    "name": "EU_WEATHER_DATA",
                    "path": "/tmp/db_abc123.parquet",
                    "db_ref": {
                        "kind": "snowflake",
                        "display_name": "Snowflake Data Cloud",
                        "uri": "snowflake://user:SUPER_SECRET_PAT@ORG-ACCT/DB?warehouse=COMPUTE_WH",
                        "table": "DB.PUBLIC.EU_WEATHER_DATA",
                        "limit": 0,
                        "rows": 14840,
                    },
                },
                {
                    "name": "historical_weather_data",
                    "path": "/tmp/db_def456.parquet",
                    "db_ref": {
                        "kind": "bigquery",
                        "display_name": "Google BigQuery",
                        "uri": "bigquery://my-proj/eu?credentials_path=/tmp/key.json",
                        "table": "my-proj.eu.historical_weather_data",
                        "rows": 15000,
                    },
                },
            ],
            "default_table": "EU_WEATHER_DATA",
        }
        ser = _serialize_compose_spec(raw)
        self.assertIsNotNone(ser)
        self.assertIn("db_sources", ser)
        self.assertIn("EU_WEATHER_DATA", ser["db_sources"])
        self.assertIn("historical_weather_data", ser["db_sources"])
        sf_uri = ser["db_sources"]["EU_WEATHER_DATA"]["uri"]
        self.assertNotIn("SUPER_SECRET_PAT", sf_uri)
        self.assertIn("***", sf_uri)
        self.assertEqual(ser["sources"][0]["db_ref"]["table"], "DB.PUBLIC.EU_WEATHER_DATA")

    def test_r269_addon_manager_skips_bundled_pyarrow_and_hides_win_console(self) -> None:
        from services import addon_manager as am

        # When pyarrow is already bundled, _effective_packages drops it
        with mock.patch.object(am, "_module_available", side_effect=lambda m: m == "pyarrow"):
            self.assertEqual(
                am._effective_packages(("snowflake-connector-python", "pyarrow")),
                ("snowflake-connector-python",),
            )
            self.assertEqual(
                am._effective_packages(("google-cloud-bigquery", "pyarrow")),
                ("google-cloud-bigquery",),
            )
        # When pyarrow is NOT present, it is kept
        with mock.patch.object(am, "_module_available", return_value=False):
            self.assertEqual(
                am._effective_packages(("snowflake-connector-python", "pyarrow")),
                ("snowflake-connector-python", "pyarrow"),
            )

        am_src = (REPO_ROOT / "backend" / "services" / "addon_manager.py").read_text(encoding="utf-8")
        self.assertIn("CREATE_NO_WINDOW", am_src)
        self.assertIn("def _find_uv_executable(", am_src)

    def test_r269_addon_manager_frozen_uv_probe_and_clear_error(self) -> None:
        from services import addon_manager as am

        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "Lytrize.exe"
            fake_exe.write_text("", encoding="utf-8")
            bundled_uv = Path(tmp) / "uv.exe"
            bundled_uv.write_text("", encoding="utf-8")
            with mock.patch.object(sys, "frozen", True, create=True),                  mock.patch.object(sys, "executable", str(fake_exe)),                  mock.patch("shutil.which", return_value=None):
                self.assertEqual(am._find_uv_executable(), str(bundled_uv))

        with tempfile.TemporaryDirectory() as tmp:
            fake_db = Path(tmp) / "lytrize.db"
            with mock.patch.dict(os.environ, {"LYTRIZE_DB_PATH": str(fake_db)}),                  mock.patch.object(sys, "frozen", True, create=True),                  mock.patch.object(am, "_resolve_installer_cmd", return_value=None):
                res = am.install_addon("bigquery")
                self.assertFalse(res["ok"])
                self.assertIn("winget install astral-sh.uv", str(res["error"]))

    def test_r269_upload_page_effective_classification_drops_row_id_and_gitignore_hardened(self) -> None:
        up_src = (REPO_ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
        idx = up_src.index("def _effective_classification(")
        snippet = up_src[idx:idx + 700]
        self.assertIn('if "__ly_row_id" in df.columns:', snippet)
        self.assertIn('df = df.drop("__ly_row_id")', snippet)

        gi_src = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        for pat in ("*.pem", "*.key", "*.p8", "*service_account*.json", "tokens.enc", "*.lybackup", "lytrize.db*"):
            self.assertIn(pat, gi_src)

    def test_r270_database_dialog_scrollable_body_and_pinned_footer(self) -> None:
        dd_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        for token in (
            "self._scroll_area = QScrollArea()",
            "self._scroll_area.setWidgetResizable(True)",
            "self._scroll_body = QWidget()",
            "self._footer_buttons = buttons",
            "self._scroll_area.ensureWidgetVisible(self.preview_box",
            "avail.height() * 0.84",
        ):
            self.assertIn(token, dd_src)
        self.assertNotIn("tbl_preview.setMaximumHeight(", dd_src)

    def test_r271_unify_db_cache_cleanup_and_logged_backend_excepts(self) -> None:
        import time
        from services.session_refresh_service import cleanup_stale_unify_db_cache

        with tempfile.TemporaryDirectory() as tmp:
            fake_db = Path(tmp) / "lytrize.db"
            cache_dir = Path(tmp) / "cache" / "unify_db"
            cache_dir.mkdir(parents=True, exist_ok=True)
            stale_f = cache_dir / "db_old.parquet"
            fresh_f = cache_dir / "db_new.parquet"
            stale_f.write_bytes(b"old")
            fresh_f.write_bytes(b"new")
            old_ts = time.time() - 48 * 3600
            os.utime(stale_f, (old_ts, old_ts))

            with mock.patch.dict(os.environ, {"LYTRIZE_DB_PATH": str(fake_db)}):
                removed = cleanup_stale_unify_db_cache(max_age_hours=24.0)
            self.assertEqual(removed, 1)
            self.assertFalse(stale_f.exists())
            self.assertTrue(fresh_f.exists())

        app_src = (REPO_ROOT / "desktop" / "app.py").read_text(encoding="utf-8")
        self.assertIn("cleanup_stale_unify_db_cache(max_age_hours=24.0)", app_src)

    def test_r272_story_card_tooltip_only_and_trigger_label(self) -> None:
        sc_src = (REPO_ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for token in (
            "self.txt_tip_trigger = QLineEdit()",
            'tip_f.addRow("Trigger label:", self.txt_tip_trigger)',
            '"trigger_label": trigger_label',
            'has_tooltip = (tip_mode == "text" and bool(tip_text)) or (tip_mode == "chart" and bool(tip_chart))',
            'card_body = trigger_label or "Hover here for details"',
            'tip_form.setRowVisible(self._tip_chart_wrap, mode == "chart")',
        ):
            self.assertIn(token, sc_src)

    def test_r273_story_card_opens_respective_tab_on_edit(self) -> None:
        sc_src = (REPO_ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for token in (
            '"primary_tab": int(self.tabs.currentIndex())',
            'target_tab = e.get("primary_tab")',
            "self.tabs.setCurrentIndex(2)",
            "self.tabs.setCurrentIndex(1)",
            "self.tabs.setCurrentIndex(0)",
            'prev_trigger = getattr(self, "_initial_trigger_label", "")',
        ):
            self.assertIn(token, sc_src)

    def test_r274_story_card_transparent_label_bg_and_shadow_toggles(self) -> None:
        sc_src = (REPO_ROOT / "desktop" / "widgets" / "story_card_dialog.py").read_text(encoding="utf-8")
        for token in (
            'self.chk_text_shadow = QCheckBox("Card shadow")',
            'self.chk_tip_label_transparent = QCheckBox("Transparent label BG")',
            'self.chk_tip_shadow = QCheckBox("Card shadow")',
            "def _on_shadow_toggled(self, checked: bool)",
            "def _on_tip_label_transparent_toggled(self, checked: bool)",
            'tip_f.addRow("Label style:", self._tip_label_style_wrap)',
        ):
            self.assertIn(token, sc_src)

    def test_r275_page_tab_button_bg_transparency(self) -> None:
        from services.page_state import PAGE_THEME_KEYS
        from modules.echarts_export import _tab_ui, _tabs_css, _paged_boards_html

        es_src = (REPO_ROOT / "backend" / "services" / "export_service.py").read_text(encoding="utf-8")
        self.assertIn('"ex_tab_bg_transparent": False,', es_src)
        self.assertIn("ex_tab_bg_transparent", PAGE_THEME_KEYS)

        # HTML export: pills and segmented styles omit active fill and shadow when transparent
        ui_pills_solid = _tab_ui({"ex_tab_style": "pills", "ex_tab_active_bg": "#3d8ca8", "ex_tab_bg_transparent": False}, {}, "#ffffff")
        css_pills_solid = _tabs_css(ui_pills_solid)
        self.assertIn(".ly-tab.on{background:#3d8ca8;", css_pills_solid)

        ui_pills_trans = _tab_ui({"ex_tab_style": "pills", "ex_tab_active_bg": "#3d8ca8", "ex_tab_bg_transparent": True}, {"text": "#1e293b"}, "#ffffff")
        self.assertTrue(ui_pills_trans["bg_transparent"])
        self.assertEqual(ui_pills_trans["active_text"], "#1e293b")
        css_pills_trans = _tabs_css(ui_pills_trans)
        self.assertIn(".ly-tab.on{background:transparent;", css_pills_trans)
        self.assertIn("box-shadow:none;", css_pills_trans)

        ui_seg_trans = _tab_ui({"ex_tab_style": "segmented", "ex_tab_active_bg": "#3d8ca8", "ex_tab_bg_transparent": True}, {"text": "#1e293b"}, "#ffffff")
        css_seg_trans = _tabs_css(ui_seg_trans)
        self.assertIn(".ly-tab.on{background:transparent;", css_seg_trans)
        self.assertIn("#ly-tabs{background:transparent;", css_seg_trans)

        # Per-page theme override respects ex_tab_bg_transparent
        html_out = _paged_boards_html(
            [
                {"id": "p1", "name": "Overview", "html": "<div>A</div>", "theme": {"ex_tab_active_bg": "#0ea5e9", "ex_tab_bg_transparent": True}},
                {"id": "p2", "name": "Solar", "html": "<div>B</div>", "theme": {"ex_tab_active_bg": "#f59e0b", "ex_tab_bg_transparent": False}},
            ],
            "",
            raw_style={"ex_tab_style": "pills"},
            board_style={"text": "#0f172a"},
            board_background="#ffffff",
        )
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="p1"].on{border-color:#0ea5e9;background:transparent;box-shadow:none;}', html_out)
        self.assertIn('#ly-tabs .ly-tab[data-ly-page="p2"].on{border-color:#f59e0b;background:#f59e0b;}', html_out)

        # Desktop widget & dashboard UI wiring
        dp_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn('self.ex_tab_bg_transparent = QCheckBox("Transparent button background")', dp_src)
        self.assertIn('"ex_tab_bg_transparent"', dp_src)

        ptb_src = (REPO_ROOT / "desktop" / "widgets" / "page_tab_bar.py").read_text(encoding="utf-8")
        self.assertIn('bg_transparent = bool(ts.get("ex_tab_bg_transparent", False))', ptb_src)
        self.assertIn('"ex_tab_bg_transparent"', ptb_src)

    def test_r276_horizontal_pill_slicer(self) -> None:
        from modules.canvas_geometry import best_fit_slicer_size
        from modules.echarts_export import board_to_html

        # slicer_service registry (source check to stay headless without polars)
        ss_src = (REPO_ROOT / "backend" / "services" / "slicer_service.py").read_text(encoding="utf-8")
        self.assertIn('"pills":    "in"', ss_src)
        self.assertIn('_WIDGETS_FOR_DIMENSION = ("list", "dropdown", "pills", "search")', ss_src)
        self.assertIn('_WIDGETS_FOR_MEASURE = ("list", "dropdown", "pills", "slider", "search", "top_n")', ss_src)

        # canvas_geometry compact pill dimensions
        w_frac, h_px = best_fit_slicer_size(
            widget="pills", label="Season", options=["Autumn", "Spring", "Summer", "Winter"]
        )
        self.assertGreaterEqual(w_frac, 0.20)
        self.assertLessEqual(w_frac, 0.42)
        self.assertEqual(h_px, 84.0)

        # HTML export renders .slicer-list.slicer-pills with checkbox inputs and pill CSS
        doc = {
            "version": 1,
            "title": "Pill Slicer Test",
            "page": {"width": 1200, "height": 720, "background": "#ffffff"},
            "objects": [
                {
                    "id": "s1",
                    "kind": "slicer",
                    "geometry": {"x": 20, "y": 20, "w": 420, "h": 84},
                    "properties": {
                        "uid": "s_season",
                        "index": 0,
                        "column": "Season",
                        "label": "Season",
                        "widget": "pills",
                        "values": ["Autumn", "Spring", "Summer", "Winter"],
                        "selected": ["Summer"],
                    },
                }
            ],
        }
        html_out = board_to_html(doc)
        self.assertIn('class="slicer-list slicer-pills"', html_out)
        self.assertIn('value="Summer" checked', html_out)
        self.assertIn('.slicer-list.slicer-pills span{', html_out)
        self.assertIn('.slicer-list.slicer-pills input:checked+span{', html_out)

        # Live filter JS, report editor, dialog, dashboard_page and workers wiring
        lf_src = (REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_live_filter.js").read_text(encoding="utf-8")
        self.assertIn('widget !== "pills"', lf_src)

        re_src = (REPO_ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("if (widget === 'list' || widget === 'pills')", re_src)
        self.assertIn("list.className = 'slicer-list slicer-pills';", re_src)

        dp_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn('("list", "dropdown", "pills", "search")', dp_src)
        self.assertIn('("list", "dropdown", "pills")', dp_src)

        wk_src = (REPO_ROOT / "desktop" / "workers.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(wk_src.count('("list", "dropdown", "pills", "search")'), 2)

    def test_r277_live_test_fixes(self) -> None:
        from modules.canvas_geometry import STORY_MIN_W
        from modules.echarts_export import board_to_html
        import desktop.widgets.tile_geometry as tg

        # 1. tile_geometry re-exports STORY_MIN_W
        self.assertTrue(hasattr(tg, "STORY_MIN_W"))
        self.assertEqual(tg.STORY_MIN_W, STORY_MIN_W)

        # 2. report_editor initializes empty array for unchecked checkboxes/pills
        re_src = (REPO_ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("if (!Array.isArray(payload[role])) payload[role] = [];", re_src)
        self.assertIn("var hideTitle = rawLabel.length > 0 && rawLabel.trim() === '';", re_src)
        self.assertIn("slicerBox.classList.add('slicer-no-title');", re_src)

        # 3. Space-only slicer title collapses title area completely in HTML export + service + dialog
        ss_src = (REPO_ROOT / "backend" / "services" / "slicer_service.py").read_text(encoding="utf-8")
        self.assertIn('elif _lbl_raw.strip() == "":', ss_src)
        self.assertIn('_lbl_final = " "', ss_src)

        sd_src = (REPO_ROOT / "desktop" / "widgets" / "slicer_dialog.py").read_text(encoding="utf-8")
        self.assertIn('if (self.le_label.text() != "" and self.le_label.text().strip() == "")', sd_src)

        doc = {
            "version": 1,
            "title": "Hidden Slicer Title Test",
            "page": {"width": 1200, "height": 720, "background": "#ffffff"},
            "objects": [
                {
                    "id": "s1",
                    "kind": "slicer",
                    "geometry": {"x": 20, "y": 20, "w": 420, "h": 72},
                    "properties": {
                        "uid": "s_store",
                        "index": 0,
                        "column": "store_location",
                        "label": " ",
                        "widget": "pills",
                        "values": ["Astoria", "Hell's Kitchen", "Lower Manhattan"],
                        "selected": [],
                    },
                },
                {
                    "id": "s2",
                    "kind": "slicer",
                    "geometry": {"x": 460, "y": 20, "w": 260, "h": 72},
                    "properties": {
                        "uid": "s_cat",
                        "index": 1,
                        "column": "product_category",
                        "label": "product_category",
                        "widget": "dropdown",
                        "values": ["Coffee", "Tea"],
                        "selected": [],
                    },
                },
            ],
        }
        html_out = board_to_html(doc)
        self.assertIn('<div class="slicer slicer-no-title">', html_out)
        self.assertIn(".slicer.slicer-no-title .slicer-title{display:none}", html_out)
        self.assertIn(".slicer.slicer-no-title .slicer-body{margin-top:0 !important;height:100%}", html_out)
        self.assertIn('<b class="slicer-title"></b>', html_out)
        self.assertIn('<b class="slicer-title">product_category</b>', html_out)

        # 4. Page tab button image persistence across resize and canvas operations
        dp_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("def _sync_active_page_theme_keys(self, updates: dict) -> None:", dp_src)
        self.assertIn('self._sync_active_page_theme_keys({\n            "ex_tab_image": uri,', dp_src)
        self.assertIn('active_pid = str(self._page_state().get("active") or self.bridge.get("active_page") or page_state.DEFAULT_PAGE_ID)', dp_src)

        ptb_src = (REPO_ROOT / "desktop" / "widgets" / "page_tab_bar.py").read_text(encoding="utf-8")
        self.assertNotIn('if is_active and not val and str(btn_style.get(k) or "").strip():', ptb_src)
        self.assertIn('if not self._active_pid and self._pages:', ptb_src)

    def test_r278_production_audit_and_ui_polish(self) -> None:
        dp_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn('"Canvas Image", expanded=False, icon="canvas.background_image"', dp_src)
        self.assertNotIn('"Background Image", expanded=False, icon="canvas.background_image"', dp_src)

        prof_src = (REPO_ROOT / "desktop" / "pages" / "profile_page.py").read_text(encoding="utf-8")
        self.assertNotIn("self.btn_backup.setIcon(", prof_src)
        self.assertNotIn("self.btn_restore.setIcon(", prof_src)
        self.assertNotIn("self.btn_export_blueprint.setIcon(", prof_src)
        self.assertNotIn("self.btn_import_blueprint.setIcon(", prof_src)

        cc_src = (REPO_ROOT / "desktop" / "widgets" / "code_completer.py").read_text(encoding="utf-8")
        self.assertIn("QTimer.singleShot(10, self, lambda: self.trigger(force=False))", cc_src)
        self.assertIn("QTimer.singleShot(120, self, self._hide_if_unfocused)", cc_src)

        db_src = (REPO_ROOT / "desktop" / "widgets" / "database_dialog.py").read_text(encoding="utf-8")
        self.assertIn("QTimer.singleShot(0, self, lambda: self._scroll_area.ensureWidgetVisible(self.preview_box, 0, 12))", db_src)

        gi_src = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertIn("docs/experimental_lyra/", gi_src)

    def test_r280_lazy_theme_switching_perf(self) -> None:
        th_src = (REPO_ROOT / "desktop" / "theme.py").read_text(encoding="utf-8")
        self.assertIn("_PALETTE_CACHE:", th_src)
        self.assertIn("_QSS_CACHE:", th_src)
        self.assertIn("if hints.colorScheme() != scheme:", th_src)

        for rel in (
            "desktop/pages/dashboard_page.py",
            "desktop/pages/analysis_page.py",
            "desktop/pages/upload_page.py",
        ):
            src = (REPO_ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("if not self.isVisible():", src, rel)
            self.assertIn("_pending_theme_mode", src, rel)
            self.assertIn("def showEvent(", src, rel)

        base_src = (REPO_ROOT / "desktop" / "widgets" / "analysis_settings" / "base.py").read_text(encoding="utf-8")
        self.assertIn("sec_css = group_label_style()", base_src)
        self.assertIn("if w.styleSheet() != sec_css:", base_src)

if __name__ == "__main__":
    unittest.main()
