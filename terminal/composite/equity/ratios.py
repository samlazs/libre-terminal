"""Financial ratios of one company, period by period, worked out from its own statements.

All three statements come from one source (financials.statement_set: SEC EDGAR, or Yahoo Finance where the SEC has no full
set), in one currency, and are joined by the exact day a period ends. Annual: the last twelve months when newer than the
fiscal year, then up to five fiscal years. Quarterly: the last twelve months, then up to eight quarters, whose margins and
growth are the quarter's own while returns, turnover and leverage use the twelve months to that quarter.

  growth                against the same period a year earlier; NM when that one is zero or negative
  returns, turnover     over the average of the balance at the start and at the end of the twelve months
  EBITDA                operating income + depreciation and amortization
  free cash flow        operating cash flow - capital expenditure; blank when the source names no capital expenditure
  debt                  borrowings, short and long term, without leases where the source tells them apart, and on one
                        footing in every period shown; never taken as
                        zero because a line is missing, and blank where the source's lines contradict one another
  invested capital      debt + equity (with minority interests and redeemable stock) - cash and equivalents
  net income            the part of the company's own shareholders, before preferred dividends
  loans, deposits       a bank's net loans; deposits as the filing totals them (its two deposit lines can be the domestic ones)

A cell is a number, None (the source lacks a line it needs) or NM (the ratio means nothing: a denominator at or below zero).
Which ratios are shown for a bank, a REIT or any other company: ratio_rules."""

from __future__ import annotations

import datetime as dt
import itertools
import math

import composite as C

from . import earnings
from . import financials as F
from . import ratio_rules as rules
from . import ratio_valuation, statement_fx

NM = "NM"
ANNUAL_COLUMNS, QUARTER_COLUMNS = 5, 8
MAX_TAX = 0.35
SAME = 0.05                         # two statements that give one line may differ by this much
SOLD = 0.01                         # of revenue: net income or cash flow of a business sold or spun off beyond it, and margins and growth would mix two companies
EPS_OFF = 0.10                      # reported EPS against net income / shares: beyond it the EPS is on other shares
SHARE_STEP = math.log(1.35)         # most the share count may move in a period besides a split
LONG_ONLY = "The balance sheets name no short-term debt: debt is the long-term debt they give."
NO_LTM = "The last twelve months cannot be put together from the interim statements the source has."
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
        "cash": {"ocf": ("operating_cash_flow",), "ocf_sold": ("cash_from_discontinued_operating_activities",), "capex_signed": ("capital_expenditure",), "da_cash": ("depreciation_and_amortization", "depreciation_amortization_depletion")},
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
    "ev_ebitda": ("Valuation", "EV / EBITDA", "x", "(market value + debt - cash and equivalents) / (operating income + depreciation and amortization)"),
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
    "net_margin": ("Profitability", "Net margin", "pct", "net income of the company's shareholders / revenue"),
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
    "book_share": ("Cash flow and per share", "Book value / share", "ccy", "common equity / shares outstanding at the end of the period"),
    "capex_revenue": ("Cash flow and per share", "CapEx / revenue", "pct", "capital expenditure / revenue"),
}


# ---------------------------------------------------------------- arithmetic
def ratio(a, b, scale=1.0):
    """a / b x scale; None when either is missing, NM when b is zero or negative."""
    if a is None or b is None:
        return None
    return NM if b <= 0 else C.num(a / b * scale)


def growth(now, before):
    r = ratio(now, before, 100.0)
    return r if r is None or r == NM else r - 100.0


def add(*v):
    return None if any(x is None for x in v) else sum(v)


def mean(a, b):
    return None if a is None or b is None else (a + b) / 2


def tax_rate(tax, pretax):
    """Tax expense / pre-tax income between 0 and 35%; 0 in a year without a profit. None when either is missing."""
    if tax is None or pretax is None:
        return None
    return min(max(tax / pretax, 0.0), MAX_TAX) if pretax > 0 else 0.0


# ---------------------------------------------------------------- one source's rows -> the lines above
def _pick(row, names):
    return next((v for n in names if (v := C.num((row or {}).get(n))) is not None), None)


