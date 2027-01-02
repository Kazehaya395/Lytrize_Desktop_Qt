# Lytrize Developer Guide & Architecture Manual (v2.0.0)

This document is the complete, self-contained technical reference for `lytrize_desktop` (`v2.0.0`, **Windows and Linux**), covering the 3-layer architecture, canonical module ownership map, Board Canvas Hyprland-style tiling window manager, multi-chart rAF scheduling and zero-allocation history, LyCalc AST compilers, core contracts, security invariants, 8 GB RAM memory budgets, step-by-step extension recipes, CI/testing, packaging pipelines and developer pitfall index.

## 1. High-Level Architecture & Data Flow

Lytrize strictly separates its native **PySide6 (Qt 6)** UI shell from a zero-Qt **Polars + DuckDB + ConnectorX** analytical backend and an **Apache ECharts 6 + MapLibre GL** visualization layer hosted inside `QWebEngineView` (and exported standalone via embedded Web Workers).

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ desktop/ (PySide6 UI, QWebEngineView, QThread Workers, SessionBridge)   │
│  ├─ pages/        Home, Data Studio, Visual Lab, Board Canvas, Vault,   │
│  │                Column Manager, Data Cleaner, Semantic Metrics Studio │
│  ├─ widgets/      ReportCanvas, ChartCard, EChartsView, NewTableDialog, │
│  │                PageTabBar, SchemaCodeCompleter, DatabaseDialog,      │
│  │                CombineDialog, analysis_settings/, ReportExporter     │
│  └─ session_bridge.py  Qt Signals + In-Memory State + Draft Auto-Save   │
├─────────────────────────────────────────────────────────────────────────┤
│ backend/services/ (Core Engines: Headless, Guarded Optional Qt Only)   │
│  ├─ polars_engine.py, data_engine.py (DuckDB), data_source.py (SQL/FS)  │
│  ├─ relationship_model.py, derived_table_service.py, semantic_model.py  │
│  ├─ metric_engine.py, semantic_query_planner.py, expression_engine.py   │
│  ├─ polars_chart_service.py, polars_map_chart_service.py                │
│  ├─ filter_service.py, slicer_service.py, kpi_service.py                │
│  ├─ transform_service.py, pipeline_service.py, export_service.py        │
│  ├─ export_service.py, session_bundle.py, session_refresh_service.py    │
│  ├─ board_history.py, media_asset_store.py, page_state.py               │
│  └─ cloud_connectors/ (Google Drive, OneDrive/SharePoint, DPAPI Store)  │
├─────────────────────────────────────────────────────────────────────────┤
│ backend/modules/ & backend/assets/echarts/ (Rendering & Persistence)    │
│  ├─ database.py (SQLite WAL v2), echarts_export.py, report_editor.py    │
│  ├─ chart_model.py, board_model.py, canvas_geometry.py, report_data.py  │
│  └─ lytrize_adapter.js, lytrize_live_filter.js, lytrize_map_gl.js/3d.js │
└─────────────────────────────────────────────────────────────────────────┘
```

## 2. Canonical Module Ownership Map

### 2.1 Desktop UI Layer (`desktop/`)
| File / Directory | Responsibility & Key Classes |
| :--- | :--- |
| `desktop/app.py`, `main_window.py` | Application bootstrap, theme manager (`desktop/theme.py`), sidebar navigation, SQLite auto-draft recovery prompt and Global Undo/Redo shortcut routing (`Ctrl+Z`, `Ctrl+Y`/`Ctrl+Shift+Z`, mouse Back/Forward). |
| `desktop/session_bridge.py` | Central Qt signal bus wrapping `SessionManager`: holds active `df`, `PolarsDataset`, `RelationshipModel`, `SemanticCatalog`, `TransformationPipeline`, charts, KPIs, slicers, pages and draft auto-save/restore. |
| `desktop/workers.py` | Background `QThread` workers (`DatabaseLoadWorker`, `TransformWorker`, `AnalysisWorker`, `SlicerPushdownWorker`, `ReportInputsWorker`, `RefreshWorker`, `GoogleDriveImportWorker`) plus safe `retire_worker()` thread retirement helper. |
| `desktop/widgets/code_completer.py` | `SchemaCodeCompleter`: cross-platform in-window autocomplete overlay anchored on `editor.window()`, `heightForWidth` wrapped detail footer, live parameter signature calltip, string-aware backtick extraction and string/bool RHS literal value auto-fill (`city=amster` -> `"Amsterdam"`). |
| `desktop/widgets/icon_registry.py` | **85 registered logical icon keys** (bundled PNGs under `backend/assets/Icons/`) via `get_icon`, `get_pixmap` and `make_icon_title` with auto-trim and HiDPI scaling (tracked in `docs/ICON_INVENTORY.md`). |
| `desktop/pages/home_page.py` | **Lytrize Hub:** Up to 200 recent sessions, workspace stats and strict unique-ID rename, delete and launch actions. |
| `desktop/pages/upload_page.py` | **Data Studio:** Local, DB and cloud import, **New Table / Edit Definition** derived-table actions, Cloud Sync bar, opt-in Auto-Sync, Unify/Relationship dialog, retiring-cloud worker drain, fail-closed CSV formula neutralization (`_sanitize_df_for_csv`), preview grid (`DataFrameModel`) and 7 prep tabs (plus **Excel Sheets**). |
| `desktop/widgets/database_dialog.py` | **Database Connection, GUI Table Explorer & LyQL:** Connector dropdown (`SqlSource` plugins), Fields vs. URI mode, **LyQL** SQL query mode, `Browse Tables` async catalog explorer (clearing stale results on connector/field changes) and empty-table `Test connection` (`SELECT 1`). |
| `desktop/widgets/new_table_dialog.py` | **Derived Table Builder:** `NewTableDialog`, `_PreviewWorker(QThread)`, `_UniqueValuesPickerDialog` and `_FilterValueCell` supporting all 7 modes, searchable unique-values picker, conditional aggregations, post-agg formulas and `N:1` auto-linking. |
| `desktop/widgets/combine_dialog.py` | Multi-table Unify/Combine dialog with async `_ModelTableLoadWorker(QThread)` so large file reads never block the Qt UI thread. |
| `desktop/pages/column_manager_panel.py` | **LyCalc · Row** Add Column (Formula + `SchemaCodeCompleter` + debounced live syntax pill + Guided Builders), Remove Column and Rename Column with live Preview and Relationship/Metric impact check. |
| `desktop/pages/data_cleaner_panel.py` | 7-tab Data Cleaner UI (Text Clean, Find & Replace, Validate, String Ops, Numeric Clean, Profile, Duplicates & Rows) with generation-guarded async preview workers. |
| `desktop/pages/metrics_panel.py` | **Semantic Metrics Studio (`LyCalc · Measure`):** 40 verified `_INSERT_FUNCTIONS`, Guided Builder + `fx` editor with `SchemaCodeCompleter`, folders, `MetricSpec.polarity`, formatting, `Clear Preview`, resizable splitter, breakdown error surfacing and portable JSON pack export/import. |
| `desktop/pages/analysis_page.py` & `desktop/widgets/analysis_settings/` | **Visual Lab:** 21 sidebar modules (`ANALYSIS_OPTIONS`, covering **24 analysis types** including Bubble, Lollipop, Pareto, Pace and Parliament/Waffle) backed by 15 settings module files registered in `analysis_settings/__init__.py::_REGISTRY`, linked-table column toggle (`chk_include_lookups`), dynamic tooltip sync and hidden WebView pruner (`max_alive=2`). |
| `desktop/widgets/echarts_web_view.py` | `QWebEngineView` chart wrapper with structural signature detection (`structSigOf` including label-visibility flags) and `chart.clear()` on non-merge redraws. |
| `desktop/pages/dashboard_page.py`, `desktop/widgets/report_canvas.py`, `desktop/widgets/page_tab_bar.py`, `desktop/widgets/tile_geometry.py` | **Board Canvas:** Hyprland-style Tiling Window Manager integration (`Tiling: On/Off`, `Tidy Layout`, `_push_live_geometry_map`, `_on_canvas_geometry` atomic `__batch__` undo, `_on_toggle_page_show_title` re-tile), `ReportCanvas` (`_MAX_PAGE_SLOTS = 3`, `set_tiling(on)` with `_on_slot_load_finished` replay), 6-zone resizable tab bar, KPI, Story Card (PNG/JPEG/GIF/WebP/BMP magic-byte check, SVG blocked) and slicer dialogs, and HTML/PDF/PNG exports. |
| `desktop/widgets/report_exporter.py` | Offscreen `QWebEngineView` PDF/PNG capture (`OffscreenPdfExporter`, `OffscreenPngExporter`) using receiver-bound `QTimer` callbacks, `SETTLE_JS` (with MapLibre/3D canvas detection), `PRE_PRINT_REVEAL_JS` and A4 single-sheet best-fit `.ly-print-sheet` scaling. |
| `desktop/pages/profile_page.py` | **Vault & Sync:** Atomic `.lybackup` temp-dir staging (`_stage_backup` / `_commit_staged_backup`), zero-data Dashboard Blueprints and live multi-table/database session refresh (syncing refreshed DataFrames directly into `bridge` while preserving tiling geometry and title). |

### 2.2 Backend Core Engines (`backend/services/`, Zero Qt Dependency)
| Module | Responsibility & Key Exports |
| :--- | :--- |
| `polars_engine.py` | `PolarsDataset` lazy wrapper, row-ID tagging (`__ly_row_id`), Latin-1/CP1252 UTF-8 auto-transcode (`ensure_utf8_csv`) and bounded 64-entry `_CSV_ENC_CACHE`. |
| `data_engine.py` | DuckDB analytical engine with 8 GB RAM-aware `_default_duckdb_memory_limit()`, regex-validated memory limits, thread capping, Arrow zero-copy to Polars and temp spill cleanup. |
| `addon_manager.py` & `plugins/{databricks,snowflake,bigquery}.py` | One-click isolated cloud warehouse add-on installer (`<lytrize_system_dir>/addons/<addon_id>/`, zero OS keyring, Apache-2.0 official drivers + Arrow streaming), single-session 3-part `list_tables()`, `SqlSource` subclassing and credential-redacted URI parsing. |
| `data_source.py` & `connector_plugins.py` | `DataSource` / `SqlSource` registry (`parquet`, `csv`, `sql`), structured `build_safe_where(filters)` + DDL/DML guard, read-only SQLite URI (`mode=ro`) + `_enforce_readonly_connection()`, `list_tables()` schema browsing, `_redact()`, `$LYTRIZE_PLUGINS_DIR` opt-in (`LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`) and POSIX `_check_plugin_permissions()`. |
| `relationship_model.py` | Star/snowflake `RelationshipModel`, `ModelTable` (`is_derived`, `derivation_recipe`), `Relationship(from_table, from_col, to_table, to_col, cardinality, active)`, `deduplicate_lookups()`, lazy multi-hop `resolve_query_frame()`, `build_export_grain_tables()` and rename/delete propagation. |
| `derived_table_service.py` | Derived Table engine: 7 modes (`summarize`, `distinct`, `filter_project`, `join`, `union`, `calendar`, read-only `sql`), 11 standard + 4 conditional aggregations (`count_if`, `pct_if`, `sum_if`, `avg_if`), 10 table-wide macros (`_expand_table_macros`), topological dependency sort and auto-refresh and `apply_derived_table()`. |
| `semantic_model.py` | `MetricSpec` (including `folder`, `polarity` and `MetricFormat`) and `SemanticCatalog` portable JSON serialization. |
| `metric_engine.py` | Safe recursive-descent **LyCalc · Measure** AST parser and DAG compiler (zero `eval()`): 27 `AGGREGATE_FUNCTIONS` aliases, `SCOPE_FUNCTIONS`, `TIME_INTEL_FUNCTIONS` (including `MOVING_AVG`, `MOVING_SUM`), `POST_AGG_FUNCTIONS` (14 entries; parser rewrites `IFERROR` -> `COALESCE`), row-condition `IF(row_cond, agg_then[, agg_else])` rewriting, cycle detection and `LeafAggregate` deduplication. |
| `semantic_query_planner.py` | Multi-grain relationship-aware planner: groups `LeafAggregate`s by native grain, propagates slicers, joins pre-aggregated results (zero fan-out) and evaluates post-agg AST. |
| `expression_engine.py` | Safe Polars AST compiler for **LyCalc · Row** Calculated Columns and Derived Table post-agg formulas: **69 whitelisted `ALLOWED_FORMULA_FUNCTIONS`** (including nested aggregates, rolling/window functions, `LAG`/`LEAD`, `RANK`/`DENSE_RANK`/`ROW_NUMBER`, `IFERROR`, `LEN`, 2-arg `IF`), `=`/`<>`/`&&`/`||`/infix `AND`/`OR`/`NOT`, quote-aware standalone `[Column Name]` and backtick rewriting in `formula_to_node()`, currency-safe `_to_numeric_expr()` and `RELATED()`. |
| `polars_chart_service.py` & `polars_map_chart_service.py` | Builders for all 24 Visual Lab analysis types returning `ChartModel` JSON v1 (including Bubble, Lollipop, Pareto, Pace, Parliament/Waffle, `build_data_table_chart`, `fill_nan(None)` float hygiene, structured `has_other` dual-metric tail and Line Chart Top-N truncation disclosure), plus `apply_chart_model_display_options()`. All map/choropleth/GeoJSON/flow/route builders live in `polars_map_chart_service.py` (bottom helper import avoids circular imports). |
| `analysis_service.py` & `kpi_service.py` | Visual Lab dispatch layer (`ANALYSIS_OPTIONS`, 21 modules / 24 chart types) and thread-safe KPI card / sparkline evaluation engine (`ContextVar` for `_CURRENT_UNIT`, `fill_nan(None)`). |
| `filter_service.py` & `slicer_service.py` | Polars row-mask evaluation (`dtype.is_temporal()`, boolean coercion, null-safe `not_in`), 32-entry LRU `_DISTINCT_CACHE`, serialized slicer cache keys and bounded mask cache (`_MASK_CACHE_MAX_ENTRIES = 4`, `192 MiB`). |
| `transform_service.py`, `pipeline_service.py`, `transformation_models.py` | Vectorized Polars cleaning/dtype ops (including Excel `Datetime` -> `time`/`timedelta64[ns]`), unified Preview/Apply `TransformationSpec` contract, `lytrize_recipe_v1` envelope (25 MB cap + legacy bare-list compat), `verify_steps_against_state()` and bounded checkpoints (`5` / `256 MiB`). |
| `modules/charts.py` & `export_service.py` | **36 curated `PALETTES`** (`backend/modules/charts.py`), `extract_tooltip_fields()`, clean display-name stripping, single-pass font embedding (`backend/assets/fonts/`) and HTML export orchestration. |
| `session_service.py`, `session_bundle.py`, `session_refresh_service.py`, `blueprint_service.py` | Serialized `_snapshot_lock` + atomic `os.replace()` Parquet snapshots (cleaning up stale `.parquet.tmp`), `weakref`-backed `_LAST_SAVE`, atomic `os.fsync` zero-data Dashboard Blueprints and multi-table + topological derived-table refresh replay. |
| `dataset_composer.py` & `desktop/widgets/combine_dialog.py` | Multi-source **Unify** engine (Local Files, Cloud Files and local/cloud Databases via `_DbTableFetchWorker` Parquet cache + redacted `db_sources` serialization): single-pass `df.group_by().len()` union counts, untruncated dimension lookups in preview joins, streaming `_coerce_df` and DuckDB out-of-core union. |
| `board_history.py`, `media_asset_store.py`, `page_state.py` | Zero-allocation `BoardHistory` (`_estimate_bytes` ~386x faster at `0.21 ms`, `_copy_chart_model` ~18x faster, `_prune_media_pool()`), `MediaAssetStore` (128-entry / 128 MiB LRU serving `lytrize-asset://`) and per-page `PageState` (including `layout_mode`: `"tiling"` vs `"freeform"`). |
| `cloud_connectors/` | `gdrive_provider.py`, `msgraph_provider.py` (`force_refresh=True` on 401 retry), `auth_store.py` (DPAPI with `.key.bak` fallback, `0o600`, safe fd lifecycle), `loopback_server.py`, `_credentials_fallback.py` (clean-checkout env fallback) and `sync_engine.py` (guarded optional-Qt import for `CloudAutoSyncController`; `backend/` remains 100% importable headless without `PySide6`, alongside optional Qt font helpers in `font_bundle.py`). |

