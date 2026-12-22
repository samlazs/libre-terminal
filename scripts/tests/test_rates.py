"""Monthly OECD rates (audit A3): a series that stopped years ago is never shown as current, the slope never mixes
months, and Global Yields ages monthly rows by their real date. All expected values below are worked out by hand."""

import datetime as dt
import threading
import time

from _common import check, done

import composite as c


def ser(last, *vals):
    """Monthly [[iso, value], ...] ending on the first of `last` (YYYY-MM), oldest first."""
    y, m = map(int, last.split("-"))
    out = []
    for i, v in enumerate(reversed(vals)):
        d = c.minus_months(dt.date(y, m, 1), i)
        out.append([d.isoformat(), v])
    return list(reversed(out))


# country A: all three legs end 2026-10 (the newest month); 10Y: 4.0 in 2025-10 ... 4.3 in 2026-09, 4.5 in 2026-10
long_a = ser("2026-10", *([4.0] + [4.1] * 10 + [4.3, 4.5]))
imm = {"A": ser("2026-10", 2.5, 2.75), "B": ser("2026-10", 16.0, 16.5), "D": ser("2026-10", 4.0), "G": ser("2026-07", 1.25)}
short = {"A": ser("2026-10", 2.9, 3.0), "B": ser("2022-02", 15.0, 16.0), "D": ser("2026-02", 3.9), "E": ser("2026-09", 0.5), "F": ser("2026-08", 2.0),
         "G": ser("2026-06", 1.5)}
long_ = {"A": long_a, "B": ser("2018-06", 7.5, 7.62), "C": ser("2018-06", 9.0), "D": ser("2026-10", 4.4), "E": ser("2026-10", 1.6), "F": ser("2026-10", 3.0)}
check(long_a[0][0] == "2025-10-01" and long_a[-2] == ["2026-09-01", 4.3] and len(long_a) == 13, "fixture: 13 monthly points 2025-10 .. 2026-10")

rows = {r["country"]: r for r in c._rate_rows(imm, short, long_)}
a = rows["A"]
check((a["overnight"], a["m3"], a["y10"], a["as_of"]) == (2.75, 3.0, 4.5, "2026-10"), "A: every leg current, as of 2026-10")
check(a["slope"] == 150, "A: slope 4.5 - 3.0 = 150 bp")
check(a["y10_chg_1m"] == 20 and a["y10_chg_1y"] == 50, "A: 10Y 1M 4.5 - 4.3 = 20 bp, 1Y 4.5 - 4.0 = 50 bp")
check(a["note"] == "", "A: no note")
b = rows["B"]
check(b["y10"] is None and b["m3"] is None and b["overnight"] == 16.5, "B: 10Y of 2018 and 3M of 2022 blanked, overnight of 2026-10 kept")
check("slope" not in b and "y10_chg_1m" not in b and "y10_chg_1y" not in b, "B: no slope and no 10Y changes from a stale 10Y")
check(b["as_of"] == "2026-10", "B: as of the newest shown leg")
check("10Y" in b["note"] and "2018-06" in b["note"] and "3M" in b["note"] and "2022-02" in b["note"], "B: the note names what is not shown and its last month")
check("C" not in rows, "C: only a 2018 10Y -> no row")
d = rows["D"]
check(d["m3"] is None and d["y10"] == 4.4 and d["overnight"] == 4.0 and "slope" not in d and "2026-02" in d["note"],
      "D: 3M of 2026-02 is more than 3 months before 2026-10 -> blank, no slope")
e = rows["E"]
check(e["m3"] == 0.5 and e["y10"] == 1.6 and e["slope"] == 110 and e["as_of"] == "2026-09", "E: 3M 2026-09 and 10Y 2026-10 (30 days apart): slope 110, as of the older")
f = rows["F"]
check(f["m3"] == 2.0 and f["y10"] == 3.0 and "slope" not in f and "slope" in f["note"] and f["as_of"] == "2026-08",
      "F: 3M 2026-08 and 10Y 2026-10 (61 days apart): both shown, no slope, said in the note")
g = rows["G"]
check(g["overnight"] == 1.25 and g["m3"] is None and g["as_of"] == "2026-07", "G: 2026-07 is exactly 3 months before 2026-10 (kept); 2026-06 is not")
check(c._rate_rows({}, {}, {}) == [], "no data -> no rows")

