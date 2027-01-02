"""backend/services/story_dynamic_service.py -- Dynamic text & tooltip helpers for Story Cards.

Pure-Python (zero Qt, optional Polars) module providing:
- ``tooltip_bound_chart_uids(story_cards)``: returns the set of chart UIDs
  currently bound to a Story Card's Visual-in-Tooltip popup so Board Canvas
  can hide them from the top-level grid without deleting them from Visual Lab
  or pruning their saved geometry.
- ``resolve_dynamic_text(...)``: resolves inline dynamic tokens inside Story
  Card body/heading text and Hover Tooltip text:
    * ``{{metric:Name}}``            -- evaluates a SemanticCatalog metric
    * ``{{agg:func(column)}}``       -- sum/mean/avg/min/max/count/nunique/median
    * ``{{top:grp by val agg=mean}}`` (and ``top_name``, ``top_val``)
    * ``{{bottom:grp by val agg=mean}}`` (and ``bottom_name``, ``bottom_val``)
    * ``{{formula:expr}}``           -- AST-whitelisted arithmetic & aggs only
- ``resolve_story_cards(...)``: returns shallow-cloned story cards with
  resolved ``_resolved_title``, ``_resolved_text`` and tooltip
  ``_resolved_text`` fields so the raw token templates stay intact for editing.
"""
from __future__ import annotations

import ast
import copy
import math
import re
import statistics
from typing import Any, Callable, Iterable, Optional

_TOKEN_RE = re.compile(r"\{\{\s*(metric|agg|top|top_name|top_val|bottom|bottom_name|bottom_val|formula)\s*:\s*(.+?)\s*\}\}", re.IGNORECASE)
_AGG_RE = re.compile(r"^\s*([a-zA-Z_]+)\s*\(\s*(.+?)\s*\)\s*$")
_RANK_RE = re.compile(
    r"^\s*(.+?)\s+by\s+(.+?)(?:\s+agg\s*=\s*([a-zA-Z_]+))?\s*$",
    re.IGNORECASE,
)

_ALLOWED_AGGS = frozenset({"sum", "mean", "avg", "min", "max", "count", "nunique", "median"})
_ALLOWED_MATH_FUNCS = frozenset({"abs", "round"})
_ALLOWED_BINOPS = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Mult: lambda a, b: a * b,
    ast.Div: lambda a, b: a / b if b != 0 else float("nan"),
    ast.FloorDiv: lambda a, b: a // b if b != 0 else float("nan"),
    ast.Mod: lambda a, b: a % b if b != 0 else float("nan"),
    ast.Pow: lambda a, b: a ** b if abs(b) <= 12 else float("nan"),
}
_ALLOWED_UNARYOPS = {
    ast.UAdd: lambda a: +a,
    ast.USub: lambda a: -a,
}


def tooltip_bound_chart_uids(story_cards: Optional[Iterable[dict]]) -> set[str]:
    """Return the set of chart UIDs bound to active Visual-in-Tooltip Story Cards."""
    bound: set[str] = set()
    for card in (story_cards or []):
        if not isinstance(card, dict):
            continue
        tip = card.get("tooltip")
        if not isinstance(tip, dict):
            continue
        if str(tip.get("mode", "off")).strip().lower() == "chart":
            uid = str(tip.get("chart_uid", "") or "").strip()
            if uid:
                bound.add(uid)
    return bound


def _format_scalar(val: Any) -> str:
    """Format a resolved scalar cleanly for narrative display."""
    if val is None:
        return "--"
    if isinstance(val, bool):
        return "True" if val else "False"
    if isinstance(val, int):
        return f"{val:,}"
    if isinstance(val, float):
        if not math.isfinite(val):
            return "--"
        if abs(val - round(val)) < 1e-9 and abs(val) < 1e12:
            return f"{int(round(val)):,}"
        if abs(val) >= 1000:
            return f"{val:,.2f}".rstrip("0").rstrip(".")
        return f"{val:.4g}" if abs(val) < 0.01 else f"{val:.2f}".rstrip("0").rstrip(".")
    return str(val)


def _extract_column_values(
    col_name: str,
    df: Any = None,
    rows: Optional[list[dict]] = None,
) -> list[Any]:
    """Extract raw values for *col_name* from a Polars/Pandas DataFrame or list of dicts."""
    name = col_name.strip().strip('"').strip("'")
    if not name:
        return []
    if df is not None:
        cols = list(getattr(df, "columns", []) or [])
        matched = name if name in cols else next((c for c in cols if c.lower() == name.lower()), None)
        if matched is not None:
            series = df[matched]
            if hasattr(series, "to_list"):
                return list(series.to_list())
            if hasattr(series, "tolist"):
                return list(series.tolist())
            return list(series)
    if rows:
        if rows and isinstance(rows[0], dict):
            keys = list(rows[0].keys())
            matched = name if name in keys else next((k for k in keys if str(k).lower() == name.lower()), None)
            if matched is not None:
                return [r.get(matched) for r in rows if isinstance(r, dict)]
    return []


