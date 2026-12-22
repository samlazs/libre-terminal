"""Offline contract checks for sovereign yield symbols, daily observations and history."""

import datetime as dt
import itertools
import time
from pathlib import Path
from unittest.mock import Mock, patch

from _common import check, done

import composite as C
from composite.core.cache import REFRESH_SINCE
from composite.rates.sovereign import (
    LOADERS, Observation, YieldKey, YieldSeries, YieldSymbol, bp_change, load_yield, parse_yield_symbol, yield_alias,
)
from composite.rates.yield_store import YieldStore


def rejects(fn, label):
    try:
        fn()
    except (ValueError, C.CompositeError):
        check(True, label)
    else:
        check(False, label)


# Distinct clicks can share a Windows monotonic clock tick in fast offline tests.
clicks = itertools.count(1)


def force(fn):
    with patch("time.monotonic_ns", return_value=next(clicks)) as clock:
        token = REFRESH_SINCE.set(clock())
        try:
            return fn()
        finally:
            REFRESH_SINCE.reset(token)


for alias in ("US10Y", "DE10Y", "UK2Y", "JP30Y", "CA5Y"):
    check(yield_alias(alias) == "YIELD:" + alias, alias)
for other in ("AAPL", "SPY", "FRED:DGS10", "^IRX", "^FVX", "^TNX", "^TYX", "US10Y.X", "XX10Y", "US01Y"):
    check(yield_alias(other) is None, f"ordinary route preserved for {other}")
uk = parse_yield_symbol("YIELD:UK10Y")
check((uk.country, uk.tenor, uk.country_key, uk.iso2) == ("UK", 10, "united_kingdom", "GB"), "external UK")
check(YieldSymbol.from_country("united_kingdom", 10) == YieldSymbol.from_country("GB", 10) == uk, "internal UK")
check(parse_yield_symbol("YIELD:DE10Y").iso2 == "DE", "country, not euro policy area")
for bad in ("US10Y", "YIELD:GB10Y", "yield:US10Y", "YIELD:us10y", "YIELD:US02Y", "YIELD:US0Y",
            "YIELD:US-1Y", "YIELD:US1.5Y", "YIELD:US11Y", "YIELD:US2M", "YIELD:US2Y\n",
            "YIELD:US1\u0660Y", "YIELD:US" + "1" * 5000 + "Y", "YIELD:XX10Y", None):
    rejects(lambda: parse_yield_symbol(bad), "invalid symbol")

us = YieldKey("treasury", "par", "US", 10)
de = YieldKey("bbssy", "current issues", "DE", 10)
for args in (("cnbc", "market", "SG", 10), ("cnbc", "market", "KR", 2), ("bde", "benchmark", "ES", 2),
             ("boe", "par", "UK", 2), ("treasury", "par", "US", True), ("treasury", "par", "US", 2.0),
             ("treasury", "par", "US", 9), ("treasury", "zero-coupon", "US", 10)):
    rejects(lambda: YieldKey(*args), f"feed rejects {args}")

fri, mon = "2026-12-11", "2026-12-14"
old = Observation(fri, -0.50)
new = Observation(mon, -0.42)
series = YieldSeries(de, [new, old, old])
check(series.rows == (old, new) and series.as_of == mon and series.frequency == "daily", "sorted and unique")
check(bp_change(series, fri, mon) == 8 and bp_change(YieldSeries(de, [old, Observation(mon, -0.58)]), fri, mon) == -8,
      "negative rates, both directions in bp")
check(bp_change(series, "2026-12-10", mon) is None and bp_change(series, mon, mon) is None, "require exact sessions")
check(bp_change(YieldSeries(de, [old, Observation(mon, 0)]), fri, mon) == 50, "zero is a yield")
rejects(lambda: YieldSeries(de, [new, Observation(mon, 0)]), "conflicting sessions in one batch")
bar = Observation(mon, 0, open_pct=-0.1, high_pct=0.1, low_pct=-0.2,
                  quote_ts="2026-12-14T16:00:00-05:00", delay_seconds=0)
