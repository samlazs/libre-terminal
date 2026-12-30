"""Financial ratios of one company, period by period, worked out from its own statements.

All three statements come from one source (financials.statement_set: SEC EDGAR, or Yahoo Finance where the SEC has no full
set), in one currency, and are joined by the exact day a period ends. Annual: the last twelve months when newer than the
fiscal year, then up to five fiscal years. Quarterly: the last twelve months, then up to eight quarters, whose margins and
growth are the quarter's own while returns, turnover and leverage use the twelve months to that quarter.

  growth                against the same period a year earlier; NM when that one is zero or negative
  returns, turnover     over the average of the balance at the start and at the end of the twelve months
  the lines             of the standard statements; for a U.S. filer those they leave out or put together from parts are read from its own
                        filings (filed_lines), one filing at a time. A figure on another line or footing than usual carries a mark that says so,
                        a blank says what is missing
  operating income      as the company states it; for one that states none, in every period, profit before tax + interest expense
  EBITDA                operating income + all depreciation and amortization of the cash flow statement
  free cash flow        operating cash flow - capital expenditure; blank when the source names no capital expenditure
  debt                  borrowings, short and long term, without leases where the source tells them apart; with finance leases in
                        every period where one shown gives it only so; never taken as
                        zero because a line is missing, and blank where the source's lines contradict one another
  invested capital      debt + equity (with minority interests and redeemable stock) - cash and equivalents
  net income            the part of the company's own shareholders, before preferred dividends
  a business sold       margins and cash flow are of the business that goes on where the filing tells the two apart, as revenue is; blank where it does not
  shares                average diluted shares; for book value those outstanding at the end of the period, else on the cover of its filing
  growth                above 1,000% from next to nothing: NM, as from zero or a loss
  loans, deposits       a bank's net loans; deposits as the filing totals them (its two deposit lines can be the domestic ones)

A cell is a number, None (the source lacks a line it needs) or NM (the ratio means nothing: a denominator at or below zero).
Which ratios are shown for a bank, a REIT or any other company: ratio_rules."""

from __future__ import annotations

import datetime as dt
import itertools
import math

import composite as C

from . import earnings, filed_lines, filing_pages
from . import financials as F
from . import ratio_rules as rules
from . import ratio_valuation, statement_fx
from ..core import contract

NM = "NM"
WILD = 1000.0                       # percent: growth of a profit or a cash flow beyond it says that the year before was next to nothing
ANNUAL_COLUMNS, QUARTER_COLUMNS = 5, 8
MAX_TAX = 0.35
ARM_LEAST = 0.03                    # of revenue: costs of a finance arm beyond it, and the cost of sales is not that of all revenue
SAME = 0.05                         # two statements that give one line may differ by this much
SOLD = 0.01                         # of revenue: net income or cash flow of a business sold or spun off beyond it, and margins and growth would mix two companies
EPS_OFF = 0.10                      # reported EPS against net income / shares: beyond it the EPS is on other shares
SHARE_STEP = math.log(1.35)         # most the share count may move in a period besides a split
LONG_ONLY = "The balance sheets name no short-term debt: debt is the long-term debt they give."
NO_LTM = "The last twelve months cannot be put together from the interim statements the source has."
YAHOO_WAIT = 20.0                   # seconds for the splits, and for the second source of debt: each takes 1 to 3
ESTIMATE_WAIT = 10.0                # seconds the grid waits for the consensus once its own figures are ready
LINE = 0.02                         # two debt lines closer than this are one line given twice
DEBT_TAGS = {"whole": "LongTermDebt", "later": "LongTermDebtNoncurrent", "due": "DebtCurrent", "leased": "LongTermDebtAndCapitalLeaseObligations"}        # the filing's own lines that settle the standard ones
SPLIT = 1.2                         # smaller steps in Yahoo's list are spin-offs and stock dividends, which past figures are not restated for

# line -> the source's own fields, first one present
LINES = {
    "sec": {
        "income": {"revenue": ("total_revenue",), "gross": ("total_gross_profit",), "cogs": ("total_cost_of_revenue",), "ebit": ("total_operating_income",),
                   "pretax": ("total_pretax_income",), "tax": ("income_tax_expense",), "interest": ("total_interest_expense",), "all_income": ("net_income",),
                   "ni_kept": ("net_income_continuing",), "ni_sold": ("net_income_discontinued",), "minority": ("net_income_to_noncontrolling_interest",), "ni_common": ("net_income_to_common",), "eps": ("diluted_eps",),
                   "shares": ("weighted_ave_diluted_shares_os",), "da_income": ("depreciation_and_amortization",), "nii": ("net_interest_income",),
                   "nonint_income": ("total_noninterest_income",), "nonint_expense": ("total_noninterest_expense",), "provision": ("provision_for_credit_losses",)},
        "cash": {"ocf": ("net_cash_from_operating_activities",), "ocf_kept": ("net_cash_from_continuing_operating_activities",), "ocf_sold": ("net_cash_from_discontinued_operating_activities",), "capex_signed": ("purchase_of_plant_property_and_equipment",), "da_cash": ("depreciation_and_amortization",)},
        "balance": {"assets": ("total_assets",), "current_assets": ("total_current_assets",), "current_liabilities": ("total_current_liabilities",), "inventory": ("net_inventory",),
                    "cash": ("cash_and_equivalents",), "equity": ("total_equity",), "common_equity": ("total_common_equity",), "minority_equity": ("noncontrolling_interests",),
                    "all_equity": ("total_equity_and_noncontrolling_interests",), "redeemable": ("temporary_equity",), "long_debt": ("long_term_debt",),
                    "loans": ("net_loans_and_leases",)},
    },
    "yfinance": {
        "income": {"revenue": ("total_revenue",), "gross": ("gross_profit",), "cogs": ("cost_of_revenue",), "ebit": ("total_operating_income_as_reported", "operating_income"),
                   "pretax": ("total_pre_tax_income",), "tax": ("tax_provision",), "interest": ("interest_expense", "interest_expense_non_operating"), "ni": ("net_income",), "ni_sold": ("net_income_discontinuous_operations",),
                   "ni_common": ("net_income_attributable_to_common_shareholders",), "eps": ("diluted_earnings_per_share",), "shares": ("weighted_average_diluted_shares_outstanding",),
                   "da_income": ("reconciled_depreciation",), "operating_revenue": ("operating_revenue",), "nii": ("net_interest_income",)},
        "cash": {"ocf": ("operating_cash_flow", "cash_flow_from_continuing_operating_activities"), "ocf_sold": ("cash_from_discontinued_operating_activities",), "capex_signed": ("capital_expenditure",), "da_cash": ("depreciation_and_amortization", "depreciation_amortization_depletion")},
        "balance": {"assets": ("total_assets",), "current_assets": ("total_current_assets",), "current_liabilities": ("current_liabilities",), "inventory": ("inventories",),
                    "cash": ("cash_and_cash_equivalents",), "equity": ("total_common_equity", "common_stock_equity"), "common_equity": ("common_stock_equity",), "minority_equity": ("minority_interest",),
                    "all_equity": ("total_equity_non_controlling_interests",), "redeemable": ("preferred_securities_outside_stock_equity",), "long_debt": ("long_term_debt",),
                    "shares_end": ("ordinary_shares_number",), "loans": ("net_loan",)},
    },
}
CURRENT_DEBT = {"sec": ("short_term_debt",), "yfinance": ("current_debt",)}

# key -> (section, label, unit, how it is worked out). Units: pct, x, ccy (per share, reporting currency)
METRICS = {
    "pe": ("Valuation", "P/E", "x", "market value / net income of the common shareholders"),
    "ev_ebitda": ("Valuation", "EV / EBITDA", "x", "(market value + debt - cash and equivalents) / (operating income + all depreciation and amortization); debt without leases where the filings tell them apart"),
    "ev_sales": ("Valuation", "EV / Sales", "x", "(market value + debt - cash and equivalents) / revenue"),
    "pb": ("Valuation", "P/B", "x", "market value / common equity"),
    "ps": ("Valuation", "P/S", "x", "market value / revenue"),
    "fcf_yield": ("Valuation", "FCF yield", "pct", "(operating cash flow - capital expenditure) / market value"),
    "revenue_yoy": ("Growth", "Revenue YoY", "pct", "revenue / revenue a year earlier - 1"),
    "ebit_yoy": ("Growth", "Operating income YoY", "pct", "operating income / the same a year earlier - 1"),
    "eps_yoy": ("Growth", "Diluted EPS YoY", "pct", "diluted EPS / the same a year earlier - 1, on the same shares"),
    "ocf_yoy": ("Growth", "Operating cash flow YoY", "pct", "operating cash flow / the same a year earlier - 1"),
    "fcf_yoy": ("Growth", "Free cash flow YoY", "pct", "free cash flow / the same a year earlier - 1"),
    "nii_yoy": ("Growth", "Net interest income YoY", "pct", "net interest income / the same a year earlier - 1"),
    "gross_margin": ("Profitability", "Gross margin", "pct", "gross profit / revenue"),
    "ebitda_margin": ("Profitability", "EBITDA margin", "pct", "(operating income + depreciation and amortization) / revenue"),
    "operating_margin": ("Profitability", "Operating margin", "pct", "operating income / revenue"),
    "net_margin": ("Profitability", "Net margin", "pct", "net income of the company's shareholders / revenue; without that of a business sold, which revenue leaves out"),
    "fcf_margin": ("Profitability", "FCF margin", "pct", "(operating cash flow - capital expenditure) / revenue"),
    "efficiency": ("Profitability", "Efficiency ratio", "pct", "noninterest expense / (net interest income + noninterest income); lower is better"),
    "roic": ("Capital efficiency", "ROIC", "pct", "operating income of twelve months x (1 - tax rate, 0 to 35%) / average of debt + all equity (minority interests too) - cash"),
    "roe": ("Capital efficiency", "ROE", "pct", "net income of the company's shareholders, twelve months / their average equity"),
    "roa": ("Capital efficiency", "ROA", "pct", "net income of the company's shareholders, twelve months / average assets"),
    "asset_turnover": ("Capital efficiency", "Asset turnover", "x", "revenue of twelve months / average assets"),
    "inventory_turnover": ("Capital efficiency", "Inventory turnover", "x", "cost of revenue of twelve months / average inventory"),
    "net_debt_ebitda": ("Financial health", "Net debt / EBITDA", "x", "(debt - cash and equivalents) / EBITDA of twelve months; below 0: more cash than debt"),
    "debt_equity": ("Financial health", "Debt / equity", "x", "debt / equity of the company's shareholders; debt without leases where the source tells them apart"),
    "interest_coverage": ("Financial health", "Interest coverage", "x", "operating income / interest expense, twelve months"),
    "current_ratio": ("Financial health", "Current ratio", "x", "current assets / current liabilities"),
    "quick_ratio": ("Financial health", "Quick ratio", "x", "(current assets - inventory) / current liabilities"),
    "equity_assets": ("Financial health", "Equity / assets", "pct", "equity of the company's shareholders / total assets"),
    "loans_deposits": ("Financial health", "Loans / deposits", "pct", "net loans / total deposits"),
    "provision_loans": ("Financial health", "Provision / average loans", "pct", "provision for credit losses of twelve months / average net loans; below 0: a release"),
    "eps": ("Cash flow and per share", "Diluted EPS", "ccy", "net income for each diluted share as filed, on the shares of the latest period; the last twelve months add up four quarters, and a fourth quarter, which no filing states, is its net income / its shares"),
    "fcf_share": ("Cash flow and per share", "FCF / share", "ccy", "free cash flow / average diluted shares, on the shares of the latest period"),
    "book_share": ("Cash flow and per share", "Book value / share", "ccy", "common equity / shares outstanding at the end of the period, not the diluted average"),
    "capex_revenue": ("Cash flow and per share", "CapEx / revenue", "pct", "capital expenditure / revenue"),
}


