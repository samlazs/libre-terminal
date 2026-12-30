"""Company > Estimates: the earnings scorecard, EPS surprise history and consensus table.

Two moments of one report are replayed with hand-made data shaped like the live answers of 2026-11-17 (NVDA):
the report day before Yahoo posts the actual (results pending, after-hours reaction), and the day after (Yahoo's
history has the actual, its estimates have rolled to the next quarter, its calendar still shows the old date).
Expected values are worked out by hand."""

import datetime as dt
import os
import urllib.parse

from _common import check, done

import composite as c

D = "2026-11-17"
HIST = [{"date": "2026-08-26", "eps_actual": 2.22, "eps_estimated": 2.09}, {"date": "2026-05-20", "eps_actual": 1.87, "eps_estimated": 1.77},
        {"date": "2026-02-25", "eps_actual": 1.62, "eps_estimated": 1.54}, {"date": "2025-11-19", "eps_actual": 1.30, "eps_estimated": 1.26},
        {"date": "2013-05-09", "eps_actual": None, "eps_estimated": None}]
EPS = [{"period": "0q", "methodology": "nongaap", "end_date": "2026-10-25", "mean": 2.47313, "low": 2.25754, "high": 2.7, "number_of_analysts": 41, "year_ago_eps": 1.3, "growth": 0.9024, "currency": "USD"},
       {"period": "+1q", "methodology": "nongaap", "mean": 2.7613, "low": 2.44049, "high": 3.117, "number_of_analysts": 43, "year_ago_eps": 1.62, "growth": 0.7045, "currency": "USD"},
       {"period": "0y", "mean": 9.33622, "low": 8.78387, "high": 10.1, "number_of_analysts": 52, "year_ago_eps": 4.77, "growth": 0.9573, "currency": "USD"},
       {"period": "+1y", "mean": 15.86485, "low": 11.85, "high": 18.746, "number_of_analysts": 53, "year_ago_eps": 9.33622, "growth": 0.6993, "currency": "USD"}]
REV = [{"period": "0q", "mean": 108.71e9, "low": 100.481e9, "high": 116.251e9, "number_of_analysts": 42, "growth": 0.907, "currency": "USD"},
       {"period": "+1q", "mean": 124.887e9, "low": 111.913e9, "high": 138.49e9, "number_of_analysts": 43, "growth": 0.8331, "currency": "USD"},
       {"period": "0y", "mean": 411.95e9, "low": 390.23e9, "high": 426.885e9, "number_of_analysts": 55, "growth": 0.9077, "currency": "USD"},
       {"period": "+1y", "mean": 688.737e9, "low": 506.483e9, "high": 778.471e9, "number_of_analysts": 57, "growth": 0.6719, "currency": "USD"}]
TREND = [{"period": "0q", "current": 2.47313, "days_ago_7": 2.4737, "days_ago_30": 2.47325, "days_ago_60": 2.47356, "days_ago_90": 2.35462},
         {"period": "+1q", "current": 2.7613, "days_ago_7": 2.74979, "days_ago_30": 2.74622, "days_ago_60": 2.74295, "days_ago_90": 2.66539},
         {"period": "0y", "current": 9.33622, "days_ago_7": 9.31674, "days_ago_30": 9.31242, "days_ago_60": 9.30713, "days_ago_90": 8.96377},
         {"period": "+1y", "current": 15.86485, "days_ago_7": 15.92806, "days_ago_30": 15.9146, "days_ago_60": 15.68263, "days_ago_90": 12.85483}]
REVS = [{"period": "0q", "up_last_7_days": 0, "up_last_30_days": 0, "down_last_7_days": 1, "down_last_30_days": 1},
        {"period": "+1q", "up_last_7_days": 0, "up_last_30_days": 0, "down_last_7_days": 1, "down_last_30_days": 1},
        {"period": "0y", "up_last_7_days": 2, "up_last_30_days": 2, "down_last_7_days": 0, "down_last_30_days": 0},
        {"period": "+1y", "up_last_7_days": 3, "up_last_30_days": 7, "down_last_7_days": 0, "down_last_30_days": 0}]
CAL = {"earnings_date": D, "earnings_average": 2.47313, "earnings_low": 2.25754, "earnings_high": 2.7,
       "revenue_average": 108.71e9, "revenue_low": 100.481e9, "revenue_high": 116.251e9}
INC = [{"period_ending": "2026-07-26", "total_revenue": 96.221e9}, {"period_ending": "2026-04-26", "total_revenue": 81.615e9}]
CLOSES = [("2025-11-18", 100.0), ("2025-11-19", 100.0), ("2025-11-20", 104.0), ("2026-02-24", 150.0), ("2026-02-25", 151.0), ("2026-02-26", 141.0),
          ("2026-05-19", 160.0), ("2026-05-20", 160.0), ("2026-05-21", 168.0), ("2026-08-25", 180.0), ("2026-08-26", 181.0), ("2026-08-27", 172.0),
          ("2026-11-16", 156.14), ("2026-11-17", 155.46)]
RELEASE = {"url": "https://www.sec.gov/Archives/edgar/data/1045810/0001045810-26-000088-index.htm", "filed": "2026-11-17T21:20:51.000Z", "date": D}

state = {}


def install(raw, closes, last, release=RELEASE, chart=None, chain=None):
    c._est_raw = lambda sym: raw
    c._report_info = lambda sym, date: {"timing": "after-hours", "period": "2026-10"} if date == D else {}
    c._earnings_release = lambda sym, date: release if release and release["date"] == date else None
    c._last_price = lambda sym: last
    c.history = lambda syms, start, interval="1d": c.PriceHistory({s: list(closes) for s in syms})
    c._yahoo_quarter_chart = chart if callable(chart) else (lambda sym: chart)
    c._options_chain = chain if callable(chain) else (lambda sym: chain)


