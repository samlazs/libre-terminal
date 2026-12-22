"""Offline YIELD: chart: CNBC bars or official closes for a whole line, dated quotes apart, gaps said, Yahoo unchanged."""

import contextlib
import datetime as dt
import pathlib
import re
from unittest.mock import patch
from urllib.error import HTTPError

from _common import check, done

import composite as C
from composite.core import http
from composite.rates import cnbc, oecd, yield_chart as Y
from composite.rates.sovereign import TENORS, Observation, YieldKey, YieldSeries

TODAY = dt.date(2026, 12, 21)                   # Monday


def weekdays(first, last, skip=()):
    day, end, out = dt.date.fromisoformat(first), dt.date.fromisoformat(last), []
    while day <= end:
        if day.weekday() < 5 and day.isoformat() not in skip:
            out.append(day.isoformat())
        day += dt.timedelta(days=1)
    return out


def bars(first="2024-12-23", last="2026-12-21", level=4.0, skip=(), **closes):
    """Genuine daily bars. closes: {"d2026_12_18": 4.48}."""
    fixed = {k[1:].replace("_", "-"): v for k, v in closes.items()}
    out = []
    for day in weekdays(first, last, skip):
        c = fixed.get(day, level)
        out.append(Observation(day, c, *(round(c + x, 4) for x in (-0.01, 0.02, -0.03))))
    return out


def closes(first, last, level, skip=(), **fixed):
    fixed = {k[1:].replace("_", "-"): v for k, v in fixed.items()}
    return [Observation(day, fixed.get(day, level)) for day in weekdays(first, last, skip)]


market, official, asked = {}, {}, []


def quote(key):
    asked.append("cnbc")
    got = market.get(f"{key.country}{key.tenor}Y")
    if got is None or isinstance(got[0], C.CompositeError):
        raise got[0] if got else C.CompositeError("CNBC has no usable quote now.", kind="upstream")
    value, stamp = got[0]
    return cnbc.Quote(key, Observation(stamp[:10], value, quote_ts=stamp, delay_seconds=0), "Test", "id")


def history(key, start, end):
    got = market[f"{key.country}{key.tenor}Y"][1]
    if isinstance(got, C.CompositeError):
        raise got
    return YieldSeries(key, tuple(r for r in got if start <= r.date <= end), 1.0)


def load_yield(symbol, start, end, *, source, convention):
    asked.append((symbol, start, source, convention))
    got = official.get(symbol[6:])
    if got is None or isinstance(got, C.CompositeError):
        raise got or C.CompositeError("Unexpected request.", kind="upstream")
    cc = symbol[6:8]
    code = next(c for c, kind in Y._OFFICIAL[cc] if kind == convention)
    return YieldSeries(YieldKey(code, convention, cc, int(symbol[8:-1])), tuple(r for r in got if start <= r.date <= end))


@contextlib.contextmanager
def feeds():
    with patch.object(cnbc, "quote", quote), patch.object(cnbc, "history", history), patch.object(oecd, "load_yield", load_yield), \
            patch.object(C, "_today", lambda: TODAY):
        yield


def chart(symbol, **params):
    asked.clear()
    with feeds():
        return C.dispatch("chart", {"symbol": symbol, "source": "auto", "studies": "candles,volume"} | params)


def fails(kind, text, symbol, **params):
    try:
        chart(symbol, **params)
    except C.CompositeError as exc:
        check(C.kind_of(exc) == kind and all(t in str(exc) for t in text), f"{symbol}: {kind} ({C.kind_of(exc)}: {exc})")
    else:
        check(False, f"{symbol} {params} should fail")


def note(out):
    return "<br>".join(a["text"] for a in out["layout"].get("annotations", []))


unusable = C.CompositeError("CNBC daily bars for X are not usable (Ambiguous session dates).", kind="upstream")
close = "T17:05:00-05:00"

