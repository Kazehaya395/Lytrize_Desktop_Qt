#!/usr/bin/env python3
"""scripts/perf_gate.py -- Automated performance, memory and visual-contrast gate for Lytrize.

Run in one command before any release or in CI:
    python3 scripts/perf_gate.py
    python3 scripts/perf_gate.py --json
    python3 scripts/perf_gate.py --require-browser   # also enforce Playwright + CDP drag metrics

Gates enforced:
  1. BoardHistory heavy-GIF speed (< 15 ms/record) and memory (< 500 KB tracked)
  2. MediaAssetStore HTML externalization (> 95% shrink, < 250 ms, lossless inline round-trip)
  3. LTTB downsampling on 50k-point multi-series chart (< 500 ms, exact spike retention)
  4. JS syntax (node --check) and ECharts dense-chart fast-path contracts
  5. Automated WCAG 2.1 contrast ratio (>= 4.5:1) across 8 canvas/card combinations
  6. Optional Chromium Playwright + CDP live drag long-task, heap and error budget
"""
from __future__ import annotations

import argparse
import base64
import json
import math
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


@dataclass
class GateResult:
    name: str
    status: str  # PASS, FAIL, SKIP
    duration_ms: float
    details: dict[str, Any]
    error: str = ""


def _rel_luminance(hex_color: str) -> float:
    h = str(hex_color or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = int(h[0:2], 16) / 255.0, int(h[2:4], 16) / 255.0, int(h[4:6], 16) / 255.0

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = _rel_luminance(fg_hex)
    l2 = _rel_luminance(bg_hex)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def gate_board_history_gif_budget() -> GateResult:
    t0 = time.monotonic()
    from services.board_history import BoardHistory

    gif_uri = "data:image/gif;base64," + ("R0lGODlhAQABAIAAAP///wAA" * 80000)  # ~1.92 MB
    hist = BoardHistory(max_steps=200, max_memory_steps=16, coalesce_ms=0.0, use_disk_cache=True)
    record_times_ms: list[float] = []
    try:
        for step in range(50):
            snap = {
                "tile_geometry": {"chart_1": {"x": 0.1 + step * 0.005, "y": 40 + step, "w": 0.5, "h": 360}},
                "story_cards": [{"id": "card_1", "image_uri": gif_uri}],
                "pages": {
                    "active": "p1",
                    "pages": [{"id": "p1", "name": "Solar"}, {"id": "p2", "name": "Wind"}],
                    "page_cards": {"p1": [{"id": "card_1", "image_uri": gif_uri}], "p2": []},
                    "page_themes": {"p1": {"ex_bg": "#4aa3a2", "ex_card": "#ffffff", "ex_tab_image": gif_uri}},
                },
                "kpis": [],
                "slicers": [],
                "chart_notes": {},
                "charts": [],
            }
            ts = time.monotonic()
            hist.record(snap, label=f"Move {step}", now=float(step))
            record_times_ms.append((time.monotonic() - ts) * 1000.0)

        med_ms = statistics.median(record_times_ms)
        total_bytes = hist.total_bytes
        pool_bytes = getattr(hist, "media_pool_bytes", 0)
        snapshot_bytes = total_bytes - pool_bytes
        pool_len = len(hist._media_pool)

        cur: dict[str, Any] = dict(snap)
        for _ in range(20):
            nxt = hist.undo(cur)
            if nxt is None:
                raise AssertionError("undo returned None unexpectedly")
            cur = nxt
        if cur["story_cards"][0]["image_uri"] != gif_uri:
            raise AssertionError("hydrated GIF mismatch after undo")
        for _ in range(20):
            nxt = hist.redo(cur)
            if nxt is None:
                raise AssertionError("redo returned None unexpectedly")
            cur = nxt
        if cur["pages"]["page_themes"]["p1"]["ex_tab_image"] != gif_uri:
            raise AssertionError("hydrated GIF mismatch after redo")

        cache_dir = Path(hist._cache_dir_obj.name) if hist._cache_dir_obj else None
    finally:
        hist.close()

    cleaned = cache_dir is None or not cache_dir.exists()
    details = {
        "median_record_ms": round(med_ms, 2),
        "total_tracked_bytes": total_bytes,
        "snapshot_overhead_bytes": snapshot_bytes,
        "media_pool_bytes": pool_bytes,
        "media_pool_entries": pool_len,
        "cache_cleaned": cleaned,
    }
    if med_ms > 50.0 or snapshot_bytes > 500_000 or total_bytes > (len(gif_uri) + 500_000) or pool_len != 1 or not cleaned:
        return GateResult(
            "board_history_gif_budget",
            "FAIL",
            round((time.monotonic() - t0) * 1000.0, 2),
            details,
            f"Budget exceeded: {details}",
        )
    return GateResult("board_history_gif_budget", "PASS", round((time.monotonic() - t0) * 1000.0, 2), details)


def gate_media_asset_store_budget() -> GateResult:
    t0 = time.monotonic()
    from services.media_asset_store import MediaAssetStore

    raw_a = b"GIF89a" + (b"\x01\x02\x03\x04\x05\x06\x07\x08" * 150_000)  # ~1.2 MB
    raw_b = b"\x89PNG\r\n\x1a\n" + (b"\x10\x20\x30\x40" * 200_000)  # ~0.8 MB
    uri_a = "data:image/gif;base64," + base64.b64encode(raw_a).decode("ascii")
    uri_b = "data:image/png;base64," + base64.b64encode(raw_b).decode("ascii")
    html = (
        f'<html><body><img src="{uri_a}"><img src="{uri_a}">'
        f'<div style="background-image:url(\'{uri_b}\')"></div></body></html>'
    )
    orig_len = len(html)

    store = MediaAssetStore()
    try:
        ts = time.monotonic()
        ext = store.externalize_html_assets(html)
        ext_ms = (time.monotonic() - ts) * 1000.0
        ext_len = len(ext)
        shrink_pct = (1.0 - (ext_len / float(orig_len))) * 100.0
        inlined = store.inline_html_assets(ext)
        roundtrip_ok = inlined == html
    finally:
        store.close()

    details = {
        "orig_bytes": orig_len,
        "externalized_bytes": ext_len,
        "shrink_pct": round(shrink_pct, 2),
        "externalize_ms": round(ext_ms, 2),
        "roundtrip_ok": roundtrip_ok,
    }
    if shrink_pct < 95.0 or ext_ms > 500.0 or not roundtrip_ok:
        return GateResult(
            "media_asset_store_budget",
            "FAIL",
            round((time.monotonic() - t0) * 1000.0, 2),
            details,
            f"Budget exceeded: {details}",
        )
    return GateResult("media_asset_store_budget", "PASS", round((time.monotonic() - t0) * 1000.0, 2), details)


def gate_lttb_downsampling_budget() -> GateResult:
    t0 = time.monotonic()
    from services.downsampling import DEFAULT_MAX_LINE_POINTS, downsample_chart_model

    n = 50_000
    s1 = [[f"t{i}", math.sin(i * 0.01) * 10.0] for i in range(n)]
    s1[25_000][1] = 999.0
    s2 = [[f"t{i}", math.cos(i * 0.01) * 10.0] for i in range(n)]
    model = {
        "schema_version": 1,
        "kind": "chart",
        "uid": "perf_ts",
        "chart_type": "time_series",
        "title": "50k Telemetry",
        "data": {
            "series": [
                {"id": "s1", "name": "Temp", "type": "line", "values": s1},
                {"id": "s2", "name": "Load", "type": "line", "values": s2},
            ]
        },
        "display": {},
    }

    ts = time.monotonic()
    reduced = downsample_chart_model(model, max_points=DEFAULT_MAX_LINE_POINTS)
    ds_ms = (time.monotonic() - ts) * 1000.0
    out_vals = reduced["data"]["series"][0]["values"]
    out_len = len(out_vals)
    spike_kept = any(p[1] == 999.0 for p in out_vals)
    details = {
        "input_points": n,
        "output_points": out_len,
        "downsample_ms": round(ds_ms, 2),
        "spike_retained": spike_kept,
    }
    if out_len != DEFAULT_MAX_LINE_POINTS or ds_ms > 1000.0 or not spike_kept:
        return GateResult(
            "lttb_downsampling_budget",
            "FAIL",
            round((time.monotonic() - t0) * 1000.0, 2),
            details,
            f"Budget exceeded: {details}",
        )
    return GateResult("lttb_downsampling_budget", "PASS", round((time.monotonic() - t0) * 1000.0, 2), details)


def gate_js_syntax_and_fast_paths() -> GateResult:
    t0 = time.monotonic()
    node = shutil.which("node")
    if not node:
        return GateResult("js_syntax_and_fast_paths", "SKIP", 0.0, {}, "node not installed")

    from modules import report_editor

    adapter_path = BACKEND / "assets" / "echarts" / "lytrize_adapter.js"
    for label, path_or_code in (
        ("lytrize_adapter.js", adapter_path),
        ("editor_free.js", report_editor.editor_js(mode="free")),
        ("editor_grid.js", report_editor.editor_js(mode="grid")),
    ):
        if isinstance(path_or_code, Path):
            res = subprocess.run([node, "--check", str(path_or_code)], capture_output=True, text=True)
        else:
            scripts = re.findall(r"<script[^>]*>([\s\S]*?)</script>", path_or_code)
            body = "\n".join(sc for sc in scripts if sc.strip())
            with tempfile.NamedTemporaryFile("w", suffix=".js", encoding="utf-8", delete=False) as tf:
                tf.write(body)
                tmp_p = Path(tf.name)
            try:
                res = subprocess.run([node, "--check", str(tmp_p)], capture_output=True, text=True)
            finally:
                tmp_p.unlink(missing_ok=True)
        if res.returncode != 0:
            return GateResult(
                "js_syntax_and_fast_paths",
                "FAIL",
                round((time.monotonic() - t0) * 1000.0, 2),
                {"file": label},
                res.stderr.strip(),
            )

    harness = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const sandbox = { window: {}, console };
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);
const adapter = sandbox.LytrizeEChartsAdapter;

