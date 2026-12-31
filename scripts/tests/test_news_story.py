"""News rows and the market's news by theme (terminal/news_story.py, news_themes.py), offline."""

import datetime as dt
from unittest.mock import patch
from urllib.parse import unquote

from _common import check, done

import composite as C
import news
import news_story as S
import news_themes as T
from composite.markets import contracts

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 23, 18, 0, tzinfo=UTC)


def item(title, feed="bloomberg", tier=2, hours_ago=1.0, publisher="Bloomberg", **kw):
    return {"title": title, "url": "https://x.test/" + str(abs(hash((title, publisher)))), "date": NOW - dt.timedelta(hours=hours_ago), "publisher": publisher, "tier": tier, "feed": feed, "summary": "", **kw}


def row(*items, **kw):
    return news.rank(news.market_subject(), list(items), mode="monitor", hours=48, now=NOW, limit=9, **kw)[0]


# ---- a repeated story opens to its sources, with links that are http(s) only
r = row(item("Stocks fall as Fed raises rates again", publisher="Bloomberg", hours_ago=3), item("Stocks fall as Fed raises rates again", publisher="Reuters", hours_ago=2, url="javascript:alert(1)"))
check([p["name"] for p in r["publishers"]] == ["Bloomberg", "Reuters"] or [p["name"] for p in r["publishers"]] == ["Reuters", "Bloomberg"], "both sources are listed")
check({p["name"]: bool(p["url"]) for p in r["publishers"]} == {"Bloomberg": True, "Reuters": False}, "a javascript: address is dropped")
check(row(item("Stocks fall on Fed", url="javascript:alert(1)"))["url"] == "", "nor is it the story's own link")
for bad in ("//evil.test/x", "data:text/html,x", "https://", "ftp://x.test/", None, "http:// x"):
    check(S.http_url(bad) == "", f"{bad!r} is not a web address")
check(S.http_url(" https://a.test/b ") == "https://a.test/b", "a web address")
check(r["themes"][:1] == ["rates"] and r["companies"] == [] and r["kind"] == "press" and r["time_known"] and "day" not in r, "theme, type, time")

# ---- types
for feed, tier, want in (("fed", 1, "official"), ("sec_8k", 1, "filing"), ("tmx", 1, "release"), ("prn_tech", 3, "release"), ("gnews", 3, "press"), ("gnews", 1, "official"), ("ft", 2, "press")):
    check(S.kind_of({"feed": feed, "tier": tier}) == want, f"{feed}: {want}")

# ---- a story without a time says so; its day is the source's own
at = lambda feed, *a, **kw: S.day_only({"feed": feed, "tier": 1, "date": dt.datetime(*a, tzinfo=UTC), **kw})  # noqa: E731
check(at("snb", 2026, 12, 21, 23, 0) == "2026-12-22", "midnight in Zurich is the 22nd without a time")
check(at("snb", 2026, 12, 22, 8, 0) == "" and at("bloomberg", 2026, 12, 22, 0, 0) == "", "a real time, also a wire's at midnight")
check(at("gnews", 2026, 11, 17, 8, 0) == "2026-11-17" and at("gnews", 2026, 7, 17, 7, 0) == "2026-07-17", "Google's midnight, winter and summer")
check(at("sec_8k", 2026, 12, 22, 12, 0, time_known=False) == "2026-12-22" and at("sec_8k", 2026, 12, 22, 12, 0, time_known=True) == "", "a filing without an acceptance time")
filed = news.filing_items("ZZZ", [{"report_type": "8-K", "items": "2.02", "filing_date": "2026-12-22", "filing_detail_url": "https://sec.test/i", "report_url": "https://sec.test/doc.htm"}])[0]
check(filed["time_known"] is False and filed["document"] == "https://sec.test/doc.htm", "EDGAR without a time; the document behind the filing")

# ---- summaries: the feed's own words, short, never a repeat of the headline
check(S.summary_of(item("A", summary="<b>")) == "" and S.summary_of(item("Same words here", summary="Same words here and then nothing that is new at all")) == "", "nothing to add")
check(S.summary_of(item("A", feed="gnews", summary="A list of links from Google News about the story")) == "", "Google News lists links")
long = S.summary_of(item("A", summary="word " * 80))
check(len(long) <= S.SUMMARY_MAX + 1 and long.endswith("word…"), "cut at a word")

# ---- themes: the one named first
check(S.themes_of("10-year Treasury yield rises above 5.03% as inflation remains elevated") == ["rates", "macro"], "rates, then macro")
check(S.themes_of("How the U.S. Blockade Has Crushed Iran’s Oil Exports")[:1] in (["energy"], ["geopolitics"]) and S.themes_of("Retailers open late") == [], "none is said as none")

