"""Bundesbank daily yields in percent, with separate current-issue and fitted series."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import replace

import composite as C

from .sovereign import Observation, YieldKey, YieldSeries, session_date

_BASE = "https://api.statistiken.bundesbank.de/rest/data/"
_ISSUES = {
    2: ("A610.000000WT0202.A", "2014-01-02"),
    5: ("A620.000000WT0505.A", "2006-09-27"),
    10: ("A630.000000WT1010.A", "2001-10-01"),
    30: ("A640.000000WT3030.A", "1993-12-31"),
}


def first_day(key):
    return _series(key)[1]


def _series(key):
    if key.source == "bbssy":
        suffix, first = _ISSUES[key.tenor]
        return f"BBSSY/D.REN.EUR.{suffix}", first
    if key.source == "bbsis":
        # Svensson maturities beyond 20 years were introduced later.
        first = "2000-08-01" if key.tenor > 20 else "1997-08-07"
        return f"BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R{key.tenor:02}XX.R.A.A._Z._Z.A", first
    raise ValueError("Expected a Bundesbank feed")


def daily(key, lo, hi):
    """Require the exact series column. Flag columns and metadata are not observations."""
    series, first = _series(key)
    lo = max(lo, first)
    if hi < lo:
        return
    url = f"{_BASE}{series}?format=csv&lang=en&startPeriod={lo}&endPeriod={hi}"
    raw = C._download(url, 90)
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        header = next(rows, [])
        column = series.replace("/", ".")
        if header.count(column) != 1:
            raise ValueError("Missing or ambiguous Bundesbank series")
        index = header.index(column)
        for row in rows:
            if not row or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row[0]):
                continue
            cell = row[index].strip() if index < len(row) else ""
            if cell in ("", "."):
                continue
            if not lo <= row[0] <= hi or C.num(cell) is None:
                raise ValueError("Invalid Bundesbank observation")
            value = C.banded("yield_pct", cell)
            if value is not None:
                yield Observation(row[0], value)
    except (csv.Error, ValueError) as exc:
        raise C.CompositeError("Unexpected Bundesbank yield CSV.", kind="upstream") from exc


def official(key, start, end, store):
    """Use only current issues for the benchmark, even before a tenor was launched."""
    if session_date(start) > session_date(end):
        raise ValueError("Start is after end")
    feed = replace(key, source="bbssy")
    _, first = _series(feed)
    if end < first:
        return YieldSeries(feed, ())
    return store.history(feed, max(start, first), end, daily)


def spots(tenors, lo, hi):
    """{tenor: [Observation]} of the fitted zero-coupon curve in one request: asked maturity by maturity, side by side,
    the Bundesbank refuses some of the requests (HTTP 400)."""
    template = _series(YieldKey("bbsis", "zero-coupon", "DE", tenors[0]))[0]
    names = {t: template.replace(f"R{tenors[0]:02}XX", f"R{t:02}XX") for t in tenors}
    series = template.replace(f"R{tenors[0]:02}XX", "+".join(f"R{t:02}XX" for t in tenors))
    raw = C._download(f"{_BASE}{series}?format=csv&lang=en&startPeriod={lo}&endPeriod={hi}", 90)
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        header = next(rows, [])
        columns = {t: name.replace("/", ".") for t, name in names.items()}
        if any(header.count(c) != 1 for c in columns.values()):
            raise ValueError("Missing or ambiguous Bundesbank series")
        at = {t: header.index(c) for t, c in columns.items()}
        out = {t: [] for t in tenors}
        for row in rows:
            if not row or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", row[0]):
                continue
            for t, i in at.items():
                cell = row[i].strip() if i < len(row) else ""
                if cell in ("", "."):
                    continue
                value = C.num(cell)
                if not lo <= row[0] <= hi or value is None:
                    raise ValueError("Invalid Bundesbank observation")
                out[t].append(Observation(row[0], value))
        return out
    except (csv.Error, ValueError) as exc:
        raise C.CompositeError("Unexpected Bundesbank yield CSV.", kind="upstream") from exc
