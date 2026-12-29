"""R212 Audit Batch B regression tests: Board Canvas lag, CPU & RAM safety.

Covers:
1. BoardHistory._prune_media_pool drops orphaned base64 blobs on stack trim
   while keeping refs alive for both in-memory entries and spilled disk stubs,
   and hydrates undo/redo targets before pruning.
2. MediaAssetStore enforces bounded LRU eviction (max_entries and max_bytes),
   unlinks evicted temp files on disk, and caps _uri_cache.
3. ReportCanvas caps _MAX_PAGE_SLOTS = 3 and passes pre-computed html_digest
   through _ReportWriteTask to _on_report_written without triple SHA-1 hashing.
4. report_exporter.SETTLE_JS no longer calls c.resize() on every poll tick.
5. echarts_export.py passes a shared cache object to cascadingSlicerOptions,
   debounces the 3D map ResizeObserver (150 ms), and coalesces _LIVE_STYLE_JS
   chart redraws behind a 90 ms timer + requestAnimationFrame.
6. NoteStylePanel and BoardChartStylePanel debounce _emit() with a 100 ms
   QTimer(self) single-shot timer.
"""
from __future__ import annotations

import ast
import base64
import hashlib
import subprocess
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.board_history import BoardHistory
from services.media_asset_store import MediaAssetStore


