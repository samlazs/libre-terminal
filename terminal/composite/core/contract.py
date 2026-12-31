"""The response envelope every /x/* view answers with, checked in one place (composite.dispatch and server.py).

Success: the view's payload plus
  sources  non-empty list of {name, detail, url}: what this answer was actually built from
  as_of    ISO date or datetime of the newest data point, or as_of_na: why the answer has no data date
  status   optional, one of ok | partial | stale | fallback
  notes    optional list of plain-text notes (stale, cached, delayed, substitutions)
Error (every non-2xx, /x/* and /api/*):
  {"error": {"kind", "message", "retryable", "retry_after"?}, "detail": message (kept for older pages), "sources"}
"""

from __future__ import annotations

import contextvars
import datetime as _dt
import inspect
import importlib
import logging
import os
import re
import time

STATUSES = ("ok", "partial", "stale", "fallback")
ERROR_KINDS = ("input", "not_covered", "upstream", "rate_limited", "timeout", "unavailable", "internal")
RETRYABLE_KINDS = frozenset({"upstream", "rate_limited", "timeout", "unavailable"})
KIND_BY_STATUS = {400: "input", 403: "input", 404: "input", 405: "input", 409: "input", 413: "input", 415: "input",
                  422: "input", 429: "rate_limited", 500: "internal", 502: "upstream", 503: "unavailable", 504: "timeout"}
STATUS_BY_KIND = {"input": 400, "not_covered": 404, "rate_limited": 429, "timeout": 504, "upstream": 502,
                  "unavailable": 503, "internal": 500}
NO_DATE = "This answer has no dated data points (links, a directory or a prompt)."
# Views whose answer is not dated data, with the reason the card shows. Every other view answers as_of = the newest data
# point it used (derived from its rows or chart, or set by the view); one that does neither is a contract violation
# (raised in strict mode, logged once in production, where the answer still carries NO_DATE).
UNDATED = {
    "company_latest": "Each line names its own day.",
    "data_status": "A status report on the data sources, not market data.",
    "company_links": "Links to the company's own pages, not dated data.",
    "etf_search": "ETF directory listings have no observation date.",
    "search": "Search results (symbols and names), not dated data.",
    "series_search": "Search results (series IDs and names), not dated data.",
    "bank_rssd": "A directory lookup (bank identifiers), not dated data.",
    "bond_pricer": "A calculation on the price or yield you entered, not market data.",
    "earnings_release": "A filed document: its date is on the document.",
    "comps": "Yahoo Finance key statistics carry no date: these are Yahoo's current figures (asked again every hour).",
    "consensus": "Yahoo Finance gives its analyst consensus no date: these are its current figures.",
    "mbs_pricer": "A calculation on the pool and tranche inputs you entered, not market data.",
    "congress_start": "The choices the pickers open on, not dated data.",
    "congress_member_choices": "Members now in office, not dated data.",
    "congress_committee_choices": "Committees of the sitting Congress, not dated data.",
    "congress_committee_members": "Members now in office, not dated data.",
    "congress_member_committees": "Seats now held, not dated data.",
    "spending_start": "The choices the pickers open on, not dated data.",
    "spending_agency_choices": "The agencies there are, not dated data.",
    "spending_recipient_company": "The owner on its newest contracts, not dated data.",
}
# Which inputs a view taking a symbol, company or currency covers (P3-05; test_contract holds every such route to it):
#   global: any market; offline fixtures for a U.S. input and a non-U.S. one quoted in another currency (EUR, GBp, JPY).
#   us_only: U.S. sources (SEC, FINRA, FDIC/FFIEC, N-PORT, the Yahoo option chain); a non-U.S. listing answers not_covered.
#   set: a closed list of choices (coins, currency pairs, central banks, CUSIPs); anything else answers an input error.
COVERAGE = {
    **dict.fromkeys(("board", "chart", "company_links", "comps", "consensus", "consensus_revisions", "correlation", "earnings", "earnings_history",
                     "earnings_reports", "earnings_transcript", "factor_exposures", "factor_history", "financials", "fundamental_chart", "market_scatter", "news", "news_days", "news_price", "perf_bars", "performance", "risk_stats", "roic_dupont", "snapshot",
                     "valuation_bands", "vol_cone", "watchlist"), "global"),
    **dict.fromkeys(("bank_quality", "bank_rssd", "bond_curve", "bond_lookup", "compare", "debt_maturity_wall",
                     "earnings_release", "etf_overlap", "gex_strike", "key_developments", "short_volume", "schedule_13d", "form_144",
                     "bank_ndfi_mix", "bank_securitizations"), "us_only"),
    **dict.fromkeys(("bond_pricer", "crypto_perps", "crypto_vol", "fx_rate_diff", "ois_curves", "onchain_history", "policy_path", "policy_path_table"), "set"),
}
COVERAGE_PARAMS = ("symbol", "symbols", "symbol2", "company", "currency", "pair", "cusip")