check(bar.yield_pct == 0 and bar.low_pct == -0.2 and new.open_pct is None, "optional real OHLC")
for bad in (float("nan"), float("inf"), False, None, "1"):
    rejects(lambda: Observation(mon, bad), "finite percentage")
for bad in ("2026-02-29", "20261214", "2026-12-14T00:00"):
    rejects(lambda: Observation(bad, 0), "strict daily date")
rejects(lambda: Observation(mon, 0, open_pct=1), "partial OHLC")
rejects(lambda: Observation(mon, 0, 1, 2, 1), "close below low")
rejects(lambda: Observation(mon, 0, quote_ts="2026-12-14T16:00:00"), "quote must have zone")
rejects(lambda: Observation(mon, 0, delay_seconds=-1), "negative delay")

today = dt.date(2026, 12, 14)
store = YieldStore()
fetch = Mock(return_value=[Observation(fri, 4.72)])


def recent():
    return load_yield("YIELD:US10Y", fri, mon, source="treasury", convention="par", store=store)


with patch.dict(LOADERS, {("treasury", "par", "US"): fetch}), patch("composite.rates.yield_store.today", return_value=today):
    for symbol in ("YIELD:US9Y", "YIELD:US010Y", "YIELD:UK10Y", "YIELD:US0Y"):
        rejects(lambda: load_yield(symbol, fri, mon, source="treasury", convention="par", store=store), "before dispatch")
    rejects(lambda: store.history(us, mon, fri, fetch), "inverted dates")
    check(fetch.call_count == 0, "invalid input never fetches")
    first = recent()
    check(first.key == us and first.as_of == fri and first.rows[0].yield_pct == 4.72, "loader through store")
    with patch.object(Path, "read_text", side_effect=AssertionError("warm memory hit")):
        check(recent() == first and fetch.call_count == 1, "fresh tail")
    fetch.return_value = [Observation(mon, 4.86), Observation(fri, 4.73)]
    corrected, shared = force(lambda: (recent(), recent()))
    check(corrected == shared and fetch.call_count == 2, "manual refresh bypasses once per click")
    check(corrected.rows == (Observation(fri, 4.73), Observation(mon, 4.86)), "correction wins once")
    check(YieldStore().history(us, fri, fri, fetch).rows == corrected.rows[:1] and fetch.call_count == 2,
          "cold disk range is inclusive")

    with patch("time.time", return_value=corrected.saved_at - 60):
        check(YieldStore().history(us, fri, mon, fetch) == corrected and fetch.call_count == 2,
              "small backward clock step keeps the saved copy")
    fetch.return_value = [Observation(mon, 9)]
    ages = []
    token = C._STALE_NOTES.set(ages)
    try:
        before = fetch.call_count
        with patch.object(C, "_write_json", return_value=None), patch("time.time", return_value=corrected.saved_at + 65):
            failed = force(recent)
            check(failed.stale and failed.age_seconds == 65 and failed.as_of == mon, "silent write failure retains age")
            check(failed.rows == corrected.rows and ages == [corrected.saved_at], "last-good data and stale footer")
            check(force(recent) == failed and fetch.call_count == before + 1, "disk failure backs off across clicks")
    finally:
        C._STALE_NOTES.reset(token)
    check(YieldStore().history(us, fri, mon, fetch).rows == corrected.rows, "failed write did not replace disk")

    C._neg.clear()  # isolate the provider cooldown from the simulated disk failure
    fetch.side_effect = C.CompositeError("slow down", kind="rate_limited", retry_after=60)
    before = fetch.call_count
    for _ in range(2):
        failed = force(recent)
        check(failed.stale and failed.saved_at == corrected.saved_at and failed.rows == corrected.rows, "outage")
    check(fetch.call_count == before + 1, "a second click respects the provider cooldown")
    fetch.side_effect = None
    fetch.return_value = [Observation(mon, 4.87)]
    with patch("time.monotonic", return_value=time.monotonic() + 61):
        recovered = recent()
    check(not recovered.stale and recovered.rows == (Observation(fri, 4.73), Observation(mon, 4.87)),
          "regular reader retries after cooldown and retains older sessions")

