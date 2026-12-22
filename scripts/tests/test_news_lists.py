"""terminal/news_lists.py: news for a private list of symbols. What leaves the computer, matching, turns, degradation (offline)."""

import datetime as dt
import io
import json
import logging
import re
import sys
import threading
import time
import types
import urllib.error
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from _common import TMP_LOCAL, check, done

import composite as C
import news
import news_lists as L
from composite.core import http as H

UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC).replace(microsecond=0)
NAMES = {"CORZ": "Core Scientific, Inc.", "RY.TO": "Royal Bank of Canada", "ON": "ON Semiconductor Corporation", "IT": "Gartner, Inc.", "AI": "C3.ai, Inc.",
         "SAP.DE": "SAP SE", "7203.T": "Toyota Motor Corporation", "AAPL": "Apple Inc.", "NVDA": "NVIDIA Corporation", "MC.PA": "LVMH Moet Hennessy",
         "SHEL.L": "Shell plc", "MSFT": "Microsoft Corporation", "TSLA": "Tesla, Inc.", "JPM": "JPMorgan Chase & Co.", "XOM": "Exxon Mobil Corporation",
         "NESN.SW": "Nestlé S.A.", "0700.HK": "Tencent Holdings Limited", "BRK-B": "Berkshire Hathaway Inc.", "SU.TO": "Suncor Energy Inc.", "CRWV": "CoreWeave, Inc."}


def story(title, tier=2, hours_ago=1.0, publisher="Bloomberg", feed="bloomberg", url=None):
    return {"title": title, "url": url or "https://x.test/" + urllib.parse.quote(title + publisher), "date": NOW - dt.timedelta(hours=hours_ago),
            "publisher": publisher, "tier": tier, "feed": feed, "summary": ""}


def fresh():
    L._ISSUERS.clear(), L._SEARCHED.clear()
    news._FEED_CACHE.clear(), news._FEED_FAIL.clear(), news._FEED_ERR.clear()
    C.reset_runtime_caches()
    H.reset_outbound()


def no_network(req, timeout, ctx):
    stray.append(req.full_url)
    raise urllib.error.URLError("offline test")


stray = []


def ask(symbols, general=(), own=None, google=None, official=None, **kw):
    """list_news over fixed stories: general feeds, each issuer's Yahoo stories, its filings, Google's answer."""
    calls = {"yahoo": [], "filings": [], "google": [], "feeds": []}

    def yahoo(sym):
        calls["yahoo"].append(sym)
        got = (own or {}).get(sym, [])
        if isinstance(got, str):
            C.note_partial([got])
            return []
        return [dict(s, feed="yahoo") for s in got]

    def filings(sym):
        calls["filings"].append(sym)
        return list((official or {}).get(sym, []))

    def fetch(url, ttl=300, gnews=False):
        calls["google" if "news.google.com/rss/search" in url else "feeds"].append(url)
        if "news.google.com/rss/search" in url:
            if google == 429:
                C.note_partial(["news feed news.google.com"])
                return []
            return [dict(s, publisher_url="") for s in google or []]
        return [dict(s) for s in general] if url == news.FEEDS["bloomberg"][1] else []

    with patch.object(news, "_yahoo_ticker", side_effect=yahoo), patch.object(L, "_sec_filings", side_effect=filings), \
            patch.object(L, "_tmx_releases", side_effect=filings), patch.object(news, "fetch", side_effect=fetch), \
            patch.object(L, "_name", side_effect=lambda s: NAMES.get(s, "")), patch.object(C, "_transport", side_effect=no_network):
        out = C.dispatch("news", {"symbols": symbols, **kw}, fn=L.list_news)
    check(not stray, f"nothing else is asked, the data service on this computer included: {stray}")
    return out, calls


def titles(out):
    return {r["title"]: r["matched_symbols"] for r in out["results"]}


