"""Lines for the YIELD: symbols of the chart: CNBC's daily market bars or official daily closes, never both in one line."""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import composite as C

from . import cnbc
from .curves import MARKET_DAYS, NO_MARKET, _within, is_late, quote_time
from .oecd import DAILY_10Y, FRED_MEI, FRED_MEI_PREFIX, official_daily
from .sovereign import TENORS, YieldKey, parse_yield_symbol

FIRST_DAY = "1962-01-01"            # the oldest daily yield of any feed (Federal Reserve H.15)
EDGE_DAYS = 7                       # a line may start this long after the range asked (weekend, holidays) without a note
# official feeds that do not give their whole history here
ROLLING = {"CH": "the SNB publishes the last year only", "SG": "MAS publishes its last sessions only", "CN": "older ChinaBond years are left out, they take minutes to load"}
_OFFICIAL = {cc: [(code, convention)] for code, cc, convention in DAILY_10Y.values()}
_OFFICIAL["DE"].append(("bbsis", "zero-coupon"))        # maturities without a current issue
_OFFICIAL["NO"].append(("norges", "zero-coupon"))       # 2Y


@dataclass
class YieldLine:
    """One symbol's daily rows [date, open, high, low, close, None] in percent, from one source."""

    name: str
    rows: list
    label: str                      # "CNBC market yield", "US Treasury par"
    kind: str                       # "market" or the official convention
    sources: list
    official: bool
    span: str = ""                  # "1962-01-02 to 2026-12-18", by source where there are several
    several: bool = False
    notes: list = field(default_factory=list)


@dataclass
class _Market:
    quote: cnbc.Quote | None = None
    bars: object = None             # the collected answer (its cleaning notes are told only when it is drawn)
    rows: tuple = ()
    error: C.CompositeError | None = None
    move: tuple | None = None


def is_yield_symbol(symbol):
    return str(symbol).startswith("YIELD:")


def short_name(symbol):
    """'US10Y' for YIELD:US10Y. Any other symbol is unchanged."""
    return symbol[6:] if is_yield_symbol(symbol) else symbol


def parse(symbol):
    """The symbol checked against every feed, before any of them is asked."""
    try:
        return parse_yield_symbol(symbol)
    except ValueError as exc:
        known = str(exc).startswith("Unsupported")
        raise C.CompositeError(f"{short_name(symbol)}: no feed has this country and maturity." if known else f"{symbol} is not a yield symbol. {exc}.",
                               kind="not_covered" if known else "input") from exc


def official_feed(symbol):
    """(source code, convention) that publishes this yield day by day, or None."""
    return next(((code, kind) for code, kind in _OFFICIAL.get(symbol.country, ())
                 if symbol.tenor in TENORS[code, kind, symbol.country]), None)


def _cnbc_key(symbol):
    has = symbol.tenor in TENORS.get(("cnbc", "market", symbol.country), ())
    return YieldKey("cnbc", "market", symbol.country, symbol.tenor) if has else None


def sources_for(symbol, source):
    """The sources a line may come from, without asking any of them."""
    try:
        parsed = parse_yield_symbol(symbol)
    except ValueError:                                 # the chart request itself says why
        return []
    feed = official_feed(parsed)
    return [_cnbc_source(symbol)] * bool(source == "auto" and _cnbc_key(parsed)) + \
        ([_official_source(*feed, parsed)] if feed else [])


def _official_source(code, convention, symbol, span=""):
    what = f"{C.COUNTRIES[symbol.country_key][0]} {symbol.tenor}Y" + (f", {span}" if span else "")
    if (code, convention) == ("norges", "zero-coupon"):
        return C.src("Norges Bank", f"Norges Bank (zero-coupon government yields): {what}", C.CURVE_URLS["norges"])
    return C.curve_source("buba" if code == "bbsis" else code, what)


def _cnbc_source(symbol):
    name = short_name(symbol)
    return C.src("CNBC", f"{name} market yield: last quote and about two years of daily bars", f"https://www.cnbc.com/quotes/{name}")


