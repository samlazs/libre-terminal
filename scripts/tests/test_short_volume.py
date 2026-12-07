"""/x/short_volume: FINRA Daily Reg SHO short volume (off-exchange TRF/ORF) and FINRA weekly ATS / non-ATS OTC volume,
each with daily Yahoo closes on a second axis. Every expected figure below is worked by hand from the fixture rows.

Daily (today = Sunday 2026-12-06, range 1M: rows from 2026-11-06; files read from 2026-10-06 for the 20-day average):
  every weekday file before 2026-12-04 has AAPL short 1000, total 2000 (50%); Thanksgiving 2026-11-26 has no file (404)
  2026-12-04: short 4818188.411926, exempt 24124, total 9920359.050926 (fractional-share prints)
    short % = 4818188.411926 / 9920359.050926 * 100 = 48.56874...
    non-short = 9920359.050926 - 4818188.411926 = 5102170.639
    20-day average on 2026-12-04 = (19 * 50 + 48.56874...) / 20 = 49.92843...
Weekly ATS/OTC (SPY): weeks starting Mondays 2026-10-26, 11-02, 11-09 (week ending the Friday, +4 days)
  ATS shares 1000 + 2000 (two rows for the week of 11-02 are summed) + 3000; non-ATS OTC 500, 700, 900
  close overlay: the Yahoo close on or before each Friday (11-06 has no close: 11-05 is used)
"""

import datetime as dt
import re
import urllib.parse

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import short_volume as SV

TODAY = dt.date(2026, 12, 6)
HOLIDAY = "20261126"
BIG = ("4818188.411926", "24124", "9920359.050926")


def near(a, b, tol=1e-9):
    return a is not None and b is not None and abs(a - b) < tol


# ---- the parser: pipe-delimited, header and the numeric trailer skipped, float volumes kept
SAMPLE = ("Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n"
          "20261204|AAPL|4818188.411926|24124|9920359.050926|B,Q,N\n"
          "20261204|MSFT|100|0|400|B,Q,N\n"
          "20261204|BAD|x|0|y|B\n"
          "garbage line\n"
          "12368\n")
m = SV.parse(SAMPLE)
check(set(m) == {"AAPL", "MSFT"}, f"header, malformed and trailer lines skipped ({sorted(m)})")
check(near(m["AAPL"][0], 4818188.411926) and near(m["AAPL"][1], 24124.0) and near(m["AAPL"][2], 9920359.050926),
      f"float volumes parsed as numbers ({m['AAPL']})")
check(SV.complete(SAMPLE) and not SV.complete(SAMPLE.rsplit("12368", 1)[0]), "a file is complete only with its row-count trailer")


def weekdays(a, b):
    d, out = a, []
    while d <= b:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def day_file(ymd):
    if ymd == "20261204":
        aapl = "|".join(BIG)
    else:
        aapl = "1000|10|2000"
    return (f"Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market\n{ymd}|AAPL|{aapl}|B,Q,N\n"
            f"{ymd}|MSFT|5|0|10|B,Q,N\n2\n")


def cdn(fail=(), missing=()):
    def answer(url):
        ymd = re.search(r"CNMSshvol(\d{8})\.txt", url).group(1)
        d = dt.date(int(ymd[:4]), int(ymd[4:6]), int(ymd[6:]))
        if ymd in fail:
            return "http5xx"
        if ymd in missing or ymd == HOLIDAY or d > dt.date(2026, 12, 4):
            return "http404"
        return day_file(ymd)
    return answer


CLOSES = {"AAPL": [("2026-12-03", 280.0), ("2026-12-04", 282.5)],
          "SPY": [("2026-10-30", 680.0), ("2026-11-05", 685.0), ("2026-11-13", 690.0)]}
saved_today, saved_hist = SV._today, C.history
SV._today = lambda: TODAY
HIST_CALLS = []


def fake_history(symbols, start, interval="1d"):
    HIST_CALLS.append((tuple(symbols), start))
    return {s: list(CLOSES.get(s, [])) for s in symbols}


