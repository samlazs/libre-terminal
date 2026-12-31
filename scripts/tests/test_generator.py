"""Dashboard generator: coverage accounting, stable ids, renamed tabs, and source routing by ticker.

The full build is replayed offline from the backend catalogs the last live build recorded
(local/cache/catalog-v5.json, catalog-v4.json). Before the first start they do not exist and that part is skipped.
"""

import contextlib
import io
import json
import os
import re
import sys
from unittest.mock import patch

from _common import REAL_LOCAL, ROOT, check, done, make_tmp_dir

import build_dashboards as bd
import xwidgets

check(bd.needs_key("congress_gov", "uscongress/bills") is None and bd.needs_key("fmp", "equity/profile") == "fmp_api_key", "Congress cards open without a Congress.gov key")


# ---- routing by ticker (mirror of widgets.js T.marketOf + app.js routeItem's automatic pick)
def market_of(sym):
    s = str(sym or "").upper().split(",")[0].strip()
    if not s:
        return ""
    if re.match(r"^(BTC|ETH|SOL|XRP|PAXG|MATIC|BNB|ADA|DOGE)(-?USDT?)?$", s):
        return "crypto"
    if re.match(r"^[A-Z0-9]{2,10}-(USD|USDT|USDC|EUR|GBP|JPY|CAD|AUD|CHF|BTC|ETH)$", s):
        return "crypto"
    if re.search(r"\.(TO|V|NE|CN)$", s):
        return "ca"
    if re.search(r"\.(ST|HE|CO|IC)$", s) or re.match(r"^[A-Z0-9]+ [A-Z]$", s):
        return "nordic"
    if re.match(r"^\^?[A-Z][A-Z0-9\-]{0,6}(\.[A-C])?$", s):
        return "us"
    return "other"


def route(cid, sym):
    """Label of the member automatic routing lands on (never a paid plan), or None (the card says nothing covers it)."""
    mkt = market_of(sym)
    for ep, prov, label, opt in bd.CONCEPTS[cid]["members"]:
        if (not opt.get("mk") or mkt in opt["mk"]) and not opt.get("paid"):
            return label
    return None


check(market_of("AAPL") == "us" and market_of("BRK.B") == "us" and market_of("BRK-B") == "us" and market_of("^GSPC") == "us", "U.S. tickers")
check(market_of("SU.TO") == "ca" and market_of("BTC") == "crypto" and market_of("BTC-USD") == "crypto", "Canadian and crypto tickers")
check(market_of("LTC-USD") == "crypto" and market_of("ETH-EUR") == "crypto" and market_of("AVAX-USDC") == "crypto", "crypto pairs beyond majors")
check(market_of("VOLV-B.ST") == "nordic" and market_of("SAP.DE") == "other", "Nordic and other listings")
for k in bd.OPT_LABELS:
    cid = "options." + k
    check(route(cid, "AAPL").startswith("Cboe"), f"{cid}: AAPL -> Cboe")
    check(route(cid, "SU.TO").startswith("TMX"), f"{cid}: SU.TO -> TMX")
    check(route(cid, "BTC").startswith("Deribit"), f"{cid}: BTC -> Deribit")
    check(route(cid, "SAP.DE") is None, f"{cid}: SAP.DE -> no listed-options source (the card says so)")
check(route("fund.holdings", "SPY").startswith("Yahoo") and route("fund.holdings", "XIU.TO") == "TMX", "ETF holdings: SPY -> Yahoo top holdings, XIU.TO -> TMX")
check(route("fund.holdings", "VWRL.L").startswith("Yahoo"), "ETF holdings elsewhere -> Yahoo top holdings")
check(route("etf.sectors", "SPY").startswith("Yahoo") and route("etf.sectors", "XIU.TO") == "TMX" and route("etf.sectors", "VWRL.L").startswith("Yahoo"),
      "ETF sectors: Yahoo (keyless) for U.S. and other listings, TMX first for .TO (Stage 3 13a)")
check(all(route(c_, s_) is None or not route(c_, s_).startswith("FMP") for c_ in ("etf.sectors",) for s_ in ("SPY", "VWRL.L", "XIU.TO")),
      "automatic routing never lands on a paid plan")
check(route("shorts.interest", "AAPL") is not None, "short interest for a U.S. ticker")
check(route("company.filings", "AAPL") == "SEC (EDGAR)", "company.filings: AAPL -> SEC (EDGAR)")
check(route("company.filings", "ASML") == "SEC (EDGAR)", "company.filings: US ADR ASML -> SEC (EDGAR)")
check(route("company.filings", "RY.TO") == "TMX (SEDAR+ Canada)", "company.filings: RY.TO -> TMX (SEDAR+ Canada)")
check(route("company.filings", "SAP.DE") is None and route("company.filings", "VOLV-B.ST") is None, "company.filings: local Euro/Nordic -> honest no-archive message")
check(route("company.filings", "BTC") is None, "company.filings: BTC -> None")
check(bd.CONCEPTS["company.filings"].get("title") == "Company filings", "company.filings keeps consistent title across sources")
check(route("company.filing_viewer", "AAPL") == "SEC (EDGAR)" and route("company.filing_viewer", "RY.TO") == "TMX (SEDAR+)", "company.filing_viewer: AAPL -> SEC, RY.TO -> TMX (SEDAR+)")
check(route("company.filing_viewer", "SAP.DE") is None, "company.filing_viewer: SAP.DE -> honest no-viewer message")
check(route("company.overview", "AAPL") == "SEC (EDGAR)" and route("company.overview", "RY.TO") == "TMX (Canada)", "company.overview: US/CA")
check(route("company.overview", "VOLV-B.ST") == "Nasdaq Nordic" and route("company.overview", "SAP.DE") == "Yahoo Finance", "company.overview: Nordic/Euro")
for _scid in ("company.income", "company.balance", "company.cash"):
    check(route(_scid, "AAPL") == "SEC / Yahoo (audited + LTM)" and route(_scid, "RY.TO") == "TMX (Canada)", f"{_scid}: US/CA")
    check(route(_scid, "SAP.DE") == "SEC / Yahoo (audited + LTM)" and route(_scid, "VOLV-B.ST") == "Nasdaq Nordic (fact sheet)", f"{_scid}: Euro/Nordic")
    _labels = [m[2] for m in bd.CONCEPTS[_scid]["members"]]
    check({"SEC (EDGAR XBRL)", "SEC (company facts)", "Yahoo Finance"} <= set(_labels), f"{_scid}: the SEC and Yahoo statements stay in the source picker")
    check(bd.CONCEPTS[_scid]["members"][0][3]["wid"] == {"company.income": "x_financials", "company.balance": "x_financials_balance",
                                                          "company.cash": "x_financials_cash"}[_scid], f"{_scid}: the statement's own /x/financials card")