# ---------------------------------------------------------------- column units and conventions (C5)
# COLUMNS[view] = {column: (unit, convention)}: what every number column of a view's rows holds, declared by hand from the
# code that produces it (never inferred from a name or a value). unit is one of UNITS; convention is a short text (scale,
# basis, quote convention) or None. scripts/tests/test_units.py holds every number column of every /x/* table to it.
UNITS = ("tonnes_per_day", "mn_tonnes", "pct", "fraction", "bp", "x", "usd", "usd_bn", "ccy", "ccy_bn", "index", "count", "days", "years", "ratio", "date", "text")
UNIT_MEANING = {
    "tonnes_per_day": "metric tonnes per day", "mn_tonnes": "millions of metric tonnes",
    "pct": "percent (5 = 5%)", "fraction": "fraction (0.05 = 5%)", "bp": "basis points", "x": "a multiple (times)",
    "usd": "U.S. dollars", "usd_bn": "billions of U.S. dollars", "ccy": "the currency the answer or the row names",
    "ccy_bn": "billions of the currency the answer or the row names", "index": "a level or a dimensionless number",
    "count": "a count", "days": "days", "years": "years", "ratio": "a dimensionless ratio (beta, Sharpe, convexity)", "date": "an ISO date or period", "text": "text as the source prints it",
}
_ROW = "per row: the row's own quote unit (a price in its currency; yield rows in percent, their changes in bp)"
_RET = "simple return over the horizon; the answer's convention says price or total return"
_BOARD = {
    "price": ("ccy", _ROW), "chg": ("ccy", "change from the previous close, " + _ROW), "chg_pct": ("fraction", "change from the previous close"),
    "w1": ("fraction", _RET), "m1": ("fraction", _RET), "m3": ("fraction", _RET), "ytd": ("fraction", _RET), "y1": ("fraction", _RET),
    "range52": ("pct", "position between the 52-week low (0) and high (100) close"),
    "pair_last": ("ccy", "quote currency per one unit of the base currency (USD/CAD 1.43 = 1.43 CAD per USD)"),
    "pair_pct": ("fraction", "change of the quote as written"), "pair_ytd": ("fraction", "change of the quote as written, this year"),
    "usd_pct": ("fraction", "the named currency against the U.S. dollar (+ = stronger)"),
    "usd_ytd": ("fraction", "the named currency against the U.S. dollar this year (+ = stronger)"),
    "low52": ("ccy", "52-week low close, " + _ROW), "high52": ("ccy", "52-week high close, " + _ROW),
}
_RISK = {
    "vol": ("pct", "annualised standard deviation of simple returns at the stated frequency"),
    "sharpe": ("ratio", "dimensionless: annualised excess return over the average 3-month T-bill / annualised volatility"),
    "max_dd": ("pct", "largest fall from a running high in the window (negative)"),
    "beta": ("ratio", "dimensionless: cov(asset, benchmark) / var(benchmark) on the same returns"),
    "ret_1y": ("pct", "return over the window on the answer's basis (price or total, see `basis`)"),
    "periods": ("count", "return periods used"),
}
_Y = ("pct", "yield, percent")
_CHG_BP = ("bp", "change in the yield, basis points")
_POLICY = "central-bank policy rate (New York Fed, ECB, BIS for the others); for the Fed the midpoint of its target range, for the ECB the deposit facility rate"
COLUMNS: dict[str, dict[str, tuple[str, str | None]]] = {
    "watchlist": _BOARD,
    "board": _BOARD,
    "comps": {
        "mcap_usd": ("usd_bn", "market capitalisation, billions of USD at the latest exchange rate"),
        "ev_usd": ("usd_bn", "enterprise value, billions of USD at the latest exchange rate"),
        "pe": ("x", "price / trailing 12-month EPS; blank when earnings are zero or negative"),
        "fwd_pe": ("x", "price / next fiscal year's consensus EPS; blank when that EPS is zero or negative"),
        "peg": ("x", "fwd_pe / (eps_growth x 100), the row's EPS growth (latest quarter against a year earlier) in percent; "
                     "blank when that growth is zero or negative"),
        "ev_ebitda": ("x", "EV / trailing EBITDA; blank when EBITDA is zero or negative, or above 200x (a source error)"),
        "ev_sales": ("x", "EV / trailing revenue; blank when revenue is zero or negative, or above 100x (a source error)"),
        "pb": ("x", "price / book value; blank when book value is zero or negative, or above 200x (a source error)"),
        "gross_margin": ("fraction", "trailing 12 months"), "ebitda_margin": ("fraction", "trailing 12 months"),
        "op_margin": ("fraction", "trailing 12 months"), "net_margin": ("fraction", "trailing 12 months"),
        "rev_growth": ("fraction", "latest quarter against a year earlier"), "eps_growth": ("fraction", "latest quarter against a year earlier"),
        "roe": ("fraction", "trailing 12 months"),
        "nd_ebitda": ("x", "net debt / trailing EBITDA (negative = net cash); blank when EBITDA is zero or negative"),
        "div_yield": ("fraction", "trailing dividend yield"), "beta": ("ratio", "dimensionless, against the local market (Yahoo)"),
        "ret_1y": ("fraction", "price return over the last twelve months"),
    },
    "snapshot": {
        "shares_outstanding": ("count", "shares outstanding (Yahoo company profile)"),
        "beta": ("ratio", "dimensionless, against the local market (Yahoo)"),
        "market_cap": ("ccy", "whole units of the answer's currency (the trading currency's major unit: GBP for a pence quote)"),
        "enterprise_value": ("ccy", "market cap + debt - cash, whole units of the answer's currency; Yahoo's figure with net debt "
                                    "converted from the reporting currency; blank for a bank"),
        **{k: ("ccy", "analysts' 12-month price target per share, in the row's target_currency as Yahoo names it")
           for k in ("target_mean", "target_low", "target_high")},
        "target_upside": ("fraction", "target_mean / last price - 1; blank when the target and the price are in different currencies"),
        "analysts": ("count", "analysts in the price-target consensus"),
    },
    "earnings_transcript": {"turn": ("count", "number of the turn in the call: it goes up when the speaker changes"),
                            "at": ("text", "time in the call, h:mm:ss")},
    "earnings_history": {"eps_est": ("ccy", "EPS per share, the answer's currency"), "eps_actual": ("ccy", "EPS per share, the answer's currency"),
                         "surprise": ("fraction", "(reported - consensus) / consensus"),
                         "move_2d": ("fraction", "close before the report to the close of the first session after it")},
    "consensus": {
        **{k: ("ccy", "per share, the answer's currency") for k in ("eps", "eps_low", "eps_high")},
        **{k: ("ccy", "whole currency units (not millions), the answer's currency") for k in ("rev", "rev_low", "rev_high")},
        **{k: ("count", "analysts") for k in ("eps_n", "rev_n", "up_30d", "down_30d", "up_7d", "down_7d")},
        "eps_growth": ("fraction", "against the same period a year earlier"), "rev_growth": ("fraction", "against the same period a year earlier"),
        "eps_chg_7d": ("fraction", "change of the EPS consensus over 7 days"), "eps_chg_30d": ("fraction", "change of the EPS consensus over 30 days"),
        "eps_chg_90d": ("fraction", "change of the EPS consensus over 90 days"),
    },
    "style_box": {k: ("fraction", "total return (distributions reinvested)") for k in ("value", "core", "growth")},
    "global_yields": {"m3": _Y, "y1": _Y, "y2": _Y, "y5": _Y, "y10": _Y, "y30": _Y, "slope_2s10s": ("bp", "10-year minus 2-year yield"),
                      "y10_chg_1m": _CHG_BP, "y10_chg_1y": _CHG_BP, "policy": ("pct", _POLICY),
                      "market10": ("pct", "last CNBC 10-year market yield, a different convention from the official yield"),
                      "market10_chg": ("bp", "that quote against CNBC's last completed close, dated in market10_vs")},
    "yield_curve_table": {"yield": _Y, "market": ("pct", "last CNBC market yield, a different convention from the official yield"),
                          **{f"y_{h}": _Y for h in ("1m", "3m", "6m", "1y", "2y", "5y")},
                          **{f"chg_{h}": _CHG_BP for h in ("1m", "3m", "6m", "1y", "2y", "5y")},
                          "maturity_years": ("years", "to maturity")},
    "policy_rates": {"rate": ("pct", _POLICY), "previous": ("pct", "rate before the last move"),
                     "last_move_bp": ("bp", "size of the most recent change"), "chg_1y": ("bp", "change over twelve months"),
                     "vs_us": ("bp", "policy rate minus the Fed's")},
    "policy_path_table": {
        "rate": ("pct", "expected average overnight rate over the period (EFFR for the Fed: trades near the target-range midpoint, "
                        "not the upper bound the calendar's Fed consensus quotes)"),
        "rate_1w": ("pct", "the same, on the path one week ago"), "rate_1m": ("pct", "the same, on the path one month ago"),
        "step": ("bp", "implied rate minus the previous period's"), "priced": ("pct", "step as a percent of a 25 bp move (+100 = one full hike)"),
        "cum_bp": ("bp", "cumulative move from the current overnight fixing"), "chg_1w": ("bp", "change against the path one week ago"),
        "chg_1m": ("bp", "change against the path one month ago"), "vs_policy": ("bp", "implied rate minus the current policy rate"),
        "trades": ("count", "trades for the period over the 14-day window"),
    },
    "cds_indices": {
        **{k: ("bp", "per row: spread in bp, or price per 100 for price-quoted indices (the row's unit column)")
           for k in ("level", "chg_1d", "chg_1w", "chg_1m", "low", "high")},
        "trades": ("count", "new trades that day"), "notional_mn": ("ccy", "millions of the row's currency"),
        "dropped": ("count", "off-market prints left out"),
    },
    "bond_lookup": {
        "coupon": ("pct", "annual coupon rate"),
        "price": ("usd", "clean price of the last reported sale, per 100 of par"),
        "price_chg": ("usd", "change against the previous sale, points per 100 of par"),
        "yield": ("pct", "FINRA's reported last-sale yield (yield to worst on callables), as reported"),
        "ytm": ("pct", "computed yield to maturity from the last-sale price: semiannual, 30/360, settled on the last trade date"),
        "ytc": ("pct", "computed yield to the first call date, call at 100 (par), same conventions as ytm"),
        "ytw": ("pct", "computed yield to worst: the lower of ytm and ytc (ytm for a bullet)"),
        "benchmark_date": ("date", "Treasury observation on or before the trade, at most seven calendar days earlier"),
        "benchmark_yield": ("pct", "U.S. Treasury par curve (H.15) linearly interpolated at the remaining maturity"),
        "g_spread": ("bp", "computed ytm minus benchmark_yield"),
        "g_basis": ("text", "how benchmark_yield was taken: interpolated, or the curve's end tenor when the maturity lies outside it"),
        "benchmark": ("text", "nearest on-the-run Treasury tenor, for reference only: not the G-spread's benchmark (benchmark_yield is)"),
        "ytw_basis": ("text", "which redemption gives the yield to worst, or why it is not computed"),
        "call_date": ("date", "FINRA's first call date"),
        "mod_duration": ("years", "modified duration, to maturity"), "convexity": ("ratio", "dimensionless, to maturity"),
        "dv01": ("usd", "price change for a 1 bp yield move, per 100 of par (dirty price)"),
    },
    "ois_curves": {
        "rate": ("pct", "par swap rate (zero: annually compounded zero rate), percent; fixed leg ACT/360"),
        "tenor_years": ("years", "tenor on an ACT/365F basis"), "tenor": ("text", "standard tenor node (1W ... 30Y)"),
        "maturity": ("date", "maturity implied by the tenor from the day it was priced"),
        "priced_on": ("date", "dissemination day of the trades that price the tenor"),
        "staleness_days": ("days", "curve date minus priced_on"), "curve_date": ("date", "the curve's freshest priced day"),
        "trades": ("count", "trades aggregated into the tenor"), "benchmark": ("text", "overnight index the swaps reference (SOFR, ESTR)"),
    },
    "chokepoint_monitor": {
        "tanker_tonnes": ("tonnes_per_day", "PortWatch estimated tanker trade volume, average over the latest 30 days"),
        **{k: ("count", "ships per day, average of the latest 30 days") for k in ("total", "tanker", "container", "dry_bulk")},
        "days": ("days", "days observed in the 30-day window, all ships"),
        "days_1y": ("days", "days of the window that also have an observation 365 days earlier, all ships"),
        **{k: ("fraction", "change against the same days a year earlier; blank under 20 matched days") for k in ("total_1y", "tanker_1y", "container_1y", "dry_bulk_1y")},
        **{k: ("fraction", "change against the Jan-Oct 2023 average") for k in ("total_pre", "tanker_pre", "container_pre")},
    },
    "gpr_table": {"latest": ("index", "Caldara-Iacoviello geopolitical risk index"), "avg_3m": ("index", "3-month average of the index"),
                  "vs_12m": ("fraction", "latest month against the previous 12 months"),
                  "vs_long_run": ("fraction", "3-month average against the average since 2000")},
    "bank_failures": {k: ("usd", "millions of U.S. dollars") for k in ("assets_mn", "deposits_mn", "est_loss_mn")},
    "rates_by_country": {"overnight": ("pct", "overnight interbank rate"), "m3": ("pct", "3-month interbank rate"), "y10": _Y,
                         "slope": ("bp", "10-year minus 3-month"), "y10_chg_1m": _CHG_BP, "y10_chg_1y": _CHG_BP},
    "fx_matrix": {**{c: ("ccy", f"price of one unit of the row currency in {c}") for c in ("USD", "EUR", "JPY", "GBP", "CHF", "CAD", "AUD", "NZD", "CNY")},
                  "chg_1d": ("fraction", "row currency against the U.S. dollar since the previous close (+ = stronger)"),
                  "ytd": ("fraction", "row currency against the U.S. dollar this year (+ = stronger)")},
    "country_monitor": {
        "gdp_yoy": ("fraction", "real GDP, quarter against the same quarter a year earlier (Eurostat, else OECD)"),
        "cpi_yoy": ("fraction", "national consumer price index, twelve-month change (IMF)"),
        "hicp_yoy": ("fraction", "harmonised index of consumer prices, twelve-month change (Eurostat; euro area: IMF when Eurostat has none)"),
        "unemp": ("fraction", "unemployment rate as a fraction of the labour force (Eurostat, else OECD harmonised; monthly, seasonally adjusted)"),
        "policy": ("pct", _POLICY), "m3": ("pct", "3-month bill yield, else 3-month interbank rate"),
        "y10": ("pct", "10-year government bond yield"), "slope": ("bp", "10-year minus 3-month bill yield"),
        "gdp_q": ("date", "quarter of the latest GDP growth figure"), "cpi_m": ("date", "month of the latest CPI figure"),
        "hicp_m": ("date", "month of the latest HICP figure"), "gdp_series": ("text", "the source series the GDP figure comes from"),
        "hicp_series": ("text", "the source series the HICP figure comes from"),
        "unemp_m": ("date", "month the unemployment figure is for"), "unemp_series": ("text", "the source series the unemployment figure comes from"),
        "unemp_vintage": ("date", "the release this figure is from: day Eurostat updated the series, or the OECD series was retrieved"),
        "policy_d": ("date", "date of the policy rate"), "rates_as_of": ("date", "date of the 10-year yield, and of the 3-month one unless rates_src says otherwise"),
        "rates_src": ("text", "daily or monthly; in brackets, older data or a 3-month interbank rate"), "rates_basis": ("text", "publisher and kind of the 10-year yield"),
    },
    "risk_stats": _RISK,
    "etf_overlap": {"weight_a": ("pct", "percent of the first fund's net assets (N-PORT)"),
                    "weight_b": ("pct", "percent of the second fund's net assets (N-PORT)"),
                    "overlap": ("pct", "the smaller of the two weights")},
    "roic_dupont": {"net_margin": ("pct", "net income / revenue"), "asset_turnover": ("x", "revenue / average total assets"),
                    "equity_multiplier": ("x", "average total assets / average equity"), "roe": ("pct", "net income / average equity"),
                    "tax_rate": ("pct", "income tax / pre-tax income, clipped to 0-35%"),
                    "nopat": ("ccy", "millions of the reporting currency"), "invested_capital": ("ccy", "average of the start and the end of the year, millions of the reporting currency"),
                    "roic": ("pct", "NOPAT / average invested capital")},
    "insider_buys": {
        "shares": ("count", "shares bought in the filing's open-market or private purchase lots (Form 4 code P), summed"),
        "price": ("usd", "share-weighted average purchase price: value_usd / shares"),
        "value_usd": ("usd", "sum over the filing's purchase lots of shares x price per share"),
        "lots": ("count", "purchase lots (code P rows) in the filing"),
    },
    "news_days": {
        "close": ("ccy", "closing price per share in the listing's trading currency; the latest price during a session"),
        "chg_pct": ("fraction", "close / the close before it - 1, price only"), "index_pct": ("fraction", "the home index over its own session of that day"),
        "times_usual": ("x", "the size of the move / the average size of the 20 daily moves before it"),
        "volume_ratio": ("x", "shares traded / the average of the 20 sessions before it"),
        "stories": ("count", "distinct press stories between the previous close and this one; blank for days the feeds no longer reach"),
    },
    "schedule_13d": {
        "pct_class": ("pct", "percent of the class the filer reports owning (cover page); blank before the structured format"),
        "shares": ("count", "shares the filer reports owning in aggregate (cover page); blank before the structured format"),
        "pct_prev": ("pct", "percent of the class in the same holder's filing before, within the last three years"),
        "pct_chg": ("pct", "percentage points against that filing"), "shares_chg": ("count", "shares against that filing, both restated for splits since"),
    },
    "form_144": {
        "shares": ("count", "shares the seller proposes to sell, as stated in the notice"),
        "value_usd": ("usd", "market value of those shares, as stated in the notice"),
        "price": ("usd", "value_usd / shares"),
        "pct_out": ("pct", "shares / shares outstanding, both as stated in the notice"),
        "sold_3m": ("count", "shares sold in the three months before the notice by all the sellers it lists (the seller and related persons), all classes together"),
    },
    "econ_calendar": {
        "date": ("date", "New York time"),
        "actual": ("text", "as the source prints it, with its own unit"),
        "consensus": ("text", "as the source prints it; for a Fed rate decision the upper bound of the target range "
                              "(policy_path shows the expected effective rate, near the range midpoint)"),
        "previous": ("text", "as the source prints it"), "revised_from": ("text", "as the source prints it"),
        "convention": ("text", "the quote convention of a row whose consensus is not self-explanatory (Fed: upper bound; ECB: main refinancing rate)"),
    },
    # structured credit (composite/credit/)
    "bank_ndfi_leaders": {
        "rank": ("count", "rank by loans to nondepository financial institutions, largest first"),
        "ndfi_bn": ("usd_bn", "loans to nondepository financial institutions (Call Report RC-C 9.a): consolidated where filed, else "
                              "domestic offices; FDIC thousands / 1e6"),
        "ndfi_domestic_bn": ("usd_bn", "the same, domestic offices only; FDIC thousands / 1e6"),
        "pct_loans": ("pct", "ndfi_bn / net loans and leases (FDIC LNLSNET)"),
        "pct_equity": ("pct", "ndfi_bn / total equity capital (FDIC EQ)"),
        "yoy_pct": ("pct", "change against four quarters earlier on the same basis; blank across the 2025 RC-C reclassification"),
        "date": ("date", "quarter-end report date"),
    },
    "bdc_soi": {
        "period": ("date", "quarter end of the schedule of investments"), "filed": ("date", "date the 10-Q or 10-K was filed"),
        "fair_value_bn": ("usd_bn", "total investments at fair value the company reports (InvestmentOwnedAtFairValue) / 1e9"),
        "cost_bn": ("usd_bn", "total investments at amortized cost the company reports (InvestmentOwnedAtCost) / 1e9"),
        "mark_pct": ("pct", "fair value / cost"),
        "unrealized_bn": ("usd_bn", "fair value - cost: net unrealized appreciation (+) or depreciation (-)"),
        "first_lien_pct": ("pct", "first-lien and unitranche loans, percent of fair value"),
        "junior_pct": ("pct", "second-lien, subordinated and unsecured debt, percent of fair value"),
        "equity_pct": ("pct", "common, preferred, warrants, fund and joint venture interests, percent of fair value"),
        "top10_pct": ("pct", "ten largest schedule lines, percent of fair value"),
        "spread_pct": ("pct", "mean contractual spread over the reference rate of floating-rate lines, by fair value"),
        "maturity_years": ("years", "mean time from the period end to maturity of debt lines, by fair value"),
        "due_3y_pct": ("pct", "debt lines maturing within three years of the period end, percent of dated fair value"),
        "holdings": ("count", "schedule lines used"),
        "schedule_pct": ("pct", "fair value of the schedule lines / reported total"),
    },
    "bank_ndfi_mix": {
        "drawn_bn": ("usd_bn", "loans outstanding (RC-C Memorandum 10), whole dollars from the call report / 1e9"),
        "undrawn_bn": ("usd_bn", "unused commitments (RC-L), whole dollars from the call report / 1e9"),
        "total_bn": ("usd_bn", "drawn + undrawn"), "share_pct": ("pct", "row total / total over all counterparty types"),
    },
    "bank_securitizations": {
        "principal_bn": ("usd_bn", "outstanding principal sold and securitized with servicing or recourse kept (RC-S); FDIC thousands / 1e6"),
        "dpd30_89_pct": ("pct", "30-89 days past due, percent of principal"),
        "dpd90_pct": ("pct", "90 days or more past due, percent of principal"),
        "chargeoff_ann_pct": ("pct", "net charge-offs (charge-offs - recoveries) year to date, annualized (Q1 x4, Q2 x2, Q3 x4/3), "
                                     "percent of principal"),
    },
    "mbs_pricer": {
        "price": ("usd", "price per 100 of face"), "yield": ("pct", "bond-equivalent cash-flow yield"),
        "wal": ("years", "weighted-average life of principal received"), "mod_duration": ("years", "static modified duration"),
        "convexity": ("ratio", "static convexity"), "loss_pct": ("pct", "principal written off, percent of original face"),
    },
    "earnings_calendar": {
        "report_date": ("date", "the company's reporting day as the source lists it"),
        "eps_consensus": ("ccy", "per share, in the row's currency; where it is blank the source names none (see the answer's note)"),
        "eps_actual": ("ccy", "per share, in the row's currency; where it is blank the source names none (see the answer's note)"),
        "eps_surprise": ("fraction", "(reported - consensus) / |consensus|"),
        "revenue_consensus": ("ccy", "the quarter, in the row's currency; where it is blank the source names none"),
        "revenue_actual": ("ccy", "the quarter, in the row's currency; where it is blank the source names none"),
        "revenue_surprise": ("fraction", "(reported - consensus) / |consensus|"),
        "market_cap": ("ccy", "in the row's mcap_currency (USD for U.S. listings, JPY for Japanese ones; blank elsewhere)"),
        "period_ending": ("date", "month the reported fiscal quarter ends (YYYY-MM)"),
        "sec_filed": ("date", "day a Form 8-K with item 2.02 (results) was filed; blank: none found near the report date, or not looked for"),
    },
}
COLUMNS["filing"] = {"n": ("count", "the line's place in its section"), "level": ("count", "level of a heading, 1 = highest")}
COLUMNS["fundamental_chart"] = {
    "period_ending": ("date", "end of the reported period"),
    "period_label": ("text", "fiscal period or latest twelve months"),
    "currency": ("text", "reporting currency"),
    **{k: ("ccy", "millions of the reporting currency") for k in ("revenue", "operating_income", "net_income")},
    "op_margin": ("fraction", "operating income / positive revenue"),
    "net_margin": ("fraction", "net income / positive revenue"),
    "revenue_yoy": ("fraction", "revenue change against the same fiscal period a year earlier, excluding LTM"),
    "revenue_qoq": ("fraction", "revenue change against the preceding contiguous quarter"),
}
COLUMNS["market_scatter"] = {
    "as_of": ("date", "latest local price observation"),
    "price_return": ("fraction", "local price change over the selected horizon, excluding dividends and FX"),
    **{k: COLUMNS["comps"][k] for k in ("pe", "fwd_pe", "ev_ebitda", "rev_growth", "op_margin", "net_margin", "roe", "mcap_usd")},
}
COLUMNS["factor_exposures"] = {
    **{k: ("ratio", f"regression slope of the monthly excess return on {what}") for k, what in (
        ("mkt", "the market minus the 1-month bill"), ("smb", "small minus big companies"), ("hml", "high minus low book-to-market"),
        ("rmw", "robust minus weak profitability"), ("cma", "conservative minus aggressive investment"), ("mom", "past winners minus past losers"))},
    "alpha": ("pct", "12 x the monthly intercept, percent a year"), "alpha_t": ("ratio", "intercept / its standard error"),
    "r2": ("ratio", "share of the variance of the monthly returns the six factors explain (0 to 1)"), "months": ("count", "monthly returns in the regression"),
    "to": ("date", "end of the last month used"),
}
COLUMNS["tic_foreign_holders"] = {
    "holdings_bn": ("usd_bn", "Treasury securities held at the end of the month (TIC)"),
    "share_pct": ("pct", "of the Grand Total of all foreign holders"),
    "chg_1m_bn": ("usd_bn", "holdings minus the month before"),
    "chg_12m_bn": ("usd_bn", "holdings minus the same month a year before"),
    "net_bn": ("usd_bn", "net purchases by foreigners in the month, long and short term"),
    "lt_net_bn": ("usd_bn", "net purchases of long-term Treasuries in the month"),
    "lt_valchg_bn": ("usd_bn", "valuation change of long-term holdings in the month"),
    "st_holdings_bn": ("usd_bn", "short-term Treasuries held at the end of the month"),
    "st_net_bn": ("usd_bn", "change in short-term holdings in the month, Treasury's estimate of net purchases"),
    "lt_holdings_bn": ("usd_bn", "long-term Treasuries held at the end of the month"),
}
COLUMNS["curve_butterflies"] = {
    "fly_bp": ("bp", "2 x middle yield - short yield - long yield"),
    "chg_1w_bp": ("bp", "change over a calendar week"), "chg_1m_bp": ("bp", "change over a calendar month"),
    "z_1y": ("ratio", "(latest - average) / sample standard deviation, daily figures of 1 year"), "z_3y": ("ratio", "the same over 3 years"),
    "short_pct": ("pct", "yield of the first maturity"), "belly_pct": ("pct", "yield of the middle maturity"), "long_pct": ("pct", "yield of the last maturity"),
}
COLUMNS["curve_carry"] = {
    "yield_pct": ("pct", "yield at the maturity"),
    **{f"roll_{h}_bp": ("bp", f"yield at the maturity - yield {h[:-1]} months shorter on the same curve") for h in ("3m", "12m")},
    **{f"carry_{h}_bp": ("bp", f"(yield - the curve's 1-year yield) x {h[:-1]} months / modified duration left") for h in ("3m", "12m")},
    **{f"total_{h}_bp": ("bp", f"roll-down + carry over {h[:-1]} months") for h in ("3m", "12m")},
    "roll_z_1y": ("ratio", "12-month roll-down against its own year of daily figures"), "roll_z_3y": ("ratio", "the same over 3 years"),
}
COLUMNS["fx_carry"] = {
    "carry": ("pct", "a year, long the currency against the dollar: -(F - S) / F (dollars per unit) or +(F - S) / F (units per dollar) x 360 or 365 / days"),
    "low": ("pct", "a year, lower bound of the middle half of the trades"), "high": ("pct", "a year, upper bound of the middle half of the trades"),
    "ois_carry": ("pct", "a year, the same formula on the forward covered interest parity gives from the two overnight index swap rates of the term"),
    "gap_bp": ("bp", "carry - OIS-implied carry"),
    "spot": ("ratio", "the median trade's spot, in the pair's own quote"), "forward": ("ratio", "the median trade's forward, in the pair's own quote"),
    "days": ("days", "from the pair's spot date to the forward's date, median trade"),
    "trades": ("count", "distinct trades of the term"),
}
_STU = "ending stocks / use of the marketing year; use = consumption + exports for a country, consumption alone for the world"
COLUMNS["crop_stocks_use"] = {"marketing_year": ("text", "marketing year, 2026/27"), **{k: ("pct", _STU) for k in (
    "world", "ex_china", "china", "us", "brazil", "argentina", "paraguay", "ukraine", "eu", "russia", "canada", "australia")}}