### 2.3 Rendering, Persistence & Client JS (`backend/modules/` & `backend/assets/echarts/`)
| File | Responsibility |
| :--- | :--- |
| `backend/modules/database.py` | SQLite WAL persistence (`timeout=30.0`, `PRAGMA busy_timeout=30000`, `PRAGMA foreign_keys=ON`), `CURRENT_SCHEMA_VERSION = 2` via `PRAGMA user_version` with downgrade protection, `0o600` file / `0o700` dir perms. |
| `backend/modules/chart_model.py` & `board_model.py` | Schema v1 contracts for renderer-neutral charts and multi-page dashboard boards. |
| `backend/modules/canvas_geometry.py` | Single source of truth for card bounds (`MIN_W`, `MIN_H`, `KPI_MIN_W/H`, `SLICER_MIN_H`, `STORY_MIN_W/H`, `TITLE_MIN_H`, `DEFAULT_W/H`) and the Python tiling solver (`tile_auto_layout`, `TILE_GAP_PX = 8.0`, `TILE_GAP_FRAC = 0.008`, `PORTRAIT_REF_W = 790.0`, `LANDSCAPE_REF_W = 1120.0`, `_pack_tiling_strip`). Re-exported by `desktop/widgets/tile_geometry.py`. |
| `backend/modules/report_data.py` | Column-pruned, dictionary-encoded `LYTRIZE_DATA` JSON payloads (`build_report_payload*`, `build_model_report_payload`). |
| `backend/modules/echarts_export.py` | Standalone HTML builder: contrast-aware page tabs (`_hex_luminance`), `_safe_css_color()` and `safeCssUrl()` sanitization, `window.__lytrizeApplyPushdown`, widget-specific CSS `@container` rules, `.ly-print-sheet` A4 single-sheet scaling with `10 mm` `@page` margins, viewport-first time-sliced rAF `paint(result)` with `_lyPaintGen` stale-batch cancellation and synchronous `beforeprint` refit. |
| `backend/modules/report_editor.py` | Interactive Board Canvas editor JS (`QWebChannel`, Hyprland-style tiling manager, `window.__lytrizeSetTilingMode`, `window.__lytrizeApplyGeometryMap`, `.ly-tile-dropzone` drag-to-swap/directional split, shared-gutter border resize, Arrow focus / `Shift+Arrow` swap, cross-family rows and atomic `__batch__` geometry commits). |
| `backend/assets/echarts/lytrize_adapter.js` | `ChartModel` JSON v1 -> ECharts 6 option builder: centralized `expandPalette` (`Auto`/`Smooth gradient`/`Cycle`), single-row scrolling horizontal legends, responsive engine (`30°/45°/60°` auto-tilt, progressive hiding, bar gap compression, Min/Max/First/Last labels, pixel-proportional donuts), dynamic tooltips and `emphasis.label.show` sync (fixing ECharts 6.1.0 `#20282`). |
| `backend/assets/echarts/lytrize_live_filter.js` | Offline Web Worker engine: `filterRowIndexes`, stack-safe range evaluation, `cascadingSlicerOptions` cache, `isMissing()` (`NaN`/`Infinity` safe), strict additive `sortP` and `_parseDateUtcMs`, multi-grain `hydratePayload`, set-valued `1:N`/`M:N` predicates, `evalSemanticMetric` and `rebuildModel`. |
| `backend/assets/echarts/lytrize_map_gl.js` & `lytrize_map_3d.js` | MapLibre GL 3.6.2 and 3D globe/extruded renderers with dynamic tooltip labels and click cross-filtering. |

