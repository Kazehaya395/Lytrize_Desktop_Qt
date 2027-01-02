# Lytrize User Guide (v2.0.0)

Lytrize is an **offline-first desktop Business Intelligence (BI) application** for Windows and Linux, built with PySide6, Polars, DuckDB, ConnectorX, Apache ECharts 6 and MapLibre GL. All datasets, models, dashboards and sessions stay locally on your machine with no mandatory cloud server.

## Quickstart: Your First Dashboard in 5 Minutes

Follow these exact steps to go from a raw CSV, Excel or Parquet file to an interactive offline dashboard:

1. **Open Data Studio & click `Import`:** Pick any `.csv`, `.tsv`, `.parquet` or `.xlsx` file from your computer. If you import an Excel workbook with multiple tabs, switch sheets anytime in the `Excel Sheets` tab.
2. **Check `Column Classification`:** Verify that numbers are classified as `Numeric`, dates as `Datetime` and categories as `Categorical`. If a numeric or date column loaded as text, open the `Dtype Transformer` tab to convert it.
3. **Clean or add formulas (optional):** Use the `Data Cleaner` tab for nulls, duplicates, text trimming or outlier handling, `Column Manager` for `LyCalc · Row` calculated columns and `Metrics` for `LyCalc · Measure` KPIs. Every change is logged in `Applied Steps` with undo/redo.
4. **Click `Go to Analysis →` (Visual Lab):** Choose any of the **21 sidebar modules** (covering **24 chart, table and statistical modes**), assign your X/Y or category fields and click `Generate`. Adjust colors, units, decimals or tooltip labels in the right-hand tabs.
5. **Click `Proceed to Dashboard →` (Board Canvas):** Your visual lands directly on a tiled dashboard page. Add more visuals, insert KPI cards or slicers (Dropdown, Checkbox List, Horizontal Pills, Range Slider, Date Range, Search or Top-N) and pick any of the **24 Quick Themes**.
6. **Save & share:** Click `Save Session` to store your work locally in `lytrize.db`, or click `Export HTML`, `Export PDF` or `Export PNG` to share a standalone file with colleagues.

> **What to Expect (Transparency Notes):**
> - **Platforms:** Native installers target **Windows 10/11 (x64)** and **Linux (amd64 / x86_64)** only. macOS is not supported.
> - **100% Local by Default:** Core BI, SQLite WAL sessions, Parquet snapshots and offline Natural Earth maps require zero internet connection and send zero telemetry. Cloud file sync (Google Drive, OneDrive/SharePoint) and cloud warehouse add-ons (Databricks, Snowflake, BigQuery) stay inactive unless you explicitly connect or install them.
> - **Large Time Series (`> 4,000` points):** Raw unaggregated time-series charts apply a 4,000-point min/max envelope so spikes and dips remain visible while keeping interactive filtering responsive on 8 GB RAM laptops.
> - **Offline HTML Exports on `file://`:** Exported `.html` dashboards work directly from local disk (`file://`) in Chrome, Edge, Brave and Firefox using a CSP-safe inline Web Worker fallback.

## 1. Workspaces & Navigation

Lytrize is organized into five core workspaces accessible from the left navigation rail:

1. **Lytrize Hub:** Home dashboard showing saved sessions, workspace statistics, quick-resume drafts and session open, rename and delete actions.
2. **Data Studio:** Import local files, databases (via Table Explorer or **LyQL**) or cloud files; combine tables into star-schema relationship models; create **Derived / Calculated Tables** (7 modes); inspect **Descriptive Overview**; clean data across 7 tabs; transform dtypes; author **LyCalc · Row** calculated columns and **LyCalc · Measure** semantic metrics with live schema-aware autocomplete; and audit or replay Applied Steps.
3. **Visual Lab:** Explore data across **24 chart, table and statistical analysis types** (21 sidebar modules including Bubble, Lollipop, Pareto, Pace, Parliament/Waffle, Data Table, Pivot Table, Map Plot and Radial Gauge) with live preview, **36 curated color palettes** (`Auto`, `Smooth gradient`, `Cycle`), dynamic per-field tooltip labels and full layout and typography customization.
4. **Board Canvas:** Assemble multi-page interactive dashboards with a **Hyprland-style Tiling Window Manager** (or toggle per-page Freeform mode), charts, Data Tables, KPI sparkline cards, Story Cards, slicers, cross-filtering, resizable 6-zone page tabs, Global Undo/Redo (`Ctrl+Z` / `Ctrl+Y`) and one-click HTML, A4 PDF and PNG exports.
5. **Vault & Sync:** Export and restore portable Session Packages (`.lybackup` and legacy `.json`), share zero-data **Dashboard Blueprints** (`.lytrize-blueprint.json`), refresh a saved session with a newer dataset while replaying Applied Steps and topological Derived Tables and inspect local SQLite database storage.

## 2. Importing & Combining Data (Data Studio)