for _ep in ("equity/fundamental/income", "equity/fundamental/balance", "equity/fundamental/cash"):
    check(_ep in bd.SKIP, f"{_ep} is reached through the statement cards' source picker")
check(route("own.insiders", "AAPL") == "SEC Forms 4 & 5 (discretionary vs. 10b5-1)" and route("own.insiders", "RY.TO") == "TMX (Canada)" and route("own.insiders", "SAP.DE") == "Yahoo Finance", "own.insiders: US/CA/Euro")
check(route("own.institutional", "AAPL") == "SEC Form 13F (quarterly changes)" and route("own.institutional", "RY.TO") == route("own.institutional", "VOLV-B.ST") == "Yahoo Finance", "own.institutional: US/CA/Nordic")
check("equity/fundamental/filings" in bd.SKIP, "equity/fundamental/filings reached via company.filings source picker")
check(bd.REQUIRED_PARAMS.get("sec/filing_viewer_app") == ["document_url"], "sec/filing_viewer_app requires document_url")

# ---- full build replay: coverage accounting, unique and stable ids, renamed tabs, build without V4
def replay(defs, *, keyless=False):
    # Check the authored order independently of the keys saved on the developer's computer.
    keys = set() if keyless else set(bd.KEYS.values())
    with (
        patch.object(bd, "load", lambda: defs),
        patch.object(bd, "credentials", lambda: keys),
        contextlib.redirect_stdout(io.StringIO()),
    ):
        return bd.build()


cat = {b: REAL_LOCAL / "cache" / f"catalog-{b}.json" for b in ("v5", "v4")}
if not all(p.exists() for p in cat.values()):
    print("test_generator: build replay skipped (no recorded catalogs yet: start the terminal once)")
