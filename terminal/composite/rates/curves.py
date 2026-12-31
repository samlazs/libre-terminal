"""Yield curve comparison, table, and G10 global yields views."""

from __future__ import annotations

import datetime as dt
import math
from zoneinfo import ZoneInfo

import composite as C
from composite.core import contract as K

from . import cnbc
from .curve_sources import monthly_name
from .sovereign import COUNTRY_KEYS, TENORS as FEED_TENORS, YieldKey


def _within(seconds, fn):
    """Run fn with a shorter deadline, so a source that hangs leaves time for its substitute."""
    token = K.set_deadline(seconds)
    try:
        return fn()
    finally:
        K._DEADLINE.reset(token)


EARLIER = " for the earlier dates"         # a source that fails for a comparison only says nothing about today's curve


def _us_curve(dates, us_source):
    """(source, curves): Treasury, then the same par yields as the Federal Reserve and FRED republish them."""
    why, when = [], EARLIER if dates else ""
    if us_source != "fred":
        for code, load in (("treasury", lambda: C._nearest(C._src_treasury(dates), dates)), ("fed", lambda: C._backend_curve("fed", dates))):
            try:
                got = _within(20, load)
            except C.CompositeError as e:
                why.append(f"{C.CURVE_SHORT[code]} did not answer ({C.kind_of(e).replace('_', ' ')})")
                continue
            if got:
                if why:
                    C.note_fallback("the Federal Reserve's H.15 yields" + when, why[0])
                return code, got
            why.append(f"{C.CURVE_SHORT[code]} had no curve")
        C.note_fallback("FRED's Treasury yields" + when, ", ".join(why))
    return "fred", C._nearest(C._src_fred_us(), dates)


def _feed_curve(code, country, dates):
    """(source, curves) of a daily feed. OECD's monthly rates stand in, under their own name, when it fails."""
    try:
        got = _within(25, lambda: C._nearest(C._src_feed(code, dates), dates))
        if got or dates:
            return code, got
        raise C.CompositeError(f"{C.CURVE_SHORT[code]} has no recent yields.", kind="upstream")
    except C.CompositeError as e:
        monthly = C._nearest(C._src_oecd(country), dates, max_gap=45)
        if not monthly:
            raise
        if dates:       # used only when today's curve is OECD's too: see _same_kind
            C.partial_from(e, C.CURVE_SHORT[code] + EARLIER)
            return "oecd", monthly
        C.partial_from(e, C.CURVE_SHORT[code])       # asked again within a minute, not in 15
        C.note_fallback(f"OECD's monthly rates for {C.COUNTRIES[country][0]}", f"{C.CURVE_SHORT[code]} did not answer ({C.kind_of(e).replace('_', ' ')})")
        return "oecd", monthly


def curves(countries, dates=None, us_source="auto", benchmarks=False):
    """{country: {iso_date: [(maturity_years, rate_pct), ...]}} ; dates=None means latest.
    out["__src__"] = {country: source code actually used} (the U.S. falls back from Treasury to the Fed route and FRED,
    or uses FRED when us_source="fred"; a daily feed that fails falls back to OECD's monthly rates).
    benchmarks=True reads Germany's current issues (2, 5, 10 and 30 years) instead of its fitted zero-coupon curve.
    With dates, a source that answered but has nothing near them leaves its country empty: that is not a failure."""
    countries = [c for c in dict.fromkeys(countries) if c in C.COUNTRIES]
    if not countries:
        raise C.CompositeError("Choose at least one country: " + ", ".join(C.COUNTRIES))
    dates = sorted(set(dates)) if dates else None
    us_source = "fred" if us_source == "fred" else "auto"
    key = ("curves", tuple(sorted(countries)), tuple(d.isoformat() for d in dates) if dates else None, us_source, bool(benchmarks))

    def run():
        out, errors, kinds = {c: {} for c in countries}, [], []
        used = {c: C.COUNTRIES[c][1] for c in countries}

        def one(c):
            src = "bbssy" if benchmarks and c == "germany" else C.COUNTRIES[c][1]
            if src == "treasury":
                used[c], got = _us_curve(dates, us_source)
                return got
            if src in C.CURVE_FEEDS:
                used[c], got = _feed_curve(src, c, dates)
                return got
            if src == "ecb":
                return C._backend_curve(src, dates)
            if src == "oecd":
                return C._nearest(C._src_oecd(c), dates, max_gap=45)
            return C._nearest(C.HIST_SOURCES[src](), dates)

        with C.cf.ThreadPoolExecutor(max_workers=8) as ex:
            futs = {ex.submit(one, c): c for c in countries}
            for f in C.cf.as_completed(futs):
                c = futs[f]
                try:
                    out[c] = {d: [tuple(p) for p in pts] for d, pts in (f.result() or {}).items()}
                except C.CompositeError as e:
                    errors.append(f"{C.COUNTRIES[c][0]}: {e}")
                    kinds.append(C.kind_of(e))
                    C.partial_from(e, C.COUNTRIES[c][0])     # the others are served; held a minute, not 15
        if not any(out.values()) and (errors or not dates):
            raise C.CompositeError("No yield-curve data returned. " + "; ".join(errors), kind=kinds[0] if len(set(kinds)) == 1 else "upstream")
        out["__src__"] = used
        return out

    return C.cached(key, 900, run)


