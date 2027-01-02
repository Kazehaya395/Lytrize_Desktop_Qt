"""PostgreSQL connector — the reference add-on.

Copy this file to ``~/.lytrize/plugins/postgres.py`` to modify or override
the built-in PostgreSQL connector, or to ``MyConnector.py`` as the starting
point for an entirely new engine. Everything Lytrize knows about connecting
to PostgreSQL comes from this one file — see
``docs/WRITING_DATABASE_PLUGINS.md`` for the full contract.

What it talks to: any PostgreSQL-backed server. Reads happen through
``polars.read_database_uri`` with either connectorx (bundled in
``requirements.txt``) or an ADBC driver (``pip install
adbc-driver-postgresql``).
"""

from __future__ import annotations

from typing import Any, Optional

from services.connector_plugins import ConnectorSpec
from services.data_source import (
    DataSourceError,
    SqlSource,
    _enforce_readonly_connection,
    _redact,
    _require_polars,
    _sql_literal,
)


def _normalize_pg_table_type(raw: Any) -> str:
    """Normalize PostgreSQL ``information_schema.tables.table_type`` labels."""
    text = str(raw or "").strip().upper()
    if text == "BASE TABLE":
        return "table"
    if text in ("VIEW", "MATERIALIZED VIEW"):
        return "view"
    return text.lower() or "table"


class PostgresSource(SqlSource):
    """PostgreSQL front door.

    Deliberately a thin specialisation of :class:`SqlSource`: the lazy-row-id
    machinery, the identifier validation, the credential redaction and the
    connectorx/ADBC driver error all behave identically for every SQL-style
    connector, with schema/table catalog browsing via ``information_schema``.
    """

    kind = "postgres"

    def _read_catalog(self, sql: str):
        """Execute a read-only catalog query via the configured connection or URI."""
        _require_polars()
        import polars as pl

        try:
            if self.connection is not None:
                _enforce_readonly_connection(self.connection)
                return pl.read_database(sql, self.connection)
            kwargs = {"engine": self.engine} if self.engine else {}
            return pl.read_database_uri(sql, self.uri, **kwargs)
        except Exception as exc:
            raise DataSourceError(
                f"Could not inspect PostgreSQL catalog on {_redact(self.uri)}: "
                f"{_redact(str(exc))}. Install the driver for this engine "
                "(e.g. connectorx or an ADBC driver)."
            ) from exc

    def supports_schema_browse(self) -> bool:
        """PostgreSQL exposes schemas and tables via ``information_schema.tables``."""
        return True

    def list_schemas(self) -> list[str]:
        """List non-system schemas in the PostgreSQL database."""
        sql = (
            "SELECT DISTINCT table_schema "
            "FROM information_schema.tables "
            "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
            "ORDER BY table_schema"
        )
        frame = self._read_catalog(sql)
        return [str(row[0]) for row in frame.iter_rows()]

    def list_tables(self, schema: Optional[str] = None) -> list[dict[str, str]]:
        """List tables and views in the PostgreSQL database."""
        schema_clean = str(schema or "").strip()
        if schema_clean:
            sql = (
                "SELECT table_schema, table_name, table_type "
                "FROM information_schema.tables "
                f"WHERE table_schema = {_sql_literal(schema_clean)} "
                "ORDER BY table_name"
            )
        else:
            sql = (
                "SELECT table_schema, table_name, table_type "
                "FROM information_schema.tables "
                "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
                "ORDER BY table_schema, table_name"
            )
        frame = self._read_catalog(sql)
        return [
            {
                "schema": str(row[0]),
                "name": str(row[1]),
                "type": _normalize_pg_table_type(row[2]),
            }
            for row in frame.iter_rows()
        ]


CONNECTOR = ConnectorSpec(
    kind="postgres",
    display_name="PostgreSQL",
    # {auth} = percent-encoded "user[:password]@" (or "") — positions are
    # always right for libpq-style URIs.
    uri_template="postgresql://{auth}{host}:{port}/{database}?sslmode={sslmode}",
    default_port=5432,
    ssl_modes=("require", "prefer", "verify-full", "disable"),
    default_ssl="require",
    driver_modules=("connectorx", "adbc_driver_postgresql"),
    driver_hint="pip install connectorx   (or: pip install adbc-driver-postgresql)",
    factory=lambda **kwargs: PostgresSource(**kwargs),
    capabilities=("schema_browse", "sql_pushdown"),
    notes=("Reads through connectorx or an ADBC driver installed on this "
           "machine; row limit is applied server-side as an outer LIMIT."),
)
