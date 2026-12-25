"""Comparable companies (composite/equity/comps.py): the pinned peer median, 20% trimmed mean, mean, high and low, over the peers only,
worked by hand; a bank's blank EV/EBITDA left out of them; a column no peer has stays blank."""

from unittest.mock import patch

from _common import check, done

import composite as C
import composite.equity.comps as CM

STATS = [("Peer median", "median"), ("Peer trimmed mean (20%)", "trimmed"), ("Peer mean", "mean"), ("Peer high", "high"), ("Peer low", "low")]

# ---- peer_stats on rows: 4 peers, P/E 10, 20, 30, 60 -> median (20+30)/2 = 25, trimmed (floor(0.2 x 4) = 0 cut) = mean 120/4 = 30,
# high 60, low 10
peers = [{"symbol": s, "pe": pe, "beta": b} for s, pe, b in (("A", 10, 1.0), ("B", 20, None), ("C", 30, "n/a"), ("D", 60, float("nan")))]
out = CM.peer_stats(peers)
check([(r["name"], r["_stat"]) for r in out] == STATS and all(r["_pin"] is True and r["symbol"] == "" for r in out), "five pinned rows, labelled")
check([r["pe"] for r in out] == [25.0, 30.0, 30.0, 60, 10], f"P/E median 25, trimmed 30, mean 30, high 60, low 10 ({[r['pe'] for r in out]})")
check([r["beta"] for r in out] == [1.0, 1.0, 1.0, 1.0, 1.0], "only finite values count (one beta of four)")
check(all("roe" not in r for r in out), "a column no peer has stays blank")
# odd count: 3 peers, one without a P/E -> 10 and 30: median 20, mean 20
odd = CM.peer_stats([{"pe": 10}, {"pe": None}, {"pe": 30}])
check([r["pe"] for r in odd] == [20.0, 20.0, 20.0, 30, 10], f"two values of three: median 20, trimmed 20, mean 20 ({[r['pe'] for r in odd]})")
odd3 = CM.peer_stats([{"pe": 10}, {"pe": 40}, {"pe": 30}])
check(odd3[0]["pe"] == 30 and odd3[1]["pe"] == 80 / 3 and odd3[2]["pe"] == 80 / 3, "three values: the middle one; trimmed = mean 80/3 (none cut)")
check(all(set(r) == {"name", "symbol", "_pin", "_stat"} for r in CM.peer_stats([])), "no peers: labels only")

# ---- through comps(): subject P/E 50 never counted; a bank peer's EV/EBITDA is blank and left out
MET = {"SUBJ": {"pe_ratio": 50.0, "enterprise_to_ebitda": 40.0},
       "P1": {"pe_ratio": 10.0, "enterprise_to_ebitda": 8.0}, "P2": {"pe_ratio": 20.0, "enterprise_to_ebitda": 12.0},
       "P3": {"pe_ratio": 30.0, "enterprise_to_ebitda": 9.0}, "BANK": {"pe_ratio": 60.0, "enterprise_to_ebitda": 5.0}}
for s, m in MET.items():
    m.update(symbol=s, currency="USD", market_cap=1e11, enterprise_value=1.1e11)
