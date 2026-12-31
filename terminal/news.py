"""News for the terminal: subject-aware headlines from official, wire and regional feeds (all keyless).

Design (HANDOFF "News / situation room"; feeds probed 2026-11-19, reasons and rejected candidates recorded there):
- Sources come in tiers: 1 = primary (central banks, statistics offices, regulators, EIA, the issuer's own SEC 8-K or
  TMX release), 2 = wires and financial press, 3 = aggregators (Google News search, Yahoo ticker feed). A paywalled
  outlet is a headline and a link only; no article body is fetched.
- A subject is more than a keyword: the entity (company names and short names, ticker, country, currency,
  commodity) and its drivers (oil for an oil company, central banks for FX...). A driver hit is labelled ("Fed", "oil")
  and counts only when the headline is material and comes from a tier 1 or 2 source.
- Matching is on word boundaries; an ambiguous name ("Apple", "euro", "gold") counts only next to its ticker or a
  context word. Listicles and buy/sell opinion pieces are dropped for a subject, demoted in the market view.
- Ranking: materiality (results, guidance, M&A, ratings, rate decisions, data releases, sanctions, outages,
  supply disruptions), source tier, recency, and the number of feeds carrying the same story (duplicates are
  clustered into one line with a source count).
- Empty beats filler: nothing relevant in the window is said as such, never padded with unrelated headlines.
Views: mode "top" (ranked; Markets Summary, subject cards) and "monitor" (newest first; the situation room).
"""

import concurrent.futures as _cf
import datetime as dt
import email.utils
import functools
import html
import logging
import math
import re
import sys
import threading
import time
import urllib.parse
import xml.etree.ElementTree as ET

import composite as C
import keydev
import news_companies
import news_rank
import news_standing
import news_story
from news_entities import ASKED, CASED, TRADE, Confidence, aliases_from_name, company_terms, fold, of_name
from news_topics import FEED_LANG, TOPIC_DEF, local_terms

# ------------------------------------------------------------------ feeds
# id: (label, url, tier, tags, home page)
FEEDS = {
    # tier 1: official
    "fed": ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml", 1, {"us", "cb", "official"}, "https://www.federalreserve.gov/newsevents.htm"),
    "fed_speech": ("Federal Reserve (speeches)", "https://www.federalreserve.gov/feeds/speeches.xml", 1, {"us", "cb", "official"}, "https://www.federalreserve.gov/newsevents/speeches.htm"),
    "ecb": ("ECB", "https://www.ecb.europa.eu/rss/press.html", 1, {"ea", "cb", "official"}, "https://www.ecb.europa.eu/press/html/index.en.html"),
    "ecb_stats": ("ECB (statistics)", "https://www.ecb.europa.eu/rss/statpress.html", 1, {"ea", "data", "official"}, "https://www.ecb.europa.eu/press/stats/html/index.en.html"),
    "boe": ("Bank of England", "https://www.bankofengland.co.uk/rss/news", 1, {"uk", "cb", "official"}, "https://www.bankofengland.co.uk/news"),
    "boj": ("Bank of Japan", "https://www.boj.or.jp/en/rss/whatsnew.xml", 1, {"jp", "cb", "official"}, "https://www.boj.or.jp/en/"),
    "boc": ("Bank of Canada", "https://www.bankofcanada.ca/content_type/press-releases/feed/", 1, {"ca", "cb", "official"}, "https://www.bankofcanada.ca/press/"),
    "snb": ("Swiss National Bank", "https://www.snb.ch/public/en/rss/news", 1, {"ch", "cb", "official"}, "https://www.snb.ch/en/"),
    "riksbank": ("Riksbank", "https://www.riksbank.se/en-gb/rss/press-releases/", 1, {"se", "cb", "official"}, "https://www.riksbank.se/en-gb/press-and-published/"),
    "bundesbank": ("Bundesbank", "https://www.bundesbank.de/service/rss/en/633306/feed.rss", 1, {"de", "ea", "official"}, "https://www.bundesbank.de/en"),
    "bea": ("BEA", "https://apps.bea.gov/rss/rss.xml", 1, {"us", "data", "official"}, "https://www.bea.gov/news/current-releases"),
    "census": ("Census Bureau", "https://www.census.gov/economic-indicators/indicator.xml", 1, {"us", "data", "official"}, "https://www.census.gov/economic-indicators/"),
    "ons": ("ONS", "https://www.ons.gov.uk/releasecalendar?rss", 1, {"uk", "data", "official"}, "https://www.ons.gov.uk/releasecalendar"),
    "destatis": ("Destatis", "https://www.destatis.de/SiteGlobals/Functions/RSSFeed/DE/RSSNewsfeed/Aktuell.xml", 1, {"de", "ea", "data", "official"}, "https://www.destatis.de/"),
    "eia": ("EIA", "https://www.eia.gov/rss/todayinenergy.xml", 1, {"us", "energy", "official"}, "https://www.eia.gov/todayinenergy/"),
    "eia_press": ("EIA (press)", "https://www.eia.gov/rss/press_rss.xml", 1, {"us", "energy", "official"}, "https://www.eia.gov/pressroom/releases.php"),
    "sec": ("SEC", "https://www.sec.gov/news/pressreleases.rss", 1, {"us", "reg", "official"}, "https://www.sec.gov/newsroom/press-releases"),
    "cftc": ("CFTC", "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", 1, {"us", "reg", "official"}, "https://www.cftc.gov/PressRoom/PressReleases"),
    # bank supervisors and regulators (probed 2026-11-19; FDIC and CFPB feeds refuse or are gone: see HANDOFF)
    "fed_bankreg": ("Federal Reserve (bank regulation)", "https://www.federalreserve.gov/feeds/press_bcreg.xml", 1, {"us", "bankreg", "official"}, "https://www.federalreserve.gov/supervisionreg.htm"),
    "fed_enforce": ("Federal Reserve (enforcement)", "https://www.federalreserve.gov/feeds/press_enforcement.xml", 1, {"us", "bankreg", "official"}, "https://www.federalreserve.gov/supervisionreg/enforcementactions.htm"),
    "occ": ("OCC", "https://www.occ.gov/rss/occ_news.xml", 1, {"us", "bankreg", "official"}, "https://www.occ.gov/news-events/newsroom/"),
    "fsb": ("Financial Stability Board", "https://www.fsb.org/feed/", 1, {"bankreg", "official"}, "https://www.fsb.org/press/"),
    "ecb_ssm": ("ECB Banking Supervision", "https://www.bankingsupervision.europa.eu/rss/press.html", 1, {"ea", "bankreg", "official"}, "https://www.bankingsupervision.europa.eu/press/html/index.en.html"),
    "eba": ("European Banking Authority", "https://www.eba.europa.eu/news-press/news/rss.xml", 1, {"ea", "bankreg", "official"}, "https://www.eba.europa.eu/publications-and-media/press-releases"),
    # tier 2: wires and financial press (headline + link)
    "bloomberg": ("Bloomberg", "https://feeds.bloomberg.com/markets/news.rss", 2, {"wire", "markets"}, "https://www.bloomberg.com/markets"),
    "bloomberg_econ": ("Bloomberg", "https://feeds.bloomberg.com/economics/news.rss", 2, {"wire", "macro"}, "https://www.bloomberg.com/economics"),
    "ft_markets": ("Financial Times", "https://www.ft.com/markets?format=rss", 2, {"wire", "markets"}, "https://www.ft.com/markets"),
    "ft": ("Financial Times", "https://www.ft.com/?format=rss", 2, {"wire", "macro"}, "https://www.ft.com/"),
    "wsj_markets": ("Wall Street Journal", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", 2, {"wire", "markets"}, "https://www.wsj.com/finance"),
    "mw": ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_bulletins", 2, {"wire", "markets"}, "https://www.marketwatch.com/"),
    "cnbc": ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114", 2, {"wire", "markets"}, "https://www.cnbc.com/"),
    "cnbc_fin": ("CNBC", "https://www.cnbc.com/id/10000664/device/rss/rss.html", 2, {"wire", "macro"}, "https://www.cnbc.com/finance/"),
    "nyt": ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml", 2, {"wire", "macro"}, "https://www.nytimes.com/section/business"),
    "investinglive": ("investingLive", "https://investinglive.com/feed", 2, {"wire", "macro", "fx", "markets"}, "https://investinglive.com/"),
    "bbc": ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml", 2, {"wire", "uk"}, "https://www.bbc.co.uk/news/business"),
    "euronews": ("Euronews", "https://www.euronews.com/rss?level=vertical&name=business", 2, {"wire", "ea"}, "https://www.euronews.com/business"),
    "economist": ("The Economist", "https://www.economist.com/finance-and-economics/rss.xml", 2, {"wire", "macro"}, "https://www.economist.com/finance-and-economics"),
    # tier 2: regional press
    "globe": ("Globe and Mail", "https://www.theglobeandmail.com/arc/outboundfeeds/rss/category/business/", 2, {"ca"}, "https://www.theglobeandmail.com/business/"),
    "cbc": ("CBC", "https://www.cbc.ca/webfeed/rss/rss-business", 2, {"ca"}, "https://www.cbc.ca/news/business"),
    "handelsblatt": ("Handelsblatt", "https://www.handelsblatt.com/contentexport/feed/finanzen", 2, {"de", "ea"}, "https://www.handelsblatt.com/finanzen/"),
    "tagesschau": ("tagesschau", "https://www.tagesschau.de/wirtschaft/index~rss2.xml", 2, {"de", "ea"}, "https://www.tagesschau.de/wirtschaft"),
    "scmp": ("South China Morning Post", "https://www.scmp.com/rss/92/feed", 2, {"asia", "cn"}, "https://www.scmp.com/business"),
    "mint": ("Mint", "https://www.livemint.com/rss/markets", 2, {"asia", "in"}, "https://www.livemint.com/market"),
    # tier 2: sector press
    "oilprice": ("OilPrice.com", "https://oilprice.com/rss/main", 2, {"energy"}, "https://oilprice.com/"),
    "rigzone": ("Rigzone", "https://www.rigzone.com/news/rss/rigzone_latest.aspx", 2, {"energy"}, "https://www.rigzone.com/news/"),
    "mining": ("MINING.COM", "https://www.mining.com/feed/", 2, {"metals"}, "https://www.mining.com/"),
    "fxstreet": ("FXStreet", "https://www.fxstreet.com/rss/news", 2, {"fx", "metals"}, "https://www.fxstreet.com/news"),
    "coindesk": ("CoinDesk", "https://www.coindesk.com/arc/outboundfeeds/rss/", 2, {"crypto"}, "https://www.coindesk.com/"),
    "theblock": ("The Block", "https://www.theblock.co/rss.xml", 2, {"crypto"}, "https://www.theblock.co/"),
    "decrypt": ("Decrypt", "https://decrypt.co/feed", 2, {"crypto"}, "https://decrypt.co/"),
    # tier 2: sections of the same press (probed 2026-12-20). Read by the wires monitor and by the themes and sectors they cover
    "bloomberg_tech": ("Bloomberg", "https://feeds.bloomberg.com/technology/news.rss", 2, {"section", "tech"}, "https://www.bloomberg.com/technology"),
    "bloomberg_politics": ("Bloomberg", "https://feeds.bloomberg.com/politics/news.rss", 2, {"section", "politics"}, "https://www.bloomberg.com/politics"),
    "wsj_tech": ("Wall Street Journal", "https://feeds.content.dowjones.io/public/rss/RSSWSJD", 2, {"section", "tech"}, "https://www.wsj.com/tech"),
    "wsj_econ": ("Wall Street Journal", "https://feeds.content.dowjones.io/public/rss/socialeconomyfeed", 2, {"section", "macro"}, "https://www.wsj.com/economy"),
    "cnbc_tech": ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=19854910", 2, {"section", "tech"}, "https://www.cnbc.com/technology/"),
    "cnbc_earnings": ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=15839135", 2, {"section", "markets"}, "https://www.cnbc.com/earnings/"),
    "cnbc_econ": ("CNBC", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258", 2, {"section", "macro"}, "https://www.cnbc.com/economy/"),
    "ft_companies": ("Financial Times", "https://www.ft.com/companies?format=rss", 2, {"section", "markets"}, "https://www.ft.com/companies"),
    "ft_tech": ("Financial Times", "https://www.ft.com/technology?format=rss", 2, {"section", "tech"}, "https://www.ft.com/technology"),
    # tier 3: releases a company pays to send out (its own words, unlike an SEC filing not a duty)
    "prn_tech": ("PR Newswire", "https://www.prnewswire.com/rss/technology-latest-news/technology-latest-news-list.rss", 3, {"release", "tech"}, "https://www.prnewswire.com/"),
    "prn_fin": ("PR Newswire", "https://www.prnewswire.com/rss/financial-services-latest-news/financial-services-latest-news-list.rss", 3, {"release", "financials"}, "https://www.prnewswire.com/"),
    # tier 3: aggregator
    "gnews_business": ("Google News", "https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en", 3, {"aggregator", "markets"}, "https://news.google.com/"),
}
WIRES = ["bloomberg", "bloomberg_econ", "ft_markets", "ft", "wsj_markets", "mw", "cnbc", "cnbc_fin", "nyt", "investinglive", "economist"]
OFFICIAL = [k for k, v in FEEDS.items() if v[2] == 1 and "bankreg" not in v[3]]      # bank supervision has its own monitor
SECTIONS = [k for k, v in FEEDS.items() if "section" in v[3]]
BANK_REGULATORS = [k for k, v in FEEDS.items() if "bankreg" in v[3]]
REGIONS = {   # monitor "feeds" choice -> (label, feed ids)
    "ca": ("Canada", ["boc", "globe", "cbc"]),
    "ea": ("Euro area & Germany", ["ecb", "ecb_stats", "bundesbank", "destatis", "handelsblatt", "tagesschau", "euronews"]),
    "uk": ("United Kingdom", ["boe", "ons", "bbc"]),
    "jp": ("Japan", ["boj"]),
    "asia": ("Asia", ["boj", "scmp", "mint"]),
    "banks": ("Bank regulators and supervisors", BANK_REGULATORS),
}
TIER_W = {1: 3.0, 2: 2.0, 3: 1.0}

# publishers seen through Google News or Yahoo: wires and press count as tier 2, official domains as tier 1;
# the rest stays tier 3, and outlets that mostly publish buy/sell opinion are demoted.
PRESS = ("reuters", "bloomberg", "financial times", "wall street journal", "wsj", "cnbc", "associated press", "ap news", "nikkei", "economist",
         "marketwatch", "barron", "handelsblatt", "les echos", "globe and mail", "financial post", "bnn bloomberg", "kyodo", "japan times", "nhk",
         "south china morning post", "caixin", "frankfurter allgemeine", "faz", "süddeutsche", "börsen-zeitung", "boersen-zeitung", "il sole",
         "expansión", "axios", "politico", "coindesk", "the block", "fox business", "new york times", "washington post", "bbc", "guardian",
         "le monde", "euronews", "rigzone", "argus", "s&p global", "kitco", "investinglive", "der spiegel", "spiegel", "welt", "tagesschau",
         "manager magazin", "wirtschaftswoche", "capital.de", "the canadian press", "cbc", "ctv news", "toronto star", "dpa", "afp", "agence france")
LOW = ("tikr", "stocktwits", "blockspace", "motley fool", "fool.com", "zacks", "simply wall", "24/7 wall", "insider monkey", "trefis", "gurufocus", "kiplinger", "marketbeat", "ainvest",
       "benzinga private", "stocktitan", "stock titan", "seeking alpha", "tipranks", "investorplace", "the street", "thestreet", "finbold",
       "coinpedia", "u.today", "stock traders daily", "traders union", "beincrypto", "moneycheck", "aktiencheck", "finanztrends", "der aktionär", "deraktionaer", "boerse-express", "börse express", "börse global", "boerse global", "ad hoc news",
       # communities, brokers' feeds and text mills that fill a company's search with trades, tickers and rewritten prices
       "moomoo", "webull", "longbridge", "bybit", "kalkine", "foreign policy journal", "sharewise", "chartmill", "fourweekmba", "quiver quantitative", "pluang", "aktien.news", "goldesel",
       "quantisnow", "stockinvest", "scanx", "smartkarma")
LOW_DOMAINS = ("fool.com", "247wallst.com", "simplywall.st", "insidermonkey.com", "stocktwits.com", "blockspace.media",
               "tipranks.com", "thestreet.com", "zacks.com", "tikr.com", "marketbeat.com", "seekingalpha.com")
OFFICIAL_DOMAINS = ("ecb.europa.eu", "europa.eu", "bankofengland.co.uk", "boj.or.jp", "bankofcanada.ca", "snb.ch", "riksbank.se",
                    "bundesbank.de", "destatis.de", "ons.gov.uk", "opec.org", "iea.org", "imf.org", "bis.org", "statcan.gc.ca", "mof.go.jp")


# ------------------------------------------------------------------ fetching
_FEED_CACHE = C.LRUDict()          # url -> (monotonic time fetched, items); kept on failure so a dead feed ages out (bounded)
_FEED_FAIL = C.LRUDict()           # url -> monotonic time a feed that failed may be asked again
_FEED_ERR = C.LRUDict()            # url -> last error text
_FEED_INFLIGHT = {}                # url -> Event: the request other cards wait for instead of asking again
_lock = threading.Lock()
_pool = C.SharedPool(max_workers=12, thread_name_prefix="news", outside=4)
# Isolate the optional blocking client so a stalled request cannot consume the feed pool.
_yahoo_pool = C.SharedPool(max_workers=3, thread_name_prefix="ticker-news")
_YAHOO_TIMEOUT = 3.0
_FEED_TIMEOUT = 15


def _ptime(s):
    """RSS (RFC 822), Atom (ISO 8601) or dc:date -> aware UTC datetime, or None."""
    s = (s or "").strip()
    if not s:
        return None
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=dt.timezone.utc)).astimezone(dt.timezone.utc)


