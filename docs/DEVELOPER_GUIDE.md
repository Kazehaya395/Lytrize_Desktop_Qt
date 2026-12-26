# Lytrize Developer Guide & Architecture Manual (v2.0.0)

This document is the complete, self-contained technical reference for `lytrize_desktop` (`v2.0.0`, **Windows and Linux**), covering the 3-layer architecture, canonical module ownership map, core contracts, security invariants, 8 GB RAM memory budgets, step-by-step extension recipes, CI/testing, packaging pipelines and developer pitfall index.

---

## 1. High-Level Architecture & Data Flow

Lytrize strictly separates its native **PySide6 (Qt 6)** UI shell from a zero-Qt **Polars + DuckDB + ConnectorX** analytical backend and an **Apache ECharts 6 + MapLibre GL** visualization layer hosted inside `QWebEngineView` (and exported standalone via embedded Web Workers).

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ desktop/ (PySide6 UI, QWebEngineView, QThread Workers, SessionBridge)   │
│  ├─ pages/        Home, Data Studio, Visual Lab, Board Canvas, Vault,   │
│  │                Column Manager, Data Cleaner, Semantic Metrics Studio │
│  ├─ widgets/      ChartCard, EChartsView, NewTableDialog, PageTabBar,   │
│  │                DatabaseDialog, CombineDialog, analysis_settings/,    │
│  │                ReportExporter                                        │
│  └─ session_bridge.py  Qt Signals + In-Memory State + Draft Auto-Save   │
├─────────────────────────────────────────────────────────────────────────┤
│ backend/services/ (Core Engines: Strictly Zero Qt Dependency)           │
│  ├─ polars_engine.py, data_engine.py (DuckDB), data_source.py (SQL/FS)  │
│  ├─ relationship_model.py, derived_table_service.py, semantic_model.py  │
│  ├─ metric_engine.py, semantic_query_planner.py, expression_engine.py   │
│  ├─ polars_chart_service.py, polars_map_chart_service.py                │
│  ├─ filter_service.py, slicer_service.py, kpi_service.py                │
│  ├─ transform_service.py, pipeline_service.py, chart_display.py         │
│  ├─ export_service.py, session_bundle.py, session_refresh_service.py    │
│  └─ cloud_connectors/ (Google Drive, OneDrive/SharePoint, DPAPI Store)  │
├─────────────────────────────────────────────────────────────────────────┤
│ backend/modules/ & backend/assets/echarts/ (Rendering & Persistence)    │
│  ├─ database.py (SQLite WAL v2), echarts_export.py, report_editor.py    │
│  ├─ chart_model.py, board_model.py, canvas_geometry.py, report_data.py  │
│  └─ lytrize_adapter.js, lytrize_live_filter.js, lytrize_map_gl.js/3d.js │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Canonical Module Ownership Map