else:
    defs = {"x": xwidgets.widgets()}
    for b, p in cat.items():
        defs[b] = json.loads(p.read_text(encoding="utf-8"))
    out = replay(defs)
    rep = dict(bd.LAST_REPORT)
    check(rep["functions"] > 900, f"catalog lists the expected number of functions ({rep['functions']})")
    check(not rep["missing"], "every function is placed: " + ", ".join(rep["missing"][:5]))
    check(not rep["fallback"], "nothing is placed by fallback: " + ", ".join(rep["fallback"][:5]))
    check(not [w for w in rep["warnings"] if "unknown endpoint" in w or "no widget for" in w], "no card names an unknown function")
    dashes = out["dashboards"]
    check(len(dashes) == len(bd.DASHBOARDS), "one dashboard per definition")
    # review C3: commodity futures curves offer Yahoo only; the VIX curve (Cboe) keeps its menu
    _curves = [it for d in dashes for t in d["tabs"] for it in t["items"] if it["widgetId"].startswith("derivatives_futures_curve_")]
    check(_curves and all(it.get("srcOnly") == ["yfinance"] for it in _curves if "_yfinance_" in it["widgetId"])
          and all("srcOnly" not in it for it in _curves if "_cboe_" in it["widgetId"]), "commodity curves: Source menu Yahoo only; VIX curve unchanged")
    for d in dashes:
        tids = [t["id"] for t in d["tabs"]]
        check(len(tids) == len(set(tids)), f"{d['name']}: tab ids unique")
        uids = [it["uid"] for t in d["tabs"] for it in t["items"]]
        check(len(uids) == len(set(uids)), f"{d['name']}: card ids unique")
        for t in d["tabs"]:
            seen = [(it["backend"], it["widgetId"], json.dumps(it.get("params") or {}, sort_keys=True), it.get("view")) for it in t["items"]]
            check(len(seen) == len(set(seen)), f"{d['name']} > {t['name']}: no card twice (a chart next to its table is fine)")
            for it in t["items"]:
                check(it["widgetId"] in defs[it["backend"]], f"{d['name']} > {t['name']}: {it['widgetId']} exists")
        for old, new in bd.RENAMED_TABS.get(d["id"], {}).items():
            check(new in tids, f"{d['id']}: renamed tab {old} -> {new} exists")
            check(old not in tids, f"{d['id']}: old tab id {old} no longer built")
    # review L14: a local `import composite` inside build() once made every terminal-view card built before the first
    # country group (d:markets ... d:rates) lose its header sources (NameError swallowed): every x card carries src
    _nosrc = [(d["id"], it["uid"]) for d in dashes for t in d["tabs"] for it in t["items"] if it["backend"] == "x" and not it.get("src")]
    check(not _nosrc, f"every terminal-view card names its sources before the first answer ({len(_nosrc)} without: {_nosrc[:4]})")
    _mk = next((it for d in dashes if d["id"] == "d:markets" for t in d["tabs"] for it in t["items"] if it["backend"] == "x"), None)
    check(_mk is not None and _mk.get("src"), "Markets Summary (built before any country group) has header sources")
    # review finding 14 / catalog issue: multi-source cards (several series or several providers) get all their sources, on
    # the dashboards built before the first country group (Markets Summary, Company, Rates) as on the later ones
    _src_of = lambda did, uid: next((it.get("src") for d in dashes if d["id"] == did for t in d["tabs"] for it in t["items"] if it["uid"] == uid), None)  # noqa: E731
    check(len(_src_of("d:rates", "global-0") or []) > 3, "Rates > Global yields names its several providers")
    check(len(_src_of("d:markets", "rates-credit-0") or []) > 3 and len(_src_of("d:eq-company", "price-peers-2") or []) == 2, "multi-provider cards on Markets and Company keep every source")
    _macro = {it["params"].get("preset"): it.get("src") for d in dashes for t in d["tabs"] for it in t["items"] if it["widgetId"] == "x_macro"}
    check(_macro.get("oil_producers") == ["U.S. EIA"] and _macro.get("chokepoint_tankers") == ["IMF PortWatch"] and _macro.get("gpr_daily") == ["Caldara & Iacoviello"]
          and _macro.get("credit_spreads") == ["FRED"], f"curated multi-series charts name their one provider once ({ {k: _macro.get(k) for k in ('oil_producers', 'chokepoint_tankers', 'gpr_daily', 'credit_spreads')} })")
    for w in out["columns"]:
        check(any(w in defs[b] for b in ("v5", "v4")), f"column preset {w} names a backend widget")
    # stable ids: the same catalog gives the same ids
    again = replay(defs)
    check([(d["id"], [t["id"] for t in d["tabs"]], [i["uid"] for t in d["tabs"] for i in t["items"]]) for d in again["dashboards"]] ==
          [(d["id"], [t["id"] for t in d["tabs"]], [i["uid"] for t in d["tabs"] for i in t["items"]]) for d in dashes], "ids stable across builds")
    # the legacy backend is optional (now V5-only default): a build without it works, places nothing on it, and leaves landing tabs complete
    no_v4 = replay(dict(defs, v4={}))
    rep_nov4 = dict(bd.LAST_REPORT)
    check(no_v4["dashboards"] and not any(i["backend"] == "v4" for d in no_v4["dashboards"] for t in d["tabs"] for i in t["items"]), "build without the V4 backend")
    check(not rep_nov4["missing"] and not rep_nov4["fallback"], "V5-only build covers all V5+X functions with zero fallback")
    check(all(d["tabs"] and d["tabs"][0]["items"] for d in no_v4["dashboards"]), "every dashboard has a non-empty landing tab in V5-only build")
    scr_nov4 = next(d["tabs"][0] for d in no_v4["dashboards"] if d["id"] == "d:eq-screen")
    check(scr_nov4["id"] == "screener-movers"
          and {i["widgetId"] for i in scr_nov4["items"] if not i["widgetId"].startswith(("equity_discovery_", "equity_market_snapshots_"))}
          == {"nasdaq_markets_movers_nasdaq_obb", "yfinance_screener_builder_obb", "equity_screener_yfinance_obb", "x_insider_buys"},
          "Screeners & Movers landing tab: Nasdaq movers, then the screener falling back to V5 Yahoo screener + builder, then market-wide insider buys")
    etf_nov4 = next(d["tabs"][0] for d in no_v4["dashboards"] if d["id"] == "d:etfs")
    check(len(etf_nov4["items"]) >= 7 and all(not i.get("needsKey") for i in etf_nov4["items"]),
          "ETFs & Mutual Funds landing tab stays complete and keyless in V5-only build")
    val_nov4 = next(t for d in no_v4["dashboards"] if d["id"] == "d:indices" for t in d["tabs"] if t["id"] == "valuation")
    val_both = next(t for d in dashes if d["id"] == "d:indices" for t in d["tabs"] if t["id"] == "valuation")
    check(any(i["backend"] == "x" and i["widgetId"] == "x_sp500_multiples" for i in val_nov4["items"]),
          "Indices > Valuation places own x_sp500_multiples in V5-only build")
    check(any(i["backend"] == "x" and i["widgetId"] == "x_sp500_multiples" for i in val_both["items"])
          and not any(i["widgetId"] == "index_sp500_multiples_multpl_obb" for i in val_both["items"])
          and "index.sp500_multiples" in out["concepts"],
          "Indices > Valuation keeps x_sp500_multiples primary in V5+V4 build with legacy multpl in source picker")
    # keyless computer (V5-only default): cards that need a key sit behind the keyless ones across landing tabs and rows
    keyless = replay(defs, keyless=True)
    keyless_nov4 = replay(dict(defs, v4={}), keyless=True)

    def us_rates(build):
        return next(t["items"] for d in build["dashboards"] if d["id"] == "d:rates" for t in d["tabs"] if t["id"] == "united-states")

    check(any(i["widgetId"] == "fixedincome_government_tips_yields_fred_obb" for i in us_rates(out)),
          "the FRED TIPS table stays available with a key")
    check(bd.macro_key_provider("crude_stocks_seasonal") == "eia" and bd.macro_key_provider("crack_spreads") is None, "EIA-only curated charts need the EIA key")
    for label, build_out in (("V5+V4", keyless), ("V5-only", keyless_nov4)):
        presets = [i["params"].get("preset") for i in us_rates(build_out) if i["widgetId"] == "x_macro"]
        check(presets.count("real_yields") == presets.count("breakevens") == 1, f"{label}: keyless US rates pairs real yields with breakevens once")
        en = next(t for d in build_out["dashboards"] if d["id"] == "d:energy" for t in d["tabs"] if t["id"] == "overview")
        en_free = [i for i in en["items"] if not i.get("needsKey")]
        en_keyed = [i for i in en["items"] if i.get("needsKey")]
        check(en_free and en_keyed and max(i["y"] + i["h"] for i in en_free) <= min(i["y"] for i in en_keyed),
              f"Energy > Overview ({label}): all keyless cards sit strictly above EIA key-gated cards")
        for d in build_out["dashboards"]:
            t0 = d["tabs"][0]
            t0_free = [i for i in t0["items"] if not i.get("needsKey")]
            t0_keyed = [i for i in t0["items"] if i.get("needsKey")]
            if t0_free and t0_keyed:
                check(max(i["y"] for i in t0_free) <= min(i["y"] for i in t0_keyed),
                      f"{d['name']} > {t0['name']} ({label}): no key-gated card starts above a keyless card")
        for did, tid in (("d:energy", "oil"), ("d:energy", "outlooks-reports"), ("d:macro-us", "inflation")):
            tab = next(t for d in build_out["dashboards"] if d["id"] == did for t in d["tabs"] if t["id"] == tid)
            t_free = [i for i in tab["items"] if not i.get("needsKey")]
            t_keyed = [i for i in tab["items"] if i.get("needsKey")]
            if t_free and t_keyed:
                check(max(i["y"] for i in t_free) <= min(i["y"] for i in t_keyed),
                      f"{did} > {tid} ({label}): keyless rows/auto items sit above all-keyed rows")
    en_ids = sorted(i["uid"] for d in keyless["dashboards"] if d["id"] == "d:energy" for t in d["tabs"] if t["id"] == "overview" for i in t["items"])
    check(en_ids == sorted(i["uid"] for d in dashes if d["id"] == "d:energy" for t in d["tabs"] if t["id"] == "overview" for i in t["items"]), "same card ids with or without keys")
    check(any(i.get("needsKey") == "eia_api_key" and i["widgetId"] == "x_macro" for d in keyless["dashboards"] if d["id"] == "d:energy" for t in d["tabs"] if t["id"] == "overview" for i in t["items"]),
          "EIA seasonal charts say they need the key")

    # Markets Summary > Overview Global Yields (G10) uses a 6-column 1440 px preset while Rates & Curves > Global keeps full columns
    ov_gy = next(i for d in no_v4["dashboards"] if d["id"] == "d:markets" for t in d["tabs"] if t["id"] == "overview" for i in t["items"] if i["widgetId"] == "x_global_yields")
    rc_gy = next(i for d in no_v4["dashboards"] if d["id"] == "d:rates" for t in d["tabs"] if t["id"] == "global" for i in t["items"] if i["widgetId"] == "x_global_yields")
    check(ov_gy.get("cols") == ["country", "m3", "y2", "y10", "slope_2s10s", "policy"] and "cols" not in rc_gy,
          "Overview Global Yields (G10) uses 6-col 1440 px preset; Rates & Curves keeps all columns")

    # SEC Filings & Data + Search & Read contracts: viewer requires document_url, variants & library placed, keyed Intrinio last
    ix = bd.Index(defs)
    check(ix.pick("sec/standardized_statement", wid="sec_income_statement_facts_sec_obb") == ("v5", "sec_income_statement_facts_sec_obb"), "Index.pick exact wid match")
    check(ix.pick("sec/standardized_statement", wid="nonexistent_widget") is None, "Index.pick returns None on unknown wid (no fallback)")
    # Stage 3 T1-1/T1-2: U.S. movers from Nasdaq (V5 has no Yahoo losers / most active); Bond Lookup cards linked by Issuer and Bond
    mov = next(t for d in dashes if d["id"] == "d:eq-screen" for t in d["tabs"] if t["id"] == "screener-movers")
    cats = [it["params"].get("category") for it in mov["items"] if it["widgetId"] == "nasdaq_markets_movers_nasdaq_obb"][:3]
    check(cats == ["most_advanced", "most_declined", "most_active_share_volume"], f"Movers: Nasdaq gainers, losers, most active: {cats}")
    cr = next(d for d in dashes if d["id"] == "d:credit")
    bl = next(t for t in cr["tabs"] if t["id"] == "bond-lookup-trace")
    g = {it["widgetId"]: it.get("groups") for it in bl["items"]}
    check(g["x_bond_lookup"] == ["Issuer"] and g["x_bond_curve"] == ["Issuer"] and g["finra_fixedincome_bond_historical_finra_obb"] == ["Bond"],
          f"Bond Lookup: table and curve share Issuer, history follows Bond: {g}")
    bond = next(x for x in cr["groups"] if x["name"] == "Bond")
    check(bond["paramName"] == "cusip" and bond.get("resetWith") == "Issuer" and "Click a CUSIP" in bond.get("prompt", ""), "Bond group: reset by Issuer, prompt until a bond is clicked")
    # Company > Estimates: duplicate Analyst consensus (already on Overview #3) gives way to Nasdaq extended consensus; Yahoo EPS revisions
    # after it; redundant standalone Reported EPS history is removed (remains in More estimates); the surprise record stands beside the consensus
    co_est = next(t for d in dashes if d["id"] == "d:eq-company" for t in d["tabs"] if t["name"] == "Estimates")
    est_items = co_est["items"]
    check(len(est_items) == 10 and [it["widgetId"] for it in est_items[2:4]] == ["x_consensus", "x_earnings_history"] and est_items[2]["y"] == est_items[3]["y"],
          f"Company > Estimates holds 10 cards, the consensus beside the record of surprises ({[it['widgetId'] for it in est_items]})")
    check(est_items[4]["widgetId"] == "x_earnings_transcript" and est_items[4]["w"] == 40 and set(est_items[4]["groups"]) == {"Symbol", "Report"},
          f"Company > Estimates card #4 is the call of the report picked for the tab ({est_items[4]['widgetId']}, {est_items[4].get('groups')})")
    check([it["widgetId"] for it in est_items[5:7]] == ["equity_estimates_price_target_yfinance_obb", "x_consensus_revisions"], "analyst actions beside the drift of the consensus")
    check(not any("fundamental_transcript" in it["widgetId"] for d in dashes if d["id"] == "d:eq-company" for t in d["tabs"] if t["name"] == "Dividends & Events" for it in t["items"]),
          "Company > Dividends & Events: the transcript that needs a paid key is in More estimates, legacy V4 only")
    check(est_items[7]["widgetId"] == "x_consensus" and est_items[7].get("params", {}).get("source") == "nasdaq",
          f"Company > Estimates card #7 is the Nasdaq extended consensus ({est_items[7]['widgetId']}, {est_items[7].get('params')})")
    check(est_items[8]["widgetId"] == "yfinance_estimates_eps_revisions_yfinance_obb",
          f"Company > Estimates card #8 keeps Yahoo EPS revisions ({est_items[8]['widgetId']})")
    est_lib = next((it for it in est_items if it.get("title") == "More estimates"), None)
    check(est_lib is not None and "equity_fundamental_historical_eps_yfinance_obb" in [c["w"] for c in est_lib["choices"]],
          "More estimates library card stays on Company > Estimates and includes Reported EPS history")
    co_fil = next(t for d in dashes if d["id"] == "d:eq-company" for t in d["tabs"] if t["id"] == "filings-sec-data")
    co_wids =[it["widgetId"] for it in co_fil["items"]]
    for req_wid in ("sec_company_filings_sec_obb", "sec_filing_headers_sec_obb", "sec_filing_viewer_sec_obb",
                    "sec_exhibit_sec_obb", "sec_financial_statements_sec_obb", "equity_compare_company_facts_sec_obb"):
        check(req_wid in co_wids, f"Company > Filings & SEC Data places {req_wid}")
    # layout review 2.5: the SEC income / balance / cash flow statements are the Source menu of Financials, not cards here
    check(not {"sec_income_statement_facts_sec_obb", "sec_balance_sheet_facts_sec_obb", "sec_cash_flow_facts_sec_obb"} & set(co_wids),
          "Company > Filings & SEC Data: the SEC statements left to the Financials Source menu")
    check("equity_fundamental_filings_yfinance_obb" not in co_wids, "redundant Yahoo-only Filings card replaced by company.filings concept")
    viewer_co = next(it for it in co_fil["items"] if it["widgetId"] == "sec_filing_viewer_sec_obb")
    check(viewer_co.get("require") == ["document_url"] and not viewer_co.get("params") and viewer_co.get("groups") == ["Symbol"],
          "Company Filing Viewer requires document_url and tracks Symbol for CA/US concept switching")
    stmt_wids = {c: [m["w"] for m in out["concepts"][c]["members"]] for c in ("company.income", "company.balance", "company.cash")}
    for _c, _x, _sec, _tmx in (("company.income", "x_financials", "sec_income_statement_facts_sec_obb", "tmx_equity_fundamental_income_view_obb"),
                               ("company.balance", "x_financials_balance", "sec_balance_sheet_facts_sec_obb", "tmx_equity_fundamental_balance_view_obb"),
                               ("company.cash", "x_financials_cash", "sec_cash_flow_facts_sec_obb", "tmx_equity_fundamental_cash_view_obb")):
        check(stmt_wids[_c][:3] == [_x, _tmx, "nasdaq_nordic_fundamentals_nasdaq_obb"] and _sec in stmt_wids[_c],
              f"{_c} resolves /x/financials, then TMX and Nasdaq Nordic; SEC standardized stays in the picker ({stmt_wids[_c][:4]})")
    check(all(bool(m.get("alt")) == m["w"].startswith(("tmx_", "nasdaq_")) for c in ("company.income", "company.balance", "company.cash") for m in out["concepts"][c]["members"]),
          "TMX / Nordic statement targets are alt; the Financials tab's own /x/financials cards and the SEC / Yahoo statements are entry points")
    yf = [m for m in out["concepts"]["company.income"]["members"] if m["w"] == "equity_fundamental_income_yfinance_obb"]
    check(yf and "other" in yf[0]["mk"] and "us" in yf[0]["mk"], "Yahoo statements cover U.S. and other listings (a U.S. ticker keeps Yahoo on Financials)")
    ch = out["concepts"].get("options.chains") or {}
    check([(m["w"], m.get("mk")) for m in ch.get("members", [])][:3] == [("derivatives_options_chains_yfinance_obb", ["us"]), ("derivatives_options_chains_tmx_obb", ["ca"]),
          ("derivatives_options_chains_deribit_obb", ["crypto"])], "option chains route by listing: Yahoo (U.S.), TMX (SU.TO), Deribit (BTC-USD)")
    check([m["w"] for m in out["concepts"]["company.filing_viewer"]["members"]] == ["sec_filing_viewer_sec_obb", "tmx_equity_filings_viewer_obb"], "company.filing_viewer resolves SEC + TMX viewers")
    sec_lib = next((it for it in co_fil["items"] if it.get("title") == "SEC Filing Sections"), None)
    check(sec_lib is not None and [c["w"] for c in sec_lib["choices"]] == [
        "sec_risk_factors_sec_obb", "sec_segment_revenue_sec_obb", "sec_disclosures_sec_obb", "sec_legal_proceedings_sec_obb"
    ], "SEC Filing Sections library exposes all 4 section_markdown variants")
    check(all(c["g"] != c["l"] for c in sec_lib["choices"]), "SEC Filing Sections choice group labels do not duplicate item label")
    co_keyless = next(t for d in keyless["dashboards"] if d["id"] == "d:eq-company" for t in d["tabs"] if t["id"] == "filings-sec-data")
    check(co_keyless["items"][-1]["widgetId"] == "equity_fundamental_reported_financials_intrinio_obb"
          and co_keyless["items"][-1].get("needsKey") == "intrinio_api_key", "keyed Intrinio reported_financials sorted last on Filings & SEC Data")
    co_nov4 = next(t for d in no_v4["dashboards"] if d["id"] == "d:eq-company" for t in d["tabs"] if t["id"] == "filings-sec-data")
    check("equity_fundamental_reported_financials_intrinio_obb" not in [it["widgetId"] for it in co_nov4["items"]]
          and "sec_company_filings_sec_obb" in [it["widgetId"] for it in co_nov4["items"]], "--skip-v4 preserves Filings & SEC Data")

    sr = next(t for d in dashes if d["id"] == "d:filings" for t in d["tabs"] if t["id"] == "search-read")
    sr_wids = [it["widgetId"] for it in sr["items"]]
    for req_wid in ("sec_company_filings_sec_obb", "sec_full_text_search_sec_obb", "sec_latest_financial_reports_sec_obb",
                    "sec_filing_headers_sec_obb", "sec_filing_viewer_sec_obb", "sec_exhibit_sec_obb", "sec_htm_file_sec_obb"):
        check(req_wid in sr_wids, f"Search & Read places {req_wid}")
    viewer_sr = next(it for it in sr["items"] if it["widgetId"] == "sec_filing_viewer_sec_obb")
    check(viewer_sr.get("require") == ["document_url"], "Search & Read Filing Viewer requires document_url")

    for w in ("sec_company_filings_sec_obb", "sec_full_text_search_sec_obb", "sec_latest_financial_reports_sec_obb",
              "sec_filing_headers_sec_obb", "equity_fundamental_filings_tmx_obb", "equity_fundamental_filings_yfinance_obb"):
        check(w in out["columns"] and "show" in out["columns"][w], f"dashboards.json includes column spec for {w}")
    # review A3: TMX Fund Info describes an ETF; it does not follow the Canada stock picker
    ca_mkt = next((t for d in dashes if d["id"] == "d:eq-canada" for t in d["tabs"] if t["id"] == "market"), None)
    fi = next((it for it in (ca_mkt or {}).get("items", []) if "fund_info" in it["widgetId"]), None)
    check(fi is not None and fi["params"].get("symbol") == "XIU" and "Symbol" not in fi.get("groups", []), "TMX Fund Info pinned to XIU, not linked to the stock picker")
    bk_dash = next((d for d in dashes if d["id"] == "d:banking"), None)
    bk_rssd = next((g for g in (bk_dash or {}).get("groups", []) if g["name"] == "RSSD"), None)
    check(bk_rssd is not None and bk_rssd.get("syncFrom") == "Bank" and bk_rssd.get("syncUrl") == "/x/bank_rssd", "d:banking RSSD group carries syncFrom and syncUrl")

    # d:etfs layout & linking overhaul
    etf_dash = next(d for d in dashes if d["id"] == "d:etfs")
    etf_tabs = {t["id"]: t for t in etf_dash["tabs"]}
    prof = etf_tabs["etf-profile"]["items"]
    check(len(prof) >= 7 and all(not it.get("needsKey") and it.get("groups") == ["Symbol"] for it in prof),
          "d:etfs > ETF Profile: >=7 keyless cards, all linked to Symbol")
    check("etf_equity_exposure_nasdaq_obb" not in [it["widgetId"] for it in prof],
          "d:etfs > ETF Profile does not place stock-keyed Equity Exposure")
    srch = etf_tabs["etf-search-movers"]["items"]
    check(any(it["widgetId"] == "x_board" and it.get("params", {}).get("preset") == "major_etfs" for it in srch)
          and any(it["widgetId"] == "x_perf_bars" for it in srch)
          and any(it["widgetId"] == "etf_search_tmx_obb" for it in srch)
          and any(it["widgetId"] == "etf_equity_exposure_nasdaq_obb" and it.get("params", {}).get("symbol") == "AAPL" and not it.get("groups") for it in srch),
          "d:etfs > ETF Search & Movers places major_etfs board, sector perf_bars, TMX ETF search, and unlinked AAPL equity exposure")
    mut = etf_tabs["mutual-funds"]["items"]
    check(len(mut) == 7 and all(it["widgetId"].startswith("yfinance_funds_") and it.get("groups") == ["Fund"] for it in mut),
          "d:etfs > Mutual Funds places all 7 yfinance_funds_* cards linked to Fund")
    check(any(it["widgetId"] == "yfinance_funds_allocation_yfinance_obb" and it.get("title") == "Fund allocation" for it in mut),
          "d:etfs > Mutual Funds allocation card titled Fund allocation (not ETF sector weights)")
    nport = etf_tabs["fund-filings-n-port"]["items"]
    check(all(it.get("groups") == ["Symbol"] for it in nport)
          and {it["widgetId"] for it in nport} == {"x_etf_overlap", "sec_nport_fund_metrics_sec_obb", "etf_nport_disclosure_sec_obb"},
          "d:etfs > Fund Filings (N-PORT): all 3 cards linked to Symbol")

    # layout review 1.3 (built): merged tabs hold their cards, dropped duplicates are gone, moved cards sit in their new place
    def _tab(did, tid, build_out=None):
        return next((t for d in (build_out or out)["dashboards"] if d["id"] == did for t in d["tabs"] if t["id"] == tid), None)

    def _wids(t):
        return [it["widgetId"] for it in (t or {}).get("items", [])]

    check(sum(len(d["tabs"]) for d in dashes) == 121, f"121 built tabs (Company > Segments added; one long tab splits in two) ({sum(len(d['tabs']) for d in dashes)})")
    _own = _tab("d:eq-company", "ownership-insiders")["items"]
    _ow = [it["widgetId"] for it in _own]
    check([it["uid"] for it in _own] == [f"ownership-insiders-{i}" for i in range(len(_own))]
          and _ow == ["x_ownership", "x_top_holders", "x_holder_moves", "x_insider_people", "x_insider_flow", "x_holders_13f", "yfinance_ownership_mutual_fund_yfinance_obb", "x_schedule_13d",
                      "x_insider_trades", "equity_fundamental_management_yfinance_obb", "sec_executive_compensation_sec_obb", _ow[-1]],
          f"Ownership & Insiders stays one tab: summary, holders, insiders, stakes over 5%, every insider trade, management ({_ow})")
    check([it["widgetId"] for it in _own if it.get("mk") == ["us"]] == ["x_holder_moves", "x_insider_people", "x_insider_flow", "x_holders_13f", "x_schedule_13d", "sec_executive_compensation_sec_obb"],
          "the cards that read U.S. filings only say so: the page folds them for a listing elsewhere")
    check({"yfinance_ownership_major_yfinance_obb", "equity_ownership_share_statistics_yfinance_obb", "sec_beneficial_ownership_sec_obb", "yfinance_ownership_insider_purchases_yfinance_obb",
           "yfinance_ownership_insider_roster_yfinance_obb", "sec_pay_versus_performance_sec_obb"} <= {c["w"] for c in _own[-1]["choices"]}, "the sources' own tables are in the last card's library")
    # No half-empty row between cards, including when the key-gated cards move down.
    _company_tabs = (d["tabs"] for build in (out, keyless, no_v4, keyless_nov4)
                     for d in build["dashboards"] if d["id"] == "d:eq-company")
    for _t in (t for tabs in _company_tabs for t in tabs):
        _rows = {}
        for it in _t["items"]:
            for _y in range(it["y"], it["y"] + it["h"]):
                _rows[_y] = _rows.get(_y, 0) + it["w"]
        _last = max(it["y"] + it["h"] for it in _t["items"])
        _tail = min(it["y"] for it in _t["items"] if it["y"] + it["h"] == _last)
        if _t["id"] not in ("options", "filings-sec-data"):
            check(all(_rows.get(_y) == 40 for _y in range(_tail)), f"Company > {_t['name']}: every row above the last is full ({[(_y, _rows.get(_y)) for _y in range(_tail) if _rows.get(_y) != 40][:3]})")
    check([_wids(t)[-1] for t in (_tab("d:eq-calendar", "corporate"), _tab("d:filings", "search-read"))] == ["x_offerings", "x_deals_activism"]
          and _wids(_tab("d:filings", "search-read"))[-2] == "x_late_filings",
          "offerings, late-filing notices and deal filings come last on their tabs, so the cards before keep their ids")
    check(next(d for d in dashes if d["id"] == "d:eq-calendar").get("section") == "overview"
          and [d["id"] for d in dashes].index("d:eq-calendar") == [d["id"] for d in dashes].index("d:markets") + 1,
          "built: Calendars & Events is in Overview right after Markets Summary")
    _fin = _wids(_tab("d:eq-company", "financials"))
    check(_fin[:4] == ["x_financials", "x_financials_balance", "x_financials_cash", "x_fundamental_chart"],
          f"Company > Financials: statements, then the fundamental chart ({_fin})")
    _seg = _wids(_tab("d:eq-company", "segments"))
    check(_seg[:2] == ["x_segments", "x_segment_chart"],
          f"Company > Segments: segments table beside segment history chart ({_seg})")
    check([m["w"] for m in out["concepts"]["company.segments"]["members"]] == ["x_segments", "sec_segment_revenue_sec_obb"], "the 10-K text is a source of the segments card")
    _est = _wids(_tab("d:eq-company", "estimates"))
    check("equity_fundamental_historical_eps_yfinance_obb" not in _est
          and "equity_fundamental_historical_eps_yfinance_obb" not in _wids(_tab("d:eq-company", "dividends-events")),
          "Reported EPS history is no longer a standalone card on Estimates or Dividends & Events (available in More estimates)")
    _sm = _tab("d:eq-screen", "screener-movers")
    check([it["params"].get("category") for it in _sm["items"][:3]] == ["most_advanced", "most_declined", "most_active_share_volume"]
          and _wids(_sm)[3:5] == ["yfinance_screener_builder_obb", "equity_screener_finviz_obb"],
          f"Screener & Movers: gainers, losers, most active on top, then the screener builder and screener ({_wids(_sm)[:5]})")
    check("nasdaq_markets_movers_nasdaq_obb" not in [w for t in next(d for d in dashes if d["id"] == "d:markets")["tabs"] for w in _wids(t)],
          "Markets Summary no longer repeats the movers trio")
    check(_wids(_tab("d:markets", "news-calendar")) == ["x_news", "x_econ_calendar"], "Markets Summary > News & Calendar: monitor and economic calendar (Investing.com) only")
    _corp = _tab("d:eq-calendar", "corporate")
    _earn_m = (out["concepts"].get("equity.earnings_calendar") or {}).get("members", [])
    _earn = [(m["b"], m["w"]) for m in _earn_m]
    check(_wids(_corp)[:1] == ["x_earnings_calendar"] and not any(w.startswith("equity_calendar_earnings") for w in _wids(_corp))
          and _earn == [("x", "x_earnings_calendar"), ("v5", "equity_calendar_earnings_nasdaq_obb")],
          f"Calendars & Events > Corporate: the Investing.com earnings calendar first, Nasdaq only in its Source menu ({_wids(_corp)[:3]}, {_earn})")
    check(len(_earn_m) == 2 and _earn_m[1].get("p") == {"start_date": "@days:0", "end_date": "@days:7"}
          and set(_earn_m[1].get("dp") or []) >= {"country", "window", "day"},
          f"Nasdaq picked from the Source menu opens on the next 7 days and drops the Investing.com-only params: {_earn_m[1:]}")
    _mk_eq = _tab("d:markets", "equities")
    check([(it["widgetId"], it["params"].get("preset")) for it in _mk_eq["items"][:3]] == [("x_board", "global_indices"), ("x_perf_bars", "us_sectors"), ("x_board", "volatility")]
          and "themes" not in [it["params"].get("preset") for it in _mk_eq["items"]]
          and max(it["y"] + it["h"] for it in _mk_eq["items"]) <= 60, "Markets Summary > Equities: indices, sector ranking, volatility first; no themes; <= 60 rows")
    _mk_ov = _tab("d:markets", "overview")
    check("yfinance_tv_widget_obb" not in _wids(_mk_ov) and "fixed_income" not in [it["params"].get("preset") for it in _mk_ov["items"]]
          and max(it["y"] + it["h"] for it in _mk_ov["items"]) < 98, "Markets Summary > Overview: no chart embed or fixed-income board; shorter than before")
    check([it["params"].get("preset") or it["widgetId"] for it in _tab("d:markets", "rates-credit")["items"]]
          == ["x_global_yields", "x_policy_rates", "fixed_income", "credit_spreads", "treasury_yields", "x_cds_indices"],
          "Markets Summary > Rates & Credit: glance cards only")
    check(not {"x_fx_moves", "x_crypto_vol"} & set(_wids(_tab("d:markets", "fx-commodities-crypto"))), "Markets Summary > FX, Commodities & Crypto: deep cards out")
    _rk = [it["params"].get("preset") or it["widgetId"] for it in _tab("d:markets", "risk-geopolitics")["items"]]
    check("chokepoint_tankers" not in _rk and "x_gpr_table" not in _rk and {"risk_monitor", "gpr_daily", "x_chokepoints"} <= set(_rk),
          f"Markets Summary > Risk & Geopolitics: monitor, GPR, chokepoints kept; tankers and GPR by country out ({_rk})")
    _db = {it["widgetId"]: (it.get("chart") or {}).get("split") for it in _tab("d:crypto", "board")["items"] if it["widgetId"].startswith("deribit_")}
    check(len(_db) == 4 and set(_db.values()) == {"symbol", "currency"}, f"Crypto > Board: a line per coin on the Deribit charts, several can be picked ({_db})")
    check(_wids(_tab("d:eq-nordic", "market"))[-2:] == ["nasdaq_nordic_holidays_nasdaq_obb", "nasdaq_nordic_trading_hours_nasdaq_obb"],
          "Nordics > Market ends with holidays and trading hours")
    check(_wids(_tab("d:factors", "live"))[-2:] == ["x_correlation", "x_risk_stats"], "Factors > Live ends with correlation and risk")
    check([it["widgetId"] for it in _tab("d:news", "company")["items"]] == ["x_news_price", "x_news", "x_news_days", "news_company_yfinance_obb"],
          "News > Company: the price, the company's news, its days and the raw feeds")
    check({"nasdaq_nordic_news_nasdaq_obb", "x_news"} <= set(_wids(_tab("d:news", "regions"))), "News > Regions holds the regional feeds")
    _nm = _tab("d:news", "markets")["items"]
    check([(it["params"].get("mode"), it.get("news")) for it in _nm] == [("themes", None), (None, {"list": True}), ("monitor", None), ("monitor", None)],
          "News > Markets opens by theme beside the reader's own list, then newest first and the official releases")
    _dc = [it["params"].get("preset") for it in _tab("d:govfin", "debt-cash")["items"]]
    check("trade_uncertainty" not in _dc and "ustreasury_bulletin_us_treasury_obb" in _wids(_tab("d:govfin", "debt-cash")),
          "Government Finance > Debt & Cash: trade policy uncertainty left to Trade & Shipping")
    _cs = [it["params"].get("preset") or it["widgetId"] for it in _tab("d:credit", "spreads")["items"]]
    check(_cs[:4] == ["credit_spreads", "ig_by_rating", "hy_by_rating", "x_cds_indices"] and _cs.index("fixed_income") > _cs.index("credit_regions"),
          f"Credit > Spreads opens on option-adjusted spreads and CDS; credit ETFs after ({_cs[:8]})")
    _val = _wids(_tab("d:indices", "valuation"))
    check(_val[0] == "x_sp500_multiples" and "economy_share_price_index_oecd_obb" not in _val, f"Indices > Valuation: S&P 500 multiples first, no OECD share prices ({_val})")
    check("ecb_eligible_assets_ecb_obb" not in _wids(_tab("d:rates", "euro-area")), "Rates > Euro Area: ECB eligible assets left to Data Explorers > ECB")
    check(not {"economy_survey_bls_search_bls_obb", "economy_survey_bls_series_bls_obb"} & set(_wids(_tab("d:macro-us", "business-surveys"))),
          "U.S. Economy > Business Surveys: BLS explorers left to Data Explorers")
    _gs = [it["params"].get("preset") or it["widgetId"] for it in _tab("d:energy", "global-supply-flows")["items"]]
    check(_gs[:3] == ["oil_producers", "world_oil_balance", "chokepoint_tankers"] and "x_chokepoints" not in _gs and "gpr_daily" not in _gs and len(_gs) == 5,
          f"Energy > Global Supply & Flows: oil production, balance and tanker transits, JODI; chokepoints and GPR left to Trade and Economy by Country ({_gs})")