def flows(provider, income, cash):
    """The flow lines of one period from its income statement and cash flow rows."""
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
    # is a business that revenue leaves out in net income, and in the cash flow? Cash flows that do not tell the two apart have what net income has
    f["ni_gone"] = bool(f["revenue"] and f["ni_sold"]) and abs(f["ni_sold"]) > SOLD * abs(f["revenue"])
    f["cash_gone"] = f["ni_gone"] if f["ocf_sold"] is None else bool(f["revenue"]) and abs(f["ocf_sold"]) > SOLD * abs(f["revenue"])
    a, b = f["da_income"], f["da_cash"]
    f["da"] = b if a is None else a if b is None else b if abs(a - b) <= SAME * max(abs(a), abs(b)) else None      # they disagree: neither
    if f["cash_gone"] and f["ocf_sold"] is None:
        f["da"] = None              # depreciation comes from the same cash flows
    f["ebitda"] = add(f["ebit"], f["da"])
    f["capex"] = -f["capex_signed"] if f["capex_signed"] is not None and f["capex_signed"] <= 0 else None           # an outflow is negative in both sources
    f["fcf"] = None if f["capex"] is None or f["ocf"] is None else f["ocf"] - f["capex"]
    t = tax_rate(f["tax"], f["pretax"])
    f["tax_rate"], f["nopat"] = t, None if t is None or f["ebit"] is None else f["ebit"] * (1 - t)
    ni, sh = f["ni_common"] if f["ni_common"] is not None else f["ni"], f["shares"]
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
        if b["long_debt"] is not None and (part is not None or not named):
            b["debt"], b["long_only"] = b["long_debt"] + (part or 0.0), part is None
        elif total is not None and total - (leases or 0.0) >= max(part or 0.0, b["long_debt"] or 0.0):
            b["debt"] = total - (leases or 0.0)                 # Yahoo's own total says what the missing part is
    if b["all_equity"] is None:
        b["all_equity"] = None if b["equity"] is None else b["equity"] + (b["minority_equity"] or 0.0)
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


