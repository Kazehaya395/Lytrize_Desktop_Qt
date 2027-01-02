# Lytrize Formula, Derived Tables & Semantic Metrics Reference Guide (v2.0.0)

This guide is the complete, verified reference for all calculation layers in Lytrize Analytics Desktop:
1. **LyCalc · Row** (`Data Studio -> Column Manager`, `backend/services/expression_engine.py`)
2. **Derived / Calculated Tables** (`Data Studio -> New Table`, `backend/services/derived_table_service.py`)
3. **LyCalc · Measure** (`Data Studio -> Metrics`, `backend/services/metric_engine.py`)
4. **LyQL** (`Data Studio -> Database -> LyQL` and `New Table -> SQL Query`)

All LyCalc engines compile through strict typed ASTs into Polars expressions with **zero `eval()` or arbitrary Python execution**.

## 1. Choosing the Right Calculation Layer

| Aspect | LyCalc · Row (`Column Manager`) | Derived / Calculated Table (`New Table`) | LyCalc · Measure (`Metrics`) |
| :--- | :--- | :--- | :--- |
| **Evaluation Time** | Computed once per row and materialized as a column on an existing table | Materialized as a new `ModelTable` (auto-recomputed in topological dependency order on data refresh) | Computed dynamically at query/render time whenever slicers, cross-filters or chart axes change |
| **Granularity** | Row-level on a single table (supports parent lookups via `RELATED()` plus column-wide aggregates and window/rolling functions) | Any target grain: summarized entity table (e.g., 1 row per `City`), distinct lookup table, filtered subset, join, union, calendar or read-only LyQL | Aggregate-level across one or multiple tables (zero fan-out multi-grain evaluation) |
| **Best Use Cases** | Row-level profit (`Revenue - Cost`), bucketing/tiers, text parsing, date parts, rolling averages, `LAG`/`LEAD` deltas, ranks | Executive scorecards (`EU Energy Insights`), normalized lookup dimensions (`Customers`), multi-stage KPI tables with hidden helper metrics, Calendar tables | Ratios (`Margin %`, `Churn Rate`), YoY/YTD comparisons, `% of Total`, weighted averages, row-conditional ratios |
| **Where Used** | Slicers, chart axes, filters and inside Measures | Displayed directly via **Data Table** / **Pivot Table** / charts, auto-linked to source tables for slicer cross-filtering | Chart metrics (Y/value/dual-axis), KPI cards, Pivot values and exported HTML |

## 2. Live Editor Assistance (`SchemaCodeCompleter`)

Both the **LyCalc · Row** (`Column Manager`) and **LyCalc · Measure** (`Metrics Studio`) editors include a schema-aware authoring overlay (`desktop/widgets/code_completer.py`):
- **In-Window Autocomplete Overlay:** Suggests whitelisted functions, tables, qualified columns and saved `[Metric Name]` references as you type, anchored inside the application window with a word-wrapped description footer.
- **Live Parameter Calltip:** Shows the active function signature and highlights the current argument position as you move across commas.
- **RHS Value Auto-Fill:** Typing a comparison against a categorical or boolean column (for example `city = amster`) suggests matching literal values from the active dataset (such as `"Amsterdam"`).
- **Live Syntax Feedback:** A debounced status pill validates syntax, column references and return types before you commit the formula.

## 3. LyCalc · Row (`expression_engine.py`)

Used in **Column Manager** (Calculated Columns) and inside **New Table** (pre-group helpers, conditional aggregation predicates and chained post-aggregation formulas).

### 3.1 Column References & Literals
- **Simple identifier column:** `Revenue`, `mean_temp_c`, `avg_solar`
- **Columns with spaces or special characters:** wrap in **square brackets** `[Generation Capacity Score]` or **backticks** `` `Generation Capacity Score` ``. Bracketed text and backticks inside quoted string literals (e.g., `"[High]"`) are preserved verbatim.
- **Cross-table lookup:** `RELATED(Customers.Region)` or `RELATED(Products[Category Name])` (follows active `N:1` / `1:1` relationships in the `RelationshipModel`).
- **Literals:**
  - Numbers: `42`, `3.14`, `-10.5`
  - Strings: `"High Viability"` or `'High Viability'` (supports emoji and Unicode badges like `"🟢 High Viability"`)
  - Booleans: `TRUE`, `FALSE`
  - Null: `NULL` / `NONE`

