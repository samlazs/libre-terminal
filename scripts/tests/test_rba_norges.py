"""Offline RBA F2 and Norges Bank generic and zero-coupon daily yields."""

import datetime as dt
from unittest.mock import patch

from _common import check, done, make_tmp_dir

import composite as C
from composite.core.cache import REFRESH_SINCE
from composite.rates import yield_store
from composite.rates.sovereign import Observation, YieldKey, bp_change, load_yield

RBA = "https://www.rba.gov.au/statistics/tables/csv/f2-data.csv"
NO = "https://data.norges-bank.no/api/data/"
# 2/3/5Y start later than 10Y, holidays are bare dates, and trailing cells can be absent. FCMYGBAGID is index-linked.
f2 = """F2 CAPITAL MARKET YIELDS – GOVERNMENT BONDS
Title,Australian Government 2 year bond,3 year,5 year,10 year,Indexed Bond
Units,Per cent per annum,Per cent per annum,Per cent per annum,Per cent per annum,Per cent per annum

Publication date,18-Dec-2026,18-Dec-2026,18-Dec-2026,18-Dec-2026,18-Dec-2026
Series ID,FCMYGBAG2D,FCMYGBAG3D,FCMYGBAG5D,FCMYGBAG10D,FCMYGBAGID
20-May-2013,,,,3.229
05-Aug-2013
02-Sep-2013,2.594,2.800,3.258,3.956,1.5
24-Aug-2021,-0.013,0.133,0.550,1.128
15-Dec-2026,4.480,4.350,4.360,4.700,2.55
16-Dec-2026,4.465,4.326,4.340,4.668,2.541

""".encode("utf-8-sig")


def norges(tenor, rows, generic=True):
    kind = ("INSTRUMENT_TYPE;Instrument Type;", "GBON;Government bonds;") if generic else ("", "")
    head = f"FREQ;Frequency;TENOR;Tenor;{kind[0]}DECIMALS;TIME_PERIOD;OBS_VALUE\n"
    return (head + "".join(f"B;Business;{tenor}Y;{tenor} years;{kind[1]}3;{d};{v}\n" for d, v in rows)).encode()


GENERIC, ZERO = NO + "GOVT_GENERIC_RATES/B.10Y.GBON", NO + "GOVT_ZEROCOUPON/B.10Y"
files = {
    RBA: f2,
    GENERIC: norges(10, [("2019-01-02", 1.665), ("2020-05-08", ""), ("2026-12-17", 4.17), ("2026-12-18", 4.229)]),
    ZERO: norges(10, [("2015-01-02", 1.7), ("2026-12-18", 4.125)], False),
    NO + "GOVT_ZEROCOUPON/B.2Y": norges(2, [("2015-01-02", 0.893), ("2020-05-08", -0.05), ("2026-12-18", 4.489)], False),
}


def load(symbol, convention, start="2000-01-01", end="2026-12-21", source="official"):
    return load_yield("YIELD:" + symbol, start, end, source=source, convention=convention, store=yield_store.YieldStore())


def fails(fn, kind, label):
    try:
        fn()
    except C.CompositeError as exc:
        check(exc.kind == kind, f"{label} ({exc.kind})")
    except ValueError:
        check(kind == "input", label)
    else:
        check(False, label)