# the view uses the same rule, from OECD or from FRED's copies
saved = c._oecd_latest
try:
    c._cache.clear()
    c._oecd_latest = lambda d: {"immediate": imm, "short": short, "long": long_}[d]
    out = c.rates_by_country(source="oecd")
    got = {r["country"]: r for r in out["results"]}
    check(set(got) == {"A", "B", "D", "E", "F", "G"} and got["B"]["y10"] is None, "rates_by_country: stale legs blanked, empty rows dropped")
    check(out["sources"] and all(s["name"] == "OECD" for s in out["sources"]), "rates_by_country: OECD sources")
finally:
    c._oecd_latest = saved
    c._cache.clear()

# ---- Global Yields: monthly rows are aged by their month, dropped after 400 days, "older data" after 75 days
today = dt.date.today()
three_months = c.minus_months(today, 3).strftime("%Y-%m")
last_month = c.minus_months(today, 1).strftime("%Y-%m")
saved = c.curves, c._policy_series, c.rates_by_country
try:
    c._cache.clear()
    c.curves = lambda keys, dates=None, us_source="auto", benchmarks=False: {}
    c._policy_series = lambda: {}
    c.rates_by_country = lambda **_: {"results": [
        {"country": "Indonesia", "m3": 5.0, "y10": 6.5, "as_of": "2024-12"},
        {"country": "Chile", "m3": 4.8, "y10": 5.5, "as_of": three_months},
        {"country": "Israel", "m3": None, "y10": 4.2, "as_of": last_month},
        {"country": "Russia", "m3": None, "y10": None, "overnight": 16.5, "as_of": last_month}],
        "sources": [c.oecd_source("short"), c.oecd_source("long")]}
    gy = {r["country"]: r for r in c.global_yields()["results"]}
    check("Indonesia" not in gy, "a monthly row from 2024-12 is not shown as current")
    check("Russia" not in gy, "a country without a current 10Y is not listed")
    check(gy["Chile"]["note"].startswith("older data") and gy["Chile"]["as_of"] == three_months, f"a three-month-old monthly row ({three_months}) says older data")
    check("older data" not in gy["Israel"]["note"] and gy["Israel"]["freq"] == "monthly", f"last month's row ({last_month}) is normal for monthly data")
    check("3M = interbank rate" in gy["Chile"]["note"] and "interbank" not in gy["Israel"]["note"], "interbank note only where a 3M is shown")
    check("age" not in gy["Chile"] and "_old_after" not in gy["Chile"], "no internal fields in the answer")
finally:
    c.curves, c._policy_series, c.rates_by_country = saved
    c._cache.clear()

# ---- Global Yields: daily rows against their own calendar, German current issues, dates and CNBC kept apart
from unittest.mock import patch  # noqa: E402

from composite.rates import cnbc, curves, oecd  # noqa: E402
from composite.rates.sovereign import Observation, YieldKey, YieldSeries  # noqa: E402

MON = dt.date(2026, 12, 21)
check(c.sessions_behind("united_states", "2026-12-18", MON) == 1, "Friday to Monday: one session")
check(c.sessions_behind("germany", "2026-04-02", dt.date(2026, 4, 7)) == 1, "Thursday to the Tuesday after Easter: one session")
check(c.sessions_behind("norway", "2026-12-16", MON) == 3 and c.sessions_behind("japan", "2026-12-22", MON) == 0, "Wednesday to Monday: three. A date ahead of here: none")

late = lambda src, country, day, now=MON: curves.is_late(src, country, day, now)  # noqa: E731
check(not late("treasury", "united_states", "2026-12-17") and late("treasury", "united_states", "2026-12-16"), "two sessions behind is usual, three is not")
check(not late("boe", "united_kingdom", "2026-12-17", dt.date(2026, 12, 22)) and not late("boc", "canada", "2026-10-08", dt.date(2026, 10, 13)), "Bank of England on Tuesday, Canada after Thanksgiving")
check(late("chinabond", "china", "2026-12-08") and not late("chinabond", "china", "2026-09-30", dt.date(2026, 10, 9)), "China: nine sessions are late in December, not after the October holiday")