COLUMNS["crop_balances"] = {
    **{k: ("mn_tonnes", f"{k} of the marketing year") for k in ("production", "consumption", "exports")}, "stocks": ("mn_tonnes", "at the end of the marketing year"),
    "stocks_to_use": ("pct", _STU), "last_year": ("pct", "the same ratio a marketing year before"), "avg_5y": ("pct", "average ratio of the five marketing years before"),
    "chg": ("pct", "stocks_to_use minus last_year, percentage points"), "vs_avg": ("pct", "stocks_to_use minus avg_5y, percentage points"),
    "stocks_share": ("pct", "share of the world's ending stocks"),
}
_FAO = "FAO index, 2014-2016 = 100, nominal U.S. dollars"
COLUMNS["food_price_index"] = {"month": ("date", "month of the index"), **{k: ("index", _FAO) for k in ("food", "cereals", "oils", "meat", "dairy", "sugar")},
                               "food_mom": ("pct", "all food, change over one month"), "food_yoy": ("pct", "all food, change over twelve months")}
_WEEKLY = "in the row's unit (million barrels, or percentage points of capacity)"
COLUMNS["oil_scorecard"] = {
    "level": ("index", "latest week, million barrels or percent of capacity (the row's unit)"), "avg_5y": ("index", "average of the same week in the five years before, in the row's unit"),
    "low_5y": ("index", "lowest of those five, in the row's unit"), "high_5y": ("index", "highest of those five, in the row's unit"),
    "chg": ("index", "latest week minus the week before, " + _WEEKLY), "chg_avg": ("index", "average change of the same week in the five years before, " + _WEEKLY),
    "vs_avg": ("index", "latest week minus the five-year average, " + _WEEKLY), "vs_avg_pct": ("pct", "latest week / five-year average - 1, stocks only"),
    "vs_1y": ("index", "latest week minus the same week a year before, " + _WEEKLY), "week_ending": ("date", "last day of the latest week"),
}
COLUMNS["crypto_perps"] = {
    "mark": ("usd", "the contract's mark price, in dollars, USDT or USDC"),
    "funding_ann": ("pct", "a year: funding rate x 24 / hours covered x 365, not compounded; a coin's total averages its contracts by open interest"),
    "funding_pct": ("pct", "the funding rate over the hours it covers"), "hours": ("count", "hours the funding rate covers"),
    "basis_bp": ("bp", "(mark - index) / index, the venue's own index"),
    "oi_bn": ("usd_bn", "open interest, one side of each contract, USDT and USDC at one dollar"),
    "share_pct": ("pct", "of the coin's open interest on the venues that answered"),
}
_ONCHAIN = "in the row's unit (a multiple, USD mn, thousands of addresses, EH/s)"
COLUMNS["onchain_metrics"] = {
    "latest": ("index", "the latest UTC day, " + _ONCHAIN), "avg_7d": ("index", "mean of the 7 days to it, " + _ONCHAIN),
    "avg_30d": ("index", "mean of the 30 days to it, " + _ONCHAIN), "avg_1y": ("index", "mean of the 365 days to it, " + _ONCHAIN),
    "rank_1y": ("pct", "of the 365 days to it that are at or below it"), "date": ("date", "UTC day of the latest figure"),
}
COLUMNS["customs_duties"] = {
    "month": ("date", "month of the Monthly Treasury Statement"),
    "gross_bn": ("usd_bn", "customs duties received in the month"),
    "refunds_bn": ("usd_bn", "customs duties refunded in the month"),
    "net_bn": ("usd_bn", "gross receipts minus refunds in the month"),
    "fytd_gross_bn": ("usd_bn", "gross receipts since 1 October"),
    "fytd_refunds_bn": ("usd_bn", "refunds since 1 October"),
    "fytd_net_bn": ("usd_bn", "net receipts since 1 October"),
    "prior_fytd_net_bn": ("usd_bn", "net receipts over the same months of the fiscal year before"),
    "fytd_net_yoy": ("pct", "net receipts of the fiscal year to date against the same months a year before; blank unless both are above zero"),
    "fytd_gross_yoy": ("pct", "gross receipts of the fiscal year to date against the same months a year before"),
}
_COT_POSITION = {
    "net": ("count", "long - short contracts of the group, spread positions in neither side"),
    "pct_oi": ("pct", "net contracts / open interest x 100"),
    "chg_1w": ("count", "net contracts minus the report 7 days (give or take one) earlier"),
    "chg_1w_pp": ("pct", "net / open interest minus the same share a week earlier, percentage points"),
    "pctl_3y": ("pct", "share of the last 3 years' weekly net / open interest readings at or below the latest"),
    "pctl_5y": ("pct", "share of the last 5 years' weekly net / open interest readings at or below the latest"),
}
for _view, _groups in (("tff_positions", ("lev", "am", "dealer")), ("disagg_positions", ("mm", "prod", "swap"))):
    COLUMNS[_view] = {"oi": ("count", "open interest, contracts"), **{f"{t}_{k}": v for t in _groups for k, v in _COT_POSITION.items()}}

