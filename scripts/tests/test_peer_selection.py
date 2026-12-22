"""Offline company descriptions and recommendation edges for peer discovery."""

import datetime as dt
import json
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
check(P.WEIGHTS == dict(business=25, classification=20, residual=20, size=15) and P.BONUS == dict(affinity=15, filing=5), "calibrated weights")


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
check(len(bounded) == 50 and not {"D10", "H40", "H05"}.intersection(bounded) and "L20" in bounded, "10 + 4x5 + 20 shared by lists")
reserved = P.candidate_pool("S", direct, hops, lists, filings={"SEC": .5})
check(len(reserved) == 51 and "SEC" in reserved, "filing candidates displace nothing below the hard cap")
crowded = P.candidate_pool("S", direct, hops, lists, filings={f"F{i}": 1 for i in range(12)}, screen=[f"I{i}" for i in range(24)])
check(len(crowded) == P.POOL_MAX == 56 and all(f"I{i}" in crowded for i in range(24)) and crowded["I0"] == {"industry": True}
      and "F1" in crowded and "L00" not in crowded, "the industry screen comes before filings and list names under one cap")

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

large_pool = {f"Q{i:02d}": {"rank": i + 1, "raw_score": .4 - i / 100} for i in range(30)}
with patch.object(CM, "_candidate_pool", return_value=(profile(infra, cloud), large_pool, {})), \
     patch.object(C, "_profiles", return_value={s: profile(infra, cloud) for s in large_pool}), \
     patch.object(C, "history", return_value={}) as fetch_prices, patch.object(CM, "_last_trade") as ask:
    thin = C._collect(lambda: CM._peer_reasons("LARGE"))
    check(fetch_prices.call_args.args[0] == ["LARGE", "SPY", *list(large_pool)[:24]] and fetch_prices.call_count == 1,
          "one price batch for subject, SPY and top twenty-four eligible issuers")
    check(not ask.called, "a wholesale price failure is not asked again symbol by symbol")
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
with patch.object(CM, "_candidate_pool", return_value=(company, {"B": {"rank": 1, "raw_score": .3}}, {})), \
     patch.object(C, "_profiles", return_value={"A": company, "B": company}), patch.object(C, "_meta", return_value={}), \
     patch.object(C, "api", return_value=metrics), patch.object(C, "history") as hist, patch.object(CM, "_last_trade", return_value=None), \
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

# A game publisher whose co-watch list holds no game company at all (Yahoo gives TTWO only software and ad names).
gaming = "Electronic Gaming & Multimedia"
games = "develops and publishes interactive entertainment video games for consoles, personal computers and mobile phones"
studio = {"TTWO": ("Take-Two Interactive Software, Inc.", 39e9, "Grand Theft Auto, NBA 2K, Red Dead Redemption, BioShock, Borderlands and Zynga titles"),
          "EA": ("Electronic Arts Inc", 53e9, "Battlefield, The Sims, Madden, Need for Speed, Apex Legends and Plants versus Zombies titles"),
          "RBLX": ("Roblox Corporation", 56e9, "an immersive creation platform with avatars, Robux currency and a developer hub"),
          "NTDOY": ("Nintendo Co., Ltd.", 65e9, "Switch hardware, amiibo figures and Mario, Zelda and Splatoon titles"),
          "NTES": ("NetEase, Inc.", 68e9, "Youdao learning, Cloud Music streaming and Chinese online role playing titles"),
          "KONMY": ("Konami Group Corporation", 27e9, "Yu-Gi-Oh card, eFootball, fitness clubs and casino machines"),
          "UBSFY": ("Ubisoft Entertainment SA", .6e9, "Assassin's Creed, Far Cry and Rainbow Six titles")}
prof = {s: profile(gaming, games + ". " + text, name=n, sector="Communication Services", market_cap=c, currency="USD", exchange="NMS")
        for s, (n, c, text) in studio.items()}
for s, industry, text in (("TWLO", infra, "customer engagement communications interfaces for developers"),
                          ("TTD", "Advertising Agencies", "self service advertising platform for ad buyers"),
                          ("OKTA", infra, "identity management for enterprise workforces"),
                          ("VZ", "Telecom Services", "wireless and wireline communications networks")):
    prof[s] = profile(industry, text, name=s, sector="Technology", market_cap=40e9, currency="USD", exchange="NYQ")
