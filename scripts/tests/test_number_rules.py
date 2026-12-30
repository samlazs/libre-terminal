
"""Recorded inputs for the financial calculation rules. No provider calls."""
import json
from datetime import date
from unittest.mock import patch
from _common import check, done
from dashboards.overrides import CONCEPTS
import composite as C
import valuation as V
import run_backend as backend
from composite.equity import lookup, ownership, statement_fx
from composite.equity.earnings import _earn_model


# Lloyds FY25 20-F and Dec 17 RNS. HSBC FY25 20-F and Dec 29 buyback.
for unit, major in (("GBp", "GBP"), ("GBX", "GBP"), ("GBx", "GBP"), ("ZAc", "ZAR"),
                    ("ZAC", "ZAR"), ("ILA", "ILS"), ("ILX", "ILS")):
    raw = dict(currency=major, price_to_book=113, book_value=47668/59790)
    r = C._ev_parts(raw, unit, {unit: .01}, "LLOY.L")
    check(r["pb"] is None and "minor" in r["note"], f"{unit} cannot verify Yahoo P/B without a price")
    r = C._ev_parts(dict(raw, current_price=90.09), unit, {unit: .01})
    check(round(r["pb"], 2) == 1.13, f"{unit} in major book units")
hsbc = dict(currency="USD", price_to_book=105.43, book_value=198225e6/17096522367)
check(C._ev_parts(hsbc, "GBp", {"GBp": .01*1.0662/.83415, "USD": 1})["pb"] is None, "HSBC no verified price")






# BP FY25 20-F distribution and HSBC Dec 29 6-K price, paired as a unit test.
for quote, close, cash, amount in [("GBp", 1222.35, "GBP", .24509), ("GBP", 12.2235, "GBp", 24.509)]:
    tr = C.total_return([("a", close), ("b", close)], {"a": amount, "b": amount}, quote_ccy=quote, div_ccy=cash)
    check(round(100*(tr[1][1]/tr[0][1]-1), 2) == 2.01, "only ex date after base, same units")


def bars(values, units):
    rows = [dict(date=f"2026-12-{21+i}", close=v, currency=u) for i, (v, u) in enumerate(zip(values, units))]
    with patch.object(C, "api", return_value=rows):
        return C._fetch_history(["TEST"], "2026-12-21", "1d", False)["TEST"]


check(bars([2650, 26.5], ["GBp", "GBP"])[0][1] == 26.5, "declared transition")
check(not bars([2650, 26.5], [None, "GBP"]), "unknown transition")
check(not bars([2650, 26.5, 2650], [None]*3), "alternating unmarked unit jumps")
check(C._ret(bars([26.5, .265], ["GBP"]*2), "1D") == -.99, "single real loss survives")



# SEC annual revenues, local tags first.
facts = [dict(symbol=s, unit=u, form="20-F" if s != "NVDA" else "10-K", span="annual",
              period_ending=d, value=v*1e9) for s, u, d, v in [
    ("TSM", "TWD", "2024-12-31", 2894.3077), ("TSM", "USD", "2024-12-31", 88.268),
    ("NVDA", "USD", "2025-01-26", 130.497), ("NVDA", "USD", "2026-01-25", 215.938),
    ("TM", "JPY", "2025-03-31", 48036.704), ("NVO", "DKK", "2025-12-31", 309.064)]]
with patch.object(C, "api", return_value=facts), patch.object(C, "cached_disk", side_effect=lambda k, ttl, fn: fn()) as disk:
    chart = C.compare(symbols="TSM,NVDA,TM,NVO", fact="revenue", period="annual")
    check([q["y"] for q in chart["data"]] == [[88.268], [130.497, 215.938]], "USD only before tag preference")
    check(all(u in str(chart["layout"]) for u in ("JPY", "DKK")), "foreign units disclosed")
    check("facts8_" not in disk.call_args.args[0], "do not serve old SEC units")



