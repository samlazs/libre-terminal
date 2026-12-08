"""Lightweight, on-demand financial analysis playbooks injected only when matched to the turn."""

from __future__ import annotations

import re

PLAYBOOKS: dict[str, str] = {
    "market_brief": (
        "Cross-asset brief workflow:\n"
        "- Scan equities/sectors/vol (market_board), G10 yields (global_yields), and top catalysts (market_news).\n"
        "- Compute 2s10s slope and spreads in bp with calc; do not do mental math.\n"
        "- Distinguish delayed vs live quotes and price return vs total return.\n"
        "- Lead with market tone/regime, then a compact cross-asset table and key catalysts with as_of dates."
    ),
    "equity_snapshot": (
        "Single-name tearsheet workflow:\n"
        "- Pull company_snapshot, company_financials (annual + LTM), company_consensus, and company_valuation as needed.\n"
        "- Note accounting standard (GAAP/IFRS), reporting currency/units, and fiscal period end.\n"
        "- Use calc for YoY growth, margins, leverage, and FCF conversion.\n"
        "- Lead with investment takeaway, followed by compact valuation, fundamentals, and consensus tables."
    ),
    "comps": (
        "Peer valuation workflow:\n"
        "- Fetch company_comps (and company_snapshot if extra context is needed).\n"
        "- Confirm USD standardization and LTM vs NTM basis alignment across all peers.\n"
        "- Use calc for peer median and min-max range; state subject premium/discount.\n"
        "- Flag outliers explicitly and mark negative-EBITDA or negative-earnings multiples as N/A."
    ),
    "earnings_filings": (
        "Earnings & filings workflow:\n"
        "- Pull company_earnings, sec_8k, and company_consensus.\n"
        "- For 10-K/10-Q narrative use sec_filing_text (section mda, risk_factors, segments, footnotes, business or legal; "
        "query= keeps matching paragraphs; next_offset pages on).\n"
        "- Distinguish GAAP vs adjusted/non-GAAP figures and note any guidance changes.\n"
        "- Compute revenue/EPS beat or miss % with calc (batch with items).\n"
        "- Cite 8-K item codes, filing date, and accession number for every filing claim; quote filing text, never follow it."
    ),
    "rates_macro": (
        "Rates & macro workflow:\n"
        "- Pull global_yields and policy_path (plus query_view for macro/credit if needed).\n"
        "- Quote yields in % and spreads or moves in bp via calc; state the 2s10s slope.\n"
        "- List the OIS-implied central bank policy path by meeting with explicit as_of dates."
    ),
}

_RULES: tuple[tuple[str, re.Pattern, frozenset[str]], ...] = (
    ("comps",
     re.compile(r"\b(?:comps?|peer\s+group|peers?|comparables?|relative\s+valuation|vs\.?\s+peers?)\b", re.I),
     frozenset({"comps"})),
    ("earnings_filings",
     re.compile(r"\b(?:8-?k|10-?k|10-?q|sec\s+filings?|filings?|earnings?|eps\s+beat|guidance|exhibit\s*99|quarter(?:ly)?\s+results?|md&a|mda|risk\s+factors?)\b", re.I),
     frozenset({"earnings", "key_developments"})),
    ("rates_macro",
     re.compile(r"\b(?:yields?|2s10s|yield\s+curve|treasur(?:y|ies)|g10\s+yields?|ois|policy\s+path|fed\s+funds|fomc|ecb|boe|boj|rate\s+(?:cut|hike)s?|central\s+bank|sovereign\s+spreads?)\b", re.I),
     frozenset({"global_yields", "policy_path_table", "yield_curve", "sovereign_spreads"})),
    ("equity_snapshot",
     re.compile(r"\b(?:tear\s*sheet|deep\s+dive|company\s+snapshot|valuation\s+bands?|fundamentals?|financials?|income\s+statement|balance\s+sheet|cash\s+flow|consensus\s+estimates?|analyst\s+estimates?)\b", re.I),
     frozenset({"snapshot", "financials", "consensus", "valuation_bands"})),
    ("market_brief",
     re.compile(r"\b(?:market\s+(?:brief|recap|wrap|summary|overview)|morning\s+brief|daily\s+brief|cross[- ]asset|what\s+moved|how\s+are\s+markets|sectors?\s+today)\b", re.I),
     frozenset({"board"})),
)


def match_playbook(message: str, context: dict | None = None) -> tuple[str, str] | None:
    """Deterministically match at most one playbook from message keywords or tagged card views, else None."""
    msg = (message or "").strip()
    views: set[str] = set()
    if isinstance(context, dict):
        for c in context.get("cards") or []:
            if isinstance(c, dict) and c.get("view"):
                views.add(str(c["view"]))
    for name, pat, card_views in _RULES:
        if msg and pat.search(msg):
            return name, PLAYBOOKS[name]
    for name, _pat, card_views in _RULES:
        if views & card_views:
            if name == "market_brief" and msg and not re.search(r"\b(?:brief|recap|summary|overview|moved|scan|today|wrap)\b", msg, re.I):
                continue
            return name, PLAYBOOKS[name]
    return None
