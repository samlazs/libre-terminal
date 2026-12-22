"""Financial ratios (terminal/composite/equity/ratios.py) from one source's three statements, offline. Every expected
figure is worked by hand from the rows below.

AAPL, SEC, USD millions as filed (fiscal years to 26 September 2026 and 27 September 2025):
  debt 1997 + 9906 + 68208 = 80111 and 7979 + 12350 + 78328 = 98657
  invested 80111 + 112093 - 36305 = 155899 and 98657 + 73733 - 35934 = 136456, average 146177.5
  NOPAT 158063 x (1 - 27062 / 159237) = 131200.6; ROIC 131200.6 / 146177.5 = 89.754%
  ROE 132175 / ((112093 + 73733) / 2 = 92913) = 142.257%; FCF 145097 - 9041 = 136056, 28.414% of 478834
  net debt / EBITDA (80111 - 36305) / (158063 + 13423) = 43806 / 171486 = 0.25545"""

import datetime as dt
import urllib.parse
from unittest.mock import patch

from _common import check, done

import composite as C
import valuation
from _fixtures import no_retry_delays, serve
from composite.equity import financials as F
from composite.equity import ratios as R

TODAY = dt.date(2026, 12, 22)
M = 1e6


def near(a, b, tol=1e-3):
    return isinstance(a, float) and abs(a - b) <= tol


# ---------------------------------------------------------------- arithmetic
check(R.ratio(0.0, 5.0) == 0.0 and R.ratio(5.0, 0.0) == R.NM and R.ratio(5.0, -1.0) == R.NM and R.ratio(None, 0.0) is None and R.ratio(1.0, None) is None, "zero is a number, a denominator at or below zero is NM, a missing line is blank")
check(near(R.growth(110.0, 100.0), 10) and R.growth(5.0, -3.0) == R.NM and R.growth(None, 3.0) is None and near(R.growth(-3.0, 6.0), -150), "growth from a loss means nothing; into a loss it does")
check(R.tax_rate(40.0, 100.0) == 0.35 and R.tax_rate(-5.0, 100.0) == 0.0 and R.tax_rate(5.0, -10.0) == 0.0 and R.tax_rate(None, 10.0) is None, "tax rate from 0 to 35%")
check(R.year_ago("2026-09-26", ["2025-09-27", "2025-06-28", "2024-09-28"]) == "2025-09-27" and R.year_ago("2026-03-31", ["2025-06-30"]) is None, "a year before, 52 weeks or 53")

# ---------------------------------------------------------------- one source's lines
sec_income = {"total_revenue": 100.0, "total_operating_income": 20.0, "depreciation_and_amortization": 5.0, "net_income": 12.0, "net_income_to_noncontrolling_interest": 2.0, "net_income_to_common": 9.5,
              "diluted_eps": 0.95, "weighted_ave_diluted_shares_os": 10.0, "total_pretax_income": 16.0, "income_tax_expense": 4.0}
f = R.flows("sec", sec_income, {"net_cash_from_operating_activities": 30.0, "purchase_of_plant_property_and_equipment": -8.0, "depreciation_and_amortization": 5.1})
check(f["ni"] == 10.0 and f["ebitda"] == 25.1 and f["fcf"] == 22.0 and f["capex"] == 8.0 and f["nopat"] == 15.0 and f["eps"] == 0.95, f"net income without the minority's part, capital expenditure an outflow ({f})")
f = R.flows("sec", sec_income, {"net_cash_from_operating_activities": 30.0, "depreciation_and_amortization": 9.0})
check(f["fcf"] is None and f["capex"] is None and f["da"] is None and f["ebitda"] is None, "no capital expenditure named: no free cash flow; two unlike depreciations: neither")
check(R.flows("sec", {}, {"net_cash_from_operating_activities": 30.0, "purchase_of_plant_property_and_equipment": 8.0})["fcf"] is None, "an outflow with the wrong sign is not guessed at")
check(R.flows("sec", {**sec_income, "diluted_eps": 0.26}, {})["eps"] is None, "0.26 a share against 9.5 / 10 = 0.95: an EPS on other shares is dropped")
f = R.flows("yfinance", {"operating_revenue": 5437.3, "gross_profit": 5320.6, "cost_of_revenue": 428.8, "operating_income": 2593.8, "total_operating_income_as_reported": 2260.6}, {"free_cash_flow": 3994.8, "operating_cash_flow": 3994.8})
check(near(f["revenue"], 5749.4) and f["ebit"] == 2260.6 and f["fcf"] is None, "Yahoo: all revenue, operating income as reported, and its own free cash flow is not used when no capital expenditure is named")