_TAG = re.compile(r"<[^>]+>")


def _text(s):
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", html.unescape(s or "")))).strip()


def parse_feed(body):
    """[{title, url, date (aware UTC datetime or None), publisher, publisher_url, summary}] from RSS 2.0, RSS 1.0 or Atom."""
    try:
        root = ET.fromstring(body)
    except ET.ParseError:                       # a bare '&' in a title (Bank of Japan, 2026-11-19): escape it and read again
        text = body.decode("utf-8", "replace") if isinstance(body, bytes) else body
        text = re.sub(r"&(?!#\d+;|#x[0-9a-fA-F]+;|[A-Za-z][A-Za-z0-9]*;)", "&amp;", text)
        text = re.sub(r"&([A-Za-z][A-Za-z0-9]*);", lambda m: m.group(0) if m.group(1) in ("amp", "lt", "gt", "quot", "apos") else
                      (f"&#{ord(html.unescape(m.group(0)))};" if len(html.unescape(m.group(0))) == 1 else "&amp;" + m.group(1) + ";"), text)
        root = ET.fromstring(re.sub(r"^<\?xml[^>]*\?>", "", text.lstrip("﻿ \r\n")))
    out = []
    ch_created, ch_build = None, None
    for el in root.iter():
        if el.tag.split("}")[-1] == "channel":
            for c in el:
                t = c.tag.split("}")[-1]
                if t == "created" and ch_created is None:
                    ch_created = _ptime(c.text)
                elif t in ("lastBuildDate", "date") and ch_build is None:
                    ch_build = _ptime(c.text)
            break
    for el in root.iter():
        if el.tag.split("}")[-1] not in ("item", "entry"):
            continue
        r = {"title": "", "url": "", "date": None, "publisher": "", "publisher_url": "", "summary": ""}
        for c in el:
            t = c.tag.split("}")[-1]
            if t == "title":
                r["title"] = _text(c.text)
            elif t == "link":
                href = c.get("href")
                if href and (c.get("rel") in (None, "alternate")):
                    r["url"] = r["url"] or href.strip()
                elif c.text and c.text.strip():
                    r["url"] = r["url"] or c.text.strip()
            elif t in ("pubDate", "published", "date", "updated", "issued") and r["date"] is None:
                r["date"] = _ptime(c.text)
            elif t == "source":
                r["publisher"] = _text(c.text)
                r["publisher_url"] = c.get("url") or ""
            elif t in ("description", "summary") and not r["summary"]:
                r["summary"] = _text(c.text)[:300]
        if r["title"]:
            out.append(r)
    # Standing/undated items in some official feeds (e.g. SNB Web-TV) inherit the channel's own build/creation timestamp.
    first_date = out[0]["date"] if out else None
    for i, r in enumerate(out):
        d = r["date"]
        if d is None:
            continue
        if (ch_created is not None and d == ch_created) or (i > 0 and ch_build is not None and d == ch_build and first_date is not None and d > first_date):
            r["date"] = None
    return out