def _earlier_curves(countries, dates, source):
    """curves() around earlier dates. When it fails, today's curves stand and the answer says what it lacks."""
    try:
        return C.curves(countries, dates, us_source=source)
    except C.CompositeError as e:
        C.partial_from(e, "the earlier curves")
        return {}


def comparison_date(avail, target, latest, max_gap):
    """The curve date to show as "<horizon> ago": the available date closest to `target`, if within `max_gap` days and
    not the latest curve itself; else None (no comparison is better than one labelled with the wrong horizon)."""
    if not avail:
        return None
    t = target if isinstance(target, dt.date) else dt.date.fromisoformat(str(target))
    near = min(avail, key=lambda x: abs(dt.date.fromisoformat(x) - t))
    if near == latest or abs((dt.date.fromisoformat(near) - t).days) > max_gap:
        return None
    return near


def _max_gap(country, src=None):
    return 45 if (src or C.COUNTRIES.get(country, (None, None))[1]) == "oecd" else 20


def compare_target(country, latest, today, h, src=None):
    """The date "<h> ago" aims at. Monthly OECD curves count back from their own latest month: the October 2026 curve
    against October 2025, not against the month nearest today minus a year (2025-12-01 was picked; review F3).
    Daily curves count back from today, as before."""
    if C._max_gap(country, src) > 20 and latest:
        return C.horizon_date(dt.date.fromisoformat(str(latest)[:10]), h)
    return C.horizon_date(today, h)


def _us_fallback(got, source="auto"):
    """The footer note when the U.S. curve came from FRED although the Federal Reserve route was asked for (HANDOFF P2)."""
    return C.FALLBACK_US_CURVE if source != "fred" and (got or {}).get("__src__", {}).get("united_states") == "fred" else ""


MARKET_DAYS = 7                 # a CNBC quote from an older session is not shown
_ZONE = ZoneInfo("America/Toronto")


def market_quotes(countries):
    """{country: {years: Quote}}: CNBC's latest market yields for the countries it covers, {} when it does not answer.
    They sit beside the official yields and never enter a curve, a change or a slope."""
    oldest = (C._today() - dt.timedelta(days=MARKET_DAYS)).isoformat()

    def run():
        out = {}
        for (source, kind, cc), tenors in FEED_TENORS.items():
            if source != "cnbc" or COUNTRY_KEYS[cc] not in countries:
                continue
            for years in tenors:
                try:
                    q = cnbc.quote(YieldKey(source, kind, cc, years))
                except C.CompositeError:
                    continue
                if q.observation.date >= oldest:
                    out.setdefault(COUNTRY_KEYS[cc], {})[years] = q
        return out
    return _within(6, run)