import dashboards as db_pkg  # noqa: E402
from dashboards import layouts as db_layouts, overrides as db_overrides  # noqa: E402

check(bd.CONCEPTS is db_overrides.CONCEPTS and bd.DASHBOARDS is db_layouts.DASHBOARDS,
      "W9: build_dashboards re-exports CONCEPTS and DASHBOARDS by identity from scripts/dashboards")
for _sym in ("CONCEPTS", "DASHBOARDS", "Index", "LAST_REPORT", "OPT_LABELS", "RENAMED_TABS",
             "REQUIRED_PARAMS", "SKIP", "TITLES", "build", "credentials", "load", "macro_key_provider", "slug"):
    check(hasattr(bd, _sym), f"W9: build_dashboards exports {_sym}")
check(db_pkg.CONCEPTS is db_overrides.CONCEPTS and db_pkg.DASHBOARDS is db_layouts.DASHBOARDS,
      "W9: dashboards package __init__ re-exports overrides and layouts")


# ---- layout review 1.3 (spec level, no catalog needed): sections, tab order, merged tabs and their renamed ids
_spec = {d["id"]: d for d in bd.DASHBOARDS}
_order = [d["id"] for d in bd.DASHBOARDS]
check(_spec["eq-calendar"]["section"] == "overview" and _order.index("eq-calendar") == _order.index("markets") + 1
      and [d["id"] for d in bd.DASHBOARDS if d["section"] == "overview"] == ["markets", "eq-calendar"],
      "Calendars & Events sits in Overview, second after Markets Summary (id eq-calendar kept)")


