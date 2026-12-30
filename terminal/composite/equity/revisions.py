"""How the EPS consensus of one fiscal period has moved, from what Yahoo Finance said on the days this terminal asked.

Yahoo gives today's consensus and, for the same period, what it was 7, 30, 60 and 90 days ago; nothing older. Each visit to a
company's estimates saves one snapshot in local/cache/consrev_<symbol>.json, a file the cache cleaning never touches, and the
first one also keeps Yahoo's earlier points, so the line grows with use. Only companies the user opens are saved, on this
computer. One series per period, accounting basis and currency, Yahoo only: Zacks estimates (Nasdaq) are on their own basis.

A share split changes what a dollar per share means. Figures are kept as they were given and the line is broken at the split."""

from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.parse

import composite as C

VERSION = 1
PREFIX = "consrev_"                 # local_paths.PROTECTED_CACHE names it too
SEEDS = (("trend_90d", 90), ("trend_60d", 60), ("trend_30d", 30), ("trend_7d", 7))
NEAR_DAYS = 3                       # one of Yahoo's earlier points is not kept this close to a day already saved
MAX_SERIES = 24                     # per company: three years of periods on two bases
MAX_POINTS = 800                    # per series
_LOCK = threading.Lock()

# one snapshot: [day it is about, mean, low, high, analysts, day Yahoo told it (only for its earlier points)]
DAY, MEAN, LOW, HIGH, COUNT, TOLD = range(6)


def _path(sym):
    return C.CACHE_DIR / (C.disk_name(PREFIX, sym) + ".json")


def _number(v, none=True):
    return (none and v is None) or C.num(v) is not None and not isinstance(v, (str, bool))


def _point(p):
    """A saved snapshot, or None when it is not one."""
    ok = isinstance(p, list) and len(p) in (5, 6) and C._iso_date(p[DAY]) == p[DAY] and _number(p[MEAN], none=False) and all(map(_number, p[LOW:COUNT + 1]))
    return p if ok and (len(p) == 5 or C._iso_date(p[TOLD]) == p[TOLD]) else None


def _saved(sym):
    """({series key: [snapshot, ...], oldest first}, whether the file may be written): never over a file that could not be
    read just now or that a newer version wrote."""
    try:
        text = _path(sym).read_bytes()
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        data = json.loads(text.decode("utf-8"))
        if data["version"] != VERSION:
            return {}, False
        return {str(k): sorted((p for p in pts if _point(p)), key=lambda p: p[DAY]) for k, pts in data["series"].items()}, True
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}, True


def series_key(period, end, basis, ccy):
    """'FY|2027-09-30|gaap|USD', from Yahoo's period code; None unless everything that says what the figure is, is known."""
    return f"{'FY' if period.endswith('y') else 'Q'}|{end}|{basis}|{ccy}" if end and basis and ccy else None


def _reported(row, stale):
    """Is this period over and reported? The current quarter when Yahoo has not moved on, and a year ending with it."""
    end = C._iso_date(row.get("end_date"))
    return stale is not None and (str(row.get("period")) == "0q" or bool(end and stale.get("end_date") and end <= stale["end_date"]))


def snapshots(raw, today):
    """{series key: [snapshots of one Yahoo answer, today's last]}: a period already reported is no forecast and is left out."""
    out, stale = {}, C._yahoo_q0_stale(raw, today)
    for row in raw.get("eps") or []:
        period = str(row.get("period") or "")
        if _reported(row, stale):
            continue
        ccy = C._named_ccy([row])
        for basis, f in C._yahoo_basis_figures(row).items():
            key, mean = series_key(period, C._iso_date(row.get("end_date")), basis, ccy), f.get("mean")
            if key is None or mean is None:
                continue
            points = []
            if not C._trend_off(f.get("trend_current"), mean) and f.get("trend_current") is not None:
                points = [[(today - dt.timedelta(days=n)).isoformat(), v, None, None, None, today.isoformat()] for k, n in SEEDS if (v := f.get(k)) is not None]
            out[key] = [*points, [today.isoformat(), mean, f.get("low"), f.get("high"), f.get("n")]]
    return out


def merged(old, new):
    """The saved snapshots with one answer's: today's replaces today's, and one of Yahoo's earlier points only fills a hole.
    Of a run of equal figures the first and the last day are kept."""
    points = [p for p in old if p[DAY] != new[-1][DAY]]
    held = [dt.date.fromisoformat(p[DAY]) for p in points]
    points += [p for p in new[:-1] if all(abs((dt.date.fromisoformat(p[DAY]) - h).days) > NEAR_DAYS for h in held)]
    points = sorted(points, key=lambda p: p[DAY]) + [new[-1]]
    if len(points) > 2 and all(len(p) == 5 and p[MEAN:] == new[-1][MEAN:] for p in points[-3:]):
        del points[-2]
    return points[-MAX_POINTS:]


