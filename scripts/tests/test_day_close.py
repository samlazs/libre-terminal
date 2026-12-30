"""A session missing from Yahoo's daily bars (terminal/day_close.py, its place in run_backend.py and in the shared price history).

The answers are Yahoo's own of 2026-12-23, when it had no bar for 2026-12-22 (fixtures/yahoo). The official closes of 2026-12-22 used here
come from Nasdaq's price history: NVDA 134.93, SPY 728.70, STX 588.95 (Yahoo's quote says 588.19: less the dividend of 0.76)."""

import copy
import datetime as dt
import json
import pathlib
import sys
from unittest.mock import patch

from _common import TMP_LOCAL, check, done
from _fixtures import fixture

import composite as C
import day_close as D

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import run_backend as rb  # noqa: E402

FIX = fixture("yahoo", "missing_session_2026_12_23")
LAST, LOST, BEFORE = "2026-12-23", "2026-12-22", "2026-12-21"


def chart(symbol):
    return copy.deepcopy(FIX["charts"][symbol])


def near(a, b, tol=1e-4):
    return a is not None and b is not None and abs(a - b) <= tol * abs(b)


def asked(symbol, **meta):
    c = chart(symbol)
    c["meta"].update(meta)
    return D.put_back(c)


# ---- the close the quote counts from
for sym, close in (("NVDA", 134.93), ("SPY", 728.70), ("RY.TO", 259.70), ("PLUG", 1.09), ("^GSPC", 7318.07), ("^HSI", 22230.68), ("^AXJO", 8890.6), ("^N225", 61013.6), ("^GDAXI", 25939.93)):
    rows, ask = asked(sym)
    check(ask and ask.day == LOST and near(ask.close, close, 2e-6) and D.agrees(ask, FIX["hourly"].get(sym) or {"timestamp": [chart(sym)["timestamp"][-2]], "close": [close]}), f"{sym}: 2026-12-22 closed at {close}: {ask}")
check(FIX["charts"]["^HSI"]["meta"]["regularMarketPrice"] == 22593.49 and FIX["spark_1d"]["^HSI"]["chartPreviousClose"] == 22006.6, "chartPreviousClose of ^HSI is that of 2026-12-18: never used alone")
check(D.previous(198.28, 0.77, 0.375) == 197.54, "after hours the change drifts and the percent does not (IWN)")
check(D.previous(0.0) is None and D.previous(10, 1, None) is None and D.previous(10, None, -100) is None, "no percent, no close")
check(D.previous(7361.45, 43.38, 0.593) == 7318.07, "above 200 the change is the sharper of the two")
check(asked("^N225")[0] and list(asked("^N225")[0].values()) == [60196.63] and list(asked("7203.T")[0].values()) == [3595.0], "the quoted session itself has its close too, when only that is empty")

# ---- nothing is put back where nothing is missing, or nobody knows
for sym, why in (("SAP.DE", "every bar is there"), ("ES=F", "a future with every bar"), ("EURUSD=X", "currencies have closes of their own"), ("BTC-USD", "a coin"), ("CRMT", "no longer trades: no bar at all")):
    check(asked(sym) == ({}, None), f"{sym}: {why}")
check(asked("SXR8.DE")[1] is None, "two older empty bars: the quote says nothing about them")
for sym, close in (("STX", 588.95), ("NVDS", 26.64)):
    rows, ask = asked(sym)
    check(ask and ask.close < close and not D.agrees(ask, FIX["hourly"][sym]), f"{sym} was ex-dividend: Yahoo's previous close {ask.close} is not the close {close}")
check(asked("IRE") == ({}, None), "a reverse split on the day: the two sides are not compared")
flat = asked("DWAW")[1]
check(flat and flat.limit == 0 and D.agrees(flat, FIX["hourly"]["DWAW"]) and not D.agrees(flat._replace(close=43.80), FIX["hourly"]["DWAW"]), "a quote without a change needs the very same price")
fund = asked("VTSAX")
check(list(fund[0].values()) == [174.84] and chart("VTSAX")["timestamp"][next(iter(fund[0]))] == chart("VTSAX")["timestamp"][-2] and fund[1] is None, "a fund's value published on the morning of the 23rd is that of the 22nd")

