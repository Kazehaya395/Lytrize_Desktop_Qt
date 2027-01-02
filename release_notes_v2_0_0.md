# Lytrize Analytics Desktop v2.0.0 Release Notes

### Release Highlights

- Native desktop rebuild: moved from Streamlit + Plotly to **PySide6 (Qt 6)**, **Polars**, **DuckDB**, **FastExcel (Calamine)**, **ConnectorX** and **Apache ECharts 6**
- Five unified workspaces: **Lytrize Hub**, **Data Studio**, **Visual Lab**, **Board Canvas** and **Vault & Sync**
- Star-schema data modeling, **7 Derived / Calculated Table modes** and **LyCalc** safe AST formula engines (`LyCalc · Row` with 69 functions/aliases and `LyCalc · Measure` with 40 semantic measure functions)
- **21 Visual Lab sidebar modules** covering **24 chart, table and statistical analysis modes** and **36 color palettes**
- **Hyprland-style Tiling Window Manager** on Board Canvas with drag-to-swap, directional splits, shared-gutter resizing, **24 Quick Themes** and **7 cross-filtering slicer widgets**
- Built-in **SQLite**, **PostgreSQL** and **DuckDB 2.x** connectors, plus optional isolated cloud warehouse add-ons (**Databricks**, **Snowflake**, **BigQuery**) and Google Drive / OneDrive / SharePoint sync
- Single-file **offline interactive HTML export** (with CSP-safe inline Web Worker support on `file://`), plus A4 single-sheet **PDF** and **PNG** exports
- Hard **8 GB RAM memory budgets** enforced across DuckDB, filter caches, undo/redo checkpoints and offscreen Chromium views

---

## From Streamlit v1.2 to Native Qt 6 v2.0.0

Lytrize v2.0.0 replaces the earlier Streamlit browser wrapper and Plotly rendering stack with a native desktop architecture while keeping the same offline-first rules: no account required, no telemetry and all data stays on your machine.

- **Windows installer:** `Lytrize-Setup-2.0.0.exe` (per-user install to `%LocalAppData%\Programs\Lytrize`, no administrator privileges required)
- **Linux packages:** `lytrize-desktop_2.0.0_amd64.deb` (Debian/Ubuntu 22.04+) and `lytrize_desktop-2.0.0-1.x86_64.rpm` (Fedora 39+ / RHEL 9+)
- **Bundled SQL reader:** `connectorx` is now bundled inside prebuilt `.exe`, `.deb` and `.rpm` installers, so PostgreSQL and SQL imports work out of the box without running `pip install`

> **Windows users:** If the installer is unsigned, SmartScreen may display **"Windows protected your PC"** on first launch. Click *More info → Run anyway* after verifying the SHA-256 checksum on the Downloads page.

---

## What's New in v2.0.0

### Data Studio, Databases & Modeling

- **Local File Import (`Import`):** CSV, TSV, Parquet (`.parquet`, `.pq`) and multi-sheet Excel (`.xlsx`, `.xls` via FastExcel/Calamine with a dedicated `Excel Sheets` tab).
- **Database Table Explorer (`Database`):** Built-in read-only **SQLite**, **PostgreSQL** and **DuckDB 2.x** connectors with inline 20-row preview, **LyQL** SQL query mode and **Edit Query**.
- **Optional Cloud Data Warehouse Add-Ons:** One-click isolated driver installs for **Databricks SQL Warehouse**, **Snowflake Data Cloud** and **Google BigQuery** using Apache Arrow streaming. Inactive unless you click Install Add-On.
- **Optional Cloud File Sync:** Connect **Google Drive / Sheets** or **OneDrive / SharePoint** using encrypted local token storage (AES-256-GCM; Windows DPAPI key wrapping; POSIX `0700`/`0600` permissions).
- **Multi-Source Combining (`Unify`) & Relationships (`Edit Relationships`):** Combine local files, cloud files and database tables; configure star-schema relationships with cardinality, cross-filter direction, Date Table marking and Sort-by-Column rules.
- **Derived / Calculated Tables (`New Table` / `Edit Definition`):** 7 derivation modes with conditional aggregations, 10 table-wide macros and automatic topological refresh.
- **7-Tab Data Cleaner & Dtype Transformer:** Bounded 256 MiB Undo/Redo checkpoints, live previews, `Applied Steps` replay and CSV formula injection neutralization (`=`, `+`, `-`, `@`, `\t`, `\r`, `\n`) that still preserves real signed numbers like `-12.5`.
- **LyCalc Formula Engines (Zero `eval()`):**
  - `LyCalc · Row`: 69 whitelisted Polars-backed functions and aliases, including window and rolling functions.
  - `LyCalc · Measure`: 40 verified Semantic Metric functions including `SUMX`, `CALCULATE`, `KEEPFILTERS`, `TOTALYTD` and `SAMEPERIODLASTYEAR`, with schema-aware autocomplete and parameter calltips.

### Visual Lab (21 Sidebar Modules, 24 Analysis Modes)