### 2.1 Desktop UI Layer (`desktop/`)
| File / Directory | Responsibility & Key Classes |
| :--- | :--- |
| `desktop/app.py`, `main_window.py` | Application bootstrap, theme manager (`desktop/theme.py`), sidebar navigation and SQLite auto-draft recovery prompt. |
| `desktop/session_bridge.py` | Central Qt signal bus wrapping `SessionManager`: holds active `df`, `PolarsDataset`, `RelationshipModel`, `SemanticCatalog`, `TransformationPipeline`, charts, KPIs, slicers, pages and draft auto-save/restore. |
| `desktop/workers.py` | Background `QThread` workers (`DatabaseLoadWorker`, `TransformWorker`, `AnalysisWorker`, `SlicerPushdownWorker`, `ReportInputsWorker`, `RefreshWorker`, `GoogleDriveImportWorker`) plus safe `retire_worker()` thread retirement helper. |
| `desktop/widgets/icon_registry.py` | **83 registered logical icon keys** (80 unique bundled PNGs, 82 PNGs on disk) via `get_icon`, `get_pixmap` and `make_icon_title` with auto-trim and HiDPI scaling (tracked in `docs/ICON_INVENTORY.md`). |
| `desktop/pages/home_page.py` | **Lytrize Hub:** Up to 200 recent sessions, workspace stats and strict unique-ID rename, delete and launch actions. |
| `desktop/pages/upload_page.py` | **Data Studio:** Local, DB and cloud import, **New Table / Edit Definition** derived-table actions, Cloud Sync bar, opt-in Auto-Sync, Unify/Relationship dialog, retiring-cloud worker drain, fail-closed CSV formula neutralization (`_sanitize_df_for_csv`), preview grid (`DataFrameModel`) and 7 prep tabs (including **Descriptive Overview**). |
| `desktop/widgets/database_dialog.py` | **Database Connection & GUI Table Explorer:** Connector dropdown (`SqlSource` plugins), Fields vs. URI mode, `Browse Tables` async catalog explorer (clearing stale results on connector/field changes) and empty-table `Test connection` (`SELECT 1`). |
| `desktop/widgets/new_table_dialog.py` | **Derived Table Builder:** `NewTableDialog`, `_PreviewWorker(QThread)`, `_UniqueValuesPickerDialog` and `_FilterValueCell` supporting all 7 modes, searchable unique-values picker, conditional aggregations, post-agg formulas and `N:1` auto-linking. |
| `desktop/widgets/combine_dialog.py` | Multi-table Unify/Combine dialog with async `_ModelTableLoadWorker(QThread)` so large file reads never block the Qt UI thread. |
| `desktop/pages/column_manager_panel.py` | Add Column (Formula + Guided Builders: Conditional, SWITCH, Group/Recode, Binning, Date Diff, Window), Remove Column and Rename Column with live Preview and Relationship/Metric impact check. |
| `desktop/pages/data_cleaner_panel.py` | 7-tab Data Cleaner UI (Text Clean, Find & Replace, Validate, String Ops, Numeric Clean, Profile, Duplicates & Rows). |
| `desktop/pages/metrics_panel.py` | **Semantic Metrics Studio:** Guided Builder + `fx` formula editor, folders, formatting, live validation and portable JSON pack export/import. |
| `desktop/pages/analysis_page.py` & `desktop/widgets/analysis_settings/` | **Visual Lab:** **19 sidebar analysis types** (`ANALYSIS_OPTIONS`) backed by 20 registered builders in `analysis_settings/__init__.py::_REGISTRY` (including `data_table.py::DataTableSettings`), linked-table column toggle (`chk_include_lookups`), dynamic tooltip sync and hidden WebView pruner (`max_alive=2`). |
| `desktop/widgets/echarts_web_view.py` | `QWebEngineView` chart wrapper with structural signature detection (`structSigOf` including label-visibility flags) and `chart.clear()` on non-merge redraws. |
| `desktop/pages/dashboard_page.py` & `desktop/widgets/page_tab_bar.py` | **Board Canvas:** Free/grid layout, extracted 6-zone resizable tab bar (`_ResizableTabButton`, `_PageTabBar`), cached slicer bounds/distinct values, KPI, Story Card (bounded image read, PNG/JPEG/GIF/WebP/BMP magic-byte check, SVG blocked) and slicer dialogs, save/restore (`_semantic_catalog` persisted in `source_spec_json`) and HTML/PDF/PNG exports. |
| `desktop/widgets/report_exporter.py` | Offscreen `QWebEngineView` PDF/PNG capture using `SETTLE_JS` (with MapLibre/3D canvas detection) and `PRE_PRINT_REVEAL_JS` to reveal and resize pages `2..N` before `printToPdf`. |
| `desktop/pages/profile_page.py` | **Vault & Sync:** Atomic `.lybackup` temp-dir staging (`_stage_backup` / `_commit_staged_backup`), zero-data Dashboard Blueprints and multi-table session dataset refresh. |