fed = YieldKey("fed", "par", "US", 10)
start = "1962-01-02"
archive = Observation(start, 4.06)
yearly = Mock(side_effect=lambda key, lo, hi: [archive] if lo.startswith("1962") else [Observation(mon, 4.86)])
with patch("composite.rates.yield_store.today", return_value=today), patch.object(C, "_curve_store", side_effect=AssertionError):
    check(store.history(fed, start, start, yearly).rows == (archive,), "1962 stored independently")
    store.history(fed, fri, mon, yearly)
    force(lambda: store.history(fed, fri, mon, yearly))
    check(force(lambda: YieldStore().history(fed, start, start, yearly)).rows == (archive,) and yearly.call_count == 3,
          "old year survives forced tail refresh and cold start")
    read = Path.read_text
    with patch.object(Path, "read_text", autospec=True, side_effect=read) as reads:
        check(YieldStore().history(fed, fri, mon, yearly).as_of == mon and reads.call_count == 1,
              "recent board does not read archive files")
    check(len(list(C.CACHE_DIR.rglob("*.json"))) == 3, "separate archive, tail and source")

    spot = YieldKey("boe", "zero-coupon", "UK", 10)
    par = YieldKey("boe", "par", "UK", 10)
    spot_data = store.history(spot, fri, mon, Mock(return_value=[Observation(fri, 5.02)]))
    par_data = store.history(par, fri, mon, Mock(return_value=[Observation(mon, 4.95)]))
    check(bp_change(spot_data, fri, mon) is None and bp_change(par_data, fri, mon) is None,
          "par and spot cannot fill one another's missing sessions")
    market = YieldKey("cnbc", "market", "UK", 10)
    store.history(market, fri, mon, Mock(return_value=[bar]))
    check(YieldStore().history(market, mon, mon, Mock()).rows == (bar,), "OHLC, quote zone and delay survive restart")

    probe = Mock(return_value=[old, new])
    baseline = store.history(de, fri, mon, probe)
    for unusable in ([old], [], [new, Observation(mon, 1)], [Observation("2026-12-15", 1)]):
        probe.return_value = unusable
        with patch.dict(C._neg, {}):
            fallback = force(lambda: store.history(de, fri, mon, probe))
            check(fallback.stale and fallback.saved_at == baseline.saved_at and fallback.rows == baseline.rows,
                  "regression, empty, conflict or future response cannot re-date the last good copy")

# A former tail is not yet a complete archive. Re-fetch that year on demand and keep late corrections.
with patch("composite.rates.yield_store.today", return_value=dt.date(2027, 1, 4)):
    final = Observation("2026-12-31", 0.01)
    jan = Observation("2027-01-04", 0.02)
    probe = Mock(side_effect=[[Observation(mon, -0.43), final], [jan]])
    rolled = store.history(de, fri, jan.date, probe)
    check(rolled.rows == (old, Observation(mon, -0.43), final, jan), "year rollover with partial correction")
    check([call.args[1:] for call in probe.call_args_list] == [("2026-01-01", final.date), ("2027-01-01", jan.date)],
          "archive and tail are fetched independently")
    check(YieldStore().history(de, mon, final.date, probe).rows == rolled.rows[1:3] and probe.call_count == 2,
          "grace tail survives restart")
    check(not list(C.CACHE_DIR.rglob("2026.json")), "no early archive")
    revised = Observation(final.date, 0.03)
    probe = Mock(return_value=[revised])
    check(force(lambda: store.history(de, mon, final.date, probe)).rows[-1] == revised, "late December correction")

with patch("composite.rates.yield_store.today", return_value=dt.date(2027, 1, 22)):
    probe = Mock(return_value=[revised])
    sealed = store.history(de, fri, final.date, probe)
    check(probe.call_args.args[1:] == ("2026-01-01", final.date), "full fetch seals after January grace")
    check(force(lambda: YieldStore().history(de, fri, final.date, probe)) == sealed and probe.call_count == 1,
          "sealed archive survives restart")