saved = c._est_raw, c._report_info, c._earnings_release, c._last_price, c.history, c._today
saved_chart = c._yahoo_quarter_chart
saved_chain = c._options_chain
try:
    c._cache.clear()
    # ---- report day, results not yet in Yahoo's history
    install({"hist": HIST, "cal": CAL, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC}, CLOSES, ("2026-11-17T17:35:00", 161.5))
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 17))
    lt = m["latest"]
    check(lt["date"] == D and lt["pending"] and lt["timing"] == "after-hours" and lt["quarter"] == "2026-10", "report day: the latest report is today's, results pending")
    check((lt["eps"]["est"], lt["eps"]["low"], lt["eps"]["high"], lt["eps"]["n"], lt["eps"]["actual"]) == (2.47313, 2.25754, 2.7, 41, None), "EPS: consensus 2.47 (2.26-2.70, 41), no actual yet")
    check((lt["rev"]["est"], lt["rev"]["n"], lt["rev"]["actual"]) == (108.71e9, 42, None), "revenue: consensus 108.71B (42), no actual yet")
    check(lt["release"]["url"] == RELEASE["url"], "press release: today's 8-K (Item 2.02)")
    r = lt["reaction"]
    check(r["base_date"] == D and r["base"] == 155.46 and r["price"] == 161.5 and abs(r["move"] - (161.5 / 155.46 - 1)) < 1e-12 and r["when"] == "after hours 17:35",
          "reaction: after-hours 161.50 vs 155.46 close of the report day = +3.89%")
    nq = m["next_quarter"]
    check((nq["eps"]["est"], nq["rev"]["est"], nq["rev"]["n"]) == (2.7613, 124.887e9, 43), "next quarter (the one the company guides): EPS 2.76, revenue 124.89B")
    check(m["next"]["date"] is None, "next report date: not announced yet")
    tr = m["track"]
    check(tr["n"] == 4 and tr["beats"] == 4, "track record: 4 of 4 reports above consensus")
    want = ((2.22 - 2.09) / 2.09 + (1.87 - 1.77) / 1.77 + (1.62 - 1.54) / 1.54 + (1.30 - 1.26) / 1.26) / 4
    check(abs(tr["avg_surprise"] - want) < 1e-12 and abs(want - 0.050598) < 1e-6, "average surprise +5.06%")
    moves = [172 / 180 - 1, 168 / 160 - 1, 141 / 150 - 1, 104 / 100 - 1]
    check(abs(tr["avg_abs_move"] - sum(abs(x) for x in moves) / 4) < 1e-12, "average 2-day move (close before -> day after), absolute")
    c._today = lambda: dt.date(2026, 11, 17)
    md = c.earnings(symbol="NVDA")["content"]
    for frag in ("2.47", "see release", "+3.9%", "Press release", "Next quarter", "124.9B", "4 of 4",
                 "(https://www.marketbeat.com/stocks/NYSE/NVDA/earnings/)"):
        check(frag in md, f"scorecard shows {frag!r}")
    check("marketbeat.com/stocks/NYSE/BRK-B/earnings/" in c.earnings_call_link("BRK-B") and "finance.yahoo.com/quote/SHEL.L/earnings-calls/" in c.earnings_call_link("SHEL.L"),
          "U.S. tickers -> MarketBeat, other listings -> Yahoo")
    store = c._consensus_store("NVDA")
    check(store.get(D, {}).get("rev", [None])[0] == 108.71e9 and store[D]["eps"][0] == 2.47313, "the pre-report consensus is saved for the day after")

    # ---- what happened live on 2026-11-17: Yahoo rolled its estimates to the next quarter ~90 minutes after the release,
    # before posting the actual (0q is now the January quarter: year-ago EPS 1.62, not the 1.30 reported 2025-11-19)
    eps_rolled = [dict(EPS[1], period="0q"), dict(EPS[1], period="+1q", mean=3.20634, year_ago_eps=1.87)] + EPS[2:]
    rev_rolled = [dict(REV[1], period="0q"), dict(REV[1], period="+1q", mean=142.859e9)] + REV[2:]
    cal_rolled = dict(CAL, earnings_average=2.7613, revenue_average=124.887e9)
    install({"hist": HIST, "cal": cal_rolled, "eps": eps_rolled, "rev": rev_rolled, "trend": TREND, "revs": REVS, "inc": INC}, CLOSES, ("2026-11-17T17:55:00", 160.9))
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 17))
    lt = m["latest"]
    check(lt["pending"] and lt["eps"]["est"] == 2.47313 and lt["eps"]["n"] == 41 and lt["rev"]["est"] == 108.71e9,
          "rolled before the actual: the consensus going in is the saved 2.47 / 108.71B, not Yahoo's new 2.76 / 124.89B")
    check(m["next_quarter"]["eps"]["est"] == 2.7613 and m["next_quarter"]["rev"]["est"] == 124.887e9, "next quarter: Yahoo's new current quarter (2.76 / 124.89B)")
    check(c._consensus_store("NVDA")[D]["eps"][0] == 2.47313, "the saved consensus is not overwritten by the rolled numbers")
    md = c.earnings(symbol="NVDA")["content"]
    check("2.47" in md and "108.7B" in md and "see release" in md and "2.76" in md, "scorecard: 2.47 going in, actual in the release, next quarter 2.76")

    # ---- the day after: Yahoo has the actual, estimates rolled to the next quarter, calendar still on the old date
    hist2 = [{"date": D, "eps_actual": 2.53, "eps_estimated": 2.47}] + HIST
    eps2 = [dict(EPS[1], period="0q"), dict(EPS[1], period="+1q", mean=3.0)] + EPS[2:]
    rev2 = [dict(REV[1], period="0q"), dict(REV[1], period="+1q", mean=140e9)] + REV[2:]
    cal2 = dict(CAL, earnings_average=2.7613, revenue_average=124.887e9)
    inc2 = [{"period_ending": "2026-10-25", "currency": "USD", "total_revenue": 110.0e9}] + INC
    closes2 = CLOSES + [("2026-11-18", 160.0)]
    install({"hist": hist2, "cal": cal2, "eps": eps2, "rev": rev2, "trend": TREND, "revs": REVS, "inc": inc2}, closes2, ("2026-11-18T16:00:00", 160.0))
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 18))
    lt = m["latest"]
    check(lt["date"] == D and not lt["pending"], "day after: the latest report comes from Yahoo's history")
    check(lt["eps"]["est"] == 2.47 and lt["eps"]["actual"] == 2.53 and abs(lt["eps"]["surprise"] - (2.53 - 2.47) / 2.47) < 1e-12, "EPS 2.53 vs 2.47 = +2.43%")
    check(lt["rev"]["est"] == 108.71e9 and lt["rev"]["actual"] == 110.0e9 and abs(lt["rev"]["surprise"] - (110.0 / 108.71 - 1)) < 1e-12,
          "revenue 110.0B vs the saved pre-report consensus 108.71B = +1.19%")
    check(abs(lt["reaction"]["move"] - (160.0 / 155.46 - 1)) < 1e-12 and lt["reaction"]["base_date"] == D, "reaction: 160.00 close vs 155.46 = +2.92%")
    check(m["next"]["date"] is None and m["next_quarter"]["eps"]["est"] == 2.7613, "calendar still on the reported date: next date not announced; consensus = Yahoo's new current quarter")
    # Nasdaq says "not-supplied" once the report is past (live 2026-11-18): the 8-K accepted 21:20:51Z = 16:20 ET says
    # after the close, so the base stays the 11-17 close 155.46, not the 11-16 close 156.14
    _ri = c._report_info
    c._report_info = lambda sym, date: {"timing": None, "period": "2026-10"} if date == D else {}
    c._cache.clear()
    m2 = c._earn_model("NVDA", today=dt.date(2026, 11, 18))
    check(m2["latest"]["reaction"]["base_date"] == D and m2["latest"]["reaction"]["base"] == 155.46, "timing from the SEC acceptance time: base = report-day close")
    c._report_info = _ri
    check(c._timing_from_acceptance("2026-11-17T21:20:51.000Z", D) == "after-hours" and c._timing_from_acceptance("2026-11-12T13:52:41.000Z", "2026-11-12") == "pre-market"
          and c._timing_from_acceptance("2026-07-30T20:05:00Z", "2026-07-30") == "after-hours" and c._timing_from_acceptance("2026-11-17T17:00:00Z", D) is None
          and c._timing_from_acceptance("2026-11-18T02:00:00Z", D) == "after-hours" and c._timing_from_acceptance("2026-11-17", D) is None,
          "acceptance times: 16:20 EST after, 08:52 EST pre, 16:05 EDT after, 12:00 in session none, 21:00 ET same day after, date only none")
    check(m["track"]["n"] == 5 and m["track"]["beats"] == 5, "track record now counts this report")

    # ---- the actual is posted but Yahoo's estimates have not rolled yet (0q year-ago EPS 1.30 = EPS reported 2025-11-19)
    install({"hist": hist2, "cal": cal2, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": inc2}, closes2, None)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 18))
    check(m["next_quarter"]["eps"]["est"] == 2.7613 and m["next_quarter"]["rev"]["est"] == 124.887e9,
          "estimates not rolled yet: the next quarter is Yahoo's +1q, not the quarter just reported")

    # ---- a symbol whose next report is ahead: no reaction, the next date and its consensus
    cal3 = dict(CAL, earnings_date="2027-02-25")
    install({"hist": hist2, "cal": cal3, "eps": eps2, "rev": rev2, "trend": TREND, "revs": REVS, "inc": inc2}, closes2, None)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 12, 15))
    check(m["next"]["date"] == "2027-02-25" and m["next"]["eps"]["est"] == 2.7613, "next report announced: its date and the current-quarter consensus")
    check(m["latest"]["reaction"]["move"] is not None and m["latest"]["reaction"]["when"] == "2-day move", "an older report shows its 2-day move, not a live price")

    # ---- the Report picker: an earlier report, its own figures and no "next report"; an unknown date falls back, said so
    m = c._earn_model("NVDA", today=dt.date(2026, 12, 15), report="2026-05-20")
    lt = m["latest"]
    check(not m["is_latest"] and lt["date"] == "2026-05-20" and lt["eps"]["est"] == 1.77 and lt["eps"]["actual"] == 1.87, "picked report: 1.87 vs 1.77")
    check(lt["release"] is None and abs(lt["reaction"]["move"] - (168 / 160 - 1)) < 1e-12, "its own release (none in this fixture) and its 2-day move +5.0%")
    c._today = lambda: dt.date(2026, 12, 15)
    md = c.earnings(symbol="NVDA", report="2026-05-20")["content"]
    check("Report: 2026-05-20" in md and "Next report" not in md and "Next quarter" not in md, "an earlier report: no next-quarter block")
    m = c._earn_model("NVDA", today=dt.date(2026, 12, 15), report="2020-01-01")
    check(m["is_latest"] and m["latest"]["date"] == D and "2020-01-01" in m["note"], "unknown date: the latest, with a note")
    opts = c.earnings_reports(symbol="NVDA")["results"]
    check(opts[0] == {"label": "Latest report", "value": ""} and opts[1]["value"] == D and "2.53 vs 2.47" in opts[1]["label"], "picker: Latest, then each report with its outcome")

    # ---- the release card: the picked report's 8-K exhibit 99.1 in the SEC viewer; a message when there is none
    saved_docs = c._filing_documents
    c._filing_documents = lambda url: [{"type": "8-K", "url": url}, {"type": "EX-99.1", "url": "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/q3fy27pr.htm"}]
    try:
        out = c.earnings_release(symbol="NVDA")
        check(out["_frame"].startswith("/sec/filing_viewer_app?document_url=") and "q3fy27pr.htm" in out["_frame"], "latest report: the viewer opens exhibit 99.1")
        check(out["sources"][0]["detail"].endswith("exhibit 99.1"), "the source names the exhibit shown")
        base = "https://www.sec.gov/Archives/edgar/data/1045810/000104581026000088/"

        def shown(*docs):
            c._filing_documents = lambda url: [{"type": "8-K", "url": url}] + [{"type": t, "url": n if "/" in n else base + n} for t, n in docs]
            o = c.earnings_release(symbol="NVDA")
            return urllib.parse.unquote(o["_frame"]).rsplit("/", 1)[1], o["sources"][0]["detail"].split("Form 8-K")[1]
        check(shown(("EX-99", "c.htm"), ("EX-99.01", "b.htm"), ("EX-99.1", "a.htm")) == ("a.htm", ", exhibit 99.1")
              and shown(("EX-99", "c.htm"), ("EX-99.10", "x.htm"), ("EX-99.01", "b.htm")) == ("b.htm", ", exhibit 99.01")
              and shown(("EX-99.2", "x.htm"), ("EX-99", "c.htm")) == ("c.htm", ", exhibit 99"), "99.1, then 99.01, then a bare 99")
        own = shown()[0]
        check(shown(("EX-99.10", "x.htm"), ("EX-99.2", "y.htm")) == (own, "")
              and shown(("EX-99.1", base.replace("088/", "099/z.htm"))) == (own, ""), "99.10, 99.2 or another accession: the 8-K itself")
        out = c.earnings_release(symbol="NVDA", report="2026-05-20")
        check("_frame" not in out and "No SEC earnings release" in out["_message"], "no release for that report: a message, not someone else's release")
    finally:
        c._filing_documents = saved_docs

    # ---- EPS surprise history: newest first, same-source surprise, 2-day move
    install({"hist": hist2, "cal": cal3, "eps": eps2, "rev": rev2, "trend": TREND, "revs": REVS, "inc": inc2}, closes2, None)
    rows = c.earnings_history(symbol="NVDA")["results"]
    check([r["date"] for r in rows] == [D, "2026-08-26", "2026-05-20", "2026-02-25", "2025-11-19"], "reported quarters only, newest first")
    r0, r1 = rows[0], rows[1]
    check(abs(r1["surprise"] - (2.22 - 2.09) / 2.09) < 1e-12 and abs(r1["move_2d"] - (172 / 180 - 1)) < 1e-12, "2026-08-26: +6.22% surprise, 2-day move -4.44%")
    check(abs(r0["move_2d"] - (160 / 156.14 - 1)) < 1e-12, "latest: 2-day move from the close before the report day (156.14) to the day after (160.00)")

    # ---- consensus and revisions: one row per period, revisions as % changes of the consensus
    # Legacy revision feed without a methodology flag, separate from the dated cache fixtures above.
    plain = [{k: v for k, v in row.items() if k != "methodology"} for row in eps2]
    install({"hist": hist2, "cal": cal3, "eps": plain, "rev": rev2, "trend": TREND, "revs": REVS, "inc": inc2}, closes2, None)
    rows = {r["period"]: r for r in c.consensus(symbol="NVDA")["results"]}
    q = rows["Current quarter"]
    check(set(rows) == {"Current quarter", "Next quarter", "Current fiscal year", "Next fiscal year"}, "four periods, in words")
    y1 = rows["Next fiscal year"]
    check(abs(y1["eps_chg_90d"] - (15.86485 / 12.85483 - 1)) < 1e-12 and y1["up_30d"] == 7 and y1["down_30d"] == 0, "next FY: EPS +23.4% in 90 days, 7 up / 0 down in 30 days")
    check(q["eps"] == 2.7613 and q["rev"] == 124.887e9 and q["eps_n"] == 43, "current quarter after the roll: 2.76, 124.89B")
    check(abs(rows["Current fiscal year"]["eps_growth"] - 0.9573) < 1e-12, "growth as Yahoo gives it (fraction)")

    # ---- Yahoo's statement still lacks the quarter days after the release (live NVDA 2026-11-20: statement row
    # 2026-10-31 with EPS but no revenue; earnings summary 3Q2026 revenue 115.844B, EPS 2.68): the summary's figure,
    # only when tied to the report (its EPS = the reported EPS, the quarter before = the statement's latest revenue)
    CHART = {"currency": "USD", "quarters": [("1Q2026", 81.615e9, 1.87), ("2Q2026", 96.221e9, 2.22), ("3Q2026", 115.844e9, 2.53)]}
    lag = {"hist": hist2, "cal": cal2, "eps": eps2, "rev": rev2, "trend": TREND, "revs": REVS, "inc": INC}
    install(lag, closes2, None, chart=CHART)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 20))
    lt = m["latest"]
    check(lt["rev"]["actual"] == 115.844e9 and lt["rev_from"] == "summary" and abs(lt["rev"]["surprise"] - 0.065624) < 1e-6,
          "statement lagging: revenue 115.844B from the earnings summary vs saved 108.71B = +6.56%")
    c._today = lambda: dt.date(2026, 11, 20)
    out = c.earnings(symbol="NVDA")
    check("115.8B" in out["content"] and "+6.6%" in out["content"] and "earnings summary" in out["content"]
          and "earnings summary" in out["sources"][0]["detail"], "scorecard and sources say where the revenue comes from")
    bad = {"eps 2.50, not the reported 2.53": dict(CHART, quarters=CHART["quarters"][:2] + [("3Q2026", 115.844e9, 2.50)]),
           "quarter before 95.0B, not the statement's 96.221B": dict(CHART, quarters=[CHART["quarters"][0], ("2Q2026", 95.0e9, 2.22), CHART["quarters"][2]]),
           "financials in EUR, card in USD": dict(CHART, currency="EUR"), "summary not available": None}
    for why, ch in bad.items():
        install(lag, closes2, None, chart=ch)
        c._cache.clear()
        m = c._earn_model("NVDA", today=dt.date(2026, 11, 20))
        check(m["latest"]["rev"]["actual"] is None and m["latest"]["rev_from"] is None, f"summary not tied ({why}): revenue blank")
    install(lag, closes2, None, chart=CHART)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2027, 1, 5))
    check(m["latest"]["rev"]["actual"] is None, "49 days after the report: no summary fallback")
    c._today = lambda: dt.date(2027, 1, 5)
    md = c.earnings(symbol="NVDA")["content"]
    check("not yet in Yahoo's data" in md and "earnings summary" not in md, "blank revenue says so, no summary note")

    def boom(sym):
        raise AssertionError("summary asked although the statement has the quarter")
    install(dict(lag, inc=inc2), closes2, None, chart=boom)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 20))
    check(m["latest"]["rev"]["actual"] == 110.0e9 and m["latest"]["rev_from"] == "statement", "statement has the quarter: its 110.0B, summary not asked")
    # Aptiv (APTV) pattern: Yahoo quarterly income puts revenue under operating_revenue when total_revenue is absent
    inc_op = [{"period_ending": "2026-10-31", "currency": "USD", "total_revenue": None, "operating_revenue": 3.199e9}]
    install(dict(lag, inc=inc_op), closes2, None, chart=boom)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 20))
    check(m["latest"]["rev"]["actual"] == 3.199e9 and m["latest"]["rev_from"] == "statement", "operating_revenue used when total_revenue is blank (APTV)")

    # ---- rolled before the actual, and nothing was saved before the roll: "not recorded", never the next quarter's numbers
    (c.CACHE_DIR / "earnings_consensus.json").unlink()
    install({"hist": HIST, "cal": cal_rolled, "eps": eps_rolled, "rev": rev_rolled, "trend": TREND, "revs": REVS, "inc": INC}, CLOSES, None)
    c._cache.clear()
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 17))
    check(m["latest"]["eps"]["est"] is None and m["latest"]["rev"]["est"] is None, "no saved consensus: blank, not 2.76")
    check(D not in c._consensus_store("NVDA"), "and the rolled numbers are not saved as this report's consensus")
