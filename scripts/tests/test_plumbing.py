"""Systemic-stress and market-plumbing views (composite/rates/plumbing.py), offline with recorded rows.

Every expected number below is worked out by hand from the fixture rows, not by the code under test."""

import datetime as dt

from _common import check, check_as_of, done

import composite as c
from composite.rates import cot_engine as ce
from composite.rates import plumbing as pl

TODAY = dt.date(2026, 12, 8)
CFTC_JSON = ce._get_json


def clear_caches():
    c._cache.clear()
    c._neg.clear()
    for f in c.CACHE_DIR.glob("cftc_*.json"):
        f.unlink()


def fake_json(routes):
    """_get_json stub: the first route whose key is in the URL answers; anything else fails like a dead source."""
    seen = []

    def get(url, timeout=30):
        seen.append(url)
        for key, body in routes.items():
            if key in url:
                if isinstance(body, Exception):
                    raise body
                return body
        raise c.CompositeError("no fixture for " + url, kind="upstream")
    get.seen = seen
    return get


def patched(get=None, fred=None):
    saved = pl._get_json, c._fred_any
    if get is not None:
        pl._get_json = ce._get_json = get       # Treasury futures positions come through the shared CFTC engine
    if fred is not None:
        c._fred_any = fred
    clear_caches()
    return saved


def restore(saved):
    pl._get_json, c._fred_any = saved
    ce._get_json = CFTC_JSON
    clear_caches()


def trace(out, name_start):
    return next(t for t in out["data"] if t["name"].startswith(name_start))


# ---- 1. SOFR percentiles against IORB, same business day only
check(pl.spread_bp(5.45, 5.40) == 5.0, "SOFR99 5.45 - IORB 5.40 = +5 bp")
check(pl.spread_bp(5.45, None) is None and pl.spread_bp(None, 5.40) is None, "a missing leg blanks the spread")
check(pl.spread_bp(3.99, 3.86) == 13.0, "SOFR99 3.99 - SOFR1 3.86 = +13 bp (no float noise)")

NYFED = {"refRates": [  # NY Fed answers newest first, in percent
    {"effectiveDate": "2026-12-07", "type": "SOFR", "percentRate": 3.91, "percentPercentile1": 3.86, "percentPercentile99": 3.99},
    {"effectiveDate": "2026-12-04", "type": "SOFR", "percentRate": 3.91, "percentPercentile1": 3.87, "percentPercentile99": 3.98},
    {"effectiveDate": "2026-12-03", "type": "SOFR", "percentRate": 3.93, "percentPercentile1": 3.86, "percentPercentile99": 5.45},
]}
# IORB on calendar days, but nothing for 2026-12-07 yet: that day must stay blank, not take the 12-06 value
IORB = {"IORB": [["2026-12-03", 5.40], ["2026-12-04", 3.90], ["2026-12-05", 3.90], ["2026-12-06", 3.90]]}
saved = patched(fake_json({"newyorkfed.org": NYFED}), lambda ids, start: (IORB, {}))
try:
    out = pl.sofr_spreads(range="1Y", today=TODAY)
    iorb = trace(out, "SOFR99 - IORB")
    width = trace(out, "SOFR99 - SOFR1")
    check(iorb["x"] == ["2026-12-03", "2026-12-04", "2026-12-07"], "dates in order, SOFR business days only")
    check(iorb["y"] == [5.0, 8.0, None], "SOFR99 - IORB: +5 bp, 3.98 - 3.90 = +8 bp, then blank (no forward fill)")
    check(width["y"] == [159.0, 11.0, 13.0], "SOFR99 - SOFR1: 5.45-3.86, 3.98-3.87, 3.99-3.86 in bp")
    check(any("1 day" in n and "IORB" in n for n in out["notes"]), "the blank day is said in a note")
    check(out["units"] == {"spread": "bp"} and out["as_of"] == "2026-12-07", "unit declared, as_of = newest SOFR day")
    check([s["name"] for s in out["sources"]] == ["NY Fed", "FRED"], "sources: NY Fed SOFR percentiles, FRED IORB")
    env = c.dispatch("sofr_spreads", {"range": "1Y", "today": TODAY})
    check(env["status"] in ("ok", "partial") and env["sources"] and env["as_of"] == "2026-12-07", "dispatch keeps the envelope")