_LEG = "in the row's unit (dollars or cents per barrel, MMBtu, ounce, pound or bushel)"
COLUMNS["futures_term_structure"] = {
    "slope": ("pct", "(6M / front - 1) x 12 / months between the two deliveries x 100, percent a year; positive = contango"),
    "front": ("ccy", "nearest delivery month still trading, " + _LEG), "next": ("ccy", "the delivery month after the front, " + _LEG),
    "far": ("ccy", "delivery month nearest to six months after the front, " + _LEG),
    "spread": ("ccy", "front minus next, " + _LEG),
}


def column_unit(view: str, column: str) -> tuple[str, str | None] | None:
    """(unit, convention) declared for a view's column, or None when the view does not declare it."""
    return (COLUMNS.get(view) or {}).get(column)
NO_DATE_VIOLATION = "no data date: neither an as_of from the data nor a declared as_of_na reason (contract.UNDATED)"
_RATE_RE = re.compile(r"\b429\b|too many requests|rate.?limit", re.I)
_TIMEOUT_RE = re.compile(r"did not answer in time|timed? ?out\b|\btimeout\b|slow to answer the first request", re.I)
_INPUT_RE = re.compile(r"^(?:Click|Enter|Choose|Pick|Type|Select|Give|Provide|Please)\b|\bis required\b|^Bad parameters", re.I)
_NOT_COVERED_RE = re.compile(r"\bnot found\b|not covered|\bno (?:data|options|results|price history|filings?|quotes?)\b|covers U\.S\.|"
                             r"is not (?:supported|available) for|\bhas no\b|\bhas nothing for\b|\bunknown (?:symbol|ticker|series|country)", re.I)

