"""Offline SWEA partitions, shared anonymous quota and rolling SNB spot coverage."""

import datetime as dt
import io
import itertools
import json
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from _common import check, done

import composite as C
from composite.core import http
from composite.core.cache import REFRESH_SINCE
from composite.rates import curve_sources, yield_store
from composite.rates.sovereign import Observation, YieldKey, load_yield

SWEA = "https://api.riksbank.se/swea/v1/Observations/"
SNB = "https://www.snb.ch/public/rates/interestRates"
today = dt.date(2026, 12, 14)
clock = [1000.0]
calls = []
clicks = itertools.count(1)


def load(symbol, start="1980-01-01", end="2026-12-14", source="official"):
    return load_yield("YIELD:" + symbol, start, end, source=source,
                      convention="benchmark" if symbol.startswith("SE") else "zero-coupon",
                      store=yield_store.YieldStore())


def force(fn):
    # Give distinct clicks separate ticks even on coarse Windows monotonic clocks.
    with patch("time.monotonic_ns", return_value=next(clicks)) as tick:
        token = REFRESH_SINCE.set(tick())
        try:
            return fn()
        finally:
            REFRESH_SINCE.reset(token)


def transport(req, *_):
    url = req.full_url
    calls.append(url)
    if "/ByGroup/" in url:
        rows = [{"seriesId": "SEGVB2YC", "date": "2026-12-11", "value": 2.69}]
    else:
        rows = [{"date": "2026-12-11", "value": 2.867}, {"date": "1987-01-02", "value": 11.6},
                {"date": "2016-01-04", "value": -0.2}, {"date": "2016-01-05", "value": None}]
    return io.BytesIO(json.dumps(rows).encode())


def limited(url, seconds):
    before = len(calls)
    try:
        force(lambda: C.fetch(url))
    except C.CompositeError as exc:
        check(exc.kind == "rate_limited" and exc.retry_after == seconds and len(calls) == before,
              "shared quota rejects before network, including manual refresh")
    else:
        check(False, "expected local quota limit")


with patch.object(yield_store, "today", return_value=today), patch.object(C, "_transport", side_effect=transport), \
        patch.object(http, "time", SimpleNamespace(monotonic=lambda: clock[0])), patch.object(C, "_ssl_context"):
    ten = load("SE10Y")
    check(ten.key == YieldKey("riks", "benchmark", "SE", 10) and ten.rows == (
        Observation("1987-01-02", 11.6), Observation("2016-01-04", -0.2), Observation("2026-12-11", 2.867)),
        "SWEA sorted daily percentages from 1987")
    check(load("SE10Y", "2016-01-01", "2016-12-31", "riks").rows == ten.rows[1:2]
          and calls == [SWEA + "SEGVB10YC/1980-01-01"], "one series call, sealed years shared")
    check(not load("SE10Y", end="1986-12-31").rows and len(calls) == 1, "before inception")
    with patch.object(C, "_curve_store", side_effect=lambda _, data: data):
        curve_sources._src_riks()
    check(len(calls) == 3 and all(calls[i].startswith(SWEA + f"ByGroup/{i + 5}/") for i in (1, 2)),
          "snapshot uses only group routes")
    for tenor in (2, 5):
        load(f"SE{tenor}Y", "2026-12-01")
        check(calls[-1] == SWEA + f"SEGVB{tenor}YC/1980-01-01", "single series ID")
    check(len(calls) == 5 and all(http.provider_of(url) == "riksbank" for url in calls), "one SWEA policy")
    limited(calls[1], 60)
    check(force(lambda: load("SE10Y", "2026-12-01")).stale and len(calls) == 5, "quota keeps dated tail")
    clock[0] += 60
    load("SE7Y", "2026-12-01")
    check(calls[-1] == SWEA + "SEGVB7YC/1980-01-01", "minute capacity reopens")
    for i in range(994):
        clock[0] += 13
        C.fetch(calls[i % 2])
    check(len(calls) == 1000, "one thousand combined attempts")
    clock[0] += 60
    limited(calls[0], 87400 - clock[0])
    limited(calls[1], 87400 - clock[0])
    clock[0] = 87400
    C.fetch(calls[0])
    check(len(calls) == 1001, "rolling day reopens")
    error = HTTPError(calls[1], 429, "Too Many Requests", {"Retry-After": "90"}, io.BytesIO())
    with patch.object(C, "_transport", side_effect=error):
        try:
            C.fetch(calls[1])
        except C.CompositeError as exc:
            check(exc.kind == "rate_limited" and exc.retry_after == 90, "group 429 retains Retry-After")
        else:
            check(False, "expected Riksbank 429")
    limited(calls[0], 90)


