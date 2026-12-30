"""Earnings calendar (/x/earnings_calendar, terminal/earncal.py): Investing.com's calendar service parsed from saved pages
(scripts/tests/fixtures/investing, probed 2026-12-12) with hand-computed figures and surprises; tickers turned into the
terminal's symbols; paging by last_time_scope and the window cut; a page cap or a failed later page answered as partial;
the country filter; the Nasdaq fallback; currencies declared only where they were checked."""

import datetime as dt
import urllib.parse

from _common import ROOT, check, check_as_of, done

import composite as c
import earncal
import xwidgets
from composite.equity import sec_events

FIX = ROOT / "scripts" / "tests" / "fixtures" / "investing"
US10 = (FIX / "earnings_us_2026-12-10.html").read_text(encoding="utf-8")       # 30 U.S. reports, Thursday 2026-12-10
US15 = (FIX / "earnings_us_2026-12-15.html").read_text(encoding="utf-8")       # 19 U.S. reports, 2026-12-15 and 16
INTL = (FIX / "earnings_intl.html").read_text(encoding="utf-8")                # 11 picked listings, 2026-12-10 and 15


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) <= tol


def by_ticker(rows):
    return {r["ticker"]: r for r in rows}


# ---------------------------------------------------------------- figures as printed
A = earncal.amount
check(A("1.64") == 1.64 and A("/\xa0\xa01.64") == 1.64 and A("-0.6392") == -0.6392 and A("0.00") == 0.0 and A("38") == 38.0,
      "plain figures, the consensus cell's leading slash and non-breaking spaces")
check(A("1.43B") == 1_430_000_000.0 and A("828.63M") == 828_630_000.0 and A("769.89K") == 769_890.0 and A("2.1T") == 2_100_000_000_000.0
      and A("1,542M") == 1_542_000_000.0 and A("1,022.45B") == 1_022_450_000_000.0, "K / M / B / T and thousands separators, exactly")
check(all(A(x) is None for x in ("--", "/  --", "", None, "n/a", "1.2X", "B")), "-- and anything else -> None")
check(earncal.surprise(5.66, 4.92) == 0.150407 and earncal.surprise(0.01, -0.03) == 1.333333 and earncal.surprise(1, 0) is None
      and earncal.surprise(None, 1) is None and earncal.surprise(1, None) is None, "surprise: (actual - consensus) / |consensus|, 6 decimals")
# an estimate next to zero: 7.95 against 0.006 was printed as 132,400%
check(earncal.surprise(7.95, 0.006) is None and earncal.surprise(0.11, 0.01) == 10.0 and earncal.surprise(-0.12, 0.01) is None and earncal.surprise(0.01, 0.11) == -0.909091,
      "surprise: none once the difference is more than ten times the estimate, either way")

S = earncal.terminal_symbol
check(S("COST", "United States") == "COST" and S("HEIa", "United States") == "HEI-A" and S("LENb", "United States") == "LEN-B"
      and S("BRK.B", "United States") == "BRK-B" and S("BF/B", "United States") == "BF-B" and S("A_B", "United States") is None,
      "U.S.: share classes in Yahoo spelling, anything odd left blank")
check(S("4194", "Japan") == "4194.T" and S("278A", "Japan") == "278A.T" and S("12345", "Japan") is None, "Tokyo codes -> .T")
check(all(S(t, k) is None for t, k in (("0REQ", "United Kingdom"), ("PAALb", "Denmark"), ("COSTUS", "Peru"), ("EMPa", "Canada"),
                                       ("7828", "Taiwan"), ("COST", "Chile"))), "elsewhere: no symbol (no unambiguous suffix)")

# ---------------------------------------------------------------- the U.S. page of 2026-12-10 (reports out)
rows = earncal.parse_rows(US10)
t = by_ticker(rows)
check(len(rows) == 30 and {r["report_date"] for r in rows} == {"2026-12-10"} and {r["country"] for r in rows} == {"United States"},
      f"30 U.S. reports on 2026-12-10 ({len(rows)})")
cost = t["COST"]
check(cost == {"id": "6443", "report_date": "2026-12-10", "symbol": "COST", "ticker": "COST", "name": "Costco Wholesale Corp",
               "country": "United States", "reporting_time": "After market close", "eps_consensus": 4.92, "eps_actual": 5.66,
               "eps_surprise": 0.150407, "eps_result": "Beat", "revenue_consensus": 74_540_000_000.0, "revenue_actual": 75_770_000_000.0,
               "revenue_surprise": 0.016501, "revenue_result": "Beat", "currency": "", "market_cap": 473_250_000_000.0,
               "mcap_currency": "USD", "period_ending": "2026-11"},
      f"Costco: 5.66 vs 4.92 = +15.04%, 75.77B vs 74.54B = +1.65%, after the close, quarter ending November: {cost}")