with patch.object(yield_store, "today", return_value=dt.date(2026, 12, 21)), \
        patch.object(C, "_download", side_effect=lambda url, *_: files[url.split("?")[0]]) as get:
    check(not load("AU2Y", "benchmark", end="2012-12-31").rows and not load("AU10Y", "benchmark", end="2012-12-31").rows
          and not load("NO10Y", "generic", end="2018-12-31").rows and not get.called, "no download before the first year")
    ten = load("AU10Y", "benchmark")
    check(ten.key == YieldKey("rba", "benchmark", "AU", 10) and ten.key.label == "interpolated benchmark"
          and ten.rows[0] == Observation("2013-05-20", 3.229) and len(ten.rows) == 5, "F2 10Y from May 2013, no holiday row")
    check(ten.as_of == "2026-12-16" and not ten.stale, "publication lag stays visible")
    check(bp_change(ten, "2026-12-15", "2026-12-16") == -3.2, "4.668 - 4.700 = -3.2 bp")
    two = load("AU2Y", "benchmark")
    check([r.yield_pct for r in two.rows] == [2.594, -0.013, 4.48, 4.465], "2Y from September 2013, negative kept")
    check(load("AU3Y", "benchmark").rows[-1].yield_pct == 4.326 and load("AU5Y", "benchmark").rows[-1].yield_pct == 4.34
          and get.call_count == 1, "one F2 download for every tenor")

    generic, zero = load("NO10Y", "generic"), load("NO10Y", "zero-coupon")
    check(generic.key == YieldKey("norges", "generic", "NO", 10) and [r.yield_pct for r in generic.rows]
          == [1.665, 4.17, 4.229] and bp_change(generic, "2026-12-17", "2026-12-18") == 5.9, "generic 10Y, blank skipped")
    check(zero.key == YieldKey("norges", "zero-coupon", "NO", 10) and zero.rows
          == (Observation("2015-01-02", 1.7), Observation("2026-12-18", 4.125)), "zero-coupon kept apart")
    check(all(call.args[0].endswith("?format=csv&locale=en") for call in get.call_args_list[1:]), "CSV request")
    check([r.yield_pct for r in load("NO2Y", "zero-coupon").rows] == [0.893, -0.05, 4.489], "2Y exists as zero-coupon")
    before = get.call_count
    fails(lambda: load("NO2Y", "generic"), "input", "no invented generic 2Y")
    check(load("NO10Y", "generic", "2019-01-01", "2019-12-31", "norges").rows == generic.rows[:1]
          and get.call_count == before, "sealed year shared with official")

    # Every bad answer fails closed: another tenor, cut history, garbled value, empty or non-CSV body.
    url = NO + "GOVT_GENERIC_RATES/B.5Y.GBON"
    row = ("2019-01-02", 1.3)
    for label, body in {
        "wrong tenor": norges(3, [row, ("2026-12-18", 4)]), "late start": norges(5, [("2019-06-03", 1.3), ("2026-12-18", 4)]), "HTML": b"<html></html>",
        "bad value": norges(5, [row, ("2026-12-18", "x")]), "bad date": norges(5, [row, ("18-12-2026", 4), ("2026-12-18", 4)]),
        "no rows": norges(5, []), "zero-coupon layout": norges(5, [row, ("2026-12-18", 4)], False),
        "early end": norges(5, [row, ("2020-06-12", 1.4)]),
        "conflicting day": norges(5, [row, ("2019-01-02", 1.4), ("2026-12-18", 4)]),
    }.items():
        C.reset_runtime_caches()
        files[url] = body
        fails(lambda: load("NO5Y", "generic"), "upstream", "Norges " + label)
    C.reset_runtime_caches()
    files[RBA] = f2.replace(b"FCMYGBAG5D", b"FCMYGBAG7D").replace(b"4.465,4.326", b"4.460,4.326")
    try:
        token = REFRESH_SINCE.set(10 ** 30)
        check(load("AU5Y", "benchmark", "2026-01-01").stale, "missing 5Y keeps the dated last good tail")
        check(load("AU2Y", "benchmark", "2026-01-01").rows[-1] == Observation("2026-12-16", 4.46), "2Y still refreshes")
    finally:
        REFRESH_SINCE.reset(token)

# Early January: the new year has no saved session yet. An outage must not hide the saved years.
C.reset_runtime_caches()
C.CACHE_DIR = make_tmp_dir()
files[RBA] = f2
with patch.object(yield_store, "today", side_effect=lambda: day[0]), \
        patch.object(C, "_download", side_effect=lambda url, *_: files[url.split("?")[0]]) as get:
    day = [dt.date(2026, 12, 21)]
    saved = load("AU10Y", "benchmark", "2026-01-01")
    load("NO10Y", "generic", "2026-01-01")
    C.reset_runtime_caches()
    day[0] = dt.date(2027, 1, 4)
    before = get.call_count
    for _ in range(3):
        load("NO10Y", "generic", "2026-01-01", "2027-01-04")
    check(get.call_count == before + 1, "an empty new year does not download on every read")
    C.reset_runtime_caches()
    get.side_effect = C.CompositeError("down", kind="upstream")
    january = load("AU10Y", "benchmark", "2026-01-01", "2027-01-04")
    check(january.stale and january.rows == saved.rows and january.saved_at == saved.saved_at, "dated copy in January")
    day[0] = dt.date(2027, 1, 22)
    C.reset_runtime_caches()
    fails(lambda: load("AU10Y", "benchmark", "2026-01-01", "2027-01-22"), "upstream", "a missing new year is an outage later")

done("RBA and Norges Bank")
