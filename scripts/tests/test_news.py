"""terminal/news.py: feed parsing, subject matching, materiality, clustering, ranking, empty answers (offline)."""

import datetime as dt
import math
import threading
from unittest.mock import Mock, patch

from _common import check, done

import composite
import news
import xwidgets

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 11, 19, 12, 0, tzinfo=UTC)

# ---- parsing: RSS 2.0 with a Google News <source>, Atom, and a feed with a bare '&' (Bank of Japan, 2026-11-19)
rss = b"""<?xml version="1.0"?><rss><channel><title>x</title>
<item><title>Fed raises rates - Reuters</title><link>https://news.google.com/a</link><pubDate>Wed, 18 Nov 2026 19:00:00 GMT</pubDate>
<source url="https://www.reuters.com">Reuters</source><description>&lt;b&gt;Body&lt;/b&gt; text</description></item>
<item><title>No date here</title><link>https://x/b</link></item></channel></rss>"""
items = news.parse_feed(rss)
check(len(items) == 2 and items[0]["publisher"] == "Reuters" and items[0]["publisher_url"] == "https://www.reuters.com", "RSS item with <source>")
check(items[0]["date"] == dt.datetime(2026, 11, 18, 19, 0, tzinfo=UTC) and items[1]["date"] is None, "RFC 822 date to UTC; missing date is None")
check(items[0]["summary"] == "Body text", "HTML stripped from the description")
atom = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Suncor results</title><link rel="alternate" href="https://x/c"/>
<updated>2026-11-03T17:30:00-05:00</updated></entry></feed>"""
a = news.parse_feed(atom)[0]
check(a["url"] == "https://x/c" and a["date"] == dt.datetime(2026, 11, 3, 22, 30, tzinfo=UTC), "Atom entry: link href, offset date to UTC")
bad = b"""<rss><channel><item><title>Statement on R&D and Q&amp;A &nbsp;today</title><pubDate>Thu, 19 Nov 2026 01:13:00 +0900</pubDate></item></channel></rss>"""
b = news.parse_feed(bad)
check(len(b) == 1 and b[0]["title"].startswith("Statement on R&D and Q&A") and b[0]["date"] == dt.datetime(2026, 11, 18, 16, 13, tzinfo=UTC),
      "bare '&' and HTML entities recovered; +0900 to UTC")

# ---- names to aliases
check(news.aliases_from_name("Exxon Mobil Corporation") == ["Exxon Mobil", "Exxon"], "Exxon Mobil Corporation")
check(news.aliases_from_name("Suncor Energy Inc.") == ["Suncor Energy", "Suncor"], "Suncor Energy Inc.")
check(news.aliases_from_name("Apple Inc.") == ["Apple"] and news.aliases_from_name("SAP SE") == ["SAP"], "Apple Inc., SAP SE")
check(news.aliases_from_name("General Motors Company") == ["General Motors"], "a common first word is not an alias on its own")

# ---- subjects
composite._profiles = lambda syms: {s: {"name": {"AAPL": "Apple Inc.", "SAP.DE": "SAP SE", "XOM": "Exxon Mobil Corporation"}.get(s, ""),
                                        "sector": "Energy" if s == "XOM" else "Technology", "industry": ""} for s in syms}
apple = news.resolve(symbol="AAPL")
check(apple.name == "Apple (AAPL)" and apple.home == "us", "AAPL subject from the Yahoo profile")
check(apple.match("Apple pie recipes for the holidays")[0] == 0, "'Apple' without context is not Apple Inc.")
check(apple.match("Apple unveils a new iPhone")[0] == 3, "'Apple' with a product word: ambiguous-name hit")
check(apple.match("AAPL slides in late trading")[0] == 2 and apple.match("Pineapple prices jump")[0] == 0, "ticker hit; no match inside a word")
check(apple.match("Federal Reserve raises rates by 25 basis points") == (0, "") and "fed" not in apple.feeds,
      "an equity has no blanket home central bank driver or feed")
check(news.country_subject("united_states").match("Federal Reserve raises rates by 25 basis points")[0] == 2,
      "the central bank remains direct country news")
check(apple.match("Indian rupee hits roadblock after rally amid fears of back-to-back Federal Reserve hikes")[0] == 0,
      "a driver mentioned late in a headline about something else does not count")
xom = news.resolve(symbol="XOM")
check(xom.match("ExxonMobil starts Guyana output")[0] == 2 and xom.match("Brent crude jumps 3% on OPEC cut")[1] == "oil", "XOM: alias hit; oil is its sector driver")
sap = news.resolve(symbol="SAP.DE")
check(sap.queries[0][1:] == ("de", "DE") and sap.match("SAP-Aktie: Kurs gibt nach")[0] == 2, "SAP.DE: German Google News; 'SAP-Aktie' matches")
check(news.resolve(symbol="SU.TO").queries[0][1:] == ("en-CA", "CA"), "SU.TO: Canadian edition")
gold = news.resolve("gold")
check(gold.match("Goldman Sachs raises its S&P target")[0] == 0 and gold.match("Team wins gold medal in Milan")[0] == 0, "Goldman and gold medal are not gold")
check(gold.match("Gold slips as the dollar firms")[0] == 3 and gold.match("Spot gold hits a record")[0] == 2, "gold with context; spot gold")
crude = news.resolve("crude")
check(crude.match("Palm oil futures rise on Malaysian demand")[0] == 0 and crude.match("Oil prices fall as OPEC+ adds supply")[0] == 2, "palm oil is not crude")
check(news.resolve(symbol="GC=F").key == "gold" and news.resolve(symbol="^GSPC").market and news.resolve().market, "futures symbol -> commodity; index/none -> market")
check(news.resolve("country", country="euro_area").name == "Euro area" and news.resolve("c:japan").name == "Japan", "country subjects")
check(news.gnews_url("SAP when:3d", "de", "DE") == "https://news.google.com/rss/search?q=SAP+when%3A3d&hl=de&gl=DE&ceid=DE%3Ade", "Google News URL")

# ---- materiality
m, kinds = news.materiality("Fed raises interest rates by 25 basis points")
check(m == 2.5 and kinds == ["policy"], "rate decision weight 2.5")
check(news.materiality("Apple pie recipes")[0] == 0, "nothing material")


# ---- ranking: hand-built items, fixed clock
def it(title, pub, tier, hours_ago, feed="bloomberg"):
    return {"title": title, "url": "https://x/" + pub + "/" + title, "date": NOW - dt.timedelta(hours=hours_ago), "publisher": pub, "tier": tier, "feed": feed, "summary": ""}


mkt = news.market_subject()
rows = news.rank(mkt, [it("Fed raises interest rates by 25 basis points", "Bloomberg", 2, 0),
                       it("Fed raises interest rates by 25 basis points", "Reuters", 2, 0, "gnews"),
                       it("Stocks edge higher in quiet trading", "CNBC", 2, 1),
                       it("Fed raises rates again", "Bloomberg", 2, 60),                 # outside 48 h
                       {"title": "Stocks rally", "url": "", "date": None, "publisher": "X", "tier": 2, "feed": "x"},    # undated
                       it("3 stocks to buy now before the Fed meets", "Motley Fool", 4, 0, "gnews"),
                       it("My husband wants to retire at 64", "MarketWatch", 2, 0),       # not market news
                       ], hours=48, now=NOW)
check([r["title"] for r in rows] == ["Fed raises interest rates by 25 basis points", "Stocks edge higher in quiet trading"],
      "market top: duplicates folded, old/undated/opinion/off-topic dropped, material first")
r0 = rows[0]
check(r0["source"] == "Bloomberg +1" and r0["sources_n"] == 2 and r0["excerpt"] == "Also: Reuters", "two feeds, one line with a source count")
check(abs(r0["score"] - (2.0 + 1.2 * 2.5 + 1.5 * math.log2(2) + 3.0)) < 0.01 and r0["score"] == 9.5, "score = tier 2 + 1.2 x 2.5 + 1.5 x log2(2) + 3 x e^0 = 9.5")
check(r0["date"] == "2026-11-19T12:00:00Z" and r0["tag"] == "", "first report time, no label")
# OpenBB newsfeed contract (title, date, author, excerpt, body): author = source, body = link to the lead article (issue #5)
check(r0["author"] == "Bloomberg +1" and r0["url"] == "https://x/Bloomberg/Fed raises interest rates by 25 basis points"
      and r0["body"] == "[Read at Bloomberg](https://x/Bloomberg/Fed%20raises%20interest%20rates%20by%2025%20basis%20points)",
      "contract fields: author is the source line, body links the lead article (space escaped), url kept")
check(news.read_link("Les Échos [FR]", "https://e.fr/a_(b)") == "[Read at Les Échos FR](https://e.fr/a_%28b%29)", "read_link: brackets dropped, parens escaped")
check(news.read_link("X", "") == "" and news.read_link("X", "javascript:alert(1)") == "" and news.read_link("", "http://a.b/c") == "[Read at source](http://a.b/c)",
      "read_link: no url or non-http -> empty body; no publisher -> 'source'")

mon = news.rank(mkt, [it("Stocks edge higher", "CNBC", 2, 3), it("Treasury yields climb", "WSJ", 2, 1), it("ECB holds rates", "ECB", 1, 2, "ecb")],
                mode="monitor", hours=24, now=NOW)
check([r["title"] for r in mon] == ["Treasury yields climb", "ECB holds rates", "Stocks edge higher"] and mon[1]["tag"] == "Official", "monitor: newest first; official labelled")

drv = [it(t, "Bloomberg", 2, i) for i, t in enumerate(["Federal Reserve raises rates by a quarter point", "Federal Reserve minutes show hawkish tilt",
                                                    "Federal Reserve holds rates steady in surprise", "Federal Reserve cuts rate outlook for 2027",
                                                    "Federal Reserve policy statement flags inflation risk"])] + \
      [it("Apple unveils a new iPhone", "Bloomberg", 2, 1), it("AAPL results beat estimates", "CNBC", 2, 2),
       it("Apple pie sales soar", "Food Weekly", 3, 0), it("Apple unveils iPad", "Unknown Blog", 3, 0)]
ar = news.rank(apple, drv, hours=48, now=NOW)
check(len(ar) == 3 and ar[0]["title"] == "AAPL results beat estimates" and not any(r["tag"] for r in ar)
      and {r["title"] for r in ar} == {"Apple unveils a new iPhone", "AAPL results beat estimates", "Apple unveils iPad"},
      "equity: zero Fed lines, results first, Apple pie dropped")
oil = [it(t, "Reuters", 2, 0) for t in ("Brent surges", "OPEC cuts output", "WTI plunges", "Crude inventories jump")]
direct = [it("XOM " + event, "Reuters", 2, 2) for event in
          ("results", "buyback", "resigns", "exploration", "LNG", "pipeline", "CEO", "drilling", "strike", "acquisition")]
for mode in ("top", "monitor"):
    check(not news.rank(xom, oil, mode=mode, now=NOW), f"{mode}: sector drivers alone cannot fill a company feed")
    mixed = news.rank(xom, oil + direct, mode=mode, now=NOW, limit=10)
    check(len(mixed) == 10 and sum(r["tag"] == "oil" for r in mixed) <= 2, f"{mode}: at most two oil drivers in ten lines")

# Yahoo syndication does not change a publisher's tier.
mills = ["TIKR", "Simply Wall St.", "Insider Monkey", "TipRanks", "Stocktwits", "Blockspace", "24/7 Wall St.", "TheStreet", "Zacks", "Motley Fool"]
check(all(news._publisher_tier(p) == 4 for p in mills), "all observed content mills are tier 4")
check(all(news._publisher_tier("", u) == 1 for u in ("https://sec.gov/a", "https://www.ECB.europa.eu:443/a", "https://imf.org")),
      "official host or subdomain")
check(all(news._publisher_tier("", u) == 3 for u in ("https://badimf.org", "https://sec.gov.example.org", "https://imf.org@evil.test",
      "https://example.org/a.gov?next=imf.org", "https://[bad")), "a substring or malformed URL cannot confer official status")
check(all(news._publisher_tier("", u) == 3 for u in ("https://gov", "ftp://sec.gov", "//imf.org", "file://ecb.europa.eu")),
      "official attribution requires an HTTP(S) host and a domain below .gov")
with patch.dict("sys.modules", {"yfinance": None}), patch.object(news, "fetch", return_value=news.parse_feed(rss)):
    via_rss = news._yahoo_ticker("EXAMPLE")
check([(i["publisher"], i["tier"]) for i in via_rss] == [("Reuters", 2), ("Yahoo Finance · publisher unavailable", 3)],
      "Yahoo RSS source retained, missing publisher disclosed")
ticker = Mock()
ticker.return_value = Mock(spec=["news"])
with patch.dict("sys.modules", {"yfinance": Mock(Ticker=ticker)}):
    ticker.return_value.news = [{"content": {"title": "AAPL stock earnings " + str(i), "provider": {"displayName": p},
                                "pubDate": NOW.isoformat(), "canonicalUrl": {"url": "https://example.org/story"}}}
                                for i, p in enumerate(["Reuters"] + mills)]
    via_yf = news._yahoo_ticker("AAPL")
check(len(via_yf) == 11 and via_yf[0]["publisher"] == "Reuters" and via_yf[0]["tier"] == 2 and via_yf[0]["date"] == NOW,
      "ticker feed recovers provider, tier and date")
relay = [dict(it(i["title"], "Yahoo Finance", 3, 1), publisher_url="https://finance.yahoo.com") for i in via_yf]
with patch.object(apple, "primary", return_value=[]), patch.object(news, "_yahoo_ticker", return_value=via_yf), patch.object(news, "fetch", return_value=relay):
    combined, _ = news.collect(apple, [])
check(all(r["tier"] == 4 for r in combined if r["title"] == via_yf[1]["title"]), "recovered tier follows a Yahoo reprint through Google")
check(news._publisher_tier("", "https://www.tikr.com/news/story") == 4, "an unattributed mill cannot hide behind its URL")
check(not news.rank(apple, [it(t, "Yahoo Finance", 3, 2) for t in ("Apple Inc. (AAPL) Options Chain - Yahoo Finance",
                      "AAPL270219C00014000 Interactive Stock Chart | AAPL Feb 2027 14.000 call Stock")], now=NOW),
      "an option quote page cannot count towards the direct story threshold")
check(news.rank(news.equity_subject("ON"), [it("ON files Form 8-K: results", "SEC", 1, 1, "sec_8k")], now=NOW),
      "a verified issuer filing survives the ambiguous symbol filter")
for mode in ("top", "monitor"):
    for topic in (mkt, apple):
        clean = news.rank(topic, via_yf, mode=mode, now=NOW)
        check(len(clean) == 1 and clean[0]["source"] == "Reuters", f"{mode} {topic.key}: mills excluded before clustering")
client = Mock()
client.get_news.return_value = ticker.return_value.news
with patch.dict("sys.modules", {"yfinance": Mock(Ticker=Mock(return_value=client))}), patch.object(news, "fetch", return_value=[]):
    history = news._yahoo_ticker("HISTORY")
    check(client.get_news.call_args == ((), {"count": 30}) and history == via_yf, "request 30 stories for older reprints")
    client.get_news.side_effect = RuntimeError("provider down")
    for _ in range(2):
        news._yahoo_ticker("BACKOFF")
    check(client.get_news.call_count == 2, "negative cache suppresses repeated provider failures")

with patch.object(news._yahoo_pool, "submit") as submit, patch.object(news, "fetch", return_value=[]) as fallback:
    submit.return_value.result.side_effect = TimeoutError
    news._yahoo_ticker("TIMEOUT")
    news._yahoo_ticker("TIMEOUT")
    check(0 < submit.return_value.result.call_args.kwargs["timeout"] <= 3 and submit.call_count == 1 and fallback.call_count == 2,
          "bounded wait with RSS fallback and timeout backoff")

for symbol, issuer in (("SLOW", "_sec_8k"), ("SLOW.TO", "_tmx_releases")):
    release = threading.Event()
    filing = it("Issuer release", "Issuer", 1, 1, issuer)
    with patch.object(news, issuer, return_value=[filing]), patch.object(composite, "time_left", return_value=0.15), \
            patch.object(news, "fetch", return_value=[]), patch.object(news, "_yahoo_ticker", side_effect=lambda sym: release.wait(2) and []):
        try:
            collected, used = news.collect(news.equity_subject(symbol), [])
            check(collected == [filing] and issuer in used, f"{issuer} survives a stalled ticker feed")
        finally:
            release.set()

eur = news.resolve("eurusd")
er = news.rank(eur, [it("The dollar and the euro fell slightly in Armenia", "NEWS.am", 3, 1, "gnews"), it("EUR/USD slides to 1.09", "FXStreet", 2, 1, "fxstreet"),
                     it("Euro weakens against the dollar after ECB comments", "Bloomberg", 2, 2)], hours=48, now=NOW)
check(sorted(r["title"] for r in er) == ["EUR/USD slides to 1.09", "Euro weakens against the dollar after ECB comments"],
      "EUR/USD: an ambiguous 'euro' hit counts only from a wire or press source")

# ---- equity window counts surviving direct stories before the display limit, with no weekend extension
def window(ages, expected, hours="", limit=10):
    corpus = [it("XOM " + title, "Reuters", 2, age) for age, title in zip(ages, ("LNG expansion", "pipeline", "results", "drilling", "strike"))]
    corpus += oil + [it("XOM guidance", "TIKR", 4, 0), it("XOM LNG expansion", "CNBC", 2, 1)]
    with patch.object(news, "collect", return_value=(corpus, {"gnews"})) as collect, patch.object(news, "_window", side_effect=lambda h: h + 48), \
            patch.object(news, "rank", wraps=news.rank) as ranked, patch.object(news.dt, "datetime", wraps=dt.datetime) as clock:
        clock.now.return_value = NOW
        result = news.news(symbol="XOM", hours=hours, limit=limit)
    check(collect.call_count == 1 and len(xom.queries) == 1 and "when:7d" in xom.queries[0][0], "one seven-day collection")
    check([c.kwargs["hours"] for c in ranked.call_args_list] == expected, f"windows {expected}, explicit hours={hours}")
    return result["results"]


check(len(window([1, 4, 47, 60], [48], limit=1)) == 1, "small display limit does not trigger expansion")
window([1, 4, 60, 120], [48, 96])
week = window([1, 4, 120, 169], [48, 96, 168])
check({r["title"] for r in week if not r["tag"]} == {"XOM LNG expansion", "XOM pipeline", "XOM results"}, "week cutoff and distinct direct stories")
check([r["title"] for r in window([1, 25, 60], [24], "24") if not r["tag"]] == ["XOM LNG expansion"], "explicit hours are exact")
with patch.object(news, "collect", return_value=([it("XOM results", "SEC", 1, 25)], {"sec_8k"})), \
        patch.object(news.dt, "datetime", wraps=dt.datetime) as clock:
    clock.now.return_value = NOW
    check(not news.news(subject="symbol", symbol="XOM", mode="monitor", feeds="official", hours="24")["results"],
          "official monitor cannot widen an explicit company window")

# A throttled search degrades once and leaves independent issuer items available.
with patch.object(news, "_get", side_effect=composite.CompositeError("HTTP 429", transient=True)) as get, \
        patch.object(apple, "primary", return_value=[it("AAPL files 8-K", "SEC", 1, 1, "sec_8k")]), \
        patch.object(news, "_yahoo_ticker", return_value=[]), patch.object(composite, "note_partial") as partial:
    for _ in range(2):
        stories, used = news.collect(apple, [])
        check(used == {"sec_8k"} and len(stories) == 1, "issuer survives Google throttling")
    check(get.call_count == 1 and partial.call_count == 2, "Google 429 backoff and partial coverage")

# ---- the view: empty beats filler; sources named
news.collect = lambda subj, feed_ids, queries=True: ([], set())
news._window = lambda h: h
out = news.news(subject="gold")
check(out["results"] == [] and out["empty"] == "No material news on Gold in the last 48 h." and out["order"] == "rank", "empty answer says so")
check(out["sources"] and out["sources"][0]["name"] == "Terminal news", "an empty answer still carries sources")
check(news.news(mode="monitor")["order"] == "time", "monitor order flag")
seen = []
news.resolve = lambda subject="", symbol="", country="": seen.append(symbol) or news.market_subject()
news.news(subject="symbol", symbol="BBD.B", listing="TO"); news.news(subject="symbol", symbol="RY", listing="TO"); news.news(subject="symbol", symbol="SU.TO", listing="TO")
check(seen == ["BBD-B.TO", "RY.TO", "SU.TO"], "TMX tickers get the Yahoo listing suffix once")
check(news._sources({"fed", "gnews", "sec_8k"}, apple)[0]["name"] == "Federal Reserve", "official feed listed first")
check(news._sources({"fed", "bloomberg"}, apple, [{"feed": "bloomberg"}])[0]["name"] == "Bloomberg", "the feed that supplied the lines shown comes first")
q = news.rank(mkt, [it("Stocks slide as yields jump", "CNBC", 2, 0), it("Is the stock market rally over?", "CNBC", 2, 0)], hours=48, now=NOW)
check([r["title"] for r in q][0] == "Stocks slide as yields jump" and q[0]["score"] - q[1]["score"] > 1.4, "a question headline ranks below a news headline")

# ---- _sec_8k / _tmx_releases do not poison C._cache on transient failure, but do cache permanent errors
_saved_api = composite.api
_sec_calls = [0]
_tmx_calls = [0]
try:
    def _flaky_sec(*a, **kw):
        _sec_calls[0] += 1
        if _sec_calls[0] == 1:
            raise composite.CompositeError("SEC down", transient=True)
        return [{"items": "2.02", "filing_date": "2026-11-18", "filing_detail_url": "https://sec/1"}]
    composite.api = _flaky_sec
    composite._cache.pop(("news_8k", "TESTSEC"), None)
    check(news._sec_8k("TESTSEC") == [], "_sec_8k returns [] on transient failure")
    check(news._sec_8k("TESTSEC") == [] and _sec_calls[0] == 1, "within the 10 s negative-cache window the source is not asked again")
    with composite._guard:                                  # the window lapses (10 s later)
        composite._neg.clear()
    check(len(news._sec_8k("TESTSEC")) == 1, "_sec_8k retries on next call instead of caching [] after transient error")

    def _perm_sec(*a, **kw):
        _sec_calls[0] += 1
        raise composite.CompositeError("HTTP 404 from SEC", transient=False)
    composite.api = _perm_sec
    composite._cache.pop(("news_8k", "NONUSPERM"), None)
    check(news._sec_8k("NONUSPERM") == [] and news._sec_8k("NONUSPERM") == [] and _sec_calls[0] == 3,
          "_sec_8k caches [] for 900s on permanent non-transient error")

    def _flaky_tmx(*a, **kw):
        _tmx_calls[0] += 1
        if _tmx_calls[0] == 1:
            raise composite.CompositeError("TMX down", transient=True)
        return [{"title": "TMX News", "url": "https://tmx/1", "date": "2026-11-18T12:00:00Z", "source": "CNW"}]
    composite.api = _flaky_tmx
    composite._cache.pop(("news_tmx", "TESTTMX"), None)
    check(news._tmx_releases("TESTTMX") == [], "_tmx_releases returns [] on transient failure")
    check(news._tmx_releases("TESTTMX") == [] and _tmx_calls[0] == 1, "within the 10 s negative-cache window TMX is not asked again")
    with composite._guard:                                  # the window lapses (10 s later)
        composite._neg.clear()
    check(len(news._tmx_releases("TESTTMX")) == 1, "_tmx_releases retries on next call after transient error")

    def _perm_tmx(*a, **kw):
        _tmx_calls[0] += 1
        raise composite.CompositeError("HTTP 404 from TMX", transient=False)
    composite.api = _perm_tmx
    composite._cache.pop(("news_tmx", "TMXPERM"), None)
    check(news._tmx_releases("TMXPERM") == [] and news._tmx_releases("TMXPERM") == [] and _tmx_calls[0] == 3,
          "_tmx_releases caches [] for 900s on permanent non-transient error")
finally:
    composite.api = _saved_api
    composite._cache.pop(("news_8k", "TESTSEC"), None)
    composite._cache.pop(("news_8k", "NONUSPERM"), None)
    composite._cache.pop(("news_tmx", "TESTTMX"), None)
    composite._cache.pop(("news_tmx", "TMXPERM"), None)

# ---- wiring
check("news" in composite.ROUTES and composite.static_sources("news"), "route and static sources")
_ws = xwidgets.widgets()
w = [x for x in (_ws.values() if isinstance(_ws, dict) else _ws) if x["widgetId"] == "x_news"]
check(len(w) == 1 and w[0]["type"] == "newsfeed" and w[0]["data"]["dataKey"] == "results", "x_news widget: newsfeed reading results")
_md = {x["widgetId"]: x["data"]["dataKey"] for x in (_ws.values() if isinstance(_ws, dict) else _ws) if x["type"] == "markdown"}
check(_md == {"x_snapshot": "content", "x_earnings": "content", "x_data_status": "content", "x_bond_pricer": "content", "x_mbs_pricer": "content"},
      "every markdown view declares dataKey 'content' (where its envelope holds the text; issue #5)")
done("test_news")