cien = t["CIEN"]
check(cien["eps_result"] == "Miss" and cien["eps_surprise"] == -0.091346 and cien["revenue_result"] == "Beat"
      and cien["revenue_surprise"] == 0.022727 and cien["reporting_time"] == "Before market open" and cien["period_ending"] == "2026-10",
      f"Ciena: 1.89 vs 2.08 = -9.13% (red), 1.8B vs 1.76B = +2.27% (green), before the open: {cien}")
check(t["PL"]["eps_surprise"] == 1.333333 and t["PL"]["eps_result"] == "Beat", "Planet Labs: 0.01 against -0.03 is a beat of 133%")
check(t["UEC"]["revenue_actual"] == 0.0 and t["UEC"]["revenue_surprise"] == -1.0 and t["UEC"]["eps_surprise"] == -1.948403,
      f"Uranium Energy: revenue 0.00 against 10M is -100%; -0.12 vs -0.0407 = -194.84%: {t['UEC']}")
check(t["MITK"]["eps_result"] == "In line" and t["MITK"]["eps_surprise"] == 0.0, "Mitek: 0.19 vs 0.19 uncoloured = in line")
check(t["KEN"]["eps_actual"] == 1.13 and t["KEN"]["eps_consensus"] is None and t["KEN"]["eps_surprise"] is None
      and t["KEN"]["eps_result"] == "" and t["KEN"]["reporting_time"] == "", "Kenon: no consensus, no surprise, no rating; time not given")
check(t["SKHSY"]["eps_actual"] == 0.3571 and t["SKHSY"]["market_cap"] == 13_020_000_000.0 and t["SKHSY"]["mcap_currency"] == "USD"
      and t["SKHSY"]["currency"] == "", "an OTC ADR: market cap in dollars, figures without a declared currency")
check(t["CBKCQ"]["market_cap"] == 38.0 and t["CBKCQ"]["eps_actual"] is None, "a market cap of 38 dollars stays 38")
check(sum(r["reporting_time"] == "Before market open" for r in rows) == 15 and sum(r["reporting_time"] == "After market close" for r in rows) == 9,
      "15 before the open, 9 after the close, 6 not given")

# ---------------------------------------------------------------- the U.S. page of 2026-12-15/16 (to come)
rows15 = earncal.parse_rows(US15)
t15 = by_ticker(rows15)
check(len(rows15) == 19 and [r["report_date"] for r in rows15].count("2026-12-15") == 8, f"8 + 11 reports over two days ({len(rows15)})")
check(t15["HEIa"]["symbol"] == "HEI-A" and t15["HEI"]["symbol"] == "HEI" and t15["LENb"]["symbol"] == "LEN-B" and t15["LEN"]["symbol"] == "LEN",
      "class shares: HEIa -> HEI-A, LENb -> LEN-B, each its own row")
check(t15["HEIa"]["eps_consensus"] == 1.64 and t15["HEIa"]["eps_actual"] is None and t15["HEIa"]["eps_surprise"] is None
      and t15["HEIa"]["eps_result"] == "" and t15["HEIa"]["revenue_consensus"] == 1_430_000_000.0, "a report to come: consensus only")
check(t15["WOR"]["period_ending"] == "2026-11" and t15["OPTT"]["market_cap"] == 769_890.0, "fiscal quarter ending November; 769.89K")
eh = t15["EH"]
check(eh["eps_actual"] == -2.45 and eh["eps_consensus"] == -0.6392 and eh["eps_surprise"] == -2.832916 and eh["revenue_actual"] == 144_270_000.0
      and eh["currency"] == "" and eh["mcap_currency"] == "USD",
      f"EHang (figures in yuan, market cap in dollars: checked against Yahoo): no currency on the figures: {eh}")

# ---------------------------------------------------------------- other countries: currency only where it was checked
ri = earncal.parse_rows(INTL)
ti = by_ticker(ri)
sek = ti["1928"]
check(sek["symbol"] == "1928.T" and sek["currency"] == "JPY" and sek["mcap_currency"] == "JPY" and sek["eps_actual"] == 57.75
      and sek["eps_consensus"] == 74.3 and sek["eps_surprise"] == -0.222746 and sek["revenue_actual"] == 1_022_450_000_000.0
      and sek["revenue_surprise"] == -0.079438 and sek["market_cap"] == 2_100_000_000_000.0 and sek["eps_result"] == "Miss",
      f"Sekisui House in Tokyo: yen (EPS 57.75 = Yahoo's), 57.75 vs 74.3 = -22.27%, 1,022.45B vs 1,110.68B = -7.94%: {sek}")