finally:
    restore(saved)

# IORB unreachable: SOFR width still drawn, the IORB spread blank and said, never stale values
saved = patched(fake_json({"newyorkfed.org": NYFED}), lambda ids, start: (_ for _ in ()).throw(c.CompositeError("FRED down", kind="upstream")))
try:
    out = pl.sofr_spreads(range="1Y", today=TODAY)
    check(all(v is None for v in trace(out, "SOFR99 - IORB")["y"]), "no IORB: the spread is blank")
    check(trace(out, "SOFR99 - SOFR1")["y"][-1] == 13.0 and any("IORB" in n for n in out["notes"]), "width kept, IORB failure noted")
finally:
    restore(saved)

# ---- 1b. OFR Short-term Funding Monitor: overnight repo by segment
OFR = {
    "REPO-DVP_AR_OO-P": [["2026-12-03", 3.96], ["2026-12-04", 3.92]],
    "REPO-GCF_AR_OO-P": [["2026-12-03", None], ["2026-12-04", 3.96]],
    "REPO-TRI_AR_OO-P": [["2026-12-03", 3.90], ["2026-12-04", 3.89]],
    "REPO-DVP_TV_OO-P": [["2026-12-03", 3176730061398.88], ["2026-12-04", 3064741752622.66]],
    "REPO-GCF_TV_OO-P": [["2026-12-03", 151000000000.0], ["2026-12-04", None]],
    "REPO-TRI_TV_OO-P": [["2026-12-03", 1882749208801.97], ["2026-12-04", 1998335194273.33]],
}
saved = patched(fake_json({f"mnemonic={k}&": v for k, v in OFR.items()}))
try:
    out = pl.ofr_repo(view="rates", range="1Y", today=TODAY)
    check(trace(out, "DVP")["y"] == [3.96, 3.92] and trace(out, "GCF")["y"] == [None, 3.96], "rates in percent; a disclosure-edit gap stays blank")
    check(out["units"] == {"rate": "%"} and out["as_of"] == "2026-12-04", "rate unit and as_of")
    vol = pl.ofr_repo(view="volumes", range="1Y", today=TODAY)
    check(trace(vol, "DVP")["y"] == [3176.73, 3064.74], "USD 3,176,730,061,398.88 = 3,176.73 usd_bn")
    check(trace(vol, "Tri-party")["y"] == [1882.75, 1998.34] and vol["units"] == {"volume": "usd_bn"}, "tri-party volume in usd_bn")
    check(any("non-centrally cleared bilateral" in n.lower() for n in out["notes"]), "says NCCBR is not in the public API")
finally:
    restore(saved)

# ---- 2. H.8 loans to nondepository financial institutions: level and YoY over exactly 52 weeks
H8 = [["2025-01-01", 1394.9217], ["2025-04-02", 1527.9850], ["2025-08-13", 1694.5908], ["2025-12-31", 1849.5168],
      ["2026-08-12", 2041.2561], ["2026-12-02", 2100.0]]