def _tids(did):
    return [bd.slug(t["name"]) for t in _spec[did]["tabs"]]


check(_tids("eq-company") == ["overview", "price-peers", "financials", "segments", "growth-ratios", "estimates", "ownership-insiders", "shorts-dark-pool",
                              "dividends-events", "options", "filings-sec-data"], f"Company tabs in analyst order, Segments tab after Financials ({_tids('eq-company')})")
check(_tids("eq-screen") == ["screener-movers", "sectors-industries", "themes", "lookup-reference"], f"Screeners & Movers: Screener & Movers first ({_tids('eq-screen')})")
check(_tids("eq-nordic") == ["market", "company", "rates-derivatives"], f"Nordics: Reference merged into Market ({_tids('eq-nordic')})")
check(_tids("news") == ["markets", "company", "regions"], f"News: the morning, a company, the regions ({_tids('news')})")
check(_tids("factors") == ["live", "fama-french"], f"Factors & Styles: Correlation & Risk merged into Live ({_tids('factors')})")
check(_tids("govfin") == ["debt-cash", "auctions", "fed-holdings-primary-dealers"], f"Government Finance: Fed Holdings & Primary Dealers ({_tids('govfin')})")
_ren_new = {"eq-company": {"segments-kpis": "financials"}, "eq-screen": {"screener": "screener-movers", "movers": "screener-movers"},
            "eq-nordic": {"reference": "market"}, "news": {"company-world": "company", "company-regional": "company", "regional": "regions"},
            "factors": {"correlation-risk": "live"}, "govfin": {"fed-balance-sheet-dealers": "fed-holdings-primary-dealers"}}