# ---- a covered range: genuine candles in percent, the quote apart with its zone and its move from the last completed close
market["US10Y"] = ((4.512, "2026-12-21" + close), bars(level=4.4, d2026_12_18=4.48, d2026_12_21=4.51))
official["US10Y"] = closes("1990-01-02", "2026-12-18", 4.3, d2026_12_18=4.47)
out = chart("YIELD:US10Y", period="1Y")
candle, q = out["data"][0], out["quotes"][0]
check(candle["type"] == "candlestick" and "CNBC market yield" in candle["name"] and candle["x"][0] == "2025-12-22" and candle["close"][-1] == 4.51
      and candle["high"][-1] == 4.53, "auto draws CNBC's own bars")
check((q["yield_pct"], q["change_bp"], q["change_from"], q["quoted_at"]) == (4.512, 3.2, "2026-12-18", "2026-12-21" + close),
      f"4.512 - 4.480 = +3.2 bp from the 2026-12-18 close ({q})")
check("CNBC US10Y 4.512% (2026-12-21 17:05 EST), +3.2 bp from its 2026-12-18 close" in note(out), "dated quote on the chart")
check(out["status"] == "ok" and out["as_of"] == "2026-12-21" and "delayed" not in out and [s["name"] for s in out["sources"]] == ["CNBC"]
      and out["sources"][0]["url"] == "https://www.cnbc.com/quotes/US10Y", "sources name what was drawn, with no Yahoo label")
check(out["layout"]["yaxis"]["ticksuffix"] == "%" and not any("volume" in k for k in out["results"][0])
      and out["results"][0]["US10Y close %"] == 4.51, "percent, without volume")
check(not any(isinstance(a, tuple) for a in asked), "no official request for a covered range")
check(chart("yield:us10y", period="2Y")["data"][0]["x"][0] == "2024-12-23", "two years, starting on the Monday after the weekend")

# ---- longer ranges: the whole line is official, and the quote enters no figure of it
out = chart("YIELD:US10Y", period="3Y")
check([t["type"] for t in out["data"]] == ["scatter"] and out["data"][0]["name"] == "US10Y · US Treasury par" and out["data"][0]["y"][-1] == 4.47
      and 4.51 not in out["data"][0]["y"], "3Y is one official line")
check("CNBC keeps about two years" in note(out) and out["status"] == "ok" and out["quotes"][0]["change_bp"] == 3.2, "why, and the quote apart")
check((out["as_of"], out["yield_as_of"]) == ("2026-12-21", "2026-12-18") and "Newest official yield: 2026-12-18" in out["notes"], "both dates")
check(all(day[1] <= "2023-12-21" or day[1][5:] == "01-01" for day in asked if isinstance(day, tuple)) and len(out["data"][0]["x"]) == 782,
      f"every session of three years ({len(out['data'][0]['x'])})")

# ---- the UK2Y boundary: CNBC 4.7381 and BoE spot 4.5583 on the same day are two conventions, not a move of 17.98 bp
market["UK2Y"] = ((4.74, "2026-12-16T16:30:00+00:00"), bars(last="2026-12-11", level=4.7, d2026_12_11=4.7381))
official["UK2Y"] = closes("1979-01-02", "2026-12-11", 4.5, d2026_12_11=4.5583)
out = chart("YIELD:UK2Y", period="MAX")
line = out["data"][0]
check((line["x"][0], line["x"][-1], line["y"][-1]) == ("1979-01-02", "2026-12-11", 4.5583) and 4.7381 not in line["y"], "MAX: BoE spot only")
check(out["quotes"][0]["change_bp"] == 0.19 and "zero-coupon" in line["name"] and "UK2Y: 1979-01-02 to 2026-12-11" in out["notes"],
      f"the quote moves against CNBC's close: 4.7400 - 4.7381 = 0.19 bp ({out['quotes']})")
check("17.98" not in repr(out) and "+18" not in repr(out), "the gap is never reported as a move")

# ---- official only: no CNBC request at all, through the real transport
calls = []


def refuse(req, *_):
    calls.append(req.full_url)
    raise HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "60"}, None)


