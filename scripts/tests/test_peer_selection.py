"""Offline company descriptions and recommendation edges for peer discovery."""

import datetime as dt
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from _common import check, done

import composite as C
from composite.equity import comps as CM
from composite.equity import peer_selection as P
from composite.equity import sec_events as SE


def profile(industry, text="", **kw):
    return dict(industry=industry, long_description=text, **kw)


def rec(s, score=0.17):
    return {"symbol": s, "score": score}


infra = "Software - Infrastructure"
cloud = "GPU cloud infrastructure and high performance computing data centers for artificial intelligence"
profiles = {
    "CRWV": profile(infra, cloud, sector="Technology"),
    "NBIS": profile("Internet Content & Information", "AI cloud infrastructure, GPU clusters for machine learning"),
    "IREN": profile("Capital Markets", "Bitcoin mining and AI cloud computing in GPU data centers", sector="Financial Services"),
    "APLD": profile("IT Services", "Designs high-performance computing data centers and cloud hosting"),
    "CORZ": profile("Software - Infrastructure", "Digital asset mining and high performance computing hosting"),
    "CRWD": profile(infra, "Cybersecurity and identity protection for enterprise endpoints", sector="Technology"),
    "PANW": profile(infra, "Provides cloud security and threat detection services for customers", sector="Technology"),
    "OKLO": profile("Utilities", "Nuclear power reactors"),
    "LEND": profile("Asset Management", "A business development company financing " + cloud),
}
first = [rec("NBIS", .267), rec("IREN", .194), rec("APLD", .169), rec("OKLO", .158)]
second = {"NBIS": [rec("CRWV", .267), rec("CORZ", .14), rec("CRWD", .12)], "IREN": [rec("CRWV", .194)]}
pool = P.candidate_pool("CRWV", first, second, [["CRWD", "PANW", "LEND"]])
ranked = P.select("CRWV", profiles, pool)
check(set(ranked) == {"NBIS", "IREN", "APLD", "CORZ"}, "clean four across sectors, no padded security vendors, BDC or momentum names")
check(ranked["NBIS"]["raw_score"] == ranked["NBIS"]["reverse_score"] == .267, "Yahoo affinity and reciprocity survive")
check("residual" not in ranked["NBIS"]["signals"] and "filing" not in ranked["NBIS"]["signals"], "missing signals omitted for short-history IPO")
check(ranked["IREN"]["score"] > 0 and ranked["CORZ"]["reason"], "Financial Services is not a lender test and second-hop names carry reasons")
extended = P.candidate_pool("CRWV", first, {}, [], filings={"CORZ": 1})
extra = P.select("CRWV", profiles, extended, residuals={"CORZ": .66})
check(extra["CORZ"]["signals"]["residual"] == .66 and extra["CORZ"]["signals"]["filing"] == 1, "optional filing candidate and residual evidence")
check(P.WEIGHTS == dict(business=35, affinity=20, classification=15, residual=15, size=10, filing=5), "calibrated weights")


def peers(subject, base, others):
    candidates = P.candidate_pool(subject, [rec(s) for s in others], {}, [])
    return P.select(subject, {subject: base, **others}, candidates)


banks = peers("JPM", profile("Banks - Diversified", "Commercial lending and deposit accounts"),
              {"BAC": profile("Banks—Diversified"), "USB": profile("Banks - Regional"),
               "KO": profile("Beverages"), "V": profile("Credit Services", "Commercial lending and deposit accounts")})
check(set(banks) == {"BAC", "USB"}, "JPM admits only deposit-taking banks")
erp = "Enterprise resource planning software and database applications"
sap = peers("SAP.DE", profile("Software - Application", erp),
            {"ORCL": profile(infra, erp), "SIE.DE": profile("Industrials", "Railways and industrial automation"),
             "ALV.DE": profile("Insurance", "Insurance underwriting")})
check(list(sap) == ["ORCL"], "DAX membership alone is not software evidence")
for sym, right, wrong, industry in (("NVDA", "AMD", "AAPL", "Semiconductors"), ("7203.T", "7267.T", "SONY", "Auto Manufacturers")):
    check(list(peers(sym, profile(industry), {right: profile(industry), wrong: profile("Consumer Electronics")})) == [right],
          sym + " industry plus independent recommendation survives sparse text")
boiler = "The company provides services and solutions to customers. Incorporated and headquartered in the United States."
check(not peers("IPO", profile("", boiler), {"COPY": profile("", boiler)}), "legal and IR boilerplate carries no evidence")
check(not P.select("IPO", {"IPO": profile(infra), "OTHER": profile(infra)}, {"OTHER": {}}, caps={"IPO": 100, "OTHER": 100}),
      "same industry and identical size alone cannot earn a place")
