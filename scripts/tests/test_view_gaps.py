"""Agent audit P5, view side: fields added to the views are shown on the cards and declared in the column registry
(contract.COLUMNS); snapshot figures as a row, comps with an explicit peer list and PEG, and the SOFR / ESTR OIS curves
as rows, each with a hand-computed case."""

from _common import check, check_as_of, done, refused

import composite as C
import xwidgets
from composite.core import contract as K
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
XW = xwidgets.widgets()


def cols_of(wid):
    return {c["field"]: c for c in XW[wid]["data"]["table"]["columnsDefs"]}


def fresh():
    C._cache.clear(); C._backoff.clear(); C._neg.clear()


# ---- part 1: the fields added last round are table columns on their cards, with the unit their registry entry declares
bond = cols_of("x_bond_lookup")
for f in ("ytc", "ytw", "benchmark_yield"):
    check(f in bond and bond[f]["cellDataType"] == "number" and bond[f].get("suffix") == "%" and K.column_unit("bond_lookup", f)[0] == "pct",
          f"bond lookup shows {f} as a percent number column (declared pct)")
for f in ("ytw_basis", "g_basis"):
    check(f in bond and bond[f]["cellDataType"] == "text" and K.column_unit("bond_lookup", f)[0] == "text", f"bond lookup shows {f} as text")
order = list(bond)
check(order.index("ytm") < order.index("ytc") < order.index("ytw") < order.index("g_spread") and order.index("benchmark_yield") > order.index("g_spread"),
      f"yields together, the G-spread's benchmark after it ({order})")
cm = cols_of("x_country_monitor")
check(all(f in cm and cm[f]["cellDataType"] == "text" for f in ("unemp_series", "unemp_vintage"))
      and list(cm).index("unemp_m") < list(cm).index("unemp_series") < list(cm).index("unemp_vintage"),
      "country monitor shows the unemployment series and its vintage next to its month")
check("trimmed mean" in XW["x_comps"]["description"], "the comps card names the trimmed-mean row")
js = (ROOT / "terminal" / "static" / "table.js").read_text(encoding="utf-8")
check("trimmed: 1" in js and 'kind === "trimmed"' in js, "table.js recomputes the trimmed-mean row when a peer is left out")

# ---- part 3: the snapshot's key figures as a table row (shares, beta, market cap, EV, analyst target), units declared
from composite.equity import lookup as _lookup  # noqa: E402

_lookup.PREFETCH_ESTIMATES = False
SNAP = {}
_saved = (C._first, C._usd_rates, C.cached_complete)
C._first = lambda path, sym, **kw: SNAP.get(path, {})
C._usd_rates = lambda ccys: {}
C.cached_complete = lambda key, ttl, fn: fn()


def snap(ccy="USD", t_ccy="USD", industry=None, mcap=100.0, ev=120.0):
    SNAP.clear()
    SNAP.update({"equity/profile": {"name": "Test Co", "currency": ccy, "industry_category": industry, "shares_outstanding": 2_000_000, "beta": 1.3},
                 "equity/fundamental/metrics": {"market_cap": mcap, "enterprise_value": ev, "currency": ccy, "beta": 1.25},
                 "equity/price/quote": {"last_price": 50.0, "prev_close": 49.0, "currency": ccy},
                 "equity/estimates/consensus": {"target_consensus": 60.0, "target_low": 40.0, "target_high": 75.0, "current_price": 50.0,
                                                "currency": t_ccy, "number_of_analysts": 20},
                 "yfinance/company_calendar": {}})
    return C.snapshot(symbol="TST")


