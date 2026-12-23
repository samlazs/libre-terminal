"""Capital allocation and dilution (terminal/composite/equity/capital_alloc.py), offline. Expected figures worked by hand.

AAPL, SEC, USD millions as filed (fiscal years to 26 September 2026 and 27 September 2025):
  buybacks 86390, SBC 13789, dividends 15721; FCF 145097 - 9041 = 136056
  returned / FCF (86390 + 15721) / 136056 = 75.05%; SBC / revenue 13789 / 478834 = 2.88%; SBC / FCF 10.13%
  shares 14720.3 / 15004.7 - 1 = -1.90%

A calendar-year company with 2026 quarters to September: LTM = FY2025 + nine months of 2026 - nine months of 2025
  buybacks 40 + 10 x 3 - 8 x 3 = 46; SBC 4 + 1.5 x 3 - 1 x 3 = 5.5; revenue 400 + 120 x 3 - 100 x 3 = 460"""

from unittest.mock import patch

from _common import check, check_as_of, done, refused

import composite as C
import valuation
from composite.equity import capital_alloc as K
from composite.equity import filed_lines
from composite.equity import financials as F

filed_lines.load = lambda sym: None          # the standard statements alone here; the filings' own lines: test_filed_lines.py
filed_lines.older = lambda sym, tags: []

M = 1e6


def inc(end, rev, shares=None, fp="FY", **kw):
    return {"period_ending": end, "fiscal_period": fp, "reported_currency": "USD", "total_revenue": rev * M, "net_income": rev * M / 4,
            **({} if shares is None else {"weighted_ave_diluted_shares_os": shares * M}), **kw}


def cash(end, ocf, capex, buy=None, div=None, sbc=None, fp="FY", **kw):
    lines = {"net_cash_from_operating_activities": ocf, "purchase_of_plant_property_and_equipment": None if capex is None else -capex,
             "repurchase_of_common_equity": None if buy is None else -buy, "payment_of_dividends": None if div is None else -div, "stock_based_compensation": sbc}
    return {"period_ending": end, "fiscal_period": fp, "reported_currency": "USD", **{k: v * M for k, v in lines.items() if v is not None}, **kw}


def run(sym, income, flows, quarters=((), ()), splits=(), industry="Consumer Electronics", currency="USD"):
    got = {"provider": "sec", "currency": currency, "standard": "US GAAP", "annual": {"income": list(income), "cash": list(flows), "balance": []},
           "interim": {"income": list(quarters[0]), "cash": list(quarters[1]), "balance": []}}
    asked = []

    def split_list(_sym, ttl=0):
        if isinstance(splits, Exception):
            raise splits
        return list(splits)
    C.reset_runtime_caches()
    with patch.object(F, "statement_set", lambda s, source="auto": asked.append(source) or got), patch.object(valuation, "_splits", split_list), \
            patch.object(valuation, "_profile", lambda s: {"industry": industry}):
        out = C.dispatch("capital_alloc", {"symbol": sym})
    check(asked == ["sec"], f"{sym}: the SEC's statements only ({asked})")
    return out


# ---------------------------------------------------------------- Apple as filed
out = run("AAPL", [inc("2026-09-26", 478834, 14720.3), inc("2025-09-27", 416161, 15004.7)],
          [cash("2026-09-26", 145097, 9041, 86390, 15721, 13789), cash("2025-09-27", 111482, 12715, 90711, 15421, 12863)])
check_as_of("capital_alloc", out, "2026-09-26", "AAPL: the fiscal year is the latest period")
a, b = out["results"]
check((a["buybacks"], a["sbc"], a["dividends"], a["fcf"]) == (86390.0, 13789.0, 15721.0, 136056.0), f"buybacks 86.39bn, SBC 13.79bn, paid out as positive amounts ({a})")
check((a["returned_fcf"], a["sbc_revenue"], a["sbc_fcf"], a["shares_yoy"]) == (75.05, 2.88, 10.13, -1.9), f"ratios by hand ({a})")
check(b["shares"] == 15004.7 and b["shares_yoy"] is None and b["returned_fcf"] == 107.46, "the oldest year has no change; more was returned than the free cash flow")
check(a["period"] == "FY" and out["status"] == "ok" and out["notes"] == [] and out["currency"] == "USD", f"nothing to say ({out['notes']})")

# ---------------------------------------------------------------- twelve months from quarters
ENDS = [("2025-03-31", "2025-01-01"), ("2025-06-30", "2025-04-01"), ("2025-09-30", "2025-07-01"), ("2026-03-31", "2026-01-01"), ("2026-06-30", "2026-04-01"), ("2026-09-30", "2026-07-01")]
q_inc = [inc(e, 100 if e < "2026" else 120, 10 if e < "2026" else 9, f"Q{i % 3 + 1}", period_beginning=s) for i, (e, s) in enumerate(ENDS)][::-1]
q_cash = [cash(e, 30, 5, 8 if e < "2026" else 10, None, 1 if e < "2026" else 1.5, f"Q{i % 3 + 1}", period_beginning=s) for i, (e, s) in enumerate(ENDS)][::-1]
years = [inc("2025-12-31", 400, 10), inc("2024-12-31", 380, 11)], [cash("2025-12-31", 120, 20, 40, None, 4), cash("2024-12-31", 100, 150, None, None, 3)]
out = run("CALY", *years, quarters=(q_inc, q_cash))
check_as_of("capital_alloc", out, "2026-09-30", "CALY: twelve months to the latest quarter")
ltm, fy25, fy24 = out["results"]
check((ltm["period"], ltm["buybacks"], ltm["sbc"]) == ("LTM", 46.0, 5.5) and ltm["sbc_revenue"] == round(5.5 / 460 * 100, 2), f"LTM = year + this year's quarters - last year's ({ltm})")
check((fy24["buybacks"], fy24["fcf"], fy24["returned_fcf"], fy24["sbc_fcf"]) == (None, -50.0, None, None), f"a line not named is blank, and no ratio to a negative free cash flow ({fy24})")
check(all(r["dividends"] is None for r in out["results"]) and any("No line for dividends" in n and "not mean zero" in n for n in out["notes"]), f"no dividends line in any period: said ({out['notes']})")
check(any("at or below zero" in n for n in out["notes"]) and any("holds the other one only" in n for n in out["notes"]), f"blank ratios and one-sided payouts are said ({out['notes']})")
check(fy25["shares_yoy"] == round((10 / 11 - 1) * 100, 2), "change on the year before")

