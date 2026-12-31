"""Composite market views for the Terminal UI.

Everything here is computed from the two local OpenBB backends (V5, default
port 6900; V4, default 6901) plus a few keyless public sources (BIS policy
rates, FRED's public CSV download, GPR, IMF PortWatch).
Standard library only. Results are cached in memory for a few minutes; slow or
rate-limited sources (OECD, BIS, FRED, EIA, SEC facts, curves) also on disk in local/cache/."""

from __future__ import annotations

import importlib

import time as time

from .core.http import (  # noqa: F401
    V5, V4, CompositeError, http_json, _which, api_full, api, src, uniq_sources, YAHOO_URL, yahoo_source,
    _SSL, _ssl_context, BROWSER_UA, PYTHON_UA, _download, _RETRY_DELAYS, _transport,
    PROVIDERS, provider_of, fetch, reset_outbound, cooling, OUTSIDE, OutsideCaller, CallerGone, check_caller, lane, take, outside_lane,
    background,
)
from .core.cache import (  # noqa: F401
    CACHE_DIR, _cache, _locks, _guard, cached, _backoff, disk_name, _STALE_SINCE, _STALE_NOTES, _SWR_NOTES, _CtxPool,
    _CfShim, cf, _note_stale, _note_stale_ts, _note_swr_ts, _age_text, stale_text, cached_text, mtl_time, cached_disk,
    _write_json, cached_complete, _curve_store, reset_runtime_caches, LRUDict, LRUSet, STATE_CAP, NEG_TTL, _neg, _mono,
    cache, Partial, PARTIAL_HOLD, _PARTIAL_NOTES, note_partial, partial_from, partial_text, _collect, _serve,
    _FALLBACK_NOTES, note_fallback, SharedPool,
)
from .core.num import (  # noqa: F401
    num, finite, banded, in_band, band_note, note_blank, nonfinite_path, BANDS, Band, PLACEHOLDERS, _BLANK_NOTES,
)
from .core.dates import (  # noqa: F401
    minus_months, HORIZON_MONTHS, horizon_date, RANGE_YEARS, DAILY_RANGES, MONTHLY_RANGES,
    QUARTERLY_RANGES, ANNUAL_RANGES, range_start, freq_of, FREQ_RANGES, _month_start, _period_date,
    _next_month, _quarter, _date_span, _today,
)
from .core.series import (  # noqa: F401
    _at_or_before, _base, _ret, _diff_bp, total_return, _num_or_none, _nearest, _pick, _interp, _latest,
    _split, _yoy, yoy_difference, transform_unit, _rolling, _sma, drawdown, _big, _num, _pc,
)
from .core.figures import (  # noqa: F401
    PALETTE, INK, UP, DOWN, _layout, _note, RECESSION_FILL, recession_periods, _recessions,
    add_recession_shading, SHADE_OPTIONS,
)
from .markets import cboe  # noqa: F401
from .markets.prices import (  # noqa: F401
    PriceHistory, day_base, day_return, unknown_day_base, no_day_change, futures_prev_from_chart, _fetch_futures_prev, _fetch_history, HIST_TTL, HIST_STALE_TTL, PARTIAL_TTL, _HIST_REVALIDATING,
    _HIST_LOCKS, _hist_lock, _sym_hist_path, _sym_hist_load, _sym_hist_pc, _sym_hist_save, _sym_hist_get, _bg_refresh_history, history, moves, no_contract,
    PRICE_ONLY, INDEX_BASIS, is_security, returns_basis, CONVENTION, CONVENTION_SHORT, YIELD_SYMBOLS, is_yield,
    fx_pair, fx_pair_label, _invert, _usd_rates, _ohlc,
)
from .markets.boards import (  # noqa: F401
    BOARDS, BOARD_OPTIONS, _resolve_board, board, null_warning, STALE_ROW_DAYS, _mark_stale,
    _with_convention, BP_FMT, HORIZONS, currency_view, FUTURES_UNITS, FUTURES_DECIMALS, price_decimals, _quote_row,
    _labels, performance, perf_bars, STYLE_BOX, style_box, BOARD_LABELS, STARTER_WATCHLIST, watchlist,
    FX_MATRIX, FX_MATRIX_PAIRS, fx_matrix,
)
from .markets.fx import FX_MAJORS, _usd_values, _own_strength, fx_changes, fx_moves, fx_trend  # noqa: F401
from .markets.chart import CHART_VIEWS, chart  # noqa: F401
from .rates.curve_sources import (  # noqa: F401
    COUNTRIES, CURVE_SOURCES, CURVE_URLS, CURVE_SHORT, CURVE_KIND, curve_label, FRED_CURVE, curve_source,
    _src_fred_us, COUNTRY_OPTIONS, PLAIN_COUNTRY_OPTIONS, TENORS, CURVE_DAYS, _curve_since, _curve_fetch,
    _src_buba, _src_mof, BOC_SERIES, _src_boc, RIKS_SERIES, _src_riks, _xlsx_rows, _src_boe,
    _src_tesouro, _src_oecd, HIST_SOURCES, _backend_curve, CURVE_FEEDS, _src_treasury, _src_feed,
)
from .rates.curves import (  # noqa: F401
    curves, comparison_date, _max_gap, compare_target, _us_fallback, yield_curves, yield_curve_table,
    _curve_table, G10_KEYS, global_yields, market_quotes, quote_time, sessions_behind, is_late,
)
from .rates.policy import (  # noqa: F401
    ISO_NAMES, POLICY_OPTIONS, EURO_MEMBERS, BIS_SOURCE, _bis_rates, _bis_policy, _bis_policy_daily,
    DAILY_POLICY_MAX_AGE, _policy_series, _policy_row, policy_rates, _policy_history_points,
    policy_rate_history, FED_SOURCE, ECB_SOURCE, _fed_target, _ecb_dfr, _policy_feeds, policy_sources, rate_text,
)
from .rates.oecd import (  # noqa: F401
    _oecd_series, _oecd_latest, OECD_ALIAS, DURATIONS, _oecd_key, FRED_MEI, FRED_MEI_PREFIX, oecd_source,
    _fred_mei, FALLBACK_OECD, FALLBACK_US_CURVE, DAILY_10Y, _daily_10y, rate_history, _month_ago, STALE_MONTHS, LEG_NAMES,
    _rate_rows, rates_by_country,
)
from .rates.yield_chart import sources_for as yield_sources_for  # noqa: F401
from .macro.sets import MACRO_SETS, MACRO_CATEGORY, MACRO_OPTIONS, SOURCE_NAMES, CALC_TEXT  # noqa: F401
from .macro.sources import (  # noqa: F401
    _fred, _fred_csv, _fred_points, _eia_key, _eia_one, CALCS, _series, _fred_any, _eia_url,
    series_source, _ecb_one, parse_ecb_csv, ECB_FLOWS,
)
from .macro.views import (  # noqa: F401
    seasonal_bucket, _seasonal, macro_chart, MONITOR, MONITOR_LABELS, _imf_cpi, IMF_ISO3, _imf_key,
    _oecd_all, _oecd_for, country_monitor, IMF_CPI_SOURCE, cpi_history,
)
from .macro.eurostat import SOURCES as EUROSTAT_SOURCES, latest as _eurostat_latest  # noqa: F401
from .geo.gpr import _gpr, GPR_NAMES, gpr_table  # noqa: F401
from .geo.shipping import PORTWATCH_FIELDS, _chokepoints, CHOKEPOINT_ORDER, chokepoint_monitor  # noqa: F401
from .equity.lookup import TYPE_NAMES, MINOR_UNITS, _syms, non_us_listing, us_only, search, etf_search, META_TTL, _meta, _first, snapshot  # noqa: F401
from .equity.comps import (  # noqa: F401
    _slug, _norm_name, _profiles, _yahoo_recs, _peers, PEERS_MAX, COMP_FIELDS, _METRICS, _ev_parts, _ev_figures, comps, is_bank, BANK_NA,
)
from .equity.earnings import (  # noqa: F401
    EARN_PERIODS, _STORE_LOCK, _est_raw, _report_info, _timing_from_acceptance, _earnings_release,
    _filing_documents, RELEASE_EXHIBITS, release_exhibit, _last_price, _consensus_store, _f, _surprise, _eps_surprise, _cons, _two_day, _yahoo_q0_is,
    _saved_cons, _yahoo_quarter_chart, _summary_revenue, _opt_leg_price, _parse_option_chain,
    _implied_move, _options_chain, _earn_model, _eps_txt, _pct_txt, _range_txt, _earn_sources,
    earnings_call_link, earnings, earnings_reports, earnings_release, earnings_history, consensus,
    _parse_fiscal_month, _nasdaq_forecast, _count, _iso_date, _fmt_month_year, _period_key, _yahoo_period_label,
    _yahoo_history_basis, _yahoo_q0_stale, _cross_check_consensus, _nasdaq_peer, _peek_yahoo_est, _nasdaq_rows,
    _named_ccy, _pick_basis, _trend_off, _yahoo_basis_figures,
)
from .equity.filings import (  # noqa: F401
    COMPARE_GROUPS, GROUP_OPTIONS, FACTS, FACT_OPTIONS, _facts, DERIVED, MEASURES, MEASURE_OPTIONS,
    _period_pts, ratio_pct, combine, yoy_pct, compare,
)
from .equity.financials import (  # noqa: F401
    financials, ltm as financials_ltm, mrq as financials_mrq, line_kind as statement_line_kind,
    static_sources as financials_sources, view as financials_view,
)
from .equity.ratios import METRICS as _ratio_metrics
from .equity.short_volume import short_volume, static_sources as short_volume_sources  # noqa: F401
from .status import BACKEND_NAMES, _patch_status_md, data_status  # noqa: F401
from .warm import _safe, warm, warm_status  # noqa: F401
from .core import contract as _contract
from .core.contract import kind_of, time_left, newest as newest_date  # noqa: F401

