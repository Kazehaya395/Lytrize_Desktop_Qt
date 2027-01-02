"""Regression tests for R285 Wave 2 production audit fixes (SEC, DC, QT, REL, DOC)."""

from __future__ import annotations

import ast
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestR285Wave2AuditFixes(unittest.TestCase):
    def test_sec04_addon_manager_pins_and_no_upgrade(self):
        src = (ROOT / "backend/services/addon_manager.py").read_text(encoding="utf-8")
        self.assertNotIn('"--upgrade"', src)
        self.assertIn("0o700", src)
        self.assertIn("<5.0.0", src)

    def test_sec06_connector_plugins_bundled_active_and_world_writable_guard(self):
        src = (ROOT / "backend/services/connector_plugins.py").read_text(encoding="utf-8")
        self.assertIn("LYTRIZE_ALLOW_WORLD_WRITABLE_PLUGINS", src)

    def test_sec07_metric_engine_memo_and_budget(self):
        src = (ROOT / "backend/services/metric_engine.py").read_text(encoding="utf-8")
        self.assertIn("_memo", src)
        self.assertIn("_budget", src)
        self.assertIn("Metric expansion budget exceeded", src)

    def test_sec07_dc11_dc30_expression_engine_hardening(self):
        src = (ROOT / "backend/services/expression_engine.py").read_text(encoding="utf-8")
        self.assertIn("min(100_000, max(1,", src)
        self.assertIn("exceeds safe range", src)
        self.assertIn('elif unit in ("w", "wk", "week", "weeks"):', src)
        self.assertIn("604800.0", src)
        self.assertIn('elif unit in ("s", "sec", "secs", "second", "seconds"):', src)
        self.assertIn("Unsupported DATE_DIFF unit", src)
        self.assertIn("not literal", src)

    def test_sec08_db_credential_store_domain_separation_and_v1_compat(self):
        from services import db_credential_store as store

        key = b"\x42" * 32
        plaintext = b'{"host":"db.example.com","password":"secret"}'
        # Force fallback path by encrypting a v1 legacy blob manually and decrypting
        nonce = b"\x11" * 12
        stream = store._keystream(key, nonce, len(plaintext))
        ct = bytes(a ^ b for a, b in zip(plaintext, stream))
        mac = hmac.new(key, b"lytrize-db-creds-v1" + nonce + ct, hashlib.sha256).digest()
        v1_blob = json.dumps({
            "v": 1,
            "alg": "sha256ctr-hmac",
            "n": base64.b64encode(nonce).decode("ascii"),
            "c": base64.b64encode(ct).decode("ascii"),
            "m": base64.b64encode(mac).decode("ascii"),
        }).encode("utf-8")
        self.assertEqual(store._decrypt(v1_blob, key), plaintext)

        # Verify v2 domain-separated path works
        enc_key = hmac.new(key, b"lytrize-db-creds-enc-v2", hashlib.sha256).digest()
        mac_key = hmac.new(key, b"lytrize-db-creds-mac-v2", hashlib.sha256).digest()
        self.assertNotEqual(enc_key, mac_key)
        stream2 = store._keystream(enc_key, nonce, len(plaintext))
        ct2 = bytes(a ^ b for a, b in zip(plaintext, stream2))
        mac2 = hmac.new(mac_key, b"lytrize-db-creds-v2" + nonce + ct2, hashlib.sha256).digest()
        v2_blob = json.dumps({
            "v": 2,
            "alg": "sha256ctr-hmac-v2",
            "n": base64.b64encode(nonce).decode("ascii"),
            "c": base64.b64encode(ct2).decode("ascii"),
            "m": base64.b64encode(mac2).decode("ascii"),
        }).encode("utf-8")
        self.assertEqual(store._decrypt(v2_blob, key), plaintext)

    def test_sec09_dc24_echarts_export_kpi_font_and_opacity_default(self):
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        self.assertIn("Number(s[key]==null?100:s[key])/100", src)
        self.assertIn("Number(s.ex_bg_image_opacity==null?100:s.ex_bg_image_opacity)/100", src)
        self.assertIn('re.sub(r"[^A-Za-z0-9 _,-]", "", str(kpi_font))', src)

    def test_sec10_duckdb_lock_configuration_and_msgraph_tenant_quote(self):
        de = (ROOT / "backend/services/data_engine.py").read_text(encoding="utf-8")
        self.assertIn("SET lock_configuration = true", de)
        mg = (ROOT / "backend/services/cloud_connectors/msgraph_provider.py").read_text(encoding="utf-8")
        self.assertIn("urllib.parse.quote(", mg)

    def test_dc14_dc22_kpi_service_shorten_rollover_and_neg_zero(self):
        # Extract _shorten and fmt_pct via AST so test runs even without polars
        src = (ROOT / "backend/services/kpi_service.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        ns = {"math": __import__("math"), "_UNIT_STEPS": (("T", 1e12), ("B", 1e9), ("M", 1e6), ("K", 1e3))}
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name in ("_shorten", "fmt_pct"):
                mod = ast.Module(body=[node], type_ignores=[])
                ast.fix_missing_locations(mod)
                exec(compile(mod, "kpi_service_subset", "exec"), ns)

        self.assertEqual(ns["_shorten"](999_960, "K"), "1.00M")
        self.assertEqual(ns["fmt_pct"](-0.01), "+0.0")
        self.assertEqual(ns["fmt_pct"](-0.0), "+0.0")
        self.assertEqual(ns["fmt_pct"](-1.25), "-1.2")

    def test_dc13_dc16_dc22_dc25_live_filter_js(self):
        js_path = ROOT / "backend/assets/echarts/lytrize_live_filter.js"
        src = js_path.read_text(encoding="utf-8")
        self.assertIn("if (cnt <= 0) { res = []; return; }", src)
        self.assertIn("!(lon === 0 && lat === 0)", src)
        self.assertIn("if (Math.abs(p) < 0.05) p = 0;", src)
        self.assertNotIn("numVal(payload.rows[meti2][r]) || 0", src)
        res = subprocess.run(["node", "--check", str(js_path)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_rel06_rel08_packaging_scripts(self):
        ps1 = (ROOT / "build_exe.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$MakeInstaller = $false", ps1)
        deb = (ROOT / "build_deb.sh").read_text(encoding="utf-8")
        rpm = (ROOT / "build_rpm.sh").read_text(encoding="utf-8")
        self.assertNotIn("hicolor/scalable/apps/lytrize.png", deb)
        self.assertNotIn("hicolor/scalable/apps/lytrize.png", rpm)

    def test_qt07_qt08_qt13_qt14_doc33_ui_guards(self):
        mp = (ROOT / "desktop/pages/metrics_panel.py").read_text(encoding="utf-8")
        self.assertIn("isValid", mp)
        cm = (ROOT / "desktop/pages/column_manager_panel.py").read_text(encoding="utf-8")
        self.assertIn(".head(50_000)", cm)
        sc = (ROOT / "desktop/widgets/story_card_dialog.py").read_text(encoding="utf-8")
        self.assertNotIn("*.svg", sc)

    def test_docs_wave2_hygiene(self):
        self.assertIn("7-widget slicer auto-fit", (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
        self.assertIn("84 PNG files on disk", (ROOT / "docs/ICON_INVENTORY.md").read_text(encoding="utf-8"))
        self.assertIn("0-10", (ROOT / "docs/USER_GUIDE.md").read_text(encoding="utf-8"))
        self.assertIn("filters: Optional[list[tuple[str, str, Any]]] = None", (ROOT / "docs/WRITING_DATABASE_PLUGINS.md").read_text(encoding="utf-8"))
        self.assertNotIn("_on_preview_ready", (ROOT / "docs/DEVELOPER_GUIDE.md").read_text(encoding="utf-8"))
        self.assertIn("All 30 Light and Dark desktop screenshots", (ROOT / "docs/website/assets/img/screenshots/README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