# HSBC/BP 20-F, 6-K and NYSE ADS ratios.
day = date(2026, 12, 29)
for symbol, n, price, ratio in [("HSBC", 17547e6, 78.11961698, 5), ("BP", 15706393602, 35, 6),
                                ("PBR", 10e9, 11, 2), ("PAIR", 150, 15, 1.5), ("PAIR2", 100, 15, 2/3)]:
    profile = dict(currency="USD", market_cap=price*n/ratio)
    sample = {"shares": [("2025-12-31", n, date(2026, 2, 26))],
              "net_income": [("2025-12-31", 21102e6, date(2026, 2, 26))], "_annual": {"shares": [{"form": "20-F"}]}}
    with patch.object(V, "sec_figures", return_value=sample), patch.object(V, "_sec_needs_fallback", return_value=False):
        val = V._by_lines(symbol, profile, "pe", 3, day, day, [(day.isoformat(), price)])["rows"][0][1]
        check(abs(val - n/ratio*price/21102e6) < 1e-9, f"{symbol} share basis in fallback")
with patch.object(V, "sec_figures", return_value={}) as sec, patch.object(V, "_yahoo_pack", return_value=({}, "", [])):
    for sym in ["BRK.B", "BF.B", "RY.TO"]:
        V._figures(sym, "USD")
    check([a.args[0] for a in sec.call_args_list] == ["BRK.B", "BF.B"], "SEC dotted share classes")
with patch.object(V, "_sec_rows", side_effect=lambda s, tags, *a, **kw: [{"end": "2025-03-31", "value": 13.25e9}]
                  if tags == V.TAGS["shares"] else []), patch.object(V, "_splits", return_value=[]):
    try:
        V.sec_figures("TM", ["revenue", "shares"])
        check(False, "never return shares alone")
    except C.CompositeError as err:
        check(bool(str(err)), "missing SEC figures have a reason")
with patch.object(statement_fx, "_ecb", return_value={"USD": [("2026-12-29", 1.0662)], "GBP": [("2026-12-29", .83415)]}):
    check(abs(statement_fx.rates("GBp", "USD", day).on(day)-.012782) < .000001, "penny FX")


with patch.object(V, "_figures", return_value=(dict(sample, _currency="EUR"), "Yahoo", [], False)), \
     patch.object(statement_fx, "rates", return_value=statement_fx.Rates([("2026-12-28", .8), ("2026-12-29", 1)], {}, "fixture")):
    daily = V._by_lines("EU", {"currency": "USD"}, "pe", 3, day, day, [("2026-12-28", 10), ("2026-12-29", 10)])
    check(abs(daily["rows"][0][1] / daily["rows"][1][1] - .8) < 1e-8, "daily FX rather than today's rate")



# ASML and AZN FY25 20-F + ECB. All statement inputs in reporting currency.
for quote, rep, rq, rf, cap, ev, debt, cash, ebitda in [
    ("USD", "EUR", 1, 1.0662, 238.710581, 215.364022, 4.3909, 12.916, 12.3273),
    ("GBp", "USD", 1.27818738, 1, 210.199750, 292.585666, 29.622, 5.711, 19.233)]:
    rates = {quote: rq * (.01 if quote == "GBp" else 1), rep: rf}
    met = dict(currency=rep, market_cap=cap*1e9, enterprise_value=ev*1e9, enterprise_to_ebitda=ev/ebitda)
    r = C._ev_parts(met, quote, rates)
    check(r["ev_usd"] is None and r["nd_ebitda"] is None, "never guess enterprise currency")
    r = C._ev_parts(dict(met, total_debt=debt*1e9, total_cash=cash*1e9, ebitda=ebitda*1e9), quote, rates)
    check(abs(r["ev_usd"]-cap*rq-(debt-cash)*rf) < 1e-8 and
          abs(r["nd_ebitda"]-(debt-cash)/ebitda) < 1e-8, "EV and leverage recomputed")



# ECB 29 Dec and H.10 24 Dec.
with patch.object(C, "_today", return_value=day), patch.object(C, "history", return_value={
    "IDR=X": [("2026-12-29", 19694.42/1.0662)], "JPY=X": [("2026-12-24", 161.83)],
    "EURUSD=X": [("2026-12-24", 1.0711)], "GBPUSD=X": [("2026-12-29", 1.2782)],
    "CAD=X": [("2025-12-25", 1.3)], "DKK=X": [("2026-12-29", 0)]}):
    fx = C._usd_rates(["IDR", "JPY", "EUR", "GBx", "CAD", "DKK"])
    check(abs(fx["IDR"] - 1.0662/19694.42) < 1e-12 and fx["JPY"] == 1/161.83, "precise inverse")
    check(fx["EUR"] == 1.0711 and abs(fx["GBx"]-.012782)<1e-9 and "CAD" not in fx and "DKK" not in fx, "direct and stale")