def _to_floats(values: Iterable[Any]) -> list[float]:
    out: list[float] = []
    for v in values:
        if v is None or isinstance(v, bool):
            continue
        try:
            f = float(v)
            if math.isfinite(f):
                out.append(f)
        except (TypeError, ValueError):
            continue
    return out


def _is_valid_value(v: Any) -> bool:
    # DC-02 canonical contract: None, empty string "" and float NaN are missing; exact case preserved.
    if v is None or v == "":
        return False
    if isinstance(v, float) and math.isnan(v):
        return False
    return True


def _compute_agg(func_name: str, values: list[Any]) -> Optional[float]:
    fn = func_name.strip().lower()
    if fn == "count":
        return float(sum(1 for v in values if _is_valid_value(v)))
    if fn == "nunique":
        return float(len({v for v in values if _is_valid_value(v)}))
    nums = _to_floats(values)
    if not nums:
        return None
    if fn == "sum":
        return sum(nums)
    if fn in ("mean", "avg"):
        return sum(nums) / len(nums)
    if fn == "min":
        return min(nums)
    if fn == "max":
        return max(nums)
    if fn == "median":
        return float(statistics.median(nums))
    return None


def _compute_rank(
    group_col: str,
    val_col: str,
    agg_name: str,
    *,
    is_top: bool,
    df: Any = None,
    rows: Optional[list[dict]] = None,
) -> tuple[Optional[str], Optional[float]]:
    """Group by *group_col*, aggregate *val_col* using *agg_name*, return top/bottom (key, val)."""
    g_vals = _extract_column_values(group_col, df=df, rows=rows)
    v_vals = _extract_column_values(val_col, df=df, rows=rows)
    if not g_vals or not v_vals or len(g_vals) != len(v_vals):
        return None, None

    buckets: dict[str, list[Any]] = {}
    for g, v in zip(g_vals, v_vals):
        if not _is_valid_value(g) or str(g).strip() == "":
            continue
        key = str(g)
        buckets.setdefault(key, []).append(v)

    agg_fn = (agg_name or "sum").strip().lower()
    if agg_fn not in _ALLOWED_AGGS:
        agg_fn = "sum"

    scored: list[tuple[str, float]] = []
    for k, vals in buckets.items():
        score = _compute_agg(agg_fn, vals)
        if score is not None and math.isfinite(score):
            scored.append((k, score))
    if not scored:
        return None, None
    scored.sort(key=lambda item: item[1], reverse=is_top)
    return scored[0]


def _eval_metric(
    name: str,
    *,
    df: Any = None,
    data_model: Any = None,
    semantic_catalog: Any = None,
    filters: Optional[dict] = None,
    metric_evaluator: Optional[Callable[[str], Any]] = None,
) -> Any:
    metric_name = name.strip().strip('"').strip("'")
    if not metric_name:
        return None
    if callable(metric_evaluator):
        try:
            return metric_evaluator(metric_name)
        except Exception:
            return None
    if semantic_catalog is None:
        return None
    source = data_model if data_model is not None else df
    if source is None:
        return None
    try:
        from services.semantic_query_planner import evaluate_metric_scalar
        spec = None
        if hasattr(semantic_catalog, "get_metric"):
            spec = semantic_catalog.get_metric(metric_name)
        if spec is None and hasattr(semantic_catalog, "list_metrics"):
            for m in semantic_catalog.list_metrics():
                if str(getattr(m, "name", "")).lower() == metric_name.lower():
                    spec = m
                    break
        if spec is None:
            return None
        return evaluate_metric_scalar(
            source,
            spec,
            catalog=semantic_catalog,
            filters=filters,
        )
    except Exception:
        return None