def quote_time(q):
    """'2026-12-21 17:05 EST': when the quote was made, in the terminal's time zone."""
    return dt.datetime.fromisoformat(q.observation.quote_ts).astimezone(_ZONE).strftime("%Y-%m-%d %H:%M %Z")


NO_MARKET = "CNBC market yields are not available just now: official yields only"


def _market_source(quotes):
    names = ", ".join(f"{q.key.country}{q.key.tenor}Y" for by_tenor in quotes.values() for q in by_tenor.values())
    return C.src("CNBC", f"market yields {names}: last quotes, separate from the official curve", "https://www.cnbc.com/bonds/")


def _market_covered(countries):
    return [c for c in countries if any(source == "cnbc" and COUNTRY_KEYS[cc] == c for source, _, cc in FEED_TENORS)]


def yield_curves(country="united_states,euro_area,united_kingdom,japan", compare="", source="official", **_):
    """Yield-curve chart: one line per country (and per comparison date). With source="auto", which the
    cards send, CNBC's latest market yields are added as separate open markers. Otherwise CNBC is not asked."""
    countries = C._split(country)
    horizons = [h.upper() for h in C._split(compare)]
    today = dt.date.today()
    latest = C.curves(countries, us_source=source)
    past = {}
    if horizons:
        # monthly curves count back from their own latest month (compare_target): fetch those dates too
        want = sorted({C.compare_target(c, C._latest(latest.get(c, {}))[0], today, h, latest["__src__"].get(c)) for c in countries if c in C.COUNTRIES for h in horizons} |
                      {C.horizon_date(today, h) for h in horizons})
        past = _earlier_curves(countries, want, source)
    data, i, used, missing, kinds, drawn, colors = [], 0, [], [], set(), [], {}
    for c in countries:
        if c not in C.COUNTRIES:
            continue
        label = C.COUNTRIES[c][0]
        d, pts = C._latest(latest.get(c, {}))
        if not pts:
            missing.append(label)
            continue
        drawn.append(d)
        code = latest["__src__"].get(c, C.COUNTRIES[c][1])
        sparse, lone = code == "oecd", len(pts) == 1
        used.append(C.curve_source(code, label))
        kinds.add(C.CURVE_KIND.get(code))
        tag = f" (monthly {d[:7]}: 3M and 10Y only)" if sparse else f" ({d}, {C.CURVE_KIND.get(code, '')}{f', {pts[0][0]:g}Y only' if lone else ''})".replace(", )", ")")
        series = [(label + tag, pts, "solid")]
        for h in horizons if _same_kind(past, c, code) else ():
            near = C.comparison_date(sorted(past.get(c, {})), C.compare_target(c, d, today, h, code), d, C._max_gap(c, code))
            if near:
                ppts = past[c][near]
                part = "" if sparse or len(ppts) >= len(pts) - 2 else " (" + ", ".join(_tenor_label(y) for y, _ in ppts) + " only)"
                used.append(C.curve_source(past.get("__src__", {}).get(c, code), label))
                series.append((f"{label} {h} ago ({near}){part}", ppts, "dot"))
        for name, pts, dash in series:
            if not pts or len(data) >= 10:
                continue
            col = C.PALETTE[i % len(C.PALETTE)] if dash == "solid" or len(countries) == 1 else C.PALETTE[(i - 1) % len(C.PALETTE)]
            if dash == "solid" or len(countries) == 1:
                i += 1
            colors.setdefault(c, col)
            data.append({"type": "scatter", "mode": "markers" if sparse or lone else "lines+markers", "name": name, "x": [p[0] for p in pts], "y": [p[1] for p in pts],
                         "line": {"width": 2, "color": col, "dash": dash}, "marker": {"size": 9 if sparse else 6, "color": col, "symbol": "diamond" if sparse else "circle"},
                         "hovertemplate": "%{x}y: %{y:.3f}%<extra>" + name + "</extra>"})
    if not data:
        raise C.CompositeError("No curve data for: " + ", ".join(missing or countries) + ".")
    covered = _market_covered(colors) if source == "auto" else []
    quotes = C.market_quotes(covered) if covered else {}
    for c, by_tenor in quotes.items():
        name = f"{C.COUNTRIES[c][0]} market yield (CNBC)"
        data.append({"type": "scatter", "mode": "markers", "name": name, "showlegend": False, "x": list(by_tenor), "y": [q.observation.yield_pct for q in by_tenor.values()],
                     "customdata": [C.quote_time(q) for q in by_tenor.values()], "marker": {"size": 11, "color": colors[c], "symbol": "diamond-open"},
                     "hovertemplate": "%{x}y: %{y:.3f}%, %{customdata}<extra>" + name + "</extra>"})
    lay = C._layout(True, hovermode="closest")
    ticks = {"1M": 1 / 12, "3M": 0.25, "6M": 0.5, "1Y": 1, "2Y": 2, "3Y": 3, "5Y": 5, "7Y": 7, "10Y": 10, "20Y": 20, "30Y": 30, "40Y": 40}
    # on a narrow card the page leaves out names that would run together, the last of this list first
    lay["meta"] = {"ticks": {"vals": list(ticks.values()), "text": list(ticks), "first": ["10Y", "2Y", "30Y", "5Y", "3M", "1Y", "1M", "20Y", "3Y", "6M", "7Y", "40Y"]}}
    lay["xaxis"].update({"type": "log", "tickvals": list(ticks.values()), "ticktext": list(ticks),
                         "title": {"text": "Maturity", "font": {"size": 10}}})
    xs = [x for t in data for x in t["x"] if x and x > 0]
    if xs:     # a little room at both ends: autorange ended on 30 and the 30Y label was dropped at the edge (review F3)
        lay["xaxis"]["range"] = [math.log10(min(xs)) - 0.06, math.log10(max(xs)) + 0.06]
    lay["yaxis"]["ticksuffix"] = "%"
    lay["yaxis"]["title"] = {"text": "Yield", "font": {"size": 10}}
    notes = (["No data: " + ", ".join(missing)] if missing else []) + \
        (["Zero-coupon and other yields are not directly comparable"] if "zero-coupon" in kinds and kinds - {"zero-coupon", "monthly averages"} else [])
    if quotes:
        last = max((q for by_tenor in quotes.values() for q in by_tenor.values()), key=lambda q: dt.datetime.fromisoformat(q.observation.quote_ts))
        notes.append(f"Open diamonds: market yields (CNBC), last {C.quote_time(last)}")
        used.append(_market_source(quotes))
    if notes:
        lay.setdefault("annotations", []).append(C._note("<br>".join(notes)))
    sessions = [q.observation.date for by_tenor in quotes.values() for q in by_tenor.values()]
    out = _dated({"data": data, "layout": lay, "sources": C.uniq_sources(used)}, drawn, sessions, [NO_MARKET] if covered and not quotes else [])
    if C._us_fallback(latest, source):
        out["fallback"] = C._us_fallback(latest, source)
    return out