# ---- by theme: each story in one place
STORIES = [
    ("S&P 500 gains, shaking off a hot inflation report, as markets look to a year-end rebound", "markets"),
    ("Dow, S&P 500, Nasdaq: US-Börsen uneinheitlich", "markets"),
    ("S&P lowers Nvidia’s credit rating over management oversight failures", "companies"),
    ("Altria and Japan Tobacco make final bid to buy Imperial Brands", "companies"),
    ("Bostic Says Fed Could Hike Rates 2-3 More Times", "rates"),
    ("U.S. reports unrevised GDP growth of 4.3% in third quarter", "macro"),
    ("Chip stocks fall after House passes bill tightening AI export controls", "tech"),
    ("Oil prices slip as Saudi crude exports hit an eight-month high", "energy"),
    ("Rare-earth stocks surge as China weighs mineral-export ban", "geopolitics"),
    ("Private Credit Lenders Brace for More Defaults", "credit"),
]
found = T.grouped([item(t, hours_ago=1 + i / 10) for i, (t, _) in enumerate(STORIES)] + [
    item("Economic calendar: GDP, inflation data, new-home sales"), item("5 stocks to buy now as rates fall"), item("A bakery in Leeds wins a prize"),
    item("Bitcoin's four-year cycle faces a major test in 2027 as rate hikes, quantum concerns challenge institutional demand"), item("HashKey and HKUST Unveil 2027 Digital Asset Outlook Using 480 AI Agents"),
    item("‘Jarring’ new forecast shows Social Security’s insolvency arriving even earlier"),
    item("SEC Charges Adviser With Fraud", feed="sec", tier=1, publisher="SEC"), item("Stocks fall as inflation climbs", hours_ago=30)], NOW, 24)
for title, want in STORIES:
    where = [k for k, rows in found.items() if any(x["title"] == title for x in rows)]
    check(where == [want], f"{title!r}: {where} is not {want}")
check(sum(map(len, found.values())) == len(STORIES), "a standing page, advice, an off-topic line, an enforcement notice and an old story are left out; so are digital coins and public pensions, which are no theme here")
check([T.window(dt.datetime(2026, 12, d, tzinfo=UTC)) for d in (18, 19, 20, 21, 22)] == [24, 24, 48, 72, 24], "Friday's news still stands on Sunday and Monday")

with patch.object(news, "collect", return_value=([item(t, date=dt.datetime.now(UTC) - dt.timedelta(minutes=5)) for t, _ in STORIES], {"bloomberg"})):
    out = C.dispatch("news", {"mode": "themes", "subject": "market"})
check(out["order"] == "theme" and [s["key"] for s in out["sections"]] == list(T.SECTIONS) and all(x["section"] in T.SECTIONS for x in out["results"]), "the answer names its sections")
with patch.object(news, "collect", return_value=([], set())):
    out = C.dispatch("news", {"mode": "themes"})
check(out["results"] == [] and "No market news" in out["empty"], "nothing found is said")

# ---- moves: percent, basis points for a yield; a future counts from the settlement of its own contract (test_contracts.py)
T0 = int(dt.datetime.now(UTC).timestamp())


def quote(url, **_):
    if "/spark?" in url:
        asked.append(url)
        front = [m for m in unquote(url.split("symbols=")[1].split("&")[0]).split(",")][:3]          # GC=F stands at the second month
        return {s: {"timestamp": [T0 - 4 * 86400, T0], "close": c} for s, c in zip(front, ([3500.0, 3600.0], [3500.0, 3580.0], [3564.0, 3600.0]), strict=True)}
    sym = url.split("/chart/")[1].split("?")[0]
    asked.append(url)
    price, prev, at, bar = {"AAPL": (103.0, 100.0, T0, T0), "%5ETNX": (5.024, 5.01, T0, T0), "NATH": (90.0, 90.0, T0 - 60 * 86400, T0 - 60 * 86400)}.get(sym) or (None, None, 0, 0)
    return {"chart": {"result": [{"meta": {"regularMarketPrice": price, "chartPreviousClose": prev, "regularMarketTime": at, "gmtoffset": -18000}, "timestamp": [bar]}]}}


asked, DAY = [], dt.datetime.fromtimestamp(T0 - 18000, UTC).date().isoformat()
C._cache.clear()
with patch.object(C, "fetch", side_effect=quote), patch.object(C, "history", side_effect=AssertionError("the data service logs and stores the symbols it is asked for")):
    out = T.moves("AAPL,^TNX,ZZZZ,GC=F,NATH")["results"]
check([(m["symbol"], round(m["chg_pct"] or 0, 4), m["chg_bp"], m["as_of"]) for m in out] == [("AAPL", 0.03, None, DAY), ("^TNX", 0, 1.4, DAY), ("GC=F", 0.0101, None, contracts.session_day(T0))], f"moves, none for a listing last priced two months ago: {out}")
check(len(asked) == 5 and all("/spark?symbols=GC%3DF%2CGC" in u for u in asked if "," in u or "%2C" in u) and not any(s in u for u in asked if "spark" in u for s in ("AAPL", "TNX", "ZZZZ", "NATH")), "a private list is never one request: each symbol is asked alone")
check(not news.QUOTE_PAGE.search("SEC warns on contingent income notes after fraud") and not news.QUOTE_PAGE.search("Barrier Notes Marked Down")
      and news.QUOTE_PAGE.search("Royal Bank of Canada Capped Point to Point Buffer Note ACDIFXX (ACDIFXX)"), "a structured note's page is no news; a story about such notes is")
check("moves" not in C.ROUTES, "a private list's moves are asked by POST only: no address carries the symbols")

done("test_news_story")
