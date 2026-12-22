"""Butterflies, roll-down and carry (terminal/composite/rates/curve_analytics.py), offline: yields of real sessions typed in,
figures worked out by hand."""

import datetime as dt
import math
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as c
import xwidgets
from composite.rates import bundesbank, yield_store
from composite.rates import curve_analytics as CA
from composite.rates.sovereign import Observation, YieldKey, YieldSeries
from dashboards import layouts

TODAY = "2026-12-22"
# 21 December 2026 (UK the 17th, Canada the 18th), as published
LAST = {"US": ("2026-12-21", {1: 4.76, 2: 4.86, 3: 4.86, 5: 4.86, 7: 4.93, 10: 5.02, 20: 5.44, 30: 5.41}),
        "DE": ("2026-12-21", {1: 3.01, 2: 3.04, 4: 3.00, 5: 3.01, 9: 3.22, 10: 3.28, 29: 3.76, 30: 3.76}),
        "UK": ("2026-12-17", {1: 4.292686, 2: 4.482757, 4: 4.5986, 5: 4.65061, 9: 4.9560, 10: 5.040204, 29: 5.6620, 30: 5.64798}),
        "CA": ("2026-12-18", {2: 3.25, 3: 3.32, 5: 3.39, 7: 3.49, 10: 3.69, 30: 4.13}),
        "JP": ("2026-12-21", {1: 1.76, 2: 1.871, 4: 2.056, 5: 2.149, 9: 2.602, 10: 2.744, 25: 3.969, 30: 3.977})}


def near(a, b, tol=5e-4):
    return a is not None and abs(a - b) <= tol


# ================================================================ by hand
check(near(CA.fly_bp(4.86, 4.86, 5.02), -16) and near(CA.fly_bp(1.871, 2.744, 3.977), -36), "2 x middle - short - long, basis points")
us, de, uk, ca, jp = (LAST[k][1] for k in ("US", "DE", "UK", "CA", "JP"))
yrs = {k: CA.CURVES[k].years for k in CA.CURVES}
check(near(CA.roll_bp(us, yrs["US"], 10, 1), 3.0), "9Y between 7Y and 10Y: 4.93 + 2/3 x 0.09 = 4.99, so 5.02 - 4.99 = 3 bp")
check(near(CA.roll_bp(us, yrs["US"], 30, 1), -0.3) and near(CA.roll_bp(de, yrs["DE"], 10, 1), 6.0) and near(CA.roll_bp(jp, yrs["JP"], 10, 0.25), 3.55), "30Y towards 20Y; a published 9Y as it is; 9.75Y")
check(CA.roll_bp(de, yrs["DE"], 30, 1) == 0 and near(CA.roll_bp(uk, yrs["UK"], 30, 1), -1.402) and near(CA.roll_bp(uk, yrs["UK"], 5, 1), 5.201), "a maturity the publisher gives (4Y, 9Y, 29Y) is never replaced by a line")
check(CA.roll_bp(ca, yrs["CA"], 2, 1) is None and near(CA.roll_bp(ca, yrs["CA"], 5, 1), 3.5), "Canada has nothing below 2Y; 5Y between 3Y and 5Y")
check(CA.roll_bp({5: 3.01, 2: 3.04}, yrs["DE"], 5, 1) is None and CA.neighbours(yrs["DE"], 24) == (10, 29, 14 / 19), "a published maturity that is missing is not bridged by the next one")
# semiannual par bond, 9 years left at 5.02%: (1 - 1.0251^-18) / 0.0502 = 7.1705; 26 bp / 7.1705 = 3.626
check(near(CA.duration("par", 9, 5.02), 7.1705) and near(CA.carry_bp(us, 10, 1, "par"), 3.626, 2e-3), "carry at 10Y over the 1Y yield")
check(CA.duration("par", 9, 0) == 9 and near(CA.duration("par", 1, -0.5), 1.00376, 1e-5) and CA.duration("zero", 9, 5) == 9, "durations")
# annual compounding, 10Y at 3.28% funded at 3.01%: (1.0328^10 / 1.0301)^(1/9) - 1 = 3.3100%, 3 bp over 3.28%
check(near(CA.carry_bp(de, 10, 1, "zero"), 3.0, 1e-9) and near(((1.0328 ** 10 / 1.0301) ** (1 / 9) - 1.0328) * 1e4, 3.0, 5e-3), "German carry is the forward premium, not that times 1.0328")
check(near(CA.carry_bp(uk, 10, 1, "zero"), 8.3058) and CA.carry_bp(ca, 10, 1, "par") is None, "UK: 74.75 bp / 9; Canada has no 1Y")
# zero-coupon, continuous: roll-down + carry = one-year forward 9Y rate - today's 9Y rate
check(near(CA.roll_bp(uk, yrs["UK"], 10, 1) + CA.carry_bp(uk, 10, 1, "zero"), ((10 * uk[10] - uk[1]) / 9 - uk[9]) * 100, 1e-9), "their sum is the forward premium")