zeros = chart("^STOXX50E")              # in the evening Yahoo gave the day's bar as 0, 0, 0 and its close of 6241.50: read as no bar at all
check(D.bare(zeros) == {5: 6241.5} and D.bare(chart("NVDA")) == {} and D.bare(chart("EURUSD=X")) == {}, "a bar with a close and nothing else is still a session")
zeros["indicators"]["quote"][0]["close"][-1] = zeros["indicators"]["quote"][0]["close"][-3]
zeros["indicators"]["quote"][0]["close"][-2] = zeros["indicators"]["quote"][0]["close"][-3]
check(D.bare(zeros) == {}, "one that repeats the close before may be a holiday's")


zeros = chart("^STOXX50E")
zeros["indicators"]["quote"][0]["close"][-1] = 6173.03
check(D.bare(zeros, {4: 6173.03}) == {}, "nor one that repeats the close put back before it")
zeros["meta"].update(regularMarketPrice=6173.03, regularMarketTime=zeros["timestamp"][-2] + 30000)
check(D.bare(zeros) == {}, "nor a bar newer than the quote")


def penny(before, lost, last):
    """PLUG's answer at the prices of a stock under five cents."""
    c = chart("PLUG")
    c["indicators"]["quote"][0]["close"][-3:] = [before, None, last]
    c["meta"].update(regularMarketPrice=last, fulldayPrice=last, fulldayChange=round(last - lost, 6), regularMarketChangePercent=round((last / lost - 1) * 100, 3), priceHint=4)
    return c


for before, lost, last in ((0.0010, 0.0014, 0.0012), (0.0100, 0.0105, 0.0110)):
    ask = D.put_back(penny(before, lost, last))[1]
    check(ask and near(ask.close, lost), f"under five cents half a tenth of a cent is no rounding: {ask}")
    lost_day = {"timestamp": [chart("PLUG")["timestamp"][-2]]}
    check(D.agrees(ask, {**lost_day, "close": [lost]}) and not D.agrees(ask, {**lost_day, "close": [before]}), "and the hourly price must be as near")
paid_today = chart("STX")
paid_today.setdefault("events", {}).setdefault("dividends", {})["now"] = {"date": paid_today["timestamp"][-1], "amount": 0.76}
check(not D.agrees(D.put_back(paid_today)[1], FIX["hourly"]["STX"]), "a dividend Yahoo lists for the day itself: the reduced close is not taken either")
since_1927 = chart("^GSPC")
since_1927["timestamp"] = [-1325583000, *since_1927["timestamp"][1:]]
check(D.put_back(since_1927)[1].close == 7318.07, "a chart that starts in 1927 (Windows cannot convert its first days)")

# holidays: Yahoo sends an empty bar for some (^VIX on 2026-01-19), the quote then counts from the close before
hol = chart("NVDA")
hol["meta"].update(regularMarketPrice=138.981, regularMarketChangePercent=(138.981 / 141.44 - 1) * 100, fulldayChange=138.981 - 141.44, fulldayPrice=138.981)
check(D.put_back(hol) == ({}, None), "an empty bar on a holiday stays empty")
check(not D.agrees(asked("NVDA")[1], {"timestamp": FIX["charts"]["NVDA"]["timestamp"][-1:], "close": [134.93]}), "no hourly price on that day: it was not a session")
sunday = chart("DX-Y.NYB")
check(D.put_back(sunday)[1].day == LOST and all(dt.date.fromisoformat(d).weekday() < 5 for d in (D.put_back(sunday)[1].day,)), "a Sunday evening bar is no session")
evening = int(dt.datetime(2026, 12, 23, 23, 30, tzinfo=dt.timezone.utc).timestamp())
check(asked("DX-Y.NYB", regularMarketTime=evening) == ({}, None) and D.quoted({**FIX["charts"]["ES=F"]["meta"], "regularMarketTime": evening}) is None, "from 17:00 New York a future trades for the next day: its quote is not dated here")
early = asked("NVDA", regularMarketTime=int(dt.datetime(2026, 12, 21, 21, 0, tzinfo=dt.timezone.utc).timestamp()))
check(early == ({}, None), "a quote of an older session says nothing about the ones after it")
split = chart("NVDA")
split["events"] = {"splits": {"x": {"date": split["timestamp"][-1], "numerator": 2, "denominator": 1, "splitRatio": "2:1"}}}
check(D.put_back(split) == ({}, None), "a split between the two closes: not put back")
due = chart("NVDA")
due["events"] = {"dividends": {str(i): {"date": due["timestamp"][-1] - 91 * 86400 * i, "amount": 0.30} for i in (1, 2, 3)}}
check(D.put_back(due)[1].limit == 0.15 and asked("NVDA")[1].limit < 0.6, "a dividend is due: less than half of it may separate the hourly price from the close")

