"""Round 151 regression tests (Batch 1: B-02, B-03, B-04, B-09, B-10, B-11)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestBatch1NumbersAndSafetyR151(unittest.TestCase):
    def test_live_filter_js_nunique_sortp_and_slicer_sort_orders(self):
        js_path = ROOT / "backend/assets/echarts/lytrize_live_filter.js"
        src = js_path.read_text(encoding="utf-8")
        # Extract helper functions up to OPMAP and run with Node.js
        script = r"""
const fs = require("fs");
const src = fs.readFileSync(process.argv[1], "utf8");
const start = src.indexOf("function strVal(");
const end = src.indexOf("var OPMAP =");
if (start < 0 || end < 0) throw new Error("markers not found");
const chunk = src.slice(start, end);
const sandbox = {};
const fn = new Function(
  chunk + "\nreturn { aggr, sortP, distinctSlicerOptions };"
);
const api = fn();

// B-02: nunique must count distinct non-null values, not average them
const p1 = { columns: ["cat", "val"], rows: [["A", "A", "A", "B", "B"], [10, 10, 20, 30, null]] };
const resNu = api.aggr(p1, [0, 1, 2, 3, 4], "cat", "val", "nunique");
if (JSON.stringify(resNu) !== JSON.stringify([["A", 2], ["B", 1]])) {
  throw new Error("nunique mismatch: " + JSON.stringify(resNu));
}

// B-03: sortP must not sum tail values into Other for non-additive ops (mean/median/min/max/nunique)
const pairs = [["D", 40], ["C", 30], ["B", 20], ["A", 10]];
const resMean = api.sortP(pairs, "value_desc", 2, null, "mean");
if (JSON.stringify(resMean) !== JSON.stringify([["D", 40], ["C", 30]])) {
  throw new Error("sortP mean should not sum Other: " + JSON.stringify(resMean));
}
const resSum = api.sortP(pairs, "value_desc", 2, null, "sum");
if (JSON.stringify(resSum) !== JSON.stringify([["D", 40], ["C", 30], ["Other (2)", 30]])) {
  throw new Error("sortP sum should fold Other: " + JSON.stringify(resSum));
}

// B-09: distinctSlicerOptions must not throw ReferenceError when payload.sort_orders is set
const p2 = { columns: ["cat"], dtypes: { cat: "string" }, rows: [["A", "B", "C"]], sort_orders: { cat: ["C", "A", "B"] } };
const opts = api.distinctSlicerOptions(p2, { column: "cat" }, 10);
if (JSON.stringify(opts) !== JSON.stringify(["C", "A", "B"])) {
  throw new Error("distinctSlicerOptions sort_orders mismatch: " + JSON.stringify(opts));
}
console.log("JS_OK");
"""
        proc = subprocess.run(
            ["node", "-e", script, str(js_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=f"stderr={proc.stderr}\nstdout={proc.stdout}")
        self.assertIn("JS_OK", proc.stdout)

    def test_kpi_shorten_unit_scaling_monotonic(self):
        # Load _shorten directly via AST/exec so this test runs even without polars installed
        src = (ROOT / "backend/services/kpi_service.py").read_text(encoding="utf-8")
        ns: dict = {}
        start = src.index("_UNIT_STEPS =")
        end = src.index("\ndef fmt_num(")
        exec(src[start:end], ns)
        _shorten = ns["_shorten"]

        self.assertEqual(_shorten(500_000_000_000, "M"), "500.0B")
        self.assertEqual(_shorten(500_000_000_000, "T"), "500.0B")
        self.assertEqual(_shorten(73_937_969, "B"), "73.94M")
        self.assertEqual(_shorten(73_937_969, "K"), "73.94M")
        self.assertEqual(_shorten(5_000_000, "K"), "5,000K")
        self.assertEqual(_shorten(500, "K"), "")

    def test_transform_service_handles_dash_dayfirst_dates(self):
        src = (ROOT / "backend/services/transform_service.py").read_text(encoding="utf-8")
        self.assertIn('("%d/%m/%Y", "%d-%m-%Y")', src)
        self.assertIn('("%m/%d/%Y", "%m-%d-%Y")', src)
        self.assertIn(r'r"^\d{1,2}[/\-]\d{1,2}[/\-]\d{4}$"', src)
        self.assertIn('"%d-%m-%Y %H:%M"', src)
        self.assertIn('"%m-%d-%Y %H:%M"', src)

    def test_blueprint_write_is_atomic(self):
        src = (ROOT / "backend/services/blueprint_service.py").read_text(encoding="utf-8")
        self.assertIn("NamedTemporaryFile", src)
        self.assertIn("os.replace", src)

        from backend.services.blueprint_service import BLUEPRINT_FORMAT, write_blueprint_file

        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "test.lyblueprint.json"
            bp = {"format": BLUEPRINT_FORMAT, "schema_version": 2, "contains_data": False}
            written = write_blueprint_file(bp, target)
            self.assertEqual(written, target)
            loaded = json.loads(target.read_text(encoding="utf-8"))
            self.assertEqual(loaded["format"], BLUEPRINT_FORMAT)
            # Ensure no leftover .tmp files
            self.assertEqual(list(Path(td).glob("*.tmp")), [])


if __name__ == "__main__":
    unittest.main()
