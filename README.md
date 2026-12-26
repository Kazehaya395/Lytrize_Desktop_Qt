# Lytrize Analytics Desktop

**Local-first, offline Business Intelligence desktop application** for Windows and Linux, powered by **PySide6**, **Polars**, **DuckDB**, **FastExcel (Calamine)**, **ConnectorX** and **Apache ECharts 6**.

*Built by an analyst, for analysts.*

## Quick Start

```bash
# 1. Create and activate a virtual environment, then install dependencies (uv recommended)
uv venv
uv pip install -r requirements.txt

# 2. Launch the desktop application
.venv/bin/python -m desktop.app
```

Prebuilt Windows (`.exe`) and Linux (`.deb`, `.rpm`) installers bundle `connectorx` automatically, so PostgreSQL and SQL database imports work out of the box with no manual `pip install`.

## Highlights (v2.0.0)

- **Data Studio:** Local CSV, TSV, Parquet and Excel import, **Database Table Explorer** with built-in SQLite, PostgreSQL and DuckDB 2.x connectors, optional Google Drive and OneDrive/SharePoint sync, star-schema Relationship Models, **Derived / Calculated Tables** (7 modes), Descriptive Overview, 7-tab Data Cleaner, 42-function Formula Engine and Semantic Metrics Studio.
- **Visual Lab:** **19 interactive chart, table and statistical analysis types** (including Data Table, Pivot Table, Map Plot and Radial Gauge), **36 curated color palettes** with live swatches and dynamic per-field tooltips.
- **Board Canvas:** Multi-page dashboards with 6-zone resizable tabs, KPI sparkline cards, Story Cards, cross-filtering slicers and one-click offline HTML, PDF and PNG exports.
- **Vault & Sync:** Local SQLite WAL storage, portable `.lybackup` Session Packages, zero-data **Dashboard Blueprints** and automated dataset refresh with Applied Steps replay.

## Documentation

- **[User Guide](docs/USER_GUIDE.md):** End-to-end workflows for Data Studio (including **Derived / Calculated Tables** and **Database Table Explorer**), Visual Lab (**19 analysis types**), Board Canvas, Dashboard Blueprints and Vault & Sync.
- **[Formula & Metrics Guide](docs/FORMULA_AND_METRICS_GUIDE.md):** Complete reference for all **42 Calculated Column functions**, **Derived / Calculated Tables** (7 modes, conditional aggregations and 10 table-wide macros) and **Semantic Metric Measures**.
- **[Developer Guide & Architecture Manual](docs/DEVELOPER_GUIDE.md):** Full 3-layer architecture, module ownership map, security and memory invariants, extension recipes, testing and packaging pipelines.
- **[Writing Database Connector Plugins](docs/WRITING_DATABASE_PLUGINS.md):** Plugin contract, discovery paths, URI templates, `list_tables()` schema browsing and `SqlSource` guide.
- **[Cloud Warehouse Extension Guide](docs/CLOUD_WAREHOUSE_EXTENSION_GUIDE.md):** Dormant v2.0.0 extension seams for future cloud warehouse plugins and DirectQuery pushdown.
- **[Icon Inventory](docs/ICON_INVENTORY.md):** Complete catalog of the bundled PNG icon pack and `icon_registry.py` keys.
- **[Map Boundaries](docs/MAP_BOUNDARIES.md):** Offline Natural Earth GeoJSON assets and refresh workflow.
- **[Privacy Policy](docs/PRIVACY_POLICY.md)** and **[Terms of Service](docs/TERMS_OF_SERVICE.md)**