noise = [rec("TWLO", .066), rec("TTD", .062), rec("OKTA", .062)]
listed = {"EA", "VZ"}


def line(s, name=None, cap=None, volume=1e6, currency="USD", exchange="NMS", price=100):
    return dict(symbol=s, name=name or prof[s]["name"], market_cap=cap or prof[s]["market_cap"], currency=currency,
                exchange=exchange, price=price, volume=volume)


screen_rows = [line(s) for s in studio if s != "EA"] + [
    line("NTDOF", "Nintendo Co., Ltd.", 65e9, volume=100, exchange="PNK"), line("NTDO.NE", "Nintendo CDR (CAD Hedged)", 11e9, exchange="NEO")]


def backend(base, path, **kw):
    if path == "equity/profile":
        return [dict(prof[s], symbol=s, industry_category=prof[s]["industry"], issue_type="EQUITY", stock_exchange=prof[s]["exchange"])
                for s in kw["symbol"].split(",") if s in prof]
    if path == "equity/screener":
        return screen_rows
    return [{"symbol": s} for s in sorted(listed)]


def fresh():
    C._cache.clear()
    C._backoff.clear()
    CM._PROFILES.clear()
    for f in C.CACHE_DIR.glob("*.json"):
        f.unlink()


walk = {s: [(d, c * (1 + i / 1e4)) for d, c in daily["B"]] for i, s in enumerate(prof)}
walk["SPY"] = daily["SPY"]
stopped = dict(walk, EA=[])
publishers = {"EA", "RBLX", "NTDOY", "NTES", "KONMY"}
with patch.object(C, "api", side_effect=backend) as api, patch.object(C, "_yahoo_recs", side_effect=lambda s: noise if s == "TTWO" else []), \
     patch.object(CM, "_filings", return_value={}), patch.object(C, "history", return_value=stopped) as hist, \
     patch.object(CM, "_last_trade", return_value="2025-06-30") as asked_last:
    fresh()
    got = C._collect(lambda: CM._peer_reasons("TTWO"))
    check(isinstance(got, dict) and publishers <= set(got) and set(got) <= set(studio), "every major publisher and no co-watched software name")
    check(got["EA"]["reason"].endswith("; last traded 2025-06-30, figures from then") and "last traded" not in got["RBLX"]["reason"]
          and [c.args for c in asked_last.call_args_list] == [("EA",)], "a delisted peer keeps its place with the date of its last trade")
    asked = [c.kwargs for c in api.call_args_list if c.args[1] == "equity/screener"]
    check(len(asked) == 1 and '"region"' in asked[0]["config"] and '"us"' in asked[0]["config"] and gaming in asked[0]["config"]
          and asked[0]["limit"] == 250, "one U.S. screen for a U.S. subject")
    calls = api.call_count
    check(CM._peer_reasons("TTWO") == got and api.call_count == calls, "one delisted name does not keep a complete selection uncached")
    # Each optional source fails alone: the publishers stay.
    for failure in ("equity/screener", "yfinance/", "history", "recs"):
        fresh()

        def broken(base, path, **kw):
            if path.startswith(failure):
                raise C.CompositeError("down")
            return backend(base, path, **kw)
        listed.update(publishers)                             # the industry lists carry the U.S. names when the screen is down
        api.side_effect, hist.side_effect = broken, C.CompositeError("down") if failure == "history" else None
        with patch.object(C, "_yahoo_recs", side_effect=C.CompositeError("down") if failure == "recs" else lambda s: noise if s == "TTWO" else []):
            part = C._collect(lambda: CM._peer_reasons("TTWO"))
        want = publishers - {"EA"} if failure == "yfinance/" else publishers      # only the lists still name a delisted EA
        check(isinstance(part, C.Partial) and part.short and want <= set(part.value), f"{failure} down: publishers kept, answer partial")
    # Descriptions throttled for everyone but the subject: the screen still names industry and size.
    fresh()
    hist.side_effect = None

    def throttled(base, path, **kw):
        if path == "equity/profile" and kw["symbol"] != "TTWO":
            raise C.CompositeError("Too Many Requests")
        return backend(base, path, **kw)
    api.side_effect = throttled
    with patch.object(CM, "_screen", side_effect=C.CompositeError("down")):
        try:
            CM._peer_reasons("TTWO")
        except C.CompositeError as e:
            check("no company profiles" in str(e), "an outage is not reported as a company without peers")
        else:
            check(False, "no profiles and no screen is an error")
    fresh()
    part = C._collect(lambda: CM._peer_reasons("TTWO"))
    check(isinstance(part, C.Partial) and part.short and publishers - {"EA"} <= set(part.value) and "VZ" not in part.value,
          "throttled profiles keep the screened industry")
    api.side_effect = backend
    seen = api.call_count
    C._cache.clear()
    C._backoff.clear()
    CM._profiles(["TTWO", "RBLX"])
    check([c.kwargs["symbol"] for c in api.call_args_list[seen:]] == ["RBLX"], "a retry asks only for profiles it still lacks")
    fresh()

