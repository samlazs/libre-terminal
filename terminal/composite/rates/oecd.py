"""OECD and FRED MEI interest-rate history and cross-country rate tables."""

from __future__ import annotations

import datetime as dt
import re

import composite as C
from composite.core import contract as K

from .curve_sources import CURVE_FEEDS
from .sovereign import COUNTRY_KEYS, TENORS, load_yield


def _oecd_series(duration):
    """{country: [[iso_date, rate_pct], ...]} since 2000 for every OECD country.

    OECD limits requests per hour, and this data is monthly, so it is fetched once per
    duration and kept on disk for 12 hours. Every rates view below reads from this copy.
    """
    def run():
        # end_date matters: without it OECD answers "all countries" with only the last ~15 months
        rows = C.api(C.V5, "economy/interest_rates", provider="oecd", country="all", duration=duration, start_date="2000-01-01", end_date=dt.date.today().isoformat())
        out = {}
        for r in rows or []:
            if r.get("value") is not None:
                out.setdefault(str(r.get("country")).replace("’", "'"), []).append([str(r.get("date"))[:10], round(float(r["value"]) * 100, 4)])
        for k in out:
            out[k].sort()
        if not out:
            raise C.CompositeError("OECD returned no interest-rate data.")
        return out
    return C.cached_disk(f"oecd_rates_{duration}", 12 * 3600, run)


def _oecd_latest(duration):
    try:
        return C._oecd_series(duration)
    except C.CompositeError as e:
        C.partial_from(e, f"OECD {duration} interest rates")
        return {}


OECD_ALIAS = {"south_korea": "korea", "euro_area": "euro_area", "czech_republic": "czechia", "slovakia": "slovak_republic", "turkey": "türkiye"}

DURATIONS = {"immediate": "Overnight", "short": "3-month", "long": "10-year"}


def _oecd_key(name):
    return re.sub(r"\s*\(.*?\)", "", name).strip().lower().replace(" ", "_")


# FRED republishes the OECD's monthly interest-rate series (Main Economic Indicators) under fixed ids: the same numbers,
# without OECD's request limit. Used when OECD refuses, or when the card's source is set to FRED.
FRED_MEI = {"united_states": "US", "euro_area": "EZ", "germany": "DE", "france": "FR", "italy": "IT", "spain": "ES", "united_kingdom": "GB", "japan": "JP",
            "canada": "CA", "australia": "AU", "south_korea": "KR", "switzerland": "CH", "sweden": "SE", "norway": "NO", "denmark": "DK", "netherlands": "NL",
            "belgium": "BE", "austria": "AT", "portugal": "PT", "ireland": "IE", "greece": "GR", "finland": "FI", "poland": "PL", "czech_republic": "CZ",
            "hungary": "HU", "new_zealand": "NZ", "mexico": "MX", "chile": "CL", "colombia": "CO", "israel": "IL", "south_africa": "ZA", "india": "IN"}

FRED_MEI_PREFIX = {"long": "IRLTLT01", "short": "IR3TIB01", "immediate": "IRSTCI01"}


def oecd_source(duration):
    return C.src("OECD", f"{DURATIONS.get(duration, duration)} interest rates (Main Economic Indicators), monthly", "https://data-explorer.oecd.org/")


def _fred_mei(keys, duration, start):
    """{country key: [[date, value]]} from FRED's copies of the OECD series, one cached request per series."""
    want = {k: f"{FRED_MEI_PREFIX[duration]}{FRED_MEI[k]}M156N" for k in keys if k in FRED_MEI}

    def one(item):
        k, sid = item
        try:
            ser, _m = C._fred([sid], start)
            return k, sid, ser.get(sid) or []
        except C.CompositeError:
            return k, sid, []
    out = {}
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        for k, sid, pts in ex.map(one, want.items()):
            if pts:
                out[k] = (sid, pts)
    return out


FALLBACK_OECD = "OECD did not answer: FRED's copies of the same OECD series are shown"

FALLBACK_US_CURVE = "U.S. curve: the Federal Reserve route did not answer, FRED's H.15 constant maturities are shown"