try:
    s = snap()
    r = s["results"][0]
    # EV = market cap + debt - cash: 100 + 30 - 10 = 120 (Yahoo's figure, one currency: kept as sent)
    check(r["enterprise_value"] == 100 + 30 - 10 == 120 and r["market_cap"] == 100 and s["currency"] == "USD",
          f"snapshot row: EV 120 = 100 + 30 - 10 in the answer's currency ({r})")
    check(r["shares_outstanding"] == 2_000_000 and r["beta"] == 1.25 and r["analysts"] == 20, "snapshot row: shares, beta (key statistics first), analysts")
    check(r["target_mean"] == 60 and r["target_low"] == 40 and r["target_high"] == 75 and r["target_currency"] == "USD"
          and abs(r["target_upside"] - 0.2) < 1e-12, "snapshot row: target 60 against 50 -> +20% upside, target currency named")
    check("| Price target (mean, low – high) | 60.00 USD (+20%)" in s["content"], "the snapshot text is unchanged")
    left = sorted(k for k, v in r.items() if isinstance(v, (int, float)) and K.column_unit("snapshot", k) is None)
    check(not left and K.column_unit("snapshot", "enterprise_value")[0] == "ccy" and K.column_unit("snapshot", "beta")[0] == "ratio",
          f"every number in the snapshot row is declared ({left})")
    g = snap("GBp", "GBp")
    gr = g["results"][0]
    check(g["currency"] == "GBP" and gr["target_currency"] == "GBp" and abs(gr["target_upside"] - 0.2) < 1e-12,
          "a pence quote: market cap and EV in GBP, the target in GBp as named, upside within the one currency")
    x = snap("EUR", "USD")["results"][0]
    check(x["target_mean"] == 60 and x["target_upside"] is None and x["target_currency"] == "USD", "target in USD, price in EUR: no upside")
    n = snap("JPY", "")
    check(n["results"][0]["target_mean"] is None and any("did not name its currency" in t for t in n["notes"]),
          "target currency not named: target blank with a note (never inferred)")
    b = snap(industry="Banks - Diversified")
    check(b["results"][0]["enterprise_value"] is None and b["results"][0]["market_cap"] == 100 and any("bank" in t for t in b["notes"]),
          "a bank: EV blank with a note, market cap kept")
finally:
    C._first, C._usd_rates, C.cached_complete = _saved
    _lookup.PREFETCH_ESTIMATES = True

# ---- part 4: comps. PEG = forward P/E / EPS growth in percent: 18 / 12 = 1.50, through multiple(); an explicit peer list
# is used as given (peers outside Yahoo's industry), the automatic set never asked for
import composite.equity.comps as CM  # noqa: E402


def collect(fn):
    r = C._collect(fn)
    return (r.value, list(r.blanked)) if isinstance(r, C.Partial) else (r, [])


v, b = collect(lambda: [CM.peg(18.0, 0.12, "A"), CM.peg(18.0, -0.05, "B"), CM.peg(18.0, 0.0, "Z"), CM.peg(None, 0.12, "C"), CM.peg(18.0, None, "D")])
check(abs(v[0] - 18 / 12) < 1e-12 and round(v[0], 2) == 1.50 and v[1:] == [None, None, None, None], f"PEG 18 / 12 = 1.50; blank otherwise ({v})")
check(b == ["PEG for B left blank: EPS growth zero or negative (-5.0%)", "PEG for Z left blank: EPS growth zero or negative (+0.0%)"],
      f"a note for zero or negative growth, none for a missing figure ({b})")
check("peg" in CM.MULTIPLES and "peg" in CM.COMP_FIELDS and K.column_unit("comps", "peg")[0] == "x"
      and cols_of("x_comps")["peg"].get("suffix") == "x" and list(cols_of("x_comps")).index("fwd_pe") + 1 == list(cols_of("x_comps")).index("peg"),
      "PEG is a declared comps multiple (x), shown after the forward P/E")
MET = {s: {"symbol": s, "currency": "USD", "market_cap": 1e11, "enterprise_value": 1.1e11, "forward_pe": f, "earnings_growth": g}
       for s, f, g in (("SUBJ", 18.0, 0.12), ("P1", 20.0, 0.10), ("P2", 30.0, 0.20), ("P3", 12.0, -0.10))}