for _did, _m in _ren_new.items():
    for _old, _new in _m.items():
        check(bd.RENAMED_TABS.get(_did, {}).get(_old) == _new and _new in _tids(_did) and _old not in _tids(_did),
              f"{_did}: renamed tab {_old} -> {_new} (old id no longer built)")
for _did, _m in bd.RENAMED_TABS.items():
    check(not set(_m) & set(_m.values()), f"{_did}: a renamed-tab target is never itself an old id ({sorted(set(_m) & set(_m.values()))})")
    check(not set(_m) & set(_tids(_did)), f"{_did}: no built tab reuses an old renamed id ({sorted(set(_m) & set(_tids(_did)))})")
check(sum(len(d["tabs"]) for d in bd.DASHBOARDS) == 120, f"120 tab definitions after Company > Segments tab ({sum(len(d['tabs']) for d in bd.DASHBOARDS)})")
_gov, _spd = _spec["govfin"]["desc"], _spec["spending"]["desc"]
check("Federal Spending" in _gov and "Government Finance" in _spd, "Government Finance and Federal Spending descriptions point to each other")
for _ep, _t in (("index/available", "Available indices"), ("nasdaq/markets/status", "Market status and trading hours"), ("sec/schema_files", "SEC XBRL schema files"),
                ("yfinance/search", "Symbol search"), ("yfinance/private_companies", "Private companies"), ("yfinance/ownership/major", "Major holders"),
                ("yfinance/ownership/mutual_fund", "Mutual-fund holders"), ("equity/fundamental/metrics", "Key metrics"), ("commodity/price/spot", "Commodity spot prices"),
                ("tmx/markets/trades", "Recent trades (TMX)"), ("ustreasury/award", "Award detail"), ("nasdaq/nordic/news", "Nasdaq Nordic news"),
                ("famafrench/factors", "Fama-French factors"), ("famafrench/breakpoints", "Fama-French breakpoints"), ("ustreasury/bulletin", "Treasury Bulletin"),
                ("nasdaq/nordic/knocked_out", "Knocked-out leverage instruments"), ("economy/fred_search", "FRED search"),
                ("derivatives/futures/instruments", "Futures contract list"), ("equity/ownership/form_13f", "Form 13F (by filer)")):
    check(bd.TITLES.get(_ep) == _t, f"card title for {_ep}: {_t!r} ({bd.TITLES.get(_ep)!r})")