def fund(pe, pb, ps, cf):
    return backend.fund_multiples(dict(price_to_earnings=pe, price_to_book=pb, price_to_sales=ps, price_to_cashflow=cf))


check(list(fund(.1, 1.25, 1.43, .2).values()) == [10, .8, .7, 5], "deep value yield row")
check(list(fund(24.7, 5.3, .8, None).values()) == [24.7, 5.3, .8, None], "Vanguard in multiples")
check(list(fund(1/24.7, 1/5.3, 0, float("inf")).values()) == [24.7, 5.3, None, None], "Vanguard yields")
check(fund(None, .8, .5, .2)["price_to_book"] is None, "no P/E, no inference")



# NI 55-104 code 10 corresponds to TMX id 1. NVDA Form 4 gift must not count.
for code in [1, 10]:
    trades = [dict(transaction_date="2026-12-23", owner_name=who, transaction_type_code=k,
                   securities_transacted=qty, market_value=value, price=50, currency="CAD")
              for who, k, qty, value in [("A", code, 1000, 50000), ("B", code, -2000, 100000),
                                         ("G", "G", -35000, 0), ("C", 11, 10, 10000), ("D", 51, 100, 90000)]]
    with patch.object(C, "_today", return_value=day), patch.object(C, "api", return_value=trades):
        for mv in (100000, -100000, None, 0):
            trades[1]["market_value"] = mv
            tile = ownership._canada("BNS.TO")[0]
            check(tile["tone"] == "down" and "-C$50 k (1 buyer, 1 seller)" in tile["lines"][0], "signed CAD sales")



# 10-K cash, marketable securities, debt, revenue (USD millions).
for cap, debt, cash, sales in [(115.4, 9.536, 307.28, 21.045), (87, 0, 112.381, 1), (87, 0, 87, 1)]:
    ev = cap+debt-cash
    observed = dict(debt=debt, cash=cash, revenue=sales, ebitda=-156)
    check(all(V.multiple(field, cap, observed.get) == V.NM for field in ("ev_sales", "ev_ebitda")), "ALEC / SAVA / zero EV")
    amounts = C._ev_parts(dict(currency="USD", market_cap=cap*1e6, enterprise_value=ev*1e6,
                               enterprise_to_ebitda=2, enterprise_to_revenue=1), "USD", {"USD": 1})
    check(amounts["ev_usd"] == ev*1e6/1e9 and amounts["ev_sales"] is None and amounts["ev_ebitda"] is None, "signed EV, NM ratios")
check(V.multiple("ev_sales", 1e6, dict(debt=40294, cash=20935, revenue=331839).get) > 0, "MSFT control")



# Boeing FY24, McDonald's FY25, Microsoft FY26 10-K.
for income, equity in [(-11817, -3908), (8563, -1791), (-1, -10), (133749, 442387), (-1, 5)]:
    r = C._ev_parts(dict(currency="USD", book_value=equity, price_to_book=2, return_on_equity=income/equity), "USD", {"USD": 1})
    check(r["pb"] == (2 if equity > 0 else None) and r["roe"] == (income/equity if equity > 0 else None),
          "book sign checked before bands")
check(C._ev_parts(dict(currency="USD", return_on_equity=.25), "USD", {})["roe"] is None, "unknown equity")



for kind in ("shorts.interest", "company.filings"):
    members = CONCEPTS[kind]["members"]
    ca = next(x for x in members if x[1] == "tmx")
    check(ca[3].get("alt") and ca[3]["mk"] == ["ca"] and ca[3]["sym"] == "tmx", f"{kind}: RY stays on TMX, RY.TO routes there")
    check(members[0][3]["mk"] == ["us"], f"{kind}: AAPL stays US")
check("CIRO" in CONCEPTS["shorts.interest"]["hint"], "Canadian position report named")



for ticker, exchange, ccy in [("SPY", "NYSE ARCA", "USD"), ("XIU.TO", "TOR", "CAD")]:
    matches = [{"symbol": ticker, "asset_type": "ETF", "exchange": exchange}, {"symbol": "ZZ", "asset_type": "equity"}]
    with patch.object(C, "api", return_value=matches), patch.object(C, "_meta", return_value={ticker: {"currency": ccy}}):
        found = C.dispatch("etf_search", {"query": ticker.split(".")[0]})
        check([(r["symbol"], r["currency"]) for r in found["results"]] == [(ticker, ccy)], "world ETF listing with currency")