with patch.object(oecd, "load_yield", load_yield), patch.object(C, "_today", lambda: TODAY), patch.object(C, "_transport", refuse), \
        patch.object(C, "_ssl_context"), patch.dict(http.PROVIDERS["cnbc"], min_interval=0.0):
    C.reset_runtime_caches()
    for params in ({"source": "official"}, {}):
        out = C.dispatch("chart", {"symbol": "YIELD:US10Y", "period": "1Y"} | params)
        check(not calls and "quotes" not in out and out["data"][0]["name"] == "US10Y · US Treasury par" and [s["name"] for s in out["sources"]] == ["US Treasury"],
              f"official ({params or 'default'}): zero CNBC requests")
    # 429: the whole line falls back, and the footer says so
    out = C.dispatch("chart", {"symbol": "YIELD:US10Y", "period": "1Y", "source": "auto"})
    check(calls and all("cnbc.com" in url for url in calls) and out["status"] == "fallback" and any("rate limited" in n for n in out["notes"])
          and out["data"][0]["name"] == "US10Y · US Treasury par" and "quotes" not in out, f"429 -> official ({out['notes']})")
    C.reset_runtime_caches()

# ---- bars that do not reach back or stopped
market["DE10Y"] = ((3.1, "2026-12-21T17:00:00+01:00"), bars("2025-03-03", level=3.0))
official["DE10Y"] = closes("2001-10-01", "2026-12-18", 3.12)
out = chart("YIELD:DE10Y", period="2Y")
check(out["data"][0]["name"] == "DE10Y · Bundesbank current issues" and "start 2025-03-03" in note(out), "partial 2Y coverage: the whole range is official")
check(chart("YIELD:DE10Y", period="1Y")["data"][0]["type"] == "candlestick", "the year they cover stays CNBC's")
market["DE10Y"] = (market["DE10Y"][0], bars(last="2026-12-04", level=3.0))
check("stop 2026-12-04" in note(chart("YIELD:DE10Y", period="1Y")), "bars that stopped are not drawn")
hole = set(weekdays("2026-11-30", "2026-12-14"))
market["DE10Y"] = (market["DE10Y"][0], bars(level=3.0, skip=hole))
check("11 of 21 sessions" in note(chart("YIELD:DE10Y", period="1M")), "a month with half its sessions is not drawn")
market["DE10Y"] = (market["DE10Y"][0], bars(level=3.0, skip=set(weekdays("2026-12-07", "2026-12-08"))))
check(chart("YIELD:DE10Y", period="1M")["data"][0]["type"] == "candlestick", "two missing sessions are still CNBC's line")
market["DE10Y"] = (market["DE10Y"][0], bars(level=3.0, skip=set(weekdays("2026-12-07", "2026-12-09"))))
check("3 of 21 sessions" in note(chart("YIELD:DE10Y", period="1M")), "three are not")

# ---- negative yields: 100 x (new - old) bp, no log scale, no drawdown or total return
market["JP10Y"] = ((0.031, "2026-12-21T15:00:00+09:00"), bars(level=0.01, d2025_12_19=-0.02, d2026_12_21=0.03))
out = chart("YIELD:JP10Y", view="pct", basis="total")
check(out["data"][0]["y"][-1] == 5.0 and out["data"][0]["y"][0] == 0 and out["layout"]["yaxis"]["ticksuffix"] == " bp" and out["basis"] == "price"
      and "no total return" in note(out), "-0.02% -> +0.03% = +5 bp")
official["DE10Y"] = closes("2016-01-04", "2026-12-18", 0.4, d2021_12_21=-0.5, d2026_12_18=-0.42)
out = chart("YIELD:DE10Y", view="pct", period="5Y")
check(out["data"][0]["y"][-1] == 8.0, "-0.50% -> -0.42% = +8 bp")
out = chart("YIELD:DE10Y", period="5Y", studies="log")
check(out["layout"]["yaxis"].get("type") != "log" and "Log scale is off" in note(out), "no log scale through zero")
check(chart("YIELD:US10Y", studies="log")["layout"]["yaxis"]["type"] == "log", "a positive yield keeps it")
fails("input", ["Drawdown"], "YIELD:US10Y", view="dd")
check(not asked, "a drawdown of yields asks no source")

# ---- a session with only its close is a point, never an invented candle
rows = bars(level=3.3)
rows[-3] = Observation(rows[-3].date, 3.35)
market["IT10Y"] = ((3.31, "2026-12-21T17:00:00+01:00"), rows)
out = chart("YIELD:IT10Y")
check(rows[-3].date not in out["data"][0]["x"] and (out["data"][1]["x"], out["data"][1]["y"]) == ([rows[-3].date], [3.35]), "close-only session")