# ---------------------------------------------------------------- arithmetic
def ratio(a, b, scale=1.0):
    """a / b x scale; None when either is missing, NM when b is zero or negative."""
    if a is None or b is None:
        return None
    return NM if b <= 0 else C.num(a / b * scale)


def growth(now, before, wild=None):
    """Percent change; NM from zero or a loss, and beyond `wild` percent (from next to nothing)."""
    r = ratio(now, before, 100.0)
    return r if r is None or r == NM else NM if wild and abs(r - 100.0) > wild else r - 100.0


def add(*v):
    return None if any(x is None for x in v) else sum(v)


def mean(a, b):
    return None if a is None or b is None else (a + b) / 2


def capital(bal, bal0):
    """Average invested capital; nil where it is next to nothing beside the assets, as customers' advances leave it (GE Vernova): a return on that says nothing."""
    v, assets = mean(bal.get("invested"), bal0.get("invested")), mean(bal.get("assets"), bal0.get("assets"))
    return 0.0 if v is not None and assets and 0 < v < 0.01 * assets else v


def thin(bal, bal0):
    """Average equity; nil where it is next to nothing beside the assets (AbbVie 2025: 27 of 135,000 million, a return of 15,367%)."""
    if any(b.get("equity") is not None and b["equity"] <= 0 for b in (bal, bal0)):
        return 0.0
    v, assets = mean(bal.get("equity"), bal0.get("equity")), mean(bal.get("assets"), bal0.get("assets"))
    return 0.0 if v is not None and assets and 0 < v < 0.01 * assets else v


def tax_rate(tax, pretax):
    """Tax expense / pre-tax income between 0 and 35%; 0 in a year without a profit. None when either is missing."""
    if tax is None or pretax is None:
        return None
    return min(max(tax / pretax, 0.0), MAX_TAX) if pretax > 0 else 0.0


# ---------------------------------------------------------------- why a cell is blank or NM, and what is to be known of one that is not
# metric -> what it is worked out from: (of the column: now, before, year, bal, bal0, per, per0; the line)
NEEDS = {"revenue_yoy": ("now.revenue", "before.revenue"), "ebit_yoy": ("now.ebit", "before.ebit"), "eps_yoy": ("per.eps", "per0.eps"), "ocf_yoy": ("now.ocf", "before.ocf"), "fcf_yoy": ("now.ocf", "now.capex", "before.ocf", "before.capex"),
         "nii_yoy": ("now.nii", "before.nii"), "gross_margin": ("now.gross",), "ebitda_margin": ("now.ebit", "now.da"), "operating_margin": ("now.ebit",), "net_margin": ("now.ni",), "fcf_margin": ("now.ocf", "now.capex"),
         "efficiency": ("now.nonint_expense", "now.nii", "now.nonint_income"), "roic": ("year.ebit", "year.tax_rate", "bal.debt", "bal0.debt", "bal.all_equity", "bal0.all_equity", "bal.cash", "bal0.cash"),
         "roe": ("year.ni", "bal.equity", "bal0.equity"), "roa": ("year.ni", "bal.assets", "bal0.assets"), "asset_turnover": ("year.revenue", "bal.assets", "bal0.assets"), "inventory_turnover": ("year.cogs", "bal.inventory", "bal0.inventory"),
         "net_debt_ebitda": ("bal.debt", "bal.cash", "year.ebit", "year.da"), "debt_equity": ("bal.debt", "bal.equity"), "interest_coverage": ("year.ebit", "year.interest"), "current_ratio": ("bal.current_assets", "bal.current_liabilities"),
         "quick_ratio": ("bal.current_assets", "bal.inventory", "bal.current_liabilities"), "equity_assets": ("bal.equity", "bal.assets"), "loans_deposits": ("bal.loans", "bal.deposits"),
         "provision_loans": ("year.provision", "bal.loans", "bal0.loans"), "eps": ("per.eps",), "fcf_share": ("now.ocf", "now.capex", "per.shares"), "book_share": ("bal.common_equity", "bal.shares_end"), "capex_revenue": ("now.capex",)}
WORDS = {"ebit": "operating income", "da": "all depreciation and amortization", "ocf": "operating cash flow", "capex": "capital expenditure", "ni": "net income of the shareholders", "gross": "gross profit or cost of revenue", "cogs": "cost of revenue",
         "interest": "interest expense", "tax_rate": "income tax", "eps": "diluted EPS on the shares of today", "shares": "a diluted share count on the shares of today", "nii": "net interest income", "nonint_expense": "noninterest expense",
         "nonint_income": "noninterest income", "provision": "a provision for credit losses", "all_equity": "equity", "common_equity": "common equity", "current_assets": "current assets", "current_liabilities": "current liabilities",
         "shares_end": "one count of the shares outstanding that day, for all classes together"}
RETURNS = ("roic", "roe", "roa", "asset_turnover", "inventory_turnover", "provision_loans")
MEANS_NOTHING = {"pe": "No profit over the twelve months.", "ev_ebitda": "EBITDA was zero or negative, or there was more net cash than market value.", "ev_sales": "More net cash than market value.", "pb": "Equity was zero or negative.",
                 "net_debt_ebitda": "EBITDA was zero or negative.", "debt_equity": "Equity was zero or negative.", "roe": "Average equity was zero, negative or next to nothing.", "roic": "Average invested capital was zero, negative or next to nothing.",
                 "interest_coverage": "No interest expense.", "inventory_turnover": "No inventory."}
KEPT = "The business that goes on only: the filing tells the cash flow of the one sold apart, which revenue leaves out too."
COSTS = "Cost of revenue without depreciation and amortization, which the company states apart."
PART_COST = {"production": "The cost of sales on the income statement is that of goods bought for resale alone: the costs of production stand on other lines.",
             "finance": "The cost of sales on the income statement leaves out the costs of the finance arm, whose revenue is in the total."}
ARM = "Cost of sales without the interest and running costs of the finance arm, a small line of their own."
ODD_DA = "Yahoo Finance's depreciation of these quarters does not go with that of the fiscal year: only a part of it, or more than one quarter's."
KEPT_NI = "Net income without that of a business sold, which revenue leaves out too."
PAIR = "Both years as the later filing gives them, stated again after a business was sold or spun off: the year before is not the figure shown in its own column."
NO_YEAR = "The filings do not make up twelve months to this day, as in the first quarters after a change of the fiscal year."
FIRST = "Both years as the filing of then gave them, with a business sold or spun off since: later filings state this period again, and not the year before."


def why_blank(metric, c):
    """In plain words, why this ratio of a column (columns(), with "per" and "per0") has no figure."""
    if c.get("no_year"):
        return NO_YEAR
    of = {k: c.get(k) or {} for k in ("now", "before", "year", "bal", "bal0", "per", "per0")}
    lack = [n.split(".") for n in NEEDS[metric] if of[n.split(".")[0]].get(n.split(".")[1]) is None]
    if any(k in ("before", "per0") for k, _ in lack) and not (c.get("ago") and of["before"]):
        return "The source has no figures for the period a year before."
    if any(k == "bal0" for k, _ in lack) and not of["bal0"]:
        return "It needs the average of two balance sheets, and the source has none of a year before."
    if any(k == "year" for k, _ in lack) and not of["year"] and of["now"]:
        return NO_YEAR
    for k, n in lack:
        if n == "debt" and of[k].get("no_debt"):
            return f"Debt left open{' a year before' if k == 'bal0' else ''}: {of[k]['no_debt']}."
        if n in ("da", "ocf") and k != "before" and (of[k].get("ni_gone") or of[k].get("ni_sold")) and not of[k].get("cash_clean"):
            return "The cash flow statement still has a business sold, and does not tell it apart."
        if n in ("gross", "cogs") and of[k].get("cost_part"):
            return PART_COST[of[k]["cost_part"]]
        if n == "da" and of[k].get("da_odd"):
            return ODD_DA
        if n == "ni":
            return "The filing gives net income with the part of minority interests, and does not tell the two apart."
    if "bal.inventory" in NEEDS[metric] and of["bal"].get("no_stock"):
        return "No filing of the company names an inventory."
    names = sorted({(WORDS.get(n, n), k in ("before", "bal0", "per0")) for k, n in lack}, key=lambda x: x[1])
    return "The statements do not give, or leave open: " + ", ".join(n + (" a year before" if ago else "") for n, ago in names if not ago or (n, False) not in names) + "." if names else "The statements have no figures for this period."