class Statements:
    """One company's rows by statement and by the day a period ends."""

    def __init__(self, got):
        self.provider, self.standard, self.annual, self.interim = got["provider"], got["standard"], got["annual"], got["interim"]
        self.years = [r["period_ending"] for r in self.annual["income"]]
        self.pool = {r["period_ending"]: r for r in [*self.interim["balance"], *self.annual["balance"]]}
        recent = {r["period_ending"] for r in self.interim["balance"][:F.SEC_INTERIM_LIMIT]} | {r["period_ending"] for r in self.annual["balance"]}
        self.recent = {e: r for e, r in self.pool.items() if e in recent}       # what a line dropped long ago says is not held against today's balances
        self.named = current_debt_lines(self.provider, self.recent.values())
        self.ends = sorted({r["period_ending"] for rows in (self.annual, self.interim) for s in ("income", "cash") for r in rows[s]})
        self.debt_tags = {}         # {key of DEBT_TAGS: {day: value}}, see sec_debt; None when they did not answer
        self.leases = False
        self.deposits = {}          # {day: total deposits as the filing states them}, asked for only for a bank
        self.quarters = {s: {p.end.isoformat(): p.row for p in F._periods(self.interim[s]) if F._is_quarter(p)} for s in ("income", "cash")}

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
        got = F.ltm(base, [r for r in self.interim[statement] if r["period_ending"] <= end])[0] if base else None
        return got if got and got["period_ending"] == end else None

    def year(self, end):
        """The flows of the twelve months to `end`: the fiscal year, or quarters and half years that cover them; {} without."""
        income, cash = (self._twelve(s, end) if end else None for s in ("income", "cash"))
        return self._settle(flows(self.provider, income, cash), end) if income else {}

    def quarter(self, end):
        income, cash = (self.quarters[s].get(end) for s in ("income", "cash"))
        return self._settle(flows(self.provider, income, cash), end) if income else {}

    def _settle(self, f, end):
        """Net income that may still hold the minority's part is left blank: the filing names minority interests in the
        balance sheet and none in the income statement."""
        if f.get("ni_minority_unknown") and C.num(self.pool.get(end, {}).get("noncontrolling_interests")):
            f["ni"] = None
        return f

    def balance(self, end):
        if end not in self.pool:
            return {}
        tags = None if self.debt_tags is None else {k: days.get(end) for k, days in self.debt_tags.items()} | {"leases": self.leases}
        return balances(self.provider, self.pool[end], self.named, tags, self.standard) | {"deposits": self.deposits.get(end)}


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
            three = [q for d, q in self.quarters.items() if d not in self.years and 0 < _gap(e, d) < 300]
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
        four = [q for d, q in self.quarters.items() if 0 <= _gap(end, d) < 300]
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
        "revenue_yoy": g(n("revenue"), p("revenue")), "ebit_yoy": g(n("ebit"), p("ebit")), "eps_yoy": g(eps, eps0), "ocf_yoy": g(n("ocf"), p("ocf")), "fcf_yoy": g(n("fcf"), p("fcf")),
        "gross_margin": ratio(n("gross"), n("revenue"), 100), "ebitda_margin": ratio(n("ebitda"), n("revenue"), 100), "operating_margin": ratio(n("ebit"), n("revenue"), 100),
        "net_margin": ratio(n("ni"), n("revenue"), 100), "fcf_margin": ratio(n("fcf"), n("revenue"), 100),
        "roic": ratio(y("nopat"), mean(b("invested"), b0("invested")), 100), "roe": ratio(y("ni"), mean(b("equity"), b0("equity")), 100),
        "roa": ratio(y("ni"), mean(b("assets"), b0("assets")), 100), "asset_turnover": ratio(y("revenue"), mean(b("assets"), b0("assets"))),
        "inventory_turnover": ratio(y("cogs"), mean(b("inventory"), b0("inventory"))),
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
    now, before = (f | {"cash_gone": f.get("cash_gone") or (on and f.get("ocf_sold") is None), "da_gone": on and f.get("ocf_sold") is None} for f, on in ((now, lighter), (before, lighter0)))
    return {k for k, on in (("ebitda_margin", now["da_gone"]), ("net_debt_ebitda", lighter12 and (year or {}).get("ocf_sold") is None)) if on} | {k for k, on in (("net_margin", now.get("ni_gone") or (lighter and now.get("ni_sold") is None)), ("fcf_margin", now.get("cash_gone")), ("capex_revenue", now.get("cash_gone")),
                            ("ocf_yoy", now.get("cash_gone") or before.get("cash_gone")), ("fcf_yoy", now.get("cash_gone") or before.get("cash_gone"))) if on}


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


def _by_day(sym, tag, what):
    """{day: value} of one line of the filings' own balance sheets, {} when they have none, None when they did not answer."""
    import valuation                # imported late: valuation.py imports composite
    try:
        return {r["end"]: r["value"] for r in valuation._sec_rows(sym, [tag], True, cache_key="day_" + tag, strict=True)}
    except C.CompositeError as e:
        C.partial_from(e, f"SEC EDGAR {what}")
        return {} if C.kind_of(e) in ("not_covered", "input") else None


def _splits(sym):
    import valuation                # imported late: valuation.py imports composite
    try:
        return [(d, f) for d, f in valuation._splits(sym, 86400) if d <= C._today().isoformat()]
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance stock splits")
        return None


def company_kind(sym):
    """ratio_rules.kind_of this company; "general" when its industry is not known just now (the answer is then partial)."""
    import valuation                # imported late: valuation.py imports composite
    return rules.kind_of(valuation._profile(sym).get("industry"))