def dispatch(name, params, fn=None):
    """Run a view and answer inside the envelope of core/contract.py (sources, as_of or as_of_na, status, notes).
    fn: a private variant of the view, which no /x/ route names (server.py _run_view)."""
    fn = fn or ROUTES.get(name)
    if fn is None:
        raise CompositeError(f"Unknown view '{name}'.", kind="input", status=404)
    why = _contract.bad_params(fn, params)
    if why:
        raise CompositeError("Bad parameters for this view: " + why[:200], kind="input", status=400)
    notes, swr_notes, missing, subs, blanks = [], [], [], [], []
    token = _STALE_NOTES.set(notes)
    blank_token = _BLANK_NOTES.set(blanks)
    swr_token = _SWR_NOTES.set(swr_notes)
    part_token = _PARTIAL_NOTES.set(missing)
    fb_token = _FALLBACK_NOTES.set(subs)
    dl_token = _contract.set_deadline(_contract.budget_for(name))       # every outbound call is cut to the time left
    try:
        out = _serve(fn(**params))                      # a view that returns a Partial reports it directly
    finally:
        _contract._DEADLINE.reset(dl_token)
        _BLANK_NOTES.reset(blank_token)
        _FALLBACK_NOTES.reset(fb_token)
        _PARTIAL_NOTES.reset(part_token)
        _SWR_NOTES.reset(swr_token)
        _STALE_NOTES.reset(token)
    if not isinstance(out, dict):
        out = {"results": out}
    if missing or subs:                                 # never presented as the whole answer from the usual sources
        prior = out.get("status")
        new = "partial" if missing else "fallback"
        out = dict(out, status=new if prior in (None, "ok", "stale") or (missing and prior == "fallback") else prior,
                   notes=list(out.get("notes") or []) + ([partial_text(missing)] if missing else []) + subs)
    if blanks:                                          # implausible figures left blank: said, status unchanged
        have = list(out.get("notes") or [])
        out = dict(out, notes=have + [b for b in blanks if b not in have])
    if not out.get("sources"):
        out = dict(out, sources=static_sources(name, params))       # the cached object itself is never changed
    if isinstance(out, dict) and notes:
        out = dict(out, stale=stale_text(notes))
    elif isinstance(out, dict) and swr_notes:
        out = dict(out, cached=cached_text(swr_notes))
    if isinstance(out, dict) and name in DELAYED_VIEWS and "delayed" not in out and _asks_yahoo(name, params):
        out = dict(out, delayed=DELAYED_YAHOO)          # HANDOFF P2: live prices from a free feed say they are delayed
    _contract.enforce_finite(name, out)                 # strict mode: a NaN/Inf reaching the serializer is a defect
    if "_frame" in out or "_message" in out:            # a frame card's answer: server.py shapes it
        return out if out.get("as_of") or out.get("as_of_na") else dict(out, as_of_na=_contract.UNDATED.get(name, _contract.NO_DATE))
    out = _contract.finish(out, name)
    _contract.enforce(name, out)
    _contract.enforce_declared(name, fn, out)
    return out

