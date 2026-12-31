"""Google BigQuery connector add-on for Lytrize Desktop.

Connects to Google BigQuery using the official Apache-2.0 ``google-cloud-bigquery``
driver (installed on demand into Lytrize's isolated ``addons/bigquery/`` folder)
and streams query results directly into Polars via Apache Arrow.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, quote, unquote, urlparse

from services.connector_plugins import ConnectorSpec
from services.data_source import (
    DataSourceError,
    SqlSource,
    _redact,
    _require_polars,
)

# BigQuery project IDs commonly contain hyphens (e.g. "bigquery-public-data").
_BQ_IDENT_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_$-]*$")
_PROJECT_SENTINEL = "_"


def _clean_project(project: str) -> str:
    """Normalize a GCP Project ID (strip accidental console URLs or slashes)."""
    raw = str(project or "").strip()
    if not raw or raw == _PROJECT_SENTINEL:
        return ""
    raw = re.sub(r"^https?://", "", raw, flags=re.IGNORECASE)
    if "project=" in raw:
        m = re.search(r"project=([A-Za-z0-9_-]+)", raw)
        if m:
            return m.group(1).strip()
    return raw.split("/", 1)[0].strip()


def _project_from_key_file(credentials_path: str) -> str:
    """Best-effort read of ``project_id`` from a local Service Account JSON file."""
    raw = str(credentials_path or "").strip()
    if not raw:
        return ""
    try:
        if raw.startswith("{"):
            data = json.loads(raw)
        else:
            p = Path(os.path.expanduser(raw))
            if not p.is_file():
                return ""
            data = json.loads(p.read_text(encoding="utf-8"))
        return str(data.get("project_id") or "").strip()
    except Exception:
        return ""


def _parse_bigquery_uri(uri: str) -> dict[str, str]:
    """Parse ``bigquery://<project>/<dataset>?credentials_path=...&location=...``."""
    raw = str(uri or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme.lower() != "bigquery":
        raise DataSourceError(f"Expected a bigquery:// URI, got {_redact(raw)}.")

    project = _clean_project(unquote(parsed.hostname or ""))
    qs = parse_qs(parsed.query, keep_blank_values=False)

    def _q(name: str, default: str = "") -> str:
        vals = qs.get(name)
        return str(vals[0]).strip() if vals else default

    path_parts = [unquote(p).strip() for p in parsed.path.split("/") if p.strip()]
    dataset = path_parts[0] if len(path_parts) >= 1 else _q("dataset")
    credentials_path = _q("credentials_path") or _q("keyfile")
    location = _q("location")

    if not project and credentials_path:
        project = _project_from_key_file(credentials_path)

    params: dict[str, str] = {
        "project": project,
        "dataset": dataset,
        "credentials_path": credentials_path,
        "location": location,
    }
    return {k: v for k, v in params.items() if v}


def _compose_bigquery_uri(
    *,
    host: str,
    port: int,
    database: str,
    user: str,
    password: str,
    sslmode: str,
    extra: Optional[dict[str, str]] = None,
) -> str:
    """Build a ``bigquery://`` URI from form fields and BigQuery extra fields."""
    ex = extra or {}
    credentials_path = str(ex.get("credentials_path", "") or "").strip()
    project = _clean_project(host) or _project_from_key_file(credentials_path)
    dataset = str(ex.get("dataset", "") or database or "").strip()
    location = str(ex.get("location", "") or "").strip()

    if not project and not credentials_path:
        return ""

    host_part = quote(project or _PROJECT_SENTINEL, safe="-_")
    path = f"/{quote(dataset, safe='')}" if dataset else ""
    query_parts: list[str] = []
    if credentials_path:
        encoded_cred = quote(credentials_path, safe="/\\:")
        query_parts.append(f"credentials_path={encoded_cred}")
    if location:
        query_parts.append(f"location={quote(location, safe='')}")
    qs = ("?" + "&".join(query_parts)) if query_parts else ""
    return f"bigquery://{host_part}{path}{qs}"


class BigQuerySource(SqlSource):
    """Google BigQuery source with Arrow streaming and free metadata browsing."""

    kind = "bigquery"
    identifier_quote = "`"
    table_part_pattern = _BQ_IDENT_PART

    def _connect(self):
        params = _parse_bigquery_uri(self.uri)
        try:
            from services.addon_manager import activate_installed_addons
            activate_installed_addons()
        except Exception:
            pass
        try:
            from google.cloud import bigquery  # type: ignore[import-not-found]
        except Exception as exc:
            raise DataSourceError(
                "Google BigQuery driver is not installed yet. Click 'Install Add-On' in the "
                "Database dialog (or run: pip install google-cloud-bigquery pyarrow)."
            ) from exc

        project = params.get("project") or None
        location = params.get("location") or None
        creds_val = str(params.get("credentials_path") or "").strip()

        try:
            if creds_val:
                if creds_val.startswith("{"):
                    from google.oauth2 import service_account  # type: ignore[import-not-found]
                    info = json.loads(creds_val)
                    creds = service_account.Credentials.from_service_account_info(info)
                    project = project or str(info.get("project_id") or "").strip() or None
                    return bigquery.Client(project=project, credentials=creds, location=location)
                expanded = str(Path(os.path.expanduser(creds_val)))
                if not Path(expanded).is_file():
                    raise DataSourceError(f"Service Account JSON file not found: {expanded}")
                return bigquery.Client.from_service_account_json(
                    expanded,
                    project=project,
                    location=location,
                )
            return bigquery.Client(project=project, location=location)
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"Could not connect to Google BigQuery ({_redact(self.uri)}): {_redact(str(exc))}"
            ) from exc

    def _execute_to_polars(self, sql: str, *, client=None):
        _require_polars()
        import polars as pl

        owns_client = client is None and self.connection is None
        client = client if client is not None else (self.connection if self.connection is not None else self._connect())
        try:
            query_job = client.query(sql)
            row_iter = query_job.result()
            if hasattr(row_iter, "to_arrow"):
                try:
                    tbl = row_iter.to_arrow()
                    if tbl is None:
                        cols = [f.name for f in (getattr(row_iter, "schema", None) or [])]
                        return pl.DataFrame({c: [] for c in cols})
                    return pl.from_arrow(tbl)
                except Exception:
                    pass
            cols = [f.name for f in (getattr(row_iter, "schema", None) or [])]
            rows = [tuple(r.values()) if hasattr(r, "values") else tuple(r) for r in row_iter]
            if not cols:
                return pl.DataFrame()
            try:
                return pl.DataFrame(rows, schema=cols, orient="row", infer_schema_length=None)
            except TypeError:
                return pl.DataFrame(rows, schema=cols, orient="row")
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"BigQuery query failed on {_redact(self.uri)}: {_redact(str(exc))}"
            ) from exc
        finally:
            if owns_client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass

    def _read(self):
        return self._execute_to_polars(self.effective_query())

    def supports_schema_browse(self) -> bool:
        return True

    def supports_pushdown(self) -> bool:
        return True

    def list_schemas(self, *, client=None) -> list[str]:
        """List accessible BigQuery datasets in the active project."""
        owns_client = client is None and self.connection is None
        client = client if client is not None else (self.connection if self.connection is not None else self._connect())
        try:
            datasets = list(client.list_datasets())
            return [str(ds.dataset_id).strip() for ds in datasets if getattr(ds, "dataset_id", None)]
        except Exception as exc:
            raise DataSourceError(
                f"Could not list BigQuery datasets on {_redact(self.uri)}: {_redact(str(exc))}"
            ) from exc
        finally:
            if owns_client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass

    def list_tables(self, schema: Optional[str] = None) -> list[dict[str, str]]:
        """Discover BigQuery tables and views using the free metadata API on one client."""
        params = _parse_bigquery_uri(self.uri)
        dataset_param = str(schema or params.get("dataset") or "").strip()

        owns_client = self.connection is None
        client = self.connection if self.connection is not None else self._connect()
        try:
            project_id = str(params.get("project") or getattr(client, "project", "") or "").strip()
            if dataset_param:
                dataset_ids = [dataset_param]
            else:
                dataset_ids = [
                    str(ds.dataset_id).strip()
                    for ds in client.list_datasets()
                    if getattr(ds, "dataset_id", None)
                ]

            out: list[dict[str, str]] = []
            for ds_id in dataset_ids:
                ds_ref = f"{project_id}.{ds_id}" if project_id else ds_id
                try:
                    tables = client.list_tables(ds_ref)
                except Exception:
                    continue
                for tbl in tables:
                    t_id = str(getattr(tbl, "table_id", "") or "").strip()
                    if not t_id:
                        continue
                    t_proj = str(getattr(tbl, "project", "") or project_id).strip()
                    t_ds = str(getattr(tbl, "dataset_id", "") or ds_id).strip()
                    raw_type = str(getattr(tbl, "table_type", "") or "").strip().upper()
                    kind = "view" if "VIEW" in raw_type else "table"
                    if t_proj and t_ds:
                        qualified = f"{t_proj}.{t_ds}.{t_id}"
                    elif t_ds:
                        qualified = f"{t_ds}.{t_id}"
                    else:
                        qualified = t_id
                    out.append({
                        "project": t_proj,
                        "schema": t_ds,
                        "name": t_id,
                        "qualified": qualified,
                        "type": kind,
                    })
            return out
        except DataSourceError:
            raise
        except Exception as exc:
            raise DataSourceError(
                f"Could not list BigQuery tables on {_redact(self.uri)}: {_redact(str(exc))}"
            ) from exc
        finally:
            if owns_client and hasattr(client, "close"):
                try:
                    client.close()
                except Exception:
                    pass