### 3.2 Operators & Precedence
1. Parentheses: `( ... )`
2. Unary: `-x`, `+x`, `NOT x`, `NOT(x)`
3. Multiplicative: `*`, `/`, `%`
4. Additive: `+`, `-`
5. Comparison: `=`, `==`, `!=`, `<>`, `<`, `<=`, `>`, `>=`
6. Logical (prefix or infix): `AND`, `&&`, `OR`, `||`, `NOT` (both `AND(a, b)` and `a AND b` / `a && b` are supported)

> **Currency Auto-Coercion:** String columns formatted with currency symbols and thousands separators (e.g., `$1,250.50`, `€99.00`, `₹12,000`) are automatically parsed to numeric values when used in arithmetic or numeric functions.

### 3.3 Complete LyCalc · Row Function Reference (All 69 Whitelisted Functions & Aliases)

#### Math & Numeric (13 functions)
| Function | Signature | Description & Example |
| :--- | :--- | :--- |
| `ABS` | `ABS(x)` | Absolute value. `ABS(Profit)` |
| `ROUND` | `ROUND(x, decimals=0)` | Round to `decimals` places. `ROUND(Score, 2)` |
| `CEIL` | `CEIL(x)` | Smallest integer `>= x`. `CEIL(Units / 12)` |
| `FLOOR` | `FLOOR(x)` | Largest integer `<= x`. `FLOOR(Age / 10) * 10` |
| `MIN` | `MIN(a, b, ...)` or `MIN(col)` | Row-wise minimum across 2+ arguments, or column-wide minimum when given 1 argument. `MIN(Budget, Actual)` |
| `MAX` | `MAX(a, b, ...)` or `MAX(col)` | Row-wise maximum across 2+ arguments, or column-wide maximum when given 1 argument. `MAX(0, 18 - mean_temp_c)` |
| `CLAMP` | `CLAMP(x, low, high)` | Bound `x` within `[low, high]`. `CLAMP(raw_score, 0, 100)` |
| `POWER` | `POWER(x, exp)` | Raise `x` to `exp`. `POWER(wind_speed, 3)` |
| `SQRT` | `SQRT(x)` | Square root (`NULL` if `x < 0`). `SQRT(Variance)` |
| `LOG` | `LOG(x, base=e)` | Logarithm (`NULL` if `x <= 0`). `LOG(Revenue, 10)` |
| `EXP` | `EXP(x)` | Natural exponential $e^x$. `EXP(GrowthRate)` |
| `MOD` | `MOD(a, b)` | Remainder (`NULL` if `b == 0`). `MOD(RowNum, 7)` |
| `DIVIDE` | `DIVIDE(num, den, fallback=0)` | Safe division returning `fallback` when `den` is `0` or `NULL`. `DIVIDE(Profit, Revenue, 0)` |

#### Conditional, Logical & Relational (8 functions)
| Function | Signature | Description & Example |
| :--- | :--- | :--- |
| `IF` | `IF(cond, then_val[, else_val])` | Conditional branch (nestable; 2-argument form defaults `else_val` to `NULL`). `IF(Score >= 75, "High", "Moderate")` |
| `IFERROR` | `IFERROR(expr, fallback)` | Alias for `COALESCE(expr, fallback)`; returns `fallback` when `expr` evaluates to `NULL`. Pair with `DIVIDE(num, den, fallback)` when guarding zero divisors. `IFERROR(DIVIDE(Profit, Revenue, NULL), 0)` |
| `AND` | `AND(c1, c2, ...)` | `TRUE` only if all conditions are `TRUE`. `AND(Solar < 5, Wind < 8)` |
| `OR` | `OR(c1, c2, ...)` | `TRUE` if any condition is `TRUE`. `OR(Rain > 20, Snow > 5)` |
| `NOT` | `NOT(cond)` | Logical negation. `NOT(IsCancelled)` |
| `SWITCH` | `SWITCH(val, k1, r1, ..., default)` | Exact-match mapping with optional trailing default. `SWITCH(Tier, "A", 100, "B", 75, 50)` |
| `COALESCE` | `COALESCE(a, b, ...)` | First non-null value across arguments. `COALESCE(DiscountedPrice, ListPrice, 0)` |
| `RELATED` | `RELATED(Table.Col)` | Look up a column from a linked parent table. `RELATED(Products.Category)` |