DELAYED_VIEWS = {"board", "futures_term_structure", "watchlist", "fx_matrix", "fx_moves", "fx_trend", "chart", "snapshot", "perf_bars", "performance", "comps", "market_scatter"}

DELAYED_YAHOO = "Delayed prices from Yahoo Finance (free feed, not real time)"

def _chart_symbols(p):
    return _syms(p.get("symbol") or "^GSPC", 1) + _syms(p.get("compare"), 7)

def _asks_yahoo(name, params):
    """A chart of FRED series or sovereign yields only has no Yahoo price to call delayed."""
    return name != "chart" or any(not s.startswith(("FRED:", "YIELD:")) for s in _chart_symbols(params))

def static_sources(name, params=None):
    """The sources a view uses for these parameters, worked out without fetching anything (for a card whose request failed,
    and for the offline check that every card names a real source)."""
    p = params or {}
    name = str(name)
    if name in ("board", "perf_bars"):
        syms = [s for _, items in _resolve_board(p.get("preset") or ("us_equity" if name == "board" else "us_sectors"), p.get("symbols")) for _, s in items]
        return cboe.sources(syms)
    if name == "performance":
        syms = list(_labels(p["preset"], None)) if p.get("preset") and not p.get("symbols") else _split(str(p.get("symbols") or "^GSPC,^NDX,^DJI").replace(";", ","))
        return [yahoo_source(syms)]
    if name == "style_box":
        return [yahoo_source([s for _, row in STYLE_BOX for s in row], "Russell style ETFs, delayed daily closes")]
    if name == "fx_matrix":
        return [yahoo_source(list(FX_MATRIX_PAIRS.values()), "currency quotes")]
    if name in ("fx_moves", "fx_trend"):
        return [yahoo_source([s for s in FX_MAJORS.values() if s], "currency quotes; closes at 17:00 New York")]
    if name == "watchlist":
        return [yahoo_source(_syms(p.get("symbols") or STARTER_WATCHLIST, 80))]
    if name in ("financials", "fundamental_chart"):
        return financials_sources(p)
    if name == "short_volume":
        return short_volume_sources(p)
    if name == "earnings_release":
        return [src("SEC", "earnings releases: Form 8-K, Item 2.02", "https://www.sec.gov/edgar/search/")]
    if name == "consensus" and str(p.get("source") or "").strip().lower() == "nasdaq":
        return [src("Nasdaq", "Zacks consensus EPS forecast (up to 4 fiscal years and 5 quarters)", "https://www.nasdaq.com/market-activity/earnings")]
    if name in ("earnings", "earnings_history", "consensus", "consensus_revisions", "earnings_reports"):
        return [src("Yahoo Finance", "consensus estimates, reported EPS and revenue, prices", YAHOO_URL)] + \
            ([src("Nasdaq", "report timing and fiscal quarter (earnings calendar)", "https://www.nasdaq.com/market-activity/earnings"),
              src("SEC", "earnings release: Form 8-K, Item 2.02", "https://www.sec.gov/edgar/search/")] if name == "earnings" else [])
    if name in ("comps", "snapshot", "search", "etf_search"):
        return [src("Yahoo Finance", "company profile, quote, valuation and consensus" if name not in ("search", "etf_search") else "symbol search", YAHOO_URL)]
    if name == "series_search":
        return [src("FRED", "series search", "https://fred.stlouisfed.org/")]
    if name == "chart":
        syms = _chart_symbols(p)
        yahoo = [s for s in syms if not s.startswith(("FRED:", "YIELD:"))]
        return ([yahoo_source(yahoo)] if yahoo else []) + [series_source(s[5:]) for s in syms if s.startswith("FRED:")] + \
            uniq_sources(x for s in syms if s.startswith("YIELD:") for x in yield_sources_for(s, p.get("source")))
    if name == "macro_chart":
        custom = _split(p.get("series"))
        ids = [s if ":" in s else s.upper() for s in custom[:8]] if custom else [i[1] for i in MACRO_SETS.get(p.get("preset") or "credit_spreads", (0, 0, 0, []))[3]]
        if str(p.get("transform") or "").lower() == "seasonal" or (not custom and MACRO_SETS.get(p.get("preset") or "", (0, 0, None))[2] == "seasonal" and not p.get("transform")):
            ids = ids[:1]
        return uniq_sources(series_source(i) for i in ids)
    if name in ("yield_curves", "yield_curve_table"):
        cs = _split(p.get("country") or ("united_states,euro_area,united_kingdom,japan" if name == "yield_curves" else "united_states"))
        cs = cs[:4] if name == "yield_curve_table" else cs
        return uniq_sources(curve_source("fred" if (COUNTRIES[c][1] == "treasury" and p.get("source") == "fred") else COUNTRIES[c][1], COUNTRIES[c][0]) for c in cs if c in COUNTRIES)
    if name == "global_yields":
        return [curve_source(c) for c in CURVE_SHORT if c not in ("fred", "fed", "buba")] + [BIS_SOURCE, FED_SOURCE, ECB_SOURCE]
    if name in ("policy_rates", "policy_rate_history"):
        return [BIS_SOURCE, FED_SOURCE, ECB_SOURCE]
    if name == "rate_history":
        d = p.get("duration") if p.get("duration") in DURATIONS else "long"
        if p.get("source") == "fred":
            return [src("FRED", f"{FRED_MEI_PREFIX[d]}xxM156N (OECD series republished by FRED)", "https://fred.stlouisfed.org/")]
        cs = [c.strip().lower().replace(" ", "_") for c in _split(p.get("country") or "united_states")][:8] if d == "long" and p.get("source") != "oecd" else []
        return [curve_source(DAILY_10Y[c][0], f"{COUNTRIES[c][0]} 10Y") for c in cs if c in DAILY_10Y] + ([oecd_source(d)] if not cs or set(cs) - set(DAILY_10Y) else [])
    if name == "rates_by_country":
        return [src("FRED", "OECD interest-rate series republished by FRED", "https://fred.stlouisfed.org/")] if p.get("source") == "fred" else [oecd_source(d) for d in DURATIONS]
    if name == "compare":
        fk = p.get("fact") or "capex"
        keys = list(DERIVED[fk][1:3]) if fk in DERIVED else [fk if fk in FACTS else "capex"]
        if p.get("measure") == "pct_revenue":
            keys.append("revenue")
        what = "; ".join(f"{FACTS[k][0].lower()} ({', '.join(FACTS[k][1])})" for k in dict.fromkeys(keys))
        return [src("SEC", f"XBRL company facts, {what}", "https://www.sec.gov/edgar/search/")]
    if name == "chokepoint_monitor":
        return [src("IMF PortWatch", "daily transit calls by chokepoint (AIS ship tracking)", "https://portwatch.imf.org/")]
    if name == "gpr_table":
        return [src("Caldara & Iacoviello", "Geopolitical Risk Index by country, monthly", "https://www.matteoiacoviello.com/gpr.htm")]
    if name == "cpi_history":
        return [IMF_CPI_SOURCE]
    if name == "country_monitor":
        return [src("OECD", "real GDP and unemployment, latest actuals", "https://data-explorer.oecd.org/"), *EUROSTAT_SOURCES.values(), IMF_CPI_SOURCE, BIS_SOURCE, FED_SOURCE, ECB_SOURCE] + static_sources("global_yields")[:-3]
    if name == "moves":
        return [yahoo_source(_syms(p.get("symbols") or "", 60), "delayed quotes")]
    if name == "company_links":
        import links as _links                    # imported late: links.py imports this module
        return _links.SOURCES
    if name in ("bond_lookup", "bond_curve"):
        import bonds as _bonds                    # imported late: bonds.py imports this module
        return [_bonds.SOURCE_FINRA, _bonds.SOURCE_SEC] + ([_bonds.SOURCE_PAR] if name == "bond_lookup" else [])
    if name in ("cds_indices", "cds_history"):
        import cds as _cds                        # imported late: cds.py imports this module
        return [_cds.SOURCE]
    if name == "crypto_vol":
        import cryptovol as _cv                   # imported late: cryptovol.py imports this module
        return _cv.SOURCES
    if name in ("policy_path", "policy_path_table"):
        import policy_path as _pp                 # imported late: policy_path.py imports this module
        return _pp.static_sources(p.get("currency"), name == "policy_path_table")
    if name == "bank_stress":
        return static_sources("bank_failures" if p.get("cert") is not None else "bank_quality")
    if name in ("bank_failures", "bank_stress_board"):
        return [src("FDIC", "BankFind Suite API (failures, institutions, quarterly financials)", "https://banks.data.fdic.gov/docs/")]
    if name == "bank_rssd":
        if p.get("cert") is not None:
            return static_sources("bank_failures")
        return [src("FFIEC NIC", "holding company identified by ticker (RSSD id)", "https://www.ffiec.gov/npw")]
    if name == "bank_quality":
        return [src("FFIEC NIC", "holding company identified by ticker (RSSD id)", "https://www.ffiec.gov/npw"),
                src("FDIC", "BankFind Suite API (failures, institutions, quarterly financials)", "https://banks.data.fdic.gov/docs/")]
    if name == "news":
        return [src("Terminal news", "official, wire and regional RSS feeds and Google News search, ranked by subject (feeds named per answer)", "")]
    if name == "data_status":
        return [src("Terminal", "last dashboard build and terminal/health.json", "")]
    if name == "sp500_multiples":
        import multpl as _mp                        # imported late: multpl.py imports this module
        return _mp.static_sources(p.get("series_name"))
    if name in LATE_VIEWS:                          # Stage 3 views: each module states its own sources
        mod = importlib.import_module(LATE_VIEWS[name][0])
        return mod.static_sources(name, p)
    return []