def marked(c, basis):
    """{ratio: what is to be known of it} of a column: figures on another line or footing than the usual one. basis: Statements.ebit."""
    now, bal = c["now"], c["bal"]
    kept = now.get("cash_clean") and abs(now.get("ocf_sold") or 0.0) > filed_lines.SOLD * abs(now.get("revenue") or 0.0)
    out = {}
    for text, on, names in ((ratio_valuation.LEASED, bal.get("leased"), ("roic", "net_debt_ebitda", "debt_equity")), (ratio_valuation.EBIT.get(basis), basis in ratio_valuation.EBIT, ("ebit_yoy", "ebitda_margin", "operating_margin", "roic", "net_debt_ebitda", "interest_coverage")),
                            (KEPT, kept, ("ocf_yoy", "fcf_yoy", "fcf_margin", "fcf_share", "capex_revenue")), (WITH, c.get("whole_cash"), ("fcf_share",)), (KEPT_NI, now.get("ni_clean") and now.get("ni_gone"), ("net_margin",)),
                            (COSTS, now.get("cost_filed"), ("gross_margin", "inventory_turnover")), (ARM, now.get("arm"), ("gross_margin",)),
                            ("Over interest expense after interest earned: the company's quarterly reports give no other.", (c.get("year") or {}).get("interest_net"), ("interest_coverage",)),
                            (f"Shares as counted on {bal.get('shares_day')}, on the cover of the filing.", bal.get("shares_day") not in (None, c["end"]), ("book_share",)),
                            ("No filing of the company names an inventory.", bal.get("no_stock"), ("quick_ratio",))):
        for k in names if on else ():
            out[k] = f"{out[k]} {text}" if k in out else text
    return out


# ---------------------------------------------------------------- one source's rows -> the lines above
def _pick(row, names):
    return next((v for n in names if (v := C.num((row or {}).get(n))) is not None), None)


def flows(provider, income, cash, filed=None):
    """The flow lines of one period from its income statement and cash flow rows. filed: lines read out of the filings themselves for the period (filed_lines),
    which stand in for those of the source: {"ni", "ebit", "da", "interest", "capex", "ocf", "ocf_whole", "ni_kept", "ni_sold", "told", "names_sale"}; a None for ebit or da says that the filings do not give it."""
    f = {k: _pick(income, n) for k, n in LINES[provider]["income"].items()} | {k: _pick(cash, n) for k, n in LINES[provider]["cash"].items()}
    if provider == "yfinance" and f["revenue"] is None:         # its operating revenue can leave other revenue out
        f["revenue"] = add(f["gross"], f["cogs"]) if f["gross"] is not None and f["cogs"] is not None else f["operating_revenue"]
    if provider == "sec":           # the filing's bottom line is with minority interests; ni_minority_unknown is settled with the balance
        f["ni"] = None if f["all_income"] is None else f["all_income"] - (f["minority"] or 0.0)
        f["ni_minority_unknown"] = f["minority"] is None
        if f["ni_common"] is not None and f["ni"] is not None and abs(f["ni_common"]) < 1e3 < 1e-3 * abs(f["ni"]):
            f["ni_common"] = None   # an amount per share on the line of the total
        # the discontinued line can come from a later filing than the total, which is then all continuing. The gap between the two can be the minority's part too
        if f["ni_sold"] and (None in (f["all_income"], f["ni_kept"]) or f["all_income"] == f["ni_kept"]):
            f["ni_sold"] = None
        if f["ocf_sold"] is not None:
            f["ocf_sold"] = add(f["ocf"], None if f["ocf_kept"] is None else -f["ocf_kept"])
    filed = filed or {}
    if f["cogs"] is not None and f["cogs"] <= 0:
        f["cogs"] = f["gross"] = None       # what rounding leaves of a line that is not there (General Motors 2022: -1)
    if f["cogs"] is not None or f["gross"] is not None:
        kind, part = filed.get("part_cost") or (None, 0.0)
        if kind == "production":
            f["cogs"] = f["gross"] = None
        elif kind == "finance" and part > ARM_LEAST:     # against the inventory the cost of sales is the right one
            f["gross"] = None
        f["cost_part"], f["arm"] = kind if f["gross"] is None else None, kind == "finance" and f["gross"] is not None
        f["cost_filed"] = kind == "apart"
    f |= {k: filed[k] for k in ("ebit",) if k in filed}
    if filed.get("cost") is not None:
        f["cogs"], f["gross"], f["cost_filed"] = filed["cost"], add(f["revenue"], -filed["cost"]), True
    if (filed.get("interest") or 0) > 0:        # one line in every period, where a filing gives several
        f["interest"], f["interest_net"] = filed["interest"], filed.get("interest_net")
    if filed.get("capex") is not None:          # of the same filings as the cash flow it comes off
        f["capex_signed"] = -filed["capex"]
    if filed.get("ocf") is not None and filed.get("ocf_whole") is not None:     # without the business sold where the filing tells it apart
        f["ocf"], f["ocf_sold"] = filed["ocf"], filed["ocf_whole"] - filed["ocf"] or None
    if filed.get("ni") is not None and (f.get("ni") is None or f.get("ni_minority_unknown") or filed_lines.same(filed["ni"], f["all_income"], 1e-6)):
        f["ni"], f["ni_parent"] = filed["ni"], True         # the filing's line for the shareholders' part. That of the source can have the minority's out already (Wells Fargo 2024: 19,722 and not 19,479)
    elif filed.get("unread") and f.get("minority") and not filed_lines.same(f["ni"], f["ni_common"], 1e-3):
        f["ni"] = None              # whether it has cannot be told
    if f["eps"] is None and filed.get("eps_kept") and not f.get("ni_sold") and not filed.get("ni_sold"):       # nothing was sold: that of the business that goes on is all (Halliburton gives no other)
        whole, n = f["ni_common"] if f["ni_common"] is not None else f["ni"], f["shares"]
        if whole and n and n > 1e5:         # its annual reports of 2022 to 2024 give it a million times too large: 2,830,000 for 2.83
            f["eps"] = next((e for k in (1.0, *([1e-6] if abs(filed["eps_kept"]) > 1e4 else [])) if abs((e := filed["eps_kept"] * k) - whole / n) <= max(0.03, 0.02 * abs(e))), None)
    if filed.get("told"):           # the filings with this revenue say whether a business sold stands beside it; the source's line can be a later filing's
        f["ni_sold"] = filed.get("ni_sold") or None
        f["ocf_sold"] = f["ocf_sold"] if filed.get("names_sale") else None
    # is a business that revenue leaves out in net income, and in the cash flow? Cash flows that do not tell the two apart have what net income has
    least = filed_lines.SOLD if filed.get("told") else SOLD         # the filing itself names the business: its cash flows can be a larger part than its profit
    f["ni_gone"] = bool(f["revenue"] and f["ni_sold"]) and abs(f["ni_sold"]) > least * abs(f["revenue"])
    f["cash_gone"] = f["ni_gone"] if f["ocf_sold"] is None else bool(f["revenue"]) and abs(f["ocf_sold"]) > least * abs(f["revenue"])
    # the filing with this revenue names the business sold: its own lines leave it out
    f["ni_clean"] = bool(f["ni_gone"] or f["ni_sold"] is None) and bool(filed.get("names_sale")) and filed.get("ni_kept") is not None
    f["cash_clean"] = bool(filed.get("names_sale")) and filed.get("ocf") is not None
    f["da_clean"] = bool(filed.get("names_sale")) and filed.get("da") is not None
    f["ni_margin"] = filed["ni_kept"] if f["ni_clean"] else f["ni"]
    a, b = f["da_income"], f["da_cash"]
    f["da"] = b if a is None else a if b is None else b if abs(a - b) <= SAME * max(abs(a), abs(b)) else None      # they disagree: neither
    if f["cash_gone"] and f["ocf_sold"] is None:
        f["da"] = None              # depreciation comes from the same cash flows
    if "da" in filed:
        f["da"] = filed["da"]
    f["ebitda"] = add(f["ebit"], f["da"])
    f["capex"] = -f["capex_signed"] if f["capex_signed"] is not None and f["capex_signed"] <= 0 else None           # an outflow is negative in both sources
    f["fcf"] = None if f["capex"] is None or f["ocf"] is None else f["ocf"] - f["capex"]
    t = tax_rate(f["tax"], f["pretax"])
    f["tax_rate"], f["nopat"] = t, None if t is None or f["ebit"] is None else f["ebit"] * (1 - t)
    ni, sh = f["ni_common"] if f["ni_common"] is not None else f["ni"], f["shares"]
    basic = C.num((income or {}).get("weighted_ave_basic_shares_os"))
    if sh is None and basic and f["eps"] is not None and f["eps"] == C.num((income or {}).get("basic_eps")):
        sh = basic                  # nothing dilutes: Exxon gives one count
    if f["eps"] and ni and sh:      # a count filed without its scale, in millions
        sh = f["shares"] = next((sh * k for k in (1.0, 1e3, 1e6, 1e-3, 1e-6) if abs(f["eps"] - ni / (sh * k)) <= 0.05 * abs(f["eps"])), f["shares"])
    if None not in (f["eps"], f["ni"], ni, sh) and f["ni_sold"] and abs(f["ni"] - ni - f["ni_sold"]) < 0.02 * abs(f["ni"]) < min(abs(f["ni_sold"]), abs(f["eps"] * sh - ni)) and abs(f["eps"] * sh - f["ni"]) < 0.02 * abs(f["ni"]):
        ni = f["ni_common"] = f["ni"]           # the source's line for the common shareholders leaves out a business sold; the EPS filed has it (Stanley Black & Decker)
    if f["eps"] is not None and ni is not None and sh and abs(f["eps"] - ni / sh) > max(0.03, EPS_OFF * abs(f["eps"])):
        f["eps"] = None             # an EPS worked out across a split, or on another share class
    return f


def current_debt_lines(provider, rows):
    """The current-debt lines this source has ever named for the company with an amount."""
    return {n for r in rows for n in CURRENT_DEBT[provider] if C.num(r.get(n))}


