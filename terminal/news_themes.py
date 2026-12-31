"""The market's news by theme (/x/news?mode=themes): what matters now under each theme, each story in one place only.

It reads the feeds the market monitor reads, so it asks for nothing more. A story goes to the theme its headline names first; a story about a
company's own results, deal, rating or filing goes to "Companies & deals"; one that names neither goes to "Stocks & markets" when it is about them."""

import contextvars
import datetime as dt
import re
import time
import urllib.parse

import composite as C
import day_close
import news
import news_companies
import news_rank
import news_story
from composite.markets import contracts

# key: (name, the prices shown beside it as (symbol, label)). A yield moves in basis points, everything else in percent.
SECTIONS = {
    "markets": ("Stocks & markets", [("^GSPC", "S&P 500"), ("^NDX", "Nasdaq 100"), ("^STOXX50E", "Euro Stoxx 50")]),
    "companies": ("Companies & deals", []),
    "rates": ("Rates & central banks", [("^FVX", "U.S. 5Y"), ("^TNX", "U.S. 10Y"), ("^TYX", "U.S. 30Y")]),
    "macro": ("Macro data", [("DX-Y.NYB", "Dollar index"), ("^RUT", "Russell 2000")]),
    "tech": ("Technology & AI", [("^SOX", "Chip stocks (SOX)"), ("XLK", "Tech stocks (XLK)")]),
    "energy": ("Energy & power", [("CL=F", "WTI crude"), ("BZ=F", "Brent"), ("NG=F", "Natural gas")]),
    "geopolitics": ("Geopolitics & trade", [("GC=F", "Gold"), ("^VIX", "VIX")]),
    "credit": ("Credit", [("HYG", "High yield (HYG)"), ("LQD", "Inv. grade (LQD)")]),
}
COMPANY_EVENTS = {"M&A", "Earnings", "Guidance", "Rating", "Filing", "Legal"}
# a report on the day's stock market, whatever moved it: "S&P 500 gains, shaking off a hot inflation report"
WRAP = re.compile(r"^(?:(?:U\.?S\.?|European?|Asian?|Global|World|Canadian|Japanese) )?(?:stocks?\b(?! (?:to|that|of|making)\b)|stock markets?\b|markets? wrap|S&P 500|Dow\b|Nasdaq\b|Wall Street (?:rises|falls|ends|opens|closes|slips|gains|climbs|rallies)|TSX\b|"
                  r"Dax\b|FTSE\b|Nikkei\b|Stoxx\b|US-Börsen)", re.I)
ROUTINE = re.compile(r"^(?:economic calendar|latest .{1,30} news and analysis|stocks to watch|what to watch|week ahead)\b", re.I)      # a page's standing title
ELSEWHERE = re.compile(r"\b(?:bitcoin|crypto\w*|ethereum|stablecoins?|digital assets?|social security)\b", re.I)      # no theme of this page: coins have their own dashboard, pensions are no credit
MOST = 12                            # stories a theme carries; the card shows as many as it has room for


def section_of(title, feed, event, companies, market):
    """The one section a story stands in, or '' when it is about none of them."""
    if companies and event in COMPANY_EVENTS:
        return "companies"
    if market and WRAP.search(title):
        return "markets"
    if ELSEWHERE.search(title):
        return ""
    themes = news_story.themes_of(title, feed)
    if themes:
        return themes[0]
    return "companies" if companies else "markets" if market else ""


def window(now):
    """24 hours, and since Friday on a Sunday or a Monday, when little is published."""
    return {6: 48, 0: 72}.get(now.weekday(), 24)


def grouped(items, now, hours):
    """{section: rows, best first} of the stories in the window."""
    subj = news.market_subject()
    cutoff = now - dt.timedelta(hours=hours)
    kept, where = [], {}
    for it in items:
        title, feed = it["title"], it.get("feed") or ""
        if not news.in_window(it, cutoff, now) or news.OPINION.search(title) or ROUTINE.search(title):
            continue
        mat, kinds = news.materiality(title)
        kind = news_story.kind_of(it)
        if kind == "official" and not {"policy", "data"} & set(kinds) or kind == "release" and not mat:
            continue                                                         # an authority's enforcement and staff news; a paid release about nothing
        event, _ = news_rank.classify(title, kinds, feed, False)
        section = section_of(title, feed, event, news_companies.named(title), subj.match(title, feed)[0])
        if section:
            c = news_rank.candidate(it, 2, "", False, mat, kinds, False)
            kept.append(c)
            where[id(it)] = section
    out = {k: [] for k in SECTIONS}
    for cluster in news_rank.clusters(kept):
        section = where[id(cluster.lead.item)]
        out[section].append(news.row_of(cluster, now, company=section == "companies"))
    for rows in out.values():
        rows.sort(key=lambda r: (-r["score"], r["updated_at"], r["title"]))
    return out


