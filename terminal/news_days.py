"""A company's news and filings beside its price, day by day: which stories came out between two closes, and how the share moved.

A story or filing belongs to the session it could first be traded in: after one close and up to the next. What stands on the same line happened on
the same day, which is all these cards say; none of them names a cause.
- /x/news_days: one line per session (move, index, volume, filings, stories).   - /x/news_price: the same days on the price chart.
- /x/news?day=SYMBOL@YYYY-MM-DD (or @next, since the last close; or a story's own time): the stories of one session. The symbol is part of the value, so a day
  picked for one company says nothing about the next one."""

import bisect
import datetime as dt
import re
import urllib.parse
from zoneinfo import ZoneInfo

import composite as C
import news
import news_story
from composite.equity import sec_events

SESSIONS = 60
USUAL = 20                       # sessions before a day that say what a usual move and volume are
UNUSUAL = 2.0                    # a move this many times the usual one is marked
PRESS_DAYS = 7                   # how far back the company feeds and one search reach: before it a day has no count, not zero
NEXT = "next"
# Yahoo suffix: (time zone, regular close, home index). Early closes (24 December...) are not known here.
EXCHANGES = {
    "": ("America/New_York", "16:00", "^GSPC", "S&P 500"), "TO": ("America/Toronto", "16:00", "^GSPTSE", "S&P/TSX"), "V": ("America/Toronto", "16:00", "^GSPTSE", "S&P/TSX"),
    "L": ("Europe/London", "16:35", "^FTSE", "FTSE 100"), "DE": ("Europe/Berlin", "17:35", "^GDAXI", "DAX"), "F": ("Europe/Berlin", "20:00", "^GDAXI", "DAX"),
    "PA": ("Europe/Paris", "17:35", "^FCHI", "CAC 40"), "AS": ("Europe/Amsterdam", "17:35", "^AEX", "AEX"), "BR": ("Europe/Brussels", "17:35", "^BFX", "BEL 20"),
    "MI": ("Europe/Rome", "17:35", "FTSEMIB.MI", "FTSE MIB"), "MC": ("Europe/Madrid", "17:35", "^IBEX", "IBEX 35"), "SW": ("Europe/Zurich", "17:30", "^SSMI", "SMI"),
    "ST": ("Europe/Stockholm", "17:30", "^OMX", "OMX Stockholm 30"), "CO": ("Europe/Copenhagen", "17:00", "^OMXC25", "OMX Copenhagen 25"), "HE": ("Europe/Helsinki", "18:30", "^OMXH25", "OMX Helsinki 25"),
    "OL": ("Europe/Oslo", "16:25", "OSEBX.OL", "Oslo Børs"), "VI": ("Europe/Vienna", "17:35", "^ATX", "ATX"), "LS": ("Europe/Lisbon", "16:35", "PSI20.LS", "PSI"),
    "T": ("Asia/Tokyo", "15:30", "^N225", "Nikkei 225"), "HK": ("Asia/Hong_Kong", "16:10", "^HSI", "Hang Seng"), "KS": ("Asia/Seoul", "15:30", "^KS11", "KOSPI"), "KQ": ("Asia/Seoul", "15:30", "^KQ11", "KOSDAQ"),
    "TW": ("Asia/Taipei", "13:30", "^TWII", "TAIEX"), "SS": ("Asia/Shanghai", "15:00", "000001.SS", "Shanghai Composite"), "SZ": ("Asia/Shanghai", "15:00", "399001.SZ", "Shenzhen Component"),
    "NS": ("Asia/Kolkata", "15:30", "^NSEI", "Nifty 50"), "BO": ("Asia/Kolkata", "15:30", "^BSESN", "Sensex"), "AX": ("Australia/Sydney", "16:10", "^AXJO", "S&P/ASX 200"),
    "SI": ("Asia/Singapore", "17:16", "^STI", "Straits Times"), "SA": ("America/Sao_Paulo", "18:00", "^BVSP", "Bovespa"), "MX": ("America/Mexico_City", "15:00", "^MXX", "IPC Mexico"),
}
FORMS = {"10-K": "Annual report", "10-Q": "Quarterly report", "20-F": "Annual report of a foreign company", "40-F": "Annual report of a Canadian company", "6-K": "Report of a foreign company",
         "SCHEDULE 13D": "Holder of more than 5% reports", "SC 13D": "Holder of more than 5% reports", "S-1": "Registration of new shares", "S-4": "Registration for a merger", "425": "Merger communication",
         "SC TO-T": "Tender offer", "SC 14D9": "Reply to a tender offer", "NT 10-K": "Annual report will be late", "NT 10-Q": "Quarterly report will be late"}