check(CM._screened("X", profile("", games)) == ({}, None), "no industry, no screen")

# Yahoo answers without a company module (name and cap only), or with an empty screen: neither is a complete answer.
def bare(who):
    def answer(base, path, **kw):
        rows = backend(base, path, **kw)
        return [dict(r, sector=None, industry=None, industry_category=None, long_description=None) if who(r["symbol"]) else r
                for r in rows] if path == "equity/profile" else rows
    return answer


with patch.object(C, "_yahoo_recs", side_effect=lambda s: noise if s == "TTWO" else []), patch.object(CM, "_filings", return_value={}), \
     patch.object(C, "history", return_value=walk), patch.object(CM, "_last_trade", return_value=None):
    for what, api in (("peer profiles without an industry", bare(lambda s: s != "TTWO")),
                      ("an empty industry screen", lambda base, path, **kw: [] if path == "equity/screener" else backend(base, path, **kw))):
        fresh()
        with patch.object(C, "api", side_effect=api):
            part = C._collect(lambda: CM._peer_reasons("TTWO"))
            check(isinstance(part, C.Partial) and part.short and "RBLX" in part.value, f"{what}: peers kept, answer partial")
        with patch.object(C, "api", side_effect=backend):
            C._cache.clear()
            C._backoff.clear()
            check(isinstance(C._collect(lambda: CM._peer_reasons("TTWO")), dict), f"{what}: complete once Yahoo answers in full")
    # A company Yahoo has no module for, while the module answers for the others, does not keep the selection partial.
    fresh()
    with patch.object(C, "api", side_effect=bare(lambda s: s == "RBLX")) as asked_api:
        steady = C._collect(lambda: CM._peer_reasons("TTWO"))
        batches = [c.kwargs["symbol"].split(",") for c in asked_api.call_args_list if c.args[1] == "equity/profile"]
        check(isinstance(steady, dict) and "RBLX" in steady and len(batches) == 3 and len(batches[2]) == 2 and batches[2][0] == "RBLX",
              "a company without a module is asked again beside one that has it, then complete")
    fresh()
    with patch.object(CM, "_filings", return_value={"TVCN": 1}), patch.object(C, "api", side_effect=backend):
        check(isinstance(C._collect(lambda: CM._peer_reasons("TTWO")), dict), "an SEC filer unknown to Yahoo does not keep the selection partial")
    fresh()
    with patch.object(C, "time_left", return_value=3), patch.object(C, "api", side_effect=bare(lambda s: s == "RBLX")) as asked_api:
        part = C._collect(lambda: C._profiles(["RBLX", "EA"], ("RBLX",)))
        check(isinstance(part, C.Partial) and asked_api.call_count == 1, "no second request when the time runs short")
    fresh()
    with patch.object(C, "api", side_effect=bare(lambda s: s == "TTWO")):
        try:
            blank = C._collect(lambda: CM._peer_reasons("TTWO"))
        except C.CompositeError:
            blank = None
        check((blank is None or isinstance(blank, C.Partial)) and "TTWO" not in CM._PROFILES and not list(C.CACHE_DIR.glob("peer_reasons*")),
              "a subject without its industry is asked again, never saved")
    # One live publisher without prices is an outage, not a delisting.
    fresh()
    with patch.object(C, "api", side_effect=backend), patch.object(C, "history", return_value=dict(walk, RBLX=[])):
        part = C._collect(lambda: CM._peer_reasons("TTWO"))
        check(isinstance(part, C.Partial) and "last traded" not in part.value["RBLX"]["reason"], "missing prices alone do not say a peer stopped trading")
    fresh()