# ---- what no daily source covers
out = chart("YIELD:IT10Y", period="5Y")
check(out["data"][0]["x"][0] == "2024-12-23" and "IT10Y: daily yields from 2024-12-23" in out["notes"] and out["status"] == "ok",
      "Italy has no official daily feed: CNBC's two years, and the gap said")
good_bars = market["IT10Y"][1]
market["IT10Y"] = ((3.31, "2026-12-16T17:00:00+01:00"), bars(last="2026-12-04", level=3.3))
check(any("stop 2026-12-04" in n for n in chart("YIELD:IT10Y")["notes"]), "bars that stopped, with nothing official instead, say so")
market["IT10Y"] = ((3.31, "2026-12-11T17:00:00+01:00"), bars(last="2026-12-18", level=3.3, skip=set(weekdays("2026-11-16", "2026-11-27"))))
out = chart("YIELD:IT10Y", period="3M")
check(any("sessions have no CNBC bar" in n for n in out["notes"]) and "quotes" not in out and any("no quote from the last week" in n for n in out["notes"])
      and not any("official yields only" in n for n in out["notes"]), "gaps and an old quote are said, without naming an official line")
market["IT10Y"] = ((3.31, "2026-12-21T17:00:00+01:00"), good_bars)
fails("not_covered", ["IT10Y", "source: auto"], "YIELD:IT10Y", source="official")
check("cnbc" not in asked, "official only stays so when it has nothing")
market["NZ10Y"] = ((4.74, "2026-12-21T16:00:00+13:00"), unusable)
fails("not_covered", ["NZ10Y", "FRED:IRLTLT01NZM156N", "4.740%"], "YIELD:NZ10Y")
market["NL2Y"] = ((3.06, "2026-12-21T16:00:00+01:00"), unusable)
fails("not_covered", ["NL2Y"], "YIELD:NL2Y")
market["NL2Y"] = (C.CompositeError("busy", kind="rate_limited", retry_after=30), ())
fails("rate_limited", ["NL2Y"], "YIELD:NL2Y")
fails("input", ["YIELD:US10Y"], "YIELD:US010Y")
fails("not_covered", ["XX5Y"], "YIELD:XX5Y")
fails("input", ["source"], "YIELD:US10Y", source="yahoo")
market["JP2Y"], official["JP2Y"] = ((1.87, "2026-12-21T16:00:00+09:00"), unusable), closes("1974-09-24", "2026-12-18", 1.8)
out = chart("YIELD:JP2Y")
check(out["status"] == "fallback" and "Japan MoF" in out["data"][0]["name"] and out["quotes"][0]["change_bp"] is None, "JP2Y without bars: MoF, and a quote without a move")
official["CN10Y"], market["CN10Y"] = closes("2024-01-02", "2026-12-18", 1.5), ((1.55, "2026-12-21T16:00:00+08:00"), bars(level=1.5))
out = chart("YIELD:CN10Y", period="MAX")
check([a[1] for a in asked if isinstance(a, tuple)] == ["2025-01-01"] and out["data"][0]["x"][0] == "2025-01-01" and any("ChinaBond years" in n for n in out["notes"]),
      "ChinaBond: this and last year only, and said")
official["DE7Y"] = closes("1997-08-07", "2026-12-18", 2.9)
check("Bundesbank zero-coupon" in chart("YIELD:DE7Y")["data"][0]["name"], "no current issue at 7 years: the fitted curve, named")

# ---- comparisons
market["US2Y"], official["US2Y"] = ((4.1, "2026-12-21" + close), unusable), closes("1990-01-02", "2026-12-17", 4.1)
out = chart("YIELD:US10Y", compare="YIELD:US2Y")
check([t["name"] for t in out["data"]] == ["US10Y · US Treasury par", "US2Y · US Treasury par"] and out["status"] == "fallback"
      and "yaxis" not in out["data"][1], "one yield without bars: both lines switch, on one axis")