NAMED = {"short_term_debt", "current_portion_of_long_term_debt"}
bal = {"long_term_debt": 68208.0, "short_term_debt": 1997.0, "current_portion_of_long_term_debt": 9906.0, "total_equity": 112093.0, "cash_and_equivalents": 36305.0}
b = R.balances("sec", bal, NAMED)
check(b["debt"] == 80111.0 and b["invested"] == 155899.0 and b["net_debt"] == 43806.0 and not b["long_only"], f"debt from its three lines ({b['debt']})")
check(R.balances("sec", {**bal, "short_term_debt": None}, NAMED)["debt"] is None and R.balances("sec", {k: v for k, v in bal.items() if k != "long_term_debt"}, NAMED)["debt"] is None, "a debt line missing is never zero")
check(R.balances("sec", {"short_term_debt": 516.8, "total_equity": 1.0}, {"short_term_debt"})["invested"] is None, "short-term debt alone is not the debt")
b = R.balances("sec", {"long_term_debt": 58744.0, "total_equity": 217243.0, "cash_and_equivalents": 35873.0}, set())
check(b["debt"] == 58744.0 and b["long_only"], "no current debt named on any day: the long-term debt, flagged")
due = {"current_portion_of_long_term_debt"}
lone = {"long_term_debt": 19417.0, "total_equity": 27403.0, "cash_and_equivalents": 15204.0}
check(R.balances("sec", lone, due)["debt"] is None and R.balances("sec", lone, due, 20862.0)["debt"] == 20862.0 and R.balances("sec", lone, due | {"short_term_debt"}, 20862.0)["debt"] is None and
      R.balances("sec", lone, due, 9000.0)["debt"] is None, "the filing's total of long-term debt settles the part due within a year and nothing else")
y = {"long_term_debt": 26771.3, "total_debt": 29345.8, "capital_lease_obligations": 551.1, "total_common_equity": 39438.7, "total_equity_non_controlling_interests": 40124.0, "cash_and_cash_equivalents": 434.8, "preferred_securities_outside_stock_equity": 10.0}
b = R.balances("yfinance", y, {"current_debt"})
check(near(b["debt"], 28794.7) and near(b["invested"], 28794.7 + 40124.0 + 10 - 434.8) and near(R.balances("yfinance", {**y, "current_debt": 2023.4}, {"current_debt"})["debt"], 28794.7), "Yahoo: its total without leases when a line is missing, the same as the two lines")

# ---------------------------------------------------------------- splits: NVIDIA, 10-for-1 on 10 June 2024, its 2024 year restated and its 2023 year not
years = [("2026-01-25", 24514.0), ("2025-01-26", 24804.0), ("2024-01-28", 24940.0), ("2023-01-29", 2507.0), ("2022-01-30", 2535.0)]
check(list(R.share_factors(years, [("2021-07-20", 4.0), ("2024-06-10", 10.0)]).values()) == [1.0, 1.0, 1.0, 10.0, 10.0], "only the years still on the old shares are restated")
check(list(R.share_factors(years, None).values()) == [1.0, 1.0, 1.0, None, None], "splits did not answer: nothing across the jump")
check(list(R.share_factors([("2025-12-31", 436.0), ("2024-12-31", 218.0)], []).values()) == [1.0, 1.0], "twice the shares and no split: they were sold")
check(list(R.share_factors([("2025-12-31", 908.0), ("2020-12-31", 345.0)], [("2021-11-15", 1.032)]).values()) == [1.0, 1.0], "a spin-off in Yahoo's list is no split")
check(list(R.share_factors([("2025-12-31", None), ("2023-12-31", 10.0)], [("2024-06-10", 2.0)]).values()) == [1.0, None], "a split and no share count: unknown")


# ---------------------------------------------------------------- through the engine
def srow(end, **kw):
    return {"period_ending": end, "reported_currency": "USD", "fiscal_period": "FY", **{k: v * M if k != "diluted_eps" else v for k, v in kw.items()}}


def inc(end, rev, ebit, pre, tax, ni, eps, sh, da, gross, cogs, **kw):
    return srow(end, total_revenue=rev, total_operating_income=ebit, total_pretax_income=pre, income_tax_expense=tax, net_income=ni, net_income_to_common=ni, diluted_eps=eps, weighted_ave_diluted_shares_os=sh,
                depreciation_and_amortization=da, total_gross_profit=gross, total_cost_of_revenue=cogs, **kw)