old = {s: rows[:100] for s, rows in daily.items()}
quiet = {}
with patch.object(C, "history", return_value=old), patch.object(C, "_today", return_value=dt.date(2026, 12, 22)):
    CM._residuals("A", ["B"], {"A": {"exchange": "NMS"}, "B": {"exchange": "NYQ"}}, quiet)
check(not quiet, "an old saved price bundle does not make its peers look delisted")
# Saved prices that were not refreshed end early too: only Yahoo's last trade date says that a peer stopped trading.
pairs = {"A": {"exchange": "NMS"}, **{f"B{i}": {"exchange": "NYQ"} for i in range(6)}}
bundle = {"A": daily["A"], "SPY": daily["SPY"], **{s: daily["B"][:100] for s in pairs if s != "A"}}
for day, ended in ((daily["A"][-1][0], {}), (None, {}), ("2025-05-23", dict.fromkeys(list(pairs)[1:], "2025-05-23"))):
    quiet = {}
    with patch.object(C, "history", return_value=bundle), patch.object(CM, "_last_trade", return_value=day):
        got = C._collect(lambda: CM._residuals("A", list(pairs)[1:], pairs, quiet))
    check(quiet == ended and isinstance(got, C.Partial) == (not ended), f"old saved prices with last trade {day}: {len(ended)} stopped, "
          + ("complete" if ended else "partial"))

# Discovery and profiles leave time for the table, and run without a limit when no request is waiting.
left = []
with patch.object(CM.contract, "DEADLINE_RESERVE_S", 0):
    token = CM.contract.set_deadline(25)
    try:
        CM._stage(14, lambda: left.append(C.time_left()))
        CM._stage(8, lambda: left.append(C.time_left()))
        left.append(C.time_left())
    finally:
        CM.contract._DEADLINE.reset(token)
    token = CM.contract.set_deadline(10)
    try:
        CM._stage(14, lambda: left.append(C.time_left()))
    finally:
        CM.contract._DEADLINE.reset(token)
CM._stage(14, lambda: left.append(C.time_left()))
check([x if x is None else round(x) for x in left] == [11, 17, 25, 4, None], f"stage deadlines ({left})")
stamp = int(dt.datetime(2026, 6, 30, 20, tzinfo=dt.timezone.utc).timestamp())
for what, answer, want in (("a delisted symbol", {"chart": {"result": [{"meta": {"regularMarketTime": stamp}}]}}, "2026-06-30"),
                           ("no result", {"chart": {"result": None}}, None), ("no time", {"chart": {"result": [{"meta": {}}]}}, None),
                           ("an error", C.CompositeError("down"), None)):
    with patch.object(C, "fetch", side_effect=[answer]):
        check(CM._last_trade("GONE") == want, f"last trade: {what}")

# The whole card under its 25 s budget: how long each source may take, so that one that hangs leaves time for the table.
fresh()
CM._METRICS.clear()
allowed = {}


def timed(name, value):
    allowed[name] = max(allowed.get(name, 0), C.time_left(25))
    return value


def timed_api(base, path, **kw):
    if path == "equity/fundamental/metrics":
        return timed("table", [dict(symbol=s, currency="USD", market_cap=4e10) for s in kw["symbol"].split(",")])
    name = "candidate profiles" if path == "equity/profile" and kw["symbol"] != "TTWO" else "discovery"
    return timed(name, backend(base, path, **kw))