## 3. Deep Dive: Board Canvas Tiling & Rendering Architecture

### 3.1 Hyprland-Style Tiling Window Manager (`canvas_geometry.py`, `report_editor.py`, `report_canvas.py`, `dashboard_page.py`)
Board Canvas splits tiling cleanly between a deterministic Python layout solver and a responsive JS interactive manager:
1. **Single-Source Geometry Solver (`canvas_geometry.py`):**
   - `tile_auto_layout(...)` computes normalized fractional `x`/`w` and pixel `y`/`h` coordinates using `TILE_GAP_PX = 8.0`, `TILE_GAP_FRAC = 0.008`, `PORTRAIT_REF_W = 790.0` (2-up chart rows) and `LANDSCAPE_REF_W = 1120.0` (3-up chart rows: `[3]`, `[3,1]`, `[3,2]`, `[3,3]`).
   - `_pack_tiling_strip()` gives sparse KPIs and all 7 slicer widget types (`dropdown`, `list`, `pills`, `slider`, `date_range`, `search`, `top_n`) compact content-fit widths rather than stretching them across empty rows.
2. **Live DOM Synchronization Across All 6 Patch Paths (`dashboard_page.py`):**
   - Whenever items are added, removed, duplicated or re-tiled (`_apply_tiling_layout`, `_sync_kpis_live`, `_sync_slicers_live_inner`, `_sync_stories_live`, `_try_reconcile_charts_live`, `_try_inject_charts`), `_push_live_geometry_map()` dispatches `window.__lytrizeApplyGeometryMap` so the live WebView DOM updates immediately without requiring a full HTML reload.
   - Toggling the page title card (`_on_toggle_page_show_title`) also triggers an automatic re-tile and pushes updated geometry.
