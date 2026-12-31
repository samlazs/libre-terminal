"""terminal/news.py: feed parsing, subject matching, materiality, clustering, ranking, empty answers (offline)."""

import datetime as dt
import math
import threading
from unittest.mock import Mock, patch

from _common import check, done

import composite
import keydev
import news
import news_rank
import xwidgets
from composite.equity import sec_events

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
direct = [it("Exxon " + event, "Reuters", 2, 2) for event in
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
_retired = "TM · Notice Concerning Retirement of Treasury Shares · Form 6-K"
check(len(news.rank(news.equity_subject("TM"), [it(_retired, "SEC", 1, 1, "sec_8k")], now=NOW)) == 1 and not news.rank(news.equity_subject("TM"), [it("TM: should you buy now?", "SEC", 1, 1)], now=NOW),
      "a company's filing is never dropped as an opinion")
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
    corpus = [it("Exxon " + title, "Reuters", 2, age) for age, title in zip(ages, ("LNG expansion", "pipeline", "results", "drilling", "strike"))]
    corpus += oil + [it("Exxon guidance", "TIKR", 4, 0), it("Exxon LNG expansion", "CNBC", 2, 1)]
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
check({r["title"] for r in week if not r["tag"]} == {"Exxon LNG expansion", "Exxon pipeline", "Exxon results"}, "week cutoff and distinct direct stories")
check([r["title"] for r in window([1, 25, 60], [24], "24") if not r["tag"]] == ["Exxon LNG expansion"], "explicit hours are exact")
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

# ---- headlines of SEC filings: 8-K items by name and code, a foreign company's 6-K in its own words
for row, want in (({"items": "1.01,2.03,9.01"}, "CORZ · Material agreement and new debt · 8-K Items 1.01, 2.03"),
                  ({"items": "1.01,2.03,7.01,9.01"}, "CORZ · Material agreement and new debt · 8-K Items 1.01, 2.03, 7.01"),
                  ({"items": "7.01,9.01"}, "CORZ · Regulation FD disclosure · 8-K Item 7.01"), ({"items": "2.02,5.02,8.01", "report_type": "8-K/A"},
                   "CORZ · Results of operations (earnings release), officers or directors changed and other events · 8-K/A Items 2.02, 5.02, 8.01"),
                  ({"items": "1.05"}, "CORZ · Cybersecurity incident · 8-K Item 1.05"), ({"items": "6.06"}, "CORZ · Item 6.06 · 8-K Item 6.06"), ({"items": "9.01"}, "CORZ · Current report · 8-K")):
    check(news.filing_title("CORZ", row) == want, f"{row}: {news.filing_title('CORZ', row)}")
for _desc in ("6-K", "FORM 6-K", "REPORT OF FOREIGN PRIVATE ISSUER", "BATCH FILING", "RDY0965_6K", "MATERIAL FACT", "REPORT", "PRIMARY DOCUMENT", "IRSA1QFY27", None):
    check(keydev.described_6k({"primary_doc_description": _desc}) is None, f"a description that says nothing: {_desc}")
check(news.materiality(news.filing_title("X", {"items": "3.02"}))[1] == [], "an unregistered share issue is not taken for results")
check("results" in news.materiality(news.filing_title("CORZ", {"items": "2.02"}))[1] and news_rank.classify(news.filing_title("CORZ", {"items": "1.01"}), [], "sec_8k", False)[0] == "Filing", "an earnings 8-K still ranks as results")


def six_k(*body):
    front = ("FORM 6-K", "Commission File Number: 1-1", "Example Company Limited", "(Address of principal executive offices)", "Indicate by check mark whether the registrant files annual reports.", "Form 20-F x Form 40-F o")
    return ("<html><body>" + "".join(f"<p>{x}</p>" for x in front + body) + "</body></html>").encode()


SIGNED = ("SIGNATURES", "Pursuant to the requirements of the Securities Exchange Act of 1934, signed.", "Example Company Limited", "By:", "/s/ A. Person", "A. Person", "Senior Vice President and Chief Financial Officer")
for body, want in ((("EXHIBITS", "Exhibit 99.1 – Interim Report for Fiscal Year 2027") + SIGNED, "Interim Report for Fiscal Year 2027"),
                   (("Exhibits", "99.1 “Example reports €11.7 billion total net sales” dated October 14, 2026") + SIGNED, "Example reports €11.7 billion total net sales"),
                   (("EXHIBITS", "Exhibit No.", "Exhibit", "99.1", "Quarterly Statement dated October 21, 2026") + SIGNED, "Quarterly Statement dated October 21, 2026"),
                   (("99.1Stock Exchange announcement dated 9 December 2026 entitled ‘Example invests $2.9 billion’",) + SIGNED, "Example invests $2.9 billion"),
                   (("Material Contained in this Report:", "English translation of a press release dated December 8, 2026 with respect to the Notice Concerning Results of Tender Offer") + SIGNED, "Notice Concerning Results of Tender Offer"),
                   (SIGNED + ("Example Announces Plan to Build an Advanced Semiconductor", "Fab in Texas", "Hsinchu, Dec. 17, 2026 – Example today announced its plan."), "Example Announces Plan to Build an Advanced Semiconductor Fab in Texas"),
                   (("Announcement of Example, December 21, 2026 regarding “Share buybacks in", "Example during week 51”") + SIGNED, "Share buybacks in Example during week 51"),
                   (("DEPARTURE AND APPOINTMENT OF VICE PRESIDENT OF FINANCE", "On December 9, 2026, the Company announced it.") + SIGNED, "DEPARTURE AND APPOINTMENT OF VICE PRESIDENT OF FINANCE"),
                   (("INDEX TO EXHIBITS", "1. Example to acquire Another Pharmaceuticals") + SIGNED, "Example to acquire Another Pharmaceuticals"),
                   (("99.5% of the votes were cast",) + SIGNED, "99.5% of the votes were cast"),
                   # what a review of 387 filings of October to December 2026 got wrong: job titles, addresses, boilerplate, half a title
                   (("SIGNATURES", "Date: December 16, 2026", "By:", "/s/ A. Person", "Name: A. Person", "Title: Company Secretary", "Group Head – Secretarial & Group Oversight", "EXHIBIT INDEX", "Exhibit No. 99", "Description", "Disclosure"), "Disclosure"),
                   (("SIGNATURES", "By:", "/s/ JOSE FELIX PERSON MENDOZA", "Name:", "Jose Felix Person Mendoza", "Title:", "Stock Market Representative", "2"), None),
                   (("Example International AG", "https://www.example.com", "https://x.com/examplenews", "PRESS RELEASE", "Example provides update on Phase III study", "Ad hoc announcement pursuant to Art. 53 LR") + SIGNED, "Example provides update on Phase III study"),
                   (("Exhibit 99.1", "Press release issued by Example N.V. dated December 17, 2026.") + SIGNED, "Press release issued by Example N.V. dated December 17, 2026"),
                   (("99.1", "Press release of the Company, dated December 9, 2026, “Example Software Announces Offering”") + SIGNED, "Example Software Announces Offering"),
                   (("99.1", "Press release of Example Inc., announcing Normal Course Issuer Bid, dated December 3, 2026") + SIGNED, "Normal Course Issuer Bid"),
                   (("On December 8, 2026, Example S.A. issued a press release announcing its receipt of the Nasdaq Notification Letter. A copy is attached.", "99.1", "Press Release dated December 8, 2026") + SIGNED, "Its receipt of the Nasdaq Notification Letter"),
                   (("This report includes materials as exhibits that have been made available by Example p.l.c.", "Exhibit", "Description", "Exhibit 1", "Press Release entitled “Example p.l.c. (the “Company”) - Voting Rights”") + SIGNED, "Example p.l.c. - Voting Rights"),
                   (("Attached hereto as Exhibit 1 and incorporated herein by reference is the press release.",) + SIGNED + ("EXHIBIT INDEX", "Exhibit No.", "Description", "1", "Press Release dated", "December 17, 2026"), "Press Release dated December 17, 2026"),
                   (("NOT FOR RELEASE, PUBLICATION OR DISTRIBUTION, IN WHOLE OR IN PART, IN ANY JURISDICTION", "Example Bank, in compliance with the law, hereby communicates the following:", "OTHER RELEVANT INFORMATION", "Example Bank has bought back 75% of its shares.") + SIGNED, "Example Bank has bought back 75% of its shares"),
                   (("Table of Contents", "QUARTERLY BUSINESS REPORT", "(From January 1, 2026 to September 30, 2026)") + SIGNED, "QUARTERLY BUSINESS REPORT"),
                   (("TELE EXAMPLE S.A.", "Publicly Held Company", "Corporate Taxpayer’s ID (CNPJ) 02.558.157/0001-62", "NOTICE TO SHAREHOLDERS", "DATE OF PAYMENT OF INTEREST ON CAPITAL") + SIGNED, "DATE OF PAYMENT OF INTEREST ON CAPITAL"),
                   (("BUENOS AIRES, December 9, 2026", "Issuer Companies Sub-Department", "25 de Mayo 175 City of Example", "Dear Sirs:", "I am writing to you in my capacity as Head of Market Relations of the Company.") + SIGNED, None),
                   (("Example Company", "Example is submitting this current report on Form 6-K to announce an impairment in relation to its", "investment in a new terminal.", "99.1", "Press release dated December 16, 2026") + SIGNED, "An impairment in relation to its investment in a new terminal"),
                   (("1077 WV Amsterdam – The Netherlands", "Example Company Limited", "Securities registered pursuant to Section 12(b) of the Act: None", "Description of Document", "Example's Third Quarter Results 2026") + SIGNED, "Example's Third Quarter Results 2026"),
                   (("Notice of Failure to Satisfy Continued Listing Rules", "On September 23, 2026 the Company issued a press release announcing that it had received the notice. A copy is attached.", "99.1", "Press release dated September 23, 2026") + SIGNED, "Notice of Failure to Satisfy Continued Listing Rules"),
                   (SIGNED + ("Statement Regarding the Unauthorized Access of Employee Data", "Example has found that some of our current and former employee data was made available on an external website without authorization, and " + "has " * 20), "Statement Regarding the Unauthorized Access of Employee Data"),
                   (("Announcement of Completion of Merger with Acme", "Mexico City, October 20, 2026 — Example announced today the completion.") + SIGNED, "Announcement of Completion of Merger with Acme"),
                   (("On December 14, 2026, Example issued a press release entitled “Example’ LayerBio Doses First Patient in Trial”.", "99.1", "Press Release dated December 14, 2026") + SIGNED, "Example’ LayerBio Doses First Patient in Trial"),
                   (("Example reports a 4.0% increase", "in August 2026 passenger traffic", "Mexico City, September 4, 2026—Example reports.") + SIGNED, "Example reports a 4.0% increase in August 2026 passenger traffic"),
                   (("EXHIBIT INDEX", "99.1", "Press Release", "Entry into a Material Definitive Agreement") + SIGNED, "Entry into a Material Definitive Agreement"),
                   (("EXHIBIT INDEX", "99.1", "Press Release Dated November 16, 2026", "Example Resources Limited Enters into Agreement to Acquire Another Energy Ltd.") + SIGNED, "Example Resources Limited Enters into Agreement to Acquire Another Energy Ltd"),
                   (("Example Group N.V. (“Example”) is providing the following update:", "On October 1, 2026, the Executive Chairperson resigned from the board.") + SIGNED, "On October 1, 2026, the Executive Chairperson resigned from the board"),
                   (("99.1", "Press Release dated October 1, 2026", "See the Exhibit Index hereto.") + SIGNED, "Press Release dated October 1, 2026"),
                   (("Entry into a Material Definitive Agreement", "EXHIBIT INDEX", "99.1", "Press Release") + SIGNED, "Entry into a Material Definitive Agreement"),
                   (SIGNED, None)):
    check(keydev.headline_6k(six_k(*body)) == want, f"6-K {want}: {keydev.headline_6k(six_k(*body))}")
_long = " The offering was made under the shelf registration statement of the company and closed on the next day, subject to customary conditions, with proceeds for general purposes."
for body, want, why in ((("Registered Direct Offering", "Securities Purchase Agreement", "On December 15, 2026, Sub Corp, a British Virgin Islands business company (“Sub”), which is a majority-owned subsidiary of Example, sold shares." + _long) + SIGNED,
                         "Registered Direct Offering", "a short title over a paragraph"),
                        (("Safe Harbor Statement", "On December 15, 2026, Example Company Limited (the “Company”) (NYSE: EXM; BMV: EXAMPLE in the Mexican Stock Exchange) repurchased 30,000 shares. The price was $10." + _long) + SIGNED,
                         "Example Company Limited repurchased 30,000 shares", "what happened, without the date, the terms and the listings"),
                        (("On December 15, 2026, Example Holdings Ltd., through its wholly-owned subsidiaries Example One Shipping Limited, Example Two Shipping Limited, Example Three Shipping Limited and Example Four Shipping Limited, entered into a loan.",) + SIGNED,
                         None, "a sentence too long to reach what happened"),
                        (("On December 15, 2026, Example Holdings Ltd. announced that certain of its wholly owned subsidiaries, Example One Shipping Limited, Example Two Shipping Limited, Example Three Shipping Limited and Example Four Shipping Limited, entered into a loan.",) + SIGNED,
                         None, "'announced that' is not what happened"),
                        (("Example suspends trading on all markets (except Nasdaq)",) + SIGNED, "Example suspends trading on all markets (except Nasdaq)", "only a listing or a defined term is left out"),
                        (("As previously announced, on November 18, 2026, the board received a proposal from its chairman to buy all shares of the company that the chairman does not own, for cash, at a premium.",
                          "The Special Committee has elected a chair. The Special Committee has also retained a law firm as its legal counsel and expects to retain a financial advisor before the end of the month.") + SIGNED, None, "never a sentence from the middle"),
                        (("Three-month period ended September 30,", "2026", "Net operating revenue", "10,599", "Cost of goods sold and services rendered", "(7,940)") + SIGNED, None, "a line of a table"),
                        (("Consolidated results 3 rd November 11, 2026 Quarter 2026 ³ ³ 1 2 Earnings presentation",) + SIGNED, None, "the text of a slide"),
                        (("Exhibit No.", "Description", "99.1", "Press Release dated December 16, 2026", "Group Head – Secretarial & Group Oversight"), "Press Release dated December 16, 2026", "a job title is no title")):
    check(keydev.headline_6k(six_k(*body)) == want, f"6-K, {why}: {keydev.headline_6k(six_k(*body))}")
for desc, want in (("CHIEF FINANCIAL OFFICER", None), ("Example Holdings plc", None), ("HEAD OF SHAREHOLDER RELATIONS", None), ("DIRECTOR OF FINANCIAL REPORTING", None), ("Example Holding AB", None), ("Example Oyj", None), ("Acquisition of Example AB", "Acquisition of Example AB"), ("GROUP CFO SUCCESSION", "GROUP CFO SUCCESSION"), ("HOLDING(S) IN COMPANY", "HOLDING(S) IN COMPANY"), ("DIRECTOR/PDMR SHAREHOLDING", "DIRECTOR/PDMR SHAREHOLDING"), ("Appointment of Chief Financial Officer", "Appointment of Chief Financial Officer")):
    check(keydev.described_6k({"primary_doc_description": desc}) == want, f"a description {desc}: {keydev.described_6k({'primary_doc_description': desc})}")
check(keydev.headline_6k(b"<html><body>Site maintenance: we will be back soon</body></html>") is None, "a page that is no 6-K names nothing")
check(len(keydev.headline_6k(six_k("Example announces " + "very " * 60 + "much"))) <= 160, "a long title is cut at a word")

_doc = "https://www.sec.gov/Archives/edgar/data/1046179/00010461792600087%d/a.htm"
_ago = lambda days: (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731
_six = [{"report_type": "6-K", "items": "2.02", "accession_number": f"0001046179-26-00087{i}", "report_url": _doc % i, "primary_doc_description": d, "accepted_date": _ago(a), "filing_detail_url": "https://sec/i"}
        for i, (a, d) in enumerate([(1, "6-K"), (2, "FORM 6-K"), (3, "UPDATE ON THE PROGRAMME"), (30, "6-K"), (31, "NOTICE CONCERNING RETIREMENT OF TREASURY SHARES")])]
_read = []


def _get_doc(url, parse="text"):
    _read.append(url)
    if url == _doc % 1:
        raise composite.CompositeError("SEC down", kind="upstream")
    return six_k(*SIGNED) if url == _doc % 2 else six_k("99.1 Example announces a new fab", *SIGNED)


for _ in range(2):
    with patch.object(sec_events, "_get", side_effect=_get_doc):
        composite._neg.clear()
        _token = composite._PARTIAL_NOTES.set(_parts := [])
        try:
            lines = news.filing_items("TSM", _six)
        finally:
            composite._PARTIAL_NOTES.reset(_token)
    check([x["title"] for x in lines] == ["TSM · Example announces a new fab · Form 6-K", "TSM · Report of a foreign company · Form 6-K", "TSM · UPDATE ON THE PROGRAMME · Form 6-K", "TSM · Report of a foreign company · Form 6-K",
                                            "TSM · NOTICE CONCERNING RETIREMENT OF TREASURY SHARES · Form 6-K"],
          f"6-K lines: own words, a failed read, EDGAR's description, an old one left unread; never an 8-K item ({[x['title'] for x in lines]})")
    check(_parts == ["the text of a Form 6-K"] and lines[0]["publisher"] == "SEC EDGAR (6-K)" and lines[0]["tier"] == 1, "the failed read is said")
check(_read.count(_doc % 0) == 1 and _read.count(_doc % 1) == 2 and not {_doc % 2, _doc % 3, _doc % 4} & set(_read), f"each document read once, one that failed again ({_read})")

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
check(_md == {"x_snapshot": "content", "x_ownership": "content", "x_earnings": "content", "x_data_status": "content", "x_bond_pricer": "content", "x_mbs_pricer": "content",
              "x_congress_bill": "content", "x_congress_vote": "content", "x_spending_recipient": "content", "x_spending_award": "content"},
      "every markdown view declares dataKey 'content' (where its envelope holds the text; issue #5)")
for desc in ("Ericsson to acquire Foo Bar AB", "Ericsson completes sale of Foo AB", "Equinor to acquire Foo ASA", "Grifols acquired Biotest AG", "Ericsson divests Iconectiv LLC", "Embraer delivers first E2 to KLM N.V"):
    check(keydev.described_6k({"primary_doc_description": desc}) == desc, f"a deal with a company named last is news: {keydev.described_6k({'primary_doc_description': desc})}")
for desc in ("Embraer Wins Order from SkyWest Inc", "Grifols Buys Biotest AG", "Infosys Signs Deal with Foo Limited", "GRIFOLS BUYS BIOTEST AG"):
    check(keydev.described_6k({"primary_doc_description": desc}) == desc, f"the same in title case or capitals: {keydev.described_6k({'primary_doc_description': desc})}")
for desc in ("National Signs Company Limited", "Best Buys Holdings Inc", "National Signs Group Limited", "WINS FINANCE HOLDINGS INC"):
    check(keydev.described_6k({"primary_doc_description": desc}) is None, f"a company name that holds such a word is still a name: {desc}")
for listed in ("(BVC: ECOPETROL; NYSE: EC)", "(BSE: 507685, NYSE: WIT)", "(SEHK: 9688; Nasdaq: ZLAB)", "(NYSE: VIST)"):
    check(keydev._DEFINED.sub("", f"Acme S.A. {listed} announces a deal") == "Acme S.A. announces a deal", f"a listing on two exchanges is left out: {listed}")
check(keydev._DEFINED.sub("", "All markets (except Nasdaq) open") == "All markets (except Nasdaq) open", "words about an exchange stay")

# ---- undated standing feed items (e.g. SNB Web-TV stamped with channel dcterms:created) never fake current timestamps
_snb_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/">
<channel>
  <title>SNB</title>
  <dc:date>2026-12-24T23:20:02Z</dc:date>
  <dcterms:created>2026-12-24T23:20:02Z</dcterms:created>
  <item><title>2026-12-22 - Press release - Balance of payments</title><link>https://www.snb.ch/a</link><dc:date>2026-12-22T08:00:00Z</dc:date></item>
  <item><title>2026-12-25 - Web-TV - Web TV: SNB events</title><link>https://www.snb.ch/webtv</link><dc:date>2026-12-24T23:20:02Z</dc:date></item>
</channel></rss>"""
_snb_parsed = news.parse_feed(_snb_xml)
check(len(_snb_parsed) == 2 and _snb_parsed[0]["date"] is not None and _snb_parsed[1]["date"] is None,
      "SNB standing item stamped with channel dcterms:created is treated as undated")
_bea_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0"><channel>
  <title>BEA</title><pubDate>Wed, 23 Dec 2026 08:30:00 EST</pubDate><lastBuildDate>Wed, 23 Dec 2026 08:30:00 EST</lastBuildDate>
  <item><title>Personal Income and Outlays</title><link>https://apps.bea.gov/a</link><pubDate>Wed, 23 Dec 2026 08:30:00 EST</pubDate></item>
</channel></rss>"""
check(news.parse_feed(_bea_xml)[0]["date"] is not None, "BEA first item matching channel lastBuildDate stays dated")

# ---- regional monitor keeps regional business stories without English-only market-keyword filtering
with patch.object(news, "collect", return_value=([it("Handelsblatt: Mittelstand investiert mehr im Inland", "Handelsblatt", 2, 10, "handelsblatt")], {"handelsblatt"})), \
        patch.object(news.dt, "datetime", wraps=dt.datetime) as _clock:
    _clock.now.return_value = NOW
    _ea = news.news(subject="market", mode="monitor", feeds="ea")
check(len(_ea["results"]) == 1, "regional monitor keeps regional business items")

done("test_news")