with patch.object(C, "api", side_effect=timed_api), \
     patch.object(CM, "_rates", side_effect=lambda c: timed(f"rates {sum(k.startswith('rates') for k in allowed)}", {"USD": 1.0})), \
     patch.object(C, "history", side_effect=lambda *a: timed("prices", walk)), patch.object(C, "_yahoo_recs", side_effect=lambda s: timed("discovery", noise)), \
     patch.object(C, "fetch", side_effect=lambda *a, **k: timed("filings", {"hits": {"hits": [], "total": 0}})), \
     patch.object(SE, "_tickers", return_value=mapping), patch.object(C, "_meta", return_value={}):
    token = CM.contract.set_deadline(25 + CM.contract.DEADLINE_RESERVE_S)
    try:
        card = CM.comps("TTWO")
    finally:
        CM.contract._DEADLINE.reset(token)
limits = {"discovery": (9, 11.25), "candidate profiles": (15, 17), "rates 0": (9, 11.25), "rates 1": (3, 5), "prices": (3, 5), "filings": (3, 5), "table": (23, 25)}
check(set(allowed) == set(limits) and all(lo < allowed[k] <= hi + .01 for k, (lo, hi) in limits.items()) and card["peers"],
      f"every source is limited, the table is not ({ {k: round(v, 1) for k, v in allowed.items()} })")
CM._METRICS.clear()
fresh()

# The message tells an outage from a company without peers.
with patch.object(CM, "_filings", return_value={}), patch.object(C, "history", return_value=walk):
    def limited(base, path, **kw):
        if path != "equity/profile":
            raise C.CompositeError("Too Many Requests")
        return backend(base, path, **kw)
    for api, recs, says in ((limited, noise, "no answer from Yahoo Finance"), (lambda base, path, **kw: backend(base, path, **kw) if path == "equity/profile" else
                            [line("TTWO")] if path == "equity/screener" else [{"symbol": "TTWO"}], [rec("TTWO")], "No peers found for TTWO")):
        fresh()
        with patch.object(C, "api", side_effect=api), patch.object(C, "_yahoo_recs", side_effect=lambda s: recs):
            try:
                said = str(CM._peer_reasons("TTWO"))
            except C.CompositeError as e:
                said = str(e)
        check(says in said and "eers on the card" in said, f"message: {says} ({said})")

    # Gaps close only beside a company that answers in full, and only for a day.
    for other, complete in ((True, True), (False, False)):
        fresh()
        seen = []

        def shaky(base, path, **kw):
            seen.append(kw["symbol"])
            return [r for r in backend(base, path, **kw) if r["symbol"] != "RBLX" and (other or len(seen) == 1)]
        with patch.object(C, "api", side_effect=shaky), patch.object(C, "cached_disk", side_effect=lambda key, ttl, run: (ttl, run())) as disk:
            ttl_and = C._collect(lambda: C._profiles(["RBLX", "EA", "NTES"], ("RBLX", "EA")))
        kept = ttl_and.value if isinstance(ttl_and, C.Partial) else ttl_and
        check(isinstance(ttl_and, C.Partial) != complete and kept[0] == 86400 and disk.call_args.args[0].startswith("prof_v3_") and len(seen) == 2,
              f"control company {'answers' if other else 'fails too'}: {'complete for a day' if complete else 'partial'}")
fresh()
with patch.object(C, "api", return_value=[]):
    check(CM._screen(CM.SOFTWARE[1], "de", False) == [], "no company of a sister label")
    try:
        CM._screen(CM.SOFTWARE[1], "de")
    except C.CompositeError:
        check(True, "an empty sister label is not reused as the answer for a company of that label")
    else:
        check(False, "an empty sister label is not reused as the answer for a company of that label")
fresh()

# Yahoo splits software over two labels, and a home listing borrows the co-watch list of its own U.S. line.
fx_all = {"USD": 1, "EUR": 1.2}
two = {CM.SOFTWARE[0]: [dict(symbol="SAP", name="SAP SE", market_cap=2e11, currency="USD", price=200, volume=1e6),
                        dict(symbol="SAPGF", name="SAP SE", market_cap=2e11, currency="USD", price=200, volume=10),
                        dict(symbol="CRM", name="Salesforce, Inc.", market_cap=2e11, currency="USD", price=200, volume=1e6)],
       CM.SOFTWARE[1]: [dict(symbol="ORCL", name="Oracle Corporation", market_cap=5e11, currency="USD", price=200, volume=1e6)]}