3. **Interactive JS Tiling Engine (`report_editor.py`):**
   - **Cross-Family Rows:** Cards are grouped by row without family silos, allowing Title, KPI, Slicer, Story and Chart cards to share rows; Title cards flex cleanly beside compact KPIs/slicers.
   - **Drag-to-Swap & Directional Split:** Dragging a tile evaluates pointer zones over target tiles (center = swap, left/right = horizontal row insert, top/bottom = split new row above/below), rendering `.ly-tile-dropzone` ghost previews and animating sibling reflows over `160 ms` before triggering post-transition ECharts `refit`.
   - **Shared-Gutter & Row-Coupled Resizing:** Horizontal edge drags adjust adjacent tiles across their shared gutter; vertical edge drags keep sibling row heights coupled and shrink `#board` height cleanly when rows compact.
   - **Keyboard Control & Atomic Undo:** Arrow keys move tile focus; `Shift+Arrow` (or `Alt+Arrow`) swaps adjacent tiles. All multi-tile coordinate mutations commit as a single atomic `__batch__` payload to `_on_canvas_geometry`, so one `Ctrl+Z` reverts the whole rearrangement.
4. **Reload Persistence (`report_canvas.py`):**
   - `ReportCanvas.set_tiling(on)` caches the desired mode per page slot and replays `window.__lytrizeSetTilingMode` inside `_on_slot_load_finished` whenever a full HTML reload occurs (such as theme switch, title toggle or page swap), keeping `_tiling` synchronized across reloads.