def news_view(**params):
    """Headlines for a subject (ranked) or the situation-room monitor (newest first): terminal/news.py."""
    import news as _news                         # imported late: news.py itself imports this module
    import news_companies
    news_companies.warm()
    return _news.news(**params)

def bank_failures_view(**params):
    import banks as _banks                       # imported late: banks.py itself imports this module
    return _banks.bank_failures(**params)

def bank_quality_view(**params):
    import banks as _banks
    return _banks.bank_quality(**params)

def bank_rssd_view(**params):
    import banks as _banks
    return _banks.bank_rssd(**params)

def policy_path_view(**params):
    """OIS-implied policy path, six central banks (HANDOFF P3-3): terminal/policy_path.py."""
    import policy_path as _pp
    return _pp.chart(**params)

def policy_path_table_view(**params):
    import policy_path as _pp
    return _pp.table(**params)

def cds_indices_view(**params):
    """Index CDS levels from swap-repository prints (HANDOFF P3-2): terminal/cds.py."""
    import cds as _cds
    return _cds.table(**params)

def cds_history_view(**params):
    import cds as _cds
    return _cds.history(**params)

def crypto_vol_view(**params):
    """DVOL against 30-day realised volatility (review H4): terminal/cryptovol.py."""
    import cryptovol as _cv
    return _cv.chart(**params)

