"""News for a private list of symbols (the page's "My list", POST /api/list-view/news in server.py; no /x/ route).

The list never leaves this computer as a list. What a source can see:
- the general press, regional and theme feeds: nothing (whole feeds, matched here);
- Yahoo, the SEC and TMX: one company per request, for at most ENRICH_MAX issuers an answer, as when a company page opens;
- Yahoo's chart header: one symbol per request, once a week for each listed company whose name is not known here yet;
- Yahoo's chart header again for the moves beside the stories (news_themes.moves): one symbol per request, kept in memory;
- Google News: at most one search an answer, naming one company.
Nothing here logs or saves the list: the state below lives in memory, one entry per symbol. Filings and releases are read from the
SEC and TMX directly, not through the data service, whose log and response cache on disk would name the companies. AI tools and
MCP read /x/ views only, so they cannot ask for it.
"""

import dataclasses
import datetime as dt
import json
import math
import re
import sys
import threading
import time
import types
import urllib.parse

import composite as C
import news
import news_rank
import news_standing
from composite.equity import sec_events
from news_entities import Confidence, fold

MAX_SYMBOLS = 25
ENRICH_MAX = 8                       # issuers whose own feeds are asked in one answer; the next answers take the others in turn
FRESH_S = 600                        # an issuer's own stories are asked again after this
MONITOR_H = {"official": 168, "banks": 336, **{r: 48 for r in news.REGIONS if r != "banks"}}      # as /x/news reads these feeds
KEEP_S = 3600                        # and used until this old while the others have their turn
WAIT_S = 8.0                         # for all the issuers of an answer together, not for each
RETRY_S = 60                         # a source that failed for an issuer is asked about it again after this
_ISSUERS = C.LRUDict(600)               # (symbol, "yahoo" or "filings") -> Turn
_SEARCHED = C.LRUDict(300)              # symbol -> Turn: its last Google News search
# Its own workers: a filing source that hangs must not hold the ones every news card shares.
_filing_pool = C.SharedPool(max_workers=4, thread_name_prefix="list-filings")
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
    """[(symbol, Subject)] for what has news of its own; an index or a currency without a theme has none, and is asked nowhere."""
    companies = [s for s in symbols if not re.search(r"[\^=]|-USD$", s)]
    futures = {s: news._submit(_name, s) for s in companies}
    deadline = time.monotonic() + C.time_left(WAIT_S)
    out = []
    for sym in symbols:
        if sym in news.SYMBOL_THEMES:
            out.append((sym, news.resolve(symbol=sym)))
        elif sym in futures:
            try:
                name = futures[sym].result(timeout=max(0.05, deadline - time.monotonic()))
            except Exception:  # noqa: BLE001 - too slow: the ticker still works without the name
                C.note_partial(["company names"])
                name = ""
            out.append((sym, news.equity_subject(sym, prof={"name": name})))
    return out


@dataclasses.dataclass
class Turn:
    asked: float                         # monotonic: when this issuer was last asked
    read: float                          # and when it last answered
    items: list
    failed: list                         # what is missing from the answer


LABEL = {"yahoo": "Yahoo Finance company news", "filings": "company filings and releases"}


TMX_NEWS = """query getNews($symbol: String!, $page: Int!, $limit: Int!, $locale: String!) {
  news: getNewsForSymbol(symbol: $symbol, page: $page, limit: $limit, locale: $locale) { headline datetime source newsid }
}"""