### 3.2 Multi-Chart Time-Sliced rAF Painting & Zero-Allocation `BoardHistory`
- **Viewport-First Time-Sliced `paint(result)` (`echarts_export.py`):** Instead of synchronously initializing 12+ ECharts canvases on one main-thread tick, `paint(result)` prioritizes charts within a `120 px` viewport buffer, paints `4+` charts per `12 ms` `requestAnimationFrame` budget and increments a monotonic `_lyPaintGen` counter so rapid slicer drags immediately cancel stale pending batches.
- **Zero-Allocation History (`board_history.py`):** `BoardHistory._estimate_bytes` traverses Python structures directly instead of serializing JSON (`0.21 ms` vs `81.13 ms`, ~386x faster), and `_copy_chart_model` performs targeted structural copies instead of `copy.deepcopy` (`3.93 ms` vs `70.62 ms`, ~18x faster). `_prune_media_pool()` reclaims unreferenced `lytrize-asset://` entries when old undo frames evict.

## 4. Local Development Setup & Environment Variables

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
| `LYTRIZE_DUCKDB_MEMORY_LIMIT` | Auto (`<=1024MB` on <=8 GB hosts) | Override dynamic DuckDB memory cap (e.g., `2GB`). |
| `LYTRIZE_DUCKDB_THREADS` | `min(4, cpu_count)` | Override DuckDB worker thread count. |
| `LYTRIZE_MAX_CLOUD_DOWNLOAD_MB` | `500` | Cap cloud file download size in MB. |
| `LYTRIZE_GOOGLE_CLIENT_ID` / `LYTRIZE_MS_CLIENT_ID` | `_credentials_fallback.py` | Optional runtime OAuth client ID overrides for clean checkouts. |
| `LYTRIZE_ALLOW_CUSTOM_PLUGINS` | Unset (disabled) | Set to `1` to opt into loading external database plugins from `$LYTRIZE_PLUGINS_DIR` (POSIX permission checks still apply). |
| `LYTRIZE_PLUGINS_DIR` | Unset | Directory scanned for external connector plugins when `LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`. |
| `LYTRIZE_ENABLE_EXPERIMENTAL_CONNECTORS` | Unset (disabled) | Set to `1` to reveal connectors marked `experimental=True` in Data Studio -> Database. |