old = [("2024-06-06", 1200), ("2024-06-07", 1208.88)]
fresh = [("2024-06-07", 120.89), ("2024-06-10", 121.79)]
C._sym_hist_save("NVDA", "1d", "2021-01-01", old, {"2024-06-06": 1})
C._sym_hist_save("NVDA", "1d", "2024-06-07", fresh, {})
saved = C._sym_hist_load("NVDA", "1d")
check(len(saved["rows"]) == 2 and not saved["divs"] and round(100*C.day_return(saved["rows"]), 2) == .74, "NVDA split")
file = C._sym_hist_path("NVDA")
file.write_text(json.dumps(dict(saved, v=2)), encoding="utf8")
C._cache.clear()
check(C._sym_hist_load("NVDA", "1d") is None, "v2 cache invalidated")
for pc in [(fresh[-1][0], 3.125), None]:
    C._sym_hist_save("NG=F", "1d", "2024-06-07", fresh, {}, prev_close=pc)
    check(C._sym_hist_pc("NG=F", "1d") == pc, "no sticky contract settlement")
stamp = 1718020800
payload = {"chart": {"result": [{"timestamp": [stamp], "meta": dict(regularMarketTime=stamp, regularMarketPrice=3.125, chartPreviousClose=3.125)}]}}
check(C.futures_prev_from_chart(payload, 3.444, "2024-06-10") is None, "next contract rejected")
for a, b, pct in [(2.99, 2.70, -9.70), (84.47, 86.64, 2.57)]:
    check(round(C.day_return([("2026-12-21", a), ("2026-12-22", b)])*100, 2) == pct, "EIA Henry Hub / WTI")



cache = C.CACHE_DIR / "earnings_consensus.json"
report = "2024-08-28"
entry = dict(eps=[5.98, 5.9, 6, 12], rev=[23e9, 21e9, 24e9, 12], seen="2024-05-29")
cache.write_text(json.dumps({"NVDA": {report: entry}}), encoding="utf8")
check(not C._consensus_store("NVDA"), "no legacy earnings cache")
entry.update(v=2, currency="USD", rev_currency="USD", basis="gaap", end_date="2024-07-28")
for delta, splits in [({}, [("2024-06-10", 10)]), (dict(basis="nongaap", eps=[1.87]*4), []),
                      (dict(currency="TWD"), []), (dict(end_date="2024-04-28"), [])]:
    cache.write_text(json.dumps({"NVDA": {report: dict(entry, **delta)}}), encoding="utf8")
    with patch.object(V, "_splits", return_value=splits):
        check(not C._consensus_store("NVDA", report, currency="USD", basis="gaap", period="2024-07-28"),
              "reject pre-split, mixed currency, GAAP or period")
check(round(C._surprise(.67, .598)*100, 1) == 12 and C._surprise(1.87, 1.87) == 0, "10-Q and matched non-GAAP release")
raw = dict(hist=[dict(date=report, eps_estimated=1.87, eps_actual=2.39, estimate_basis="nongaap", basis="gaap")],
           eps=[dict(period="0q", currency="USD", methodology="gaap")], rev=[dict(period="0q", currency="USD")],
           cal={}, inc=[dict(period_ending="2024-07-28", total_revenue=750e9, currency="TWD")])
cache.write_text(json.dumps({"TSM": {report: dict(entry, seen=report)}}), encoding="utf8")
with patch.object(C, "_est_raw", return_value=raw), patch.object(C, "_report_info", return_value={"period": "2024-07"}),      patch.object(C, "_earnings_release", return_value=None), patch.object(C, "history", return_value={}):
    result = _earn_model("TSM", today=day, need_implied=False)["latest"]
    check(result["eps"]["surprise"] is None and result["rev"]["surprise"] is None, "no phantom 27.8% or 3161%")



# FDIC BankFind / FFIEC JPM 2026Q3. Provider already expands $000.
money = [4174631000, 44485000, 13150000, 331613000]
sample_rows = [dict(label="Income Statement $ (000):", is_header=True)]
sample_rows += [dict(label=k, value=v*1000, narrative="Amount in thousands of dollars")
                for k, v in zip(("ASSET", "NETINC", "NETINCQ", "EQTOT"), money)]
fixed = backend.ffiec_dollars(sample_rows)
check("000" not in fixed[0]["label"] and "thousands" not in str(fixed), "whole-dollar headers and narrative")
check([r["value"] for r in fixed[1:]] == [v*1000 for v in money], "no second scale")
for package in ("openbb_imf", "openbb_fred", "openbb_federal_reserve"):
    check(backend.cache_revisions()[package], "a new cache namespace for " + package)
