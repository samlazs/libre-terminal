"""terminal/news_topics.py and the feed choices of terminal/news.py: themes, regional words, strict feeds, Google's limit (offline)."""

import datetime as dt
import io
import re
import threading
from unittest.mock import patch

from _common import check, done

import composite as C
import news
import xwidgets
from composite.core import http as H
from news_topics import FEED_LANG, TOPIC_DEF, local_terms

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 22, 12, 0, tzinfo=UTC)


def item(title, feed="bloomberg", tier=2, hours_ago=1, publisher="Bloomberg"):
    return {"title": title, "url": "https://x.test/" + title, "date": NOW - dt.timedelta(hours=hours_ago), "publisher": publisher, "tier": tier,
            "feed": feed, "summary": ""}


def kept(subject, *items, **kw):
    return {r["title"] for r in news.rank(subject, list(items), hours=48, now=NOW, limit=80, **kw)}


# ---- themes: headlines read by hand from the live feeds of 2026-12-21/22 (True: about the theme)
CORPUS = {
    "rates": [("Japan raises rates to fresh 31-year high as core inflation surges to highest in a year", False),       # no rate term of its own: macro
              ("European Central Bank follows Fed with rate hike after surprise UK hold", True),
              ("RBA minutes keep hikes and cuts in play for 2027, cooling hopes of early easing", True),
              ("Sources say hotel rates climbed over Christmas", False), ("Burger King parent RBI beats profit estimates", False),
              ("RBI cuts repo rate to 5%", True), ("Delivery firm FedEx raises its outlook", False)],
    "macro": [("South Korea Raises Growth, Inflation Forecasts for 2026, 2027", True), ("Singapore non-oil exports growth plunges in November", True),
              ("Payrolls rise by 150,000 in November", True), ("The gig economy is not what it used to be", False),
              ("BOJ Current Account Balances by Sector (Nov.)", False)],
    "credit": [("The Year That AI Tanked the Corporate Bond Market", True), ("Apollo private credit fund redemption requests ease in fourth quarter", True),
               ("Moody's downgrades Ford's bonds to junk", True), ("Goldman downgrades Micron to neutral", False), ("Fitch Ratings opens an office in Porto", False),
               ("The best credit cards with travel rewards", False), ("Firefox is no longer the default browser", False),
               ("Lawmakers near a debt ceiling deal", False), ("James Bond casting enters its final round", False), ("S&P 500 rises as bond yields fall", False),
               ("How I paid off $80,000 of debt in two years", False), ("Argentina taps China facility to ease debt repayment concerns", True)],
    "tech": [("House passes AI export control bills", True), ("Chipmaker Ibiden nears sellout of capacity through 2035", True), ("Apple plans a cheaper iPhone", True),
             ("Apple harvest falls to a ten-year low", False), ("Chipotle raises menu prices", False), ("Hurricane aid stalls as officials wait", False),
             ("Fish and chips price tops 10 pounds", False), ("Intel shares jump after earnings beat", True),
             ("Amazon rainforest fires reach a record", False)],
    "energy": [("Oil prices slip as Saudi crude exports hit an eight-month high", True), ("Data centers strain the power grid in Texas", True),
               ("European gas prices tumble as mild weather eases fears", True), ("Olive oil gets cheaper in Spain", False),
               ("Power struggle at the top of the club", False), ("Pfizer's drug pipeline disappoints", False),
               ("Fed officials enter blackout period ahead of January meeting", False), ("Vin Diesel returns for a last race", False), ("Where to see the 2027 solar eclipse", False)],
    "geopolitics": [("Eurozone faces new tariffs from Washington", True), ("China tells Japan trade ties require better political foundation", True),
                    ("Iran fires missiles at a base in Kuwait", True), ("Regulator lowers electricity tariffs from January", False),
                    ("China's blingiest car turns heads", False), ("Bidding war for a Mayfair townhouse", False), ("China stocks trade near decade high", False),
                    ("Dodgers agree trade deal for pitcher", False), ("Home invasion suspect arrested", False)],
}
for key, rows in CORPUS.items():
    subj = news.resolve(key)
    check(subj.key == key and not subj.market and not subj.equity and subj.name == TOPIC_DEF[key]["name"], f"{key}: a theme of its own")
    for title, expected in rows:
        check((subj.match(title)[0] > 0) == expected, f"{key}: {title!r} -> {expected}")