with patch("composite.rates.yield_store.today", return_value=dt.date(2026, 12, 31)):
    jp = YieldKey("mof", "constant maturity", "JP", 10)
    ahead = Observation("2027-01-01", 2.1)
    probe = Mock(return_value=[ahead])
    check(store.history(jp, ahead.date, ahead.date, probe).rows == (ahead,), "next local date across year end")
    check(probe.call_args.args[2] == ahead.date, "limit APAC to one day ahead")
    probe.return_value = [Observation("2027-01-02", 2)]
    check(force(lambda: store.history(jp, ahead.date, ahead.date, probe)).stale, "reject two days ahead")

with patch("composite.rates.yield_store.today", return_value=today):
    fred = YieldKey("fred", "par", "US", 10)

    def annotated(*args):
        C.note_fallback("FRED CSV", "key not set")
        C.note_blank("blank cell")
        return [new]

    for rows in ([], [new]):
        def uncached(*args):
            annotated()
            return rows

        with patch.dict(C._neg, {}), patch("composite.rates.yield_store._write", return_value=False):
            answer = C._collect(lambda: store.history(fred, mon, mon, uncached))
            check(isinstance(answer, C.Partial) and answer.value.rows == tuple(rows)
                  and answer.fallbacks and answer.blanked == ["blank cell"],
                  "empty and unwritable first fetches replay source and blank notes")

    probe = Mock(side_effect=annotated)
    for cache in (store, store, YieldStore()):
        answer = C._collect(lambda: cache.history(fred, mon, mon, probe))
        check(not answer.short and answer.value.rows == (new,) and answer.fallbacks and answer.blanked,
              "complete substitution and blank notes survive memory and disk")
    check(probe.call_count == 1, "cache complete keyless data")

    def incomplete(*args):
        C.note_partial(["missing data"])
        return [Observation(mon, 9)]

    failed = force(lambda: store.history(fred, mon, mon, incomplete))
    check(failed.stale and failed.rows == (new,), "short partial cannot replace good data")

    key = YieldKey("fred", "par", "US", 5)
    early = Observation("2026-05-01", 4.25)
    saved = store.history(key, early.date, mon, lambda *_: [early, new])

    for reason in ("short", "bounds", "regression", "write"):
        def rejected(*args):
            C.note_fallback("discarded", "bad fetch")
            C.note_blank("discarded blank")
            if reason == "short":
                C.note_partial(["discarded missing"])
                C._note_stale_ts(123)
            if reason == "bounds":
                return [early, new]
            if reason == "regression":
                return [old]
            return [Observation(mon, 9)]

        with patch.dict(C._neg, {}), patch("composite.rates.yield_store._write", return_value=False) as write:
            answer = C._collect(lambda: force(lambda: store.history(key, early.date, mon, rejected)))
            check(answer.value.rows == saved.rows and answer.stale == [saved.saved_at]
                  and not (answer.missing or answer.fallbacks or answer.blanked),
                  f"{reason} only replays notes from the selected partition")
            check(write.called == (reason == "write"), f"{reason} validates before write")

    def incremental(*args):
        C.note_fallback("second source", "updated close")
        C.note_blank("second blank")
        return [Observation(mon, 4.12)]

    key = YieldKey("fred", "par", "US", 7)
    store.history(key, early.date, mon, lambda *_: [early, *annotated()])
    refreshed = force(lambda: C._collect(lambda: store.history(key, early.date, mon, incremental)))
    restarted = C._collect(lambda: YieldStore().history(key, early.date, mon, incremental))
    for answer in (refreshed, restarted):
        check(answer.value.rows == (early, Observation(mon, 4.12)) and len(answer.fallbacks) == 2
              and answer.blanked == ["blank cell", "second blank"], "retained and refreshed notes survive disk")

done("yield store")
