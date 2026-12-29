"""Regression tests for Batch A (R211): PDF A4 single-sheet fit, Metrics Save crash, DataCleaner thread race and live_filter stack safety."""

from __future__ import annotations

import ast
import json
import subprocess
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class TestAuditBatchAR211(unittest.TestCase):
    def test_pdf_pre_print_fit_handles_single_and_multi_page_without_overflow(self) -> None:
        from desktop.widgets.report_exporter import build_pre_print_fit_js

        js_land = build_pre_print_fit_js("Landscape")
        js_port = build_pre_print_fit_js("Portrait")

        harness = f"""
const runFit = (fitCode, mode) => {{
  const makeEl = (tag, id, cls, rect, tiles) => {{
    const el = {{
      tagName: tag.toUpperCase(),
      id: id || '',
      className: cls || '',
      style: {{}},
      attributes: {{}},
      children: [],
      parentNode: null,
      scrollWidth: rect.w,
      scrollHeight: rect.h,
      clientWidth: rect.w,
      clientHeight: rect.h,
      classList: {{
        _set: new Set((cls || '').split(/\\s+/).filter(Boolean)),
        add(c) {{ this._set.add(c); el.className = Array.from(this._set).join(' '); }},
        contains(c) {{ return this._set.has(c); }},
      }},
      setAttribute(k, v) {{ this.attributes[k] = String(v); }},
      getAttribute(k) {{ return this.attributes[k] || null; }},
      getBoundingClientRect() {{ return {{ left: 0, top: 0, right: rect.w, bottom: rect.h, width: rect.w, height: rect.h }}; }},
      querySelectorAll(sel) {{
        if (sel.includes('.tile')) return tiles || [];
        return [];
      }},
      appendChild(child) {{ child.parentNode = el; this.children.push(child); return child; }},
      insertBefore(newNode, refNode) {{
        newNode.parentNode = el;
        const idx = this.children.indexOf(refNode);
        if (idx >= 0) this.children.splice(idx, 0, newNode);
        else this.children.push(newNode);
        return newNode;
      }},
    }};
    return el;
  }};

  const rootBody = makeEl('body', '', '', {{ w: 1200, h: 900 }}, []);
  const head = makeEl('head', '', '', {{ w: 0, h: 0 }}, []);
  const docEl = makeEl('html', '', '', {{ w: 1200, h: 900 }}, []);
  const byId = {{}};
  let pages = [];
  if (mode === 'single') {{
    const tile1 = makeEl('div', '', 'tile', {{ w: 1380, h: 1080 }}, []);
    const board = makeEl('main', 'board', 'ly-canvas', {{ w: 1380, h: 1080 }}, [tile1]);
    rootBody.appendChild(board);
    byId['board'] = board;
  }} else {{
    const t1 = makeEl('div', '', 'tile', {{ w: 1200, h: 850 }}, []);
    const t2 = makeEl('div', '', 'tile', {{ w: 1200, h: 4000 }}, []);
    const p1 = makeEl('div', 'p1', 'ly-page on', {{ w: 1200, h: 850 }}, [t1]);
    const p2 = makeEl('div', 'p2', 'ly-page', {{ w: 1200, h: 4000 }}, [t2]);
    rootBody.appendChild(p1);
    rootBody.appendChild(p2);
    pages = [p1, p2];
  }}

  global.window = {{ dispatchEvent() {{}} }};
  global.Event = function(n) {{ this.type = n; }};
  global.document = {{
    documentElement: docEl,
    head,
    body: rootBody,
    getElementById(id) {{ return byId[id] || null; }},
    createElement(tag) {{ return makeEl(tag, '', '', {{ w: 0, h: 0 }}, []); }},
    querySelector(sel) {{ return sel === '.ly-canvas' ? (byId['board'] || null) : null; }},
    querySelectorAll(sel) {{
      if (sel === '.ly-page') return pages;
      return [];
    }},
  }};

  const ret = eval(fitCode);
  const sheets = rootBody.children.filter(c => String(c.className || '').includes('ly-print-sheet'));
  return {{
    ret,
    fittedAttr: docEl.getAttribute('data-ly-print-fitted'),
    sheetCount: sheets.length,
    sheets: sheets.map(s => ({{
      w: s.style.width,
      h: s.style.height,
      overflow: s.style.overflow,
      breakAfter: s.style.breakAfter,
      childTransform: s.children[0] && s.children[0].style.transform,
      childW: s.children[0] && s.children[0].style.width,
      childH: s.children[0] && s.children[0].style.height,
      childFitted: s.children[0] && s.children[0].classList.contains('ly-print-fitted'),
    }})),
  }};
}};

const singleLand = runFit({json.dumps(js_land)}, 'single');
const multiLand = runFit({json.dumps(js_land)}, 'multi');
const singlePort = runFit({json.dumps(js_port)}, 'single');
console.log(JSON.stringify({{ singleLand, multiLand, singlePort }}));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True, timeout=15)
        out = json.loads(proc.stdout.strip().splitlines()[-1])

        sl = out["singleLand"]
        self.assertEqual(sl["ret"], "revealed:1")
        self.assertEqual(sl["fittedAttr"], "1")
        self.assertEqual(sl["sheetCount"], 1)
        self.assertEqual(sl["sheets"][0]["w"], "1035px")
        self.assertEqual(sl["sheets"][0]["h"], "706px")
        self.assertEqual(sl["sheets"][0]["overflow"], "hidden")
        self.assertEqual(sl["sheets"][0]["breakAfter"], "auto")
        self.assertTrue(sl["sheets"][0]["childFitted"])
        self.assertIn("scale(", sl["sheets"][0]["childTransform"])

        ml = out["multiLand"]
        self.assertEqual(ml["ret"], "revealed:2")
        self.assertEqual(ml["sheetCount"], 2)
        self.assertEqual(ml["sheets"][0]["breakAfter"], "page")
        self.assertEqual(ml["sheets"][1]["breakAfter"], "auto")
        # 4000px tall second page must scale below 0.25 so it fits inside 706px without leaking
        scale_str = ml["sheets"][1]["childTransform"].split("scale(")[1].rstrip(")")
        self.assertLessEqual(float(scale_str) * 4008.0, 706.5)

        sp = out["singlePort"]
        self.assertEqual(sp["sheets"][0]["w"], "706px")
        self.assertEqual(sp["sheets"][0]["h"], "1035px")

    def test_live_filter_handles_200k_array_min_max_without_stack_overflow(self) -> None:
        lf_path = REPO_ROOT / "backend" / "assets" / "echarts" / "lytrize_live_filter.js"
        src = lf_path.read_text(encoding="utf-8")
        self.assertNotIn("Math.min.apply", src)
        self.assertNotIn("Math.max.apply", src)

        harness = f"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync({json.dumps(str(lf_path))}, 'utf8');
const sandbox = {{ window: {{}}, console }};
vm.createContext(sandbox);
vm.runInContext(code, sandbox);
const LF = sandbox.window.LytrizeLiveFilter;
const n = 200000;
const grp = new Array(n);
const vals = new Array(n);
const idx = new Array(n);
for (let i = 0; i < n; i++) {{ grp[i] = 'A'; vals[i] = i - 50000; idx[i] = i; }}
const payload = {{ columns: ['g', 'x'], rows: [grp, vals] }};
const mnRes = LF.aggregate(payload, idx, 'g', 'x', 'min');
const mxRes = LF.aggregate(payload, idx, 'g', 'x', 'max');
console.log(JSON.stringify({{ mn: Array.isArray(mnRes) ? mnRes[0][1] : mnRes.A, mx: Array.isArray(mxRes) ? mxRes[0][1] : mxRes.A }}));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, check=True, timeout=20)
        out = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertEqual(out["mn"], -50000)
        self.assertEqual(out["mx"], 149999)

    def test_metrics_panel_no_missing_schedule_preview_call(self) -> None:
        mp = (REPO_ROOT / "desktop" / "pages" / "metrics_panel.py").read_text(encoding="utf-8")
        self.assertNotIn("_schedule_preview(", mp)
        self.assertIn("self._on_preview()", mp)

    def test_data_cleaner_compute_validate_uses_df_snap_only(self) -> None:
        dc_path = REPO_ROOT / "desktop" / "pages" / "data_cleaner_panel.py"
        tree = ast.parse(dc_path.read_text(encoding="utf-8"), filename=str(dc_path))
        fn = None
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name == "_compute_validate":
                fn = node
                break
        self.assertIsNotNone(fn)
        body_src = ast.unparse(fn)
        self.assertNotIn("self._df", body_src)
        self.assertNotIn("range(df_snap.height)", body_src)
        self.assertIn("pl.int_range", body_src)


if __name__ == "__main__":
    unittest.main()
