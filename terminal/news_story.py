"""What a news line says about its story besides the headline: themes, companies, type, sources, a short summary, and whether it has a time.

Every value comes from the headline or the feed; nothing is scored or guessed. The page filters and links on these fields (static/news.js)."""

import datetime as dt
import functools
import re
from zoneinfo import ZoneInfo

import news_companies

THEMES = ["rates", "macro", "tech", "energy", "geopolitics", "credit"]
SUMMARY_MAX = 280
# The clock an official feed or Google keeps: midnight there is a date without a time
CLOCK = {"us": "America/New_York", "ea": "Europe/Berlin", "uk": "Europe/London", "jp": "Asia/Tokyo", "ca": "America/Toronto", "ch": "Europe/Zurich", "se": "Europe/Stockholm"}
GOOGLE_CLOCK = "America/Los_Angeles"


def http_url(url):
    """The address when it is a plain http(s) one, else ''."""
    url = str(url or "").strip()
    return url if re.match(r"https?://[^\s/]", url, re.I) else ""


@functools.lru_cache(None)
def _subjects():
    import news                                       # news.py reads this module
    return {key: news.topic_subject(key) for key in THEMES}


def themes_of(title, feed=""):
    """The themes a headline is about, the one it names first at the front."""
    found = []
    for n, (key, subj) in enumerate(_subjects().items()):
        if not subj.match(title, feed)[0]:
            continue
        starts = [m.start() for m in (rx.search(title) for rx in (subj.rx, subj.rx_case, subj.amb) if rx) if m]
        found.append((min(starts, default=len(title)), n, key))
    return [key for _, _, key in sorted(found)]


def kind_of(item):
    """filing, release (a company's own words), official (central banks, statistics, regulators) or press."""
    import news
    feed = item.get("feed") or ""
    tags = news.FEEDS.get(feed, ("",) * 3 + ((),))[3]
    if feed == "sec_8k":
        return "filing"
    if feed == "tmx" or "release" in tags:
        return "release"
    return "official" if "official" in tags or item.get("tier") == 1 else "press"


def day_only(item):
    """The date ('2026-12-22') of a story whose source gives no time, else ''."""
    import news
    when = item.get("date")
    if when is None:
        return ""
    if item.get("time_known") is False:
        return when.date().isoformat()
    feed = item.get("feed") or ""
    tags = news.FEEDS.get(feed, ("",) * 3 + ((),))[3]
    clocks = [GOOGLE_CLOCK] if feed in ("gnews", "gnews_business") else ["UTC", *(z for t, z in CLOCK.items() if t in tags)] if "official" in tags else []
    for zone in clocks:
        local = when.astimezone(ZoneInfo(zone))
        if local.time() == dt.time(0):
            return local.date().isoformat()
    return ""


def summary_of(item):
    """The feed's own short summary; '' when it only repeats the headline or lists links (Google News)."""
    text = re.sub(r"\s+", " ", str(item.get("summary") or "")).strip()
    if (item.get("feed") or "").startswith("gnews") or len(text) < 40 or text.casefold().startswith(item["title"].casefold()[:60]):
        return ""
    if len(text) <= SUMMARY_MAX and text[-1] in ".!?…\"”'’)":
        return text
    cut = text[:SUMMARY_MAX].rsplit(" ", 1)[0].rstrip(" ,;:-–—")
    return cut + "…"


def sources_of(cluster):
    """[{name, title, url, date}] of every source that carries the story, the shown one first."""
    lead, seen, out = cluster.lead.item, set(), []
    for it in [lead, *(c.item for c in sorted(cluster.representatives.values(), key=lambda c: c.date))]:
        name = it["publisher"]
        if name.casefold() in seen:
            continue
        seen.add(name.casefold())
        day = day_only(it)
        out.append({"name": name, "title": it["title"], "url": http_url(it.get("url")), "date": day or it["date"].astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out[:12]


def details(cluster, extra=()):
    """The added fields of a news row. extra: symbols the story is known to be about (a company's own filing)."""
    lead = cluster.lead.item
    day = day_only(lead)
    symbols = news_companies.named(lead["title"], extra)
    out = {"kind": kind_of(lead), "themes": themes_of(lead["title"], lead.get("feed") or ""), "summary": summary_of(lead), "publishers": sources_of(cluster),
           "companies": [{"symbol": s, "name": news_companies.company_name(s) or s} for s in symbols], "time_known": not day}
    if day:
        out["day"] = day
    if http_url(lead.get("document")):
        out["document"] = lead["document"]
    return out
