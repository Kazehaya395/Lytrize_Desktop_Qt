"""Regression test for R190 Phase 3: automated performance, memory and WCAG contrast gate."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "perf_gate.py"


class TestPhase3PerfGateR190(unittest.TestCase):
    def test_perf_gate_cli_json_passes_all_core_budgets(self) -> None:
        self.assertTrue(SCRIPT.is_file(), f"Missing {SCRIPT}")
        res = subprocess.run(
            [sys.executable, str(SCRIPT), "--json", "--no-browser"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 0, f"perf_gate failed:\n{res.stdout}\n{res.stderr}")
        payload = json.loads(res.stdout)
        self.assertTrue(payload["ok"])
        names = {g["name"]: g["status"] for g in payload["gates"]}
        for required in (
            "board_history_gif_budget",
            "media_asset_store_budget",
            "lttb_downsampling_budget",
            "js_syntax_and_fast_paths",
            "wcag_chart_contrast",
        ):
            self.assertIn(required, names)
            self.assertEqual(names[required], "PASS", f"Gate {required} did not pass: {payload}")


if __name__ == "__main__":
    unittest.main()
