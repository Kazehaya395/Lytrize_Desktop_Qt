"""services/downsampling.py -- LTTB downsampling for dense time-series and line charts.

Reduces 10k to 1M+ point line/time-series chart models down to a display-budget
point count (default 4,000 points) using Sveinn Steinarsson's Largest-Triangle-
Three-Buckets (LTTB) algorithm before JSON serialization to QWebEngineView.
Zero Qt or Polars hard dependencies so it is fast and unit-testable headlessly.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

DEFAULT_MAX_LINE_POINTS = 4000
_DOWNSAMPLE_CHART_TYPES = frozenset({"time_series", "line", "line_area"})


def _to_float(val: Any) -> float:
    if val is None or isinstance(val, bool):
        return math.nan
    try:
        f = float(val)
        return f if math.isfinite(f) else math.nan
    except (TypeError, ValueError):
        return math.nan


def lttb_indices(y_values: Sequence[Any], threshold: int) -> list[int]:
    """Return sorted indices selected by Largest-Triangle-Three-Buckets (LTTB).

    Always preserves the first and last indices and picks the point in each
    interior bucket that maximizes the triangle area against the previous
    selected point and the next bucket's average.
    """
    n = len(y_values)
    target = int(threshold)
    if target <= 0 or n == 0:
        return []
    if target >= n or target <= 2:
        if target >= n:
            return list(range(n))
        return [0] if target == 1 else [0, n - 1]

    ys = [_to_float(v) for v in y_values]
    # Replace NaNs with nearest finite neighbour for triangle math while keeping indices intact.
    last_good = 0.0
    for i, v in enumerate(ys):
        if math.isfinite(v):
            last_good = v
        else:
            ys[i] = last_good

    sampled = [0]
    bucket_size = float(n - 2) / float(target - 2)
    a = 0

    for i in range(target - 2):
        # Next bucket average (C)
        avg_range_start = int(math.floor((i + 1) * bucket_size)) + 1
        avg_range_end = int(math.floor((i + 2) * bucket_size)) + 1
        if avg_range_end > n:
            avg_range_end = n
        avg_range_len = max(1, avg_range_end - avg_range_start)
        avg_x = 0.5 * (avg_range_start + avg_range_end - 1)
        avg_y = sum(ys[avg_range_start:avg_range_end]) / float(avg_range_len)

        # Current bucket range (B)
        range_offs = int(math.floor(i * bucket_size)) + 1
        range_to = int(math.floor((i + 1) * bucket_size)) + 1
        if range_to > n - 1:
            range_to = n - 1

        ax = float(a)
        ay = ys[a]
        max_area = -1.0
        next_a = range_offs

        for idx in range(range_offs, range_to):
            area = abs((ax - avg_x) * (ys[idx] - ay) - (ax - float(idx)) * (avg_y - ay))
            if area > max_area:
                max_area = area
                next_a = idx

        sampled.append(next_a)
        a = next_a

    sampled.append(n - 1)
    return sampled


def downsample_chart_model(
    model: dict[str, Any],
    max_points: int = DEFAULT_MAX_LINE_POINTS,
) -> dict[str, Any]:
    """Return a copy of *model* with dense line/time-series data LTTB-downsampled.

    Leaves non-line charts, charts below *max_points* and models with
    ``display.downsample is False`` completely untouched.
    """
    if not isinstance(model, dict):
        return model
    ct = str(model.get("chart_type") or "").strip().lower()
    if ct not in _DOWNSAMPLE_CHART_TYPES:
        return model
    display = model.get("display") or {}
    if isinstance(display, dict) and display.get("downsample") is False:
        return model
    data = model.get("data")
    if not isinstance(data, dict):
        return model
    series = data.get("series")
    if not isinstance(series, list) or not series:
        return model

    # Determine whether any series exceeds the budget.
    max_len = 0
    for s in series:
        if isinstance(s, dict) and isinstance(s.get("values"), list):
            max_len = max(max_len, len(s["values"]))
    if max_len <= max_points:
        return model

    # Check if all series share the same length (synchronized category/time axis).
    lengths = {
        len(s["values"])
        for s in series
        if isinstance(s, dict) and isinstance(s.get("values"), list) and len(s["values"]) > 0
    }
    shared_indices: list[int] | None = None
    if len(lengths) == 1 and next(iter(lengths)) > max_points:
        first_vals = series[0]["values"]
        if first_vals and isinstance(first_vals[0], (list, tuple)) and len(first_vals[0]) >= 2:
            y_seq = [p[1] for p in first_vals]
        else:
            y_seq = first_vals
        shared_indices = lttb_indices(y_seq, max_points)

    new_series = []
    for s in series:
        if not isinstance(s, dict) or not isinstance(s.get("values"), list):
            new_series.append(s)
            continue
        vals = s["values"]
        if len(vals) <= max_points:
            new_series.append(s)
            continue
        if shared_indices is not None and len(vals) == max_len:
            idxs = shared_indices
        else:
            if vals and isinstance(vals[0], (list, tuple)) and len(vals[0]) >= 2:
                y_seq = [p[1] for p in vals]
            else:
                y_seq = vals
            idxs = lttb_indices(y_seq, max_points)
        s_copy = dict(s)
        s_copy["values"] = [vals[i] for i in idxs]
        new_series.append(s_copy)

    new_data = dict(data)
    new_data["series"] = new_series
    if isinstance(data.get("x"), list) and shared_indices is not None and len(data["x"]) == max_len:
        new_data["x"] = [data["x"][i] for i in shared_indices]

    new_display = dict(display) if isinstance(display, dict) else {}
    new_display["downsampled_from"] = max_len

    out = dict(model)
    out["data"] = new_data
    out["display"] = new_display
    return out