OECD_FROM = "2000-01-01"
# The countries whose official 10-year yield is read day by day: {key: (feed, sovereign.py country, convention)}
DAILY_10Y = {"united_states": ("treasury", "US", "par"), "united_kingdom": ("boe", "UK", "zero-coupon"), "japan": ("mof", "JP", "bond yields"),
             "canada": ("boc", "CA", "bond yields"), "sweden": ("riks", "SE", "benchmark"),
             **{COUNTRY_KEYS[cc]: (code, cc, convention) for code, (cc, convention) in CURVE_FEEDS.items()}}


def _spans(code, lo, hi):
    """[(first, last day)], newest first. Treasury and the Bundesbank take one request a year, so these load side by side,
    four years each (before 1990 one request answers for every U.S. year). Other feeds answer for all years at once."""
    if code not in ("treasury", "bbssy", "bbsis"):
        return [(lo, hi)]
    out, first, year = [], int(lo[:4]), int(hi[:4])
    while year >= first:
        low = max(first, year - 3, 1990) if year >= 1990 else first
        out.append((max(lo, f"{low}-01-01"), min(hi, f"{year}-12-31")))
        year = low - 1
    return out


def official_daily(code, convention, cc, tenor, start):
    """[YieldSeries, ...], oldest first: one official daily yield since `start`. When older years fail or run out of
    time, the newer ones are served and the gap is named."""
    today = C._today()
    # ChinaBond answers month by month: a first load of twenty years would take minutes.
    lo = max(start, f"{today.year - 1}-01-01") if code == "chinabond" else start
    source = "official" if ("official", convention, cc) in TENORS else code
    name = C.CURVE_SHORT.get(code, "Bundesbank")
    token = K.set_deadline(40)      # leaves time for the rates that stand in

    def part(span):
        try:
            return load_yield(f"YIELD:{cc}{tenor}Y", *span, source=source, convention=convention)
        except C.CompositeError as e:
            return e
    try:
        spans, out = _spans(code, lo, (today + dt.timedelta(days=1)).isoformat()), []
        with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
            parts = list(pool.map(part, spans))
    finally:
        K._DEADLINE.reset(token)
    for span, got in zip(spans, parts):
        if isinstance(got, C.CompositeError):
            if not out:
                raise got
            C.partial_from(got, f"{name} before {int(span[1][:4]) + 1}")
            break
        if got.rows:
            out.insert(0, got)
    if not out:
        raise C.CompositeError(f"{name} has no {tenor}-year yields since {lo[:4]}.", kind="upstream")
    return out


def _daily_10y(keys, start):
    """{key: ([[date, pct], ...], [feeds used]) or the error}: each country's official daily 10-year yield since `start`."""
    def load(key):
        code, cc, convention = DAILY_10Y[key]
        try:
            parts = official_daily(code, convention, cc, 10, start)
        except C.CompositeError as e:
            return key, e
        return key, ([[r.date, r.yield_pct] for got in parts for r in got.rows],
                     [s for got in parts for s in ([p.key.source for p in getattr(got, "segments", ())] or [code])])
    with C.cf.ThreadPoolExecutor(max_workers=8) as pool:
        return dict(pool.map(load, [k for k in keys if k in DAILY_10Y]))


