"""Offline CNBC sovereign quotes and daily bars: instrument identity, session dates, stray prints, shared 429 policy."""

import datetime as dt
import io
import itertools
import json
import re
import threading
import time
from unittest.mock import patch
from urllib.error import HTTPError

from _common import check, done

import composite as C
from composite.core import http
from composite.core.cache import REFRESH_SINCE
from composite.rates import cnbc, yield_store
from composite.rates.sovereign import YieldKey, load_yield

NOW = dt.datetime(2026, 12, 21, 22, 10, tzinfo=dt.timezone.utc)
SBI = {"symbol": "SG10Y", "code": 0, "name": "SBI DG 10+ Y INDEX", "last": "0.69", "last_time": "2026-12-21T17:15:00.000+0100",
       "type": "INDEX", "subType": "Index", "countryCode": "CH", "feedSymbol": "/.SG10Y", "issue_id": "11630680"}


def item(symbol, **changes):
    cc, tenor = symbol[:2], symbol[2:-1]
    return {"symbol": symbol, "code": 0, "name": f"Test {tenor} Year Bond", "last": "3.20%", "open": "3.15%", "high": "3.25%",
            "low": "3.10%", "previous_day_closing": "3.17%", "last_time": "2026-12-21T17:05:00.000-0500", "type": "BOND",
            "subType": "Government Bond", "countryCode": "EU", "feedSymbol": f"{'GB' if cc == 'UK' else cc}{tenor}YT=RR",
            "issue_id": f"id-{symbol}", "realTime": "true"} | changes


def weekdays(last=dt.date(2026, 12, 21), count=504):
    day, out = last, []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day)
        day -= dt.timedelta(days=1)
    return out[::-1]


def bar(day, close=3.2, open_=3.18, high=3.22, low=3.16):
    return {"open": f"{open_:.4f}", "high": f"{high:.4f}", "low": f"{low:.4f}", "close": f"{close:.4f}",
            "tradeTime": f"{day:%Y%m%d}000000", "volume": 0}


def chart(code, bars, **changes):
    return {"barData": {"symbol": f"id-{code}", "companyName": f"Test {code[2:-1]} Year Bond", "priceBars": bars} | changes}


quotes, charts, calls = {}, {}, []


def transport(req, *_):
    url = req.full_url
    calls.append(url)
    if "restQuote" in url:
        names = url.split("symbols=")[1].split("%7C")
        check(len(names) <= 25, "bounded quote batch")
        body = {"FormattedQuoteResult": {"FormattedQuote": [quotes.get(n) or item(n) for n in names]}}
    else:
        symbol = url.split("symbol=")[1]
        body = charts.get(symbol) or chart(symbol, [bar(d) for d in weekdays()])
    if isinstance(body, Exception):
        raise body
    return io.BytesIO(json.dumps(body).encode())


def key(symbol):
    return YieldKey("cnbc", "market", symbol[:2], int(symbol[2:-1]))


def load(symbol, start="2024-01-01", end="2026-12-21"):
    return load_yield("YIELD:" + symbol, start, end, source="cnbc", convention="market")


def fails(fn, label, text="", kind="upstream"):
    try:
        fn()
    except C.CompositeError as exc:
        check(exc.kind == kind and text in str(exc), f"{label} ({exc.kind}: {exc})")
    else:
        check(False, label)


def reset():
    C.reset_runtime_caches()
    quotes.clear()
    charts.clear()
    calls.clear()


def answer(fn):
    out = C._collect(fn)
    return (out.value, out.blanked) if isinstance(out, C.Partial) else (out, [])