# ---- whose news it is: the fixed corpus (G1 #13)
CORPUS = [
    ("Core CPI rises 0.3% in November", {}), ("Core inflation cools as rents ease", {}), ("Core Scientific signs a 12-year hosting deal", {"CORZ"}),
    ("Rayonier raises its dividend (NYSE: RYN)", {}), ("Royal Caribbean cuts its outlook", {}), ("Royal Bank of Canada completes Yarra acquisition", {"RY.TO"}),
    ("Fed keeps its foot ON the brake", {}), ("Retailers count ON a late Christmas rush", {}), ("ON Semiconductor to cut 500 jobs", {"ON"}),
    ("Why IT budgets will shrink in 2027", {}), ("Gartner lifts its revenue guidance", {"IT"}), ("(NYSE:IT) falls 5% after results", {"IT"}),
    ("House passes AI export control bills", {}), ("AI stocks slide in Seoul", {}), ("C3.ai names a new chief executive", {"AI"}),
    ("Apple harvest falls to a ten-year low", {}), ("Apple faces an antitrust lawsuit over the App Store", {"AAPL"}), ("SAP-Aktie: Konzern hebt Prognose an", {"SAP.DE"}),
]
fresh()
symbols = "CORZ,RY.TO,ON,IT,AI,AAPL,SAP.DE"
for mode in ("top", "monitor"):
    out, _ = ask(symbols, [story(t) for t, _ in CORPUS], mode=mode)
    got = {t: set(m) for t, m in titles(out).items()}
    check(got == {t: m for t, m in CORPUS if m}, f"{mode}: every headline goes to its company and no other: {got}")
kinds = {r["title"]: r["match_kind"] for r in out["results"]}
check(kinds["(NYSE:IT) falls 5% after results"] == "exact" and kinds["Gartner lifts its revenue guidance"] == "name"
      and kinds["Apple faces an antitrust lawsuit over the App Store"] == "context", "how each was matched")
# an issuer's own feed can carry another company's story
fresh()
out, _ = ask("RY.TO", own={"RY.TO": [story("Rayonier Advanced Materials reports results"), story("Royal Bank of Canada raises its dividend")]})
check(list(titles(out)) == ["Royal Bank of Canada raises its dividend"], "Yahoo's RY.TO feed: no Rayonier")
fresh()
out, _ = ask("TM", official={"TM": [story("TM · Notice Concerning Retirement of Treasury Shares · Form 6-K", 1, feed="sec_8k")]})
check(len(out["results"]) == 1, "a filing on the retirement of shares is no retirement advice")
fresh()
out, _ = ask("ON,AAPL", official={"ON": [story("ON files Form 8-K: results of operations", 1, feed="sec_8k")]})
check(titles(out) == {"ON files Form 8-K: results of operations": ["ON"]} and out["results"][0]["match_kind"] == "exact" and out["results"][0]["tag"] == "Official",
      "an issuer's own filing counts even for a word ticker")

# ---- several companies in one story, two companies in similar ones, mills, duplicates
fresh()
out, _ = ask("AAPL,NVDA,MSFT", [
    story("Nvidia and Microsoft agree a data center deal"),
    story("Nvidia shares fall after quarterly results"), story("Microsoft shares fall after quarterly results"),
    ], own={"NVDA": [story("Nvidia and Microsoft agree a data center deal", 2, 0.5, "Reuters"), story("Nvidia opens a lab", 4, publisher="TIKR")]})
got = {r["title"]: (r["matched_symbols"], r["sources_n"]) for r in out["results"]}
check(got == {"Nvidia and Microsoft agree a data center deal": (["MSFT", "NVDA"], 2), "Nvidia shares fall after quarterly results": (["NVDA"], 1),
              "Microsoft shares fall after quarterly results": (["MSFT"], 1)}, f"one line per story, two companies' results never merged, mills dropped: {got}")
check(all(r["author"] == r["source"] and r["body"].startswith("[Read at ") and r["score"] for r in out["results"]), "the news contract's fields")

