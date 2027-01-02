"""Databricks SQL Warehouse connector add-on for Lytrize Desktop.

Connects to Databricks SQL Warehouses using the official Apache-2.0
``databricks-sql-connector`` driver (installed on demand into Lytrize's
isolated ``addons/databricks/`` folder) and streams Arrow batches into Polars.
"""

from __future__ import annotations

import re
from typing import Any, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from services.connector_plugins import ConnectorSpec
from services.data_source import (
    DataSourceError,
    SqlSource,
    _redact,
    _require_polars,
)

_SKIP_CATALOGS = frozenset({"system", "information_schema", "__databricks_internal"})
_SKIP_SCHEMAS = frozenset({"information_schema"})


def _quote_ident(name: str) -> str:
    """Safely backtick-quote a Databricks SQL identifier, rejecting control characters."""
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "", str(name or "")).strip()
    return "`" + cleaned.replace("`", "``") + "`"


def _clean_hostname(host: str) -> str:
    """Strip accidental scheme, path or trailing slash from a Databricks hostname."""
    raw = str(host or "").strip()
    raw = re.sub(r"^https?://", "", raw, flags=re.IGNORECASE)
    return raw.split("/", 1)[0].strip()


def _parse_databricks_uri(uri: str) -> dict[str, str]:
    """Parse ``databricks://token:<pat>@<server_hostname>?http_path=...&catalog=...&schema=...``."""
    raw = str(uri or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "databricks":
        raise DataSourceError(f"Expected a databricks:// URI, got {_redact(raw)}.")
    host = unquote(parsed.hostname or "").strip()
    if not host:
        raise DataSourceError("Databricks server hostname is required.")
    qs = parse_qs(parsed.query, keep_blank_values=False)

    def _q(name: str, default: str = "") -> str:
        vals = qs.get(name)
        return str(vals[0]).strip() if vals else default

    http_path = _q("http_path")
    if not http_path:
        raise DataSourceError("Databricks HTTP Path (e.g. /sql/1.0/warehouses/...) is required.")

    path_parts = [unquote(p).strip() for p in parsed.path.split("/") if p.strip()]
    catalog = _q("catalog") or (path_parts[0] if len(path_parts) >= 1 else "")
    schema = _q("schema") or (path_parts[1] if len(path_parts) >= 2 else "")
    access_token = unquote(parsed.password or "") or _q("access_token")

    params: dict[str, str] = {
        "server_hostname": host,
        "http_path": http_path,
        "access_token": access_token,
        "catalog": catalog,
        "schema": schema,
    }
    return {k: v for k, v in params.items() if v}


def _compose_databricks_uri(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    sslmode: str,
    extra: Optional[dict[str, str]] = None,
) -> str:
    """Build a ``databricks://`` URI from form fields and Databricks extra fields."""
    hostname = _clean_hostname(host)
    if not hostname:
        return ""
    ex = extra or {}
    token = str(password or "").strip()
    auth = f"token:{quote(token, safe='')}@" if token else ""
    catalog = str(ex.get("catalog", "") or database or "").strip()
    schema = str(ex.get("schema", "") or "").strip()
    query_parts: list[str] = []
    http_path = str(ex.get("http_path", "") or "").strip()
    if http_path:
        query_parts.append(f"http_path={quote(http_path, safe='/')}")
    if catalog:
        query_parts.append(f"catalog={quote(catalog, safe='')}")
    if schema:
        query_parts.append(f"schema={quote(schema, safe='')}")
    qs = ("?" + "&".join(query_parts)) if query_parts else ""
    return f"databricks://{auth}{hostname}{qs}"


class DatabricksSource(SqlSource):
    """Databricks SQL Warehouse source with Arrow streaming and Unity Catalog browsing."""

    kind = "databricks"
    identifier_quote = "`"

    def _connect(self):
        params = _parse_databricks_uri(self.uri)
        try:
            from services.addon_manager import activate_installed_addons
            activate_installed_addons()
        except Exception:
            pass
        try:
            from databricks import sql as dbsql  # type: ignore[import-not-found]
        except Exception as exc:
            raise DataSourceError(
                "Databricks SQL driver is not installed yet. Click 'Install Add-On' in the "
                "Database dialog (or run: pip install databricks-sql-connector pyarrow)."
            ) from exc
        try:
            return dbsql.connect(**params)
        except Exception as exc:
            raise DataSourceError(
                f"Could not connect to Databricks ({_redact(self.uri)}): {_redact(str(exc))}"
            ) from exc

    def _execute_to_polars(self, sql: str, *, conn=None):
        _require_polars()
        import polars as pl

        owns_conn = conn is None and self.connection is None
        conn = conn if conn is not None else (self.connection if self.connection is not None else self._connect())
        try:
            cur = conn.cursor()
            try:
                cur.execute(sql)
                if hasattr(cur, "fetchall_arrow"):
                    try:
                        tbl = cur.fetchall_arrow()
                        if tbl is None:
                            cols = [d[0] for d in (cur.description or [])]
                            return pl.DataFrame({c: [] for c in cols})
                        return pl.from_arrow(tbl)
                    except Exception:
                        pass
                rows = cur.fetchall()
                cols = [d[0] for d in (cur.description or [])]
                return pl.DataFrame(rows, schema=cols, orient="row") if cols else pl.DataFrame()
            finally:
                try:
                    cur.close()
                except Exception:
                    pass
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"Databricks query failed on {_redact(self.uri)}: {_redact(str(exc))}"
            ) from exc
        finally:
            if owns_conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def _read(self):
        return self._execute_to_polars(self.effective_query())

    def supports_schema_browse(self) -> bool:
        return True

    def supports_pushdown(self) -> bool:
        return True

    def list_catalogs(self, *, conn=None) -> list[str]:
        """List accessible Unity Catalogs (skipping internal system catalogs)."""
        frame = self._execute_to_polars("SHOW CATALOGS", conn=conn)
        if frame.height == 0:
            return []
        col = frame.columns[0]
        return [
            str(v).strip()
            for v in frame[col].to_list()
            if str(v).strip() and str(v).strip().lower() not in _SKIP_CATALOGS
        ]

    def list_schemas(self, catalog: Optional[str] = None, *, conn=None) -> list[str]:
        cat = str(catalog or "").strip()
        sql = f"SHOW SCHEMAS IN {_quote_ident(cat)}" if cat else "SHOW SCHEMAS"
        frame = self._execute_to_polars(sql, conn=conn)
        if frame.height == 0:
            return []
        col = frame.columns[0]
        return [
            str(v).strip()
            for v in frame[col].to_list()
            if str(v).strip() and str(v).strip().lower() not in _SKIP_SCHEMAS
        ]

    def _tables_from_frame(self, frame, *, catalog: str = "", default_schema: str = "") -> list[dict[str, str]]:
        if frame.height == 0:
            return []
        cols_lower = {c.lower(): c for c in frame.columns}
        name_col = cols_lower.get(
            "tablename",
            cols_lower.get("table_name", frame.columns[1 if len(frame.columns) > 1 else 0]),
        )
        schema_col = cols_lower.get("database", cols_lower.get("namespace"))
        out: list[dict[str, str]] = []
        for row in frame.iter_rows(named=True):
            t_name = str(row.get(name_col, "") or "").strip()
            if not t_name:
                continue
            s_name = str(row.get(schema_col, default_schema) or default_schema).strip() if schema_col else default_schema
            if catalog and s_name:
                qualified = f"{catalog}.{s_name}.{t_name}"
            elif s_name:
                qualified = f"{s_name}.{t_name}"
            else:
                qualified = t_name
            out.append({
                "catalog": catalog,
                "schema": s_name,
                "name": t_name,
                "qualified": qualified,
                "type": "table",
            })
        return out

    def _tables_from_info_schema(self, frame) -> list[dict[str, str]]:
        if frame.height == 0:
            return []
        cols_lower = {c.lower(): c for c in frame.columns}
        cat_col = cols_lower.get("table_catalog")
        sch_col = cols_lower.get("table_schema")
        name_col = cols_lower.get("table_name")
        type_col = cols_lower.get("table_type")
        if not name_col:
            return []
        out: list[dict[str, str]] = []
        for row in frame.iter_rows(named=True):
            t_name = str(row.get(name_col, "") or "").strip()
            if not t_name:
                continue
            cat = str(row.get(cat_col, "") or "").strip() if cat_col else ""
            sch = str(row.get(sch_col, "") or "").strip() if sch_col else ""
            if cat.lower() in _SKIP_CATALOGS or sch.lower() in _SKIP_SCHEMAS:
                continue
            raw_type = str(row.get(type_col, "") or "").strip().lower() if type_col else ""
            kind = "view" if "view" in raw_type else "table"
            if cat and sch:
                qualified = f"{cat}.{sch}.{t_name}"
            elif sch:
                qualified = f"{sch}.{t_name}"
            else:
                qualified = t_name
            out.append({
                "catalog": cat,
                "schema": sch,
                "name": t_name,
                "qualified": qualified,
                "type": kind,
            })
        return out

    def list_tables(self, schema: Optional[str] = None) -> list[dict[str, str]]:
        """Discover tables in one session (1-query Unity Catalog fast path with fallback)."""
        params = _parse_databricks_uri(self.uri)
        cat_param = str(params.get("catalog") or "").strip()
        schema_param = str(schema or params.get("schema") or "").strip()

        owns_conn = self.connection is None
        conn = self.connection if self.connection is not None else self._connect()
        try:
            # Fast path 1: both catalog and schema provided
            if cat_param and schema_param:
                frame = self._execute_to_polars(f"SHOW TABLES IN {_quote_ident(cat_param)}.{_quote_ident(schema_param)}", conn=conn)
                return self._tables_from_frame(frame, catalog=cat_param, default_schema=schema_param)

            # Fast path 2: schema provided without catalog
            if schema_param and not cat_param:
                frame = self._execute_to_polars(f"SHOW TABLES IN {_quote_ident(schema_param)}", conn=conn)
                return self._tables_from_frame(frame, catalog="", default_schema=schema_param)

            # Fast path 3: 1-query Unity Catalog discovery via system.information_schema.tables
            try:
                if cat_param:
                    safe_cat = cat_param.replace("\\", "\\\\").replace("'", "''")
                    info_sql = (
                        "SELECT table_catalog, table_schema, table_name, table_type "
                        "FROM system.information_schema.tables "
                        f"WHERE table_catalog = '{safe_cat}' "
                        "AND LOWER(table_schema) != 'information_schema' "
                        "ORDER BY table_catalog, table_schema, table_name "
                        "LIMIT 1000"
                    )
                else:
                    info_sql = (
                        "SELECT table_catalog, table_schema, table_name, table_type "
                        "FROM system.information_schema.tables "
                        "WHERE LOWER(table_catalog) NOT IN ('system', 'information_schema', '__databricks_internal') "
                        "AND LOWER(table_schema) != 'information_schema' "
                        "ORDER BY table_catalog, table_schema, table_name "
                        "LIMIT 1000"
                    )
                info_frame = self._execute_to_polars(info_sql, conn=conn)
                discovered = self._tables_from_info_schema(info_frame)
                if discovered:
                    return discovered
            except Exception:
                pass

            # Fallback on the SAME open session: SHOW CATALOGS -> SHOW SCHEMAS -> SHOW TABLES
            if cat_param:
                out: list[dict[str, str]] = []
                for sch in self.list_schemas(cat_param, conn=conn):
                    try:
                        frame = self._execute_to_polars(f"SHOW TABLES IN {_quote_ident(cat_param)}.{_quote_ident(sch)}", conn=conn)
                        out.extend(self._tables_from_frame(frame, catalog=cat_param, default_schema=sch))
                    except Exception:
                        continue
                return out

            out: list[dict[str, str]] = []
            try:
                catalogs = self.list_catalogs(conn=conn)
            except Exception:
                catalogs = []

            if catalogs:
                for cat in catalogs:
                    try:
                        schemas = self.list_schemas(cat, conn=conn)
                    except Exception:
                        continue
                    for sch in schemas:
                        try:
                            frame = self._execute_to_polars(f"SHOW TABLES IN {_quote_ident(cat)}.{_quote_ident(sch)}", conn=conn)
                            out.extend(self._tables_from_frame(frame, catalog=cat, default_schema=sch))
                        except Exception:
                            continue
                if out:
                    return out

            frame = self._execute_to_polars("SHOW TABLES", conn=conn)
            return self._tables_from_frame(frame)
        finally:
            if owns_conn:
                try:
                    conn.close()
                except Exception:
                    pass