saved = {k: getattr(C, k) for k in ("api", "_meta", "_profiles", "_usd_rates")}
try:
    C.api = lambda base, path, **kw: [dict(MET[x]) for x in kw["symbol"].split(",") if x in MET] if path == "equity/fundamental/metrics" else []
    C._meta = lambda syms: {x: {"name": x + " name", "currency": "USD"} for x in syms}
    C._profiles = lambda syms: {x: {"industry": "Banks - Diversified" if x == "BANK" else "Software"} for x in syms}
    C._usd_rates = lambda ccys: {"USD": 1.0}
    C._cache.clear(); CM._METRICS.clear()
    res = C.dispatch("comps", {"symbol": "SUBJ", "peers": "P1,P2,P3,BANK"})["results"]
    check(res[0]["symbol"] == "SUBJ" and res[0]["_hl"] and [r["symbol"] for r in res[1:5]] == ["P1", "P2", "P3", "BANK"], "subject first, peers next")
    tail = res[5:]
    check([(r["name"], r["_stat"]) for r in tail] == STATS and all(r["_pin"] for r in tail), "the five pinned rows last")
    check([r["pe"] for r in tail] == [25.0, 30.0, 30.0, 60.0, 10.0], f"P/E over peers only, subject's 50 left out ({[r['pe'] for r in tail]})")
    check(res[4]["ev_ebitda"] is None, "bank: EV/EBITDA blank")
    check([r["ev_ebitda"] for r in tail] == [9.0, 29 / 3, 29 / 3, 12.0, 8.0], f"EV/EBITDA over 8, 12, 9: bank left out ({[r['ev_ebitda'] for r in tail]})")
    check(all(r.get("roe") is None for r in tail), "a column no peer has stays blank")
    out_all = C.dispatch("comps", {"symbol": "SUBJ", "peers": "P1,P2,P3,BANK"})
    check(out_all["peer_sectors"]["BANK"] == {"sector": "", "industry": "Banks - Diversified"} and set(out_all["peer_sectors"]) == {"SUBJ", "P1", "P2", "P3", "BANK"}
          and "excluded" not in out_all, "peer_sectors metadata for every symbol with a profile")

    # ---- exclude: peers with P/E 20, 30, 100 -> median 30, mean 150/3 = 50; leaving out the 100 -> median (20+30)/2 = 25, mean 25
    MET.update({"Q1": {"pe_ratio": 20.0}, "Q2": {"pe_ratio": 30.0}, "Q3": {"pe_ratio": 100.0}})
    for s_ in ("Q1", "Q2", "Q3"):
        MET[s_].update(symbol=s_, currency="USD", market_cap=1e11, enterprise_value=1.1e11)
    C._cache.clear(); CM._METRICS.clear()
    full = C.dispatch("comps", {"symbol": "SUBJ", "peers": "Q1,Q2,Q3"})
    pins = {r["_stat"]: r for r in full["results"] if r.get("_pin")}
    check(pins["median"]["pe"] == 30.0 and pins["mean"]["pe"] == 50.0, f"all three peers: median 30, mean 50 ({pins['median']['pe']}, {pins['mean']['pe']})")
    asked = []
    real_api = C.api
    C.api = lambda base, path, **kw: asked.append(kw["symbol"]) or real_api(base, path, **kw)
    C._cache.clear(); CM._METRICS.clear()
    cut = C.dispatch("comps", {"symbol": "SUBJ", "peers": "Q1,Q2,Q3", "exclude": "q3"})
    pins = {r["_stat"]: r for r in cut["results"] if r.get("_pin")}
    check(pins["median"]["pe"] == 25.0 and pins["mean"]["pe"] == 25.0, f"Q3 excluded: median 25, mean 25 ({pins['median']['pe']}, {pins['mean']['pe']})")
    check([r["symbol"] for r in cut["results"] if not r.get("_pin")] == ["SUBJ", "Q1", "Q2"] and cut["peers"] == ["Q1", "Q2"]
          and cut["excluded"] == ["Q3"] and "Q3" not in cut["peer_sectors"], "excluded peer left out of rows, peers and sectors")
    check(all("Q3" not in a.split(",") for a in asked), f"no metrics fetched for the excluded peer ({asked})")
    C._cache.clear(); CM._METRICS.clear()
    same = C.dispatch("comps", {"symbol": "SUBJ", "peers": "Q1,Q2", "exclude": "SUBJ"})
    check(same["results"][0]["symbol"] == "SUBJ", "the subject itself is never excluded")
    C._cache.clear(); CM._METRICS.clear()
    MET["Q1"]["currency"] = None
    incomplete = C.dispatch("comps", {"symbol": "SUBJ", "peers": "Q1,Q2"})["results"]
    check(incomplete[1]["ev_usd"] is None and "currency" in incomplete[1]["note"] and incomplete[2]["ev_usd"] == 110,
          "an unknown reporting currency suppresses only the affected peer's EV")
finally:
    for k, v in saved.items():
        setattr(C, k, v)
    C._cache.clear(); CM._METRICS.clear()

# A real selection through the profile and recommendation adapters, with no network.
raw = [{"symbol": s, "name": s, "industry_category": "Banks - Regional", "sector": "Financial Services",
        "issue_type": "equity", "long_description": "Regional commercial banking deposits", "company_url": f"https://{s}.example",
        "stock_exchange": "NMS", "hq_country": "US", "cik": i, "currency": "USD", "market_cap": 1e11}
       for i, s in enumerate(("SUBJ", "P1", "P2"), 1)]
raw[1].update(stock_exchange=None, exchange="NYQ", hq_country=None, country="CA")


def yahoo(base, path, **kw):
    syms = kw.get("symbol", "").split(",")
    if path == "equity/profile":
        return [r for r in raw if r["symbol"] in syms]
    if path == "equity/fundamental/metrics":
        return [MET[s] for s in syms]
    return [{"symbol": "P2"}]