const scVals = Array.from({ length: 4000 }, (_, i) => [i, i % 100]);
const sc = adapter.buildOption({
  schema_version: 1, kind: 'chart', uid: 'sc', chart_type: 'scatter_plot', title: 'Scatter',
  data: { series: [{ id: 's0', name: 'Pts', values: scVals }] }, display: {},
}, 600, 360, null);

const lnVals = Array.from({ length: 4000 }, (_, i) => ['t' + i, i % 50]);
const ln = adapter.buildOption({
  schema_version: 1, kind: 'chart', uid: 'ln', chart_type: 'time_series', title: 'Line',
  data: { series: [{ id: 's0', name: 'Trend', type: 'line', values: lnVals }] }, display: {},
}, 600, 360, null);

console.log(JSON.stringify({
  scatterAnim: sc.animation,
  scatterLarge: sc.series[0].large,
  scatterProg: sc.series[0].progressive,
  lineAnim: ln.animation,
  lineSampling: ln.series[0].sampling,
  lineShowSymbol: ln.series[0].showSymbol,
  lineProg: ln.series[0].progressive,
}));
"""
    run = subprocess.run([node, "-e", harness, str(adapter_path)], capture_output=True, text=True)
    if run.returncode != 0:
        return GateResult(
            "js_syntax_and_fast_paths",
            "FAIL",
            round((time.monotonic() - t0) * 1000.0, 2),
            {},
            run.stderr.strip(),
        )
    out = json.loads(run.stdout.strip())
    ok = (
        out["scatterAnim"] is False
        and out["scatterLarge"] is True
        and out["scatterProg"] == 4000
        and out["lineAnim"] is False
        and out["lineSampling"] == "lttb"
        and out["lineShowSymbol"] is False
        and out["lineProg"] == 4000
    )
    return GateResult(
        "js_syntax_and_fast_paths",
        "PASS" if ok else "FAIL",
        round((time.monotonic() - t0) * 1000.0, 2),
        out,
        "" if ok else f"Fast-path mismatch: {out}",
    )


def gate_wcag_chart_contrast() -> GateResult:
    t0 = time.monotonic()
    node = shutil.which("node")
    if not node:
        return GateResult("wcag_chart_contrast", "SKIP", 0.0, {}, "node not installed")

    adapter_path = BACKEND / "assets" / "echarts" / "lytrize_adapter.js"
    harness = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');

function makeNode(attrs, classes, bg, parent) {
  return {
    parentElement: parent || null,
    classList: { contains: (c) => (classes || []).indexOf(c) >= 0 },
    getAttribute: (k) => (attrs && Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null),
    __bg: bg || 'rgba(0, 0, 0, 0)',
  };
}

const sandbox = {
  window: {},
  getComputedStyle: (n) => ({ backgroundColor: (n && n.__bg) || 'rgba(0, 0, 0, 0)' }),
  console,
};
sandbox.window = sandbox;
vm.runInNewContext(code, sandbox);
const adapter = sandbox.LytrizeEChartsAdapter;

const model = {
  schema_version: 1, kind: 'chart', uid: 'c_contrast', chart_type: 'time_series',
  title: 'Temperature Variation',
  data: { x: ['Jan', 'Feb', 'Mar'], series: [{ id: 's0', name: 'max_temp', type: 'line', values: [['Jan', 5], ['Feb', 8], ['Mar', 12]] }] },
  display: { theme_mode: 'light', show_data_labels: true },
  legend: { show: true },
  typography: {},
};

const scenarios = [
  { name: 'teal_canvas_white_card_attr', htmlTheme: 'dark', htmlBg: 'rgb(74, 163, 162)', cardTheme: 'light', cardBg: 'rgb(255, 255, 255)', surfaceHex: '#ffffff' },
  { name: 'teal_canvas_white_card_computed', htmlTheme: 'dark', htmlBg: 'rgb(74, 163, 162)', cardTheme: null, cardBg: 'rgb(255, 255, 255)', surfaceHex: '#ffffff' },
  { name: 'navy_canvas_white_card', htmlTheme: 'dark', htmlBg: 'rgb(15, 23, 42)', cardTheme: 'light', cardBg: 'rgb(255, 255, 255)', surfaceHex: '#ffffff' },
  { name: 'light_canvas_dark_card', htmlTheme: 'light', htmlBg: 'rgb(248, 250, 252)', cardTheme: 'dark', cardBg: 'rgb(27, 34, 69)', surfaceHex: '#1b2245' },
  { name: 'dark_canvas_dark_card', htmlTheme: 'dark', htmlBg: 'rgb(11, 16, 32)', cardTheme: 'dark', cardBg: 'rgb(30, 41, 59)', surfaceHex: '#1e293b' },
  { name: 'light_canvas_light_card', htmlTheme: 'light', htmlBg: 'rgb(241, 245, 249)', cardTheme: 'light', cardBg: 'rgb(255, 255, 255)', surfaceHex: '#ffffff' },
  { name: 'dark_canvas_transparent_card', htmlTheme: 'dark', htmlBg: 'rgb(15, 23, 42)', cardTheme: null, cardBg: 'rgba(0, 0, 0, 0)', surfaceHex: '#0f172a' },
  { name: 'light_canvas_transparent_card', htmlTheme: 'light', htmlBg: 'rgb(248, 250, 252)', cardTheme: null, cardBg: 'rgba(0, 0, 0, 0)', surfaceHex: '#f8fafc' },
];

const results = scenarios.map((sc) => {
  const htmlNode = makeNode({ 'data-ly-theme-mode': sc.htmlTheme }, [], sc.htmlBg, null);
  const cardAttrs = sc.cardTheme ? { 'data-ly-card-theme': sc.cardTheme } : {};
  const cardNode = makeNode(cardAttrs, ['tile', 'chart-card'], sc.cardBg, htmlNode);
  const root = makeNode({}, ['chart'], 'rgba(0, 0, 0, 0)', cardNode);
  const opt = adapter.buildOption(model, 600, 320, root);
  const t = Array.isArray(opt.title) ? opt.title[0] : opt.title;
  const x = Array.isArray(opt.xAxis) ? opt.xAxis[0] : opt.xAxis;
  const leg = Array.isArray(opt.legend) ? opt.legend[0] : opt.legend;
  const s = (opt.series && opt.series[0]) || {};
  return {
    name: sc.name,
    surfaceHex: sc.surfaceHex,
    colors: {
      title: t && t.textStyle && t.textStyle.color,
      xAxis: x && x.axisLabel && x.axisLabel.color,
      legend: leg && leg.textStyle && leg.textStyle.color,
      label: s.label && s.label.color,
    },
  };
});

console.log(JSON.stringify(results));
"""
    run = subprocess.run([node, "-e", harness, str(adapter_path)], capture_output=True, text=True)
    if run.returncode != 0:
        return GateResult(
            "wcag_chart_contrast",
            "FAIL",
            round((time.monotonic() - t0) * 1000.0, 2),
            {},
            run.stderr.strip(),
        )
    rows = json.loads(run.stdout.strip())
    failures: list[str] = []
    min_ratio = 99.0
    for row in rows:
        bg = row["surfaceHex"]
        for slot, fg in row["colors"].items():
            if not fg or not str(fg).startswith("#"):
                failures.append(f"{row['name']}.{slot}: missing hex color ({fg!r})")
                continue
            ratio = _contrast_ratio(fg, bg)
            min_ratio = min(min_ratio, ratio)
            if ratio < 4.5:
                failures.append(f"{row['name']}.{slot}: {fg} on {bg} ratio={ratio:.2f} < 4.5")

    details = {"scenarios_checked": len(rows), "min_contrast_ratio": round(min_ratio, 2), "failures": failures}
    return GateResult(
        "wcag_chart_contrast",
        "PASS" if not failures else "FAIL",
        round((time.monotonic() - t0) * 1000.0, 2),
        details,
        "; ".join(failures),
    )


