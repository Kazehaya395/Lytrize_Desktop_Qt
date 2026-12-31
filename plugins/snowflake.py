"""Snowflake Data Cloud connector add-on for Lytrize Desktop.

Connects to Snowflake using the official Apache-2.0 ``snowflake-connector-python``
driver (installed on demand into Lytrize's isolated ``addons/snowflake/`` folder)
and streams query results directly into Polars via Apache Arrow.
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

_SKIP_DATABASES = frozenset({"snowflake", "information_schema"})
_SKIP_SCHEMAS = frozenset({"information_schema"})
_PLAIN_SF_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _clean_account(account: str) -> str:
    """Strip accidental scheme, path or ``.snowflakecomputing.com`` suffix."""
    raw = str(account or "").strip()
    raw = re.sub(r"^https?://", "", raw, flags=re.IGNORECASE)
    raw = raw.split("/", 1)[0].strip()
    raw = re.sub(r"\.snowflakecomputing\.com$", "", raw, flags=re.IGNORECASE)
    return raw.strip()


def _sf_show_ident(name: str) -> str:
    """Format a Snowflake identifier for SHOW commands.

    Plain lowercase/uppercase ASCII names stay unquoted so Snowflake resolves
    standard uppercase objects even if the user typed lowercase; names with
    mixed case or special characters are double-quoted.
    """
    clean = str(name or "").strip().strip('"')
    if _PLAIN_SF_IDENT.match(clean) and (clean == clean.lower() or clean == clean.upper()):
        return clean
    return '"' + clean.replace('"', '""') + '"'


def _parse_snowflake_uri(uri: str) -> dict[str, str]:
    """Parse ``snowflake://user:pass@account/database?warehouse=...&schema=...&role=...``."""
    raw = str(uri or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "snowflake":
        raise DataSourceError(f"Expected a snowflake:// URI, got {_redact(raw)}.")
    account = _clean_account(unquote(parsed.hostname or ""))
    if not account:
        raise DataSourceError("Snowflake account identifier is required.")
    qs = parse_qs(parsed.query, keep_blank_values=False)

    def _q(name: str, default: str = "") -> str:
        vals = qs.get(name)
        return str(vals[0]).strip() if vals else default

    path_parts = [unquote(p).strip() for p in parsed.path.split("/") if p.strip()]
    database = path_parts[0] if len(path_parts) >= 1 else _q("database")
    schema = path_parts[1] if len(path_parts) >= 2 else _q("schema")

    password = unquote(parsed.password or "")
    authenticator = _q("authenticator")
    # Google/Microsoft/SSO accounts have no password; auto-use browser SSO when both are blank.
    if not password and not authenticator:
        authenticator = "externalbrowser"

    params: dict[str, str] = {
        "account": account,
        "user": unquote(parsed.username or ""),
        "password": password,
        "database": database,
        "schema": schema,
        "warehouse": _q("warehouse"),
        "role": _q("role"),
        "authenticator": authenticator,
    }
    return {k: v for k, v in params.items() if v}


def _compose_snowflake_uri(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    sslmode: str,
    extra: Optional[dict[str, str]] = None,
) -> str:
    """Build a ``snowflake://`` URI from form fields and Snowflake extra fields."""
    account = _clean_account(host)
    if not account:
        return ""
    ex = extra or {}
    user_enc = quote(str(user or "").strip(), safe="")
    pass_enc = quote(str(password or ""), safe="")
    if user_enc and pass_enc:
        auth = f"{user_enc}:{pass_enc}@"
    elif user_enc:
        auth = f"{user_enc}@"
    else:
        auth = ""

    db_clean = quote(str(database or "").strip(), safe="")
    path = f"/{db_clean}" if db_clean else ""
    query_parts: list[str] = []
    for key in ("warehouse", "schema", "role", "authenticator"):
        val = str(ex.get(key, "") or "").strip()
        if val:
            query_parts.append(f"{key}={quote(val, safe='')}")
    qs = ("?" + "&".join(query_parts)) if query_parts else ""
    return f"snowflake://{auth}{account}{path}{qs}"


class SnowflakeSource(SqlSource):
    """Snowflake Data Cloud source with Arrow streaming and catalog browsing."""

    kind = "snowflake"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._raw_table = str(kwargs.get("table") or "").strip()
        super().__init__(*args, **kwargs)

    def _connect(self):
        params = _parse_snowflake_uri(self.uri)
        try:
            from services.addon_manager import activate_installed_addons
            activate_installed_addons()
        except Exception:
            pass
        try:
            import snowflake.connector  # type: ignore[import-not-found]
        except Exception as exc:
            raise DataSourceError(
                "Snowflake driver is not installed yet. Click 'Install Add-On' in the "
                "Database dialog (or run: pip install snowflake-connector-python pyarrow)."
            ) from exc
        try:
            return snowflake.connector.connect(**params)
        except Exception as exc:
            msg = _redact(str(exc))
            low = msg.lower()
            if "<html" in low or "<!doctype" in low or "<style" in low:
                msg = re.sub(r"<style[^>]*>.*?</style>", " ", msg, flags=re.IGNORECASE | re.DOTALL)
                msg = re.sub(r"<script[^>]*>.*?</script>", " ", msg, flags=re.IGNORECASE | re.DOTALL)
                msg = re.sub(r"<[^>]+>", " ", msg)
                msg = re.sub(r"\s+", " ", msg).strip()
                low = msg.lower()
            hint = ""
            if "404" in low or "file not found" in low:
                hint = (
                    " (Check Account identifier: use the full ORGNAME-ACCOUNTNAME value "
                    "from Snowflake Account Details, not just the short Account name.)"
                )
            elif "390100" in msg:
                hint = (
                    " (Hint: if you sign in with Google/Microsoft SSO, leave Password blank "
                    "or set Auth mode to externalbrowser, or use a Programmatic Access Token.)"
                )
            raise DataSourceError(
                f"Could not connect to Snowflake ({_redact(self.uri)}): {msg}{hint}"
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
                if hasattr(cur, "fetch_arrow_all"):
                    try:
                        tbl = cur.fetch_arrow_all()
                        if tbl is None:
                            cols = [d[0] for d in (cur.description or [])]
                            return pl.DataFrame({c: [] for c in cols})
                        return pl.from_arrow(tbl)
                    except Exception:
                        pass
                rows = cur.fetchall()
                cols = [d[0] for d in (cur.description or [])]
                if not cols:
                    return pl.DataFrame()
                try:
                    return pl.DataFrame(rows, schema=cols, orient="row", infer_schema_length=None)
                except TypeError:
                    return pl.DataFrame(rows, schema=cols, orient="row")
            finally:
                try:
                    cur.close()
                except Exception:
                    pass
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"Snowflake query failed on {_redact(self.uri)}: {_redact(str(exc))}"
            ) from exc
        finally:
            if owns_conn:
                try:
                    conn.close()
                except Exception:
                    pass

    def _uppercase_table_query(self) -> Optional[str]:
        """Build an uppercase-quoted fallback query when a user typed a Snowflake table in lowercase."""
        if not self._raw_table:
            return None
        parts = [p.strip() for p in self._raw_table.split(".") if p.strip()]
        if not parts or all(p == p.upper() for p in parts):
            return None
        base_sql = "SELECT * FROM " + ".".join(self._quote_ident(p.upper()) for p in parts)
        if self.limit:
            return f"SELECT * FROM ({base_sql}) AS ly_limited LIMIT {int(self.limit)}"
        return base_sql

    def _read(self):
        try:
            return self._execute_to_polars(self.effective_query())
        except DataSourceError as exc:
            msg = str(exc).lower()
            fallback_sql = self._uppercase_table_query()
            if fallback_sql and ("does not exist" in msg or "002003" in msg):
                return self._execute_to_polars(fallback_sql)
            raise

    def supports_schema_browse(self) -> bool:
        return True

    def supports_pushdown(self) -> bool:
        return True

    def list_databases(self, *, conn=None) -> list[str]:
        """List accessible Snowflake databases (skipping internal system databases)."""
        frame = self._execute_to_polars("SHOW DATABASES", conn=conn)
        if frame.height == 0:
            return []
        cols_lower = {c.lower(): c for c in frame.columns}
        col = cols_lower.get("name", frame.columns[1 if len(frame.columns) > 1 else 0])
        return [
            str(v).strip()
            for v in frame[col].to_list()
            if str(v).strip() and str(v).strip().lower() not in _SKIP_DATABASES
        ]

    def list_schemas(self, database: Optional[str] = None, *, conn=None) -> list[str]:
        db = str(database or "").strip()
        sql = f"SHOW SCHEMAS IN DATABASE {_sf_show_ident(db)}" if db else "SHOW SCHEMAS"
        frame = self._execute_to_polars(sql, conn=conn)
        if frame.height == 0:
            return []
        cols_lower = {c.lower(): c for c in frame.columns}
        col = cols_lower.get("name", frame.columns[1 if len(frame.columns) > 1 else 0])
        return [
            str(v).strip()
            for v in frame[col].to_list()
            if str(v).strip() and str(v).strip().lower() not in _SKIP_SCHEMAS
        ]

    def _objects_from_show_frame(
        self,
        frame,
        *,
        obj_type: str = "table",
        default_db: str = "",
        default_schema: str = "",
    ) -> list[dict[str, str]]:
        if frame.height == 0:
            return []
        cols_lower = {c.lower(): c for c in frame.columns}
        name_col = cols_lower.get("name", frame.columns[1 if len(frame.columns) > 1 else 0])
        db_col = cols_lower.get("database_name")
        schema_col = cols_lower.get("schema_name")
        out: list[dict[str, str]] = []
        for row in frame.iter_rows(named=True):
            t_name = str(row.get(name_col, "") or "").strip()
            if not t_name:
                continue
            d_name = str(row.get(db_col, default_db) or default_db).strip() if db_col else default_db
            s_name = str(row.get(schema_col, default_schema) or default_schema).strip() if schema_col else default_schema
            if d_name.lower() in _SKIP_DATABASES or s_name.lower() in _SKIP_SCHEMAS:
                continue
            if d_name and s_name:
                qualified = f"{d_name}.{s_name}.{t_name}"
            elif s_name:
                qualified = f"{s_name}.{t_name}"
            else:
                qualified = t_name
            out.append({
                "database": d_name,
                "schema": s_name,
                "name": t_name,
                "qualified": qualified,
                "type": obj_type,
            })
        return out

    def _show_tables_and_views(
        self,
        scope_clause: str,
        *,
        conn,
        default_db: str = "",
        default_schema: str = "",
    ) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        suffix = f" {scope_clause}" if scope_clause else ""
        t_frame = self._execute_to_polars(f"SHOW TABLES{suffix}", conn=conn)
        out.extend(self._objects_from_show_frame(
            t_frame, obj_type="table", default_db=default_db, default_schema=default_schema,
        ))
        seen = {r["qualified"].lower() for r in out}
        try:
            v_frame = self._execute_to_polars(f"SHOW VIEWS{suffix}", conn=conn)
            for item in self._objects_from_show_frame(
                v_frame, obj_type="view", default_db=default_db, default_schema=default_schema,
            ):
                key = item["qualified"].lower()
                if key not in seen:
                    seen.add(key)
                    out.append(item)
        except Exception:
            pass
        return out

    def list_tables(self, schema: Optional[str] = None) -> list[dict[str, str]]:
        """Discover tables and views in a single Snowflake session."""
        params = _parse_snowflake_uri(self.uri)
        db_param = str(params.get("database") or "").strip()
        schema_param = str(schema or params.get("schema") or "").strip()

        owns_conn = self.connection is None
        conn = self.connection if self.connection is not None else self._connect()
        try:
            # Fast path 1: both database and schema provided
            if db_param and schema_param:
                scope = f"IN SCHEMA {_sf_show_ident(db_param)}.{_sf_show_ident(schema_param)}"
                return self._show_tables_and_views(
                    scope, conn=conn, default_db=db_param, default_schema=schema_param,
                )

            # Fast path 2: database provided, schema blank -> 1 query across all schemas in DB
            if db_param and not schema_param:
                scope = f"IN DATABASE {_sf_show_ident(db_param)}"
                return self._show_tables_and_views(
                    scope, conn=conn, default_db=db_param,
                )

            # Fast path 3: database blank -> 1-query account-wide discovery (filtered if schema given)
            try:
                discovered = self._show_tables_and_views("IN ACCOUNT", conn=conn)
                if schema_param:
                    target = schema_param.lower()
                    discovered = [r for r in discovered if r.get("schema", "").lower() == target]
                if discovered:
                    return discovered
            except Exception:
                pass

            # Fallback on the SAME open session: SHOW DATABASES -> SHOW TABLES IN DATABASE <db>
            out: list[dict[str, str]] = []
            try:
                databases = self.list_databases(conn=conn)
            except Exception:
                databases = []
            for db in databases:
                try:
                    if schema_param:
                        scope = f"IN SCHEMA {_sf_show_ident(db)}.{_sf_show_ident(schema_param)}"
                        out.extend(self._show_tables_and_views(
                            scope, conn=conn, default_db=db, default_schema=schema_param,
                        ))
                    else:
                        scope = f"IN DATABASE {_sf_show_ident(db)}"
                        out.extend(self._show_tables_and_views(
                            scope, conn=conn, default_db=db,
                        ))
                except Exception:
                    continue
            if out:
                return out

            # Final fallback: current session scope
            scope = f"IN SCHEMA {_sf_show_ident(schema_param)}" if schema_param else ""
            return self._show_tables_and_views(scope, conn=conn, default_schema=schema_param)
        finally:
            if owns_conn:
                try:
                    conn.close()
                except Exception:
                    pass


def make_snowflake_source(**kwargs: Any) -> SnowflakeSource:
    """Factory registered under ``kind='snowflake'``."""
    return SnowflakeSource(**kwargs)


CONNECTOR = ConnectorSpec(
    kind="snowflake",
    display_name="Snowflake Data Cloud",
    uri_template="snowflake://{auth}{host}/{database}?warehouse=COMPUTE_WH",
    default_port=0,
    ssl_modes=(),
    default_ssl="",
    driver_modules=("snowflake.connector",),
    driver_hint="Click 'Install Add-On' or run: pip install snowflake-connector-python pyarrow",
    factory=make_snowflake_source,
    compose_uri=_compose_snowflake_uri,
    notes="Connect to Snowflake Data Cloud using your own account (Apache Arrow streaming).",
    auth_mode="basic",
    capabilities=("schema_browse", "pushdown", "direct_query", "arrow"),
    experimental=False,
    addon_id="snowflake",
    host_label="Account identifier",
    host_placeholder="ORGNAME-ACCOUNTNAME (or paste Account/Server URL)",
    user_label="Login name",
    user_placeholder="from Account Details -> Login name",
    extra_fields=(
        {"key": "warehouse", "label": "Warehouse", "placeholder": "COMPUTE_WH (optional if user has default)", "default": ""},
        {"key": "schema", "label": "Schema", "placeholder": "optional (leave blank to browse all)", "default": ""},
        {"key": "role", "label": "Role", "placeholder": "ANALYST (optional)", "default": ""},
        {"key": "authenticator", "label": "Auth mode", "placeholder": "externalbrowser (auto if no password) or snowflake", "default": ""},
    ),
)