_PICK = re.compile(r"(?P<symbol>[A-Z0-9^][A-Z0-9.&=\-]{0,19})@(?P<day>\d{4}-\d{2}-\d{2}(?:T\d{2}:\d{2}:\d{2}Z)?|next)")


def listed(symbol, listing=""):
    """The Yahoo symbol of a dashboard's ticker (listing: Canada (TMX) carries none: RY -> RY.TO)."""
    sym, suf = str(symbol or "").strip().upper(), str(listing or "").strip(". ").upper()
    if suf and sym and not sym.startswith("^") and "=" not in sym and not sym.endswith("." + suf):
        return sym.replace(" ", "-").replace(".", "-") + "." + suf
    return sym


def picked(day, sym):
    """The session a card's day value names, when it was picked for this company; else ''."""
    m = _PICK.fullmatch(str(day or "").strip())
    return m["day"] if m and m["symbol"] == sym else ""


def exchange(sym):
    """(clock, close, index, index name) of a listing, or None for one not in the table (its days are then calendar days)."""
    base, suf = news._split_symbol(sym)
    if not suf and news.OTHER_EXCHANGE.search(base):
        return None
    return EXCHANGES.get(suf)


class Sessions:
    """The trading days of a listing, and the session a moment belongs to."""

    def __init__(self, sym, days):
        self.days = days
        where = exchange(sym)
        self.zone = ZoneInfo(where[0]) if where else dt.timezone.utc
        self.city = where[0].rsplit("/", 1)[1].replace("_", " ") if where else ""
        self.close = dt.time.fromisoformat(where[1]) if where else dt.time(23, 59, 59)

    def end(self, day):
        return dt.datetime.combine(dt.date.fromisoformat(day), self.close, self.zone).astimezone(dt.timezone.utc)

    def of(self, when, day_only=""):
        """The session of a story: its day, 'next' after the last close, None before the first one shown."""
        if day_only:
            at = day_only
        else:
            local = when.astimezone(self.zone)
            at = (local.date() + dt.timedelta(days=local.time().replace(microsecond=0) > self.close)).isoformat()
        if not self.days or at < self.days[0]:
            return None
        i = bisect.bisect_left(self.days, at)
        return self.days[i] if i < len(self.days) else NEXT

    def may_be(self, day):
        """The sessions a story dated `day` without a time can belong to: that day's, and the next one when it came out after the close."""
        first = self.of(None, day) if day else None
        if first is None:
            return []
        if first != day:                            # a weekend, or a date after the last session
            return [first]
        i = self.days.index(day) + 1
        return [day, self.days[i] if i < len(self.days) else NEXT]

    def resolve(self, value):
        """The session of a picked value: a day, 'next', or the time a story came out; None before the first one."""
        if value == NEXT:
            return NEXT
        try:
            when = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return self.of(when) if "T" in value else self.of(None, value)

    def span(self, day):
        """(start, end) of a session in UTC; end None for the time since the last close."""
        i = len(self.days) if day == NEXT else bisect.bisect_left(self.days, day)
        if day != NEXT and (i >= len(self.days) or self.days[i] != day):
            return None
        start = self.end(self.days[i - 1]) if i else self.end(day) - dt.timedelta(days=1)
        return start, None if day == NEXT else self.end(day)