def _dated(out, yields, others, notes=()):
    """`out` dated by its newest figure (as_of) and by its newest official yield (yield_as_of). A note gives the second
    when it is older, so that a quote or a policy rate never hides yields that stopped."""
    official = C.newest_date(yields)
    newest = C.newest_date([official, *others])
    newest = newest and C._contract.reader_date(newest) or newest        # Tokyo's morning is not a day newer than today's yields
    notes = [*notes, *([f"Newest official yield: {official}"] if official and newest[:10] > official[:10] else [])]
    return {**out, **({"notes": notes} if notes else {}), **({"as_of": newest, "yield_as_of": official} if newest else {})}


def _same_kind(past, country, code):
    """An earlier curve is comparable only when it has the same convention (a fallback may answer one request of two)."""
    old = past.get("__src__", {}).get(country)
    return old is None or C.CURVE_KIND.get(old) == C.CURVE_KIND.get(code)


def _tenor_label(years):
    months = years * 12
    if years >= 1:
        return f"{years:g}Y"
    return "1.5M" if abs(months - 1.5) < 1e-6 else f"{round(months)}M"


def _add_market(rows, by_tenor):
    """CNBC's yield beside the official one of the same tenor, or on a row of its own where there is none."""
    have = {r["maturity_years"]: r for r in rows}
    for years, q in by_tenor.items():
        row = have.get(years)
        if row is None:
            row = {"maturity": _tenor_label(years), "maturity_years": float(years), "yield": None, "as_of": None, "source": "CNBC (market)"}
            rows.append(row)
        row["market"], row["market_at"] = q.observation.yield_pct, C.quote_time(q)
    rows.sort(key=lambda r: r["maturity_years"])