### 2.2 Backend Core Engines (`backend/services/`, Zero Qt Dependency)
| Module | Responsibility & Key Exports |
| :--- | :--- |
| `polars_engine.py` | `PolarsDataset` lazy wrapper, row-ID tagging (`__ly_row_id`), Latin-1/CP1252 UTF-8 auto-transcode (`ensure_utf8_csv`) and bounded 64-entry `_CSV_ENC_CACHE`. |
| `data_engine.py` | DuckDB analytical engine with 8 GB RAM-aware `_default_duckdb_memory_limit()`, regex-validated memory limits, thread capping, Arrow zero-copy to Polars and temp spill cleanup. |
| `data_source.py` & `connector_plugins.py` | `DataSource` / `SqlSource` registry (`parquet`, `csv`, `sql`), structured `build_safe_where(filters)` + DDL/DML guard, read-only SQLite URI (`mode=ro`) + `_enforce_readonly_connection()`, `list_tables()` schema browsing, `_redact()`, `$LYTRIZE_PLUGINS_DIR` opt-in (`LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`) and POSIX `_check_plugin_permissions()`. |
| `relationship_model.py` | Star/snowflake `RelationshipModel`, `ModelTable` (`is_derived`, `derivation_recipe`), `Relationship(from_table, from_col, to_table, to_col, cardinality, active)`, `deduplicate_lookups()`, lazy multi-hop `resolve_query_frame()`, `build_export_grain_tables()` and rename/delete propagation. |
| `derived_table_service.py` | Power BI-style Derived Table engine: 7 modes (`summarize`, `distinct`, `filter_project`, `join`, `union`, `calendar`, read-only `sql`), 11 standard + 4 conditional aggregations (`count_if`, `pct_if`, `sum_if`, `avg_if`), 10 table-wide macros (`_expand_table_macros`), topological dependency sort and auto-refresh and `apply_derived_table()`. |
| `semantic_model.py` | `MetricSpec` (including `folder` and `MetricFormat`) and `SemanticCatalog` portable JSON serialization. |
| `metric_engine.py` | Safe recursive-descent Metric AST parser and DAG compiler (zero `eval()`): `AGGREGATE_FUNCTIONS` (21 aliases), `SCOPE_FUNCTIONS`, `TIME_INTEL_FUNCTIONS` (14 aliases), `POST_AGG_FUNCTIONS` (14), cycle detection and `LeafAggregate` deduplication. |
| `semantic_query_planner.py` | Multi-grain relationship-aware planner: groups `LeafAggregate`s by native grain, propagates slicers, joins pre-aggregated results (zero fan-out) and evaluates post-agg AST. |
| `expression_engine.py` | Safe Polars AST compiler for Calculated Columns and Derived Table post-agg formulas: **42 whitelisted `ALLOWED_FORMULA_FUNCTIONS`**, quote-aware standalone `[Column Name]` and backtick rewriting in `formula_to_node()`, currency-safe `_to_numeric_expr()` and `RELATED()`. |
| `polars_chart_service.py` & `polars_map_chart_service.py` | Builders for all Visual Lab chart types returning `ChartModel` JSON v1 (including `build_data_table_chart`, `fill_nan(None)` float hygiene, structured `has_other` dual-metric tail and Line Chart Top-N truncation disclosure), plus `apply_chart_model_display_options()`. All 9 map/choropleth/GeoJSON/flow/route builders live in `polars_map_chart_service.py` (bottom helper import avoids circular imports). |
| `analysis_service.py` & `kpi_service.py` | Visual Lab dispatch layer (`ANALYSIS_OPTIONS`, 19 types) and thread-safe KPI card / sparkline evaluation engine (`ContextVar` for `_CURRENT_UNIT`, `fill_nan(None)`). |
| `filter_service.py` & `slicer_service.py` | Polars row-mask evaluation (`dtype.is_temporal()`, boolean coercion, null-safe `not_in`), 32-entry LRU `_DISTINCT_CACHE`, serialized slicer cache keys and bounded mask cache (`_MASK_CACHE_MAX_ENTRIES = 4`, `192 MiB`). |
| `transform_service.py`, `pipeline_service.py`, `transformation_models.py` | Vectorized Polars cleaning/dtype ops (including Excel `Datetime` → `time`/`timedelta64[ns]`), unified Preview/Apply `TransformationSpec` contract, `lytrize_recipe_v1` envelope (25 MB cap + legacy bare-list compat), `verify_steps_against_state()` and bounded checkpoints (`5` / `256 MiB`). |
| `chart_display.py` & `export_service.py` | **36 curated `PALETTES`** (`backend/modules/charts.py`), `extract_tooltip_fields()`, clean display-name stripping, single-pass font embedding (`backend/assets/fonts/`) and HTML export orchestration. |
| `session_service.py`, `session_bundle.py`, `session_refresh_service.py`, `blueprint_service.py` | Serialized `_snapshot_lock` + atomic `os.replace()` Parquet snapshots (cleaning up stale `.parquet.tmp`), `weakref`-backed `_LAST_SAVE`, atomic `os.fsync` zero-data Dashboard Blueprints and multi-table + topological derived-table refresh replay. |
| `dataset_composer.py` | Multi-file Union and Star-Schema Join engine (single-pass `df.group_by().len()` union counts, untruncated dimension lookups in preview joins, streaming `_coerce_df`, DuckDB out-of-core union). |
| `cloud_connectors/` | `gdrive_provider.py`, `msgraph_provider.py` (`force_refresh=True` on 401 retry), `auth_store.py` (DPAPI with `.key.bak` fallback, `0o600`, safe fd lifecycle), `loopback_server.py`, `_credentials_fallback.py` (clean-checkout env fallback) and `sync_engine.py`. |