### 2.1 Single-File Import (`Import`)
- Supported formats: **CSV**, **TSV**, **Parquet** (`.parquet`, `.pq`) and **Excel** (`.xlsx`, `.xls` with sheet picker and dedicated **Excel Sheets** tab).
- Non-UTF-8 CSV encodings are automatically detected and cached per file (`path`, `size`, `mtime`) to avoid repeated scans.
- Currency-formatted text columns (e.g., `$1,250.50`, `€99.00`, `₹12,000`) are automatically recognized by LyCalc, metric and slicer engines.
- Exporting cleaned data to CSV automatically neutralizes spreadsheet formula injection prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`, `\n`) while preserving real signed numbers (such as `-12.5`) so exported files open safely in external spreadsheet tools.

### 2.2 Database Import, Table Explorer & LyQL (`Database`)
- **Built-in Connectors:** Lytrize ships with ready-to-use **SQLite** (read-only `mode=ro`, `PRAGMA query_only = ON`), **PostgreSQL** (`plugins/postgres.py`) and **DuckDB** (`plugins/duckdb.py`, compatible with DuckDB 2.x) connectors.
- **Cloud Data Warehouse Add-Ons:** Connect to **Databricks SQL Warehouse**, **Snowflake Data Cloud** and **Google BigQuery** via one-click isolated driver add-ons (Apache Arrow streaming). See the dedicated [Cloud Data Warehouse User Guide](CLOUD_WAREHOUSE_USER_GUIDE.md) for step-by-step setup, authentication, network policies and troubleshooting.
- **Bundled ConnectorX:** Prebuilt Windows (`.exe`) and Linux (`.deb`, `.rpm`) installers bundle `connectorx` directly, so PostgreSQL and standard SQL connections work immediately without manual installation. ADBC drivers are also supported as an optional reader.
- **GUI Table Explorer (`Browse tables`), Inline Preview & `Edit Query`:** Enter your connection fields (or paste a connection URI) and click **Browse tables** to list available catalogs/databases, schemas, tables and views in a single session with full 3-part qualification. Filter by name, click **Copy name** or **Query in LyQL**, inspect the first 20 rows inline via **Preview (20 rows)**, adjust **Row limit** (`500,000` default, `0` = no limit) and reopen the active query later via **Edit Query** in Data Studio.
- **LyQL Query Mode:** Switch from table selection to **LyQL** mode to write custom read-only `SELECT` / `WITH` queries against your database before importing the result into Data Studio.
- **Zero-Table `Test connection`:** Click **Test connection** even before picking a table to run a lightweight `SELECT 1` connectivity check. When a table or LyQL query is specified, `Test connection` validates the query with `LIMIT 1`.
- **Security & Privacy:** Database passwords are never stored in `lytrize.db` or Session Packages, and credentials are always redacted from logs and error banners. Additional engines (MySQL, MariaDB, SQL Server and custom sources) can be added as drop-in `.py` plugins (see [Writing Database Connector Plugins](WRITING_DATABASE_PLUGINS.md)).

### 2.3 Connecting to Cloud Data Warehouses (Databricks, Snowflake & BigQuery)

Lytrize ships **Databricks SQL Warehouse**, **Snowflake Data Cloud** and **Google BigQuery** as one-click isolated driver add-ons (official Apache-2.0 Python drivers with Apache Arrow streaming). Drivers install into Lytrize's local `addons/<warehouse>/` folder with zero OS keyring dependency and no changes to your system Python.

#### Shared Setup Workflow
1. Open **Data Studio -> Database**, select your warehouse in the **Connector** dropdown and click **Install Add-On** if prompted (`~65 to 90 MB`, one-time install).
2. Fill in the connection fields below, click **Save** to store an encrypted local profile and click **Test connection**.
3. Click **Browse tables** to discover accessible catalogs/databases, schemas, tables and views in a single session (full 3-part names). Select a table, click **Preview (20 rows)** to inspect columns, set **Row limit** (`500,000` default, `0` = full table) and click **Load into Lytrize**.
4. To refresh a warehouse-backed dashboard later without losing charts, slicers or layout, open **Vault & Sync -> Update Session Dataset**, click **Choose Database Table...** -> **Load into Lytrize** (validates schema) and then click **Update & Refresh Dashboard**.

#### Databricks SQL Warehouse
1. **Gather details in Databricks:** Open **SQL Warehouses -> your warehouse -> Connection details** and copy **Server hostname** (`dbc-....cloud.databricks.com`) and **HTTP path** (`/sql/1.0/warehouses/...`). Generate a **Personal Access Token (PAT)** under **Profile -> Settings -> Developer -> Access tokens -> Manage -> Generate new token** (`dapi...`).
2. **Configure in Lytrize:** Select **`Databricks SQL Warehouse`** and fill in:
   - **Server Hostname** *(required)*: Hostname from Connection details (`https://` is stripped automatically).
   - **Password / Token** *(required)*: Your PAT (`dapi...`).
   - **HTTP Path** *(required)*: `/sql/1.0/warehouses/...`.
   - **Catalog** & **Schema** *(optional)*: Leave blank to browse all accessible Unity Catalog objects.
3. **Tips:** Stopped Classic/Pro SQL Warehouses can take 30 to 120 seconds to warm up on first connect. In custom **LyQL** queries, wrap Databricks identifiers in backticks (`` `catalog`.`schema`.`table` ``).