check(backend.cache_revisions() == backend.cache_revisions(), "stable fetch revisions")


# AAPL's quarterly income route omits currency. The dated Yahoo series names it.
from composite.equity import filings, financials as F
with patch.object(C, "_est_raw", return_value=dict(raw, inc=[dict(period_ending="2024-07-28", operating_revenue=114477e6)])), \
        patch.object(C, "_report_info", return_value={"period": "2024-07"}), \
        patch.object(C, "_earnings_release", return_value=None), patch.object(C, "history", return_value={}), \
        patch.object(F, "yahoo_currencies", return_value={"2024-07-28": "USD"}):
    check(_earn_model("AAPL", today=day, need_implied=False)["latest"]["rev"]["actual"] == 114477e6, "dated statement currency")

# NVDA's first three quarters were repeated in the following year's filings.
fiscal = [dict(symbol="NVDA", unit="USD", period_beginning=a, period_ending=b, value=v*1e9,
               span=span, reported_date=filed) for a, b, v, span, filed in [
    ("2025-01-27", "2026-01-25", 215.938, "annual", "2026-02-25"),
    ("2025-01-27", "2025-04-27", 44.062, "quarter", "2026-05-20"),
    ("2025-04-28", "2025-07-27", 46.743, "quarter", "2026-08-26"),
    ("2025-07-28", "2025-10-26", 57.007, "quarter", "2026-12-09")]]
with patch.object(C, "api", return_value=fiscal + [dict(fiscal[-1], value=57.006e9, reported_date="2025-11-19")]):
    check(filings._fetch_sec_fact_series(["NVDA"], ["Revenues"], False)["NVDA"]["quarter"][-1] ==
          ["2026-01-25", 68.127e9], "comparatives still cover Q1-Q3")


for ticker, close, payments, yld in (("NWG.L", 602.2, (23, 12), 5.81), ("FSR.JO", 8919, (259, 280), 6.32),
                                     ("LUMI.TA", 7681, (160, 166), 4.24)):
    rows = [dict(date="2025-12-31", close=close)] + [
        dict(date=d, close=close, dividend=v) for d, v in zip(("2026-03-19", "2026-08-15"), payments)]
    with patch.object(C, "api", return_value=rows), patch.object(C, "_first", return_value={"dividend_yield": yld}):
        h = C._fetch_history([ticker], "2025-12-31", "1d", False)
        check(sum(h.divs.get(ticker, {}).values()) == sum(payments), "cash confirmed by yield " + ticker)
    with patch.object(C, "api", return_value=rows), patch.object(C, "_first", return_value={}):
        h = C._fetch_history([ticker], "2025-12-31", "1d", False)
        check(not C.total_return(h[ticker], h.divs.get(ticker)), "no price-only total return")
        C._sym_hist_save(ticker, "1d", "2025-12-31", h[ticker], h.divs.get(ticker))
        check(C._sym_hist_load(ticker, "1d") is None, "never persist incomplete cash")


teva = dict(currency="USD", forward_pe=47.4)
check(C._ev_parts(teva, "ILA", {})["fwd_pe"] is None, "unverified forward EPS currency")
check(C._ev_parts(dict(teva, forward_pe=-.4), "USD", {})["fwd_pe"] is None, "loss is not a multiple")
check(C._ev_parts(teva, "USD", {})["fwd_pe"] == 47.4, "same-currency control")


with patch.object(C, "api", return_value=[dict(period="+1y", currency="USD", mean=4.92581)]):
    check(round(C._ev_parts(dict(currency="GBP", current_price=49.26, forward_pe=10), "USD", {}, "GSK")["fwd_pe"], 1)
          == 10, "ADR earnings per receipt named in dollars")


avgo = [dict(period_ending=d, diluted_eps=eps, weighted_average_diluted_shares_out=n, net_income=100)
        for d, eps, n in [("2024-02-04", 4.20, 460), ("2024-05-05", 4.42, 460),
                          ("2024-08-04", -.40, 4650), ("2024-11-03", .90, 4650)]]