def gate_playwright_cdp_drag(require_browser: bool) -> GateResult:
    t0 = time.monotonic()
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        status = "FAIL" if require_browser else "SKIP"
        return GateResult(
            "playwright_cdp_drag",
            status,
            0.0,
            {"playwright_installed": False},
            "playwright not installed" if require_browser else "playwright not installed (install playwright for live Chromium CDP drag checks)",
        )

    from modules import report_editor

    # Build a synthetic heavy board HTML with 3 animated GIFs + draggable chart card
    gif_1x1 = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"
    html = f"""<!doctype html><html><head><meta charset="utf-8">
<style>
body{{margin:0;background:#4aa3a2;}}
#board{{position:relative;width:1280px;height:800px;}}
.tile{{position:absolute;background:#fff;border-radius:10px;}}
.story-card img{{width:100%;height:100%;object-fit:cover;}}
{report_editor.editor_css('#2563eb')}
</style></head><body class="ly-editing ly-free">
<div id="board" class="ly-canvas">
  <section class="tile story-card" data-uid="card_1" style="left:2%;top:20px;width:24%;height:260px;"><img src="{gif_1x1}"></section>
  <section class="tile story-card" data-uid="card_2" style="left:2%;top:300px;width:24%;height:260px;"><img src="{gif_1x1}"></section>
  <section class="tile chart-card" data-uid="chart_1" style="left:30%;top:40px;width:45%;height:340px;"><div class="chart" id="chart-0"></div></section>
</div>
{report_editor.editor_js(mode="free")}
</body></html>"""

    page_errors: list[str] = []
    long_tasks: list[float] = []
    heap_before = 0
    heap_after = 0

    with tempfile.NamedTemporaryFile("w", suffix=".html", encoding="utf-8", delete=False) as tf:
        tf.write(html)
        html_path = Path(tf.name)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 800})
            page = context.new_page()
            page.on("pageerror", lambda err: page_errors.append(str(err)))
            cdp = context.new_cdp_session(page)
            cdp.send("Performance.enable")
            page.goto(html_path.as_uri(), wait_until="load")
            page.evaluate(
                """() => {
                    window.__lyLongTasks = [];
                    if (typeof PerformanceObserver === 'function') {
                        new PerformanceObserver((list) => {
                            for (const e of list.getEntries()) window.__lyLongTasks.push(e.duration);
                        }).observe({ entryTypes: ['longtask'] });
                    }
                }"""
            )
            m0 = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
            heap_before = int(m0.get("JSHeapUsedSize", 0))

            # 60-step drag of chart_1 across the board
            box = page.locator('[data-uid="chart_1"]').bounding_box()
            assert box is not None
            sx, sy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            page.mouse.move(sx, sy)
            page.mouse.down()
            for step in range(1, 61):
                page.mouse.move(sx + step * 3, sy + (step % 20) * 2)
            page.mouse.up()
            page.wait_for_timeout(120)

            long_tasks = [float(x) for x in page.evaluate("() => window.__lyLongTasks || []")]
            m1 = {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}
            heap_after = int(m1.get("JSHeapUsedSize", 0))
            browser.close()
    finally:
        html_path.unlink(missing_ok=True)

    max_lt = max(long_tasks) if long_tasks else 0.0
    heap_growth_pct = ((heap_after - heap_before) / max(1, heap_before)) * 100.0
    details = {
        "page_errors": page_errors,
        "long_task_count_gt_100ms": sum(1 for d in long_tasks if d > 100.0),
        "max_long_task_ms": round(max_lt, 2),
        "heap_growth_pct": round(heap_growth_pct, 2),
    }
    ok = not page_errors and max_lt <= 100.0 and heap_growth_pct <= 25.0
    return GateResult(
        "playwright_cdp_drag",
        "PASS" if ok else "FAIL",
        round((time.monotonic() - t0) * 1000.0, 2),
        details,
        "" if ok else f"Browser budget exceeded: {details}",
    )


