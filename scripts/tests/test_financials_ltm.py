"""/x/financials: SEC statements by default for U.S. filers, Yahoo elsewhere, and an LTM (flows) or MRQ (balance sheet)
column beside the fiscal years. Every expected figure below is worked by hand from the fixture rows.

AAPL (fiscal year ends September; SEC; discrete quarters):
  FY2025 (to 2025-09-27) revenue 415300 = Q1 124300 + Q2 95000 + Q3 94000 + Q4 102000
  LTM to 2025-12-27 = four contiguous quarters 95000 + 94000 + 102000 + 140000 = 431000
  net income 24800 + 23400 + 27500 + 42000 = 117700; diluted EPS 1.65 + 1.57 + 1.85 + 2.84 = 7.91
  diluted shares: the 4-quarter average (15050 + 14950 + 14900 + 14800) / 4 = 14925, never their sum
  effective tax rate: never summed (blank)
MSFT (fiscal year ends June; SEC 10-Q cash flow is year-to-date):
  operating cash flow LTM to 2026-03-31 = FY2025 118548 + 9M to 2026-03-31 97000 - 9M to 2025-03-31 82000 = 133548
  (the derived third quarter 34000 is inconsistent on purpose: summing derived quarters would give 134548)
  capex LTM = -44000 + (-45000) - (-33000) = -56000
SAP.DE (EUR, Yahoo, calendar year): revenue 9700 + 9000 + 9200 + 9300 = 37200, net income 1800 + 1700 + 1750 + 1850 = 7100,
  diluted EPS 1.53 + 1.45 + 1.49 + 1.58 = 6.05, shares (1170 + 1168 + 1166 + 1164) / 4 = 1167, tax rate blank
7203.T (JPY, Yahoo, fiscal year ends March): operating cash flow 900000 + 1100000 + 950000 + 1000000 = 3950000,
  capex -500000 - 600000 - 520000 - 540000 = -2160000
RIO.L (half-yearly): revenue LTM to 2026-06-30 = FY2025 54000 + H1 2026 27500 - H1 2025 26000 = 55500
JPM (bank, SEC): net interest income 23500 + 23300 + 23200 + 24100 = 94100; noninterest income 21000 + 22000 + 21500 + 22800
  = 87300; provision 3000 + 3300 + 2800 + 3400 = 12500; balance sheet MRQ total assets 4200000 (the latest quarter, not a sum)
"""

import urllib.parse
from unittest.mock import patch

from _common import check, check_as_of, covered, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.core import contract as K
from composite.equity import financials as F

US_GAAP = {"results_metadata": {"fields": {"revenue": {"sources": {"2025-09-27": "us-gaap:RevenueFromContractWithCustomerExcludingAssessedTax"}}}}}


def sec(rows, extra=US_GAAP):
    return {"results": [dict(r, reported_currency="USD") for r in rows], "provider": "sec", "extra": extra}


def yf(rows):
    return {"results": rows, "provider": "yfinance"}


