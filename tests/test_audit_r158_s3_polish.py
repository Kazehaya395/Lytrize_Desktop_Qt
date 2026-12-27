"""Round 158 regression tests: S3 polish across Linux build scripts, DatabaseDialog,
UploadPage, QTimer receiver bindings, DataCleanerPanel worker retirement, StoryCard
image validation, JS sortP/datetime sort, session_bundle temp cleanup, blueprint fsync,
and data_source dead-code removal.
"""

from __future__ import annotations

import ast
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


class TestAuditR158S3Polish(unittest.TestCase):
    """Verify every S3 polish fix in Round 158."""

    def test_linux_build_scripts_include_connectorx_only_binary(self) -> None:
        deb = (ROOT / "build_deb.sh").read_text(encoding="utf-8")
        rpm = (ROOT / "build_rpm.sh").read_text(encoding="utf-8")
        self.assertIn("--only-binary=pyarrow,polars,duckdb,fastexcel,connectorx", deb)
        self.assertIn("--only-binary=pyarrow,polars,duckdb,fastexcel,connectorx", rpm)

    def test_font_bundle_comment_updated(self) -> None:
        txt = (ROOT / "backend/font_bundle.py").read_text(encoding="utf-8")
        self.assertNotIn("assets/fonts/fonts/", txt)

    def test_database_dialog_clears_stale_explorer_on_fail_and_mode_toggle(self) -> None:
        src = (ROOT / "desktop/widgets/database_dialog.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for method in ("_on_mode_toggled", "_on_tables_failed"):
            node = next(
                item
                for cls in ast.walk(tree)
                if isinstance(cls, ast.ClassDef) and cls.name == "DatabaseDialog"
                for item in cls.body
                if isinstance(item, ast.FunctionDef) and item.name == method
            )
            seg = ast.get_source_segment(src, node) or ""
            self.assertIn("_clear_table_explorer()", seg)

    def test_singleshot_timers_bind_receivers_and_cleaner_uses_retire_worker(self) -> None:
        re_src = (ROOT / "desktop/widgets/report_exporter.py").read_text(encoding="utf-8")
        app_src = (ROOT / "desktop/app.py").read_text(encoding="utf-8")
        mw_src = (ROOT / "desktop/main_window.py").read_text(encoding="utf-8")
        dc_src = (ROOT / "desktop/pages/data_cleaner_panel.py").read_text(encoding="utf-8")
        up_src = (ROOT / "desktop/pages/upload_page.py").read_text(encoding="utf-8")

        self.assertIn("QTimer.singleShot(180, self, lambda: _do_print(_res))", re_src)
        self.assertIn("QTimer.singleShot(10, window, lambda: _register_chunk(idx + 25))", app_src)
        self.assertIn("QTimer.singleShot(0, self, _apply)", mw_src)
        self.assertIn("retire_worker(prev)", dc_src)
        self.assertIn('self.btn_sync_now.setEnabled(True)', up_src)

    def test_story_card_accepts_bmp_rejects_svg_and_uses_bounded_read(self) -> None:
        src = (ROOT / "desktop/widgets/story_card_dialog.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        ns: dict = {"Optional": object, "Path": Path, "base64": __import__("base64")}
        wanted = {"_MAX_STORY_IMAGE_BYTES", "_sniff_image_mime", "_encode_image_file"}
        selected = [
            n
            for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name in wanted)
            or (
                isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id in wanted for t in n.targets)
            )
        ]
        mod = ast.Module(body=selected, type_ignores=[])
        ast.fix_missing_locations(mod)
        exec(compile(mod, "story_card_r158", "exec"), ns)

        sniff = ns["_sniff_image_mime"]
        self.assertEqual(sniff(b"BM\x00\x00\x00\x00"), "image/bmp")
        self.assertIsNone(sniff(b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"))
        self.assertIn("fh.read(_MAX_STORY_IMAGE_BYTES + 1)", src)

    def test_js_sortp_requires_explicit_additive_op_and_slicer_uses_utc_date_parser(self) -> None:
        js_path = ROOT / "backend/assets/echarts/lytrize_live_filter.js"
        txt = js_path.read_text(encoding="utf-8")
        self.assertNotIn("!normOp ||", txt)
        self.assertNotIn("Date.parse(a) - Date.parse(b)", txt)
        self.assertIn("_parseDateUtcMs(a)", txt)

        script = f"""
const fs = require('fs');
const src = fs.readFileSync({str(js_path)!r}, 'utf8');
const s1 = src.indexOf('function sortP(');
const s2 = src.indexOf('function distinctSlicerOptions(');
function _parseDateUtcMs(v) {{ return Date.parse(v); }}
eval(src.slice(s1, s2));
const rows = [['A', 10], ['B', 8], ['C', 5]];
const outNoOp = sortP(rows, 'value_desc', 2);
const outSum = sortP(rows, 'value_desc', 2, null, 'sum');
console.log(JSON.stringify({{ outNoOp, outSum }}));
"""
        proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
        import json
        res = json.loads(proc.stdout.strip())
        # Without explicit additive op, tail is NOT summed into Other
        self.assertEqual(res["outNoOp"], [["A", 10], ["B", 8]])
        # With explicit 'sum', tail IS folded into Other (1)
        self.assertEqual(res["outSum"], [["A", 10], ["B", 8], ["Other (1)", 5]])

    def test_persistence_and_connector_nits(self) -> None:
        sb = (ROOT / "backend/services/session_bundle.py").read_text(encoding="utf-8")
        bp = (ROOT / "backend/services/blueprint_service.py").read_text(encoding="utf-8")
        db = (ROOT / "backend/services/database_service.py").read_text(encoding="utf-8")
        ds = (ROOT / "backend/services/data_source.py").read_text(encoding="utf-8")

        self.assertGreaterEqual(sb.count("tmp.unlink(missing_ok=True)"), 4)
        self.assertIn("os.fsync(fh.fileno())", bp)
        self.assertIn("Return the 200 most recent sessions", db)
        self.assertNotIn("# Check outside quoted strings/identifiers below too, but reject comments cleanly", ds)


if __name__ == "__main__":
    unittest.main()
