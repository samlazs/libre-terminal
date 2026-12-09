"""Datasets of a workspace turn: whole tables kept server-side, the model handed a short digest and a handle.

Every data tool's full table (before any row limit) is stored under the call's tool_call_id (t3); the model receives
  inline   today's answer, when the rows serialize to <= INLINE_CHARS and number <= INLINE_ROWS (detail=auto),
  summary  a digest <= SUMMARY_MAX characters: meta, label, columns with declared units, row_count, key range, newest
           3 rows + oldest 1, per numeric column {last, min, max, n}, and one line saying how to read more,
  rows     a page of rows (<= ROWS_MAX) with has_more / next_offset,
and reads more with data_read (rows, a key range, columns, a resample or statistics), which hits no data source.
Column units come from composite.core.contract.COLUMNS[view] = {column: (unit, convention)} when a view declares them;
otherwise the unit is null and a note says so (never inferred). Datasets are built outside the store's lock and
swapped in under it. Standalone MCP/CLI use one process-level store (handles s1, s2, ...) with the same API.
"""

from __future__ import annotations

import datetime as _dt
import json
import math
import re
import statistics
import threading
from collections import OrderedDict

import mcp_server as M
from composite.core import contract

INLINE_CHARS = 6_000            # auto: rows inline up to this many serialized characters ...
INLINE_ROWS = 60                # ... and this many rows; else a summary
SUMMARY_MAX = 3_000             # characters of a summary digest
ROWS_MAX = 200                  # rows per page (detail=rows, data_read)
ROWS_DEFAULT = 40               # rows per page when no limit is given
ROWS_FENCE = 15_500             # characters a page of rows may take (the fence holds 16,000)
STORE_ROWS = 50_000             # rows kept per dataset (newest kept beyond)
STORE_BYTES = 8 * 1024 * 1024   # serialized size kept per dataset
TURN_BYTES = 64 * 1024 * 1024   # serialized size kept per store (least recently used dropped beyond)
CONTEXT_SOFT = 120_000          # fenced characters in a turn above which auto answers are summaries only ...
SOFT_ROWS = 50                  # ... and pages hold at most this many rows
HANDLE_CAP = 60                 # data_read calls per turn (outside the data-call budget)
STATS_COLS = 8                  # numeric columns with statistics in a digest (others named only)
CELL_MAX = 80                   # characters of a text cell in a digest

DETAILS = ("auto", "summary", "rows")
STATS = ("last", "chg", "pct_chg", "min", "max", "mean", "median", "std", "pctile", "zscore", "cagr", "ann_vol", "max_dd",
         "corr", "beta")
PCT_STATS = ("pct_chg", "cagr", "ann_vol", "max_dd")
_DATE = re.compile(r"\A\d{4}-\d{2}(-\d{2})?")
_STAT_RE = re.compile(r"\A([A-Za-z_]+)(?:\(\s*([^()]*?)\s*\))?\Z")
_RESAMPLE_RE = re.compile(r"\A([WMQY])(?:\s*[:, ]\s*(last|mean|sum))?\Z", re.I)
_UNITS_NOTE = "Column units are not declared by this view (unit null, never inferred)."