# ---- Top: each company's best story before a second one of a busy name; Monitor: newest first
busy = [story(f"Nvidia plant{i} region{i} supplier{i}", hours_ago=0.1 * i) for i in range(24)]
quiet = [story("Tesla opens a showroom", hours_ago=40), story("Microsoft hires a designer", hours_ago=30)]
fresh()
out, _ = ask("NVDA,TSLA,MSFT", busy + quiet)
order = [r["matched_symbols"][0] for r in out["results"]]
check(set(order[:3]) == {"NVDA", "TSLA", "MSFT"} and order[0] == "NVDA" and len(order) == 20, f"one story per company first, then by score: {order}")
check(out["order"] == "rank" and out["window_hours"] == 48 and out["coverage"]["with_news"] == 3 and not out["partial"] and out["status"] == "ok", "coverage says so")
out, _ = ask("NVDA,TSLA,MSFT", busy + quiet, mode="monitor")
dates = [r["date"] for r in out["results"]]
check(dates == sorted(dates, reverse=True) and out["order"] == "time" and out["window_hours"] == 24 and "TSLA" not in {s for r in out["results"] for s in r["matched_symbols"]},
      "monitor: newest first, last 24 hours")
fresh()
out, _ = ask("TSLA", [story("Tesla recalls trucks", hours_ago=120)])
check(out["window_hours"] == 168 and len(out["results"]) == 1, "a quiet list looks back a week")
check(out["as_of"] == (NOW - dt.timedelta(hours=120)).strftime("%Y-%m-%dT%H:%M:%SZ"), "as of the newest headline shown: 120 hours ago")
two = [story("Tesla recalls trucks", hours_ago=9), story("SAP signs a cloud deal", hours_ago=7), story("Oslo opens a museum", hours_ago=1)]
check(ask("TSLA,SAP.DE", two)[0]["as_of"] == (NOW - dt.timedelta(hours=7)).strftime("%Y-%m-%dT%H:%M:%SZ"), "7 hours ago for another list, not the newest unrelated story")
out, _ = ask("TSLA", [story("Tesla recalls trucks", hours_ago=30)], hours="24")
check(out["results"] == [] and out["window_hours"] == 24 and "last 24 h" in out["empty"], "a chosen window is kept, and an empty answer says so")

# ---- limits: 25 symbols, 8 issuers an answer in turn, one search, everything else from the shared feeds
many = [f"Z{chr(65 + i // 10)}{chr(65 + i % 10)}X" for i in range(30)]
fresh()
seen = []
for turn, (asked, waiting) in enumerate(((8, 17), (8, 9), (8, 1), (1, 0), (0, 0))):
    out, calls = ask(",".join(many))
    seen += calls["yahoo"]
    check(len(calls["yahoo"]) == asked and out["coverage"]["waiting"] == waiting and out["partial"] == (waiting > 0), f"answer {turn + 1}: {asked} issuers asked, {waiting} waiting")
    check(sum("bloomberg.com/markets" in u for u in calls["feeds"]) == 1 and not calls["google"], "each shared feed read once")
    check((out["status"] == "partial") == (waiting > 0) and (not waiting or f"{waiting} listed names" in out["notes"][0]), "an unread part is said")
check(sorted(seen) == sorted(many[:25]) and out["coverage"]["over_limit"] == 5 and out["coverage"]["symbols"] == 30, "all 25 had their turn once; the rest is counted")
fresh()
out, calls = ask("^GSPC,EURUSD=X,GC=F,BTC-USD,MXN=X,DOGE-USD", [story("Spot gold hits a record"), story("Bitcoin slides below 80,000"), story("EUR/USD climbs")])
check(titles(out) == {"Spot gold hits a record": ["GC=F"], "Bitcoin slides below 80,000": ["BTC-USD"], "EUR/USD climbs": ["EURUSD=X"]}
      and out["coverage"]["without_news_source"] == ["^GSPC", "MXN=X", "DOGE-USD"] and not calls["yahoo"], "gold, a coin and a pair have a theme; others are named as not followed")
