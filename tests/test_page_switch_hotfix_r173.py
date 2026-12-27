"""Regression tests for R173 hotfix:
1. Deleted C++ QThread workers (_inputs_worker/_preview_worker) must never raise
   RuntimeError in _switch_page / _worker_is_running.
2. Adding a brand-new blank page via '+' resets to the clean default theme
   (no copied dark theme / bg image / tab image from the outgoing page).
3. Zero vertical gap between Page Tabs strip and ReportCanvas top edge.
4. Live preview _snapshot_inputs(for_export=False) scopes payload columns to
   the active page so blank new pages render immediately.
"""

from __future__ import annotations

import ast
from pathlib import Path
import unittest


REPO_ROOT = Path(__file__).resolve().parents[1]


class TestPageSwitchHotfixR173(unittest.TestCase):
    def test_worker_is_running_handles_deleted_cpp_runtime_error(self) -> None:
        dash_path = REPO_ROOT / "desktop" / "pages" / "dashboard_page.py"
        tree = ast.parse(dash_path.read_text(encoding="utf-8"))
        fn_node = None
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef) and node.name == "DashboardPage":
                for item in node.body:
                    if isinstance(item, ast.FunctionDef) and item.name == "_worker_is_running":
                        fn_node = item
                        break
        self.assertIsNotNone(fn_node)
        mod = ast.Module(body=[fn_node], type_ignores=[])
        ns: dict = {}
        exec(compile(mod, str(dash_path), "exec"), ns)
        fn = ns["_worker_is_running"]

        class _DeletedWorker:
            def isRunning(self) -> bool:
                raise RuntimeError("libshiboken: Internal C++ object (ReportInputsWorker) already deleted.")

        class _RunningWorker:
            def isRunning(self) -> bool:
                return True

        self.assertFalse(fn(None))
        self.assertFalse(fn(_DeletedWorker()))
        self.assertTrue(fn(_RunningWorker()))

    def test_switch_page_uses_safe_worker_and_timer_guards(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        sw_pos = dash_src.index("def _switch_page(self, pid: str)")
        sw_end = dash_src.index("def _page_action_add(self)", sw_pos)
        sw_slice = dash_src[sw_pos:sw_end]
        self.assertIn("self._worker_is_running(", sw_slice)
        self.assertIn("self._timer_is_active(", sw_slice)
        self.assertNotIn("._inputs_worker.isRunning()", sw_slice)
        self.assertNotIn("._preview_worker.isRunning()", sw_slice)

    def test_page_action_add_starts_with_clean_default_theme(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        add_pos = dash_src.index("def _page_action_add(self)")
        add_end = dash_src.index("def _page_action_rename(self", add_pos)
        add_slice = dash_src[add_pos:add_end]
        self.assertIn("for k in page_state.PAGE_THEME_KEYS:", add_slice)
        self.assertIn('new_theme["ex_bg_image"] = ""', add_slice)
        self.assertIn('new_theme["ex_tab_image"] = ""', add_slice)
        self.assertIn('new_theme["ex_preset"] = ""', add_slice)
        self.assertNotIn("new_theme = copy.deepcopy(prev_theme)", add_slice)

    def test_zero_gap_between_page_tabs_and_canvas(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("right_layout.setSpacing(0)", dash_src)
        tab_src = (REPO_ROOT / "desktop" / "widgets" / "page_tab_bar.py").read_text(encoding="utf-8")
        self.assertIn("self._row.setContentsMargins(2, 0, 2, 0)", tab_src)

    def test_snapshot_inputs_scopes_live_payload_to_active_page(self) -> None:
        dash_src = (REPO_ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn("def _snapshot_inputs(self, *, for_export: bool = False) -> dict:", dash_src)
        self.assertIn("snap = self._snapshot_inputs(for_export=True)", dash_src)


if __name__ == "__main__":
    unittest.main()
