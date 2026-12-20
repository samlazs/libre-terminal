"""Offline company descriptions and recommendation edges for peer discovery."""

from unittest.mock import patch

from _common import check, done

import composite as C
from composite.equity import comps as CM
from composite.equity import peer_selection as P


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

done("test_peer_selection")
