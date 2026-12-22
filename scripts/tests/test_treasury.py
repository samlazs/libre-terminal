"""Offline US par yield history and source boundaries."""

import datetime as dt
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.rates.sovereign import Observation, YieldKey, load_yield
from composite.rates.treasury import daily, treasury_curve
from composite.rates.yield_store import YieldStore
from composite.core.cache import REFRESH_SINCE


def load(tenor, start, end, source="official"):
    return load_yield(f"YIELD:US{tenor}Y", start, end, source=source, convention="par", store=YieldStore())


def unavailable(*args, **kwargs):
    raise C.CompositeError("service offline", kind="upstream")


fri, mon = "2026-12-11", "2026-12-14"
csv_2026 = (b'\xef\xbb\xbf"Date","1 Mo","1.5 Month","10 Yr","2 Yr","30 Yr"\r\n'
            b"12/14/2026,4.1,4.15,4.860,4.720,N/A\r\n"
            b"12/11/2026,,,4.88,,4.92\r\n"
            b"12/10/2026,4.1,,4.77,0,4.90\r\n")

with patch("composite.rates.yield_store.today", return_value=dt.date.fromisoformat(mon)), \
        patch.object(C, "_download", return_value=csv_2026) as download, \
        patch.object(C, "api", side_effect=AssertionError), patch.object(C, "_fred_any", side_effect=AssertionError):
    two = load(2, "2026-12-10", mon)
    ten = load(10, fri, mon)
    check(two.rows == (Observation("2026-12-10", 0), Observation(mon, 4.72)), "missing cells remain gaps, zero survives")
    check(ten.rows == (Observation(fri, 4.88), Observation(mon, 4.86)), "percent by header, in session order")
    check(round(100 * (ten.rows[-1].yield_pct - two.rows[-1].yield_pct), 1) == 14.0, "Dec 14 10Y minus 2Y in bp")
    check(treasury_curve(2026)[mon] == [(1 / 12, 4.1), (1.5 / 12, 4.15), (2, 4.72), (10, 4.86)],
          "annual snapshot includes bills and whole years by maturity")
    check(download.call_count == 1 and download.call_args.args[0].endswith(
        "daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv"),
        "one annual CSV shared across tenors")
    check(load(30, fri, mon).as_of == fri, "do not substitute another close for a missing tenor")
    check(load(2, fri, fri).rows == (), "missing single session stays blank")
    with patch.dict(C._cache, {}, clear=True):
        check(load(10, fri, mon, "treasury").rows == ten.rows and download.call_count == 1, "cold Treasury partition")

with patch.object(C, "_download", return_value=b"Date,2 Yr,10 Yr\n01/02/1990,7.87,7.94\n") as download, \
        patch.object(C, "api", return_value=[{"date": "1989-12-29", "year_10": 0.0788},
                                            {"date": "1990-01-02", "year_10": 0.09}]) as api:
    history = load(10, "1989-12-29", "1990-01-02")
    check(history.rows == (Observation("1989-12-29", 7.88), Observation("1990-01-02", 7.94)), "Treasury wins boundary")
    check([(p.key.source, p.rows[0].date, p.as_of) for p in history.segments] ==
          [("fed", "1989-12-29", "1989-12-29"), ("treasury", "1990-01-02", "1990-01-02")], "explicit source ranges")
    check("H.15" in history.sources[0]["detail"] and "1989-12-29" in history.sources[0]["detail"]
          and "1990-01-02" in history.sources[1]["detail"], "date-labeled source handoff")
    check(download.call_count == 1 and api.call_count == 1, "do not request Treasury before 1990")
    check(api.call_args.args == (C.V5, "fixedincome/government/treasury_rates") and
          api.call_args.kwargs["provider"] == "federal_reserve", "V5 H.15 route")

with patch.object(C, "_download", side_effect=unavailable), \
        patch.object(C, "api", return_value=[{"date": "2025-12-11", "year_10": 0.0488}]), \
        patch.object(C, "_fred_any", side_effect=AssertionError):
    result = C._collect(lambda: load(10, "2025-12-01", "2025-12-31"))
    check(result.fallbacks and result.value.rows == (Observation("2025-12-11", 4.88),), "H.15 decimal scaled once")
    check(result.value.segments[0].key.source == "fed", "outage source disclosed")

with patch.object(C, "_download", side_effect=AssertionError), patch.object(C, "api", side_effect=unavailable) as fed, \
        patch.object(C, "fetch", return_value="<html>unknown format</html>"), \
        patch.object(C, "_fred", side_effect=C.CompositeError("Missing credential")), \
        patch.object(C, "_fred_csv", return_value=[["1962-01-02", 4.06], ["1963-01-02", 3.82]]) as public:
    check(load(2, "1962-01-01", "1975-12-31").rows == () and not fed.called, "no synthetic pre-1976 2Y")
    result = C._collect(lambda: load(10, "1961-12-01", "1963-01-02"))
    check(result.value.rows == (Observation("1962-01-02", 4.06), Observation("1963-01-02", 3.82)), "DGS10 already pct")
    check(public.call_count == fed.call_count == 1 and public.call_args.args == ("DGS10", "1962-01-01"),
          "batch pre-1990 fallback across partitions")
    check(any("public download" in n for n in result.fallbacks) and not result.short, "keyless notes survive")
    public.return_value = [["1976-06-01", 7.26], ["1977-01-03", 5.1]]
    two = load(2, "1975-01-01", "1976-12-31")
    check(public.call_args.args == ("DGS2", "1976-01-01") and two.rows == (Observation("1976-06-01", 7.26),),
          "DGS2 starts at genuine observations")
    check(two.segments[0].key.source == "fred", "FRED segment labeled")