# ---- fixtures: (statement, provider, symbol, period) -> payload
AAPL_INC_A = [
    {"period_ending": "2025-09-27", "fiscal_period": "FY", "fiscal_year": 2025, "revenue": 415300, "net_income": 112000,
     "diluted_earnings_per_share": 7.46, "weighted_average_diluted_shares_outstanding": 15000, "effective_tax_rate": 0.156},
    {"period_ending": "2024-09-28", "fiscal_period": "FY", "fiscal_year": 2024, "revenue": 391035, "net_income": 93736,
     "diluted_earnings_per_share": 6.08, "weighted_average_diluted_shares_outstanding": 15408, "effective_tax_rate": 0.241},
]
AAPL_INC_Q = [
    {"period_ending": "2024-12-28", "fiscal_period": "Q1", "fiscal_year": 2025, "revenue": 124300, "net_income": 36300,
     "diluted_earnings_per_share": 2.40, "weighted_average_diluted_shares_outstanding": 15100, "effective_tax_rate": 0.147},
    {"period_ending": "2025-03-29", "fiscal_period": "Q2", "fiscal_year": 2025, "revenue": 95000, "net_income": 24800,
     "diluted_earnings_per_share": 1.65, "weighted_average_diluted_shares_outstanding": 15050, "effective_tax_rate": 0.155},
    {"period_ending": "2025-06-28", "fiscal_period": "Q3", "fiscal_year": 2025, "revenue": 94000, "net_income": 23400,
     "diluted_earnings_per_share": 1.57, "weighted_average_diluted_shares_outstanding": 14950, "effective_tax_rate": 0.164},
    {"period_ending": "2025-09-27", "fiscal_period": "Q4", "fiscal_year": 2025, "revenue": 102000, "net_income": 27500,
     "diluted_earnings_per_share": 1.85, "weighted_average_diluted_shares_outstanding": 14900, "effective_tax_rate": 0.158},
    {"period_ending": "2025-12-27", "fiscal_period": "Q1", "fiscal_year": 2026, "revenue": 140000, "net_income": 42000,
     "diluted_earnings_per_share": 2.84, "weighted_average_diluted_shares_outstanding": 14800, "effective_tax_rate": 0.160},
]
AAPL_BAL_A = [{"period_ending": "2025-09-27", "fiscal_period": "FY", "fiscal_year": 2025, "total_assets": 359000, "total_liabilities": 285000},
              {"period_ending": "2024-09-28", "fiscal_period": "FY", "fiscal_year": 2024, "total_assets": 364980, "total_liabilities": 308030}]
AAPL_BAL_Q = [{"period_ending": "2025-06-28", "fiscal_period": "Q3", "fiscal_year": 2025, "total_assets": 331000, "total_liabilities": 265000},
              {"period_ending": "2025-12-27", "fiscal_period": "Q1", "fiscal_year": 2026, "total_assets": 379000, "total_liabilities": 291000}]

MSFT_CF_A = [{"period_ending": "2025-06-30", "period_beginning": "2024-07-01", "fiscal_period": "FY", "fiscal_year": 2025,
              "net_cash_from_operating_activities": 118548, "purchase_of_plant_property_and_equipment": -44000},
             {"period_ending": "2024-06-30", "period_beginning": "2023-07-01", "fiscal_period": "FY", "fiscal_year": 2024,
              "net_cash_from_operating_activities": 118500, "purchase_of_plant_property_and_equipment": -44477}]
MSFT_CF_Q = [
    {"period_ending": "2024-09-30", "period_beginning": "2024-07-01", "fiscal_period": "Q1", "net_cash_from_operating_activities": 26000,
     "purchase_of_plant_property_and_equipment": -11000},
    {"period_ending": "2024-12-31", "period_beginning": "2024-07-01", "fiscal_period": "Q2", "net_cash_from_operating_activities": 55000,
     "purchase_of_plant_property_and_equipment": -22000},
    {"period_ending": "2025-03-31", "period_beginning": "2024-07-01", "fiscal_period": "Q3", "net_cash_from_operating_activities": 82000,
     "purchase_of_plant_property_and_equipment": -33000},
    {"period_ending": "2025-09-30", "period_beginning": "2025-07-01", "fiscal_period": "Q1", "net_cash_from_operating_activities": 30000,
     "purchase_of_plant_property_and_equipment": -14000},
    {"period_ending": "2025-12-31", "period_beginning": "2025-07-01", "fiscal_period": "Q2", "net_cash_from_operating_activities": 64000,
     "purchase_of_plant_property_and_equipment": -29000},
    {"period_ending": "2026-03-31", "period_beginning": "2025-07-01", "fiscal_period": "Q3", "net_cash_from_operating_activities": 97000,
     "purchase_of_plant_property_and_equipment": -45000},
]
MSFT_CF_DERIVED_Q3 = {"period_ending": "2026-03-31", "period_beginning": "2026-01-01", "fiscal_period": "Q3",
                      "net_cash_from_operating_activities": 34000, "purchase_of_plant_property_and_equipment": -16000}