finally:
    c._est_raw, c._report_info, c._earnings_release, c._last_price, c.history, c._today = saved
    c._yahoo_quarter_chart = saved_chart
    c._cache.clear()

# ---- Yahoo not answering (live 2026-11-17 just after a restart: "Invalid Crumb"): retry once, never cache a partial answer for long
fails, calls = {"cal": 1}, {}
ANSWERS = {"yfinance/company_calendar": [CAL], "equity/fundamental/historical_eps": HIST, "yfinance/estimates/earnings": EPS, "yfinance/estimates/revenue": REV,
           "yfinance/estimates/eps_trend": TREND, "yfinance/estimates/eps_revisions": REVS, "equity/fundamental/income": INC}


def fake_api(base, path, **kw):
    calls[path] = calls.get(path, 0) + 1
    if path == "yfinance/company_calendar" and fails["cal"] > 0:
        fails["cal"] -= 1
        raise c.CompositeError("Yahoo: 401 Invalid Crumb")
    return ANSWERS.get(path, [])


saved_api = c.api
try:
    c.api = fake_api
    c._cache.clear()
    raw = c._est_raw("ZZZ")
    check(raw["cal"]["earnings_date"] == D and raw["_failed"] == [] and calls["yfinance/company_calendar"] == 2, "a part that did not answer is asked once more")
    fails["cal"], calls = 5, {}
    c._cache.clear()
    raw = c._est_raw("ZZZ")
    check(raw["_failed"] == ["cal"] and raw["cal"] == {} and raw["eps"] == EPS, "still not answering: marked as missing, the rest kept")
    k = ("est_raw", "ZZZ")
    t0, v0 = c._cache[k]
    c._cache[k] = (t0 - 61, v0)                   # a minute later
    fails["cal"] = 0
    raw = c._est_raw("ZZZ")
    check(raw["_failed"] == [] and raw["cal"]["earnings_date"] == D, "a partial answer is replaced after a minute, not kept ten")
finally:
    c.api = saved_api
    c._cache.clear()
saved_raw = c._est_raw
try:
    c._est_raw = lambda sym: {"hist": HIST, "cal": {}, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC, "_failed": ["cal"]}
    c._report_info, c._earnings_release, c._last_price = (lambda s, d: {}), (lambda s, d: None), (lambda s: None)
    c._options_chain = lambda s: None
    c.history = lambda syms, start, interval="1d": c.PriceHistory({s: list(CLOSES) for s in syms})
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 17))
    check(m["note"] and "earnings calendar" in m["note"] and "miss" in m["note"], "the scorecard says Yahoo's calendar did not answer, instead of quietly showing an older report as the latest")
finally:
    c._est_raw = saved_raw
    c._report_info, c._earnings_release, c._last_price, c.history, c._today = saved[1], saved[2], saved[3], saved[4], saved[5]
    c._yahoo_quarter_chart, c._options_chain = saved_chart, saved_chain
    c._cache.clear()

# ---- options-implied move vs. realised move around earnings reports
CHAIN_NVDA = {
    "expiration": ["2026-11-13", "2026-11-13", "2026-11-20", "2026-11-20", "2026-11-20", "2026-11-20", "2026-12-18", "2026-12-18"],
    "strike": [155.0, 155.0, 155.0, 155.0, 160.0, 160.0, 155.0, 155.0],
    "option_type": ["call", "put", "call", "put", "call", "put", "call", "put"],
    "bid": [1.0, 1.0, 6.20, 5.80, 3.80, 8.20, 8.00, 7.60],
    "ask": [1.2, 1.2, 6.60, 6.20, 4.20, 8.60, 8.40, 8.00],
    "mark": [1.1, 1.1, 6.40, 6.00, 4.00, 8.40, 8.20, 7.80],
    "last_trade_price": [1.1, 1.1, 6.35, 6.05, 4.05, 8.35, 8.10, 7.90],
    "underlying_price": [155.0] * 8,
    "eod_date": ["2026-11-17"] * 8,
}
try:
    c._cache.clear()
    c._today = lambda: dt.date(2026, 11, 17)
    # Pre-report day: pending=True and release=None -> uses report-day expiry 2026-11-20
    # 155 strike call mid = 6.40, put mid = 6.00 -> straddle = 12.40; 12.40 / 155.0 = 0.08 (8.0%)
    install({"hist": HIST, "cal": CAL, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC},
            CLOSES, ("2026-11-17T14:00:00", 155.0), release=None, chain=(CHAIN_NVDA, "nasdaq"))
    m = c._earn_model("NVDA", today=dt.date(2026, 11, 17))
    imp = m["implied"]
    check(imp is not None and imp["expiry"] == "2026-11-20" and imp["strike"] == 155.0 and imp["pricing"] == "mid" and imp["provider"] == "nasdaq",
          "implied move picks first expiry >= target_date at closest ATM strike with mid quotes")
    check(abs(imp["straddle"] - 12.40) < 1e-9 and abs(imp["move"] - 0.08) < 1e-12, "implied straddle 12.40 / 155 = 8.0%")
    check(imp["within"] == 4 and imp["hist_n"] == 4 and imp["dte"] == 3, "all 4 prior 2-day moves (4.0%..6.0%) within 8.0% implied")
    out_earn = c.earnings(symbol="NVDA")
    md_earn = out_earn["content"]
    check("Options-implied move" in md_earn and "±8.0%" in md_earn and "±12.40" in md_earn and "4 of 4 within implied" in md_earn,
          "scorecard prints implied move, dollar straddle, and realised comparison")
    check(any(s["name"] == "Nasdaq" and "delayed options chain" in s["detail"] for s in out_earn["sources"]),
          "sources cite Nasdaq options chain when Nasdaq answered")
    # P2-03: the chain's own spot -> no note; no underlying price -> the last close stands in, flagged
    got = c._collect(lambda: c._earn_model("NVDA", today=dt.date(2026, 11, 17)))
    check(not isinstance(got, c.Partial) and got["implied"]["spot_from"] == "chain", "implied move on the chain's spot: no substitution note")
    no_spot = {k: v for k, v in CHAIN_NVDA.items() if k != "underlying_price"}
    install({"hist": HIST, "cal": CAL, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC},
            CLOSES, ("2026-11-17T14:00:00", 155.0), release=None, chain=(no_spot, "nasdaq"))
    got = c._collect(lambda: c._earn_model("NVDA", today=dt.date(2026, 11, 17)))
    check(isinstance(got, c.Partial) and got.value["implied"]["spot_from"] == "close" and not got.missing
          and any(f.startswith("the last daily close used instead") for f in got.fallbacks), f"no chain spot: last close flagged ({got!r})")
    c._cache.clear()
    out_fb = c.dispatch("earnings", {"symbol": "NVDA"})
    check(out_fb["status"] == "fallback" and any("last daily close used instead" in n for n in out_fb["notes"]),
          f"the card says so: status fallback with the note ({out_fb.get('status')})")

    # DTE > 14 includes time-to-expiry caveat
    cal_far = dict(CAL, earnings_date="2026-12-16")
    install({"hist": HIST, "cal": cal_far, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC},
            CLOSES, ("2026-11-17T14:00:00", 155.0), release=None, chain=(CHAIN_NVDA, "nasdaq"))
    md_far = c.earnings(symbol="NVDA")["content"]
    check("31 DTE — includes time to expiry" in md_far, "DTE > 14 prints time-to-expiry note")

    # Zero-bid fallback -> last_trade_price
    chain_last = dict(CHAIN_NVDA, bid=[0.0] * 8, ask=[0.0] * 8)
    imp_last = c._implied_move(chain_last, "2026-11-17", spot=155.0, today=dt.date(2026, 11, 17))
    check(imp_last is not None and imp_last["pricing"] == "last" and abs(imp_last["straddle"] - 12.40) < 1e-9,
          "zero bid/ask falls back cleanly to last_trade_price")

    # Friday after-hours report skips same-day Friday expiry -> picks following Friday
    fri_chain = [
        {"expiration": "2026-11-20", "strike": 100.0, "option_type": "call", "bid": 1.0, "ask": 1.2, "underlying_price": 100.0},
        {"expiration": "2026-11-20", "strike": 100.0, "option_type": "put", "bid": 1.0, "ask": 1.2, "underlying_price": 100.0},
        {"expiration": "2026-12-18", "strike": 100.0, "option_type": "call", "bid": 4.0, "ask": 4.2, "underlying_price": 100.0},
        {"expiration": "2026-12-18", "strike": 100.0, "option_type": "put", "bid": 3.8, "ask": 4.0, "underlying_price": 100.0},
    ]
    imp_fri = c._implied_move(fri_chain, "2026-11-20", spot=100.0, today=dt.date(2026, 11, 16), timing="after-hours")
    check(imp_fri is not None and imp_fri["expiry"] == "2026-12-18" and imp_fri["dte"] == 32,
          "Friday after-hours skips same-day expiry and computes DTE=32")

    # Deep OTM (>15% off spot) rejected -> None
    far_chain = [
        {"expiration": "2026-11-20", "strike": 200.0, "option_type": "call", "bid": 1.0, "ask": 1.2, "underlying_price": 100.0},
        {"expiration": "2026-11-20", "strike": 200.0, "option_type": "put", "bid": 99.0, "ask": 100.0, "underlying_price": 100.0},
    ]
    check(c._implied_move(far_chain, "2026-11-20", spot=100.0, today=dt.date(2026, 11, 17)) is None, "strike >15% from spot rejected")

    # Fallback: nasdaq error -> yfinance succeeds & non-US symbol skips API completely
    seen_provs = []

    def fallback_api(base, path, **kw):
        seen_provs.append(kw.get("provider"))
        if kw.get("provider") == "nasdaq":
            raise c.CompositeError("Nasdaq 500")
        return fri_chain if kw.get("provider") == "yfinance" else []

    c.api = fallback_api
    c._cache.clear()
    c._options_chain = saved_chain
    check(c._options_chain("SAP.DE") == (None, None) and c._options_chain("RY.TO") == (None, None) and not seen_provs,
          "non-US listings skip options chain requests")
    got_chain, got_prov = c._options_chain("AAPL")
    check(got_prov == "yfinance" and seen_provs == ["nasdaq", "yfinance"] and got_chain == fri_chain,
          "nasdaq failure falls back cleanly to yfinance")
    install({"hist": HIST, "cal": cal_far, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC},
            CLOSES, ("2026-11-17T14:00:00", 100.0), release=None, chain=saved_chain)
    c.api = fallback_api
    yf_srcs = c.earnings(symbol="AAPL")["sources"]
    check(any(s["name"] == "Yahoo Finance" and "delayed options chain" in s["detail"] for s in yf_srcs),
          "sources attribute delayed options chain to Yahoo Finance on fallback")

    # Lazy options chain: only earnings() calls _options_chain; reports/release/history do not
    opt_calls = [0]

    def counting_chain(sym):
        opt_calls[0] += 1
        return fri_chain, "nasdaq"

    install({"hist": HIST, "cal": cal_far, "eps": EPS, "rev": REV, "trend": TREND, "revs": REVS, "inc": INC},
            CLOSES, ("2026-11-17T14:00:00", 100.0), release=None, chain=counting_chain)
    c.earnings_reports(symbol="AAPL")
    c.earnings_release(symbol="AAPL")
    c.earnings_history(symbol="AAPL")
    check(opt_calls[0] == 0, "earnings_reports/release/history do not call _options_chain")
    c.earnings(symbol="AAPL")
    check(opt_calls[0] == 1, "earnings() calls _options_chain once")

    # Single-flight: 4 concurrent threads calling _options_chain("DELL") coalesce to 1 C.api call
    import threading
    import time

    sf_calls = [0]
    sf_lock = threading.Lock()
    sf_barrier = threading.Barrier(4)

    def slow_chain_api(base, path, **kw):
        with sf_lock:
            sf_calls[0] += 1
        time.sleep(0.05)
        return fri_chain

    c.api = slow_chain_api
    c._cache.clear()
    c._options_chain = saved_chain
    sf_results = []

    def sf_worker():
        sf_barrier.wait()
        sf_results.append(c._options_chain("DELL"))

    sf_threads = [threading.Thread(target=sf_worker) for _ in range(4)]
    for t in sf_threads:
        t.start()
    for t in sf_threads:
        t.join(timeout=5)
    check(sf_calls[0] == 1 and len(sf_results) == 4 and all(r == (fri_chain, "nasdaq") for r in sf_results),
          "4 concurrent _options_chain calls coalesce to 1 C.api call")

    # All providers fail: 4 concurrent callers share one pass (3 providers = 3 calls, not 12); the miss is cached 60 s
    fail_calls = [0]
    fail_barrier = threading.Barrier(4)

    def failing_chain_api(base, path, **kw):
        with sf_lock:
            fail_calls[0] += 1
        time.sleep(0.05)
        raise c.CompositeError("Nasdaq rate limit active")

    c.api = failing_chain_api
    c._cache.clear()
    fail_results = []

    def fail_worker():
        fail_barrier.wait()
        fail_results.append(c._options_chain("DELL"))

    fail_threads = [threading.Thread(target=fail_worker) for _ in range(4)]
    for t in fail_threads:
        t.start()
    for t in fail_threads:
        t.join(timeout=5)
    check(fail_calls[0] == 3 and fail_results == [(None, None)] * 4,
          f"failed chain runs once for 4 concurrent callers ({fail_calls[0]} provider calls)")
    hit = c._cache[("opt_chain", "DELL")]
    c._cache[("opt_chain", "DELL")] = (hit[0] - 61, hit[1])
    c._options_chain("DELL")
    check(fail_calls[0] == 6, "cached miss expires after 60 s and the chain is retried")