with patch.object(C, "_download", return_value=b"<html>maintenance</html>"), \
        patch.object(C, "api", return_value=[]), \
        patch.object(C, "_fred_any", return_value=({"DGS10": [["2001-01-02", 4.92]]}, {})):
    check(load(10, "2001-01-01", "2001-01-31").rows == (Observation("2001-01-02", 4.92),),
          "schema drift and empty H.15 reach FRED")

# FRED publishes initial rows in a table and the remainder in a separate text block.
table = """<td>DGS5</td><td>Daily</td><td>Percent</td><td>1962-01-02 to 1962-01-04</td>
    <th scope="row" class="pe-5">1962-01-02</th><td class="pe-5"> 4.00</td>
    <div id="extra-rows">
        #1962-01-03|    .
        #1962-01-04| 4.02
    </div>"""
with patch.object(C, "api", side_effect=unavailable), patch.object(C, "fetch", return_value=table) as get, \
        patch.object(C, "_fred_any", side_effect=AssertionError):
    five = load(5, "1962-01-01", "1962-01-05")
    check(five.rows == (Observation("1962-01-02", 4), Observation("1962-01-04", 4.02)), "both FRED table blocks")
    check(get.call_args.args[0].endswith("/data/DGS5.txt") and five.segments[0].key.source == "fred", "keyless archive")

with patch("composite.rates.yield_store.today", return_value=dt.date.fromisoformat(mon)), \
        patch.object(C, "_download", side_effect=unavailable), patch.object(C, "_fred_any", side_effect=unavailable), \
        patch.object(C, "api", side_effect=unavailable), patch.dict(C._neg, {}):
    token = REFRESH_SINCE.set(1)
    try:
        stale = load(10, fri, mon)
        check(stale.stale and stale.rows == ten.rows and stale.saved_at == ten.saved_at, "all routes down retain age")
    finally:
        REFRESH_SINCE.reset(token)

with patch("composite.rates.yield_store.today", return_value=dt.date.fromisoformat(mon)), \
        patch.object(C, "_download", return_value=csv_2026.replace(b"4.860", b"4.870")):
    token = REFRESH_SINCE.set(2)
    try:
        recovered = load(10, fri, mon)
        check(not recovered.stale and recovered.rows[-1].yield_pct == 4.87, "forced recovery refreshes the annual CSV")
    finally:
        REFRESH_SINCE.reset(token)

with patch.dict(C._neg, {}, clear=True), \
        patch.object(C, "_download", side_effect=[b"Date,5 Yr\n12/29/2000,5.1\n", b"Date,5 Yr\n01/02/2001,5.2\n"]):
    key = YieldKey("treasury", "par", "US", 5)
    check(tuple(daily(key, "2000-12-29", "2001-01-02")) ==
          (Observation("2000-12-29", 5.1), Observation("2001-01-02", 5.2)), "direct loader spans both years")

with patch.object(C, "api", return_value=[{"date": "1976-06-01", "year_2": 0.0726}]), \
        patch("composite.rates.treasury.fred_treasury_rates", side_effect=unavailable) as fred:
    for lo, hi in (("1976-01-01", "1976-05-31"), ("1976-07-04", "1976-07-04")):
        check(load(2, lo, hi).rows == () and not fred.called, "healthy H.15 gap needs no FRED fallback")

with patch("composite.rates.yield_store.today", return_value=dt.date.fromisoformat(mon)), \
        patch.object(C, "_download", side_effect=unavailable), patch.object(C, "api", side_effect=unavailable), \
        patch("composite.rates.treasury.fred_treasury_rates", side_effect=unavailable), \
        patch.dict(C._cache, {}, clear=True), patch.dict(C._neg, {}):
    token = REFRESH_SINCE.set(3)
    try:
        empty = C._collect(lambda: load(10, "2026-12-12", "2026-12-13"))
        check(empty.value.stale and not empty.value.rows and empty.stale == [empty.value.saved_at],
              "stale partition outside visible sessions still dates the answer")
    finally:
        REFRESH_SINCE.reset(token)

with patch.object(C, "api", return_value=[{"date": "1986-01-02", "year_5": 0.091}]), \
        patch("composite.rates.treasury.fred_treasury_rates", return_value=[("1985-01-02", 10.5)]) as fred:
    history = load(5, "1985-01-01", "1986-01-02")
    check(history.rows == (Observation("1985-01-02", 10.5), Observation("1986-01-02", 9.1))
          and fred.call_count == 1, "H.15 batch missing an entire year uses FRED for that partition only")

done("Treasury")