# Hosts that refuse a browser user agent from a non-browser client (HTTP 403) but serve the plain one.
HOST_UA = {"www.bankofcanada.ca": "Mozilla/5.0 (compatible; terminal-ui)", "www.eia.gov": C.PYTHON_UA}


def _get(url, ua=C.BROWSER_UA, gnews=False):
    """One feed under its outbound policy (Google News: one query at a time, 2.5 s apart; composite/core/http.py)."""
    ua = HOST_UA.get(urllib.parse.urlsplit(url).netloc, ua)
    return C.fetch(url, provider="google_news" if gnews else None, parse="bytes", timeout=_FEED_TIMEOUT, ua=ua)


def _degraded(url, hit):
    """A failed feed's answer: its last items, flagged as an old copy, or nothing, flagged as a missing feed."""
    if hit:
        C._note_stale_ts(time.time() - (time.monotonic() - hit[0]))
        return hit[1]
    C.note_partial([f"news feed {urllib.parse.urlsplit(url).netloc or url[:40]}"])
    return []


def _submit(fn, *args):
    """_pool.submit carrying the request's context (its notes and deadline) into the worker."""
    return _pool.submit(fn, *args)


def fetch(url, ttl=300, gnews=False):
    """A feed's items, at most `ttl` seconds old. A feed that fails keeps its last items (they age out of the time
    window by themselves) and is not asked again for 10 minutes. Cards asking for the same feed at once share one request."""
    deadline = time.monotonic() + max(0.1, C.time_left(30.0))
    while True:
        now = time.monotonic()
        with _lock:
            hit = _FEED_CACHE.get(url)
            if hit and now - hit[0] < ttl:
                return hit[1]
            if now < max(_FEED_FAIL.get(k, 0.0) for k in (url, C.lane(url))):
                return _degraded(url, hit)
            running = _FEED_INFLIGHT.get(C.lane(url))
            if running is None:
                mine = _FEED_INFLIGHT[C.lane(url)] = threading.Event()
                break
        if not running.wait(max(0.0, deadline - now)):
            return _degraded(url, hit)
    try:
        return _refresh(url, hit, gnews)
    finally:
        with _lock:
            _FEED_INFLIGHT.pop(C.lane(url), None)
        mine.set()


def _refresh(url, hit, gnews):
    left = C.time_left()
    try:
        items = parse_feed(_get(url, gnews=gnews))
    except Exception as e:  # noqa: BLE001 - a feed down or malformed must not take the card with it
        # A 429 already stops every Google search for a while (composite/core/http.py): blocking this one search again
        # would outlast it. A search that timed out may only have waited behind the others, so it is asked again sooner.
        kind = getattr(e, "kind", None)
        google = urllib.parse.urlsplit(url).netloc == "news.google.com"
        # A card that had less time left than a feed may take says nothing about the feed: the next one asks for itself.
        hurried = kind == "timeout" and left is not None and left < _FEED_TIMEOUT
        with _lock:
            if not hurried and not (google and kind == "rate_limited"):
                _FEED_FAIL[C.lane(url)] = time.monotonic() + (60 if google and kind == "timeout" else 600)
            _FEED_ERR[url] = str(e)[:200]
        return _degraded(url, hit)
    with _lock:
        _FEED_CACHE[url] = (time.monotonic(), items)
        _FEED_FAIL.pop(url, None)
        _FEED_FAIL.pop(C.lane(url), None)
        _FEED_ERR.pop(url, None)
        if len(_FEED_CACHE) > 300:
            for k in sorted(_FEED_CACHE, key=lambda k: _FEED_CACHE[k][0])[:60]:
                _FEED_CACHE.pop(k, None)
    return items


def unanswered(url):
    """Whether this feed's last request brought nothing at all: an empty card must then not say that there is no news."""
    with _lock:
        return url not in _FEED_CACHE and (url in _FEED_ERR or time.monotonic() < _FEED_FAIL.get(C.lane(url), 0.0))


def gnews_url(q, lang="en-US", country="US"):
    hl = lang
    ceid = f"{country}:{lang.split('-')[0]}"
    return "https://news.google.com/rss/search?" + urllib.parse.urlencode({"q": q, "hl": hl, "gl": country, "ceid": ceid})


# ------------------------------------------------------------------ classification
def _publisher_tier(name, url=""):
    n = (name or "").lower()
    try:
        parsed = urllib.parse.urlsplit(url or "")
        host = (parsed.hostname or "").rstrip(".") if parsed.scheme in ("http", "https") else ""
    except ValueError:
        host = ""
    if any(p in n for p in LOW) or any(host == d or host.endswith("." + d) for d in LOW_DOMAINS):
        return 4
    if host.endswith(".gov") or any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS):
        return 1
    if any(p in n for p in PRESS):
        return 2
    return 3


MATERIAL = [   # (pattern, weight, kind)
    (r"\b(raises?|cuts?|hikes?|holds?|keeps?|leaves?|lowers?)\b.{0,40}\b(rates?|interest rates?|policy rate|key rate|benchmark rate)\b|\brate (hike|cut|decision|increase|rise)s?\b|"
     r"\bmaintain(?:s|ed)?\b.{0,20}\b(?:policy|key|bank|benchmark|interest|cash|repo) rates?\b|"
     r"\b(?:policy|key|bank|benchmark|interest|cash|repo) rates? (?:(?:is|was|are|remains?|left|kept) )?(?:unchanged|maintained)\b|"
     r"\bmaintain(?:s|ed)?\b.{0,30}\bovernight rate\b|\bovernight rate\b.{0,12}\b(?:unchanged|held|maintained|steady)\b|\bpath of (?:policy |interest )?rates\b|"
     r"\b(?:Fed|FOMC|Federal Reserve|ECB|BoE|BoJ|BoC|RBA|RBNZ|SNB|Riksbank|Norges Bank|Bank of (?:England|Japan|Canada|Korea|Israel|Mexico|Thailand|Indonesia)|central bank)\b.{0,15}\b(?:maintain(?:s|ed)? (?:\w+ )?rates?|stands? pat)\b|"
     r"\bminutes\b|\bmonetary policy\b|\bpolicy (decision|statement|meeting)\b|\bFOMC\b|\bLeitzins|\bZinsentscheid|\bZinserhöhung|\bZinssenkung", 2.5, "policy"),
    (r"\b(CPI|PCE|PPI|inflation|payrolls|jobs report|jobless|unemployment|GDP|PMI|retail sales|industrial production|housing starts|trade balance|"
     r"trade deficit|consumer confidence|Inflation|Arbeitslos|Konjunktur|BIP|Ifo|ZEW|Tankan|core prices)\b", 2.0, "data"),
    (r"\b(results|earnings|EPS|quarterly|profit|revenue|sales|guidance|outlook|forecast|beats?|misses|tops estimates|"
     r"profit warning|Quartal(?:szahlen|sergebnis\w*|sgewinn\w*|sbericht\w*|sumsatz\w*)|Gewinn|Umsatz|Prognose|Gewinnwarnung|Ergebnis)\b", 1.8, "results"),
    (r"\b(M&A|acquire[sd]?|acquisition|merger|merge|takeover|buyout|bid for|to buy|deal to|stake in|divest|spin[- ]?off|Übernahme|Fusion)\b", 2.0, "deal"),
    (r"\b(downgrades?|upgrades?|downgraded|upgraded|credit rating|outlook (to )?negative|outlook (to )?positive|Moody's|Fitch|price target)\b", 1.4, "rating"),
    (r"\b(sanctions?|tariffs?|embargo|export (ban|controls?|curbs?)|price cap|Zölle?)\b", 1.6, "policy-trade"),
    (r"\b(outage|strike|halt(s|ed)?|shut(s|down)?|explosion|fire at|attack(s|ed)?|disruption|blockade|recall|hack(ed)?|breach|default(s|ed)?|"
     r"bankruptcy|insolvency|leak|spill|Insolvenz|Streik)\b", 1.6, "disruption"),
    (r"\b(lawsuits?|sues?|sued|probe|investigation|charged|criminal charges|fraud charges|SEC charges|fine[sd]?|settle(s|ment)?|antitrust|Klage|Ermittlung)\b", 1.2, "legal"),
    (r"\b(OPEC\+?|supply (cuts?|shortages?|chain)|output (cuts?|increase)|production (cuts?|quota)|inventor(y|ies)|stockpiles?|crude stocks?)\b", 1.6, "supply"),
    (r"\b(plunges?|plummets?|surges?|soars?|tumbles?|slumps?|sinks?|jumps?|crash(es)?|sell-?off|rout|record high|record low|worst (day|week)|best (day|week)|"
     r"all-time high|bricht ein|Kurssturz|Rekordhoch)\b", 1.0, "move"),
    (r"\b(dividend|buyback|share repurchase|IPO|listing|delisting|Dividende|Aktienrückkauf|Börsengang)\b", 1.0, "capital"),
    (r"\b(CEO|chief executive|CFO|resigns?|steps? down|appoints?|names new|Vorstandschef|Rücktritt)\b", 1.0, "people"),
]
MATERIAL = [(re.compile(p, re.I if k not in ("data",) else 0), w, k) for p, w, k in MATERIAL]
OPINION = re.compile(r"\b(should you|better buy|is it time to|here'?s why|here is why|buy now|stocks? to (buy|watch|own)|millionaire|retire(ment)?\b|"
                     r"could (soar|double|triple)|^prediction:|will be worth\b|to buy (now|today|in)|is .{1,40} a buy|(top|best) \d+\b|\d+ (top-ranked |high-yield |dividend )?(stocks|picks|reasons|things|etfs)\b|"
                     r"featured highlights|save \$\d+|black friday|deal alert|best deals?\b|discount|zacks rank|bull of the day|bear of the day|unusual options|undervalued|overvalued|price prediction|"
                     r"what to know before|stock (price|quote).{0,20}(news|history)|my (husband|wife)|ask an advisor)", re.I)