# ---- kept on disk until Yahoo sends the real one
path = TMP_LOCAL / "put-back.json"
kept = D.Kept(path)
kept.set("NVDA", {LOST: 134.93, "2020-01-02": 1.0})
check(D.Kept(path).of("NVDA") == {LOST: 134.93}, "remembered across a restart, old ones dropped")
nextday = chart("NVDA")                       # the 24th: the header now counts from the 23rd, the 22nd is still empty
nextday["timestamp"] = [*nextday["timestamp"], nextday["timestamp"][-1] + 86400]
for f, v in nextday["indicators"]["quote"][0].items():
    v.append(v[-1])
nextday["meta"].update(regularMarketTime=nextday["timestamp"][-1] + 3600)
check(D.put_back(nextday, D.Kept(path))[0] == {6: 134.93}, "the next day it is still there")
nextday["events"] = {"splits": {"x": {"date": nextday["timestamp"][-1]}}}
check(D.put_back(nextday, D.Kept(path))[0] == {}, "but not across a split")
real = chart("NVDA")
real["indicators"]["quote"][0]["close"][-2] = 134.95
check(D.put_back(real, D.Kept(path)) == ({}, None) and D.Kept(path).of("NVDA") == {}, "Yahoo's own close is never touched, and the kept one is dropped")
path.write_text("not json", encoding="utf-8")
check(D.Kept(path).of("NVDA") == {}, "a damaged file is an empty one")

# ---- the data service: every Yahoo daily bar passes yfinance's parse_quotes
import openbb_yfinance.utils.helpers as yh  # noqa: E402
import pandas as pd  # noqa: E402
from yfinance import utils as yfu  # noqa: E402

requests = []


def hourly(symbols):
    requests.append(list(symbols))
    return {s: FIX["hourly"].get(s) for s in symbols}


def raw_download(symbol, start_date=None, end_date=None, interval="1d", *a, **k):
    """What openbb's yf_download makes of the parsed bars: rows without an open are dropped."""
    parts = []
    for s in symbol.split(","):
        f = yfu.parse_quotes(chart(s)).dropna(how="all").reset_index()
        f.columns = [str(x).lower().replace(" ", "_") for x in f.columns]
        f = f.rename(columns={"index": "date"}).drop(columns=["adj_close"])
        parts.append(f[f["open"] > 0].assign(date=lambda x: x["date"].dt.strftime("%Y-%m-%d"), symbol=s))
    return pd.concat(parts, ignore_index=True)