SAP_INC_A = [{"period_ending": "2025-12-31", "total_revenue": 36800, "net_income": 7300, "diluted_eps": 6.25, "diluted_average_shares": 1168,
              "tax_rate_for_calcs": 0.28},
             {"period_ending": "2024-12-31", "total_revenue": 34176, "net_income": 3150, "diluted_eps": 2.68, "diluted_average_shares": 1175,
              "tax_rate_for_calcs": 0.30}]
SAP_INC_Q = [{"period_ending": "2025-09-30", "total_revenue": 9100, "net_income": 1700, "diluted_eps": 1.45, "diluted_average_shares": 1171, "tax_rate_for_calcs": 0.28},
             {"period_ending": "2025-12-31", "total_revenue": 9700, "net_income": 1800, "diluted_eps": 1.53, "diluted_average_shares": 1170, "tax_rate_for_calcs": 0.28},
             {"period_ending": "2026-03-31", "total_revenue": 9000, "net_income": 1700, "diluted_eps": 1.45, "diluted_average_shares": 1168, "tax_rate_for_calcs": 0.28},
             {"period_ending": "2026-06-30", "total_revenue": 9200, "net_income": 1750, "diluted_eps": 1.49, "diluted_average_shares": 1166, "tax_rate_for_calcs": 0.28},
             {"period_ending": "2026-09-30", "total_revenue": 9300, "net_income": 1850, "diluted_eps": 1.58, "diluted_average_shares": 1164, "tax_rate_for_calcs": 0.28}]

TM_CF_A = [{"period_ending": "2026-03-31", "operating_cash_flow": 3700000, "capital_expenditure": -2100000},
           {"period_ending": "2025-03-31", "operating_cash_flow": 3696000, "capital_expenditure": -2017000}]
TM_CF_Q = [{"period_ending": "2025-12-31", "operating_cash_flow": 900000, "capital_expenditure": -500000},
           {"period_ending": "2026-03-31", "operating_cash_flow": 1100000, "capital_expenditure": -600000},
           {"period_ending": "2026-06-30", "operating_cash_flow": 950000, "capital_expenditure": -520000},
           {"period_ending": "2026-09-30", "operating_cash_flow": 1000000, "capital_expenditure": -540000}]

RIO_INC_A = [{"period_ending": "2025-12-31", "total_revenue": 54000, "net_income": 10000},
             {"period_ending": "2024-12-31", "total_revenue": 53658, "net_income": 11552}]
RIO_INC_Q = [{"period_ending": "2025-06-30", "total_revenue": 26000, "net_income": 4500},
             {"period_ending": "2025-12-31", "total_revenue": 28000, "net_income": 5500},
             {"period_ending": "2026-06-30", "total_revenue": 27500, "net_income": 5100}]

JPM_INC_A = [{"period_ending": "2025-12-31", "fiscal_period": "FY", "net_interest_income": 95000, "total_noninterest_income": 85000,
              "provision_for_loan_losses": 12000, "net_income": 57000}]
JPM_INC_Q = [{"period_ending": "2025-12-31", "fiscal_period": "Q4", "net_interest_income": 23500, "total_noninterest_income": 21000,
              "provision_for_loan_losses": 3000, "net_income": 14000},
             {"period_ending": "2026-03-31", "fiscal_period": "Q1", "net_interest_income": 23300, "total_noninterest_income": 22000,
              "provision_for_loan_losses": 3300, "net_income": 14600},
             {"period_ending": "2026-06-30", "fiscal_period": "Q2", "net_interest_income": 23200, "total_noninterest_income": 21500,
              "provision_for_loan_losses": 2800, "net_income": 15000},
             {"period_ending": "2026-09-30", "fiscal_period": "Q3", "net_interest_income": 24100, "total_noninterest_income": 22800,
              "provision_for_loan_losses": 3400, "net_income": 14400}]