saved = {k: getattr(C, k) for k in ("api", "_meta", "_profiles", "_usd_rates", "_peers")}
try:
    C.api = lambda base, path, **kw: [dict(MET[x]) for x in kw["symbol"].split(",") if x in MET] if path == "equity/fundamental/metrics" else []
    C._meta = lambda syms: {x: {"name": x, "currency": "USD"} for x in syms}
    C._profiles = lambda syms: {x: {"industry": "Software" if x != "P2" else "Semiconductors", "sector": "Technology"} for x in syms}
    C._usd_rates = lambda ccys: {"USD": 1.0}

    def no_auto(sym):
        raise AssertionError("the automatic peer set was asked for although peers were given")
    C._peers = no_auto
    fresh(); CM._METRICS.clear()
    out = C.dispatch("comps", {"symbol": "SUBJ", "peers": "P1,P2,P3"})
    res = {r["symbol"]: r for r in out["results"] if not r.get("_pin")}
    check(out["peers"] == ["P1", "P2", "P3"] and out["auto"] is False and out["peer_sectors"]["P2"]["industry"] == "Semiconductors",
          "an explicit peer list is used as given, across industries")
    check(abs(res["SUBJ"]["peg"] - 1.5) < 1e-12 and abs(res["P1"]["peg"] - 2.0) < 1e-12 and abs(res["P2"]["peg"] - 1.5) < 1e-12 and res["P3"]["peg"] is None,
          f"PEG per row: 18/12 = 1.50, 20/10 = 2.00, 30/20 = 1.50, negative growth blank ({[res[s]['peg'] for s in res]})")
    pins = {r["_stat"]: r for r in out["results"] if r.get("_pin")}
    check(abs(pins["median"]["peg"] - 1.75) < 1e-12 and pins["low"]["peg"] == 1.5, "peer PEG median (1.50 + 2.00) / 2 = 1.75, subject left out")
    with patch.object(CM, "_peer_reasons", return_value={
        "P1": {"signals": {"residual": .72, "filing": 1}, "reason": "Similar business + filings"},
    }):
        auto = C.dispatch("comps", {"symbol": "SUBJ"})
        check(auto["peers"] == ["P1"] and any("SEC" in s["name"] for s in auto["sources"])
              and "SPY" in auto["convention"] and "competitor" in auto["convention"] and auto.get("as_of_na"),
              "automatic comps attribute filings and explain the limits of both signals")
    check(any("PEG for P3 left blank" in n for n in out.get("notes") or []), f"the blank PEG is noted on the answer ({out.get('notes')})")
finally:
    for k_, v_ in saved.items():
        setattr(C, k_, v_)
    fresh(); CM._METRICS.clear()
check("type your own list" in XW["x_comps"]["description"] and "used as given" in XW["x_comps"]["description"]
      and "same sector" in (CM.comps.__doc__ or ""), "the comps card and view document the explicit list and the same-sector fallback")

# ---- part 6: SOFR and ESTR OIS curves as rows (/x/ois_curves, V5 cftc/ois_curve), units declared, priced day kept
import composite.rates.ois as OIS  # noqa: E402

V5_OIS = {
    "USD": [{"date": "2026-12-09", "currency": "USD", "benchmark": "SOFR", "tenor": "30Y", "tenor_years": 30.019178, "maturity_date": "2056-12-08",
             "as_of_date": "2026-12-09", "staleness_days": 0, "rate": 4.705, "curve_type": "par", "num_trades": 105},
            {"date": "2026-12-09", "currency": "USD", "benchmark": "SOFR", "tenor": "1W", "tenor_years": 0.019178, "maturity_date": "2026-12-15",
             "as_of_date": "2026-12-08", "staleness_days": 1, "rate": 4.17406, "curve_type": "par", "num_trades": 1},
            {"date": "2026-12-09", "currency": "USD", "benchmark": "SOFR", "tenor": "15Y", "tenor_years": 15.0137, "maturity_date": "2041-12-09",
             "as_of_date": "2026-11-27", "staleness_days": 12, "rate": None, "curve_type": "par", "num_trades": 3}],
    "EUR": [{"date": "2026-12-08", "currency": "EUR", "benchmark": "ESTR", "tenor": "10Y", "tenor_years": 10.008219, "maturity_date": "2036-12-08",
             "as_of_date": "2026-12-08", "staleness_days": 0, "rate": 2.81, "curve_type": "par", "num_trades": 40},
            {"date": "2026-12-08", "currency": "EUR", "benchmark": "EURIBOR", "tenor": "5Y", "tenor_years": 5.0, "rate": 2.5}],
}
asked_ois = []
saved = C.api
import json  # noqa: E402
import mcp_server as M  # noqa: E402
from ai import tools as ai_tools  # noqa: E402