C.history = fake_history


def regsho_files():
    return sorted(p.name for p in C.CACHE_DIR.glob("regsho_*.json")) if C.CACHE_DIR.exists() else []


def run(params, routes, clear_disk=True):
    C._cache.clear()
    if clear_disk:
        for f in regsho_files():
            (C.CACHE_DIR / f).unlink()
    with no_retry_delays(), serve(routes) as rec:
        out = C.dispatch("short_volume", dict(params))
    return out, rec


def cdn_calls(rec):
    return [u for u in rec.urls if "cdn.finra.org" in u]


try:
    # ---- daily: values, 20-day average, holiday fallback, disk cache of completed days only
    out, rec = run({"symbol": "AAPL", "mode": "daily", "range": "1M"}, {r"cdn\.finra\.org": cdn()})
    rows = out["results"]
    by = {r["date"]: r for r in rows}
    check(out.get("status") != "partial", f"a holiday and the unpublished days are not a partial answer ({out.get('status')}, {out.get('notes')})")
    check_as_of("short_volume", out, "2026-12-04", "AAPL daily")
    check(rows[0]["date"] >= "2026-11-06" and rows[-1]["date"] == "2026-12-04" and "2026-11-26" not in by,
          f"rows from the range start, chronological, no holiday row ({rows[0]['date']}..{rows[-1]['date']})")
    want = len(weekdays(dt.date(2026, 11, 6), dt.date(2026, 12, 4))) - 1       # Thanksgiving has no file
    check(len(rows) == want, f"one row per published trading day ({len(rows)} vs {want})")
    last = by["2026-12-04"]
    pct = 4818188.411926 / 9920359.050926 * 100
    check(abs(last["short_pct"] - 48.5687) < 1e-3 and near(last["short_pct"], pct), f"short % 48.5687 ({last['short_pct']})")
    check(near(last["non_short_volume"], 9920359.050926 - 4818188.411926, 1e-6), f"non-short volume 5102170.639 ({last['non_short_volume']})")
    check(near(last["short_exempt_volume"], 24124.0) and near(last["total_volume"], 9920359.050926), "exempt and total volume kept")
    check(near(last["short_pct_20d"], (19 * 50.0 + pct) / 20), f"20-day average (19 x 50 + {pct:.5f}) / 20 ({last['short_pct_20d']})")
    check(abs(last["short_pct_20d"] - 49.92844) < 1e-4, f"20-day average 49.9284 ({last['short_pct_20d']})")
    check(near(by["2026-12-03"]["short_pct"], 50.0) and near(by["2026-12-03"]["short_pct_20d"], 50.0), "earlier days: 50% and a 50% average")
    check(near(last["close"], 282.5) and near(by["2026-12-03"]["close"], 280.0) and by["2026-11-06"]["close"] is None,
          "close overlaid by date, blank where Yahoo has none")
    names = [s["name"] for s in out["sources"]]
    check("FINRA Reg SHO" in names and "Yahoo Finance" in names, f"sources: FINRA Reg SHO and Yahoo Finance ({names})")
    check("not net directional short positioning" in " ".join(out["notes"]) and "Reg SHO" in out["convention"],
          "the note says what off-exchange short volume is not")
    tr = {t["name"].split("  ")[0]: t for t in out["data"]}
    check({"Short volume", "Non-short volume", "Short % of volume", "Short % (20-day avg)", "Close"} <= set(tr),
          f"stacked short / non-short bars, short % and its 20-day average, close ({sorted(tr)})")
    check(out["layout"].get("barmode") == "stack" and tr["Close"].get("yaxis") == "y3" and out["layout"]["yaxis3"]["overlaying"] == "y2",
          "bars stacked; close on its own right-hand axis")
    check(out["controls"]["range"] == "1M" and out["controls"]["ranges"] == ["1M", "3M", "6M", "1Y"], "range chips")
    files = regsho_files()
    check("regsho_20261204.json" in files and f"regsho_{HOLIDAY}.json" not in files and "regsho_20261207.json" not in files,
          f"completed days saved on disk; a 404 never is ({len(files)} files)")
    first_calls = len(cdn_calls(rec))
    check(first_calls == len(weekdays(dt.date(2026, 10, 6), TODAY)), f"one request per weekday, none on weekends ({first_calls})")

    # ---- second request: completed days come from disk; only the days without a file are asked again
    out2, rec2 = run({"symbol": "AAPL", "mode": "daily", "range": "1M"}, {r"cdn\.finra\.org": cdn()}, clear_disk=False)
    again = sorted(re.search(r"(\d{8})\.txt", u).group(1) for u in cdn_calls(rec2))
    check(again == [HOLIDAY], f"saved days are not fetched again ({again})")
    check(out2["results"] == rows, "the same answer from the saved days")

    # ---- the current trading day not yet published (Monday 12-07 before 6 PM ET): latest published days, complete
    SV._today = lambda: dt.date(2026, 12, 7)
    out3, rec3 = run({"symbol": "AAPL", "range": "1M"}, {r"cdn\.finra\.org": cdn()})
    check(out3.get("status") != "partial" and out3["results"][-1]["date"] == "2026-12-04",
          f"today's missing file falls back to the last published day ({out3['results'][-1]['date']}, {out3.get('status')})")
    check(any("20261207" in u for u in cdn_calls(rec3)) and "regsho_20261207.json" not in regsho_files(), "today's 404 is never saved")
    SV._today = lambda: TODAY

    # ---- one file failing upstream: partial, named, not saved, the other days still drawn
    out4, _ = run({"symbol": "AAPL", "range": "1M"}, {r"cdn\.finra\.org": cdn(fail=("20261120",))})
    check(out4.get("status") == "partial" and "2026-11-20" not in {r["date"] for r in out4["results"]},
          f"an upstream failure marks the answer partial ({out4.get('status')})")
    check(any("2026-11-20" in n for n in out4.get("notes") or []) or "2026-11-20" in str(out4.get("missing") or out4),
          "the missing day is named")
    check("regsho_20261120.json" not in regsho_files() and "regsho_20261119.json" in regsho_files(),
          "the failed day is never saved; the good days are")

    # ---- the price history failing: volume still drawn, the answer partial, Yahoo not named as a source
    def boom(symbols, start, interval="1d"):
        raise C.CompositeError("Yahoo Finance returned no prices just now.", kind="upstream")
    C.history = boom
    out5, _ = run({"symbol": "AAPL", "range": "1M"}, {r"cdn\.finra\.org": cdn()})
    check(out5.get("status") == "partial" and len(out5["results"]) == want and all(r["close"] is None for r in out5["results"]),
          "closes failing: partial, volumes still there")
    check([s["name"] for s in out5["sources"]] == ["FINRA Reg SHO"], "Yahoo is not named when no close was used")
    C.history = fake_history

    # ---- a symbol FINRA never lists: not covered
    try:
        run({"symbol": "ZZZZ", "range": "1M"}, {r"cdn\.finra\.org": cdn()})
        check(False, "an unlisted symbol answered")
    except C.CompositeError as e:
        check(C.kind_of(e) == "not_covered", f"an unlisted symbol is not_covered ({C.kind_of(e)})")

    # ---- inputs
    for bad in ({"symbol": "AAPL", "mode": "hourly"}, {"symbol": "AAPL", "range": "5Y"}, {"symbol": ""}):
        try:
            run(bad, {})
            check(False, f"{bad} answered")
        except C.CompositeError as e:
            check(C.kind_of(e) == "input" and getattr(e, "status", None) == 400, f"{bad}: input error 400 ({C.kind_of(e)})")

    # ---- weekly ATS / non-ATS OTC
    ATS = [{"symbol": "SPY", "week_start_date": "2026-10-26", "share_quantity": 1000, "trade_quantity": 10, "tier": "NMS Tier 1"},
           {"symbol": "SPY", "week_start_date": "2026-11-02", "share_quantity": 1500, "trade_quantity": 15, "tier": "NMS Tier 1"},
           {"symbol": "SPY", "week_start_date": "2026-11-02", "share_quantity": 500, "trade_quantity": 5, "tier": "NMS Tier 1"},
           {"symbol": "SPY", "week_start_date": "2026-11-09", "share_quantity": 3000, "trade_quantity": 30, "tier": "NMS Tier 1"}]
    OTC = [{"symbol": "SPY", "week_start_date": "2026-10-26", "share_quantity": 500, "trade_quantity": 5},
           {"symbol": "SPY", "week_start_date": "2026-11-02", "share_quantity": 700, "trade_quantity": 7},
           {"symbol": "SPY", "week_start_date": "2026-11-09", "share_quantity": "900", "trade_quantity": 9}]

    def otc(ats_rows, otc_rows):
        def answer(url):
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
            if q.get("provider") != "finra" or q.get("symbol") != "SPY":
                return "http404"
            rows = ats_rows if q.get("is_ats") == "true" else otc_rows
            return rows if isinstance(rows, str) else {"results": rows}
        return answer

    out6, rec6 = run({"symbol": "SPY", "mode": "weekly_ats"}, {r"/equity/darkpool/otc": otc(ATS, OTC)})
    wk = out6["results"]
    check([r["week_ending"] for r in wk] == ["2026-10-30", "2026-11-06", "2026-11-13"], f"weeks end on the Friday ({[r['week_ending'] for r in wk]})")
    check([r["ats_shares"] for r in wk] == [1000.0, 2000.0, 3000.0] and [r["otc_shares"] for r in wk] == [500.0, 700.0, 900.0],
          f"ATS rows summed by week, non-ATS OTC beside ({[(r['ats_shares'], r['otc_shares']) for r in wk]})")
    check([r["total_shares"] for r in wk] == [1500.0, 2700.0, 3900.0], "total = ATS + non-ATS OTC")
    check([r["close"] for r in wk] == [680.0, 685.0, 690.0], "close on or before each Friday")
    check_as_of("short_volume", out6, "2026-11-13", "SPY weekly ATS")
    check(out6.get("status") != "partial" and out6["controls"]["range"] == "1Y", "complete; 1Y by default for the weekly view")
    lag = "2–4 week reporting lag"
    check(lag in out6["convention"] and any(lag in n for n in out6["notes"]), "the 2–4 week reporting lag is stated")
    check({s["name"] for s in out6["sources"]} == {"FINRA", "Yahoo Finance"}, f"sources ({out6['sources']})")
    check(all("tier=" not in u or "tier=T1" in u for u in rec6.urls), "tier 1 asked first")
    check(HIST_CALLS and HIST_CALLS[-1][0] == ("SPY",), "SPY closes asked")

    # non-ATS OTC failing: ATS still drawn, partial
    out7, _ = run({"symbol": "SPY", "mode": "weekly_ats", "range": "1Y"}, {r"/equity/darkpool/otc": otc(ATS, "http5xx")})
    check(out7.get("status") == "partial" and [r["ats_shares"] for r in out7["results"]] == [1000.0, 2000.0, 3000.0]
          and all(r["otc_shares"] is None for r in out7["results"]), f"non-ATS failing: partial, ATS kept ({out7.get('status')})")
    # nothing reported in any tier: not covered
    try:
        run({"symbol": "SPY", "mode": "weekly_ats"}, {r"/equity/darkpool/otc": otc([], [])})
        check(False, "no weeks answered")
    except C.CompositeError as e:
        check(C.kind_of(e) == "not_covered", f"no FINRA weeks: not_covered ({C.kind_of(e)})")
finally:
    SV._today, C.history = saved_today, saved_hist

# ---- listings elsewhere: not covered, before any request
refused("short_volume", {"symbol": "SAP.DE"}, "not_covered")
refused("short_volume", {"symbol": "7203.T"}, "not_covered")
refused("short_volume", {"symbol": "RY.TO", "mode": "weekly_ats"}, "not_covered")

done("test_short_volume")
