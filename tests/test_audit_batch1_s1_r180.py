"""Round 180 regression tests (Batch 1: S1 security & data correctness)."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


class TestAuditBatch1S1R180(unittest.TestCase):
    """Behavioural checks for Batch 1 S1 security and correctness fixes."""

    def test_f03_notes_css_colors_reject_style_breakout(self) -> None:
        from backend.modules.echarts_export import board_to_html

        doc = {
            "version": 1,
            "metadata": {"width": 1200, "height": 700},
            "style": {"background": "#ffffff", "card": "#ffffff", "border": "#d4dbe7", "text": "#111827", "accent": "#4f46e5"},
            "background": {"color": "#ffffff"},
            "objects": [],
        }
        malicious_bd = "#000}</style><script>alert(1)</script><style>"
        malicious_bg = "red;background:url(javascript:alert(2))"
        html = board_to_html(
            doc,
            report_style={
                "ex_not_bd": malicious_bd,
                "ex_not_bg": malicious_bg,
                "ex_not_bg_opacity": 100,
            },
        )
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("javascript:alert(2)", html)
        self.assertIn("border:1px solid #d4dbe7", html)

    def test_f03_notes_css_colors_allow_valid_values(self) -> None:
        from backend.modules.echarts_export import board_to_html

        doc = {
            "version": 1,
            "metadata": {"width": 1200, "height": 700},
            "style": {"background": "#ffffff", "card": "#ffffff", "border": "#d4dbe7", "text": "#111827", "accent": "#4f46e5"},
            "background": {"color": "#ffffff"},
            "objects": [],
        }
        html = board_to_html(
            doc,
            report_style={
                "ex_not_bd": "#334155",
                "ex_not_bg": "#f8fafc",
                "ex_not_bg_opacity": 80,
            },
        )
        self.assertIn("border:1px solid #334155", html)
        self.assertIn("background:rgba(248,250,252,0.800);", html)

    def test_f24_user_home_plugins_require_opt_in(self) -> None:
        from backend.services.connector_plugins import _DEFAULT_USER_DIR, plugin_dirs

        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("LYTRIZE_ALLOW_CUSTOM_PLUGINS", None)
            os.environ.pop("LYTRIZE_PLUGIN_DIRS", None)
            dirs_default = plugin_dirs()
            self.assertNotIn(_DEFAULT_USER_DIR, dirs_default)

        with patch.dict(os.environ, {"LYTRIZE_ALLOW_CUSTOM_PLUGINS": "1"}, clear=False):
            dirs_opt_in = plugin_dirs()
            self.assertIn(_DEFAULT_USER_DIR, dirs_opt_in)

    def test_f04_pandas_csv_sanitizer_neutralizes_formulas(self) -> None:
        import ast
        import logging
        import pandas as pd

        src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        wanted = {"_CSV_FORMULA_PREFIXES", "_neutralize_csv_cell", "_sanitize_df_for_csv"}
        selected = [
            n
            for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in wanted)
            or (
                isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id in wanted for t in n.targets)
            )
        ]
        ns: dict = {"Any": object, "log": logging.getLogger("test_r180")}
        mod = ast.Module(body=selected, type_ignores=[])
        ast.fix_missing_locations(mod)
        exec(compile(mod, "csv_sanitizer_r180", "exec"), ns)

        df = pd.DataFrame({
            "note": ["=HYPERLINK(\"http://evil\")", "-42.5", "+1+1", "safe"],
            "amount": [10.0, -5.0, 20.0, 30.0],
        })
        sanitized = ns["_sanitize_df_for_csv"](df)
        self.assertEqual(sanitized["note"].tolist(), ["'=HYPERLINK(\"http://evil\")", "-42.5", "'+1+1", "safe"])
        self.assertEqual(sanitized["amount"].tolist(), [10.0, -5.0, 20.0, 30.0])


if __name__ == "__main__":
    unittest.main()
