"""Butterflies, roll-down and carry of five government curves, each against its own history.

/x/curve_butterflies  2s5s10s and 2s10s30s of the U.S., Germany, the UK, Canada and Japan, with one- and three-year z-scores.
/x/curve_carry        roll-down and carry over 3 and 12 months at 2, 5, 10 and 30 years, as basis points of yield.
/x/curve_rv_history   one of these figures through time, with its rolling one-year average, band and z-score.

Every figure is worked out inside one published curve of one convention: par, zero-coupon and benchmark yields are never
combined, and a maturity the curve does not publish is only ever placed between that curve's own neighbours, in a straight line.
The daily yields come from the same saved partitions the yield charts use (yield_store)."""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import composite as C

from . import bundesbank, yield_store
from .curves import is_late
from .sovereign import COUNTRY_KEYS, YieldKey, _batch_years, load_yield


@dataclass(frozen=True)
class Basis:
    source: str
    convention: str
    label: str                      # said on the card
    years: tuple                    # maturities read, no more than the figures need
    kind: str                       # "par" (semiannual coupons) or "zero"
    feed: str                       # curve_sources code


CURVES = {
    "US": Basis("official", "par", "Par yields", (1, 2, 3, 5, 7, 10, 20, 30), "par", "treasury"),
    "DE": Basis("bbsis", "zero-coupon", "Zero-coupon (Svensson)", (1, 2, 4, 5, 9, 10, 29, 30), "zero", "buba"),
    "UK": Basis("official", "zero-coupon", "Zero-coupon (fitted)", (1, 2, 4, 5, 9, 10, 29, 30), "zero", "boe"),
    "CA": Basis("official", "bond yields", "Benchmark bonds", (2, 3, 5, 7, 10, 30), "par", "boc"),
    "JP": Basis("official", "bond yields", "Constant maturity", (1, 2, 4, 5, 9, 10, 25, 30), "par", "mof"),
}
BY_COUNTRY = {COUNTRY_KEYS[cc]: cc for cc in CURVES}
FLIES = {"2s5s10s": (2, 5, 10), "2s10s30s": (2, 10, 30)}
POINTS = (2, 5, 10, 30)
MEASURES = {"fly_2s5s10s": "2s5s10s butterfly", "fly_2s10s30s": "2s10s30s butterfly", **{f"roll_{n}y": f"{n}Y roll-down, 12 months" for n in POINTS}}
MEASURE_OPTIONS = [{"label": v, "value": k} for k, v in MEASURES.items()]
COUNTRY_OPTIONS = [{"label": C.COUNTRIES[key][0], "value": key} for key in BY_COUNTRY]
FUNDING = 1                         # years: the point of the same curve a position is funded at
DEFAULT_RANGE = "3Y"
FIRST_DAY = "1999-01-01"
MIN_SHARE = 0.85                    # of a window's weekdays that need a figure: holidays take up to 7%
BREAK_DAYS = 21                     # a line is broken over a longer hole
# The Treasury published no 30-year yield between these sessions. H.15 fills part of the hole on another footing: it is not used here.
US30_LAST, US30_AGAIN = "2002-02-15", "2006-02-09"


# ---------------------------------------------------------------- arithmetic, one curve at a time
def fly_bp(short, belly, long):
    """2 x belly - short - long, in basis points: positive when the belly yields more than the wings (is cheap to them)."""
    return (2 * belly - short - long) * 100


def neighbours(years, target):
    """The published maturities a point lies between: (below, above, weight of above). None outside the curve."""
    below = max((y for y in years if y <= target), default=None)
    above = min((y for y in years if y >= target), default=None)
    if below is None or above is None:
        return None
    return below, above, 0.0 if above == below else (target - below) / (above - below)