fields = ["diluted_eps", "weighted_average_diluted_shares_out", "net_income"]
mixed = F._combine([(r, 1) for r in avgo], avgo, fields)
check([mixed[k] for k in fields] == [None, None, 400], "no mixed split basis")
with patch.object(V, "_splits", return_value=[("2024-07-12", 10)]):
    adjusted = F._combine([(r, 1) for r in avgo], avgo, fields, symbol="AVGO")
    check(round(adjusted["diluted_eps"], 3) == 1.362 and adjusted[fields[1]] == 4625, "AVGO split once")


gs = dict(currency="USD", enterprise_value=46.1e9, market_cap=234.7e9, price_to_book=2.22, book_value=366.93)
for ev in (46.1e9, -13.9e9):
    r = C._ev_parts(dict(gs, enterprise_value=ev), "USD", {"USD": 1}, "GS", bank=True)
    check(r["pb"] == 2.22 and r["ev_q"] is None and not r["note"], "broker EV is inapplicable, book is USD")
check(V._adr_scale({"shares": [("2025", 100, None)]}, {"market_cap": 1300}, "USD", 10, domestic=True) == 1,
      "domestic share issuance is not an ADR")


with patch("composite.equity.comps._financial_data", return_value=dict(currency="USD", total_debt=17e9,
                                                                      total_cash=4e9, ebitda=4.4e9, total_revenue=17e9)):
    r = C._ev_parts(dict(symbol="TEVA.TA", currency="USD", market_cap=154e9), "ILA", {"ILA": .003, "USD": 1}, "TEVA.TA")
    check(abs(r["ev_usd"] - 59.2) < .001, "missing OpenBB operands filled from Yahoo financialData")


ma = C._ev_parts(dict(currency="USD", book_value=7.56, return_on_equity=2.314), "USD", {})
check(ma["roe"] == 2.314 and "buybacks" in ma["note"], "small positive equity still earns a return")
check(C._syms("BRK.B,BF.B,BRK-B,SAP.DE") == ["BRK-B", "BF-B", "SAP.DE"], "one listing per US class")


with patch.object(C, "_download", return_value=b"<html>maintenance</html>"):
    try:
        C._bis_rates("M", "2026-01")
        check(False, "invalid BIS response must be an upstream failure")
    except C.CompositeError as exc:
        check(C.kind_of(exc) == "upstream" and "BIS" in str(exc), "BIS unavailable, not no observations")
with patch.object(C, "_bis_policy", return_value={"GB": [("2026-09", 4)]}), \
        patch.object(C, "_bis_policy_daily", side_effect=C.CompositeError("BIS daily down", kind="upstream")):
    view = C.policy_rate_history(central_bank="GB")
    check("BIS" in str(view.get("notes")) and "2026-09" in str(view["notes"]), "saved month, no new rate date")


check(backend.sec_search_answer({"hits": {"hits": [], "total": {"value": 0}}}), "valid SEC no matches")
for body in (None, "<html>", {"error": "busy"}, {"hits": {}}, {"timed_out": True, "hits": {"hits": []}}):
    check(not backend.sec_search_answer(body), "SEC search failure cannot mean zero results")


from composite.core import series
one_year = [("2025-12-29", 99), ("2025-12-31", 100), ("2026-12-30", 125.44), ("2027-01-02", 150)]
check(round(series.year_price_return(one_year, date(2026, 12, 30)) * 100, 2) == 25.44,
      "one-year price return from first close inside the requested year")
check(series.year_price_return(one_year[2:], date(2026, 12, 30)) is None, "no year from one price")


def chart_rows(s, *_):
    values = {"ALFA": [("2025-12-20", 95), ("2026-01-05", 100), ("2026-07-01", 150), ("2026-12-16", 135)],
              "BRAV": [("2026-07-01", 100), ("2026-12-16", 110), ("2027-01-03", 200)],
              "OLD": [("2025-12-20", 100), ("2025-12-24", 120)], "DOT": [("2026-12-01", 100.34)]}
    return [[d, v, v, v, v, 1] for d, v in values[s]]


with patch.object(C, "_ohlc", side_effect=chart_rows), patch.object(C, "_today", return_value=date(2026, 12, 30)):
    comparison = C.chart(symbol="ALFA", compare="BRAV,OLD,DOT", view="pct")
    check([t["y"][-1] for t in comparison["data"][:2]] == [-10, 10], "same start and end for both")
    check("outside range" in str(comparison["layout"]) and "Need two prices" in str(comparison["layout"]), "sparse reasons")
    check(comparison["bounds"]["OLD"]["count"] == 0 and comparison["data"][-1]["mode"] == "markers", "no stale fallback")