JPM_BAL_A = [{"period_ending": "2025-12-31", "fiscal_period": "FY", "total_assets": 4000000, "total_deposits": 2400000, "loans_net": 1300000}]
JPM_BAL_Q = [{"period_ending": "2026-06-30", "fiscal_period": "Q2", "total_assets": 4100000, "total_deposits": 2450000, "loans_net": 1320000},
             {"period_ending": "2026-09-30", "fiscal_period": "Q3", "total_assets": 4200000, "total_deposits": 2500000, "loans_net": 1350000}]

DATA = {
    ("income", "sec", "AAPL", "annual"): sec(AAPL_INC_A), ("income", "sec", "AAPL", "quarterly"): sec(AAPL_INC_Q),
    ("balance", "sec", "AAPL", "annual"): sec(AAPL_BAL_A), ("balance", "sec", "AAPL", "quarterly"): sec(AAPL_BAL_Q),
    ("cash", "sec", "MSFT", "annual"): sec(MSFT_CF_A), ("cash", "sec", "MSFT", "quarterly"): sec(MSFT_CF_Q + [MSFT_CF_DERIVED_Q3]),
    ("income", "yfinance", "SAP.DE", "annual"): yf(SAP_INC_A), ("income", "yfinance", "SAP.DE", "quarter"): yf(SAP_INC_Q),
    ("cash", "yfinance", "7203.T", "annual"): yf(TM_CF_A), ("cash", "yfinance", "7203.T", "quarter"): yf(TM_CF_Q),
    ("income", "yfinance", "RIO.L", "annual"): yf(RIO_INC_A), ("income", "yfinance", "RIO.L", "quarter"): yf(RIO_INC_Q),
    ("income", "sec", "JPM", "annual"): sec(JPM_INC_A), ("income", "sec", "JPM", "quarterly"): sec(JPM_INC_Q),
    ("balance", "sec", "JPM", "annual"): sec(JPM_BAL_A), ("balance", "sec", "JPM", "quarterly"): sec(JPM_BAL_Q),
    ("income", "yfinance", "NEWCO", "annual"): yf(SAP_INC_A[:1]), ("income", "yfinance", "NEWCO", "quarter"): yf([]),
}
CCY = {"SAP.DE": "EUR", "7203.T": "JPY", "RIO.L": "USD", "NEWCO": "USD"}


def router(data):
    def answer(url):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        st = u.path.rsplit("/", 1)[-1]
        got = data.get((st, q.get("provider"), q.get("symbol"), q.get("period")))
        return got if got is not None else "http404"
    return answer


def disk_files():
    return sorted(p.name for p in C.CACHE_DIR.glob("fin_*.json")) if C.CACHE_DIR.exists() else []


SAVED = []                                      # the disk files each run left behind


def run(params, data=None):
    """One request from a cold cache (memory and the view's disk copies cleared first)."""
    C._cache.clear()
    for f in disk_files():
        (C.CACHE_DIR / f).unlink()
    with no_retry_delays(), patch.object(F, "yahoo_currencies", lambda sym: {"": CCY[sym]} if sym in CCY else {}), serve({r"/equity/fundamental/": router(DATA if data is None else data)}) as rec:
        out = C.dispatch("financials", dict(params))
    SAVED[:] = disk_files()
    return out, rec


def near(a, b):
    return a is not None and b is not None and abs(a - b) < 1e-9