out = chart("YIELD:US10Y", compare="YIELD:US2Y", view="spread")
check(out["as_of"] == "2026-12-17" and out["data"][0]["y"][-1] == 20.0 and out["layout"]["yaxis"]["ticksuffix"] == " bp", "4.30 - 4.10 = 20 bp on the last common session")
market["JP10Y"] = (market["JP10Y"][0], bars(level=1.4, skip={"2026-11-03", "2026-12-21"}))
out = chart("YIELD:US10Y", compare="YIELD:JP10Y", view="spread")
check("2026-11-03" not in out["data"][0]["x"] and out["as_of"] == "2026-12-18" and out["data"][0]["y"][-1] == 308.0, "4.48 - 1.40 = 308 bp, common sessions only")
official["NO10Y"] = closes("2019-01-02", "2026-12-18", 4.0)
fails("not_covered", ["IT10Y market", "NO10Y official"], "YIELD:IT10Y", compare="YIELD:NO10Y", view="spread")
out = chart("YIELD:IT10Y", compare="YIELD:NO10Y")
check(len(out["data"]) == 3 and any("not directly comparable" in n for n in out["notes"]), "overlaid with the two kinds named")
out = chart("YIELD:US10Y", compare="YIELD:NZ10Y")
check(out["data"][0]["type"] == "candlestick" and "NZ10Y" in note(out), "a comparison without data leaves the main line on CNBC")

fails("not_covered", ["NZ10Y", "FRED:IRLTLT01NZM156N"], "YIELD:US10Y", compare="YIELD:NZ10Y", view="spread")
fails("rate_limited", ["NL2Y"], "YIELD:US10Y", compare="YIELD:NL2Y", view="ratio")
fails("input", ["YIELD:US010Y"], "YIELD:US10Y", compare="YIELD:US010Y", view="spread")
check(not asked, "both legs are validated before any request")
with patch.object(C, "_fred_points", lambda sid, start: [(d, 4.31) for d in weekdays("2025-12-01", "2026-12-18")]):
    out = chart("YIELD:US10Y", compare="FRED:DGS10", view="spread")
    check("US Treasury par" in note(out) and out["data"][0]["y"][-1] == 16.0 and out["data"][0]["y"][0] == -1.0 and "directly comparable" not in note(out),
          "beside an official FRED yield the other leg is official too: 4.47 - 4.31 = 16 bp")
    out = chart("YIELD:US10Y", compare="FRED:DGS10")
    check(out["data"][0]["type"] == "candlestick" and any("Market and official" in n for n in out["notes"]), "an overlay of the two kinds says so")
    out = chart("YIELD:IT10Y", compare="FRED:DGS10", view="spread")
    check(any("Market and official" in n for n in out["notes"]), "no official Italian yield: the difference is named")

# ---- Yahoo: weekly MAX and its 1970 start are unchanged, and a yield beside it brings both to daily bars
seen = []


def ohlc(symbol, start, interval):
    seen.append((start, interval))
    return [[d, 1, 2, 0.5, 1.5, 100] for d in weekdays("2024-01-02", "2026-12-18")]


with patch.object(C, "_ohlc", ohlc):
    out = chart("^GSPC", period="MAX")
    check(seen == [("1970-01-01", "1W")] and "Weekly bars" in note(out) and out["delayed"] and "quotes" not in out, "Yahoo MAX")
    check(out["data"][0]["name"] == "^GSPC" and "^GSPC close" in out["results"][0] and "cnbc" not in asked, "names and columns unchanged")
    seen.clear()
    out = chart("YIELD:US10Y", period="MAX", compare="^GSPC", studies="ma200")
    check(seen == [("1970-01-01", "1d")] and out["data"][-1]["yaxis"] == "y3" and out["delayed"], "daily bars beside a yield, never before 1970")
    lay = out["layout"]
    check(lay["yaxis"]["domain"] == [0, 1 - 0.045 * (note(out).count("<br>") + 1)] and lay["annotations"][0]["yanchor"] == "top", "the chart's text has a band above the lines")
    check("domain" not in chart("^GSPC", period="MAX", studies="ma200")["layout"]["yaxis"], "a chart without yields keeps its layout")