def sec_debt(long, part, short, named, whole=None, later=None, due=None, leased=None, leases=False):
    """The debt of one day from a U.S. filing, or None where it cannot be told.
    long, part, short: the standard long-term, current-portion and short-term lines. They are not to be added blindly: the
    long-term line can already be the total, one amount can fill both current lines, and the short-term one can hold the
    current portion. whole (long-term debt with the part due within a year), later (without it) and due (all debt due within
    a year) are the filing's own lines; short is taken as nil only when no day names it (named). leased: the line that may hold
    leases; leases: on some day it is seen to (holds_leases), so a day without the total cannot be set beside the others."""
    def same(a, b):
        return a is not None and b is not None and abs(a - b) <= LINE * max(abs(a), abs(b))
    if long is None:
        return None
    if short and same(short, part):
        short = 0.0
    if same(long, whole) and same(long, later) and abs(long - whole) >= abs(long - later) and part and due is None:
        return None                                             # the total and the part after a year are one figure, yet something is due
    total = same(long, whole) and (later is None or abs(long - whole) < abs(long - later))      # the long-term line is the total
    if total or (whole is not None and (leases or not same(long, later)) and part is not None and whole < (long + part) * (1 - LINE) and whole > (long + part) * 0.75):     # or the lines hold leases
        other = short if short is not None else None if named else 0.0
        if short and same(short, due):                          # which holds the part counted already
            other = None if part is None else max(0.0, short - part)
        return add(whole, other)
    if leases and whole is None and (same(long, leased) or not same(long, later)):
        return None
    if due is not None:
        lines = [v for v in (short, part) if v is not None]
        if sum(lines) and (due < max(lines) * (1 - LINE) or (short is not None and due > sum(lines) * 1.2)):
            return None                                         # they contradict one another
        return long + due
    if part is None:
        part = whole - long if whole is not None and whole >= long else None
    return add(long, part, short if short is not None else None if named else 0.0)


def holds_leases(rows, tags):
    """Do this company's debt lines hold leases that its own total of long-term debt leaves out, on any day that gives both?"""
    def more(end):
        lines = add(tags["leased"].get(end), C.num(rows.get(end, {}).get("current_portion_of_long_term_debt")))
        return lines is not None and lines * (1 - LINE) > tags["whole"][end]
    return any(more(e) for e in tags["whole"])


def balances(provider, row, named, tags=None, standard=None):
    """The balance lines of one day. named: current_debt_lines of the whole history: a line named on other days and
    missing on this one leaves the debt unknown. tags: the filing's own lines of that day (sec_debt), None when they did
    not answer. Yahoo's debt that names no current part at all is flagged ("long_only")."""
    b = {k: _pick(row, n) for k, n in LINES[provider]["balance"].items()}
    b["debt"], b["long_only"] = None, False
    if provider == "sec":
        if tags is not None and standard != "IFRS":             # the standard debt lines of IFRS filings mix totals, leases and other years
            b["debt"] = sec_debt(b["long_debt"], *(C.num((row or {}).get(n)) for n in ("current_portion_of_long_term_debt", "short_term_debt")), named, **tags)
    else:
        part, total, leases = (C.num((row or {}).get(k)) for k in ("current_debt", "total_debt", "capital_lease_obligations"))
        if leases is not None and leases < 0:
            leases = None
        if b["long_debt"] is not None and (part is not None or not named):
            b["debt"], b["long_only"] = b["long_debt"] + (part or 0.0), part is None
        elif total is not None and total - (leases or 0.0) >= max(part or 0.0, b["long_debt"] or 0.0):
            b["debt"] = total - (leases or 0.0)                 # Yahoo's own total says what the missing part is
        if b["debt"] is None and any(x is not None for x in (b["long_debt"], part, total)):
            b["no_debt"] = "the balance sheet does not give a consistent total of short- and long-term debt"
    if b["all_equity"] is None:
        b["all_equity"] = None if b["equity"] is None else b["equity"] + (b["minority_equity"] or 0.0)
    return _capital(b)


def _capital(b):
    """The balance lines of a day with what follows from its debt."""
    b["invested"] = None if None in (b["debt"], b["all_equity"], b["cash"]) else b["debt"] + b["all_equity"] + (b["redeemable"] or 0.0) - b["cash"]
    b["net_debt"] = None if None in (b["debt"], b["cash"]) else b["debt"] - b["cash"]
    return b


# ---------------------------------------------------------------- periods
def _gap(a, b):
    return (F._d(a) - F._d(b)).days


def year_ago(end, ends):
    """The day in `ends` that lies a year before `end` (52 or 53 weeks count), or None."""
    near = [e for e in ends if F.YEAR_AGO[0] <= _gap(end, e) <= F.YEAR_AGO[1]]
    return min(near, key=lambda e: abs(_gap(end, e) - 365)) if near else None


def _without_odd(annual, interim):
    """Yahoo's interim rows without the depreciation of quarters that does not go with that of the fiscal year: less than half a quarter's part of it, or more than twice. Alibaba's quarters
    give the amortization of the income statement alone (4,767 over four, 47,118 in the year); Novo Nordisk's last of 2025 is the year without write-downs less nine months with them: -1,754."""
    names = {s: LINES["yfinance"][s][k] for s, k in (("income", "da_income"), ("cash", "da_cash"))}
    years = {r["period_ending"]: v for s, of in names.items() for r in annual[s] if (v := _pick(r, of))}
    odd = set()
    for s, of in names.items():
        for p in F._periods(interim[s]):
            v, end = _pick(p.row, of), p.end.isoformat()
            whole = years.get(min(years, key=lambda e: (abs(_gap(e, end) - 180), e), default=None))
            if v is not None and whole and F._is_quarter(p) and not whole / 8 <= v <= whole / 2:
                odd.add(end)
    return interim | {s: [r | dict.fromkeys(of) if r["period_ending"] in odd else r for r in interim[s]] for s, of in names.items()}, bool(odd)