for key, d in TOPIC_DEF.items():
    check(all(f in news.FEEDS for f in d["feeds"]), f"{key}: every feed exists")
    overlap = {w.lower() for w in d.get("ambiguous", ())} & {w.lower() for w in d.get("context", ())}
    check(not overlap, f"{key}: no word confirms itself ({overlap})")
    check(not {w.lower() for w in d.get("ambiguous", ())} & {w.lower() for w in d["terms"]}, f"{key}: a word is ambiguous or not")
    check(any(o == {"label": d["name"], "value": key} for o in news.SUBJECT_OPTIONS), f"{key}: in the subject picker")
    check(d["query"] + " when:2d" == news.resolve(key).queries[0][0] and len(news.resolve(key).queries) == 1, f"{key}: one Google News search")
values = [o["value"] for o in news.SUBJECT_OPTIONS]
check(len(values) == len(set(values)) and not set(TOPIC_DEF) & set(C.COUNTRIES), "picker values are unique, no theme hides a country")
widgets = xwidgets.widgets()
widget = next(w for w in (widgets.values() if isinstance(widgets, dict) else widgets) if w["widgetId"] == "x_news")
check(next(p for p in widget["params"] if p["paramName"] == "subject")["options"] == news.SUBJECT_OPTIONS, "the card offers them")

# an ambiguous word from an unranked site is not enough; a press source is
credit = news.resolve("credit")
check(kept(credit, item("Fitch sees more junk loans", "gnews", 3)) == set() and kept(credit, item("Fitch sees more junk loans")), "ambiguous: press only")

# ---- official and paid releases
rates = news.resolve("rates")
enforcement = item("Federal Reserve Board issues enforcement action with former employee of Heritage State Bank", "fed", 1)
check(kept(rates, *[item(t, "fed", 1) for t in ("Federal Reserve Board announces approval of application by Huntington to acquire Cadence Bank",
                                                "Federal Reserve Board fines Popular Bank $2.3 million", "Federal Reserve Board appoints new Inspector General")]) == set(),
      "rates: a merger, a fine or an appointment is not policy, however material")
check(kept(rates, enforcement, item("Federal Reserve issues FOMC statement", "fed", 1), item("Policy rate unchanged at 2 per cent", "riksbank", 1),
           item("Bank Rate maintained at 4%", "boe", 1), item("2026-12-22 - Web-TV - SNB events", "snb", 1))
      == {"Federal Reserve issues FOMC statement", "Policy rate unchanged at 2 per cent", "Bank Rate maintained at 4%"},
      "rates: a central bank's name in its own release is no evidence, a decision is (held included)")
check(kept(news.resolve("macro"), item("New Residential Construction", "census", 1)), "macro: an official data title needs no verb")
tech = news.resolve("tech")
check(kept(tech, item("Acme shows its AI robot at a fair", "prn_tech", 3), item("Acme to acquire AI startup Foo", "prn_tech", 3)) == {"Acme to acquire AI startup Foo"},
      "a paid release counts for a theme only when something happened")
check(all("policy" in news.materiality(t)[1] for t in ("Overnight rate unchanged at 2.25%", "Target for the overnight rate held at 2.25%", "Fed stands pat", "Bank of Canada maintains overnight rate at 2.25%", "Bank of Canada maintains target for the overnight rate at 5%", "Fed maintains rates",
          "Waller, The Economic Outlook and the Path of Rates")), "so is one worded as the bank does")
check(news.materiality("Bank of Canada maintains the policy rate at 2¼%") == (2.5, ["policy"]), "a held rate is a decision")
check(all("policy" not in news.materiality(t)[1] for t in ("Bank of America maintains its rates on savings", "Unemployment rate unchanged at 4.3% in November", "Realty Income maintains high occupancy rate, stocks rise",
                                                           "U.S. unemployment rate was unchanged at 4.2 percent")), "an unchanged jobless or occupancy rate is not")

# ---- German words: whole compounds, only from a German feed
de = [item(t, f, news.FEEDS[f][2], publisher=news.FEEDS[f][0]) for t, f in (
    ("Erzeugerpreise im November 2026: +8,5 % gegenüber November 2025", "destatis"), ("Apfelernte 2026: drittniedrigste Ernte der vergangenen zehn Jahre", "destatis"),
    ("IG Metall will zum Jahresanfang zu Warnstreiks bei VW aufrufen", "tagesschau"), ("Wie wirtschaftlich sind Weihnachtsmärkte noch?", "tagesschau"),
    ("Commerzbank: Vorstandschefin Orlopp kündigt Rückzug an", "handelsblatt"))]