# ---- AAPL: SEC by default, LTM from four contiguous quarters, shares averaged, the tax rate never summed
out, rec = run({"symbol": "AAPL"})
covered("financials", "us", out)
check_as_of("financials", out, "2025-12-27", "AAPL LTM")
res = out["results"]
check(res[0]["fiscal_period"] == "LTM" and res[0]["period_ending"] == "2025-12-27" and res[0]["is_ltm"] is True, "AAPL: the LTM column comes first")
check([r["period_ending"] for r in res[1:]] == ["2025-09-27", "2024-09-28"] and all(r["fiscal_period"] == "FY" for r in res[1:]), "AAPL: then the fiscal years")
check(res[0]["revenue"] == 431000 and res[0]["net_income"] == 117700, "AAPL: LTM revenue 431000, net income 117700")
check(near(res[0]["diluted_earnings_per_share"], 7.91), f"AAPL: LTM diluted EPS 7.91 ({res[0]['diluted_earnings_per_share']})")
check(res[0]["weighted_average_diluted_shares_outstanding"] == 14925, "AAPL: shares are the 4-quarter average, never summed")
check(res[0]["effective_tax_rate"] is None, "AAPL: the tax rate is never summed")
check(res[1]["revenue"] == 415300 and res[1]["effective_tax_rate"] == 0.156, "AAPL: the fiscal-year figures as reported")
check(out["source_provider"] == "sec" and all(r["source_provider"] == "sec" for r in res), "AAPL: SEC")
check(out["accounting_standard"] == "US GAAP" and out["currency"] == "USD" and out["reported_currency"] == "USD", "AAPL: US GAAP, USD")
check(out["sources"][0]["name"] == "SEC" and out.get("status") in (None, "ok"), f"AAPL: SEC source, complete ({out.get('status')})")
check("sum of the last four quarters" in res[0]["ltm_formula"], f"AAPL: the LTM formula is said ({res[0]['ltm_formula']})")
check(any("provider=sec" in u and "period=annual" in u for u in rec.urls) and any("provider=sec" in u and "period=quarterly" in u for u in rec.urls),
      "AAPL: annual and quarterly SEC statements asked")
check(len(SAVED) == 1, f"a complete answer is saved on disk ({SAVED})")

# AAPL balance sheet: the latest quarter (MRQ) beside the fiscal years, never a sum
out, _ = run({"symbol": "AAPL", "statement": "balance"})
res = out["results"]
check(res[0]["fiscal_period"] == "MRQ" and res[0]["period_ending"] == "2025-12-27" and res[0]["total_assets"] == 379000
      and res[0]["total_liabilities"] == 291000, "AAPL balance: MRQ = the quarter to 2025-12-27 as reported")
check(res[1]["total_assets"] == 359000 and len(res) == 3, "AAPL balance: then the fiscal years")

# quarterly view: the quarters themselves, newest first, no LTM row; "quarterly" is the same as "quarter"
out, _ = run({"symbol": "AAPL", "period": "quarterly", "limit": 3})
check([r["period_ending"] for r in out["results"]] == ["2025-12-27", "2025-09-27", "2025-06-28"] and all(not r.get("is_ltm") for r in out["results"]),
      "AAPL quarterly: the latest three quarters, no LTM")

# ---- MSFT cash flow: FY + current YTD - prior YTD, never the derived quarters
out, _ = run({"symbol": "MSFT", "statement": "cash"})
res = out["results"]
check_as_of("financials", out, "2026-03-31", "MSFT cash LTM")
check(res[0]["fiscal_period"] == "LTM" and res[0]["period_ending"] == "2026-03-31", "MSFT: LTM to 2026-03-31")
check(res[0]["net_cash_from_operating_activities"] == 133548, f"MSFT: 118548 + 97000 - 82000 = 133548 ({res[0]['net_cash_from_operating_activities']})")
check(res[0]["purchase_of_plant_property_and_equipment"] == -56000, "MSFT: capex -44000 - 45000 + 33000 = -56000")
check("2025-06-30" in res[0]["ltm_formula"] and "2026-03-31" in res[0]["ltm_formula"] and "2025-03-31" in res[0]["ltm_formula"],
      f"MSFT: the formula names its three periods ({res[0]['ltm_formula']})")