#### Text & String (13 functions / aliases)
| Function | Signature | Description & Example |
| :--- | :--- | :--- |
| `CONCAT` | `CONCAT(a, b, ...)` | Concatenate values as text. `CONCAT(City, ", ", Country)` |
| `LOWER` | `LOWER(s)` | Lowercase text. `LOWER(Email)` |
| `UPPER` | `UPPER(s)` | Uppercase text. `UPPER(CountryCode)` |
| `TRIM` | `TRIM(s)` | Strip leading/trailing whitespace. `TRIM(CustomerName)` |
| `LENGTH` / `LEN` | `LENGTH(s)` | Character length of string (`LEN` is a direct alias). `LEN(SKU)` |
| `LEFT` | `LEFT(s, n)` | First `n` characters. `LEFT(PostalCode, 3)` |
| `RIGHT` | `RIGHT(s, n)` | Last `n` characters. `RIGHT(OrderID, 4)` |
| `MID` | `MID(s, start, length)` | Substring starting at 0-based index `start`. `MID(Code, 2, 4)` |
| `REPLACE` | `REPLACE(s, old, new)` | Literal substring replacement. `REPLACE(Phone, "-", "")` |
| `CONTAINS` | `CONTAINS(s, sub)` | `TRUE` if `sub` appears inside `s`. `CONTAINS(Notes, "urgent")` |
| `STARTS_WITH` | `STARTS_WITH(s, prefix)` | `TRUE` if `s` starts with `prefix`. `STARTS_WITH(SKU, "EU-")` |
| `ENDS_WITH` | `ENDS_WITH(s, suffix)` | `TRUE` if `s` ends with `suffix`. `ENDS_WITH(Email, ".org")` |

#### Date & Time (10 functions)
| Function | Signature | Description & Example |
| :--- | :--- | :--- |
| `YEAR` | `YEAR(d)` | Calendar year (integer). `YEAR(OrderDate)` |
| `QUARTER` | `QUARTER(d)` | Calendar quarter (`1` to `4`). `QUARTER(OrderDate)` |
| `MONTH` | `MONTH(d)` | Month number (`1` to `12`). `MONTH(OrderDate)` |
| `DAY` | `DAY(d)` | Day of month (`1` to `31`). `DAY(OrderDate)` |
| `WEEK` | `WEEK(d)` | ISO week number (`1` to `53`). `WEEK(OrderDate)` |
| `WEEKDAY` | `WEEKDAY(d)` | Weekday (`1` = Monday ... `7` = Sunday). `WEEKDAY(OrderDate)` |
| `HOUR` | `HOUR(dt)` | Hour of day (`0` to `23`). `HOUR(Timestamp)` |
| `DATE_DIFF` | `DATE_DIFF(start, end, unit='days')` | Elapsed time between two dates (`'days'`, `'weeks'`, `'hours'`, `'minutes'`, `'seconds'`, `'months'`, `'years'`). `DATE_DIFF(OrderDate, ShipDate, "days")` |
| `DATE_ADD` | `DATE_ADD(d, amount, unit='days')` | Shift date by `amount` (`'days'`, `'weeks'`, `'months'`, `'years'`, `'hours'`; unit-aware bounds enforced, unknown units raise `ValueError`). `DATE_ADD(InvoiceDate, 30, "days")` |
| `DATE_TRUNC` | `DATE_TRUNC(d, every='1mo')` | Truncate date/timestamp to bucket (`'1d'`, `'1w'`, `'1mo'`, `'1q'`, `'1y'`). `DATE_TRUNC(OrderDate, "1mo")` |