#### Snowflake Data Cloud
1. **Gather details in Snowsight:** Open **bottom-left profile menu -> Account -> View account details**. Copy the full **Account identifier** (`ORGNAME-ACCOUNTNAME`, or the full `.snowflakecomputing.com` URL; do not enter only the short account name) and the exact **Login name** (often your uppercase email on trial accounts, not your display name). Note your **Warehouse** (for example `COMPUTE_WH`) and **Role**.
2. **Choose your authentication method:**
   - **Standard Snowflake password:** Enter **Login name** and **Password**; leave **Auth mode** blank.
   - **Corporate SAML 2.0 SSO (Okta / Entra ID / ADFS):** Enter **Login name** and leave **Password** blank (auto-uses `externalbrowser`).
   - **Personal or Trial account ("Sign in with Google / Microsoft"):** Browser SSO is not enabled on personal accounts. Generate a **Programmatic Access Token (PAT)** under **Settings -> Authentication -> Programmatic access tokens**, paste the PAT into **Password** and activate a network policy in a Snowsight SQL worksheet (select all lines with `Ctrl+A` and click **Run All**):
     ```sql
     USE ROLE ACCOUNTADMIN;
     CREATE NETWORK POLICY IF NOT EXISTS allow_dev ALLOWED_IP_LIST = ('0.0.0.0/0');
     ALTER ACCOUNT SET NETWORK_POLICY = allow_dev;
     ```
     *(For production accounts, replace `'0.0.0.0/0'` with your specific static IP or corporate CIDR range.)*
3. **Configure in Lytrize:** Select **`Snowflake Data Cloud`**, enter **Account identifier**, **Login name**, **Password** (or PAT) and **Warehouse** (plus optional **Database**, **Schema** and **Role**), then click **Save** -> **Test connection** -> **Browse tables**.

#### Google BigQuery
1. **Choose your authentication method in Google Cloud:**
   - **Service Account JSON key (recommended, no CLI required):** In **Google Cloud Console -> IAM & Admin -> Service Accounts**, create a service account, grant both **BigQuery Data Viewer** (`roles/bigquery.dataViewer`) and **BigQuery Job User** (`roles/bigquery.jobUser`), then open the **Keys** tab -> **Add key -> Create new key -> JSON** and save the `.json` file locally.
   - **`gcloud` Application Default Credentials (no key file):** Run `gcloud auth application-default login` and `gcloud auth application-default set-quota-project <your-project-id>` in a terminal, then leave **Service Account JSON** blank in Lytrize.
2. **Configure in Lytrize:** Select **`Google BigQuery`** and fill in:
   - **Project ID** *(recommended)*: Your GCP Project ID (auto-read from the JSON key if omitted).
   - **Service Account JSON** *(optional if using `gcloud` ADC)*: Click **Browse...** and pick your downloaded `.json` key file.
   - **Dataset** & **Location** *(optional)*: Leave blank to browse all datasets via BigQuery's free metadata API (0 bytes billed) and auto-detect dataset location.
3. **Tips:** In custom **LyQL** queries, wrap hyphenated GCP Project IDs in backticks (for example `` SELECT * FROM `my-gcp-project.my_dataset.my_table` LIMIT 1000 ``).

For detailed URI templates and full error-code troubleshooting, see the [Cloud Data Warehouse User Guide](CLOUD_WAREHOUSE_USER_GUIDE.md).

### 2.4 Cloud File Connectors (Google Drive, OneDrive, SharePoint)
- Sign in via local loopback OAuth 2.0 + PKCE (Google Drive) or MSAL (OneDrive and SharePoint). Tokens are encrypted locally on disk (Windows DPAPI or owner-only POSIX key).
- Use **Sync Now** to pull the latest version of a linked cloud file without wiping your charts, slicers or data model.
- **Auto-Sync** is strictly opt-in per live session and never polls automatically when restoring an old session.

### 2.5 Combining Tables & Data Modeling (`Unify` / `Edit Relationships`)
- Combine tables from **Local Files** (CSV, Parquet, Excel), **Cloud Files** (Google Drive, OneDrive, SharePoint) and **Database** sources (SQLite, DuckDB, PostgreSQL, Databricks, Snowflake, BigQuery) using **Append Rows (Union)**, **Merge Columns (Join)** or a **Relationship Model** (star or snowflake schema).
- Define relationships specifying **From Table / Column**, **To Table / Column**, **Cardinality** (`many_to_one`, `one_to_one`, `one_to_many`, `many_to_many`), **Cross-Filter Direction** (`single` or `both`) and **Active / Inactive** status.
- Mark a **Calendar / Date Table** and assign **Sort-by-Column** rules (e.g., sort `MonthName` by `MonthNum`) so slicers and chart axes follow logical order rather than alphabetical order.
- Switch the active table in the **Inspect / Clean Table** dropdown to clean or add columns to any table in the model; changes propagate automatically to relationships, metrics and dashboards.

### 2.6 Creating Derived / Calculated Tables (`New Table` / `Edit Definition`)
Create new in-model tables directly from existing loaded tables without exporting or re-importing files:

