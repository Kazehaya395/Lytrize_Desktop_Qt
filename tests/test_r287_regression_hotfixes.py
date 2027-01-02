"""Regression hotfix tests for R287 (7 critical regressions & blockers)."""
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR287RegressionHotfixes(unittest.TestCase):
    def test_sec04_addon_manager_os_import_and_skip_pinned_pyarrow(self):
        from services import addon_manager

        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(addon_manager, "get_lytrize_system_dir", return_value=Path(td)):
                root = addon_manager.addons_root()
                self.assertTrue(root.is_dir())

        with mock.patch.object(addon_manager, "_module_available", side_effect=lambda m: m == "pyarrow"):
            eff = addon_manager._effective_packages(
                ("snowflake-connector-python>=3.12.0,<5.0.0", "pyarrow>=18.0.0,<24.0.0")
            )
            self.assertEqual(eff, ("snowflake-connector-python>=3.12.0,<5.0.0",))

    def test_sec06_bundled_plugins_allowed_on_0777_external_blocked(self):
        from services import connector_plugins

        # Bundled plugin on 0o777 mount must NOT raise PermissionError
        bundled_path = ROOT / "plugins" / "duckdb.py"
        if bundled_path.is_file():
            connector_plugins._check_plugin_permissions(bundled_path)

        # External plugin on 0o777 MUST raise PermissionError unless env override is set
        if os.name == "posix":
            with tempfile.TemporaryDirectory() as td:
                ext = Path(td) / "ext_conn.py"
                ext.write_text("# test\n", encoding="utf-8")
                os.chmod(ext, 0o777)
                with mock.patch.dict(os.environ, {"LYTRIZE_ALLOW_WORLD_WRITABLE_PLUGINS": ""}, clear=False):
                    with self.assertRaises(PermissionError):
                        connector_plugins._check_plugin_permissions(ext)

    def test_dc12_downsampling_exact_max_points_and_25_series(self):
        from services.downsampling import downsample_chart_model

        # 1. 2-series 50k (mirrors perf_gate.py): exact 4000 points + both spikes preserved
        n = 50_000
        s0 = [[f"t{i}", float(i % 10)] for i in range(n)]
        s0[25_000][1] = 999.0
        s1 = [[f"t{i}", float(i % 5)] for i in range(n)]
        s1[12_345][1] = 9999.0
        m2 = {
            "chart_type": "time_series",
            "data": {"series": [{"id": "s0", "values": s0}, {"id": "s1", "values": s1}]},
            "display": {},
        }
        out2 = downsample_chart_model(m2, max_points=4000)
        self.assertEqual(len(out2["data"]["series"][0]["values"]), 4000)
        self.assertEqual(len(out2["data"]["series"][1]["values"]), 4000)
        self.assertIn(999.0, [p[1] for p in out2["data"]["series"][0]["values"]])
        self.assertIn(9999.0, [p[1] for p in out2["data"]["series"][1]["values"]])

        # 2. 25-series with max_points=60 must stay 60 points (never collapse to 3)
        m25 = {
            "chart_type": "line",
            "data": {
                "x": list(range(500)),
                "series": [{"id": f"s{k}", "values": [float((i + k) % 20) for i in range(500)]} for k in range(25)],
            },
            "display": {},
        }
        out25 = downsample_chart_model(m25, max_points=60)
        self.assertEqual(len(out25["data"]["series"][0]["values"]), 60)
        self.assertEqual(len(out25["data"]["x"]), 60)

    def test_sec07_metric_engine_diamond_dag_terminates_fast(self):
        from services.metric_engine import MetricSyntaxError, compile_metric
        from services.semantic_model import MetricSpec, SemanticCatalog

        cat = SemanticCatalog()
        cat.add_metric(MetricSpec(id="m0", name="M0", formula="SUM(Revenue)"))
        for i in range(1, 25):
            cat.add_metric(MetricSpec(id=f"m{i}", name=f"M{i}", formula=f"[M{i-1}] + [M{i-1}]"))

        t0 = time.monotonic()
        with self.assertRaises(MetricSyntaxError):
            compile_metric(cat.get("m24"), {"Sales": {"Revenue": "Float64"}}, catalog=cat, default_table="Sales")
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 1.0, f"Diamond DAG took too long: {elapsed:.2f}s")

    def test_sec07_dc11_date_add_unit_bounds_and_dc01_get_frame(self):
        ee = (ROOT / "backend/services/expression_engine.py").read_text(encoding="utf-8")
        self.assertIn("lim, suffix = 1_000, \"y\"", ee)
        self.assertIn("exceeds safe range", ee)

        rm = (ROOT / "backend/services/relationship_model.py").read_text(encoding="utf-8")
        self.assertNotIn("self._df_for(", rm)
        self.assertIn("_base_df = self.get_frame(base_table)", rm)

    def test_doc32_main_js_viewport_and_doc23_about_toc(self):
        mjs = (ROOT / "docs/website/assets/js/main.js").read_text(encoding="utf-8")
        self.assertNotIn("stage.querySelectorAll", mjs)
        self.assertIn('viewport.querySelectorAll(".shot-doc-link")', mjs)

        about = (ROOT / "docs/website/about.html").read_text(encoding="utf-8")
        toc_block = about.split('<aside class="docs-toc"', 1)[1].split("</aside>", 1)[0]
        self.assertNotIn("D3 &amp; Bundled OFL Fonts", toc_block)
        lic_block = about.split('id="licenses"', 1)[1].split("</section>", 1)[0]
        self.assertIn("D3 Utilities", lic_block)


if __name__ == "__main__":
    unittest.main()
