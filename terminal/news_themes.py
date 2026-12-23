"""The market's news by theme (/x/news?mode=themes): what matters now under each theme, each story in one place only.

It reads the feeds the market monitor reads, so it asks for nothing more. A story goes to the theme its headline names first; a story about a
company's own results, deal, rating or filing goes to "Companies & deals"; one that names neither goes to "Stocks & markets" when it is about them."""

import datetime as dt
import re

import composite as C
import news
import news_companies
import news_rank
import news_story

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


def moves(symbols="", **_):
    """The last day's move of each symbol, for the page's news cards: {symbol, name, last, chg_pct or chg_bp, as_of, since (news_days.since)}. A symbol without a price is left out."""
    syms = C._syms(symbols, 60)
    if not syms:
        raise C.CompositeError("No symbols given.", kind="input")
    from news_days import mended, since
    hist = C.history(syms, dt.date.today() - dt.timedelta(days=12))
    whole = mended({s: hist.get(s) or [] for s in syms})
    rows = []
    for s in syms:
        ser = whole[s]
        if len(ser) < 2:
            continue
        last, prev = ser[-1][1], C._day_prev(ser, getattr(hist, "prev_close", {}).get(s))
        row = {"symbol": s, "name": news_companies.company_name(s) or s, "last": last, "chg_pct": None, "chg_bp": None, "as_of": ser[-1][0], "since": since(ser[-2][0], ser[-1][0])}
        if C.is_yield(s):
            row["chg_bp"] = round((last - prev) * 100, 1)
        elif prev:
            row["chg_pct"] = last / prev - 1
        rows.append(row)
    if not rows:
        raise C.CompositeError("Yahoo Finance returned no prices.", transient=True)
    return {"results": rows, "sources": [C.yahoo_source(syms)]}