# 260 weekdays alternating +1 and -1, then 3: mean 3/261, sum of squares 269 - 9/261, over 260; z = 2.98851 / 1.01710 = 2.9383
days = [d.isoformat() for i in range(800) if (d := dt.date(2024, 10, 13) + dt.timedelta(days=i)).weekday() < 5 and d <= dt.date(2026, 12, 21)]
wave = [[d, 1.0 if i % 2 else -1.0] for i, d in enumerate(days)]
wave[-1][1] = 3.0
mean, sd = CA.rolling(wave, "1Y")[-1]
check(near(mean, 3 / 261, 1e-9) and near(sd, math.sqrt((269 - 9 / 261) / 260), 1e-9) and near(CA.zscore(3.0, (mean, sd)), 2.9383, 1e-4), f"one-year z-score, the latest day included ({mean}, {sd})")
full = [i for i, s in enumerate(CA.rolling(wave, "1Y")) if s]
check(days[full[0]] == "2025-10-07" and CA.rolling(wave, "3Y")[-1] is None, "no z-score before a year of figures (up to a week short), none over three")
check(CA.rolling(wave[:400] + wave[500:], "1Y")[-1] is None and CA.rolling([], "1Y") == [] and CA.zscore(5, CA.rolling([[d, 5.1] for d in days], "1Y")[-1]) is None, "a hole; nothing; a figure that never moves")
check(CA.change(wave, "1W") == 3.0 - wave[-6][1] and CA.change([["2026-11-01", 1.0], ["2026-12-21", 2.0]], "1W") is None, "changes by calendar, not over a hole")


# ================================================================ the views
def history(cc, n, start):
    """Three years and more in which every yield sways by 1 bp a day, ending on the published figures."""
    end, at = LAST[cc]
    end = STOP.get((cc, n), end)
    src = {"US": "treasury", "DE": "bbsis", "UK": "boe", "CA": "boc", "JP": "mof"}[cc]
    rows = [Observation(d, round(at[n] + (0 if d == end else 0.01 * (i % 2) * (n % 7)), 6)) for i, d in enumerate(ALL) if start <= d <= end]
    return YieldSeries(YieldKey(src, CA.CURVES[cc].convention, cc, n), tuple(rows))


STOP = {}
ALL = [d.isoformat() for i in range(1500) if (d := dt.date(2022, 12, 1) + dt.timedelta(days=i)).weekday() < 5]


def ask(view, broken=None, **params):
    c.reset_runtime_caches()

    def series(cc, n, start, end):
        if e := (broken or {}).get((cc, n)) or (broken or {}).get(cc):
            raise e
        return [history(cc, n, start)]
    with patch.object(CA, "_series", side_effect=series):
        return c.dispatch(view, dict(params, today=params.get("today", TODAY)))


out = ask("curve_butterflies")
check_as_of("curve_butterflies", out, "2026-12-21", "five curves")
by = {(r["country"], r["structure"]): r for r in out["results"]}
a = by["United States", "2s5s10s"]
check(len(by) == 10 and a["fly_bp"] == -16.0 and a["basis"] == "Par yields" and [a["short_pct"], a["belly_pct"], a["long_pct"]] == [4.86, 4.86, 5.02], f"U.S. row ({a})")
check({k[0]: r["fly_bp"] for k, r in by.items() if k[1] == "2s10s30s"} == {"United States": -23.0, "Germany": -24.0, "United Kingdom": -5.0, "Canada": 0.0, "Japan": -36.0}, "2s10s30s")
check(by["United Kingdom", "2s5s10s"]["date"] == "2026-12-17" and all(isinstance(r["z_3y"], float) for r in by.values()), "each row says its own session")
check([s["name"] for s in out["sources"]] == ["US Treasury", "Bundesbank", "Bank of England", "Bank of Canada", "Japan MoF"] and out["status"] == "ok", "sources")

out = ask("curve_carry")
check_as_of("curve_carry", out, "2026-12-21", "five curves")
by = {(r["country"], r["maturity"]): r for r in out["results"]}
a, g, k = by["United States", "10Y"], by["Germany", "10Y"], by["Canada", "10Y"]
check((a["roll_12m_bp"], a["carry_12m_bp"], a["total_12m_bp"]) == (3.0, 3.6, 6.6), f"U.S. 10Y ({a})")
check((g["roll_12m_bp"], g["carry_12m_bp"], g["total_12m_bp"]) == (6.0, 3.0, 9.0) and g["yield_pct"] == 3.28, f"Germany: 27 bp / 9 ({g})")
check(k["roll_12m_bp"] == 6.7 and k.get("carry_12m_bp") is None and k.get("total_12m_bp") is None and by["Canada", "2Y"].get("roll_12m_bp") is None and by["Canada", "2Y"]["yield_pct"] == 3.25
      and any("start at 2 years" in n for n in out["notes"]), "Canada: said, not filled from another curve")
