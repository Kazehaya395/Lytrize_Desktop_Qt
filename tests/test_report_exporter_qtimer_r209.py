"""Regression tests for R209: PDF & PNG export QTimer.singleShot QObject receiver fix."""

from __future__ import annotations

import ast
import sys
import types
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

_QT_QOBJECT_BASES = {
    "QObject",
    "QWidget",
    "QMainWindow",
    "QDialog",
    "QFrame",
    "QScrollArea",
    "QTabWidget",
    "QStackedWidget",
    "QSplitter",
    "QWebEngineView",
}


class _FakeQObject:
    pass


class _FakeSignal:
    def __init__(self) -> None:
        self._slots = []

    def connect(self, fn) -> None:
        self._slots.append(fn)

    def emit(self, *args) -> None:
        for fn in list(self._slots):
            fn(*args)


class _FakePixmap:
    def isNull(self) -> bool:
        return False


class _FakePage(_FakeQObject):
    def runJavaScript(self, script: str, cb) -> None:
        if "data-page-name" in script:
            cb(["Overview"])
        elif "Math.min(20000" in script:
            cb(900)
        elif "revealed:" in script:
            cb("revealed:1")
        else:
            cb("ok:0")

    def printToPdf(self, cb, _layout) -> None:
        cb(b"%PDF-1.4\n%fake\n")


class _FakeWebEngineView(_FakeQObject):
    def __init__(self) -> None:
        self.loadFinished = _FakeSignal()
        self._page = _FakePage()
        self.closed = False

    def setAttribute(self, *_args) -> None:
        pass

    def resize(self, *_args) -> None:
        pass

    def show(self) -> None:
        pass

    def page(self) -> _FakePage:
        return self._page

    def load(self, _url) -> None:
        self.loadFinished.emit(True)

    def grab(self) -> _FakePixmap:
        return _FakePixmap()

    def close(self) -> None:
        self.closed = True

    def deleteLater(self) -> None:
        pass


class _FakeQTimer:
    @staticmethod
    def singleShot(msec: int, receiver, fn) -> None:
        if not isinstance(receiver, _FakeQObject):
            raise TypeError(
                f"QTimer.singleShot requires a QObject receiver, got {type(receiver).__name__}"
            )
        fn()


def _install_fake_pyside6() -> dict[str, object]:
    saved = {k: sys.modules.get(k) for k in (
        "PySide6", "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWebEngineWidgets"
    )}

    qt_core = types.ModuleType("PySide6.QtCore")
    qt_core.Qt = types.SimpleNamespace(WA_DontShowOnScreen=1)
    qt_core.QUrl = types.SimpleNamespace(fromLocalFile=lambda p: p)
    qt_core.QTimer = _FakeQTimer
    qt_core.QMarginsF = lambda *a: a

    qt_gui = types.ModuleType("PySide6.QtGui")
    qt_gui.QPageLayout = type(
        "QPageLayout",
        (),
        {
            "Orientation": types.SimpleNamespace(Portrait=1, Landscape=2),
            "Unit": types.SimpleNamespace(Millimeter=1),
            "__init__": lambda self, *a: None,
        },
    )
    qt_gui.QPageSize = type(
        "QPageSize",
        (),
        {
            "PageSizeId": types.SimpleNamespace(A4=1),
            "__init__": lambda self, *a: None,
        },
    )

    qt_web = types.ModuleType("PySide6.QtWebEngineWidgets")
    qt_web.QWebEngineView = _FakeWebEngineView

    pyside6 = types.ModuleType("PySide6")
    pyside6.QtCore = qt_core
    pyside6.QtGui = qt_gui
    pyside6.QtWebEngineWidgets = qt_web

    sys.modules["PySide6"] = pyside6
    sys.modules["PySide6.QtCore"] = qt_core
    sys.modules["PySide6.QtGui"] = qt_gui
    sys.modules["PySide6.QtWebEngineWidgets"] = qt_web
    return saved


def _restore_pyside6(saved: dict[str, object]) -> None:
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


class TestReportExporterQTimerR209(unittest.TestCase):
    def test_no_qtimer_singleshot_with_non_qobject_self(self) -> None:
        bad: list[str] = []
        for py in sorted((REPO_ROOT / "desktop").rglob("*.py")):
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"), filename=str(py))
            for node in ast.walk(tree):
                if not isinstance(node, ast.ClassDef):
                    continue
                base_names = {
                    b.id if isinstance(b, ast.Name) else (b.attr if isinstance(b, ast.Attribute) else "")
                    for b in node.bases
                }
                is_qobject = bool(base_names & _QT_QOBJECT_BASES)
                if is_qobject:
                    continue
                for sub in ast.walk(node):
                    if (
                        isinstance(sub, ast.Call)
                        and isinstance(sub.func, ast.Attribute)
                        and sub.func.attr == "singleShot"
                        and len(sub.args) >= 2
                        and isinstance(sub.args[1], ast.Name)
                        and sub.args[1].id == "self"
                    ):
                        bad.append(f"{py.relative_to(REPO_ROOT)}:{sub.lineno} ({node.name})")
        self.assertEqual(bad, [], f"QTimer.singleShot passed non-QObject self: {bad}")

    def test_pdf_and_png_exporters_complete_with_strict_qobject_timer(self) -> None:
        saved = _install_fake_pyside6()
        try:
            from desktop.widgets.report_exporter import OffscreenPdfExporter, OffscreenPngExporter

            pdf_results: list[tuple[object, str]] = []
            pdf_exp = OffscreenPdfExporter(
                on_done=lambda data, name: pdf_results.append((data, name)),
                orientation="Landscape",
            )
            pdf_exp.start("<html><head></head><body><div class='ly-page on'></div></body></html>", "demo")
            self.assertEqual(len(pdf_results), 1)
            self.assertTrue(isinstance(pdf_results[0][0], bytes) and pdf_results[0][0].startswith(b"%PDF"))
            self.assertEqual(pdf_results[0][1], "demo")

            png_results: list[tuple[object, str]] = []
            png_exp = OffscreenPngExporter(
                on_done=lambda caps, name: png_results.append((caps, name)),
            )
            png_exp.start("<html><head></head><body><div class='ly-page on'></div></body></html>", "demo")
            self.assertEqual(len(png_results), 1)
            self.assertEqual(len(png_results[0][0]), 1)
            self.assertEqual(png_results[0][0][0][0], "Overview")
            self.assertEqual(png_results[0][1], "demo")
        finally:
            _restore_pyside6(saved)


if __name__ == "__main__":
    unittest.main()