def rate_history(country="united_states", duration="long", start="2000", source="auto", **kw):
    """Rate history for the chosen countries. 10-year yields are each country's official daily yield where there is one
    (DAILY_10Y) and OECD's monthly average elsewhere, before the daily one starts or after it stopped (dotted) and when it fails. Overnight and
    3-month rates are OECD's, monthly. source="oecd" or "fred" (its copies of the OECD series) reads monthly rates only;
    with "auto" FRED fills in when OECD refuses or lacks a country."""
    duration = duration if duration in DURATIONS else "long"
    source = source if source in ("oecd", "fred") else "auto"
    start, today = max(C.range_start(kw.get("range"), start, "2000"), "1950-01-01"), C._today()
    if start > today.isoformat():
        raise C.CompositeError(f"Rate history cannot start in {start[:4]}: choose an earlier year.", kind="input")
    keys = list(dict.fromkeys(c.strip().lower().replace(" ", "_") for c in C._split(country)))[:8]
    by_day = source == "auto" and duration == "long"
    daily = C._daily_10y(keys, start) if by_day else {}
    failed = {k: v for k, v in daily.items() if isinstance(v, C.CompositeError)}
    daily = {k: v for k, v in daily.items() if k not in failed}
    for k, e in failed.items():
        C.partial_from(e, C.CURVE_SHORT[DAILY_10Y[k][0]])
    late = {k for k, (pts, _) in daily.items() if C.is_late(DAILY_10Y[k][0], k, pts[-1][0], today)}
    # monthly rates: the countries without daily ones, and the time before a daily history starts or after it stopped
    since = C.minus_months(dt.date.fromisoformat(max(start, OECD_FROM)), -1).isoformat()
    try:
        found, missing, fred_ids, oecd_err, newest = _monthly([k for k in keys if k not in daily or k in late or daily[k][0][0][0] > since], duration, start, source)
    except C.CompositeError as e:
        if not daily:
            raise
        C.partial_from(e, "monthly rates (OECD)")
        found, missing, fred_ids, oecd_err, newest = {}, [], [], None, ""
    name_of = lambda k: C.COUNTRIES[k][0] if k in C.COUNTRIES else k  # noqa: E731
    if oecd_err and missing:
        C.partial_from(oecd_err, "monthly rates (OECD) for " + ", ".join(map(name_of, missing)))
    # the legend shows each series' last value: one that stopped (Russia's 10Y ends 2018-06) says when, as in rates_by_country
    lasts = [d for d in (newest, *(v[1][-1][0][:10] for v in found.values())) if d]
    cutoff = C.minus_months(dt.date.fromisoformat(max(lasts)), STALE_MONTHS).isoformat() if lasts else ""
    traces, used, kinds, short = [], [], set(), []
    for i, key in enumerate(k for k in keys if k in daily or k in found):
        label = C.COUNTRIES[key][0] if key in daily else found[key][0]
        line = {"width": 2, "color": C.PALETTE[i % len(C.PALETTE)]}
        if key in daily:
            pts, codes = daily[key]
            kinds.add(C.CURVE_KIND[codes[-1]])
            used += [C.curve_source(code, f"{label} 10Y") for code in dict.fromkeys(reversed(codes))]
            months = found[key][1] if key in found else []
            older, newer = [p for p in months if p[0][:7] < pts[0][0][:7]], [p for p in months if key in late and p[0][:7] > pts[-1][0][:7]]
            if not older and pts[0][0] > since:
                short.append(f"{label} from {pts[0][0]}")
            if older and newer:
                older.append([pts[0][0], None])           # a break: the daily line is between them
            older += newer
            if older:
                kinds.add(C.CURVE_KIND["oecd"])
                traces.append({"type": "scatter", "mode": "lines", "name": f"{label} (OECD monthly average)", "legendgroup": key, "showlegend": False, "x": [p[0] for p in older],
                               "y": [p[1] for p in older], "line": dict(line, dash="dot"), "hovertemplate": "%{y:.2f}%<extra>" + label + " (OECD monthly average)</extra>"})
            else:
                found.pop(key, None)
            tag = f" ({pts[-1][0]}, {C.CURVE_KIND[codes[-1]]}{', older data' if key in late else ''})"
        else:
            pts = found[key][1]
            kinds.add(C.CURVE_KIND["oecd"])
            if key in failed:
                C.note_fallback(f"OECD's monthly rates for {label}", f"{C.CURVE_SHORT[DAILY_10Y[key][0]]} did not answer ({C.kind_of(failed[key]).replace('_', ' ')})")
            last = pts[-1][0][:7]
            tag = f" (last {last})" if pts[-1][0][:10] < cutoff else f" (monthly, {last})" if by_day else ""
        traces.append({"type": "scatter", "mode": "lines" if len(pts) > 20 else "lines+markers", "name": f"{label}  {pts[-1][1]:.2f}%{tag}", "legendgroup": key, "x": [p[0] for p in pts],
                       "y": [p[1] for p in pts], "line": line, "hovertemplate": "%{y:.2f}%<extra>" + label + "</extra>"})
    missing = [k for k in missing if k not in daily]
    if not traces:
        if oecd_err or failed:
            raise oecd_err or next(iter(failed.values()))
        # FRED has a series of every country in FRED_MEI, so an empty answer is its failure (_fred_mei drops the error)
        kind = "input" if not any(k in C.COUNTRIES or k in FRED_MEI for k in missing) else \
            "upstream" if source != "oecd" and any(k in FRED_MEI for k in missing) else "not_covered"
        raise C.CompositeError(f"No {DURATIONS[duration]} rate series for: " + ", ".join(map(name_of, missing)) + ". OECD and FRED cover OECD members plus a few partners.", kind=kind)
    lay = C._layout(by_day or len(traces) > 1)      # the legend says which lines are monthly, also when there is only one
    lay["yaxis"]["ticksuffix"] = "%"
    down = [name_of(k) for k in missing if oecd_err or k in failed]
    none = [name_of(k) for k in missing if not (oecd_err or k in failed)]
    notes = (["No series: " + ", ".join(none)] if none else []) + (["No answer just now: " + ", ".join(down)] if down else []) + \
        (["Dotted: OECD monthly averages, where there are no daily yields"] if any(t["line"].get("dash") for t in traces) else []) + \
        (["Shorter daily history: " + ", ".join(short)] if short else []) + \
        ([("Zero-coupon and other yields" if "zero-coupon" in kinds else "Different kinds of yield (see legend)") + " are not directly comparable"] if by_day and len(kinds) > 1 else [])
    if notes:
        lay["annotations"] = [C._note("<br>".join(notes))]
    if any(v[2] == "oecd" for v in found.values()):
        used.append(C.oecd_source(duration))
    for key, sid in fred_ids:
        if key in found:
            used.append(C.src("FRED", f"{sid} (OECD series republished by FRED)" + (" — OECD did not answer" if oecd_err else ""), f"https://fred.stlouisfed.org/series/{sid}"))
    freq = "daily" if daily else "monthly"
    out = {"data": traces, "layout": lay, "sources": C.uniq_sources(used), "controls": {"freq": freq, "ranges": C.FREQ_RANGES[freq], "range": kw.get("range")}}
    if oecd_err and any(key in found for key, _ in fred_ids):                     # HANDOFF P2: the footer says the source changed, not only the source panel
        out["fallback"] = FALLBACK_OECD
    return out