def bond_lookup_view(**params):
    """Corporate bonds of a company from FINRA TRACE (HANDOFF P3-1): terminal/bonds.py."""
    import bonds as _bonds
    return _bonds.lookup(**params)

def bond_curve_view(**params):
    import bonds as _bonds
    return _bonds.curve(**params)

def company_links_view(**params):
    """Company jump buttons (HANDOFF P3-4): terminal/links.py."""
    import links as _links
    return _links.links(**params)

def sp500_multiples_view(**params):
    """S&P 500 valuation multiples from multpl.com (W3): terminal/multpl.py."""
    import multpl as _mp
    return _mp.chart(**params)


# Keep the Call Report chart, peer table and machine-readable units on the same definitions.
BANK_STRESS_RATIOS = {
    "htm_gl_t1_pct": ("HTM G/L / Tier 1", "Held-to-maturity fair value less amortized cost, as a percent of Tier 1 capital."),
    "afs_gl_t1_pct": ("AFS G/L / Tier 1", "Available-for-sale unrealized gain or loss as a percent of Tier 1 capital. "
                      "Category I/II banks include AOCI in capital. Category III/IV banks can opt out."),
    "uninsured_dom_pct": ("Uninsured domestic", "Estimated uninsured domestic deposits divided by domestic deposits. Blank below $1bn in assets."),
    "uninsured_global_pct": ("Uninsured global", "Uninsured domestic plus foreign deposits divided by total deposits. "
                             "Shown only with foreign deposits and at least $1bn in assets."),
    "noo_cre_totcap_pct": ("NOO CRE / capital", "Construction, multifamily and non-owner-occupied nonfarm nonresidential loans "
                            "as a percent of Tier 1 plus Tier 2 capital. Excludes owner-occupied loans."),
}
_contract.COVERAGE["bank_stress"] = "us_only"
_contract.COLUMNS["bank_stress_board"] = {
    "assets_bn": ("usd_bn", "Total assets in USD billions, from FDIC thousands."),
    "date": ("date", "Call Report quarter end"),
    **{k: ("pct", tip) for k, (_, tip) in BANK_STRESS_RATIOS.items()},
}


# Stage 3 views, imported late (their modules import this one): view name -> (module, function)
LATE_VIEWS = {
    "vol_regime": ("vol_regime", "vol_regime"),
    "crypto_perps": ("crypto_perps", "crypto_perps"),
    "stablecoin_supply": ("crypto_onchain", "stablecoin_supply"), "onchain_metrics": ("crypto_onchain", "onchain_metrics"),
    "onchain_history": ("crypto_onchain", "onchain_history"),
    "ofr_fsi": ("composite.macro.ofr_fsi", "ofr_fsi"),
    "mct_inflation": ("composite.macro.mct", "mct_inflation"),
    "series_search": ("composite.macro.series_search", "series_search"),
    "customs_duties": ("composite.macro.customs", "customs_duties"),
    "oil_scorecard": ("composite.macro.energy_desk", "oil_scorecard"),
    **{v: ("composite.macro.agri_desk", v) for v in ("crop_stocks_use", "crop_balances", "food_price_index")},
    "bank_stress": ("banks", "bank_stress"), "bank_stress_board": ("banks", "bank_stress_board"),
    "valuation_bands": ("valuation", "bands_view"), "roic_dupont": ("valuation", "roic_dupont"),
    "bond_pricer": ("bonds", "pricer"), "debt_maturity_wall": ("bonds", "maturity_wall"),
    "etf_overlap": ("etfs", "etf_overlap"), "gex_strike": ("optionsx", "gex"), "vol_cone": ("optionsx", "vol_cone"),
    "correlation": ("risk", "correlation"), "risk_stats": ("risk", "risk_stats"), "fx_rate_diff": ("risk", "fx_rate_diff"),
    "factor_exposures": ("risk", "factor_exposures"), "factor_history": ("risk", "factor_history"),
    "econ_calendar": ("econcal", "calendar"), "earnings_calendar": ("earncal", "calendar"),
    "key_developments": ("keydev", "key_developments"), "heatmap": ("heatmap", "heatmap"),
    "market_scatter": ("composite.equity.scatter", "market_scatter"),
    "fundamental_chart": ("composite.equity.fundamental_chart", "fundamental_chart"),
    "consensus_revisions": ("composite.equity.revisions", "consensus_revisions"),
    "earnings_transcript": ("composite.equity.transcripts", "earnings_transcript"),
    "company_latest": ("composite.equity.latest", "company_latest"),
}
_contract.COVERAGE["company_latest"] = "global"
SHORTS_VIEWS = {v: ("composite.equity.shorts", v) for v in ("short_interest_chart", "sec_ftd")}
LATE_VIEWS.update(SHORTS_VIEWS)
_contract.COVERAGE.update(dict.fromkeys(SHORTS_VIEWS, "us_only"))