yoy = dict(pl.yoy_52w(H8))
# 2041.2561 / 1694.5908 - 1 = 346.6653 / 1694.5908 = 0.204572 -> 20.46 %
check(yoy["2026-08-12"] == 20.46, f"YoY 2026-08-12 vs 2025-08-13 (52 weeks) = 20.46%, got {yoy['2026-08-12']}")
check(yoy["2025-12-31"] is None, "2025-12-31 vs 2025-01-01 spans the 2025 reclassification steps: blank")
check(yoy["2026-12-02"] is None, "no observation exactly 52 weeks earlier (2025-12-03 missing): blank, never the nearest week")
saved = patched(fred=lambda ids, start: ({"LNFACBW027SBOG": H8}, {}))
try:
    out = pl.ndfi_loans(range="5Y", today=TODAY)
    lvl = trace(out, "Loans to nondepository")
    check(lvl["y"][-1] == 2100.0 and out["units"] == {"level": "usd_bn", "yoy": "%"}, "level in usd_bn, YoY in %")
    check(any("Memorandum item 17" in n for n in out["notes"]), "notes the Call Report RC-C Memo 17 break")
    check(out["as_of"] == "2026-12-02" and out["sources"][0]["name"] == "FRED", "as_of and FRED source")
finally:
    restore(saved)
saved = patched(fred=lambda ids, start: ({"LNFACBW027SBOG": H8[:2]}, {}))
try:
    try:
        pl.ndfi_loans(range="6M", today=TODAY)
        check(False, "only observations before the range: an error, not a crash")
    except pl.C.CompositeError as e:
        check("since" in str(e), "only observations before the range: a clear error, never an IndexError")
finally:
    restore(saved)
# as_of = newest date with a plotted value, never a blank last row
check(pl._newest_dated(["a", "b", "c"], [1, 2, None], [None, None, None]) == "b", "blank last row is not the as_of")
check(pl._newest_dated(["a"], [None]) is None, "no value at all: None")

# ---- 3. Treasury auction demand stress (Fiscal Data), one real row checked by hand
AUCTIONS = {"data": [
    # 10-year note, 2026-08-12, as published by Fiscal Data auctions_query
    {"auction_date": "2026-08-12", "security_type": "Note", "security_term": "10-Year", "original_security_term": "10-Year",
     "inflation_index_security": "No", "floating_rate": "No", "high_yield": "4.6830", "avg_med_yield": "4.630000",
     "bid_to_cover_ratio": "2.530000", "primary_dealer_accepted": "3597810000", "comp_accepted": "41821613600", "total_accepted": "52623557100"},
    {"auction_date": "2026-09-17", "security_type": "Note", "security_term": "9-Year 10-Month", "original_security_term": "10-Year",
     "inflation_index_security": "Yes", "floating_rate": "No", "high_yield": "2.6530", "avg_med_yield": "2.577000",
     "bid_to_cover_ratio": "2.240000", "primary_dealer_accepted": "2300024000", "comp_accepted": "18883984000", "total_accepted": "21860454000"},
    {"auction_date": "2026-10-22", "security_type": "Note", "security_term": "10-Year", "original_security_term": "10-Year",
     "inflation_index_security": "No", "floating_rate": "No", "high_yield": "null", "avg_med_yield": "null",
     "bid_to_cover_ratio": "null", "primary_dealer_accepted": "null", "comp_accepted": "null", "total_accepted": "null"},
]}
row = pl.auction_row(AUCTIONS["data"][0])
# 3,597,810,000 / 41,821,613,600 competitive = 0.086028 -> 8.60 % (dealers + direct + indirect = competitive); (4.683 - 4.630) x 100 = 5.3 bp
check(row["dealer_takedown_pct"] == 8.6, f"primary-dealer takedown 8.60% of competitive, got {row['dealer_takedown_pct']}")
check(row["tail_proxy_bp"] == 5.3 and row["bid_to_cover"] == 2.53, "high minus median 5.3 bp, bid-to-cover 2.53x")
check(pl.auction_row(AUCTIONS["data"][2]) is None, "an announced auction without results is left out, never zero")
saved = patched(fake_json({"auctions_query": AUCTIONS}))
try:
    out = pl.auction_stress(term="10-Year", range="5Y", today=TODAY)
    check(trace(out, "Primary-dealer takedown")["x"] == ["2026-08-12"], "TIPS and unresulted auctions excluded")
    check(out["data"][2]["name"].startswith("High–Median Spread (Tail Proxy)") and out["data"][2]["customdata"][0][0] == "10-Year",
          "auction label and original term retained")
    check(any("proxy" in t["name"].lower() for t in out["data"]) and any("when-issued" in n for n in out["notes"]), "tail labelled a proxy")
    check(any("upstream lag" in n and "2026-08-12" in n for n in out["notes"]), "2026-08-12 is 118 days before 2026-12-08: a staleness note")
    check(out["units"] == {"dealer_takedown": "%", "bid_to_cover": "x", "tail_proxy": "bp"} and out["as_of"] == "2026-08-12", "units and as_of")
    try:
        pl.auction_stress(term="11-Year", today=TODAY)
        check(False, "unknown term refused")
    except c.CompositeError as e:
        check(e.kind == "input", "unknown term is an input error")