def themes(hours=""):
    """/x/news?mode=themes: rows carry "section"; "sections" lists the themes in order with the prices that go with them."""
    now = dt.datetime.now(dt.timezone.utc)
    try:
        hours = max(1.0, min(float(hours), 24 * 14)) if hours not in ("", None) else window(now)
    except ValueError:
        hours = window(now)
    subj = news.market_subject()
    items, used = news.collect(subj, news.monitor_feeds(), queries=False)
    found = grouped(items, now, hours)
    rows = [dict(r, section=k) for k, got in found.items() for r in got[:MOST]]
    out = {"results": rows, "order": "theme", "subject": subj.name, "window_hours": hours, "sources": news._sources(used, subj, rows),
           "sections": [{"key": k, "name": name, "stories": len(found[k]), "watch": [{"symbol": s, "name": n} for s, n in watch]} for k, (name, watch) in SECTIONS.items()]}
    if not rows:
        out["empty"] = f"No market news in the last {hours:.0f} h."
        out["as_of_na"] = news.NO_HEADLINES
    return out


def _move(sym):
    """One symbol's price now against its previous close, from the header of Yahoo's one-day chart; None without both."""
    def run():
        if contracts.is_future(sym):               # a change of one contract, as on the boards
            f = contracts.read([sym]).get(sym)
            return {"last": f.closes[-1][1], "prev": f.closes[-2][1], "as_of": f.closes[-1][0]} if f and len(f.closes) > 1 else {}
        j = C.fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym, safe='')}?range=1d&interval=1d", provider="yahoo_chart", parse="json", timeout=8)
        meta = (((j.get("chart") or {}).get("result") or [{}])[0] or {}).get("meta") or {}
        last, prev, at = C.num(meta.get("regularMarketPrice")), C.num(meta.get("chartPreviousClose")), C.num(meta.get("regularMarketTime"))
        if not day_close.around_the_clock(sym) and (q := day_close.quoted(meta)) and q[2]:
            prev = q[2]                            # the close the quote's own change counts from: chartPreviousClose can be an older one
        if last is None or not prev or not at or time.time() - at > 12 * 86400:         # no price beyond the longest holiday: a listing that no longer trades
            return {}
        return {"last": last, "prev": prev, "as_of": dt.datetime.fromtimestamp(at + int(C.num(meta.get("gmtoffset")) or 0), dt.timezone.utc).date().isoformat()}
    return C.cached(("news_move", sym), 300, run)


def moves(symbols="", **_):
    """The day's move of each symbol, for the page's news cards: {symbol, name, last, chg_pct or chg_bp, as_of}. A symbol without a price is left out.
    The symbols may come from a private list: each is asked alone and kept in memory only, never through the data service, whose log and
    price files would name them (news_lists.py)."""
    syms = C._syms(symbols, 60)
    if not syms:
        raise C.CompositeError("No symbols given.", kind="input")
    got, failed = {}, 0
    with C.cf.ThreadPoolExecutor(max_workers=6) as ex:
        jobs = {ex.submit(contextvars.copy_context().run, _move, s): s for s in syms}
        for job in C.cf.as_completed(jobs):
            try:
                got[jobs[job]] = job.result()
            except C.CompositeError:
                failed += 1
    rows = []
    for s in syms:
        m = got.get(s)
        if m:
            y = C.is_yield(s)
            rows.append({"symbol": s, "name": news_companies.company_name(s) or s, "last": m["last"], "as_of": m["as_of"],
                         "chg_pct": None if y else m["last"] / m["prev"] - 1, "chg_bp": round((m["last"] - m["prev"]) * 100, 1) if y else None})
    if not rows:
        raise C.CompositeError("Yahoo Finance returned no prices.", transient=bool(failed))
    return {"results": rows, "sources": [C.yahoo_source(syms)]}