check(ti["8972"]["revenue_consensus"] == 38_301_000_000.0 and ti["278A"]["symbol"] == "278A.T" and ti["4194"]["eps_consensus"] is None,
      "38,301M; an alphanumeric Tokyo code; a Tokyo listing without EPS consensus")
check(ti["0I47"]["eps_actual"] == 5.66 and ti["0I47"]["currency"] == "" and ti["0I47"]["mcap_currency"] == "" and ti["0I47"]["symbol"] is None,
      "Costco's London line (quoted in dollars): no currency, no symbol")
check(ti["0REQ"]["eps_consensus"] == 17.3 and ti["PAALb"]["eps_consensus"] == 17.3 and ti["0REQ"]["country"] == "United Kingdom"
      and ti["PAALb"]["country"] == "Denmark" and ti["0REQ"]["currency"] == ti["PAALb"]["currency"] == "",
      "a Danish company in London and Copenhagen: two rows, both in kroner, neither given a currency")
check(len(ri) == 11 and ti["OVSm"]["country"] == "Euro Zone" and ti["7828"]["eps_actual"] == 4.02, "11 listings")
check(earncal.parse_rows("") == [] and earncal.parse_rows("<tr><td>x</td></tr>") == []
      and earncal.parse_rows('<tr><td colspan="9" class="noResults center">No Earning Reports have been scheduled</td></tr>') == [],
      "empty, foreign and no-results HTML -> no rows")

# ---------------------------------------------------------------- countries
check(earncal.countries(None) == (["United States"], [5]), "no country: the U.S.")
check(earncal.countries("all") == ([], []) and earncal.countries("") == ([], []) and earncal.countries("Japan, all") == ([], []), "all / empty: every country")
check(earncal.countries("japan, US, Japan") == (["Japan", "United States"], [35, 5]) and earncal.countries("euro area")[1] == [72],
      "names and aliases, in the order given, once")
try:
    earncal.countries("Japan, Narnia")
    check(False, "an unknown country is refused")
except c.CompositeError as e:
    check(e.kind == "input" and "Narnia" in str(e), f"an unknown country is an input error naming it: {e}")


# ---------------------------------------------------------------- the service: pages by last_time_scope, the window cut
def scope(day):
    return int(dt.datetime(*map(int, day.split("-")), tzinfo=dt.timezone.utc).timestamp())


