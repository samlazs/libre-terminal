"""News for a private list of symbols (the page's "My list", POST /api/list-view/news in server.py; no /x/ route).

The list never leaves this computer as a list. What a source can see:
- the general press, regional and theme feeds: nothing (whole feeds, matched here);
- Yahoo, the SEC and TMX: one symbol per request, for at most ENRICH_MAX issuers an answer, as when a company page opens;
- Google News: at most one search an answer, naming one company.
Nothing here logs or saves the list: the state below lives in memory, one entry per symbol. (The data service's request log
on this computer shows each SEC or TMX request with its one symbol, as for a company page.) AI tools and MCP read /x/ views
only, so they cannot ask for it.
"""

import dataclasses
import datetime as dt
import math
import re
import threading
import time
import types
import urllib.parse

import composite as C
import news
import news_rank
from news_entities import Confidence

MAX_SYMBOLS = 25
ENRICH_MAX = 8                       # issuers whose own feeds are asked in one answer; the next answers take the others in turn
FRESH_S = 600                        # an issuer's own stories are asked again after this
MONITOR_H = {"official": 168, "banks": 336, **{r: 48 for r in news.REGIONS if r != "banks"}}      # as /x/news reads these feeds
KEEP_S = 3600                        # and used until this old while the others have their turn
_ISSUERS = C.LRUDict(300)               # symbol -> (monotonic time, stories, parts that failed)
_SEARCHED = C.LRUDict(300)              # symbol -> (monotonic time, stories): its last Google News search
_lock = threading.Lock()
_SYMBOL = re.compile(r"\^?[A-Z0-9][A-Z0-9&.=\-]{0,19}")
_KIND = {Confidence.VERIFIED: "exact", Confidence.STRONG: "name", Confidence.CONTEXTUAL: "context"}


def _name(sym):
    """The listing's name: from the quote cards' memory, else Yahoo's chart header (one symbol, asked once a week)."""
    with C._guard:
        hit = C._cache.get(("msym", sym))
    if hit and (hit[1] or {}).get("name"):
        return hit[1]["name"]

    def run():
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym, safe='')}?range=1d&interval=1d"
        j = C.fetch(url, provider="yahoo_chart", parse="json", timeout=8)
        meta = (((j.get("chart") or {}).get("result") or [{}])[0] or {}).get("meta") or {}
        return str(meta.get("longName") or meta.get("shortName") or "").strip()
    try:
        return C.cached(("news_name", sym), 7 * 86400, run)
    except C.CompositeError as e:
        C.partial_from(e, "company names")
        return ""


def subjects(symbols):
    """[(symbol, Subject)] for what has news of its own; an index or a currency without a theme has none."""
    def one(sym):
        subj = news.resolve(symbol=sym) if re.search(r"[\^=]|-USD$", sym) else news.equity_subject(sym, prof={"name": _name(sym)})
        return None if subj.market or (subj.equity and re.search(r"=|-USD$", sym)) else subj
    futures = [(s, news._submit(one, s)) for s in symbols]
    out = []
    for sym, fut in futures:
        try:
            subj = fut.result(timeout=max(0.1, C.time_left(12.0)))
        except Exception:  # noqa: BLE001 - too slow: the ticker still works without the name
            C.note_partial(["company names"])
            subj = None if re.search(r"[\^=]|-USD$", sym) else news.equity_subject(sym, prof={})
        if subj:
            out.append((sym, subj))
    return out


def _own_stories(subj):
    """(an issuer's Yahoo stories and filings or releases, the parts that failed)."""
    failed = []
    token = C._PARTIAL_NOTES.set(failed)
    try:
        items = news._yahoo_ticker(subj.key.removeprefix("eq:"))
        return items + (subj.primary() if subj.primary else []), failed
    finally:
        C._PARTIAL_NOTES.reset(token)


def _filings(subj):
    failed = []
    token = C._PARTIAL_NOTES.set(failed)
    try:
        return (subj.primary() if subj.primary else []), failed
    finally:
        C._PARTIAL_NOTES.reset(token)