def roll_bp(at, years, n, horizon):
    """Yield at n years minus the yield where the bond stands after `horizon` years on an unchanged curve, in basis points.
    at: {maturity: yield} of one day. None without all the points it needs."""
    where = neighbours(years, n - horizon)
    if where is None:
        return None
    below, above, w = where
    if any(at.get(k) is None for k in (n, below, above)):
        return None
    return (at[n] - (at[below] + w * (at[above] - at[below]))) * 100


def duration(kind, years, pct):
    """Points of return lost over the period per point the yield has risen at its end, with `years` left then. A par bond: its
    modified duration, as its coupons are paid out. A zero: its years, as its price has grown by the yield meanwhile."""
    y = pct / 100
    return years if kind == "zero" or abs(y) < 1e-9 else (1 - (1 + y / 2) ** (-2 * years)) / y


def carry_bp(at, n, horizon, kind):
    """Yield earned over the curve's own 1-year yield during `horizon` years, spread over the duration left: basis points of
    yield, so that it adds to the roll-down. Their sum is about how far the whole curve may move up before the position loses."""
    if at.get(n) is None or at.get(FUNDING) is None:
        return None
    return (at[n] - at[FUNDING]) * 100 * horizon / duration(kind, n - horizon, at[n])


def rolling(points, window):
    """[(mean, standard deviation)] of the window that ends at each of points ([day, value], oldest first), that day included;
    None where the window is not covered. Sample standard deviation."""
    if not points:
        return []
    days = [dt.date.fromisoformat(d) for d, _ in points]
    base = points[0][1]                 # sums of differences, so that nothing is lost to rounding
    out, lo, total, squares = [], 0, 0.0, 0.0
    for i, (_, v) in enumerate(points):
        total += v - base
        squares += (v - base) ** 2
        since = C.horizon_date(days[i], window)
        while days[lo] < since:
            total -= points[lo][1] - base
            squares -= (points[lo][1] - base) ** 2
            lo += 1
        n = i - lo + 1
        if (days[0] - since).days > 7 or n < MIN_SHARE * (days[i] - since).days * 5 / 7:
            out.append(None)
            continue
        out.append((base + total / n, math.sqrt(max(squares - total * total / n, 0) / (n - 1))))
    return out


def zscore(value, stats):
    """None too for a figure that never moved: its spread is nothing but rounding."""
    return None if stats is None or stats[1] < 1e-6 else (value - stats[0]) / stats[1]


def change(points, period, slack=6):
    """Latest value minus the one a calendar period before it (or up to `slack` days earlier); None past that."""
    target = C.horizon_date(dt.date.fromisoformat(points[-1][0]), period)
    past = next((p for p in reversed(points) if p[0] <= target.isoformat()), None)
    return points[-1][1] - past[1] if past and (target - dt.date.fromisoformat(past[0])).days <= slack else None


# ---------------------------------------------------------------- the saved curves
class Curve:
    """One country's daily yields by maturity, all from its Basis. errors: the maturities that did not answer."""

    def __init__(self, cc, series, errors=()):
        self.cc, self.basis, self.errors = cc, CURVES[cc], tuple(errors)
        self.days, self.feeds = {}, []
        for n, runs in series.items():
            for part in (p for s in runs for p in getattr(s, "segments", ()) or [s]):
                if part.rows and part.key.source not in self.feeds:
                    self.feeds.append(part.key.source)
                for r in part.rows:
                    self.days.setdefault(r.date, {})[n] = r.yield_pct

    def fly(self, name):
        s, b, l = FLIES[name]
        return [(d, fly_bp(at[s], at[b], at[l])) for d, at in sorted(self.days.items()) if {s, b, l} <= at.keys()]

    def roll(self, n, horizon=1):
        got = ((d, roll_bp(at, self.basis.years, n, horizon)) for d, at in sorted(self.days.items()))
        return [p for p in got if p[1] is not None]

    def measure(self, name):
        kind, _, what = name.partition("_")
        return self.fly(what) if kind == "fly" else self.roll(int(what[:-1]))

    @property
    def sources(self):
        code = self.basis.feed
        codes = [f for f in self.feeds if f in ("treasury", "fed", "fred")] if self.cc == "US" else [code]
        return [curve_source(self.cc, c) for c in codes or [code]]