finally:
    c.api = saved_api
    c._est_raw = saved_raw
    c._report_info, c._earnings_release, c._last_price, c.history, c._today = saved[1], saved[2], saved[3], saved[4], saved[5]
    c._yahoo_quarter_chart, c._options_chain = saved_chart, saved_chain
    c._cache.clear()

# ---- Nasdaq / Zacks extended EPS consensus (source="nasdaq"): 5 quarters and 4 fiscal years, U.S. only, USD,
# growth only against Nasdaq's own row a year earlier. Fixture shaped like Nasdaq's earnings-forecast answer for AAPL.
check(c._parse_fiscal_month("Sep 2027") == (2027, 9) and c._parse_fiscal_month("Dec 2026") == (2026, 12), "fiscal month parsed")
check(c._parse_fiscal_month("") is None and c._parse_fiscal_month("Foo 2026") is None and c._parse_fiscal_month(None) is None, "unparseable fiscal month: None")


def nq_row(end, eps, lo=None, hi=None, n=None, up=None, down=None):
    return {"fiscalEnd": end, "consensusEPSForecast": eps, "lowEPSForecast": lo, "highEPSForecast": hi, "noOfEstimates": n, "up": up, "down": down}


NQ_AAPL = {"quarterly": [nq_row("Dec 2026", 2.94, 2.86, 3.18, 10, 4, 2), nq_row("Mar 2027", "2.14", 2.0, 2.3, 9, 1, 1),
                         nq_row("Jun 2027", 2.10, 1.95, 2.25, 9, 0, 1), nq_row("Sep 2027", 2.20, 2.05, 2.4, 8, 2, 0),
                         nq_row("Dec 2027", 3.15, 3.01, 3.27, 5, 0, 0)],
          "yearly": [nq_row("Sep 2027", 9.45, 8.34, 10.50, 13, 4, 7), nq_row("Sep 2028", 10.41, 9.5, 11.2, 12, 3, 2),
                     nq_row("Sep 2029", 12.06, 11.0, 13.0, 4, "0", "1"), nq_row("Sep 2030", 13.77, 13.0, 14.5, 2, 0, 0)]}
saved_nq, saved_fetch, saved_raw = c._nasdaq_forecast, c.fetch, c._est_raw
nq_calls = []
try:
    c._nasdaq_forecast = lambda sym: (nq_calls.append(sym), NQ_AAPL)[1]
    c._est_raw = lambda sym: (_ for _ in ()).throw(AssertionError("Yahoo asked for a Nasdaq consensus"))
    out = c.consensus(symbol="AAPL", source="nasdaq")
    rows = {r["period"]: r for r in out["results"]}
    check([r["period"] for r in out["results"]] == ["Q Dec 2026", "Q Mar 2027", "Q Jun 2027", "Q Sep 2027", "Q Dec 2027",
                                                    "FY Sep 2027", "FY Sep 2028", "FY Sep 2029", "FY Sep 2030"], "quarters first, then fiscal years, in Nasdaq's order")
    q0, q4 = rows["Q Dec 2026"], rows["Q Dec 2027"]
    check((q0["eps"], q0["eps_low"], q0["eps_high"], q0["eps_n"], q0["up_30d"], q0["down_30d"], q0["eps_growth"]) == (2.94, 2.86, 3.18, 10, 4, 2, None),
          "Q Dec 2026: 2.94 (2.86-3.18), 10 analysts, 4 up / 2 down, no year-earlier row")
    check(rows["Q Mar 2027"]["eps"] == 2.14 and all(rows[k]["eps_growth"] is None for k in ("Q Mar 2027", "Q Jun 2027", "Q Sep 2027")), "quarters without a year-earlier Nasdaq row: no growth")
    check((q4["eps"], q4["eps_low"], q4["eps_high"], q4["eps_n"], q4["up_30d"], q4["down_30d"]) == (3.15, 3.01, 3.27, 5, 0, 0)
          and abs(q4["eps_growth"] - 0.07142857142857142) < 1e-12, "Q Dec 2027 vs Q Dec 2026: +7.14%")
    y0 = rows["FY Sep 2027"]
    check((y0["eps"], y0["eps_low"], y0["eps_high"], y0["eps_n"], y0["up_30d"], y0["down_30d"], y0["eps_growth"]) == (9.45, 8.34, 10.50, 13, 4, 7, None),
          "FY Sep 2027: 9.45 (8.34-10.50), 13 analysts, 4 up / 7 down, no growth")
    check(abs(rows["FY Sep 2028"]["eps_growth"] - 0.10158730158730159) < 1e-12 and abs(rows["FY Sep 2029"]["eps_growth"] - 0.1585014409221902) < 1e-12
          and abs(rows["FY Sep 2030"]["eps_growth"] - 0.1417910447761194) < 1e-12, "fiscal-year growth from Nasdaq's own previous year")
    check(rows["FY Sep 2029"]["up_30d"] == 0 and rows["FY Sep 2029"]["down_30d"] == 1 and isinstance(rows["FY Sep 2029"]["down_30d"], int), "revision counts as integers")
    check(all(r[k] is None for r in out["results"] for k in ("rev", "rev_low", "rev_high", "rev_n", "rev_growth", "eps_chg_7d", "eps_chg_30d", "eps_chg_90d", "up_7d", "down_7d")),
          "fields Nasdaq does not publish: blank")
    check(out["currency"] == "USD" and out["sources"][0]["name"] == "Nasdaq" and "Yahoo" not in out["as_of_na"] and "Nasdaq" in out["as_of_na"],
          "USD, sourced to Nasdaq, no publication date named as Nasdaq's")
    strict_was = os.environ.get("TERMINAL_STRICT_CONTRACT")
    os.environ["TERMINAL_STRICT_CONTRACT"] = "1"
    try:
        env = c.dispatch("consensus", {"symbol": "AAPL", "source": "nasdaq"})
    finally:
        if strict_was is None:
            os.environ.pop("TERMINAL_STRICT_CONTRACT", None)
        else:
            os.environ["TERMINAL_STRICT_CONTRACT"] = strict_was
    check(env["currency"] == "USD" and env["sources"][0]["name"] == "Nasdaq" and "Zacks" in env["as_of_na"] and len(env["results"]) == 9,
          "the Nasdaq consensus passes the contract envelope (strict)")
    check(c.static_sources("consensus", {"source": "nasdaq"})[0]["name"] == "Nasdaq" and c.static_sources("consensus", {})[0]["name"] == "Yahoo Finance",
          "static sources follow the source picked")

    # growth never across a negative / zero prior EPS or a skipped year
    c._nasdaq_forecast = lambda sym: {"quarterly": [], "yearly": [nq_row("Dec 2026", -0.50), nq_row("Dec 2027", 0.80)]}
    check(c.consensus(symbol="XYZ", source="nasdaq")["results"][1]["eps_growth"] is None, "negative prior EPS: no growth")
    c._nasdaq_forecast = lambda sym: {"quarterly": [], "yearly": [nq_row("Dec 2026", 2.00), nq_row("Dec 2028", 3.00)]}
    check(c.consensus(symbol="XYZ", source="nasdaq")["results"][1]["eps_growth"] is None, "skipped fiscal year: no growth")

    # no rows: not covered
    c._nasdaq_forecast = lambda sym: {"quarterly": [], "yearly": []}
    try:
        c.consensus(symbol="XYZ", source="nasdaq")
        check(False, "empty Nasdaq forecast must raise")
    except c.CompositeError as e:
        check(e.kind == "not_covered", f"empty Nasdaq forecast: not_covered ({e.kind})")

    # a listing outside the U.S.: not covered, nothing asked
    nq_calls.clear()
    fetched = []
    c._nasdaq_forecast = lambda sym: (nq_calls.append(sym), NQ_AAPL)[1]
    c.fetch = lambda *a, **k: fetched.append(a) or {}
    for s in ("SAP.DE", "7203.T"):
        try:
            c.consensus(symbol=s, source="nasdaq")
            check(False, f"{s} on Nasdaq must raise")
        except c.CompositeError as e:
            check(e.kind == "not_covered", f"{s}: not_covered ({e.kind})")
    check(nq_calls == [] and fetched == [], "non-U.S. listings: no Nasdaq request made")

    # invalid source
    try:
        c.consensus(symbol="AAPL", source="bad")
        check(False, "invalid source must raise")
    except c.CompositeError as e:
        check(e.kind == "input", f"invalid source: input error ({e.kind})")

    # share class: Nasdaq's dot notation in the URL; an answer with no rows raises not_covered
    c._nasdaq_forecast = saved_nq
    urls = []

    def fake_fetch(url, **kw):
        urls.append((url, kw))
        return {"data": {"quarterlyForecast": {"rows": None}, "yearlyForecast": {"rows": []}}, "status": {"rCode": 200}}
    c.fetch = fake_fetch
    c._cache.clear()
    try:
        c.consensus(symbol="BF-B", source="nasdaq")
        check(False, "BF-B with no rows must raise")
    except c.CompositeError as e:
        check(e.kind == "not_covered", f"BF-B with no rows: not_covered ({e.kind})")
    check(len(urls) == 1 and urls[0][0] == "https://api.nasdaq.com/api/analyst/BF.B/earnings-forecast" and urls[0][1].get("provider") == "nasdaq",
          f"share class asked as BF.B through the Nasdaq policy ({urls[:1]})")
    c._cache.clear()
    urls.clear()
    c.fetch = lambda url, **kw: (urls.append(url), {"data": {"quarterlyForecast": {"rows": NQ_AAPL["quarterly"]}, "yearlyForecast": {"rows": NQ_AAPL["yearly"]}},
                                                   "status": {"rCode": 200}})[1]
    got = c._nasdaq_forecast("AAPL")
    check(len(got["quarterly"]) == 5 and len(got["yearly"]) == 4 and urls == ["https://api.nasdaq.com/api/analyst/AAPL/earnings-forecast"], "forecast rows extracted")
    c._nasdaq_forecast("AAPL")
    check(len(urls) == 1, "forecast kept an hour (one request)")