def make_bigquery_source(**kwargs: Any) -> BigQuerySource:
    """Factory registered under ``kind='bigquery'``."""
    return BigQuerySource(**kwargs)


CONNECTOR = ConnectorSpec(
    kind="bigquery",
    display_name="Google BigQuery",
    uri_template="bigquery://{host}/my_dataset?credentials_path=/path/to/key.json",
    default_port=0,
    ssl_modes=(),
    default_ssl="",
    driver_modules=("google.cloud.bigquery",),
    driver_hint="Click 'Install Add-On' or run: pip install google-cloud-bigquery pyarrow",
    factory=make_bigquery_source,
    compose_uri=_compose_bigquery_uri,
    notes="Connect to Google BigQuery via Service Account JSON or gcloud ADC (Apache Arrow streaming).",
    auth_mode="keypair",
    capabilities=("schema_browse", "pushdown", "direct_query", "arrow"),
    experimental=False,
    addon_id="bigquery",
    host_label="Project ID",
    host_placeholder="my-gcp-project (optional if in JSON key)",
    extra_fields=(
        {
            "key": "credentials_path",
            "label": "Service Account JSON",
            "placeholder": "optional (leave blank for gcloud ADC)",
            "default": "",
            "file_filter": "JSON key files (*.json);;All files (*)",
        },
        {
            "key": "dataset",
            "label": "Dataset",
            "placeholder": "optional (leave blank to browse all)",
            "default": "",
        },
        {
            "key": "location",
            "label": "Location",
            "placeholder": "optional (e.g. US, EU, asia-south1)",
            "default": "",
        },
    ),
)
