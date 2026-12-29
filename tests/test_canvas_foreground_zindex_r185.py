"""Regression tests for R185: newly added canvas items stack in the foreground."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from modules import report_editor  # noqa: E402


class TestCanvasForegroundZIndexR185(unittest.TestCase):
    def test_ly_new_sits_above_baseline_tiles_and_below_focus(self):
        css = report_editor.editor_css()
        m_new = re.search(r"\.ly-new\s*\{\s*z-index:\s*(\d+)\s*!important", css)
        m_inner = re.search(r"\.chart-card\.ly-new-inner\s*\{\s*z-index:\s*(\d+)\s*!important", css)
        m_focus = re.search(r"\.ly-focus-card,\s*\.ly-focus-tile\s*\{\s*z-index:\s*(\d+)\s*!important", css)
        self.assertIsNotNone(m_new)
        self.assertIsNotNone(m_inner)
        self.assertIsNotNone(m_focus)
        z_new = int(m_new.group(1))
        z_inner = int(m_inner.group(1))
        z_focus = int(m_focus.group(1))
        self.assertGreater(z_new, 840)
        self.assertGreater(z_inner, z_new)
        self.assertLess(z_inner, z_focus)

    def test_all_live_add_paths_use_next_top_z(self):
        src = (ROOT / "backend" / "modules" / "report_editor.py").read_text(encoding="utf-8")
        self.assertIn("window.__lytrizeNextTopZ = nextTopZ;", src)
        self.assertIn("card.style.zIndex = String(nextTopZ(host));", src)
        self.assertIn("fresh.style.zIndex = String(nextTopZ(host));", src)
        self.assertNotIn("String(120 + idx)", src)
        self.assertNotIn("String(100 + index)", src)

        inj = report_editor.injection_js([{"uid": "c1", "key": "0", "html": "<section class='tile'></section>"}])
        self.assertIn("window.__lytrizeNextTopZ(board)", inj)

        ts = report_editor.timestamp_toggle_js("<section class='tile timestamp-card'></section>")
        self.assertIn("window.__lytrizeNextTopZ(board)", ts)

    def test_next_top_z_runtime_order_and_js_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")

        js_full = report_editor.editor_js()
        m = re.search(r"function nextTopZ\(host\)\s*\{[\s\S]*?\n  \}", js_full)
        self.assertIsNotNone(m)
        fn_src = m.group(0)

        script = f"""
{fn_src}
const tiles = [];
const host = {{ querySelectorAll: () => tiles }};
function addCard(kind) {{
  const z = nextTopZ(host);
  tiles.push({{ kind, style: {{ zIndex: String(z) }} }});
  return z;
}}
const zStory = addCard('story');
const zKpi = addCard('kpi');
const zSlicer = addCard('slicer');
const zChart = addCard('chart');
// Focus overlay (900) must not pull baseline z-index up to 901
tiles.push({{ kind: 'focused', style: {{ zIndex: '900' }} }});
const zAfterFocus = addCard('kpi2');
console.log(JSON.stringify({{ zStory, zKpi, zSlicer, zChart, zAfterFocus }}));
"""
        proc = subprocess.run([node, "-e", script], capture_output=True, text=True, check=True)
        out = json.loads(proc.stdout.strip())
        self.assertLess(out["zStory"], out["zKpi"])
        self.assertLess(out["zKpi"], out["zSlicer"])
        self.assertLess(out["zSlicer"], out["zChart"])
        self.assertEqual(out["zAfterFocus"], out["zChart"] + 1)
        self.assertLess(out["zAfterFocus"], 850)

        # Extract inline <script> body from editor_js() and syntax-check all 3 scripts
        inline_js = re.search(r"<script>\n([\s\S]*?)\n</script>", js_full).group(1)
        for js_blob in (
            inline_js,
            report_editor.injection_js([]),
            report_editor.timestamp_toggle_js(""),
        ):
            with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                tf.write(js_blob)
                tmp_path = tf.name
            try:
                subprocess.run([node, "--check", tmp_path], check=True, capture_output=True, text=True)
            finally:
                Path(tmp_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