### 2.3 Rendering, Persistence & Client JS (`backend/modules/` & `backend/assets/echarts/`)
| File | Responsibility |
| :--- | :--- |
| `backend/modules/database.py` | SQLite WAL persistence (`timeout=30.0`, `PRAGMA busy_timeout=30000`, `PRAGMA foreign_keys=ON`), `CURRENT_SCHEMA_VERSION = 2` via `PRAGMA user_version` with downgrade protection, `0o600` file / `0o700` dir perms. |
| `backend/modules/chart_model.py` & `board_model.py` | Schema v1 contracts for renderer-neutral charts and multi-page dashboard boards. |
| `backend/modules/canvas_geometry.py` | Single source of truth for card min/default resize dimensions (`KPI_MIN_W/H`, `SLICER_MIN_W/H`, `CHART_MIN_W/H`). |
| `backend/modules/report_data.py` | Column-pruned, dictionary-encoded `LYTRIZE_DATA` JSON payloads (`build_report_payload*`, `build_model_report_payload`). |
| `backend/modules/echarts_export.py` | Standalone HTML builder: contrast-aware page tabs (`_hex_luminance`), `_safe_css_color()` CSS sanitization, container-query responsive card CSS, multi-column `@media print` and synchronous `beforeprint` refit. |
| `backend/modules/report_editor.py` | Interactive Board Canvas editor JS (`QWebChannel`, drag/resize tiles, live style patching, `safeCssUrl()`, `window.__lytrizeApplyPushdown`). |
| `backend/assets/echarts/lytrize_adapter.js` | `ChartModel` JSON v1 → ECharts 6 option builder: responsive engine (`30°/45°/60°` auto-tilt, progressive hiding, bar gap compression, Min/Max/First/Last labels, arrow-pager legends, pixel-proportional donuts), palettes, dynamic tooltips and `emphasis.label.show` sync (fixing ECharts 6.1.0 `#20282` hover label disappearance). |
| `backend/assets/echarts/lytrize_live_filter.js` | Offline Web Worker engine: `filterRowIndexes`, `isMissing()` (`NaN`/`Infinity` safe), strict additive `sortP` and `_parseDateUtcMs`, multi-grain `hydratePayload`, set-valued `1:N`/`M:N` predicates, `evalSemanticMetric` (scalar and grouped Time Intelligence) and `rebuildModel`. |
| `backend/assets/echarts/lytrize_map_gl.js` & `lytrize_map_3d.js` | MapLibre GL 3.6.2 and 3D globe/extruded renderers with dynamic tooltip labels and click cross-filtering. |

---

## 3. Local Development Setup & Environment Variables

