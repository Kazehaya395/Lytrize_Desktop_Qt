"""Behavioral regression tests for R183 multi-page Board Canvas isolation."""

from __future__ import annotations

import ast
import copy
import json
import logging
import sys
import types
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from services import page_state  # noqa: E402

DASHBOARD_PATH = ROOT / "desktop" / "pages" / "dashboard_page.py"


class _FakeBridge:
    def __init__(self, initial: dict | None = None):
        self.data: dict = copy.deepcopy(initial or {})
        self.events: list[tuple[str, object]] = []

    def get(self, key: str, default=None):
        val = self.data.get(key, default)
        return copy.deepcopy(val)

    def set(self, key: str, value) -> None:
        self.events.append((key, copy.deepcopy(value)))
        self.data[key] = copy.deepcopy(value)

    def get_chart_meta(self, uid: str) -> dict:
        return copy.deepcopy(self.data.get(f"chart_meta_{uid}", {}) or {})

    def set_chart_meta(self, uid: str, **kwargs) -> None:
        self.set(f"chart_meta_{uid}", dict(kwargs))

    def get_note(self, uid: str) -> str:
        return str((self.data.get("chart_notes") or {}).get(uid, ""))

    def set_note(self, uid: str, note: str) -> None:
        notes = dict(self.data.get("chart_notes") or {})
        notes[uid] = note
        self.set("chart_notes", notes)


class _FakeMessageBox:
    Yes = 16384
    No = 65536
    next_reply = Yes
    last_text = ""

    @classmethod
    def information(cls, *_args, **_kwargs):
        return cls.Yes

    @classmethod
    def question(cls, _parent, _title, text, *_args, **_kwargs):
        cls.last_text = str(text)
        return cls.next_reply


class _FakeCanvas:
    def __init__(self):
        self.calls: list[tuple[str, str]] = []

    def activate_page(self, pid: str) -> bool:
        self.calls.append(("activate_page", str(pid)))
        return False

    def drop_page(self, pid: str) -> None:
        self.calls.append(("drop_page", str(pid)))

    def invalidate_active_digest(self) -> None:
        self.calls.append(("invalidate_active_digest", ""))

    def clear_page_cache(self) -> None:
        self.calls.append(("clear_page_cache", ""))


def _load_dashboard_methods(*names: str) -> dict:
    src = DASHBOARD_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(DASHBOARD_PATH))
    cls_node = next(
        n for n in tree.body
        if isinstance(n, ast.ClassDef) and n.name == "DashboardPage"
    )
    want = set(names)
    found: dict[str, ast.FunctionDef] = {}
    for node in cls_node.body:
        if isinstance(node, ast.FunctionDef) and node.name in want:
            found[node.name] = node
    missing = want - set(found)
    if missing:
        raise AssertionError(f"Methods not found on DashboardPage: {sorted(missing)}")

    # Execute only the extracted method definitions in a minimal namespace
    mod = ast.Module(body=list(found.values()), type_ignores=[])
    ns = {
        "copy": copy,
        "uuid": uuid,
        "json": json,
        "log": logging.getLogger("test_r183"),
        "QMessageBox": _FakeMessageBox,
        "_MODE_KEY": "__mode__",
        "_TITLE_UID": "__title__",
        "_STYLE_DEFAULTS": {"ex_accent": "#6163df", "ex_bg": "#111827"},
    }
    exec(compile(mod, str(DASHBOARD_PATH), "exec"), ns)
    return {k: ns[k] for k in names}


_METHODS = _load_dashboard_methods(
    "_page_action_duplicate",
    "_page_action_delete",
    "_on_duplicate_slicer",
)


class _Harness:
    def __init__(self, bridge: _FakeBridge):
        self.bridge = bridge
        self.report_canvas = _FakeCanvas()
        self._page_render_sigs: dict = {}
        self._slicer_geom: dict = {}
        self._switching_page = False
        self._rendered_uids = {"c1"}
        self._rendered_fig_sigs = {"c1": "sig"}
        self.regen_calls = 0
        self.draft_save_calls = 0
        self.switched_to: list[str] = []
        self._target_page = ""

    def _page_state(self) -> dict:
        return page_state.assemble_from_bridge(self.bridge.get)

    def _slicer_signature(self, slicers) -> tuple:
        return tuple(str(s.get("col", "")) for s in (slicers or []) if isinstance(s, dict))

    def _refresh_page_tabs(self) -> None:
        pass

    def _refresh_kpis(self) -> None:
        pass

    def _refresh_slicer_count(self) -> None:
        pass

    def _refresh_story_ui(self) -> None:
        pass

    def _sync_style_widgets_from_bridge(self) -> None:
        pass

    def _sync_tab_bar_placement(self) -> None:
        pass

    def _sync_tab_accent(self) -> None:
        pass

    def _sync_page_layout_mode_toggle(self) -> None:
        pass

    def _sync_page_title_toggle(self) -> None:
        pass

    def _active_page_charts(self) -> list:
        return list(self.bridge.get("charts", []) or [])

    def _current_geometry(self, _charts, _kpis, _cols) -> dict:
        return dict(self.bridge.get("tile_geometry", {}) or {})

    def _schedule_regen(self, immediate: bool = False) -> None:
        self.regen_calls += 1

    def _schedule_draft_save(self) -> None:
        self.draft_save_calls += 1

    def _switch_page(self, pid: str) -> None:
        self.switched_to.append(str(pid))
        st = page_state.assemble_from_bridge(self.bridge.get)
        st["active"] = str(pid)
        page_state.apply_to_bridge(self.bridge.set, st, theme_defaults={"ex_accent": "#6163df"})

    def _record_board_undo(self, _label: str) -> None:
        pass

    def _pick_copy_target_page(self, _kind: str) -> str:
        return self._target_page

    def _offset_cloned_geom(self, src_g, default_w=0.22, default_h=96.0) -> dict:
        g = dict(src_g) if isinstance(src_g, dict) else {"x": 0.0, "y": 0.0, "w": default_w, "h": default_h}
        g["x"] = round(float(g.get("x", 0.0)) + 0.02, 4)
        return g


