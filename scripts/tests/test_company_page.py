"""Markets Summary and Company: the views behind their first screens, offline.

- the strip of the main markets (board, preset "glance")
- ^RVX from Cboe's own daily file, since Yahoo Finance keeps no history of it
- a coin's missing close from the next day's open
- "Latest and next": last and next events of a company, one line each, for a U.S., a Canadian and a euro listing
- the company card beside the text of the snapshot; a person's own peers, all of them"""

import datetime as dt

from _common import check, covered, done

import composite as C
import day_close
import news
import risk
from composite.equity import lookup
from composite.markets import cboe

lookup.PREFETCH_ESTIMATES = False


def fresh():
    C._cache.clear()
    C._backoff.clear()


def near(a, b, tol=1e-9):
    return a is not None and abs(a - b) <= tol


# ---------------------------------------------------------------- ^RVX: the figures of Cboe's RVX_History.csv
CSV = """DATE,OPEN,HIGH,LOW,CLOSE
12/18/2026,21.10,22.40,20.90,21.80
12/21/2026,22.00,23.10,21.70,22.90
12/22/2026,22.80,22.95,21.05,21.15
not a day,1,1,1,1
12/23/2026,21.00,21.40,20.55,
"""
saved = C.fetch, C.cached_disk
try:
    C.fetch = lambda url, **kw: "\ufeff" + CSV
    C.cached_disk = lambda key, ttl, fn, *a, **k: fn()
    rows = cboe.bars("^RVX", "2026-12-01")
    check([r[0] for r in rows] == ["2026-12-18", "2026-12-21", "2026-12-22"] and rows[-1] == ["2026-12-22", 22.8, 22.95, 21.05, 21.15],
          f"^RVX: Cboe's days as published; a line without a day or a close is no price ({rows})")
    week = cboe.bars("^rvx", "2026-12-01", "1W")
    check(week == [["2026-12-18", 21.1, 22.4, 20.9, 21.8], ["2026-12-22", 22.0, 23.1, 21.05, 21.15]], f"a week opens with its first day, keeps its range and closes with its last ({week})")
    check([r[0] for r in cboe.bars("^RVX", "2026-12-21")] == ["2026-12-21", "2026-12-22"], "only days from the start asked for")
    C.fetch = lambda url, **kw: "DATE,OPEN,HIGH,LOW,CLOSE\n"
    try:
        cboe.bars("^RVX", "2026-12-01")
        said = ""
    except C.CompositeError as e:
        said = str(e)
    check("Cboe" in said, "an empty file is an error, not a flat line")
finally:
    C.fetch, C.cached_disk = saved
names = [s["name"] for s in cboe.sources(["^VIX", "^RVX"])]
check(names == ["Yahoo Finance", "Cboe"] and [s["name"] for s in cboe.sources(["^RVX"])] == ["Cboe"] and [s["name"] for s in cboe.sources(["^VIX"])] == ["Yahoo Finance"],
      f"a board names Cboe only when Cboe was read ({names})")

# ---------------------------------------------------------------- a coin without its last close
opens = [100.0, 104.0, 99.0, 107.0, 111.0]
check(day_close.coin_opens({"open": opens}, [104.0, 99.0, 107.0, None, 112.0]) == {3: 111.0}, "a coin opens at the close before: the open after the gap is the missing close")
check(day_close.coin_opens({"open": opens}, [104.0, 98.0, 107.0, None, 112.0]) == {}, "one day that opened elsewhere: nothing is put in")
check(day_close.coin_opens({"open": opens[:3]}, [104.0, None, 112.0]) == {} and day_close.coin_opens({"open": opens}, [104.0, None, 107.0, 111.0, 112.0]) == {},
      "too few days to show the rule, or a gap further back: nothing is put in")

# ---------------------------------------------------------------- the strip
strip = C.BOARDS["glance"]
items = [i for _, sec in strip[1:] for _, i in sec] if not isinstance(strip[1], list) else [i for _, i in strip[1]]
flat = [pair for group in items for pair in (group if isinstance(group, list) else [group])]
symbols = [s for _, s in flat]
check(len(symbols) == 11 and len(set(symbols)) == 11, f"eleven markets, each once ({symbols})")
check({"^GSPC", "^NDX", "ES=F", "^STOXX50E", "^N225", "^VIX", "DX-Y.NYB", "CL=F", "GC=F", "BTC-USD"} <= set(symbols), "shares in three regions, volatility, the dollar, oil, gold and a coin")