class Statements:
    """One company's rows by statement and by the day a period ends."""

    def __init__(self, got):
        self.provider, self.standard, self.annual, self.interim = got["provider"], got["standard"], got["annual"], got["interim"]
        self.odd = False            # was depreciation of a quarter taken out?
        if self.provider == "yfinance":
            self.interim, self.odd = _without_odd(self.annual, self.interim)
        self.years = [r["period_ending"] for r in self.annual["income"]]
        self.pool = {r["period_ending"]: r for r in [*self.interim["balance"], *self.annual["balance"]]}
        recent = {r["period_ending"] for r in self.interim["balance"][:F.SEC_INTERIM_LIMIT]} | {r["period_ending"] for r in self.annual["balance"]}
        self.recent = {e: r for e, r in self.pool.items() if e in recent}       # what a line dropped long ago says is not held against today's balances
        self.named = current_debt_lines(self.provider, self.recent.values())
        self.ends = sorted({r["period_ending"] for rows in (self.annual, self.interim) for s in ("income", "cash") for r in rows[s]})
        self.debt_tags = {}         # {key of DEBT_TAGS: {day: value}}, see sec_debt; None when they did not answer
        self.leases = False
        self.filed = None           # filed_lines.Filed: the filings' own lines; None for another source or when they did not answer
        self.unread = False         # did the SEC not answer when asked for them?
        self.splits = None          # [(day, ratio)], for the share counts of the filings
        self.ebit = "operating_income"      # or "ebit": see use_filings
        self.borrows = True         # does debt describe the company? Not a bank's
        self.kind = "general"
        self.cross_debt = {}        # {period_ending: (ex_lease, with_lease)} from second source (block-only)
        self.with_leases = False    # does its debt hold finance leases? One footing for every day
        self.deposits = {}          # {day: total deposits as the filing states them}, asked for only for a bank
        self.quarters = {s: {p.end.isoformat(): p.row for p in F._periods(self.interim[s]) if F._is_quarter(p)} for s in ("income", "cash")}

    def counts(self, filed=None, splits=()):
        """[(end, diluted share count)] of the quarters and years, as the source has them: it may state those of before a split again. So also the shares outstanding by the
        filings (filed_lines.Filed) of around a spin-off in the list of splits, as counted that day."""
        names = LINES[self.provider]["income"]["shares"]
        rows = {r["period_ending"]: _pick(r, names) for r in self.annual["income"]} | {e: _pick(r, names) for e, r in self.quarters["income"].items() if e not in self.years}
        odd = ratio_valuation.spun_off(splits) if filed and splits else ()
        return sorted([*rows.items(), *((e, filed.shares(e)[0]) for e in filed.own if any(abs(_gap(e, d)) < 200 for d in odd))] if odd else rows.items(), key=lambda x: x[0])

    def use_filings(self, filed, splits=None, borrows=True, kind="general", cross_debt=None):
        """Take the lines the standard statements leave out from the filings, and the profit that stands for operating income (filed_lines.Filed.basis): one for every period."""
        self.filed, self.splits, self.borrows, self.kind = filed, splits, borrows, kind
        self.cross_debt = cross_debt or {}
        if filed is None:
            return
        self.ebit = filed.basis()
        shown = [*self.years[:ANNUAL_COLUMNS + 1], *sorted(self.quarters["income"], reverse=True)[:QUARTER_COLUMNS + 4]]
        if borrows and filed.cik:
            filings = [filed.own[e] for e in dict.fromkeys(shown) if e in filed.own]
            if filings:
                filed._ahead("balance", filings)
        self.with_leases = borrows and any(filed.debt(e)[1] for e in shown if e in filed.own)

    def _own(self, f, end, quarter):
        """The lines of a period from the filings that give the same revenue for it: what flows() takes in place of the source's. {} without filings."""
        if self.filed is None or f.get("revenue") is None:
            return {"da": None, "unread": True} if self.unread else {}         # the source's own line can be a part of it (AMD 2022: 439 of 4,174)
        get = (lambda name: self.filed.period(name, end, f["revenue"], True)) if quarter else (lambda name: self.filed.year(name, end, f["revenue"]))
        out = {k: get(k) for k in ("ni", "da", "interest", "capex", "ocf", "ocf_whole", "ni_kept")}
        out["told"], out["names_sale"] = self.filed.sale(end, f["revenue"], quarter, not quarter)
        out["ni_sold"] = None if None in (out["ni"], out["ni_kept"]) else out["ni"] - out["ni_kept"]
        out["interest_net"] = self.filed.interest_line()[2]
        stated = get(self.ebit)
        if self.ebit != "operating_income" or f.get("ebit") is None:
            out["ebit"] = stated
        if f.get("gross") is None and f.get("cogs") is None:
            out["cost"] = get("cost")
        else:
            out["part_cost"] = self.filed.part_cost()
        if f.get("eps") is None:
            out["eps_kept"] = self.filed.eps_kept(end, f["revenue"], quarter)
        return out

    def _flows(self, income, cash, end, quarter):
        f = flows(self.provider, income, cash)
        if self.filed is not None and f.get("revenue"):
            whole = self.filed.all_revenue(end, quarter, f["revenue"])
            if whole != f["revenue"]:
                income = income | {LINES[self.provider]["income"]["revenue"][0]: whole}
                f = flows(self.provider, income, cash)
        f["da_odd"] = self.odd and f["da"] is None
        own = self._own(f, end, quarter)
        return self._settle(flows(self.provider, income, cash, own) if own else f, end)

    def _whole_year(self, statement, row):
        """Does this fiscal-year row cover twelve months? A change of year end leaves a shorter one."""
        begin, end = row.get("period_beginning"), row["period_ending"]
        if begin:
            return F.YEAR_AGO[0] <= _gap(end, begin) + 1 <= F.YEAR_AGO[1]
        before = max((r["period_ending"] for r in self.annual[statement] if r["period_ending"] < end), default=None)
        return before is None or _gap(end, before) >= F.YEAR_AGO[0]

    def _twelve(self, statement, end):
        row = next((r for r in self.annual[statement] if r["period_ending"] == end), None)
        if row is not None:
            return row if self._whole_year(statement, row) else None
        base = next((r for r in self.annual[statement] if r["period_ending"] < end), None)
        if base and not self._whole_year(statement, base):
            return None             # a short year after a change of year end is no base for twelve months
        lapping = {e for e in self.quarters[statement] if 0 <= _gap(end, e) < 300} - {*ratio_valuation.twelve_months(self.quarters[statement], end)}
        got = F.ltm(base, [r for r in self.interim[statement] if r["period_ending"] <= end and r["period_ending"] not in lapping])[0] if base else None
        return got if got and got["period_ending"] == end else None

    def year(self, end):
        """The flows of the twelve months to `end`: the fiscal year, or quarters and half years that cover them; {} without."""
        income, cash = (self._twelve(s, end) if end else None for s in ("income", "cash"))
        return self._flows(income, cash, end, False) if income else {}

    def quarter(self, end):
        income, cash = (self.quarters[s].get(end) for s in ("income", "cash"))
        return self._flows(income, cash, end, True) if income else {}

    def _settle(self, f, end):
        """Net income that may still hold the minority's part is left blank: the filing names minority interests in the
        balance sheet and none in the income statement."""
        if f.get("ni_minority_unknown") and not f.get("ni_parent") and C.num(self.pool.get(end, {}).get("noncontrolling_interests")):
            f["ni"] = None
        return f

    def _filed_last(self):
        """The day of the latest report: figures per share are on the shares of then, EPS as filed among them. A split since is said in a note (split_since)."""
        return max(r.filed for r in self.filed.own.values())

    def split_since(self):
        """[(day, ratio)] of the splits after the latest report."""
        return [(d, r) for d, r in self.splits or [] if self.filed and self.filed.own and d > self._filed_last() and max(r, 1 / r) >= SPLIT]

    def _cross_block(self, end, debt):
        """Second-source cross-check (block only, never supply or clear). Returns plain-English reason if a second
        source of the same currency and period contradicts the filing's debt figure materially, else None."""
        if debt is None or not self.cross_debt:
            return None
        match = min((e for e in self.cross_debt if abs(_gap(end, e)) <= 10), key=lambda e: abs(_gap(end, e)), default=None)
        if match is None:
            return None
        y_ex, y_all = self.cross_debt[match]
        row = self.pool.get(end) or {}
        scale_ref = C.num(row.get("total_liabilities")) or C.num(row.get("total_assets"))
        floor = max(5e6, 0.01 * scale_ref) if scale_ref and scale_ref > 0 else 5e6
        if y_ex is not None and y_ex > debt * 1.10 and (y_ex - debt) > floor:
            return "a second source (Yahoo Finance) reports materially higher debt for the same period"
        if self.kind != "mortgage_reit" and y_all is not None and debt > y_all * 1.15 and (debt - y_all) > floor:
            return "a second source (Yahoo Finance) reports materially lower debt for the same period"
        return None

    def balance(self, end):
        if end not in self.pool:
            return {}
        tags = None if self.debt_tags is None else {k: days.get(end) for k, days in self.debt_tags.items()} | {"leases": self.leases}
        b = balances(self.provider, self.pool[end], self.named, tags, self.standard) | {"deposits": self.deposits.get(end)}
        if self.filed is None:
            if self.unread and self.borrows:
                b["debt"], b["leased"], b["no_debt"] = None, False, "SEC EDGAR filed figures did not answer"
                return _capital(b)
            return b
        if self.borrows:
            b["debt"], b["leased"], b["no_debt"] = self.filed.debt(end)
            if b["debt"] is not None:
                if block := self._cross_block(end, b["debt"]):
                    b["debt"], b["leased"], b["no_debt"] = None, False, block
            if self.with_leases and b["debt"] is not None and not b["leased"]:      # other days have it with them only
                if (held := self.filed.leases(end)) is not None:
                    b["debt"], b["leased"] = b["debt"] + held, True
                else:
                    b["debt"], b["leased"], b["no_debt"] = None, False, "other periods include finance leases, and this filing does not state its finance leases"
        else:
            b["debt"], b["leased"], b["no_debt"] = None, False, None
        if b["loans"] is None and self.deposits:
            b["loans"] = self.filed.loans(end)
        b["cash"] = b["cash"] if b["cash"] is not None else self.filed.cash(end)
        own = self.filed.own.get(end)
        for k, tags in (("current_assets", ("AssetsCurrent",)), ("current_liabilities", ("LiabilitiesCurrent",))):
            b[k] = b[k] if b[k] is not None or own is None else own.stock(end, *tags)
        if b["inventory"] is None and b["current_assets"] is not None and self.filed.stock:
            b["inventory"] = self.filed.goods(end)
        n, day = self.filed.shares(end)
        after = None if day is None or self.splits is None else math.prod(r for d, r in self.splits if r > 0 and max(r, 1 / r) >= SPLIT and self._filed_last() >= d > max(day, self.filed.own[end].filed if day == end else day))
        b["shares_end"], b["shares_day"] = None if after is None else n * after, day
        if b["inventory"] is None and not self.filed.stock and b["current_assets"] is not None:
            b["inventory"], b["no_stock"] = 0.0, True       # no filing of the company names any
        return _capital(b)


def share_splits(splits, periods):
    """Yahoo's list with the share splits alone. A spin-off stands in it as the ratio that takes the business out of older closes, whatever its size (FedEx 1.241, DuPont 2.39), and
    one on the day of a split as the product of the two (Honeywell 0.9535: one share for two, and a business of nearly half its value). What became of the shares is read from
    the counts: [(end, share count)], those of before perhaps stated again. None stays None."""
    odd = set(ratio_valuation.spun_off(splits))
    out = []
    for d, r in splits or []:
        if d in odd:
            told = sorted((e, n) for e, n in periods if n)
            late = sorted({e for e, _ in told if e < d})[-4:]
            before, after = [n for e, n in told if e in late], [n for e, n in told if e == min((x for x, _ in told if x >= d), default=None)]
            ways = [f for k in range(2, 21) for f in (1 / k, float(k)) if 1 < r / f <= 4]          # what is left is the spin-off: it takes value out
            near = [(abs(math.log(m / n / f)), f) for n in before for m in after for f in ways]
            r = min(near)[1] if near and min(near)[0] < 0.05 else 1.0
        if r != 1.0:
            out.append((d, r))
    return None if splits is None else out


def share_factors(periods, splits):
    """{end: new shares per share of that period}, to restate per-share figures on the shares of the latest one.
    periods: [(end, share count)], latest first. A source restates some of its past periods after a split and not others, so
    whether one is restated is read from its share count against that of the nearest later period that has one, on the shares
    of the latest. None where that cannot be told."""
    out, newer = {}, None
    for i, (end, shares) in enumerate(periods):
        after = [r for d, r in splits or [] if d > end and r > 0 and max(r, 1 / r) >= SPLIT][:6]
        counted = shares is not None and shares > 0
        factor = 1.0
        if i and splits is None:
            factor = 1.0 if counted and newer and abs(math.log(newer / shares)) < SHARE_STEP else None
        elif i and after:
            tries = {math.prod(t) for n in range(len(after) + 1) for t in itertools.combinations(after, n)}
            off = {f: abs(math.log(newer / (shares * f))) for f in tries} if counted and newer else {}
            factor = min(off, key=off.get) if off and min(off.values()) < SHARE_STEP else None
        out[end] = factor
        newer = shares * factor if counted and factor else newer
    return out