saved = yfu.parse_quotes, yh.yf_download
try:
    rb.install_yfinance_null_close_fix([])
    yh.yf_download = raw_download
    kept = D.Kept(TMP_LOCAL / "backend-kept.json")
    fix = rb.install_missing_sessions([], kept, hourly)
    frame = yh.yf_download("NVDA,SPY,STX,SAP.DE,^HSI", interval="1d")
    closes = {s: dict(zip(g["date"], g["close"], strict=True)) for s, g in frame.groupby("symbol")}
    check(len(requests) == 1 and sorted(requests[0]) == ["NVDA", "SPY", "STX", "^HSI"], f"one request for the symbols with a gap: {requests}")
    check(closes["NVDA"][LOST] == 134.93 and closes["SPY"][LOST] == 728.7 and near(closes["^HSI"][LOST], 22230.68, 2e-6) and near(closes["^HSI"][LAST], 22593.49, 1e-6), "the missing session is back")
    check(LOST not in closes["STX"] and closes["STX"][BEFORE], "the ex-dividend one is not")
    row = frame[(frame["symbol"] == "NVDA") & (frame["date"] == LOST)].iloc[0]
    check(all(pd.isna(row[k]) for k in ("open", "high", "low", "volume")) and pd.notna(frame[(frame["symbol"] == "NVDA") & (frame["date"] == LAST)].iloc[0]["open"]), "its open, high, low and volume stay unknown")
    yh.yf_download("NVDA,SPY,STX,SAP.DE,^HSI", interval="1d")
    check(len(requests) == 1, "asked again: nothing to ask, the closes are kept and the refusal remembered")
    zero = yh.yf_download("^STOXX50E", interval="1d")
    check(zero["date"].iloc[-1] == LAST and zero["close"].iloc[-1] == 6241.5 and pd.isna(zero["open"].iloc[-1]), "a bar without an open is kept, its open unknown")
    requests[:] = requests[:1]
    single = yfu.parse_quotes(chart("PLUG"))          # the TradingView chart reads a ticker on its own
    check(len(requests) == 2 and float(single["Close"].iloc[-2]) == 1.09 and float(single["Adj Close"].iloc[-2]) == 1.09, "a ticker read on its own is checked at once")
    fix.get = lambda symbols: 1 / 0
    fix.kept = D.Kept()
    broken = yh.yf_download("NVDA", interval="1d")
    check(LOST not in set(broken["date"]) and LAST in set(broken["date"]), "no hourly prices: the day stays empty")
    fix.get = hourly
    check(LOST in set(yh.yf_download("NVDA", interval="1d")["date"]), "and is asked again the next time")

    # B-S2: interleaved 1h / normal 1d parse_quotes (same thread or concurrent thread) must not wipe filled and leak flat OHLC + volume=0
    import threading
    t1 = int(dt.datetime(2026, 12, 21, 14, 30, tzinfo=dt.timezone.utc).timestamp())
    t2 = int(dt.datetime(2026, 12, 22, 14, 30, tzinfo=dt.timezone.utc).timestamp())
    t3 = int(dt.datetime(2026, 12, 23, 14, 30, tzinfo=dt.timezone.utc).timestamp())
    iso_fix = rb.MissingSessions(D.Kept(None), get=lambda syms: {})
    iso_fix.kept.set("AAPL", {"2026-12-22": 255.0})
    chart_1d = {"meta": {"symbol": "AAPL", "dataGranularity": "1d", "instrumentType": "EQUITY", "exchangeTimezoneName": "America/New_York"},
                "timestamp": [t1, t2, t3],
                "indicators": {"quote": [{"open": [250.0, None, 256.0], "high": [252.0, None, 258.0], "low": [249.0, None, 255.0],
                                          "close": [251.0, None, 257.0], "volume": [100, None, 120]}]}}
    chart_1h = {"meta": {"symbol": "AAPL", "dataGranularity": "1h", "instrumentType": "EQUITY", "exchangeTimezoneName": "America/New_York"},
                "timestamp": [t3],
                "indicators": {"quote": [{"open": [256.0], "high": [258.0], "low": [255.0], "close": [257.0], "volume": [120]}]}}
    chart_1d_ok = {"meta": {"symbol": "AAPL", "dataGranularity": "1d", "instrumentType": "EQUITY", "exchangeTimezoneName": "America/New_York"},
                   "timestamp": [t3],
                   "indicators": {"quote": [{"open": [256.0], "high": [258.0], "low": [255.0], "close": [257.0], "volume": [120]}]}}
    iso_fix.fill(chart_1d)
    iso_fix.fill(chart_1h)
    other_thread = threading.Thread(target=lambda: iso_fix.fill(chart_1d_ok))
    other_thread.start()
    other_thread.join()
    df_aapl = pd.DataFrame({"date": ["2026-12-21", "2026-12-22", "2026-12-23"], "open": [250.0, 255.0, 256.0],
                            "high": [252.0, 255.0, 258.0], "low": [249.0, 255.0, 255.0],
                            "close": [251.0, 255.0, 257.0], "volume": [100.0, 0.0, 120.0]})
    tidied = iso_fix.tidy(df_aapl, ["AAPL"], [])
    mid = tidied[tidied["date"] == "2026-12-22"].iloc[0]
    check(all(pd.isna(mid[k]) for k in ("open", "high", "low", "volume")) and mid["close"] == 255.0,
          f"B-S2: interleaved 1h and concurrent 1d fills preserve NaN blanking of flat OHLC/volume ({mid.to_dict()})")