def _market(key, today):
    """The last quote, all daily bars and the move between them. The quote stands alone when the bars are refused."""
    out = _Market()
    try:
        quote = cnbc.quote(key)
        if quote.observation.date >= (today - dt.timedelta(days=MARKET_DAYS)).isoformat():
            out.quote = quote
        out.bars = C._collect(lambda: cnbc.history(key, "2000-01-01", (today + dt.timedelta(days=1)).isoformat()))
        series = out.bars.value if isinstance(out.bars, C.Partial) else out.bars
        out.rows = series.rows
        out.move = quote.change(series)
    except C.CompositeError as exc:
        out.error = exc
    return out


# Weekdays that may lack a bar: (share of the range, longest closure). cnbc._closed knows the main closures of most
# markets, but not the national holidays of these. In December 2026 several European tenors lacked 4 or 5 real sessions
# of the last month, which the official feeds have.
_HOLIDAYS = {"CA": (0.045, 3), "CN": (0.06, 8), "JP": (0.08, 6), "KR": (0.08, 6), "BR": (0.05, 4)}


_USUAL = (0.03, 2)                  # today's bar and yesterday's may still be missing


def _sessions(country, first, last):
    days = (first + dt.timedelta(days=i) for i in range((last - first).days + 1))
    return [d for d in days if not cnbc._closed(country, d)]


def _hole(country, rows, start):
    """The longest run of sessions without a bar inside a line that is drawn, or ''."""
    have, run, longest = {r.date for r in rows}, [], []
    for day in _sessions(country, max(dt.date.fromisoformat(rows[0].date), dt.date.fromisoformat(start)), dt.date.fromisoformat(rows[-1].date)):
        run = [] if day.isoformat() in have else [*run, day]
        longest = max(longest, run, key=len)
    return f"no CNBC bar from {longest[0]} to {longest[-1]}" if len(longest) > _HOLIDAYS.get(country, _USUAL)[1] else ""


def _uncovered(country, rows, start, today):
    """Why the bars cannot draw the visible range, or ''."""
    first, last = dt.date.fromisoformat(rows[0].date), dt.date.fromisoformat(rows[-1].date)
    if (first - dt.date.fromisoformat(start)).days > EDGE_DAYS:
        return f"CNBC's daily bars start {first}"
    share, closure = _HOLIDAYS.get(country, _USUAL)
    if (today - last).days > 10 or len(_sessions(country, last + dt.timedelta(days=1), today)) > closure:
        return f"CNBC's daily bars stop {last}"
    have = {r.date for r in rows}
    days = _sessions(country, max(first, dt.date.fromisoformat(start)), last)
    missing = sum(d.isoformat() not in have for d in days)
    return f"{missing} of {len(days)} sessions have no CNBC bar" if missing > closure + share * len(days) else ""


def _unusable(error):
    """CNBC answered, with nothing that can be drawn: asking again does not help."""
    return "not usable" in str(error)


def _failed(error):
    return "no usable daily bars" + ("" if _unusable(error) else f" ({C.kind_of(error).replace('_', ' ')})")


def _pool(fn, items):
    items = list(items)
    if not items:
        return {}
    with C.cf.ThreadPoolExecutor(max_workers=8) as pool:
        return dict(zip(items, pool.map(fn, items)))


def _official(symbol, start):
    """The collected [YieldSeries, ...] of the official feed, or its error."""
    feed = official_feed(symbol)
    if feed is None:
        return C.CompositeError(f"No official daily feed has {symbol.symbol[6:]}.", kind="not_covered")
    try:
        return C._collect(lambda: official_daily(*feed, symbol.country, symbol.tenor, start))
    except C.CompositeError as exc:
        return exc