# ---------------------------------------------------------------- latest and next
TODAY = dt.date(2026, 12, 29)
EST = {"AAPL": {"cal": {"earnings_date": ["2027-01-28"], "earnings_average": 2.92, "ex_dividend_date": "2026-11-11"}, "eps": [{"period": "0q", "currency": "USD"}],
                "hist": [{"date": "2026-07-30", "eps_estimated": 1.5, "eps_actual": 1.6}, {"date": "2026-11-02", "eps_estimated": 1.98, "eps_actual": 2.10}]},
       "SAP.DE": {"cal": {"earnings_date": ["2027-01-28", "2027-02-02"]}, "eps": [{"period": "0q", "currency": "EUR"}], "hist": []},
       "RY.TO": {"cal": {"earnings_date": ["2027-02-25"], "earnings_average": 4.1, "ex_dividend_date": "2027-01-26"}, "eps": [{"period": "0q", "currency": "CAD"}], "hist": []}}
RATED = {"AAPL": [{"published_date": "2026-11-11", "analyst_firm": "Firm A", "rating_previous": "Hold", "rating_current": "Buy", "price_target": 425.0, "price_target_previous": 425.0},
                  {"published_date": "2026-10-01", "analyst_firm": "Firm B", "rating_current": "Sell"}],
         "SAP.DE": [{"published_date": "2026-05-01", "analyst_firm": "Firm C", "rating_current": "Buy"}]}
CLOSES = [("2026-10-30", 100.0), ("2026-11-02", 98.0), ("2026-11-03", 96.0), ("2026-11-04", 97.0)]
utc = dt.timezone.utc
saved = C._est_raw, C.history, C.api, C._first, C._today, news._sec_8k, news._tmx_releases
try:
    C._today = lambda: TODAY
    C._est_raw = lambda s, **k: {"trend": [], "revs": [], "rev": [], "_failed": [], **EST[s]}
    C.history = lambda syms, start, **k: {s: CLOSES for s in syms}
    C.api = lambda base, path, **k: RATED.get(k["symbol"], [])
    C._first = lambda path, sym, **k: {"currency": "USD"}
    news._sec_8k = lambda s: [{"date": dt.datetime(2026, 11, 9, 21, tzinfo=utc), "title": "AAPL · Other events · 8-K Item 8.01", "url": "https://www.sec.gov/x"},
                              {"date": dt.datetime(2026, 11, 2, 21, tzinfo=utc), "title": "AAPL · Results · 8-K Item 2.02", "url": "https://www.sec.gov/y"}]
    news._tmx_releases = lambda s: [{"date": dt.datetime(2026, 12, 28, tzinfo=utc), "title": "Stocks close higher in Toronto", "url": "https://example.com/market"},
                                    {"date": dt.datetime(2026, 12, 3, tzinfo=utc), "title": "Royal Bank of Canada reports fourth quarter results", "url": "https://example.com/ry"}]
    got = {}
    for sym in EST:
        fresh()
        got[sym] = C.dispatch("company_latest", {"symbol": sym})
    covered("company_latest", "us", got["AAPL"])
    covered("company_latest", "eur", got["SAP.DE"])
    us = {r["what"]: r for r in got["AAPL"]["results"]}
    check([r["what"] for r in got["AAPL"]["results"]] == ["Next report", "Last report", "Filed", "Analysts", "Ex-dividend"], "what comes next, then what happened")
    check(us["Next report"]["date"] == "2027-01-28" and "2.92 USD" in us["Next report"]["said"], f"the next report with its day and consensus ({us['Next report']})")
    # by hand: 2.10 / 1.98 - 1 = +6.1 %; 96 on the day after against 100 on the day before = -4.0 %
    check(us["Last report"]["date"] == "2026-11-02" and "EPS 2.10 USD, 1.98 expected (+6.1%) · share -4.0% in 2 days" in us["Last report"]["said"], f"the newest report against its consensus ({us['Last report']})")
    check(us["Filed"]["date"] == "2026-11-09" and us["Filed"]["said"] == "Other events · 8-K Item 8.01" and us["Filed"]["url"] == "https://www.sec.gov/x", "the newest filing, with its address")
    check(us["Analysts"]["said"] == "Firm A: Hold to Buy, target 425.00 USD", f"the newest rating change; an unchanged target is not a change ({us['Analysts']})")
    check(us["Ex-dividend"]["said"] == "Last ex-dividend date" and got["AAPL"].get("as_of_na") and not got["AAPL"].get("as_of"), "every line has a day of its own, the card claims none")
    eu = {r["what"]: r for r in got["SAP.DE"]["results"]}
    check(list(eu) == ["Next report"] and "Expected by 2027-02-02, date not confirmed" in eu["Next report"]["said"], f"a span of days is said as one; a rating of May is old ({eu})")
    check("filings" in got["SAP.DE"]["convention"] and "rating changes" in got["SAP.DE"]["convention"], "what no free source lists for the listing is said once")
    ca = {r["what"]: r for r in got["RY.TO"]["results"]}
    check(ca["Release"]["url"] == "https://example.com/ry" and "TMX" in [s["name"] for s in got["RY.TO"]["sources"]], f"Canada: the company's own release, not a market report ({ca.get('Release')})")
    check(ca["Ex-dividend"]["said"] == "Next ex-dividend date" and "4.10 CAD" in ca["Next report"]["said"], "a day ahead is the next one; amounts in the currency of the estimates")
    fresh()
    C._est_raw = lambda s, **k: {"cal": {}, "eps": [], "rev": [], "trend": [], "revs": [], "hist": [], "_failed": []}
    news._sec_8k = lambda s: []
    try:
        C.dispatch("company_latest", {"symbol": "VFIAX"})
        kind = "answered"
    except C.CompositeError as e:
        kind = C.kind_of(e)
    check(kind == "not_covered", "nothing dated at all: said as not covered")