- **Launch:** Click **New Table** in Data Studio's toolbar. Once a derived table is created, select it in the table dropdown and click **Edit Definition** at any time to modify its recipe and rebuild it in place.
- **7 Derivation Modes:**
  1. **Summarize / Group By (`summarize`):** Group by one or more key columns, optionally pre-filter rows, compute standard aggregations (`sum`, `avg`/`mean`, `median`, `min`, `max`, `stddev`, `count`, `count_distinct`, `first`, `last`) and **conditional aggregations** (`count_if`, `pct_if`, `sum_if`, `avg_if`), then add chained post-aggregation LyCalc formulas with 10 table-wide macros (`MIN_MAX_SCALE`, `PCT_OF_TOTAL`, `COL_MIN`, `COL_MAX`, `COL_AVG`, `COL_SUM`, `COL_MEDIAN`, `RANK`, `RANK_DESC`, `RANK_ASC`).
  2. **Distinct / Dimension (`distinct`):** Extract deduplicated lookup or dimension tables (e.g., unique `City` or `Customer` master tables) with optional pre-filters.
  3. **Filter & Select Columns (`filter_project`):** Build a filtered subset table with chosen columns and optional post-filter LyCalc · Row columns.
  4. **Join / Merge (`join`):** Combine two model tables (`left`, `inner`, `full`/`outer`, `semi`, `anti` joins) into a single materialized table.
  5. **Union / Append (`union`):** Vertically stack two or more model tables (`diagonal_relaxed` schema alignment with optional source-table tag column).
  6. **Calendar / Date Table (`calendar`):** Generate a complete contiguous date spine from a date range or an existing date column's min/max bounds, automatically adding `Date`, `Year`, `Quarter`, `QuarterNum`, `Month`, `MonthNum`, `MonthShort`, `YearMonth`, `Week`, `DayOfWeek`, `DayNum` and `IsWeekend`.
  7. **SQL Query (`sql`, LyQL):** Write read-only `SELECT` / `WITH` SQL queries against any loaded model tables (write and DDL statements are strictly blocked).
- **Searchable Unique-Values Filter Picker (`Pick...`):** In every filter row, click **`Pick...`** next to the Value box to open a searchable multi-select checklist of unique values from that column (with **Select All**, **Clear** and live match counter). Selecting multiple values automatically formats a comma-separated list and upgrades `==`/`!=` to `in`/`not_in`.
- **Auto-Link to Source Table & Automatic Topological Refresh:** Enable **Auto-link to source table** to automatically create an active `N:1` relationship between the source table and the new derived table so Board Canvas slicers cross-filter both directly. Whenever upstream source data is refreshed (via **Sync Now** or **Update Session Dataset**), all derived tables rebuild automatically in topological dependency order.
- See **[Formula & Metrics Guide](FORMULA_AND_METRICS_GUIDE.md)** for complete LyCalc syntax, all 69 row functions, all 10 table-wide macros and a step-by-step **EU Energy Insights Scorecard Table** walkthrough.

## 3. Data Studio Tools & Complete Data Cleaner Reference

Below the live data preview table in Data Studio, seven specialized tabs (plus an **Excel Sheets** tab when an `.xlsx`/`.xls` workbook is loaded) provide full data preparation:

### 3.1 Column Classification
- Review and override detected semantic roles (**Numeric**, **Categorical**, **Datetime**, **Geographic**, **ID / Key**) to guide chart defaults, slicers and aggregations.

### 3.2 Descriptive Overview
- Dedicated statistical profile tab inside Data Studio. Displays row counts, missingness, quartiles, mean, standard deviation, min/max and distribution snapshots across all columns right alongside cleaning and typing.

### 3.3 Column Manager (`LyCalc · Row`)
- **Add Column (LyCalc · Row Formula Mode):**
  - Write safe Polars-backed **LyCalc · Row** expressions across **69 whitelisted functions and aliases**, including arithmetic, logic (`=`, `<>`, `&&`, `||`, infix `AND`/`OR`/`NOT`), `IF` (2-arg or 3-arg), `IFERROR`, `DIVIDE`, `RELATED(Customers.Region)`, text/date functions, column-wide aggregates (`SUM`, `AVG`/`MEAN`/`AVERAGE`, `MEDIAN`, `STD`, `COUNT`, 1-arg `MIN`/`MAX`) and window/rolling functions (`MOVING_AVG`, `MOVING_SUM`, `ROLLING_MIN/MAX/STD`, `LAG`, `LEAD`, `CUMSUM/MAX/MIN`, `DIFF_PREV`, `PCT_CHANGE`, `RANK`, `DENSE_RANK`, `ROW_NUMBER`, with optional `group_col`).
  - Supports bare names, `[Column Name]` brackets and backticks `` `Column Name` `` for columns with spaces or special characters.
  - **Live Autocomplete & Calltip:** As you type, an in-window schema overlay suggests functions, columns and categorical literal values (e.g., `city = amster` -> `"Amsterdam"`), accompanied by a live parameter calltip and debounced syntax validation pill.
- **Guided Builders:** Create conditional rules (`IF / ELSE`), `SWITCH` mappings, numeric binning/bucketing, date difference calculations (vs. Today or another date column) and window/grouped calculations without writing formulas by hand.
- **Remove Column:** Safely drop unused columns with an upfront impact check showing affected metrics or relationships.
- **Rename Column:** Rename any column with a dedicated **Preview** button that displays renamed sample rows and reports impacted semantic metrics and relationships before applying. Applying a rename automatically propagates to relationships, sort-by rules and date table bindings.