check(scope("2026-12-10") == 1796860800, "last_time_scope of 2026-12-10 = midnight UTC (as the service sent it)")
calls, FAIL = [], set()
COST_AGAIN = US10[:US10.index("</tr>", US10.index("Costco")) + 5]            # the day header and Costco's row, sent twice
PAGES = {None: {"data": US10, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-10")},
         scope("2026-12-10"): {"data": US15 + COST_AGAIN, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-16")}}


# the SEC's index, by hand: Costco (reported 2026-12-10) filed its results the same day with exhibits 99.1 and 99.2, and an 8-K without item 2.02 the day
# before; Ciena filed an 8-K of 2026-12-10 without item 2.02 and its last quarter's results on 2026-12-05; SK hynix files no 8-K
sec_events._tickers = lambda: {"COST": "909832", "CIEN": "936395"}
SEC = {"asked": [], "fail": False, "total": None}


def filing(cik, n, day, items, *types):
    acc = f"0000000009-26-{n:06d}"
    return [{"_id": f"{acc}:d{i}.htm", "_source": {"adsh": acc, "form": "8-K", "file_type": t, "file_date": day, "items": items, "ciks": [cik]}} for i, t in enumerate(types)]


SEC_HITS = (filing("0000909832", 1, "2026-12-10", ["2.02", "9.01"], "EX-99.2", "8-K", "EX-99.1") + filing("0000909832", 2, "2026-12-09", ["5.02"], "8-K", "EX-99.1")
            + filing("0000936395", 3, "2026-12-10", ["7.01"], "8-K", "EX-99.1") + filing("0000936395", 4, "2026-12-05", ["2.02"], "8-K", "EX-99.1"))


def fake_fetch(url, provider=None, parse="bytes", data=None, headers=None, **kw):
    if provider == "sec_efts":
        SEC["asked"].append(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query))
        if SEC["fail"]:
            raise c.CompositeError("HTTP 500", kind="upstream")
        if SEC.get("pages"):
            total, hits = SEC["pages"][SEC["asked"][-1]["ciks"][0]]
            if hits is None:
                raise c.CompositeError("HTTP 500", kind="upstream")
            return {"hits": {"total": {"value": total}, "hits": hits}}
        return {"hits": {"total": {"value": SEC["total"] or len(SEC_HITS)}, "hits": SEC_HITS}}
    q = urllib.parse.parse_qs(data.decode())
    calls.append((url, provider, q, headers))
    page = int(q["limit_from"][0])
    if page in FAIL:
        raise c.CompositeError("HTTP 403", kind="upstream")
    return PAGES[int(q["last_time_scope"][0]) if "last_time_scope" in q else None]


saved = c.fetch, c.api
try:
    c.fetch = fake_fetch
    got = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    q0, q1 = calls[0][2], calls[1][2]
    check(calls[0][0] == earncal.URL and calls[0][1] == "investing" and calls[0][3]["X-Requested-With"] == "XMLHttpRequest"
          and calls[0][3]["Referer"] == earncal.PAGE, "POST to the earnings service under the investing policy")
    check(q0["dateFrom"] == ["2026-12-10"] and q0["dateTo"] == ["2026-12-17"] and q0["currentTab"] == ["custom"] and q0["limit_from"] == ["0"]
          and q0["country[]"] == ["5"] and "last_time_scope" not in q0,
          f"first page: the window up to the day after (later pages leave dateTo out), the U.S. id: {q0}")
    check(q1["limit_from"] == ["1"] and q1["last_time_scope"] == [str(scope("2026-12-10"))] and len(calls) == 2,
          f"second page after the first page's last day; none after the page that reached the window's end: {q1}, {len(calls)} calls")
    check(len(got) == 49 and "id" not in got[0] and sorted({r["report_date"] for r in got}) == ["2026-12-10", "2026-12-15", "2026-12-16"],
          f"30 + 19 reports, a row repeated on the next page kept once ({len(got)})")
    calls.clear()
    short = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 15), [5])
    check(len(short) == 38 and max(r["report_date"] for r in short) == "2026-12-15" and len(calls) == 2,
          f"rows after the window's end cut (8 of 2026-12-16's 11 left out: 30 + 8 = 38) ({len(short)})")

    FAIL.add(1)
    part = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    check(isinstance(part, c.Partial) and part.missing == ["Investing.com reports from 2026-12-11 to 2026-12-16 (a later page did not load)"]
          and len(part.value) == 30, f"a later page failing: the days read kept, the rest named as missing: {part!r}")
    FAIL.clear()
    saved_max = earncal.MAX_PAGES
    try:
        earncal.MAX_PAGES = 1                   # the first page says more follow: a cap reached is partial, never a silent cut
        capped = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    finally:
        earncal.MAX_PAGES = saved_max
    check(isinstance(capped, c.Partial) and capped.missing == ["Investing.com reports from 2026-12-11 to 2026-12-16 (more than 1 pages)"],
          f"page cap reached: partial: {capped!r}")
    FAIL.add(0)
    try:
        earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
        check(False, "first page failing raises")
    except c.CompositeError as e:
        check("Investing.com" in str(e) or str(e) == "HTTP 403", f"first page failing raises: {e}")
    FAIL.clear()
    # the live service (every country, 2026-12-10..16) sends bind_scroll_handler false on page 0 although page 1 holds
    # the 14th to the 16th: the flag never stops paging, only an empty page or the window's last day sent does
    PAGES[None] = {"data": US10, "bind_scroll_handler": False, "last_time_scope": scope("2026-12-10")}
    PAGES[scope("2026-12-10")]["bind_scroll_handler"] = False
    calls.clear()
    one = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [])
    check(not isinstance(one, c.Partial) and len(one) == 49 and len(calls) == 2 and "country[]" not in calls[0][2],
          f"bind_scroll_handler false with days still to come: the next page asked (30 + 19); every country: no country[] ({len(one)}, {len(calls)} calls)")
    NO_RESULTS = '<tr><td colspan="9" class="noResults center">No Earning Reports have been scheduled</td></tr>'
    # a true empty page as the live service sends it (probed 2026-12-12): last_time_scope false, rows_num absent
    PAGES[scope("2026-12-10")] = {"data": NO_RESULTS, "bind_scroll_handler": False, "last_time_scope": False, "rows_num": None}
    calls.clear()
    tail = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    check(not isinstance(tail, c.Partial) and len(tail) == 30 and len(calls) == 2,
          f"an empty page after the 10th: no reports later in the window, complete ({tail!r:.80})")
    # an empty page that is not that (a throttle's bare answer; rows counted but none readable): never the end
    for bad_page, why in (({"data": ""}, "bare"), ({"data": "<tr><td>changed</td></tr>", "rows_num": 172, "last_time_scope": scope("2026-12-16")}, "drift")):
        PAGES[scope("2026-12-10")] = bad_page
        cut_short = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
        check(isinstance(cut_short, c.Partial) and cut_short.missing == ["Investing.com reports from 2026-12-11 to 2026-12-16 (a later page came back unreadable)"]
              and len(cut_short.value) == 30, f"a later page empty but not the end ({why}): partial: {cut_short!r:.200}")
    PAGES[scope("2026-12-10")] = {"data": US10, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-10")}
    calls.clear()
    again = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    check(isinstance(again, c.Partial) and again.missing == ["Investing.com reports from 2026-12-11 to 2026-12-16 (the source repeated a page)"]
          and len(again.value) == 30 and len(calls) == 2, f"a page that does not move past the last day: partial after 2 requests, not {earncal.MAX_PAGES}: {again!r:.200}")
    PAGES[None] = {"data": "<tr><td>changed</td></tr>", "rows_num": 196, "last_time_scope": scope("2026-12-11")}
    try:
        earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
        check(False, "a first page with rows none of which can be read raises")
    except c.CompositeError as e:
        check(e.kind == "upstream" and "could not read" in str(e), f"a first page unreadable: an upstream error, not an empty calendar: {e}")
    PAGES[None] = {"data": US10, "bind_scroll_handler": True}
    calls.clear()
    blind = earncal.fetch_investing(dt.date(2026, 12, 10), dt.date(2026, 12, 16), [5])
    check(isinstance(blind, c.Partial) and blind.missing == ["Investing.com reports from 2026-12-10 to 2026-12-16 (the source did not say which days it sent)"]
          and len(blind.value) == 30 and len(calls) == 1, f"rows without last_time_scope: partial, never a silent cut: {blind!r:.200}")
    PAGES[scope("2026-12-10")] = {"data": US15 + COST_AGAIN, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-16")}
    PAGES[None] = {"data": '<tr><td colspan="9" class="noResults center">No Earning Reports have been scheduled</td></tr>',
                   "bind_scroll_handler": False, "last_time_scope": False, "rows_num": 0}
    check(earncal.fetch_investing(dt.date(2026, 12, 12), dt.date(2026, 12, 13), [5]) == [], "a weekend without reports: no rows")
    PAGES[None] = {"data": US10, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-10")}

    # ---------------------------------------------------------------- the view (strict contract)
    SAT = dt.date(2026, 12, 12)
    c.reset_runtime_caches()
    calls.clear()
    out = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
    res = out["results"]
    check(out["status"] == "ok" and out["sources"][0]["name"] == "Investing.com" and calls[0][2]["country[]"] == ["5"] and len(res) == 49,
          f"default country the U.S.: {out['status']} {out['sources']} {len(res)}")
    check_as_of("earnings_calendar", out, "2026-12-10", "U.S. week: the newest report out by today (EHang's actual under 2026-12-15 is ignored)")
    check([r["symbol"] for r in res[:3]] == ["COST", "CIEN", "SKHSY"] and [r["symbol"] for r in res if r["report_date"] == "2026-12-15"][:2] == ["HEI-A", "HEI"],
          f"by day, then the largest market cap first (ties by name): {[r['symbol'] for r in res[:3]]}")
    check(all(set(r) >= {"report_date", "symbol", "name", "reporting_time", "eps_consensus", "period_ending"} for r in res) and "id" not in res[0],
          "the fields the .ics export and the watchlist filter read")
    check(out["notes"] == [earncal.NOTE_FIGURES, earncal.NOTE_EARLY.format(n="1 report", names="EH")]
          and out["controls"] == {"window": "range", "day": ""},
          f"U.S. figures carry no currency, said once; market caps all in dollars (no note); EHang's results under a "
          f"later date said: {out.get('notes')}")
    cost, cien, hynix = res[:3]
    check(cost["sec_filed"] == "2026-12-10" and cost["release_url"] == "https://www.sec.gov/Archives/edgar/data/909832/000000000926000001/d2.htm",
          f"Costco: the 8-K with item 2.02 and its exhibit 99.1, not 99.2 ({cost['sec_filed']}, {cost['release_url']})")
    check([(r["sec_filed"], r["release_url"]) for r in (cien, hynix)] == [(None, None)] * 2 and not any(r["sec_filed"] for r in res if r["report_date"] > "2026-12-12"),
          "no item 2.02 near the report date, or a foreign company: blank, not a claim")
    q = SEC["asked"][0]
    check(len(SEC["asked"]) == 1 and q["ciks"] == ["0000909832,0000936395"] and q["forms"] == ["8-K"] and (q["startdt"], q["enddt"]) == (["2026-12-09"], ["2026-12-13"])
          and [s["name"] for s in out["sources"]] == ["Investing.com", "SEC EDGAR"], f"one search for all companies ({SEC['asked']}, {out['sources']})")
    c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
    check(len(SEC["asked"]) == 1, "kept for the next request")
    c.reset_runtime_caches()
    SEC["asked"].clear()
    late = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": dt.date(2026, 12, 17)})
    check(not any(r["sec_filed"] for r in late["results"] if r["report_date"] == "2026-12-10") and not any("0000909832" in q["ciks"][0] for q in SEC["asked"]),
          "7 days, today included: a report of the day before them is not looked for")
    c.reset_runtime_caches()
    SEC.update(fail=True)
    lost = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
    check(lost["status"] == "partial" and len(lost["results"]) == 49 and lost["results"][0]["sec_filed"] is None and any("SEC 8-K filings of results" in n for n in lost["notes"])
          and [s["name"] for s in lost["sources"]] == ["Investing.com"], f"the SEC down: the calendar stands, the gap is said ({lost['status']}, {lost['notes']})")
    c.reset_runtime_caches()
    SEC.update(fail=False, total=5000)
    SEC["asked"].clear()
    many = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
    check(len(SEC["asked"]) == 3 and many["status"] == "partial", f"an answer longer than a page: each company alone, then the gap is said ({len(SEC['asked'])})")
    asked, real = [], earncal.offerings._page
    earncal.offerings._page = lambda params, at: asked.append(params["ciks"]) or ([], 5000)
    try:
        hits, doubt, error = earncal.offerings.company_hits({}, [str(i) for i in range(40)], 20, earncal.CONFIRM_ASKS)
    finally:
        earncal.offerings._page = real
    check(len(asked) == earncal.CONFIRM_ASKS and doubt == {str(i) for i in range(40)} and (hits, error) == ([], None), f"never more than {earncal.CONFIRM_ASKS} requests ({len(asked)}, {len(doubt)})")
    # 120 documents: more than a page may leave one out, so the companies are asked for by halves. A half that fails, or lists fewer than it counts, is said
    other = [h for i in range(120) for h in filing("0000936395", 100 + i, "2026-12-09", ["5.02"], "8-K")]
    both, cost, ciena = "0000909832,0000936395", "0000909832", "0000936395"
    for pages, day, status, n in (({both: (120, other[:100]), cost: (len(SEC_HITS), SEC_HITS), ciena: (1, other[:1])}, "2026-12-10", "ok", 3),
                                  ({both: (120, other[:100]), cost: (0, None), ciena: (1, other[:1])}, None, "partial", 3),
                                  ({both: (len(SEC_HITS) + 1, SEC_HITS)}, "2026-12-10", "partial", 2)):
        c.reset_runtime_caches()
        SEC["asked"].clear()
        SEC.update(total=None, pages=pages)
        got = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
        check((got["results"][0]["sec_filed"], got["status"], len(SEC["asked"])) == (day, status, n), f"by halves ({got['results'][0]['sec_filed']}, {got['status']}, {len(SEC['asked'])})")
    # preliminary results the day before, the final ones on the day, an amended release after: the day's own filing
    c.reset_runtime_caches()
    three = [h for n, d in ((11, "2026-12-09"), (12, "2026-12-10"), (13, "2026-12-12")) for h in filing("0000909832", n, d, ["2.02"], "8-K", "EX-99.1")]
    SEC.update(total=None, pages={both: (3, three)})
    got = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})["results"][0]
    check(got["sec_filed"] == "2026-12-10" and "/000000000926000012/" in got["release_url"], f"the filing nearest the report date ({got['sec_filed']}, {got['release_url']})")
    SEC.update(total=None, pages=None)
    check(out["notes"][1].startswith("Results already out for 1 report dated after today (EH): "), f"the early-results note reads: {out['notes'][1]}")
    c.reset_runtime_caches()
    calls.clear()
    wk = c.dispatch("earnings_calendar", {"window": "this_week", "today": SAT})
    check(calls[0][2]["dateFrom"] == ["2026-12-07"] and calls[0][2]["dateTo"] == ["2026-12-14"] and wk["controls"] == {"window": "this_week", "day": ""},
          f"this week from Saturday 2026-12-12: Monday 7 to Sunday 13 (asked to the 14th): {calls[0][2]}")
    c.reset_runtime_caches()
    calls.clear()
    pick = c.dispatch("earnings_calendar", {"day": "2026-12-10", "window": "next_week", "today": SAT})
    check(pick["controls"] == {"window": "day", "day": "2026-12-10"} and calls[0][2]["dateFrom"] == ["2026-12-10"] and len(pick["results"]) == 30,
          "a picked day wins over the chips")
    for bad in ({"start_date": "2026-12-16", "end_date": "2026-12-10"}, {"start_date": "2026-12-01", "end_date": "2026-12-20"},
                {"start_date": "12/10"}, {"country": "Atlantis"}):
        try:
            c.dispatch("earnings_calendar", dict(bad, today=SAT))
            check(False, f"bad input refused: {bad}")
        except c.CompositeError as e:
            check(e.kind == "input", f"bad input is an input error: {bad} -> {e.kind}")

    PAGES[None] = {"data": INTL, "bind_scroll_handler": False, "last_time_scope": scope("2026-12-15")}
    c.reset_runtime_caches()
    calls.clear()
    world = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-15", "country": "all", "today": SAT})
    check("country[]" not in calls[0][2] and len(world["results"]) == 11
          and world["notes"] == [earncal.NOTE_FIGURES, earncal.NOTE_CAP, earncal.NOTE_EARLY.format(n="1 report", names="7828")],
          f"every country: no filter sent; both notes (figures and market caps without a currency); a result under "
          f"a later date named by its ticker where no terminal symbol: {world.get('notes')}")
    check_as_of("earnings_calendar", world, "2026-12-10", "every country: Sekisui House's report out on 2026-12-10")
    order = [(r["report_date"], r["mcap_currency"], r["market_cap"]) for r in world["results"] if r["market_cap"] is not None]
    rank = {"USD": 0, "": 2}
    undeclared = [(r["report_date"], r["name"]) for r in world["results"] if r["market_cap"] is not None and not r["mcap_currency"]]
    check(undeclared == sorted(undeclared) and len(undeclared) >= 2,
          f"caps of no declared currency (TWD 48.84B, DKK 14.44B, EUR 1.39B...) never ranked against each other: by name: {undeclared}")
    check(order == sorted(order, key=lambda o: (o[0], rank.get(o[1], 1), o[1], -o[2] if o[1] else 0))
          and [r["symbol"] for r in world["results"][:2]] == ["1928.T", "8972.T"]
          and world["results"][2]["mcap_currency"] == "",
          f"each day: caps ranked only within one currency (yen before caps of no declared currency, never compared "
          f"as numbers across them): {order}")
    c.reset_runtime_caches()
    jp = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-15", "country": "Japan", "today": SAT})
    check(calls[-1][2]["country[]"] == ["35"] and {r["country"] for r in jp["results"]} == {"Japan"} and len(jp["results"]) == 4
          and not jp.get("notes"), f"Japan: id 35 asked, rows of other countries dropped even if sent, all in yen: {jp.get('notes')}")
    # Wednesday 2026-12-09 in New York: Sekisui House's 2026-12-10 Tokyo report may already be out (Tokyo is a day
    # ahead), so it is not called early (New York's own day alone would: 2026-12-10 > 2026-12-09)
    c.reset_runtime_caches()
    wed = c.dispatch("earnings_calendar", {"start_date": "2026-12-09", "end_date": "2026-12-15", "country": "Japan", "today": dt.date(2026, 12, 9)})
    check(not wed.get("notes") and any(r["symbol"] == "1928.T" and r["eps_actual"] is not None for r in wed["results"]),
          f"a Tokyo report dated New York's tomorrow is not early: {wed.get('notes')}")
    check_as_of("earnings_calendar", wed, "2026-12-10", "Tokyo: Sekisui House's report counts for as_of on New York's eve")
    PAGES[None] = {"data": US10, "bind_scroll_handler": True, "last_time_scope": scope("2026-12-10")}

    # ---------------------------------------------------------------- Investing.com refusing: Nasdaq instead (U.S. listings), said so
    FAIL.add(0)
    asked = []

    def fake_api(base, path, **params):
        asked.append((path, params))
        return [{"report_date": "2026-12-10", "symbol": "COST", "name": "Costco Wholesale Corporation", "eps_consensus": 4.92, "eps_actual": 5.66,
                 "reporting_time": "after-hours", "market_cap": 473250000000.0, "period_ending": "2026-11"},
                {"report_date": "2026-12-15", "symbol": "HEI.A", "name": "HEICO Corporation", "eps_consensus": 1.64, "eps_actual": None,
                 "reporting_time": "not-supplied", "market_cap": None, "period_ending": "2026-10"},
                {"report_date": "2026-12-20", "symbol": "NKE", "name": "outside the window"}]
    near = [("HUCK", 0.006, 7.95), ("ZERO", 0, 0.4), ("SOON", 0.006, None), ("GOOD", 0.02, 0.05)]
    c.api = lambda *a, **k: [{"report_date": "2026-12-10", "symbol": s, "name": s, "eps_consensus": est, "eps_actual": act} for s, est, act in near]
    c.reset_runtime_caches()
    nm = {r["symbol"]: r for r in c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})["results"]}
    check(all(nm[s]["eps_surprise"] is None and nm[s]["_text"] == {"eps_surprise": "n.m."} and "ten times the estimate" in nm[s]["_why"]["eps_surprise"] for s in ("HUCK", "ZERO"))
          and "_text" not in nm["SOON"] and nm["SOON"]["eps_surprise"] is None and "_text" not in nm["GOOD"] and nm["GOOD"]["eps_surprise"] == 1.5,
          f"n.m. with its reason only where both figures are there and the estimate is next to zero: {nm}")
    c.api = fake_api
    c.reset_runtime_caches()
    fb = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
    check(fb["status"] == "fallback" and fb["sources"][0]["name"] == "Nasdaq" and any("Nasdaq used instead" in n for n in fb["notes"])
          and earncal.NOTE_FIGURES not in fb["notes"], f"fallback said; Nasdaq prints dollars, so no currency note: {fb['status']} {fb['notes']}")
    check_as_of("earnings_calendar", fb, "2026-12-10", "Nasdaq fallback: Costco's report out")
    check(asked[0] == ("equity/calendar/earnings", {"provider": "nasdaq", "start_date": "2026-12-10", "end_date": "2026-12-16"}), f"Nasdaq asked: {asked}")
    f0, f1 = fb["results"]
    check(len(fb["results"]) == 2 and f0["symbol"] == "COST" and f0["eps_surprise"] == 0.150407 and f0["reporting_time"] == "After market close"
          and f0["currency"] == "USD" and f0["mcap_currency"] == "USD" and f0["revenue_actual"] is None
          and f1["symbol"] == "HEI-A" and f1["reporting_time"] == "" and f1["period_ending"] == "2026-10",
          f"Nasdaq rows: HEI.A -> HEI-A, times named, dollars, no revenue, the window cut: {fb['results']}")
    c.reset_runtime_caches()
    fbw = c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "country": "all", "today": SAT})
    check(fbw["status"] == "partial" and any("Nasdaq lists U.S. listings only" in n for n in fbw["notes"]) and any("Nasdaq used instead" in n for n in fbw["notes"]),
          f"every country through Nasdaq: partial, the missing countries named: {fbw['notes']}")
    c.reset_runtime_caches()
    asked.clear()
    try:
        c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "country": "Japan", "today": SAT})
        check(False, "Japan with Investing.com down raises")
    except c.CompositeError as e:
        check(not asked and ("Investing.com" in str(e) or "403" in str(e)), f"Japan only: no Nasdaq fallback, Investing.com's error: {e}")

    def down(base, path, **params):
        raise c.CompositeError("Nasdaq rate limit active (HTTP 429).", kind="rate_limited")
    c.api = down
    c.reset_runtime_caches()
    try:
        c.dispatch("earnings_calendar", {"start_date": "2026-12-10", "end_date": "2026-12-16", "today": SAT})
        check(False, "both sources down raises")
    except c.CompositeError as e:
        check("Investing.com" in str(e) or "403" in str(e), f"both down: Investing.com's error, not Nasdaq's: {e}")
    FAIL.clear()
    check(c.static_sources("earnings_calendar", {})[0]["name"] == "Investing.com", "static sources")
