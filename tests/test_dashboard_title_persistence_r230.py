"""Regression tests for R230: dashboard title and session name persistence across changes and navigation."""

import ast
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def _load_on_report_field_changed():
    src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_on_report_field_changed":
            mod = ast.Module(body=[node], type_ignores=[])
            ast.fix_missing_locations(mod)
            ns = {"json": json}
            exec(compile(mod, "dashboard_page.py", "exec"), ns)
            return ns["_on_report_field_changed"]
    raise AssertionError("_on_report_field_changed not found")


class _FakeBridge:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


class _FakeLineEdit:
    def __init__(self, text=""):
        self._text = text

    def text(self):
        return self._text

    def setText(self, text):
        self._text = text


class _FakeCanvas:
    def __init__(self, ready=True):
        self._ready = ready
        self.js_calls = []

    def is_ready(self):
        return self._ready

    def run_js(self, script):
        self.js_calls.append(script)


class TestDashboardTitlePersistenceR230(unittest.TestCase):
    def test_on_report_field_changed_persists_title_and_session_name_to_bridge(self):
        handler = _load_on_report_field_changed()

        class _Harness:
            def __init__(self):
                self._syncing_widgets = False
                self.bridge = _FakeBridge()
                self.bridge.set("active_page", "p1")
                self.dash_title = _FakeLineEdit("Weather Report")
                self.session_name = _FakeLineEdit("Weather Session")
                self.report_canvas = _FakeCanvas(ready=True)
                self._page_render_sigs = {"p1": ("sig1",), "p2": ("sig2",)}
                self.draft_saves = 0
                self._sender = self.dash_title

            def sender(self):
                return self._sender

            def _schedule_draft_save(self):
                self.draft_saves += 1

            def _schedule_regen(self, **_kw):
                pass

        h = _Harness()
        handler(h)
        self.assertEqual(h.bridge.get("dashboard_title"), "Weather Report")
        self.assertEqual(h.draft_saves, 1)
        self.assertIn("p1", h._page_render_sigs)
        self.assertNotIn("p2", h._page_render_sigs)
        self.assertEqual(len(h.report_canvas.js_calls), 1)
        self.assertIn("Weather Report", h.report_canvas.js_calls[0])

        h._sender = h.session_name
        h._page_render_sigs["p3"] = ("sig3",)
        handler(h)
        self.assertEqual(h.bridge.get("editing_session_name"), "Weather Session")
        self.assertEqual(h.draft_saves, 2)
        self.assertNotIn("p3", h._page_render_sigs)

    def test_dashboard_page_contracts_for_title_persistence(self):
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        self.assertIn('self.bridge.set("dashboard_title", self.dash_title.text())', src)
        self.assertIn('self.bridge.set("editing_session_name", self.session_name.text().strip())', src)
        self.assertIn('self.bridge.set("dashboard_title", sm.get("dashboard_title", ""))', src)
        self.assertIn('self.bridge.set("dashboard_title", dash_title)', src)
        self.assertIn('"session_name": self.session_name.text().strip()', src)



    def test_on_report_field_changed_calls_only_real_dashboard_page_methods(self):
        src = (ROOT / "desktop" / "pages" / "dashboard_page.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        dp_cls = next(
            n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "DashboardPage"
        )
        defined_methods = {
            n.name for n in dp_cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        }
        qt_base_methods = {"sender"}
        fn = next(
            n for n in dp_cls.body if isinstance(n, ast.FunctionDef) and n.name == "_on_report_field_changed"
        )
        called = set()
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "self"
            ):
                called.add(node.func.attr)
        missing = called - defined_methods - qt_base_methods
        self.assertEqual(missing, set(), f"Undefined DashboardPage methods called: {missing}")


if __name__ == "__main__":
    unittest.main()