### 3.4 Metrics Studio (`LyCalc · Measure`)
- Create dynamic, filter-context-aware **Semantic Metric Measures** using **LyCalc · Measure** (40 verified Insert Functions: `SUM`, `AVG`/`MEAN`, `COUNT_DISTINCT`, `SUM_IF`/`COUNT_IF`/`AVG_IF`, `SUMX`/`AVERAGEX`/`MINX`/`MAXX`, `CALCULATE`, `KEEPFILTERS`, `ALL`, `ALLSELECTED`, `USERELATIONSHIP`, `IFERROR`, row-condition `IF(row_cond, agg_then[, agg_else])` and Time Intelligence: `TOTALYTD`, `TOTALQTD`, `TOTALMTD`, `SAMEPERIODLASTYEAR`, `PREVIOUS_YEAR`, `PREVIOUSQUARTER`, `PREVIOUSMONTH`, `MOVING_AVG`/`ROLLING_AVG`, `MOVING_SUM`/`ROLLING_SUM`).
- Configure **Folders**, **Metric Polarity** (`higher_better`, `lower_better`, `neutral` for accurate KPI delta coloring) and display formatting (`auto`, `number`, `currency`, `percent`, compact units `K`/`M`/`B`/`T`, decimals).
- Includes live preview with a **Clear Preview** button, a resizable editor/preview splitter, full breakdown error surfacing and **Portable Metric Packs** (`.json`) export/import.

### 3.5 Data Cleaner (All 7 Tabs)
Every Data Cleaner operation previews its exact impact before applying, records a reversible step in **Applied Steps** and propagates updates cleanly to the active table, relationships, calculations and dashboards.

| Tab | Capabilities & Operations |
| :--- | :--- |
| **1. Text Clean** | Trim leading/trailing whitespace, collapse internal spaces, case conversion (UPPER, lower, Title, Sentence), strip punctuation/digits/non-ASCII/HTML tags, standardize missing tokens (`N/A`, `null`, `-`, `""` -> true `null`) and live changed-row preview. |
| **2. Find & Replace** | Literal or regex find-and-replace across a selected column with case-sensitivity toggle, whole-cell vs. substring matching and match-count preview. |
| **3. Validate** | Rule-based validation (email, URL, phone, numeric range, regex pattern, allowed values, not-null). Actions: flag invalid rows into a new boolean column, replace invalid values with `null` or filter/drop invalid rows. |
| **4. String Ops** | Split column by delimiter into multiple columns, extract regex capture group, concatenate/merge columns with separator, pad/truncate and prefix/suffix insertion. |
| **5. Numeric Clean** | Round (`0-10` decimals), clamp/clip to `[min, max]` (preserving `±inf`/`NaN` safely without silent corruption), outlier handling (IQR median/mean replacement, Z-score capping), replace `NaN`/`±inf` with `null`/zero/median/mean, scale/normalize and full-column quality counts (`null`, `NaN`, `±inf`). |
| **6. Profile** | Dataset-wide overview (rows, columns, exact duplicate count) and per-column quality profile (valid %, null count, distinct count, min/max/mean/median/std, distribution histogram). Supports **Fast Sample (20,000 rows)** or **Entire Dataset** scope. |
| **7. Duplicates & Rows** | Detect and remove exact duplicate rows or subset-key duplicates (keep first, keep last or drop all duplicates), filter rows by condition, drop all-null rows and slice/sample rows. |

### 3.6 Dtype Transformer
- Convert columns between `int64`, `float64`, `utf8` (`object`/`string`), `bool`, `category`, `date`, `datetime`, `time` (including extracting time-of-day from Excel `1899-12-31 HH:MM:SS` datetimes) and `timedelta64[ns]`.
- `int64` casting attempts direct 64-bit integer conversion first (preserving integers above $2^{53}$) before falling back to float-to-int parsing.
- Live conversion preview shows success rate (%) and sample failing values before committing.

### 3.7 Applied Steps & Global Undo / Redo
- Every cleaning, classification, rename, dtype and calculated-column action across all tables in a Relationship Model is logged in a single unified timeline.
- **Global Undo / Redo (`Ctrl+Z`, `Ctrl+Y` / `Ctrl+Shift+Z`, mouse Back/Forward):** Context-aware shortcuts route automatically to (1) any focused text or LyCalc formula editor, (2) **Board Canvas** (`BoardHistory`) when editing dashboards or (3) **Data Studio** (`Applied Steps` checkpoints bounded to 5 steps and 256 MiB RAM).
- **Sync Verification (`Apply Sync`):** After refreshing a dataset, Lytrize detects steps whose target column drifted back to raw types or classifications and lets you re-apply them cleanly.
- **Export / Import Recipe (`<dataset>_recipe.json`):** Saves steps in a versioned `lytrize_recipe_v1` envelope (backward-compatible with legacy JSON step arrays) for deterministic multi-table replay on new datasets.
- **Toggle / Delete / Replay:** Enable, disable or delete any step to replay the pipeline cleanly from the original dataset. If deleting a step breaks a downstream dependency, the pipeline automatically rolls back instead of leaving inconsistent state.

## 4. Visual Lab (24 Analysis Types & Styling)