def curve_source(cc, code=None):
    b = CURVES[cc]
    return C.curve_source(code or b.feed, f"{C.COUNTRIES[COUNTRY_KEYS[cc]][0]}, {b.label[0].lower() + b.label[1:]}")


def _german(key, start, end):
    """All maturities in one request, shared by the threads that read them."""
    years, first = CURVES["DE"].years, bundesbank.first_day(key)

    def load(k, lo, hi):
        return C.cached(("bbsis", years, lo, hi), 300, lambda: bundesbank.spots(years, lo, hi))[k.tenor]
    return yield_store.HISTORY.history(key, max(start, first), end, _batch_years(load, end, first))


def _series(cc, n, start, end):
    """One maturity's daily yields: a list of runs of sessions, oldest first."""
    b = CURVES[cc]
    if cc == "DE":
        return [_german(YieldKey(b.source, b.convention, cc, n), start, end)]
    spans = [(start, end)]
    if (cc, n) == ("US", 30) and start < US30_AGAIN:
        spans = [(start, US30_LAST)] * (start <= US30_LAST) + [(US30_AGAIN, end)]
    return [load_yield(f"YIELD:{cc}{n}Y", lo, hi, source=b.source, convention=b.convention) for lo, hi in spans]


def needed(cc, measure):
    """Maturities one figure needs."""
    kind, _, what = measure.partition("_")
    if kind == "fly":
        return FLIES[what]
    n = int(what[:-1])
    where = neighbours(CURVES[cc].years, n - 1)
    return tuple(sorted({n, *where[:2]})) if where else ()


def load(wanted, start, today):
    """{country: Curve or CompositeError} for {country: maturities}. A maturity that does not answer leaves its figures blank."""
    end = (today + dt.timedelta(days=1)).isoformat()
    jobs = [(cc, n) for cc, years in wanted.items() for n in years]

    def one(job):
        cc, n = job
        try:
            return _series(cc, n, start, end)
        except C.CompositeError as e:
            C.partial_from(e, f"{C.COUNTRIES[COUNTRY_KEYS[cc]][0]} {n}Y")
            return e
    with C.cf.ThreadPoolExecutor(max_workers=16) as ex:
        got = dict(zip(jobs, ex.map(one, jobs)))
    out = {}
    for cc in wanted:
        mine = {n: s for (c, n), s in got.items() if c == cc}
        errors = [s for s in mine.values() if isinstance(s, C.CompositeError)]
        good = {n: s for n, s in mine.items() if not isinstance(s, C.CompositeError) and any(run.rows for run in s)}
        out[cc] = Curve(cc, good, errors) if good else errors[0] if errors else C.CompositeError(f"No yields since {start}.", kind="not_covered")
    return out


def _all(today):
    """Every curve, with three years and a little more."""
    start = (C.horizon_date(today, "3Y") - dt.timedelta(days=45)).isoformat()
    curves = load({cc: b.years for cc, b in CURVES.items()}, start, today)
    good = [c for c in curves.values() if isinstance(c, Curve)]
    if not good:
        raise next(iter(curves.values()))
    return curves, good


def _day(today):
    return dt.date.fromisoformat(str(today)[:10]) if today else C._today()


def _late(rows, what, today):
    """A note naming the rows whose session is further behind than their publisher usually is."""
    late = {}
    for r in rows:
        cc = BY_COUNTRY[r["key"]]
        if r.get("date") and is_late(CURVES[cc].feed, r["key"], r["date"], today):
            late.setdefault((r["country"], r["date"]), []).append(r[what])
    each = sum(r["key"] == rows[0]["key"] for r in rows)
    named = [f"{country}{'' if len(which) == each else ' ' + ', '.join(which)} ({day})" for (country, day), which in late.items()]
    return [f"Older data than usual: {'; '.join(named)}."] if named else []


