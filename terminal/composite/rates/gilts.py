"""BoE nominal gilt yields in percent. Continuously compounded spots and IADB par stay separate."""

from __future__ import annotations

import csv
import datetime as dt
import io
import xml.etree.ElementTree as ET
import zipfile
import zlib

import composite as C

from . import yield_store
from .curve_sources import _boe_sheet
from .sovereign import TENORS, Observation

_CURVES = "https://www.bankofengland.co.uk/-/media/boe/files/statistics/yield-curves/"
_ARCHIVE = "glcnominalddata.zip"
_LATEST = "latest-yield-curve-data.zip"
_SPOT = ("4. nominal spot curve", "4. spot curve")
_PAR = {5: "IUDSNPY", 10: "IUDMNPY", 20: "IUDLNPY"}
_IADB = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes"
         "&Datefrom=01/Nov/1993&Dateto=now&SeriesCodes=" + ",".join(_PAR.values()) + "&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")


def _spot(file):
    """Unpack in memory once across tenors and year requests. Retain only selected points."""
    by_year = {}
    wanted = TENORS["boe", "zero-coupon", "UK"]
    try:
        with zipfile.ZipFile(io.BytesIO(C._download(_CURVES + file, 90))) as archive:
            for name in archive.namelist():
                if not name.lower().endswith(".xlsx") or (file == _LATEST and "Nominal daily" not in name):
                    continue
                with zipfile.ZipFile(io.BytesIO(archive.read(name))) as book:
                    rows = _boe_sheet(book, _SPOT, wanted)
                if not rows:
                    raise ValueError("Empty BoE nominal spot sheet")
                for day, points in rows.items():
                    year = by_year.setdefault(day[:4], {})
                    values = dict(points)
                    if len(values) != len(points) or year.setdefault(day, values) != values:
                        raise ValueError("Ambiguous BoE spot yields")
        if not by_year:
            raise ValueError("Missing BoE nominal workbooks")
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, zipfile.BadZipFile,
            zlib.error, EOFError, ET.ParseError) as exc:
        raise C.CompositeError("Unexpected Bank of England spot workbook.", kind="upstream") from exc
    return by_year


def _par():
    raw = C._download(_IADB, 60)
    by_year = {}
    try:
        rows = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
        header = next(rows, [])
        if header[:1] != ["DATE"] or any(header.count(code) != 1 for code in _PAR.values()):
            raise ValueError("Missing or ambiguous BoE nominal par series")
        columns = {tenor: header.index(code) for tenor, code in _PAR.items()}
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError("Incomplete BoE par row")
            day = dt.datetime.strptime(row[0], "%d %b %Y").date().isoformat()
            values = {tenor: float(row[i]) for tenor, i in columns.items() if row[i].strip() not in ("", ".")}
            year = by_year.setdefault(day[:4], {})
            if any(C.num(v) is None for v in values.values()) or year.setdefault(day, values) != values:
                raise ValueError("Invalid BoE par yields")
        if not by_year:
            raise ValueError("Empty BoE par series")
    except (ValueError, csv.Error) as exc:
        raise C.CompositeError("Unexpected Bank of England par CSV.", kind="upstream") from exc
    return by_year


def _needs_archive(key, lo, rows):
    """An overlap may start before this month's file even when no sessions are missing."""
    first = min((d for d, points in rows.items() if key.tenor in points), default=None)
    if first is None or any(lo <= d < first for d in rows):
        return True
    if lo >= first:
        return False
    start = yield_store.archive_start(key, lo)
    # New Year's Day (or its substitute Monday) and weekends are not gilt sessions.
    holiday = dt.date(start.year, 1, 1)
    while holiday.weekday() >= 5:
        holiday += dt.timedelta(days=1)
    while start.weekday() >= 5 or start == holiday:
        start += dt.timedelta(days=1)
    return start.isoformat() < first


def daily(key, lo, hi):
    """Load an inclusive window, sharing each parsed workbook across years and tenors."""
    lo = max(lo, "1993-11-01" if key.convention == "par" else "1979-01-02")
    if lo > hi:
        return
    now = yield_store.today()
    for year in range(int(lo[:4]), int(hi[:4]) + 1):
        if key.convention == "par":
            rows = C.cached(("boe", "par"), 300, _par).get(str(year), {})
        else:
            rows = {}
            # The current-month file may still contain December during January rollover.
            if year == now.year or (now.month == 1 and year == now.year - 1):
                rows = C.cached(("boe", _LATEST), 300, lambda: _spot(_LATEST)).get(str(year), {})
            if _needs_archive(key, max(lo, f"{year}-01-01"), rows):
                archive = C.cached(("boe", _ARCHIVE), 3600, lambda: _spot(_ARCHIVE))
                history = archive.get(str(year), {})
                rows = history | {day: history.get(day, {}) | points for day, points in rows.items()}
        for day, points in sorted(rows.items()):
            if lo <= day <= hi and (value := C.banded("yield_pct", points.get(key.tenor))) is not None:
                yield Observation(day, value)