def yield_curve_table(country="united_states", compare="1M,1Y", source="official", **_):
    """Each selected country's curve by maturity (up to 4, in the order picked), today against earlier dates, with changes
    in basis points. Only the first country was shown before, so adding one to the tab's Country list left the table
    on the first (review F3); with several countries each row says its country. source="auto" adds CNBC's market yields."""
    cs = [c for c in C._split(country)][:4] or ["united_states"]
    bad = [c for c in cs if c not in C.COUNTRIES]
    if bad:
        raise C.CompositeError(f"No curve source for '{bad[0]}'. Available: {', '.join(C.COUNTRIES)}")
    horizons = [h.upper() for h in C._split(compare)]
    rows, sources, missing, shown, fallback = [], [], [], [], ""
    covered = _market_covered(cs) if source == "auto" else []
    quotes = C.market_quotes(covered) if covered else {}
    for c in cs:
        try:
            r, s = C._curve_table(c, horizons, source)
        except C.CompositeError:
            missing.append(C.COUNTRIES[c][0])
            continue
        if c == "united_states" and source != "fred" and s[0].get("name") == "FRED":
            fallback = C.FALLBACK_US_CURVE
        _add_market(r, quotes.get(c, {}))
        shown.append(c)
        rows += [dict({"country": C.COUNTRIES[c][0]}, **x) for x in r] if len(cs) > 1 else r
        sources += s
    if not rows:
        raise C.CompositeError("No curve data for " + ", ".join(missing) + ".")
    dates = [r["as_of"] for r in rows]
    quotes = {c: quotes[c] for c in shown if c in quotes}
    if quotes:
        sources.append(_market_source(quotes))
    out = _dated({"results": rows, "sources": C.uniq_sources(sources)}, dates, [q.observation.date for by_tenor in quotes.values() for q in by_tenor.values()],
                 [NO_MARKET] if covered and not quotes else [])
    if missing:
        out["note"] = "No curve data for " + ", ".join(missing) + "."
    if fallback:
        out["fallback"] = fallback
    return out


def _curve_table(c, horizons, source):
    """(rows, sources): today's curve of one country with its earlier values, and who published each of them."""
    today = dt.date.today()
    got = C.curves([c], us_source=source)
    d0, now = C._latest(got.get(c, {}))
    if not now:
        raise C.CompositeError(f"No curve data for {C.COUNTRIES[c][0]}.")
    used = got["__src__"].get(c, C.COUNTRIES[c][1])
    past = _earlier_curves([c], [C.compare_target(c, d0, today, h, used) for h in horizons], source) if horizons else {}
    earlier = past.get("__src__", {}).get(c, used)
    past = past.get(c, {}) if _same_kind(past, c, used) else {}
    cols = []
    for h in horizons:
        # within 20 days of the target (45 for monthly OECD data), and never the latest curve itself
        near = C.comparison_date(sorted(past), C.compare_target(c, d0, today, h, used), d0, C._max_gap(c, used))
        if near:
            cols.append((h, near, dict(past[near])))
    rows = []
    src = C.COUNTRIES[c][1]
    for my, rate in now:
        row = {"maturity": _tenor_label(my), "maturity_years": my, "yield": rate, "as_of": d0, "source": C.curve_label(used)}
        for h, near, pts in cols:
            # same maturity on the earlier date; Brazil's bonds have fixed maturity dates, so their curve is interpolated
            old = pts.get(my) if src != "tesouro" else C._interp(sorted(pts.items()), my)
            row[f"y_{h.lower()}"] = old
            row[f"chg_{h.lower()}"] = round((rate - old) * 100, 1) if old is not None else None
            row[f"d_{h.lower()}"] = near if old is not None else None      # the date actually compared against
        rows.append(row)
    return rows, [C.curve_source(code, C.COUNTRIES[c][0]) for code in dict.fromkeys([used] + [earlier] * bool(cols))]