out, calls = ask("^GSPC,MXN=X")
check(out["results"] == [] and "only indices" in out["empty"] and not calls["feeds"] and out["sources"], "nothing to follow: nothing is fetched")
check(out["coverage"]["symbols"] == 2 and out["coverage"]["followed"] == 0 and out["coverage"]["without_news_source"] == ["^GSPC", "MXN=X"]
      and out["partial"] is False and "window_hours" in out, "and the answer keeps its shape")
for bad in ("", "  ,;", "<script>", "A B C" * 9):
    try:
        ask(bad)
        check(False, f"{bad!r} accepted")
    except C.CompositeError as e:
        check(e.kind == "input", f"{bad!r}: an input error")

# ---- the feeds choice: official and wires stay what they are
fresh()
out, calls = ask("AAPL,SAP.DE", feeds="official")
check(set(calls["feeds"]) == {news.FEEDS[f][1] for f in news.OFFICIAL} and calls["filings"] == ["AAPL"] and not calls["yahoo"] and not calls["google"],
      "official: official feeds and filings, no Yahoo, no Google")
out, calls = ask("AAPL,SAP.DE", feeds="wires")
check(set(calls["feeds"]) == {news.FEEDS[f][1] for f in news.WIRES + news.SECTIONS} and not calls["filings"] + calls["yahoo"] + calls["google"], "wires: press feeds alone")

# ---- Google: one company an answer, only for a listing abroad nobody covered, in turn; a 429 leaves the rest standing
fresh()
out, c1 = ask("AAPL,SAP.DE,7203.T,MC.PA", [story("SAP signs a cloud deal")], google=[story("Toyota to build a plant", 3, publisher="Nikkei Asia")])
check(len(c1["google"]) == 1 and "Toyota+Motor" in c1["google"][0] and out["results"][-1]["matched_symbols"], "one search, for the first uncovered foreign listing")
out, c2 = ask("AAPL,SAP.DE,7203.T,MC.PA", [story("SAP signs a cloud deal")], google=429)
check(len(c2["google"]) == 1 and "LVMH" in urllib.parse.unquote(c2["google"][0]) and "gl=FR" in c2["google"][0], "then the next one, in its home edition")
check(out["status"] == "partial" and out["partial"] and "news.google.com" in out["notes"][0] and set(titles(out)) == {"SAP signs a cloud deal", "Toyota to build a plant"},
      "Google refuses: partial, the other stories stay")
out, c3 = ask("AAPL,SAP.DE,7203.T,MC.PA", [story("SAP signs a cloud deal")], google=429)
check(not c3["google"] and out["partial"] and "news.google.com" in out["notes"][0], "nobody is searched twice within 15 minutes, and the search that failed is still said")

# ---- a failed issuer feed is partial, asked again, and does not hold its turn
fresh()
out, _ = ask("AAPL", own={"AAPL": "Yahoo Finance company news"})
check(out["partial"] and "Yahoo Finance company news" in out["notes"][0], "a failed company feed is said")
good = {"AAPL": [story("AAPL results beat estimates")]}
_, calls = ask("AAPL", own=good)
check(not calls["yahoo"], "not again at once: a source that is down is left alone for a minute")
clock = time.monotonic


def later(seconds):
    return patch.object(L, "time", types.SimpleNamespace(monotonic=lambda: clock() + seconds))


with later(L.RETRY_S + 1):
    out, calls = ask("AAPL", own=good)
check(calls["yahoo"] == ["AAPL"] and not out["partial"] and len(out["results"]) == 1, "then asked again")
with later(L.RETRY_S + L.FRESH_S + 2):
    out, calls = ask("AAPL", own={"AAPL": "Yahoo Finance company news"})
check(calls["yahoo"] == ["AAPL"] and out["partial"] and len(out["results"]) == 1, "a later failure leaves the stories it gave before")