check(near(by["Japan", "30Y"]["roll_12m_bp"], 0.2, 0.05) and isinstance(by["Japan", "30Y"]["roll_z_3y"], float), "Japan 30Y: 0.8 bp over five years, a fifth of it")

slow = c.CompositeError("slow", kind="timeout")
out = ask("curve_butterflies", {("DE", 5): slow, "JP": slow}, today="2026-12-21")
check_as_of("curve_butterflies", out, "2026-12-21", "without Japan")
by = {(r["country"], r["structure"]): r for r in out["results"]}
check(out["status"] == "partial" and "fly_bp" not in by["Germany", "2s5s10s"] and by["Germany", "2s10s30s"]["fly_bp"] == -24.0 and "fly_bp" not in by["Japan", "2s10s30s"], "a missing maturity blanks its own figures")
out = ask("curve_carry", {"US": slow, "DE": slow, "JP": slow})
check_as_of("curve_carry", out, "2026-12-18", "Canada is the newest")
out = ask("curve_carry", today="2027-01-20")
check(any(n.startswith("Older data than usual: United States (2026-12-21)") for n in out["notes"]), "a feed that stopped is named")
STOP["CA", 30] = "2026-08-31"
out = ask("curve_butterflies")
check_as_of("curve_butterflies", out, "2026-12-21", "Canada's long benchmark stopped")
check(any(n == "Older data than usual: Canada 2s10s30s (2026-08-31)." for n in out["notes"]), f"the row that is behind is named, its country's others are not ({out['notes']})")
STOP.clear()
busy = c.CompositeError("slow down", kind="rate_limited", retry_after=30)
try:
    ask("curve_rv_history", {("CA", 5): busy}, country="canada")
    check(False, "a leg is missing")
except c.CompositeError as e:
    check(e.kind == "rate_limited" and e.retry_after == 30, "one figure without a leg: the leg's own failure")
for view in ("curve_butterflies", "curve_carry", "curve_rv_history"):
    try:
        ask(view, dict.fromkeys(CA.CURVES, slow))
        check(False, "nothing answered")
    except c.CompositeError as e:
        check(e.kind == "timeout", f"{view}: the source's own failure")

out = ask("curve_rv_history", country="germany", measure="roll_10y", range="1Y")
check_as_of("curve_rv_history", out, "2026-12-21", "Germany")
s = out["summary"]
line = next(t for t in out["data"] if t["name"].startswith("10Y roll-down"))
check(s["latest_bp"] == 6.0 and s["basis"] == "Zero-coupon (Svensson)" and line["x"][0] >= "2025-12-22" and line["y"][-1] == 6.0 and near(s["z_1y"], (6.0 - s["average_1y_bp"]) / s["stdev_1y_bp"], 0.02), f"one year shown, z from the year before each day ({s})")
check([t.get("yaxis") for t in out["data"]].count("y2") == 1 and all(v is not None for v in out["data"][-1]["y"]) and out["controls"]["range"] == "1Y", "z-score below, complete from the first day shown")
out = ask("curve_rv_history", country="ca", measure="fly_2s10s30s")
check_as_of("curve_rv_history", out, "2026-12-18", "Canada")
check(out["summary"]["latest_bp"] == 0.0 and out["controls"]["range"] == "3Y" and any("single bonds" in n for n in out["notes"]), "Canada's benchmarks")
check(CA.needed("US", "roll_10y") == (7, 10) and CA.needed("DE", "roll_30y") == (29, 30) and CA.needed("CA", "roll_2y") == () and CA.needed("UK", "fly_2s5s10s") == (2, 5, 10), "only the maturities a figure needs")
check(CA._gaps(["2002-02-18", "2006-02-09"], [1, 2]) == (["2002-02-18", "2006-02-09", "2006-02-09"], [1, None, 2]), "a line is broken over years without the maturity")
refused("curve_rv_history", {"country": "canada", "measure": "roll_2y"}, "not_covered")
refused("curve_rv_history", {"country": "france"}, "input")
refused("curve_rv_history", {"measure": "slope"}, "input")
refused("curve_rv_history", {"range": "2W"}, "input")