finally:
    c._nasdaq_forecast, c.fetch, c._est_raw = saved_nq, saved_fetch, saved_raw
    c._cache.clear()

# ---- Yahoo consensus: period ends, accounting basis, stale 0q, EPS-trend mismatch, thin coverage, Nasdaq cross-check.
# Fixtures shaped like the live answers of 2026-12-01 for TTWO (fiscal year ends in March): Yahoo's default basis is GAAP,
# its GAAP 0q is empty so 0q fell back to Non-GAAP (0.97026, 20 est., quarter ended 2026-09-30, already reported 2026-11-05),
# +1q skips December (ends 2027-03-31); its +1q EPS trend (0.5754) is another series than the consensus (2.31101).
import time  # noqa: E402

check([c._count(x) for x in (None, "", "N/A", "--", float("nan"), -1, 0, "0", 3, 2.6)] == [None, None, None, None, None, None, 0, 0, 3, 3],
      "counts: null / '' / N/A / -- / NaN / negative are unknown (None); 0 and '0' stay 0")
check(c._period_key("Q", "2026-09-30") == ("Q", 2026, 9) and c._period_key("FY", "Mar 2027") == ("FY", 2027, 3)
      and c._period_key("Q", "2026-13-01") is None and c._period_key("X", "2026-09-30") is None, "canonical periods from a date or a label")
check(c._yahoo_period_label("0q", "2026-09-30") == "Q Sep 2026 (0q)" and c._yahoo_period_label("0q", "2026-09-30", stale=True) == "Q Sep 2026 (0q · stale)"
      and c._yahoo_period_label("0y", "2027-03-31") == "FY Mar 2027 (0y)" and c._yahoo_period_label("+1q", None) == "Next quarter"
      and c._yahoo_period_label("0q", None, stale=True) == "Current quarter (stale)", "Yahoo period labels: month it ends, else words")


def y_eps(period, mean, n, end, meth, ya=None, ccy="USD", dflt="gaap", lrq="2026-09-30", gaap=False, nongaap=False):
    """A Yahoo estimate row; gaap / nongaap: that basis's own figures (run_backend per-basis fields), as
    (mean, n, trend_current, trend_7d, trend_30d, trend_90d, up_30d, down_30d), None for an empty period, False (default) for none."""
    row = {"period": period, "mean": mean, "low": None, "high": None, "number_of_analysts": n, "year_ago_eps": ya, "growth": None, "currency": ccy,
           "end_date": end, "default_methodology": dflt, "methodology": meth, "last_reported_quarter": lrq}
    for b, v in (("gaap", gaap), ("nongaap", nongaap)):
        if v is False:
            continue
        v = v or (None,) * 8
        row.update({f"{b}_mean": v[0], f"{b}_low": None, f"{b}_high": None, f"{b}_n": v[1], f"{b}_growth": None, f"{b}_trend_current": v[2],
                    f"{b}_trend_7d": v[3], f"{b}_trend_30d": v[4], f"{b}_trend_90d": v[5], f"{b}_up_7d": None, f"{b}_down_7d": None,
                    f"{b}_up_30d": v[6], f"{b}_down_30d": v[7]})
    return row


TT_HIST = [{"date": "2026-11-05", "eps_actual": 1.05, "eps_estimated": 0.97}, {"date": "2026-08-07", "eps_actual": 0.73, "eps_estimated": 0.70},
           {"date": "2026-05-15", "eps_actual": 0.66, "eps_estimated": 0.60}, {"date": "2026-02-06", "eps_actual": 0.75, "eps_estimated": 0.71},
           {"date": "2025-11-06", "eps_actual": 0.58, "eps_estimated": 0.55}]
TT_EPS = [y_eps("0q", 0.97026, 20, "2026-09-30", "nongaap", ya=0.58, nongaap=(0.97026, 20, 0.97026, 0.97026, 0.95, 0.90, 0, 0)),
          y_eps("+1q", 2.31101, 9, "2027-03-31", "gaap", gaap=(2.31101, 9, 0.5754, 0.57, 0.56, 0.55, None, None),
                nongaap=(5.04236, 21, 1.28578, 1.33857, 1.64624, 1.62603, 2, 1)),
          y_eps("0y", 2.60645, 22, "2027-03-31", "gaap", gaap=(2.60645, 22, 2.60645, 2.60645, 2.50, 2.40, 3, 0),
                nongaap=(7.81652, 25, 7.81652, 7.81652, 6.9964, 7.00, 1, 0)),
          y_eps("+1y", 6.48918, 21, "2028-03-31", "gaap", gaap=(6.48918, 21, 6.48918, 6.48918, 6.40, 6.20, 2, 1),
                nongaap=(10.47517, 26, 10.47517, 10.47517, 10.33842, 10.00, 0, 0))]
TT_REV = [{"period": p, "mean": m, "low": None, "high": None, "number_of_analysts": n, "growth": None, "currency": "USD"}
          for p, m, n in (("0q", 1.70e9, 20), ("+1q", 1.95e9, 18), ("0y", 6.40e9, 22), ("+1y", 8.90e9, 21))]
TT_TREND = [{"period": "0q", "current": 0.97026, "days_ago_7": 0.97026, "days_ago_30": 0.95, "days_ago_90": 0.90},
            {"period": "+1q", "current": 0.5754, "days_ago_7": 0.57, "days_ago_30": 0.56, "days_ago_90": 0.55},
            {"period": "0y", "current": 2.60645, "days_ago_7": 2.60645, "days_ago_30": 2.50, "days_ago_90": 2.40},
            {"period": "+1y", "current": 6.48918, "days_ago_7": 6.48918, "days_ago_30": 6.40, "days_ago_90": 6.20}]
TT_REVS = [{"period": "0q", "up_last_7_days": None, "down_last_7_days": "N/A", "up_last_30_days": 0, "down_last_30_days": "0"},
           {"period": "+1q", "up_last_7_days": "", "down_last_7_days": -1, "up_last_30_days": "--", "down_last_30_days": float("nan")},
           {"period": "0y", "up_last_7_days": 1, "down_last_7_days": 0, "up_last_30_days": 3, "down_last_30_days": 0},
           {"period": "+1y", "up_last_7_days": 0, "down_last_7_days": 0, "up_last_30_days": 2, "down_last_30_days": 1}]
TT_RAW = {"hist": TT_HIST, "cal": {"earnings_date": "2027-02-09"}, "eps": TT_EPS, "rev": TT_REV, "trend": TT_TREND, "revs": TT_REVS, "inc": [], "_failed": []}
NQ_TTWO = {"quarterly": [nq_row("Dec 2026", 0.72, 0.60, 0.85, 8, 1, 0), nq_row("Mar 2027", 1.14, 1.00, 1.30, 6, 0, 0), nq_row("Jun 2027", 1.40, 1.2, 1.6, 4, 0, 0)],
           "yearly": [nq_row("Mar 2027", 5.19, 4.9, 5.5, 10, 0, 0), nq_row("Mar 2028", 8.51, 7.9, 9.2, 19, 0, 0), nq_row("Mar 2029", 9.80, 9.0, 10.5, 1, "N/A", None)]}