finally:
    yfu.parse_quotes, yh.yf_download = saved

# ---- quotes: the previous close of a quote card
hsi = {"regularMarketPrice": 22593.49, "regularMarketChange": 362.81055, "regularMarketChangePercent": 1.6320263, "regularMarketPreviousClose": 22006.6, "previousClose": 22006.6, "quoteType": "INDEX"}
rec = rb.yahoo_quote_record(hsi, [])
check(rec["previousClose"] == 22230.6795 and near(rec["change_percent"], 0.016320263) and near(rb.index_snapshot_row("HSI", hsi)["price_change_percent"], 1.6320263), "^HSI: +1.63%, not +2.67% from an older close")
cheap = {"regularMarketPrice": 0.30, "regularMarketChange": 0.006, "regularMarketChangePercent": 2.040816, "regularMarketPreviousClose": 0.299, "previousClose": 0.299, "quoteType": "EQUITY"}
check(rb.yahoo_quote_record(cheap, [])["previousClose"] == 0.294, "half a cent is no rounding for a stock at 30 cents")
tiny = {"regularMarketPrice": 0.0001, "regularMarketChange": 0.00006, "regularMarketChangePercent": 150.0, "regularMarketPreviousClose": 0.00005, "previousClose": 0.00005, "quoteType": "EQUITY"}
check(near(rb.yahoo_quote_record(tiny, [])["previousClose"], 0.00004), "nor a hundredth of a cent for one below it")
coin = {"regularMarketPrice": 46910.09, "regularMarketChange": 1655.3, "regularMarketChangePercent": 3.6577542, "previousClose": 47973.51, "quoteType": "CRYPTOCURRENCY"}
check(rb.yahoo_quote_record(coin, [])["previousClose"] == 47973.51, "a coin's change runs over 24 hours: its previous close stays")

# ---- the shared history: a change over a gap nobody explained is not shown
C.reset_runtime_caches()
gone = [("2026-12-18", 141.22), (BEFORE, 141.44), (LAST, 138.981)]
flatday = [("2026-12-18", 50.0), (BEFORE, 141.44), (LAST, 138.981)]
same = {"timestamp": FIX["spark_1d"]["NVDA"]["timestamp"], "close": [138.981], "chartPreviousClose": 141.44, "fulldayPrice": 138.981, "fulldayChange": -2.459}
# whose quote counts from the close before the gap (a holiday): (symbol, Yahoo's answer, last close, the close before, dividend)
KL = {"timestamp": [1797987600], "close": [9.96], "chartPreviousClose": 10.0, "fulldayPrice": 9.96, "fulldayChange": -0.04, "fulldayChangePercent": -0.4}
FUND = {"timestamp": [], "close": None, "chartPreviousClose": 176.19, "fulldayPrice": 174.84, "fulldayChange": -1.35, "fulldayChangePercent": -0.766}
NZ = {"timestamp": [1798064737], "close": [49.68], "chartPreviousClose": 49.45, "fulldayPrice": 49.68, "fulldayChange": 0.23, "fulldayChangePercent": 0.465}
STALE = {**same, "fulldayPrice": 139.4, "fulldayChange": 4.47}
for sym, q, last, before, paid, want, why in (
        ("1155.KL", KL, 9.96, 10.0, 0, True, "an exchange whose zone is not known here"), ("1155.KL", KL, 9.96, 9.9, 0, False, "but not from another close"),
        ("FPH.NZ", {**NZ, "timestamp": [1798064737 - 86400]}, 49.68, 49.45, 0, True, "New Zealand is a day ahead"),
        ("VTSAX", FUND, 174.84, 176.19, 0, True, "a fund's quote has no time: its value is that of the last bar"), ("VTSAX", FUND, 175.5, 176.19, 0, False, "or of another day"),
        ("HOL", same, 138.981, 141.94, 0.5, True, "ex-dividend on the first session after the holiday"), ("HOL", same, 138.981, 141.44, 0.5, False, "a dividend that hides a real change of as much"),
        ("^NDX", {**same, "timestamp": [1798063200 - 86400]}, 138.981, 141.44, 0, False, "the evening quote of the day before in New York is no quote of this day"),
        ("^NDX", {**same, "timestamp": [1798064159]}, 138.981, 141.44, 0, True, "this day's is"), ("HOL", same, 138.981, 141.94, 0, False, "without the dividend it is another close"),
        ("NVDA", STALE, 138.981, 141.44, 0, False, "chartPreviousClose alone proves nothing"), ("NVDA", {**same, "timestamp": [FIX["spark_1d"]["NVDA"]["timestamp"][0] - 86400]}, 138.981, 141.44, 0, False, "a quote of another day"),
        ("PENNY", {**same, "fulldayPrice": 0.0012, "fulldayChange": -0.0002, "fulldayChangePercent": -14.286}, 0.0012, 0.0010, 0, False, "a tenth of a cent is a lot under five cents")):
    check(D.counts_from(sym, q, LAST, last, before, paid) is want, f"{sym}: {why}")