# ================================================================ Germany in one request
NAME = "BBSIS.D.I.ZST.ZI.EUR.S1311.B.A604.R{:02}XX.R.A.A._Z._Z.A"
head = '\ufeff"",' + ",".join(f"{NAME.format(t)},{NAME.format(t)}_FLAGS" for t in (1, 2)) + '\n"",Term structure 1.0,,Term structure 2.0,\nunit,Prozent,,Prozent,\n'
body = (head + "2026-12-18,3.01,,3.04,\n2026-12-19,.,No value available,.,No value available\n2026-12-21,3.02,,.,\n").encode()
with patch.object(c, "_download", return_value=body) as got:
    spots = bundesbank.spots((1, 2), "2026-12-18", "2026-12-22")
check([(o.date, o.yield_pct) for o in spots[1]] == [("2026-12-18", 3.01), ("2026-12-21", 3.02)] and len(spots[2]) == 1 and ".R01XX+R02XX.R.A.A" in got.call_args.args[0], "each column its own maturity; a dot is no value")
for bad in (head.replace("R02XX", "R03XX") + "2026-12-18,3.01,,3.04,\n", head + "2026-12-01,3.01,,3.04,\n", head + "2026-12-18,x,,3.04,\n"):
    with patch.object(c, "_download", return_value=bad.encode()):
        try:
            bundesbank.spots((1, 2), "2026-12-18", "2026-12-22")
            check(False, "refused")
        except c.CompositeError as e:
            check(e.kind == "upstream", "another maturity, another day or a word is refused")
rows = {n: [Observation(d, 3.0 + n / 100) for d in ("2025-12-30", "2026-12-21")] for n in yrs["DE"]}
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(yield_store, "today", lambda: dt.date(2026, 12, 22)), patch.object(yield_store, "HISTORY", yield_store.YieldStore()), \
        patch.object(bundesbank, "spots", return_value=rows) as one:
    curve = CA.load({"DE": yrs["DE"]}, "2025-12-01", dt.date(2026, 12, 22))["DE"]
check(one.call_count == 1 and sorted(curve.days) == ["2025-12-30", "2026-12-21"] and curve.days["2026-12-21"][10] == 3.1, f"eight maturities and two years, one request ({one.call_count})")

# 25 years and more start in August 2000: nothing is asked before, so what is saved is served when the Bundesbank is down
c.reset_runtime_caches()
rows = {n: [Observation(d, 3.0) for d in ("2000-08-01", "2000-12-29")] for n in yrs["DE"]}
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(yield_store, "today", lambda: dt.date(2026, 12, 22)):
    with patch.object(yield_store, "HISTORY", yield_store.YieldStore()), patch.object(bundesbank, "spots", return_value=rows) as one:
        CA._series("DE", 30, "1999-01-01", "2000-12-31")
        check(one.call_args.args[1] == "2000-08-01", f"from the first session of that maturity ({one.call_args.args[1:]})")
    c.reset_runtime_caches()
    with patch.object(yield_store, "HISTORY", yield_store.YieldStore()), patch.object(bundesbank, "spots", side_effect=slow):
        check(len(CA._series("DE", 30, "1999-01-01", "2000-12-31")[0].rows) == 2, "from disk")
# the U.S. 30-year hole is never asked of anyone
asked = []


def us30(symbol, lo, hi, **_):
    asked.append((symbol, lo, hi))
    return YieldSeries(YieldKey("treasury", "par", "US", int(symbol[8:-1])), tuple(Observation(d, 5.0) for d in ("2002-02-15", "2006-02-09") if lo <= d <= hi))


with patch.object(CA, "load_yield", side_effect=us30):
    got = CA.load({"US": (10, 30)}, "2001-01-01", dt.date(2026, 12, 22))["US"]
    check(sorted(asked) == [("YIELD:US10Y", "2001-01-01", "2026-12-23"), ("YIELD:US30Y", "2001-01-01", "2002-02-15"), ("YIELD:US30Y", "2006-02-09", "2026-12-23")] and
          sorted(d for d, at in got.days.items() if 30 in at) == ["2002-02-15", "2006-02-09"], f"nothing between ({asked})")
    asked.clear()
    CA._series("US", 30, "2004-01-01", "2026-12-23")
    check(asked == [("YIELD:US30Y", "2006-02-09", "2026-12-23")], "a start inside the hole")

# ================================================================ wiring
cards = xwidgets.widgets()
check(all(cards[f"x_{v}"]["endpoint"] == f"/x/{v}" for v in ("curve_butterflies", "curve_carry", "curve_rv_history")), "the cards")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "rates" for t in d["tabs"] if t["name"] == "Global")
check([w["ep"] for r in tab["rows"] for w in r][-3:] == ["x:curve_butterflies", "x:curve_carry", "x:curve_rv_history"], "last on Rates & Curves > Global, so no card id moves")
done("test_curve_analytics")