QUOTE_PAGE = re.compile(r"\b(stock price|share price)\b.{0,30}\b(quote|news|history|chart)\b|seasonal returns chart|price dynamics|stock forecast|"
                        r"\bstock quote price\b|\bprice and forecast\b|\bmarket cap(?:italization)? [-–|] (?:NASDAQ|NYSE)\b|^[A-Z.]{1,6}: (?:Amendment: )?SEC Form \S+ filed by\b|"
                        r"\binteractive stock chart\b|\b(options chain|stock historical prices & data|stock price and data)(?: - Yahoo Finance)?$|\bstock options chain\b|\b(?:buffer|barrier|autocallable|contingent (?:coupon|income)) notes? (?-i:[A-Z]{5,7})\b|\bcompany profile & facts\b", re.I)


def materiality(title):
    w, kinds = 0.0, []
    for rx, wt, k in MATERIAL:
        if rx.search(title):
            w += wt
            kinds.append(k)
    return min(w, 5.0), kinds


def _alt(terms):
    return "|".join(sorted({re.escape(t).replace(r"\ ", r"[\s-]") for t in terms}, key=len, reverse=True))


def word_rx(terms, case=False, after=""):
    """Word-boundary regex for names: 'S&P 500', 'Bank of Japan', 'EUR/USD' work; 'Goldman' does not match 'gold'."""
    terms = [t for t in terms if t]
    if not terms:
        return None
    return re.compile(r"(?<![\w$])(?:" + _alt(terms) + r")(?![\w])" + after, 0 if case else re.I)


class Subject:
    """What a card is about: entity terms (direct hits), ambiguous names (need context), drivers (labelled)."""

    def __init__(self, key, name, terms=(), case_terms=(), ambiguous=(), context=(), drivers=(), exclude=(), feeds=(), queries=(),
                 primary=None, home=None, market=False, amb_min_tier=3, verified=(), local=None, official_kind="", phrases=()):
        self.key, self.name = key, name
        self.local = local or {}                    # {feed language: regex}: a regional monitor's local words (news_topics.py)
        self.equity = key.startswith("eq:")
        self.verified = word_rx(verified, case=True)
        self.rx = word_rx(terms)
        self.rx_case = word_rx(case_terms, case=True)
        self.rx_phrase = word_rx(phrases, case=True, after=TRADE)       # a name of ordinary words, in capitals
        self.amb = word_rx(ambiguous)
        self.ctx = word_rx(context)
        self.exclude = re.compile("|".join(exclude), re.I) if exclude else None
        self.drivers = [(label, word_rx(ts) if not case else word_rx(ts, case=True)) for label, ts, case in drivers]
        self.feeds = list(dict.fromkeys(feeds))
        self.queries = list(queries)                # [(q, lang, country)] Google News searches
        self.primary = primary                      # callable -> extra items (issuer filings and releases)
        self.home = home
        self.market = market
        self.official_kind = official_kind          # an official release counts only when its headline is of this kind (MATERIAL)
        self.amb_min_tier = amb_min_tier            # an ambiguous-name hit from a lower tier is dropped (local "dollar and euro" fixings)

    def confidence(self, text, feed=""):
        """Strongest independent evidence in a headline, plus a label for indirect hits."""
        if self.equity:
            text = fold(text)                       # company_terms() folds the names the same way
            if feed == "tmx" and any(s.split(".")[0] == self.key.removeprefix("eq:").split(".")[0] for s in news_companies.named(text)):
                return Confidence.STRONG, ""         # its own release under its short name: "RBC announces..."
        if self.exclude and self.exclude.search(text):
            return Confidence.REJECT, ""
        if self.verified and self.verified.search(text):
            return Confidence.VERIFIED, ""
        if (self.rx and self.rx.search(text)) or (self.rx_case and self.rx_case.search(text)) or (self.rx_phrase and self.rx_phrase.search(text)):
            return Confidence.STRONG, ""
        local = self.local.get(FEED_LANG.get(feed, "en"))
        if local and local.search(text):
            return Confidence.STRONG, ""
        if self.amb and self.amb.search(text) and self.ctx and self.ctx.search(text):
            return Confidence.CONTEXTUAL, ""
        for label, rx in self.drivers:
            m = rx.search(text) if rx else None
            if m and m.start() <= 40:               # the driver leads the headline, not a side mention
                return Confidence.DRIVER, label
        return Confidence.REJECT, ""

    def match(self, text, feed=""):
        """Legacy codes: 2 direct, 3 contextual, 1 driver, 0 off topic."""
        confidence, label = self.confidence(text, feed)
        return (3 if confidence == Confidence.CONTEXTUAL else min(int(confidence), 2)), label


# ------------------------------------------------------------------ subjects
MARKET_TERMS = ["stocks", "stock market", "shares", "equities", "markets", "Wall Street", "S&P 500", "S&P", "Dow", "Dow Jones", "Nasdaq", "Russell 2000",
                "Nikkei", "Topix", "FTSE", "DAX", "Stoxx", "CAC 40", "Hang Seng", "CSI 300", "Kospi", "TSX", "Sensex", "Treasury", "Treasuries", "yields",
                "bond", "bonds", "gilts", "Bunds", "JGB", "Federal Reserve", "central bank", "rate cut", "rate hike", "rate cuts", "rate hikes", "interest rates",
                "inflation", "payrolls", "jobs report", "unemployment", "recession", "GDP", "PMI", "consumer prices", "tariff", "tariffs", "sanctions",
                "oil", "crude", "Brent", "OPEC", "gold", "dollar", "yen", "euro", "yuan", "sterling", "bitcoin", "IPO", "earnings", "profit warning",
                "merger", "acquisition", "takeover", "default", "downgrade", "credit rating", "Moody's", "Fitch", "debt ceiling", "government shutdown",
                "volatility", "VIX", "futures", "selloff", "sell-off", "rally", "Nvidia", "Apple", "Microsoft", "Alphabet", "Amazon", "Meta", "Tesla",
                "Broadcom", "Berkshire", "JPMorgan", "TSMC", "Samsung", "Aramco", "Anthropic", "OpenAI",
                "Börse", "Aktie", "Aktien", "Anleger", "Zinsen", "Inflation", "Konjunktur", "Ölpreis", "Leitzins", "Dax", "Bundesanleihen"]
MARKET_CASE = ["Fed", "FOMC", "ECB", "BOJ", "BoJ", "BoE", "PBOC", "CPI", "PCE", "PPI", "ETF"]

# country key -> (name, entity terms, case-sensitive terms, central bank label + terms, feeds, google query, lang, gl)
COUNTRY_DEF = {
    "united_states": ("United States", ["U.S. economy", "US economy", "American economy", "Wall Street", "Treasury", "Treasuries", "Federal Reserve",
                                        "payrolls", "jobs report", "White House", "Congress", "Washington", "U.S.", "United States", "American"],
                      ["FOMC", "Fed", "CPI", "PCE"], ("Fed", ["Federal Reserve", "Fed"]), ["fed", "fed_speech", "bea", "census", "sec", "cftc"],
                      "US economy OR Federal Reserve OR Treasury yields", "en-US", "US"),
    "euro_area": ("Euro area", ["euro zone", "eurozone", "euro area", "euro-area", "European Central Bank", "Lagarde", "Eurostat", "Bund", "Bunds",
                                "euro", "EU economy", "European economy", "European stocks", "Stoxx", "Eurozone"],
                  ["ECB", "EZB"], ("ECB", ["European Central Bank", "ECB"]), ["ecb", "ecb_stats", "bundesbank", "destatis", "euronews", "handelsblatt"],
                  "eurozone economy OR ECB OR euro area", "en-US", "US"),
    "germany": ("Germany", ["Germany", "German", "Deutschland", "Bundesbank", "Destatis", "DAX", "Bund", "Bunds", "Berlin", "Merz", "Ifo", "ZEW"],
                [], ("ECB", ["European Central Bank", "ECB", "EZB"]), ["bundesbank", "destatis", "handelsblatt", "tagesschau", "ecb"],
                "Wirtschaft Deutschland OR DAX OR Bundesbank", "de", "DE"),
    "france": ("France", ["France", "French", "CAC 40", "Paris", "OAT", "Banque de France", "INSEE"], [], ("ECB", ["European Central Bank", "ECB"]),
               ["ecb", "euronews"], "France economy OR CAC 40", "en-US", "US"),
    "italy": ("Italy", ["Italy", "Italian", "BTP", "BTPs", "FTSE MIB", "Rome", "Bank of Italy", "Istat"], [], ("ECB", ["European Central Bank", "ECB"]),
              ["ecb", "euronews"], "Italy economy OR BTP", "en-US", "US"),
    "united_kingdom": ("United Kingdom", ["Britain", "British", "UK", "U.K.", "United Kingdom", "Bank of England", "gilts", "gilt", "sterling", "pound",
                                          "FTSE", "ONS", "Reeves", "Bailey", "London"], ["BoE", "BOE"], ("BoE", ["Bank of England", "BoE"]),
                       ["boe", "ons", "bbc"], "UK economy OR Bank of England OR gilts", "en-GB", "GB"),
    "japan": ("Japan", ["Japan", "Japanese", "Tokyo", "Bank of Japan", "Ueda", "yen", "JGB", "JGBs", "Nikkei", "Topix", "Takaichi"], ["BOJ", "BoJ"],
              ("BOJ", ["Bank of Japan", "BOJ", "BoJ"]), ["boj", "scmp"], "Japan economy OR BOJ OR yen OR Nikkei", "en-US", "US"),
    "canada": ("Canada", ["Canada", "Canadian", "Bank of Canada", "loonie", "TSX", "Ottawa", "Macklem", "Carney", "Statistics Canada", "StatCan"],
               ["BoC", "BOC"], ("BoC", ["Bank of Canada", "BoC"]), ["boc", "globe", "cbc"], "Canada economy OR Bank of Canada OR TSX", "en-CA", "CA"),
    "switzerland": ("Switzerland", ["Switzerland", "Swiss", "Swiss franc", "franc", "Swiss National Bank", "SMI"], ["SNB"], ("SNB", ["Swiss National Bank", "SNB"]),
                    ["snb"], "Swiss economy OR SNB OR Swiss franc", "en-US", "US"),
    "sweden": ("Sweden", ["Sweden", "Swedish", "krona", "Riksbank", "Stockholm"], [], ("Riksbank", ["Riksbank"]), ["riksbank"],
               "Sweden economy OR Riksbank", "en-US", "US"),
    "china": ("China", ["China", "Chinese", "Beijing", "yuan", "renminbi", "People's Bank of China", "Hang Seng", "CSI 300", "Shanghai", "Xi Jinping"],
              ["PBOC", "PBoC"], ("PBOC", ["People's Bank of China", "PBOC"]), ["scmp"], "China economy OR PBOC OR yuan", "en-US", "US"),
    "india": ("India", ["India", "Indian", "rupee", "Reserve Bank of India", "Sensex", "Nifty", "Mumbai"], ["RBI"], ("RBI", ["Reserve Bank of India", "RBI"]),
              ["mint"], "India economy OR RBI OR Sensex", "en-IN", "IN"),
    "australia": ("Australia", ["Australia", "Australian", "Aussie", "Reserve Bank of Australia", "ASX"], ["RBA"], ("RBA", ["Reserve Bank of Australia", "RBA"]),
                  [], "Australia economy OR RBA", "en-AU", "AU"),
    "brazil": ("Brazil", ["Brazil", "Brazilian", "real", "Banco Central do Brasil", "Bovespa", "Ibovespa", "Selic", "Lula"], [], ("BCB", ["Banco Central", "Selic"]),
               [], "Brazil economy OR Selic OR Ibovespa", "en-US", "US"),
}
CB_EXCLUDE = []