> **Security Rule:** Never read, log, commit or package `backend/services/cloud_connectors/app_credentials.py` in public patches or delta archives.

## 5. Core Data Contracts & Schemas

| Contract | Location | Key Fields & Rules |
| :--- | :--- | :--- |
| `ChartModel` JSON v1 | `backend/modules/chart_model.py` | Renderer-neutral JSON payload consumed by `lytrize_adapter.js` and `NativeTableView`. Includes `chart_type`, `title`, `data`/`series`, `display_options` and `table_meta`. |
| `PageState` | `backend/services/page_state.py` | Per-page dashboard state including `layout_mode` (`"tiling"` default on new pages, copied on duplicate, `"freeform"` default on legacy `.lyt` sessions). |
| `Relationship` | `backend/services/relationship_model.py` | Exact dataclass kwargs: `from_table`, `from_col`, `to_table`, `to_col`, `cardinality` (`"N:1"`, `"1:1"`, `"1:N"`, `"M:N"`), `active` (bool). *Do not pass `from_column` or `to_column`.* |
| `ModelTable` (Derived) | `backend/services/relationship_model.py` | Carries `is_derived: bool = False` and `derivation_recipe: Optional[dict] = None` for session persistence, blueprints and topological refreshes. |
| `MetricSpec` | `backend/services/semantic_model.py` | Carries `name`, `expression`, `folder`, `polarity` (`"higher_better"`, `"lower_better"`, `"neutral"`) and `MetricFormat`. |
| `TransformationSpec` | `backend/services/transformation_models.py` | Unified Preview/Apply contract executed through `transformation_runner.py`. |
| `lytrize_recipe_v1` | `backend/services/pipeline_service.py` | Versioned JSON envelope for Applied Steps export/import (25 MB cap + legacy bare-list compat). |
| SQLite Schema v2 | `backend/modules/database.py` | WAL mode, `PRAGMA foreign_keys=ON`, `CURRENT_SCHEMA_VERSION = 2` via `PRAGMA user_version` with downgrade guard. |

## 6. Non-Negotiable Architectural Invariants & Security Rules

1. **Zero Qt in `backend/`:** Keep `backend/services/` and `backend/modules/` free of PySide6 imports so engines remain headlessly testable.
2. **Zero `eval()` / `exec()` / `new Function()`:** All LyCalc · Row formulas (`expression_engine.py`), Derived Table expressions (`derived_table_service.py`) and LyCalc · Measure expressions (`metric_engine.py`) MUST compile through typed ASTs.
3. **Zero Fact-to-Fact Row Fan-Out:** Aggregate each fact at its native grain first (`semantic_query_planner.py`) or use Per-Grain Flattening (`build_export_grain_tables()`).
4. **Never Block the Qt Main Thread:** File I/O, Polars/DuckDB compute, database catalog browsing, derived-table preview, chart generation, session refresh and HTML/PDF export MUST run on `QThread` workers retired cleanly via `retire_worker()`.
5. **Dual-Path Python / JS Slicer Parity:** Mirror any aggregation, `NaN`/missing handling, unit formatting or metric evaluation change in `lytrize_live_filter.js` and `echarts_export.py`.
6. **Scoped QSS Only:** Never apply bare `background: transparent;` on container widgets (cascades into `QToolTip` popups).
7. **Receiver-Bound Qt Timers:** Pass a live `QObject` receiver (e.g., `self._view` or `self`) to `QTimer.singleShot` in asynchronous exporters and widgets so callbacks never fire on deleted C++ objects.
8. **Secrets, Sanitization & Privacy Boundary:** Never touch `app_credentials.py`; always redact DB URIs/exceptions with `_redact()`; open external DBs read-only; sanitize exported CSS colors (`_safe_css_color`) and URLs (`safeCssUrl`); block SVG and cap image reads in `StoryCardDialog`; neutralize formula prefixes on CSV export (`_sanitize_df_for_csv`); enforce `0o600` files / `0o700` dirs; escape `<`, `>`, `&` as `\u003c`, `\u003e`, `\u0026` inside `<script>` JSON blocks.

## 7. Memory & Performance Architecture (8 GB RAM Target)

