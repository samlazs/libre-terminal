"""Offline checks for German current issues and Svensson zero-coupon yields."""

import datetime as dt
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.rates import curve_sources
from composite.rates.sovereign import Observation, bp_change, load_yield
from composite.rates.yield_store import YieldStore


def load(tenor, start, end, source="official", convention="current issues"):
    return load_yield(f"YIELD:DE{tenor}Y", start, end, source=source, convention=convention, store=YieldStore())


def sample(series, rows):
    return (f'"",{series},{series}_FLAGS\r\n"",Daily yield,\r\nDecimals,2,\r\n'
            f'last update,2026-12-14 12:30:00,\r\n{rows}').encode("utf-8-sig")


issues = {
    2: ("BBSSY.D.REN.EUR.A610.000000WT0202.A", "2014-01-02"),
    5: ("BBSSY.D.REN.EUR.A620.000000WT0505.A", "2006-09-27"),
    10: ("BBSSY.D.REN.EUR.A630.000000WT1010.A", "2001-10-01"),
    30: ("BBSSY.D.REN.EUR.A640.000000WT3030.A", "1993-12-31"),
}
zero = "BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R{:02}XX.R.A.A._Z._Z.A"
base = "https://api.statistiken.bundesbank.de/rest/data/"
for tenor, (series, first) in issues.items():
    before = (dt.date.fromisoformat(first) - dt.timedelta(days=1)).isoformat()
    with patch.object(C, "_download", return_value=sample(series, f"{first},2.00,\n")) as get:
        check(not load(tenor, "1990-01-01", before).rows and not get.called, f"{tenor}Y respects launch")
        data = load(tenor, before, first)
        check(data.rows == (Observation(first, 2),) and data.key.source == "bbssy", f"{tenor}Y first close")
        expected = base + series.replace(".", "/", 1) + "?format=csv&lang=en"
        check(get.call_count == 1 and get.call_args.args[0] ==
              f"{expected}&startPeriod={first}&endPeriod={first[:4]}-12-31", f"{tenor}Y bounded annual request")

for tenor, first in ((2, "1997-08-07"), (10, "1997-08-07"), (25, "2000-08-01"), (30, "2000-08-01")):
    with patch.object(C, "_download", return_value=sample(zero.format(tenor), f"{first},3.90,\n")) as get:
        data = load(tenor, "1996-01-01", first, "bbsis", "zero-coupon")
        check(data.as_of == first and get.call_count == 1 and f"startPeriod={first}&" in get.call_args.args[0],
              f"{tenor}Y Svensson coverage")

day = "2026-12-14"
with patch("composite.rates.yield_store.today", return_value=dt.date.fromisoformat(day)), \
        patch.object(C, "_curve_store", side_effect=AssertionError), patch.object(C, "_download") as get:
    for tenor, benchmark, spot in ((10, 3.120, 3.180), (2, 2.970, 2.980)):
        get.side_effect = [sample(issues[tenor][0], f"{day},{benchmark},\n"),
                           sample(zero.format(tenor), f"{day},{spot},\n")]
        current = load(tenor, day, day)
        fitted = load(tenor, day, day, "bbsis", "zero-coupon")
        check(current.rows == (Observation(day, benchmark),) and current.key.convention == "current issues",
              f"{tenor}Y current issue in percent")
        check(fitted.rows == (Observation(day, spot),) and fitted.key.convention == "zero-coupon",
              f"{tenor}Y zero in percent")
        check(get.call_args.args[0] == base + zero.format(tenor).replace(".", "/", 1)
              + f"?format=csv&lang=en&startPeriod=2026-01-01&endPeriod={day}", "exact Svensson series and tail")
        check(load(tenor, day, day, "bbssy") == current and load(tenor, day, day, "bbsis", "zero-coupon") == fitted,
              "distinct cold cache records")

    get.side_effect = [sample(issues[5][0], f"{day},.,No value available\n"),
                       sample(issues[30][0], f"{day},3.4,\n")]
    check(curve_sources.buba_current_issues(day, day) == {day: [(2, 2.97), (10, 3.12), (30, 3.4)]},
          "benchmark snapshot omits absent tenor and keeps Svensson separate")

with patch.object(C, "_download", return_value=sample(issues[10][0],
        "2020-05-04,-0.50,\n2020-05-05,.,No value available\n2020-05-06,,1\n2020-05-07,-0.42,\n2020-05-08,0,\n")):
    data = load(10, "2020-05-04", "2020-05-08")
    check([r.yield_pct for r in data.rows] == [-0.5, -0.42, 0], "missing cells skipped, zero preserved")
    check(bp_change(data, "2020-05-04", "2020-05-07") == 8.0, "negative DE10Y move in bp")

with patch.object(C, "_download", return_value=sample(zero.format(10), "2019-01-02,3.18,\n")) as get:
    try:
        load(10, "2019-01-02", "2019-01-02")
    except C.CompositeError as exc:
        check(exc.kind == "upstream" and get.call_count == 1, "wrong series rejected without substitution")
    else:
        check(False, "Svensson cannot populate a BBSSY partition")

done("Bundesbank")