COMMODITY_DEF = {   # key -> (name, terms, case terms, ambiguous, context, drivers, exclude, feeds, google query)
    "gold": ("Gold", ["bullion", "gold price", "gold prices", "spot gold", "gold futures", "precious metals", "XAU/USD", "XAUUSD", "gold ETF", "gold ETFs"],
             ["XAU"], ["gold"], ["price", "prices", "ounce", "bullion", "futures", "metal", "metals", "haven", "rally", "record", "Fed", "yields", "dollar",
                                 "central bank", "ETF", "silver", "rises", "falls", "gains", "slips", "steadies", "jumps", "drops", "hits"],
             [("Fed", ["Federal Reserve", "Fed", "FOMC"], True), ("dollar", ["dollar index", "DXY", "greenback"], False), ("real yields", ["real yields", "TIPS"], False)],
             [r"gold medal", r"gold standard", r"Gold Coast", r"Gold Cup", r"golden"],
             ["fxstreet", "mining", "investinglive", "bloomberg", "ft_markets", "wsj_markets", "cnbc", "mw"], "gold price OR bullion"),
    "silver": ("Silver", ["silver price", "silver prices", "spot silver", "silver futures", "XAG/USD"], ["XAG"], ["silver"], ["price", "ounce", "metal", "futures", "gold"],
               [("Fed", ["Federal Reserve", "Fed"], True)], [r"silver medal", r"silver lining"], ["fxstreet", "mining", "investinglive", "bloomberg", "mw"], "silver price"),
    "crude": ("Crude oil", ["crude", "crude oil", "oil price", "oil prices", "Brent", "WTI", "OPEC", "OPEC+", "barrel", "barrels", "oil market", "oil futures",
                            "oil supply", "oil demand", "refinery", "refineries", "refiners", "petroleum", "gasoline", "diesel", "oil tanker", "tankers",
                            "Strait of Hormuz", "Hormuz", "oil output", "oil production", "oil exports", "shale"], ["EIA", "IEA", "SPR"], ["oil"],
              ["price", "prices", "market", "supply", "demand", "output", "Saudi", "Russia", "Iran", "Gulf", "futures", "producers", "exports", "falls", "rises", "jumps"],
              [("sanctions", ["sanctions on Russia", "Russian oil", "Iranian oil", "Venezuelan oil"], False)],
              [r"palm oil", r"olive oil", r"cooking oil", r"oil paint", r"essential oil", r"cod liver"],
              ["eia", "eia_press", "oilprice", "rigzone", "investinglive", "bloomberg", "ft_markets", "wsj_markets", "cnbc", "mw"], "oil prices OR crude OR OPEC"),
    "natgas": ("Natural gas", ["natural gas", "LNG", "Henry Hub", "TTF", "gas prices", "gas storage", "gas inventories", "liquefied natural gas"], [], ["gas"],
               ["prices", "supply", "storage", "pipeline", "Europe", "winter"], [("weather", ["cold snap", "heat wave", "heating demand"], False)], [r"gas station", r"greenhouse gas"],
               ["eia", "eia_press", "oilprice", "rigzone", "bloomberg", "investinglive"], "natural gas prices OR LNG"),
    "copper": ("Copper", ["copper", "copper price", "copper prices", "LME"], [], [], [], [("China demand", ["Chinese demand", "China demand"], False)], [],
               ["mining", "bloomberg", "ft_markets", "investinglive", "fxstreet"], "copper price"),
}
FX_DEF = {   # key -> (name, terms, case terms, ambiguous, drivers, google query)
    "eurusd": ("EUR/USD", ["EUR/USD", "EURUSD", "euro-dollar", "euro dollar"], [], ["euro"],
               [("ECB", ["European Central Bank", "ECB", "Lagarde"], False), ("Fed", ["Federal Reserve", "Fed", "FOMC"], True), ("dollar", ["dollar index", "DXY", "greenback"], False)],
               "EUR/USD"),
    "usdjpy": ("USD/JPY", ["USD/JPY", "USDJPY", "yen"], [], [], [("BOJ", ["Bank of Japan", "BOJ", "BoJ"], True), ("Fed", ["Federal Reserve", "Fed", "FOMC"], True),
                                                              ("MoF", ["intervention", "Katayama", "Ministry of Finance"], False)], "USD/JPY OR yen"),
    "gbpusd": ("GBP/USD", ["GBP/USD", "GBPUSD", "sterling", "cable"], [], ["pound"], [("BoE", ["Bank of England", "BoE"], True), ("Fed", ["Federal Reserve", "Fed"], True)],
               "GBP/USD OR sterling"),
    "usdcad": ("USD/CAD", ["USD/CAD", "USDCAD", "loonie", "Canadian dollar"], [], [], [("BoC", ["Bank of Canada", "BoC"], True), ("oil", ["crude", "oil prices"], False)],
               "Canadian dollar OR USD/CAD"),
    "usdcny": ("USD/CNY", ["USD/CNY", "USDCNY", "yuan", "renminbi", "USD/CNH"], [], [], [("PBOC", ["People's Bank of China", "PBOC", "fixing"], False)], "yuan OR renminbi"),
}
FX_CONTEXT = ["dollar", "currency", "currencies", "forex", "FX", "exchange rate", "greenback", "parity", "EUR", "single currency", "weaker", "stronger"]
CRYPTO_DEF = {
    "btc": ("Bitcoin", ["Bitcoin", "bitcoin's", "spot bitcoin ETF", "spot bitcoin ETFs"], ["BTC"], [],
            [("crypto", ["crypto", "cryptocurrency", "cryptocurrencies", "stablecoin", "stablecoins", "digital assets", "Coinbase", "Binance", "MicroStrategy", "Strategy Inc"], False)],
            "bitcoin"),
    "eth": ("Ether", ["Ethereum", "Ether"], ["ETH"], [], [("crypto", ["crypto", "cryptocurrency", "stablecoin", "digital assets"], False)], "ethereum"),
}
SUBJECT_OPTIONS = ([{"label": "Markets (Top)", "value": "market"}, {"label": "Dashboard symbol", "value": "symbol"},
                    {"label": "Dashboard country", "value": "country"}]
                   + [{"label": v["name"], "value": k} for k, v in TOPIC_DEF.items()]
                   + [{"label": v[0], "value": k} for k, v in COMMODITY_DEF.items()]
                   + [{"label": v[0], "value": k} for k, v in FX_DEF.items()]
                   + [{"label": v[0], "value": k} for k, v in CRYPTO_DEF.items()]
                   + [{"label": v[0], "value": "c:" + k} for k, v in COUNTRY_DEF.items()])
FEED_OPTIONS = ([{"label": "All curated feeds", "value": "all"}, {"label": "Official only (central banks, statistics, regulators)", "value": "official"},
                 {"label": "Wires & financial press", "value": "wires"}]
                + [{"label": v[0], "value": k} for k, v in REGIONS.items()])
CHOICES = {o["value"] for o in FEED_OPTIONS}

# suffix -> (home key, Google News lang, gl, regional feeds)
HOME = {
    "": ("us", "en-US", "US", []),
    "DE": ("de", "de", "DE", ["handelsblatt", "tagesschau", "euronews"]),
    "F": ("de", "de", "DE", ["handelsblatt", "tagesschau"]),
    "TO": ("ca", "en-CA", "CA", ["globe", "cbc"]),
    "V": ("ca", "en-CA", "CA", ["globe", "cbc"]),
    "L": ("uk", "en-GB", "GB", ["bbc"]),
    "PA": ("fr", "fr", "FR", ["euronews"]),
    "AS": ("nl", "nl", "NL", ["euronews"]),
    "MI": ("it", "it", "IT", ["euronews"]),
    "SW": ("ch", "de", "CH", []),
    "ST": ("se", "sv", "SE", []),
    "T": ("jp", "en-US", "US", []),
    "HK": ("hk", "en-US", "US", ["scmp"]),
    "NS": ("in", "en-IN", "IN", ["mint"]),
    "BO": ("in", "en-IN", "IN", ["mint"]),
    "MC": ("es", "es", "ES", ["euronews"]),
    "LS": ("pt", "pt-PT", "PT", ["euronews"]),
    "BR": ("be", "fr", "BE", ["euronews"]),
    "VI": ("at", "de", "AT", ["euronews"]),
    "IR": ("ie", "en-IE", "IE", []),
    "CO": ("dk", "da", "DK", []),
    "OL": ("no", "no", "NO", []),
    "HE": ("fi", "fi", "FI", []),
    "AX": ("au", "en-AU", "AU", []),
    "SI": ("sg", "en-SG", "SG", []),
    "KS": ("kr", "en-US", "US", []),
    "KQ": ("kr", "en-US", "US", []),
    "TW": ("tw", "en-US", "US", []),
    "SS": ("cn", "en-US", "US", ["scmp"]),
    "SZ": ("cn", "en-US", "US", ["scmp"]),
    "SA": ("br", "pt-BR", "BR", []),
    "MX": ("mx", "es-419", "MX", []),
}
OTHER_EXCHANGE = re.compile(r"\.[A-Z]{2,4}$")       # an exchange not listed above; a U.S. share class is one letter (BRK.B)
SYMBOL_THEMES = {   # the symbols whose news is a theme's, not a company's
    "GC=F": "gold", "SI=F": "silver", "CL=F": "crude", "BZ=F": "crude", "NG=F": "natgas", "HG=F": "copper", "EURUSD=X": "eurusd",
    "JPY=X": "usdjpy", "USDJPY=X": "usdjpy", "GBPUSD=X": "gbpusd", "CAD=X": "usdcad", "BTC-USD": "btc", "ETH-USD": "eth"}