check(C.is_yield("YIELD:US10Y") and not C.is_security("YIELD:US10Y") and C.is_yield("^TNX") and C.is_security("AAPL"), "a yield, not a security")
names = [s["name"] for s in C.static_sources("chart", {"symbol": "YIELD:US10Y", "compare": "AAPL,FRED:DGS10", "source": "auto"})]
check(names == ["Yahoo Finance", "FRED", "CNBC", "US Treasury"], f"sources of a failed card ({names})")
check([s["name"] for s in C.static_sources("chart", {"symbol": "YIELD:US10Y"})] == ["US Treasury"], "official by default")

# ---- a line that stopped a few sessions ago, holes, short averages and tiny moves are said
for last, drawn in (("2026-12-17", "CNBC market yield"), ("2026-12-16", "US Treasury par"), ("2026-12-11", "US Treasury par")):
    market["US10Y"] = ((4.512, "2026-12-21" + close), bars(last=last, level=4.4))
    out = chart("YIELD:US10Y", period="1M")
    check(drawn in out["data"][0]["name"] and ("stop " + last in note(out)) == ("Treasury" in drawn), f"bars to {last}: {drawn}")
    check(out["yield_as_of"] == ("2026-12-17" if "CNBC" in drawn else "2026-12-18") and out["as_of"] == "2026-12-21", f"bars to {last}: the line has its own date")
market["US10Y"] = ((4.512, "2026-12-21" + close), bars(level=4.4))
market["BR10Y"] = ((13.9, "2026-12-21" + close), bars(last="2026-12-17", level=13.8))
out = chart("YIELD:US10Y", compare="YIELD:BR10Y", period="1M")
check([n for n in out["notes"] if "newest CNBC" in n] == ["BR10Y: newest CNBC daily bar 2026-12-17"], f"a current line does not hide one that stopped ({out['notes']})")
hole = weekdays("2026-06-01", "2026-06-05")
market["US10Y"] = ((4.4, "2026-12-21" + close), bars(level=4.4, skip=hole, d2026_12_18=4.4004))
out = chart("YIELD:US10Y", period="1Y")
check(out["data"][0]["type"] == "candlestick" and "no CNBC bar from 2026-06-01 to 2026-06-05" in note(out), f"a week without bars is named ({note(out)})")
check("+0.0 bp" in note(out) and "-0.0" not in note(out), "a move that rounds to zero has no minus sign")
out = chart("YIELD:US10Y", period="2Y", studies="ma50,ma200")
check("50-day average from 2025-02-28 · 200-day average from 2025-09-26" in note(out), f"averages that start late say so ({note(out)})")
check("average from" not in note(chart("YIELD:US10Y", period="1Y", studies="ma50,ma200")), "averages of the whole range need no note")
market["JP5Y"], official["JP5Y"] = (unusable, unusable), C.CompositeError("MoF down.", kind="upstream")
with patch.object(C, "_ohlc", lambda s, start, *_: [[d, 1, 1, 1, 1, 1] for d in weekdays(max(start, "2025-01-01"), "2026-12-21")]):
    out = chart("AAPL", compare="YIELD:JP5Y")
check(not any("official yields only" in n for n in out["notes"]), f"no yield drawn, none described ({out['notes']})")

# ---- the card and the command box offer what the view can draw
import xwidgets  # noqa: E402

card = xwidgets.widgets()["x_chart"]
params = {p["paramName"]: p for p in card["params"]}
check(params["source"]["value"] == "auto" and not params["source"]["show"], "the card asks for market yields")
check([o["value"] for o in card["sourceParam"]["options"]] == ["auto", "official"] and card["sourceParam"]["param"] == "source", "source choices")
check("2Y" in [o["value"] for o in params["period"]["options"]] and C.horizon_date(dt.date(2026, 12, 21), "2Y") == dt.date(2024, 12, 21), "2Y range")
script = (pathlib.Path(__file__).resolve().parents[2] / "terminal/static/securities.js").read_text(encoding="utf-8")
listed = {c: {int(n) for n in years.split()} for c, years in re.findall(r'([A-Z]{2}): \["[^"]+", "([0-9 ]+)"\]', script)}
known = {}
for (_, _, cc), years in TENORS.items():
    known.setdefault(cc, set()).update(years)
check(listed == known, f"the page's yield names match the feeds ({ {c: listed.get(c, set()) ^ known.get(c, set()) for c in listed.keys() | known.keys()} })")

done("test_yield_chart")