with patch.object(C, "fetch", return_value={"NVDA": FIX["spark_1d"]["NVDA"], "HOL": same}) as fetch:
    got = C.unknown_day_base({"NVDA": gone, "HOL": flatday, "FULL": [(LOST, 1.0), (LAST, 2.0)], "BTC-USD": [(BEFORE, 1.0), (LAST, 2.0)], "EURUSD=X": gone, "GBPUSD=X": [("2026-12-24", 1.0), ("2026-12-28", 1.1)], "WK": [("2026-12-18", 1.0), (BEFORE, 2.0)]})
    check(got == {"NVDA": (LAST, None), "BTC-USD": (LAST, None), "EURUSD=X": (LAST, None)}, f"a holiday (the quote counts from the same close), Christmas and weekends are no gaps: {got}")
    check(fetch.call_count == 1 and "HOL" in fetch.call_args[0][0] and "FULL" not in fetch.call_args[0][0], "one request, for the symbols with a gap")
    C.unknown_day_base({"HOL": flatday})
    check(fetch.call_count == 1, "a holiday is asked about once")
with patch.object(C, "fetch", side_effect=C.CompositeError("down")):
    check(C.unknown_day_base({"NEW": gone}) == {"NEW": (LAST, None)}, "without an answer the change is not known")
paid_hist = C.PriceHistory({"EXDIV": [(BEFORE, 141.94), (LAST, 138.981)]})
paid_hist.divs["EXDIV"] = {LAST: 0.5}
with patch.object(C, "fetch", return_value={"EXDIV": same}):
    check("EXDIV" not in C.unknown_day_base(paid_hist, paid_hist.divs), "a holiday before an ex-dividend day")
check(C.day_base(gone, (LAST, None)) is None and C.day_base(gone) == 141.44 and C.day_base(gone, (BEFORE, None)) == 141.44 and C.day_return(gone, (LAST, None)) is None, "day_base: never an older close")