def filed(sym, subj):
    """News lines of a U.S. filer's reports, the newest first, from its submissions file at the SEC: 8-Ks by their item codes, the others by form.
    A Canadian issuer's releases that name it (TMX lists market round-ups under a company too)."""
    base, suf = news._split_symbol(sym)
    if suf or news.OTHER_EXCHANGE.search(base):
        return [it for it in news._tmx_releases(base) if subj.match(it["title"], "tmx")[0] >= 2] if news.HOME.get(suf, ("",))[0] == "ca" else []

    def run():
        cik = sec_events.cik_for(base)
        if not cik:
            return []
        recent = (sec_events._get(sec_events.SUBMISSIONS.format(cik=cik), parse="json").get("filings") or {}).get("recent") or {}
        keys = ("form", "items", "acceptanceDateTime", "filingDate", "accessionNumber", "primaryDocument")
        n = len(recent.get("form") or [])
        out = []
        for form, items, accepted, day, acc, doc in zip(*(recent.get(k) or [""] * n for k in keys), strict=False):
            plain = form.removesuffix("/A")
            if plain != "8-K" and plain not in FORMS:
                continue
            at = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
            when = news._ptime(accepted)
            title = news.filing_title(base, {"report_type": form, "items": items}) if plain == "8-K" else f"{base} · {FORMS[plain]} · Form {form}"
            out.append({"title": title, "url": f"{at}{acc}-index.htm", "document": at + doc if doc else "", "date": when or news._ptime(day + "T12:00:00"), "time_known": bool(when),
                        "publisher": f"SEC EDGAR ({plain})", "tier": 1, "feed": "sec_8k", "accession_number": acc, "form": form, "boost": 1.0})
            if len(out) >= 150:
                break
        return out
    try:
        return C.cached(("news_filed", base), 900, run)
    except C.CompositeError as e:
        C.partial_from(e, "SEC company filings")
        return []


def since(before, day):
    """The day of the close before, when a weekday lies between the two: a holiday, or a session Yahoo gives no price for. The change then covers both."""
    a, b = dt.date.fromisoformat(before), dt.date.fromisoformat(day)
    return before if any((a + dt.timedelta(days=i)).weekday() < 5 for i in range(1, (b - a).days)) else None


def mended(closes):
    """{symbol: [(day, close)]} with the session before the last one put back where Yahoo's daily prices miss it (some mornings they
    do, for every U.S. and Canadian symbol). Its close is the previous close of the same symbol's quote; one request for the symbols with a gap."""
    gaps = sorted(s for s, ser in closes.items() if len(ser) > 1 and since(ser[-2][0], ser[-1][0]) and not s.upper().endswith("=F"))[:20]
    if not gaps:
        return closes

    def run():
        return C.fetch(f"https://query1.finance.yahoo.com/v8/finance/spark?symbols={urllib.parse.quote(','.join(gaps))}&range=1d&interval=1d", provider="yahoo_chart", parse="json", timeout=8)
    try:
        quotes = C.cached(("news_prev_close", ",".join(gaps)), 300, run)
    except C.CompositeError:
        return closes                              # the change then says since when it counts
    out = dict(closes)
    for s in gaps:
        ser, q = closes[s], quotes.get(s) or {}
        prev, stamps = C.num(q.get("chartPreviousClose")), q.get("timestamp") or []
        if not prev or not stamps or dt.datetime.fromtimestamp(stamps[-1], dt.timezone.utc).date().isoformat() != ser[-1][0]:
            continue
        if abs(prev / ser[-2][1] - 1) > 1e-5:      # the same close: a holiday, nothing is missing
            day = dt.date.fromisoformat(ser[-1][0]) - dt.timedelta(days=1)
            while day.weekday() > 4:
                day -= dt.timedelta(days=1)
            out[s] = [*ser[:-1], (day.isoformat(), prev), ser[-1]]
    return out