### 4.1 Available Analysis Types (24 across 21 Sidebar Modules)
1. **Statistical** (t-test, ANOVA, Chi-Square, Mann-Whitney, Kruskal-Wallis)
2. **Distribution** (histogram, KDE, box and violin plots)
3. **Correlation** (correlation matrix and scatter pair)
4. **Categorical Bar** (vertical/horizontal, grouped, stacked, dual-axis line overlay, Top-N with `Other` bucket, persistent hover data labels, plus **Lollipop** and **Pareto** modes)
5. **Pie & Donut** (with independent center total font and style controls)
6. **Time Series** (temporal aggregation by day/week/month/quarter/year, rolling window and dual-axis)
7. **Line & Area Chart** (multi-series, smooth, stacked area, dual-axis and automatic Top-N truncation disclosure)
8. **Scatter / Bubble** (standard scatter, **Bubble** size encoding, color hue and trendline)
9. **Matrix Heatmap**
10. **Pivot Table** (interactive sortable pivot/cross-tab table with conditional formatting and compact units)
11. **Data Table** (flat multi-column scorecard or executive table displaying raw or derived table columns directly, preserving text, numeric and emoji/badge columns verbatim with sort-by column, row cap, units/decimals formatting and full Board Canvas and HTML export support)
12. **Map Plot** (Choropleth, GeoJSON, Point/Bubble, Heatmap, 3D Extruded and 3D Globe via MapLibre GL and ECharts)
13. **Nightingale Rose**
14. **Sankey Diagram** (up to 4 stages)
15. **Sunburst Chart**
16. **Calendar Heatmap** (daily activity patterns across calendar grids with clean month-label clearance)
17. **Waterfall** (increase, decrease and total steps)
18. **Funnel** (stage conversion with clean inline tooltips, including single-segment funnels)
19. **Radial Gauge** (KPI progress and target dial with `progress`, `zones` and `speedometer` styles, configurable arc sweep `180°` to `300°`, optional target marker, needle pointer and full offline HTML live-filter parity)
20. **Pace Chart** (KPI progress against goal and expected pace benchmark)
21. **Parliament / Waffle** (proportional hemicycle seat chart and dot waffle grid)

*(Counting the dedicated **Bubble**, **Lollipop** and **Pareto** chart modes alongside the 21 sidebar modules gives 24 distinct chart, table and statistical analysis types.)*

### 4.2 Color Palettes (36 Curated Presets & Palette Expansion)
- Choose from **36 curated color palettes** with live color-swatch previews inside **Layout Options**, including **Dual-Axis High-Contrast pairs** (Blue & Amber, Indigo & Emerald, Teal & Coral, Navy & Gold, Crimson & Cyan), **Colorblind-Safe** palettes (Okabe-Ito, Paul Tol Bright, IBM Colorblind, Viridis) and **Executive / Editorial** themes.
- When a chart has more categories than swatch stops in a palette, centralized `expandPalette` lets you choose **Auto**, **Smooth gradient** or **Cycle** so every series stays visually distinct.

### 4.3 Legends, Formatting & Dynamic Tooltips
- **Single-Row Scrolling Legends:** Horizontal legends stay on one clean row with arrow pagers (`◀ 1/N ▶`) rather than wrapping across multiple lines and crushing the plot area.
- **Units & Decimals Parity:** Visual Lab analysis types expose consistent **Units** (`Auto`, `None`, `K`, `M`, `B`, `T`, `%`) and **Decimals** controls.
- **Dynamic Per-Field Tooltip Labels:** Under **Typography Options**, the **Tooltip text** section dynamically generates one input box per active chart field. Table prefixes (`TableName.Column`) are stripped cleanly by default, and edits debounce at 450 ms without losing cursor focus.
- **Persistent Hover Data Labels:** When data labels are turned on for bar or line charts (including dual-axis overlays), hovering a data point keeps its value label visible alongside the interactive tooltip.

## 5. Board Canvas (Hyprland-Style Tiling Window Manager & Exports)

### 5.1 Hyprland-Style Tiling Window Manager (`Tiling: On / Off`)
Board Canvas ships with an interactive, **Hyprland-inspired Tiling Window Manager** enabled by default on every new page so you never have to manually nudge cards into alignment:

- **Per-Page Mode Toggle (`Tiling: On` / `Tiling: Off`):** Toggle tiling independently on each dashboard page from the top toolbar. New pages start in **Tiling** mode; duplicating a page preserves its `layout_mode`; legacy saved `.lyt` sessions open in **Freeform** mode so existing manual layouts are never disturbed.
- **Orientation-Aware Auto-Tiling:**
  - **Landscape (`1120 px` reference width):** Automatically tiles charts up to **3 per row** (`[3]`, `[3,1]`, `[3,2]`, `[3,3]`) with tight `8 px` gutters so wide screens fill cleanly without wasted margins.
  - **Portrait (`790 px` reference width):** Automatically tiles charts up to **2 per row** for comfortable reading and A4 printing.
  - **Compact KPI & Slicer Auto-Fit:** Sparse KPI cards and all 7 slicer widget types automatically size to compact content-fit strips rather than stretching awkwardly across the full canvas width, and re-pack smoothly when switching between Portrait and Landscape.