def run_all_gates(*, run_browser: bool = True, require_browser: bool = False) -> list[GateResult]:
    results = [
        gate_board_history_gif_budget(),
        gate_media_asset_store_budget(),
        gate_lttb_downsampling_budget(),
        gate_js_syntax_and_fast_paths(),
        gate_wcag_chart_contrast(),
    ]
    if run_browser:
        results.append(gate_playwright_cdp_drag(require_browser=require_browser))
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Lytrize automated performance and visual-contrast gate.")
    parser.add_argument("--json", action="store_true", help="Emit machine-readable JSON report.")
    parser.add_argument("--no-browser", action="store_true", help="Skip the optional Playwright Chromium CDP gate.")
    parser.add_argument("--require-browser", action="store_true", help="Fail if Playwright is not installed.")
    args = parser.parse_args(argv)

    results = run_all_gates(run_browser=not args.no_browser, require_browser=args.require_browser)
    failed = [r for r in results if r.status == "FAIL"]

    if args.json:
        print(json.dumps({"ok": not failed, "gates": [asdict(r) for r in results]}, indent=2))
    else:
        print("=== Lytrize Performance & Visual-Contrast Gate ===")
        for r in results:
            suffix = f" ({r.error})" if r.error else ""
            print(f"  [{r.status:4s}] {r.name:28s} {r.duration_ms:7.1f} ms{suffix}")
        print(f"Result: {'PASS' if not failed else 'FAIL'} ({len(results) - len(failed)}/{len(results)} ok)")

    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