NOW = {"united_states": ("treasury", "2026-12-18", {2: 4.81, 10: 4.98}), "germany": ("bbssy", "2026-12-18", {2: 3.03, 10: 3.2, 30: 3.66}),
       "switzerland": ("snb", "2026-12-16", {10: 0.57}), "spain": ("bde", "2026-12-15", {5: 3.186, 10: 3.661}),
       "france": ("oecd", "2026-11-01", {0.25: 2.3, 10: 4.7}), "norway": ("norges", "2026-09-18", {10: 4.1})}
OLD = {"united_states": ("fed", "2025-12-19", {2: 3.48, 10: 4.16}), "germany": ("buba", "2025-12-19", {2: 2.1, 10: 2.95}), "switzerland": ("snb", "2025-12-19", {10: 0.371})}


def book(countries, dates=None, us_source="auto", benchmarks=False):
    check(benchmarks, "Global Yields asks for Germany's current issues")
    src = NOW if dates is None else OLD if dates[0] == dt.date(2025, 12, 21) else {}
    return {**{k: {src[k][1]: sorted((float(y), v) for y, v in src[k][2].items())} if k in src else {} for k in countries},
            "__src__": {k: src[k][0] if k in src else c.COUNTRIES[k][1] for k in countries}}


def bank(policy="2026-12-15"):
    return {"US": [(policy, 4.125)], "CH": [("2026-12-10", 0.25)]}


monthly = {"results": [{"country": "France", "m3": 2.3, "y10": 4.7, "as_of": "2026-11"}, {"country": "Norway", "m3": 4.4, "y10": 4.3, "as_of": "2026-11"},
                       {"country": "Spain", "m3": 2.3, "y10": 3.9, "as_of": "2026-09", "_m3_month": "2026-11"},
                       {"country": "Germany", "m3": 2.1, "y10": 2.9, "as_of": "2026-08", "_m3_month": "2026-08"}], "sources": [c.oecd_source("long")]}


def world(countries="", source="official", policy="2026-12-15"):
    c.reset_runtime_caches()
    with patch.object(c, "_policy_series", lambda: bank(policy)):
        return c.dispatch("global_yields", {"countries": countries, "source": source})