#### Column-Wide Aggregates & Window / Rolling Functions (25 functions & aliases)
These functions evaluate across the full column or optionally partitioned by a trailing `group_col` argument so you can compute share of total, deviations from group mean, rolling averages, period-over-period deltas and rankings right inside Calculated Columns:

| Function | Signature | Description & Example |
| :--- | :--- | :--- |
| `SUM` | `SUM(expr[, group_col])` | Total sum across table or within `group_col`. `DIVIDE(Revenue, SUM(Revenue, Region), 0)` |
| `AVG` / `MEAN` / `AVERAGE` | `AVG(expr[, group_col])` | Arithmetic mean across table or within `group_col`. `Revenue - AVG(Revenue, Category)` |
| `MEDIAN` | `MEDIAN(expr[, group_col])` | 50th percentile across table or within `group_col`. |
| `STD` | `STD(expr[, group_col])` | Sample standard deviation across table or within `group_col`. |
| `COUNT` | `COUNT(expr[, group_col])` | Count of non-null values across table or within `group_col`. |
| `MOVING_AVG` / `ROLLING_AVG` / `ROLLING_MEAN` | `MOVING_AVG(expr, window[, group_col])` | Trailing rolling mean over `window` rows. `MOVING_AVG(Sales, 7, Store)` |
| `MOVING_SUM` / `ROLLING_SUM` | `MOVING_SUM(expr, window[, group_col])` | Trailing rolling sum over `window` rows. `MOVING_SUM(Units, 4)` |
| `ROLLING_MIN` / `ROLLING_MAX` / `ROLLING_STD` | `ROLLING_MIN(expr, window[, group_col])` | Trailing rolling minimum, maximum or standard deviation. |
| `LAG` | `LAG(expr[, offset=1[, group_col]])` | Value from `offset` rows earlier. `Revenue - LAG(Revenue, 1, City)` |
| `LEAD` | `LEAD(expr[, offset=1[, group_col]])` | Value from `offset` rows ahead. |
| `CUMSUM` / `CUMMAX` / `CUMMIN` | `CUMSUM(expr[, group_col])` | Cumulative running sum, maximum or minimum. |
| `DIFF_PREV` | `DIFF_PREV(expr[, offset=1[, group_col]])` | Difference from prior row (`expr - LAG(expr, offset)`). |
| `PCT_CHANGE` | `PCT_CHANGE(expr[, offset=1[, group_col]])` | Fractional period-over-period change from prior row. |
| `RANK` / `DENSE_RANK` | `RANK(expr[, group_col])` | Descending rank (`1` = highest) with standard or dense tie handling. |
| `ROW_NUMBER` | `ROW_NUMBER([group_col])` | 1-based sequential row number overall or within `group_col`. |

### 3.4 Guided Builders in Column Manager
For no-code authoring, Column Manager also provides guided builders for:
- **Conditional Rules** (`IF / ELSE IF / ELSE`)
- **SWITCH Mapping**
- **Numeric Binning / Bucketing** (equal-width or custom thresholds)
- **Date Difference** (compared against Today or another date column)
- **Window / Grouped Calculations** (`SUM`, `AVG`, `MIN`, `MAX`, `COUNT`, `RANK`, `% of Group` partitioned by one or more columns)

## 4. Derived / Calculated Tables (`derived_table_service.py`)

Accessible via **Data Studio -> New Table** (and **Edit Definition** on any derived table in the model bar). Works on both a **single imported dataset** (automatically promoting the session into a 2-table `RelationshipModel`) and existing **multi-table relational models**.

