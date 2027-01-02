"""Polars-backed dataset primitives for the staged pandas migration.

This module is intentionally isolated from the current pandas session path.
It establishes the semantics needed by the pilot (stable source row IDs,
schema roles, filters, safe expression KPIs, period comparisons, and chart
data materialization) without converting an entire dataset back to pandas.
UI adapters should materialize only the rows/columns they actually display.
"""

from __future__ import annotations

import ast
import datetime as _dt
import hashlib
import math
import operator
import logging
import re
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

try:
    import polars as pl
except ImportError as exc:  # Keep the existing app importable before rollout.
    pl = None
    _POLARS_IMPORT_ERROR = exc
else:
    _POLARS_IMPORT_ERROR = None

ROW_ID = "__ly_row_id"
ENGINE_VERSION = 1


class PolarsEngineError(ValueError):
    """An input or operation is unsupported by the Polars data path."""


def _require_polars():
    """Perform require polars."""
    if pl is None:
        raise RuntimeError(
            "Polars is not installed. Install the pinned project dependencies "
            "from requirements.txt to use the Polars pilot."
        ) from _POLARS_IMPORT_ERROR


@dataclass(frozen=True)
class PolarsDataset:
    """A lazy CSV dataset and the identity of the source snapshot."""

    frame: Any  # polars.LazyFrame; kept Any so pandas-only installs can import us.
    source: str
    revision: str
    row_id: str = ROW_ID
    _cached_schema: Optional[dict] = field(default=None, init=False, repr=False, compare=False)

    @property
    def schema(self) -> dict:
        """Return cached Polars schema dict without re-invoking collect_schema()."""
        _require_polars()
        cached = self._cached_schema
        if cached is None:
            cached = dict(self.frame.collect_schema())
            object.__setattr__(self, "_cached_schema", cached)
        return dict(cached)

    @property
    def columns(self) -> list[str]:
        """Expose schema names for recipe/stale-column validation adapters."""
        return list(self.schema)

    @classmethod
    def from_pandas(cls, frame, *, source: str = "compatibility-boundary",
                    revision: Optional[str] = None) -> "PolarsDataset":
        """Create a lazy Polars snapshot at an explicit legacy boundary.

        New ingestion should call :func:`open_csv` directly. This bridge keeps
        the first native chart slice usable while the older Qt table and
        cleaning pages still exchange pandas frames.
        """
        _require_polars()
        if frame is None:
            raise PolarsEngineError("Cannot create a Polars dataset from None")
        if isinstance(frame, (pl.DataFrame, pl.LazyFrame)):
            return cls.from_polars(frame, source=source, revision=revision)
        eager = pl.from_pandas(frame, include_index=False)
        row_id = ROW_ID
        names = set(eager.columns)
        while row_id in names:
            row_id = "_" + row_id
        eager = eager.with_row_index(row_id, offset=0)
        if revision is None:
            revision = hashlib.sha256(
                f"{id(frame)}:{frame.shape}:{tuple(frame.columns)}".encode()
            ).hexdigest()
        return cls(eager.lazy(), str(source), str(revision), row_id)

    @classmethod
    def from_polars(cls, frame, *, source: str = "compatibility-boundary",
                   revision: Optional[str] = None) -> "PolarsDataset":
        """Create a lazy Polars snapshot from an existing Polars frame.

        This is the native counterpart of :meth:`from_pandas`: after a data
        edit the live frame is already Polars, so there is no reason to round
        trip through pandas to rebuild the snapshot.
        """
        _require_polars()
        if frame is None:
            raise PolarsEngineError("Cannot create a Polars dataset from None")
        if isinstance(frame, cls):
            return frame
        if isinstance(frame, pl.LazyFrame):
            names = set(frame.collect_schema().names())
            row_id = ROW_ID
            while row_id in names:
                row_id = "_" + row_id
            lazy = frame.with_row_index(row_id, offset=0)
            if revision is None:
                revision = hashlib.sha256(
                    f"{id(frame)}:{tuple(sorted(names))}".encode()
                ).hexdigest()
            return cls(lazy, str(source), str(revision), row_id)
        eager = frame
        row_id = ROW_ID
        names = set(eager.columns)
        while row_id in names:
            row_id = "_" + row_id
        eager = eager.with_row_index(row_id, offset=0)
        if revision is None:
            revision = hashlib.sha256(
                f"{id(frame)}:{eager.shape}:{tuple(eager.columns)}".encode()
            ).hexdigest()
        return cls(eager.lazy(), str(source), str(revision), row_id)

    def roles(self) -> dict[str, list[str]]:
        """Classify columns from the inferred Polars schema, preserving order."""
        _require_polars()
        numeric, categorical, temporal, boolean = [], [], [], []
        for name, dtype in self.schema.items():
            if name == self.row_id:
                continue
            if dtype == pl.Boolean:
                boolean.append(name)
            elif dtype in (pl.Date, pl.Datetime, pl.Time):
                temporal.append(name)
            elif dtype.is_numeric():
                numeric.append(name)
            else:
                categorical.append(name)
        return {"numeric": numeric, "categorical": categorical,
                "datetime": temporal, "boolean": boolean,
                "dimensions": categorical + temporal + boolean}

    def filter(self, column: str, operator_name: str, value: Any = None,
               upper: Any = None) -> "PolarsDataset":
        """Return a lazy filtered view; supported ops: eq, ne, in, gt/ge/lt/le,
        between, is_null and is_not_null. Null checks need no value.
        """
        _require_polars()
        if column not in self.schema or column == self.row_id:
            raise PolarsEngineError(f"Unknown or reserved filter column: {column}")
        expr = pl.col(column)
        if operator_name == "eq":
            predicate = expr == pl.lit(value)
        elif operator_name == "ne":
            predicate = expr != pl.lit(value)
        elif operator_name == "in":
            if not isinstance(value, (list, tuple, set)):
                raise PolarsEngineError("The 'in' filter requires a list of values")
            predicate = expr.is_in(list(value))
        elif operator_name in {"gt", "ge", "lt", "le"}:
            ops = {"gt": operator.gt, "ge": operator.ge,
                   "lt": operator.lt, "le": operator.le}
            predicate = ops[operator_name](expr, pl.lit(value))
        elif operator_name == "between":
            predicate = expr.is_between(pl.lit(value), pl.lit(upper), closed="both")
        elif operator_name == "is_null":
            predicate = expr.is_null()
        elif operator_name == "is_not_null":
            predicate = expr.is_not_null()
        else:
            raise PolarsEngineError(f"Unsupported filter operation: {operator_name}")
        return PolarsDataset(self.frame.filter(predicate), self.source,
                             self.revision, self.row_id)

    def apply_filter_specs(self, specs) -> "PolarsDataset":
        """Apply the shared slicer filter-spec shape without collecting rows.

        Ordinary membership/range/search filters remain lazy. ``top_n`` must
        first rank rows, so it collects only the selected stable row IDs and
        applies that small ID set to the original lazy query.
        """
        _require_polars()
        specs = [spec for spec in (specs or []) if isinstance(spec, dict)]
        inclusions = [s for s in specs
                      if str(s.get("kind") or "").lower() != "not_in"]
        exclusions = [s for s in specs
                      if str(s.get("kind") or "").lower() == "not_in"]
        result = self
        for spec in inclusions + exclusions:
            kind = str(spec.get("kind") or "").strip().lower()
            column = spec.get("column")
            schema = result.schema
            if kind not in {"in", "not_in", "range", "search", "top_n"} \
                    or not column or column not in schema or column == result.row_id:
                continue
            expr = pl.col(column)
            if kind in {"in", "not_in"}:
                values = spec.get("values")
                if values is None:
                    values = []
                elif not isinstance(values, (list, tuple, set)):
                    values = [values]
                if not values:
                    continue
                values = list(values)
                includes_null = any(value is None for value in values)
                predicate = expr.is_in([value for value in values if value is not None])
                predicate = predicate.fill_null(False)
                if includes_null:
                    predicate = predicate | expr.is_null()
                if kind == "not_in":
                    predicate = ~predicate
                result = PolarsDataset(result.frame.filter(predicate),
                                       result.source, result.revision, result.row_id)
            elif kind == "range":
                low, high = spec.get("low"), spec.get("high")
                if low in (None, "") and high in (None, ""):
                    continue
                dtype = schema[column]
                if dtype in (pl.Date, pl.Datetime, pl.Time) or dtype == pl.String:
                    date_expr = _parse_dates(result, column)
                    try:
                        def _coerce_range_dt(val, *, end_of_day: bool = False):
                            if val in (None, ""):
                                return None
                            if isinstance(val, _dt.datetime):
                                return val.replace(tzinfo=None)
                            if isinstance(val, _dt.date):
                                return _dt.datetime.combine(val, _dt.time.max if end_of_day else _dt.time.min)
                            raw_s = str(val).strip()
                            parsed = pl.Series([raw_s]).str.to_datetime(strict=False).item()
                            if parsed is None:
                                try:
                                    d_only = _dt.date.fromisoformat(raw_s[:10])
                                    return _dt.datetime.combine(d_only, _dt.time.max if end_of_day else _dt.time.min)
                                except Exception:
                                    return None
                            # DC-09: Expand date-only high bounds (e.g. "2024-01-31") to 23:59:59.999999
                            if end_of_day and len(raw_s) <= 10 and parsed.hour == 0 and parsed.minute == 0 and parsed.second == 0:
                                return parsed.replace(hour=23, minute=59, second=59, microsecond=999999)
                            return parsed

                        low = _coerce_range_dt(low, end_of_day=False)
                        high = _coerce_range_dt(high, end_of_day=True)
                    except Exception:
                        continue
                    expr = date_expr
                else:
                    col_dt = result.schema.get(column)
                    is_int_dt = bool(col_dt is not None and hasattr(col_dt, "is_integer") and col_dt.is_integer())
                    def _exact_int_bound(v):
                        if v in (None, ""):
                            return None
                        if isinstance(v, int) and not isinstance(v, bool):
                            return v
                        if isinstance(v, str) and re.fullmatch(r"[+-]?\d+", v.strip()):
                            return int(v.strip())
                        return None
                    lo_i = _exact_int_bound(low) if is_int_dt else None
                    hi_i = _exact_int_bound(high) if is_int_dt else None
                    if is_int_dt and (low in (None, "") or lo_i is not None) and (high in (None, "") or hi_i is not None):
                        low, high = lo_i, hi_i
                    else:
                        expr = expr.cast(pl.Float64, strict=False)
                        try:
                            low = float(low) if low not in (None, "") else None
                            high = float(high) if high not in (None, "") else None
                        except (TypeError, ValueError):
                            continue
                predicate = pl.lit(True)
                if low is not None:
                    predicate = predicate & (expr >= pl.lit(low))
                if high is not None:
                    predicate = predicate & (expr <= pl.lit(high))
                result = PolarsDataset(result.frame.filter(predicate),
                                       result.source, result.revision, result.row_id)
            elif kind == "search":
                needle = spec.get("value")
                if needle in (None, ""):
                    values = spec.get("values")
                    needle = values[0] if isinstance(values, (list, tuple)) and values else values
                if needle in (None, ""):
                    continue
                predicate = (expr.cast(pl.String, strict=False).str.to_lowercase()
                             .str.contains(str(needle).lower(), literal=True))
                result = PolarsDataset(result.frame.filter(predicate),
                                       result.source, result.revision, result.row_id)
            else:  # row-ranking top-N
                try:
                    count = int(spec.get("n", 10) or 10)
                except (TypeError, ValueError):
                    continue
                if count <= 0:
                    continue
                ranked = expr
                if schema[column].is_numeric():
                    ranked = expr.cast(pl.Float64, strict=False)
                    if schema[column].is_float():
                        ranked = ranked.fill_nan(None)
                elif schema[column] == pl.String:
                    ranked = _parse_dates(result, column)
                try:
                    ids = (result.frame.select(pl.col(result.row_id), ranked.alias("__rank"))
                           .sort(["__rank", result.row_id],
                                 descending=[not bool(spec.get("least", False)), False],
                                 nulls_last=True)
                           .head(count).select(result.row_id).collect()
                           .get_column(result.row_id).to_list())
                except Exception:
                    continue
                result = PolarsDataset(result.frame.filter(
                    pl.col(result.row_id).is_in(ids)), result.source,
                    result.revision, result.row_id)
        return result

    def scalar(self, expression: Any) -> Any:
        """Evaluate one scalar Polars expression without materializing the frame."""
        _require_polars()
        return self.frame.select(expression.alias("__value")).collect().item()

    def aggregate(self, dimension: str, metric: Optional[str] = None,
                  operation: str = "count", *, sort: str = "value_desc",
                  top_n: Optional[int] = None, include_other: bool = True,
                  uid: str = "polars-preview", title: Optional[str] = None,
                  recipe: Optional[dict] = None) -> dict:
        """Build a renderer-neutral chart model; the full frame stays lazy."""
        _require_polars()
        schema = self.schema
        if dimension not in schema or dimension == self.row_id:
            raise PolarsEngineError(f"Unknown chart dimension: {dimension}")
        if operation != "count" and (metric not in schema or metric == self.row_id):
            raise PolarsEngineError(f"Unknown chart metric: {metric}")
        if operation == "count":
            agg_exprs = (pl.len() if metric is None else
                         pl.col(metric).count()).alias("__value")
        else:
            agg_exprs = _aggregate_expression(operation, metric).alias("__value")
        # pandas groupby/value_counts in the current analysis services exclude
        # missing dimension values. Keep that rule explicit in the pilot.
        dimension_valid = pl.col(dimension).is_not_null()
        if schema[dimension].is_float():
            dimension_valid = dimension_valid & ~pl.col(dimension).is_nan()
        result = (self.frame.filter(dimension_valid)
                  .group_by(dimension).agg(agg_exprs).collect())
        if sort == "value_desc":
            result = result.sort(["__value", dimension],
                                 descending=[True, False], nulls_last=True)
        elif sort == "value_asc":
            result = result.sort(["__value", dimension],
                                 descending=[False, False], nulls_last=True)
        elif sort == "category_desc":
            result = result.sort(dimension, descending=True, nulls_last=True)
        else:
            result = result.sort(dimension, nulls_last=True)

        has_other = False
        if top_n is not None and top_n > 0 and result.height > top_n:
            head = result.head(top_n)
            if include_other:
                has_other = True
                # The bucket must SAY how much it swallowed. A bare "Other" on a
                # 233-category merchant chart hides the one number the reader
                # needs -- how many merchants were folded away. "Other (228)"
                # answers it in the legend, where the question is asked.
                rest_rows = result.slice(top_n)
                rest_label = f"Other ({rest_rows.height})"
                if operation in ("count", "sum"):
                    rest_value = rest_rows["__value"].sum()
                else:
                    rest_keys = rest_rows[dimension].to_list()
                    rest_value = (
                        self.frame
                        .filter(dimension_valid & pl.col(dimension).is_in(rest_keys))
                        .select(agg_exprs)
                        .collect()
                        .item()
                    )
                # The bucket has to carry the SAME dtype as the head or the
                # vertical concat below raises SchemaError. `.sum()` widens
                # (UInt32 counts -> Int64), which made this branch crash for
                # every pie with a Top N set -- it was simply never reached
                # while "0" still meant "show all".
                value_dtype = result.schema["__value"]
                rest = pl.DataFrame({dimension: [rest_label], "__value": [rest_value]},
                                    schema_overrides={dimension: pl.String}).with_columns(
                    pl.col("__value").cast(value_dtype))
                # Cast category values to strings only in this mixed Other case.
                head = head.with_columns(pl.col(dimension).cast(pl.String))
                result = pl.concat([head, rest], how="vertical")
            else:
                result = head

        from modules.chart_model import make_chart_model
        chart_type = "pie_chart" if operation == "count" else "categorical"
        return make_chart_model(
            uid=uid,
            chart_type=chart_type,
            title=title or f"{operation.title()} by {dimension}",
            recipe=recipe or {"version": 1, "config": {
                "x": dimension, "y": metric, "agg": operation,
                "sort": sort, "top_n": top_n,
            }},
            data={
                "dimensions": [dimension],
                "series": [{"id": metric or "count", "name": metric or "Count",
                            "type": "pie" if operation == "count" else "bar",
                            "values": [[_json_scalar(x), _json_scalar(y)]
                                       for x, y in result.iter_rows()]}],
                "has_other": has_other,
            },
            display={},
            source={"engine": "polars", "revision": self.revision,
                    "row_id": self.row_id},
        )