# ---- gatekeeper P2: V5 not answering -> one plain line and exit 1, never a traceback (launcher shows the last line)
import socket as _socket  # noqa: E402
import subprocess as _subprocess  # noqa: E402

with _socket.socket() as _s:
    _s.bind(("127.0.0.1", 0))
    _dead = _s.getsockname()[1]                       # a port nothing listens on once this socket closes
_env = dict(os.environ, TERMINAL_V5_PORT=str(_dead), TERMINAL_WITH_V4="0", TERMINAL_LOCAL_DIR=str(make_tmp_dir("bd-down-")))
_r = _subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboards.py")], capture_output=True, text=True, timeout=120,
                     env=_env, cwd=ROOT)
check(_r.returncode == 1 and "Traceback" not in _r.stderr + _r.stdout
      and _r.stderr.strip().splitlines()[-1].startswith(f"The OpenBB V5 data backend is not answering at http://127.0.0.1:{_dead}"),
      f"V5 down: build_dashboards prints one plain line and exits 1 ({_r.returncode}: {(_r.stderr or _r.stdout).strip()[-160:]})")

# review R9: V5 up but its widget list answers HTTP 500: said as 'answered HTTP 500', never 'not answering (str)'
import http.server as _hs  # noqa: E402
import threading as _th  # noqa: E402


class _Err500(_hs.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(500)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


_srv = _hs.ThreadingHTTPServer(("127.0.0.1", 0), _Err500)
_th.Thread(target=_srv.serve_forever, daemon=True).start()
try:
    _env = dict(_env, TERMINAL_V5_PORT=str(_srv.server_address[1]))
    _r = _subprocess.run([sys.executable, str(ROOT / "scripts" / "build_dashboards.py")], capture_output=True, text=True, timeout=120,
                         env=_env, cwd=ROOT)
finally:
    _srv.shutdown()
_last = (_r.stderr.strip().splitlines() or [""])[-1]
check(_r.returncode == 1 and "Traceback" not in _r.stderr + _r.stdout and "answered HTTP 500" in _last and "(str)" not in _last
      and "not answering" not in _last, f"V5 answers HTTP 500: one plain line naming the status ({_r.returncode}: {_last[:160]})")

done("test_generator")