def remember(sym, raw):
    """Add one Yahoo answer to the company's file. Returns {series key: snapshots}, whether or not they could be saved."""
    today = C._today()
    new = snapshots(raw, today)
    with _LOCK:
        have, writable = _saved(sym)
        out = {**have, **{k: merged(have.get(k, []), pts) for k, pts in new.items()}}
        if writable and out != have:
            keep = sorted(out, key=lambda k: (k.split("|")[1], k))[-MAX_SERIES:]
            C._write_json(_path(sym), {"version": VERSION, "symbol": sym, "series": {k: out[k] for k in keep}})
    return out


# ---------------------------------------------------------------- the card
PERIODS = {"0y": "This fiscal year", "+1y": "Next fiscal year", "0q": "This quarter", "+1q": "Next quarter"}
PERIOD_OPTIONS = [{"label": v, "value": k} for k, v in PERIODS.items()]
BASES = {"gaap": "GAAP", "nongaap": "Non-GAAP"}
SETTLE_DAYS = 5                     # after a split the source may still give a figure on the old shares


def _splits(sym):
    """[(day, new shares per old share)] up to today, asked again after an hour; None when the source did not answer."""
    import valuation                # imported late: valuation.py imports composite
    try:
        return [(d, f) for d, f in valuation._splits(sym, ttl=3600) if d <= C._today().isoformat() and f > 0]
    except C.CompositeError as e:
        C.partial_from(e, "Yahoo Finance stock splits")
        return None


def _settled(day):
    return (dt.date.fromisoformat(day) + dt.timedelta(days=SETTLE_DAYS)).isoformat()


def across_splits(points, splits):
    """The snapshots cut into runs on one share basis, and the days left out: around a split it is not known which shares a
    figure is for, and one of Yahoo's earlier points told after a split may or may not have been restated."""
    runs, left, days = [[]], [], sorted(d for d, _ in splits)
    for p in points:
        day = p[DAY]
        if any(d <= day < _settled(d) for d in days) or (len(p) == 6 and any(day < d and p[TOLD] >= d for d in days)):
            left.append(day)
            continue
        if runs[-1] and any(runs[-1][-1][DAY] < d <= day for d in days):
            runs.append([])
        runs[-1].append(p)
    return [r for r in runs if r], left


def _moved(run, days):
    """Latest mean minus the one about `days` earlier, on the same shares: from the last snapshot at most NEAR_DAYS off that day."""
    target = dt.date.fromisoformat(run[-1][DAY]) - dt.timedelta(days=days)
    near = min(run, key=lambda p: abs((dt.date.fromisoformat(p[DAY]) - target).days))
    return round(run[-1][MEAN] - near[MEAN], 5) if abs((dt.date.fromisoformat(near[DAY]) - target).days) <= NEAR_DAYS else None


def _times(f):
    return f"{f:g}-for-1" if f >= 1 else f"1-for-{1 / f:g}"