class PerShare:
    """Diluted EPS and share counts of quarters and twelve months, on the shares of the latest period. Only fiscal years and the
    first three quarters are filed. A fourth quarter is worked out from them after a split has been taken out, not before."""

    def __init__(self, st, splits):
        filed = {e: st.quarter(e) for e in st.quarters["income"] if e not in st.years} | {e: st.year(e) for e in st.years}
        self.factors = share_factors([(e, filed[e].get("shares")) for e in sorted(filed, reverse=True)], splits)
        self.years, self.quarters = {}, {}
        for e, f in filed.items():
            k = self.factors[e]
            of = self.years if e in st.years else self.quarters
            of[e] = {"eps": None if f.get("eps") is None or not k else f["eps"] / k, "shares": None if f.get("shares") is None or not k else f["shares"] * k}
        for e, y in self.years.items():
            three = [self.quarters[d] for d in ratio_valuation.twelve_months(self.quarters, e) if d not in self.years]
            if len(three) == 3 and y["shares"] and all(q["shares"] for q in three):
                n = 4 * y["shares"] - sum(q["shares"] for q in three)
                n = n if n > 0 and abs(math.log(n / y["shares"])) < SHARE_STEP else None
                year, last = (f.get("ni_common") if f.get("ni_common") is not None else f.get("ni") for f in (filed[e], st.quarter(e)))
                # net income over its own shares, not the year's EPS less three quarters': those are on unlike share counts when many were
                # sold in the year. Scaled as the year's filed EPS is to its own net income over shares (participating stock)
                eps = None if None in (n, year, last, y["eps"]) or not year else last / n * (y["eps"] * y["shares"] / year)
                self.quarters[e] = {"eps": eps, "shares": n}

    def restated(self, since):
        """Were figures of the periods from `since` on put on other shares than those they were filed on?"""
        return any(f not in (None, 1.0) for d, f in self.factors.items() if d >= since)

    def quarter(self, end):
        return self.quarters.get(end, {})

    def year(self, end):
        if end is None or end in self.years:
            return self.years.get(end, {})
        four = [self.quarters[d] for d in ratio_valuation.twelve_months(self.quarters, end)]
        if len(four) != 4:
            return {}
        return {"eps": add(*(q["eps"] for q in four)), "shares": None if any(q["shares"] is None for q in four) else sum(q["shares"] for q in four) / 4}


# ---------------------------------------------------------------- one column
def column(now, before, year, bal, bal0, per=None, per0=None):
    """{metric: number, None or NM}. now, before: flows of the period and of the same one a year earlier; year: flows of the
    twelve months to the same day; bal, bal0: balances at its end and a year earlier; per, per0: PerShare of the period and of the one a year earlier."""
    g, n, p, y, b, b0 = growth, now.get, before.get, year.get, bal.get, bal0.get
    eps, eps0, shares = (per or {}).get("eps"), (per0 or {}).get("eps"), (per or {}).get("shares")
    net = ratio(b("net_debt"), y("ebitda"))
    return {
        "revenue_yoy": g(n("revenue"), p("revenue")), "ebit_yoy": g(n("ebit"), p("ebit"), WILD), "eps_yoy": g(eps, eps0, WILD), "ocf_yoy": g(n("ocf"), p("ocf"), WILD), "fcf_yoy": g(n("fcf"), p("fcf"), WILD),
        "gross_margin": ratio(n("gross"), n("revenue"), 100), "ebitda_margin": ratio(n("ebitda"), n("revenue"), 100), "operating_margin": ratio(n("ebit"), n("revenue"), 100),
        "net_margin": ratio(n("ni_margin", n("ni")), n("revenue"), 100), "fcf_margin": ratio(n("fcf"), n("revenue"), 100),
        "roic": ratio(y("nopat"), capital(bal, bal0), 100), "roe": ratio(y("ni"), thin(bal, bal0), 100),
        "roa": ratio(y("ni"), mean(b("assets"), b0("assets")), 100), "asset_turnover": ratio(y("revenue"), mean(b("assets"), b0("assets"))),
        "inventory_turnover": None if b("no_stock") else ratio(y("cogs"), mean(b("inventory"), b0("inventory"))),
        "net_debt_ebitda": net, "debt_equity": ratio(b("debt"), b("equity")), "interest_coverage": ratio(y("ebit"), y("interest")),
        "current_ratio": ratio(b("current_assets"), b("current_liabilities")),
        "quick_ratio": ratio(None if None in (b("current_assets"), b("inventory")) else b("current_assets") - b("inventory"), b("current_liabilities")),
        "eps": eps, "fcf_share": ratio(n("fcf"), shares), "book_share": ratio(b("common_equity"), b("shares_end")), "capex_revenue": ratio(n("capex"), n("revenue"), 100),
        "nii_yoy": g(n("nii"), p("nii")), "efficiency": ratio(n("nonint_expense"), add(n("nii"), n("nonint_income")), 100), "equity_assets": ratio(b("equity"), b("assets"), 100),
        "loans_deposits": ratio(b("loans"), b("deposits"), 100), "provision_loans": ratio(y("provision"), mean(b("loans"), b0("loans")), 100),
    }


def sold(now, before, lighter=False, lighter0=False, year=None, lighter12=False):
    """The ratios of a column that would set profit or cash of a business sold or spun off against revenue without it, or against a year without it.
    lighter, lighter0: is the revenue of the period, and of the one before, a later filing's (Restated.lighter)? year, lighter12: the same of the twelve months."""
    now, before = (f | {"cash_gone": (f.get("cash_gone") or (on and f.get("ocf_sold") is None)) and not f.get("cash_clean"), "da_gone": on and f.get("ocf_sold") is None and not f.get("da_clean")} for f, on in ((now, lighter), (before, lighter0)))
    ni_gone = (now.get("ni_gone") or (lighter and now.get("ni_sold") is None)) and not now.get("ni_clean")
    return {k for k, on in (("ebitda_margin", now["da_gone"]), ("net_debt_ebitda", lighter12 and (year or {}).get("ocf_sold") is None and not (year or {}).get("da_clean"))) if on} | {k for k, on in (("net_margin", ni_gone), ("fcf_margin", now.get("cash_gone")), ("capex_revenue", now.get("cash_gone")),
                            ("ocf_yoy", now.get("cash_gone") or before.get("cash_gone")), ("fcf_yoy", now.get("cash_gone") or before.get("cash_gone"))) if on}


def uneven(restated, end, ago):
    """({ratio: why it is blank}, {ratio: mark}) of those that set revenue or profit without a business against a balance sheet that still has it: blank where it is more than a
    twentieth of the average they are over."""
    now, before = restated.heavier(end, ago)
    blank, mark = {}, {}
    for names, part in ((("roic", "asset_turnover", "inventory_turnover"), (now + before) / 2), (("net_debt_ebitda",), now)):
        text = HEAVIER.format("of that day" if now >= before else "a year before")
        (blank if part > 0.05 else mark if part > 0.005 else {}).update(dict.fromkeys(names, text))
    gone = max((g for g in restated.spun if end and restated.holds(g, C._today(), end)), default=None)
    if gone and gone <= end:
        mark |= {k: " ".join(filter(None, (mark.get(k), SPUN.format(gone)))) for k in ("roic", "asset_turnover", "inventory_turnover", "net_debt_ebitda") if k not in blank}
    return blank, mark


def columns(st, period):
    """[{"key", "label", "end", "now", "before", "year", "bal", "bal0"}], latest first."""
    newest = max(st.years[0], max((r["period_ending"] for r in st.interim["income"]), default=""))
    plan = []
    if period == "quarter":
        ends = sorted(st.quarters["income"], reverse=True)[:QUARTER_COLUMNS]
        plan = [("LTM", ends[0], st.year)] + [(e, e, st.quarter) for e in ends] if ends else []
    else:
        plan = ([("LTM", newest, st.year)] if newest > st.years[0] else []) + [(e, e, st.year) for e in st.years[:ANNUAL_COLUMNS]]
    out = []
    for key, end, of in plan:
        now = of(end)
        if now.get("revenue") is None and now.get("ni") is None:
            continue                # Yahoo's oldest year is often an empty column
        ago = year_ago(end, st.ends)
        out.append({"key": key, "label": f"{'LTM to ' if key == 'LTM' else 'FY ' if period == 'annual' else 'Q '}{end}", "end": end, "ago": ago, "quarterly": of == st.quarter, "now": now, "before": of(ago),
                    "year": now if of == st.year else st.year(end), "bal": st.balance(end), "bal0": st.balance(year_ago(end, st.pool))})
    return out


def no_ltm(st, cols):
    """Are there interim statements newer than the fiscal year, and no column of the last twelve months from them?"""
    return not any(c["key"] == "LTM" for c in cols) and max((r["period_ending"] for r in st.interim["income"]), default="") > st.years[0]


def _debt_tags(sym, st):
    """The filing's own debt lines by day (sec_debt); None when one did not answer: then no debt is worked out."""
    if st.provider != "sec" or st.standard == "IFRS":
        return {}
    days = {k: _by_day(sym, tag, "debt lines") for k, tag in DEBT_TAGS.items()}         # one after the other: the first loads the filings' data for all
    return None if any(d is None for d in days.values()) else days


def _filings(sym, st):
    """filed_lines.Filed of a filer on U.S. GAAP; None for another, and when the SEC did not answer: the standard statements stand alone then."""
    if st.provider != "sec" or st.standard == "IFRS":
        return None
    try:
        return filed_lines.load(sym)
    except C.CompositeError as e:
        C.partial_from(e, "SEC EDGAR filed figures")
        st.unread = True
        return None


def _with_shares(sym, got):
    """Yahoo Finance's statements with the diluted EPS and share count of the company's own filings with the SEC, where it files there."""
    names = LINES["yfinance"]["income"]
    if any(r.get(n) is not None for r in got["annual"]["income"] for n in names["shares"]):
        return got
    try:
        filed = filed_lines.per_share_abroad(sym, got["currency"])
    except C.CompositeError as e:
        C.partial_from(e, "diluted EPS and share counts (SEC EDGAR)")
        return got

    def row(r, span):
        of = filed.get((r["period_ending"], span))
        return r | {names["eps"][0]: of[0], names["shares"][0]: of[1]} if of else r
    return got | {k: got[k] | {"income": [row(r, span) for r in got[k]["income"]]} for k, span in (("annual", "annual"), ("interim", "quarter"))} | {"per_share": bool(filed)}


def _by_day(sym, tag, what):
    """{day: value} of one line of the filings' own balance sheets, {} when they have none, None when they did not answer."""
    import valuation                # imported late: valuation.py imports composite
    try:
        return {r["end"]: r["value"] for r in valuation._sec_rows(sym, [tag], True, cache_key="day_" + tag, strict=True)}
    except C.CompositeError as e:
        C.partial_from(e, f"SEC EDGAR {what}")
        return {} if C.kind_of(e) in ("not_covered", "input") else None