saved_x = c._est_raw, c._nasdaq_forecast, c._today
nq_asked = []
try:
    c._today = lambda: dt.date(2026, 12, 1)
    c._est_raw = lambda sym: TT_RAW
    c._nasdaq_forecast = lambda sym: (nq_asked.append(sym), NQ_TTWO)[1]
    c._cache.clear()

    # stale 0q: its quarter (ends 2026-09-30) is Yahoo's latest reported quarter, reported 2026-11-05
    st = c._yahoo_q0_stale(TT_RAW, today=dt.date(2026, 12, 1))
    check(st is not None and st["end_date"] == "2026-09-30" and st["reported_on"] == "2026-11-05", f"TTWO 0q stale, reported 2026-11-05 ({st})")
    # GAAP (Yahoo's headline basis for TTWO): every row GAAP, the reported 0q left out and said once
    out = c.consensus(symbol="TTWO")
    rows = out["results"]
    check([r["period"] for r in rows] == ["Q Mar 2027 (+1q)", "FY Mar 2027 (0y)", "FY Mar 2028 (+1y)"],
          f"periods named by the month they end; the reported 0q left out ({[r['period'] for r in rows]})")
    q1, y0, y1 = rows
    check([r["basis"] for r in rows] == ["GAAP"] * 3 and [r["eps"] for r in rows] == [2.31101, 2.60645, 6.48918] and q1["end_date"] == "2027-03-31",
          "one basis on every row (GAAP), never Yahoo's per-row fallback mix")
    check(out["controls"] == {"basis": "gaap"} and out["convention"] == "EPS per share (GAAP) and revenue in USD"
          and out.get("stale") == "Q Sep 2026 left out: already reported on 2026-11-05; Yahoo has not rolled to the next quarter yet.",
          f"the answer names its basis, convention and flags the left-out stale 0q in the footer ({out.get('stale')})")
    # +1q GAAP trend 0.5754 vs consensus 2.31101: |diff| 1.73561 > max(0.10, 15% of 2.31101 = 0.3467) -> changes blank
    check((q1["eps_chg_7d"], q1["eps_chg_30d"], q1["eps_chg_90d"]) == (None, None, None) and q1["note"] == "Trend unreliable",
          f"EPS trend of another series: 7/30/90-day changes blank, a two-word flag ({q1['note']})")
    check(abs(y0["eps_chg_30d"] - (2.60645 / 2.50 - 1)) < 1e-12 and abs(y1["eps_chg_90d"] - (6.48918 / 6.20 - 1)) < 1e-12, "matching trends keep their changes")
    check((y0["up_30d"], y0["down_30d"], y1["up_30d"], y1["down_30d"]) == (3, 0, 2, 1) and (q1["up_30d"], q1["down_30d"]) == (None, None),
          "revisions from the same basis as the consensus")
    # Zacks adjusted EPS is never set against GAAP figures: no row notes on the GAAP view, only the period lag (any basis)
    check(nq_asked == ["TTWO"], "Nasdaq asked once for the U.S. listing")
    check(y0["note"] is None and y1["note"] is None, "GAAP view: no Zacks comparison (different basis by design)")
    check(out["notes"] == ["Yahoo skips Q Dec 2026, Nasdaq's current quarter."], f"one plain note alongside the stale warning ({out['notes']})")
    check([s["name"] for s in out["sources"]] == ["Yahoo Finance", "Nasdaq"], "Nasdaq named as a source of the comparison")

    # Non-GAAP: Yahoo's Non-GAAP module (5.04 / 7.82 / 10.48) against Zacks adjusted (1.14 / 5.19 / 8.51). Hand-computed:
    # Q Mar 2027 |5.04236-1.14|/5.04236 = 77.4%, FY Mar 2027 |7.81652-5.19|/7.81652 = 33.6% (flagged); FY Mar 2028
    # |10.47517-8.51|/10.47517 = 18.76% (not)
    out = c.consensus(symbol="TTWO", basis="nongaap")
    q1, y0, y1 = out["results"]
    check([r["eps"] for r in out["results"]] == [5.04236, 7.81652, 10.47517] and {r["basis"] for r in out["results"]} == {"Non-GAAP"}
          and out["controls"] == {"basis": "nongaap"} and out["convention"] == "EPS per share (Non-GAAP) and revenue in USD", "Non-GAAP view")
    check(q1["note"] == "Trend unreliable; Zacks 1.14 (6 est.)" and y0["note"] == "Zacks 5.19 (10 est.)" and y1["note"] is None,
          f"Non-GAAP rows name Zacks' figure when over 20% apart ({q1['note']} | {y0['note']} | {y1['note']})")
    check(abs(y0["eps_chg_30d"] - (7.81652 / 6.9964 - 1)) < 1e-12 and (y0["up_30d"], y1["down_30d"]) == (1, 0), "Non-GAAP trend and revisions")
    # a period with no estimate on the basis asked: blank, a short flag (0q not yet reported: 2026-10-15, latest report August)
    early = dict(TT_RAW, hist=TT_HIST[1:], eps=[dict(TT_EPS[0], last_reported_quarter="2026-06-30")] + TT_EPS[1:])
    c._est_raw = lambda sym: early
    c._today = lambda: dt.date(2026, 10, 15)
    r0 = c.consensus(symbol="TTWO")["results"][0]
    check(r0["period"] == "Q Sep 2026 (0q)" and r0["eps"] is None and r0["basis"] is None and r0["note"] == "No GAAP estimate (Non-GAAP only)",
          f"0q has only a Non-GAAP estimate: blank on the GAAP view ({r0['note']})")
    c._est_raw = lambda sym: TT_RAW
    c._today = lambda: dt.date(2026, 12, 1)
    strict_was = os.environ.get("TERMINAL_STRICT_CONTRACT")
    os.environ["TERMINAL_STRICT_CONTRACT"] = "1"
    try:
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "TTWO"})
        check(env["status"] == "stale" and any("already reported on 2026-11-05" in n for n in env["notes"]) and env["currency"] == "USD",
              f"strict envelope: status stale with the left-out quarter flagged ({env.get('status')})")
        env = c.dispatch("consensus", {"symbol": "TTWO", "basis": "nongaap"})
        check(env["status"] == "stale" and env["controls"] == {"basis": "nongaap"}, "basis passed through dispatch")

        # Nasdaq side: Yahoo not loaded -> no Yahoo request, no comparison
        c._cache.clear()
        c._est_raw = lambda sym: (_ for _ in ()).throw(AssertionError("Yahoo asked for a Nasdaq consensus"))
        out = c.consensus(symbol="TTWO", source="nasdaq")
        nrows = {r["period"]: r for r in out["results"]}
        check(nrows["Q Mar 2027"]["note"] is None and "notes" not in out and "Zacks adjusted" in out["convention"] and nrows["Q Mar 2027"]["basis"] == "Zacks adj."
              and nrows["FY Mar 2029"]["note"] == "Thin (1 analyst)" and nrows["FY Mar 2029"]["up_30d"] is None and nrows["FY Mar 2029"]["down_30d"] is None
              and nrows["Q Mar 2027"]["up_30d"] == 0, "Nasdaq without Yahoo loaded: its own figures, thin flagged, N/A and null unknown, 0 kept")
        # Yahoo's estimates already loaded (fresh): set against them
        c._cache[("est_raw", "TTWO")] = (time.monotonic(), TT_RAW)
        out = c.consensus(symbol="TTWO", source="nasdaq")
        nrows = {r["period"]: r for r in out["results"]}
        check(nrows["Q Mar 2027"]["note"] == "Yahoo Non-GAAP 5.04 (21 est.)" and nrows["FY Mar 2027"]["note"] == "Yahoo Non-GAAP 7.82 (25 est.)"
              and nrows["FY Mar 2028"]["note"] is None and nrows["Q Dec 2026"]["note"] == "Not in Yahoo" and nrows["Q Jun 2027"]["note"] is None,
              f"Nasdaq rows name Yahoo's Non-GAAP figure, like with like ({nrows['Q Mar 2027']['note']})")
        check(out["notes"] == ["Yahoo skips Q Dec 2026, Nasdaq's current quarter."] and out["sources"][0]["name"] == "Nasdaq"
              and out["sources"][1]["name"] == "Yahoo Finance", f"Nasdaq footer and sources say so ({out['notes']})")
        env = c.dispatch("consensus", {"symbol": "TTWO", "source": "nasdaq"})
        check(env["currency"] == "USD" and env["status"] == "ok", "the Nasdaq cross-check passes the contract envelope (strict)")
        c._cache[("est_raw", "TTWO")] = (time.monotonic() - 601, TT_RAW)
        out = c.consensus(symbol="TTWO", source="nasdaq")
        check(all(r["note"] is None or r["note"].startswith("Thin") for r in out["results"]), "Yahoo's copy older than 10 minutes: not used")

        # an active quarter past its end but not yet reported (2027-01-15: Dec quarter ended, latest reported Sep): not stale.
        # AAPL-like agreement: Q Dec 2026 2.91 vs Nasdaq 2.94 = 1.02%, FY Sep 2028 10.30 vs 10.41 = 1.06% -> no flag
        ap_eps = [y_eps("0q", 2.91, 10, "2026-12-31", "gaap"), y_eps("+1q", 2.15, 3, "2027-03-31", "gaap"),
                  y_eps("0y", 9.40, 1, "2027-09-30", "gaap"), y_eps("+1y", 10.30, 2, "2028-09-30", "gaap")]
        ap_raw = {"hist": [{"date": "2026-10-30", "eps_actual": 1.85, "eps_estimated": 1.77}], "cal": {}, "eps": ap_eps,
                  "rev": [dict(r, currency="USD") for r in TT_REV], "trend": [], "revs": [], "inc": [], "_failed": []}
        check(c._yahoo_q0_stale(ap_raw, today=dt.date(2027, 1, 15)) is None, "Dec quarter ended, not yet reported: not stale")
        check(c._yahoo_q0_stale(ap_raw, today=dt.date(2027, 5, 20)) is not None, "more than 135 days past its end: stale")
        check(c._yahoo_q0_stale({"hist": TT_HIST[:2], "eps": [dict(TT_EPS[0], end_date=None, last_reported_quarter=None)]}, today=dt.date(2026, 12, 1)) is None,
              "no period end and no year-ago report in a short history: never called stale")
        no_end = {"hist": TT_HIST, "eps": [dict(TT_EPS[0], end_date=None, last_reported_quarter=None)]}
        st = c._yahoo_q0_stale(no_end, today=dt.date(2026, 12, 1))
        check(st is not None and st["reported_on"] == "2026-11-05", "no period end: 0q year-ago 0.58 = EPS reported 2025-11-06, a year before the latest report -> stale")
        no_end["eps"][0]["year_ago_eps"] = 0.75
        check(c._yahoo_q0_stale(no_end, today=dt.date(2026, 12, 1)) is None, "no period end, year-ago EPS of another quarter (0.75): not stale")
        c._today = lambda: dt.date(2027, 1, 15)
        c._est_raw = lambda sym: ap_raw
        c._nasdaq_forecast = lambda sym: NQ_AAPL
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "AAPL"})
        er = env["results"]
        check(env["status"] == "ok" and er[0]["period"] == "Q Dec 2026 (0q)" and env["convention"] == "EPS per share (GAAP) and revenue in USD"
              and [s["name"] for s in env["sources"]] == ["Yahoo Finance"] and not any("Nasdaq" in n for n in env.get("notes") or []),
              f"AAPL agrees with Nasdaq: no flag, no Nasdaq source ({env.get('notes')})")
        check([r["note"] for r in er] == [None, None, "Thin (1 analyst)", "Thin (2 analysts)"], f"thin coverage: 1 and 2 flagged, 3 and 10 not ({[r['note'] for r in er]})")
        # a basis picked on another ticker (strip remembered per card) never blanks a ticker without it: the one it has,
        # labelled, with one note (AAPL rows carry only GAAP)
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "AAPL", "basis": "nongaap"})
        check(env["controls"] == {"basis": "gaap"} and env["results"][0]["eps"] == 2.91 and {r["basis"] for r in env["results"]} == {"GAAP"}
              and "No Non-GAAP estimates on Yahoo for AAPL: showing GAAP." in env["notes"], f"asked basis missing: falls back, said once ({env.get('notes')})")
        # review: a reported 0q left out never decides the basis (0q Non-GAAP only, the rest GAAP only, default Non-GAAP)
        mix = [y_eps("0q", 1.0, 5, "2026-09-30", "nongaap", dflt="nongaap", nongaap=(1.0, 5, 1.0, 1.0, 1.0, 1.0, 0, 0)),
               y_eps("0y", 4.0, 9, "2027-03-31", "gaap", dflt="nongaap", gaap=(4.0, 9, 4.0, 4.0, 4.0, 4.0, 0, 0))]
        c._today = lambda: dt.date(2026, 12, 1)
        c._est_raw = lambda sym: dict(TT_RAW, eps=mix, rev=[], trend=[], revs=[])
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "ZZZ"})
        check(env["controls"] == {"basis": "gaap"} and [r["eps"] for r in env["results"]] == [4.0], f"basis chosen on the shown periods ({env.get('controls')})")
        # review: a reported 0q that is Yahoo's only period is kept but flagged stale, never shown as a current forecast
        c._est_raw = lambda sym: dict(TT_RAW, eps=mix[:1], rev=[], trend=[], revs=[])
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "ZZZ"})
        r0 = env["results"][0]
        check(env["status"] == "stale" and r0["period"] == "Q Sep 2026 (0q · stale)" and r0["note"] == "Already reported"
              and "already reported on 2026-11-05" in env["stale"], f"only period, reported: stale ({env.get('status')}, {r0['note']})")
        c._today = lambda: dt.date(2027, 1, 15)
        c._est_raw = lambda sym: ap_raw

        # ASML: a U.S. listing whose Yahoo figures are in EUR; Nasdaq's are USD -> no numeric comparison, a calm note
        as_eps = [y_eps("0q", 6.20, 12, "2026-12-31", "gaap", ccy="EUR"), y_eps("0y", 24.10, 20, "2026-12-31", "gaap", ccy="EUR")]
        as_raw = dict(ap_raw, eps=as_eps, rev=[dict(r, currency="EUR") for r in TT_REV[:1]])
        c._est_raw = lambda sym: as_raw
        c._nasdaq_forecast = lambda sym: {"quarterly": [nq_row("Dec 2026", 7.50, 7.0, 8.0, 5)], "yearly": [nq_row("Dec 2026", 28.0, 27.0, 29.0, 8)]}
        c._cache.clear()
        env = c.dispatch("consensus", {"symbol": "ASML"})
        check(env["currency"] == "EUR" and all(r["note"] is None for r in env["results"])
              and env["notes"] == ["Not compared with Zacks: Yahoo in EUR, Nasdaq in USD."],
              f"ASML: EUR vs USD, no divergence flagged, one currency note ({env.get('notes')})")
        # a listing outside the U.S.: Nasdaq never asked
        nq_asked.clear()
        c._nasdaq_forecast = lambda sym: (nq_asked.append(sym), NQ_TTWO)[1]
        c._cache.clear()
        c.dispatch("consensus", {"symbol": "ASML.AS"})
        check(nq_asked == [], "non-U.S. listing: no Nasdaq request")
    finally:
        if strict_was is None:
            os.environ.pop("TERMINAL_STRICT_CONTRACT", None)
        else:
            os.environ["TERMINAL_STRICT_CONTRACT"] = strict_was

    # Yahoo rolled behind Nasdaq but has its quarter: "rolled to"
    chk = c._cross_check_consensus([y_eps("0q", 1.0, 5, "2026-09-30", "gaap"), y_eps("+1q", 1.1, 5, "2026-12-31", "gaap")],
                                   [{"period": "Q Dec 2026", "eps": 1.1, "eps_n": 5}], "USD")
    check(chk["notes"] == ["Yahoo's current quarter is Q Sep 2026; Nasdaq has rolled to Q Dec 2026."] and chk["yahoo"] == {} and chk["nasdaq"] == {},
          "lag noted, matching quarter not flagged")
    # a gap under 0.05 is never flagged, however large in percent (0.02 vs 0.05)
    chk = c._cross_check_consensus([y_eps("0q", 0.02, 5, "2026-12-31", "nongaap")], [{"period": "Q Dec 2026", "eps": 0.05, "eps_n": 5}], "USD")
    check(chk == {"yahoo": {}, "nasdaq": {}, "notes": []}, "tiny absolute gap: no flag")
    # a GAAP figure is never set against Zacks adjusted EPS, however far apart (1.00 vs 3.00)
    chk = c._cross_check_consensus([y_eps("0q", 1.0, 5, "2026-12-31", "gaap")], [{"period": "Q Dec 2026", "eps": 3.0, "eps_n": 5}], "USD")
    check(chk == {"yahoo": {}, "nasdaq": {}, "notes": []}, "GAAP vs adjusted: not compared")
    chk = c._cross_check_consensus([y_eps("0q", 1.0, 5, "2026-12-31", "nongaap")], [{"period": "Q Dec 2026", "eps": 3.0, "eps_n": 7}], "USD")
    check(chk["yahoo"] == {"0q": ["Zacks 3.00 (7 est.)"]} and chk["nasdaq"] == {0: ["Yahoo Non-GAAP 1.00 (5 est.)"]} and chk["notes"] == [],
          "Non-GAAP vs adjusted 1.00 vs 3.00 (66.7%): both rows say so, no card note")

    # ---- the scorecard: Yahoo's next quarter skips the one reported next (+1q ends 2027-03-31, report 2027-02-09)
    install(TT_RAW, [("2026-11-04", 150.0), ("2026-11-05", 150.0), ("2026-11-06", 160.0), ("2026-11-30", 170.0)], None, release=None)
    c._today = lambda: dt.date(2026, 12, 1)
    c._cache.clear()
    m = c._earn_model("TTWO", today=dt.date(2026, 12, 1))
    check(m["next"]["date"] == "2027-02-09" and m["next_quarter"]["end_date"] == "2027-03-31" and "2027-02-09" not in c._consensus_store("TTWO"),
          "skipped quarter: the March consensus is not saved as the one going into the February report")
    md = c.earnings(symbol="TTWO")["content"]
    check("Yahoo skipped that report's quarter" in md and "Q Mar 2027" in md and "(GAAP, Yahoo headline) basis" in md, "scorecard says Yahoo skipped the quarter; footer names GAAP")
    hist_out = c.earnings_history(symbol="TTWO")
    check(hist_out["convention"] == "EPS in USD per share (Yahoo GAAP basis)", f"history convention names the basis ({hist_out.get('convention')})")
    # report day, before Yahoo posts the actual: 0q (Non-GAAP fallback) is the consensus going in while reported EPS is GAAP
    pend = dict(TT_RAW, hist=TT_HIST[1:], cal={"earnings_date": "2026-11-05"}, eps=[dict(e, last_reported_quarter="2026-06-30") for e in TT_EPS])
    install(pend, [("2026-11-04", 150.0), ("2026-11-05", 150.0)], None, release=None)
    c._cache.clear()
    m = c._earn_model("TTWO", today=dt.date(2026, 11, 5))
    check(m["latest"]["pending"] and m["latest"]["eps"]["est"] == 0.97026 and "Non-GAAP while its reported EPS is GAAP" in (m["note"] or ""),
          f"basis mismatch on the consensus going in is warned ({m['note']})")
    # Neon review fixes: uniform per-row basis overrides default_methodology (7203.T); _yahoo_q0_is handles 2+ quarter stale and future active quarters cleanly
    toy_rows = [y_eps("0q", 79.66, 2, "2026-12-31", "gaap", ccy="JPY", dflt="nongaap"),
                y_eps("+1q", 70.1, 2, "2027-03-31", "gaap", ccy="JPY", dflt="nongaap")]
    check(c._yahoo_history_basis(toy_rows) == "GAAP" and c._yahoo_history_basis(TT_EPS) == "GAAP",
          "headline basis prefers uniform per-row methodology (7203.T GAAP fallback) else default_methodology (TTWO)")
    check(c._yahoo_q0_is(TT_HIST, "2026-11-05", {"0q": y_eps("0q", 0.70, 5, "2026-06-30", "gaap", lrq="2026-09-30")}) is True,
          "2-quarter-stale 0q (end_date <= lrq) for latest reported date returns True")
    check(c._yahoo_q0_is([{"date": "2026-10-30", "eps_actual": 1.85, "eps_estimated": 1.77}], "2026-10-30",
                         {"0q": y_eps("0q", 2.91, 10, "2026-12-31", "gaap", lrq="2026-09-30")}) is False,
          "rolled 0q (end_date > lrq) on an already-reported date returns False")
    check(c._yahoo_q0_is([{"date": "2026-08-26", "eps_actual": 2.22, "eps_estimated": 2.09}], "2026-11-17",
                         {"0q": y_eps("0q", 2.76, 40, "2027-01-31", "nongaap", lrq="2026-07-31")}) is False,
          "pending report day already rolled to future quarter (end_date > d) returns False")