### Prerequisites (Windows & Linux)
- **Python 3.11+**
- **Node.js 18+** (for JS syntax validation and headless `lytrize_live_filter.js` / `lytrize_adapter.js` tests)

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate   |   Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m desktop.app
```

> **Non-AVX2 CPU Compatibility:** `requirements.txt` pins `polars[rtcompat]==1.44.2` and `connectorx>=0.4.0`. Never replace `polars[rtcompat]` with standard `polars` (crashes with `SIGILL` on non-AVX2 CPUs/VMs).

### Key Environment Variables
| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `LYTRIZE_DUCKDB_MEMORY_LIMIT` | Auto (`<=1024MB` on ≤8 GB hosts) | Override dynamic DuckDB memory cap (e.g., `2GB`). |
| `LYTRIZE_DUCKDB_THREADS` | `min(4, cpu_count)` | Override DuckDB worker thread count. |
| `LYTRIZE_MAX_CLOUD_DOWNLOAD_MB` | `500` | Cap cloud file download size in MB. |
| `LYTRIZE_GOOGLE_CLIENT_ID` / `LYTRIZE_MS_CLIENT_ID` | `_credentials_fallback.py` | Optional runtime OAuth client ID overrides for clean checkouts. |
| `LYTRIZE_ALLOW_CUSTOM_PLUGINS` | Unset (disabled) | Set to `1` to opt into loading external database plugins from `$LYTRIZE_PLUGINS_DIR` (POSIX permission checks still apply). |
| `LYTRIZE_PLUGINS_DIR` | Unset | Directory scanned for external connector plugins when `LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`. |
| `LYTRIZE_ENABLE_EXPERIMENTAL_CONNECTORS` | Unset (disabled) | Set to `1` to reveal connectors marked `experimental=True` in Data Studio → Database. |

> **Security Rule:** Never read, log, commit or package `backend/services/cloud_connectors/app_credentials.py` in public patches or delta archives.

---

## 4. Core Data Contracts & Schemas

| Contract | Location | Key Fields & Rules |
| :--- | :--- | :--- |
| `ChartModel` JSON v1 | `backend/modules/chart_model.py` | Renderer-neutral JSON payload consumed by `lytrize_adapter.js` and `NativeTableView`. Includes `chart_type`, `title`, `data`/`series`, `display_options` and `table_meta`. |
| `Relationship` | `backend/services/relationship_model.py` | Exact dataclass kwargs: `from_table`, `from_col`, `to_table`, `to_col`, `cardinality` (`"N:1"`, `"1:1"`, `"1:N"`, `"M:N"`), `active` (bool). *Do not pass `from_column` or `to_column`.* |
| `ModelTable` (Derived) | `backend/services/relationship_model.py` | Carries `is_derived: bool = False` and `derivation_recipe: Optional[dict] = None` for session persistence, blueprints and topological refreshes. |
| `TransformationSpec` | `backend/services/transformation_models.py` | Unified Preview/Apply contract executed through `transformation_runner.py`. |
| `lytrize_recipe_v1` | `backend/services/pipeline_service.py` | Versioned JSON envelope for Applied Steps export/import (25 MB cap + legacy bare-list compat). |
| SQLite Schema v2 | `backend/modules/database.py` | WAL mode, `PRAGMA foreign_keys=ON`, `CURRENT_SCHEMA_VERSION = 2` via `PRAGMA user_version` with downgrade guard. |

---

## 5. Non-Negotiable Architectural Invariants & Security Rules

1. **Zero Qt in `backend/`:** Keep `backend/services/` and `backend/modules/` free of PySide6 imports so engines remain headlessly testable.
2. **Zero `eval()` / `exec()` / `new Function()`:** All formulas (`expression_engine.py`), derived-table expressions (`derived_table_service.py`) and metrics (`metric_engine.py`) MUST compile through typed ASTs.
3. **Zero Fact-to-Fact Row Fan-Out:** Aggregate each fact at its native grain first (`semantic_query_planner.py`) or use Per-Grain Flattening (`build_export_grain_tables()`).
4. **Never Block the Qt Main Thread:** File I/O, Polars/DuckDB compute, database catalog browsing, derived-table preview, chart generation, session refresh and HTML export MUST run on `QThread` workers retired cleanly via `retire_worker()`.
5. **Dual-Path Python / JS Slicer Parity:** Mirror any aggregation, `NaN`/missing handling, unit formatting or metric evaluation change in `lytrize_live_filter.js` and `echarts_export.py`.
6. **Scoped QSS Only:** Never apply bare `background: transparent;` on container widgets (cascades into `QToolTip` popups).
7. **Secrets, Sanitization & Privacy Boundary:** Never touch `app_credentials.py`; always redact DB URIs/exceptions with `_redact()`; open external DBs read-only; sanitize exported CSS colors (`_safe_css_color`) and URLs (`safeCssUrl`); block SVG and cap image reads in `StoryCardDialog`; neutralize formula prefixes on CSV export (`_sanitize_df_for_csv`); enforce `0o600` files / `0o700` dirs; escape `<`, `>`, `&` as `\u003c`, `\u003e`, `\u0026` inside `<script>` JSON blocks.

---

## 6. Memory & Performance Architecture (8 GB RAM Target)

1. **Bounded Polars Filter Mask Cache** (`filter_service.py`): Capped at **4 entries / 192 MiB** with lock-protected eviction and `clear_mask_cache()`.
2. **Distinct-Value LRU Cache** (`slicer_service.py`): 32-entry `OrderedDict` (`_DISTINCT_CACHE`).
3. **Dynamic DuckDB Memory Cap** (`data_engine.py`): Caps DuckDB to `<= 1024 MB` on ≤8 GB hosts, threads to `min(4, cpu_count)` and unlinks `duckdb_temp_*` spill files on close.
4. **Bounded Undo/Redo Checkpoints** (`pipeline_service.py`): `MAX_CHECKPOINTS = 5` and `MAX_CHECKPOINT_BYTES = 256 MiB` via `df.estimated_size()`.
5. **Chromium WebView Pruning** (`analysis_page.py`, `chart_card.py`): Limits live off-screen `QWebEngineView` instances to `max_alive = 2` and disposes cleanly before `deleteLater()`.
6. **QThread Lifecycle Hygiene** (`workers.py`, `upload_page.py`, `analysis_page.py`, `new_table_dialog.py`, `combine_dialog.py`, `database_dialog.py`): Use `retire_worker()` and connect `finished.connect(worker.deleteLater)` on all worker threads.
7. **Leaf Aggregation Deduplication** (`metric_engine.py`): Identical `LeafAggregate` specs compile once and share an alias (33–40% less compute on YoY/ratio measures).
8. **CSV Encoding Cache** (`polars_engine.py`): 64-entry cache keyed by `(resolved_path, st_size, st_mtime_ns)`.

---

## 7. Step-by-Step Extension Recipes

### 7.1 Adding a New Visual Lab Analysis Type
1. **Builder (`backend/services/polars_chart_service.py` or `polars_map_chart_service.py`):** Implement `build_<name>_chart(ds, ...)` returning `ChartModel` JSON v1 with `units`, `decimals`, `palette` and `tooltip_labels`.
2. **Dispatcher (`backend/services/analysis_service.py`):** Register the `analysis_type` key in `ANALYSIS_OPTIONS` and route parameters.
3. **Settings Panel (`desktop/widgets/analysis_settings/<name>.py`):** Subclass `AnalysisSettingsBase`, update `self._pending`, call `self._mark_dirty(emit=True)`, implement `collect_values()` + `prefill()` and register in `analysis_settings/__init__.py::_REGISTRY`.
4. **Icon (`desktop/widgets/icon_registry.py` & `docs/ICON_INVENTORY.md`):** Place PNG under `backend/assets/Icons/Visual Lab/`, register key and update `ICON_INVENTORY.md`.
5. **Renderer & Offline Parity (`lytrize_adapter.js`, `lytrize_live_filter.js`):** Add ECharts option translation and live-filter rebuilder.
6. **Tests:** Add contract tests in `tests/`.

### 7.2 Adding a New Formula Function or Derived-Table Macro
- **Calculated Column Function (`expression_engine.py`):** Add to `ALLOWED_FORMULA_FUNCTIONS`, compile safely in `_compile_call()` using `_to_numeric_expr()`, add unit tests and document in `FORMULA_AND_METRICS_GUIDE.md`.
- **Derived-Table Macro (`derived_table_service.py`):** Add to `_TABLE_MACRO_RE` and expand into bare alphanumeric temp column names (e.g., `__ly_macro_0`) inside `_expand_table_macros()`.
- **Semantic Metric Function (`metric_engine.py`):** Add to `AGGREGATE_FUNCTIONS` / `TIME_INTEL_FUNCTIONS` / `POST_AGG_FUNCTIONS`, wire into `semantic_query_planner.py` and mirror in `lytrize_live_filter.js`.

### 7.3 Writing a Custom Database Connector Plugin
See `docs/WRITING_DATABASE_PLUGINS.md`. Implement `SqlSource` in `plugins/` (or `$LYTRIZE_PLUGINS_DIR` with `LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`), implement `list_tables()` so the GUI Table Explorer can browse schemas/tables, enforce read-only connections, use `build_safe_where(filters)`, redact credentials via `_redact()` and keep POSIX permissions owner-only.

### 7.4 Adding a Slicer Widget or Board Canvas Card
Define dimensions in `canvas_geometry.py`, implement filtering in `filter_service.py` and `lytrize_live_filter.js`, sanitize styles via `_safe_css_color()` in `echarts_export.py` and wire live patching in `report_editor.py` + `dashboard_page.py`.

---

## 8. Verification, CI & Regression Testing

Automated via `.github/workflows/ci.yml` (Python 3.11 + Node.js 18). Run locally after every change:

```bash
# 1. Python bytecode compilation across the entire repository
python3 -m compileall -q backend desktop plugins tests