def _bars(sym):
    bars = C._ohlc(sym, (dt.date.today() - dt.timedelta(days=150)).isoformat(), "1d")
    whole = mended({sym: [(b[0], b[4]) for b in bars]})[sym]
    return bars if len(whole) == len(bars) else [*bars[:-1], [whole[-2][0], None, None, None, whole[-2][1], None, None], bars[-1]]


def _session(it, sessions):
    return sessions.of(it["date"], news_story.day_only(it))


def days(sym):
    """[session line] oldest first, and what they were read from."""
    bars = _bars(sym)
    sessions = Sessions(sym, [b[0] for b in bars])
    where = exchange(sym)
    subj = news.equity_subject(sym)
    now = dt.datetime.now(dt.timezone.utc)
    index = {}
    if where:
        try:
            ser = mended({where[2]: C.history([where[2]], dt.date.today() - dt.timedelta(days=150)).get(where[2]) or []})[where[2]]
            index = {(a[0], b[0]): b[1] / a[1] - 1 for a, b in zip(ser, ser[1:], strict=False) if a[1]}
        except C.CompositeError as e:
            C.partial_from(e, where[3])
    found, used = news.collect(subj, subj.feeds, queries=True)
    rows = news.rank(subj, [it for it in found if it.get("feed") not in ("sec_8k", "tmx")], mode="monitor", hours=PRESS_DAYS * 24, now=now, limit=500)
    stories, filings = {}, {}
    for r in rows:
        when = news._ptime(r["first_seen"])
        stories.setdefault(sessions.of(when, r.get("day", "")), []).append(r)
    for it in filed(sym, subj):
        if it.get("date"):
            filings.setdefault(_session(it, sessions), []).append(it)
    reach = now - dt.timedelta(days=PRESS_DAYS)
    out, moves = [], [b[4] / a[4] - 1 if a[4] else None for a, b in zip(bars, bars[1:], strict=False)]
    for i, b in enumerate(bars):
        if i < len(bars) - SESSIONS:
            continue
        before = [abs(m) for m in moves[max(0, i - 1 - USUAL):max(0, i - 1)] if m is not None]
        vols = [x[5] for x in bars[max(0, i - USUAL):i] if x[5]]
        chg = moves[i - 1] if i else None
        usual = sum(before) / len(before) if len(before) >= USUAL // 2 else None
        out.append({"day": b[0], "close": b[4], "chg_pct": chg, "index_pct": index.get((bars[i - 1][0], b[0])) if i else None, "times_usual": round(abs(chg) / usual, 1) if usual and chg is not None else None,
                    "since": since(bars[i - 1][0], b[0]) if i else None,
                    "volume_ratio": round(b[5] / (sum(vols) / len(vols)), 2) if b[5] and len(vols) >= USUAL // 2 else None, **_beside(sym, b[0], stories, filings, bool(i) and sessions.end(bars[i - 1][0]) >= reach)})
    after = _beside(sym, NEXT, stories, filings, True)
    if after["stories"] or after["filings"]:
        out.append({"day": None, "close": None, "chg_pct": None, "index_pct": None, "times_usual": None, "since": None, "volume_ratio": None, **after})
    return out, used, subj, sessions


def _beside(sym, day, stories, filings, covered):
    got, docs = sorted(stories.get(day, []), key=lambda r: (r.get("time_known") is False, -r["score"])), filings.get(day, [])
    kinds = list(dict.fromkeys(it.get("form") or "Release" for it in docs))
    lead = docs[0]["title"].split(" · ", 1)[-1] if docs else ""
    return {"stories": len(got) if covered else None, "filings": ", ".join(kinds), "headline": got[0]["title"] if got else lead, "pick": f"{sym}@{day}"}


def static_sources(name, params=None):
    p = params or {}
    return [C.yahoo_source([listed(p.get("symbol") or "AAPL", p.get("listing"))], "daily prices and volume"),
            C.src("SEC", "company filings (EDGAR submissions)", "https://www.sec.gov/edgar/search/"), *C.static_sources("news")]


def _company(symbol, listing):
    sym = listed(symbol, listing)
    if not sym:
        raise C.CompositeError("Choose a company.", kind="input")
    if not C.is_security(sym):
        raise C.CompositeError("Choose a company's stock: an index, a currency or a future has no filings of its own.", kind="input")
    return sym


def _sources(used, subj, sym):
    where = exchange(sym)
    out = [C.yahoo_source([sym], "daily prices and volume" + (f"; {where[3]}" if where else ""))]
    if subj.home == "us":
        out.append(C.src("SEC", "company filings (EDGAR submissions)", "https://www.sec.gov/edgar/search/"))
    return out + [s for s in news._sources(used - {"sec_8k"}, subj) if s["name"] != "Yahoo Finance"]


def _clock(sessions):
    return f"A day runs from the previous close to its own close ({sessions.city} time)." if sessions.city else "Days are calendar days (UTC): this exchange's hours are not known here."


def table(symbol="", listing="", **_):
    sym = _company(symbol, listing)
    rows, used, subj, sessions = days(sym)
    where = exchange(sym)
    for r in rows:
        r["label"] = r["day"] or "Since the close"
    bars = _bars(sym)
    lost = f" Yahoo's daily prices miss {bars[-2][0]}: its close is the previous close of the quote." if len(bars) > 1 and bars[-2][1:4] == [None] * 3 else ""
    return {"results": rows[::-1], "as_of": next((r["day"] for r in reversed(rows) if r["day"]), None), "sources": _sources(used, subj, sym),
            "notes": [_clock(sessions) + f" Index: {where[3] if where else 'not known'}. Press is counted for the last {PRESS_DAYS} days; click an older day to search it.{lost} Same day, not a cause."]}


def chart(symbol="", listing="", day="", **_):
    """The closing price with a mark on each day that had a filing, a counted story or an unusual move. A click picks the day for the cards beside it."""
    sym = _company(symbol, listing)
    rows, used, subj, sessions = days(sym)
    line = [r for r in rows if r["day"]]
    if not line:
        raise C.CompositeError(f"Yahoo Finance has no recent prices for {sym}.")

    def text(r):
        bits = ["" if r["chg_pct"] is None else f"{r['chg_pct']:+.1%}" + (f" since {r['since']}" if r["since"] else "") + (f", {r['times_usual']:.1f}x its usual move" if r["times_usual"] else ""),
                f"Filed: {r['filings']}" if r["filings"] else "", f"{r['stories']} stor{'y' if r['stories'] == 1 else 'ies'}" if r["stories"] else ""]
        head = r["headline"][:80] + ("…" if len(r["headline"]) > 80 else "")
        return "<br>".join(_plain(b) for b in [*bits, head] if b)

    def marks(name, rows_, color, symbol_, size, hollow=False):
        return {"type": "scatter", "mode": "markers", "name": name, "x": [r["day"] for r in rows_], "y": [r["close"] for r in rows_], "customdata": [[r["pick"]] for r in rows_], "hoverinfo": "skip",
                "marker": {"symbol": symbol_ + ("-open" if hollow else ""), "size": size, "color": color, "line": {"width": 2 if hollow else 1, "color": color if hollow else C.INK["surface"]}}}

    traces = [{"type": "scatter", "mode": "lines+markers", "name": "Close", "x": [r["day"] for r in line], "y": [r["close"] for r in line], "customdata": [[r["pick"]] for r in line], "text": [text(r) for r in line],
               "line": {"color": C.PALETTE[0], "width": 2}, "marker": {"size": 4, "color": C.PALETTE[0]}, "hovertemplate": "%{y:,.2f}<br>%{text}<extra></extra>"}]
    unusual = [r for r in line if (r["times_usual"] or 0) >= UNUSUAL]
    groups = [("Unusual rise", [r for r in unusual if r["chg_pct"] > 0], C.UP, "circle", 15, True), ("Unusual fall", [r for r in unusual if r["chg_pct"] < 0], C.DOWN, "circle", 15, True),
              ("Company filing" if subj.home == "us" else "Company release", [r for r in line if r["filings"]], C.PALETTE[3], "diamond", 9), ("Press", [r for r in line if r["stories"]], C.INK["text"], "circle", 6)]
    traces += [marks(*g) for g in groups if g[1]]
    layout = C._layout(True, hovermode="closest", meta={"clickParam": "day"})
    layout["hovermode"] = "x"
    layout["xaxis"].update(type="date")
    shown = sessions.resolve(picked(day, sym) or "-")
    if shown and any(r["day"] == shown for r in line):
        layout["shapes"] = [dict(type="line", xref="x", yref="paper", x0=shown, x1=shown, y0=0, y1=1, layer="below", line={"color": C.INK["text2"], "width": 1, "dash": "dot"})]
    return {"data": traces, "layout": layout, "as_of": line[-1]["day"], "sources": _sources(used, subj, sym),
            "notes": [f"Unusual: at least {UNUSUAL:.0f} times the average daily move of the {USUAL} sessions before. {_clock(sessions)} Same day, not a cause."]}


def _plain(text):
    """Feed text for a chart label: Plotly reads a few tags, so none may come from a headline."""
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _query(subj, start, end):
    """The company's Google News search, for the days of one session."""
    q, lang, gl = subj.queries[0]
    return re.sub(r" when:\w+$", "", q) + f" after:{(start - dt.timedelta(days=1)).date()} before:{(end + dt.timedelta(days=1)).date()}", lang, gl


def day_news(sym, day, mode="top", limit=40):
    """The stories and filings of one session, for the company news card."""
    now = dt.datetime.now(dt.timezone.utc)
    bars = _bars(sym)
    sessions = Sessions(sym, [b[0] for b in bars])
    asked, day = day, sessions.resolve(day)
    span = sessions.span(day) if day else None
    if span is None:
        raise C.CompositeError(f"{asked[:10]} lies more than five months back, before the prices this card reads for {sym}.", kind="input")
    start, end = span
    subj = news.equity_subject(sym)
    recent = (now - start).days < PRESS_DAYS
    if not recent:                               # the feeds have forgotten that day: one search for it, asked because someone clicked
        subj.queries = [_query(subj, start, end or now)]
    subj.primary = None
    items, used = news.collect(subj, subj.feeds if recent else [], queries=True)
    docs = filed(sym, subj)
    used |= {it["feed"] for it in docs}
    items = [it for it in items if it.get("date") and it["date"] <= now] + docs
    items = [it for it in items if it.get("date") and day in (sessions.may_be(news_story.day_only(it)) or [_session(it, sessions)])]
    until = end or now
    rows = news.rank(subj, items, mode=mode, hours=(until - start).total_seconds() / 3600 + 48, now=until, limit=limit)
    rows = [dict(r, undated=True) if r.get("day") and len(sessions.may_be(r["day"])) > 1 else r for r in rows]       # before or after that close: the source does not say
    i = len(bars) if day == NEXT else sessions.days.index(day)
    chg = bars[i][4] / bars[i - 1][4] - 1 if day != NEXT and i and bars[i - 1][4] else None
    out = {"results": rows, "order": "time" if mode == "monitor" else "rank", "subject": subj.name, "sources": news._sources(used, subj, rows),
           "day": {"pick": f"{sym}@{day}", "day": None if day == NEXT else day, "from": news._stamp(start), "to": news._stamp(end) if end else None, "city": sessions.city, "chg_pct": chg, "symbol": sym}}
    out["day"]["since"] = since(bars[i - 1][0], day) if chg is not None else None
    if not rows:
        out["empty"] = f"No news or filing found for {subj.name} between these two closes." if day != NEXT else f"No news or filing found for {subj.name} since the last close."
        out["as_of_na"] = news.NO_HEADLINES
    return out