def _within(seconds, fn, *args):
    """fn(*args) with at most so many seconds for what it asks for: a source that does not answer holds the figures of the others no longer."""
    token = contract.set_deadline(seconds + contract.DEADLINE_RESERVE_S)
    try:
        return fn(*args)
    finally:
        contract._DEADLINE.reset(token)


def _splits(sym):
    import valuation                # imported late: valuation.py imports composite
    try:
        return [(d, f) for d, f in _within(YAHOO_WAIT, valuation._splits, sym, 86400) if d <= C._today().isoformat()]
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance stock splits")
        return None


def company_kind(sym):
    """ratio_rules.kind_of this company; "general" when its industry is not known just now (the answer is then partial)."""
    import valuation                # imported late: valuation.py imports composite
    return rules.kind_of(valuation._profile(sym).get("industry"))


def _cross_debt(sym, currency):
    """{period_ending: (ex_lease, with_lease)} from Yahoo Finance balance sheets of the same currency, for block-only
    cross-checking of SEC filings. Never supplies or clears a filing figure; returns {} quietly when unavailable."""
    if not currency:
        return {}
    ccy = str(currency).upper()

    def run():
        out, ok = {}, False
        for period in ("annual", "quarter"):
            try:
                rows, _ = F._get(sym, "balance", "yfinance", period, F.YAHOO_MAX_LIMIT)
                ok = True
            except C.CompositeError:
                if not ok and period == "quarter":
                    raise
                continue
            for r in rows or []:
                end = r.get("period_ending")
                r_ccy = str(r.get("reported_currency") or r.get("currency") or "").upper()
                if not end or r_ccy != ccy:
                    continue
                total, leases = C.num(r.get("total_debt")), C.num(r.get("capital_lease_obligations"))
                ltd, cur = C.num(r.get("long_term_debt")), C.num(r.get("current_debt"))
                if total is not None and leases is not None and 0 <= leases <= total:
                    ex = total - leases
                elif ltd is not None and cur is not None:
                    ex = ltd + cur
                elif total is not None and leases is None:
                    ex = total
                else:
                    ex = None
                all_d = total if total is not None else ex
                if ex is not None or all_d is not None:
                    out.setdefault(end, [ex, all_d])
        return out
    try:
        got = _within(YAHOO_WAIT, C.cached_disk, C.disk_name("ydebt1_", f"{sym}_{ccy}"), 12 * 3600, run)
        return {k: (v[0], v[1]) for k, v in (got or {}).items()}
    except C.CompositeError:
        return {}


def engine(sym, period="annual", source="auto", kind="general", per_share=True):
    """(statement set, Statements, columns with their "cells", notes): every ratio of every period shown. per_share=False
    leaves the per-share figures out, and with them the question for stock splits."""
    got = F.statement_set(sym, source)
    if per_share and got["provider"] == "yfinance":
        got = _with_shares(sym, got)
    st = Statements(got)
    filed, listed = _filings(sym, st), _splits(sym) if per_share else None
    splits = share_splits(listed, st.counts(filed, listed)) if per_share else None
    borrows = "debt_equity" not in rules.RULES[kind][0]
    if filed is not None and filed.cik and (ahead := filing_pages.AHEAD.get()):
        filed.begin(ahead, borrows)
    cross = _cross_debt(sym, got.get("currency")) if borrows and filed is not None and filed.cik else {}
    st.use_filings(filed, splits, borrows, kind=kind, cross_debt=cross)
    st.debt_tags = _debt_tags(sym, st) if borrows and st.filed is None and not st.unread else {}
    st.leases = bool(st.debt_tags) and holds_leases(st.recent, st.debt_tags)
    st.deposits = (_by_day(sym, "Deposits", "deposits") if kind == "bank" and st.provider == "sec" else None) or {}
    cols = columns(st, period)
    if not cols:
        raise C.CompositeError(f"{F.LABELS[st.provider]} has no {'quarterly' if period == 'quarter' else 'annual'} income statements for {sym}"
                               + (": it reports by half year. Choose annual." if period == "quarter" and st.interim["income"] else "."), kind="not_covered")
    counted = per_share and any(st.year(e).get("shares") is not None for e in st.years)
    per = PerShare(st, splits) if counted else None
    for c in cols:
        of = None if per is None else per.quarter if c["quarterly"] else per.year
        c["per"], c["per0"] = of and of(c["end"]), of and of(c["ago"])
        c["cells"] = column(c["now"], c["before"], c["year"], c["bal"], c["bal0"], c["per"], c["per0"])
    notes = []
    if any(c["bal"].get("long_only") for c in cols) and borrows:
        notes.append(LONG_ONLY)
    if no_ltm(st, cols):
        notes.append(NO_LTM)
    if per and st.split_since():
        notes.append("The shares were split since the latest report (" + ", ".join(f"{f'{r:g} for 1' if r > 1 else f'1 for {1 / r:g}'} on {d}" for d, r in st.split_since()) + "): figures per share are on the shares of before, the multiples on those of today.")
    if per and per.restated(cols[-1]["end"]):
        notes.append("Per-share figures from before a stock split are restated on the shares of the latest period shown.")
    return got, st, cols, notes


