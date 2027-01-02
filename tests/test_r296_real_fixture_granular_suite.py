"""R296 granular real-fixture test suite.

Exercises real end-to-end data, filter, aggregation, chart-model, JS live-filter,
ECharts adapter, HTML export, geo, metric, CSV safety, and Qt settings pipelines
against the actual datasets in ``tests/fixtures/`` with independent ground-truth
assertions (zero toy synthetic arrays, zero source-string assumptions).
"""
from __future__ import annotations

import ast
import csv
import importlib.util
import json
import logging
import math
import shutil
import statistics
import subprocess
import sys
import unittest
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"

for _p in (str(REPO_ROOT), str(BACKEND_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

HAS_NODE = shutil.which("node") is not None
HAS_POLARS = importlib.util.find_spec("polars") is not None
HAS_PYSIDE6 = importlib.util.find_spec("PySide6") is not None
HAS_PANDAS = importlib.util.find_spec("pandas") is not None

WEATHER_CSV = FIXTURES_DIR / "historical_weather_data.csv"
COFFEE_XLSX = FIXTURES_DIR / "Coffee Shop Sales.xlsx"
GEOMETRY_CSV = FIXTURES_DIR / " Geometry.csv"
EXTRUDED_CSV = FIXTURES_DIR / "Extruded Map (Location Names).csv"
OD_ARCS_CSV = FIXTURES_DIR / "Origin-Destination (OD) arcs).csv"
ROUTES_CSV = FIXTURES_DIR / "Routes ⁄ Paths mode.csv"


def _run_node(script: str, payload: dict[str, Any] | None = None, timeout: int = 60) -> dict[str, Any]:
    """Execute a Node.js verification script with JSON stdin/stdout."""
    proc = subprocess.run(
        ["node", "-e", script],
        input=json.dumps(payload or {}, allow_nan=False),
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node script failed (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    out = proc.stdout.strip()
    if not out:
        raise AssertionError(f"Node script produced empty stdout.\nSTDERR:\n{proc.stderr}")
    return json.loads(out.splitlines()[-1])


def _load_csv_columns(path: Path, columns: list[str]) -> tuple[dict[str, list[Any]], list[dict[str, str]]]:
    """Load selected columns from a real CSV fixture into columnar arrays and raw dicts."""
    cols: dict[str, list[Any]] = {c: [] for c in columns}
    raw_rows: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            raw_rows.append(row)
            for c in columns:
                cols[c].append(row[c])
    return cols, raw_rows


@unittest.skipUnless(HAS_NODE, "Node.js required for JS live-filter and ECharts adapter parity tests")
class TestRealWeatherLiveFilterAndAdapterParity(unittest.TestCase):
    """Granular numerical & rendering parity on all 14,840 rows of historical_weather_data.csv."""

    @classmethod
    def setUpClass(cls) -> None:
        assert WEATHER_CSV.is_file(), f"Missing fixture: {WEATHER_CSV}"
        col_names = [
            "city", "country", "date",
            "max_temp_c", "min_temp_c", "mean_temp_c",
            "snowfall_sum_cm", "precipitation_sum_mm",
        ]
        cols, raw_rows = _load_csv_columns(WEATHER_CSV, col_names)
        cls.raw_rows = raw_rows
        cls.n_rows = len(raw_rows)
        cls.cities_sorted = sorted({r["city"] for r in raw_rows})
        cls.target_cities = cls.cities_sorted[:3]
        cls.date_lo = "2025-03-01"
        cls.date_hi = "2025-08-31"
        cls.temp_lo = -5.0
        cls.temp_hi = 25.0

        # Columnar payload matching exact Lytrize live HTML export schema
        cls.js_payload = {
            "columns": col_names,
            "rows": [
                cols["city"],
                cols["country"],
                cols["date"],
                [float(v) if v != "" else None for v in cols["max_temp_c"]],
                [float(v) if v != "" else None for v in cols["min_temp_c"]],
                [float(v) if v != "" else None for v in cols["mean_temp_c"]],
                [float(v) if v != "" else None for v in cols["snowfall_sum_cm"]],
                [float(v) if v != "" else None for v in cols["precipitation_sum_mm"]],
            ],
            "dtypes": {
                "city": "string",
                "country": "string",
                "date": "datetime",
                "max_temp_c": "number",
                "min_temp_c": "number",
                "mean_temp_c": "number",
                "snowfall_sum_cm": "number",
                "precipitation_sum_mm": "number",
            },
            "total_rows": cls.n_rows,
        }

        # Independent Python ground truth for combined date + categorical + numeric slicers
        cls.filtered_rows = [
            r for r in raw_rows
            if cls.date_lo <= r["date"] <= cls.date_hi
            and r["city"] in cls.target_cities
            and cls.temp_lo <= float(r["mean_temp_c"]) <= cls.temp_hi
        ]
        assert len(cls.filtered_rows) > 100, "Expected substantial filtered weather subset"

    def test_combined_slicers_exact_row_count_and_timeseries_granularities(self) -> None:
        """Verify JS filterRowIndexes + rebuildModel + ECharts buildOption across Month Name, Quarter, None, Categorical, and Pivot."""
        month_names = [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ]
        by_month: dict[str, list[float]] = defaultdict(list)
        by_quarter: dict[str, list[float]] = defaultdict(list)
        by_city_sum: dict[str, float] = defaultdict(float)
        zero_snow_count = 0
        for r in self.filtered_rows:
            _y, m, _d = (int(x) for x in r["date"].split("-"))
            val = float(r["mean_temp_c"])
            min_t = float(r["min_temp_c"])
            snow = float(r["snowfall_sum_cm"])
            if snow == 0.0:
                zero_snow_count += 1
            by_month[month_names[m - 1]].append(val)
            q = (m - 1) // 3 + 1
            by_quarter[f"Q{q}"].append(min_t)
            by_city_sum[r["city"]] += val

        assert zero_snow_count > 0, "Real weather fixture should contain exact 0.0 snowfall values"

        js = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ console, document: {{}}, navigator: {{}} }};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.runInNewContext(fs.readFileSync({json.dumps(str(BACKEND_DIR / 'assets/echarts/lytrize_live_filter.js'))}, 'utf8'), ctx);
vm.runInNewContext(fs.readFileSync({json.dumps(str(BACKEND_DIR / 'assets/echarts/lytrize_adapter.js'))}, 'utf8'), ctx);
const inp = JSON.parse(fs.readFileSync(0, 'utf8'));
const LF = ctx.LytrizeLiveFilter;
const AD = ctx.LytrizeEChartsAdapter;
const payload = inp.payload;

const slicers = [
  {{
    uid: 's_date', column: 'date', widget: 'slider', kind: 'range', scope: 'report',
    spec: {{ kind: 'range', column: 'date', bounds_kind: 'datetime', min: '2025-01-01', max: '2025-12-31' }},
  }},
  {{
    uid: 's_city', column: 'city', widget: 'dropdown', kind: 'in', scope: 'report',
    spec: {{ kind: 'in', column: 'city' }},
  }},
  {{
    uid: 's_temp', column: 'mean_temp_c', widget: 'slider', kind: 'range', scope: 'report',
    spec: {{ kind: 'range', column: 'mean_temp_c', bounds_kind: 'number', min: -50, max: 60 }},
  }},
];
const sel = {{
  s_date: {{ low: inp.date_lo + ' 00:00:00', high: inp.date_hi + ' 23:59:59' }},
  s_city: inp.target_cities,
  s_temp: {{ low: inp.temp_lo, high: inp.temp_hi }},
}};
const idx = LF.filterRowIndexes(payload, slicers, sel, 'c1', {{}}, null);

function runTs(datePart, agg, metricCol) {{
  const base = {{
    schema_version: 1, kind: 'chart', uid: 'c1', chart_type: 'time_series',
    title: 'Weather ' + datePart + ' ' + agg,
    data: {{ dimensions: ['date'], series: [{{ id: 's0', name: metricCol, type: 'line', values: [] }}] }},
    display: {{ theme_mode: 'light' }},
    recipe: {{
      config: {{ x: 'date', y: metricCol, date_part: datePart, agg: agg }},
    }},
  }};
  const rebuilt = LF.rebuildModel(base, payload, idx, payload);
  if (!rebuilt) throw new Error('rebuildModel returned null for ' + datePart + ' ' + agg);
  const optLight = AD.buildOption(rebuilt, 800, 500);
  const darkModel = JSON.parse(JSON.stringify(rebuilt));
  darkModel.display = Object.assign({{}}, darkModel.display || {{}}, {{ theme_mode: 'dark' }});
  const optDark = AD.buildOption(darkModel, 800, 500);
  const pairs = rebuilt.data.series[0].values || [];
  return {{
    cats: pairs.map(p => Array.isArray(p) ? p[0] : null),
    vals: pairs.map(p => Array.isArray(p) ? p[1] : p),
    lightSeries: (optLight.series || []).length,
    darkSeries: (optDark.series || []).length,
  }};
}}

const res = {{
  filteredCount: idx.length,
  monthMean: runTs('Month Name', 'Avg', 'mean_temp_c'),
  monthSum: runTs('Month Name', 'Sum', 'mean_temp_c'),
  monthMedian: runTs('Month Name', 'Median', 'mean_temp_c'),
  quarterMin: runTs('Quarter', 'Min', 'min_temp_c'),
  rawNone: runTs('None', 'Avg', 'mean_temp_c'),
  snowMin: runTs('Month Name', 'Min', 'snowfall_sum_cm'),
}};

// Categorical bar chart + adapter check
const catBase = {{
  schema_version: 1, kind: 'chart', uid: 'c2', chart_type: 'categorical',
  title: 'City Sum',
  data: {{ dimensions: ['city'], series: [{{ id: 's0', name: 'mean_temp_c', type: 'bar', values: [] }}] }},
  display: {{ theme_mode: 'light' }},
  recipe: {{
    config: {{ x: 'city', y: 'mean_temp_c', agg: 'Sum', chart_type: 'bar' }},
  }},
}};
const catRebuilt = LF.rebuildModel(catBase, payload, idx, payload);
const catOpt = AD.buildOption(catRebuilt, 800, 500);
const catPairs = catRebuilt.data.series[0].values || [];
res.cat = {{
  cats: catPairs.map(p => Array.isArray(p) ? p[0] : null),
  vals: catPairs.map(p => Array.isArray(p) ? p[1] : p),
  seriesCount: (catOpt.series || []).length,
}};

process.stdout.write(JSON.stringify(res) + '\\n');
"""
        out = _run_node(
            js,
            {
                "payload": self.js_payload,
                "date_lo": self.date_lo,
                "date_hi": self.date_hi,
                "target_cities": self.target_cities,
                "temp_lo": self.temp_lo,
                "temp_hi": self.temp_hi,
            },
        )

        # 1. Exact filtered row count
        self.assertEqual(out["filteredCount"], len(self.filtered_rows))

        # 2. Exact monthly mean, sum, and median parity against Python ground truth
        expected_months = [m for m in month_names if m in by_month]
        self.assertEqual(out["monthMean"]["cats"], expected_months)
        for m, js_val in zip(out["monthMean"]["cats"], out["monthMean"]["vals"]):
            py_mean = sum(by_month[m]) / len(by_month[m])
            self.assertAlmostEqual(js_val, py_mean, places=6, msg=f"Month mean mismatch for {m}")

        for m, js_val in zip(out["monthSum"]["cats"], out["monthSum"]["vals"]):
            self.assertAlmostEqual(js_val, sum(by_month[m]), places=5, msg=f"Month sum mismatch for {m}")

        for m, js_val in zip(out["monthMedian"]["cats"], out["monthMedian"]["vals"]):
            self.assertAlmostEqual(js_val, statistics.median(by_month[m]), places=6, msg=f"Month median mismatch for {m}")

        # 3. Quarter minimum (includes negative temperatures in March/April)
        for q, js_val in zip(out["quarterMin"]["cats"], out["quarterMin"]["vals"]):
            if q in by_quarter:
                self.assertAlmostEqual(js_val, min(by_quarter[q]), places=6, msg=f"Quarter min mismatch for {q}")

        # 4. Exact zeros preserved (snowfall_sum_cm minimum must be 0.0, not null/dropped)
        for m, js_val in zip(out["snowMin"]["cats"], out["snowMin"]["vals"]):
            self.assertIsNotNone(js_val)
            self.assertEqual(js_val, 0.0, f"Expected exact 0.0 min snowfall in {m}")

        # 5. Raw None granularity preserves exact filtered date range and finite values
        raw_cats = out["rawNone"]["cats"]
        raw_vals = out["rawNone"]["vals"]
        self.assertGreater(len(raw_cats), 100)
        self.assertEqual(len(raw_cats), len(raw_vals))
        self.assertGreaterEqual(min(raw_cats)[:10], self.date_lo)
        self.assertLessEqual(max(raw_cats)[:10], self.date_hi)
        self.assertTrue(all(isinstance(v, (int, float)) and math.isfinite(v) for v in raw_vals))
        self.assertEqual(out["rawNone"]["lightSeries"], 1)
        self.assertEqual(out["rawNone"]["darkSeries"], 1)

        # 6. Categorical bar exact parity
        self.assertEqual(out["cat"]["seriesCount"], 1)
        js_cat_map = dict(zip(out["cat"]["cats"], out["cat"]["vals"]))
        for city, exp_sum in by_city_sum.items():
            self.assertIn(city, js_cat_map)
            self.assertAlmostEqual(js_cat_map[city], exp_sum, places=5, msg=f"City sum mismatch for {city}")

    def test_exported_html_runtime_inline_worker_on_real_weather_rows(self) -> None:
        """Execute echarts_export._LIVE_UPDATE_JS inline-worker fallback on real weather rows in Node."""
        import modules.echarts_export as ee

        sub_rows = self.raw_rows[:1500]
        payload = {
            "columns": ["city", "date", "mean_temp_c"],
            "rows": [
                [r["city"] for r in sub_rows],
                [r["date"] for r in sub_rows],
                [float(r["mean_temp_c"]) for r in sub_rows],
            ],
            "dtypes": {"city": "string", "date": "datetime", "mean_temp_c": "number"},
            "total_rows": len(sub_rows),
        }
        lo_date, hi_date = "2025-04-01", "2025-06-30"
        expected_rows = [r for r in sub_rows if lo_date <= r["date"] <= hi_date]
        expected_dates = sorted({r["date"] for r in expected_rows})
        self.assertGreater(len(expected_dates), 20)

        live_script = (
            ee._LIVE_UPDATE_JS.replace("<script>", "")
            .replace("</script>", "")
            .replace("__WORKER_SOURCE__", '""')
        )
        js = f"""
const fs = require('fs');
const vm = require('vm');
const inp = JSON.parse(fs.readFileSync(0, 'utf8'));
const lfSrc = fs.readFileSync({json.dumps(str(BACKEND_DIR / 'assets/echarts/lytrize_live_filter.js'))}, 'utf8');

const metaObj = {{
  slicers: [{{
    uid: 'sl-1', column: 'date', widget: 'slider', kind: 'range', scope: 'report',
    spec: {{ kind: 'range', column: 'date', bounds_kind: 'datetime', min: '2025-01-01', max: '2025-12-31', low: inp.lo, high: inp.hi }},
  }}],
  kpis: [], specs: {{}}, pages: {{}}, total_rows: inp.payload.total_rows, n_columns: 3, pushdown: false,
}};
const modelsObj = {{
  '0': {{
    schema_version: 1, kind: 'chart', uid: 'c1', chart_type: 'time_series',
    data: {{ dimensions: ['date'], series: [{{ id: 's0', name: 'mean_temp_c', type: 'line', values: [] }}] }},
    recipe: {{ config: {{ x: 'date', y: 'mean_temp_c', date_part: 'None', agg: 'Avg' }} }},
  }},
}};
const lowInput = {{
  type: 'range', value: String(Date.parse(inp.lo + 'T00:00:00Z')),
  min: String(Date.parse('2025-01-01T00:00:00Z')), max: String(Date.parse('2025-12-31T00:00:00Z')),
  dataset: {{ lyUid: 'sl-1' }},
  getAttribute(k) {{ return ({{ 'data-ly-slicer': '0', 'data-ly-uid': 'sl-1', 'data-ly-role': 'low', 'data-ly-epoch': '1' }})[k] || null; }},
  addEventListener() {{}},
}};
const highInput = {{
  type: 'range', value: String(Date.parse(inp.hi + 'T00:00:00Z')),
  min: String(Date.parse('2025-01-01T00:00:00Z')), max: String(Date.parse('2025-12-31T00:00:00Z')),
  dataset: {{ lyUid: 'sl-1' }},
  getAttribute(k) {{ return ({{ 'data-ly-slicer': '0', 'data-ly-uid': 'sl-1', 'data-ly-role': 'high', 'data-ly-epoch': '1' }})[k] || null; }},
  addEventListener() {{}},
}};
let applied = null;
const els = {{
  'lytrize-data': {{ textContent: JSON.stringify(inp.payload), getAttribute() {{ return null; }} }},
  'lytrize-live-meta': {{ textContent: JSON.stringify(metaObj) }},
  'chart-models': {{ textContent: JSON.stringify(modelsObj) }},
  'ly-live-banner': {{ textContent: '' }},
}};
const ctx = {{
  console, setTimeout, clearTimeout,
  requestAnimationFrame: (fn) => setTimeout(fn, 0),
  Blob: function() {{}},
  URL: {{ createObjectURL: () => 'blob:null/blocked', revokeObjectURL: () => {{}} }},
  Worker: function() {{ throw new Error('SecurityError: file:// worker blocked'); }},
  document: {{
    readyState: 'complete',
    getElementById: (id) => els[id] || null,
    querySelectorAll: (sel) => sel === '[data-ly-slicer]' ? [lowInput, highInput] : [],
    querySelector: () => null,
    addEventListener: () => {{}},
  }},
  addEventListener: () => {{}},
  __lytrizeApplyModel(id, model) {{ applied = model; }},
}};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.runInNewContext(lfSrc, ctx);
vm.runInNewContext(inp.liveSrc, ctx);
setTimeout(() => {{
  const vals = applied && applied.data && applied.data.series && applied.data.series[0] ? applied.data.series[0].values : [];
  console.log(JSON.stringify({{
    applied: !!applied,
    pts: vals.length,
    firstDate: vals.length ? String(vals[0][0]).slice(0, 10) : '',
    lastDate: vals.length ? String(vals[vals.length - 1][0]).slice(0, 10) : '',
  }}));
}}, 220);
"""
        out = _run_node(js, {"payload": payload, "lo": lo_date, "hi": hi_date, "liveSrc": live_script})
        self.assertTrue(out["applied"], "Inline worker fallback did not apply filtered model")
        self.assertEqual(out["pts"], len(expected_rows))
        self.assertEqual(out["firstDate"], expected_dates[0])
        self.assertEqual(out["lastDate"], expected_dates[-1])


@unittest.skipUnless(HAS_NODE, "Node.js required for geo CSV JS live-filter tests")
class TestRealGeoFixturesLiveFilterAndAdapter(unittest.TestCase):
    """Verify JS live filtering on real messy-filename geo CSVs (Unicode slash, minute timestamps)."""

    def test_routes_minute_timestamps_and_unicode_filename(self) -> None:
        self.assertTrue(ROUTES_CSV.is_file(), f"Missing fixture: {ROUTES_CSV}")
        cols, raw_rows = _load_csv_columns(
            ROUTES_CSV, ["route_id", "timestamp", "packages", "leg_km", "status"]
        )
        self.assertEqual(len(raw_rows), 158)
        target_status = raw_rows[0]["status"]
        expected_rows = [r for r in raw_rows if r["status"] == target_status]

        js = f"""
const fs = require('fs');
const vm = require('vm');
const ctx = {{ console, document: {{}}, navigator: {{}} }};
ctx.window = ctx; ctx.self = ctx; ctx.globalThis = ctx;
vm.runInNewContext(fs.readFileSync({json.dumps(str(BACKEND_DIR / 'assets/echarts/lytrize_live_filter.js'))}, 'utf8'), ctx);
const inp = JSON.parse(fs.readFileSync(0, 'utf8'));
const LF = ctx.LytrizeLiveFilter;
const slicers = [{{
  uid: 'st', column: 'status', widget: 'dropdown', kind: 'in', scope: 'report',
  spec: {{ kind: 'in', column: 'status' }},
}}];
const idx = LF.filterRowIndexes(inp.payload, slicers, {{ st: [inp.status] }}, 'c1', {{}}, null);
const base = {{
  schema_version: 1, kind: 'chart', uid: 'c1', chart_type: 'time_series', title: 'Route Packages',
  data: {{ dimensions: ['timestamp'], series: [{{ id: 's0', name: 'packages', type: 'line', values: [] }}] }},
  display: {{ theme_mode: 'light' }},
  recipe: {{
    config: {{ x: 'timestamp', y: 'packages', date_part: 'None', agg: 'Sum' }},
  }},
}};
const rebuilt = LF.rebuildModel(base, inp.payload, idx, inp.payload);
const pairs = rebuilt ? rebuilt.data.series[0].values : [];
  console.log(JSON.stringify({{
  filtered: idx.length,
  pts: pairs.length,
  totalPkg: pairs.reduce((a, p) => a + (Array.isArray(p) ? p[1] : p), 0),
  }}));
"""
        out = _run_node(
            js,
            {
                "payload": {
                    "columns": ["route_id", "timestamp", "packages", "leg_km", "status"],
                    "rows": [
                        cols["route_id"],
                        cols["timestamp"],
                        [float(v) for v in cols["packages"]],
                        [float(v) for v in cols["leg_km"]],
                        cols["status"],
                    ],
                    "dtypes": {
                        "route_id": "string",
                        "timestamp": "datetime",
                        "packages": "number",
                        "leg_km": "number",
                        "status": "string",
                    },
                    "total_rows": len(raw_rows),
                },
                "status": target_status,
            },
        )
        self.assertEqual(out["filtered"], len(expected_rows))
        self.assertGreater(out["pts"], 0)
        self.assertAlmostEqual(
            out["totalPkg"],
            sum(float(r["packages"]) for r in expected_rows),
            places=5,
        )


@unittest.skipUnless(HAS_PANDAS, "pandas required for CSV sanitization check")
class TestRealFixtureCsvSanitizationOnWeatherData(unittest.TestCase):
    """Verify CSV formula neutralization on real weather rows with negative temps and injected payloads."""

    def test_negative_temps_preserved_while_formula_payloads_neutralized(self) -> None:
        import pandas as pd

        src = (REPO_ROOT / "desktop" / "pages" / "upload_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src, filename="upload_page.py")
        nodes = []
        for node in tree.body:
            if isinstance(node, ast.Assign):
                if any(isinstance(t, ast.Name) and t.id == "_CSV_FORMULA_PREFIXES" for t in node.targets):
                    nodes.append(node)
            elif isinstance(node, ast.FunctionDef) and node.name in ("_neutralize_csv_cell", "_sanitize_df_for_csv"):
                nodes.append(node)
        ns: dict[str, Any] = {"Any": object, "log": logging.getLogger("test_r296")}
        exec(compile(ast.Module(body=nodes, type_ignores=[]), "upload_page.py", "exec"), ns)
        neutralize_cell = ns["_neutralize_csv_cell"]
        sanitize_df = ns["_sanitize_df_for_csv"]

        df = pd.read_csv(WEATHER_CSV, nrows=50)
        neg_vals = [v for v in df["min_apparent_temp_c"].tolist() if isinstance(v, (int, float)) and v < 0]
        self.assertGreater(len(neg_vals), 0)
        for nv in neg_vals:
            self.assertEqual(neutralize_cell(nv), nv)
            self.assertEqual(neutralize_cell(str(nv)), str(nv))
        self.assertEqual(neutralize_cell(0), 0)
        self.assertEqual(neutralize_cell("0"), "0")

        # Real attack payloads including leading whitespace and newline bypasses
        for payload in ("=CMD|'/C calc'!A0", "\n=1+1", " \t+SUM(A1:A5)", "@SUM(1,2)", "-1+2"):
            cleaned = neutralize_cell(payload)
            self.assertTrue(
                str(cleaned).startswith("'"),
                f"Formula payload {payload!r} was not neutralized (got {cleaned!r})",
            )

        # Full DataFrame round-trip with injected column header + cell + real negative weather numbers
        df_attack = df[["city", "min_apparent_temp_c"]].head(5).copy()
        df_attack.columns = ["=HYPERLINK(\"http://evil\")", "min_apparent_temp_c"]
        df_attack.iloc[1, 0] = "\n=CMD|'/C calc'!A0"
        sanitized = sanitize_df(df_attack)
        self.assertTrue(str(sanitized.columns[0]).startswith("'"))
        self.assertTrue(str(sanitized.iloc[1, 0]).startswith("'"))
        # Numeric column values (including negative temps) must remain untouched
        self.assertEqual(sanitized["min_apparent_temp_c"].tolist(), df_attack["min_apparent_temp_c"].tolist())


@unittest.skipUnless(HAS_POLARS, "polars required for backend engine, chart, and metric fixture tests")
class TestRealFixturePolarsPipelineAndParity(unittest.TestCase):
    """End-to-end Polars engine, Excel loader, slicer pushdown, chart builders, and LyCalc metrics on real fixtures."""

    def test_load_weather_csv_and_coffee_xlsx_real_counts(self) -> None:
        from services.data_engine import read_excel_fast
        from services.polars_engine import open_csv

        ds_w = open_csv(str(WEATHER_CSV))
        df_w = ds_w.frame.collect()
        self.assertEqual(df_w.height, 14840)
        self.assertEqual(len([c for c in df_w.columns if c != ds_w.row_id]), 42)
        self.assertIn("date", df_w.columns)
        self.assertIn("mean_temp_c", df_w.columns)

        # Coffee Shop Sales.xlsx has 149,116 data rows + 2 trailing blank header columns + native date/time
        df_c = read_excel_fast(str(COFFEE_XLSX))
        self.assertGreaterEqual(df_c.height, 149000)
        self.assertIn("transaction_date", df_c.columns)
        self.assertIn("unit_price", df_c.columns)
        self.assertIn("store_location", df_c.columns)

    def test_polars_slicer_pushdown_and_all_core_charts_on_weather_csv(self) -> None:
        import polars as pl
        from modules.chart_model import validate_chart_model
        from services.polars_chart_service import (
            build_categorical_charts,
            build_correlation_chart,
            build_data_table_chart,
            build_matrix_heatmap_chart,
            build_matrix_table_chart,
            build_pie_chart,
            build_statistical_charts,
            build_time_series_chart,
        )
        from services.filter_service import apply_specs
        from services.polars_engine import ensure_dataset, open_csv

        ds = open_csv(str(WEATHER_CSV))
        df = ds.frame.collect()
        cities = sorted(df.get_column("city").unique().to_list())[:3]
        specs = [
            {"column": "date", "kind": "range", "bounds_kind": "datetime", "low": "2025-03-01", "high": "2025-08-31"},
            {"column": "city", "kind": "in", "values": cities},
            {"column": "mean_temp_c", "kind": "range", "bounds_kind": "number", "low": -5.0, "high": 25.0},
        ]
        filtered = apply_specs(df, specs)
        gt = df.filter(
            (pl.col("date").cast(pl.String).str.slice(0, 10) >= "2025-03-01")
            & (pl.col("date").cast(pl.String).str.slice(0, 10) <= "2025-08-31")
            & pl.col("city").is_in(cities)
            & (pl.col("mean_temp_c") >= -5.0)
            & (pl.col("mean_temp_c") <= 25.0)
        )
        self.assertEqual(filtered.height, gt.height)
        self.assertAlmostEqual(
            float(filtered.get_column("mean_temp_c").sum()),
            float(gt.get_column("mean_temp_c").sum()),
            places=5,
        )

        ds_f = ensure_dataset(filtered)
        models = [
            build_time_series_chart(ds_f, {"x": "date", "y": "mean_temp_c", "date_part": "None", "agg": "Avg"}),
            build_time_series_chart(ds_f, {"x": "date", "y": "mean_temp_c", "date_part": "Month Name", "agg": "Avg"}),
            build_pie_chart(ds_f, {"x": "city", "y": "precipitation_sum_mm", "agg": "Sum"}),
            build_matrix_heatmap_chart(ds_f, {"index": "city", "columns": "country", "values": "mean_temp_c", "agg": "Avg"}),
            build_matrix_table_chart(ds_f, {"index": "city", "columns": "country", "values": "mean_temp_c", "agg": "Sum"}),
            build_correlation_chart(ds_f, {"columns": ["max_temp_c", "min_temp_c", "mean_temp_c", "precipitation_sum_mm"]}),
            build_data_table_chart(ds_f, {"columns": ["city", "date", "mean_temp_c"], "limit": 50}),
        ]
        models.extend(build_categorical_charts(ds_f, {"x": "city", "y": "mean_temp_c", "agg": "Avg", "type": "bar"}))
        models.extend(build_statistical_charts(ds_f, {"x_cols": ["city"], "y_cols": ["mean_temp_c"]}))

        for m in models:
            validated = validate_chart_model(m)
            dumped = json.dumps(validated, allow_nan=False)
            self.assertGreater(len(dumped), 20)

    def test_semantic_metrics_exact_parity_on_weather_csv(self) -> None:
        import polars as pl
        from services.polars_engine import open_csv
        from services.semantic_query_planner import evaluate_metric_scalar

        df = open_csv(str(WEATHER_CSV)).frame.collect()
        first_city = sorted(df.get_column("city").unique().to_list())[0]

        val_sum = evaluate_metric_scalar(df, "SUM(precipitation_sum_mm)")
        self.assertAlmostEqual(float(val_sum), float(df.get_column("precipitation_sum_mm").sum()), places=4)

        val_div = evaluate_metric_scalar(df, "DIVIDE(SUM(rain_sum_mm), SUM(precipitation_sum_mm))")
        exp_div = float(df.get_column("rain_sum_mm").sum()) / float(df.get_column("precipitation_sum_mm").sum())
        self.assertAlmostEqual(float(val_div), exp_div, places=6)

        val_calc = evaluate_metric_scalar(df, f'CALCULATE(AVG(mean_temp_c), city == "{first_city}")')
        exp_calc = float(df.filter(pl.col("city") == first_city).get_column("mean_temp_c").mean())
        self.assertAlmostEqual(float(val_calc), exp_calc, places=6)

        val_dc = evaluate_metric_scalar(df, "COUNT_DISTINCT(city)")
        self.assertEqual(int(val_dc), int(df.get_column("city").n_unique()))


@unittest.skipUnless(HAS_POLARS, "polars required for geo_engine and map chart tests")
class TestRealFixtureGeoEngineAndMaps(unittest.TestCase):
    """Exercise geo_engine and polars_map_chart_service across all 4 real geo fixtures."""

    def test_geometry_csv_all_100_wkt_polygons_parse_valid(self) -> None:
        from services.geo_engine import parse_wkt_or_geojson_geometry

        parsed_count = 0
        with GEOMETRY_CSV.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                geom = parse_wkt_or_geojson_geometry(row["geometry"])
                self.assertIsInstance(geom, dict)
                self.assertEqual(geom.get("type"), "Polygon")
                ring = geom["coordinates"][0]
                self.assertGreaterEqual(len(ring), 4)
                self.assertEqual(ring[0], ring[-1], "Polygon ring must be closed")
                for lon, lat in ring:
                    self.assertTrue(-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0)
                parsed_count += 1
        self.assertEqual(parsed_count, 100)

    def test_map_plot_builder_on_extruded_od_arcs_and_routes(self) -> None:
        from modules.chart_model import validate_chart_model
        from services.polars_engine import open_csv
        from services.polars_map_chart_service import build_map_plot_chart

        ds_ext = open_csv(str(EXTRUDED_CSV))
        self.assertEqual(ds_ext.frame.collect().height, 150)
        m_ext = build_map_plot_chart(
            ds_ext,
            {"map_mode": "scatter", "lat_col": "lat", "lon_col": "lon", "value_col": "revenue_usd", "label_col": "state"},
        )
        if m_ext is not None:
            json.dumps(validate_chart_model(m_ext), allow_nan=False)

        ds_od = open_csv(str(OD_ARCS_CSV))
        self.assertEqual(ds_od.frame.collect().height, 130)
        m_od = build_map_plot_chart(
            ds_od,
            {
                "map_mode": "od_arcs",
                "origin_lat_col": "origin_lat",
                "origin_lon_col": "origin_lon",
                "dest_lat_col": "dest_lat",
                "dest_lon_col": "dest_lon",
                "value_col": "flow_volume",
            },
        )
        if m_od is not None:
            json.dumps(validate_chart_model(m_od), allow_nan=False)

        ds_rt = open_csv(str(ROUTES_CSV))
        self.assertEqual(ds_rt.frame.collect().height, 158)
        m_rt = build_map_plot_chart(
            ds_rt,
            {
                "map_mode": "routes",
                "lat_col": "lat",
                "lon_col": "lon",
                "route_id_col": "route_id",
                "order_col": "stop_seq",
                "value_col": "packages",
            },
        )
        if m_rt is not None:
            json.dumps(validate_chart_model(m_rt), allow_nan=False)


@unittest.skipUnless(HAS_PYSIDE6, "PySide6 required for Qt settings lifecycle tests")
class TestRealFixtureQtAllSettingsLifecycle(unittest.TestCase):
    """Test all 19 analysis_settings subclasses on real weather schema, including deleted-widget resilience."""

    def test_all_settings_subclasses_live_and_deleted_container_resilience(self) -> None:
        from PySide6.QtWidgets import QApplication
        from desktop.widgets.analysis_settings import _REGISTRY

        app = QApplication.instance() or QApplication([])
        self.assertIsNotNone(app)

        with WEATHER_CSV.open("r", encoding="utf-8", newline="") as fh:
            all_cols = next(csv.reader(fh))
        cat_cols = ["city", "country"]
        dt_cols = ["date"]
        num_cols = [c for c in all_cols if c not in {"city", "country", "date"}]

        # Test every registered settings subclass automatically
        seen = set()
        subclasses = []
        for cls in _REGISTRY.values():
            if cls not in seen:
                seen.add(cls)
                subclasses.append(cls)
        self.assertGreaterEqual(len(subclasses), 16)
        sample_layout = {"title": "Weather Audit", "table_header_labels": {"Amsterdam": "AMS"}}
        sample_typo = {"family": "Inter", "header_size": 18, "header_color": "auto"}

        for cls in subclasses:
            with self.subTest(settings=cls.__name__):
                w = cls()
                w.set_context(
                    num_cols=num_cols,
                    cat_cols=cat_cols,
                    dt_cols=dt_cols,
                    palette_names=["Warm Sunset", "Cool Blues"],
                    all_cols=all_cols,
                )
                g = w.build_generate()
                lay = w.build_layout()
                typ = w.build_typography()
                w.prefill_layout(sample_layout)
                w.prefill_typography(sample_typo)
                c_lay = w.collect_layout()
                c_typ = w.collect_typography()
                self.assertEqual(c_lay.get("title"), "Weather Audit")
                self.assertEqual(c_typ.get("header_size"), 18)

                # Destroy containers and confirm prefill/collect never raise RuntimeError
                del g, lay, typ
                w.prefill_layout(sample_layout)
                w.prefill_typography(sample_typo)
                w.collect_layout()
                w.collect_typography()


if __name__ == "__main__":
    unittest.main()