### 4.1 Supported Modes (7)
1. **Summarize & Score (`summarize`):** Multi-stage analytical rollup: Pre-Filter -> Group By -> Standard & Conditional Aggregations -> Chained Post-Agg Formulas (with table-wide macros) -> Post-Filter (`HAVING`) -> Sort/Limit -> Output Column Selection (hide intermediate helper metrics).
2. **Distinct / Lookup (`distinct`):** Extract unique keys + optional lookup attributes to normalize a flat dataset into a star schema.
3. **Filter & Computed (`filter_project`):** Filter rows, attach `RELATED()` columns, compute sequential LyCalc · Row columns and project/rename the final schema.
4. **Relational Join (`join`):** Materialize a denormalized table across 2+ linked tables via `RelationshipModel.resolve_query_frame()` or explicit join keys (`left`, `inner`, `full`).
5. **Union / Append (`union`):** Vertically stack 2+ compatible model tables with optional deduplication.
6. **Date / Calendar (`calendar`):** Generate a complete contiguous Date dimension table inferred from a source date column or explicit start/end dates.
7. **SQL Query (`sql`, LyQL):** Sandboxed, **read-only** Polars `SQLContext` `SELECT` / `WITH ... SELECT` query across all loaded model tables. Write/DDL keywords (`INSERT`, `UPDATE`, `DELETE`, `DROP`, `ALTER`, `CREATE`, `PRAGMA`, `COPY`, `ATTACH`, etc.) and multi-statement `;` queries are strictly blocked.

### 4.2 Filter Operators (with Searchable `Pick...` Unique-Values Selector)
Supported operators in Pre-Filters and Post-Filters:
`==`, `!=`, `>`, `>=`, `<`, `<=`, `in`, `not_in`, `contains`, `not_contains`, `between`, `is_not_null`, `is_null`.

Every filter row includes a **Pick...** button that loads up to 500 sorted unique values for the chosen column into a searchable checklist. Selecting 2 or more values automatically fills the comma-separated list and upgrades `==` -> `in` (or `!=` -> `not_in`).

### 4.3 Aggregations in Summarize & Score
- **Standard Aggregations:** `sum`, `avg` (or `mean`), `median`, `min`, `max`, `count`, `count_distinct`, `stddev`, `first`, `last`.
- **Conditional Aggregations** (evaluate a boolean `Condition Formula` per row before aggregating):
  - `count_if`: count of rows in the group where `condition` is `TRUE`
  - `pct_if`: percentage (`0.0` to `100.0`) of rows in the group where `condition` is `TRUE`
  - `sum_if`: sum of `column` for rows where `condition` is `TRUE`
  - `avg_if`: mean of `column` for rows where `condition` is `TRUE`

### 4.4 Table-Wide / Window Macros (Post-Aggregation Formulas)
Inside **Chained Post-Agg Formulas** (and **Filter & Computed**), all 69 LyCalc · Row functions in Section 3.3 are available **plus** these 10 table-wide macros:

| Macro | Signature | Description & Example |
| :--- | :--- | :--- |
| `COL_MIN` | `COL_MIN(col)` | Minimum value of `col` across the entire derived table |
| `COL_MAX` | `COL_MAX(col)` | Maximum value of `col` across the entire derived table |
| `COL_AVG` | `COL_AVG(col)` | Mean value of `col` across the entire derived table |
| `COL_SUM` | `COL_SUM(col)` | Sum of `col` across the entire derived table |
| `COL_MEDIAN` | `COL_MEDIAN(col)` | Median of `col` across the entire derived table |
| `PCT_OF_TOTAL` | `PCT_OF_TOTAL(col)` | `100 * col / COL_SUM(col)` (returns `0` if total is `0`) |
| `MIN_MAX_SCALE` | `MIN_MAX_SCALE(col, lo=0, hi=100)` | Linearly rescales `col` across rows into `[lo, hi]` (returns `lo` if constant) |
| `RANK` / `RANK_DESC` | `RANK(col)` | Dense rank descending (`1` = highest value) |
| `RANK_ASC` | `RANK_ASC(col)` | Dense rank ascending (`1` = lowest value) |

> **Auto-Refresh & Dependency Order:** Derived table recipes are saved on `ModelTable.derivation_recipe` inside `.lyt` sessions. When you refresh upstream source data (`Vault & Sync` / Refresh Data), derived tables automatically recompute in topological dependency order (with cycle detection) before dashboard visuals regenerate.

## 5. LyCalc · Measure (`metric_engine.py`)

