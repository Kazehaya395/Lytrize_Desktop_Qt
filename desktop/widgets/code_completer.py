"""desktop/widgets/code_completer.py -- Schema-aware autocomplete for Formula & SQL editors.

Provides a lightweight, zero-dependency autocomplete popup for QPlainTextEdit
plus pure-Python completion engines that can be unit-tested headlessly without
a Qt event loop:

* ``suggest_formula_completions`` -- context-aware suggestions for Lytrize
  Semantic Metrics formulas (functions with signatures, dataset columns with
  dtype badges, linked ``Table.Column`` tokens, and saved ``[Metric]`` refs).
* ``suggest_sql_completions`` -- clause-aware suggestions for read-only Polars
  SQL (loaded tables after ``FROM``/``JOIN``, table-qualified or active columns
  with dtypes after ``SELECT``/``WHERE``/``GROUP BY``/``ORDER BY``/``table.``,
  plus common SQL keywords and aggregates).
* ``build_sql_starter_snippet`` -- 1-click starter SQL templates pre-filled
  with the active table's real columns.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Dict, List, Mapping, Optional, Sequence, Tuple


@dataclass(frozen=True)
class CompletionItem:
    """One autocomplete candidate displayed in the popup list."""

    label: str
    insert_text: str
    category: str
    detail: str = ""
    cursor_back: int = 0


# ── Pure-Python Tokenization & Suggestion Engines ────────────────────────────

_SQL_KEYWORDS: Tuple[Tuple[str, str, int], ...] = (
    ("SELECT ", "Choose columns or expressions", 0),
    ("FROM ", "Source table", 0),
    ("WHERE ", "Filter rows by condition", 0),
    ("GROUP BY ", "Group rows for aggregation", 0),
    ("HAVING ", "Filter aggregated groups", 0),
    ("ORDER BY ", "Sort result rows", 0),
    ("LIMIT ", "Cap number of returned rows", 0),
    ("DISTINCT ", "Return unique values", 0),
    ("AS ", "Alias a column or table", 0),
    ("AND ", "Combine filter conditions", 0),
    ("OR ", "Match either condition", 0),
    ("NOT ", "Negate condition", 0),
    ("IN ()", "Match list of values", 1),
    ("BETWEEN ", "Match inclusive range", 0),
    ("LIKE ''", "Wildcard text match (%)", 1),
    ("IS NULL", "Check missing value", 0),
    ("IS NOT NULL", "Check non-missing value", 0),
    ("LEFT JOIN ", "Keep all left rows", 0),
    ("INNER JOIN ", "Keep matching rows only", 0),
    ("ON ", "Join key condition", 0),
    ("UNION ALL ", "Stack query results", 0),
    ("WITH cte AS ()", "Common table expression", 1),
    ("CASE WHEN  THEN  ELSE  END", "Conditional expression", 17),
    ("DESC", "Sort descending", 0),
    ("ASC", "Sort ascending", 0),
)

_SQL_FUNCTIONS: Tuple[Tuple[str, str, int], ...] = (
    ("COUNT(*)", "Count all rows", 0),
    ("COUNT()", "Count non-null values", 1),
    ("COUNT(DISTINCT )", "Count unique values", 1),
    ("SUM()", "Sum numeric column", 1),
    ("AVG()", "Average numeric column", 1),
    ("MIN()", "Minimum value", 1),
    ("MAX()", "Maximum value", 1),
    ("ROUND(, 2)", "Round to decimals", 4),
    ("COALESCE(, 0)", "Fallback when null", 4),
    ("LOWER()", "Lowercase text", 1),
    ("UPPER()", "Uppercase text", 1),
    ("LENGTH()", "String character length", 1),
    ("CAST( AS DOUBLE)", "Convert column type", 11),
)

_TABLE_CLAUSE_RE = re.compile(
    r"(?is)\b(?:FROM|JOIN)\s+(?:[A-Za-z0-9_\"`]+\s*,\s*)*([A-Za-z0-9_\"`]*)$"
)
_QUALIFIED_DOT_RE = re.compile(
    r"([A-Za-z_\"`][A-Za-z0-9_\"`]*)\.([A-Za-z0-9_\"`]*)$"
)
# Matches comparison value context in formulas: e.g. `city=amster`, `` `city` == "Amster ``, `is_active = t`
_VALUE_COMPARE_RE = re.compile(
    r"(?:(?:[A-Za-z_][A-Za-z0-9_]*\.)?`([^`]+)`|(?:[A-Za-z_][A-Za-z0-9_]*\.)?([A-Za-z_][A-Za-z0-9_]*))"
    r"\s*(?:==|!=|<>|=)\s*([\"']?)([^\"',)\r\n]*)$"
)


def _quote_sql_ident(name: str) -> str:
    """Double-quote a SQL identifier only when it contains special characters."""
    s = str(name or "").strip()
    if not s:
        return s
    if s[0].isdigit() or not all(ch.isalnum() or ch == "_" for ch in s):
        escaped = s.replace('"', '""')
        return f'"{escaped}"'
    return s


def extract_token_at_cursor(text_before_cursor: str, mode: str = "formula") -> Tuple[str, int]:
    """Return ``(prefix, replace_len)`` for the identifier currently being typed."""
    s = text_before_cursor or ""
    if mode == "formula":
        # Comparison RHS value: `city=amster` or `city == "Amster`
        m_val = _VALUE_COMPARE_RE.search(s)
        if m_val:
            quote = m_val.group(3) or ""
            frag = m_val.group(4) or ""
            tok = quote + frag
            return tok, len(tok)
        # Inside a saved metric reference: `[Net Rev`
        m_metric = re.search(r"(\[[^\[\]]*)$", s)
        if m_metric:
            tok = m_metric.group(1)
            return tok, len(tok)
        # Open (unclosed) backtick-quoted column: `` `Total Sales ``
        # Walk string-aware so closed `` `col` `` or backticks inside "..." never
        # swallow subsequent tokens.
        _in_q: Optional[str] = None
        _esc = False
        _in_bt = False
        for _ch in s:
            if _in_q is not None:
                if _esc:
                    _esc = False
                elif _ch == "\\":
                    _esc = True
                elif _ch == _in_q:
                    _in_q = None
            elif _in_bt:
                if _ch == "`":
                    _in_bt = False
            elif _ch in ("'", '"'):
                _in_q = _ch
            elif _ch == "`":
                _in_bt = True
        if _in_bt:
            m_bt = re.search(r"(`[^`]*)$", s)
            if m_bt:
                tok = m_bt.group(1)
                return tok, len(tok)
        # Standard identifier or Table.Column fragment
        m_id = re.search(r"([A-Za-z_][A-Za-z0-9_.]*)$", s)
        if m_id:
            tok = m_id.group(1)
            return tok, len(tok)
        return "", 0

    # SQL mode: after `table.` replace only the column fragment after the dot
    m_dot = re.search(r"([A-Za-z0-9_\"`]+)\.([A-Za-z0-9_\"`]*)$", s)
    if m_dot:
        col_part = m_dot.group(2)
        return col_part, len(col_part)
    m_word = re.search(r"([A-Za-z0-9_\"`]+)$", s)
    if m_word:
        tok = m_word.group(1)
        return tok, len(tok)
    return "", 0


def _score_match(query_low: str, candidate: str) -> Optional[int]:
    """Return match rank (0=exact prefix, 1=word-boundary/substring) or None."""
    if not query_low:
        return 0
    cand_low = candidate.lower()
    if cand_low.startswith(query_low):
        return 0
    if query_low in cand_low:
        return 1
    return None


def suggest_formula_completions(
    text_before_cursor: str,
    *,
    columns: Sequence[Tuple[str, str, str]] = (),
    metrics: Sequence[str] = (),
    functions: Sequence[Tuple[str, str]] = (),
    column_values: Optional[Mapping[str, Sequence[str]]] = None,
    bool_columns: Sequence[str] = (),
    limit: int = 24,
) -> List[CompletionItem]:
    """Build ranked completion candidates for formula editors (Metrics & Column Manager).

    Parameters
    ----------
    columns:
        Sequence of ``(display_label, formula_token, kind)`` tuples.
    metrics:
        Sequence of saved metric display names (with or without ``[...]``).
    functions:
        Sequence of ``(template_text, doc_summary)`` pairs (e.g. ``("SUM()", "...")``).
    column_values:
        Optional mapping of ``column_name -> distinct_string_values`` for value auto-fill
        after ``=``, ``==``, ``!=``, or ``<>`` (e.g. ``SUM_IF(city=amster, ...)``).
    bool_columns:
        Optional sequence of boolean column names for ``True`` / ``False`` value auto-fill.
    """
    # 0. Comparison RHS value completion for string / categorical and boolean columns
    m_val = _VALUE_COMPARE_RE.search(text_before_cursor or "")
    if m_val:
        col_ref = (m_val.group(1) or m_val.group(2) or "").strip()
        col_low = col_ref.lower()
        val_q = (m_val.group(4) or "").strip().lower()
        bool_set = {str(b).strip().lower() for b in (bool_columns or ()) if str(b or "").strip()}
        for disp, tok, kind in columns:
            if str(kind or "").lower() in ("bool", "boolean"):
                bool_set.add(str(tok or "").strip("`").lower())
                if disp:
                    bool_set.add(str(disp).strip().lower())
        if col_low in bool_set:
            bool_items: List[Tuple[int, str, CompletionItem]] = []
            for lit in ("True", "False"):
                rk = _score_match(val_q, lit)
                if rk is not None:
                    bool_items.append(
                        (
                            rk,
                            lit.lower(),
                            CompletionItem(
                                label=lit,
                                insert_text=lit,
                                category="Bool",
                                detail=f"Boolean value for {col_ref}",
                                cursor_back=0,
                            ),
                        )
                    )
            if bool_items:
                bool_items.sort(key=lambda r: (r[0], r[1]))
                return [it for _, _, it in bool_items[:limit]]
        if column_values:
            matched_vals: Optional[Sequence[str]] = None
            if col_ref in column_values:
                matched_vals = column_values[col_ref]
            else:
                for ck, vals in column_values.items():
                    ck_s = str(ck or "").strip()
                    if ck_s.lower() == col_low or ck_s.rsplit(".", 1)[-1].lower() == col_low:
                        matched_vals = vals
                        break
            if matched_vals:
                val_scored: List[Tuple[int, str, CompletionItem]] = []
                for raw_v in matched_vals:
                    v_str = str(raw_v)
                    rk = _score_match(val_q, v_str)
                    if rk is not None:
                        escaped = v_str.replace("\\", "\\\\").replace('"', '\\"')
                        quoted = f'"{escaped}"'
                        val_scored.append(
                            (
                                rk,
                                v_str.lower(),
                                CompletionItem(
                                    label=quoted,
                                    insert_text=quoted,
                                    category="Value",
                                    detail=f"Value of {col_ref}",
                                    cursor_back=0,
                                ),
                            )
                        )
                if val_scored:
                    val_scored.sort(key=lambda r: (r[0], r[1]))
                    return [it for _, _, it in val_scored[:limit]]

    prefix, _ = extract_token_at_cursor(text_before_cursor, mode="formula")
    q = prefix.strip("`[]").lower()
    bracket_prefix = prefix.startswith("[")
    want_metric_only = bracket_prefix and bool(metrics)
    want_col_only = prefix.startswith("`") or ("." in prefix) or (bracket_prefix and not metrics)

    scored: List[Tuple[int, int, str, CompletionItem]] = []

    # 1. Saved metrics
    if not want_col_only:
        for m in metrics:
            raw = str(m or "").strip()
            if not raw:
                continue
            bracketed = raw if (raw.startswith("[") and raw.endswith("]")) else f"[{raw}]"
            rank = _score_match(q, bracketed.strip("[]"))
            if rank is not None:
                scored.append(
                    (
                        rank,
                        0 if want_metric_only else 1,
                        bracketed.lower(),
                        CompletionItem(
                            label=bracketed,
                            insert_text=bracketed,
                            category="Metric",
                            detail="Saved metric",
                            cursor_back=0,
                        ),
                    )
                )

    # 2. Dataset / model columns
    if not want_metric_only:
        for disp, tok, kind in columns:
            tok_s = str(tok or "").strip()
            disp_s = str(disp or "").strip()
            if not tok_s or tok_s == "``":
                continue
            rank = _score_match(q, tok_s.strip("`"))
            if rank is None and disp_s:
                rank = _score_match(q, disp_s)
            if rank is not None:
                kind_tag = f"Col · {kind}" if kind and kind != "other" else "Col"
                scored.append(
                    (
                        rank,
                        0 if want_col_only else 1,
                        tok_s.lower(),
                        CompletionItem(
                            label=disp_s or tok_s,
                            insert_text=tok_s,
                            category=kind_tag,
                            detail=tok_s if disp_s and disp_s != tok_s else "",
                            cursor_back=0,
                        ),
                    )
                )

    # 3. Functions
    if not want_metric_only and not want_col_only:
        for fn_tpl, doc in functions:
            tpl = str(fn_tpl or "").strip()
            if not tpl:
                continue
            fn_name = tpl.split("(", 1)[0].strip()
            rank = _score_match(q, fn_name)
            if rank is not None:
                # Place cursor right inside `(` when template ends with `)`
                back = (len(tpl) - tpl.index("(") - 1) if "(" in tpl and tpl.endswith(")") else 0
                if tpl.endswith("()"):
                    back = 1
                elif ", )" in tpl:
                    back = len(tpl) - tpl.index("(") - 1
                scored.append(
                    (
                        rank,
                        2,
                        fn_name.lower(),
                        CompletionItem(
                            label=tpl,
                            insert_text=tpl,
                            category="Func",
                            detail=str(doc or "").strip(),
                            cursor_back=back,
                        ),
                    )
                )

    scored.sort(key=lambda row: (row[0], row[1], row[2]))
    return [item for _, _, _, item in scored[:limit]]


def suggest_sql_completions(
    text_before_cursor: str,
    *,
    tables: Sequence[str] = (),
    table_columns: Optional[Dict[str, Sequence[Tuple[str, str]]]] = None,
    limit: int = 28,
) -> List[CompletionItem]:
    """Build clause-aware SQL suggestions using loaded tables and schemas."""
    table_columns = table_columns or {}
    before = text_before_cursor or ""
    prefix, _ = extract_token_at_cursor(before, mode="sql")
    q = prefix.strip('"`').lower()

    scored: List[Tuple[int, int, str, CompletionItem]] = []

    # Case A: Qualified `TableName.<col>`
    m_dot = _QUALIFIED_DOT_RE.search(before)
    if m_dot:
        raw_tbl = m_dot.group(1).strip().strip('"`')
        matched_tbl = next((t for t in tables if t.lower() == raw_tbl.lower()), None)
        if matched_tbl is not None:
            for col_name, dtype in table_columns.get(matched_tbl, ()):
                if not col_name:
                    continue
                rank = _score_match(q, col_name)
                if rank is not None:
                    scored.append(
                        (
                            rank,
                            0,
                            col_name.lower(),
                            CompletionItem(
                                label=col_name,
                                insert_text=_quote_sql_ident(col_name),
                                category=f"Col · {dtype}" if dtype else "Col",
                                detail=matched_tbl,
                                cursor_back=0,
                            ),
                        )
                    )
            scored.sort(key=lambda row: (row[0], row[1], row[2]))
            return [item for _, _, _, item in scored[:limit]]

    # Case B: After FROM / JOIN -> prioritize table names
    in_table_clause = bool(_TABLE_CLAUSE_RE.search(before))

    for tbl in tables:
        if not tbl:
            continue
        rank = _score_match(q, tbl)
        if rank is not None:
            n_cols = len(table_columns.get(tbl, ()))
            scored.append(
                (
                    rank,
                    0 if in_table_clause else 2,
                    tbl.lower(),
                    CompletionItem(
                        label=tbl,
                        insert_text=_quote_sql_ident(tbl),
                        category="Table",
                        detail=f"{n_cols} cols" if n_cols else "Loaded table",
                        cursor_back=0,
                    ),
                )
            )

    if in_table_clause:
        scored.sort(key=lambda row: (row[0], row[1], row[2]))
        return [item for _, _, _, item in scored[:limit]]

    # Case C: Columns from referenced tables first, then remaining tables
    low_before = before.lower()
    ordered_tables = sorted(
        tables,
        key=lambda t: (0 if t.lower() in low_before else 1, t.lower()),
    )
    seen_cols: set[str] = set()
    for tbl in ordered_tables:
        for col_name, dtype in table_columns.get(tbl, ()):
            if not col_name:
                continue
            key = col_name.lower()
            if key in seen_cols:
                continue
            rank = _score_match(q, col_name)
            if rank is not None:
                seen_cols.add(key)
                scored.append(
                    (
                        rank,
                        0,
                        key,
                        CompletionItem(
                            label=col_name,
                            insert_text=_quote_sql_ident(col_name),
                            category=f"Col · {dtype}" if dtype else "Col",
                            detail=tbl,
                            cursor_back=0,
                        ),
                    )
                )

    # SQL aggregate / scalar functions
    for tpl, detail, back in _SQL_FUNCTIONS:
        rank = _score_match(q, tpl)
        if rank is not None:
            scored.append(
                (
                    rank,
                    1,
                    tpl.lower(),
                    CompletionItem(
                        label=tpl,
                        insert_text=tpl,
                        category="Func",
                        detail=detail,
                        cursor_back=back,
                    ),
                )
            )

    # SQL keywords
    for kw, detail, back in _SQL_KEYWORDS:
        rank = _score_match(q, kw.strip())
        if rank is not None:
            scored.append(
                (
                    rank,
                    3,
                    kw.lower(),
                    CompletionItem(
                        label=kw.strip(),
                        insert_text=kw,
                        category="SQL",
                        detail=detail,
                        cursor_back=back,
                    ),
                )
            )

    scored.sort(key=lambda row: (row[0], row[1], row[2]))
    return [item for _, _, _, item in scored[:limit]]


def build_sql_starter_snippet(
    kind: str,
    table: str,
    columns: Sequence[Tuple[str, str]] = (),
) -> str:
    """Build a ready-to-run Polars SQL starter snippet using real table columns."""
    tbl = _quote_sql_ident(table or "Dataset")
    named = [(c, d) for c, d in columns if str(c or "").strip()]
    dim_col = next(
        (c for c, d in named if any(k in d.lower() for k in ("utf8", "str", "cat", "string", "text"))),
        named[0][0] if named else "category",
    )
    num_col = next(
        (
            c
            for c, d in named
            if any(k in d.lower() for k in ("float", "int", "uint", "dec"))
            and c.lower() not in {"id", "index", "unnamed: 0"}
        ),
        named[1][0] if len(named) > 1 else (named[0][0] if named else "amount"),
    )
    dim_q = _quote_sql_ident(dim_col)
    num_q = _quote_sql_ident(num_col)

    if kind == "group_sum":
        return (
            f"SELECT {dim_q},\n"
            f"       COUNT(*) AS row_count,\n"
            f"       SUM({num_q}) AS total_{re.sub(r'[^A-Za-z0-9_]', '_', num_col)}\n"
            f"FROM {tbl}\n"
            f"GROUP BY {dim_q}\n"
            f"ORDER BY 3 DESC\n"
            f"LIMIT 25"
        )
    if kind == "top_n":
        return f"SELECT *\nFROM {tbl}\nORDER BY {num_q} DESC\nLIMIT 20"
    if kind == "filter":
        return f"SELECT *\nFROM {tbl}\nWHERE {num_q} > 0\nLIMIT 100"
    if kind == "distinct":
        return f"SELECT DISTINCT {dim_q}\nFROM {tbl}\nORDER BY {dim_q}\nLIMIT 100"
    return f"SELECT *\nFROM {tbl}\nLIMIT 100"



def extract_active_function_call(text_before: str) -> Optional[Tuple[str, int]]:
    """Return ``(FUNC_NAME, active_arg_index)`` for the innermost open call at cursor.

    Respects single/double quoted strings, backticked identifiers, and nested
    parentheses so commas inside inner calls or strings do not advance the
    outer argument index. Returns ``None`` when the cursor is not inside a call.
    """
    if not text_before:
        return None
    in_quote: Optional[str] = None
    escaped = False
    # Stack entries: (func_name_or_empty, comma_count)
    stack: List[Tuple[str, int]] = []
    n = len(text_before)
    i = 0
    while i < n:
        ch = text_before[i]
        if in_quote is not None:
            if escaped:
                escaped = False
            elif ch == "\\" and in_quote != "`":
                escaped = True
            elif ch == in_quote:
                in_quote = None
            i += 1
            continue
        if ch in ("'", '"', "`"):
            in_quote = ch
            i += 1
            continue
        if ch == "(":
            # Look backward for immediately preceding identifier
            j = i - 1
            while j >= 0 and text_before[j].isspace():
                j -= 1
            end_id = j + 1
            while j >= 0 and (text_before[j].isalnum() or text_before[j] == "_"):
                j -= 1
            fn = text_before[j + 1 : end_id].upper() if end_id > j + 1 else ""
            stack.append((fn, 0))
            i += 1
            continue
        if ch == ")":
            if stack:
                stack.pop()
            i += 1
            continue
        if ch == "," and stack:
            fn, commas = stack[-1]
            stack[-1] = (fn, commas + 1)
        i += 1

    # Walk stack from innermost outward for the nearest named function call
    for fn, commas in reversed(stack):
        if fn:
            return fn, commas
    return None


def parse_signature_doc(doc: str) -> Tuple[str, Tuple[str, ...], str]:
    """Parse ``'FN(arg1, arg2) — description'`` into ``(fn, args_tuple, desc)``."""
    raw = str(doc or "").strip()
    if not raw:
        return "", (), ""
    # Split description on em-dash or spaced hyphen
    sig_part = raw
    desc = ""
    for sep in (" — ", " -- ", " - "):
        if sep in raw:
            sig_part, desc = raw.split(sep, 1)
            break
    m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\(([^)]*)\)", sig_part.strip())
    if not m:
        return sig_part.strip().upper(), (), desc.strip()
    fn = m.group(1).upper()
    raw_args = m.group(2).strip()
    if not raw_args:
        return fn, (), desc.strip()
    args = tuple(a.strip() for a in raw_args.split(",") if a.strip())
    return fn, args, desc.strip()


def format_signature_calltip(
    func_name: str,
    arg_index: int,
    signature_docs: Optional[Dict[str, str]],
    *,
    engine_label: str = "LyCalc",
) -> str:
    """Build a rich-text HTML calltip highlighting the active argument."""
    if not func_name or not signature_docs:
        return ""
    up = func_name.upper()
    doc = signature_docs.get(up)
    if not doc:
        # Case-insensitive fallback
        for k, v in signature_docs.items():
            if k.upper() == up:
                doc = v
                break
    if not doc:
        return ""
    fn, args, desc = parse_signature_doc(doc)
    fn_disp = fn or up
    esc = lambda s: (
        str(s)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    rendered_args: List[str] = []
    if args:
        # Clamp active index when variadic "..." is present
        last_idx = len(args) - 1
        active = min(max(0, arg_index), last_idx)
        for idx, arg in enumerate(args):
            a_esc = esc(arg)
            if idx == active:
                rendered_args.append(
                    f'<span style="color:#0284c7;font-weight:700;text-decoration:underline;">{a_esc}</span>'
                )
            else:
                rendered_args.append(a_esc)
    sig_html = f"<b>{esc(fn_disp)}</b>({', '.join(rendered_args)})"
    badge = f'<span style="color:#6366f1;font-weight:700;">{esc(engine_label)}</span>'
    if desc:
        return f'{badge} &middot; {sig_html}<br><span style="opacity:0.78;">{esc(desc)}</span>'
    return f"{badge} &middot; {sig_html}"


def clamp_popup_position(
    x: int,
    y: int,
    cursor_top_y: int,
    pop_w: int,
    pop_h: int,
    avail_left: int,
    avail_top: int,
    avail_right: int,
    avail_bottom: int,
) -> Tuple[int, int]:
    """Clamp autocomplete popup coordinates within available screen bounds.

    Flips the popup above ``cursor_top_y`` when extending below ``avail_bottom``
    and clamps horizontally to ``[avail_left, avail_right - pop_w]``.
    """
    max_x = max(avail_left, avail_right - pop_w)
    clamped_x = max(avail_left, min(x, max_x))
    if y + pop_h > avail_bottom:
        flipped_y = cursor_top_y - pop_h - 4
        clamped_y = max(avail_top, flipped_y)
    else:
        clamped_y = max(avail_top, y)
    return int(clamped_x), int(clamped_y)


# ── Qt Popup Widget (lazy-imported so pure helpers work headless) ────────────

try:
    from PySide6.QtCore import QEvent, QObject, QPoint, Qt, QTimer
    from PySide6.QtGui import QTextCursor
    from PySide6.QtWidgets import (
        QFrame,
        QLabel,
        QLineEdit,
        QListWidget,
        QListWidgetItem,
        QPlainTextEdit,
        QVBoxLayout,
        QWidget,
    )

    class SchemaCodeCompleter(QObject):
        """Attach cross-platform in-window overlay autocomplete + live calltip
        to any ``QPlainTextEdit`` or ``QLineEdit``.

        Renders as an in-window child overlay on ``editor.window()`` rather than
        a separate OS-level ``ToolTip`` window so it works identically on
        Windows, Linux X11, and Linux Wayland without stealing focus or getting
        clipped by the compositor.
        """

        def __init__(
            self,
            editor: "QPlainTextEdit | QLineEdit",
            provider: Callable[[str], List[CompletionItem]],
            *,
            mode: str = "formula",
            signature_docs: Optional[Dict[str, str]] = None,
            engine_label: str = "LyCalc",
            parent: Optional[QObject] = None,
        ) -> None:
            super().__init__(parent or editor)
            self._editor = editor
            self._is_line_edit = isinstance(editor, QLineEdit)
            self._provider = provider
            self._mode = mode
            self._signature_docs: Dict[str, str] = dict(signature_docs or {})
            self._engine_label = str(engine_label or "LyCalc")
            self._accepting = False

            self._host: Optional[QWidget] = None
            self._container = QFrame(None)
            self._container.setObjectName("ly_code_completer_overlay")
            self._container.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._container.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
            self._container.setStyleSheet(
                "QFrame#ly_code_completer_overlay { "
                "border: 1px solid palette(mid); border-radius: 8px; "
                "background: palette(base); }"
            )
            lay = QVBoxLayout(self._container)
            lay.setContentsMargins(4, 4, 4, 4)
            lay.setSpacing(3)

            self._sig_label = QLabel(self._container)
            self._sig_label.setTextFormat(Qt.TextFormat.RichText)
            self._sig_label.setWordWrap(True)
            self._sig_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._sig_label.setStyleSheet(
                "QLabel { font-size: 11px; padding: 4px 6px; border-radius: 5px; "
                "background: rgba(99, 102, 241, 0.09); color: palette(window-text); }"
            )
            self._sig_label.setVisible(False)
            lay.addWidget(self._sig_label)

            self._popup = QListWidget(self._container)
            self._popup.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._popup.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._popup.setStyleSheet(
                "QListWidget { border: none; background: transparent; "
                "color: palette(window-text); outline: none; }"
                "QListWidget::item { padding: 4px 8px; border-radius: 4px; }"
                "QListWidget::item:selected { background: #3d8ca8; color: #ffffff; }"
            )
            self._popup.itemPressed.connect(self._accept_item)
            self._popup.currentItemChanged.connect(self._on_current_item_changed)
            lay.addWidget(self._popup)

            self._detail_label = QLabel(self._container)
            self._detail_label.setTextFormat(Qt.TextFormat.RichText)
            self._detail_label.setWordWrap(True)
            self._detail_label.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._detail_label.setStyleSheet(
                "QLabel { font-size: 11px; padding: 5px 8px; border-radius: 5px; "
                "background: palette(alternate-base); color: palette(window-text); "
                "border-top: 1px solid palette(mid); }"
            )
            self._detail_label.setVisible(False)
            lay.addWidget(self._detail_label)
            self._container.hide()

            self._debounce = QTimer(self)
            self._debounce.setSingleShot(True)
            self._debounce.setInterval(25)
            self._debounce.timeout.connect(self._on_debounced_trigger)

            self._editor.installEventFilter(self)
            if self._is_line_edit:
                self._editor.textEdited.connect(self._schedule_trigger)
                self._editor.cursorPositionChanged.connect(self._on_cursor_moved)
            else:
                self._editor.textChanged.connect(self._schedule_trigger)
                self._editor.cursorPositionChanged.connect(self._on_cursor_moved)

        def set_signature_docs(self, docs: Dict[str, str], engine_label: Optional[str] = None) -> None:
            """Update function signature documentation dynamically."""
            self._signature_docs = dict(docs or {})
            if engine_label is not None:
                self._engine_label = str(engine_label)

        def _ensure_overlay_host(self) -> Optional[QWidget]:
            host = self._editor.window()
            if host is None or host is self._container:
                return None
            if host is not self._host:
                self._host = host
                self._container.setParent(host)
                self._container.setWindowFlags(Qt.WindowType.Widget)
                self._container.hide()
            return self._host

        def _schedule_trigger(self, *_args) -> None:
            if self._accepting or not self._editor.hasFocus():
                return
            self._debounce.start()

        def _on_cursor_moved(self, *_args) -> None:
            if self._accepting or not self._editor.hasFocus():
                return
            if self._container.isVisible():
                self._debounce.start()

        def _on_debounced_trigger(self) -> None:
            if not self._accepting and self._editor.hasFocus():
                self.trigger(force=False)

        def _text_before_cursor(self) -> str:
            if self._is_line_edit:
                pos = self._editor.cursorPosition()
                return self._editor.text()[:pos]
            cursor = self._editor.textCursor()
            return self._editor.toPlainText()[: cursor.position()]

        def _popup_anchor_in_host(self, host: QWidget) -> Tuple[QPoint, QPoint]:
            if self._is_line_edit:
                h = self._editor.height()
                pos = self._editor.mapTo(host, QPoint(0, h + 4))
                top_pos = self._editor.mapTo(host, QPoint(0, 0))
                return pos, top_pos
            rect = self._editor.cursorRect()
            vp = self._editor.viewport()
            pos = vp.mapTo(host, QPoint(rect.left(), rect.bottom() + 4))
            top_pos = vp.mapTo(host, QPoint(rect.left(), rect.top()))
            return pos, top_pos

        def hide_popup(self) -> None:
            if self._container.isVisible():
                self._container.hide()

        def _hide_if_unfocused(self) -> None:
            if not self._editor.hasFocus() and not self._popup.hasFocus():
                self.hide_popup()

        def trigger(self, *, force: bool = False) -> None:
            """Refresh and display calltip + suggestions inside the app window."""
            host = self._ensure_overlay_host()
            if host is None:
                return
            text_before = self._text_before_cursor()

            # 1. Live parameter signature calltip when cursor is inside FN(...)
            calltip_html = ""
            if self._signature_docs:
                active_call = extract_active_function_call(text_before)
                if active_call is not None:
                    calltip_html = format_signature_calltip(
                        active_call[0],
                        active_call[1],
                        self._signature_docs,
                        engine_label=self._engine_label,
                    )

            # 2. Completion candidates
            prefix, _ = extract_token_at_cursor(text_before, mode=self._mode)
            stripped_tail = text_before.rstrip()
            auto_trigger = bool(
                prefix
                or (self._mode == "sql" and bool(_TABLE_CLAUSE_RE.search(text_before)))
                or (self._mode == "formula" and bool(_VALUE_COMPARE_RE.search(text_before)))
                or text_before.endswith((".", "`", "[", "("))
                or (self._mode == "formula" and stripped_tail.endswith(("(", ",", "=")))
            )
            items: List[CompletionItem] = []
            if force or auto_trigger:
                try:
                    items = self._provider(text_before) or []
                except Exception as exc:
                    logging.getLogger(__name__).warning("SchemaCodeCompleter provider error: %s", exc)
                    items = []

            if not items and not calltip_html:
                self.hide_popup()
                return

            if calltip_html:
                self._sig_label.setText(calltip_html)
                self._sig_label.setVisible(True)
            else:
                self._sig_label.setVisible(False)

            self._popup.blockSignals(True)
            try:
                self._popup.clear()
                if items:
                    for it in items:
                        short_desc = it.detail or ""
                        # Avoid repeating "FN(...)" twice when detail already starts with the signature
                        if it.category == "Func" and short_desc:
                            _fn, _args, _desc = parse_signature_doc(short_desc)
                            if _desc:
                                short_desc = _desc
                        detail_part = f"  ·  {short_desc}" if short_desc else ""
                        row_text = f"[{it.category}]  {it.label}{detail_part}"
                        li = QListWidgetItem(row_text)
                        li.setData(Qt.ItemDataRole.UserRole, it)
                        if it.detail:
                            li.setToolTip(it.detail)
                        self._popup.addItem(li)
                    self._popup.setCurrentRow(0)
                    self._popup.setVisible(True)
                    self._update_detail_footer(items[0])
                else:
                    self._popup.setVisible(False)
                    self._detail_label.setVisible(False)
            finally:
                self._popup.blockSignals(False)

            self._layout_overlay(host)
            self._container.raise_()
            self._container.show()

        def _measure_label_height(self, lbl: QLabel, inner_w: int, min_h: int) -> int:
            lbl.setFixedWidth(inner_w)
            lbl.adjustSize()
            h_fw = lbl.heightForWidth(inner_w) if lbl.hasHeightForWidth() else -1
            h_sh = lbl.sizeHint().height()
            h = max(min_h, h_fw, h_sh) + 6
            lbl.setFixedHeight(h)
            return h

        def _layout_overlay(self, host: QWidget) -> None:
            """Size and clamp the overlay inside *host* using heightForWidth for wrapped labels."""
            host_rect = host.rect()
            max_w = max(340, min(600, host_rect.width() - 16))
            pop_w = min(max_w, max(400, self._editor.width()))
            inner_w = max(240, pop_w - 12)

            sig_h = 0
            if self._sig_label.isVisible():
                sig_h = self._measure_label_height(self._sig_label, inner_w, 32)
            list_h = 0
            if self._popup.isVisible() and self._popup.count() > 0:
                row_h = max(24, self._popup.sizeHintForRow(0) + 4)
                list_h = min(200, row_h * min(self._popup.count(), 7) + 6)
                self._popup.setFixedHeight(list_h)
            det_h = 0
            if self._detail_label.isVisible():
                det_h = self._measure_label_height(self._detail_label, inner_w, 28)

            sections = sum(1 for h in (sig_h, list_h, det_h) if h > 0)
            total_h = sig_h + list_h + det_h + (10 + max(0, sections - 1) * 4)

            pos, top_pos = self._popup_anchor_in_host(host)
            cx, cy = clamp_popup_position(
                pos.x(),
                pos.y(),
                top_pos.y(),
                pop_w,
                total_h,
                host_rect.left() + 6,
                host_rect.top() + 6,
                host_rect.right() - 6,
                host_rect.bottom() - 6,
            )
            self._container.setGeometry(cx, cy, pop_w, total_h)

        def _update_detail_footer(self, comp: Optional[CompletionItem]) -> None:
            """Display full unwrapped guidance for the highlighted completion item."""
            if comp is None or not comp.detail:
                self._detail_label.setVisible(False)
                return
            esc = lambda s: (
                str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )
            self._detail_label.setText(
                f"<b>{esc(comp.label)}</b> &middot; {esc(comp.detail)}"
                if comp.category != "Func"
                else f"<b>{esc(comp.detail.split(' — ', 1)[0])}</b>"
                + (
                    f"<br><span style='opacity:0.82;'>{esc(comp.detail.split(' — ', 1)[1])}</span>"
                    if " — " in comp.detail
                    else ""
                )
            )
            self._detail_label.setVisible(True)

        def _on_current_item_changed(
            self, current: Optional[QListWidgetItem], _previous: Optional[QListWidgetItem]
        ) -> None:
            if current is None:
                self._detail_label.setVisible(False)
                return
            comp: Optional[CompletionItem] = current.data(Qt.ItemDataRole.UserRole)
            self._update_detail_footer(comp)
            if self._container.isVisible():
                host = self._ensure_overlay_host()
                if host is not None:
                    self._layout_overlay(host)

        def _accept_item(self, list_item: Optional[QListWidgetItem]) -> None:
            if list_item is None or self._accepting:
                return
            comp: Optional[CompletionItem] = list_item.data(Qt.ItemDataRole.UserRole)
            if comp is None:
                return
            self._accepting = True
            try:
                text_before = self._text_before_cursor()
                _prefix, replace_len = extract_token_at_cursor(text_before, mode=self._mode)
                if self._is_line_edit:
                    pos = self._editor.cursorPosition()
                    full = self._editor.text()
                    start = max(0, pos - replace_len)
                    new_text = full[:start] + comp.insert_text + full[pos:]
                    new_pos = start + len(comp.insert_text) - max(0, comp.cursor_back)
                    self._editor.setText(new_text)
                    self._editor.setCursorPosition(max(0, new_pos))
                else:
                    cursor = self._editor.textCursor()
                    if replace_len > 0:
                        cursor.movePosition(
                            QTextCursor.MoveOperation.Left,
                            QTextCursor.MoveMode.KeepAnchor,
                            replace_len,
                        )
                    cursor.insertText(comp.insert_text)
                    if comp.cursor_back > 0:
                        cursor.movePosition(
                            QTextCursor.MoveOperation.Left,
                            QTextCursor.MoveMode.MoveAnchor,
                            comp.cursor_back,
                        )
                    self._editor.setTextCursor(cursor)
                self.hide_popup()
                self._editor.setFocus()
            finally:
                self._accepting = False
            # If we just inserted a function like IF(), immediately show its calltip
            if comp.cursor_back > 0 and self._signature_docs:
                QTimer.singleShot(10, self, lambda: self.trigger(force=False))

        def eventFilter(self, obj: QObject, event: QEvent) -> bool:
            if obj is not self._editor:
                return False
            etype = event.type()
            if etype == QEvent.Type.Hide:
                self.hide_popup()
                return False
            if etype == QEvent.Type.FocusOut:
                QTimer.singleShot(120, self, self._hide_if_unfocused)
                return False
            if etype == QEvent.Type.KeyPress:
                key = event.key()
                mods = event.modifiers()
                if key == Qt.Key.Key_Space and (mods & Qt.KeyboardModifier.ControlModifier):
                    self.trigger(force=True)
                    return True
                if self._container.isVisible():
                    has_list = self._popup.isVisible() and self._popup.count() > 0
                    if has_list and key == Qt.Key.Key_Down:
                        nxt = (self._popup.currentRow() + 1) % self._popup.count()
                        self._popup.setCurrentRow(nxt)
                        return True
                    if has_list and key == Qt.Key.Key_Up:
                        prv = (self._popup.currentRow() - 1) % self._popup.count()
                        self._popup.setCurrentRow(prv)
                        return True
                    if has_list and key in (Qt.Key.Key_Tab, Qt.Key.Key_Return, Qt.Key.Key_Enter):
                        self._accept_item(self._popup.currentItem())
                        return True
                    if key == Qt.Key.Key_Escape:
                        self.hide_popup()
                        return True
                return False
            return False

except ImportError:
    SchemaCodeCompleter = None  # type: ignore[assignment,misc]