def _enrich(issuers, official):
    """Ask the feeds of the issuers whose turn it is. Returns a function that waits for them and answers
    ({symbol: stories}, how many issuers have not had their turn yet)."""
    now = time.monotonic()
    ask = _filings if official else _own_stories
    with _lock:
        held = {s: _ISSUERS.get((s, official)) for s, _ in issuers}
        due = [p for p in issuers if not held[p[0]] or held[p[0]][2] or now - held[p[0]][0] >= FRESH_S]
        due.sort(key=lambda p: held[p[0]][0] if held[p[0]] else -math.inf)        # never asked first, then the oldest
    futures = [(s, news._submit(ask, subj)) for s, subj in due[:ENRICH_MAX]]

    def finish():
        for sym, fut in futures:
            try:
                items, failed = fut.result(timeout=max(0.1, C.time_left(12.0)))
            except Exception:  # noqa: BLE001 - one slow issuer never takes the answer with it
                C.note_partial(["some company feeds"])
                continue
            with _lock:
                held[sym] = _ISSUERS[(sym, official)] = (now, items, failed)
        out, waiting = {}, 0
        for sym, _ in issuers:
            hit = held[sym]
            if hit and now - hit[0] < KEEP_S:
                out[sym] = hit[1]
                C.note_partial(hit[2])
            else:
                waiting += 1
        return out, waiting
    return finish


def _search(issuers, covered):
    """({symbol: stories}, the searches behind them) from one Google News search an answer at most: a listing outside the U.S. nobody wrote about in the
    feeds read so far, each in its turn, in its home edition."""
    now = time.monotonic()
    with _lock:
        held = {s: _SEARCHED.get(s) for s, _ in issuers}
    away = [p for p in issuers if p[1].home != "us" and p[0] not in covered and not (held[p[0]] and now - held[p[0]][0] < 900)]
    if away:
        sym, subj = min(away, key=lambda p: held[p[0]][0] if held[p[0]] else -math.inf)
        # The turn counts even when Google refuses, so one listing cannot keep the others waiting.
        found, _ = news.collect(types.SimpleNamespace(primary=None, equity=False, queries=subj.queries[:1]), [])
        held[sym] = (now, found or (held[sym] or (0, []))[1])
        with _lock:
            _SEARCHED[sym] = held[sym]
    kept = {s: h[1] for s, h in held.items() if h and now - h[0] < KEEP_S}
    return kept, [subj.queries[0] for s, subj in issuers if s in kept]


def match(listed, items, cutoff, now):
    """Candidates for clustering, each with the symbols its headline is about: {symbol: how it matched}."""
    out = []
    for it, owner in items:
        if not news.in_window(it, cutoff, now) or news.OPINION.search(it["title"]):
            continue
        tier, title = it.get("tier", 3), it["title"]
        text = title + " " + (it.get("summary") or "")[:200] if tier == 1 else title
        hits = {}
        for sym, subj in listed:
            if owner == sym and it.get("feed") == "sec_8k":
                hits[sym] = Confidence.VERIFIED                       # written from this issuer's own filing list
                continue
            confidence, _ = subj.confidence(text, it.get("feed") or "")
            if confidence >= Confidence.STRONG or (confidence == Confidence.CONTEXTUAL and tier <= subj.amb_min_tier):
                hits[sym] = confidence
        if not hits:
            continue
        mat, kinds = news.materiality(title)
        story = news_rank.candidate(it, 2, "", False, mat, kinds, True)
        # Two companies' results can share every other word: a cluster holds stories about the same companies only.
        out.append((dataclasses.replace(story, subject=" ".join(sorted(hits))), hits))
    return out


def rows_for(found, now, mode, limit, companies):
    hits_of = {id(story.item): hits for story, hits in found}
    rows = []
    for cluster in news_rank.clusters([story for story, _ in found]):
        hits = {}
        for story in [cluster.lead, *cluster.representatives.values()]:
            for sym, confidence in hits_of[id(story.item)].items():
                hits[sym] = max(hits.get(sym, confidence), confidence)
        row = news.row_of(cluster, now, company=bool(companies & set(hits)))
        row["matched_symbols"] = sorted(hits, key=lambda s: (-hits[s], s))
        row["match_kind"] = _KIND[max(hits.values())]
        rows.append(row)
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    if mode == "monitor":
        return rows[:limit]
    rows.sort(key=lambda r: r["score"], reverse=True)
    # Each company's best story first, so one busy name cannot fill the card; then the rest by score.
    first, rest, seen = [], [], set()
    for r in rows:
        new = set(r["matched_symbols"]) - seen
        (first if new else rest).append(r)
        seen |= new
    return (first + rest)[:limit]