def _late(module, fn):
    def view(**params):
        return getattr(importlib.import_module(module), fn)(**params)
    view.__name__ = fn + "_view"
    view._target = (module, fn)                     # parameters are checked against this function's signature
    return view


# The hand-written wrappers above call into late-imported modules too: name their targets for the parameter check
for _w, _t in ((news_view, ("news", "news")), (bank_failures_view, ("banks", "bank_failures")),
               (bank_quality_view, ("banks", "bank_quality")), (bank_rssd_view, ("banks", "bank_rssd")),
               (policy_path_view, ("policy_path", "chart")), (policy_path_table_view, ("policy_path", "table")),
               (cds_indices_view, ("cds", "table")), (cds_history_view, ("cds", "history")),
               (crypto_vol_view, ("cryptovol", "chart")), (bond_lookup_view, ("bonds", "lookup")),
               (bond_curve_view, ("bonds", "curve")), (company_links_view, ("links", "links")),
               (sp500_multiples_view, ("multpl", "chart"))):
    _w._target = _t


ROUTES = {
    'board': board, 'performance': performance, 'perf_bars': perf_bars, 'style_box': style_box,
    'yield_curves': yield_curves, 'yield_curve_table': yield_curve_table, 'global_yields': global_yields,
    'policy_rates': policy_rates, 'policy_rate_history': policy_rate_history,
    'rates_by_country': rates_by_country, 'rate_history': rate_history, 'macro_chart': macro_chart,
    'compare': compare, 'chokepoint_monitor': chokepoint_monitor, 'gpr_table': gpr_table,
    'search': search, 'etf_search': etf_search, 'watchlist': watchlist, 'chart': chart, 'comps': comps, 'snapshot': snapshot,
    'earnings': earnings, 'earnings_history': earnings_history, 'consensus': consensus,
    'earnings_reports': earnings_reports, 'earnings_release': earnings_release,
    'country_monitor': country_monitor, 'cpi_history': cpi_history, 'fx_matrix': fx_matrix, 'fx_moves': fx_moves, 'fx_trend': fx_trend,
    'data_status': data_status, 'news': news_view, 'bank_failures': bank_failures_view,
    'bank_quality': bank_quality_view, 'bank_rssd': bank_rssd_view, 'policy_path': policy_path_view,
    'policy_path_table': policy_path_table_view, 'cds_indices': cds_indices_view,
    'cds_history': cds_history_view, 'crypto_vol': crypto_vol_view, 'bond_lookup': bond_lookup_view,
    'bond_curve': bond_curve_view, 'company_links': company_links_view,
    'sp500_multiples': sp500_multiples_view, 'financials': financials_view, 'short_volume': short_volume,
}
ROUTES.update({k: _late(*v) for k, v in LATE_VIEWS.items()})

# Systemic-stress and market-plumbing views (owner backlog 7): composite/rates/plumbing.py, imported late like the Stage 3 views
PLUMBING_VIEWS = {v: ("composite.rates.plumbing", v) for v in ("sofr_spreads", "ofr_repo", "ndfi_loans", "auction_stress", "ust_leveraged_funds")}
LATE_VIEWS.update(PLUMBING_VIEWS)
ROUTES.update({k: _late(*v) for k, v in PLUMBING_VIEWS.items()})

# Treasury supply and foreign demand (composite/rates/treasury_supply.py): MSPD maturity wall, TIC foreign holders
SUPPLY_VIEWS = {v: ("composite.rates.treasury_supply", v) for v in ("treasury_maturity_wall", "tic_foreign_holders")}
LATE_VIEWS.update(SUPPLY_VIEWS)
ROUTES.update({k: _late(*v) for k, v in SUPPLY_VIEWS.items()})

# Fitted TIPS curves and the NY Fed's repo operations (composite/rates/tips_ops.py)
TIPS_OPS_VIEWS = {v: ("composite.rates.tips_ops", v) for v in ("tips_curve", "fed_operations")}
LATE_VIEWS.update(TIPS_OPS_VIEWS)
ROUTES.update({k: _late(*v) for k, v in TIPS_OPS_VIEWS.items()})

# A company's news and filings beside its price, day by day (news_days.py)
NEWS_DAY_VIEWS = {"news_days": ("news_days", "table"), "news_price": ("news_days", "chart")}
LATE_VIEWS.update(NEWS_DAY_VIEWS)
ROUTES.update({k: _late(*v) for k, v in NEWS_DAY_VIEWS.items()})

# Butterflies, roll-down and carry of five government curves (composite/rates/curve_analytics.py)
CURVE_RV_VIEWS = {v: ("composite.rates.curve_analytics", v) for v in ("curve_butterflies", "curve_carry", "curve_rv_history")}
LATE_VIEWS.update(CURVE_RV_VIEWS)
ROUTES.update({k: _late(*v) for k, v in CURVE_RV_VIEWS.items()})

# CFTC positioning by type of trader (composite/rates/cot_engine.py): one table per report family, one history chart
COT_VIEWS = {v: ("composite.rates.cot_engine", v) for v in ("tff_positions", "disagg_positions", "cot_history")}
LATE_VIEWS.update(COT_VIEWS)
ROUTES.update({k: _late(*v) for k, v in COT_VIEWS.items()})

# Commodity futures term structure (composite/markets/curves_comm.py): front, next and six months out, imported late like the above
CURVE_VIEWS = {"futures_term_structure": ("composite.markets.curves_comm", "futures_term_structure")}
LATE_VIEWS.update(CURVE_VIEWS)
ROUTES.update({k: _late(*v) for k, v in CURVE_VIEWS.items()})