# ---- a company named with ordinary words, and a symbol the news cannot follow
fresh()
PLAIN = {"WM": "Waste Management, Inc.", "QUBT": "Quantum Computing Inc.", "FSLR": "First Solar, Inc.", "TOST": "Toast, Inc.", "STLD": "Steel Dynamics, Inc.", "HD": "The Home Depot, Inc."}
true = {"Waste Management raises its dividend": ["WM"], "FIRST SOLAR CUTS ITS FORECAST": ["FSLR"], "Quantum Computing Inc. to raise $50 million": ["QUBT"], "Toast shares jump after results": ["TOST"],
        "Steel Dynamics lifts its guidance": ["STLD"], "Home Depot trims its outlook": ["HD"]}
false = ["Cities rethink waste management as landfills fill", "Ottawa pledges $200-million to keep quantum computing companies in Canada", "Quantum Computing Stocks Slide",
         "Where to see the first solar eclipse of 2027", "Toast to the new year", "Steel tariffs rise again"]
with patch.dict(NAMES, PLAIN):
    out, _ = ask(",".join([*PLAIN, "YIELD:US10Y"]), [story(t) for t in [*true, *false]], mode="monitor")
check(titles(out) == true, f"a name of ordinary words needs its capitals or a company word: {titles(out)}")
check(out["coverage"]["symbols"] == 7 and out["coverage"]["without_news_source"] == ["YIELD:US10Y"], "a symbol the news cannot follow is named, not dropped")
out, _ = ask(",".join(["YIELD:US10Y", *(f"A{n}" for n in range(30))]))
check(out["coverage"]["over_limit"] == 6 and out["coverage"]["symbols"] == 31 and out["coverage"]["followed"] == 24, "and counts towards the first 25")

# ---- the monitor reads official feeds over a week, as the card does without a list; the sources name the search behind a kept answer
fresh()
filed = {"AAPL": [story("Apple files Form 8-K: results of operations", tier=1, hours_ago=100, publisher="SEC", feed="sec_8k")]}
out, _ = ask("AAPL", official=filed, mode="monitor", feeds="official")
check(out["window_hours"] == 168 and titles(out) == {"Apple files Form 8-K: results of operations": ["AAPL"]}, "a filing four days old is still there")
out, _ = ask("AAPL", mode="monitor")
check(out["window_hours"] == 24 and out["empty"].endswith("in the last 24 h."), "everything else is a day")
fresh()
for turn in range(2):
    out, calls = ask("RY.TO", google=[story("Royal Bank of Canada opens a London office")])
    check([s["detail"] for s in out["sources"] if s["name"] == "Google News"] == ["search: " + news.equity_subject("RY.TO", prof={"name": NAMES["RY.TO"]}).queries[0][0]],
          f"answer {turn + 1}: the source line says what was searched")
check(not calls["google"], "the second from memory")

# ---- a first word that says something else is not the company; a distinctive one is, written as a name
fresh()
FIRST = {"DBK.DE": "Deutsche Bank Aktiengesellschaft", "TXN": "Texas Instruments Incorporated", "8035.T": "Tokyo Electron Limited", "BSX": "Boston Scientific Corporation",
         "JNJ": "Johnson & Johnson", "MS": "Morgan Stanley", "PM": "Philip Morris International Inc.", "ENR.DE": "Siemens Energy AG", "SIE.DE": "Siemens Aktiengesellschaft",
         "CDNS": "Cadence Design Systems, Inc.", "LMT": "Lockheed Martin Corporation"}
true = {"Deutsche Bank hebt die Dividende an": ["DBK.DE"], "Texas Instruments cuts its outlook": ["TXN"], "Morgan Stanley to buy a broker": ["MS"], "Siemens Energy wins an order": ["ENR.DE", "SIE.DE"],
        "Siemens to sell a unit": ["SIE.DE"], "Cadence lifts its guidance": ["CDNS"], "LOCKHEED WINS F-35 ORDER": ["LMT"]}
false = ["Anlegen 2027 – Deutsche Aktien: Das erwarten Strategen", "Data center developers bet Texas Democrats won't derail them", "Nikkei edges up as Tokyo shrugs off stocks rout",
         "Boston home prices climb", "Boris Johnson joins a board", "Morgan Freeman sells his company", "ECB's Philip Lane sees rates on hold", "Fed slows the cadence of rate cuts"]