G10_KEYS = ["united_states", "euro_area", "germany", "united_kingdom", "japan", "canada", "switzerland", "australia", "new_zealand", "sweden", "norway"]


# Sessions a feed may be behind before its row says "older data": two by default (today's is not out yet and publishers
# take a day). More where the publisher is slower, or where single holidays are missing from cnbc._closed.
LATE_SESSIONS = {"boe": 3, "boc": 3, "riks": 3, "bde": 4, "rba": 7, "norges": 4, "tesouro": 4, "mof": 3, "chinabond": 3, "mas": 4}
# The same around the long holidays (first and last month-day), which close these markets for up to seven weekdays.
LONG_HOLIDAYS = {"chinabond": (9, ("01-20", "03-05"), ("05-01", "05-08"), ("10-01", "10-12")),
                 "mof": (6, ("01-01", "01-08"), ("04-29", "05-10"), ("09-17", "09-28"), ("12-30", "12-31"))}
_CODES = {name: cc for cc, name in COUNTRY_KEYS.items()} | {"euro_area": "DE"}


def sessions_behind(country, day, today):
    """Sessions after `day` up to today: weekdays, less the main closures of that market."""
    last = dt.date.fromisoformat(day)
    days = (last + dt.timedelta(days=i) for i in range(1, (today - last).days + 1))
    return sum(not cnbc._closed(_CODES.get(country, ""), d) for d in days)


def is_late(src, country, day, today):
    """Whether a feed is further behind than its publisher normally is."""
    most, *spans = LONG_HOLIDAYS.get(src, (0,))
    usual = LATE_SESSIONS.get(src, 2)
    return C.sessions_behind(country, day, today) > (most if any(a <= today.isoformat()[5:] <= b for a, b in spans) else usual)


def _bp(new, old):
    return round((new - old) * 100, 1)


def _with_market(rows):
    """(rows, quotes): CNBC's 10-year yield and its change since the last completed close, in columns of their own."""
    shown = {r["key"] for r in rows}
    keys = {COUNTRY_KEYS[cc]: YieldKey(source, kind, cc, 10) for (source, kind, cc) in FEED_TENORS if source == "cnbc" and COUNTRY_KEYS[cc] in shown}
    quotes = {c: q[10] for c, q in C.market_quotes(list(keys)).items() if 10 in q}
    today = C._today()

    def move(item):
        country, q = item
        try:
            # _collect keeps the cleaning notes of two years of bars off a board that shows none of them
            bars = C._collect(lambda: cnbc.history(q.key, (today - dt.timedelta(days=30)).isoformat(), (today + dt.timedelta(days=1)).isoformat()))
            return country, q.change(bars.value if isinstance(bars, C.Partial) else bars)
        except C.CompositeError as e:
            if q.key.country != "NZ":       # its closes carry ambiguous dates and are always refused: no use asking again
                C.partial_from(e, "CNBC's daily closes (market changes)")
            return country, None      # the quote stands without a change

    def run():
        with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
            return dict(pool.map(move, quotes.items()))
    moves, out = _within(12, run), []
    for r in rows:
        q = quotes.get(r["key"])
        if q:
            r = dict(r, market10=q.observation.yield_pct, market10_at=C.quote_time(q))
            if moves.get(r["key"]):
                r["market10_vs"], r["market10_chg"] = moves[r["key"]][0], round(moves[r["key"]][1], 1)
        out.append(r)
    return out, quotes