for _name, _fn in _METHODS.items():
    setattr(_Harness, _name, _fn)


class TestCanvasMultipageIsolationR183(unittest.TestCase):
    def _seed_two_pages_with_story_and_visual_card(self) -> _Harness:
        p1, p2 = "p1", "p2"
        story_card = {"uid": "card_story1", "kind": "story", "title": "Exec Note", "body": "Q4 grew 12%"}
        visual_card = {
            "uid": "card_vis1",
            "kind": "visual",
            "title": "Sales Tooltip",
            "tooltip": {"mode": "chart", "chart_uid": "ch1", "_chart_model": {"uid": "ch1"}},
        }
        bridge = _FakeBridge({
            "pages": [{"id": p1, "name": "Overview"}, {"id": p2, "name": "Detail"}],
            "active_page": p1,
            "charts": [("ch1", "Revenue", {"uid": "ch1", "type": "bar"})],
            "chart_pages": {"ch1": p1},
            "page_geometry": {
                p1: {"ch1": {"x": 0, "y": 0, "w": 0.5, "h": 240}, "card_story1": {"x": 0.5, "y": 0, "w": 0.5, "h": 180}},
                p2: {},
            },
            "tile_geometry": {
                "ch1": {"x": 0, "y": 0, "w": 0.5, "h": 240},
                "card_story1": {"x": 0.5, "y": 0, "w": 0.5, "h": 180},
            },
            "page_kpis": {p1: [{"label": "Rev", "col": "rev"}], p2: []},
            "kpis": [{"label": "Rev", "col": "rev"}],
            "page_slicers": {"__global__": [], p1: [{"uid": "sl1", "col": "region", "page": p1}], p2: []},
            "slicers": [{"uid": "sl1", "col": "region", "page": p1}],
            "page_cards": {p1: [story_card, visual_card], p2: []},
            "story_cards": [story_card, visual_card],
            "page_themes": {p1: {"ex_accent": "#ff5500"}, p2: {"ex_accent": "#00aaff"}},
            "ex_accent": "#ff5500",
        })
        return _Harness(bridge)

    def test_bug1_delete_page2_preserves_page1_story_visual_cards_and_theme(self):
        h = self._seed_two_pages_with_story_and_visual_card()
        h._page_action_delete("p2")

        self.assertEqual([p["id"] for p in h.bridge.get("pages")], ["p1"])
        cards_p1 = h.bridge.get("story_cards")
        self.assertEqual([c["uid"] for c in cards_p1], ["card_story1", "card_vis1"])
        self.assertEqual(
            [c["uid"] for c in h.bridge.get("page_cards")["p1"]],
            ["card_story1", "card_vis1"],
        )
        self.assertEqual(h.bridge.get("page_themes")["p1"]["ex_accent"], "#ff5500")
        self.assertNotIn("p2", h.bridge.get("page_themes"))
        self.assertNotIn("p2", h.bridge.get("page_cards"))

    def test_bug2_duplicate_page_copies_story_and_visual_cards_with_remapped_tooltip(self):
        h = self._seed_two_pages_with_story_and_visual_card()
        h.bridge.set("pages", [{"id": "p1", "name": "Overview"}])
        h.bridge.set("page_kpis", {"p1": [{"label": "Rev", "col": "rev"}]})
        h.bridge.set("page_slicers", {"__global__": [], "p1": [{"uid": "sl1", "col": "region", "page": "p1"}]})
        h.bridge.set("page_cards", {"p1": h.bridge.get("story_cards")})
        h.bridge.set("page_geometry", {"p1": h.bridge.get("tile_geometry")})
        h.bridge.set("page_themes", {"p1": {"ex_accent": "#ff5500"}})
        h.bridge.events.clear()

        h._page_action_duplicate("p1")

        pages = h.bridge.get("pages")
        self.assertEqual(len(pages), 2)
        new_pid = pages[1]["id"]
        self.assertEqual(h.bridge.get("active_page"), new_pid)

        # Verify apply_to_bridge (chart_pages) happened before publishing cloned charts
        keys = [k for k, _ in h.bridge.events]
        self.assertLess(keys.index("chart_pages"), keys.index("charts"))

        cloned_cards = h.bridge.get("page_cards")[new_pid]
        self.assertEqual(len(cloned_cards), 2)
        orig_uids = {"card_story1", "card_vis1"}
        cloned_uids = {c["uid"] for c in cloned_cards}
        self.assertTrue(orig_uids.isdisjoint(cloned_uids))

        # Tooltip chart_uid on cloned visual card must point to the cloned chart UID
        chart_pages = h.bridge.get("chart_pages")
        cloned_chart_uids = [u for u, p in chart_pages.items() if p == new_pid]
        self.assertEqual(len(cloned_chart_uids), 1)
        vis_clone = next(c for c in cloned_cards if c["kind"] == "visual")
        self.assertEqual(vis_clone["tooltip"]["chart_uid"], cloned_chart_uids[0])
        self.assertNotIn("_chart_model", vis_clone["tooltip"])

    def test_bug3_delete_duplicated_page_deletes_its_kpis_and_slicers(self):
        h = self._seed_two_pages_with_story_and_visual_card()
        h.bridge.set("pages", [{"id": "p1", "name": "Overview"}])
        h._page_action_duplicate("p1")
        p2 = h.bridge.get("pages")[1]["id"]
        self.assertEqual(len(h.bridge.get("page_kpis")[p2]), 1)
        self.assertEqual(len(h.bridge.get("page_slicers")[p2]), 1)

        # Deleting the active duplicated page must delete its KPIs/slicers/cards
        # AND activate p1 BEFORE calling drop_page(p2).
        h.report_canvas.calls.clear()
        h._page_action_delete(p2)

        self.assertEqual([p["id"] for p in h.bridge.get("pages")], ["p1"])
        self.assertEqual(len(h.bridge.get("kpis")), 1)
        self.assertEqual(len(h.bridge.get("page_kpis")["p1"]), 1)
        self.assertEqual(len(h.bridge.get("slicers")), 1)
        self.assertEqual(len(h.bridge.get("page_slicers")["p1"]), 1)
        self.assertEqual(len(h.bridge.get("story_cards")), 2)
        self.assertNotIn(p2, h.bridge.get("page_kpis"))
        self.assertNotIn(p2, h.bridge.get("page_slicers"))
        self.assertNotIn(p2, h.bridge.get("page_cards"))
        self.assertEqual(h.report_canvas.calls[0], ("activate_page", "p1"))
        self.assertEqual(h.report_canvas.calls[1], ("drop_page", p2))

    def test_bug4_stale_deleted_page_entries_do_not_resurrect_onto_page1(self):
        raw = {
            "version": 1,
            "active": "p1",
            "pages": [{"id": "p1", "name": "Overview"}],
            "page_kpis": {
                "p1": [{"label": "Real KPI"}],
                "p_deleted": [{"label": "Ghost KPI"}],
            },
            "page_slicers": {
                "__global__": [],
                "p1": [{"uid": "sl_real", "page": "p1"}],
                "p_deleted": [{"uid": "sl_ghost", "page": "p_deleted"}],
            },
            "page_cards": {
                "p1": [{"uid": "card_real"}],
                "p_deleted": [{"uid": "card_ghost"}],
            },
        }
        st = page_state.normalize_page_state(raw)
        self.assertEqual([k["label"] for k in st["page_kpis"]["p1"]], ["Real KPI"])
        self.assertNotIn("p_deleted", st["page_kpis"])
        self.assertEqual([s["uid"] for s in st["page_slicers"]["p1"]], ["sl_real"])
        self.assertNotIn("p_deleted", st["page_slicers"])
        self.assertEqual([c["uid"] for c in st["page_cards"]["p1"]], ["card_real"])
        self.assertNotIn("p_deleted", st["page_cards"])

        # assemble_from_bridge must not adopt a live slicer tagged with a dead page id
        bridge = _FakeBridge({
            "pages": [{"id": "p1", "name": "Overview"}],
            "active_page": "p1",
            "slicers": [
                {"uid": "sl_real", "page": "p1"},
                {"uid": "sl_ghost", "page": "p_deleted"},
            ],
        })
        assembled = page_state.assemble_from_bridge(bridge.get)
        self.assertEqual([s["uid"] for s in assembled["page_slicers"]["p1"]], ["sl_real"])

    def test_cross_page_duplicate_slicer_sets_canonical_page_key(self):
        h = self._seed_two_pages_with_story_and_visual_card()
        h._target_page = "p2"
        h._page_render_sigs["p2"] = ("stale_sig", set(), {}, False)
        h._on_duplicate_slicer(0)

        p2_slicers = h.bridge.get("page_slicers")["p2"]
        self.assertEqual(len(p2_slicers), 1)
        self.assertEqual(p2_slicers[0]["page"], "p2")
        self.assertNotIn("page_id", p2_slicers[0])
        self.assertNotEqual(p2_slicers[0]["uid"], "sl1")
        self.assertNotIn("p2", h._page_render_sigs)


if __name__ == "__main__":
    unittest.main()