def make_databricks_source(**kwargs: Any) -> DatabricksSource:
    """Factory registered under ``kind='databricks'``."""
    return DatabricksSource(**kwargs)


CONNECTOR = ConnectorSpec(
    kind="databricks",
    display_name="Databricks SQL Warehouse",
    uri_template="databricks://{auth}{host}?http_path=/sql/1.0/warehouses/abc123",
    default_port=0,
    ssl_modes=(),
    default_ssl="",
    driver_modules=("databricks.sql",),
    driver_hint="Click 'Install Add-On' or run: pip install databricks-sql-connector pyarrow",
    factory=make_databricks_source,
    compose_uri=_compose_databricks_uri,
    notes="Connect to Databricks SQL Warehouses using your Personal Access Token (Apache Arrow streaming).",
    auth_mode="token",
    capabilities=("schema_browse", "pushdown", "direct_query", "arrow"),
    experimental=False,
    addon_id="databricks",
    host_label="Server Hostname",
    host_placeholder="dbc-1234567890.cloud.databricks.com",
    extra_fields=(
        {"key": "http_path", "label": "HTTP Path", "placeholder": "/sql/1.0/warehouses/abc123", "default": "", "required": True},
        {"key": "catalog", "label": "Catalog", "placeholder": "optional (leave blank to browse all)", "default": ""},
        {"key": "schema", "label": "Schema", "placeholder": "optional (leave blank to browse all)", "default": ""},
    ),
)
