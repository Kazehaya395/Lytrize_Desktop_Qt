"""Round 207 regression tests: A-Z Production Audit Remediation."""

from __future__ import annotations

import ast
import importlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestProductionAuditRemediationR207(unittest.TestCase):
    def test_f01_polars_engine_emits_structured_has_other_flag(self) -> None:
        src = (ROOT / "backend/services/polars_engine.py").read_text(encoding="utf-8")
        self.assertIn("has_other = False", src)
        self.assertIn("has_other = True", src)
        self.assertIn('"has_other": has_other', src)

    def test_f04_no_qthread_parent_self_across_desktop(self) -> None:
        qthread_classes = set()
        for base in ("desktop", "backend"):
            for p in (ROOT / base).rglob("*.py"):
                if p.name == "app_credentials.py":
                    continue
                tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
                for node in ast.walk(tree):
                    if isinstance(node, ast.ClassDef):
                        for b in node.bases:
                            if "QThread" in ast.unparse(b):
                                qthread_classes.add(node.name)

        offenders = []
        for p in (ROOT / "desktop").rglob("*.py"):
            tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = ast.unparse(node.func).split(".")[-1]
                    if fn in qthread_classes or fn == "QThread":
                        has_parent_self = any(
                            kw.arg == "parent" and isinstance(kw.value, ast.Name) and kw.value.id == "self"
                            for kw in node.keywords
                        )
                        if node.args and isinstance(node.args[-1], ast.Name) and node.args[-1].id == "self":
                            has_parent_self = True
                        if has_parent_self:
                            offenders.append(f"{p.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(offenders, [])

    def test_f06_no_two_arg_qtimer_singleshot_in_desktop(self) -> None:
        offenders = []
        for p in (ROOT / "desktop").rglob("*.py"):
            tree = ast.parse(p.read_text(encoding="utf-8"), str(p))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    if ast.unparse(node.func).endswith("QTimer.singleShot") and len(node.args) == 2:
                        offenders.append(f"{p.relative_to(ROOT)}:{node.lineno}")
        self.assertEqual(offenders, [])

    def test_f07_sync_engine_imports_headless_and_computes_backoff(self) -> None:
        mod = importlib.import_module("services.cloud_connectors.sync_engine")
        self.assertTrue(mod.should_notify_only(size_bytes=30 * 1024 * 1024))
        self.assertFalse(mod.should_notify_only(size_bytes=1024, row_count=100))
        b = mod.compute_backoff_seconds(60, 2, jitter_ratio=0.0)
        self.assertEqual(b, 120)

    def test_f10_custom_note_bg_opacity_defaults_to_100(self) -> None:
        src = (ROOT / "backend/modules/echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(
            "var nb=noteBgWithOpacity(cfg.bg||s.ex_not_bg,cfg.bg_opacity!=null?cfg.bg_opacity:100);",
            src,
        )

    def test_f11_no_nested_fonts_directory(self) -> None:
        self.assertFalse((ROOT / "backend/assets/fonts/fonts").exists())

    def test_f12_readme_and_changelog_updated(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("24 interactive chart", readme)
        self.assertIn("24 analysis types", readme)
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").strip()
        self.assertIn("v2.0.0", changelog)

    def test_upload_page_purged_dead_imports(self) -> None:
        src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")
        self.assertNotIn("QKeySequence", src)
        self.assertNotIn("QShortcut", src)
        self.assertNotIn("QGroupBox", src)


if __name__ == "__main__":
    unittest.main()
