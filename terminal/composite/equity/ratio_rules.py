"""Which ratios say something about which kind of company, and in what order.

A bank borrows as its trade: operating income, EBITDA, free cash flow, working capital, ROIC and debt ratios do not describe it.
Shown instead: net interest income, efficiency, and equity, loans and provisions against the balance sheet, each only from
lines the source itself names (no estimated capital ratio or interest margin). A property REIT reads from its leverage,
interest cover and cash flow (no estimated AFFO or asset value). A mortgage REIT is financed like a bank.

A row without a single figure is left out, and a section without a row with it. NM is a figure: it says that a company earned
nothing to compare with. Inventory turnover is the exception: NM all along means that the company holds no inventory."""

from __future__ import annotations

import re

from .peer_selection import is_bank

SECTIONS = ("Valuation", "Growth", "Profitability", "Capital efficiency", "Financial health", "Cash flow and per share")
BANK_ONLY = frozenset(("nii_yoy", "efficiency", "equity_assets", "loans_deposits", "provision_loans"))
WORKING_CAPITAL = frozenset(("current_ratio", "quick_ratio", "inventory_turnover"))
LENDER = WORKING_CAPITAL | {"ebit_yoy", "ocf_yoy", "fcf_yoy", "gross_margin", "ebitda_margin", "operating_margin", "fcf_margin", "roic", "net_debt_ebitda", "interest_coverage", "fcf_share", "capex_revenue", "ev_ebitda", "ev_sales", "fcf_yield"}

# kind -> (ratios not shown, order of the sections, what is said under the grid)
RULES = {
    "general": (BANK_ONLY, SECTIONS, ""),
    "bank": (LENDER | {"debt_equity"}, SECTIONS,
             "Bank: ratios on operating income, EBITDA, free cash flow, working capital, debt and invested capital are left out, as deposits and borrowings are its trade."),
    "reit": (BANK_ONLY | WORKING_CAPITAL, ("Valuation", "Financial health", "Cash flow and per share", "Growth", "Profitability", "Capital efficiency"),
             "REIT: net income is after depreciation of the buildings. AFFO and net asset value are not in the statements and are not estimated."),
    "mortgage_reit": (LENDER | (BANK_ONLY - {"nii_yoy", "equity_assets"}), SECTIONS,
                      "Mortgage REIT: ratios on operating income, EBITDA, free cash flow, working capital and invested capital are left out, as borrowing is its trade."),
}


def kind_of(industry):
    """"bank", "reit", "mortgage_reit" or "general", from Yahoo's industry name."""
    name = str(industry or "").strip()
    if is_bank(name):
        return "bank"
    if re.match(r"reit\b", name, re.I):
        return "mortgage_reit" if re.search(r"mortgage", name, re.I) else "reit"
    return "general"


def invested_capital_means_something(kind):
    return "roic" not in RULES[kind][0]


def layout(kind, metrics, values):
    """(keys to show in order, keys left out for want of a figure). metrics: {key: (section, ...)}; values: {key: [cell, ...]}."""
    hidden, order, _note = RULES[kind]
    keys = [k for s in order for k, m in metrics.items() if m[0] == s and k not in hidden]

    def says_something(k):
        return any(v is not None and not (k == "inventory_turnover" and v == "NM") for v in values[k])
    return [k for k in keys if says_something(k)], [k for k in keys if not says_something(k)]