def _aggregate_expression(operation: str, column: str):
    """Perform aggregate expression."""
    _require_polars()
    expr = pl.col(column).cast(pl.Float64, strict=False)
    # Polars keeps IEEE NaN separate from null; pandas numeric coercion
    # followed by aggregate operations generally skips both.
    expr = expr.fill_nan(None)
    expressions = {"sum": expr.sum(), "mean": expr.mean(),
                   "median": expr.median(), "min": expr.min(),
                   "max": expr.max(), "count": expr.count()}
    try:
        return expressions[operation]
    except KeyError as exc:
        raise PolarsEngineError(f"Unsupported aggregate: {operation}") from exc


def _json_scalar(value: Any) -> Any:
    """Perform json scalar."""
    if value is None:
        return None
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, (str, bool, int, float)):
        return value
    return str(value)


def compute_file_signature(path: str | Path) -> str:
    """Compute a fast deterministic signature from file size, mtime, and 64KB head+tail."""
    file_path = Path(path).expanduser().resolve()
    stat = file_path.stat()
    h = hashlib.sha256()
    h.update(f"{stat.st_size}:{stat.st_mtime_ns}:".encode("utf-8"))
    with file_path.open("rb") as f:
        head = f.read(65536)
        h.update(head)
        if stat.st_size > 131072:
            f.seek(max(0, stat.st_size - 65536))
            tail = f.read(65536)
            h.update(tail)
    return h.hexdigest()