hist = C.PriceHistory({"NVDA": gone, "SPY": [(LOST, 728.7), (LAST, 732.91)], "^TNX": gone})
hist.prev_close = {"NVDA": (LAST, None), "^TNX": (LAST, None)}
with patch.object(C, "history", return_value=hist), patch.object(C, "_meta", return_value={}), patch.object(C, "_today", return_value=dt.date(2026, 12, 23)):
    for view in ("board", "watchlist"):
        out = C.dispatch(view, {"symbols": "NVDA,SPY,^TNX"})
        rows = {r["symbol"]: r for r in out["results"]}
        check(rows["NVDA"]["chg"] is None and rows["NVDA"]["chg_pct"] is None and rows["NVDA"]["price"] == 138.981 and rows["^TNX"]["chg"] is None and near(rows["SPY"]["chg_pct"], 732.91 / 728.7 - 1), f"{view}: no 1D for NVDA, its price stays")
        check("No 1D change for NVDA, ^TNX: the close before 2026-12-23 could not be confirmed (Yahoo Finance's last one is of 2026-12-21)" in out["warning"], f"{view} says why: {out.get('warning')}")
    bars = C.dispatch("perf_bars", {"symbols": "NVDA,SPY", "period": "1D"})
    check(bars["data"][0]["y"] == ["SPY"] and "NVDA" in bars["warning"], "bars: left out and named")
    line = C.dispatch("performance", {"symbols": "NVDA,SPY", "period": "1D"})
    check(len(line["data"]) == 1 and "NVDA" in line["warning"], "performance: left out and named")
    import heatmap
    check(heatmap._returns(["NVDA", "SPY"], "1D")[0]["NVDA"][0] is None and heatmap._returns(["NVDA"], "1M")[0]["NVDA"][1] == 138.981, "heat map: no return for the day")
    with patch.object(heatmap, "_caps", return_value=({"NVDA": 5.0, "SPY": 5.0}, {})), patch.object(heatmap, "LEADERS", ["NVDA", "SPY", "NONE"]), patch.object(heatmap, "SECTOR_OF", {}):
        notes = heatmap.heatmap(period="1D")["notes"]
        check(notes == ["Left out (the close of the session before could not be confirmed): NVDA", "Left out (no return or market cap right now): NONE"], f"heat map says why: {notes}")

# ---- risk: a return over the gap is never set against another symbol's one-day return
import risk  # noqa: E402

days = [(dt.date(2026, 9, 1) + dt.timedelta(days=i)).isoformat() for i in range(60) if (dt.date(2026, 9, 1) + dt.timedelta(days=i)).weekday() < 5]
market = [(d, 100 * 1.01 ** (i % 3) * (3 if i == 30 else 1)) for i, d in enumerate(days)]
holed = [row for i, row in enumerate(market) if i != 30]
al, common = risk._aligned({"A": market, "B": holed}, "daily")
check(al["A"] == al["B"] and days[31] not in common and days[32] in common, "correlation: only returns over the same days")
with patch.object(C, "history", lambda syms, start: C.PriceHistory({"A": market, "B": holed})), patch.object(C, "_fred", return_value=({"DGS3MO": []}, {})):
    check(risk.risk_stats("B", benchmark="A", freq="daily", today=dt.date(2026, 11, 1))["results"][0]["beta"] == 1.0, "beta: the same")

# ---- the copy on disk: one saved before gaps were checked shows no change; a later full answer replaces it
C.reset_runtime_caches()
file = C._sym_hist_path("DISKGAP")
file.parent.mkdir(parents=True, exist_ok=True)
file.write_text(json.dumps({"t": C.time.time() - 600, "start": "2026-12-01", "rows": [list(r) for r in gone], "divs": {}}), encoding="utf-8")
check(C._sym_hist_load("DISKGAP", "1d") is None, "reject an unversioned series with an unconfirmed gap")
with patch.object(C, "api", return_value=[dict(date=d, close=x) for d, x in gone]), patch.object(C, "fetch", return_value={}):
    h = C.history(["DISKGAP"], dt.date(2026, 12, 1))
    check(h.prev_close["DISKGAP"] == (LAST, None), "an old copy with a gap: no change over it")
C._sym_hist_save("DISKGAP", "1d", "2026-12-01", [*gone[:2], (LOST, 134.93), gone[2]], {})
saved_file = json.loads(file.read_text(encoding="utf-8"))
check([LOST, 134.93] in saved_file["rows"] and "pc" not in saved_file, "the next answer fills it")
C._sym_hist_save("DISKGAP", "1d", "2026-12-01", [*gone[:2], (LOST, 134.95), gone[2]], {})
check([LOST, 134.95] in json.loads(file.read_text(encoding="utf-8"))["rows"], "and Yahoo's own close replaces the one put back")
file.unlink()
C.reset_runtime_caches()

done("test_day_close")