1. **Bounded Polars Filter Mask Cache** (`filter_service.py`): Capped at **4 entries / 192 MiB** with lock-protected eviction and `clear_mask_cache()`.
2. **Distinct-Value LRU Cache** (`slicer_service.py`): 32-entry `OrderedDict` (`_DISTINCT_CACHE`).
3. **Dynamic DuckDB Memory Cap** (`data_engine.py`): Caps DuckDB to `<= 1024 MB` on <=8 GB hosts, threads to `min(4, cpu_count)` and unlinks `duckdb_temp_*` spill files on close.
4. **Bounded Undo/Redo Checkpoints** (`pipeline_service.py`): `MAX_CHECKPOINTS = 5` and `MAX_CHECKPOINT_BYTES = 256 MiB` via `df.estimated_size()`.
5. **MediaAssetStore LRU & BoardHistory Pruning** (`backend/services/media_asset_store.py`, `backend/services/board_history.py`): Caps embedded media at **128 entries / 128 MiB** LRU and prunes unreferenced assets on history eviction.
6. **Chromium WebView Slot Caps** (`analysis_page.py`, `report_canvas.py`): Visual Lab limits off-screen chart views to `max_alive = 2`; `ReportCanvas` caps live multi-page slots at `_MAX_PAGE_SLOTS = 3` and disposes cleanly before `deleteLater()`.
7. **QThread Lifecycle Hygiene** (`workers.py`, `upload_page.py`, `analysis_page.py`, `new_table_dialog.py`, `combine_dialog.py`, `database_dialog.py`): Use `retire_worker()` and connect `finished.connect(worker.deleteLater)` on all worker threads.
8. **Leaf Aggregation Deduplication** (`metric_engine.py`): Identical `LeafAggregate` specs compile once and share an alias (33 to 40% less compute on YoY/ratio measures).
9. **CSV Encoding Cache** (`polars_engine.py`): 64-entry cache keyed by `(resolved_path, st_size, st_mtime_ns)`.

## 8. Step-by-Step Extension Recipes

### 8.1 Adding a New Visual Lab Analysis Type
1. **Builder (`backend/services/polars_chart_service.py` or `polars_map_chart_service.py`):** Implement `build_<name>_chart(ds, ...)` returning `ChartModel` JSON v1 with `units`, `decimals`, `palette` and `tooltip_labels`.
2. **Dispatcher (`backend/services/analysis_service.py`):** Register the `analysis_type` key in `ANALYSIS_OPTIONS` and route parameters.
3. **Settings Panel (`desktop/widgets/analysis_settings/<name>.py`):** Subclass `AnalysisSettingsBase`, update `self._pending`, call `self._mark_dirty(emit=True)`, implement `collect_values()` + `prefill()` and register in `analysis_settings/__init__.py::_REGISTRY`.
4. **Icon (`desktop/widgets/icon_registry.py` & `docs/ICON_INVENTORY.md`):** Place PNG under `backend/assets/Icons/Visual Lab/`, register key and update `ICON_INVENTORY.md`.
5. **Renderer & Offline Parity (`lytrize_adapter.js`, `lytrize_live_filter.js`):** Add ECharts option translation and live-filter rebuilder.
6. **Tests:** Add contract tests in `tests/`.

### 8.2 Adding a New LyCalc Function or Derived-Table Macro
- **LyCalc · Row Function (`expression_engine.py`):** Add to `ALLOWED_FORMULA_FUNCTIONS`, compile safely in `_compile_call()` using `_to_numeric_expr()`, register signature metadata for `SchemaCodeCompleter`, add unit tests and document in `FORMULA_AND_METRICS_GUIDE.md`.
- **Derived-Table Macro (`derived_table_service.py`):** Add to `_TABLE_MACRO_RE` and expand into bare alphanumeric temp column names (e.g., `__ly_macro_0`) inside `_expand_table_macros()`.
- **LyCalc · Measure Function (`metric_engine.py`):** Add to `AGGREGATE_FUNCTIONS` / `TIME_INTEL_FUNCTIONS` / `POST_AGG_FUNCTIONS` (14 entries; `IFERROR` is rewritten to `COALESCE` at parse time), add to `MetricsPanel._INSERT_FUNCTIONS`, wire into `semantic_query_planner.py` and mirror in `lytrize_live_filter.js`.

### 8.3 Writing a Custom Database Connector Plugin
See `docs/WRITING_DATABASE_PLUGINS.md`. Implement `SqlSource` in `plugins/` (or `$LYTRIZE_PLUGINS_DIR` with `LYTRIZE_ALLOW_CUSTOM_PLUGINS=1`), implement `list_tables()` so the GUI Table Explorer can browse schemas/tables, enforce read-only connections, use `build_safe_where(filters)`, redact credentials via `_redact()` and keep POSIX permissions owner-only.

### 8.4 Adding a Slicer Widget or Board Canvas Card
Define min/default dimensions and tiling strip sizing in `canvas_geometry.py`, add `@container` rules in `echarts_export.py`, implement filtering in `filter_service.py` and `lytrize_live_filter.js`, sanitize styles via `_safe_css_color()` and wire live patching + `_push_live_geometry_map()` in `report_editor.py` + `dashboard_page.py`.

## 9. Verification, CI & Regression Testing

Run locally via `uv run python -m unittest discover -s tests` (Python 3.11+ and Node.js 18+). Run locally after every change:

