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

- **Data Studio:** Local CSV, TSV, Parquet and multi-sheet Excel import, **Database Table Explorer** with built-in SQLite, PostgreSQL and DuckDB 2.x connectors, one-click isolated cloud warehouse add-ons (**Databricks SQL Warehouse**, **Snowflake Data Cloud** and **Google BigQuery** with Apache Arrow streaming, inline 20-row Preview, **LyQL** SQL query mode and **Edit Query**), optional Google Drive and OneDrive/SharePoint sync, **Unify** multi-source combining across Local Files, Cloud Files and local/cloud Databases, star-schema Relationship Models, **Derived / Calculated Tables** (7 modes), Descriptive Overview, 7-tab Data Cleaner and **LyCalc** formula engines (`LyCalc · Row` with 69 whitelisted functions/aliases including window and rolling functions, and `LyCalc · Measure` with 40 verified Semantic Metric functions) backed by a live schema-aware autocomplete overlay and parameter calltip.
- **Visual Lab:** **24 interactive chart, table and statistical analysis types** across 21 sidebar modules (including Bubble, Lollipop, Pareto, Pace, Parliament/Waffle, Data Table, Pivot Table, Map Plot and Radial Gauge), **36 curated color palettes** with centralized `expandPalette` (`Auto`, `Smooth gradient`, `Cycle`), live swatches and dynamic per-field tooltips.
- **Board Canvas:** Multi-page dashboards with a **Hyprland-style Tiling Window Manager** (automatic Portrait 2-up / Landscape 3-up tiling, live drag-to-swap and directional split with `.ly-tile-dropzone` previews, shared-gutter border resizing, keyboard focus and `Shift+Arrow` tile swapping, cross-family rows, orientation-aware KPI and slicer auto-fit and per-page Tiling/Freeform toggle), 6-zone resizable page tabs, KPI sparkline cards, Story Cards, cross-filtering slicers, viewport-first time-sliced multi-chart rendering, Global Undo/Redo (`Ctrl+Z` / `Ctrl+Y`) and one-click offline HTML, A4 single-sheet best-fit PDF and PNG exports.
- **Vault & Sync:** Local SQLite WAL storage, portable `.lybackup` Session Packages, zero-data **Dashboard Blueprints** and live dataset refresh from files, cloud files or local/cloud databases while preserving dashboard title, tiling/freeform layout, Applied Steps and topological Derived Tables.

## Documentation

- **[User Guide](docs/USER_GUIDE.md):** End-to-end workflows for Data Studio (including **Derived / Calculated Tables**, **Database Table Explorer**, **LyQL** and **LyCalc**), Visual Lab (**24 analysis types**), Board Canvas (**Hyprland-style Tiling Window Manager**, slicers, Global Undo/Redo and exports), Dashboard Blueprints and Vault & Sync.
- **[Formula & Metrics Guide](docs/FORMULA_AND_METRICS_GUIDE.md):** Complete reference for **LyCalc · Row** (69 whitelisted functions/aliases including nested aggregates and window functions), **Derived / Calculated Tables** (7 modes, conditional aggregations and 10 table-wide macros), **LyCalc · Measure** (40 verified Semantic Metric functions) and **LyQL** query mode.
- **[Developer Guide & Architecture Manual](docs/DEVELOPER_GUIDE.md):** Full 3-layer architecture, module ownership map, Board Canvas tiling engine, multi-chart rAF scheduling, zero-allocation `BoardHistory`, security and 8 GB RAM memory invariants, extension recipes, testing and packaging pipelines.
- **[Writing Database Connector Plugins](docs/WRITING_DATABASE_PLUGINS.md):** Plugin contract, discovery paths, URI templates, `list_tables()` schema browsing and `SqlSource` guide.
- **[Cloud Data Warehouse User Guide](docs/CLOUD_WAREHOUSE_USER_GUIDE.md):** Step-by-step setup, authentication, network policies, Vault & Sync refresh and live-tested troubleshooting for **Databricks SQL Warehouse**, **Snowflake Data Cloud** and **Google BigQuery**.
- **[Cloud Warehouse Extension Guide](docs/CLOUD_WAREHOUSE_EXTENSION_GUIDE.md):** Active v2.0.0 one-click isolated add-on architecture (`addon_manager.py`, Databricks, Snowflake, BigQuery) plus experimental plugin and DirectQuery pushdown seams for future warehouses.
- **[Icon Inventory](docs/ICON_INVENTORY.md):** Complete catalog of the bundled PNG icon pack and `icon_registry.py` keys.
- **[Map Boundaries](docs/MAP_BOUNDARIES.md):** Offline Natural Earth GeoJSON assets and refresh workflow.
- **[Privacy Policy](docs/PRIVACY_POLICY.md)** and **[Terms of Service](docs/TERMS_OF_SERVICE.md)**