germany = dict(name="SAP SE", industry=CM.SOFTWARE[0], sector="Technology", market_cap=1.7e11, currency="EUR")
with patch.object(CM, "_screen", side_effect=lambda label, g, *_: [dict(r, industry=label) for r in two[label]] if g == "us" else []), \
     patch.object(C, "_usd_rates", return_value=fx_all) as rates:
    both, line_us = CM._screened("SAP.DE", germany)
    check(line_us == "SAP" and set(both) == {"CRM", "ORCL"} and both["ORCL"]["industry"] == CM.SOFTWARE[1],
          "both software labels, each kept, and the subject's most traded U.S. line")
    check(CM._screened("SAP", germany)[1] is None, "a U.S. line needs no twin")
    rates.return_value = {"USD": 1}
    check(isinstance(C._collect(lambda: CM._screened("SAP.DE", germany)), C.Partial), "a missing exchange rate marks the answer partial")
fresh()
with patch.object(C, "api", side_effect=lambda base, path, **kw: [] if CM.SOFTWARE[1].replace(" - ", "\u2014") in json.loads(kw["config"])["filters"][0]["value"]
                  and "de" == json.loads(kw["config"])["filters"][1]["value"] else [line("CRM", "Salesforce, Inc.", 2e11)]), \
     patch.object(C, "_usd_rates", return_value=fx_all):
    check(not isinstance(C._collect(lambda: CM._screened("SAP.DE", germany)), C.Partial), "no company of the sister label at home is a complete answer")
fresh()
with patch.object(C, "_profiles", return_value={"SAP.DE": germany}), patch.object(CM, "_screened", return_value=(both, "SAP")), \
     patch.object(CM, "_filings", return_value={}), patch.object(C, "api", return_value=[{"symbol": "CRM"}]), \
     patch.object(C, "_yahoo_recs", side_effect=lambda s: {"SAP.DE": [rec("SIE.DE"), rec("SAP"), rec("ALV.DE")], "SAP": [rec("ORCL"), rec("SAP.DE"), rec("SIE.DE")]}.get(s, [])):
    _, joined, _ = CM._candidate_pool("SAP.DE")
    check([s for s, e in joined.items() if "rank" in e] == ["SIE.DE", "ORCL", "ALV.DE"], "home and U.S. co-watch lists alternate without the issuer itself")

# Canadian and other home markets.
rows = [dict(symbol=s, name=n, cap_usd=c, traded_usd=t, market_cap=c, currency="CAD", exchange=e) for s, n, c, t, e in (
    ("TD.TO", "The Toronto-Dominion Bank", 180e9, 3e8, "TOR"), ("TD", "The Toronto-Dominion Bank", 180e9, 4e8, "NYQ"),
    ("RY-PS.TO", "Royal Bank of Canada PR S", 1e9, 1e6, "TOR"), ("BMO-PE.TO", "Bank of Montreal PR E", 1e9, 1e6, "TOR"),
    ("JPM.NE", "JPMorgan Chase & Co.", 820e9, 1e6, "NEO"), ("BOFA.NE", "BANK OF AMERICA CDR (CAD HEDGED)", 340e9, 1e6, "NEO"),
    ("RY", "Royal Bank of Canada", 260e9, 9e8, "NYQ"), ("NA.TO", "National Bank of Canada", 57e9, 1e8, "TOR"),
    ("HSBC", "HSBC Holdings plc", 262e9, 5e8, "NYQ"), ("17W.F", "WiseTech Global Limited", 200e9, 5e8, "FRA"), ("ZERO", "Zero Cap", 0, 1, "NYQ"))]
royal = dict(name="Royal Bank of Canada", industry="Banks - Diversified")
check(list(P.screened("RY.TO", royal, rows, 260e9)) == ["TD.TO", "NA.TO", "HSBC"],
      "home lines first; no own line, preferred share, depositary receipt, Frankfurt line or empty cap")