# 2. JavaScript syntax checks across all ECharts, Map, Filter and Website assets
node --check backend/assets/echarts/lytrize_live_filter.js
node --check backend/assets/echarts/lytrize_adapter.js
node --check backend/assets/echarts/lytrize_map_gl.js
node --check backend/assets/echarts/lytrize_map_3d.js
node --check docs/website/assets/js/layout.js

# 3. Full headless unittest suite (503 tests discovered across tests/)
python3 -m unittest discover -s tests -v

# 4. Targeted contract & audit suites
python3 -m unittest tests/test_packaging_and_contracts.py tests/test_full_audit_hardening_r27.py -v

# 5. Headless Qt / Visual Lab verification (when PySide6 + Polars venv is installed)
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox" \
  .venv/bin/python scripts/verify_all_analysis_types.py
```

---

## 9. Build & Packaging Pipelines (Windows & Linux)

All three installer pipelines bundle `connectorx` (via prebuilt binary wheels `--only-binary connectorx` on Linux and explicit hidden imports/binaries in `Lytrize.spec` / `build_exe.ps1` on Windows) so end users get PostgreSQL and SQL connectivity out of the box.

| Target | Command / Spec | Output Artifact |
| :--- | :--- | :--- |
| **Windows Installer (.exe)** | `build_exe.ps1 -MakeInstaller` (`Lytrize.spec` + `Lytrize.iss`) | `dist/Lytrize-Setup-2.0.0.exe` |
| **Debian / Ubuntu (.deb)** | `bash build_deb.sh` (stages into `/opt/lytrize/venv`) | `build/lytrize_desktop_2.0.0_amd64.deb` |
| **Fedora / RHEL (.rpm)** | `bash build_rpm.sh` (`rpm_packaging/lytrize.spec`) | `build/lytrize_desktop-2.0.0-1.x86_64.rpm` |

Always verify `tests/test_packaging_and_contracts.py` passes before cutting a release build.

---

## 10. Developer Troubleshooting & Pitfall Index

| Symptom / Failure | Root Cause & Exact Fix |
| :--- | :--- |
| Visual Lab settings panel renders blank after adding a settings module | An import error in `analysis_settings/<name>.py` (e.g., importing `NONE_SENTINEL` from `.base` instead of `.statistical`) breaks `_REGISTRY`. Subclass `AnalysisSettingsBase` with `_pending`, `_mark_dirty(emit=True)`, `collect_values()` and `prefill()`. |
| `NameError: DataFrameTableModel` in dialogs | The preview model class is `DataFrameModel`, not `DataFrameTableModel`. |
| `Relationship.__init__() got an unexpected keyword argument 'from_column'` | Use exact dataclass kwargs: `Relationship(from_table=..., from_col=..., to_table=..., to_col=..., cardinality="N:1", active=True)`. |
| `Unsupported expression syntax 'List'` on `[Column Name]` | Always route expressions through `expression_engine.py::formula_to_node()` (quote-aware `[Column Name]` rewriting) and emit bare temp identifiers from macros. |
| Circular import between `polars_chart_service.py` and `polars_map_chart_service.py` | Keep shared helper imports at the bottom of `polars_map_chart_service.py` after top-level exports bind. |
| Bar/line data labels disappear on tooltip hover (ECharts 6.1.0 `#20282`) | Keep `emphasis.label.show` synced to `s.label.show` in `lytrize_adapter.js` and include label visibility flags in `structSigOf()` in `echarts_web_view.py`. |
| DuckDB 2.x table listing error (`duckdb_tables()`) | Query `information_schema.tables` instead of `duckdb_tables()` (see `plugins/duckdb.py`). |
| Unreadable Light/Dark `QToolTip` backgrounds | Remove bare `background: transparent;` on parent containers; scope QSS by class or `#objectName`. |
| `QWebEngineView` fails in headless Linux CI | Export `QT_QPA_PLATFORM=offscreen` and `QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox"`. |
| Platform-scope documentation contract test fails | Keep all docs and README focused strictly on Windows and Linux. |

---

## 11. AI-Assisted Development Disclosure

For transparency: Lytrize was developed at **zero paid token cost** using only free and lower-tier AI assistants alongside extensive manual debugging, bug fixing, architecture review and hands-on testing. No paid flagship models were used, and **no Claude Code or Codex** was used at any point in development. Every change is verified locally against the live checkout, tests and desktop UI before shipping.