_ISO = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")
_DATE_KEYS = ("as_of", "date", "period", "time", "datetime", "timestamp", "last_trade", "updated")
_ROW_LISTS = ("results", "rows", "data", "table", "points", "series")
_log = logging.getLogger("terminal.contract")
_logged: set = set()


class ContractViolation(Exception):
    """A view answered outside the envelope (raised only when TERMINAL_STRICT_CONTRACT=1, as in the offline tests)."""


def strict() -> bool:
    return os.environ.get("TERMINAL_STRICT_CONTRACT", "").strip() == "1"


def is_iso(v) -> bool:
    return isinstance(v, str) and bool(_ISO.match(v.strip()))


def latest_possible() -> str:
    """The latest day a data point can carry: tomorrow (a market east of here is already a day ahead). A later date is a
    maturity, a meeting or a release date, never an observation."""
    return (_dt.date.today() + _dt.timedelta(days=1)).isoformat()


FUTURE_DATE = "The newest date in this answer is still ahead, so it does not date the data."


def reader_date(as_of: str) -> str | None:
    """The date a footer may show for data dated `as_of`: never a day the reader has not reached. A quote taken in Tokyo or
    Sydney carries that market's date, and a rate set for tomorrow is published today: both are today's data here. None for
    a date no observation can carry (after tomorrow). An instant with its zone (a date, a time and an offset) is kept."""
    day, today = as_of.strip()[:10], (_dt.date.fromisoformat(latest_possible()) - _dt.timedelta(days=1)).isoformat()
    if day <= today or re.search(r"(?:Z|[+-]\d{2}:?\d{2})$", as_of.strip()[16:]):
        return as_of
    return today if day <= latest_possible() else None


