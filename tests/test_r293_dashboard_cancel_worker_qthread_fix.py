"""R293 regression tests: prevent QThread destruction crash in DashboardPage._cancel_worker."""

from __future__ import annotations

import ast
import gc
import types
import unittest
import warnings
import weakref
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASH_PATH = ROOT / "desktop" / "pages" / "dashboard_page.py"


def _load_dashboard_methods(*names: str) -> dict:
    src = DASH_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(DASH_PATH))
    cls_node = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "DashboardPage":
            cls_node = node
            break
    assert cls_node is not None, "DashboardPage class not found"
    ns: dict = {"warnings": warnings}
    for item in cls_node.body:
        if isinstance(item, ast.FunctionDef) and item.name in names:
            mod = ast.Module(body=[item], type_ignores=[])
            ast.fix_missing_locations(mod)
            exec(compile(mod, str(DASH_PATH), "exec"), ns)
    return ns


class _FakeSignal:
    def __init__(self, *, warn_on_empty_disconnect: bool = False) -> None:
        self._slots: list = []
        self._warn = warn_on_empty_disconnect

    def connect(self, fn) -> None:
        self._slots.append(fn)

    def disconnect(self) -> None:
        if not self._slots and self._warn:
            warnings.warn(
                'libpyside: Failed to disconnect (None) from signal "failed(int,QString)".',
                RuntimeWarning,
            )
            return
        self._slots.clear()

    def emit(self) -> None:
        for fn in list(self._slots):
            fn()


class _FakeWorker:
    def __init__(self, *, running: bool = True) -> None:
        self._running = running
        self.interrupted = False
        self.deleted = False
        self.ready = _FakeSignal()
        self.failed = _FakeSignal(warn_on_empty_disconnect=True)
        self.finished = _FakeSignal()

    def isRunning(self) -> bool:
        return self._running

    def requestInterruption(self) -> None:
        self.interrupted = True

    def deleteLater(self) -> None:
        self.deleted = True

    def finish_now(self) -> None:
        self._running = False
        self.finished.emit()


class TestR293DashboardCancelWorkerQThreadFix(unittest.TestCase):
    def test_running_worker_retained_until_finished_and_warning_suppressed(self) -> None:
        ns = _load_dashboard_methods("_cancel_worker")
        _cancel_worker = ns["_cancel_worker"]

        page = types.SimpleNamespace()
        w1 = _FakeWorker(running=True)
        w1.ready.connect(lambda: None)
        ref1 = weakref.ref(w1)
        page._pushdown_worker = w1

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            _cancel_worker(page, page._pushdown_worker)

        runtime_warns = [w for w in caught if issubclass(w.category, RuntimeWarning)]
        self.assertEqual(runtime_warns, [], "RuntimeWarning from empty disconnect should be suppressed")
        self.assertTrue(w1.interrupted)
        self.assertIn(w1, page._retiring_workers)

        # Overwrite _pushdown_worker and drop local reference, simulating rapid slicer drags
        w2 = _FakeWorker(running=True)
        page._pushdown_worker = w2
        del w1
        gc.collect()

        # Worker must still be alive while running so Qt never aborts with QThread destroyed
        self.assertIsNotNone(ref1(), "Running worker was garbage-collected before finishing")

        # Once worker finishes, it must be removed from _retiring_workers and deleteLater called
        alive_w1 = ref1()
        alive_w1.finish_now()
        self.assertTrue(alive_w1.deleted)
        self.assertEqual(page._retiring_workers, [])

    def test_cancel_workers_includes_retiring_workers(self) -> None:
        src = DASH_PATH.read_text(encoding="utf-8")
        self.assertIn('("_payload_col_workers", "_retiring_cloud_workers", "_retiring_workers")', src)
        self.assertIn('setattr(self, "_pushdown_worker", None)', src)


if __name__ == "__main__":
    unittest.main()