def cf(end, ocf, capex, da):
    return srow(end, net_cash_from_operating_activities=ocf, purchase_of_plant_property_and_equipment=-capex, depreciation_and_amortization=da)


def bs(end, cp, cpl, ltd, cash, eq, assets, ca, cl, inv):
    return srow(end, short_term_debt=cp, current_portion_of_long_term_debt=cpl, long_term_debt=ltd, cash_and_equivalents=cash, total_equity=eq, total_common_equity=eq, total_assets=assets, total_current_assets=ca,
                total_current_liabilities=cl, net_inventory=inv)


AAPL = {
    ("income", "annual"): [inc("2026-09-26", 478834, 158063, 159237, 27062, 132175, 8.98, 14720.3, 13423, 233602, 245232), inc("2025-09-27", 416161, 133050, 132729, 20719, 112010, 7.46, 15004.7, 11698, 195201, 220960)],
    ("cash", "annual"): [cf("2026-09-26", 145097, 9041, 13423), cf("2025-09-27", 111482, 12715, 11698)],
    ("balance", "annual"): [bs("2026-09-26", 1997, 9906, 68208, 36305, 112093, 404548, 173857, 169915, 14541), bs("2025-09-27", 7979, 12350, 78328, 35934, 73733, 359241, 147957, 165631, 5718)],
}
# a company with a June year: four quarters each way, so LTM to December = FY26 60 + 40 (Sep, Dec) - 28 (a year before)
QEND = ["2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
REV = [10, 12, 13, 14, 14, 15, 15, 16, 20]


def qrow(kind, i):
    end, rev = QEND[i], float(REV[i])
    row = {"income": lambda: inc(end, rev, rev / 5, rev / 5, rev / 20, rev * .15, rev * .015, 10, rev / 10, rev / 2, rev / 2), "cash": lambda: cf(end, rev / 4, rev / 10, rev / 10),
           "balance": lambda: bs(end, 0, 1, 9 + i, 5, 50 + 2 * i, 100 + 4 * i, 30, 20, 5)}[kind]()
    return {**row, "fiscal_period": f"Q{(i % 4) + 1}"}


def total(kind, last):
    return F._combine([(qrow(kind, i), 1) for i in range(last - 3, last + 1)], [qrow(kind, last)], F._fields([qrow(kind, last)])) | {"period_ending": QEND[last], "fiscal_period": "FY", "reported_currency": "USD"}


JUNE = {(k, "quarterly"): [qrow(k, i) for i in range(9)] for k in ("income", "cash", "balance")} | {(k, "annual"): [total(k, 7), total(k, 3)] for k in ("income", "cash")} | \
    {("balance", "annual"): [{**qrow("balance", i), "fiscal_period": "FY"} for i in (7, 3)]}


def run(sym, data, period="annual", source="auto", splits=(), whole=None, fails=()):
    """data: {(statement, provider's period): rows} for the SEC, {(statement, period, "yf"): rows} for Yahoo; a statement missing answers 404."""
    asked = []

    def answer(url):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path.endswith("metrics"):
            return {"results": [{"currency": data.get("ccy", "EUR")}]}
        st = u.path.rsplit("/", 1)[-1]
        asked.append((st, q["provider"], q["period"]))
        if (st, q["provider"]) in fails:
            return "http5xx"
        rows = data.get((st, q["period"]) if q["provider"] == "sec" else (st, q["period"], "yf"))
        return {"results": rows, "extra": {}} if rows else "http404"
    C.reset_runtime_caches()
    for p in C.CACHE_DIR.glob("finset_*.json") if C.CACHE_DIR.exists() else []:
        p.unlink()
    with no_retry_delays(), serve({r"/equity/fundamental/": answer}), patch.object(C, "_today", lambda: TODAY), patch.object(valuation, "_splits", lambda s: list(splits)), \
            patch.object(valuation, "_sec_rows", lambda *a, **k: [{"end": d, "value": v, "span": "instant"} for d, v in (whole or {}).items()]):
        try:
            return R.ratios(sym, period, source), asked
        except C.CompositeError as e:
            return e, asked


def cells(out, key):
    return next(r["values"] for r in out["rows"] if r["key"] == key)


out, asked = run("AAPL", AAPL)
check([c["key"] for c in out["columns"]] == ["2026-09-26", "2025-09-27"] and out["currency"] == "USD" and out["source_provider"] == "sec" and out["as_of"] == "2026-09-26", f"no LTM beside a fiscal year that is the latest ({out['columns']})")
want = {"revenue_yoy": 15.0598, "ebit_yoy": 18.7997, "eps_yoy": 20.3753, "roic": 89.7543, "roe": 142.2567, "roa": 34.6111, "fcf_margin": 28.4140, "net_debt_ebitda": 0.2555, "debt_equity": 0.7147, "current_ratio": 1.0232,
        "quick_ratio": 0.9376, "asset_turnover": 1.2539, "inventory_turnover": 24.2096, "ebitda_margin": 35.8133, "eps": 8.98, "fcf_share": 9.2427, "capex_revenue": 1.8881}
for k, v in want.items():
    check(near(cells(out, k)[0], v, 2e-3), f"AAPL {k} {v} by hand ({cells(out, k)[0]})")
check(cells(out, "roic")[1] is None and cells(out, "roe")[1] is None and cells(out, "revenue_yoy")[1] is None and near(cells(out, "debt_equity")[1], 1.3380), "the oldest year has no year before: no growth and no average, its leverage stays")
check(cells(out, "interest_coverage") == [None, None] and cells(out, "book_share") == [None, None], "interest and shares outstanding not in the statements: blank")
check(set(asked) == {(s, "sec", p) for s in F.STATEMENTS for p in ("annual", "quarterly")}, "one source asked")

# the last twelve months
out, _ = run("JUNE", JUNE)
check([c["key"] for c in out["columns"]] == ["LTM", "2026-06-30", "2025-06-30"] and out["columns"][0]["period_ending"] == "2026-09-30", f"{out['columns']}")
# LTM revenue 15 + 15 + 16 + 20 = 66 against 12 + 13 + 14 + 14 = 53; net income 9.9 over equity (66 + 58) / 2 = 62
check(near(cells(out, "revenue_yoy")[0], 24.5283) and near(cells(out, "revenue_yoy")[1], 60 / 49 * 100 - 100), f"LTM against the twelve months a year earlier ({cells(out, 'revenue_yoy')})")
check(near(cells(out, "roe")[0], 9.9 / 62 * 100) and near(cells(out, "roe")[1], 9.0 / 60 * 100), f"over the average of the latest quarter and the same one a year before ({cells(out, 'roe')})")
# debt 0 + 1 + 17 = 18, cash 5, EBITDA 66 x 0.3 = 19.8
check(near(cells(out, "net_debt_ebitda")[0], 13 / 19.8) and near(cells(out, "current_ratio")[0], 1.5), "latest quarter's balance over twelve months of EBITDA")
out, _ = run("JUNE", JUNE, "quarter")
check([c["key"] for c in out["columns"]] == ["LTM", *QEND[:0:-1]], f"eight quarters ({[c['key'] for c in out['columns']]})")
check(near(cells(out, "revenue_yoy")[1], 20 / 14 * 100 - 100) and near(cells(out, "eps")[1], 0.3) and near(cells(out, "eps")[0], 0.99) and near(cells(out, "gross_margin")[1], 50.0), "a quarter's growth and margin are its own")
check(near(cells(out, "roe")[2], 9.0 / 60 * 100) and cells(out, "asset_turnover")[-1] is None and near(cells(out, "roe")[5], 7.95 / 54 * 100) and cells(out, "roe")[6] is None and near(cells(out, "net_debt_ebitda")[6], 8 / 14.7), "returns over four quarters and a year-old balance, or blank")
hole = {**JUNE, ("income", "quarterly"): [r for r in JUNE["income", "quarterly"] if r["period_ending"] != "2025-12-31"]}
out, _ = run("JUNE", hole, "quarter")
check("2025-12-31" not in [c["key"] for c in out["columns"]] and near(cells(out, "roe")[2], 9.0 / 60 * 100) and cells(out, "roe")[3] is None, "a quarter missing: the twelve months over it are blank, the fiscal year stays")

# half-year reports are no quarters
half = {("income", "annual", "yf"): [{"period_ending": f"{y}-12-31", "operating_revenue": 50.0 + y - 2020, "net_income": 9.0} for y in (2025, 2024)],
        ("income", "quarter", "yf"): [{"period_ending": e, "operating_revenue": r, "net_income": 5.0} for e, r in (("2026-06-30", 30.0), ("2025-12-31", 28.0), ("2025-06-30", 27.0), ("2024-12-31", 26.0))],
        ("cash", "annual", "yf"): [{"period_ending": "2025-12-31", "operating_cash_flow": 10.0, "capital_expenditure": -4.0}], ("balance", "annual", "yf"): [{"period_ending": "2025-12-31", "total_assets": 80.0}], "ccy": "GBP"}
err, _ = run("ABC.L", half, "quarter")
check(isinstance(err, C.CompositeError) and err.kind == "not_covered" and "half year" in str(err), f"no quarters made out of half years ({err})")
out, asked = run("ABC.L", half)
check([c["key"] for c in out["columns"]][0] == "LTM" and near(cells(out, "net_margin")[0], 9 / 58 * 100) and {a[1] for a in asked} == {"yfinance"} and out["currency"] == "GBP",
      f"55 + 30 - 27 = 58: twelve months from two halves, Yahoo only for London ({cells(out, 'net_margin')})")

# one source or the other, never both
whole_yf = {(s, "annual", "yf"): [{**r} for r in half[s, "annual", "yf"]] for s in F.STATEMENTS}
part = {("income", "annual"): AAPL["income", "annual"], ("balance", "annual"): AAPL["balance", "annual"], **whole_yf}
out, _ = run("PART", part)
check(out["source_provider"] == "yfinance" and out["columns"][0]["period_ending"] == "2025-12-31", "the SEC has no cash flow statement: all three from Yahoo")
err, _ = run("PART", part, source="sec")
check(isinstance(err, C.CompositeError) and "cash flow" in str(err), "asked for the SEC alone: refused, not filled")
old = {(s, "annual"): [{**r, "period_ending": f"{int(r['period_ending'][:4]) - 2}{r['period_ending'][4:]}"} for r in rows] for (s, _), rows in AAPL.items()}
check(run("OLD", {**old, **whole_yf})[0]["source_provider"] == "yfinance" and run("OLD", old)[0]["source_provider"] == "sec", "SEC statements that stop two years ago give way to newer ones, and stay when there are none")
out, _ = run("DOWN", {**AAPL, **whole_yf}, fails=(("cash", "sec"),))
check(out["source_provider"] == "yfinance", "the SEC failing on one statement: all three from Yahoo")
mixed = {k: [r if i == 0 else {**r, "reported_currency": "EUR"} for i, r in enumerate(v)] for k, v in AAPL.items()}
out, _ = run("CCY", mixed)
check(len(out["columns"]) == 1 and cells(out, "revenue_yoy") == [None], "a year in another currency is no part of the series")
short = {**AAPL, ("income", "annual"): [AAPL["income", "annual"][0], {**AAPL["income", "annual"][1], "period_beginning": "2025-07-01"}]}
out, _ = run("SHORT", short)
check(len(out["columns"]) == 1 and cells(out, "revenue_yoy") == [None], "a change of year end: three months are not set against twelve")
nci = {**AAPL, ("balance", "annual"): [{**r, "noncontrolling_interests": 7e9} for r in AAPL["balance", "annual"]]}
check(cells(run("NCI", nci)[0], "roe")[0] is None, "minority interests in the balance sheet and none in the income statement: net income is not split by a guess")
meta = {**AAPL, ("balance", "annual"): [bs("2026-09-26", 0, 100, 900, 100, 1000, 3000, 9, 9, 1), {k: v for k, v in bs("2025-09-27", 0, 0, 800, 100, 1000, 3000, 9, 9, 1).items() if k != "current_portion_of_long_term_debt"}]}
check(cells(run("META", meta)[0], "debt_equity") == [1.0, None] and cells(run("META", meta, whole={"2025-09-27": 850 * M})[0], "debt_equity") == [1.0, 0.85], "the part due within a year from the filing's own total")
split = {**AAPL, ("income", "annual"): [AAPL["income", "annual"][0], {**AAPL["income", "annual"][1], "diluted_eps": 29.84, "weighted_ave_diluted_shares_os": 15004.7e6 / 4}]}
out, _ = run("SPLIT", split, splits=[("2026-02-02", 4.0)])
check(cells(out, "eps") == [8.98, 7.46] and near(cells(out, "eps_yoy")[0], 20.3753, 2e-3) and any("split" in n for n in out["notes"]), f"4-for-1: the older year on today's shares ({cells(out, 'eps')})")
for bad in ({"period": "monthly"}, {"source": "bloomberg"}, {"symbol": ""}):
    try:
        R.ratios(**{"symbol": "AAPL", **bad})
        check(False, f"refused {bad}")
    except C.CompositeError as e:
        check(e.kind == "input", f"{bad} refused")

# Yahoo's words for a company that never split
C.reset_runtime_caches()
with patch.object(C, "api", side_effect=C.CompositeError("No split data found for CRWV")):
    check(valuation._splits("NEVERSPLIT") == [], "no split data is an answer: no splits")
done("test_ratios")