try:
    with patch.object(c, "curves", book), patch.object(c, "rates_by_country", lambda **_: monthly), patch.object(c, "_today", lambda: MON):
        with patch.object(cnbc, "quote", side_effect=AssertionError("CNBC asked")):
            out = world()
        g = {r["key"]: r for r in out["results"]}
        check(g["united_states"]["slope_2s10s"] == 17 and g["united_states"]["y10_chg_1y"] == 82, "U.S.: 4.98 - 4.81 = 17 bp, 4.98 - 4.16 = 82 bp (H.15 is the same par yield)")
        check(g["germany"]["source"] == "Bundesbank (current issues)" and g["germany"]["slope_2s10s"] == 17 and "y10_chg_1y" not in g["germany"],
              "Germany: 3.20 - 3.03 = 17 bp, and no change against a fitted zero-coupon curve")
        check(g["switzerland"]["y10_chg_1y"] == 19.9 and g["switzerland"]["y2"] is None and "slope_2s10s" not in g["switzerland"], "one tenor: 0.570 - 0.371 = 19.9 bp, no slope")
        check([g[k]["note"] for k in ("united_states", "germany", "switzerland", "spain")] == ["", "older 3M data; 3M = interbank rate, monthly 2026-08", "older data", "3M = interbank rate, monthly 2026-11"],
              "Friday is current on Monday, Wednesday is not. Spain publishes two sessions later")
        check((g["spain"]["m3"], g["spain"]["as_of"], g["spain"]["freq"], "slope_2s10s" in g["spain"]) == (2.3, "2026-12-15", "daily", False) and g["united_states"]["m3"] is None,
              "a daily curve without bills shows OECD's monthly 3M under its own month")
        check((g["france"]["freq"], g["france"]["as_of"], g["france"]["source"]) == ("monthly", "2026-11", "OECD (monthly averages)"), "a failed feed is a labelled monthly row")
        check((g["norway"]["freq"], g["norway"]["y10"]) == ("monthly", 4.3) and g["spain"]["freq"] == "daily", "a feed that stopped in September gives way to November's average")
        check(g["united_states"]["policy_as_of"] == "2026-12-15" and out["yield_as_of"] == "2026-12-18", "yield and policy dates apart")
        out = world("switzerland,italy", policy="2026-12-19")
        check((out["as_of"], out["yield_as_of"]) == ("2026-12-16", "2026-12-16"), "dates after the filter: the U.S. figures no longer count")
        for asked, kind in (("atlantis", "input"), ("italy", "upstream")):
            try:
                world(asked)
                raise AssertionError("an empty board passed for an answer")
            except c.CompositeError as e:
                check(c.kind_of(e) == kind, f"{asked}: {kind}")
        slow = threading.Event()

        def hang(**_):
            slow.wait(5)
            raise c.CompositeError("OECD timed out", kind="timeout")

        def past_first(countries, dates=None, us_source="auto", benchmarks=False):
            if dates and dates[0] == dt.date(2025, 12, 21):
                slow.set()          # the monthly rates answer only after the last of the curves was asked for
            return book(countries, dates, us_source, benchmarks)
        c.reset_runtime_caches()
        with patch.object(c, "rates_by_country", hang), patch.object(c, "curves", past_first), patch.object(c, "_policy_series", bank):
            started = time.monotonic()
            got = c._collect(lambda: c.global_yields())
            check(time.monotonic() - started < 4 and {r["key"]: r for r in got.value["results"]}["united_states"]["y10_chg_1y"] == 82
                  and got.missing == ["monthly rates (OECD)"], "OECD hangs: the change columns are there and the answer says what is not")

        def quote(key):
            if key.country == "ES":
                raise c.CompositeError("No quote", kind="upstream")
            return cnbc.Quote(key, Observation("2026-12-21", 5.016, quote_ts="2026-12-21T17:05:00-05:00"), "Test", "1")

        def bars(key, start, end):
            if key.country == "CH":
                raise c.CompositeError("No bars", kind="upstream")
            return YieldSeries(key, (Observation("2026-12-17", 4.9), Observation("2026-12-18", 4.98), Observation("2026-12-21", 5.01)))

        with patch.object(cnbc, "quote", quote), patch.object(cnbc, "history", bars):
            out = world(source="auto")
            m = {r["key"]: r for r in out["results"]}
            us = m["united_states"]
            check((us["market10"], us["market10_chg"], us["market10_vs"], us["market10_at"]) == (5.016, 3.6, "2026-12-18", "2026-12-21 17:05 EST"),
                  "5.016 - 4.980 = 3.6 bp since Friday's close, not today's own bar")
            check((us["y10"], us["slope_2s10s"], us["y10_chg_1y"]) == (4.98, 17, 82), "official figures are untouched by the quote")
            check("market10" not in m["spain"] and m["switzerland"]["market10"] == 5.016 and "market10_chg" not in m["switzerland"], "a missing quote or change stays blank")
            c.reset_runtime_caches()
            with patch.object(c, "_policy_series", bank):
                got = c._collect(lambda: c.global_yields(source="auto"))
            check(got.missing == ["CNBC's daily closes (market changes)"], "and the answer says why the change is missing")
            check((out["as_of"], out["yield_as_of"]) == ("2026-12-21", "2026-12-18") and out["sources"][-1]["name"] == "CNBC", "the quote dates the answer, not the yields")
        with patch.object(cnbc, "quote", side_effect=c.CompositeError("down", kind="upstream")):
            out = world(source="auto")
            check(out["notes"] == ["CNBC market yields are not available just now: official yields only"] and out["as_of"] == "2026-12-18", "CNBC down: official yields and a note")
finally:
    c.reset_runtime_caches()

# ---- Rate History: a series that ended long ago says so in its legend instead of passing for today's level
saved = c._oecd_series
try:
    c._cache.clear()
    c._oecd_series = lambda duration: {"Russia": ser("2018-06", 7.5, 7.62), "Germany": ser(last_month, 2.6, 2.7)}
    names = [t["name"] for t in c.rate_history(country="russia,germany", duration="long", start="2018", source="oecd")["data"]]
    check(names[0].startswith("Russia") and "last 2018-06" in names[0], "stale series: legend says when it ended")
    check("last" not in names[1] and "2.70%" in names[1], "current series: legend shows the level only")
finally:
    c._oecd_series = saved
    c._cache.clear()