def _r(v, digits=1):
    return None if v is None else round(v, digits) + 0.0


def _head(cc):
    return {"key": COUNTRY_KEYS[cc], "country": C.COUNTRIES[COUNTRY_KEYS[cc]][0], "basis": CURVES[cc].label}


def _z(points, rows):
    for key, window in rows:
        yield key, _r(zscore(points[-1][1], rolling(points, window)[-1]), 2)


ONE_BASIS = ("Each curve keeps its own convention (see Basis): compare z-scores between countries rather than levels. Yields are published to 0.01 point in the U.S., "
             "Germany and Canada, so differences of 1 to 3 bp can be rounding.")


def curve_butterflies(today=None, **_):
    """One row per country and butterfly."""
    today = _day(today)
    curves, good = _all(today)
    rows = []
    for cc, curve in curves.items():
        for name, legs in FLIES.items():
            row = dict(_head(cc), structure=name)
            rows.append(row)
            points = curve.fly(name) if isinstance(curve, Curve) else []
            if not points:
                continue
            day, value = points[-1]
            at = curve.days[day]
            row.update(fly_bp=_r(value), chg_1w_bp=_r(change(points, "1W")), chg_1m_bp=_r(change(points, "1M")), date=day,
                       **dict(_z(points, (("z_1y", "1Y"), ("z_3y", "3Y")))), **{k: _r(at[n], 3) for k, n in zip(("short_pct", "belly_pct", "long_pct"), legs)})
    dates = [r["date"] for r in rows if r.get("date")]
    if not dates:
        raise C.CompositeError("No country has the maturities a butterfly needs.", kind="upstream")
    return {"results": rows, "as_of": max(dates), "sources": C.uniq_sources(s for c in good for s in c.sources), "notes": [
        "Positive: the middle maturity yields more than the average of the two wings, so it is cheap to them. A high z-score is a belly cheaper than its own "
        "recent past; it is not a forecast.", ONE_BASIS, *_late(rows, "structure", today)],
        "convention": "Butterfly = 2 x middle yield - short yield - long yield, basis points. z = (latest - average) / sample standard deviation of the "
                      "daily figures of the last 1 or 3 years, the latest included"}


def curve_carry(today=None, **_):
    """One row per country and maturity: roll-down, carry and their sum over 3 and 12 months."""
    today = _day(today)
    curves, good = _all(today)
    rows = []
    for cc, curve in curves.items():
        for n in POINTS:
            row = dict(_head(cc), maturity=f"{n}Y")
            rows.append(row)
            day = max((d for d, at in curve.days.items() if n in at), default=None) if isinstance(curve, Curve) else None
            if day is None:
                continue
            at, b = curve.days[day], curve.basis
            row.update(date=day, yield_pct=_r(at[n], 3))
            for tag, h in (("3m", 0.25), ("12m", 1)):
                roll, carry = roll_bp(at, b.years, n, h), carry_bp(at, n, h, b.kind)
                row.update({f"roll_{tag}_bp": _r(roll), f"carry_{tag}_bp": _r(carry), f"total_{tag}_bp": None if None in (roll, carry) else _r(roll + carry)})
            points = curve.roll(n)
            if points and points[-1][0] == day:
                row.update(_z(points, (("roll_z_1y", "1Y"), ("roll_z_3y", "3Y"))))
    dates = [r["date"] for r in rows if r.get("date")]
    if not dates:
        raise C.CompositeError("No country has the maturities these figures need.", kind="upstream")
    return {"results": rows, "as_of": max(dates), "sources": C.uniq_sources(s for c in good for s in c.sources), "notes": [
        "An estimate that supposes the curve does not move, not a forecast. Total: about how far the whole curve may move up over the period before the position earns less than its funding.",
        "Funding is the same curve's 1-year yield, for 3 months too: real funding is a repo rate, which can differ by many basis points.",
        "Canada: the published benchmarks start at 2 years, so no carry and no 2-year roll-down; they are single bonds whose maturities drift, and 30Y is the long benchmark.",
        "Between the whole-year maturities a publisher gives, the curve is taken as a straight line: always so for 3 months, and a rough guide at 30Y where the next one is 20Y (U.S.), 25Y (Japan) or 10Y (Canada).", ONE_BASIS, *_late(rows, "maturity", today)],
        "convention": "Basis points of yield. Roll-down = yield at the maturity - yield 3 or 12 months shorter on the same curve. Carry = (yield - 1-year yield) x "
                      "period / modified duration left (zero-coupon curves: years left). z-scores: 12-month roll-down against its own last 1 or 3 years of daily figures"}