def _official_line(symbol, got, today):
    feed = official_feed(symbol)
    name = symbol.symbol[6:]
    parts = [s for part in C._serve(got) for s in (getattr(part, "segments", ()) or [part]) if s.rows]
    newest = parts[-1]
    line = YieldLine(name, [[r.date, None, None, None, round(r.yield_pct, 4), None] for s in parts for r in s.rows],
                     f"{C.CURVE_SHORT.get(feed[0], 'Bundesbank')} {newest.key.label}", newest.key.label, [], True)
    runs = {}                               # {source code: first and last session}: Treasury, and H.15 or FRED before or instead
    for s in parts:
        runs.setdefault(s.key.source, [s.rows[0].date, ""])[1] = s.rows[-1].date
    spans = {code: f"{first} to {last}" for code, (first, last) in runs.items()}
    line.several = len(runs) > 1
    line.span = ", ".join(f"{C.CURVE_SHORT[code]} {span}" for code, span in spans.items()) if line.several else next(iter(spans.values()))
    line.sources = [_official_source(code, feed[1], symbol, span if line.several else "") for code, span in reversed(spans.items())]
    if is_late(feed[0], symbol.country_key, line.rows[-1][0], today):
        line.notes.append(f"{name}: older data, the last official yield is of {line.rows[-1][0]}")
    return line


def _market_line(symbol, market):
    C._serve(market.bars)
    rows = [[r.date, r.open_pct, r.high_pct, r.low_pct, r.yield_pct, None] for r in market.rows]
    return YieldLine(symbol.symbol[6:], rows, "CNBC market yield", "market", [_cnbc_source(symbol.symbol)], False, f"{rows[0][0]} to {rows[-1][0]}")


def _no_yields(symbol, market, official, source):
    """The gap, said once: what each source lacks and, for 10 years, where a monthly average is."""
    name, error = symbol.symbol[6:], market.error if market else None
    if official.kind != "not_covered":
        return official
    if source != "auto":
        has = " CNBC has a market yield (source: auto)." if _cnbc_key(symbol) else ""
        return C.CompositeError(str(official) + has, kind="not_covered")
    if error is None:
        return official
    text = f"No daily history for {name}: CNBC has {_failed(error)} and there is no official daily feed."
    monthly = FRED_MEI.get(symbol.country_key)
    if monthly and symbol.tenor == 10:
        text += f" FRED:{FRED_MEI_PREFIX['long']}{monthly}M156N has the OECD's monthly average."
    if market.quote:
        text += " Last quote: " + quote_line(name, market)
    return C.CompositeError(text, kind="not_covered" if _unusable(error) else C.kind_of(error), retry_after=getattr(error, "retry_after", None))