finally:
    restore(saved)

# ---- 3b. CFTC TFF: leveraged funds net position in Treasury futures
TFF = [
    {"report_date_as_yyyy_mm_dd": "2026-11-24T00:00:00.000", "cftc_contract_market_code": "043602", "open_interest_all": "6595402",
     "lev_money_positions_long": "543465", "lev_money_positions_short": "3110381"},
    {"report_date_as_yyyy_mm_dd": "2026-11-24T00:00:00.000", "cftc_contract_market_code": "042601", "open_interest_all": "4184219",
     "lev_money_positions_long": "577902", "lev_money_positions_short": "1722798"},
    {"report_date_as_yyyy_mm_dd": "2026-12-01T00:00:00.000", "cftc_contract_market_code": "043602", "open_interest_all": "6256437",
     "lev_money_positions_long": "600018", "lev_money_positions_short": "3068482"},
]
saved = patched(fake_json({"publicreporting.cftc.gov": TFF}))
try:
    out = pl.ust_leveraged_funds(range="3Y", today=TODAY)
    ten = trace(out, "10-year")
    # 543,465 - 3,110,381 = -2,566,916; 600,018 - 3,068,482 = -2,468,464 contracts
    check(ten["y"] == [-2566.916, -2468.464], f"10-year net = long - short, thousands of contracts: {ten['y']}")
    check(trace(out, "2-year")["y"] == [-1144.896], "2-year: 577,902 - 1,722,798 = -1,144,896")
    check(out["units"] == {"net_position": "contracts_k"} and out["as_of"] == "2026-12-01", "unit and as_of (report date)")
    check(out["controls"]["freq"] == "semiweekly" and "Tuesday" not in str(out), "TFF follows actual report dates")
    check("futures only" in out["convention"], "convention names the report")
finally:
    restore(saved)

semiweekly = [dict(TFF[-1], report_date_as_yyyy_mm_dd=f"2026-12-{day}T00:00:00.000", lev_money_positions_long=str(longs))
              for day, longs in [(14, 600000), (16, 650000)]]
saved = patched(fake_json({"publicreporting.cftc.gov": semiweekly}))
try:
    out = pl.ust_leveraged_funds(range="3Y", today=dt.date(2026, 12, 18))
    ten = trace(out, "10-year")
    check(ten["x"] == ["2026-12-14", "2026-12-16"] and ten["y"] == [-2468.482, -2418.482], "TFF retains both reports in one week")
    check(out["as_of"] == "2026-12-16" and "2026-12-16" in out["layout"]["annotations"][0]["text"], "TFF labels the Wednesday report")
finally:
    restore(saved)

# ---- as_of through dispatch: the newest data point each view used, two inputs per route (test_asof counts these)
def via(route, params, get=None, fred=None):
    saved = patched(get, fred)
    try:
        return c.dispatch(route, dict(params, today=TODAY))
    finally:
        restore(saved)