check(list(P.screened("RY", royal, rows, 260e9))[:2] == ["HSBC", "TD"], "the New York line of the same bank for a U.S. ticker")
crowd = rows + [dict(symbol=f"G{i}", name=f"Global Lender {i}x{i}", cap_usd=259e9, traded_usd=1e8) for i in "abcdefghijklmnopqrstuvwxyz"]
picked = P.screened("RY.TO", royal, crowd, 260e9)
check(len(picked) == 24 and {"TD.TO", "NA.TO"} <= set(picked), "global names of closer size cannot crowd out the home market")
micro = [dict(symbol="TINY.V", name="Tiny Ventures", cap_usd=1e6, traded_usd=1e3), dict(symbol="BIG", name="Big Global", cap_usd=2e9, traded_usd=1e8)]
check(list(P.screened("MID.TO", {"name": "Mid"}, micro, 5e9)) == ["BIG", "TINY.V"], "home preference stops at a fiftyfold size gap")
check([P.home_region(s) for s in ("RY", "BRK-B", "SHOP.TO", "TOI.V", "SAP.DE", "7203.T", "X.UNKNOWN")] == ["us", "us", "ca", "ca", "de", "jp", "us"],
      "listing suffix names the home market")
check(P.foreign_receipt("AAPL.NE", "Apple Inc.", "NEO", "United States") and not P.foreign_receipt("AAA.NE", "Aaa Mining", "NEO", "Canada"),
      "a genuine Canadian issuer on Cboe Canada is not a receipt")

lender = "commercial and retail banking, deposits, mortgages and wealth management"
bank = {s: profile("Banks - Diversified", lender, name=n, exchange=e, country=c, company_url=u) for s, n, e, c, u in (
    ("RY.TO", "Royal Bank of Canada", "TOR", "Canada", "rbc.com"), ("RY-PS.TO", "Royal Bank of Canada", "TOR", "Canada", "rbc.com"),
    ("BNS", "The Bank of Nova Scotia", "NYQ", "Canada", "scotiabank.com"), ("BNS.TO", "The Bank of Nova Scotia", "TOR", "Canada", "scotiabank.com"),
    ("BMO-PE.TO", "Bank of Montreal", "TOR", "Canada", "bmo.com"), ("BMO.TO", "Bank of Montreal", "TOR", "Canada", "bmo.com"),
    ("JPM.NE", "JPMorgan Chase & Co.", "NEO", "United States", "jpmorganchase.com"), ("GSY.TO", "goeasy Ltd.", "TOR", "Canada", "goeasy.com"))}
bank["GSY.TO"]["industry"] = "Credit Services"
edges = {s: {"industry": True} for s in bank if s != "RY.TO"}
edges["BNS"] = {"rank": 2, "raw_score": .3}
canada = P.select("RY.TO", bank, edges)
check(set(canada) == {"BNS.TO", "BMO.TO"} and canada["BNS.TO"]["rank"] == 2, "one home line per bank, carrying the evidence of its other lines")
check("BNS" in P.select("BMO", dict(bank, BMO=bank["BMO.TO"]), edges), "a U.S. ticker compares with U.S. lines")

with patch.object(C, "_usd_rates", return_value={"USD": 1, "GBp": .013, "CAD": .7}), patch.object(CM, "_screen", side_effect=lambda i, g, *_: [
        dict(symbol=f"PEER{g}" + {"us": "", "gb": ".L"}[g], name=f"Peer {g}", market_cap=1e9, currency={"us": "USD", "gb": "GBp"}[g], price=1, volume=1)]) as ask, \
     patch.object(P, "screened", return_value={}) as rank:
    CM._screened("SHEL.L", dict(industry="Oil & Gas Integrated", market_cap=2e9, currency="GBp"))
    _, _, sent, size = rank.call_args.args
    check([c.args[1] for c in ask.call_args_list] == ["gb", "us"] and abs(size - 2.6e9) < 1 and abs(sent[0]["cap_usd"] - 1.3e9) < 1
          and abs(sent[0]["traded_usd"] - .013) < 1e-9, "home then U.S. screen; a pence quote has its cap in pounds")