Create filter-context-aware Semantic Metric Measures in **Data Studio -> Metrics**. The Insert Function palette exposes **40 verified functions** covering aggregates, iterators, filter context control, time intelligence and post-aggregation logic.

### 5.1 References & Syntax
- **Qualified column:** `Sales.Revenue` or ``Sales.`Net Revenue` `` (recommended in multi-table models)
- **Unqualified column:** `Revenue` (resolves against the model's default fact table)
- **Saved Measure Composition:** Reference another saved metric by `[Metric Name]` (e.g., `DIVIDE([Gross Profit], [Total Revenue])`). Circular references are automatically detected and blocked at compile time.
- **Metric Polarity (`MetricSpec.polarity`):** Set `higher_better`, `lower_better` (e.g., Churn Rate, Error Cost) or `neutral` so KPI delta badges color improvements green and regressions red accurately.

### 5.2 Base & Conditional Aggregate Functions
| Function | Description |
| :--- | :--- |
| `SUM(col)` | Sum of non-null numeric values (`NaN` excluded cleanly) |
| `AVG(col)` / `AVERAGE(col)` / `MEAN(col)` | Arithmetic mean |
| `MEDIAN(col)` | 50th percentile |
| `MIN(col)` / `MAX(col)` | Minimum / Maximum |
| `COUNT(col)` | Count of non-null values |
| `COUNT_ROWS(Table)` / `COUNTROWS(Table)` | Total row count of table |
| `COUNT_DISTINCT(col)` / `DISTINCTCOUNT(col)` / `NUNIQUE(col)` | Unique non-null, non-`NaN` values |
| `SUM_IF(col, cond)` / `SUMIF(col, cond)` | Conditional sum over rows matching `cond` |
| `COUNT_IF(cond)` / `COUNTIF(cond)` | Conditional count over rows matching `cond` |
| `AVG_IF(col, cond)` / `AVGIF(col, cond)` / `AVERAGEIF(col, cond)` | Conditional mean over rows matching `cond` |

### 5.3 Row-Iterator Functions
Evaluate a row-level expression (including `RELATED(Dim.Col)`) over a table before aggregating:
- `SUMX(Table, expr)`: e.g., `SUMX(Sales, Sales.Qty * RELATED(Products.UnitCost))`
- `AVERAGEX(Table, expr)` / `AVGX(Table, expr)`
- `MINX(Table, expr)`
- `MAXX(Table, expr)`
- `COUNTX(Table, expr)`

### 5.4 Filter Context Control
- `CALCULATE(expr, filter1, filter2, ...)`: evaluates `expr` under modified filter context (overrides conflicting slicer filters on the same column).
- `KEEPFILTERS(cond)`: inside `CALCULATE`, intersects `cond` with active slicers instead of overriding them.
- `ALL(Table)` / `ALL(Table.Col)`: removes all filters from a table or column (ideal for `% of Grand Total`).
- `ALLSELECTED(Table.Col)`: removes visual axis grouping while preserving external slicer selections (ideal for `% of Selected Total`).
- `USERELATIONSHIP(From.Col, To.Col)`: temporarily activates an inactive relationship for the duration of a `CALCULATE` expression (e.g., Ship Date vs. Order Date).

### 5.5 Time Intelligence Functions
Requires a marked Date Table (or auto-detected date column):
- `TOTALYTD(expr, DateCol)` / `TOTALQTD(expr, DateCol)` / `TOTALMTD(expr, DateCol)`
- `SAMEPERIODLASTYEAR(expr, DateCol)`
- `PREVIOUSMONTH(expr, DateCol)` / `PREVIOUSQUARTER(expr, DateCol)` / `SAMEPERIODLASTYEAR(expr, DateCol)`
- `ROLLING_AVG(expr, DateCol, window)` / `MOVING_AVG(expr, DateCol, window)`
- `ROLLING_SUM(expr, DateCol, window)` / `MOVING_SUM(expr, DateCol, window)`

### 5.6 Post-Aggregation & Row-Condition Logic
- Combine any aggregate or measure results with `+`, `-`, `*`, `/`, `DIVIDE(a, b, fallback)`, `IF(cond, a[, b])`, `IFERROR(expr, fallback)`, `ABS(x)`, `ROUND(x, n)`, `CEIL(x)`, `FLOOR(x)`, `POWER(x, y)`, `SQRT(x)`, `MIN(a, b)`, `MAX(a, b)` and `COALESCE(a, b)` (use `CLAMP` in **LyCalc · Row** or Derived Table post-agg formulas).
- **Row-Condition `IF` inside Measures:** `IF(row_cond, agg_then[, agg_else])` automatically rewrites row-level boolean conditions into filtered aggregate branches, so patterns like `IF(Region = "EU", SUM(Revenue), 0)` evaluate cleanly without manual `CALCULATE` boilerplate.

## 6. Worked Examples

### 6.1 EU Energy Insights Scorecard Table (Derived Table: Summarize & Score)
From `historical_weather_data.csv`, build an 8-city executive scorecard table:
- **Group By:** `city`
- **Pre-Filter:** `city` `in` `Athens, Berlin, London, Madrid, Oslo, Paris, Rome, Warsaw` *(use **Pick...**)*
- **Aggregations:**
  - `avg_solar` = `avg(shortwave_radiation_sum_mj_m2)`
  - `avg_wind` = `avg(mean_wind_speed_10m_kmh)`
  - `doldrums_pct` = `pct_if` where `shortwave_radiation_sum_mj_m2 < 5 AND mean_wind_speed_10m_kmh < 8`
- **Chained Post-Agg Formulas:**
  1. `Generation Capacity Score`:
     ```text
     ROUND(CLAMP(MIN_MAX_SCALE(avg_solar, 40, 90) * 0.7 + MIN_MAX_SCALE(avg_wind, 40, 90) * 0.3, 0, 100), 2)
     ```
  2. `Reliability Score`:
     ```text
     ROUND(CLAMP(100 - doldrums_pct * 2, 0, 100), 2)
     ```
  3. `Investment Viability Score`:
     ```text
     IF([Generation Capacity Score] >= 70 AND [Reliability Score] >= 85, "🟢 High Viability", IF([Generation Capacity Score] >= 55, "🟡 Moderate Viability", "🔴 Low Viability"))
     ```
- **Keep only columns:** `city, Generation Capacity Score, Reliability Score, Investment Viability Score`
- **Auto-link to source table:** Checked -> links `city` to `historical_weather_data.city` so Board Canvas slicers filter both the weather charts and the **Data Table** visual together.

### 6.2 Gross Margin % (Cross-Table LyCalc · Measure)
```text
DIVIDE(
    SUM(Sales.Revenue) - SUMX(Sales, Sales.Qty * RELATED(Products.UnitCost)),
    SUM(Sales.Revenue),
    0
)
```

### 6.3 Year-over-Year Revenue Growth %
```text
DIVIDE(
    SUM(Sales.Revenue) - SAMEPERIODLASTYEAR(SUM(Sales.Revenue), Calendar.date),
    SAMEPERIODLASTYEAR(SUM(Sales.Revenue), Calendar.date),
    0
)
```

### 6.4 Share of Selected Market (% of Visual Total)
```text
DIVIDE(
    SUM(Sales.Revenue),
    DIVIDE(SUM(Sales.Revenue), ALLSELECTED(SUM(Sales.Revenue))),
    0
)
```

### 6.5 7-Day Trailing Average per City (LyCalc · Row)
```text
ROUND(MOVING_AVG(max_temp_c, 7, city), 2)
```

## 7. Known Limitations & In-App vs. HTML Export Notes
- **Standalone HTML Export:** Interactive slicers in exported HTML dashboards dynamically re-aggregate standard metrics, Data Tables and Pivot Tables in-browser with `NaN`/`Infinity`-safe missing-value parity and consistent KPI unit scaling. Complex multi-table `USERELATIONSHIP` or Time Intelligence measures export with their current computed values and respond to single-table filters.
- **LyQL Scope:** Derived Table SQL queries execute strictly in-memory against loaded model tables via Polars `SQLContext`; they cannot read external files or mutate database connections.
