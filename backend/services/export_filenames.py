"""Pure-Python context-aware default export filename builder (zero Qt/Polars deps)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

_DATA_EXTS = {
    ".csv", ".tsv", ".parquet", ".pq", ".xlsx", ".xls",
    ".db", ".sqlite", ".sqlite3", ".duckdb", ".json",
}


def _slugify_export_name(raw: Any, *, max_len: int = 80) -> str:
    """Convert a dataset, table or session name into a safe filename slug."""
    if raw is None:
        return ""
    text = str(raw).strip()
    if not text:
        return ""
    # Strip any directory segments before sanitizing.
    name = Path(text).name
    p = Path(name)
    if p.suffix.lower() in _DATA_EXTS and p.stem:
        name = p.stem
    cleaned = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_-")
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip("_-")
    return cleaned


def _bridge_str(bridge: Any, key: str) -> str:
    if bridge is None:
        return ""
    getter = getattr(bridge, "get", None)
    val = getter(key, "") if callable(getter) else getattr(bridge, key, "")
    return str(val or "").strip()


def suggest_export_filename(
    kind: str,
    bridge: Any = None,
    *,
    today: Optional[str] = None,
) -> str:
    """Return a context-aware default filename for Lytrize export dialogs.

    Supported kinds:
      - ``"recipe"``       -> ``<table_or_dataset>_recipe.json`` (fallback ``lytrize_recipe.json``)
      - ``"metrics_pack"`` -> ``<session_or_dataset>_metrics.lysemantic.json`` (fallback ``metrics_pack.lysemantic.json``)
      - ``"blueprint"``    -> ``<session_or_title_or_dataset>.lytrize-blueprint.json``
      - ``"backup"``       -> ``lytrize_backup_<YYYY-MM-DD>.lybackup``
    """
    k = str(kind or "").strip().lower()
    active_table = _bridge_str(bridge, "active_table")
    if active_table.lower() == "default":
        active_table = ""
    file_name = _bridge_str(bridge, "file_name")
    session_name = _bridge_str(bridge, "editing_session_name")
    dash_title = _bridge_str(bridge, "dash_title")

    if k == "recipe":
        slug = (
            _slugify_export_name(active_table)
            or _slugify_export_name(file_name)
            or _slugify_export_name(session_name)
        )
        return f"{slug}_recipe.json" if slug else "lytrize_recipe.json"

    if k == "metrics_pack":
        slug = (
            _slugify_export_name(session_name)
            or _slugify_export_name(active_table)
            or _slugify_export_name(file_name)
        )
        return f"{slug}_metrics.lysemantic.json" if slug else "metrics_pack.lysemantic.json"

    if k == "blueprint":
        slug = (
            _slugify_export_name(session_name)
            or _slugify_export_name(dash_title)
            or _slugify_export_name(file_name)
            or _slugify_export_name(active_table)
        )
        return f"{slug or 'lytrize_dashboard'}.lytrize-blueprint.json"

    if k == "backup":
        date_str = str(today or datetime.now().strftime("%Y-%m-%d")).strip()
        safe_date = re.sub(r"[^0-9-]+", "", date_str) or "backup"
        return f"lytrize_backup_{safe_date}.lybackup"

    raise ValueError(f"Unknown export kind: {kind!r}")