finally:
    c._est_raw, c._nasdaq_forecast, c._today = saved_x
    c._report_info, c._earnings_release, c._last_price, c.history = saved[1], saved[2], saved[3], saved[4]
    c._yahoo_quarter_chart, c._options_chain = saved_chart, saved_chain
    c._cache.clear()

# ---- the analyst-actions patch on the real Yahoo fetcher: no 0.00 targets, newest first
import importlib.util  # noqa: E402

from _common import ROOT  # noqa: E402

spec = importlib.util.spec_from_file_location("run_backend", ROOT / "scripts" / "run_backend.py")
rb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rb)
try:
    from openbb_yfinance.models import price_target as ypt
except ImportError:
    ypt = None
if ypt is not None:
    orig = ypt.YFinancePriceTargetFetcher.transform_data
    try:
        applied = []
        rb.install_yfinance_price_target_fix(applied)
        rows = ypt.YFinancePriceTargetFetcher.transform_data(None, [
            {"published_date": dt.date(2026, 11, 10), "symbol": "NVDA", "analyst_firm": "Cantor Fitzgerald", "price_target": 250.0, "price_target_previous": 350.0},
            {"published_date": dt.date(2026, 11, 12), "symbol": "NVDA", "analyst_firm": "Oppenheimer", "price_target": 0.0, "price_target_previous": 0.0,
             "rating_current": "Perform", "rating_previous": "Outperform"}])
        check(applied and [r.analyst_firm for r in rows] == ["Oppenheimer", "Cantor Fitzgerald"], "analyst actions newest first")
        check(rows[0].price_target is None and rows[0].price_target_previous is None and rows[1].price_target == 250.0, "no target published: blank, not 0.00")
    finally:
        ypt.YFinancePriceTargetFetcher.transform_data = orig


# ---- Yahoo EPS estimates from one quoteSummary answer (earningsTrend + Gaap + NonGaap + earningsHistory), shaped like
# TTWO and 7203.T on 2026-12-01: values come as {"raw": x} even with formatted=false
def _yv(x):
    return {"raw": x, "fmt": str(x)} if x is not None else {}


def _ti(period, end, avg, n=None, ya=None, ccy="USD"):
    return {"period": period, "endDate": end, "earningsEstimate": {"avg": _yv(avg), "low": _yv(round(avg * 0.9, 5) if isinstance(avg, float) else None),
                                                                   "high": _yv(round(avg * 1.1, 5) if isinstance(avg, float) else None), "yearAgoEps": _yv(ya),
                                                                   "numberOfAnalysts": _yv(n), "growth": _yv(None), "earningsCurrency": ccy}}


def _epoch(d):
    return int(dt.datetime(*map(int, d.split("-")), tzinfo=dt.timezone.utc).timestamp())


TT_QS = {"quoteSummary": {"result": [{
    "earningsTrend": {"defaultMethodology": "gaap", "trend": [_ti("0q", "2026-09-30", 0.97026, 20, 0.58), _ti("+1q", "2027-03-31", 2.31101, 9),
                                                              _ti("0y", "2027-03-31", 2.60645, 22), _ti("+1y", "2028-03-31", 6.48918, 21),
                                                              {"period": "+5y", "endDate": None, "earningsEstimate": {}}]},
    "earningsTrendGaap": {"defaultMethodology": "gaap", "trend": [_ti("0q", "2026-09-30", None), _ti("+1q", "2027-03-31", 2.31101),
                                                                  _ti("0y", "2027-03-31", 2.60645), _ti("+1y", "2028-03-31", 6.48918)]},
    "earningsTrendNonGaap": {"defaultMethodology": "gaap", "trend": [_ti("0q", "2026-09-30", 0.97026), _ti("+1q", "2027-03-31", 1.20),
                                                                     _ti("0y", "2027-03-31", 4.90), _ti("+1y", "2028-03-31", 8.20)]},
    "earningsHistory": {"history": [{"quarter": {"raw": _epoch("2025-12-31")}, "epsActual": _yv(0.75)}, {"quarter": {"fmt": "2026-03-31"}, "epsActual": _yv(0.66)},
                                    {"quarter": _epoch("2026-06-30"), "epsActual": _yv(0.73)}, {"quarter": "2026-09-30", "epsActual": _yv(1.05)},
                                    {"quarter": "2026-12-31", "epsActual": {}}]}}]}}