# Annualized FX forward carry against the dollar (composite/markets/fx_carry.py)
LATE_VIEWS["fx_carry"] = ("composite.markets.fx_carry", "fx_carry")
ROUTES["fx_carry"] = _late(*LATE_VIEWS["fx_carry"])

# BIS statistics (composite/macro/bis_macro.py): offshore credit in dollars, euros and yen; broad effective exchange
# rates; credit gaps, debt service and real house prices
BIS_VIEWS = {v: ("composite.macro.bis_macro", v) for v in ("bis_global_liquidity", "bis_eer", "bis_credit_cycle")}
LATE_VIEWS.update(BIS_VIEWS)
ROUTES.update({k: _late(*v) for k, v in BIS_VIEWS.items()})

# IMF World Economic Outlook, government debt and budget balance with projections (composite/macro/imf_fiscal.py)
IMF_VIEWS = {"imf_fiscal": ("composite.macro.imf_fiscal", "imf_fiscal")}
LATE_VIEWS.update(IMF_VIEWS)
ROUTES.update({k: _late(*v) for k, v in IMF_VIEWS.items()})

# SOFR and ESTR OIS curves as rows (composite/rates/ois.py): CFTC swap-repository prints, imported late like the above
OIS_VIEWS = {"ois_curves": ("composite.rates.ois", "ois_curves")}
LATE_VIEWS.update(OIS_VIEWS)
ROUTES.update({k: _late(*v) for k, v in OIS_VIEWS.items()})

# Revenue and profit by segment, place and product from the XBRL facts of yearly reports (composite/equity/segments.py)
SEGMENT_VIEWS = {v: ("composite.equity.segments", v) for v in ("segments", "segment_chart")}
LATE_VIEWS.update(SEGMENT_VIEWS)
ROUTES.update({k: _late(*v) for k, v in SEGMENT_VIEWS.items()})
_contract.COVERAGE.update(dict.fromkeys(SEGMENT_VIEWS, "us_only"))
_contract.COLUMNS["segments"] = {
    "yoy": ("fraction", "change of an amount against the fiscal year before, blank unless both are above zero; share and margin rows: percentage points"),
    **{f"FY{y}": ("ccy", "per row: millions of the answer's currency; share and margin rows a fraction (0.05 = 5%), see the row's unit")
       for y in range(time.localtime().tm_year - 7, time.localtime().tm_year + 2)},
}
_contract.COLUMNS["segment_chart"] = {"value": ("ccy", "millions of the answer's currency, or a fraction for share and margin, see the row's unit")}

# Buybacks, dividends, stock-based compensation and the share count from a U.S. filer's statements (composite/equity/capital_alloc.py)
LATE_VIEWS["capital_alloc"] = ("composite.equity.capital_alloc", "capital_alloc")
ROUTES["capital_alloc"] = _late(*LATE_VIEWS["capital_alloc"])
_contract.COVERAGE["capital_alloc"] = "us_only"
_contract.COLUMNS["capital_alloc"] = {
    "buybacks": ("ccy", "millions of the reporting currency paid to repurchase common stock, before share issuance"), "dividends": ("ccy", "millions of the reporting currency, paid in cash"),
    "fcf": ("ccy", "operating cash flow - capital expenditure, millions of the reporting currency"), "returned_fcf": ("pct", "(buybacks + dividends) / free cash flow"),
    "sbc": ("ccy", "stock-based compensation, millions of the reporting currency"), "sbc_revenue": ("pct", "stock-based compensation / revenue"),
    "sbc_fcf": ("pct", "stock-based compensation / free cash flow"), "shares": ("count", "millions, average diluted shares, restated for later splits"),
    "shares_yoy": ("pct", "change of the average diluted shares on the same period a year earlier"),
}

# The ratio grid of a company, worked out from its own statements (composite/equity/ratios.py)
LATE_VIEWS["ratios"] = ("composite.equity.ratios", "view")
ROUTES["ratios"] = _late(*LATE_VIEWS["ratios"])
_contract.COVERAGE["ratios"] = "global"
_contract.COLUMNS["ratios"] = {
    **{k: ({"pct": "pct", "x": "x", "ccy": "ccy"}[m[2]], m[3] + ("; per share in the answer's currency" if m[2] == "ccy" else "") + "; blank with the row's `nm` naming it: not meaningful")
       for k, m in _ratio_metrics.items()},
    "close": ("ccy", "the price the multiples use, in the row's price_currency"),
}

# Form 13F: one manager's positions against the quarter before; all managers' holdings of a stock (composite/equity/holdings_13f.py)
F13_VIEWS = {v: ("composite.equity.holdings_13f", v) for v in ("filer_13f", "holders_13f", "top_holders", "holder_moves")}
LATE_VIEWS.update(F13_VIEWS)
ROUTES.update({k: _late(*v) for k, v in F13_VIEWS.items()})
_contract.COVERAGE.update(dict.fromkeys(("holders_13f", "top_holders", "holder_moves"), "us_only"))
_contract.COLUMNS["filer_13f"] = {
    "shares": ("count", "as reported at the quarter end; a principal amount in USD on Note rows"), "shares_prev": ("count", "the quarter before, restated for a split since"),
    "shares_chg": ("fraction", "blank for a new or closed position"), "value_mn": ("usd", "millions, as reported"), "value_prev_mn": ("usd", "millions, the quarter before"),
    "weight": ("fraction", "of all stock and notes reported; blank for options"), "weight_chg": ("pct", "percentage points against the quarter before"),
    "price": ("usd", "value / shares at the quarter end"),
}
_contract.COLUMNS["holders_13f"] = {
    "holders": ("count", "managers with a long stock position"), "holders_chg": ("count", "against the quarter before"),
    "shares_mn": ("count", "millions of shares, restated for later splits"), "shares_chg": ("fraction", "against the quarter before"),
    "value_bn": ("usd_bn", "shares x price"), "price": ("usd", "median value per share the managers report"),
    "calls_mn": ("count", "millions of underlying shares"), "puts_mn": ("count", "millions of underlying shares"), "put_call": ("ratio", "puts / calls"),
}