with patch.dict(NAMES, FIRST):
    out, _ = ask(",".join(FIRST), [story(t) for t in [*true, *false]], mode="monitor")
check(titles(out) == true, f"the whole name, or a first word nobody else uses: {titles(out)}")

# ---- one link that tells two companies' stories in turn is two rows; one that keeps its company is one
fresh()
live = "https://x.test/live-blog"
out, _ = ask("NVDA,TSLA", [story("Nvidia beats estimates", hours_ago=3, url=live), story("Tesla cuts prices", hours_ago=2, url=live), story("Tesla shares fall after price cuts", hours_ago=1, url=live)])
check(sorted(r["matched_symbols"] for r in out["results"]) == [["NVDA"], ["TSLA"]], f"no company hides behind another's headline: {titles(out)}")
out, _ = ask("NVDA,TSLA", [story("Nvidia and Tesla lead tech rally", hours_ago=3, url=live), story("Nvidia beats estimates", hours_ago=2, url=live), story("Tesla recalls trucks", hours_ago=1, url=live)])
check(titles(out).get("Tesla recalls trucks") == ["TSLA"] and len(out["results"]) == 3, f"nor behind a story about both: {titles(out)}")

# ---- a mill's story does not come back through Google under Yahoo's name
fresh()
mill = "Is Toyota stock a bargain after its slide?"
out, calls = ask("7203.T", own={"7203.T": [story(mill, 4, publisher="TIKR")]}, google=[story(mill, 3, publisher="Yahoo Finanzen"), story("Toyota to build a plant", 3, publisher="Yahoo Finance")])
check(calls["google"] and [(r["title"], r["source"]) for r in out["results"]] == [("Toyota to build a plant", news.YAHOO_UNKNOWN)], f"the known mill is dropped, the other has no known publisher: {out['results']}")

# ---- an exchange abroad: searched in its edition, and never asked at the SEC
for sym, name, edition in (("SAN.MC", "Banco Santander, S.A.", "gl=ES"), ("BHP.AX", "BHP Group Limited", "gl=AU"), ("EQNR.OL", "Equinor ASA", "gl=NO"), ("PKO.WA", "PKO Bank Polski", "gl=US")):
    fresh()
    with patch.dict(NAMES, {sym: name}):
        out, calls = ask(sym)
    check(len(calls["google"]) == 1 and edition in calls["google"][0] and not calls["filings"], f"{sym}: {calls['google']}")
check(news.equity_subject("BRK.B", prof={}).primary and news.equity_subject("BF-B", prof={}).home == "us", "a U.S. share class is no exchange")

# ---- a filing source that hangs: Yahoo's stories stay, the wait is one for all, and the next issuers get their turn
fresh()
release, names12 = threading.Event(), [f"Q{chr(65 + i)}QX" for i in range(12)]
try:
    with patch.object(L, "WAIT_S", 0.6):
        def hang(sym):
            release.wait(20)
            return []

        def slow(symbols, own):
            with patch.object(news, "_yahoo_ticker", side_effect=lambda s: own.get(s, [])), patch.object(L, "_sec_filings", side_effect=hang), \
                    patch.object(news, "fetch", return_value=[]), patch.object(L, "_name", return_value=""), patch.object(C, "_transport", side_effect=no_network):
                t = time.monotonic()
                return C.dispatch("news", {"symbols": symbols}, fn=L.list_news), time.monotonic() - t
        own = {s: [dict(story(f"{s} opens a plant"), feed="yahoo")] for s in names12}
        first, took = slow(",".join(names12), own)
        second, again = slow(",".join(names12), own)
        check(news._submit(lambda: "free").result(timeout=2) == "free", "the workers every news card shares are free while the filing source hangs")
finally:
    release.set()
