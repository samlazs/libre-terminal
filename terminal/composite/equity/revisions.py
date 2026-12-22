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
        text = _path(sym).read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        data = json.loads(text)
        if data["version"] != VERSION:
            return {}, False
        return {str(k): sorted((p for p in pts if _point(p)), key=lambda p: p[DAY]) for k, pts in data["series"].items()}, True
    except (ValueError, KeyError, TypeError, AttributeError):
        return {}, True


def series_key(period, end, basis, ccy):
    """'FY|2027-09-30|gaap|USD', from Yahoo's period code; None unless everything that says what the figure is, is known."""
    return f"{'FY' if period.endswith('y') else 'Q'}|{end}|{basis}|{ccy}" if end and basis and ccy else None


def snapshots(raw, today):
    """{series key: [snapshots of one Yahoo answer, today's last]}: a quarter already reported is no forecast and is left out."""
    out, stale = {}, C._yahoo_q0_stale(raw, today)
    for row in raw.get("eps") or []:
        period = str(row.get("period") or "")
        if period == "0q" and stale is not None:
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