def _monthly(keys, duration, start, source):
    """({key: (label, points, "oecd" or "fred")}, keys without a series, [(key, FRED id)], OECD's error, its newest month)."""
    if not keys:
        return {}, [], [], None, ""
    series, oecd_err = {}, None
    if source != "fred":
        try:
            series = C._oecd_series(duration)
        except C.CompositeError as e:
            if source == "oecd":
                raise
            oecd_err = e
    by_key = {C._oecd_key(n): n for n in series}
    newest = max((s[-1][0][:10] for s in series.values() if s), default="")
    found, need_fred = {}, []
    for key in keys:
        name = by_key.get(OECD_ALIAS.get(key, key)) or by_key.get(key)
        pts = [p for p in series.get(name, []) if p[0] >= start] if name else []
        if pts:
            found[key] = (re.sub(r"\s*\(.*?\)", "", name), pts, "oecd")
        elif source != "oecd":
            need_fred.append(key)
    fred_ids = []
    if need_fred:
        for key, (sid, pts) in C._fred_mei(need_fred, duration, start).items():
            pts = [p for p in pts if p[0] >= start]
            if pts:
                found[key] = (C.COUNTRIES[key][0] if key in C.COUNTRIES else key.replace("_", " ").title(), pts, "fred")
                fred_ids.append((key, sid))
    return found, [k for k in keys if k not in found], fred_ids, oecd_err, newest


def _month_ago(series, months, tolerance=20):
    """Value of a monthly [[iso, v], ...] series `months` before its last point (None if no point within tolerance days)."""
    if len(series) < 2:
        return None
    want = C.minus_months(dt.date.fromisoformat(series[-1][0][:10]), months)
    best = min(series[:-1], key=lambda p: abs((dt.date.fromisoformat(p[0][:10]) - want).days))
    return best[1] if abs((dt.date.fromisoformat(best[0][:10]) - want).days) <= tolerance else None


STALE_MONTHS = 3         # a monthly rate counts as current only if its last month is within 3 months of the newest one

LEG_NAMES = {"overnight": "overnight", "m3": "3M", "y10": "10Y"}