- **Cross-Family Rows:** Title cards, KPI cards, Slicers, Story Cards and Charts can live on the **same row**. Place compact KPIs or slicers beside your Title card and the Title card automatically flexes to share the remaining row width.
- **Live Drag-to-Swap & Directional Splitting:** Drag any tile over another tile to see a live `.ly-tile-dropzone` ghost preview with smooth `160 ms` reflow transitions:
  - Drop near the **center** of a tile to **swap** positions.
  - Drop near the **left or right edge** to **insert** into that row and rebalance sibling widths.
  - Drop near the **top or bottom edge** to split off a **new row** above or below.
- **Shared-Gutter Border Resizing:** Dragging a tile's horizontal edge smoothly resizes the shared gutter between neighboring tiles on the same row; dragging a bottom edge resizes the coupled row height together and automatically refits every ECharts instance once the transition settles.
- **Keyboard Tile Focus & Swapping:** Click the canvas and press **Arrow keys** to move focus between tiles; press **`Shift+Arrow`** (or **`Alt+Arrow`**) to swap the focused tile with its neighbor in that direction.
- **`Tidy Layout`:** Click **Tidy Layout** at any time to clear any ad-hoc floating arrangement and re-pack every card on the active page into a balanced tiled grid. Every tiling rearrangement commits atomically to `BoardHistory`, so **`Ctrl+Z`** undoes the entire layout move in one step.

### 5.2 Multi-Page Dashboards & 6-Zone Resizable Tabs
- Add, rename, duplicate, reorder or delete dashboard pages. Blank-space page names are supported for image-only or icon tabs.
- Position the page tab bar in any of **6 zones**: `Top Left`, `Top Center`, `Top Right`, `Bottom Left`, `Bottom Center`, `Bottom Right`.
- Customize tab **Width**, **Height**, **Horizontal & Vertical Alignment**, **Typography**, **Active Fill**, **Transparent button background** and per-page **Image / Animated GIF** backgrounds. Active tab text automatically adapts for dark/light contrast on light pastel or translucent surfaces. Set a per-page **Canvas Image** directly below **Canvas Colours** in the sidebar.
- Toggle **Show Title Card** independently per page; in Tiling mode, hiding or showing the Title card automatically re-tiles the remaining cards.

### 5.3 KPI Cards, Story Cards & Slicers
- **KPI Cards:** Bind to any column aggregation or LyCalc · Measure; add optional trend sparklines (line, area, column) with high/low/last markers and polarity-aware delta indicators. Floating-point `NaN` values are excluded cleanly from KPI aggregates.
- **Story / Visual Cards:** Rich narrative callouts with custom typography, background styling, optional embedded images (PNG, JPEG, GIF, WebP and BMP; SVG is blocked for security) and interactive **Hover Tooltips** (long text or visual chart popovers with custom **Trigger label**, **Transparent label BG** and **Card shadow** toggles; editing a card opens directly on its active tab).
- **Slicers:**
  - Widgets (7 types): **Dropdown** (single or multi-select), **Checkbox List**, **Horizontal Pills** (click-to-toggle button bar), **Range Slider** (numeric, currency or datetime with editable end boxes), **Date Range Picker**, **Search Box** (supports plain text, `/regex/` and `>100` numeric comparisons) and **Top-N** filter. Enter a single space in **Card title** to hide the slicer title bar completely so controls fill the full card.
  - Scopes: **Report-wide** (all pages), **Page-only**, **Selected Charts** or **Column-scoped**.
  - **Cross-Filtering:** Click any bar, slice, time point, waterfall step, funnel stage, rose wedge, calendar day, Sankey node/edge or map region to cross-filter the dashboard; click the pill badge (`✕ Filter: ...`) to clear.

### 5.4 Responsive Multi-Column Cards & Container Queries
- **Progressive Chart Adaptation:** Narrow or short chart cards automatically switch to compact arrow-pager legends (`◀ 1/N ▶`), hide redundant axis titles on tight cards, compress bar gaps (`28%` -> `8%`), scale donut rings proportionally and prioritize **Min, Max, First and Last** data labels.
- **Dynamic X-Axis Auto-Tilt:** Squeezed category and numeric X-axes progressively tilt to `30°`, `45°` or `60°` before falling back to tick skipping.
- **Container-Responsive KPI & Slicer Cards:** Narrow or short KPI cards automatically tighten padding and hide sparklines below `70 px` height so the primary figure and delta never clip; short slicers (`<58 px`) collapse into a single horizontal filter bar without phantom scrollbars.

### 5.5 Exporting Dashboards (HTML, A4 PDF, PNG)
- **Interactive HTML Export:** Produces a single self-contained offline HTML file powered by an embedded Web Worker (`lytrize_live_filter.js`). Recipients can switch pages, drag numeric, currency or date sliders, pick date ranges, use search and Top-N slicers, click charts to cross-filter, sort tables and evaluate Semantic Metrics with **zero internet connection or installation**.
- **A4 Single-Sheet Best-Fit PDF & PNG Export:** Uses offscreen Chromium rendering (`OffscreenPdfExporter` / `OffscreenPngExporter`) with print-color preservation (`-webkit-print-color-adjust: exact`), `10 mm` `@page` margins, `.ly-print-sheet` single-sheet scaling, MapLibre/3D map settle detection and a synchronous pre-print rebuild/resize pass (`beforeprint` + `PRE_PRINT_REVEAL_JS`) so every chart across all pages `1..N` renders crisp and unclipped.