def consensus_revisions(symbol="AAPL", period="0y", basis=None, **_):
    """The saved consensus of one fiscal period: mean by day, with the range of estimates on the days this terminal asked."""
    sym = (C._syms(symbol, 1) or ["AAPL"])[0]
    p = str(period or "0y").strip().lower().replace(" ", "+")
    p = p if p in PERIODS else f"+{p}"
    if p not in PERIODS:
        raise C.CompositeError(f"Choose a period: {', '.join(PERIODS)}.", kind="input")
    raw = C._est_raw(sym)
    row = next((r for r in raw["eps"] if str(r.get("period")) == p), None)
    if row is None and "eps" in raw.get("_failed", []):
        raise C.CompositeError("Yahoo Finance did not answer for its estimates just now (it may be throttling). Press reload in a minute.")
    pick, ccy, end = C._pick_basis([row] if row else [], basis), C._named_ccy([row or {}]), C._iso_date((row or {}).get("end_date"))
    label = C._yahoo_period_label(p, end).split(" (")[0]
    if row and _reported(row, stale := C._yahoo_q0_stale(raw)):
        raise C.CompositeError(f"{label} was already reported" + (f" on {stale['reported_on']}" if stale.get("reported_on") else "") +
                               "; Yahoo has not moved to the next period yet. Choose the next one.", kind="not_covered")
    points = remember(sym, raw).get(series_key(p, end, pick, ccy) or "")
    if not points:
        what = "names no accounting basis, currency or period end for" if row and C._f(row.get("mean")) is not None else "has no EPS consensus for"
        raise C.CompositeError(f"Yahoo Finance {what} this period of {sym}, so no history of it can be kept.", kind="not_covered")
    splits = _splits(sym)
    shown = [s for s in splits or [] if points[0][DAY] < _settled(s[0])]
    runs, left = across_splits(points, shown)
    named = BASES[pick]
    notes = ["Open circles: what Yahoo said the consensus had been 7, 30, 60 and 90 days earlier. Filled: the consensus on a day this terminal asked, with the range of estimates. "
             "The line grows with each visit and is kept on this computer only.",
             f"One basis ({named}), one source: Zacks estimates (Nasdaq) are on their own basis and are never drawn in this line."]
    if BASES.get(str(basis or "").strip().lower().replace("-", ""), named) != named:
        notes.insert(0, f"Yahoo has no such estimate on the basis asked for: showing {named}.")
    if splits is None:
        notes.insert(0, "Stock splits could not be checked just now: a sudden step can be a split.")
    for d, f in shown:
        notes.append(f"{_times(f)} split on {d}: the line is broken there and figures stay per share as they were on their day.")
    if left:
        notes.append(f"Left out, as the shares they are for are not certain so close to a split or told after it: {', '.join(left)}.")
    if not runs:
        raise C.CompositeError(f"{sym} split its shares on {shown[-1][0]}: Yahoo's estimates are shown again {SETTLE_DAYS} days after a split.", kind="not_covered")

    x, mean = [], []
    for run in runs:                # None between two runs breaks the line
        if x:
            x.append(run[0][DAY])
            mean.append(None)
        x += [q[DAY] for q in run]
        mean += [q[MEAN] for q in run]
    seen = {q[DAY]: q for run in runs for q in run}
    hover = [None if v is None else f"{v:,.2f}" + (f"  range {q[LOW]:,.2f} to {q[HIGH]:,.2f}" if None not in (q[LOW], q[HIGH]) else "")
             + (f", {q[COUNT]:.0f} analysts" if q[COUNT] is not None else "") + (", from Yahoo's later answer" if len(q) == 6 else "") for v, q in zip(mean, (seen[d] for d in x))]
    colour, last = C.PALETTE[0], runs[-1][-1]
    traces = []
    for run in runs:                # one band a run, over the days asked: Yahoo's earlier points come without a range
        asked = [q for q in run if None not in (q[LOW], q[HIGH])]
        band = {"type": "scatter", "mode": "lines", "x": [q[DAY] for q in asked], "line": {"width": 0.8, "color": "rgba(57,135,229,0.45)"}, "hoverinfo": "skip", "showlegend": False}
        if len(asked) > 1:
            traces += [{**band, "name": "low", "y": [q[LOW] for q in asked]}, {**band, "name": "high", "y": [q[HIGH] for q in asked], "fill": "tonexty", "fillcolor": "rgba(57,135,229,0.12)"}]
    dated = "" if last[DAY] == C._today().isoformat() else f" on {last[DAY]}"
    traces.append({"type": "scatter", "mode": "lines+markers", "name": f"Mean  {last[MEAN]:,.2f} {ccy}{dated}", "x": x, "y": mean, "text": hover, "connectgaps": False, "line": {"color": colour, "width": 1.8},
                   "marker": {"size": 7, "color": colour, "symbol": ["circle-open" if len(seen[d]) == 6 else "circle" for d in x]}, "hovertemplate": "%{text}<extra>Mean</extra>"})
    lay = C._layout(True)
    lay["yaxis"].update(title={"text": f"EPS ({ccy})", "font": {"size": 10}}, tickformat=",.2f")
    lay["xaxis"].update(type="date")
    lay["shapes"] = [{"type": "line", "xref": "x", "yref": "paper", "x0": d, "x1": d, "y0": 0, "y1": 1, "line": {"color": C.INK["muted"], "width": 1, "dash": "dot"}} for d, _ in shown]
    lay["annotations"] = [dict(C._note(f"{_times(f)} split"), name="date", x=d, xref="x", y=1, yanchor="top", xanchor="left") for d, f in shown] + \
        [dict(C._note(f"{sym} · {label} · {named} · range on {last[DAY]}: " + (f"{last[LOW]:,.2f} to {last[HIGH]:,.2f}" if None not in (last[LOW], last[HIGH]) else "not given")), y=1.02)]   # above the line, never over it
    page = C.YAHOO_URL + "quote/" + urllib.parse.quote(sym) + "/analysis"
    return {"data": traces, "layout": lay, "as_of": last[DAY], "currency": ccy, "sources": [C.src("Yahoo Finance", f"EPS consensus ({named}) as seen on each visit, and its points of 7 to 90 days before", page)],
            "notes": notes, "controls": {"basis": pick, "period": p}, "convention": f"EPS per share ({named}) in {ccy}, on the shares of each day",
            "summary": {"symbol": sym, "period": label, "basis": named, "mean": last[MEAN], "low": last[LOW], "high": last[HIGH], "analysts": last[COUNT],
                        **{f"chg_{n}d": _moved(runs[-1], n) for n in (30, 90)}, "first_day": points[0][DAY], "last_day": last[DAY], "days_seen": sum(len(q) == 5 for q in points)},
            "units": {**dict.fromkeys(("mean", "low", "high", "chg_30d", "chg_90d"), f"{ccy} per share"), "analysts": "count", "days_seen": "days"}}