- Replaced Plotly rendering with **Apache ECharts 6** and **MapLibre GL** (offline bundled Natural Earth GeoJSON boundaries; remote ArcGIS satellite imagery stays CSP-blocked unless explicitly selected).
- **21 sidebar modules covering 24 modes:** Statistical (t-test, ANOVA, Chi-Square, Mann-Whitney U, Kruskal-Wallis), Distribution, Correlation, Categorical Bar (with **Lollipop** and **Pareto** modes), Pie & Donut, Time Series, Line & Area Chart, Scatter / **Bubble**, Matrix Heatmap, Pivot Table, **Data Table**, Map Plot, Nightingale Rose, Sankey Diagram, Sunburst Chart, Calendar Heatmap, Waterfall, Funnel, **Radial Gauge**, **Pace Chart** and **Parliament / Waffle**.
- **36 curated color palettes** with centralized `expandPalette` (`Auto`, `Smooth gradient`, `Cycle`), single-row scrolling legends (`◀ 1/N ▶`), consistent **Units** (`Auto`, `None`, `K`, `M`, `B`, `T`, `%`) and **Decimals** controls and dynamic per-field tooltip labels.
- **Large Time-Series Responsiveness:** Raw unaggregated time-series charts above 4,000 points apply a 4,000-point min/max envelope so spikes and dips remain visible during interactive filtering.
- **Cleaner Settings Panels:** Removed static top-of-tab helper banners across all Visual Lab settings panels for a tighter workspace layout.

### Board Canvas & Exports

- **Hyprland-Style Tiling Window Manager (`Tiling: On / Off`):** Automatic Portrait 2-up / Landscape 3-up tiling, live drag-to-swap and directional splits (`.ly-tile-dropzone` previews), shared-gutter border resizing, `Shift+Arrow` keyboard tile swapping, cross-family rows and per-page Freeform fallback.
- **Multi-Page Dashboards:** 6-zone resizable page tabs, KPI sparkline cards, Story Cards with hover tooltips, **24 Quick Themes** (12 dark / 12 light) and **Global Undo/Redo (`Ctrl+Z` / `Ctrl+Y`)**.
- **7 Cross-Filtering Slicer Widgets:** Dropdown, Checkbox List, Horizontal Pills, Range Slider (numeric, currency or datetime), Date Range Picker, Search Box (plain text, `/regex/`, numeric expressions) and Top-N filter, with 4 scoping modes.
- **Offline HTML Export (`Export HTML`):** Single self-contained HTML file with an embedded Web Worker (`lytrize_live_filter.js`) and a CSP-safe inline Worker fallback so interactive slicing, sorting and cross-filtering work directly from `file://` in Chrome, Edge, Brave and Firefox.
- **A4 PDF & PNG Export (`Export PDF`, `Export PNG`):** Offscreen Chromium capture with print-color preservation, `10 mm` `@page` margins, `.ly-print-sheet` best-fit scaling and MapLibre/3D map settle detection.

### Vault & Sync

- **Local SQLite WAL Persistence:** Stores up to 200 recent sessions in `lytrize.db` with automatic draft recovery on next launch.
- **Portable Session Packages (`.lybackup`):** SHA-256 verified backups containing sessions and Parquet snapshots with atomic staging and UTC-normalized conflict checks.
- **Zero-Data Dashboard Blueprints (`.lytrize-blueprint.json`):** Share complete pipelines, relationships, metrics, chart recipes and layouts with zero raw data rows.
- **In-Place Dataset Refresh:** Point an existing session at a newer CSV, Parquet, Excel, cloud file or SQL table and replay all Applied Steps and Derived Tables while keeping your layout intact.

---

## Performance & Memory Guardrails (8 GB RAM Tuned)

- **DuckDB:** Auto-capped at `<= 1,024 MB` and `<= 4` threads on 8 GB hosts, with temp spill cleanup on exit.
- **Bounded Caches:** Filter mask cache capped at 4 entries / 192 MiB; Data Cleaner Undo/Redo capped at 256 MiB; `MediaAssetStore` capped at 128 entries / 128 MiB LRU.
- **WebView Pruning:** Visual Lab prunes offscreen Chromium views (at most 2 alive), saving 160 to 300 MB of renderer RAM.
- **Viewport-First Painting:** Board Canvas paints visible charts first in `12 ms` animation frames and cancels stale paint queues immediately on rapid slicer changes.

---

## Known Limitations

- **Platforms:** Windows 10/11 (x64) and Linux (amd64 / x86_64) only. macOS builds are not supported.
- **`USERELATIONSHIP` in Offline HTML:** Inactive relationship overrides run in the desktop Polars engine; exported standalone HTML evaluates active relationships only.
- **Very Large Standalone HTML Exports:** Because offline HTML embeds column data directly inside the file, tables over 250,000 rows should be pre-aggregated in Data Studio or exported to PDF/PNG.
- **Database Credentials:** Database passwords are never written to `lytrize.db` or `.lybackup` archives; you will be prompted to reconnect when refreshing a SQL-backed session after restart.

---

## Documentation

- **Website & Docs:** https://kazehaya395.github.io/lytrize_desktop_official/
- **User Guide (with 5-Minute Quickstart):** https://kazehaya395.github.io/lytrize_desktop_official/user-guide.html
- **Developer Guide & Architecture Manual:** https://kazehaya395.github.io/lytrize_desktop_official/developer-guide.html
- **Downloads & SHA-256 Checksums:** https://kazehaya395.github.io/lytrize_desktop_official/downloads.html

---

## Release Artifacts

| Platform | Artifact |
| :--- | :--- |
| Windows 10/11 (x64) | `Lytrize-Setup-2.0.0.exe` |
| Debian / Ubuntu (amd64) | `lytrize-desktop_2.0.0_amd64.deb` |
| Fedora / RHEL (x86_64) | `lytrize_desktop-2.0.0-1.x86_64.rpm` |
