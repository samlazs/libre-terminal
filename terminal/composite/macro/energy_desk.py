"""EIA Weekly Petroleum Status Report as one scorecard: stocks, their weekly change and the usual level for the week.

EIA's public history files (dnav/pet/hist_xls, one .xls per series, no key, replaced with each Wednesday's report); its API
stands in when a file does not answer and an EIA key is set. The same week of the five years before is found as on the
seasonal charts (views.seasonal_bucket: ISO year and week, a week 53 counted as week 52)."""

from __future__ import annotations

import contextvars
import datetime as dt
import json
from typing import NamedTuple

import composite as C

FILES = "https://www.eia.gov/dnav/pet/hist_xls/{}w.xls"
YEARS = 5


class Series(NamedTuple):
    label: str
    code: str
    unit: str           # of the row: what the file publishes x scale
    scale: float
    published: str      # the unit the file's own header must name


THOUSAND = "(Thousand Barrels)"
SERIES = {
    "crude": Series("Crude oil, commercial", "WCESTUS1", "mn bbl", 1e-3, THOUSAND),
    "cushing": Series("Crude oil at Cushing", "W_EPC0_SAX_YCUOK_MBBL", "mn bbl", 1e-3, THOUSAND),
    "gasoline": Series("Gasoline", "WGTSTUS1", "mn bbl", 1e-3, THOUSAND),
    "distillate": Series("Distillate (diesel, heating oil)", "WDISTUS1", "mn bbl", 1e-3, THOUSAND),
    "utilization": Series("Refinery utilization", "WPULEUS3", "% of capacity", 1.0, "(Percent)"),
}


def static_sources(name=None, params=None):
    return [C.src("U.S. EIA", f"PET.{s.code}.W: {s.label.lower()}, weekly ({s.published.strip('()').lower()})", C._eia_url(f"PET.{s.code}.W")) for s in SERIES.values()]


def parse(body, series):
    """[[week ending, value as published], ...] from one history file, oldest first. The file must name the series and the unit expected."""
    import xlrd
    try:
        book = xlrd.open_workbook(file_contents=body)
        sheet = book.sheet_by_name("Data 1")
        if sheet.cell_value(1, 1) != series.code or series.published not in str(sheet.cell_value(2, 1)):
            raise ValueError("another series or unit")
        out = {}
        for i in range(3, sheet.nrows):
            if sheet.cell_type(i, 0) != xlrd.XL_CELL_DATE or sheet.cell_type(i, 1) != xlrd.XL_CELL_NUMBER:
                continue                        # a week without a figure is an empty cell
            value = C.num(sheet.cell_value(i, 1))
            if value is not None and value > 0:
                out[xlrd.xldate_as_datetime(sheet.cell_value(i, 0), book.datemode).date().isoformat()] = value
        if not out:
            raise ValueError("no figures")
    except Exception as e:  # noqa: BLE001 - xlrd raises many types on a damaged or non-xls file
        raise C.CompositeError(f"EIA's file for {series.label.lower()} is not in its usual form.", kind="upstream") from e
    return sorted([d, v] for d, v in out.items())


def _api(sid, since):
    """The series from EIA's API, only if it answers and reaches the week `since`: the copy its own cache keeps for an outage can be weeks older than the one kept here."""
    def ask():
        C._STALE_NOTES.set([])                   # in this copied context only: a copy turned down leaves no note on the answer
        pts = [p for p in C._eia_one(sid)["pts"] if p[1] > 0]
        if C._STALE_NOTES.get() or not pts or pts[-1][0] < since:
            raise C.CompositeError(f"EIA's API has nothing newer for {sid}.")
        return pts
    return contextvars.copy_context().run(ask)


def points(key):
    """One series, kept an hour on disk: the public file, else EIA's API unless it ends before the copy already kept."""
    s, name = SERIES[key], "eia_wpsr_" + key

    def kept():
        try:
            return json.loads((C.CACHE_DIR / f"{name}.json").read_text(encoding="utf-8"))["v"][-1][0]
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return ""

    def run():
        try:
            pts = parse(C.fetch(FILES.format(s.code), timeout=12), s)
        except C.CompositeError as e:
            try:
                pts = _api(f"PET.{s.code}.W", kept())
            except C.CompositeError:
                raise e from None                # without a key, or the API down as well: the file's own error
            C.note_fallback("EIA's API", f"its public file for {s.label.lower()} could not be read")
        return [p for p in pts if p[0] >= f"{dt.date.today().year - YEARS - 2}-01-01"]
    return C.cached_disk(name, 3600, run)


