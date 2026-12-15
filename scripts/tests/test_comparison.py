"""Offline acceptance cases for typed arithmetic and independently dated overlays."""

from dataclasses import replace
from unittest.mock import patch

from _common import check, done

import composite as C
from composite.core.comparison import Observation, as_percent, compare, funding_apr

fri, mon = "2026-12-11", "2026-12-14"
us = Observation(4.25, "yield_pct", mon)
de = Observation(4.00, "yield_pct", fri)
check(compare(us, de, "spread")["value"] is None, "no analytical carry-forward")
check(compare(us, de, "spread", "indicative") == {
    "value": 25, "status": "indicative", "inputDates": [mon, fri], "reason": "Different observation dates", "unit": "bp"
}, "Friday to Monday: 72 hours and one weekday, both dates explicit")
for first, second in (("2026-12-10", mon), ("2026-12-09", fri)):
    point = compare(replace(us, date=first), replace(de, date=second), "spread", "indicative")
    check(point["status"] == "unavailable", "over 72 hours or two missed weekdays")
for invalid in (None, float("nan"), float("inf"), True):
    check(compare(us, replace(us, value=invalid), "spread")["value"] is None, "invalid leg")
check(compare(us, replace(us, unit="fraction"), "spread")["value"] is None, "incompatible rate units")

series = {"DGS10": [(fri, 4.10), (mon, 4.25)], "IRLTLT01DEM156N": [(fri, 4.00)]}
with patch.object(C, "_fred_points", side_effect=lambda sid, start: series[sid]):
    params = dict(symbol="FRED:DGS10", compare="FRED:IRLTLT01DEM156N", period="MAX", studies="")
    spread = C.dispatch("chart", dict(params, view="spread"))
    check(spread["as_of"] == fri and spread["data"][0]["x"] == [fri] and spread["data"][0]["y"] == [10]
          and spread["layout"]["yaxis"]["ticksuffix"] == " bp", "last common date and basis points")
    ind = C.dispatch("chart", dict(params, view="indicative"))
    note = ind["layout"]["annotations"][0]["text"]
    check(ind["data"] == spread["data"] and ind["results"] == spread["results"] and ind["as_of"] == fri
          and "Indicative +25 bp" in note and fri in note and mon in note, "dated indicative quote never enters the series or table")
    ratio = C.dispatch("chart", dict(params, view="ratio"))
    check(ratio["data"][0]["x"] == [fri] and ratio["data"][0]["y"] == [1.025], "ratio on common dates only")
    overlay = C.dispatch("chart", dict(params, view="price"))
    check(overlay["as_of"] == mon and [t["x"] for t in overlay["data"]] == [[fri, mon], [fri]], "overlay keeps both native calendars")
    series["IRLTLT01DEM156N"] = [("2026-12-10", 4.00)]
    try:
        C.chart(**params, view="spread")
        check(False, "disjoint series")
    except C.CompositeError as e:
        check("in common" in str(e), "no manufactured spread")

with patch.object(C, "_ohlc", return_value=[[fri, 1, 1, 1, 1, 1]]), \
        patch.object(C, "_meta", return_value={"ABC": {"currency": "USD"}, "ABC.TO": {"currency": "CAD"},
                                               "^GSPC": {"currency": "USD"}, "^N225": {"currency": "JPY"}}):
    for a, b, label in (("ABC", "ABC.TO", "mixed quote currencies"),
                        ("^GSPC", "^N225", "mixed index currencies"),
                        ("^GSPC", "^VIX", "equity index vs vol index")):
        try:
            C.chart(a, b, view="spread")
            check(False, label)
        except C.CompositeError as e:
            check(e.kind == "input" and "currencies" in str(e), "refuse " + label)

pair = Observation(153, "fx", mon, series="USD/JPY")
base = replace(pair, value=150, date=fri)
check(round(compare(pair, base, "change")["value"], 4) == 2, "USD/JPY quoted move")
check(round(compare(pair, base, "reciprocal")["value"], 4) == -1.9608, "yen reciprocal")
check(as_percent(0.25, "fraction") == as_percent(25, "percent") == 25 and as_percent(0.25, "") is None, "IV source units")
check(as_percent(0.25, "percent") == 0.25 and as_percent(25, "fraction") == 2500, "no IV magnitude guess")
check(round(funding_apr(0.01, "percent", 8), 2) == 10.95 and round(funding_apr(0.0001, "fraction", 1), 2) == 87.60,
      "venue-specific annualisation")
check(funding_apr(0.01, "percent", None) is None, "missing cadence")

for issuer, currency in (("AAPL", "USD"), ("MSFT", "USD"), ("ADR", "EUR")):
    n = Observation(200, "million", mon, currency, "LTM", issuer)
    d = replace(n, value=10, period="TTM")
    check(compare(n, d, "multiple")["value"] == 20, "trailing, per-issuer parity: " + issuer)
    check(compare(n, replace(d, period="FY"), "multiple")["value"] is None, "different fiscal bases suppressed")
check(compare(n, replace(d, currency="USD"), "multiple")["value"] is None, "no USD/EUR ADR multiple")

feb = Observation(75, "USD/bbl", mon, "USD", "2027-02", "CL")
mar = replace(feb, value=73, period="2027-03")
check(compare(feb, mar, "calendar_spread")["value"] == 2, "February less March")
check(compare(feb, replace(mar, value=None), "calendar_spread")["value"] is None, "missing delivery leg")
check(compare(feb, replace(mar, period=""), "calendar_spread")["value"] is None, "unknown delivery")
crude = Observation(444 - 450, "mb", mon, period="W50", series="commercial_crude_ex_spr")
seasonal = replace(crude, value=-2)
check(compare(crude, seasonal, "seasonal")["value"] == -4, "ex-SPR draw versus seasonal")
check(compare(crude, replace(seasonal, series="total_crude"), "seasonal")["value"] is None, "different coverage suppressed")

done("test_comparison")