SECTOR_DRIVERS = {   # Yahoo sector or industry word -> (label, terms)
    "Energy": ("oil", ["crude", "oil prices", "Brent", "WTI", "OPEC", "OPEC+"]),
    "Gold": ("gold", ["gold price", "gold prices", "bullion", "spot gold"]),
    "Copper": ("copper", ["copper price", "copper prices"]),
    "Airlines": ("jet fuel", ["jet fuel", "oil prices"]),
}
SECTOR_FEEDS = {     # Yahoo sector -> the feeds that cover it besides the general press
    "Technology": ["bloomberg_tech", "wsj_tech", "ft_tech", "cnbc_tech", "prn_tech"],
    "Communication Services": ["bloomberg_tech", "wsj_tech", "ft_tech", "cnbc_tech"],
    "Financial Services": ["prn_fin"],
    "Energy": ["oilprice", "rigzone"],
}


def _split_symbol(sym):
    s = (sym or "").strip().upper()
    base, _, suf = s.partition(".")
    if suf not in HOME:
        base, suf = s, ""
    return base, suf


def company_query(base, full, name, names, identity):
    """The one search for a company (Google answers a hundred stories at most): its names in the headline, as the press writes them.
    A name that is a word as well (Apple, Shell, Vale) is asked for beside the words of its business."""
    if full in ASKED:
        return f'intitle:"{ASKED[full]}" when:7d'
    if identity["ambiguous"]:
        words = " OR ".join(f'"{w}"' if " " in w else w for w in dict.fromkeys(["earnings", *identity["context"][:8]]))
        return f'intitle:"{identity["ambiguous"][0]}" ({words}) when:7d'
    known = [t for t in identity["terms"] if t not in names and len(t.split()) < 4]
    written = [fold(n) for n in names[1:]] + CASED.get(full, [])
    cased = [t for t in identity["case_terms"] if len(t) >= 3 and t != base and t in written]
    short = cased + identity["phrases"][:1] + known + [fold(n) for n in names[:1] if len(n.split()) < 5] or [name]
    if base in identity["case_terms"] and (not names or fold(names[0]).upper() == base or not known and of_name(base, name) and not fold(name).upper().startswith(base)):
        short.insert(0, base)
    asked = []
    for term in dict.fromkeys(short):
        if not any(re.search(rf"\b{re.escape(a)}\b", term, re.I) for a in asked):        # "Palantir" finds Palantir Technologies too
            asked.append(term)
    asked = [f'intitle:"{t}"' for t in asked[:3]]
    return (asked[0] if len(asked) == 1 else "(" + " OR ".join(asked) + ")") + " when:7d"


def equity_subject(sym, prof=None):
    """A company: prof is its Yahoo profile when the caller already has it."""
    base, suf = _split_symbol(sym)
    home = HOME[suf] if suf or not OTHER_EXCHANGE.search(base) else ("other", "en-US", "US", [])
    full = base + (("." + suf) if suf else "")
    if prof is None:
        try:
            prof = C._profiles([full]).get(full) or {}
        except Exception:  # noqa: BLE001 - the subject still works from the ticker
            prof = {}
    name = prof.get("name") or ""
    names = aliases_from_name(name)
    identity = company_terms(base, full, name, names)
    drivers = []
    for key, (label, ts) in SECTOR_DRIVERS.items():
        if key == prof.get("sector") or key.lower() in str(prof.get("industry") or "").lower():
            drivers.insert(0, (label, ts, False))
    feeds = WIRES + ["ft_companies", "cnbc_earnings"] + home[3] + SECTOR_FEEDS.get(prof.get("sector"), [])
    asked = company_query(base, full, name or full, names, identity)
    queries = [(asked, home[1], home[2])]
    cap, sector = prof.get("market_cap") or 0, prof.get("sector") or ""
    if not home[1].startswith("en"):
        queries.append((asked, "en-US", "US"))       # the home press and the English one: a German results day is told in both
    elif not identity["ambiguous"] and (cap > 1e12 or cap > 1e11 and sector.startswith("Consumer")):
        # a household name has more than a hundred stories a week, most of them of products and sponsoring: the business ones are asked for
        queries = [(asked.replace(" when:7d", " (shares OR earnings OR CEO OR deal OR lawsuit OR sales) when:7d"), home[1], home[2])]
    display = (names[0] if names else base) + f" ({full})"

    primary = None
    if home[0] == "us":
        primary = functools.partial(_sec_8k, base)
    elif home[0] == "ca":
        primary = functools.partial(_tmx_releases, base)
    return Subject("eq:" + full, display, **identity,
                   drivers=drivers, feeds=feeds, queries=queries, primary=primary, home=home[0])


def country_subject(key):
    d = COUNTRY_DEF.get(key)
    if d is None:
        name = C.COUNTRIES.get(key, (key.replace("_", " ").title(),))[0]
        return Subject("c:" + key, name, terms=[name], feeds=WIRES, queries=[(f"{name} economy when:2d", "en-US", "US")])
    name, terms, case_terms, (cb_label, cb_terms), feeds, q, lang, gl = d
    # the central bank is the subject here (not a driver): its decisions are country news
    return Subject("c:" + key, name, terms=terms + cb_terms, case_terms=case_terms, feeds=feeds + WIRES, queries=[(q + " when:2d", lang, gl)],
                   home=key)


def commodity_subject(key):
    name, terms, case_terms, amb, ctx, drivers, excl, feeds, q = COMMODITY_DEF[key]
    return Subject(key, name, terms=terms, case_terms=case_terms, ambiguous=amb, context=ctx, drivers=drivers, exclude=excl, feeds=feeds,
                   queries=[(q + " when:2d", "en-US", "US")])


def fx_subject(key):
    name, terms, case_terms, amb, drivers, q = FX_DEF[key]
    return Subject(key, name, terms=terms, case_terms=case_terms, ambiguous=amb, context=FX_CONTEXT, drivers=drivers,
                   feeds=["fxstreet", "investinglive", "ecb", "fed", "boj", "boe", "boc", "bloomberg", "ft_markets", "wsj_markets", "mw"],
                   queries=[(q + " when:2d", "en-US", "US")], amb_min_tier=2)


def crypto_subject(key):
    name, terms, case_terms, amb, drivers, q = CRYPTO_DEF[key]
    return Subject(key, name, terms=terms, case_terms=case_terms, ambiguous=amb, drivers=drivers,
                   feeds=["coindesk", "theblock", "decrypt", "bloomberg", "ft_markets", "wsj_markets", "cnbc", "investinglive", "sec", "cftc"],
                   queries=[(q + " when:2d", "en-US", "US")])


def topic_subject(key):
    d = TOPIC_DEF[key]
    return Subject(key, d["name"], terms=d["terms"], case_terms=d.get("case_terms", ()), ambiguous=d.get("ambiguous", ()), context=d.get("context", ()),
                   exclude=d.get("exclude", ()), feeds=d["feeds"], queries=[(d["query"] + " when:2d", "en-US", "US")],
                   amb_min_tier=2, local=local_terms(key), official_kind=d.get("official_kind", ""))


def market_subject():
    return Subject("market", "The market", terms=MARKET_TERMS, case_terms=MARKET_CASE,
                   feeds=WIRES + ["fed", "fed_speech", "ecb", "boe", "boj", "boc", "snb", "bea", "census", "ons", "eia", "sec", "cftc", "gnews_business", "bbc"],
                   market=True)


def resolve(subject="", symbol="", country=""):
    s = (subject or "").strip().lower()
    if s in ("", "symbol"):
        if (symbol or "").strip():
            sym = symbol.strip().upper()
            if sym in SYMBOL_THEMES:
                return resolve(SYMBOL_THEMES[sym])
            if sym.startswith("^") or sym.startswith("FRED:"):
                return market_subject()
            return equity_subject(sym)
        s = "market" if s == "" or not country else "country"
    if s == "country":
        return country_subject(country or "united_states")
    if s.startswith("c:"):
        return country_subject(s[2:])
    if s in TOPIC_DEF:
        return topic_subject(s)
    if s in COMMODITY_DEF:
        return commodity_subject(s)
    if s in FX_DEF:
        return fx_subject(s)
    if s in CRYPTO_DEF:
        return crypto_subject(s)
    if s in C.COUNTRIES:
        return country_subject(s)
    return market_subject()


# ------------------------------------------------------------------ primary sources for companies
SEC_ITEMS = {"1.01": "material agreement", "1.02": "agreement ended", "1.03": "bankruptcy", "2.01": "acquisition or disposal completed",
             "2.02": "results of operations (earnings release)", "2.03": "new debt", "2.05": "restructuring costs", "2.06": "impairment", "3.01": "delisting notice",
             "3.02": "unregistered share issue", "4.01": "auditor change", "4.02": "restatement", "5.01": "change in control", "5.02": "officers or directors changed",
             "5.07": "shareholder vote", "7.01": "Regulation FD disclosure", "8.01": "other events"}


READ_6K = 4                 # reports of a foreign company whose document is read for its headline, the newest first
READ_6K_DAYS = 14           # the longest window of a news card


def _event_words(items):
    """'Material agreement and new debt' of the 8-K item codes ["1.01", "2.03"]."""
    names = [SEC_ITEMS.get(i) or keydev.ITEMS.get(i, "").lower() or "item " + i for i in items]
    text = (", ".join(names[:-1]) + " and " + names[-1]) if len(names) > 1 else (names or ["current report"])[0]
    return text[:1].upper() + text[1:]


def filing_title(sym, r):
    """'CORZ · Material agreement and new debt · 8-K Items 1.01, 2.03'. Exhibits (9.01) go unnamed, and Regulation FD (7.01) beside another item is only
    a code: it is how the same news is furnished."""
    form = str(r.get("report_type") or "8-K").upper()
    codes = [i for i in keydev.parse_items(r.get("items")) if i != "9.01"]
    label = f"{form} Item{'s' if len(codes) > 1 else ''} {', '.join(codes)}" if codes else form
    return f"{sym} · {_event_words([i for i in codes if i != '7.01'] or codes)} · {label}"