def _private_utf8_cache_dir() -> Path:
    try:
        from modules.runtime_paths import app_cache_dir
        base = app_cache_dir() / "work_parquet"
    except Exception:
        uid_tag = f"_{os.getuid()}" if hasattr(os, "getuid") else ""
        base = Path(tempfile.gettempdir()) / f"lytrize_work_parquet{uid_tag}"
    try:
        base.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(base, 0o700)
    except OSError:
        pass
    return base


_UTF8_CACHE_DIR = _private_utf8_cache_dir()
_MAX_UTF8_CACHE_FILES = 16


def _prune_utf8_cache(keep: Optional[Path] = None) -> None:
    """Keep the transcoded UTF-8 CSV cache bounded to recent files."""
    try:
        if not _UTF8_CACHE_DIR.is_dir():
            return
        files = sorted(
            (p for p in _UTF8_CACHE_DIR.glob("utf8_*.csv") if p != keep),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        for stale in files[_MAX_UTF8_CACHE_FILES - 1:]:
            stale.unlink(missing_ok=True)
    except OSError:
        pass


_CSV_ENC_CACHE: dict[tuple[str, int, int], Optional[str]] = {}


def _strip_leading_utf8_continuations(data: bytes) -> bytes:
    """Advance past up to 3 UTF-8 continuation bytes when starting mid-file."""
    i = 0
    n = min(3, len(data))
    while i < n and (data[i] & 0xC0) == 0x80:
        i += 1
    return data[i:]


def _detect_csv_non_utf8_encoding(file_path: Path, *, force_full_scan: bool = False) -> Optional[str]:
    """Return None if *file_path* is valid UTF-8, otherwise return its fallback encoding.

    Uses a bounded probe (head 1 MiB + mid 64 KiB + tail 64 KiB) for fast-path
    UTF-8 detection so 500+ MB CSVs are not scanned byte-by-byte in Python.
    Pass ``force_full_scan=True`` to scan the entire file (e.g. after a Polars
    UTF-8 decode error).
    """
    import codecs

    try:
        st = file_path.stat()
        file_size = int(st.st_size)
        cache_key = (str(file_path.resolve()), file_size, int(st.st_mtime_ns))
        if not force_full_scan and cache_key in _CSV_ENC_CACHE:
            return _CSV_ENC_CACHE[cache_key]
    except Exception:
        file_size = -1
        cache_key = None

    def _remember(val: Optional[str]) -> Optional[str]:
        if cache_key is not None:
            if len(_CSV_ENC_CACHE) >= 64:
                _CSV_ENC_CACHE.clear()
            _CSV_ENC_CACHE[cache_key] = val
        return val

    head_bytes = 1024 * 1024
    full_scan_limit = 16 * 1024 * 1024
    probe_bytes = 64 * 1024
    bad_chunk: Optional[bytes] = None

    with file_path.open("rb") as fh:
        bom = fh.read(4)
        if bom.startswith((b"\xff\xfe", b"\xfe\xff")):
            return _remember("utf-16")
        fh.seek(0)

        if force_full_scan or file_size < 0 or file_size <= full_scan_limit:
            decoder = codecs.getincrementaldecoder("utf-8")("strict")
            while True:
                chunk = fh.read(head_bytes)
                if not chunk:
                    try:
                        decoder.decode(b"", final=True)
                    except UnicodeDecodeError:
                        bad_chunk = b""
                    break
                try:
                    decoder.decode(chunk, final=False)
                except UnicodeDecodeError:
                    bad_chunk = chunk
                    break
        else:
            # 1. Head 1 MiB (incremental final=False tolerates split trailing char)
            head_chunk = fh.read(head_bytes)
            try:
                codecs.getincrementaldecoder("utf-8")("strict").decode(head_chunk, final=False)
            except UnicodeDecodeError:
                bad_chunk = head_chunk

            # 2. Mid 64 KiB
            if bad_chunk is None and file_size > head_bytes + probe_bytes:
                mid_offset = max(head_bytes, (file_size - probe_bytes) // 2)
                fh.seek(mid_offset)
                mid_chunk = _strip_leading_utf8_continuations(fh.read(probe_bytes))
                try:
                    codecs.getincrementaldecoder("utf-8")("strict").decode(mid_chunk, final=False)
                except UnicodeDecodeError:
                    bad_chunk = mid_chunk

            # 3. Tail 64 KiB (reaches EOF, so final=True validates cleanly)
            if bad_chunk is None:
                tail_offset = max(head_bytes, file_size - probe_bytes)
                fh.seek(tail_offset)
                tail_chunk = _strip_leading_utf8_continuations(fh.read(probe_bytes))
                try:
                    tail_chunk.decode("utf-8", errors="strict")
                except UnicodeDecodeError:
                    bad_chunk = tail_chunk

    if bad_chunk is None:
        return _remember(None)

    for enc in ("cp1252", "latin-1"):
        try:
            bad_chunk.decode(enc)
            return _remember(enc)
        except UnicodeDecodeError:
            continue
    return _remember("latin-1")


def ensure_utf8_csv(path: str | Path, *, force_full_scan: bool = False) -> Path:
    """Return *path* unchanged if valid UTF-8, else stream-transcode once to a cached UTF-8 CSV."""
    file_path = Path(path).expanduser().resolve()
    if not file_path.is_file():
        return file_path

    src_enc = _detect_csv_non_utf8_encoding(file_path, force_full_scan=force_full_scan)
    if src_enc is None:
        return file_path

    sig = compute_file_signature(file_path)
    _UTF8_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cached = _UTF8_CACHE_DIR / f"utf8_{sig[:20]}.csv"
    if cached.is_file() and cached.stat().st_size > 0:
        return cached

    tmp = cached.with_suffix(".csv.tmp")
    try:
        has_utf8_bom = False
        with file_path.open("rb") as fhead:
            has_utf8_bom = fhead.read(3) == b"\xef\xbb\xbf"
        with file_path.open("rb") as fraw, tmp.open("w", encoding="utf-8", newline="") as fout:
            if has_utf8_bom and src_enc not in ("utf-16", "utf-16-le", "utf-16-be"):
                fraw.seek(3)
            import io
            with io.TextIOWrapper(fraw, encoding=src_enc, errors="replace", newline="") as fin:
                first = True
                while True:
                    block = fin.read(1024 * 1024)
                    if not block:
                        break
                    if first:
                        block = block.lstrip("\ufeff")
                        first = False
                    fout.write(block)
        tmp.replace(cached)
        _prune_utf8_cache(cached)
        logging.getLogger(__name__).info("Transcoded non-UTF-8 CSV (%s -> utf-8): %s", src_enc, file_path.name)
        return cached
    except OSError:
        tmp.unlink(missing_ok=True)
        return file_path


def _strip_bom_column_names(lf: "pl.LazyFrame") -> "pl.LazyFrame":
    """Remove stray UTF-8 BOM or CP1252-decoded BOM prefixes from column headers."""
    names = list(lf.collect_schema().names())
    rename_map = {}
    used = set(names)
    for col in names:
        cleaned = col.lstrip("\ufeff")
        if cleaned.startswith("\u00ef\u00bb\u00bf"):
            cleaned = cleaned[3:]
        if cleaned and cleaned != col and cleaned not in used:
            rename_map[col] = cleaned
            used.add(cleaned)
    return lf.rename(rename_map) if rename_map else lf


def _detect_leading_zero_columns(path: Path, separator: str = ",", max_rows: int = 5000) -> list[str]:
    """DC-07: Detect CSV columns with genuine leading-zero code strings (e.g. '02134'), resisting single typos."""
    import csv as _csv
    lz_counts: dict[str, int] = {}
    non_empty: dict[str, int] = {}
    try:
        with open(path, "r", encoding="utf-8", errors="replace", newline="") as fh:
            reader = _csv.reader(fh, delimiter=separator or ",")
            header = next(reader, None)
            if not header:
                return []
            clean_header = [h.lstrip("\ufeff") for h in header]
            for idx, row in enumerate(reader):
                if idx >= max_rows:
                    break
                for ci, val in enumerate(row):
                    if ci >= len(clean_header):
                        break
                    s = val.strip()
                    if not s:
                        continue
                    col_name = clean_header[ci]
                    non_empty[col_name] = non_empty.get(col_name, 0) + 1
                    if len(s) >= 2 and s[0] == "0" and s.isdigit():
                        lz_counts[col_name] = lz_counts.get(col_name, 0) + 1
    except Exception:
        return []
    out: list[str] = []
    for col_name, cnt in lz_counts.items():
        tot = non_empty.get(col_name, cnt)
        # Preserve small tables (tot <= 10) with >=1 leading-zero code, or larger tables with >=2 matches / >=1%
        if tot <= 10 or cnt >= 2 or (cnt / max(1, tot)) >= 0.05:
            out.append(col_name)
    return sorted(out)


def scan_csv_resilient(path: str | Path, **kwargs) -> "pl.LazyFrame":
    """Scan a CSV lazily with automatic non-UTF-8 encoding detection and fallback."""
    _require_polars()
    orig_path = Path(path).expanduser().resolve()
    safe_path = ensure_utf8_csv(orig_path)
    # DC-07: Preserve leading-zero ZIP/SKU columns as String unless caller overrode them.
    sep = str(kwargs.get("separator") or ",")
    lz_cols = _detect_leading_zero_columns(safe_path, separator=sep)
    if lz_cols:
        overrides = dict(kwargs.get("schema_overrides") or {})
        for c in lz_cols:
            overrides.setdefault(c, pl.String)
        kwargs = dict(kwargs)
        kwargs["schema_overrides"] = overrides
    try:
        lf = pl.scan_csv(safe_path, **kwargs)
        return _strip_bom_column_names(lf)
    except Exception as exc:
        if "utf-8" in str(exc).lower() or "utf8" in str(exc).lower():
            if safe_path == orig_path:
                full_path = ensure_utf8_csv(orig_path, force_full_scan=True)
                if full_path != orig_path:
                    try:
                        return _strip_bom_column_names(pl.scan_csv(full_path, **kwargs))
                    except Exception:
                        safe_path = full_path
            fallback_kwargs = dict(kwargs)
            fallback_kwargs["encoding"] = "utf8-lossy"
            return _strip_bom_column_names(pl.scan_csv(safe_path, **fallback_kwargs))
        raise


def open_csv(path: str | Path, *, separator: str = ",",
             schema_overrides: Optional[dict] = None) -> PolarsDataset:
    """Open CSV lazily and attach deterministic source-order row IDs."""
    _require_polars()
    file_path = Path(path).expanduser().resolve()
    if not file_path.is_file():
        raise FileNotFoundError(file_path)
    sig = compute_file_signature(file_path)
    lazy = scan_csv_resilient(
        file_path,
        separator=separator,
        has_header=True,
        try_parse_dates=True,
        infer_schema_length=10_000,
        schema_overrides=schema_overrides,
        low_memory=True,
    )
    row_id = ROW_ID
    names = set(lazy.collect_schema().names())
    while row_id in names:
        row_id = "_" + row_id
    lazy = lazy.with_row_index(row_id, offset=0)
    return PolarsDataset(lazy, str(file_path), sig, row_id)


def ensure_dataset(data: Any, *, source: str = "compatibility-boundary",
                   revision: Optional[str] = None) -> PolarsDataset:
    """Polymorphically convert data to a PolarsDataset without unnecessary re-collection."""
    _require_polars()
    if data is None:
        raise PolarsEngineError("Cannot create a PolarsDataset from None")
    if isinstance(data, PolarsDataset):
        return data
    if isinstance(data, pl.LazyFrame):
        return PolarsDataset.from_polars(data, source=source, revision=revision)
    if isinstance(data, pl.DataFrame):
        return PolarsDataset.from_polars(data, source=source, revision=revision)
    if hasattr(data, "to_numpy") or hasattr(data, "columns"):
        return PolarsDataset.from_pandas(data, source=source, revision=revision)
    raise TypeError(f"Cannot construct PolarsDataset from {type(data).__name__}")


_BIN_OPS = {ast.Add: operator.add, ast.Sub: operator.sub,
            ast.Mult: operator.mul, ast.Div: operator.truediv,
            ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
            ast.Pow: operator.pow}
_UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def compile_numeric_formula(frame: Any, formula: str):
    """Compile the app's safe arithmetic grammar into a Polars expression.

    Numeric column references can be bare identifiers or quoted with
    backticks. Function calls, attributes, indexing, and other Python syntax
    are rejected. This intentionally mirrors the existing transform grammar.
    """
    _require_polars()
    schema = dict(frame.collect_schema()) if hasattr(frame, "collect_schema") else dict(frame.schema)
    aliases: dict[str, str] = {}

    def replace_backtick(match):
        name = match.group(1)
        if name not in schema:
            raise PolarsEngineError(f"Unknown column: {name}")
        alias = f"__ly_col_{len(aliases)}"
        aliases[alias] = name
        return alias

    expression = re.sub(r"`([^`]+)`", replace_backtick, str(formula or "").strip())
    if not expression:
        raise PolarsEngineError("Formula is empty")
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise PolarsEngineError("Invalid arithmetic expression") from exc

    def compile_node(node):
        if isinstance(node, ast.Expression):
            return compile_node(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            return pl.lit(node.value)
        if isinstance(node, ast.Name):
            name = aliases.get(node.id, node.id)
            if name not in schema:
                raise PolarsEngineError(f"Unknown column: {name}")
            if not schema[name].is_numeric():
                raise PolarsEngineError(f"Column '{name}' is not numeric")
            expr = pl.col(name).cast(pl.Float64, strict=False)
            return expr.fill_nan(None)
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
            left_e = compile_node(node.left)
            right_e = compile_node(node.right)
            if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)):
                # DC-10: Normalize division-by-zero to null (matching JS) instead of +/-inf.
                res = _BIN_OPS[type(node.op)](left_e, right_e)
                return pl.when(right_e == 0).then(None).otherwise(res)
            return _BIN_OPS[type(node.op)](left_e, right_e)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
            return _UNARY_OPS[type(node.op)](compile_node(node.operand))
        raise PolarsEngineError(
            "Only arithmetic with numeric columns and constants is allowed"
        )

    return compile_node(tree)


def period_change(dataset: PolarsDataset, date_column: str, value_column: str,
                  period: str = "month") -> Optional[float]:
    """Return latest-vs-previous month/year percent change using Polars.

    Date text is parsed by Polars' non-strict parser; invalid/missing dates are
    dropped. The comparison uses the immediately preceding calendar month or
    year, matching the current KPI service even when an intervening period is
    absent from the dataset.
    """
    _require_polars()
    if period not in {"month", "year"}:
        raise PolarsEngineError("period must be 'month' or 'year'")
    schema = dataset.schema
    for name in (date_column, value_column):
        if name not in schema or name == ROW_ID:
            raise PolarsEngineError(f"Unknown KPI column: {name}")
    dates = _parse_dates(dataset, date_column)
    interval = "1mo" if period == "month" else "1y"
    valid = (dataset.frame.with_columns(dates.alias("__ly_date"))
             .filter(pl.col("__ly_date").is_not_null()))
    latest_date = valid.select(pl.col("__ly_date").max()).collect().item()
    if latest_date is None:
        return None
    if period == "month":
        latest_period = _dt.datetime(latest_date.year, latest_date.month, 1)
        previous_period = (_dt.datetime(latest_date.year - 1, 12, 1)
                           if latest_date.month == 1 else
                           _dt.datetime(latest_date.year, latest_date.month - 1, 1))
    else:
        latest_period = _dt.datetime(latest_date.year, 1, 1)
        previous_period = _dt.datetime(latest_date.year - 1, 1, 1)
    values = pl.col(value_column).cast(pl.Float64, strict=False)
    if schema[value_column].is_float():
        values = values.fill_nan(None)
    _norm_date = pl.col("__ly_date")
    try:
        if getattr(valid.collect_schema()["__ly_date"], "time_zone", None) is not None:
            _norm_date = _norm_date.dt.replace_time_zone(None)
    except Exception:
        pass
    grouped = (valid.with_columns(_norm_date.dt.truncate(interval)
                                 .alias("__period"))
               .group_by("__period")
               .agg(values.sum().alias("__total")).collect())
    totals = {
        (date.replace(tzinfo=None) if hasattr(date, "tzinfo") and date.tzinfo is not None else date): total
        for date, total in grouped.iter_rows()
    }
    previous = totals.get(previous_period)
    latest = totals.get(latest_period)
    if previous is None or latest is None or previous == 0:
        return None
    return (latest - previous) / abs(previous) * 100


def _parse_dates(dataset: PolarsDataset, column: str):
    """Parse dates consistently using column-level dayfirst inference."""
    dtype = dataset.schema[column]
    if dtype == pl.String:
        raw = pl.col(column).str.strip_chars()
        dayfirst = False
        iso_only = False
        try:
            import re as _re
            from services.transform_service import _detect_dayfirst
            _head_s = dataset.frame.select(pl.col(column)).drop_nulls().head(128).collect().get_column(column)
            _tail_s = dataset.frame.select(pl.col(column)).drop_nulls().tail(128).collect().get_column(column)
            sample_s = pl.concat([_head_s, _tail_s])
            _vals = [str(v).strip() for v in sample_s.to_list() if v is not None and str(v).strip()]
            if _vals and all(_re.match(r"^\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?)?$", v) for v in _vals):
                iso_only = True
            else:
                dayfirst = bool(_detect_dayfirst(sample_s))
        except Exception:
            dayfirst = False
        if iso_only:
            return raw.str.to_datetime(strict=False)
        if dayfirst:
            return pl.coalesce(
                raw.str.to_datetime(strict=False),
                raw.str.to_datetime("%d/%m/%Y", strict=False),
                raw.str.to_datetime("%d-%m-%Y", strict=False),
            )
        return pl.coalesce(
            raw.str.to_datetime(strict=False),
            raw.str.to_datetime("%m/%d/%Y", strict=False),
            raw.str.to_datetime("%m-%d-%Y", strict=False),
        )
    if dtype == pl.Date:
        return pl.col(column).cast(pl.Datetime)
    try:
        _col_low = str(column or "").strip().lower()
        _non_date_excl = (
            "day_of_", "dayof", "days_", "_days", "lead_time", "cycle_time", "wait_time",
            "run_time", "response_time", "holiday", "weekday", "age", "duration", "elapsed",
        )
        _looks_like_date_col = (
            not any(ex in _col_low for ex in _non_date_excl)
            and (
                any(tok in _col_low for tok in ("date", "dob", "birth", "created", "updated", "timestamp", "_dt", "dt_"))
                or _col_low in ("dt", "day", "time")
            )
        )
        if dtype.is_numeric() and _looks_like_date_col:
            # Excel serial dates (1900 system epoch 1899-12-30; modern range 20000..80000 -> ~1954..2119)
            sample_vals = (
                dataset.frame.select(pl.col(column).cast(pl.Float64, strict=False))
                .drop_nulls()
                .head(64)
                .collect()
                .get_column(column)
                .to_list()
            )
            min_serial = 1.0 if ("serial" in _col_low or "excel" in _col_low) else 20000.0
            if sample_vals and all(min_serial <= float(v) <= 80000.0 for v in sample_vals):
                import datetime as _dt

                epoch = _dt.datetime(1899, 12, 30)
                return (
                    pl.lit(epoch)
                    + pl.duration(
                        microseconds=(
                            pl.col(column).cast(pl.Float64, strict=False) * 86_400_000_000.0
                        ).round(0).cast(pl.Int64, strict=False)
                    )
                )
    except Exception:
        pass
    if dtype.is_numeric():
        return pl.lit(None, dtype=pl.Datetime)
    return pl.col(column).cast(pl.Datetime, strict=False)


def calc_polars_kpi(dataset: PolarsDataset, kpi_type: str, col: Optional[str] = None,
                    group_col: Optional[str] = None, metric_col: Optional[str] = None,
                    filter_col: Optional[str] = None, filter_val: Any = None,
                    label: Optional[str] = None, formula: str = "",
                    baseline_period: str = "", **_extra: Any) -> dict:
    """Compute KPI values with Polars, matching ``kpi_service.calc_kpi``'s result shape."""
    _require_polars()
    from services.kpi_service import fmt_num, fmt_pct, kpi_spec

    spec = kpi_spec(kpi_type)
    key = spec["key"]
    recipe = {"kpi_type": kpi_type, "kpi_key": key, "col": col,
              "group_col": group_col, "metric_col": metric_col,
              "filter_col": filter_col, "filter_val": filter_val,
              "label": label, "formula": formula,
              "baseline_period": baseline_period}
    output_label = label or spec["label"]
    prefix = suffix = ""
    value: Any = "--"
    change_pct = None
    schema = dataset.schema

    def require(name: Optional[str], message: str = "Pick a column") -> str:
        if not name or name not in schema or name == dataset.row_id:
            raise PolarsEngineError(message)
        return name

    def number_expr(name: str):
        expr = pl.col(name).cast(pl.Float64, strict=False)
        if schema[name].is_float():
            expr = expr.fill_nan(None)
        return expr

    def total_for(name: str, filtered=None):
        source = filtered or dataset
        return source.scalar(number_expr(name).sum())

    try:
        row_count = int(dataset.frame.select(pl.len()).collect().item())
        if row_count == 0:
            result = ("--", output_label, "", "", None)
        elif key == "count":
            result = (fmt_num(row_count), label or "Total Records", "", "", None)
        elif key in {"sum", "mean", "median", "min", "max", "std"}:
            name = require(col)
            expr = number_expr(name)
            aggregate = {"sum": expr.sum(), "mean": expr.mean(),
                         "median": expr.median(), "min": expr.min(),
                         "max": expr.max(), "std": expr.std()}[key]
            short = {"sum": "Total", "mean": "Avg", "median": "Median",
                     "min": "Min", "max": "Max", "std": "Std dev"}[key]
            result = (fmt_num(dataset.scalar(aggregate)), label or f"{short} {name}", "", "", None)
        elif key in {"count_nonnull", "nunique", "missing"}:
            name = require(col)
            # DC-02 canonical contract: None, float NaN and empty string "" are missing.
            missing_expr = pl.col(name).is_null()
            is_str_col = schema[name] in (pl.String, pl.Utf8, pl.Categorical) or isinstance(schema[name], pl.Enum)
            if schema[name].is_float():
                missing_expr = missing_expr | pl.col(name).is_nan()
            elif is_str_col:
                missing_expr = missing_expr | (pl.col(name).cast(pl.String, strict=False) == "")
            if key == "missing":
                count = int(dataset.scalar(missing_expr.sum()) or 0)
                result = (fmt_num(count), label or f"Missing {name}", "",
                          f" ({count / max(1, row_count) * 100:.1f}%)", None)
            elif key == "nunique":
                if schema[name].is_float():
                    u_expr = pl.col(name).fill_nan(None)
                elif is_str_col:
                    u_expr = pl.when(pl.col(name).cast(pl.String, strict=False) == "").then(None).otherwise(pl.col(name))
                else:
                    u_expr = pl.col(name)
                count = int(dataset.scalar(u_expr.drop_nulls().n_unique()) or 0)
                result = (fmt_num(count), label or f"Unique {name}", "", "", None)
            else:
                count = int(dataset.scalar((~missing_expr).sum()) or 0)
                result = (fmt_num(count), label or f"Count {name}", "", "", None)
        elif key == "date_range":
            name = require(col, "Pick a date column")
            dates = _parse_dates(dataset, name)
            # Alias both bounds: dates.min() and dates.max() default to the
            # source column name, and select() rejects duplicate output names.
            low, high = dataset.frame.select(
                dates.min().alias("__min"), dates.max().alias("__max")).collect().row(0)
            rendered = (f"{low.strftime('%d %b %Y')} → {high.strftime('%d %b %Y')}"
                        if low is not None and high is not None else "--")
            result = (rendered, label or f"Range of {name}", "", "", None)
        elif key in {"share", "vs_mean"}:
            name = require(col)
            group = require(group_col, "Pick a category column")
            selected_frame = dataset.frame
            if filter_val is not None and filter_val != "":
                selected_frame = selected_frame.filter(
                    pl.col(group).cast(pl.String) == str(filter_val))
            selected = PolarsDataset(selected_frame, dataset.source,
                                     dataset.revision, dataset.row_id)
            if key == "share":
                whole = total_for(name)
                part = total_for(name, selected)
                pct = 0.0 if not whole else (part or 0.0) / whole * 100
                result = (fmt_pct(pct), label or f"{filter_val} share of {name}", "", "%", None)
            else:
                average = dataset.scalar(number_expr(name).mean())
                selected_average = selected.scalar(number_expr(name).mean())
                if not average or selected_average is None:
                    result = ("--", label or f"{filter_val} vs avg {name}", "", "%", None)
                else:
                    pct = (selected_average - average) / abs(average) * 100
                    result = (fmt_pct(pct), label or f"{filter_val} vs avg {name}", "", "%", float(pct))
        elif key in {"top_cat", "bottom_cat"}:
            group = require(group_col, "Pick a category column")
            metric = require(metric_col, "Pick a metric column")
            grouped = (dataset.frame.select(
                pl.col(group).alias("__group"), number_expr(metric).alias("__value"))
                .drop_nulls().group_by("__group").agg(pl.col("__value").sum())
                .sort(["__value", "__group"], descending=[key == "top_cat", False])
                .limit(1).collect())
            word = "Top" if key == "top_cat" else "Bottom"
            if grouped.height:
                category, amount = grouped.row(0)
                result = (f"{category}: {fmt_num(amount)}", label or f"{word} {group}", "", "", None)
            else:
                result = ("--", label or f"{word} {group}", "", "", None)
        elif key in {"mom", "yoy"}:
            date = require(filter_col, "Pick a date column")
            metric = require(col, "Pick a metric column")
            period = "year" if key == "yoy" else "month"
            change_pct = period_change(dataset, date, metric, period)
            output_label = label or (f"YoY {metric}" if key == "yoy" else f"MoM {metric}")
            result = ("--" if change_pct is None else fmt_pct(change_pct),
                      output_label, "", "%", change_pct)
        elif key == "mom_given":
            date = require(filter_col, "Pick a date column")
            metric = require(col, "Pick a metric column")
            try:
                year_text, month_text = str(baseline_period).strip().split("-", 1)
                year, month = int(year_text), int(month_text)
                if month not in range(1, 13):
                    raise ValueError
                next_year, next_month = (year + 1, 1) if month == 12 else (year, month + 1)
            except (TypeError, ValueError):
                raise PolarsEngineError("Choose a baseline month in YYYY-MM format")
            dates = _parse_dates(dataset, date).alias("__date")
            def month_sum(y, m):
                row_n, total = dataset.frame.with_columns(dates).filter(
                    (pl.col("__date").dt.year() == y) &
                    (pl.col("__date").dt.month() == m)
                ).select(pl.len().alias("__n"), number_expr(metric).sum().alias("__s")).collect().row(0)
                return None if int(row_n or 0) == 0 else total
            baseline_val, after_val = month_sum(year, month), month_sum(next_year, next_month)
            output_label = label or f"{baseline_period} vs {metric}"
            if baseline_val is None or after_val is None or baseline_val == 0:
                result = ("--", output_label, "", "%", None)
            else:
                change_pct = (after_val - baseline_val) / abs(baseline_val) * 100
                result = (fmt_pct(change_pct), output_label, "", "%", float(change_pct))
        elif key == "running":
            date = require(filter_col, "Pick a date column")
            metric = require(col, "Pick a metric column")
            dates = _parse_dates(dataset, date).alias("__date")
            frame = dataset.frame.with_columns(dates).filter(pl.col("__date").is_not_null())
            amount, latest = frame.select(number_expr(metric).sum(), pl.col("__date").max()).collect().row(0)
            result = ("--" if amount is None else fmt_num(amount),
                      label or f"Running total {metric}", "",
                      "" if latest is None else f" to {latest.strftime('%d %b %y')}", None)
        elif key == "custom":
            if not str(formula or "").strip():
                raise PolarsEngineError("Enter a formula, e.g. `Revenue` / `Units`")
            amount = dataset.scalar(compile_numeric_formula(dataset.frame, formula).sum())
            result = (fmt_num(amount), label or "Custom", "", "", None)
        else:
            result = ("--", output_label, "", "", None)
        value, output_label, prefix, suffix, change_pct = result
    except Exception as exc:
        value = "Err: %s" % (str(exc)[:60] or exc.__class__.__name__)

    return {"icon": spec["icon"], "label": output_label, "value": value,
            "prefix": prefix, "suffix": suffix, "change_pct": change_pct,
            "_recipe": recipe}