expected = {de[0]["title"], de[2]["title"], de[4]["title"]}
market = news.market_subject()
check(kept(market, *de) == set(), "the world monitor does not fill with local words")
market.local = local_terms("market", "ea")
check(kept(market, *de) == expected, "the regional monitor reads German market news without an English word")
check(kept(market, *[dict(d, feed="euronews", tier=2) for d in de]) == set(), "German word starts are not applied to an English feed")
check(kept(news.resolve("macro"), *de) == {de[0]["title"]}, "a theme reads its German words in German feeds")
check(tech.match("Halbleiter: Chipkonzern baut Rechenzentrum", "handelsblatt")[0] == 2 and tech.match("Chipotle raises prices", "cnbc")[0] == 0, "Chip- is not Chipotle")
check(set(FEED_LANG) <= set(news.FEEDS) and local_terms("gold", "ea") == {} == local_terms("market"), "no local words where none are defined")
for region, title, feed in (("ca", "Loonie slides to a six-month low", "cbc"), ("uk", "UK house prices rise 0.4%", "bbc"), ("asia", "RBI steps in as rupee hits 95", "mint"),
                            ("jp", "Flow of Funds Accounts (3rd Quarter 2026)", "boj")):
    subj = news.market_subject()
    check(not subj.match(title, feed)[0], f"{region}: not a world market word")
    subj.local = local_terms("market", region)
    check(subj.match(title, feed)[0] == 2 and not subj.match("Pet names among information exposed", feed)[0], f"{region}: {title!r} is regional market news")

# ---- the feeds choice and the subject are independent
seen = []


def fake_collect(subj, feed_ids, queries=True):
    seen.append((list(feed_ids), queries, subj.primary is not None, dict(subj.local)))
    return [], set()


C._profiles = lambda syms: {s: {"name": "Royal Bank of Canada" if s == "RY.TO" else "Apple Inc.", "sector": "Financial Services" if s == "RY.TO" else "Technology"} for s in syms}
with patch.object(news, "collect", side_effect=fake_collect):
    for kw in (dict(subject="gold"), dict(subject="rates"), dict(subject="symbol", symbol="RY.TO"), dict(subject="c:japan"), dict(subject="market")):
        news.news(mode="monitor", feeds="official", **kw)
        check(seen[-1][0] == news.OFFICIAL and seen[-1][1] is False, f"official reads the official feeds alone for {kw}")
        news.news(mode="monitor", feeds="wires", **kw)
        check(seen[-1][:3] == (news.WIRES + news.SECTIONS, False, False), f"wires: press feeds alone for {kw}")
        news.news(mode="monitor", feeds="ea", **kw)
        check(seen[-1][:3] == (news.REGIONS["ea"][1], False, False), f"region: its feeds alone for {kw}")
    news.news(subject="symbol", symbol="RY.TO", mode="monitor", feeds="official")
    check(seen[-1][2], "the issuer's own releases are official")
    news.news(subject="symbol", symbol="AAPL", mode="monitor", feeds="nonsense")
    check(seen[-1][1] and seen[-1][2] and "prn_tech" in seen[-1][0], "an unknown choice is 'all'; technology companies read the technology feeds")
    news.news(subject="rates")
    check(seen[-1][1] and seen[-1][0] == TOPIC_DEF["rates"]["feeds"], "a theme in Top reads its own feeds and one search")
    news.news(subject="market", mode="monitor", feeds="ea")
    check(set(seen[-1][3]) == {"de"}, "regional words set")
asked = []
with patch.object(news, "fetch", side_effect=lambda url, *a: asked.append(url) or []), patch.object(news, "_yahoo_ticker", side_effect=lambda s: asked.append("yahoo") or []), \
        patch.object(news, "_sec_8k", side_effect=lambda s: [item(s + " files Form 8-K: results", "sec_8k", 1)]):
    out = news.news(subject="symbol", symbol="AAPL", mode="monitor", feeds="official", hours="336")
check("yahoo" not in asked and not any("google" in u for u in asked) and len(asked) == len(news.OFFICIAL), "official: no Google News, no Yahoo request")
check(not set(news.SECTIONS) & set(news.WIRES) and all(news.FEEDS[f][2] == 3 for f in ("prn_tech", "prn_fin")), "press sections apart; paid releases are tier 3")
check(news._sources({"prn_fin"}, credit)[0] == C.src("PR Newswire", "company press releases", "https://www.prnewswire.com/"), "a release is named as one")
check(not re.search("businesswire|globenewswire|barrons", " ".join(v[1] for v in news.FEEDS.values())), "refused feeds stay out")


# ---- one request for cards that ask at the same time, and Google's limit as one breaker for every search
def reset():
    news._FEED_CACHE.clear(), news._FEED_FAIL.clear(), news._FEED_ERR.clear()
    H.reset_outbound()


BODY = b"<rss><channel><item><title>Rates steady</title></item></channel></rss>"
reset()
gate, calls = threading.Event(), []


def slow_get(url, gnews=False):
    calls.append(url)
    gate.wait(5)
    return BODY


with patch.object(news, "_get", side_effect=slow_get):
    futures = [news._submit(news.fetch, "https://news.google.com/rss/search?q=a", 900, True) for _ in range(5)]
    for _ in range(100):
        if calls:
            break
        threading.Event().wait(0.01)
    gate.set()
    answers = [f.result(timeout=5) for f in futures]