out = run("GAPQ", *years, quarters=(q_inc[:2], q_cash[:2]))
check(out["results"][0]["period_ending"] == "2025-12-31" and out["notes"][0].startswith("The last twelve months cannot be put together"), f"newer quarters that do not make a year: said ({out['notes']})")
small = run("TINY", [inc("2025-12-31", 5, 2)], [cash("2025-12-31", 2, 1, 0.04, None, 0.01)])["results"][0]
check((small["buybacks"], small["sbc"]) == (0.04, 0.01), f"a small amount is not rounded to zero ({small})")

# ---------------------------------------------------------------- a stock split is no dilution; without the splits no change across it
nv = [inc("2025-01-26", 130, 24804), inc("2024-01-28", 61, 24940), inc("2023-01-29", 27, 2507)], [cash(e, 60, 3, 30, 1, 5) for e in ("2025-01-26", "2024-01-28", "2023-01-29")]
out = run("NVDA", *nv, splits=[("2024-06-10", 10.0)])
check([r["shares"] for r in out["results"]] == [24804.0, 24940.0, 25070.0] and out["results"][1]["shares_yoy"] == -0.52 and any("stock split" in n for n in out["notes"]), f"10-for-1 taken out ({out['results']})")
check([s["name"] for s in out["sources"]] == ["SEC", "Yahoo Finance"], "the source of the splits is named")
out = run("NVDA", *nv, splits=C.CompositeError("down", kind="upstream"))
check(out["status"] == "partial" and out["results"][1]["shares_yoy"] is None and out["results"][0]["shares_yoy"] == -0.55, f"splits did not answer: the change across the jump is blank and the answer partial ({out['results']})")

# ---------------------------------------------------------------- a bank, a filer without capital expenditure, a wrong sign, an IFRS filer in euros, nothing at all
out = run("JPM", [inc("2025-12-31", 182447, 2781)], [cash("2025-12-31", -147782, None, 31591, 16664, 3614)], industry="Banks - Diversified")
r = out["results"][0]
check((r["buybacks"], r["sbc"], r["sbc_revenue"]) == (31591.0, 3614.0, 1.98) and r["fcf"] is r["returned_fcf"] is r["sbc_fcf"] is None, f"bank: no free cash flow ({r})")
check(any(n.startswith("Bank") for n in out["notes"]) and not any("capital expenditure" in n for n in out["notes"]), f"and why ({out['notes']})")
out = run("RLTY", [inc("2025-12-31", 5000, 900)], [cash("2025-12-31", 4000, None, None, 2900, 30)], industry="REIT - Retail")
check(out["results"][0]["fcf"] is None and any("capital expenditure" in n for n in out["notes"]), f"no capital expenditure named: no free cash flow, said ({out['notes']})")
check(K._outflow(5.0) is None and K._outflow(-5.0) == 5.0 and K._outflow(0.0) == 0.0 and K._outflow(None) is None, "money received is not turned into money paid; a stated zero stays")
out = run("SAP", [inc("2025-12-31", 36800, 1175)], [cash("2025-12-31", 9200, 783, 1937, 2746, 1695)], currency="EUR")
check(out["currency"] == "EUR" and "EUR" in out["convention"] and out["results"][0]["fcf"] == 8417.0, "a foreign company listed in the U.S.: in its own currency")
try:
    run("HOLD", [inc("2025-12-31", 10)], [cash("2025-12-31", 5, 1)])
    check(False, "nothing to show should be not_covered")
except C.CompositeError as e:
    check(C.kind_of(e) == "not_covered" and "HOLD" in str(e), f"no line at all: not_covered ({e})")
check(any("intangible assets" in n for n in out["notes"]) is False, "nothing about IFRS under U.S. GAAP")
# Honeywell, September 2026: the year 2025 (5,089) and two quarters stated again without Aerospace, others not: 5,089 + 563 - 2,235 is the cash flow of no company
with patch.object(K.ratio_valuation, "filed_again", lambda *_a: type("A", (), {"blanks": lambda _s, end, *_b: {"fcf_share"} if end == "2026-09-30" else set()})()):
    rows = [{"period_ending": e, "buybacks": 1100.0, "fcf": f, "sbc": 263.0, "returned_fcf": 107.6, "sbc_revenue": 0.7, "sbc_fcf": 7.7} for e, f in (("2026-09-30", 3417.0), ("2025-12-31", 5089.0))]
    check(K._mixed(rows, type("S", (), {"filed": object()})(), "HON", []) == ["2026-09-30"] and rows[0]["fcf"] is rows[0]["sbc"] is rows[0]["returned_fcf"] is None and rows[0]["buybacks"] == 1100.0 and rows[1]["fcf"] == 5089.0, f"blank as in the ratio grid ({rows})")
refused("capital_alloc", {"symbol": "SAP.DE"}, "not_covered")
refused("capital_alloc", {"symbol": "7203.T"}, "not_covered")
C.reset_runtime_caches()

done("test_capital_alloc")