# Labels, floors and text scale.
broad = {"SUB": profile(infra, cloud), "SAME": profile(infra, "payroll tax filing"), "WATCH": profile(infra, "payroll tax filing")}
check("SAME" not in P.select("SUB", broad, {"SAME": {"industry": True}}, caps={"SUB": 1e9, "SAME": 1e9}), "a broad software label alone is not a peer")
check(not P.select("SUB", broad, {"SAME": {}}, residuals={"SAME": .6}), "returns shared by a whole sector do not rescue a broad label")
check(set(P.select("SUB", broad, {"SAME": {}, "WATCH": {"rank": 1, "raw_score": .3}}, residuals={})) == {"WATCH"}, "co-watching corroborates a broad label")
check(set(P.select("SUB", broad, {"SAME": {"filing": 1}}, residuals={"SAME": .6})) == {"SAME"}
      and not P.select("SUB", broad, {"SAME": {"filing": 1}}, residuals={"SAME": .1}), "a filing needs returns under a broad label")
rail = {s: profile("Railroads", "", name=s) for s in ("CNR.TO", "CP.TO", "TOY.TO")}
sized = P.select("CNR.TO", rail, {"CP.TO": {}, "TOY.TO": {}}, caps={"CNR.TO": 7e10, "CP.TO": 8e10, "TOY.TO": 7e6})
check(list(sized) == ["CP.TO"] and sized["CP.TO"]["reason"] == "Same industry", "a specific industry stands alone; a micro cap does not match a large cap")
# Hand-worked: (25 x 1 + 20 x 1 + 20 x .3/.6 + 15 x 1) / 80 = .875; a weak watch adds 15 x .1/.3 / 100 = .05, a filing .05.
twins = {s: profile("Railroads", cloud, name=s) for s in ("SUB", "PLAIN", "SEEN")}
gain = P.select("SUB", twins, {"PLAIN": {}, "SEEN": {"rank": 1, "raw_score": .1, "filing": 1}}, caps=dict.fromkeys(twins, 1e9), residuals={"PLAIN": .3, "SEEN": .3})
check(gain["PLAIN"]["score"] == .875 and gain["SEEN"]["score"] == .975, "a weak watch or a filing adds to a peer and never lowers it")
payroll = "payroll tax ledger filing accounting invoices"
generic = {"SUB": profile(infra, "platform " + cloud), "FAR": profile(infra, "platform infrastructure cloud " + payroll),
           "ODD": profile("Railroads", payroll), "GPU": profile("Railroads", cloud)}
sim = [P.select("SUB", generic, {"FAR": {}, "ODD": {}, "GPU": {}}, residuals=r) for r in ({}, {"FAR": .1}, {"FAR": .3})]
check([[s for s in x if s != "GPU"] for x in sim] == [["FAR"], [], ["FAR"]] and .15 <= sim[0]["FAR"]["signals"]["business"] * .35 < .22,
      "measured returns that go their own way contradict generic software wording")
generic["FAR"]["industry"] = "Railroads"
generic["FAR"]["long_description"] = "platform infrastructure " + payroll          # .10 to .15 of shared wording, from another industry
one_way, mutual = {"rank": 3, "raw_score": .06}, {"rank": 3, "raw_score": .06, "reverse_score": .06}
sim = [P.select("SUB", generic, {"FAR": e, "ODD": {}, "GPU": {}}, caps=dict.fromkeys(generic, 1e9), residuals=r)
       for e, r in ((one_way, {"FAR": .35}), (one_way, {"FAR": .5}), (mutual, {"FAR": .1}), (one_way, {}))]
check(["FAR" in x for x in sim] == [False, True, True, True], "across industries a one-way watch link needs shared returns once they are measured")
sized = P.select("CNR.TO", rail, {"CP.TO": {}, "TOY.TO": {"listed": True}}, caps={"CNR.TO": 7e10, "CP.TO": 8e10})
check(list(sized) == ["CP.TO"], "an unlinked name without a cap cannot pass as a peer of similar size")
pair = {s: prof[s] for s in ("TTWO", "EA", "TWLO", "TTD", "OKTA", "VZ")}
near = P.select("TTWO", pair, {s: {} for s in pair if s != "TTWO"})
check(near["EA"]["signals"]["business"] > .8, "titles only one company names do not dilute the shared business")

done("test_peer_selection")
