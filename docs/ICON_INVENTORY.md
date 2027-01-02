# Lytrize UI Icon Inventory

Lytrize uses a bundled **PNG icon pack** (**84 PNG files on disk**, **85 registered logical keys** across **82 unique PNG paths** in `icon_registry.py`) stored under `backend/assets/Icons/` and loaded through `desktop/widgets/icon_registry.py`.

`icon_registry.py` automatically trims excess outer transparent padding around each high-resolution PNG (preserving a centered square aspect ratio with a ~2% visual margin), scales smoothly for HiDPI displays (`devicePixelRatio = 2.0`) and caches `QIcon` / `QPixmap` instances in memory.

---

## How to Use or Add an Icon

1. Drop a transparent PNG into the appropriate folder under `backend/assets/Icons/`.
2. Register its logical key in `ICON_PATHS` inside `desktop/widgets/icon_registry.py` (and `_ANALYSIS_ALIASES` if it is a Visual Lab analysis type).
3. Load it in Qt widgets via:
   - `get_icon("key")`: returns a multi-size `QIcon` (`20px`–`64px`).
   - `get_pixmap("key", size=28)`: returns a HiDPI `QPixmap`.
   - `make_icon_title("key", "Header Text")`: builds an `[icon] + [QLabel]` page or section header.

---

## Complete Icon Inventory (85 Registered Keys)

### 1. Sidebar, Main Workspaces & Global Actions (`Lytrize main pages left bar/`, 8 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Used For |
| :--- | :--- | :--- |
| `nav.home` | `Lytrize main pages left bar/Lytrize Hub.png` | Lytrize Hub nav & page header |
| `nav.upload` | `Lytrize main pages left bar/Data Studio.png` | Data Studio nav & page header |
| `nav.analysis` | `Lytrize main pages left bar/Visual Lab.png` | Visual Lab nav & page header |
| `nav.dashboard` | `Lytrize main pages left bar/Board Canvas.png` | Board Canvas nav & page header |
| `nav.profile` / `vault.sync` | `Lytrize main pages left bar/Sync.png` | Vault & Sync nav, Cloud Sync header |
| `vault.save` | `Lytrize main pages left bar/Save.png` | Save / Backup actions |
| `hardware.acceleration` | `Lytrize main pages left bar/Hardware Acceleration.png` | Hardware acceleration badge |

### 2. Lytrize Hub KPIs & Saved Session Actions (7 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Used For |
| :--- | :--- | :--- |
| `hub.kpi_sessions` | `Lytrize Hub page KPIs/Session Saved.png` | Sessions Saved KPI card |
| `hub.kpi_datasets` | `Lytrize Hub page KPIs/Dataset Analysed.png` | Datasets Analysed KPI card |
| `hub.kpi_reports` | `Lytrize Hub page KPIs/Report Built.png` | Reports Built KPI card |
| `hub.kpi_analyses` | `Lytrize Hub page KPIs/Analysis Available.png` | Analyses Available KPI card |
| `hub.session_open` | `Lytrize Hub - saved session/View ⁄ Open Saved Session.png` | Open saved session action |
| `hub.session_rename` | `Lytrize Hub - saved session/Rename ⁄ Edit Pencil.png` | Rename saved session action |
| `hub.session_delete` | `Lytrize Hub - saved session/Delete ⁄ Trash Can.png` | Delete saved session action |

*(Note: the 3 Saved Session filenames use Unicode fraction slash `U+2044` `⁄` rather than ASCII `/`.)*