# Both tags report the year, only the second covers all three quarters.
complete = fiscal[:3] + [dict(fiscal[3], value=57.006e9)]
with patch.object(C, "api", side_effect=[fiscal[:2], complete]):
    q = filings._fetch_sec_fact_series(["NVDA"], ["A", "B"], False)["NVDA"]["quarter"]
    check(q[-1] == ["2026-01-25", 68.127e9], "use a complete tag even when an earlier tag also covers Q1")
for mismatch in (dict(value=216e9), dict(basis="other"), dict(period_beginning="2025-01-26")):
    with patch.object(C, "api", side_effect=[[dict(fiscal[0], **mismatch), fiscal[1]], complete]):
        q = filings._fetch_sec_fact_series(["NVDA"], ["A", "B"], False)["NVDA"]["quarter"]
        check(len(q) == 3, f"no Q4 from a conflicting annual fact: {mismatch}")

dual = dict(raw, rev=[dict(period="0q", currency="GBP", mean=8847e6)],
            inc=[dict(period_ending="2024-07-28", currency="GBP", total_revenue=8900e6)])
with patch.object(C, "_est_raw", return_value=dual), patch.object(C, "_report_info", return_value={"period": "2024-07"}), \
        patch.object(C, "_earnings_release", return_value=None), patch.object(C, "history", return_value={}):
    model = _earn_model("GSK", today=day, need_implied=False)
    check(model["latest"]["rev"]["actual"] == 8900e6 and model["rev_currency"] == "GBP", "revenue separate from USD EPS")


brk = dict(symbol="BRK-B", currency="USD", market_cap=1255336e6, price_to_book=.00110154,
           book_value=536413, enterprise_value=-243555e6)
with patch.object(C, "_first", return_value=dict(period_ending="2026-09-30", common_stock_equity=761368e6)), \
        patch.object(F, "yahoo_currencies", return_value={"2026-09-30": "USD"}), \
        patch("composite.equity.comps._financial_data", return_value=dict(currency="USD", total_debt=130783e6,
                                                                         total_cash=377435e6, ebitda=119417e6, total_revenue=395362e6)):
    r = C._ev_parts(brk, "USD", {"USD": 1}, "BRK-B")
    check(round(r["pb"], 2) == 1.65 and round(r["ev_usd"], 3) == 1008.684, "company values across share classes")

# A later 10-K revises the annual total. The provider also returns a Q4
# derived from that revised total and the unrevised nine months.
original = [dict(r, symbol="SPIN", form="10-K" if i == 0 else "10-Q", fiscal_year=2025,
                 reported_date=date(2025, 3*i+2, 3).isoformat() if i else "2026-02-25")
            for i, r in enumerate(complete)]
recast = dict(original[0], value=140e9, fiscal_year=2027, reported_date="2028-02-24")
mixed = dict(recast, period_beginning="2025-10-27", span="quarter", value=-7.811e9, derived=True)
for rows in ([recast, *original], [*original, recast, mixed]):
    with patch.object(C, "api", return_value=rows) as get:
        series = filings._fetch_sec_fact_series(["SPIN"], ["Revenues"], False)["SPIN"]
        check(get.call_args.kwargs.get("point_in_time") == "true", "request original SEC filing versions")
        check(series["annual"][-1][1] == 140e9 and series["quarter"][-1][1] == 68.127e9, "original quarters, revised annual")
for rows in ([recast, *original[1:]], [mixed, recast, *original[1:]]):
    with patch.object(C, "api", return_value=rows):
        series = filings._fetch_sec_fact_series(["SPIN"], ["Revenues"], False)["SPIN"]
        check(len(series["quarter"]) == 3 and series.get("_basis_gaps") == ["2026-01-25"], "do not infer Q4 from a comparative alone")
        with patch.object(C, "_facts", return_value={"SPIN": series}):
            chart = C.compare(symbols="SPIN", fact="revenue")
            check("original filing basis" in chart["layout"]["annotations"][0]["text"], "chart explains absent Q4")

with patch.object(C, "api", side_effect=[original[:1], [dict(recast, value=original[0]["value"]), *original[1:]]]):
    series = filings._fetch_sec_fact_series(["SPIN"], ["A", "B"], False)["SPIN"]
    check(series["quarter"][-1][1] == 68.127e9, "matching original total under another tag restores Q4")

