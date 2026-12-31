"""Volatility indices Yahoo Finance no longer keeps, from the Cboe files that publish them (daily, no key)."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

INDICES = {"^RVX": "RVX"}          # Yahoo's spelling, as boards, lists and charts use it -> the Cboe file
URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/{}_History.csv"
TTL = 3600


def held(symbol) -> bool:
    return str(symbol).upper() in INDICES


def source(symbol):
    name = INDICES[str(symbol).upper()]
    return C.src("Cboe", f"{name} daily closes", URL.format(name))


def sources(symbols):
    """Where the prices of `symbols` come from: Yahoo Finance, and Cboe for what only Cboe still publishes."""
    rest = [s for s in symbols if not held(s)]
    return ([C.yahoo_source(rest)] if rest else []) + [source(s) for s in dict.fromkeys(symbols) if held(s)]


def _read(name):
    rows = []
    for r in csv.DictReader(io.StringIO(C.fetch(URL.format(name), parse="text").lstrip("\ufeff"))):
        try:
            day = dt.datetime.strptime(str(r.get("DATE") or "").strip(), "%m/%d/%Y").date().isoformat()
        except ValueError:
            continue  # lt-allow: a line of the file without a day is no price
        bar = [C.num(r.get(k)) for k in ("OPEN", "HIGH", "LOW", "CLOSE")]
        if bar[3] and bar[3] > 0:
            rows.append([day, *bar])
    if not rows:
        raise C.CompositeError(f"Cboe returned no {name} history.", kind="upstream")
    return sorted(rows)


def _end(day, interval):
    d = dt.date.fromisoformat(day)
    return d.isocalendar()[:2] if interval == "1W" else (d.year, d.month) if interval == "1M" else day


def bars(symbol, start, interval="1d"):
    """[[date, open, high, low, close], ...] since `start`; a week or month opens with its first day and carries its last date."""
    name, out = INDICES[str(symbol).upper()], {}
    for day, o, h, low, c in C.cached_disk(f"cboe_index_{name}", TTL, lambda: _read(name)):
        if day < start:
            continue
        k = _end(day, interval)
        was = out.get(k)
        out[k] = [day, was[1] if was else o, max((x for x in (was and was[2], h) if x), default=None),
                  min((x for x in (was and was[3], low) if x), default=None), c]
    return list(out.values())