rows = rb.extract_yahoo_earnings_estimates("TTWO", TT_QS)
check([r["period"] for r in rows] == ["0q", "+1q", "0y", "+1y"], "the four estimate periods only")
r0, r1 = rows[0], rows[1]
check((r0["mean"], r0["number_of_analysts"], r0["year_ago_eps"], r0["currency"], r0["end_date"]) == (0.97026, 20, 0.58, "USD", "2026-09-30")
      and isinstance(r0["number_of_analysts"], int) and r0["low"] == 0.87323, "0q: raw values unwrapped, analysts as an integer, period end")
check([r["methodology"] for r in rows] == ["nongaap", "gaap", "gaap", "gaap"] and {r["default_methodology"] for r in rows} == {"gaap"},
      "TTWO: default GAAP, 0q is Non-GAAP (GAAP 0q empty), the rest GAAP")
check({r["last_reported_quarter"] for r in rows} == {"2026-09-30"}, "latest reported quarter from earningsHistory ({raw}, {fmt}, epoch, ISO; no actual skipped)")
check(set(rows[0]) >= {"symbol", "period", "mean", "low", "high", "number_of_analysts", "year_ago_eps", "growth", "currency",
                       "end_date", "default_methodology", "methodology", "last_reported_quarter"} and r1["symbol"] == "TTWO", "standard fields plus the four new ones")
check((rows[1]["gaap_mean"], rows[1]["nongaap_mean"], rows[0]["gaap_mean"], rows[0]["nongaap_mean"]) == (2.31101, 1.20, None, 0.97026)
      and rows[3]["nongaap_mean"] == 8.20 and set(rb.BASIS_ESTIMATE_FIELDS) <= {k[5:] for k in rows[0] if k.startswith("gaap_")},
      "each basis on its own: gaap_* and nongaap_* from Yahoo's per-basis modules")
per = rb.yahoo_basis_estimates({"trend": [{"period": "+1q", "earningsEstimate": {"avg": _yv(5.04236), "numberOfAnalysts": _yv(21)},
                                           "epsTrend": {"current": _yv(1.28578), "30daysAgo": _yv(1.64624), "90daysAgo": _yv(1.62603)},
                                           "epsRevisions": {"upLast7days": _yv(2), "upLast30days": _yv(2), "downLast30days": _yv(1),
                                                            "downLast7Days": _yv(0), "downLast90days": {}}},
                                          {"period": "0y", "epsRevisions": {"upLast30days": _yv(-1)}}, "junk"]})
check(per["+1q"]["mean"] == 5.04236 and per["+1q"]["n"] == 21 and per["+1q"]["trend_30d"] == 1.64624 and per["+1q"]["trend_7d"] is None
      and (per["+1q"]["up_7d"], per["+1q"]["down_7d"], per["+1q"]["up_30d"], per["+1q"]["down_30d"]) == (2, 0, 2, 1)
      and per["0y"]["up_30d"] is None and per["0y"]["mean"] is None and rb.yahoo_basis_estimates(None) == {},
      "per-basis module: Yahoo's mixed-case revision keys, 0 kept, negative unknown")
TOY_QS = {"quoteSummary": {"result": [{
    "earningsTrend": {"defaultMethodology": "normalized", "trend": [_ti("0q", "2026-12-31", 79.66, 2, ccy="JPY"), _ti("+1q", "2027-03-31", 70.1, 2, ccy="JPY"),
                                                                    _ti("0y", "2027-03-31", 300.5, 18, ccy="JPY"), _ti("+1y", "2028-03-31", "bad", 17, ccy="JPY")]},
    "earningsTrendGaap": {"trend": [_ti("0q", "2026-12-31", 79.66), _ti("+1q", "2027-03-31", 70.1), _ti("0y", "2027-03-31", 300.5), _ti("+1y", "2028-03-31", 320.0)]},
    "earningsTrendNonGaap": {"trend": [_ti("0q", "2026-12-31", None), _ti("+1q", "2027-03-31", None), _ti("0y", "2027-03-31", None), _ti("+1y", "2028-13-45", None)]},
    "earningsHistory": {"history": []}}]}}
rows = rb.extract_yahoo_earnings_estimates("7203.T", TOY_QS)
check([r["methodology"] for r in rows] == ["gaap", "gaap", "gaap", None] and {r["default_methodology"] for r in rows} == {"nongaap"}
      and rows[3]["mean"] is None and rows[0]["currency"] == "JPY" and rows[0]["last_reported_quarter"] is None,
      "Toyota: default Non-GAAP ('normalized') but every row GAAP; a non-numeric mean is blank with no basis")
check(rb.extract_yahoo_earnings_estimates("X", {"quoteSummary": {"result": [{"earningsTrend": {"trend": [_ti("0q", "2026-13-45", 1.0)]}}]}})[0]["end_date"] is None
      and rb.extract_yahoo_earnings_estimates("X", {}) == [] and rb.extract_yahoo_earnings_estimates("X", None) == [], "bad end date blank; empty answers: no rows")
no_cmp = rb.extract_yahoo_earnings_estimates("X", {"quoteSummary": {"result": [{"earningsTrend": {"defaultMethodology": "gaap", "trend": [_ti("0q", "2026-12-31", 1.25, 4)]}}]}})
check(no_cmp[0]["methodology"] == "gaap" and not any(k.startswith(("gaap_", "nongaap_")) for k in no_cmp[0]),
      "when Gaap/NonGaap modules are omitted, methodology falls back to defaultMethodology and no per-basis fields are made up")

# the installed patch: one quoteSummary request with the four modules; extract_data is the same coroutine; the original
# fetcher answers for a symbol whose quoteSummary is empty
try:
    from openbb_yfinance.models import earnings_estimates as yfe
except ImportError:
    yfe = None
if yfe is not None:
    import asyncio
    import types

    import yfinance as _yf
    fx = yfe.YFinanceEarningsEstimatesFetcher
    o_a, o_e, o_t = fx.__dict__["aextract_data"], fx.__dict__.get("extract_data"), _yf.Ticker
    asked = []

    class _FakeTicker:
        earnings_estimate = None

        def __init__(self, s):
            self._data = types.SimpleNamespace(get_raw_json=lambda url, params=None, timeout=30: (asked.append((url, params, timeout)),
                                                                                                    TT_QS if s == "TTWO" else {})[1])
    try:
        _yf.Ticker = _FakeTicker
        applied = []
        rb.install_yfinance_estimates_meta(applied)
        check(applied and fx.extract_data is fx.aextract_data and asyncio.iscoroutinefunction(fx.aextract_data), "aextract_data and extract_data: the same coroutine")
        got = asyncio.run(fx.aextract_data(yfe.YFinanceEarningsEstimatesQueryParams(symbol="TTWO")))
        check(len(got) == 4 and got[0]["methodology"] == "nongaap" and len(asked) == 1
              and asked[0][1] == {"modules": "earningsTrend,earningsTrendGaap,earningsTrendNonGaap,earningsHistory", "corsDomain": "finance.yahoo.com",
                                  "formatted": "false", "symbol": "TTWO"} and asked[0][2] == 20 and asked[0][0].endswith("/v10/finance/quoteSummary/TTWO"),
              "one request per symbol with the four modules")
        check(fx.transform_data(None, got)[0].model_dump().get("end_date") == "2026-09-30", "the extra fields survive the data model")
        try:
            asyncio.run(fx.aextract_data(yfe.YFinanceEarningsEstimatesQueryParams(symbol="ZZZZ")))
            empty = "answered"
        except Exception as e:  # noqa: BLE001
            empty = type(e).__name__
        check(empty == "EmptyDataError", f"empty quoteSummary and nothing from the original fetcher: EmptyDataError ({empty})")
    finally:
        _yf.Ticker = o_t
        fx.aextract_data = o_a
        if o_e is not None:
            fx.extract_data = o_e

# ---- the yearly consensus for the ratio grid: which fiscal year a figure is for comes from its period end
from composite.equity import earnings as E  # noqa: E402


def yr(period, end, mean, n=10, basis="nongaap", **kw):
    return {"period": period, "end_date": end, "mean": mean, "low": mean - 1, "high": mean + 1, "number_of_analysts": n, "currency": "USD", "methodology": basis, "default_methodology": "nongaap", **kw}


raw = {"eps": [yr("0q", "2026-12-31", 1.0), yr("0y", "2027-09-30", 9.4, 40), yr("+1y", "2028-09-30", 10.6, 2)], "rev": [{"period": "0y", "mean": 500e9, "number_of_analysts": 35, "currency": "USD"}, {"period": "+1y", "mean": 550e9, "number_of_analysts": 34, "currency": "USD"}]}
got = E.annual_estimates(raw, "2026-09-26")
check([(r["years_ahead"], r["end"], r["eps"], r["eps_n"], r["revenue"], r["revenue_n"]) for r in got["rows"]] == [(1, "2027-09-30", 9.4, 40, 500e9, 35), (2, "2028-09-30", 10.6, 2, 550e9, 34)] and
      (got["basis"], got["eps_currency"], got["revenue_currency"]) == ("Non-GAAP", "USD", "USD"), f"Apple's 52-week year against Yahoo's month end ({got})")
check([(r["years_ahead"], r["end"]) for r in E.annual_estimates(raw, "2027-09-25")["rows"]] == [(1, "2028-09-30")], "a year already reported is no estimate: next year's stays next year's")
check([r["years_ahead"] for r in E.annual_estimates(raw, "2025-09-27")["rows"]] == [2, 3], "statements a year behind: the nearest estimate is two years ahead of them, and says so")
check(E.annual_estimates(raw, "2026-06-30")["rows"] == [] and E.annual_estimates({"eps": [yr("0y", None, 1.0)], "rev": raw["rev"]}, "2026-09-26")["rows"] == [], "another year end, or none given: not guessed")
rev_only = E.annual_estimates({"eps": [], "rev": [{"period": "0y", "end_date": "2027-09-30", "mean": 500e9, "number_of_analysts": 12, "currency": "USD"}]}, "2026-09-26")
check(len(rev_only["rows"]) == 1 and rev_only["rows"][0]["end"] == "2027-09-30" and rev_only["rows"][0]["revenue"] == 500e9 and rev_only["rows"][0]["eps"] is None,
      f"revenue-only forward estimate uses rev.end_date when eps row is absent ({rev_only})")
two = E.annual_estimates({"eps": [yr("0y", "2027-09-30", 9.4, basis="gaap"), yr("+1y", "2028-09-30", 10.6, currency="EUR")], "rev": []}, "2026-09-26")
check([r["eps"] for r in two["rows"]] == [None, 10.6] and two["basis"] == "Non-GAAP" and two["eps_currency"] is None and two["revenue_currency"] is None, f"never two bases in one line, no currency when two are named ({two})")

done("test_earnings")