# ---- Rate History, 10-year: each country's daily official yield. OECD's months stand before it (dotted) or for it (labelled)
asked = []
BOOK = {"US": (("1999-12-31", 6.44), ("2000-01-03", 6.58), ("2026-12-18", 4.98)), "FR": (("2004-11-03", 4.03), ("2026-12-18", 4.54)),
        "UK": (("2000-01-04", 5.4), ("2026-12-17", 5.04)), "CN": (("2025-01-02", 1.61), ("2026-12-21", 1.52))}
LONG = {"France": [["2004-10-01", 4.1], ["2004-11-01", 4.0], ["2026-11-01", 4.7]], "Italy": [["2000-01-01", 5.6], ["2026-10-01", 4.68]], "United States": [["2000-01-01", 6.7], ["2026-11-01", 4.9]],
        "China (People's Republic of)": [["2024-11-01", 2.1], ["2026-11-01", 1.65]]}


def one_feed(symbol, start, end, *, source, convention, store=None):
    cc = symbol[6:8]
    asked.append((cc, start, source))
    if cc not in BOOK:
        raise c.CompositeError("down", kind="timeout")
    rows = tuple(Observation(d, v) for d, v in BOOK[cc] if start <= d <= end)
    return YieldSeries(YieldKey(source, convention, cc, 10), rows)


def history(**p):
    c.reset_runtime_caches()
    asked.clear()
    got = c._collect(lambda: c.rate_history(**p))
    out = got.value if isinstance(got, c.Partial) else got
    return out, {t["name"]: t for t in out["data"]}, got