check(first["coverage"]["with_news"] == 8 and first["coverage"]["waiting"] == 4 and max(took, again) < 3, f"eight issuers' Yahoo stories in one wait ({took:.1f} s): {first['coverage']}")
check(second["coverage"]["with_news"] == 12 and second["coverage"]["waiting"] == 0, f"then the other four: {second['coverage']}")
check(first["partial"] and any("company filings" in n for n in first["notes"]), "the missing filings are said")
L._filing_pool.submit(int).result(timeout=20)                # the held workers are done before the next part

# ---- issuers that keep failing do not hold the others' turn; stories older than an hour are gone
fresh()
failing = {s: "Yahoo Finance company news" for s in many[:8]}
ask(",".join(many[:20]), own=failing)
_, calls = ask(",".join(many[:20]), own=failing)
check(calls["yahoo"] == many[8:16], f"the next eight, not the failed ones again: {calls['yahoo']}")
fresh()
ask("AAPL", own={"AAPL": [story("AAPL opens a store")]})
with later(L.KEEP_S + 1), patch.object(L, "ENRICH_MAX", 0):
    out, _ = ask("AAPL")
check(out["results"] == [] and out["coverage"]["waiting"] == 1, "an hour later they count as unread")

# ---- names: a slow or failed lookup is partial, is not printed, and the ticker still works
fresh()
text = io.StringIO()
with patch.object(L, "WAIT_S", 0.2), patch.object(news, "fetch", return_value=[story("CRWV signs a lease")]), patch.object(news, "_yahoo_ticker", return_value=[]), \
        patch.object(L, "_sec_filings", return_value=[]), patch.object(L, "_name", side_effect=lambda s: time.sleep(0.8) or ""):
    out = C.dispatch("news", {"symbols": "CRWV"}, fn=L.list_news)
check(out["partial"] and "company names" in out["notes"][0] and out["results"], "a slow name")
fresh()
with patch.object(C, "_transport", side_effect=no_network), redirect_stderr(text), redirect_stdout(text):
    check(L._name("CRWV") == "", "a failed name")
stray.clear()
check("CRWV" not in text.getvalue(), f"which is not printed: {text.getvalue()!r}")


class Chatty:
    def __init__(self, sym):
        self.sym = sym

    def get_news(self, count):
        logging.getLogger("yfinance").error("%s: no news", self.sym)
        return []


class Heard(logging.Handler):
    def emit(self, record):
        heard.append(record.getMessage())


heard, handler, yf_log = [], Heard(), logging.getLogger("yfinance")
yf_log.addHandler(handler)
level = yf_log.level
yf_log.setLevel(logging.ERROR)
try:
    with patch.dict(sys.modules, {"yfinance": types.SimpleNamespace(Ticker=Chatty)}), patch.object(news, "fetch", return_value=[]):
        news._yahoo_ticker("CRWV")
finally:
    yf_log.removeHandler(handler)
    yf_log.setLevel(level)
check(heard == [], f"Yahoo's client logs no symbol: {heard}")