ny_old = {"refRates": NYFED["refRates"][1:]}            # without 2026-12-07: newest SOFR day 2026-12-04
check_as_of("sofr_spreads", via("sofr_spreads", {}, fake_json({"newyorkfed.org": NYFED}), lambda i, s: (IORB, {})), "2026-12-07", "SOFR to the 7th")
check_as_of("sofr_spreads", via("sofr_spreads", {"range": "3Y"}, fake_json({"newyorkfed.org": ny_old}), lambda i, s: (IORB, {})), "2026-12-04", "SOFR to the 4th")
ofr_routes = {f"mnemonic={k}&": v for k, v in OFR.items()}
check_as_of("ofr_repo", via("ofr_repo", {"view": "rates"}, fake_json(ofr_routes)), "2026-12-04", "rates: GCF's last day counts")
ofr_vol = dict(ofr_routes, **{"mnemonic=REPO-TRI_TV_OO-P&": [["2026-12-03", 1.0e12]], "mnemonic=REPO-DVP_TV_OO-P&": [["2026-12-03", 2.0e12], ["2026-12-04", None]]})
check_as_of("ofr_repo", via("ofr_repo", {"view": "volumes"}, fake_json(ofr_vol)), "2026-12-03", "volumes: a blank last day is not data")
check_as_of("ndfi_loans", via("ndfi_loans", {}, fred=lambda i, s: ({"LNFACBW027SBOG": H8}, {})), "2026-12-02", "H.8 to 2 December")
check_as_of("ndfi_loans", via("ndfi_loans", {"range": "10Y"}, fred=lambda i, s: ({"LNFACBW027SBOG": H8[:-1]}, {})), "2026-08-12", "H.8 to 12 August")
check_as_of("auction_stress", via("auction_stress", {"term": "10-Year"}, fake_json({"auctions_query": AUCTIONS})), "2026-08-12", "the resulted 10-year")
ten_more = {"data": AUCTIONS["data"] + [dict(AUCTIONS["data"][0], auction_date="2026-09-09", high_yield="4.8340", avg_med_yield="4.769000")]}
check_as_of("auction_stress", via("auction_stress", {"term": "10-Year", "range": "1Y"}, fake_json({"auctions_query": ten_more})), "2026-09-09", "a later reopening")
check_as_of("ust_leveraged_funds", via("ust_leveraged_funds", {}, fake_json({"publicreporting.cftc.gov": TFF})), "2026-12-01", "report of 1 December")
check_as_of("ust_leveraged_funds", via("ust_leveraged_funds", {"range": "1Y"}, fake_json({"publicreporting.cftc.gov": TFF[:2]})), "2026-11-24", "report of 24 November")

# ---- registration, sources, widgets, placement
VIEWS = ("sofr_spreads", "ofr_repo", "ndfi_loans", "auction_stress", "ust_leveraged_funds")
check(all(v in c.ROUTES for v in VIEWS), "routes registered")
check(all(c.static_sources(v, {}) for v in VIEWS), "every view states its sources")
import xwidgets  # noqa: E402
ws = xwidgets.widgets()
check(all(f"x_{v}" in ws and ws[f"x_{v}"]["endpoint"] == f"/x/{v}" for v in VIEWS), "one widget per view")
from dashboards import layouts as L  # noqa: E402


def tab(did, name):
    d = next(d for d in L.DASHBOARDS if d["id"] == did)
    return next(t for t in d["tabs"] if t["name"] == name)


def placed(t):
    cards = [s for row in t["rows"] for s in row] + [s for s in t["auto"] if isinstance(s, dict)]
    return {s["ep"][2:] for s in cards if str(s.get("ep", "")).startswith("x:")}


check({"sofr_spreads", "ofr_repo"} <= placed(tab("rates", "Money Markets")), "Money Markets: SOFR spreads and OFR repo")
check("ndfi_loans" in placed(tab("credit", "Private Credit & Loans")) and "ndfi_loans" in placed(tab("banking", "Loans & Deposits")), "NDFI loans on both tabs")
check("auction_stress" in placed(tab("govfin", "Auctions")), "auction stress on Auctions")
check("ust_leveraged_funds" in placed(tab("futures", "Positioning (COT)")), "leveraged funds on Positioning (COT)")
done("test_plumbing")