try:
    with patch("composite.rates.oecd.load_yield", one_feed), patch.object(c, "_oecd_series", lambda duration: LONG), \
            patch.object(c, "_fred_mei", lambda *a: {}), patch.object(c, "_today", lambda: MON):
        out, lines, got = history(country="united_states,france,italy")
        check(list(lines) == ["United States  4.98% (2026-12-18, par)", "France (OECD monthly average)", "France  4.54% (2026-12-18, constant maturity)", "Italy  4.68% (monthly, 2026-10)"],
              f"daily where there is one, each with its date and kind ({list(lines)})")
        check(history(country="italy")[0]["layout"]["showlegend"] and not history(country="italy", source="oecd")[0]["layout"]["showlegend"], "one country: the legend still says that it is monthly")
        out, lines, got = history(country="united_states,france,italy")
        dots = lines["France (OECD monthly average)"]
        check((dots["x"], dots["line"]["dash"], dots["line"]["color"]) == (["2004-10-01"], "dot", lines["France  4.54% (2026-12-18, constant maturity)"]["line"]["color"]),
              "France before November 2004: OECD's months, dotted, and none beside the daily yields")
        check([s["name"] for s in out["sources"]] == ["US Treasury", "Banque de France", "OECD"] and out["controls"]["freq"] == "daily" and not isinstance(got, c.Partial), "sources in the order drawn")
        check(asked and all(a[2] == "official" for a in asked) and min(a[1] for a in asked) == "2000-01-01", "the official feeds, from the year asked")
        check(sorted(a[1][:4] for a in asked if a[0] == "US") == ["2000", "2003", "2007", "2011", "2015", "2019", "2023"], "Treasury's years in blocks")
        check(oecd._spans("treasury", "1950-01-01", "1994-05-02") == [("1991-01-01", "1994-05-02"), ("1990-01-01", "1990-12-31"), ("1950-01-01", "1989-12-31")]
              and oecd._spans("tec", "1950-01-01", "2026-12-22") == [("1950-01-01", "2026-12-22")], "one request before 1990, and one for a feed that answers for all years")
        real = one_feed

        def slow_before_2012(symbol, start, end, **k):
            if start < "2012":
                raise c.CompositeError("timed out", kind="timeout")
            return real(symbol, start, end, **k)
        with patch("composite.rates.oecd.load_yield", slow_before_2012), patch.dict(BOOK, {"US": (("2016-01-04", 2.24), ("2026-12-18", 4.98))}):
            out, lines, got = history(country="united_states")
            check([len(t["x"]) for t in lines.values()] == [1, 2] and got.missing == ["US Treasury before 2015"], "older years that time out: the newer ones stand, OECD fills in, the gap is named")
        with patch.dict(BOOK, {"NO": (("2019-01-02", 1.8), ("2026-09-10", 4.0))}), patch.dict(LONG, {"Norway": [["2018-12-01", 1.9], ["2026-09-01", 4.1], ["2026-11-01", 4.3]]}):
            out, lines, _ = history(country="norway")
            check(lines["Norway (OECD monthly average)"]["y"] == [1.9, None, 4.3] and "Norway  4.00% (2026-09-10, generic, older data)" in lines, "a feed that stopped: OECD's later months follow it, and the legend says so")
        with patch.dict(BOOK, {"SG": (("2026-12-14", 2.2), ("2026-12-21", 2.15))}):
            check("Shorter daily history: Singapore from 2026-12-14" in history(country="singapore")[0]["layout"]["annotations"][0]["text"], "a short history is explained")
        for p, kind in (({"country": "united_states", "start": "2027"}, "input"), ({"country": "atlantis"}, "input"), ({"country": "singapore", "duration": "short"}, "not_covered"),
                        ({"country": "spain", "source": "fred"}, "upstream")):
            try:
                history(**p)
                raise AssertionError(f"{p}: no error")
            except c.CompositeError as e:
                check(c.kind_of(e) == kind, f"{p}: {kind}, not {c.kind_of(e)}")
        check(len(history(country="united_states", start="0000")[1]) == 1, "an impossible year is read as the earliest one")
        with patch.object(c, "_fred_mei", lambda keys, duration, start: {k: ("ID", [["2018-06-01", 7.0]]) for k in keys}):
            check(list(history(country="india", duration="short")[1]) == ["India  7.00% (last 2018-06)"], "a series that ended on FRED is still measured against OECD's newest month")
        out, lines, got = history(country="spain,italy")
        check(list(lines) == ["Italy  4.68% (monthly, 2026-10)"] and got.missing == ["Banco de España"] and "No answer just now: Spain" in out["layout"]["annotations"][0]["text"], "Spain failed and OECD lacks it: said twice")
        with patch.dict(LONG, {"Spain": [["2026-10-01", 3.9]]}):
            out, lines, got = history(country="spain")
            check(list(lines) == ["Spain  3.90% (monthly, 2026-10)"] and got.missing == ["Banco de España"]
                  and got.fallbacks == ["OECD's monthly rates for Spain used instead: Banco de España did not answer (timeout)"], "a failed feed: OECD's month, labelled and asked again soon")
        out, lines, _ = history(country="china")
        check(asked == [("CN", "2025-01-01", "official")] and list(lines) == ["China (OECD monthly average)", "China  1.52% (2026-12-21, fitted government curve)"],
              "ChinaBond is asked for two years at most, OECD's months stand before them")
        out, _, _ = history(country="united_states,united_kingdom")
        check("Zero-coupon and other yields are not directly comparable" in out["layout"]["annotations"][0]["text"], "unlike conventions are named")
        for p in ({"source": "oecd"}, {"source": "fred"}, {"duration": "short"}, {"duration": "immediate"}):
            with patch.object(c, "_fred_mei", lambda keys, duration, start: {k: ("ID", [["2026-11-01", 4.9]]) for k in keys}):
                out, lines, _ = history(country="united_states", **p)
            check(not asked and list(lines) == ["United States  4.90%"] and out["controls"]["freq"] == "monthly", f"{p}: monthly as before, no daily request")
    with patch("composite.rates.oecd.load_yield", one_feed), patch.object(c, "_oecd_series", side_effect=c.CompositeError("OECD limits requests", kind="rate_limited")), \
            patch.object(c, "_fred_mei", lambda *a: {}), patch.object(c, "_today", lambda: MON):
        out, lines, got = history(country="france")
        check(len(lines) == 1 and got.missing == ["monthly rates (OECD) for France"], "OECD refuses: the daily line stands and the gap is named")
        out, lines, got = history(country="france,italy", start="2010")
        check(len(lines) == 1 and got.missing == ["monthly rates (OECD) for France, Italy"] and "No answer just now: Italy" in out["layout"]["annotations"][0]["text"], "an outage is not called a missing series")
finally:
    c.reset_runtime_caches()
check([s["name"] for s in c.static_sources("rate_history", {"country": "germany,italy"})] == ["Bundesbank", "OECD"]
      and [s["name"] for s in c.static_sources("rate_history", {"country": "germany", "duration": "short"})] == ["OECD"], "sources named without a request")

done("test_rates")