class TestAuditBatchBR212(unittest.TestCase):
    def test_board_history_prunes_orphaned_media_pool_and_keeps_spilled_refs(self) -> None:
        hist = BoardHistory(
            max_steps=5,
            coalesce_ms=0.0,
            max_memory_steps=2,
            use_disk_cache=True,
        )
        try:
            blobs = [
                f"data:image/png;base64,{chr(65 + i) * 5000}"
                for i in range(7)
            ]
            # Push 7 distinct snapshots with max_steps=5 and max_memory_steps=2.
            # Blobs 0 and 1 get dropped from _undo; blobs 2..4 spill to disk;
            # blobs 5..6 remain in RAM.
            for idx, blob in enumerate(blobs):
                hist.record({"story_cards": [{"image": blob}], "idx": idx}, f"step {idx}")

            self.assertEqual(len(hist._undo), 5)
            self.assertGreaterEqual(hist.disk_entry_count, 1)
            # Only the 5 surviving blobs (indices 2..6) should remain in _media_pool.
            self.assertEqual(len(hist._media_pool), 5)

            # Undo all 5 steps (including spilled disk entries) and verify full hydration.
            current = {"story_cards": [{"image": "data:image/png;base64," + ("Z" * 5000)}]}
            for expected_idx in range(6, 1, -1):
                restored = hist.undo(current)
                self.assertIsNotNone(restored)
                self.assertEqual(restored["idx"], expected_idx)
                self.assertEqual(restored["story_cards"][0]["image"], blobs[expected_idx])
                current = restored

            # Now record a new edit which clears the redo stack (holding blobs 3..6 + Z).
            fresh_blob = "data:image/png;base64," + ("Q" * 5000)
            hist.record({"story_cards": [{"image": fresh_blob}], "idx": 99}, "fresh")
            self.assertEqual(len(hist._undo), 1)
            self.assertEqual(len(hist._redo), 0)
            self.assertEqual(len(hist._media_pool), 1)
            self.assertEqual(next(iter(hist._media_pool.values())), fresh_blob)
        finally:
            hist.close()

    def test_media_asset_store_lru_eviction_by_entries_and_bytes(self) -> None:
        store = MediaAssetStore(max_entries=3, max_bytes=4096)
        try:
            payloads = [bytes([i]) * 512 for i in range(5)]
            urls = [store.store_bytes(p, "image/png") for p in payloads[:3]]
            self.assertEqual(len(store._index), 3)

            # Touch entry 0 so entry 1 becomes the least recently used.
            resolved0 = store.resolve_asset(urls[0])
            self.assertIsNotNone(resolved0)
            self.assertEqual(resolved0[0], payloads[0])

            # Adding entry 3 should evict entry 1 (LRU) and delete its file on disk.
            evicted_name = urls[1].rsplit("/", 1)[-1]
            evicted_path = store._index[evicted_name][0]
            self.assertTrue(evicted_path.exists())

            url3 = store.store_bytes(payloads[3], "image/png")
            self.assertIsNotNone(url3)
            self.assertEqual(len(store._index), 3)
            self.assertIsNone(store.resolve_asset(urls[1]))
            self.assertFalse(evicted_path.exists())
            self.assertIsNotNone(store.resolve_asset(urls[0]))

            # Adding a large blob exceeding max_bytes evicts older entries until under cap.
            big_blob = b"\xAB" * 3800
            big_url = store.store_bytes(big_blob, "image/png")
            self.assertIsNotNone(big_url)
            self.assertLessEqual(store._total_bytes, 4096)
            self.assertEqual(store.resolve_asset(big_url)[0], big_blob)

            # Re-storing an evicted data URI works cleanly without stale _uri_cache hit.
            b64 = base64.b64encode(payloads[1]).decode("ascii")
            uri = f"data:image/png;base64,{b64}"
            restored_url = store.store_data_uri(uri)
            self.assertIsNotNone(restored_url)
            self.assertEqual(store.resolve_asset(restored_url)[0], payloads[1])
        finally:
            store.close()

    def test_report_canvas_slot_cap_and_single_html_digest(self) -> None:
        src = (REPO_ROOT / "desktop" / "widgets" / "report_canvas.py").read_text(encoding="utf-8")
        self.assertIn("_MAX_PAGE_SLOTS = 3", src)
        self.assertNotIn("_MAX_PAGE_SLOTS = 6", src)

        tree = ast.parse(src)
        task_cls = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef) and n.name == "_ReportWriteTask"
        )
        init_fn = next(
            n for n in task_cls.body
            if isinstance(n, ast.FunctionDef) and n.name == "__init__"
        )
        arg_names = [a.arg for a in init_fn.args.args]
        self.assertIn("html_digest", arg_names)

        run_fn = next(
            n for n in task_cls.body
            if isinstance(n, ast.FunctionDef) and n.name == "run"
        )
        run_src = ast.get_source_segment(src, run_fn) or ""
        self.assertIn("self.html_digest[:12]", run_src)
        self.assertIn("self.signals.written.emit(self.page_id, self.html_digest", run_src)

        canvas_cls = next(
            n for n in ast.walk(tree)
            if isinstance(n, ast.ClassDef) and n.name == "ReportCanvas"
        )
        written_fn = next(
            n for n in canvas_cls.body
            if isinstance(n, ast.FunctionDef) and n.name == "_on_report_written"
        )
        written_src = ast.get_source_segment(src, written_fn) or ""
        self.assertIn("len(html_or_digest) == 40", written_src)

    def test_report_exporter_settle_js_has_no_resize_thrash(self) -> None:
        src = (REPO_ROOT / "desktop" / "widgets" / "report_exporter.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        settle_val = None
        for node in tree.body:
            if isinstance(node, ast.Assign):
                for t in node.targets:
                    if isinstance(t, ast.Name) and t.id == "SETTLE_JS":
                        settle_val = ast.literal_eval(node.value)
        self.assertIsInstance(settle_val, str)
        self.assertNotIn("c.resize()", settle_val)
        self.assertIn("echarts.getInstanceByDom", settle_val)

    def test_echarts_export_cache_3d_debounce_and_live_redraw_coalesce(self) -> None:
        src = (REPO_ROOT / "backend" / "modules" / "echarts_export.py").read_text(encoding="utf-8")
        self.assertIn(
            "LF.cascadingSlicerOptions(lyPayload,lyMeta.slicers,message.selection||{},5000,Object.create(null))",
            src,
        )
        self.assertIn("clearTimeout(root.__lytrize3dTimer);root.__lytrize3dTimer=setTimeout(", src)
        self.assertIn("clearTimeout(window.__lytrizeLiveRedrawTimer);window.__lytrizeLiveRedrawTimer=setTimeout(", src)
        self.assertIn("requestAnimationFrame(run)", src)

        # Verify _LIVE_STYLE_JS parses as valid JavaScript in Node.
        import modules.echarts_export as ee

        proc = subprocess.run(
            ["node", "-e", "new Function(process.argv[1]);", ee._LIVE_STYLE_JS],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, f"_LIVE_STYLE_JS syntax error: {proc.stderr}")

    def test_chart_style_panels_debounce_emit_with_qtimer_self(self) -> None:
        src = (REPO_ROOT / "desktop" / "widgets" / "chart_style_panel.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        for cls_name in ("NoteStylePanel", "BoardChartStylePanel"):
            cls_node = next(
                n for n in ast.walk(tree)
                if isinstance(n, ast.ClassDef) and n.name == cls_name
            )
            cls_src = ast.get_source_segment(src, cls_node) or ""
            self.assertIn("self._emit_timer = QTimer(self)", cls_src)
            self.assertIn("self._emit_timer.setInterval(100)", cls_src)
            self.assertIn("self._emit_timer.start()", cls_src)
            methods = {n.name for n in cls_node.body if isinstance(n, ast.FunctionDef)}
            self.assertIn("_flush_emit", methods)


if __name__ == "__main__":
    unittest.main()