def chart_yields(symbols, start, fetch_start, source, same_kind=False, beside=()):
    """({symbol: YieldLine}, {symbol: error}, {symbol: _Market}, [notes]) for the visible range from `start` (rows from
    `fetch_start`, for averages). source="official" never asks CNBC. With "auto" CNBC's bars draw every line when they
    cover the range. Otherwise all the lines that have an official feed switch to it together, and a note says why.
    same_kind (a spread or a ratio): all from CNBC or all official, never one of each. beside: "market" or "official" for
    each yield drawn with them from Yahoo or FRED, which decides the source of a spread too."""
    today, lines, errors, markets, notes = C._today(), {}, {}, {}, []
    parsed = {}
    for s in symbols:
        try:
            parsed[s] = parse(s)
        except C.CompositeError as exc:
            errors[s] = exc
    if source == "auto":
        keys = {s: key for s, p in parsed.items() if (key := _cnbc_key(p))}
        markets = _within(12, lambda: _pool(lambda s: _market(keys[s], today), keys))
    bars = {s: m for s, m in markets.items() if m.rows}
    recent = start >= C.horizon_date(today, "2Y").isoformat()
    why, failed = {}, {}
    for s in parsed:
        if s not in markets:
            why[s] = f"CNBC has no {short_name(s)}" if source == "auto" else ""
        elif not recent:
            why[s] = "CNBC keeps about two years of daily bars"
        elif s not in bars:
            why[s] = failed[s] = f"CNBC has {_failed(markets[s].error)} for {short_name(s)}"
        elif gap := _uncovered(parsed[s].country, bars[s].rows, start, today):
            why[s] = f"{gap} ({short_name(s)})"
        elif same_kind and "official" in beside:
            why[s] = "the other yield is official"

    def load(names):
        return _pool(lambda s: _official(parsed[s], fetch_start), names)
    official = load(why)
    if any(not isinstance(got, C.CompositeError) for got in official.values()):
        official.update(load([s for s in parsed if s not in official]))
    good = {s: got for s, got in official.items() if not isinstance(got, C.CompositeError)}
    alive = [s for s in parsed if s in good or s in bars]
    for s in parsed:
        if s not in alive:
            errors[s] = _no_yields(parsed[s], markets.get(s), official[s], source)
            C.partial_from(errors[s], short_name(s))
    if all(s in bars and s not in why for s in alive):
        good = {}
    elif same_kind and not all(s in good for s in alive):
        if not all(s in bars for s in alive):
            names = ", ".join(f"{short_name(s)} {'official' if s in good else 'market'}" for s in alive)
            raise C.CompositeError(f"These yields share no source ({names}), so they cannot be compared in one figure. Use Price to overlay them.",
                                   kind="upstream" if failed or any(C.kind_of(got) != "not_covered" for got in official.values() if isinstance(got, C.CompositeError)) else "not_covered")
        good = {}
    for s in alive:
        lines[s] = _official_line(parsed[s], good[s], today) if s in good else _market_line(parsed[s], bars[s])
        if s not in good:
            if isinstance(official.get(s), C.CompositeError):
                C.partial_from(official[s], f"{short_name(s)} official yields")
            country, rows = parsed[s].country, bars[s].rows
            if gap := _uncovered(country, rows, max(start, rows[0].date), today) or _hole(country, rows, start):
                notes.append(f"{short_name(s)}: {gap}")
        notes += lines[s].notes
    late = {}
    for s, line in lines.items():
        first = line.rows[0][0]
        if start <= FIRST_DAY or line.several:
            notes.append(f"{line.name}: {line.span}")
        elif (dt.date.fromisoformat(first) - dt.date.fromisoformat(start)).days > EDGE_DAYS:
            late.setdefault(first, []).append(line.name)
    notes += [f"{', '.join(names)}: daily yields from {first}" for first, names in late.items()]
    notes += [f"{line.name}: {why_short}" for s, line in lines.items() if line.official and start < line.rows[0][0][:4]
              and (why_short := ROLLING.get(parsed[s].country))]
    if good:
        switched = {s: failed[s] for s in failed if s in good}
        if switched:
            C.note_fallback("Official closes", "; ".join(switched.values()))
        reasons = list(dict.fromkeys(why[s] for s in why if s in good and why[s] and s not in failed))
        if reasons:
            notes.insert(0, "Official closes: " + "; ".join(reasons))
    if lines and markets and not any(m.quote for m in markets.values()):
        notes.append(NO_MARKET if all(line.official for line in lines.values()) else "CNBC has no quote from the last week")
    kinds = {"official" if line.official else "market" for line in lines.values()} | set(beside)
    if len(kinds) > 1:
        notes.append("Market and official yields are not directly comparable")
    elif len({line.kind for line in lines.values()}) > 1 and any(line.kind == "zero-coupon" for line in lines.values()):
        notes.append("Zero-coupon and other yields are not directly comparable")
    return lines, errors, markets, notes


def quote_line(name, market):
    """'CNBC US10Y 4.512% (2026-12-21 17:05 EST), +3.2 bp from its 2026-12-18 close'"""
    q = market.quote
    move = f", {round(market.move[1], 1) + 0.0:+.1f} bp from its {market.move[0]} close" if market.move else ""
    return f"CNBC {name} {q.observation.yield_pct:.3f}% ({quote_time(q)}){move}"


def quote_row(name, market):
    """The same for programs: percent, basis points, the session compared with and CNBC's own zoned time."""
    q = market.quote
    session, bp = market.move or (None, None)
    return {"symbol": f"YIELD:{name}", "yield_pct": q.observation.yield_pct, "session": q.observation.date, "quoted_at": q.observation.quote_ts,
            "age_seconds": round(q.age_seconds), "delay_seconds": q.observation.delay_seconds,
            "change_bp": None if bp is None else round(bp, 2) + 0.0, "change_from": session}