try:
    def fake_api(base, path, **kw):
        asked_ois.append((path, kw.get("currency"), kw.get("curve_type")))
        if kw.get("currency") == "EUR" and FAIL_EUR:
            raise C.CompositeError("CFTC did not answer", kind="upstream")
        return [dict(r) for r in V5_OIS[kw["currency"]]]
    C.api = fake_api
    FAIL_EUR = False
    fresh()
    direct = OIS.ois_curves(currency="USD")
    check(direct.get("sources") == [OIS.SOURCE], f"ois_curves() returns sources directly ({direct.get('sources')})")
    fresh()
    o = C.dispatch("ois_curves", {})
    rows = o["results"]
    check([(r["benchmark"], r["tenor"]) for r in rows] == [("SOFR", "1W"), ("SOFR", "15Y"), ("SOFR", "30Y"), ("ESTR", "10Y")],
          f"SOFR then ESTR rows, each by tenor; the EURIBOR row left out ({[(r['benchmark'], r['tenor']) for r in rows]})")
    check(rows[2]["rate"] == 4.705 and rows[2]["tenor_years"] == 30.019178 and rows[2]["trades"] == 105 and rows[2]["priced_on"] == "2026-12-09"
          and rows[0]["staleness_days"] == 1 and rows[1]["rate"] is None, "rates in percent as sent; the priced day and its age kept; a missing rate stays blank")
    check_as_of("ois_curves", o, "2026-12-09", "SOFR curve of the 9th, ESTR of the 8th")
    check(o["as_of"] == "2026-12-09" and o["sources"] and o["sources"][0]["name"] == "CFTC" and "ACT/360" in o["convention"],
          "as_of = the freshest curve date; CFTC named; the day-count convention stated")
    nt = " ".join(o.get("notes") or [])
    check("EURIBOR" in nt and "SOFR: 15Y last priced more than 7 days" in nt and "no rate at 15Y" in nt, f"notes name the left-out, stale and blank rows ({nt})")
    left = sorted({k for r in rows for k, v in r.items() if isinstance(v, (int, float)) and K.column_unit("ois_curves", k) is None})
    check(not left and K.column_unit("ois_curves", "rate")[0] == "pct" and K.column_unit("ois_curves", "staleness_days")[0] == "days",
          f"every number column of the OIS rows is declared ({left})")
    check(("cftc/ois_curve", "USD", "par") in asked_ois and ("cftc/ois_curve", "EUR", "par") in asked_ois, "V5 cftc/ois_curve asked for USD and EUR, par")
    fresh()
    z = C.dispatch("ois_curves", {"currency": "EUR", "curve_type": "zero"})
    check_as_of("ois_curves", z, "2026-12-08", "ESTR alone, curve of the 8th")
    check([r["curve_type"] for r in z["results"]] == ["zero"] and ("cftc/ois_curve", "EUR", "zero") in asked_ois, "curve_type=zero passed through and stated per row")
    FAIL_EUR = True
    fresh()
    pt = C.dispatch("ois_curves", {})
    check([r["benchmark"] for r in pt["results"]] == ["SOFR"] * 3 and pt.get("status") == "partial", f"ESTR down: SOFR rows, a partial answer ({pt.get('status')})")
finally:
    C.api = saved
    fresh()
msg = refused("ois_curves", {"currency": "GBP"}, "input")
check("USD (SOFR) or EUR (ESTR)" in (msg or ""), "a currency without a curve here is an input error naming the two")
check(OIS.static_sources("ois_curves") == [OIS.SOURCE], "the OIS view names its source without fetching")

ois_q = M.list_views({"query": "ois"})
ois_by = {v["view"]: v for v in ois_q["views"]}
check("ois_curves" in ois_by, f"list_views(query='ois') returns ois_curves ({list(ois_by)})")
ois_entry = ois_by["ois_curves"]
ois_params = {p["name"]: p for p in ois_entry["params"]}
check(ois_entry["coverage"] == "set" and "USD" in (ois_params["currency"].get("options") or [])
      and "EUR" in (ois_params["currency"].get("options") or [])
      and ois_params["curve_type"].get("options") == ["par", "zero"],
      f"ois_curves catalog params declare currency USD/EUR and curve_type par/zero ({ois_entry})")
rates_views = {v["view"] for v in M.list_views({"category": "rates"})["views"]}
check("ois_curves" in rates_views, "list_views(category='rates') includes ois_curves")
spec_chars = len(json.dumps(ai_tools.tool_specs(True), separators=(",", ":")))
check(spec_chars <= 21_500, f"tool-definition char budget <= 21,500 ({spec_chars})")

done("test_view_gaps")