def filing_items(sym, rows):
    """News lines from a company's 8-K filings and, for a foreign company, its 6-K reports (no item codes: EDGAR's description where it says something,
    else their own words)."""
    out, read = [], 0
    oldest = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=READ_6K_DAYS)
    for r in rows:
        form = str(r.get("report_type") or "8-K").upper()
        items = keydev.parse_items(r.get("items")) if form.startswith("8-K") else []
        accepted = _ptime(str(r.get("accepted_date") or "").replace(" ", "T"))
        when = accepted or _ptime(str(r.get("filing_date") or "")[:10] + "T12:00:00")
        if form.startswith("6-K"):
            said = keydev.described_6k(r)
            if not said and when and when >= oldest and read < READ_6K:
                read += 1
                try:
                    said = keydev.filed_6k(r)
                except C.CompositeError as e:
                    C.partial_from(e, "the text of a Form 6-K")
            title = f"{sym} · {said or 'Report of a foreign company'} · Form {form}"
        else:
            title = filing_title(sym, r)
        out.append({"title": title, "url": r.get("filing_detail_url") or r.get("report_url") or "", "date": when, "publisher": f"SEC EDGAR ({form.removesuffix('/A')})",
                    "tier": 1, "feed": "sec_8k", "accession_number": r.get("accession_number") or r.get("accession"), "document": r.get("report_url") or "", "time_known": bool(accepted),
                    "boost": 1.5 if set(items) & {"1.01", "1.03", "2.01", "2.02", "4.02", "5.01", "5.02"} else 0.3})
    return out


def release_items(rows):
    """News lines from the releases TMX Money lists for a company."""
    return [{"title": _text(r.get("title")), "url": r.get("url") or "", "date": _ptime(str(r.get("date") or "")), "tier": 1, "feed": "tmx",
             "publisher": "Issuer release via TMX (" + str(r.get("source") or "newswire").split(" via ")[0] + ")"} for r in rows if r.get("title")]


def _sec_8k(sym):
    def run():
        try:
            rows = C.api(C.V5, "equity/fundamental/filings", provider="sec", symbol=sym, form_type="8-K,6-K", limit=12) or []
        except C.CompositeError as e:
            if getattr(e, "transient", False):
                raise
            return []
        return filing_items(sym, rows)
    try:
        return C.cached(("news_8k", sym), 900, run)
    except Exception as e:  # noqa: BLE001 - not an SEC filer, or SEC down
        C.partial_from(e, "SEC company filings")
        print(f"[news] sec_8k failed: {type(e).__name__}", file=sys.stderr)       # no symbol: it may come from a private list
        return []


NO_HEADLINES = "No headlines in this answer."
YAHOO_UNKNOWN = "Yahoo Finance · publisher unavailable"


def _yahoo_ticker(sym):
    """Prefer attributed ticker stories. RSS remains available without the optional client."""
    def stories():
        import yfinance as yf
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)      # its messages name the symbol, and stderr is kept in a log
        ticker = yf.Ticker(sym)
        try:
            return ticker.get_news(count=30)
        except (AttributeError, TypeError):  # older clients expose only the property
            return ticker.news

    def run():
        future = _yahoo_pool.submit(stories)
        try:
            rows = future.result(timeout=max(0.05, C.time_left(_YAHOO_TIMEOUT)))
        except Exception as exc:  # noqa: BLE001 - use the composite negative cache before RSS fallback
            future.cancel()
            raise C.CompositeError("Yahoo ticker news unavailable", transient=True) from exc
        items = []
        for row in rows or []:
            story = row.get("content") or row
            title = _text(story.get("title"))
            date = _ptime(story.get("pubDate"))
            if title and date:
                items.append({"title": title, "date": date, "url": (story.get("canonicalUrl") or {}).get("url") or "",
                              "publisher": _text((story.get("provider") or {}).get("displayName"))})
        return items

    failed = False
    try:
        items = C.cached(("news_yahoo", sym), 600, run)
    except Exception:  # noqa: BLE001 - missing client or unavailable ticker endpoint
        items, failed = [], True
    if not items:
        items = fetch("https://feeds.finance.yahoo.com/rss/2.0/headline?" + urllib.parse.urlencode({"s": sym, "region": "US", "lang": "en-US"}), ttl=600)
        if failed and not items:             # the RSS copy covers few listings outside the U.S.: its silence is no answer
            C.note_partial(["Yahoo Finance company news"])
    out = []
    for item in items:
        publisher = item.get("publisher") or YAHOO_UNKNOWN
        tier = _publisher_tier(publisher, item.get("publisher_url") or item.get("url"))
        out.append(dict(item, publisher=publisher, tier=tier, feed="yahoo"))
    return out


def _tmx_releases(sym):
    def run():
        try:
            rows = C.api(C.V5, "tmx/news/feed", symbol=sym, limit=15, fetch_body="false") or []
        except C.CompositeError as e:
            if getattr(e, "transient", False):
                raise
            return []
        return release_items(rows)
    try:
        return C.cached(("news_tmx", sym), 900, run)
    except Exception as e:  # noqa: BLE001
        C.partial_from(e, "TMX issuer releases")
        print(f"[news] tmx_releases failed: {type(e).__name__}", file=sys.stderr)
        return []


# ------------------------------------------------------------------ collection
def _clean_title(t, publisher):
    if publisher and t.endswith(" - " + publisher):
        return t[: -len(publisher) - 3].strip()
    return re.sub(r"\s+[-|–]\s+[^-|–]{2,40}$", "", t) if publisher else t


def collect(subj, feed_ids, queries=True):
    """Every item from the subject's feeds and primary sources, tagged with its source and tier; queries: also Google News
    and Yahoo's ticker feed."""
    jobs = {}
    if subj.primary:
        jobs[_submit(subj.primary)] = "issuer"
    if subj.equity and queries:
        jobs[_submit(_yahoo_ticker, subj.key.removeprefix("eq:"))] = "yahoo"
    for fid in feed_ids:
        f = FEEDS.get(fid)
        if f:
            jobs[_submit(fetch, f[1], 900 if f[2] == 1 else 300)] = fid
    if queries:
        for q, lang, gl in subj.queries:
            jobs[_submit(fetch, gnews_url(q, lang, gl), 900, True)] = "gnews"
    out, used = [], set()
    deadline = time.monotonic() + max(0.1, C.time_left(30.0))       # never past the view's own budget
    try:
        for fut in _cf.as_completed(jobs, timeout=max(0.1, deadline - time.monotonic())):
            fid = jobs[fut]
            try:
                items = fut.result()
            except Exception as e:  # noqa: BLE001
                print(f"[news] feed {fid} failed: {type(e).__name__}", file=sys.stderr)
                continue
            for it in items:
                if fid in ("issuer", "yahoo"):
                    out.append(it)
                    used.add(it["feed"])
                    continue
                if fid == "gnews":
                    tier = _publisher_tier(it["publisher"], it["publisher_url"])
                    pub = it["publisher"] or "Google News"
                else:
                    label, _, tier, _, _ = FEEDS[fid]
                    pub = label
                    if fid == "gnews_business" and it.get("publisher"):
                        tier, pub = _publisher_tier(it["publisher"], it["publisher_url"]), it["publisher"]
                out.append(dict(it, title=_clean_title(it["title"], it.get("publisher")), publisher=pub, tier=tier, feed=fid))
                used.add(fid)
    except _cf.TimeoutError:
        pending = [jobs[f] for f in jobs if not f.done()]
        if pending:
            print(f"[news] feeds timed out: {', '.join(sorted(set(pending)))}", file=sys.stderr)
            C.note_partial(sorted({FEEDS[p][0] if p in FEEDS else {"gnews": "Google News", "yahoo": "Yahoo Finance company news"}.get(p, "issuer releases")
                                   for p in pending}))
    if subj.equity:
        out = name_publishers(out, out)
    return out, used


def name_publishers(found, own):
    """Google often lists a syndicated story under Yahoo itself: give it the publisher and tier the company's own Yahoo stories
    have for that exact title, so the same mill cannot re-enter as an unidentified tier-3 copy."""
    by_title = {it["title"].casefold(): it for it in own if it["feed"] == "yahoo"}
    out = []
    for it in found:
        if it["feed"] == "gnews" and re.match(r"Yahoo!? Finan\w+", it["publisher"], re.I):
            original = by_title.get(it["title"].casefold())
            it = dict(it, publisher=original["publisher"], tier=original["tier"]) if original else dict(it, publisher=YAHOO_UNKNOWN)
        out.append(it)
    return out


def read_link(publisher, url):
    """One-line markdown link to the article (the newsfeed contract's body); '' without an http(s) url.
    Brackets in the label and parentheses or spaces in the url are escaped so the link cannot break."""
    url = str(url or "").strip()
    if not re.match(r"https?://", url, re.I):
        return ""
    label = re.sub(r"[\[\]\\]", "", str(publisher or "").strip()) or "source"
    return f"[Read at {label}]({url.replace(' ', '%20').replace('(', '%28').replace(')', '%29')})"


def _direct(row):
    return not row["is_driver"]


def _stamp(date):
    return date.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def in_window(it, cutoff, now):
    """A story that can be shown at all: dated (a time on every line), inside the window, not a quote page or a mill."""
    d = it.get("date")
    return bool(d is not None and cutoff <= d <= now + dt.timedelta(hours=2) and it["title"] and not QUOTE_PAGE.search(it["title"])
                and it.get("tier", 3) != 4)


def row_of(cluster, now, market=False, company=False, symbols=()):
    """One news line from a cluster of the same story, with its score. company: it was matched to a company; symbols: the companies it is known to be about."""
    lead = cluster.lead
    it = lead.item
    n = len(cluster.publishers)
    age_h = max(0.0, (now - cluster.updated_at).total_seconds() / 3600)
    score = TIER_W[lead.tier] + 1.2 * lead.materiality + 1.5 * math.log2(min(n, 3)) + 3.0 * math.exp(-age_h / 12)
    if lead.opinion:
        score -= 4
    if it["title"].rstrip().endswith("?"):
        score -= 1.5
    if lead.label:
        score *= 0.6
    if market and lead.materiality == 0 and lead.tier > 1:
        score -= 2
    src = it["publisher"] + (f" +{n - 1}" if n > 1 else "")
    others = [pub for key, pub in cluster.publishers.items() if key != it["publisher"].casefold()]
    updated = _stamp(cluster.updated_at)
    return {"title": it["title"], "url": news_story.http_url(it.get("url")), "date": updated,
            "first_seen": _stamp(cluster.anchor.date), "published_at": _stamp(lead.date), "updated_at": updated,
            "source": src, "author": src, "body": read_link(it["publisher"], it.get("url")),
            "tag": lead.label or ("Official" if lead.tier == 1 else ""), "is_driver": bool(lead.label),
            "event_type": news_rank.shown_event(lead.event, it["title"], company, official=news_story.kind_of(it) == "official"), "stage": lead.stage,
            "excerpt": "Also: " + ", ".join(others[:5]) if others else "", "tier": lead.tier,
            "score": round(score, 2), "sources_n": n, "feed": it.get("feed") or "", **news_story.details(cluster, symbols)}