def engine(sym, period="annual", source="auto", kind="general", per_share=True):
    """(statement set, Statements, columns with their "cells", notes): every ratio of every period shown. per_share=False
    leaves the per-share figures out, and with them the question for stock splits."""
    got = F.statement_set(sym, source)
    st = Statements(got)
    st.debt_tags = _debt_tags(sym, st) if rules.invested_capital_means_something(kind) else {}
    st.leases = bool(st.debt_tags) and holds_leases(st.recent, st.debt_tags)
    st.deposits = (_by_day(sym, "Deposits", "deposits") if kind == "bank" and st.provider == "sec" else None) or {}
    cols = columns(st, period)
    if not cols:
        raise C.CompositeError(f"{F.LABELS[st.provider]} has no {'quarterly' if period == 'quarter' else 'annual'} income statements for {sym}"
                               + (": it reports by half year. Choose annual." if period == "quarter" and st.interim["income"] else "."), kind="not_covered")
    counted = per_share and any(r.get(n) is not None for r in st.annual["income"] for n in LINES[st.provider]["income"]["shares"])
    per = PerShare(st, _splits(sym)) if counted else None
    for c in cols:
        of = None if per is None else per.quarter if c["quarterly"] else per.year
        c["cells"] = column(c["now"], c["before"], c["year"], c["bal"], c["bal0"], of and of(c["end"]), of and of(c["ago"]))
    notes = []
    if any(c["bal"].get("long_only") for c in cols) and rules.invested_capital_means_something(kind):
        notes.append(LONG_ONLY)
    if no_ltm(st, cols):
        notes.append(NO_LTM)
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
    ex = C.cf.ThreadPoolExecutor(max_workers=1)
    try:
        ask = ex.submit(F._attempt, earnings.estimates_raw, sym)
        return _grid(sym, period, source, ask)
    finally:
        ex.shutdown(wait=False)


def _grid(sym, period, source, ask):
    """The answer of ratios(); ask: the consensus, still on its way."""
    kind = company_kind(sym)
    got, st, cols, notes = engine(sym, period, source, kind)
    if cols[0]["key"] != "LTM":     # the latest twelve months are the fiscal year; the first column carries the multiples of today
        cols = [dict(cols[0], key="LTM", label=f"LTM to {cols[0]['end']}", cells=cols[0]["cells"] if period == "annual" else dict.fromkeys(cols[0]["cells"]))] + cols
    splits = _splits(sym)
    restated = ratio_valuation.filed_again(sym, st, splits)
    worth, why = _worth(sym, st, got["currency"], cols, restated, splits)
    why = why or worth["why"]
    parts, whole = [], []
    for i, c in enumerate(cols):
        mixed, span = set(), "quarter" if c["quarterly"] else "annual"
        for keys, said in ((restated.blanks(c["end"], c["ago"], c["quarterly"]), parts), (sold(c["now"], c["before"], restated.lighter(span, c["end"]), restated.lighter(span, c["ago"]), c["year"], restated.lighter("annual", c["end"])), whole)):
            keys = {k for k in keys - mixed if c["cells"].get(k) is not None}
            if keys:
                said.append(c["label"])
                mixed |= keys
        c["cells"] = {**(worth["cells"][i] if worth else dict.fromkeys(ratio_valuation.MEASURES)), **{k: None if k in mixed else v for k, v in c["cells"].items()}}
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
        notes.append("Not shown, as these statements do not give the lines needed or leave them open: " + ", ".join(METRICS[k][1] for k in blank) + ".")
    if rules.RULES[kind][2]:
        notes.append(rules.RULES[kind][2])
    notes += [f"Valuation multiples are not shown: {why}."] if why else worth["notes"]

    ahead = _ahead(sym, st, got["currency"], worth, ask, rules.RULES[kind][0]) if worth else None
    notes += ahead["notes"] if ahead else []

    def shown(v):
        return round(v, 4) if isinstance(v, float) else v
    rows = [{"key": k, "section": m[0], "label": m[1], "unit": m[2], "formula": m[3], "values": [shown(c["cells"][k]) for c in cols]} for k in keys for m in [METRICS[k]]]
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
                     "nm": [k for k, v in cells.items() if v == NM], "price_date": c["price_date"], "close": c["close"], "price_currency": g["price_currency"], "figures_to": c["figures_to"]})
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