sparse = P.select("IPO", {"IPO": profile("", cloud), "OTHER": profile("", cloud)}, {"OTHER": {}})
check(.25 < sparse["OTHER"]["score"] < .7 and set(sparse["OTHER"]["signals"]) == {"business"},
      "perfect business overlap alone earns less than broad coverage")
check(not peers("IPO", profile(""), {"ONE": profile("")}), "a lone recommendation cannot qualify")
check(not peers("IPO", profile(infra, cloud), {"CEF": profile(infra, "A closed-end management investment company focused on " + cloud),
                                               "SPAC": profile("Shell Companies", "A blank check company acquiring " + cloud),
                                               "W": profile(infra, cloud, type="WARRANT")}), "instrument and mandate exclusions")
check(not peers("IPO", profile(infra, cloud), {s: profile(infra, cloud, name=s) for s in
                                              ("AI ETF", "AI Closed-End Fund", "AI Warrants", "AI SPAC", "AI BDC")}),
      "funds, warrants, blank checks and lenders excluded even with matching text")
for ticker, desc in {
    "BLK": "BlackRock manages mutual funds and ETFs.",
    "SCHW": "Schwab offers exchange-traded funds and mutual fund trading.",
    "RKLB": "Rocket Lab launched satellites after merging with a SPAC.",
}.items():
    check(P.operating(profile("Capital Markets", desc, name=ticker, type="EQUITY")), ticker + " operates despite product or merger references")
for ticker, desc in {
    "ARCC": "Ares Capital Corporation is a business development company specializing in loans.",
    "MAIN": "Main Street Capital Corporation is a private equity firm that operates as a business development company.",
    "OBDC": "Blue Owl Capital Corporation is an externally managed business development company.",
    "NEW": "New Ventures Inc. is a blank check company.",
}.items():
    check(not P.operating(profile("Asset Management", desc, name=ticker)), ticker + " identifies its own mandate")
base = profile(infra, cloud, name="Example Long Registered Business North, Inc.", company_url="https://www.example.com/", cik="000123")
aliases = {"CIK": profile(infra, cloud, cik=123), "HOST": profile(infra, cloud, company_url="EXAMPLE.COM/about"),
           "NAME": profile(infra, cloud, name="Example Long Registered Business North ADR"),
           "OTHER": profile(infra, cloud, name="Example Long Registered Business South Inc", cik=456),
           "OTHERADR": profile(infra, cloud, cik="000456")}
check(list(peers("BASE", base, aliases)) == ["OTHER"], "issuer keys cover subject and peer aliases without truncating long names")

direct = [rec(f"D{i}") for i in range(12)]
hops = {f"D{i}": [rec(f"H{i}{j}") for j in range(9)] for i in range(8)}
lists = [[f"L{i}{j}" for j in range(30)] for i in range(3)]
bounded = P.candidate_pool("S", direct, hops, lists)
check(len(bounded) == 48 and not {"D8", "H40", "H05"}.intersection(bounded) and "L20" in bounded, "8 + 4x5 + 20 shared by lists")
reserved = P.candidate_pool("S", direct, hops, lists, filings={"SEC": .5})
check(len(reserved) == 48 and "SEC" in reserved, "future filing candidates share the hard cap")

with patch.object(CM, "_peer_reasons", side_effect=AssertionError("unexpected auto discovery")), \
     patch.object(C, "_profiles", return_value={}), patch.object(C, "_meta", return_value={}), \
     patch.object(C, "api", return_value=[{"symbol": s} for s in ("JPM", "KO")]):
    manual = CM.comps("JPM", peers="KO,V", exclude="V")
    check(manual["peers"] == ["KO"] and not manual["auto"] and manual["excluded"] == ["V"], "manual input and exclusions bypass gates")
    CM._METRICS.clear()

