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
                 "size", "lineage")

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
    ds.lineage = {}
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


def expired_message(did, origin) -> str:
    """The teaching error of a handle no longer held: the call that made it, with its arguments (restorable)."""
    origin = origin if isinstance(origin, dict) else {}
    if origin.get("tool"):
        return f"expired: re-run {origin['tool']}({_dumps(origin.get('args') or {})[:300]})."
    return f"expired: re-run {did}'s call ({_dumps(origin)[:300]})."


class DatasetStore:
    """Thread-safe datasets of one turn (or of the standalone process): least recently used dropped past max_bytes,
    a dropped id answered "expired: re-run <tool>(<args>)". `parents`: the stores of the workspace's previous turns
    (newest first), read through but never written; `retired`: {id: origin} of turns no longer readable."""

    def __init__(self, max_bytes: int = TURN_BYTES, prefix: str = "s", parents: list | None = None,
                 retired: dict | None = None):
        self.max_bytes = max_bytes
        self.prefix = prefix
        self.parents = list(parents or [])
        self.audience = None
        self.retired = retired if retired is not None else {}
        self._sets: OrderedDict = OrderedDict()
        self._expired: dict = {}
        self._bytes = 0
        self._n = 0
        self._lock = threading.Lock()

    def restrict(self, audience, *, earlier=True):
        self.audience = audience
        self.parents = [p for p in self.parents if earlier and p.audience == audience]
        # Expired-handle errors contain the original tool arguments.
        self.retired = {}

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
        for p in self.parents:
            ds = p.get(did)
            if ds is not None:
                return ds
        return None

    def ids(self) -> list:
        """Readable ids, oldest turn first."""
        out = []
        for p in reversed(self.parents):
            out += p.ids()
        with self._lock:
            return out + list(self._sets)

    def origin_of(self, did):
        with self._lock:
            if isinstance(did, str) and did in self._expired:
                return self._expired[did]
        for p in self.parents:
            o = p.origin_of(did)
            if o is not None:
                return o
        return self.retired.get(did) if isinstance(did, str) else None

    def missing(self, did) -> str:
        """The teaching error for a handle this store does not hold."""
        origin = self.origin_of(did)
        if origin is not None:
            return expired_message(did, origin)
        have = self.ids()
        listed = ", ".join(have[-20:]) if have else "none yet (a data tool answer with table rows makes one)"
        return f"{str(did)[:40]!r} is not a dataset here; datasets: {listed}."

    def origins(self) -> dict:
        """{id: origin} of every dataset this store held (kept when the turn is no longer readable)."""
        with self._lock:
            out = dict(self._expired)
            out.update({k: v.origin for k, v in self._sets.items()})
        return out


HISTORY_TURNS = 3               # turns of a workspace conversation whose datasets stay readable (this one included)
MAX_CONVERSATIONS = 8           # workspaces whose turn history is kept in memory (least recently used dropped)
RETIRED_MAX = 2_000             # origins of no longer readable datasets kept for the "expired: re-run" answer


class Conversation:
    """The datasets of one workspace across turns: tool_call ids (t) and derived ids (d) never repeat, the stores of
    the last HISTORY_TURNS turns stay readable, older handles answer "expired: re-run <tool>(<args>)"."""

    def __init__(self, seq: int = 0, dseq: int = 0):
        self.seq, self.dseq = seq, dseq
        self.stores: list = []            # earlier turns, oldest first
        self.retired: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def begin(self) -> tuple:
        """(store of a new turn reading through the earlier ones, first tool_call number - 1)."""
        with self._lock:
            store = DatasetStore(prefix="d", parents=self.stores[::-1], retired=self.retired)
            store._n = self.dseq
            return store, self.seq

    def end(self, store: DatasetStore, calls: int, *, keep=True) -> None:
        with self._lock:
            self.seq += max(0, int(calls))
            self.dseq = max(self.dseq, store._n)
            store.parents = []
            if not keep:
                return
            self.stores.append(store)
            while len(self.stores) > HISTORY_TURNS - 1:
                gone = self.stores.pop(0)
                if gone.audience is None:
                    self.retired.update(gone.origins())
            while len(self.retired) > RETIRED_MAX:
                self.retired.popitem(last=False)
            for s in self.stores:
                if s.audience is None:
                    s.retired = self.retired