## 6. Sessions, Auto-Resume & Vault & Sync

- **Auto-Draft Recovery:** Unsaved dashboard layouts, charts, KPIs, slicers, pages, pipelines and data models are automatically checkpointed to SQLite and offered for one-click restore on next launch.
- **Saved Sessions:** Store up to 200 recent sessions in Lytrize Hub (`lytrize.db` in SQLite WAL mode with 30-second busy timeout). Renaming or deleting a session targets only its unique session ID, so duplicate-named sessions are never affected.
- **Vault & Sync, Session Packages:** Export all sessions and Parquet snapshots to a portable `.lybackup` package (SHA-256 verified and atomically staged before database commit) and restore on another machine. Conflicts are resolved by comparing UTC-normalized `updated_at` timestamps without timezone errors.
- **Vault & Sync, Dashboard Blueprints (No Data):** Export a lightweight `.lytrize-blueprint.json` (written atomically with `fsync`) containing Applied Steps, column classifications, relationships, semantic metrics, chart recipes and board layout with zero raw data rows, then apply it to any matching dataset in one click.
- **Vault & Sync, Update Session Dataset:** Point any saved session at a newer CSV, Parquet, Excel or SQL table and automatically replay its saved Applied Steps pipeline and topological Derived Table recipes with schema-drift warnings.

## 7. Performance Tips for 8 GB RAM Laptops

Lytrize v2.0.0 is engineered to stay responsive on 8 GB RAM laptops:
- **Viewport-First Multi-Chart Painting:** On dense multi-chart dashboards, Board Canvas paints visible charts first in `12 ms` animation frames and cancels stale paint queues immediately when slicers change rapidly.
- **Bounded Caches & Media Pool:** DuckDB automatically caps memory to `<= 1,024 MB` on <=8 GB hosts; filter mask caches cap at 4 entries / 192 MiB; Data Cleaner Undo/Redo checkpoints cap at 256 MiB; `MediaAssetStore` caps at 128 entries / 128 MiB LRU; and `ReportCanvas` keeps at most 3 live page WebView slots in memory.
- **Visual Lab WebView Pruning:** Off-screen Chromium chart views in Visual Lab are pruned automatically (at most 2 alive) to save 160 to 300 MB of renderer RAM.
- **Best Practices:** Prefer **Parquet** over CSV/Excel for datasets >100 MB; use **Fast Sample (20,000 rows)** in Data Cleaner Profile before running full-dataset profiling; and avoid embedding very large uncompressed background images in dashboards.

## 8. Troubleshooting & Error Reference

| Symptom / Error | Cause & Fix |
| :--- | :--- |
| `Unsupported expression syntax 'List'` or column-not-found on column with spaces | Wrap column names containing spaces or symbols in `[Column Name]` brackets (or backticks `` `Column Name` ``). |
| Division returns `inf`, `NaN` or `null` | Use `DIVIDE(numerator, denominator, 0)` or `IFERROR(expr, 0)` for zero-safe division. |
| Time Intelligence (`TOTALYTD`, `SAMEPERIODLASTYEAR`) returns error or blank | Create a Calendar / Date Table (`New Table` -> `Calendar / Date Table`), link it to your fact date column and mark it as the Date Table in `Edit Relationships`. |
| Month names sort alphabetically (`April`, `August`...) | Set a **Sort-by-Column** rule in `Edit Relationships` (e.g., sort `MonthName` by `MonthNum`). |
| Database dialog says `no reader installed` in a source checkout | Run `pip install connectorx` in your development `.venv` (prebuilt Windows `.exe` and Linux `.deb`/`.rpm` installers already bundle `connectorx`). |
| Table Explorer shows no tables for a database | Click **Test connection** first to verify host, port, database and credentials, then click **Browse Tables** again. Ensure your database user has `SELECT` access on `information_schema.tables`. |
| Legacy dashboard opened in Freeform instead of Tiling | Legacy `.lyt` sessions default to `freeform` to preserve your saved coordinates. Click **`Tiling: Off`** in the Board Canvas toolbar to switch that page to Tiling mode. |

### Known Limitations

- **`USERELATIONSHIP` in Offline HTML:** Inactive relationship overrides (`USERELATIONSHIP(...)`) are fully supported in the desktop Polars engine; exported standalone HTML evaluates active relationships only.
- **Large Datasets in Standalone HTML:** Standalone HTML embeds column data inside the file for offline interactivity. For very large tables (>250,000 rows), consider pre-aggregating into a Derived Table in Data Studio or exporting to PDF/PNG.
- **Database Credentials:** Database passwords are never saved to `lytrize.db` or Session Packages; you will be prompted to reconnect when refreshing a SQL-backed session after restart.
- **Cloud OAuth Token Reset:** If Windows DPAPI cannot unwrap a cloud key after a Windows profile change, Lytrize backs up the old key to `.key.bak` and rotates cleanly; simply sign in again in the Cloud Import dialog.