def _gaps(x, y):
    """The same line, broken where more than BREAK_DAYS pass between two figures."""
    ox, oy = [], []
    for d, v in zip(x, y):
        if ox and (dt.date.fromisoformat(d) - dt.date.fromisoformat(ox[-1])).days > BREAK_DAYS:
            ox.append(d)
            oy.append(None)
        ox.append(d)
        oy.append(v)
    return ox, oy


def curve_rv_history(country="united_states", measure="fly_2s5s10s", range=DEFAULT_RANGE, today=None, **_):
    """One butterfly or 12-month roll-down through time, with its rolling one-year average, a band of two standard deviations and the z-score."""
    key = str(country or "united_states").strip().lower().replace(" ", "_")
    cc = BY_COUNTRY.get(key) or (key.upper() if key.upper() in CURVES else None)
    if cc is None:
        raise C.CompositeError(f"Choose a country: {', '.join(BY_COUNTRY)}.", kind="input")
    m = str(measure or "fly_2s5s10s").strip().lower()
    if m not in MEASURES:
        raise C.CompositeError(f"Choose a figure: {', '.join(MEASURES)}.", kind="input")
    rng = str(range or DEFAULT_RANGE).strip().upper()
    if rng not in C.DAILY_RANGES:
        raise C.CompositeError(f"Choose a range: {', '.join(C.DAILY_RANGES)}.", kind="input")
    name, years = C.COUNTRIES[COUNTRY_KEYS[cc]][0], needed(cc, m)
    if not years:
        raise C.CompositeError(f"{name}: the published curve has no maturity below {m[5:-1]} years to roll down to.", kind="not_covered")
    today = _day(today)
    show = FIRST_DAY if rng == "MAX" else C.horizon_date(today, rng).isoformat()
    start = max(FIRST_DAY, (C.horizon_date(dt.date.fromisoformat(show), "1Y") - dt.timedelta(days=45)).isoformat())
    curve = load({cc: years}, start, today)[cc]
    if not isinstance(curve, Curve):
        raise curve
    if curve.errors:
        raise curve.errors[0]
    points = curve.measure(m)
    if not points or points[-1][0] < show:
        raise C.CompositeError(f"{name}: a maturity this figure needs has no yield since {show}.", kind="upstream")
    stats = rolling(points, "1Y")
    kept = [(d, v, s) for (d, v), s in zip(points, stats) if d >= show]
    x = [d for d, _, _ in kept]
    zs = [_r(zscore(v, s), 2) for _, v, s in kept]
    day, last, now = kept[-1]

    def line(label, y, color, width=1.6, axis="y", **kw):
        xs, ys = _gaps(x, y)
        return {"type": "scatter", "mode": "lines", "name": label, "x": xs, "y": ys, "yaxis": axis, "connectgaps": False,
                "line": {"color": color, "width": width, **kw.pop("line", {})}, **kw}
    band = {"showlegend": False, "hoverinfo": "skip"}
    ends = [[None if s is None else round(s[0] + k * s[1], 2) for _, _, s in kept] for k in (-2, 2, 0)]
    tail = "" if zs[-1] is None else f"  {zs[-1]:+.2f}"
    traces = [line("low", ends[0], "rgba(152,152,152,0.35)", 0.6, **band),
              line("high", ends[1], "rgba(152,152,152,0.35)", 0.6, fill="tonexty", fillcolor="rgba(152,152,152,0.12)", **band),
              line("1Y average", ends[2], C.INK["muted"], 1.2, line={"dash": "dash"}, hovertemplate="%{y:.1f} bp<extra>1Y average</extra>"),
              line(f"{MEASURES[m]}  {_r(last):+.1f} bp", [_r(v, 2) for _, v, _ in kept], C.PALETTE[0], hovertemplate="%{y:+.1f} bp<extra>" + MEASURES[m] + "</extra>"),
              line("1Y z-score" + tail, zs, C.PALETTE[1], 1.3, "y2", hovertemplate="%{y:+.2f}<extra>1Y z-score</extra>")]
    if len(set(_gaps(x, x)[0])) != len(_gaps(x, x)[0]):
        traces[1].pop("fill")                   # a broken band would be filled across the hole
    lay = C._layout(True)
    lay["yaxis"].update(domain=[0.34, 1], ticksuffix=" bp", zeroline=True, zerolinecolor=C.INK["muted"])
    lay["yaxis2"] = dict(C._layout(True)["yaxis"], domain=[0, 0.26], zeroline=True, zerolinecolor=C.INK["muted"], title={"text": "Z-score", "font": {"size": 10}})
    lay["xaxis"].update(anchor="y2")
    lay["shapes"] = [{"type": "line", "xref": "paper", "yref": "y2", "x0": 0, "x1": 1, "y0": k, "y1": k, "line": {"color": C.INK["muted"], "width": 0.8, "dash": "dot"}} for k in (-2, 2)]
    lay["annotations"] = [dict(C._note(f"{name} · {curve.basis.label.lower()} · {day}"), name="panel", y=0.34)]
    notes = ["Band: two standard deviations either side of the rolling one-year average. A z-score says how unusual the figure is against its own last year, not where it goes next."]
    if cc == "CA":
        notes.append("Canadian benchmarks are single bonds: a new benchmark makes a step. 30Y is the long benchmark.")
    if cc == "US" and 30 in years and show < US30_AGAIN:
        notes.append("The Treasury published no 30-year yield from 18 February 2002 to 8 February 2006: left blank, with no z-score until a year of figures has followed.")
    if (dt.date.fromisoformat(x[0]) - dt.date.fromisoformat(show)).days > 7:
        notes.append(f"Every maturity needed is published since {x[0]}.")
    if is_late(curve.basis.feed, COUNTRY_KEYS[cc], day, today):
        notes.append(f"Older data than usual: the last session is {day}.")
    return {"data": traces, "layout": lay, "as_of": day, "sources": curve.sources, "notes": notes,
            "summary": {"country": name, "measure": MEASURES[m], "basis": curve.basis.label, "latest_bp": _r(last, 2), "average_1y_bp": now and _r(now[0], 2),
                        "stdev_1y_bp": now and _r(now[1], 2), "z_1y": zs[-1]},
            "units": {"latest_bp": "bp", "average_1y_bp": "bp", "stdev_1y_bp": "bp", "z_1y": "standard deviations"},
            "convention": "Basis points inside one published curve. Butterfly = 2 x middle - short - long; roll-down = yield at the maturity - yield one year shorter. "
                          "z = (value - average) / sample standard deviation of the year of daily figures ending that day",
            "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}


def static_sources(name, params=None):
    if name != "curve_rv_history":
        return [curve_source(cc) for cc in CURVES]
    key = str((params or {}).get("country") or "united_states").strip().lower().replace(" ", "_")
    return [curve_source(BY_COUNTRY.get(key) or (key.upper() if key.upper() in CURVES else "US"))]