check(len(calls) == 1 and all(a[0]["title"] == "Rates steady" for a in answers) and not news._FEED_INFLIGHT, "five cards, one request")
reset()
with patch.object(news, "_get", side_effect=RuntimeError("bad")), patch.object(C, "note_partial"):
    check(news.fetch("https://feed.test/x") == [] and not news._FEED_INFLIGHT, "a failed request releases the cards waiting for it")
reset()
stuck = news._FEED_INFLIGHT["https://feed.test/slow"] = threading.Event()
with patch.object(C, "time_left", return_value=0.05), patch.object(C, "note_partial") as partial, patch.object(news, "_get") as get:
    check(news.fetch("https://feed.test/slow") == [] and partial.call_count == 1 and not get.called, "waiting ends with the card's own time, marked partial")
news._FEED_INFLIGHT.clear()
# a card with little time left neither blocks the feed nor answers for the card that waited on it
reset()
late, tries = threading.Event(), []


def hurried_get(url, gnews=False):
    tries.append(url)
    if len(tries) == 1:
        late.wait(5)
        raise C.CompositeError("time budget ran out", kind="timeout")
    return BODY


with patch.object(news, "_get", side_effect=hurried_get), patch.object(C, "note_partial"):
    with patch.object(C, "time_left", side_effect=lambda cap=None: 2.0):
        first = news._submit(news.fetch, "https://feed.test/b")
        while not tries:
            threading.Event().wait(0.01)
    second = news._submit(news.fetch, "https://feed.test/b")
    threading.Event().wait(0.1)
    late.set()
    check(first.result(timeout=5) == [] and second.result(timeout=5)[0]["title"] == "Rates steady" and len(tries) == 2, "the waiting card asks for itself")
reset()
with patch.object(news, "_get", side_effect=C.CompositeError("slow", kind="timeout")) as get, patch.object(C, "note_partial"):
    for _ in range(2):
        news.fetch("https://feed.test/dead")
    check(get.call_count == 1, "a feed that used its full time rests for ten minutes")
with patch.object(news, "fetch", side_effect=lambda *a: threading.Event().wait(0.6) or []), patch.object(C, "time_left", return_value=0.1), \
        patch.object(C, "note_partial") as partial:
    news.collect(news.market_subject(), ["bloomberg"], queries=False)
    check(partial.call_args[0][0] == ["Bloomberg"], "a feed still open at the deadline is named as missing")

check(H.COOLDOWN_STEPS["google_news"] == (60, 180, 600), "after a 429 Google is left alone for one minute, then three, then ten, whatever shorter wait it names")
clock = [1000.0]
sent = []


def limited(req, timeout, ctx):
    sent.append(req.full_url)
    raise H.urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", {"Retry-After": "5"}, None)


reset()
gap = H.PROVIDERS["google_news"]["min_interval"]
H.PROVIDERS["google_news"]["min_interval"] = 0.0
notes = []
try:
    with patch.object(C, "_transport", side_effect=limited), patch.object(C, "note_partial", side_effect=notes.extend), \
            patch.object(H.time, "monotonic", side_effect=lambda: clock[0]):
        urls = [news.gnews_url(q) for q in ("rates", "credit", "RY.TO")]
        for url in urls * 2:
            check(news.fetch(url, 900, True) == [], "a limited search answers empty")
        check(len(sent) == 1 and notes == ["news feed news.google.com"] * 6, f"one 429 stops every search, each card is marked partial ({len(sent)})")
        for i, wait in enumerate((60, 180, 600, 600), 1):
            clock[0] += wait - 1
            news.fetch(urls[1], 900, True)
            check(len(sent) == i and 0 < H.cooling("google_news") <= 1, f"still closed one second before {wait} s")
            clock[0] += 2
            news.fetch(urls[1], 900, True)
            check(len(sent) == i + 1 and sent[-1] == urls[1], f"open again after {wait} s, also for a search refused meanwhile")
        check(news.unanswered(urls[1]), "a refused search is no empty answer")
        clock[0] += 601
        with patch.object(C, "_transport", side_effect=lambda *a: io.BytesIO(b"<rss><channel><item><title>Rates steady</title></item></channel></rss>")):
            check(len(news.fetch(urls[1], 900, True)) == 1 and not news.unanswered(urls[1]), "answered again")
        clock[0] += 901
        news.fetch(urls[1], 900, True)
        check(59 < H.cooling("google_news") <= 60, "an answer in between: the next refusal costs one minute again")
finally:
    H.PROVIDERS["google_news"]["min_interval"] = gap
    reset()
done("test_news_topics")