def check_year_notes(read):
    batch = C._collect(lambda: read("2018-01-01", "2019-12-31"))
    check(isinstance(batch, C.Partial) and len(batch.blanked) == 1 and len(batch.value.rows) == 2,
          "one implausible yield across two years")
    first = C._collect(lambda: read("2018-01-01", "2018-12-31"))
    second = C._collect(lambda: read("2019-01-01", "2019-12-31"))
    check(not isinstance(first, C.Partial) and first.rows == batch.value.rows[:1],
          "the first sealed year carries no later blanking note")
    check(isinstance(second, C.Partial) and second.blanked == batch.blanked
          and second.value.rows == batch.value.rows[1:], "the affected year retains its own note on disk")


samples = [("2018-01-03", 0.2), ("2019-01-03", 55), ("2019-01-04", 0.4)]
with patch.object(C, "fetch", return_value=[{"date": d, "value": v} for d, v in samples]) as get:
    check_year_notes(lambda lo, hi: load("SE5Y", lo, hi))
    check(get.call_count == 1, "one SWEA response across both years")
valet = {"observations": [{"d": d, "BD.CDN.5YR.DQ.YLD": {"v": str(v)}} for d, v in samples]}
with patch.object(C, "_download", return_value=json.dumps(valet).encode()) as get:
    check_year_notes(lambda lo, hi: load_yield("YIELD:CA5Y", lo, hi, source="official", convention="benchmark",
                                               store=yield_store.YieldStore()))
    check(get.call_count == 1, "one Valet response across both years")


def stamp(day):
    return (dt.date.fromisoformat(day) - dt.date(1970, 1, 1)).days * 86400000


spot = [[stamp("2026-12-14"), 0.485], [stamp("2026-12-11"), None], [stamp("2025-12-15"), -0.01]]
with patch.object(yield_store, "today", return_value=today), patch.object(C, "fetch", return_value={
        "r10": spot, "sarh": [[stamp("2001-01-02"), 1.0]]}) as fetch:
    for symbol in ("CH2Y", "CH5Y"):
        try:
            load(symbol)
        except C.CompositeError as exc:
            check(exc.kind == "not_covered" and not fetch.called, "unsupported Swiss tenor before dispatch")
        else:
            check(False, "unsupported Swiss tenor")
    ch = load("CH10Y")
    check(ch.key == YieldKey("snb", "zero-coupon", "CH", 10) and ch.rows == (
        Observation("2025-12-15", -0.01), Observation("2026-12-14", 0.485)), "only actual r10 sessions")
    check(not load("CH10Y", end="2025-12-14", source="snb").rows and fetch.call_count == 1
          and fetch.call_args.args[0] == SNB, "no invented back history")
    fetch.return_value = {"r10": spot + [[stamp(f"2026-12-0{i}"), float(v)]
                                         for i, v in enumerate(("nan", "inf", "-inf"), 1)]}
    clean = force(lambda: load("CH10Y"))
    check(not clean.stale and clean.rows == ch.rows and fetch.call_count == 2,
          "non-finite SNB spots leave valid sessions intact")
    fetch.return_value = {"r10": [spot[0]]}
    rolled = force(lambda: load("CH10Y"))
    check(rolled.rows == ch.rows[1:], "expired dates leave the rolling window on refresh")
    fetch.return_value = {"sarh": spot}
    stale = force(lambda: load("CH10Y"))
    check(stale.stale and stale.rows == rolled.rows and stale.saved_at == rolled.saved_at, "dated SNB fallback")
    empty = load("CH10Y", end="2025-12-14")
    check(empty.stale and not empty.rows and empty.saved_at == rolled.saved_at, "empty stale range keeps its age")

done("Nordic and Swiss")