_CONVERSATIONS: OrderedDict = OrderedDict()
_CONV_LOCK = threading.Lock()


def conversation(workspace_id: str, seed=None) -> Conversation:
    """The workspace's conversation (created on first use; seed() -> (max t number, max d number) already used, so
    handles persisted in the workspace before a restart are never reissued)."""
    with _CONV_LOCK:
        conv = _CONVERSATIONS.get(workspace_id)
        if conv is not None:
            _CONVERSATIONS.move_to_end(workspace_id)
            return conv
    seq = dseq = 0
    if callable(seed):
        try:
            seq, dseq = seed()
        except Exception:  # noqa: BLE001
            seq = dseq = 0
    with _CONV_LOCK:
        conv = _CONVERSATIONS.setdefault(workspace_id, Conversation(seq, dseq))
        _CONVERSATIONS.move_to_end(workspace_id)
        while len(_CONVERSATIONS) > MAX_CONVERSATIONS:
            _CONVERSATIONS.popitem(last=False)
        return conv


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
    budget = SUMMARY_MAX - 180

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


def _cut(text: str, cap: int) -> str:
    """The start of `text` in at most `cap` characters, never ending inside a word or a number: "$98,765.40" cut to "$98" or
    "1.2 million" cut to "1.2" would read as a figure of its own."""
    head = text[:max(0, cap - 3)]
    head = head[:-40] + re.sub(r"\S+\Z", "", head[-40:])
    return head.rstrip("0123456789., +-\u2212$\u20ac\u00a3\u00a5") + "..."


def _clip_row(row: dict, cap: int) -> tuple:
    """(row with every text or nested value cut to `cap` characters, names of the cut columns)."""
    out, cut = {}, []
    for k, v in row.items():
        text = v if isinstance(v, str) else _dumps(v) if isinstance(v, (dict, list, tuple)) else ""
        if len(text) > cap:
            v = _cut(text, cap)
            cut.append(k)
        out[k] = v
    return out, cut


def _fit_rows(base: dict, rows: list, offset: int, limit: int, total: int) -> dict:
    """base + a page of rows[offset:offset+limit] that fits ROWS_FENCE, with has_more and next_offset. A row too long for a
    page of its own is given alone with its long values cut and named in `trimmed`, so paging always moves on."""
    def page(n, cells=None):
        out = dict(base, results=rows[offset:offset + n] if cells is None else cells, total_rows=total)
        out.update(returned=n, total=total, truncated=offset > 0 or n < total, range=[offset, offset + n])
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
    if best or n < 1:
        return page(best)
    full = dict(rows[offset])
    for k, v in full.items():                              # serialized once: too long to stay nested at any cut
        if isinstance(v, (dict, list, tuple)) and len(text := _dumps(v)) > ROWS_FENCE:
            full[k] = text
    order = sorted(full, key=lambda k: k != base.get("key"))      # the key column first: the last one to be left out

    def clipped(cap, ncols=None):
        ncols = len(full) if ncols is None else ncols
        row, cut = _clip_row(full if ncols == len(full) else {k: full[k] for k in order[:ncols]}, cap)
        out = page(1, [row])
        out["truncated"] = True
        out["trimmed"] = cut
        if ncols < len(full):
            out["columns_omitted"] = len(full) - ncols
        return out

    def largest(make, lo, hi):
        """make(x) for the largest x in lo..hi that fits, make(lo) when none does."""
        ans = make(lo)
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = make(mid)
            if len(_dumps(cand)) <= ROWS_FENCE:
                ans, lo = cand, mid + 1
            else:
                hi = mid - 1
        return ans
    out = largest(clipped, CELL_MAX, ROWS_FENCE)
    if len(_dumps(out)) > ROWS_FENCE:                      # too many columns even with short values: the first ones
        out = largest(lambda k: clipped(CELL_MAX, k), 1, len(full))
    return out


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
    result = _present(ds, payload, rows, args, context_chars, explicit_limit, mode)
    n = len(result.get("results") or result.get("rows") or [])
    total = payload.get("total_rows", len(rows))
    result.update(returned=n, total=total, truncated=ds.truncated_store or n < total or "trimmed" in result,
                  range=ds.key_range() if ds.key else None)
    if "more" in result:
        result["more"] = result.pop("more")
    return result