finally:
    C._est_raw, C.history, C.api, C._first, C._today, news._sec_8k, news._tmx_releases = saved
    fresh()

# ---------------------------------------------------------------- the company card
saved = C._first, C._usd_rates, C.cached_complete
try:
    C._usd_rates = lambda ccys: {}
    C.cached_complete = lambda key, ttl, fn: fn()
    DATA = {"equity/profile": {"name": "Test Co", "currency": "EUR", "stock_exchange": "GER", "sector": "Technology", "industry_category": "Software", "long_description": "Makes things.", "company_url": "https://www.test.example"},
            "equity/fundamental/metrics": {"market_cap": 1e9, "currency": "EUR", "pe_ratio": 20.04, "forward_pe": 18.0},
            "equity/price/quote": {"currency": "EUR", "exchange": "GER", "last_price": 100.0, "prev_close": 98.0, "year_low": 80.0, "year_high": 130.0, "timestamp": None},
            "equity/estimates/consensus": {"target_consensus": 120.0, "target_median": 121.0, "target_low": 90.0, "target_high": 140.0, "number_of_analysts": 12, "current_price": 100.0, "currency": "EUR", "recommendation": "buy", "recommendation_mean": 1.9}}
    C._first = lambda path, sym, **kw: DATA.get(path, {})
    fresh()
    out = C.dispatch("snapshot", {"symbol": "SAP.DE"})
    card = out["card"]
    groups = {g["title"]: dict(map(tuple, g["rows"])) for g in card["groups"]}
    check(card["name"] == "Test Co" and card["price"] == "100.00 EUR" and card["change"].startswith("+2.0"), f"name, price with its currency, the day's change ({card['price']}, {card['change']})")
    check("Xetra" in card["facts"] and "EUR" not in card["facts"] and "GER" not in card["facts"], f"the exchange by its name, the currency once ({card['facts']})")
    check(list(groups) == ["Price", "Valuation", "Profitability and growth", "Analysts"] and all(len(g) == 6 for g in groups.values()), "four groups of six figures")
    check(groups["Valuation"]["P/E, last 12 months"] == "20.0x" and "120.00 EUR" in groups["Analysts"]["Mean target"] and "+20" in groups["Analysts"]["Mean target"], f"figures with their unit; the target with its distance ({groups['Analysts']})")
    apart = [v for g in groups.values() for k, v in g.items() if k != "Median target" and v.split(" (")[0].split(" – ")[0].rstrip("x") not in out["content"]]
    check(not out.get("as_of") and out.get("as_of_na"), "a quote without a time and without a daily close beside it is not dated by guess")
    kept, DATA["equity/fundamental/metrics"]["price_return_1y"], DATA["equity/price/quote"]["timestamp"] = C.history, 0.05, None
    for last, want in ((100.0, "2026-12-30"), (99.0, None)):
        C.history = lambda syms, start, **k: {s: [("2025-12-29", 95.0), ("2025-12-30", 95.2), ("2026-12-29", 98.0), ("2026-12-30", last)] for s in syms}
        fresh()
        got = C.dispatch("snapshot", {"symbol": "SAP.DE"})
        check((got.get("as_of") or None) == want, f"the price is of the day whose close it is, and of no day when it is not that close ({last}: {got.get('as_of')})")
    C.history = kept
    DATA.update({"equity/fundamental/metrics": {}, "equity/estimates/consensus": {}})
    DATA["equity/profile"].pop("sector")
    fresh()
    fund = C.dispatch("snapshot", {"symbol": "VFIAX"})["card"]["groups"]
    check([g["title"] for g in fund] == ["Price"], f"a fund without margins and analysts shows no table of dashes ({[g['title'] for g in fund]})")
    check(not apart, f"the card says what the text of the view says, and the median target beside it ({apart})")
finally:
    C._first, C._usd_rates, C.cached_complete = saved
    fresh()

# ---------------------------------------------------------------- a person's own peers: the whole group, in every card
own = [f"P{i}" for i in range(1, 31)]
check(C.PEERS_MAX == 25 and risk._symbols(None, "AAPL", ",".join(own))[0:26] == ["AAPL", *own[:25]], "risk beside the comparison counts the same group: up to 25 peers")

done("test_company_page")