_contract.COLUMNS["top_holders"] = _contract.COLUMNS["holder_moves"] = {
    "shares": ("count", "at the quarter end, restated for later splits; 0 for a position sold out"), "shares_prev": ("count", "the quarter before, restated for splits"),
    "pct_out": ("fraction", "of the shares outstanding nearest the quarter end, from the 10-Q or 10-K cover; without one, of those outstanding now"), "value_usd": ("usd", "shares x the managers' median price at the quarter end"),
    "change": ("count", "shares against the quarter before; blank when the manager has no report on one side"), "change_pct": ("fraction", "blank for a new or closed position"),
}

# SEC EDGAR ownership feeds read straight from EDGAR (composite/equity/sec_events.py): market-wide insider buys, 13D/13G filings, Form 144 proposed sales
SEC_EVENT_VIEWS = {v: ("composite.equity.sec_events", v) for v in ("insider_buys", "schedule_13d", "form_144")}
LATE_VIEWS.update(SEC_EVENT_VIEWS)
ROUTES.update({k: _late(*v) for k, v in SEC_EVENT_VIEWS.items()})

# What a company's insiders did with its shares, Forms 3, 4 and 5 (composite/equity/insiders.py), and the summary above both (composite/equity/ownership.py)
INSIDER_VIEWS = {v: ("composite.equity.insiders", v) for v in ("insider_people", "insider_trades", "insider_flow", "insider_names")}
INSIDER_VIEWS["ownership"] = ("composite.equity.ownership", "ownership")
LATE_VIEWS.update(INSIDER_VIEWS)
ROUTES.update({k: _late(*v) for k, v in INSIDER_VIEWS.items()})
_contract.COVERAGE.update(dict.fromkeys(("insider_people", "insider_trades", "insider_flow", "insider_names"), "us_only"), ownership="global")
_contract.COLUMNS["insider_people"] = {
    "net_3m": ("usd", "bought - sold by choice, last 91 days; blank without a trade"), "net_12m": ("usd", "bought - sold by choice, last 365 days"),
    "planned_12m": ("usd", "under Rule 10b5-1 plans, last 365 days, sales negative"),
    "holding_chg": ("fraction", "shares bought and sold in 12 months, planned ones included / shares held without those trades"),
    "last_shares": ("count", "negative for shares given up"), "last_price": ("usd", "share-weighted, restated for splits"),
    "held": ("count", "direct and indirect, restated for splits"), "held_direct": ("count", "held in the person's own name"),
}
_contract.COLUMNS["insider_trades"] = {
    "shares": ("count", "negative for shares given up; restated for splits"), "price": ("usd", "share-weighted, restated for splits"),
    "value_usd": ("usd", "shares x price of purchases and sales, sales negative; blank for the other kinds"),
    "pct_holding": ("fraction", "of the shares held the same way before the trade"), "held_after": ("count", "held the same way after the trade"),
    "sold_3m": ("count", "notices only: sold in the three months before, by the seller and related persons, as stated"), "pct_out": ("pct", "notices only: proposed shares / shares outstanding stated in the notice"),
}
_contract.COLUMNS["insider_flow"] = {
    "bought": ("usd", "by choice, in the calendar month"), "sold": ("usd", "by choice, in the calendar month"), "planned": ("usd", "sold under Rule 10b5-1 plans"), "planned_bought": ("usd", "bought under Rule 10b5-1 plans"), "from_company": ("usd", "bought from the company: placements and offerings"), "net": ("usd", "bought - sold by choice"),
}

# Registered offerings (424B5, 424B2) and late-filing notices (NT 10-K, NT 10-Q) from EDGAR full-text search (composite/equity/offerings.py)
OFFERING_VIEWS = {v: ("composite.equity.offerings", v) for v in ("offerings", "late_filings")}
LATE_VIEWS.update(OFFERING_VIEWS)
ROUTES.update({k: _late(*v) for k, v in OFFERING_VIEWS.items()})
_contract.COLUMNS["late_filings"] = {"days": ("days", "calendar days from the notice to the report, or to today while no report is found")}
# What a company filed with the SEC, and the words of one filing (composite/equity/filing_reader.py)
READER_VIEWS = {v: ("composite.equity.filing_reader", v) for v in ("filings", "filing")}
LATE_VIEWS.update(READER_VIEWS)
ROUTES.update({k: _late(*v) for k, v in READER_VIEWS.items()})
_contract.COVERAGE.update(dict.fromkeys(READER_VIEWS, "global"))
# Tender offers, merger proxies, target responses and activist proxy material of all companies (composite/equity/deals_activism.py)
LATE_VIEWS["deals_activism"] = ("composite.equity.deals_activism", "deals_activism")
ROUTES["deals_activism"] = _late(*LATE_VIEWS["deals_activism"])

# Structured credit (composite/credit/): holders, dealer positions, ABS-15G pipeline, pool pricer, bank NDFI and RC-S exposure
from .credit import VIEWS as CREDIT_VIEWS  # noqa: E402
LATE_VIEWS.update(CREDIT_VIEWS)
ROUTES.update({k: _late(*v) for k, v in CREDIT_VIEWS.items()})

# U.S. Congress and federal spending (composite/gov/)
from .gov import COLUMNS as GOV_COLUMNS, VIEWS as GOV_VIEWS  # noqa: E402
LATE_VIEWS.update(GOV_VIEWS)
ROUTES.update({k: _late(*v) for k, v in GOV_VIEWS.items()})
_contract.COLUMNS.update(GOV_COLUMNS)