def figures(pts, scale=1.0):
    """The latest week against the week before and the same week of the years before, unrounded, in published unit x scale.
    A comparison is None unless every week it needs is there."""
    level = {dt.date.fromisoformat(d): v * scale for d, v in pts}
    week, change = {}, {}
    for day in sorted(level):                    # in date order: a week 53 takes the place of its year's week 52
        bucket = C.seasonal_bucket(day, False)
        week[bucket] = level[day]
        before = level.get(day - dt.timedelta(days=7))
        change[bucket] = None if before is None else level[day] - before
    day = max(level)
    year, w = C.seasonal_bucket(day, False)
    past = [week.get((y, w)) for y in range(year - YEARS, year)]
    moves = [change.get((y, w)) for y in range(year - YEARS, year)]
    avg = None if None in past else sum(past) / YEARS
    now = level[day]
    return {"week": day.isoformat(), "level": now, "chg": change[(year, w)], "chg_avg": None if None in moves else sum(moves) / YEARS,
            "avg_5y": avg, "vs_avg": None if avg is None else now - avg, "vs_avg_pct": None if avg is None else (now / avg - 1) * 100,
            "low_5y": None if avg is None else min(past), "high_5y": None if avg is None else max(past),
            "vs_1y": None if past[-1] is None else now - past[-1]}


def _place(f):
    if f["low_5y"] is None:
        return None
    return "Below" if f["level"] < f["low_5y"] else "Above" if f["level"] > f["high_5y"] else "Within"


def oil_scorecard(**_):
    """One row per series of the weekly report."""
    def one(key):
        try:
            return points(key)
        except C.CompositeError as e:
            C.note_partial([SERIES[key].label])          # a file that is gone (404) as well: every series here is published each week
            return e
    with C.cf.ThreadPoolExecutor(max_workers=5) as ex:
        got = dict(zip(SERIES, ex.map(one, SERIES)))
    if all(isinstance(p, C.CompositeError) for p in got.values()):
        raise got["crude"]
    rows = []
    for key, s in SERIES.items():
        row = {"name": s.label, "unit": s.unit}
        rows.append(row)
        if isinstance(got[key], C.CompositeError):
            continue
        f = figures(got[key], s.scale)
        shown = lambda v, places: None if v is None else round(v, places) + 0.0  # noqa: E731
        row.update({k: shown(f[k], 1) for k in ("level", "avg_5y", "low_5y", "high_5y")}, **{k: shown(f[k], 2) for k in ("chg", "chg_avg", "vs_avg", "vs_1y")},
                   # a rate is compared in points only: "4% above a rate of 93%" would read as points
                   vs_avg_pct=shown(f["vs_avg_pct"], 1) if s.published == THOUSAND else None, range_5y=_place(f), week_ending=f["week"])
    newest = max(r["week_ending"] for r in rows if r.get("week_ending"))
    late = [f"{r['name']} ({r['week_ending']})" for r in rows if r.get("week_ending") and r["week_ending"] < newest]
    notes = ["Published figures only: no analyst consensus, so a change is not a surprise. Commercial stocks leave out the Strategic Petroleum Reserve; Cushing is part of them."]
    gaps = [r["name"] for r in rows if r.get("week_ending") and None in (r["chg"], r["chg_avg"], r["avg_5y"], r["vs_1y"])]
    if gaps:
        notes.append(f"Blank comparisons: a week they need is missing from EIA's figures ({', '.join(gaps)}).")
    if late:
        notes.append(f"Behind the others, last week published: {', '.join(late)}.")
    return {"results": rows, "as_of": newest, "sources": static_sources(), "notes": notes,
            "convention": "Stocks in million barrels at the end of the week (Friday), utilization in percent of operable capacity. Usual = average of the same ISO week in the five "
                          "years before (week 53 counted as 52); below and above are against the lowest and highest of those five"}