# ---- what leaves the computer: every address the whole request opens, with real names in a real list
fresh()
LIST = ["CORZ", "NVDA", "SAP.DE", "7203.T", "RY.TO", "MC.PA", "NESN.SW", "TSLA", "MSFT", "0700.HK", "ON", "DOGE-USD", "MXN=X"]
CIK = {s: 1000100 + n for n, s in enumerate(("CORZ", "NVDA", "TSLA", "MSFT", "ON"))}
FILED = {"filings": {"recent": {"form": ["4", "8-K"], "items": ["", "2.02,9.01"], "filingDate": [f"{NOW:%Y-%m-%d}"] * 2,
                                "acceptanceDateTime": [(NOW - dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%S.000Z")] * 2, "accessionNumber": ["0001000100-26-000001", "0001000100-26-000002"]}}}
sent = []


class Answer(io.BytesIO):
    headers = {}


def transport(req, timeout, ctx):
    sent.append(req.full_url + " " + str(req.data or "") + " " + json.dumps(dict(req.header_items())))
    url = req.full_url
    if "/v8/finance/chart/" in url:
        sym = urllib.parse.unquote(re.search(r"/chart/([^?]+)", url)[1])
        return Answer(json.dumps({"chart": {"result": [{"meta": {"longName": NAMES[sym]}}]}}).encode())
    if "news.google.com/rss/search" in url:
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
    if url == "https://www.sec.gov/files/company_tickers.json":
        return Answer(json.dumps({str(n): {"cik_str": c, "ticker": s} for n, (s, c) in enumerate(CIK.items())}).encode())
    if "data.sec.gov/submissions/" in url and str(CIK["TSLA"]) not in url:
        return Answer(json.dumps(FILED).encode())
    if "sec.gov" in url or "tmx.com" in url:
        raise urllib.error.URLError("CANARY down")
    return Answer(b"<rss><channel><item><title>Nvidia wins an order</title><link>https://x.test/1</link><pubDate>"
                  + NOW.strftime("%a, %d %b %Y %H:%M:%S GMT").encode() + b"</pubDate></item></channel></rss>")


asked_yahoo = []
text = io.StringIO()
before = {p for p in TMP_LOCAL.rglob("*") if p.is_file()}
with patch.object(C, "_transport", side_effect=transport), patch.dict("sys.modules", {"yfinance": None}), redirect_stderr(text), redirect_stdout(text):
    out = C.dispatch("news", {"symbols": ",".join(LIST), "mode": "top"}, fn=L.list_news)
check(titles(out).get("Nvidia wins an order") == ["NVDA"] and out["partial"], "the answer stands while Google, TMX and one SEC file are down")
check(titles(out).get("CORZ · Results of operations (earnings release) · 8-K Item 2.02") == ["CORZ"], "a filing read at the SEC")
identity = {s: [re.escape(s), re.escape(urllib.parse.quote(s, safe=""))] + [re.escape(n) for n in news.aliases_from_name(NAMES.get(s, ""))[:1]]
            + ([str(CIK[s]), f"CIK{CIK[s]:010d}[.]json"] if s in CIK else []) + (['"RY"'] if s == "RY.TO" else []) for s in LIST}


def named(address):
    plain = urllib.parse.unquote_plus(address)
    return {s for s, forms in identity.items() if any(re.search(r"(?<![\w.])" + f + r"(?![\w.])", plain) for f in forms)}


check(len(sent) > 30 and all(len(named(a)) <= 1 for a in sent), "no request names two of the listed companies")
check(sum("news.google.com/rss/search" in a for a in sent) == 1, "one Google search at most")
own_feeds = {s for a in sent if "/v8/finance/chart/" not in a and "news.google.com" not in a for s in named(a)}
check(0 < len(own_feeds) <= L.ENRICH_MAX, f"at most {L.ENRICH_MAX} issuers asked for their own stories ({len(own_feeds)})")
hosts = {urllib.parse.urlsplit(a.split(" ")[0]).netloc for a in sent if named(a)}
check(hosts == {"query1.finance.yahoo.com", "feeds.finance.yahoo.com", "news.google.com", "data.sec.gov", "app-money.tmx.com"}, f"companies are named to Yahoo, the SEC, TMX and one search only: {hosts}")
check(not any(a.startswith((C.V5, C.V4)) for a in sent), "never to the data service: its log and its response cache are files")
printed = text.getvalue()
check("list filings failed" in printed and not named(printed) and "CANARY" not in printed, f"nothing about the list is printed (stderr is kept in a log): {printed!r}")
saved = [p for p in TMP_LOCAL.rglob("*") if p.is_file() and p not in before and not p.name.startswith("sec_company_tickers")]       # the SEC's whole ticker list
check(not any(named(p.name) or named(p.read_text(encoding="utf-8", errors="replace")) for p in saved), f"and nothing is saved ({[p.name for p in saved]})")
fresh()
check("list_news" not in {getattr(f, "__name__", "") for f in C.ROUTES.values()} and not any("list" in k and "news" in k for k in C.ROUTES), "no /x/ view serves a private list")
done("test_news_lists")
