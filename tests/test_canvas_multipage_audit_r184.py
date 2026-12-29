"""Regression tests for R184 follow-up multi-page isolation and cache fixes."""

from __future__ import annotations

import copy
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from services import board_history  # noqa: E402


class TestCanvasMultipageAuditR184(unittest.TestCase):
    def test_is_geometry_only_delta_detects_other_page_changes(self):
        base = {
            "tile_geometry": {"ch1": {"x": 0, "y": 0, "w": 0.5, "h": 200}},
            "kpis": [],
            "slicers": [],
            "story_cards": [],
            "chart_notes": {},
            "charts": [{"uid": "ch1"}],
            "pages": {
                "active": "p1",
                "pages": [{"id": "p1", "name": "P1"}, {"id": "p2", "name": "P2"}],
                "chart_pages": {"ch1": "p1"},
                "page_kpis": {"p1": [], "p2": []},
                "page_slicers": {"__global__": [], "p1": [], "p2": []},
                "page_cards": {"p1": [], "p2": []},
                "page_themes": {"p1": {}, "p2": {}},
            },
        }
        geom_only = copy.deepcopy(base)
        geom_only["tile_geometry"]["ch1"]["x"] = 0.2
        self.assertTrue(board_history.is_geometry_only_delta(base, geom_only))

        for field, val in (
            ("page_kpis", {"p1": [], "p2": [{"label": "K"}]}),
            ("page_slicers", {"__global__": [], "p1": [], "p2": [{"col": "c"}]}),
            ("page_cards", {"p1": [], "p2": [{"uid": "card_1"}]}),
            ("page_themes", {"p1": {}, "p2": {"ex_accent": "#ff0000"}}),
        ):
            mutated = copy.deepcopy(base)
            mutated["pages"][field] = val
            self.assertFalse(
                board_history.is_geometry_only_delta(base, mutated),
                f"Expected is_geometry_only_delta=False when {field} changes",
            )

    def test_legacy_draft_restore_preserves_page_cards_and_themes(self):
        src = (ROOT / "desktop" / "session_bridge.py").read_text(encoding="utf-8")
        self.assertIn('"page_cards": {pid: list(self._manager.get("story_cards", []) or [])}', src)
        self.assertIn('"page_themes": {pid: page_state.extract_theme_from_bridge(self._manager.get)}', src)

    def test_cross_page_duplicate_chart_and_session_restore_invalidate_cache(self):
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        # _on_duplicate_chart cross-page branch pops target_pid render sig
        self.assertIn(
            'obj["page_geometry"] = pgeom\n'
            '            ps_mod.apply_to_bridge(self.bridge.set, obj)\n'
            '            self._page_render_sigs.pop(target_pid, None)\n\n'
            '        # Emitting charts_changed',
            src,
        )
        # Saved session restore clears render sigs and canvas page cache
        self.assertIn(
            'page_state.apply_to_bridge(self.bridge.set,\n'
            '                                               sm.get("pages_json"))\n'
            '                    self._page_render_sigs.clear()\n'
            '                    canvas = getattr(self, "report_canvas", None)\n'
            '                    if canvas is not None and hasattr(canvas, "clear_page_cache"):\n'
            '                        canvas.clear_page_cache()',
            src,
        )


if __name__ == "__main__":
    unittest.main()