def _present(ds, payload, rows, args, context_chars, explicit_limit, mode):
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
    originals = sel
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
    if not rs_label:
        refs = {id(r): ds.lineage.get(id(r), (ds.id, i)) for i, r in enumerate(ds.rows)}
        derived.lineage = {id(r): refs[id(original)] for r, original in zip(sel, originals)}
    derived.label = label
    return M.tidy(ans), recorded, derived


# ------------------------------------------------------------------ vector calc
ALIGNS = ("inner", "ffill", "asof")
CALC_COLS = 25                  # result columns of one vector calc (its items)
_REF_RE = re.compile(r"\A([a-z]\d{1,9})\.(.{1,80})\Z", re.S)
_CONV_MUL = {("pct", 100): "bp", ("fraction", 100): "pct", ("fraction", 10_000): "bp"}
_CONV_DIV = {("bp", 100): "pct", ("pct", 100): "fraction", ("usd", 1e9): "usd_bn", ("ccy", 1e9): "ccy_bn"}
_SAME_UNIT = frozenset({"lag", "diff", "abs", "rolling", "ols"})
_UNIT_OF = {"pct_change": "pct", "cumret": "pct", "rebase": "index", "zscore": "ratio", "corr": "ratio", "beta": "ratio"}


def is_ref(v) -> bool:
    return isinstance(v, str) and _REF_RE.match(v) is not None


def has_refs(args: dict) -> bool:
    """True when calc's vars (shared or an item's) name a dataset column ("t3.close"): a vector calc."""
    if not isinstance(args, dict):
        return False
    pools = [args.get("vars")] + [it.get("vars") for it in args.get("items") or [] if isinstance(it, dict)]
    return any(isinstance(p, dict) and any(is_ref(v) for v in p.values()) for p in pools)


class _Const:
    def __init__(self, value):
        self.value = value


def _unit(node, units: dict):
    """The declared unit of an expression's result: a unit name, _Const (a plain number) or None (not computable)."""
    import ast  # noqa: PLC0415
    if isinstance(node, ast.Expression):
        return _unit(node.body, units)
    if isinstance(node, ast.Constant):
        return _Const(node.value)
    if isinstance(node, ast.Name):
        return units.get(node.id, _Const(None))
    if isinstance(node, ast.UnaryOp):
        return _unit(node.operand, units)
    if isinstance(node, ast.BinOp):
        a, b = _unit(node.left, units), _unit(node.right, units)
        if isinstance(node.op, (ast.Add, ast.Sub)):
            if isinstance(a, _Const):
                return b
            if isinstance(b, _Const):
                return a
            return a if a == b else None
        if isinstance(node.op, ast.Mult):
            if isinstance(a, _Const) and isinstance(b, _Const):
                return _Const(None)
            if isinstance(a, _Const):
                a, b = b, a
            if isinstance(b, _Const) and a is not None:
                return a if b.value == 1 else _CONV_MUL.get((a, b.value))
            return None
        if isinstance(node.op, ast.Div):
            if isinstance(b, _Const) and not isinstance(a, _Const) and a is not None:
                return a if b.value == 1 else _CONV_DIV.get((a, b.value))
            if not isinstance(a, _Const) and a is not None and a == b:
                return "ratio"
            return None
        return None
    if isinstance(node, ast.Call):
        name = node.func.id
        if name in _UNIT_OF:
            return _UNIT_OF[name]
        if name in _SAME_UNIT and node.args:
            u = _unit(node.args[0], units)
            return None if isinstance(u, _Const) else u
        return None
    return None