with patch.object(C, "api", yahoo), patch.object(C, "_meta", return_value={s: {"currency": "USD"} for s in MET}), \
     patch.object(C, "_download", return_value=b'{"finance":{"result":[{"recommendedSymbols":[{"symbol":"P1","score":0.22}]}]}}'):
    p = C._profiles(["P1", "SUBJ"])
    check(p["SUBJ"]["long_description"] == raw[0]["long_description"] and p["SUBJ"]["company_url"] == raw[0]["company_url"]
          and p["SUBJ"]["cik"] == 1 and p["SUBJ"]["exchange"] == "NMS" and p["SUBJ"]["country"] == "US"
          and p["P1"]["country"] == "CA" and p["P1"]["exchange"] == "NYQ", "preserve Yahoo profile evidence and fallback fields")
    check(C._yahoo_recs("SUBJ") == [{"symbol": "P1", "score": .22}], "raw recommendation score retained")
    check(C._peers("SUBJ") == ["P1", "P2"], "risk view still receives a ranked list of tickers")
    auto = C.dispatch("comps", {"symbol": "SUBJ"})
    check(auto["auto"] and list(auto["peer_reasons"]) == auto["peers"] and auto["sources"] and "Yahoo Finance" in auto["as_of_na"], "automatic provenance and envelope")
    check("bank:" in auto["results"][1]["note"] and auto["peer_reasons"]["P1"]["reason"] in auto["results"][1]["note"],
          "concise peer reason preserves bank conventions")
    check("peer" in auto["convention"].lower(), "selection convention on table")
    partial = C._collect(lambda: C._profiles(["P1", "MISSING"]))
    check(isinstance(partial, C.Partial) and partial.short, "incomplete profile batches use the short partial cache")
    with patch.object(C, "_yahoo_recs", side_effect=C.CompositeError("temporarily unavailable")):
        partial = C._collect(lambda: C._peers("P1"))
        check(isinstance(partial, C.Partial) and partial.short and partial.value == ["P2"], "degraded selection remains partial")
    CM._METRICS.clear()
    C._cache.clear()

# ---- A-S2: banks never emit false "revenue/EBITDA zero or negative" blank-notes; non-banks distinguish negative EV
neg_ev_bank = {"symbol": "C", "currency": "USD", "market_cap": 150e9, "enterprise_value": -80e9,
               "enterprise_to_revenue": -0.934, "enterprise_to_ebitda": -4.2, "price_to_book": 0.85, "pe_ratio": 11.0}
neg_ev_cash = {"symbol": "CASH", "currency": "USD", "market_cap": 10e9, "enterprise_value": -2e9,
               "enterprise_to_revenue": -0.5, "enterprise_to_ebitda": -2.0, "price_to_book": 1.2, "pe_ratio": 15.0}
neg_ebitda = {"symbol": "LOSS", "currency": "USD", "market_cap": 10e9, "enterprise_value": 12e9,
              "enterprise_to_revenue": 2.0, "enterprise_to_ebitda": -6.0, "price_to_book": 2.5}
M_S2 = {r["symbol"]: r for r in (neg_ev_bank, neg_ev_cash, neg_ebitda)}
with patch.object(C, "api", side_effect=lambda base, path, **kw: [dict(M_S2[x]) for x in kw["symbol"].split(",") if x in M_S2]), \
     patch.object(C, "_meta", side_effect=lambda syms: {x: {"name": x, "currency": "USD"} for x in syms}), \
     patch.object(C, "_profiles", side_effect=lambda syms: {"C": {"industry": "Banks - Diversified"},
                                                            "CASH": {"industry": "Software"},
                                                            "LOSS": {"industry": "Software"}}), \
     patch.object(C, "_usd_rates", return_value={"USD": 1.0}):
    C._cache.clear(); CM._METRICS.clear()
    bank_out = C.dispatch("comps", {"symbol": "C", "peers": "CASH,LOSS"})
    notes = bank_out.get("notes") or []
    check(not any("for C left blank" in n for n in notes), f"bank C must not emit false EV/sales blank note ({notes})")
    check(any("EV/sales for CASH left blank: enterprise value zero or negative" in n for n in notes)
          and any("EV/EBITDA for CASH left blank: enterprise value zero or negative" in n for n in notes),
          f"non-bank negative EV distinguished from zero/negative revenue or EBITDA ({notes})")
    check(any("EV/EBITDA for LOSS left blank: EBITDA zero or negative" in n for n in notes),
          f"non-bank positive EV with negative EBITDA still cites EBITDA ({notes})")
    C._cache.clear(); CM._METRICS.clear()

done("test_comps_stats")