with patch.object(C, "_transport", side_effect=transport), patch.object(C, "_ssl_context"), \
        patch.object(cnbc.time, "time", return_value=NOW.timestamp()), \
        patch.dict(http.PROVIDERS["cnbc"], min_interval=0.0):
    # ---- quotes
    us = cnbc.quote(key("US10Y"))
    check((us.observation.yield_pct, us.observation.open_pct, us.observation.high_pct, us.observation.low_pct) == (3.2, 3.15, 3.25, 3.1)
          and us.name == "Test 10 Year Bond", "quote in percent")
    check(us.observation.quote_ts == "2026-12-21T17:05:00-05:00" and us.age_seconds == 300 and us.observation.delay_seconds == 0,
          "zoned time and age")
    check(cnbc.quote(key("JP30Y")).key.tenor == 30 and len(calls) == 2, "fifty symbols in two shared requests")
    asked = {s for url in calls for s in url.split("symbols=")[1].split("%7C")}
    check(len(asked) == 50 and not any(s.startswith("SG") for s in asked), "every allowed symbol, never SG")
    since = itertools.count(1)
    with patch("time.monotonic_ns", return_value=next(since)) as tick:
        token = REFRESH_SINCE.set(tick())
        try:
            cnbc.quote(key("US10Y"))
            cnbc.quote(key("DE2Y"))
        finally:
            REFRESH_SINCE.reset(token)
    check(len(calls) == 4, "a manual refresh asks once per click")

    # An unlisted country cannot be requested, and SBI's payload is refused under any name.
    for args in (("SG", 10), ("NO", 10), ("KR", 2)):
        try:
            YieldKey("cnbc", "market", *args)
            check(False, "unsupported CNBC pair")
        except ValueError:
            check(True, "unsupported CNBC pair")
    check(not cnbc.instrument_ok("SG", 10, SBI), "SG10Y is an SBI index")
    good = item("US10Y")
    check(cnbc.instrument_ok("US", 10, good), "Treasury accepted")
    for name in ("U.S. 10 Year Treasury", "NZ 10Y GOVT BMK", "South Korea 10-yr", "Spanish 10-Year Bond"):
        check(cnbc.instrument_ok("US", 10, good | {"name": name}), f"tenor named in {name}")
    for label, change in {"symbol": {"symbol": "US2Y"}, "type": {"type": "INDEX"}, "subtype": {"subType": "Index"},
                          "country": {"countryCode": "CA"}, "feed country": {"feedSymbol": "CA10YT=RR"},
                          "feed tenor": {"feedSymbol": "US2YT=RR"}, "name tenor": {"name": "U.S. 30 Year Treasury"},
                          "name digits": {"name": "U.S. 110 Year Bond"}, "no name": {"name": None}}.items():
        check(not cnbc.instrument_ok("US", 10, good | change), f"reject a different {label}")
    reset()
    quotes.update({"US10Y": SBI | {"symbol": "US10Y"}, "US2Y": {"symbol": "US2Y", "code": 1}, "US5Y": item("US5Y", last="3.2"),
                   "UK2Y": item("UK2Y", last="99%"), "UK5Y": item("UK5Y", last_time="2026-12-21T17:05:00"),
                   "UK10Y": item("UK10Y", last_time="2026-12-21T19:05:00.000-0500"),
                   "DE2Y": item("DE2Y", high="3.10%"), "DE5Y": item("DE5Y", last="-0.05%", open="-0.01%", high="0.00%",
                                                                   low="-0.06%", previous_day_closing="-0.02%")})
    for symbol in ("US10Y", "US2Y", "US5Y", "UK2Y", "UK5Y", "UK10Y"):
        fails(lambda: cnbc.quote(key(symbol)), f"{symbol} bad quote", symbol)
    check(cnbc.quote(key("DE2Y")).observation.open_pct is None, "impossible OHLC blanked, last kept")
    check(cnbc.quote(key("DE5Y")).observation.yield_pct == -0.05, "negative yield")
    fails(lambda: load("US10Y"), "bars need an accepted quote")
    check(not any("charts" in url for url in calls), "no bars request for a rejected instrument")

    reset()
    quotes.update({"JP10Y": item("JP10Y", last_time="2026-12-21T20:30:00.000-0500"),
                   "CN10Y": item("CN10Y", last_time="2026-12-20T20:30:00.000-0500"),
                   "AU10Y": item("AU10Y", last_time="2026-12-19T08:06:00.000+1000"),
                   "US30Y": item("US30Y", last_time="2026-12-20T19:30:00.000-0500")})
    with patch.object(cnbc.time, "time", return_value=NOW.timestamp() + 86400):
        for symbol, day in (("JP10Y", "2026-12-22"), ("CN10Y", "2026-12-21"), ("AU10Y", "2026-12-18"), ("US30Y", "2026-12-21")):
            check(cnbc.quote(key(symbol)).observation.date == day, f"{symbol} local session {day}")
    for cc, stamp, day in (("JP", "2026-12-22T03:26:16+09:00", "2026-12-21"), ("JP", "2026-12-19T03:05:00+09:00", "2026-12-18"),
                           ("JP", "2026-12-21T03:05:00+09:00", "2026-12-18"), ("DE", "2026-12-22T00:10:00+01:00", "2026-12-21"),
                           ("UK", "2026-12-20T18:00:00+00:00", "2026-12-18"), ("AU", "2026-12-22T08:06:00+10:00", "2026-12-22"),
                           ("US", "2026-12-22T03:00:00-05:00", "2026-12-22"), ("UK", "2026-07-01T07:30:00+01:00", "2026-07-01"),
                           ("NZ", "2026-12-21T20:19:38+00:00", "2026-12-22")):
        check(cnbc._session(dt.datetime.fromisoformat(stamp), cc).isoformat() == day, f"{cc} {stamp} is session {day}")

    # ---- daily bars
    reset()
    days = weekdays()
    series = load("US10Y")
    check(len(series.rows) == sum(not cnbc._closed("US", d) for d in days) > 480 and series.as_of == "2026-12-21" and series.rows[0].high_pct == 3.22
          and series.saved_at == NOW.timestamp(), "genuine OHLC")
    check(len(load("US10Y", "2026-12-14", "2026-12-18").rows) == 5 and not load("US10Y", "2020-01-01", "2020-12-31").rows
          and sum("charts" in url for url in calls) == 1, "window from one cached download, no invented history")
    # The previous close is the last earlier bar, even after CNBC rolls its own previous close to today's.
    charts["CA10Y"] = chart("CA10Y", [bar(d, 3.17 if d == dt.date(2026, 12, 18) else 3.2) for d in days])
    ca = load("CA10Y")
    check(cnbc.quote(key("CA10Y")).change(ca) == ("2026-12-18", 3), "3.20 - 3.17 = +3 bp since Friday")
    check(cnbc.quote(key("CA10Y")).change(load("CA10Y", end="2026-12-11")) is None, "no change from an old close")
    check(cnbc.quote(key("CA2Y")).change(ca) is None, "never across instruments")
    # Raw counts above the number of sessions (UK2Y 706, DE10Y 631, JP10Y 597): weekend prints are not sessions.
    weekend = [bar(d + dt.timedelta(days=n), 9, 9, 9, 9) for d in days if d.weekday() == 4 for n in (1, 2)]
    for symbol, extra in (("UK2Y", 202), ("DE10Y", 127), ("JP10Y", 93)):
        charts[symbol] = chart(symbol, weekend[:extra] + [bar(d) for d in reversed(days)] + [bar(days[0]), bar(dt.date(2026, 12, 23))])
        got, notes = answer(lambda: load(symbol))
        check([r.date for r in got.rows] == [d.isoformat() for d in days if not cnbc._closed(symbol[:2], d)] and not notes,
              f"{symbol} sorted sessions only")

    def with_bars(symbol, changed, base=days):
        charts[symbol] = chart(symbol, [changed.get(d, bar(d)) for d in base])
        return answer(lambda: load(symbol))

    day, late = dt.date(2025, 4, 22), dt.date(2026, 9, 1)
    rows, notes = with_bars("AU2Y", {day: bar(day, 0.02, 3.18, 3.18, 0.02)})
    check(day.isoformat() not in {r.date for r in rows.rows} and "1 implausible" in notes[0],
          "isolated 0.02 close dropped with a note")
    rows, notes = with_bars("JP2Y", {late: bar(late, low=0.001)})
    row = next(r for r in rows.rows if r.date == late.isoformat())
    check((row.yield_pct, row.low_pct, row.open_pct) == (3.2, None, None) and "only the close" in notes[0], "stray low keeps the close")
    rows, notes = with_bars("DE2Y", {late: bar(late, 3.2, 3.3, 3.25, 3.1)})
    check(late.isoformat() not in {r.date for r in rows.rows} and notes, "open above high is impossible")
    rows, notes = with_bars("DE5Y", {d: bar(d, 3.6, 3.58, 3.62, 3.56) for d in days if d >= late} | {late: bar(late, 3.6, 3.21, 3.62, 3.2)})
    check(late.isoformat() in {r.date for r in rows.rows} and not notes, "a move that lasts is kept")
    after = dt.date(2026, 9, 2)
    jump = {d: bar(d, 14.9, 14.95, 15, 14.85) for d in days if d >= after} | {late: bar(late, 15.45, 13, 15.6, 12.99)}
    quotes["BR10Y"] = item("BR10Y", last="14.90%", open="14.90%", high="14.90%", low="14.90%")
    rows, notes = with_bars("BR10Y", {d: bar(d, 12.97, 12.95, 13, 12.9) for d in days} | jump)
    check(late.isoformat() in {r.date for r in rows.rows} and not notes, "a spike that mostly lasts is kept")
    rows, notes = with_bars("UK10Y", {late: bar(late, 2.99, 3.2, 3.21, 2.99)})
    check(late.isoformat() not in {r.date for r in rows.rows} and notes, "a 21 bp close that reverses at once is dropped")
    rows, notes = with_bars("UK30Y", {late: bar(late, 3.0, 3.2, 3.21, 2.99), after: bar(after, 3.3, 3.0, 3.31, 2.99)})
    check(late.isoformat() not in {r.date for r in rows.rows} and notes, "a reversal that overshoots is still a reversal")
    # April 9 2025 at AU10Y: 4.206, 4.421, then 4.235 while trading. The completed close stays.
    quotes["AU5Y"] = item("AU5Y", last="4.235%", open="4.421%", high="4.421%", low="4.23%")
    rows, notes = with_bars("AU5Y", {d: bar(d, 4.206, 4.2, 4.22, 4.16) for d in days[:-1]}
                            | {days[-1]: bar(days[-1], 4.421, 4.206, 4.421, 4.176)})
    quotes["AU5Y"]["last_time"] = "2026-12-22T09:00:00.000+1100"
    C.reset_runtime_caches()
    check(rows.as_of == "2026-12-21" and not notes and cnbc.quote(key("AU5Y")).change(rows) == ("2026-12-21", -18.6),
          "4.235 - 4.421 = -18.6 bp against a genuine close")
    rows, notes = with_bars("AU10Y", {late: bar(late, 3.34, 3.2, 3.34, 3.18)})
    check(late.isoformat() in {r.date for r in rows.rows} and not notes, "a 14 bp reversal is a market move")
    for cc, closed, open_ in (("UK", "2025-08-25 2025-05-05 2025-05-26 2025-04-18 2025-04-21 2026-12-28 2027-12-27 2027-12-28 2022-12-27 2022-01-03",
                               "2025-05-01 2025-08-18 2025-12-29 2026-12-29 2026-01-05"),
                              ("DE", "2025-04-18 2025-04-21 2025-05-01 2025-12-26", "2025-08-25 2025-10-03"),
                              ("SE", "2025-04-18 2025-06-20", "2025-06-27"), ("US", "2025-11-27 2025-07-04", "2025-04-18 2025-12-26"),
                              ("JP", "2025-01-01", "2025-12-25 2025-04-18"), ("CN", "2025-01-01", "2025-12-25"),
                              ("KR", "2025-12-25", "2025-12-26"), ("AU", "2025-04-21", "2025-05-01")):
        check(all(cnbc._closed(cc, dt.date.fromisoformat(d)) for d in closed.split())
              and not any(cnbc._closed(cc, dt.date.fromisoformat(d)) for d in open_.split()), f"{cc} closures")
    rows, notes = with_bars("DE30Y", {days[-1]: bar(days[-1], 0.02, 3.18, 3.2, 0.01)})
    check(rows.as_of == "2026-12-18", "the last bar is checked against the quote")

    shifted = [d - dt.timedelta(days=1) for d in days]
    broken = {
        "empty": chart("FR2Y", []),
        "error inside HTTP 200": chart("FR2Y", None, status="ERROR", statusMessage="Security Master not found"),
        "no bar data": {"results": []},
        "other issue": chart("FR2Y", [bar(d) for d in days], symbol="11630680"),
        "other name": chart("FR2Y", [bar(d) for d in days], companyName="SBI DG 10+ Y INDEX"),
        "weekly bars": chart("FR2Y", [bar(d) for d in days if d.weekday() == 0]),
        "intraday bars": chart("FR2Y", [bar(d) | {"tradeTime": f"{d:%Y%m%d}093000"} for d in days]),
        "short span": chart("FR2Y", [bar(d) for d in days[-100:]]),
        "long gap": chart("FR2Y", [bar(d) for i, d in enumerate(days) if not 300 <= i < 330]),
        "one bar": chart("FR2Y", [bar(days[-1])]),
        "old bars": chart("FR2Y", [bar(d) for d in days[:-12]]),
        "conflicting session": chart("FR2Y", [bar(d) for d in days] + [bar(days[9], 3.21)]),
        "New Zealand dates": chart("FR2Y", [bar(d) for d in shifted]),
        "mostly implausible": chart("FR2Y", [bar(d, low=0.001) if i % 10 == 0 else bar(d) for i, d in enumerate(days)]),
        "missing prices": chart("FR2Y", [bar(d) | {"close": "NaN"} for d in days]),
    }
    for label, body in broken.items():
        C.reset_runtime_caches()
        charts["FR2Y"] = body
        fails(lambda: load("FR2Y"), label, "FR2Y")

    # ---- one 429 on either host stops both, and a manual refresh does not lift it
    reset()
    cnbc.quote(key("US10Y"))
    charts["US10Y"] = HTTPError("https://ts-api.cnbc.com", 429, "Too Many Requests", {"Retry-After": "90"}, io.BytesIO())
    fails(lambda: load("US10Y"), "bars 429", kind="rate_limited")
    before = len(calls)
    C._neg.clear()
    token = REFRESH_SINCE.set(10 ** 30)
    try:
        fails(lambda: cnbc.quote(key("US10Y")), "quotes share the cooldown", kind="rate_limited")
        fails(lambda: load("DE10Y"), "other bars share the cooldown", kind="rate_limited")
    finally:
        REFRESH_SINCE.reset(token)
    check(len(calls) == before, "no request during the cooldown")
    reset()
    # Requests queued behind a 429 are not sent, and two slots still keep the interval between starts.
    for key_ in cnbc._keys():
        charts[cnbc._code(key_)] = HTTPError("https://ts-api.cnbc.com", 429, "Too Many Requests", {}, io.BytesIO())
    cnbc.quote(key("US10Y"))
    before = len(calls)
    errors = []

    def attempt(symbol):
        try:
            load(symbol)
        except C.CompositeError as exc:
            errors.append(exc.kind)

    threads = [threading.Thread(target=attempt, args=(cnbc._code(key_),)) for key_ in cnbc._keys()[:12]]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    check(errors == ["rate_limited"] * 12 and len(calls) - before <= 2, "a 429 stops the queue")
    reset()
    starts = []
    with patch.dict(http.PROVIDERS["cnbc"], min_interval=0.05), \
            patch.object(C, "_transport", side_effect=lambda *_: (starts.append(time.perf_counter()), io.BytesIO(b"{}"))[1]):
        threads = [threading.Thread(target=C.fetch, args=(cnbc._BARS + str(i),)) for i in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
    check(len(starts) == 4 and min(b - a for a, b in zip(starts, starts[1:])) > 0.03, "paced across both slots")
    http.reset_outbound()
    calls.clear()
    # The official route never touches CNBC.
    with patch.object(yield_store.YieldStore, "history", return_value="official"):
        check(load_yield("YIELD:US10Y", "2026-01-01", "2026-12-21", source="treasury", convention="par") == "official"
              and not calls, "official makes no CNBC request")

check(all(re.search(r"cnbc\.com/(quote-html-webservice|harmony/app/charts)/", url) for url in (cnbc._QUOTES, cnbc._BARS)), "policy paths")
pol = http.PROVIDERS["cnbc"]
check(pol["max_concurrency"] == 2 and pol["min_interval"] > 0 and pol["cooldown_on_429"] >= 60 and 429 not in pol["retry_on"], "bounded policy")
done("CNBC")