def _aligned(store: DatasetStore, refs: dict, align: str) -> tuple:
    """(key name, keys, {var: [values]}, {var: Dataset}) of the referenced columns aligned on their datasets' keys."""
    sets = {}
    for var, (did, col) in refs.items():
        ds = store.get(did)
        if ds is None:
            raise ValueError(store.missing(did))
        if col not in ds.numeric():
            raise ValueError(f"{did}.{col[:60]} is not a numeric column; numeric columns of {did}: {', '.join(ds.numeric())}.")
        sets[var] = ds
    ids = {ds.id for ds in sets.values()}
    keyless = [ds.id for ds in sets.values() if not ds.key]
    if keyless and len(ids) > 1:
        raise ValueError(f"{keyless[0]} has no key column, so it aligns only with its own columns.")
    first = next(iter(sets.values()))
    if keyless:                                                    # one keyless table: row by row
        rows = first.chron()
        return None, list(range(len(rows))), {v: [r.get(refs[v][1]) for r in rows] for v in refs}, sets
    series = {}
    for var, ds in sets.items():
        col = refs[var][1]
        series[var] = {r.get(ds.key): r.get(col) for r in ds.chron() if r.get(ds.key) is not None}
    key_name = first.key
    order = list(refs)
    if align == "inner":
        common = set(series[order[0]])
        for v in order[1:]:
            common &= set(series[v])
        keys = sorted(common, key=_sortable)
        cols = {v: [series[v][k] for k in keys] for v in order}
    elif align == "ffill":
        keys = sorted(set().union(*[set(series[v]) for v in order]), key=_sortable)
        cols = {}
        for v in order:
            end = max((k for k, x in series[v].items() if _num(x)), key=_sortable, default=None)
            last, out = None, []
            for k in keys:
                if k in series[v] and _num(series[v][k]):
                    last = series[v][k]
                out.append(last if end is not None and _sortable(k) <= _sortable(end) else None)   # never past its own end
            cols[v] = out
    else:                                                          # asof: the first series' keys, others at or before
        keys = sorted(series[order[0]], key=_sortable)
        cols = {order[0]: [series[order[0]][k] for k in keys]}
        for v in order[1:]:
            mine = sorted(series[v], key=_sortable)
            end = max((k for k in mine if _num(series[v][k])), key=_sortable, default=None)
            out, j, last = [], 0, None
            for k in keys:
                while j < len(mine) and _sortable(mine[j]) <= _sortable(k):
                    if _num(series[v][mine[j]]):
                        last = series[v][mine[j]]
                    j += 1
                out.append(last if end is not None and _sortable(k) <= _sortable(end) else None)   # never past its own end
            cols[v] = out
    return key_name, keys, cols, sets


def _resample_cols(keys: list, cols: dict, spec: str) -> tuple:
    m = _RESAMPLE_RE.match(str(spec or "").strip())
    if not m:
        raise ValueError("resample must be W, M, Q or Y, optionally with :last, :mean or :sum (e.g. 'M:last').")
    freq, agg = m.group(1).upper(), (m.group(2) or "last").lower()
    out_keys, out = [], {v: [] for v in cols}
    i = 0
    while i < len(keys):
        b = _bucket(keys[i], freq)
        j = i
        while j < len(keys) and _bucket(keys[j], freq) == b:
            j += 1
        out_keys.append(keys[j - 1])
        for v, vals in cols.items():
            got = [x for x in vals[i:j] if _num(x)]
            out[v].append(None if not got else got[-1] if agg == "last" else sum(got) / len(got) if agg == "mean" else sum(got))
        i = j
    return out_keys, out, f"{freq}:{agg}"


