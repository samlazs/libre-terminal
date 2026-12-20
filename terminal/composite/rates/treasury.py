"""US Treasury par yields and the Federal Reserve's daily H.15 history."""

from __future__ import annotations

import csv
import datetime as dt
import io
import re
from dataclasses import dataclass, replace
from itertools import groupby

import composite as C

from . import yield_store
from .curve_sources import CURVE_URLS, fed_treasury_rates, fred_treasury_rates
from .sovereign import Observation, YieldSeries, session_date

_CSV = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
        "daily-treasury-rates.csv/{year}/all?type=daily_treasury_yield_curve"
        "&field_tdr_date_value={year}&page&_format=csv")
_FIRST = {2: 1976, 7: 1969, 30: 1977}


@dataclass(frozen=True)
class OfficialSeries(YieldSeries):
    """Contiguous runs identify the actual feed at each source boundary."""

    segments: tuple[YieldSeries, ...] = ()

    @property
    def sources(self):
        out = []
        for part in self.segments:
            first = part.rows[0].date
            span = f"{first} to {part.as_of}"
            if part.key.source == "treasury":
                out.append(C.src("US Treasury", f"Daily par yield curve, {span}", _CSV.format(year=part.as_of[:4])))
            elif part.key.source == "fed":
                out.append(C.src("Federal Reserve", f"H.15 daily constant maturity, {span}", CURVE_URLS["fed"]))
            else:
                sid = f"DGS{part.key.tenor}"
                out.append(C.src("FRED", f"{sid} (Fed H.15), {span}", f"https://fred.stlouisfed.org/series/{sid}"))
        return out


def _annual(year):
    raw = C._download(_CSV.format(year=year))
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        fields = reader.fieldnames or []
        if "Date" not in fields or len(set(fields)) != len(fields):
            raise ValueError("Missing date or ambiguous columns")
        rows = []
        for record in reader:
            day = dt.datetime.strptime(record["Date"], "%m/%d/%Y").date()
            if day.year != year or None in record or None in record.values():
                raise ValueError("Invalid annual Treasury row")
            rows.append((day.isoformat(), record))
        if not rows:
            raise ValueError("No Treasury observations")
        return rows
    except (csv.Error, TypeError, ValueError) as exc:
        raise C.CompositeError("Unexpected Treasury par yield CSV.", kind="upstream") from exc


def _treasury_rows(year):
    return C.cached(("treasury-par", year), 60, lambda: _annual(year))


def treasury_curve(year):
    """Snapshot curves in years and percent, including published bill tenors."""
    if year < 1990:
        return {}
    rows = _treasury_rows(year)
    columns = {}
    for name in rows[0][1]:
        match = re.fullmatch(r"(\d+(?:\.\d+)?) (Mo|Month|Yr)", name)
        if match:
            columns[name] = float(match[1]) / (1 if match[2] == "Yr" else 12)
    return {day: sorted((years, value) for name, years in columns.items()
                        if (value := C.banded("yield_pct", record[name])) is not None)
            for day, record in rows}


def _points(key, start, end):
    if key.source == "treasury":
        column = f"{key.tenor} Yr"
        for year in range(max(1990, int(start[:4])), int(end[:4]) + 1):
            rows = _treasury_rows(year)
            if column not in rows[0][1]:
                raise C.CompositeError("Missing Treasury tenor column.", kind="upstream")
            yield from ((d, r[column]) for d, r in rows)
    elif key.source == "fed":
        rows = fed_treasury_rates(start, end)
        column = f"year_{key.tenor}"
        if not any(column in r for r in rows):
            raise C.CompositeError("Missing H.15 tenor column.", kind="upstream")
        yield from ((str(r.get("date"))[:10], r.get(column)) for r in rows)
    else:
        yield from fred_treasury_rates(key.tenor, start)


def daily(key, lo, hi, *, batch=None):
    """Return only this partition even when H.15 or DGS supplies a longer history."""
    first = _FIRST.get(key.tenor, 1962)
    if int(hi[:4]) < first:
        return
    start, end = batch or (lo, hi)
    covered = False
    for date, raw in _points(key, start, end):
        if not lo <= date <= hi:
            continue
        covered = True
        value = C.num(raw)
        if value is None:
            if raw is not None and str(raw).strip().upper() not in ("", "N/A", "NA", "ND", "."):
                raise ValueError("Invalid par yield")
            continue
        if key.source == "fed":
            value = round(100 * value, 6)
        value = C.banded("yield_pct", value)
        if value is not None:
            yield Observation(date, value)
    # A truncated multi-year batch can omit a whole partition. Missing cells still count as coverage.
    if batch and key.source == "fed" and not covered:
        raise C.CompositeError("H.15 history omitted the requested year.", kind="upstream")


def _partition(key, lo, hi, store, batch):
    """Prefer fresh official data, retaining a dated stale copy if all routes fail."""
    feeds = ("treasury", "fed", "fred") if lo >= "1990" else ("fed", "fred")
    stale = error = None
    for source in feeds:
        feed = replace(key, source=source)

        def fetch(k, start, end):
            return daily(k, start, end, batch=batch if k.source != "treasury" else None)

        try:
            answer = C._collect(lambda: store.history(feed, lo, hi, fetch))
        except C.CompositeError as exc:
            error = exc
            continue
        series = answer.value if isinstance(answer, C.Partial) else answer
        if series.stale:
            stale = stale or answer
            continue
        # A healthy H.15 partition can have no sessions in the requested window.
        if not series.rows:
            return C._serve(stale if stale is not None else answer)
        if source != feeds[0]:
            C.note_fallback("Fed H.15" if source == "fed" else f"FRED DGS{key.tenor}",
                            "Treasury par data unavailable" if feeds[0] == "treasury" else "H.15 unavailable")
        return C._serve(answer)
    if stale is not None:
        return C._serve(stale)
    if error is not None:
        raise error
    return YieldSeries(key, ())


def official(key, start, end, store):
    """Resolve each year independently. Never write a substitute to a Treasury partition."""
    first, last = session_date(start), session_date(end)
    if first > last:
        raise ValueError("Start is after end")
    first_year = max(first.year, _FIRST.get(key.tenor, 1962))
    last_year = min(last.year, yield_store.today().year)
    parts, stale_times = [], []
    for year in range(first_year, last_year + 1):
        lo, hi = max(start, f"{year}-01-01"), min(end, f"{year}-12-31")
        # Share one H.15 request across earlier years, but still cache each year independently.
        batch = (f"{first_year}-01-01", f"{min(last_year, 1989)}-12-31") if year < 1990 else None
        part = _partition(key, lo, hi, store, batch)
        if part.stale:
            stale_times.append(part.saved_at)
        if part.rows:
            parts.append(part)

    segments = []
    for feed, run in groupby(parts, key=lambda p: p.key):
        group = list(run)
        stale = [p.saved_at for p in group if p.stale]
        segments.append(YieldSeries(feed, tuple(r for p in group for r in p.rows),
                                    min(stale, default=group[-1].saved_at), bool(stale)))
    saved = min(stale_times, default=segments[-1].saved_at if segments else None)
    return OfficialSeries(key, tuple(r for p in segments for r in p.rows), saved, bool(stale_times), tuple(segments))
