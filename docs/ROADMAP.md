# Lytrize Analytics Desktop Roadmap (v2.1.0 & Beyond)

This roadmap tracks planned capabilities and architectural upgrades following the **v2.0.0** production release for **Windows and Linux**. All upcoming features follow Lytrize's core principles: local-first privacy, zero OS keyring dependencies, deterministic Polars/DuckDB execution and bounded memory usage on 8 GB RAM laptops.

## 1. Lyra AI Assistant (Optional Add-On)

Re-introduce **Lyra**, Lytrize's schema-aware analytical assistant, as an opt-in isolated add-on so the core desktop installer stays lean and 100% offline by default.

- **Local-First & BYOK Providers:** Support local Ollama / OpenAI-compatible endpoints as well as user-supplied API keys stored exclusively in Lytrize's local encrypted credential store (zero OS keyring).
- **Schema-Aware Formula & Query Authoring:** Generate validated **LyCalc · Row**, **LyCalc · Measure** and **LyQL** SQL expressions directly from natural language with live column/table grounding and zero `eval()` execution.
- **Data Cleaning & Chart Recommendations:** Suggest reproducible Applied Steps cleaning pipelines, anomaly checks and Visual Lab chart recipes based on column semantic roles and Descriptive Overview profiles.
- **Dashboard Narrative & Executive Summaries:** Draft Story Card callouts and Hover Tooltip commentary grounded in computed KPI and chart aggregates rather than raw row dumps.
- **Privacy Guardrails:** Send schema metadata and aggregate summaries only; never transmit raw dataset rows unless the user explicitly opts in per query.

## 2. Instant Theme Switching (`< 150 ms`) & Faster Startup

Eliminate the 2.5–4 second Light/Dark QSS re-polish stall observed on large widget trees.

- **Lazy Workspace Construction:** Instantiate heavy pages (**Data Studio**, **Visual Lab** and **Board Canvas**) on first visit instead of building ~1,000+ widgets eagerly at startup, reducing both cold-launch time and idle theme-toggle cost.
- **`QPalette` + `QProxyStyle` Theme Engine:** Move mode-specific colors out of the 20 KB global `app.setStyleSheet()` string into `QPalette` roles and `QProxyStyle` painting so toggling Light/Dark swaps palettes cleanly without re-parsing 130 CSS rules across every widget.
- **Cached Icon-Theme Resolution:** Cache Linux/KDE icon-theme lookups and defer `QFileDialog` theme syncing until a native dialog opens.

## 3. Board Canvas Visual & Slicer Upgrades

Expand Board Canvas creative control for executive storytelling and Power BI-style multi-page reports.

- **Image Tile Slicer (`image_tiles`):** A visual tile-button slicer for low-cardinality dimensions (e.g. `Autumn`, `Spring`, `Summer`, `Winter` or product categories) where each value pairs a custom image/icon card with click-to-toggle cross-filtering and offline HTML export parity.
- **Per-Chart Plot Watermark / Background Image:** Assign an optional watermark or background image inside an individual chart's plot area with independent opacity, fit mode (`contain`, `cover`, `center`) and offline HTML/PDF export support.
- **Dynamic Time-Granularity Switcher:** Built-in `Daily / Month / Week Day / Monthly Week` pill switcher bound to any Datetime column or Calendar table so viewers can switch chart X-axis granularity live on Board Canvas and in exported HTML.

## 4. Connectors & Semantic Engine Expansion

- **Additional Optional Connector Add-Ons:** Expand the isolated `addon_manager.py` / `plugins/` ecosystem with optional one-click connectors for **ClickHouse**, **Amazon Redshift**, **Microsoft SQL Server** and **MySQL / MariaDB** using Apache Arrow streaming where available.
- **Warehouse Pushdown / DirectQuery Seams:** Mature optional pushdown aggregation hooks for multi-million-row cloud warehouse tables while keeping local Polars/DuckDB as the default offline engine.

## 5. Engineering & Test Suite Hygiene (v2.0.1 / v2.1.0)

- **Legacy Test Cleanup:** Update brittle pre-refactor source-grep assertions in older regression tests to behavioral checks so `unittest discover` runs 100% green out of the box.
- **Structured UI Diagnostics:** Convert remaining silent `except Exception: pass` teardown guards inside `desktop/widgets/analysis_settings/` to `log.debug(...)` for cleaner field diagnostics.