def global_yields(countries="", source="official", **_):
    """Sovereign yields by country and maturity, with slope, 10Y changes and the policy rate. countries="g10" (or a
    list of keys) keeps those rows: the Overview card showed 42 rows and pushed Market News down to two headlines (review G2).
    source="auto", which the cards send, adds CNBC's 10-year market yield. No official figure is computed with it."""
    def run():
        today = C._today()
        keys = [k for k, v in C.COUNTRIES.items() if v[1] != "oecd"]          # the rest come from the OECD block below
        past = {}
        # Policy and monthly rates load beside all the curves, so that a slow one of them cannot use up their time.
        with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
            policy, monthly = (ex.submit(_within, 40, fn) for fn in (C._policy_series, C.rates_by_country))
            latest = C.curves(keys, benchmarks=True)
            for h in ("1M", "1Y"):        # one date per call: each source then returns its curve closest to that date
                try:
                    old = C.curves(keys, [C.horizon_date(today, h)], benchmarks=True)
                    for c in keys:
                        if _same_kind(old, c, latest.get("__src__", {}).get(c, C.COUNTRIES[c][1])):
                            past.setdefault(c, {}).update(old.get(c, {}))
                except C.CompositeError as e:
                    C.partial_from(e, f"curves of {h} ago (change columns)")
        try:
            pol = policy.result()                # daily where current: a decision this month is the rate shown
        except C.CompositeError as e:
            C.partial_from(e, "policy rates (BIS)")
            pol = {}
        rows = []
        for c in keys:
            label, src, _, iso = C.COUNTRIES[c]
            d, pts = C._latest(latest.get(c, {}))
            if not pts:
                continue
            pick = C._interp if src == "tesouro" else C._pick
            src = latest.get("__src__", {}).get(c, src)
            if src == "oecd":        # a failed daily feed: the monthly block below labels these rates
                continue
            row = {"country": label, "key": c, "as_of": d, "source": C.curve_label(src), "_src": src}
            for field, years, _ in C.TENORS:
                row[field] = pick(pts, years)
            if row.get("y30") is None and src == "boc":
                row["y30"] = C._pick(pts, 30)
            if row.get("y10") is not None and row.get("y2") is not None:
                row["slope_2s10s"] = _bp(row["y10"], row["y2"])
            for h, field in (("1M", "y10_chg_1m"), ("1Y", "y10_chg_1y")):
                near = C.comparison_date(sorted(past.get(c, {})), C.horizon_date(today, h), d, 20) if row.get("y10") is not None else None
                old = pick(sorted(past[c][near]), 10) if near else None
                if old is not None:
                    row[field] = _bp(row["y10"], old)
            ser = pol.get(iso) if iso else None
            if ser:
                row["policy"], row["policy_as_of"] = ser[-1][1], ser[-1][0]      # the date in that bank's series
                row["_bank"] = iso
            row["age"] = (today - dt.date.fromisoformat(d)).days
            row["_late"] = is_late(src, c, d, today)
            row["freq"] = "daily" + (" (interpolated)" if src == "tesouro" else "")
            rows.append(row)
        # Countries with no daily curve, or one that stopped before the newest month: fall back to the monthly OECD 3M / 10Y rates.
        try:
            rbc = monthly.result()
            oecd = {r["country"]: r for r in rbc["results"]}
            monthly_src = [s for s in rbc.get("sources", []) if "immediate" not in s["detail"].lower() and "overnight" not in s["detail"].lower()]
        except C.CompositeError as e:
            C.partial_from(e, "monthly rates (OECD)")
            oecd, monthly_src = {}, []
        alias = {"Korea": "south_korea", "China (People's Republic of)": "china", "Euro area (20 countries)": "euro_area", "Czechia": "czech_republic", "Türkiye": "turkey"}
        by_key = {r["key"]: r for r in rows}
        for name, o in oecd.items():
            key = alias.get(name, name.lower().replace(" ", "_"))
            have = by_key.get(key)
            month = str(o.get("as_of") or "")[:7]
            if o.get("y10") is None or have and have["as_of"][:7] >= month:
                if have and have.get("m3") is None and o.get("m3") is not None:      # a daily curve without bills
                    have.update(m3=o["m3"], _m3_kind="interbank", _m3_month=str(o.get("_m3_month") or month))
                continue
                       # YYYY-MM: aged from the first of that month, never assumed recent
            try:
                age = (today - dt.date.fromisoformat(month + "-01")).days if len(month) == 7 else 9999
            except ValueError:
                age = 9999
            new = {"country": monthly_name(key) if key in C.COUNTRIES else name, "key": key, "as_of": month, "m3": o.get("m3"), "y10": o.get("y10"),
                   "y10_chg_1m": o.get("y10_chg_1m"), "y10_chg_1y": o.get("y10_chg_1y"), "freq": "monthly", "age": age, "source": C.curve_label("oecd"),
                   "policy": have.get("policy") if have else None, "policy_as_of": have.get("policy_as_of") if have else None, "_bank": have.get("_bank") if have else None, "_m3_kind": "interbank"}
            if have:
                rows[rows.index(have)] = new
            else:
                iso = "XM" if name in C.EURO_MEMBERS else next((k for k, v in C.ISO_NAMES.items() if v == name), None)
                if iso and pol.get(iso):
                    new["policy_as_of"], new["policy"] = pol[iso][-1]
                    new["_bank"] = iso
                rows.append(new)
        rows = [r for r in rows if r["age"] <= 400]
        order = ["united_states", "euro_area", "germany", "france", "italy", "spain", "netherlands", "united_kingdom", "switzerland", "japan", "canada", "australia", "new_zealand",
                 "sweden", "norway", "denmark", "china", "singapore", "south_korea", "india", "brazil", "mexico", "south_africa", "poland"]
        rows.sort(key=lambda r: (order.index(r["key"]) if r["key"] in order else len(order), r["country"]))
        for r in rows:
            # a monthly average is normally 1-2 months old when published: "older data" after 75 days
            age, late = r.pop("age"), r.pop("_late", False)
            notes = ["older data"] if late or r["freq"] == "monthly" and age > 75 else []
            if r.get("_m3_kind") == "interbank" and r.get("m3") is not None:
                month = r.get("_m3_month", "")
                if month and (C._today() - dt.date.fromisoformat(month + "-01")).days > 75:
                    notes.append("older 3M data")
                notes.append(f"3M = interbank rate, monthly {month}" if month else "3M = interbank rate")
            r["note"] = "; ".join(notes)
        if not rows:
            raise C.CompositeError("No sovereign yield data returned.")
        used = [C.curve_source(c) for c in dict.fromkeys(r.pop("_src") for r in rows if r.get("_src"))]
        if any(r.get("_m3_kind") == "interbank" for r in rows):
            used += monthly_src
        used += C.policy_sources(pol.get("__meta__"), {r["_bank"] for r in rows if r.get("_bank")})
        for r in rows:
            r.pop("_src", None)
            r.pop("_bank", None)
        out = {"results": rows, "sources": C.uniq_sources(used)}
        if C._us_fallback(latest):
            out["fallback"] = C._us_fallback(latest)
        return out
    out = C.cached(("global_yields",), 900, run)
    want = G10_KEYS if str(countries or "").strip().lower() == "g10" else C._split(countries)
    if want:
        out = dict(out, results=[r for r in out["results"] if r["key"] in want])
        if not out["results"]:
            known = [C.COUNTRIES[k][0] for k in want if k in C.COUNTRIES]
            raise C.CompositeError(f"No yields for {', '.join(known)} just now." if known else "Unknown country: " + ", ".join(want), kind="upstream" if known else "input")
    notes, quotes = [], {}
    if source == "auto":
        rows, quotes = _with_market(out["results"])
        if quotes:
            out = dict(out, results=rows, sources=out["sources"] + [_market_source({c: {10: q} for c, q in quotes.items()})])
        elif _market_covered([r["key"] for r in rows]):
            notes.append(NO_MARKET)
    # dated by the newest figure shown: a curve or monthly rate (row as_of), a policy rate (its BIS date) or a quote
    return _dated(out, [r.get("as_of") for r in out["results"]],
                  [r.get("policy_as_of") for r in out["results"]] + [q.observation.date for q in quotes.values()], notes)