def dated(out: dict) -> dict:
    """`out` with an as_of the reader can have reached (reader_date), or with the reason it has none."""
    if not is_iso(out.get("as_of")):
        return out
    shown = reader_date(out["as_of"])
    if shown == out["as_of"] or shown is None and strict():        # strict: enforce() raises on it
        return out
    return dict(out, as_of=shown) if shown else dict({k: v for k, v in out.items() if k != "as_of"}, as_of_na=FUTURE_DATE)


def newest(values) -> str | None:
    """The newest ISO date or datetime among values (anything else is ignored), or None."""
    return _newest(values)


def _newest(values) -> str | None:
    best = None
    for v in values:
        if is_iso(v):
            v = v.strip()
            if best is None or (v[:10], len(v), v) > (best[:10], len(best), best):
                best = v
    return best


def derive_as_of(out: dict) -> str | None:
    """The newest ISO date in a view's answer: its own as_of, row dates in its tables, or the x values of its chart."""
    if not isinstance(out, dict):
        return None
    if is_iso(out.get("as_of")):
        return out["as_of"].strip()
    cands = []
    for key in _ROW_LISTS:
        rows = out.get(key)
        if isinstance(rows, list):
            for r in rows[:5000]:
                if isinstance(r, dict):
                    cands += [r.get(k) for k in _DATE_KEYS]
    fig = out.get("figure") if isinstance(out.get("figure"), dict) else out
    traces = fig.get("data") if isinstance(fig, dict) else None
    if isinstance(traces, list):
        for t in traces:
            xs = t.get("x") if isinstance(t, dict) else None
            if isinstance(xs, list) and xs:
                cands += [xs[-1], xs[0]] + (xs if len(xs) <= 50 else [])
    limit = latest_possible()                     # a chart over maturities or meeting dates is not dated by them
    return _newest(c for c in cands if not (is_iso(c) and c.strip()[:10] > limit))