def ratios(symbol="AAPL", period="annual", source="auto", **_):
    """The ratio grid: one row a metric, one value a period, latest first (view() is the route).
    Annual: the latest twelve months first, even when they are the fiscal year, for the multiples at today's price."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input", status=400)
    period = "quarter" if str(period).strip().lower() in ("quarter", "quarterly") else str(period).strip().lower()
    if period not in ("annual", "quarter"):
        raise C.CompositeError("Choose a period: annual or quarter.", kind="input", status=400)
    if source not in F.SOURCES:
        raise C.CompositeError(f"Choose a source: {', '.join(F.SOURCES)}.", kind="input", status=400)
    if source == "sec":
        C.us_only(sym, "SEC EDGAR")
    ex, ahead = C.cf.ThreadPoolExecutor(max_workers=1), filing_pages.Ahead()
    token = filing_pages.AHEAD.set(ahead)
    try:
        ask = ex.submit(F._attempt, earnings.estimates_raw, sym)
        _early(ahead, sym, source)
        return _grid(sym, period, source, ask)
    finally:
        filing_pages.AHEAD.reset(token)
        ahead.close()
        ex.shutdown(wait=False)


def _early(ahead, sym, source):
    """Ask side by side for what the grid reads one after the other: each answer is kept by its own cache, where the grid finds it. A source that fails or is slow
    holds back only itself: the grid asks again in its turn and says what is missing, as it would without this."""
    import valuation                # imported late: valuation.py imports composite

    def filer():
        filed = filed_lines.load(sym)
        if filed is None or not filed.domestic():
            return                  # the statements of a foreign company come from Yahoo Finance: no pages are asked for in vain
        filed.begin(ahead)
        ahead.job(valuation.sec_figures, sym, ("revenue", "net_income", "shares"))
        borrows = "debt_equity" not in rules.RULES[company_kind(sym)][0]
        if borrows:
            ahead.job(_cross_debt, sym, "USD")
        filed.begin(ahead, borrows)
    ahead.job(F.statement_set, sym, source)
    ahead.job(_splits, sym)
    if source != "yfinance" and not C.non_us_listing(sym):
        ahead.job(filer)


RESTATED = "The filings state some of these periods again, as after a business is sold or spun off, and others not: this would mix the two."
SILENT = "The SEC did not say just now which periods the filings state again, as after a business is sold or spun off: this might mix two companies."
WITH = "With the cash flow of a business sold or spun off, which the filing does not tell apart."
WHOLE = "Net income or cash flow still has a business sold or spun off that revenue leaves out."
HEAVIER = "The balance sheet {} still has a business sold, spun off or held for sale that revenue and profit leave out."
SPUN = "A business was spun off on {}: revenue and profit of the twelve months still have it up to then, the balance sheet has not."
GROWN = {"revenue_yoy": "revenue", "ebit_yoy": "ebit", "ocf_yoy": "ocf", "fcf_yoy": "fcf"}


def _wild(c, k):
    """Is this growth NM for its size and not for a loss a year before?"""
    was = ((c["per0"] or {}).get("eps") if k == "eps_yoy" else c["before"].get(GROWN.get(k)))
    return was is not None and was > 0


def _paired(st, c, blocked, mixed):
    """The growth rates among `blocked` that one filing gives both years of: worked out from it, and marked. Changes the column."""
    done = set()
    if st.filed is None or c["now"].get("revenue") is None:
        return done
    for k in blocked & set(GROWN):
        name = st.ebit if k == "ebit_yoy" else GROWN[k]
        got = st.filed.growth(name, c["end"], c["quarterly"], c["now"]["revenue"], whole="gross_margin" not in mixed | blocked)
        if got:
            v = growth(got[0], got[1], None if name == "revenue" else WILD)
            c["cells"][k], c["marks"][k] = v, PAIR if got[2] else FIRST
            done.add(k)
    return done


def _grid(sym, period, source, ask):
    """The answer of ratios(); ask: the consensus, still on its way."""
    kind = company_kind(sym)
    got, st, cols, notes = engine(sym, period, source, kind)
    if cols[0]["key"] != "LTM":     # the latest twelve months are the fiscal year; the first column carries the multiples of today
        cols = [dict(cols[0], key="LTM", label=f"LTM to {cols[0]['end']}", cells=cols[0]["cells"] if period == "annual" else dict.fromkeys(cols[0]["cells"]), no_year=period == "quarter")] + cols
    splits = _splits(sym)
    restated = ratio_valuation.filed_again(sym, st, splits)
    worth, why = _worth(sym, st, got["currency"], cols, restated, splits)
    why = why or worth["why"]
    parts, whole = [], []
    for i, c in enumerate(cols):
        c["why"], c["marks"] = {}, {}
        mixed, span = set(), "quarter" if c["quarterly"] else "annual"
        for keys, said in ((restated.blanks(c["end"], c["ago"], c["quarterly"]), parts), (sold(c["now"], c["before"], restated.lighter(span, c["end"]), restated.lighter(span, c["ago"]), c["year"], restated.lighter("annual", c["end"])), whole)):
            keys = {k for k in keys - mixed if c["cells"].get(k) is not None}
            keys -= _paired(st, c, keys, mixed)
            if keys:
                said.append(c["label"])
                mixed |= keys
                c["why"] |= dict.fromkeys(keys, WHOLE if said is whole else SILENT if restated.silent else RESTATED)
        uneven_why, uneven_mark = uneven(restated, c["end"], c["ago"])
        for k, text in uneven_why.items():
            if k not in mixed and c["cells"].get(k) is not None:
                mixed.add(k)
                c["why"][k] = text
        c["cells"] = {**(worth["cells"][i] if worth else dict.fromkeys(ratio_valuation.MEASURES)), **{k: None if k in mixed else v for k, v in c["cells"].items()}}
        for k, v in c["cells"].items():
            if v is None and k not in c["why"]:
                c["why"][k] = (worth["whys"][i].get(k) if worth and not worth["why"] else f"{why[0].upper()}{why[1:]}.") if k in ratio_valuation.MEASURES else why_blank(k, c)
            elif v == NM:
                c["why"][k] = ("Grown from next to nothing a year before: a change beyond 1,000% says nothing." if _wild(c, k) else "The figure a year before was zero or a loss.") if k.endswith("_yoy") else MEANS_NOTHING.get(k, "The denominator is zero or negative.")
        c["whole_cash"] = c["why"].get("fcf_margin") == WHOLE
        told = [marked(c, st.ebit), worth["marks"][i] if worth else {}, c["marks"], uneven_mark]
        c["marks"] = {k: " ".join(m[k] for m in told if k in m) for k in c["cells"] if any(k in m for m in told) and c["cells"][k] not in (None, NM)}
    if parts:
        notes.append({True: "SEC EDGAR did not say which past periods were stated again since, as after a business is sold or spun off: growth, margins and returns that may mix",
                      False: "The filings stated some past periods again, as after a business is sold or spun off, and others not: growth, margins and returns that would mix",
                      None: "A business was spun off, and Yahoo Finance does not say which periods of before still have it: growth, margins and returns that may mix"}[None if restated.gone else restated.silent]
                     + f" the two are left blank ({', '.join(parts)}).")
    if whole:
        notes.append("Net income or cash flow includes, or may include, a business sold or spun off that revenue leaves out, there or a year before: margins with them and the growth of cash flows are left blank "
                     f"({', '.join(whole)}).")
    keys, blank = rules.layout(kind, METRICS, {k: [c["cells"][k] for c in cols] for k in METRICS})
    blank = [k for k in blank if not why or k not in ratio_valuation.MEASURES]
    if blank:
        said = {}
        for k in blank:
            said.setdefault(cols[-1 if len(cols) == 1 else 1]["why"].get(k) or "", []).append(METRICS[k][1])
        notes.append("Not shown, without a figure in any period: " + " ".join(f"{', '.join(names)}: {text}" for text, names in said.items()))
    if rules.RULES[kind][2]:
        notes.append(rules.RULES[kind][2])
    notes += [f"Valuation multiples are not shown: {why}."] if why else worth["notes"]

    ahead = _ahead(sym, st, got["currency"], worth, ask, rules.RULES[kind][0]) if worth else None
    notes += ahead["notes"] if ahead else []

    def shown(v):
        return round(v, 4) if isinstance(v, float) else v
    rows = [{"key": k, "section": m[0], "label": m[1], "unit": m[2], "formula": m[3], "values": [shown(c["cells"][k]) for c in cols], "why": [c["why"].get(k) for c in cols], "marks": [c["marks"].get(k) for c in cols]} for k in keys for m in [METRICS[k]]]
    days = worth["days"] if worth else [{}] * len(cols)
    return {"symbol": sym, "company_kind": kind, "period": period, "source_provider": got["provider"], "currency": got["currency"], "accounting_standard": got["standard"],
            "columns": [{"key": c["key"], "label": c["label"], "period_ending": c["end"], "is_ltm": c["key"] == "LTM", **{k: d.get(k) for k in ("price_date", "close", "figures_to")}} for c, d in zip(cols, days)],
            "price_currency": worth["price_currency"] if worth else None, "rows": rows, "notes": notes,
            "forward": {k: v for k, v in ahead.items() if k not in ("notes", "sources")} if ahead and ahead["rows"] else None,
            "as_of": cols[0]["end"], "sources": C.uniq_sources([F.SEC_SRC if got["provider"] == "sec" else F.YAHOO_SRC, *(worth["sources"] if worth else []), *(ahead["sources"] if ahead else [])])}


def _ahead(sym, st, currency, worth, ask, hidden):
    """ratio_valuation.forward of this company, None without estimates. They never hold back the grid for long."""
    left = C.time_left()
    try:
        raw, err = ask.result(timeout=ESTIMATE_WAIT if left is None else max(0.1, min(ESTIMATE_WAIT, left - 3)))
    except C.cf.TimeoutError:
        C.note_partial(["the consensus estimates (still being collected)"])
        return None
    if err is None and {"eps", "rev"} & set(raw.get("_failed") or []):
        C.note_partial(["Yahoo Finance's consensus estimates"])
    if err is not None:
        C.partial_from(err, "Yahoo Finance's consensus estimates")
        return None
    return ratio_valuation.forward(sym, earnings.annual_estimates(raw, st.years[0]), worth, currency, hidden)


def _worth(sym, st, currency, cols, restated, splits):
    """(ratio_valuation.snapshots of these columns, None), or (None, why) when a price, a share count or a rate is missing: the ratios stay."""
    import valuation                # imported late: valuation.py imports composite
    try:
        return ratio_valuation.snapshots(sym, st, currency, [c["end"] for c in cols[1:]], splits, valuation._profile(sym), restated), None
    except C.CompositeError as e:
        C.partial_from(e, "valuation multiples")
        return None, str(e).rstrip(".")


# ---------------------------------------------------------------- the card
PER_SHARE = ("eps", "fcf_share", "book_share")          # the only rows with a currency of their own


def _translate(rows, frm, to, quarterly):
    """The per-share rows of view() in `to`, as the statements are translated: a flow at the average rate of its period, book value
    at the rate of its last day. Ratios have no currency, and growth stays that of the reported figures. -> (rows, how, source)"""
    def begin(r):
        end = F._d(r["period_ending"])
        months = 3 if quarterly and r["period"] != "LTM" else 12
        ago = next((o["period_ending"] for o in rows if 0 < _gap(r["period_ending"], o["period_ending"]) and abs(_gap(r["period_ending"], o["period_ending"]) - months * 30.4) <= 25), None)
        return (F._d(ago) if ago else C.minus_months(end, months)) + dt.timedelta(days=1)
    starts = [begin(r) for r in rows]
    fx = statement_fx.rates(frm, to, min(starts))
    out, blank = [], []
    for r, start in zip(rows, starts):
        end = F._d(r["period_ending"])
        rate = {k: fx.on(end) if k == "book_share" else fx.average(start, end) for k in PER_SHARE}
        out.append(r | {k: None if r[k] is None or rate[k] is None else round(r[k] * rate[k], 4) for k in PER_SHARE if k in r})
        if any(r.get(k) is not None and rate[k] is None for k in PER_SHARE):
            blank.append(r["period_ending"])
    how = (f"Figures per share are shown in {to}, translated from {frm} at the average rate of each period (book value at the rate of its last day), {fx.name}: not figures the company reported. "
           f"Ratios and growth rates are those of the statements in {frm}.")
    return out, [how] + ([f"No exchange rate for the periods to {', '.join(blank)}: left blank."] if blank else []), fx.source


def view(symbol="AAPL", period="annual", source="auto", currency="reported", **_):
    """ratios() as a table: one row a period, latest first, a column a ratio; "metrics" says what each column is and in which order and
    section it belongs. A ratio that means nothing is blank in its column and named in the row's "nm"."""
    ccy = str(currency or "reported").strip()
    ccy = "reported" if ccy.lower() == "reported" else ccy.upper()
    if ccy not in statement_fx.CHOICES:
        raise C.CompositeError(f"Choose a currency: {', '.join(statement_fx.CHOICES)}.", kind="input", status=400)
    g = ratios(symbol, period, source)
    rows = []
    for i, c in enumerate(g["columns"]):
        cells = {m["key"]: m["values"][i] for m in g["rows"]}
        rows.append({"period": "LTM" if c["is_ltm"] else "Q" if g["period"] == "quarter" else "FY", "period_ending": c["period_ending"], **{k: None if v == NM else v for k, v in cells.items()},
                     "nm": [k for k, v in cells.items() if v == NM],
                     "why": {m["key"]: m["why"][i] for m in g["rows"] if m["why"][i]}, "marks": {m["key"]: m["marks"][i] for m in g["rows"] if m["marks"][i]}, "price_date": c["price_date"], "close": c["close"], "price_currency": g["price_currency"], "figures_to": c["figures_to"]})
    notes, sources, shown = list(g["notes"]), list(g["sources"]), g["currency"]
    if ccy not in ("reported", g["currency"]) and any(r.get(k) is not None for r in rows for k in PER_SHARE):
        got, err = F._attempt(_translate, rows, g["currency"], ccy, g["period"] == "quarter")
        if got:
            rows, notes, sources, shown = got[0], got[1] + notes, C.uniq_sources([*sources, got[2]]), ccy
        else:
            C.partial_from(err, f"the exchange rates to {ccy}, so figures per share stay in {shown}")
    label = F.LABELS[g["source_provider"]]
    return {"results": rows, "metrics": [{k: m[k] for k in ("key", "section", "label", "unit", "formula")} for m in g["rows"]], "forward": g["forward"],
            "company_kind": g["company_kind"], "period": g["period"], "source_provider": g["source_provider"], "accounting_standard": g["accounting_standard"],
            "currency": shown, "reported_currency": g["currency"], "as_of": g["as_of"], "notes": notes, "sources": sources,
            "convention": f"{g['symbol']} · worked out from the {label} statements ({g['accounting_standard']}, {g['currency']}), all three from one source · returns and turnover over average balances · NM: not meaningful, "
                          f"the denominator is zero or negative · figures per share in {shown}"}


def static_sources(name, params=None):
    return F.static_sources(params) + [C.src("Yahoo Finance", "daily closes, stock splits, profile and consensus estimates", C.YAHOO_URL)]
