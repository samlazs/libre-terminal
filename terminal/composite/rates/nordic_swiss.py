"""Daily Swedish government benchmarks and the SNB rolling ten-year spot window."""

from __future__ import annotations

import datetime as dt
import json
import math
import time

import composite as C

from . import yield_store
from .curve_sources import RIKS_SERIES, SWEA
from .sovereign import Observation, YieldSeries, session_date

_SNB = "https://www.snb.ch/public/rates/interestRates"


def swea_daily(key, lo, hi):
    """Single-series observations have no ByGroup one-year restriction."""
    code = next(code for code, tenor in RIKS_SERIES.items() if tenor == key.tenor)
    rows = C.fetch(f"{SWEA}{code}/1980-01-01", provider="riksbank", parse="json")
    try:
        if not isinstance(rows, list) or not rows:
            raise ValueError("Missing SWEA observations")
        for row in rows:
            day = row["date"]
            session_date(day)
            if lo <= day <= hi and row["value"] is not None:
                value = C.num(row["value"])
                if value is None:
                    raise ValueError("Invalid SWEA yield")
                yield Observation(day, value)
    except (TypeError, ValueError, KeyError) as exc:
        raise C.CompositeError("Unexpected Riksbank benchmark response.", kind="upstream") from exc


def _snb_window(key):
    data = C.fetch(_SNB, parse="json")
    rows = []
    try:
        for stamp, raw in data["r10"]:
            if type(stamp) is not int or stamp % 86400000:
                raise ValueError("Expected a UTC midnight in milliseconds")
            day = dt.date(1970, 1, 1) + dt.timedelta(days=stamp // 86400000)
            if raw is None or (isinstance(raw, float) and not math.isfinite(raw)):
                continue
            if C.num(raw) is None:
                raise ValueError("Invalid SNB spot yield")
            if (value := C.banded("yield_pct", raw)) is not None:
                rows.append(Observation(day.isoformat(), value))
        if not rows:
            raise ValueError("Empty SNB window")
        series = YieldSeries(key, tuple(rows))
        return {"saved_at": time.time(), "rows": [[r.date, r.yield_pct] for r in series.rows]}
    except (TypeError, ValueError, KeyError, OverflowError) as exc:
        raise C.CompositeError("Unexpected SNB spot response.", kind="upstream") from exc


def snb_history(key, start, end, store):
    return rolling_history("yields_v1_snb_r10", key, start, end, store, _snb_window)


def rolling_history(name, key, start, end, store, window_of):
    """Replace the entire rolling window. Sealing or merging years would retain expired sessions."""
    def refresh():
        window = window_of(key)
        try:
            saved = json.loads((C.CACHE_DIR / f"{name}.json").read_text(encoding="utf-8"))["v"]["rows"][-1][0]
        except (OSError, ValueError, KeyError, IndexError, TypeError):
            saved = ""
        last, limit = window["rows"][-1][0], (yield_store.today() + dt.timedelta(days=1)).isoformat()
        if last > limit or last < saved <= limit:
            raise C.CompositeError("Refresh omitted the latest saved yield or has a future one.", kind="upstream")
        return window

    if session_date(start) > session_date(end):
        raise ValueError("Start is after end")
    end = min(end, yield_store.today().isoformat())
    if start > end:
        return YieldSeries(key, ())
    result = C._collect(lambda: C.cached_disk(name, store.tail_ttl, refresh))
    stale = isinstance(result, C.Partial) and bool(result.stale)
    window = C._serve(result)
    rows = tuple(Observation(d, value) for d, value in window["rows"] if start <= d <= end)
    return YieldSeries(key, rows, window["saved_at"] if rows or stale else None, stale)