def list_news(symbols="", mode="top", feeds="all", hours=""):
    """News about the listed companies, in the shape of /x/news plus matched_symbols, match_kind, coverage, partial, window_hours."""
    given = C._syms(symbols, 500)
    asked = [s for s in given[:MAX_SYMBOLS] if _SYMBOL.fullmatch(s)]
    if not asked:
        raise C.CompositeError("This list has no symbols the news can follow.", kind="input")
    listed = subjects(asked)
    if not listed:
        return {"results": [], "order": "rank", "subject": "My list", "empty": "This list holds only indices or currencies. Choose a subject to read their news.",
                "as_of_na": news.NO_HEADLINES}
    mode = "monitor" if str(mode).lower() == "monitor" else "top"
    f = str(feeds or "all").lower()
    f = f if f in news.CHOICES else "all"
    if f == "official":
        feed_ids = news.OFFICIAL
    elif f == "wires":
        feed_ids = news.WIRES + news.SECTIONS
    elif f in news.REGIONS:
        feed_ids = news.REGIONS[f][1]
    else:
        feed_ids = list(dict.fromkeys(news.WIRES + news.SECTIONS + [x for _, subj in listed for x in subj.feeds]))
    issuers = [(s, subj) for s, subj in listed if subj.equity]
    finish = _enrich(issuers if f in ("all", "official") else [], f == "official")
    # Read here, not in the news pool: collect() waits for that pool's workers.
    items, used = news.collect(types.SimpleNamespace(primary=None, equity=False, queries=[]), feed_ids, queries=False)
    own, waiting = finish()
    queries = []
    try:
        explicit = float(hours) if hours not in ("", None) else None
    except ValueError:
        explicit = None
    now = dt.datetime.now(dt.timezone.utc)
    windows = (max(1.0, min(explicit, 24 * 14)),) if explicit and math.isfinite(explicit) else (MONITOR_H.get(f, 24),) if mode == "monitor" else (48, 96, 168)
    pool = [(it, "") for it in items] + [(it, s) for s, got in own.items() for it in got]
    widest = now - dt.timedelta(hours=windows[-1])
    found = match(listed, pool, widest, now)
    if f == "all":
        searched, queries = _search(issuers, {s for _, hits in found for s in hits})
        more = [(it, s) for s, got in searched.items() for it in got]
        found += match(listed, more, widest, now)
        pool += more
    limit = 80 if mode == "monitor" else 20
    for win in windows:
        cutoff = now - dt.timedelta(hours=win)
        rows = rows_for([p for p in found if p[0].date >= cutoff], now, mode, limit, {s for s, _ in issuers})
        if len(rows) >= 3:
            break
    if waiting:
        C.note_partial([f"the company feeds of {waiting} listed names"])
    missing = C._PARTIAL_NOTES.get() or []
    used = used | {it["feed"] for it, _ in pool if it.get("feed")}
    out = {"results": rows, "order": "time" if mode == "monitor" else "rank", "subject": "My list",
           "sources": news._sources(used, types.SimpleNamespace(queries=queries), rows),
           "window_hours": win, "partial": bool(missing),
           "coverage": {"symbols": len(given), "followed": len(listed), "own_feeds": len(own), "waiting": waiting,
                        "with_news": len({s for r in rows for s in r["matched_symbols"]}), "over_limit": max(0, len(given) - MAX_SYMBOLS),
                        "without_news_source": [s for s in given[:MAX_SYMBOLS] if s not in {k for k, _ in listed}]}}
    if not rows:
        out["empty"] = f"No news about the companies on this list in the last {f'{win:.0f} h' if win < 72 else f'{win / 24:.0f} days'}."
        out["as_of_na"] = news.NO_HEADLINES
    return out