def _eval_safe_formula(
    expr: str,
    *,
    df: Any = None,
    rows: Optional[list[dict]] = None,
    data_model: Any = None,
    semantic_catalog: Any = None,
    filters: Optional[dict] = None,
    metric_evaluator: Optional[Callable[[str], Any]] = None,
) -> Optional[float]:
    """Evaluate a strictly AST-whitelisted formula string. Never uses eval()."""
    if not expr or len(expr) > 300:
        return None
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError:
        return None

    def _visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _visit(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise ValueError("Only numeric constants are allowed")
            return float(node.value)
        if isinstance(node, ast.UnaryOp):
            op_fn = _ALLOWED_UNARYOPS.get(type(node.op))
            if op_fn is None:
                raise ValueError("Unsupported unary operator")
            return float(op_fn(_visit(node.operand)))
        if isinstance(node, ast.BinOp):
            op_fn = _ALLOWED_BINOPS.get(type(node.op))
            if op_fn is None:
                raise ValueError("Unsupported binary operator")
            return float(op_fn(_visit(node.left), _visit(node.right)))
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.keywords:
                raise ValueError("Only simple whitelisted function calls are allowed")
            fn_name = node.func.id.lower()
            if fn_name in _ALLOWED_AGGS:
                if len(node.args) != 1:
                    raise ValueError(f"{fn_name}() expects exactly 1 column argument")
                arg = node.args[0]
                if isinstance(arg, ast.Name):
                    col = arg.id
                elif isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    col = arg.value
                else:
                    raise ValueError(f"{fn_name}() argument must be a column name")
                res = _compute_agg(fn_name, _extract_column_values(col, df=df, rows=rows))
                if res is None:
                    raise ValueError(f"Column {col!r} has no numeric values")
                return float(res)
            if fn_name == "metric":
                if len(node.args) != 1:
                    raise ValueError("metric() expects 1 name argument")
                arg = node.args[0]
                if isinstance(arg, ast.Name):
                    mname = arg.id
                elif isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    mname = arg.value
                else:
                    raise ValueError("metric() argument must be a metric name")
                val = _eval_metric(
                    mname,
                    df=df,
                    data_model=data_model,
                    semantic_catalog=semantic_catalog,
                    filters=filters,
                    metric_evaluator=metric_evaluator,
                )
                return float(val)
            if fn_name == "abs":
                if len(node.args) != 1:
                    raise ValueError("abs() expects 1 argument")
                return abs(_visit(node.args[0]))
            if fn_name == "round":
                if len(node.args) == 1:
                    return float(round(_visit(node.args[0])))
                if len(node.args) == 2:
                    return float(round(_visit(node.args[0]), int(_visit(node.args[1]))))
                raise ValueError("round() expects 1 or 2 arguments")
            raise ValueError(f"Function {fn_name!r} is not allowed")
        raise ValueError(f"Disallowed AST node: {type(node).__name__}")

    try:
        result = _visit(tree)
        return result if math.isfinite(result) else None
    except Exception:
        return None


def resolve_dynamic_text(
    text: str,
    *,
    df: Any = None,
    rows: Optional[list[dict]] = None,
    data_model: Any = None,
    semantic_catalog: Any = None,
    filters: Optional[dict] = None,
    metric_evaluator: Optional[Callable[[str], Any]] = None,
) -> str:
    """Resolve ``{{...}}`` dynamic tokens inside *text* against live data."""
    if not text or "{{" not in text:
        return text or ""

    def _replace(match: re.Match) -> str:
        kind = match.group(1).strip().lower()
        body = match.group(2).strip()

        if kind == "metric":
            val = _eval_metric(
                body,
                df=df,
                data_model=data_model,
                semantic_catalog=semantic_catalog,
                filters=filters,
                metric_evaluator=metric_evaluator,
            )
            return _format_scalar(val)

        if kind == "agg":
            m = _AGG_RE.match(body)
            if not m:
                return "--"
            fn_name, col_name = m.group(1).lower(), m.group(2).strip()
            if fn_name not in _ALLOWED_AGGS:
                return "--"
            val = _compute_agg(fn_name, _extract_column_values(col_name, df=df, rows=rows))
            return _format_scalar(val)

        if kind in ("top", "top_name", "top_val", "bottom", "bottom_name", "bottom_val"):
            m = _RANK_RE.match(body)
            if not m:
                return "--"
            grp_col, val_col, agg_name = m.group(1).strip(), m.group(2).strip(), (m.group(3) or "sum")
            is_top = kind.startswith("top")
            name, val = _compute_rank(grp_col, val_col, agg_name, is_top=is_top, df=df, rows=rows)
            if name is None or val is None:
                return "--"
            if kind.endswith("_name"):
                return name
            if kind.endswith("_val"):
                return _format_scalar(val)
            return f"{name} ({_format_scalar(val)})"

        if kind == "formula":
            val = _eval_safe_formula(
                body,
                df=df,
                rows=rows,
                data_model=data_model,
                semantic_catalog=semantic_catalog,
                filters=filters,
                metric_evaluator=metric_evaluator,
            )
            return _format_scalar(val)

        return "--"

    return _TOKEN_RE.sub(_replace, text)


def resolve_story_cards(
    story_cards: Optional[list[dict]],
    *,
    df: Any = None,
    rows: Optional[list[dict]] = None,
    data_model: Any = None,
    semantic_catalog: Any = None,
    filters: Optional[dict] = None,
    metric_evaluator: Optional[Callable[[str], Any]] = None,
) -> list[dict]:
    """Return cloned story cards with dynamic tokens resolved for display/export."""
    resolved_list: list[dict] = []
    for card in (story_cards or []):
        if not isinstance(card, dict):
            continue
        cloned = copy.deepcopy(card)
        kw = dict(
            df=df,
            rows=rows,
            data_model=data_model,
            semantic_catalog=semantic_catalog,
            filters=filters,
            metric_evaluator=metric_evaluator,
        )
        raw_title = str(cloned.get("title", "") or "")
        raw_text = str(cloned.get("text", "") or "")
        if "{{" in raw_title:
            cloned["_resolved_title"] = resolve_dynamic_text(raw_title, **kw)
        if "{{" in raw_text:
            cloned["_resolved_text"] = resolve_dynamic_text(raw_text, **kw)
        tip = cloned.get("tooltip")
        if isinstance(tip, dict):
            tip_text = str(tip.get("text", "") or "")
            if "{{" in tip_text:
                tip["_resolved_text"] = resolve_dynamic_text(tip_text, **kw)
        resolved_list.append(cloned)
    return resolved_list