def binding_of(ds: Dataset, store: DatasetStore | None = None, depth: int = 0) -> dict:
    """How a dataset is rebuilt: a raw view's live binding {view, tool, params}, or a derived dataset's recipe (a series
    calc's, or a data_read of its input's binding)."""
    origin = ds.origin if isinstance(ds.origin, dict) else {}
    if origin.get("recipe"):
        return {"recipe": origin["recipe"]}
    args = {k: v for k, v in (origin.get("args") or {}).items() if k not in ("detail", "limit", "offset")}
    if origin.get("tool") == "data_read":
        src = store.get(args.get("dataset")) if store is not None and depth < 4 else None
        inp = dict({"dataset": args.get("dataset")}, **(binding_of(src, store, depth + 1) if src is not None else {}))
        return {"recipe": {"data_read": {k: v for k, v in args.items() if k != "dataset"}, "input": inp}}
    return {"view": ds.meta.get("view"), "tool": origin.get("tool"), "params": args}


def calc_vector(store: DatasetStore, args: dict, new_id: str, context_chars: int = 0) -> tuple:
    """(answer, recorded payload, derived Dataset) of a calc whose vars name dataset columns: the inputs aligned on their
    key (inner | ffill | asof), optionally resampled, each expression evaluated elementwise into one column of a new
    dataset new_id. The answer is the dataset inline when small, else its digest."""
    import expr  # noqa: PLC0415
    align = args.get("align") or "inner"
    if align not in ALIGNS:
        raise ValueError(f"align must be one of: {', '.join(ALIGNS)}.")
    if args.get("items") is not None and args.get("expression") not in (None, ""):
        raise ValueError("Give expression or items, not both.")
    raw_items = args.get("items") if args.get("items") is not None else [
        {"label": args.get("label"), "expression": args.get("expression")}]
    if not isinstance(raw_items, list) or not 1 <= len(raw_items) <= CALC_COLS:
        raise ValueError(f"items must be a list of 1 to {CALC_COLS} {{label, expression, vars}} objects.")
    shared = args.get("vars") or {}
    if not isinstance(shared, dict):
        raise ValueError("vars must be an object.")
    items, refs, labels = [], {}, []
    for i, it in enumerate(raw_items, 1):
        if not isinstance(it, dict) or not isinstance(it.get("expression"), str) or not it["expression"].strip():
            raise ValueError(f"Item {i}: give an expression.")
        merged = dict(shared, **(it.get("vars") or {}))
        lab = str(it.get("label") or "").strip()[:80] or it["expression"].strip()[:80]
        if lab in labels:
            raise ValueError(f"Item {i}: the label {lab!r} is used twice; labels name the result columns.")
        labels.append(lab)
        for k, v in merged.items():
            if is_ref(v):
                m = _REF_RE.match(v)
                if k in refs and refs[k] != (m.group(1), m.group(2)):
                    raise ValueError(f"Variable {k} names two different columns; give each column its own name.")
                refs[k] = (m.group(1), m.group(2))
            elif isinstance(v, str):
                raise ValueError(f"Variable {k}: {v[:60]!r} is not a column reference like t3.close.")
        items.append((lab, it["expression"], merged))
    key_name, keys, cols, sets = _aligned(store, refs, align)
    rs_label = None
    if args.get("resample"):
        if key_name is None or any(_col_type(ds.rows[:50], ds.key) != "date" for ds in sets.values()):
            raise ValueError("resample needs datasets with a date key.")
        keys, cols, rs_label = _resample_cols(keys, cols, args["resample"])
    if not keys:
        rngs = "; ".join(f"{ds.id} {ds.key_range()[0]}..{ds.key_range()[1]}" for ds in sets.values() if ds.key_range())
        raise ValueError(f"The columns share no {key_name or 'row'} ({align} alignment): {rngs}. Try align ffill or asof.")
    units = {v: next((c.get("unit") for c in sets[v].columns if c["name"] == refs[v][1]), None) for v in refs}
    out_cols, fits, unit_notes = {}, {}, []
    col_meta = []
    for lab, ex, merged in items:
        vals = {k: (cols[k] if k in refs else v) for k, v in merged.items()}
        try:
            series, info = expr.evaluate_series(ex, vals, len(keys))
        except expr.ExprError as e:
            raise expr.ExprError(f"{lab}: {e}") from None
        out_cols[lab] = series
        if info["fits"]:
            fits[lab] = info["fits"][0] if len(info["fits"]) == 1 else info["fits"]
        u = _unit(expr._parse(ex), {k: units[k] for k in refs if k in merged})
        u = None if isinstance(u, _Const) else u
        if u is None:
            unit_notes.append(f"{lab}: unit null (not computable from the inputs' declared units).")
        col_meta.append({"name": lab, "type": "num", "unit": u})
    kname = key_name or "row"
    rows = [dict({kname: k}, **{lab: out_cols[lab][i] for lab in out_cols}) for i, k in enumerate(keys)]
    rows = M.tidy(rows)
    metas = [ds.meta for ds in sets.values()]
    srcs = []
    for mt in metas:
        for src in mt.get("sources") or []:
            if src not in srcs and len(srcs) < 8:
                srcs.append(src)
    meta = {"view": "calc"}
    asofs = [mt.get("as_of") for mt in metas]
    if asofs and all(isinstance(a, str) and a for a in asofs):
        meta["as_of"] = min(asofs)
    curr = {mt.get("currency") for mt in metas}
    if len(curr) == 1 and None not in curr:
        meta["currency"] = curr.pop()
    meta["sources"] = srcs
    total = {v: len(sets[v].rows) for v in refs}
    notes = [f"Aligned {align} on {kname}: {len(keys)} rows from " + ", ".join(f"{refs[v][0]}.{refs[v][1]} ({total[v]})"
                                                                          for v in refs) + "."]
    notes += unit_notes
    meta["notes"] = notes
    recipe = {"items": [{"label": lab, "expression": ex} for lab, ex, _m in items], "align": align,
              "inputs": {v: dict({"dataset": refs[v][0], "column": refs[v][1]}, **binding_of(sets[v], store)) for v in refs}}
    if rs_label:
        recipe["resample"] = rs_label
    clean_args = {k: v for k, v in args.items() if k != "detail"}
    derived = build(new_id, rows, meta, {"tool": "calc", "args": clean_args, "recipe": recipe})
    derived.columns = ([{"name": kname, "type": "date" if key_name and _col_type(rows[:50], kname) == "date" else
                         ("num" if key_name is None else _col_type(rows[:50], kname)), "unit": None}] + col_meta)
    if key_name:
        derived.columns[0]["unit"] = "date" if derived.columns[0]["type"] == "date" else None
    derived.notes = [n for n in derived.notes if n != _UNITS_NOTE]
    derived.label = (", ".join(labels)[:80] + f" ({align} {kname}{', ' + rs_label if rs_label else ''}), "
                     + (f"{keys[0]}..{keys[-1]}, " if key_name else "") + f"{len(rows)} rows")[:160]
    if not key_name:
        derived.key = derived.xcol = None
    if fits:
        derived.meta["fit"] = fits
    rec = dict(derived.meta, dataset=new_id, label=derived.label, results=derived.rows, total_rows=len(derived.rows))
    if choose(derived, "auto", context_chars) == "inline":
        ans = dict(derived.meta, dataset=new_id, label=derived.label,
                   columns=[{k: c[k] for k in ("name", "type", "unit") if k in c} for c in derived.columns],
                   results=derived.rows, total_rows=len(derived.rows))
    else:
        ans = digest(derived)
    return M.tidy(ans), rec, derived


def standalone_calc(args: dict) -> dict:
    ans, _rec, derived = calc_vector(PROCESS, args, PROCESS.next_id())
    PROCESS.put(derived)
    return ans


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