def _dumps(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def _num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class Dataset:
    """One stored table: id, label, columns [{name, type, unit, convention?}], rows, key, order, meta, origin."""

    __slots__ = ("id", "label", "columns", "rows", "key", "xcol", "order", "meta", "notes", "origin", "truncated_store",
                 "size")

    def names(self) -> list:
        return [c["name"] for c in self.columns]

    def numeric(self) -> list:
        return [c["name"] for c in self.columns if c["type"] == "num" and c["name"] != self.key]

    def chron(self) -> list:
        """Rows oldest first (stored order when the table has no date key)."""
        return self.rows[::-1] if self.order == "desc" else self.rows

    def key_range(self):
        if not self.key:
            return None
        ks = [r.get(self.key) for r in self.rows if r.get(self.key) is not None]
        return [min(ks, key=_sortable), max(ks, key=_sortable)] if ks else None


def _sortable(v):
    return (0, float(v), "") if _num(v) else (1, 0.0, str(v))


def _col_type(rows: list, name: str) -> str:
    seen = False
    num = date = True
    for r in rows:
        v = r.get(name)
        if v is None:
            continue
        seen = True
        if not _num(v):
            num = False
        if not (isinstance(v, str) and _DATE.match(v)):
            date = False
        if not num and not date:
            return "str"
    if not seen:
        return "str"
    return "num" if num else ("date" if date else "str")


def _declared_units(view) -> dict:
    table = getattr(contract, "COLUMNS", None)
    spec = table.get(view) if isinstance(table, dict) else None
    return spec if isinstance(spec, dict) else {}


def _subject(args: dict) -> str:
    args = args if isinstance(args, dict) else {}
    src = dict(args.get("params") or {}) if isinstance(args.get("params"), dict) else {}
    src.update({k: v for k, v in args.items() if k != "params"})
    parts = []
    for k in ("symbol", "compare", "symbol2", "symbols", "preset", "company", "countries", "currency", "subject",
              "statement", "period", "range"):
        v = src.get(k)
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            parts.append(("vs " if k in ("compare", "symbol2") else "") + str(v).strip()[:40])
    return " ".join(parts)


def build(ds_id: str, rows: list, payload: dict, origin: dict) -> Dataset:
    """A Dataset from a view's full table (rows as compact_payload tidied them) and its answer's metadata."""
    payload = payload if isinstance(payload, dict) else {}
    rows = [r for r in rows if isinstance(r, dict)]
    names = list(dict.fromkeys(k for r in rows for k in r))
    view = payload.get("view")
    units = _declared_units(view)
    columns, undeclared = [], False
    for n in names:
        typ = _col_type(rows, n)
        col = {"name": n, "type": typ, "unit": None}
        spec = units.get(n)
        if isinstance(spec, (tuple, list)) and spec:
            col["unit"] = spec[0]
            if len(spec) > 1 and spec[1]:
                col["convention"] = spec[1]
        elif typ == "num":
            undeclared = True
        columns.append(col)
    key = next((c["name"] for c in columns if c["type"] == "date"), None)
    if key is None and "x" in names:
        key = "x"
    order = "none"
    if key:
        ks = [r.get(key) for r in rows if r.get(key) is not None]
        if len(ks) > 1 and all(isinstance(k, type(ks[0])) or (_num(k) and _num(ks[0])) for k in ks):
            sk = [_sortable(k) for k in ks]
            if all(a >= b for a, b in zip(sk, sk[1:])):
                order = "desc" if sk[0] > sk[-1] else "none"
            elif all(a <= b for a, b in zip(sk, sk[1:])):
                order = "asc"
            elif next((c["type"] for c in columns if c["name"] == key), None) == "date":
                rows = sorted(rows, key=lambda r: _sortable(r.get(key)), reverse=True)     # stable: rows of one date keep their order
                order = "desc"
    notes = []
    if undeclared:
        notes.append(_UNITS_NOTE)
    truncated = False
    if len(rows) > STORE_ROWS:
        rows = rows[-STORE_ROWS:] if order == "asc" else rows[:STORE_ROWS]
        truncated = True
    size = len(_dumps(rows))
    while size > STORE_BYTES and len(rows) > 1:
        keep = max(1, int(len(rows) * STORE_BYTES / size * 0.95))
        rows = rows[-keep:] if order == "asc" else rows[:keep]
        size, truncated = len(_dumps(rows)), True
    if truncated:
        notes.append("Stored the newest rows only (store cap): older rows were not kept.")
    ds = Dataset()
    ds.id, ds.rows, ds.columns, ds.key, ds.order, ds.size = ds_id, rows, columns, key, order, size
    ds.xcol = key or next((c["name"] for c in columns if c["type"] == "str"), None)
    ds.meta = {k: payload[k] for k in M.META_KEYS if k in payload}
    ds.notes, ds.origin, ds.truncated_store = notes, origin, truncated
    rng = ds.key_range() if key else None
    subj = _subject((origin or {}).get("args") or {})
    parts = [" ".join(p for p in (subj, str(view or "data")) if p)]
    if rng:
        parts.append(f"{rng[0]}..{rng[1]}")
    parts.append(f"{len(rows)} rows")
    if payload.get("currency"):
        parts.append(str(payload["currency"]))
    ds.label = ", ".join(parts)[:160]
    return ds


class DatasetStore:
    """Thread-safe datasets of one turn (or of the standalone process): least recently used dropped past max_bytes,
    a dropped id answered "expired: re-run its call" with the call's tool and arguments."""

    def __init__(self, max_bytes: int = TURN_BYTES, prefix: str = "s"):
        self.max_bytes = max_bytes
        self.prefix = prefix
        self._sets: OrderedDict = OrderedDict()
        self._expired: dict = {}
        self._bytes = 0
        self._n = 0
        self._lock = threading.Lock()

    def next_id(self) -> str:
        with self._lock:
            self._n += 1
            return f"{self.prefix}{self._n}"

    def put(self, ds: Dataset) -> None:
        with self._lock:
            old = self._sets.pop(ds.id, None)
            if old is not None:
                self._bytes -= old.size
            self._sets[ds.id] = ds
            self._bytes += ds.size
            self._expired.pop(ds.id, None)
            while self._bytes > self.max_bytes and len(self._sets) > 1:
                did, gone = self._sets.popitem(last=False)
                self._bytes -= gone.size
                self._expired[did] = gone.origin

    def get(self, did):
        with self._lock:
            ds = self._sets.get(did) if isinstance(did, str) else None
            if ds is not None:
                self._sets.move_to_end(did)
            return ds

    def ids(self) -> list:
        with self._lock:
            return list(self._sets)

    def missing(self, did) -> str:
        """The teaching error for a handle this store does not hold."""
        with self._lock:
            origin = self._expired.get(did) if isinstance(did, str) else None
            have = list(self._sets)
        if origin is not None:
            return f"expired: re-run {did}'s call ({_dumps(origin)[:300]})."
        listed = ", ".join(have[-20:]) if have else "none yet (a data tool answer with table rows makes one)"
        return f"{str(did)[:40]!r} is not a dataset here; datasets: {listed}."


PROCESS = DatasetStore()        # standalone MCP / CLI


# ------------------------------------------------------------------ digests and pages
def _cell(v):
    if isinstance(v, str) and len(v) > CELL_MAX:
        return v[:CELL_MAX - 1] + "…"
    if isinstance(v, (dict, list)):
        s = _dumps(v)
        return s if len(s) <= CELL_MAX else s[:CELL_MAX - 1] + "…"
    return v


def _col_stats(ds: Dataset, name: str) -> dict:
    last = lo = hi = None
    n = 0
    for i, r in enumerate(ds.chron()):
        v = r.get(name)
        if not _num(v):
            continue
        x = r.get(ds.xcol) if ds.xcol else i
        n += 1
        last = v
        if lo is None or v < lo[0]:
            lo = [v, x]
        if hi is None or v > hi[0]:
            hi = [v, x]
    return {"last": last, "min": lo, "max": hi, "n": n}


def _sample(ds: Dataset) -> list:
    rows = ds.rows
    if len(rows) <= 4:
        return list(rows) if ds.order != "asc" else rows[::-1]
    if ds.order == "asc":
        return [rows[-1], rows[-2], rows[-3], rows[0]]
    return [rows[0], rows[1], rows[2], rows[-1]]


def digest(ds: Dataset, payload: dict | None = None) -> dict:
    """The summary of a dataset, at most SUMMARY_MAX characters with room for its tool_call_id. Fixed key order:
    meta, dataset, label, columns, row_count, key range, stats, rows, more."""
    meta = dict(ds.meta)
    notes = list(meta.get("notes") or []) + [n for n in ds.notes if n not in (meta.get("notes") or [])]
    if notes:
        meta["notes"] = notes
    num = ds.numeric()
    stat_cols, others = num[:STATS_COLS], num[STATS_COLS:]
    budget = SUMMARY_MAX - 40

    def make(stat_cols, others, row_cols, n_rows, cols_full=True):
        out = dict(meta)
        out.update(dataset=ds.id, label=ds.label, detail="summary")
        out["columns"] = ([{k: c[k] for k in ("name", "type", "unit", "convention") if k in c} for c in ds.columns]
                          if cols_full else {c["name"]: c["unit"] for c in ds.columns})
        out["row_count"] = len(ds.rows)
        if ds.truncated_store:
            out["truncated_store"] = True
        if ds.key:
            out["key"] = ds.key
            out["range"] = ds.key_range()
            out["order"] = ds.order
        out["stats"] = {c: _col_stats(ds, c) for c in stat_cols}
        if others:
            out["stats_omitted"] = others
        sample = _sample(ds)
        sample = sample[:n_rows - 1] + sample[-1:] if 0 < n_rows < len(sample) else (sample if n_rows else [])
        out["rows"] = [{k: _cell(r[k]) for k in (row_cols or r) if k in r} for r in sample]
        out["more"] = f"data_read {ds.id} (rows | resample | stats)"
        return M.tidy(out)

    row_cols = None
    out = make(stat_cols, others, row_cols, 4)
    if len(_dumps(out)) <= budget:
        return out
    if meta.get("notes"):                                   # 1. short notes
        meta["notes"] = [str(n)[:160] for n in meta["notes"][:3]]
    if isinstance(meta.get("sources"), list):
        meta["sources"] = [{k: (str(v)[:120] if isinstance(v, str) else v) for k, v in s.items()} if isinstance(s, dict)
                           else s for s in meta["sources"][:4]]
    out = make(stat_cols, others, row_cols, 4)
    if len(_dumps(out)) <= budget:
        return out
    row_cols = [c for c in [ds.key or ds.xcol] + stat_cols if c]      # 2. rows narrowed to the key and stats columns
    for n_rows in (4, 2):
        out = make(stat_cols, others, row_cols, n_rows)
        if len(_dumps(out)) <= budget:
            return out
    while len(stat_cols) > 1:                                  # 3. fewer columns with statistics
        others = [stat_cols[-1]] + others
        stat_cols = stat_cols[:-1]
        row_cols = [c for c in [ds.key or ds.xcol] + stat_cols if c]
        out = make(stat_cols, others, row_cols, 2, cols_full=False)
        if len(_dumps(out)) <= budget:
            return out
    out = {k: meta[k] for k in ("view", "as_of", "as_of_na", "currency", "sources") if k in meta}
    out.update(dataset=ds.id, label=ds.label, detail="summary", row_count=len(ds.rows),
               more=f"data_read {ds.id} (rows | resample | stats)")
    return out


def _fit_rows(base: dict, rows: list, offset: int, limit: int, total: int) -> dict:
    """base + a page of rows[offset:offset+limit] that fits ROWS_FENCE, with has_more and next_offset."""
    def page(n):
        out = dict(base, results=rows[offset:offset + n], total_rows=total)
        out["has_more"] = offset + n < total
        if out["has_more"]:
            out["next_offset"] = offset + n
        return out
    n = min(limit, max(0, total - offset))
    if len(_dumps(page(n))) <= ROWS_FENCE:
        return page(n)
    lo, hi, best = 0, n, 0
    while lo <= hi:
        mid = (lo + hi) // 2
        if len(_dumps(page(mid))) <= ROWS_FENCE:
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return page(best)


def page_limit(limit, soft: bool) -> int:
    try:
        n = int(limit) if limit is not None else ROWS_DEFAULT
    except (TypeError, ValueError):
        n = ROWS_DEFAULT
    n = max(1, min(ROWS_MAX, n))
    return min(n, SOFT_ROWS) if soft else n


def rows_view(ds: Dataset, payload: dict, limit, soft: bool = False) -> dict:
    """detail=rows: the answer with a page of the stored rows (<= ROWS_MAX, <= SOFT_ROWS above the soft cap)."""
    base = {k: v for k, v in payload.items() if k not in ("results", "total_rows", "truncated", "shown_rows")}
    base.update(dataset=ds.id, label=ds.label)
    return _fit_rows(base, ds.rows, 0, page_limit(limit, soft), len(ds.rows))


def choose(ds: Dataset, detail, context_chars: int = 0) -> str:
    """inline | summary | rows for a stored answer: auto is inline for small tables below the soft context cap."""
    soft = context_chars > CONTEXT_SOFT
    if detail in (None, "", "auto"):
        if not soft and len(ds.rows) <= INLINE_ROWS and ds.size <= INLINE_CHARS:
            return "inline"
        return "summary"
    if detail not in DETAILS:
        raise ValueError(f"detail must be one of: {', '.join(DETAILS)}.")
    return detail


def answer(ds: Dataset, payload: dict, rows: list, args: dict, context_chars: int = 0, explicit_limit: bool = False) -> dict:
    """The model-facing answer of a stored data tool call (payload: the row-limited answer compact_payload built)."""
    mode = choose(ds, args.get("detail"), context_chars)
    if mode == "inline":
        if payload.get("truncated") and not explicit_limit and len(rows) <= INLINE_ROWS:
            out = dict(payload, results=rows, total_rows=len(rows), truncated=False)
            return out
        return payload
    if mode == "summary":
        return digest(ds, payload)
    return rows_view(ds, payload, args.get("limit"), soft=context_chars > CONTEXT_SOFT)


# ------------------------------------------------------------------ data_read
def _to_date(k):
    """A date from an ISO key: YYYY-MM-DD[...], YYYY-MM (first of the month) or YYYY (January 1); ValueError otherwise."""
    s = str(k)
    try:
        return _dt.date.fromisoformat(s[:10]) if len(s) >= 10 else _dt.date(int(s[:4]), int(s[5:7] or 1), 1)
    except (ValueError, TypeError):
        raise ValueError(f"{s[:30]!r} is not a date.") from None


def _bucket(k, freq: str):
    try:
        d = _to_date(k)
    except ValueError:
        raise ValueError(f"resample needs a date key; {str(k)[:30]!r} is not a date.") from None
    if freq == "W":
        y, w, _ = d.isocalendar()
        return (y, w)
    if freq == "M":
        return (d.year, d.month)
    if freq == "Q":
        return (d.year, (d.month - 1) // 3)
    return (d.year,)


def _resample(ds: Dataset, rows: list, cols: list, spec: str) -> tuple:
    m = _RESAMPLE_RE.match(str(spec or "").strip())
    if not m:
        raise ValueError("resample must be W, M, Q or Y, optionally with :last, :mean or :sum (e.g. 'M:last').")
    if not ds.key or _col_type(ds.rows[:50], ds.key) != "date":
        raise ValueError(f"resample needs a date key; {ds.id} has none.")
    freq, agg = m.group(1).upper(), (m.group(2) or "last").lower()
    nums = set(ds.numeric())
    out, cur, group = [], None, []

    def flush():
        if not group:
            return
        r = {ds.key: group[-1].get(ds.key)}
        for c in cols:
            if c == ds.key:
                continue
            vals = [g.get(c) for g in group if g.get(c) is not None]
            if c in nums:
                vals = [v for v in vals if _num(v)]
                if not vals:
                    r[c] = None
                elif agg == "last":
                    r[c] = vals[-1]
                elif agg == "mean":
                    r[c] = sum(vals) / len(vals)
                else:
                    r[c] = sum(vals)
            else:
                r[c] = vals[-1] if vals else None
        out.append(r)
    for r in rows:
        b = _bucket(r.get(ds.key), freq)
        if b != cur:
            flush()
            cur, group = b, []
        group.append(r)
    flush()
    return out, f"{freq}:{agg}"


def _years(a, b):
    try:
        da, db = _to_date(a), _to_date(b)
    except ValueError:
        return None
    days = (db - da).days
    return days / 365.25 if days > 0 else None


def _periods_per_year(keys: list):
    ds_ = []
    for k in keys:
        try:
            ds_.append(_to_date(k))
        except ValueError:
            return None
    gaps = sorted((b - a).days for a, b in zip(ds_, ds_[1:]) if (b - a).days > 0)
    if not gaps:
        return None
    g = gaps[len(gaps) // 2]
    if g <= 4:      # daily: trading days, or every calendar day when weekends trade (coins)
        weekend = sum(1 for d in ds_ if d.weekday() >= 5)
        return 365 if weekend > len(ds_) / 10 else 252
    return 52 if g <= 10 else 12 if g <= 45 else 4 if g <= 140 else 1


def _returns(vals: list) -> list:
    return [b / a - 1 for a, b in zip(vals, vals[1:]) if a]


def _pctile(vals: list, p: float):
    s = sorted(vals)
    if not s:
        return None
    pos = (len(s) - 1) * p / 100
    lo = math.floor(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def _series(ds: Dataset, rows: list, col: str) -> list:
    """[(key, value)] of a numeric column, oldest first, skipping blanks."""
    return [(r.get(ds.key) if ds.key else i, r[col]) for i, r in enumerate(rows) if _num(r.get(col))]


def _other(store: DatasetStore, ds: Dataset, ref: str):
    ref = str(ref or "").strip()
    if not ref:
        raise ValueError("corr and beta need another series: corr(t5.close) or corr(<column>).")
    if "." in ref and store.get(ref.split(".", 1)[0]) is not None:
        did, col = ref.split(".", 1)
        other = store.get(did)
    else:
        other, col = ds, ref
    if col not in other.numeric():
        raise ValueError(f"{ref!r} is not a numeric column; {other.id} has: {', '.join(other.numeric())}.")
    if not other.key or not ds.key:
        raise ValueError("corr and beta align on a date key; one of the datasets has none.")
    return dict(_series(other, other.chron(), col))


def _stat(name: str, arg, ser: list, ds: Dataset, store: DatasetStore):
    vals = [v for _, v in ser]
    if not vals:
        return None
    first, last = vals[0], vals[-1]
    if name == "last":
        return last
    if name == "chg":
        return last - first
    if name == "pct_chg":
        return (last / first - 1) * 100 if first > 0 and last >= 0 else None      # a change of a level, never of a sign flip
    if name == "min":
        return min(vals)
    if name == "max":
        return max(vals)
    if name == "mean":
        return sum(vals) / len(vals)
    if name == "median":
        return statistics.median(vals)
    if name == "std":
        return statistics.stdev(vals) if len(vals) > 1 else None
    if name == "pctile":
        try:
            p = float(arg)
        except (TypeError, ValueError):
            raise ValueError("pctile needs a percentile from 0 to 100: pctile(90).") from None
        if not 0 <= p <= 100:
            raise ValueError("pctile needs a percentile from 0 to 100: pctile(90).")
        return _pctile(vals, p)
    if name == "zscore":
        sd = statistics.stdev(vals) if len(vals) > 1 else 0
        return (last - sum(vals) / len(vals)) / sd if sd else None
    if name == "cagr":
        yrs = _years(ser[0][0], ser[-1][0]) if ds.key else None
        return ((last / first) ** (1 / yrs) - 1) * 100 if yrs and first > 0 and last > 0 else None
    if name == "ann_vol":
        ppy = _periods_per_year([k for k, _ in ser]) if ds.key else None
        if min(vals) <= 0:
            return None             # returns of a series that touches zero or goes negative mean nothing (use chg)
        rets = _returns(vals)
        return statistics.stdev(rets) * math.sqrt(ppy) * 100 if ppy and len(rets) > 1 else None
    if name == "max_dd":
        if min(vals) <= 0:
            return None             # a drawdown is of a positive level (price, index)
        peak, dd = vals[0], 0.0
        for v in vals:
            peak = max(peak, v)
            if peak > 0:
                dd = min(dd, (v / peak - 1) * 100)
        return dd
    if name in ("corr", "beta"):
        other = _other(store, ds, arg)
        pairs = [(v, other[k]) for k, v in ser if k in other]
        if len(pairs) < 3:
            return None
        steps = [(a1 / a0 - 1, b1 / b0 - 1) for (a0, b0), (a1, b1) in zip(pairs, pairs[1:]) if a0 and b0]
        n = len(steps)          # both returns over the same two dates, or neither
        if n < 2:
            return None
        ra, rb = [a for a, _ in steps], [b for _, b in steps]
        ma, mb = sum(ra) / n, sum(rb) / n
        cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / (n - 1)
        va = sum((x - ma) ** 2 for x in ra) / (n - 1)
        vb = sum((y - mb) ** 2 for y in rb) / (n - 1)
        if name == "beta":
            return cov / vb if vb else None
        return cov / math.sqrt(va * vb) if va and vb else None
    raise ValueError(f"Unknown stat {name!r}; stats: {', '.join(STATS)}.")


def _in_range(k, lo, hi) -> bool:
    if k is None:
        return False
    if _num(k):
        return (lo is None or not _num(lo) or k >= lo) and (hi is None or not _num(hi) or k <= hi)
    s = str(k)
    return (lo is None or s[:len(str(lo))] >= str(lo)) and (hi is None or s[:len(str(hi))] <= str(hi))


def read(store: DatasetStore, args: dict, new_id: str, soft: bool = False) -> tuple:
    """(answer, recorded payload, derived Dataset) of one data_read call; ValueError names the fix."""
    did = args.get("dataset")
    ds = store.get(did)
    if ds is None:
        raise ValueError(store.missing(did))
    names = ds.names()
    want = args.get("columns")
    if want:
        bad = [c for c in want if c not in names]
        if bad:
            raise ValueError(f"Unknown column(s) {', '.join(map(repr, bad))} in {did}; columns: {', '.join(names)}.")
        cols = ([ds.key] if ds.key and ds.key not in want else []) + list(dict.fromkeys(want))
    else:
        cols = names
    rows = ds.chron()
    match = args.get("match")
    if match:
        bad = [c for c in match if c not in names]
        if bad:
            raise ValueError(f"match: unknown column(s) {', '.join(map(repr, bad))} in {did}; columns: {', '.join(names)}.")
        rows = [r for r in rows if all(r.get(c) == v or (isinstance(v, str) and str(r.get(c)).casefold() == v.casefold())
                                       for c, v in match.items())]
        if not rows:
            raise ValueError(f"match {_dumps(match)[:120]} keeps no row of {did}.")
    lo, hi = args.get("from"), args.get("to")
    rng = ds.key_range()
    if lo is not None or hi is not None:
        if not ds.key:
            raise ValueError(f"{did} has no key column; from/to need one (filter with match instead).")
        if _col_type(ds.rows[:50], ds.key) == "num":            # a numeric key (strikes, years): numeric bounds
            try:
                lo, hi = (None if b is None else float(b) for b in (lo, hi))
            except (TypeError, ValueError):
                raise ValueError(f"{did}'s key {ds.key} is numeric; from/to must be numbers.") from None
        if lo is not None and hi is not None and _sortable(lo) > _sortable(hi):
            raise ValueError(f"from {lo} is after to {hi}.")
        rows = [r for r in rows if _in_range(r.get(ds.key), lo, hi)]
        if not rows:
            raise ValueError(f"No rows of {did} from {lo if lo is not None else '...'} to {hi if hi is not None else '...'}; "
                             f"{did} covers {rng[0]}..{rng[1]}." if rng else f"No rows of {did} in that range.")
    rs_label = None
    if args.get("resample"):
        rows, rs_label = _resample(ds, rows, cols, args["resample"])
    meta = dict(ds.meta)
    sel_range = None
    if ds.key:
        ks = [r.get(ds.key) for r in rows if r.get(ds.key) is not None]
        sel_range = [min(ks, key=_sortable), max(ks, key=_sortable)] if ks else None
    stats = args.get("stats")
    if stats:
        parsed = []
        for s in stats:
            m = _STAT_RE.match(str(s).strip())        # the stat name is case-free; a column inside corr(...) keeps its case
            if not m or m.group(1).lower() not in STATS:
                raise ValueError(f"Unknown stat {str(s)[:40]!r}; stats: {', '.join(STATS)} (pctile(90), corr(t5.close)).")
            name, arg = m.group(1).lower(), m.group(2)
            label = re.sub(r"\W+", "_", f"{name}_{arg}" if arg else name).strip("_")
            parsed.append((label, name, arg))
        num = [c for c in cols if c in ds.numeric()]
        if not num:
            raise ValueError(f"No numeric column selected; numeric columns of {did}: {', '.join(ds.numeric())}.")
        out_rows = []
        for c in num:
            ser = _series(ds, rows, c)
            r = {"column": c}
            for label, name, arg in parsed:
                r[label] = _stat(name, arg, ser, ds, store)
            r["n"] = len(ser)
            out_rows.append(r)
        out_rows = M.tidy(out_rows)
        note = "pct_chg, cagr, ann_vol and max_dd are in percent; ann_vol, corr and beta use period returns."
        out = dict(meta)
        out["notes"] = list(meta.get("notes") or []) + [note]
        out.update(dataset=new_id, source=did, label=f"stats of {ds.label}"[:160])
        if sel_range:
            out["range"] = sel_range
        if rs_label:
            out["resample"] = rs_label
        out.update(results=out_rows, total_rows=len(out_rows))
        derived = build(new_id, out_rows, dict(meta, view=meta.get("view")), {"tool": "data_read", "args": args})
        derived.label = out["label"]
        return out, out, derived
    order = args.get("order") or ("desc" if ds.order == "desc" else "asc")
    if order not in ("asc", "desc"):
        raise ValueError("order must be asc or desc.")
    sel = rows[::-1] if order == "desc" else list(rows)
    if want:
        sel = [{k: r[k] for k in cols if k in r} for r in sel]
    offset = int(args.get("offset") or 0)
    if offset and offset >= len(sel):
        raise ValueError(f"offset {offset} is past the {len(sel)} selected rows of {did}.")
    bits = [ds.label]
    if want:
        bits.append("cols " + ",".join(want)[:60])
    if sel_range and (lo is not None or hi is not None):
        bits.append(f"{sel_range[0]}..{sel_range[1]}")
    if rs_label:
        bits.append(rs_label)
    label = "; ".join(bits)[:160]
    base = dict(meta)
    base.update(dataset=new_id, source=did, label=label)
    if ds.key:
        base["key"] = ds.key
    if rs_label:
        base["resample"] = rs_label
    ans = _fit_rows(base, sel, offset, page_limit(args.get("limit"), soft), len(sel))
    recorded = dict(base, results=sel, total_rows=len(sel))
    derived = build(new_id, sel, dict(meta), {"tool": "data_read", "args": args})
    derived.label = label
    return M.tidy(ans), recorded, derived


# ------------------------------------------------------------------ standalone MCP / CLI
def standalone_view(name: str, args: dict, payload: dict, rows: list) -> dict:
    """A data tool's answer outside a turn when detail is given: stored in the process store under s1, s2, ..."""
    sid = PROCESS.next_id()
    ds = build(sid, rows, payload, {"tool": name, "args": {k: v for k, v in args.items() if k != "detail"}})
    PROCESS.put(ds)
    return answer(ds, payload, rows, args, 0, explicit_limit=args.get("limit") is not None)


def standalone_read(args: dict) -> dict:
    sid = PROCESS.next_id()
    ans, _recorded, derived = read(PROCESS, args, sid)
    PROCESS.put(derived)
    return ans