### 3. Data Studio: Import, Unify & Database (`Data Studio/`, 15 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Used For |
| :--- | :--- | :--- |
| `data.database` | `Data Studio/Database.png` | Database connector button |
| `data.unify` | `Data Studio/Unify.png` | Unify (Combine / Model) button |
| `import.local` | `Data Studio/Import/Local Computer.png` | Import from Local Computer |
| `import.gdrive` | `Data Studio/Import/Google Drive & Google Sheets.png` | Import from Google Drive / Sheets |
| `import.ms` | `Data Studio/Import/Microsoft OneDrive & SharePoint.png` | Import from OneDrive / SharePoint |
| `unify.local_files` | `Data Studio/Unify/Local Files.png` | Add local files in Unify dialog |
| `unify.cloud` | `Data Studio/Unify/Cloud.png` | Add cloud files in Unify dialog |
| `unify.remove_selected` | `Data Studio/Unify/Remove Selected.png` | Remove selected source in Unify |
| `unify.union` | `Data Studio/Unify/Append Rows (Union).png` | Append Rows (Union) mode |
| `unify.join` | `Data Studio/Unify/Merge Columns (Join).png` | Merge Columns (Join) mode |
| `unify.model` | `Data Studio/Unify/Relationship Model (Star Schema).png` | Relationship Model (Star Schema) mode |
| `unify.preview` | `Data Studio/Unify/Test & Preview Schema (50 rows).png` | Test & Preview Schema button |
| `unify.auto_detect_keys` | `Data Studio/Unify/Auto-Detect Keys.png` | Auto-Detect relationship keys |
| `unify.add_link` | `Data Studio/Unify/Add Link.png` | Add relationship link |
| `unify.remove_link` | `Data Studio/Unify/Remove Link.png` | Remove relationship link |

### 4. Data Studio: Prep Tabs & Data Cleaner (`Data Studio/Tabs/` & `Data Studio/Data Cleaner/`, 15 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Used For |
| :--- | :--- | :--- |
| `studio.excel_sheets` | `Data Studio/Tabs/Excel Sheets.png` | Excel Sheets tab |
| `studio.column_classification` | `Data Studio/Tabs/Column Classification.png` | Column Classification tab |
| `studio.descriptive_overview` | `Visual Lab/Descriptive.png` | Descriptive Overview tab |
| `studio.column_manager` | `Data Studio/Tabs/Column Manager.png` | Column Manager tab |
| `studio.metrics` | `Data Studio/Tabs/Metrics.png` | Metrics Studio tab |
| `studio.data_cleaner` | `Data Studio/Tabs/Data Cleaner.png` | Data Cleaner tab |
| `studio.dtype_transformer` | `Data Studio/Tabs/Dtype Transformer.png` | Dtype Transformer tab |
| `studio.applied_steps` | `Data Studio/Tabs/Applied Steps.png` | Applied Steps tab |
| `cleaner.text_clean` | `Data Studio/Data Cleaner/Text Clean.png` | Text Clean sub-tab |
| `cleaner.find_replace` | `Data Studio/Data Cleaner/Find & Replace.png` | Find & Replace sub-tab |
| `cleaner.validate` | `Data Studio/Data Cleaner/Validate.png` | Validate sub-tab |
| `cleaner.string_ops` | `Data Studio/Data Cleaner/String Ops.png` | String Ops sub-tab |
| `cleaner.numeric_clean` | `Data Studio/Data Cleaner/Numeric Clean.png` | Numeric Clean sub-tab |
| `cleaner.profile` | `Data Studio/Data Cleaner/Profile.png` | Profile sub-tab |
| `cleaner.duplicates_rows` | `Data Studio/Data Cleaner/Duplicates & Rows.png` | Duplicates & Rows sub-tab |