# The disposal itself occurred in Q4. The first annual revises the preceding
# year too. The three updated quarters are published in the next filing cycle.
prior = dict(original[0], period_beginning="2024-01-29", period_ending="2025-01-26", value=180e9, reported_date="2025-02-25")
revised = [dict(r, symbol="SPIN", value=v*1e9) for r, v in zip(fiscal[1:], (35, 38, 44))]
rows = [prior, dict(prior, reported_date="2026-02-25", value=130e9), *original[1:], *revised,
        dict(original[0], value=160e9), dict(mixed, reported_date="2026-02-25", value=12.189e9)]
with patch.object(C, "api", return_value=rows):
    series = filings._fetch_sec_fact_series(["SPIN"], ["Revenues"], False)["SPIN"]
    check([v for _, v in series["quarter"]] == [35e9, 38e9, 44e9, 43e9], "recast quarter chain supersedes mixed YTD subtraction")
with patch.object(C, "api", return_value=[r for r in rows if r != revised[-1]]):
    series = filings._fetch_sec_fact_series(["SPIN"], ["Revenues"], False)["SPIN"]
    check(len(series["quarter"]) == 3 and "2026-01-25" in series["_basis_gaps"], "incomplete revision contradicts provider Q4")

# One issuer, two economic units. The vendor cap is wrong on one line,
# the EV and book multiple on the other. Neither symbol encodes a class.
chf = dict(currency="CHF", book_value=19164.947, revenue_per_share=26087.871, profit_margin=.12284)
amounts = dict(currency="CHF", total_debt=1846200064, total_cash=410700000, ebitda=1175699968, total_revenue=5946599936)
pc = dict(chf, symbol="CERT.SW", market_cap=18969417728, enterprise_value=3339263488, price_to_book=.43334323,
          enterprise_to_revenue=.562, enterprise_to_ebitda=2.84, pe_ratio=26.19791)
reg = dict(chf, symbol="REG.SW", market_cap=93738196992, enterprise_value=21218136064, price_to_book=4.5030127,
           enterprise_to_revenue=3.568, enterprise_to_ebitda=18.05, pe_ratio=27.223288)
with patch.object(C, "_first", return_value=dict(currency="CHF", period_ending="2026-06-30", common_stock_equity=4393e6)), \
        patch("composite.equity.comps._financial_data", return_value=amounts):
    r = C._ev_parts(pc, "CHF", {"CHF": 1}, pc["symbol"])
    check(round(r["pb"], 2) == 4.32 and round(r["ev_usd"], 3) == 20.405, "use corroborated market cap and consolidated balances")
    check(round(r["nd_ebitda"], 2) == 1.22 and round(r["ev_ebitda"], 2) == 17.36, "no class-specific EV or net debt")
    r = C._ev_parts(reg, "CHF", {"CHF": 1}, reg["symbol"])
    check(all(r[k] is None for k in ("mcap_usd", "ev_usd", "nd_ebitda", "ev_sales", "ev_ebitda")) and r["note"],
          "unscaled certificate count invalidates company cap and dependent figures")
    replies = {"equity/profile": dict(market_cap=reg["market_cap"], shares_outstanding=133905),
               "equity/price/quote": dict(currency="CHF", last_price=86300), "equity/fundamental/metrics": reg}
    with patch.object(C, "_first", side_effect=lambda path, *a, **kw: replies.get(path, {})), \
            patch.object(C, "_usd_rates", return_value={"CHF": 1}), patch.object(lookup, "PREFETCH_ESTIMATES", False):
        snap = C.snapshot(symbol=reg["symbol"])
        check(snap["results"][0]["market_cap"] is None and snap["results"][0]["enterprise_value"] is None
              and "93.7B" not in snap["content"] and "market cap unverified" in snap["content"], "no profile fallback after cap rejected")
    with patch.object(C, "_first", return_value=dict(currency="CHF", period_ending="2025-12-31",
                                                    common_stock_equity=4956200000, ordinary_shares_number=229955)):
        r = C._ev_parts(pc, "CHF", {"CHF": 1}, pc["symbol"])
        check(r["pb"] is None and "book equity" in r["note"] and r["ev_usd"], "stale equity cannot validate book")
with patch("composite.equity.comps._financial_data", return_value={}):
    r = C._ev_parts(pc, "CHF", {"CHF": 1}, pc["symbol"])
    check(r["market_cap"] is None and r["pb"] is None and r["ev_q"] is None and r["note"], "no totals on an unverified class basis")

done("number_rules")