def company_standing(cluster, subj):
    """Whether a cluster is news of the company or stands beside it: a driver (oil for an oil company) is not about it."""
    lead = cluster.lead
    if lead.label:
        return news_standing.BESIDE
    if lead.item.get("feed") in ("sec_8k", "tmx"):
        return news_standing.NEWS                    # its own filing or release
    return news_standing.standing(fold(lead.item["title"]), lead.tier, lead.stage, len(cluster.publishers), subj)


def rank(subj, items, mode="top", hours=48, now=None, limit=20, require_market=True):
    """Filter to the subject, cluster duplicate stories, score and order. Returns rows for the news card."""
    now = now or dt.datetime.now(dt.timezone.utc)
    cutoff = now - dt.timedelta(hours=hours)
    kept = []
    for it in items:
        if not in_window(it, cutoff, now):
            continue
        t = it["title"]
        tier = it.get("tier", 3)
        opinion = it.get("feed") not in ("sec_8k", "tmx") and bool(OPINION.search(t))      # 'Retirement of Treasury Shares' is a filing, not advice
        mat, kinds = materiality(t)
        text = t + " " + (it.get("summary") or "")[:200] if tier == 1 else t
        if subj.market:
            hit, label = subj.match(t, it.get("feed") or "")
            hit = min(hit, 2)
            if not hit and not (tier == 1 and it.get("feed") in OFFICIAL and mat > 0):
                if require_market:
                    continue
            label = ""
        else:
            if subj.equity and it.get("feed") == "sec_8k":
                # Generated from this issuer's filings, even for symbols such as ON or IT.
                confidence, label = Confidence.VERIFIED, ""
            else:
                confidence, label = subj.confidence(text, it.get("feed") or "")
            if confidence == Confidence.REJECT or (confidence == Confidence.CONTEXTUAL and tier > subj.amb_min_tier):
                continue
            hit = min(int(confidence), 2)
            issued = it.get("feed") in ("sec_8k", "tmx")
            if subj.equity and not issued and label == "" and news_standing.says_nothing(fold(t), tier, subj):
                continue                             # a quote page, a warrant, a trader's win
            if opinion:
                continue                             # listicles and buy/sell opinion are not news about the subject
            if tier == 1 and subj.official_kind and subj.official_kind not in kinds:
                continue
            if mat == 0 and not subj.equity and "release" in FEEDS.get(it.get("feed"), ("",) * 4)[3]:
                continue                             # a paid release counts for a theme only when something happened
            if hit == 1 and (mat == 0 or tier > 2):
                continue                             # a driver counts only when material and from a primary or press source
        kept.append(news_rank.candidate(it, hit, label, opinion, mat, kinds, subj.equity))
    rows = []
    for cluster in news_rank.clusters(kept):
        if mode != "monitor" and subj.market and cluster.lead.opinion:
            continue
        row = row_of(cluster, now, subj.market, subj.equity)
        if subj.equity:
            row["beside"] = company_standing(cluster, subj) != news_standing.NEWS
        rows.append(row)
    # Stable ties follow the deterministic cluster order, never feed completion order.
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    if mode != "monitor":
        # a company: what is no news about it never stands above what is, whatever its score
        rows.sort(key=lambda r: (not r.get("beside"), r["score"]), reverse=True)
    if subj.equity or mode != "monitor":
        # One sector driver per four company stories. Other subjects keep their top-ten cap.
        budget = min(sum(map(_direct, rows)) // 4, limit // 5) if subj.equity else len(rows)
        top_cap = 2 if subj.equity else 3
        out, drv = [], 0
        for r in rows:
            if not _direct(r):
                if drv >= budget or (drv >= top_cap and len(out) < 10):
                    continue
                drv += 1
            out.append(r)
        rows = out
    return rows[:limit]


def _window(hours):
    """Weekends add their hours: Monday morning still shows Friday's news."""
    now = dt.datetime.now(dt.timezone.utc)
    extra = sum(24 for i in range(1, 4) if (now - dt.timedelta(days=i)).weekday() >= 5 and i * 24 <= hours + 48)
    return hours + extra


def _sources(used, subj, rows=()):
    """The feeds read, those that supplied the lines shown first (the card header names the first few)."""
    shown: dict = {}
    for r in rows:
        shown[r.get("feed")] = shown.get(r.get("feed"), 0) + 1
    out = []
    for fid in sorted(used, key=lambda f: (-shown.get(f, 0), FEEDS[f][2] if f in FEEDS else 1, f)):
        if fid in FEEDS:
            label, url, tier, tags, home = FEEDS[fid]
            out.append(C.src(label, "company press releases" if "release" in tags else {1: "official release feed", 2: "headlines (RSS)", 3: "aggregated headlines"}[tier], home))
        elif fid == "gnews":
            out.append(C.src("Google News", "search: " + "; ".join(q for q, _, _ in subj.queries), "https://news.google.com/"))
        elif fid == "sec_8k":
            out.append(C.src("SEC", "Form 8-K and 6-K reports (issuer filings)", "https://www.sec.gov/edgar/search/"))
        elif fid == "tmx":
            out.append(C.src("TMX Money", "issuer news releases", "https://money.tmx.com/"))
        elif fid == "yahoo":
            out.append(C.src("Yahoo Finance", "ticker headline feed", "https://finance.yahoo.com/"))
    seen, uniq = set(), []
    for s in out:
        key = (s["name"], s["detail"])
        if key not in seen:
            seen.add(key)
            uniq.append(s)
    return uniq or [C.src("Terminal news", "no feed answered", "")]


def monitor_feeds():
    """What the market monitor reads: the wires, their sections, the authorities and the general press."""
    return WIRES + SECTIONS + OFFICIAL + ["bbc", "euronews", "gnews_business", "globe", "handelsblatt", "scmp"]


def news(subject="", symbol="", country="", mode="top", feeds="all", hours="", limit="", listing="", day="", **_):
    """The /x/news view. mode "top": ranked for the subject; "monitor": newest first, deduplicated (situation room);
    "themes": the market's news by theme (news_themes.py), for the market only.
    listing: the Yahoo suffix of a dashboard whose tickers carry none (Canada (TMX): RY -> RY.TO).
    day: the stories of one trading day of a company (news_days.py), when it was picked for this company."""
    symbol = (symbol or "").strip()
    suf = str(listing or "").strip(". ").upper()
    if suf and symbol and not symbol.startswith("^") and "=" not in symbol and not symbol.upper().endswith("." + suf):
        symbol = symbol.replace(" ", "-").replace(".", "-") + "." + suf          # TMX "BBD.B" is Yahoo "BBD-B.TO"
    if str(mode).lower() == "themes":
        import news_themes                       # it reads this module
        return news_themes.themes(hours)
    mode = "monitor" if str(mode).lower() == "monitor" else "top"
    subj = resolve(subject, symbol, country) if mode == "top" or subject not in ("", "market") else market_subject()
    if day and subj.equity:
        import news_days                         # it reads this module
        sym = subj.key.removeprefix("eq:")
        if news_days.picked(day, sym):
            return news_days.day_news(sym, news_days.picked(day, sym), mode)
    explicit = hours not in ("", None)
    adaptive = subj.equity and mode == "top" and not explicit
    try:
        hours = float(hours) if hours not in ("", None) else (24 if mode == "monitor" else 48)
    except ValueError:
        hours = 48
    hours = max(1.0, min(hours, 24 * 14))
    limit_default = limit in ("", None)
    try:
        limit = int(limit) if not limit_default else ((200 if subj.market else 80) if mode == "monitor" else 20)    # the page filters what it was given
    except ValueError:
        limit = 20
    feed_ids = subj.feeds
    queries = True
    if mode == "monitor":
        f = str(feeds or "all").lower()
        f = f if f in CHOICES else "all"
        # The subject picks the stories, the feeds choice picks what is read: only "all" adds Google News and Yahoo,
        # and an issuer's own filings are official.
        queries = f == "all" and not subj.market
        if f not in ("all", "official"):
            subj.primary = None
        if f in REGIONS and subj.market:
            subj.local = local_terms(subj.key, f)
        if f == "official":
            feed_ids = OFFICIAL
            if not (subj.equity and explicit):
                hours = max(hours, 24 * 7)
        elif f == "wires":
            feed_ids = WIRES + SECTIONS
        elif f in REGIONS:
            feed_ids = REGIONS[f][1]
            if not (subj.equity and explicit):
                hours = max(hours, 24 * 14 if f == "banks" else 24 * 7 if f in ("jp", "uk") else 96)       # supervisors publish weekly, regional desks slower than global wires
        elif subj.market:
            feed_ids = monitor_feeds()
    items, used = collect(subj, feed_ids, queries=queries and bool(subj.queries))
    # Apply literal company cutoffs to the same snapshot. Count distinct stories after filtering
    # and clustering, independent of small display limits. Weekend padding is for other subjects.
    windows = (48, 96, 168) if adaptive else (hours if subj.equity else _window(hours),)
    min_direct = 10 if limit_default else 3          # news of the company itself: a quiet name reaches further back, up to a week
    now = dt.datetime.now(dt.timezone.utc)
    for win in windows:
        rows = rank(subj, items, mode=mode, hours=win, now=now, limit=max(min_direct, limit) if adaptive else limit,
                    require_market=not (mode == "monitor" and str(feeds).lower() in ("official", "banks", *REGIONS)))
        if sum(not r.get("beside") for r in rows) >= min_direct:
            break
    rows = rows[:limit]
    out = {"results": rows, "order": "time" if mode == "monitor" else "rank", "subject": subj.name, "sources": _sources(used, subj, rows)}
    if not rows:
        out["empty"] = f"No material news on {subj.name} in the last {win:.0f} h." if not subj.market else f"No market news in the last {win:.0f} h."
        out["as_of_na"] = NO_HEADLINES
    return out