```bash
# 1. Python bytecode compilation across the entire repository
python3 -m compileall -q backend desktop plugins tests

# 2. JavaScript syntax checks across all ECharts, Map, Filter and Website assets
node --check backend/assets/echarts/lytrize_live_filter.js
node --check backend/assets/echarts/lytrize_adapter.js
node --check backend/assets/echarts/lytrize_map_gl.js
node --check backend/assets/echarts/lytrize_map_3d.js
node --check docs/website/assets/js/layout.js
node --check docs/website/assets/js/site-config.js

# 3. Full headless unittest suite (all test modules in tests/)
python3 -m unittest discover -s tests -v

# 4. Targeted contract & audit suites
python3 -m unittest tests/test_packaging_and_contracts.py tests/test_full_audit_hardening_r27.py -v

# 5. Headless Qt / Visual Lab verification (when PySide6 + Polars venv is installed)
QT_QPA_PLATFORM=offscreen QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox" \
  .venv/bin/python scripts/verify_all_analysis_types.py
```

## 10. Build & Packaging Pipelines (Windows & Linux)

All three installer pipelines bundle `connectorx` (via prebuilt binary wheels `--only-binary connectorx` on Linux and explicit hidden imports/binaries in `Lytrize.spec` / `build_exe.ps1` on Windows) so end users get PostgreSQL and SQL connectivity out of the box.

| Target | Command / Spec | Output Artifact |
| :--- | :--- | :--- |
| **Windows Installer (.exe)** | `build_exe.ps1 -MakeInstaller` (`Lytrize.spec` + `Lytrize.iss`) | `dist/Lytrize-Setup-2.0.0.exe` |
| **Debian / Ubuntu (.deb)** | `bash build_deb.sh` (stages into `/opt/lytrize/venv`) | `build/lytrize-desktop_2.0.0_amd64.deb` |
| **Fedora / RHEL (.rpm)** | `bash build_rpm.sh` (`rpm_packaging/lytrize.spec`) | `build/lytrize_desktop-2.0.0-1.x86_64.rpm` |

Always verify `tests/test_packaging_and_contracts.py` passes before cutting a release build.

## 11. Developer Troubleshooting & Pitfall Index

| Symptom / Failure | Root Cause & Exact Fix |
| :--- | :--- |
| Visual Lab settings panel renders blank after adding a settings module | An import error in `analysis_settings/<name>.py` (e.g., importing `NONE_SENTINEL` from `.base` instead of `.statistical`) breaks `_REGISTRY`. Subclass `AnalysisSettingsBase` with `_pending`, `_mark_dirty(emit=True)`, `collect_values()` and `prefill()`. |
| Tiling mode silently reverts to Freeform after a full HTML reload | `ReportCanvas._on_slot_load_finished` must replay `window.__lytrizeSetTilingMode(bool)` from its cached per-slot flag. |
| Live-patched KPI/slicer/chart cards stay at stale coordinates in Tiling mode | Always call `_push_live_geometry_map()` after updating tile geometry in Python so `window.__lytrizeApplyGeometryMap` updates live DOM nodes immediately. |
| `NameError: DataFrameTableModel` in dialogs | The preview model class is `DataFrameModel`, not `DataFrameTableModel`. |
| `Relationship.__init__() got an unexpected keyword argument 'from_column'` | Use exact dataclass kwargs: `Relationship(from_table=..., from_col=..., to_table=..., to_col=..., cardinality="N:1", active=True)`. |
| `Unsupported expression syntax 'List'` on `[Column Name]` | Always route expressions through `expression_engine.py::formula_to_node()` (quote-aware `[Column Name]` rewriting) and emit bare temp identifiers from macros. |
| Circular import between `polars_chart_service.py` and `polars_map_chart_service.py` | Keep shared helper imports at the bottom of `polars_map_chart_service.py` after top-level exports bind. |
| Bar/line data labels disappear on tooltip hover (ECharts 6.1.0 `#20282`) | Keep `emphasis.label.show` synced to `s.label.show` in `lytrize_adapter.js` and include label visibility flags in `structSigOf()` in `echarts_web_view.py`. |
| DuckDB 2.x table listing error (`duckdb_tables()`) | Query `information_schema.tables` instead of `duckdb_tables()` (see `plugins/duckdb.py`). |
| Unreadable Light/Dark `QToolTip` backgrounds | Remove bare `background: transparent;` on parent containers; scope QSS by class or `#objectName`. |
| `QWebEngineView` fails in headless Linux CI | Export `QT_QPA_PLATFORM=offscreen` and `QTWEBENGINE_CHROMIUM_FLAGS="--no-sandbox"`. |
| Platform-scope documentation contract test fails | Keep all docs and README focused strictly on Windows and Linux. |

## 12. AI-Assisted Development Disclosure

For transparency: Lytrize was developed at **zero paid token cost** using only free and lower-tier AI assistants alongside extensive manual debugging, bug fixing, architecture review and hands-on testing. No paid flagship models were used, and **no Claude Code or Codex** was used at any point in development. Every change is verified locally against the live checkout, tests and desktop UI before shipping.