_CCY_CODE = re.compile(r"^(?:[A-Z]{3}|GBp)$")       # what an answer or a row names as its currency
CCY_BLANK_NOTE = "Amounts left blank: the source did not name their currency."


def ccy_unnamed(out, name: str | None) -> list[str]:
    """The amount columns of a view's table (columns.X_UNITS 'ccy' / 'ccy mn') that hold a number whose currency the
    answer does not name: 'ccy' needs the answer's own `currency`, 'ccy mn' the answer's or the row's."""
    if not name or not isinstance(out, dict) or not isinstance(out.get("results"), list):
        return []
    import columns                                  # terminal/columns.py (imported late: it is not part of composite)
    units = columns.X_UNITS.get("x_" + name) or {}
    cols = [c for c, u in units.items() if u in ("ccy", "ccy mn")]
    if not cols or _CCY_CODE.match(str(out.get("currency") or "")):
        return []
    bad = set()
    for r in out["results"]:
        if isinstance(r, dict):
            for c in cols:
                if r.get(c) is not None and not (units[c] == "ccy mn" and _CCY_CODE.match(str(r.get("currency") or ""))):
                    bad.add(c)
    return [c for c in cols if c in bad]


def finish(out: dict, name: str | None = None) -> dict:
    """A copy of a successful answer with as_of (or as_of_na) and status filled in. Never changes the cached object.
    as_of comes from the data; as_of_na from the view itself or, for a view listed in UNDATED, its declared reason."""
    add = {}
    unnamed = ccy_unnamed(out, name)
    if unnamed and not strict():                  # an amount in no named currency is blank with a note (strict: a violation)
        if name + ":ccy" not in _logged:
            _logged.add(name + ":ccy")
            _log.warning("view %s: amounts with no named currency left blank (%s)", name, ", ".join(unnamed))
        add["results"] = [dict(r, **{c: None for c in unnamed}) if isinstance(r, dict) else r for r in out["results"]]
        add["notes"] = list(out.get("notes") or []) + [CCY_BLANK_NOTE]
    if not is_iso(out.get("as_of")) and not out.get("as_of_na"):
        derived = derive_as_of(out)
        if derived:
            add["as_of"] = derived
        else:
            add["as_of_na"] = UNDATED.get(name or "", NO_DATE)
    if "status" not in out:
        add["status"] = "stale" if out.get("stale") else "ok"
    have = add.get("notes") or out.get("notes")
    notes = [str(out[k]) for k in ("stale", "cached", "delayed") if out.get(k)]
    if not have:
        if notes:
            add["notes"] = notes
    elif isinstance(have, list) and any(n not in have for n in notes):   # a view's own notes (a partial answer) keep these too
        add["notes"] = have + [n for n in notes if n not in have]
    return dated(dict(out, **add) if add else out)


def violations(out, name: str | None = None) -> list[str]:
    """Why an answer is outside the success envelope (empty when it is inside). With the view's name, also an amount
    column ('ccy' / 'ccy mn' in columns.X_UNITS) holding numbers whose currency the answer does not name."""
    if not isinstance(out, dict):
        return [f"answer is a {type(out).__name__}, not an object"]
    v = []
    srcs = out.get("sources")
    if not isinstance(srcs, list) or not srcs:
        v.append("sources missing or empty")
    elif not all(isinstance(s, dict) and s.get("name") and {"name", "detail", "url"} <= set(s) for s in srcs):
        v.append("a source is not {name, detail, url}")
    if not is_iso(out.get("as_of")) and not (isinstance(out.get("as_of_na"), str) and out["as_of_na"].strip()):
        v.append("neither an ISO as_of nor an as_of_na reason")
    elif not is_iso(out.get("as_of")) and out.get("as_of_na") == NO_DATE:
        v.append(NO_DATE_VIOLATION)
    elif is_iso(out.get("as_of")) and out["as_of"].strip()[:10] > latest_possible():
        v.append(f"as_of {out['as_of'].strip()} is in the future (a maturity or an event date, not a data date)")
    if "status" in out and out["status"] not in STATUSES:
        v.append(f"status {out['status']!r} is not one of {', '.join(STATUSES)}")
    if "notes" in out and not (isinstance(out["notes"], list) and all(isinstance(n, str) for n in out["notes"])):
        v.append("notes is not a list of text")
    unnamed = ccy_unnamed(out, name)
    if unnamed:
        v.append(f"amounts in {', '.join(unnamed)} but the answer names no currency")
    return v


_declared: dict = {}


def undeclared(out, name: str) -> list[str]:
    """The row fields of a view's table that its card does not declare (xwidgets.py): the page would show them under a name
    made from the field ("Key"). A field for the terminal's own use is declared with hide=True, or starts with "_"."""
    if not isinstance(out, dict) or not isinstance(out.get("results"), list):
        return []
    if not _declared:
        import xwidgets                             # terminal/xwidgets.py (imported late: it is not part of composite)
        for w in xwidgets.widgets().values():
            cols = w["data"]["table"].get("columnsDefs")
            if w["type"] == "table" and cols and w["endpoint"].startswith("/x/"):
                view = w["endpoint"][3:].split("?")[0]
                _declared[view] = _declared.get(view, frozenset()) | {c["field"] for c in cols}
    known = _declared.get(name)
    if known is None:
        return []
    return sorted({k for r in out["results"] if isinstance(r, dict) for k in r if not str(k).startswith("_")} - known)


def enforce(name: str, out) -> None:
    """Raise (strict mode) or log once per view when an answer is outside the envelope."""
    v = violations(out, name)
    if not v:
        return
    if strict():
        raise ContractViolation(f"view {name}: " + "; ".join(v))
    if name not in _logged:
        _logged.add(name)
        _log.warning("view %s answered outside the envelope: %s", name, "; ".join(v))


def enforce_declared(name: str, fn, out) -> None:
    """Strict mode: a table of ours that returns a field its card does not declare raises. A stand-in view written inside a
    test (fn of the script itself) is not one of ours."""
    extra = undeclared(out, name) if strict() and getattr(fn, "__module__", "") != "__main__" else []
    if extra:
        raise ContractViolation(f"view {name}: row fields {', '.join(extra)} are not declared in xwidgets.py")


def enforce_finite(name: str, out) -> None:
    """Strict mode: a NaN or Inf anywhere in a view's answer raises (in production the server scrubs it to null and
    logs the view once, server.py _dumps_strict)."""
    if not strict():
        return
    from .num import nonfinite_path
    where = nonfinite_path(out)
    if where:
        raise ContractViolation(f"view {name}: non-finite number at {where}")


def kind_of(exc) -> str:
    """The one place an error is classified: the kind the raiser gave, else read once from its message."""
    k = getattr(exc, "kind", None)
    if k in ERROR_KINDS:
        return k
    m = str(exc)
    if _RATE_RE.search(m):
        return "rate_limited"
    if _TIMEOUT_RE.search(m):
        return "timeout"
    if _INPUT_RE.search(m):
        return "input"
    if _NOT_COVERED_RE.search(m):
        return "not_covered"
    return "upstream"