### 5. Visual Lab Analysis Icons (`Visual Lab/`, 20 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Analysis Type |
| :--- | :--- | :--- |
| `analysis.descriptive` | `Visual Lab/Descriptive.png` | Descriptive (reused in Data Studio Descriptive Overview) |
| `analysis.statistical` | `Visual Lab/Statistical.png` | Statistical |
| `analysis.distribution` | `Visual Lab/Distribution.png` | Distribution |
| `analysis.correlation` | `Visual Lab/Correlation.png` | Correlation |
| `analysis.categorical` | `Visual Lab/Categorical.png` | Categorical Bar |
| `analysis.pie` | `Visual Lab/Pie & Donut.png` | Pie & Donut |
| `analysis.timeseries` | `Visual Lab/Time Series.png` | Time Series |
| `analysis.line_area` | `Visual Lab/Line & Area Chart.png` | Line & Area Chart |
| `analysis.scatter` | `Visual Lab/Scatter Plot.png` | Scatter Plot |
| `analysis.heatmap` | `Visual Lab/Matrix Heatmap.png` | Matrix Heatmap |
| `analysis.pivot` | `Visual Lab/Pivot Table.png` | Pivot Table |
| `analysis.data_table` | `Visual Lab/Data Table.png` | Data Table |
| `analysis.map` | `Visual Lab/Map plot.png` | Map Plot |
| `analysis.rose` | `Visual Lab/Nightingle Rose.png` | Nightingale Rose |
| `analysis.sankey` | `Visual Lab/Sankey Diagram.png` | Sankey Diagram |
| `analysis.sunburst` | `Visual Lab/Sunburst Chart.png` | Sunburst Chart |
| `analysis.calendar` | `Visual Lab/Calendar Heatmap.png` | Calendar Heatmap |
| `analysis.waterfall` | `Visual Lab/Waterfall.png` | Waterfall |
| `analysis.funnel` | `Visual Lab/Funnel.png` | Funnel |
| `analysis.radial_gauge` | `Visual Lab/Radial Gauge.png` | Radial Gauge |

### 6. Board Canvas: Inspector & Action Toolbar (`Board Canvas/`, 16 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Inspector Section / Action |
| :--- | :--- | :--- |
| `canvas.session_info` / `canvas.dashboard_info` | `Board Canvas/Dashboard Info.png` | Session Info |
| `canvas.title_typography` | `Board Canvas/Title Typography.png` | Title Typography |
| `canvas.kpi_cards` | `Board Canvas/KPI Cards.png` | KPI Cards |
| `canvas.slicers` | `Board Canvas/Slicers.png` | Slicers |
| `canvas.notes_typography` | `Board Canvas/Notes Typography.png` | Notes Typography |
| `canvas.story_visual_cards` | `Board Canvas/Story Visual Cards.png` | Story Visual Cards |
| `canvas.quick_themes` | `Board Canvas/Quick Themes.png` | Quick Themes |
| `canvas.canvas_colours` | `Board Canvas/Canvas Colours.png` | Canvas Colours |
| `canvas.background_image` | `Board Canvas/Background Image.png` | Canvas Image |
| `canvas.card_backgrounds` | `Board Canvas/Card Backgrounds.png` | Card Backgrounds |
| `canvas.tidy_layout` | `Board Canvas/Tidy Layout.png` | Tidy / Auto-Align Layout |
| `canvas.preview` | `Board Canvas/Preview.png` | Live Canvas Preview |
| `canvas.export_html` | `Board Canvas/Export HTML.png` | Export Interactive HTML |
| `canvas.export_png` | `Board Canvas/Export PNG.png` | Export PNG Snapshot |
| `canvas.export_pdf` | `Board Canvas/Export PDF.png` | Export PDF Report |

### 7. Vault & Sync (`Vault & Sync/`, 2 keys)
| Logical Key | File Path (under `backend/assets/Icons/`) | Used For |
| :--- | :--- | :--- |
| `vault.session_packages` | `Vault & Sync/Session Packages.png` | Session Packages (`.lybackup`) |
| `vault.data_location` | `Vault & Sync/Data Location.png` | Local Database Location |

## Additional Registered Icons

| Key | Usage |
|---|---|
| `analysis.pace_chart` | Registered SVG icon in `desktop/widgets/icon_registry.py` |
| `analysis.waffle_chart` | Registered SVG icon in `desktop/widgets/icon_registry.py` |