def _rate_rows(imm, short, long_):
    """Rows of rates_by_country from {country: [[iso, pct], ...]} per duration (OECD or FRED's copies).

    OECD keeps publishing countries whose series stopped years ago (Russia's 10Y ends 2018-06, Sweden's overnight
    2020-10, Türkiye's 3M 2008-04): a leg whose last month is more than STALE_MONTHS before the newest month of any
    country is blank, and the note says what it was and when. The slope needs both legs from months at most 45 days
    apart; 10Y changes need a current 10Y. A country with no current leg is not listed."""
    lasts = [s[-1][0][:10] for d in (imm, short, long_) for s in d.values() if s]
    if not lasts:
        return []
    cutoff = C.minus_months(dt.date.fromisoformat(max(lasts)), STALE_MONTHS).isoformat()
    rows = []
    for c in sorted(set(imm) | set(short) | set(long_)):
        legs = {"overnight": imm.get(c), "m3": short.get(c), "y10": long_.get(c)}
        fresh = {k: s for k, s in legs.items() if s and s[-1][0][:10] >= cutoff}
        if not fresh:
            continue
        row = {"country": c}
        for k in legs:
            row[k] = fresh[k][-1][1] if k in fresh else None
        row["_m3_month"] = fresh["m3"][-1][0][:7] if "m3" in fresh else None      # as_of is the oldest leg's
        row["as_of"] = min(s[-1][0][:7] for s in fresh.values())
        stale = [f"{LEG_NAMES[k]} (last {s[-1][0][:7]})" for k, s in legs.items() if s and k not in fresh]
        notes = ["stale, not shown: " + ", ".join(stale)] if stale else []
        l, s = fresh.get("y10"), fresh.get("m3")
        if l and s:
            if abs((dt.date.fromisoformat(l[-1][0][:10]) - dt.date.fromisoformat(s[-1][0][:10])).days) <= 45:
                row["slope"] = round((l[-1][1] - s[-1][1]) * 100, 1)
            else:
                notes.append("no slope: 10Y and 3M from different months")
        if l:
            for field, months in (("y10_chg_1y", 12), ("y10_chg_1m", 1)):
                old = C._month_ago(l, months)      # by date, so a gap in the series cannot shift it
                if old is not None:
                    row[field] = round((l[-1][1] - old) * 100, 1)
        row["note"] = "; ".join(notes)
        rows.append(row)
    return rows


def rates_by_country(source="auto", **_):
    """Overnight, 3-month and 10-year rates for about 40 countries (OECD, monthly; FRED's copies of the same series when
    OECD refuses, or when source="fred")."""
    source = source if source in ("oecd", "fred") else "auto"

    def from_fred():
        start = f"{dt.date.today().year - 2}-01-01"
        got = {d: C._fred_mei(list(FRED_MEI), d, start) for d in ("immediate", "short", "long")}
        names = {k: C.COUNTRIES[k][0] if k in C.COUNTRIES else k.replace("_", " ").title() for k in FRED_MEI}
        return [{names[k]: pts for k, (sid, pts) in got[d].items()} for d in ("immediate", "short", "long")], \
            [C.src("FRED", f"OECD interest-rate series republished by FRED ({FRED_MEI_PREFIX[d]}xxM156N), {DURATIONS[d]}", "https://fred.stlouisfed.org/tags/series?t=interest+rate%3Boecd")
             for d in ("immediate", "short", "long") if got[d]]

    def run():
        used = [C.oecd_source(d) for d in ("immediate", "short", "long")]
        if source == "fred":
            (imm, short, long_), used = from_fred()
        else:
            imm, short, long_ = (C._oecd_latest(d) for d in ("immediate", "short", "long"))     # one at a time: OECD limits request rates
            if not (imm or short or long_):
                if source == "oecd":
                    C._oecd_series("long")          # nothing cached and OECD unavailable: surface its error message
                (imm, short, long_), used = from_fred()
                if not (imm or short or long_):
                    C._oecd_series("long")
                return {"results": C._rate_rows(imm, short, long_), "sources": used, "fallback": FALLBACK_OECD}
        return {"results": C._rate_rows(imm, short, long_), "sources": used}
    return C.cached(("oecd_rates", source), 900, run)