def error_body(kind: str, message: str, *, retryable: bool | None = None, retry_after: float | None = None,
               sources: list | None = None, **extra) -> dict:
    """The one error object every non-2xx answer carries."""
    kind = kind if kind in ERROR_KINDS else "internal"
    err = {"kind": kind, "message": str(message), "retryable": bool(kind in RETRYABLE_KINDS if retryable is None else retryable)}
    if retry_after is not None:
        err["retry_after"] = max(0, int(round(float(retry_after))))
    return {"error": err, "detail": str(message), "sources": list(sources or []), **extra}


def with_error(code: int, obj: dict) -> dict:
    """Give an error answer built elsewhere ({detail, ...}) the shared error object, keeping its other fields."""
    if not isinstance(obj, dict) or isinstance(obj.get("error"), dict):
        return obj
    message = str(obj.get("detail") or "Request failed.")
    kind = KIND_BY_STATUS.get(code, "internal" if code >= 500 else "input")
    rest = {k: v for k, v in obj.items() if k not in ("detail", "error")}
    return {**error_body(kind, message, sources=rest.pop("sources", None)), **rest}


def target(fn):
    """The function a lazy view wrapper calls (its signature is the one parameters are checked against)."""
    t = getattr(fn, "_target", None)
    if t:
        return getattr(importlib.import_module(t[0]), t[1])
    return fn


def bad_params(fn, params: dict) -> str | None:
    """Why these parameters do not fit the view's signature (None when they do)."""
    try:
        sig = inspect.signature(target(fn))
    except (TypeError, ValueError):
        return None
    try:
        sig.bind(**params)
    except TypeError as e:
        return str(e)
    return None


# ---------------------------------------------------------------- time budgets: one table for the server and the browser
# Seconds a request may take on the server. The browser waits CLIENT_MARGIN_S longer (served by /api/config), so a view
# always answers (data, partial, or a typed timeout) before the card gives up. A /x/ view runs under a deadline (dispatch):
# every outbound call is cut to the time left, so a slow source makes the answer partial instead of the card time out.
CLIENT_MARGIN_S = 5
DEFAULT_BUDGET_S = 40
SLOW_BUDGET_S = 65                 # slow public datasets (OECD, IMF, BLS, SEC...), files, options chains
_SLOW_VIEWS = ("global_yields", "country_monitor", "policy_path", "yield_curves", "yield_curve_table", "rate_history", "rates_by_country", "compare",
               "earnings_release", "valuation_bands", "roic_dupont", "ratios", "capital_alloc", "gex_strike", "vol_cone", "debt_maturity_wall", "etf_overlap",
               "correlation", "risk_stats", "fx_rate_diff", "factor_exposures", "factor_history", "key_developments", "sp500_multiples", "financials", "fundamental_chart",
               "short_volume", "insider_buys", "earnings_calendar", "credit_holders", "abs_pipeline", "bank_ndfi_leaders", "bdc_soi",
               "bank_ndfi_mix", "bank_securitizations", "segments", "segment_chart",
               "filer_13f", "holders_13f", "top_holders", "holder_moves", "insider_people", "insider_trades", "insider_flow", "ownership", "form_144", "offerings", "late_filings", "deals_activism",
               "congress_bills", "congress_start", "congress_schedule", "congress_vote", "congress_vote_members",
               "spending_new", "spending_by", "spending_recipients", "spending_listed", "spending_recipient", "spending_recipient_history", "spending_recipient_awards", "spending_start",
               "crop_stocks_use", "crop_balances")
_FAST_VIEWS = ("board", "watchlist", "perf_bars", "performance", "style_box", "snapshot", "comps", "news", "fx_matrix", "fx_moves",
               "fx_trend", "crypto_vol", "cds_indices", "mbs_pricer")
ROUTE_BUDGETS = {
    "default": DEFAULT_BUDGET_S,
    "files": SLOW_BUDGET_S,
    # /x/<view>
    "views": {**{v: SLOW_BUDGET_S for v in _SLOW_VIEWS}, "chart": 55, "heatmap": 55, "market_scatter": 55, **{v: 25 for v in _FAST_VIEWS}},
    # backend routes the page calls directly (first match wins); the regexes are valid in Python and JavaScript
    "backend": [
        (r"/api/v1/(?:cboe/options/|derivatives/options/chains)\b", SLOW_BUDGET_S),
        (r"[?&]provider=(?:oecd|imf|eia|bls|sec|cftc|usda|fred|congress_gov|famafrench|us_treasury|federal_reserve|ecb)(?:&|$)", SLOW_BUDGET_S),
        (r"/api/v1/(?:oecd|imf|eia|bls|sec|cftc|usda|uscongress|ustreasury|federal_reserve|ecb|famafrench|jodi)/", SLOW_BUDGET_S),
        (r"[?&]provider=(?:yfinance|cboe|tmx|nasdaq|deribit|finviz)(?:&|$)", 25),
        (r"/api/v1/(?:yfinance|cboe|tmx|nasdaq|deribit|finviz)/", 25),
    ],
}


def budget_for(view: str) -> float:
    """Seconds the view may take on the server."""
    return float(ROUTE_BUDGETS["views"].get(view, ROUTE_BUDGETS["default"]))


def client_budgets() -> dict:
    """The browser's per-route timeouts in milliseconds (server budget + CLIENT_MARGIN_S), for /api/config."""
    ms = lambda s: int((s + CLIENT_MARGIN_S) * 1000)  # noqa: E731
    return {"default_ms": ms(ROUTE_BUDGETS["default"]), "files_ms": ms(ROUTE_BUDGETS["files"]),
            "views": {k: ms(v) for k, v in ROUTE_BUDGETS["views"].items()},
            "patterns": [[p, ms(s)] for p, s in ROUTE_BUDGETS["backend"]]}


_DEADLINE = contextvars.ContextVar("view_deadline", default=None)
PLACE = contextvars.ContextVar("view_place", default=None)          # admission.Place of the view running in this context
FETCHING = contextvars.ContextVar("cache_fetch", default=False)     # inside a cache's fetch, which other requests may be waiting for
DEADLINE_RESERVE_S = 1.0           # kept back from every outbound call to build and send the answer


def set_deadline(seconds: float):
    """Start a deadline `seconds` from now for the request running in this context (an earlier one already running is
    kept); returns the token to reset it."""
    new = time.monotonic() + float(seconds)
    cur = _DEADLINE.get()
    return _DEADLINE.set(new if cur is None else min(cur, new))


def stopping() -> bool:
    """True when nobody waits for the view running here any more and it was asked to wind down (admission.py): no new fetch
    starts. Never true inside a cache's fetch, whose answer others may be waiting for."""
    place = PLACE.get()
    return place is not None and place.stop and not FETCHING.get()


def time_left(cap: float | None = None) -> float | None:
    """Seconds an outbound call or a wait may still take under the request's deadline (minus the reserve), at most cap.
    None when no deadline is running and no cap is given (background work: the caller's own timeouts apply)."""
    if stopping():
        return 0.0
    dl = _DEADLINE.get()
    if dl is None:
        return cap
    left = dl - time.monotonic() - DEADLINE_RESERVE_S
    return left if cap is None else min(cap, left)