# Orthogonal, zero-mean components. After fitting SPY, A=e and B=3e+4f, hence rho=3/5.
def closes(n, weekly=False):
    out = {s: [] for s in ("A", "B", "SPY", "NEG")}
    start = dt.date(2025, 1, 3)  # Friday
    for i in range(n + 1):
        day = start + dt.timedelta(days=7 * i if weekly else i + 2 * ((i + 4) // 5))
        m, e, f = ((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1))[i % 4]
        for s, r in (("A", 2*m + e), ("B", -m + 3*e + 4*f), ("SPY", m), ("NEG", m - e)):
            price = out[s][-1][1] * (1 + r / 1000) if i else 100
            if weekly:
                out[s].append(((day - dt.timedelta(days=1)).isoformat(), price * (1 + e / 100)))
            out[s].append((day.isoformat(), price))
    return out


def rho(data, b="B", weekly=False):
    return P.residual_signal(data["A"], data[b], data["SPY"], weekly=weekly)


daily = closes(180)
check(abs(rho(daily) - .6) < 1e-10 and rho(daily, "NEG") == 0, "OLS residuals, positive only")
check(abs(rho(closes(60)) - .2) < 1e-10 and rho(closes(59)) is None, "60 sessions to 180 reliability ramp")
long_history = closes(256)
long_history["B"][0] = (long_history["B"][0][0], 10)
check(abs(rho(long_history) - .6) < 1e-10, "only the latest 252 aligned daily returns enter the fit")
check(rho(closes(25)) is None and P.residual_signal([], daily["B"], daily["SPY"]) is None, "IPO or missing history omitted")
check(P.residual_signal(daily["SPY"], daily["B"], daily["SPY"]) is None, "no residual variation is not evidence")
check(rho(closes(25, True), weekly=True) is None and rho(closes(26, True), weekly=True) is not None,
      "weekly overlap starts at 26 Friday returns")
with patch.object(C, "history", return_value=closes(52, True)):
    mixed = CM._residuals("A", ["B"], {"A": {"exchange": "NMS"}, "B": {"exchange": "GER"}})
    check(abs(mixed["B"] - .6) < 1e-10, "different closes use last weekly prices before computing returns")
with patch.object(C, "history", return_value=closes(25)):
    ipo = CM._residuals("A", ["B"], {"A": {}, "B": {}})
    check(not ipo, "short IPO history contributes no residual weight")
with patch.object(C, "history", return_value=daily):
    same = CM._residuals("A", ["B"], {"A": {"exchange": "NMS"}, "B": {"exchange": "NYQ"}})
    check(abs(same["B"] - .6) < 1e-10, "NYSE and Nasdaq share a close")

issuer = dict(profiles["CRWV"], name="CoreWeave, Inc.", cik="0001769628")
mapping = {"CRWV": "1769628", "ALIAS": "1769628", "CORZ": "1", "CORZW": "1", "LEND": "2", "APLD": "3"}
mapping.update({f"Z{i}": str(i) for i in range(4, 20)})
hits = [{"_source": {"ciks": [str(i).zfill(10)], "form": "10-K"}} for i in [1769628, 9876, *range(1, 20)]]
with patch.object(SE, "_tickers", return_value=mapping), patch.object(C, "fetch", return_value={"hits": {"hits": hits}}) as fetch, \
     patch.object(C, "_today", return_value=dt.date(2026, 12, 20)):
    for generic in ("Target Corporation", "AI Inc.", "Global Holdings Ltd", "United States Corp", "Apple Inc."):
        check(not CM._filings("TEST", {"name": generic}), "skip ambiguous " + generic)
    filings = CM._filings("CRWV", issuer)
    check(len(filings) == 12 and list(filings)[:3] == ["CORZ", "LEND", "APLD"], "distinct listed CIKs only, excluding self and alternate listings")
    check(CM._filings("CRWV", issuer) == filings and fetch.call_count == 1, "one bounded query and complete result reused")
    params = parse_qs(urlsplit(fetch.call_args.args[0]).query)
    check(params["q"][0].lower() == '"coreweave"' and params["forms"] == ["10-K,20-F,S-1"]
          and params["startdt"] == ["2025-06-20"] and params["enddt"] == ["2026-12-20"]
          and fetch.call_args.kwargs["provider"] == "sec_efts" and fetch.call_args.kwargs["ua"] == SE.SEC_UA,
          "quoted distinctive SEC search over eighteen months")
    candidates = P.candidate_pool("CRWV", first + [rec("CRWD", .05), rec("PANW", .04)], {}, [], filings)
    scores = P.select("CRWV", profiles, candidates, residuals=dict(NBIS=.767, CORZ=.660, IREN=.586, APLD=.582, CRWD=.037, PANW=.027))
    check(set(list(scores)[:4]) == {"NBIS", "CORZ", "IREN", "APLD"} and "LEND" not in scores
          and scores["CORZ"]["signals"]["filing"] == 1, "filings add business peers without promoting lenders or security vendors")

with patch.object(SE, "_tickers", return_value=mapping), patch.object(C, "fetch", side_effect=[
    C.CompositeError("filing timeout"), {"timed_out": True, "hits": {"hits": hits[:3]}}, {"hits": {"hits": hits}},
]) as retry_fetch:
    def request_filings():
        return CM._filings("OTHER", issuer)

    failed = C._collect(request_filings)
    partial = C._collect(request_filings)
    check(failed.short and not failed.value and partial.short and list(partial.value) == ["CORZ"],
          "failed and incomplete filing searches propagate their status and allow immediate retry")
    check(request_filings() == filings and retry_fetch.call_count == 3, "only a complete filing search persists")

space = "space launch vehicles and spacecraft systems for lunar missions"
rocket = {"RKLB": profile("Aerospace", space), "ASTS": profile("Telecom", "satellite spacecraft systems for space missions"),
          "LUNR": profile("Aerospace", "space systems for lunar missions"), "RDW": profile("Aerospace", "space launch vehicles"),
          "IONQ": profile("Technology", "quantum computing")}
rocket_pool = P.candidate_pool("RKLB", [rec("ASTS"), rec("IONQ")], {}, [], {"LUNR": 1, "RDW": 1})
check(set(P.select("RKLB", rocket, rocket_pool)) == {"ASTS", "LUNR", "RDW"}, "rocket peers across listings and filings")

with patch.object(C, "time_left", return_value=.2), patch.object(C, "fetch") as fetch, patch.object(C, "history") as hist, \
     patch.object(C, "_profiles", side_effect=lambda syms: {s: issuer if s == "SLOW" else profiles[s] for s in syms}), \
     patch.object(C, "_yahoo_recs", return_value=[rec("NBIS")]), patch.object(C, "api", return_value=[{"symbol": "NBIS"}]):
    slow = C._collect(lambda: CM._peer_reasons("SLOW"))
    check(isinstance(slow, C.Partial) and list(slow.value) == ["NBIS"] and not fetch.called and not hist.called,
          "low deadline preserves eligible Yahoo peers and skips both optional providers")
    with patch.object(C, "time_left", return_value=20), patch.object(CM, "_filings", return_value={}):
        hist.side_effect = C.CompositeError("history timeout")
        retry = C._collect(lambda: CM._peer_reasons("SLOW"))
        check(hist.called and retry.short and "residual" not in retry.value["NBIS"]["signals"],
              "partial selection is retried immediately and price failure omitted")
        hist.side_effect = None
        hist.return_value = {"SLOW": daily["A"], "NBIS": daily["B"], "SPY": daily["SPY"]}
        complete = CM._peer_reasons("SLOW")
        check(abs(complete["NBIS"]["signals"]["residual"] - .6) < 1e-10 and CM._peer_reasons("SLOW") == complete
              and hist.call_count == 2, "complete selection cached and degraded history retried")

large_pool = {f"Q{i:02d}": {"rank": i + 1, "raw_score": .3 - i / 100} for i in range(20)}
with patch.object(CM, "_candidate_pool", return_value=(profile(infra, cloud), large_pool)), \
     patch.object(C, "_profiles", return_value={s: profile(infra, cloud) for s in large_pool}), \
     patch.object(C, "history", return_value={}) as fetch_prices:
    thin = C._collect(lambda: CM._peer_reasons("LARGE"))
    check(fetch_prices.call_args.args[0] == ["LARGE", "SPY", *list(large_pool)[:16]] and fetch_prices.call_count == 1,
          "one price batch for subject, SPY and top sixteen eligible issuers")
    check(thin.short and len(thin.value) == 10 and "residual" not in thin.value["Q00"]["signals"],
          "empty prices leave the original top ten available without caching")

now = 1_800_000_000
prices = C.PriceHistory(A=daily["A"], B=daily["B"], SPY=daily["SPY"])
prices.partial, prices.missing, prices.swr_ts = True, [], now - 600
expired = C.PriceHistory(prices)
expired.stale_ts = now - 90000
flagged = C.PriceHistory(prices)
flagged.missing = ["Yahoo Finance prices for B"]
company = profile(infra, cloud, currency="USD")
metrics = [dict(symbol=s, currency="USD", market_cap=1e9) for s in ("A", "B")]
with patch.object(CM, "_candidate_pool", return_value=(company, {"B": {"rank": 1, "raw_score": .3}})), \
     patch.object(C, "_profiles", return_value={"A": company, "B": company}), patch.object(C, "_meta", return_value={}), \
     patch.object(C, "api", return_value=metrics), patch.object(C, "history") as hist, \
     patch("time.time", return_value=now) as clock:
    for reason, data in (("empty symbol", dict(prices, B=[])), ("reported gap", flagged), ("expired fallback", expired)):
        hist.return_value = data
        check(C.dispatch("comps", {"symbol": "A"})["status"] == "partial", f"{reason} marks peer history partial")
    check(hist.call_count == 3, "each incomplete selection is retried immediately")
    hist.reset_mock()
    hist.return_value = prices
    out = C.dispatch("comps", {"symbol": "A"})
    check(out["status"] == "ok" and hist.call_count == 1, "complete prices refreshing in the background keep comps ok")
    for age, calls in ((86399, 1), (86400, 2)):
        clock.return_value = now + age
        with patch.dict(C._cache, clear=True):
            check(CM._peer_reasons("A") == out["peer_reasons"] and hist.call_count == calls,
                  f"peer selection from refreshing prices respects the daily disk cache at {age}s")

done("test_peer_selection")