# ---- SAP.DE (EUR, Yahoo) and 7203.T (JPY, Yahoo): routed off SEC automatically
out, rec = run({"symbol": "SAP.DE"})
covered("financials", "eur", out)
check_as_of("financials", out, "2026-09-30", "SAP.DE LTM")
res = out["results"]
check(not any("provider=sec" in u for u in rec.urls), "SAP.DE: SEC is never asked")
check(out["source_provider"] == "yfinance" and out["currency"] == "EUR" and out["accounting_standard"] == "Reported", "SAP.DE: Yahoo, EUR, as reported")
check(out["sources"][0]["name"] == "Yahoo Finance" and out.get("status") in (None, "ok"), "SAP.DE: Yahoo is the usual source here (not a fallback)")
check(res[0]["fiscal_period"] == "LTM" and res[0]["total_revenue"] == 37200 and res[0]["net_income"] == 7100, "SAP.DE: LTM revenue 37200, net income 7100")
check(near(res[0]["diluted_eps"], 6.05) and res[0]["diluted_average_shares"] == 1167 and res[0]["tax_rate_for_calcs"] is None,
      "SAP.DE: EPS 6.05, shares averaged 1167, tax rate blank")

out, _ = run({"symbol": "7203.T", "statement": "cash"})
covered("financials", "jpy", out)
check_as_of("financials", out, "2026-09-30", "7203.T cash LTM")
res = out["results"]
check(out["currency"] == "JPY" and out["source_provider"] == "yfinance", "7203.T: JPY from Yahoo")
check(res[0]["operating_cash_flow"] == 3950000 and res[0]["capital_expenditure"] == -2160000, "7203.T: LTM OCF 3950000, capex -2160000")
check(res[1]["period_ending"] == "2026-03-31" and res[1]["operating_cash_flow"] == 3700000, "7203.T: then FY to March 2026")

# ---- half-yearly reporter: FY + H1 - prior H1
out, _ = run({"symbol": "RIO.L"})
res = out["results"]
check(res[0]["fiscal_period"] == "LTM" and res[0]["period_ending"] == "2026-06-30" and res[0]["total_revenue"] == 55500
      and res[0]["net_income"] == 10600, f"RIO.L: 54000 + 27500 - 26000 = 55500; 10000 + 5100 - 4500 = 10600 ({res[0].get('total_revenue')})")

# ---- JPM: bank lines kept, balance sheet MRQ never summed
out, _ = run({"symbol": "JPM"})
r0 = out["results"][0]
check(r0["fiscal_period"] == "LTM" and r0["net_interest_income"] == 94100 and r0["total_noninterest_income"] == 87300
      and r0["provision_for_loan_losses"] == 12500 and r0["net_income"] == 58000, "JPM: bank lines summed over four quarters")
out, _ = run({"symbol": "JPM", "statement": "balance"})
r0 = out["results"][0]
check(r0["fiscal_period"] == "MRQ" and r0["total_assets"] == 4200000 and r0["total_deposits"] == 2500000 and r0["loans_net"] == 1350000,
      "JPM balance: MRQ is the quarter to 2026-09-30 as reported, never summed")

# ---- incomplete: an interim answer missing, or a needed quarter missing -> partial, never on disk
data = dict(DATA)
data[("income", "sec", "AAPL", "quarterly")] = "http5xx"
out, _ = run({"symbol": "AAPL"}, data)
check(out["status"] == "partial" and out["results"][0]["fiscal_period"] == "FY", f"quarters unanswered: FY columns only, status partial ({out.get('status')})")
check(any("Partial answer" in n for n in out["notes"]), "quarters unanswered: said in the notes")
check(SAVED == [], f"a partial answer is never written to disk ({SAVED})")
data = dict(DATA)
data[("cash", "sec", "MSFT", "quarterly")] = sec([r for r in MSFT_CF_Q if r["period_ending"] != "2025-03-31"] + [MSFT_CF_DERIVED_Q3])
out, _ = run({"symbol": "MSFT", "statement": "cash"}, data)
check(out["status"] == "partial" and out["results"][0]["fiscal_period"] == "FY", "prior-year YTD missing: no LTM column, status partial")
check(SAVED == [], f"a partial answer is never written to disk ({SAVED})")