def _sec_filings(sym):
    """The company's latest 8-Ks, or 6-Ks of a foreign company, from its own submissions file at the SEC."""
    cik = sec_events.cik_for(sym)
    if not cik:
        return []
    recent = (sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json").get("filings") or {}).get("recent") or {}
    rows = []
    docs, said = (recent.get(k) or [""] * len(recent.get("form") or []) for k in ("primaryDocument", "primaryDocDescription"))
    for form, items, accepted, filed, acc, doc, desc in zip(*(recent.get(k) or [] for k in ("form", "items", "acceptanceDateTime", "filingDate", "accessionNumber")), docs, said, strict=False):
        if form in ("8-K", "8-K/A", "6-K", "6-K/A"):
            at = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
            rows.append({"report_type": form, "items": items, "accepted_date": accepted, "filing_date": filed, "accession_number": acc, "report_url": at + doc,
                         "primary_doc_description": desc, "filing_detail_url": f"{at}{acc}-index.htm"})
    return news.filing_items(sym, rows[:12])


def _tmx_releases(sym):
    body = {"operationName": "getNews", "query": TMX_NEWS, "variables": {"symbol": sym.replace("-", "."), "page": 1, "limit": 15, "locale": "en"}}
    got = C.fetch("https://app-money.tmx.com/graphql", parse="json", timeout=8, ua=C.BROWSER_UA, data=json.dumps(body).encode(),
                  headers={"Content-Type": "application/json", "Origin": "https://money.tmx.com", "Referer": "https://money.tmx.com/", "locale": "en"})
    if got.get("errors") or not isinstance(got.get("data"), dict):
        raise C.CompositeError("TMX answered without data", kind="upstream")
    return news.release_items([{"title": r.get("headline"), "date": r.get("datetime"), "source": r.get("source"),
                                "url": f"https://money.tmx.com/en/news/{r.get('newsid')}"} for r in got["data"].get("news") or []])


def _filings(subj):
    base = news._split_symbol(subj.key.removeprefix("eq:"))[0]
    read, what = (_tmx_releases, "TMX issuer releases") if subj.home == "ca" else (_sec_filings, "SEC company filings")
    try:
        return C.cached(("list_filings", subj.home, base), 900, lambda: read(base))
    except Exception as e:  # noqa: BLE001 - one source down never takes the answer with it
        C.partial_from(e, what)
        print(f"[news] list filings failed: {type(e).__name__}", file=sys.stderr)       # no symbol: stderr is kept in a log
        return []


def _ask(part, subj):
    """(one part of an issuer's own stories, what failed)."""
    failed = []
    token = C._PARTIAL_NOTES.set(failed)
    try:
        return (news._yahoo_ticker(subj.key.removeprefix("eq:")) if part == "yahoo" else _filings(subj)), failed
    finally:
        C._PARTIAL_NOTES.reset(token)


def _turn(now, items, failed, before):
    """What to keep of an answer: a source that failed leaves the stories it gave before, at their own age."""
    if failed and not items and before:
        return Turn(now, before.read, before.items, failed)
    return Turn(now, now, items, failed)


def _enrich(issuers, official):
    """Ask the feeds of the issuers whose turn it is. Returns a function that waits for them and answers
    ({symbol: stories}, how many issuers have not had their turn yet)."""
    now = time.monotonic()
    parts = {s: [p for p in ("yahoo", "filings") if (p == "filings" and subj.primary) or (p == "yahoo" and not official)] for s, subj in issuers}
    issuers = [(s, subj) for s, subj in issuers if parts[s]]
    with _lock:
        held = {(s, p): _ISSUERS.get((s, p)) for s, _ in issuers for p in parts[s]}

    def due(key):
        turn = held[key]
        return turn is None or now - turn.asked >= (RETRY_S if turn.failed else FRESH_S)

    def last(sym):
        return min(held[sym, p].asked if held[sym, p] else -math.inf for p in parts[sym])
    turns = sorted((i for i in issuers if any(due((i[0], p)) for p in parts[i[0]])), key=lambda i: last(i[0]))[:ENRICH_MAX]   # never asked first, then the oldest
    futures = [((s, p), news._submit(_ask, p, subj) if p == "yahoo" else _filing_pool.submit(_ask, p, subj))
               for p in ("yahoo", "filings") for s, subj in turns if p in parts[s] and due((s, p))]

    def finish():
        deadline = time.monotonic() + C.time_left(WAIT_S)
        for key, fut in futures:
            before = held[key]
            try:
                items, failed = fut.result(timeout=max(0.05, deadline - time.monotonic()))
            except Exception:  # noqa: BLE001 - one slow source never takes the answer with it; its turn counts, so the others get theirs
                fut.cancel()
                items, failed = [], [LABEL[key[1]]]
            turn = _turn(now, items, failed, before)
            with _lock:
                newest = _ISSUERS.get(key)
                if newest is None or newest.asked <= now:       # another card may have asked since
                    _ISSUERS[key] = turn
            held[key] = turn
        out, waiting = {}, 0
        for sym, _ in issuers:
            got = [held[sym, p] for p in parts[sym]]
            fresh = [t for t in got if t and now - t.read < KEEP_S]
            if len(fresh) < len(got):
                waiting += 1
            if any(got):
                out[sym] = [it for t in fresh for it in t.items]
                for t in filter(None, got):
                    C.note_partial(t.failed)
        return out, waiting
    return finish


def _search(issuers, covered, own):
    """({symbol: stories}, the searches behind them) from one Google News search an answer at most: a listing outside the U.S. nobody
    wrote about in the shared feeds or its own (own: read so far), each in its turn, in its home edition."""
    now = time.monotonic()
    with _lock:
        held = {s: _SEARCHED.get(s) for s, _ in issuers}
    away = [p for p in issuers if p[1].home != "us" and p[0] not in covered and p[0] in own and not (held[p[0]] and now - held[p[0]].asked < 900)]
    if away:
        sym, subj = min(away, key=lambda p: held[p[0]].asked if held[p[0]] else -math.inf)
        # The turn counts even when Google refuses, so one listing cannot keep the others waiting.
        failed = []
        token = C._PARTIAL_NOTES.set(failed)
        try:
            found, _ = news.collect(types.SimpleNamespace(primary=None, equity=False, queries=subj.queries[:1]), [])
        finally:
            C._PARTIAL_NOTES.reset(token)
        held[sym] = _turn(now, found, failed, held[sym])
        with _lock:
            _SEARCHED[sym] = held[sym]
    for sym, turn in held.items():
        if turn and turn.failed and sym not in covered:         # said until the search has been answered, not only in the answer that asked
            C.note_partial(turn.failed)
    kept = {s: news.name_publishers(h.items, own.get(s, [])) for s, h in held.items() if h and now - h.read < KEEP_S}
    return kept, [subj.queries[0] for s, subj in issuers if s in kept]


def match(listed, items, cutoff, now):
    """Candidates for clustering, each with the symbols its headline is about: {symbol: how it matched}."""
    out = []
    for it, owner in items:
        if not news.in_window(it, cutoff, now) or it.get("feed") != "sec_8k" and news.OPINION.search(it["title"]):
            continue
        tier, title = it.get("tier", 3), it["title"]
        text = title + " " + (it.get("summary") or "")[:200] if tier == 1 else title
        hits = {}
        for sym, subj in listed:
            if owner == sym and it.get("feed") == "sec_8k":
                hits[sym] = Confidence.VERIFIED                       # written from this issuer's own filing list
                continue
            confidence, _ = subj.confidence(text, it.get("feed") or "")
            if (confidence >= Confidence.STRONG or (confidence == Confidence.CONTEXTUAL and tier <= subj.amb_min_tier)) and not (
                    subj.equity and it.get("feed") not in ("sec_8k", "tmx") and news_standing.says_nothing(fold(title), tier, subj)):
                hits[sym] = confidence
        if not hits:
            continue
        mat, kinds = news.materiality(title)
        story = news_rank.candidate(it, 2, "", False, mat, kinds, True)
        # Two companies' results can share every other word: a cluster holds stories about the same companies only.
        out.append((dataclasses.replace(story, subject=" ".join(sorted(hits)), about=frozenset(hits)), hits))
    return out


def rows_for(found, now, mode, limit, companies, listed=()):
    hits_of = {id(story.item): hits for story, hits in found}
    rows, by_symbol = [], {sym: subj for sym, subj in listed if subj.equity}
    for cluster in news_rank.clusters([story for story, _ in found]):
        hits = {}
        for story in [cluster.lead, *cluster.representatives.values()]:
            for sym, confidence in hits_of[id(story.item)].items():
                hits[sym] = max(hits.get(sym, confidence), confidence)
        row = news.row_of(cluster, now, company=bool(companies & set(hits)))
        row["beside"] = bool(hits) and all(sym in by_symbol and news.company_standing(cluster, by_symbol[sym]) != news_standing.NEWS for sym in hits)
        row["matched_symbols"] = sorted(hits, key=lambda s: (-hits[s], s))
        row["match_kind"] = _KIND[max(hits.values())]
        rows.append(row)
    rows.sort(key=lambda r: r["updated_at"], reverse=True)
    if mode == "monitor":
        return rows[:limit]
    rows.sort(key=lambda r: (not r["beside"], r["score"]), reverse=True)        # news of a company before talk about it (news_standing.py)
    # Each company's best story first, so one busy name cannot fill the card; then the rest by score.
    first, rest, seen = [], [], set()
    for r in rows:
        new = set() if r["beside"] else set(r["matched_symbols"]) - seen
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
        return {"results": [], "order": "rank", "subject": "My list", "window_hours": None, "partial": False,
                "coverage": {"symbols": len(given), "followed": 0, "own_feeds": 0, "waiting": 0, "with_news": 0,
                             "over_limit": max(0, len(given) - MAX_SYMBOLS), "without_news_source": given[:MAX_SYMBOLS]}, "empty": "This list holds only indices or currencies. Choose a subject to read their news.",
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
        searched, queries = _search(issuers, {s for _, hits in found for s in hits}, own)
        more = [(it, s) for s, got in searched.items() for it in got]
        found += match(listed, more, widest, now)
        pool += more
    limit = 80 if mode == "monitor" else 20
    for win in windows:
        cutoff = now - dt.timedelta(hours=win)
        rows = rows_for([p for p in found if p[0].date >= cutoff], now, mode, limit, {s for s, _ in issuers}, listed)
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