finally:
    c.fetch, c.api = saved
    c.reset_runtime_caches()

# ---------------------------------------------------------------- the card
w = xwidgets.widgets()["x_earnings_calendar"]
fields = [col["field"] for col in w["data"]["table"]["columnsDefs"]]
check(w["endpoint"] == "/x/earnings_calendar" and fields[:2] == ["report_date", "symbol"]
      and {"name", "reporting_time", "eps_consensus", "period_ending", "eps_actual", "eps_surprise", "revenue_actual", "market_cap", "currency"} <= set(fields),
      f"card columns: date and symbol first, the calendar fields kept: {fields}")
pm = {p["paramName"]: p for p in w["params"]}
check(pm["country"]["value"] == "United States" and pm["window"]["value"] == "upcoming"
      and [s.get("param") for s in w["strip"]] == ["window", "day", "country"] and w["strip"][2]["on"] == "all",
      "the U.S. by default; Days chips, a day picker and an All countries chip")
units = {col["field"]: col.get("unit") for col in w["data"]["table"]["columnsDefs"] if col["cellDataType"] == "number"}
check(units == {"eps_consensus": "row", "eps_actual": "row", "eps_surprise": "fraction", "revenue_consensus": "row", "revenue_actual": "row",
                "revenue_surprise": "fraction", "market_cap": "row"}, f"every number column declares its unit: {units}")

done("test_earnings_calendar")