# a foreign company that files once a year (20-F): the SEC has no quarters, which is a whole answer and said
with patch.object(F, "_get", side_effect=lambda sym, st, prov, per, n: (_ for _ in ()).throw(C.CompositeError(F.ANNUAL_ONLY + " is available")) if per != "annual" else
                  ([F._scrub(dict(r, reported_currency="TWD")) for r in AAPL_INC_A], {})):
    out, _ = run({"symbol": "AAPL"})
check(out["status"] == "ok" and [r["fiscal_period"] for r in out["results"]] == ["FY", "FY"] and any("only yearly statements" in n for n in out["notes"]),
      f"20-F filer: fiscal years, complete, no LTM column and why ({out['status']}, {out['notes']})")

# no interim periods after the fiscal year: FY columns only, complete
out, _ = run({"symbol": "NEWCO", "source": "yfinance"})
check([r["fiscal_period"] for r in out["results"]] == ["FY"] and out.get("status") in (None, "ok"), "no interim: FY only, complete")

# ---- SEC has nothing for a U.S. ticker: Yahoo instead, said as a fallback
data = dict(DATA)
data[("income", "yfinance", "AAPL", "annual")] = yf(SAP_INC_A)
data[("income", "yfinance", "AAPL", "quarter")] = yf(SAP_INC_Q)
data.pop(("income", "sec", "AAPL", "annual"))
CCY["AAPL"] = "USD"
out, _ = run({"symbol": "AAPL"}, data)
check(out["status"] == "fallback" and out["source_provider"] == "yfinance" and any("used instead" in n for n in out["notes"]),
      f"SEC without filings: Yahoo, status fallback ({out.get('status')})")

# ---- SEC stale (> STALE_YEAR): auto falls back to newer Yahoo statements (e.g. PBR), explicit source="sec" keeps SEC
stale_data = dict(DATA)
stale_data[("income", "sec", "PBR", "annual")] = sec([
    {"period_ending": "2024-12-31", "fiscal_period": "FY", "fiscal_year": 2024, "revenue": 90000, "net_income": 15000}
])
stale_data[("income", "sec", "PBR", "quarterly")] = sec([])
stale_data[("income", "yfinance", "PBR", "annual")] = yf(SAP_INC_A)
stale_data[("income", "yfinance", "PBR", "quarter")] = yf(SAP_INC_Q)
CCY["PBR"] = "USD"
with patch.object(C, "_today", return_value=F._d("2026-12-25")):
    out_auto, _ = run({"symbol": "PBR"}, stale_data)
    check(out_auto["status"] == "fallback" and out_auto["source_provider"] == "yfinance" and out_auto["as_of"] == "2026-09-30"
          and any("stops at 2024-12-31" in n for n in out_auto["notes"]),
          f"stale SEC falls back to newer Yahoo in auto mode ({out_auto.get('status')}, {out_auto.get('as_of')})")
    out_sec, _ = run({"symbol": "PBR", "source": "sec"}, stale_data)
    check(out_sec["source_provider"] == "sec" and out_sec["as_of"] == "2024-12-31",
          "explicit source='sec' still serves SEC even when stale")

# ---- inputs
refused("financials", {"symbol": "SAP.DE", "source": "sec"}, "not_covered")
for bad in ({"statement": "ratios"}, {"period": "ttm"}, {"source": "fmp"}, {"limit": 0}, {"limit": 41}):
    try:
        C.dispatch("financials", dict({"symbol": "AAPL"}, **bad))
        kind = "answered"
    except C.CompositeError as e:
        kind = K.kind_of(e)
    check(kind == "input", f"{bad}: input error ({kind})")

done("test_financials_ltm")
