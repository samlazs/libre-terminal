"""Daily ChinaBond government curve and the rolling MAS page of SGS dealer bid yields."""

from __future__ import annotations

import datetime as dt
import json
import time
from html.parser import HTMLParser

import composite as C

from . import yield_store
from .nordic_swiss import rolling_history
from .sovereign import Observation, YieldSeries, session_date

_CN = "https://yield.chinabond.com.cn/"
_CN_FIRST = dt.date(2006, 3, 1)
# The PBC edition has four decimals but no 2Y. Only the Ministry of Finance edition of the same curve
# prints a 2Y, rounded to 0.01.
_PBC = _CN + "cbweb-pbc-web/pbc/historyQuery?startDate={}&endDate={}&gjqx=0&qxId=hzsylqx&locale=en_US"
_MOF = _CN + "cbweb-czb-web/czb/historyQuery?startDate={}&endDate={}&gjqx=0&locale=en_US&qxmc=1"
_CURVE = "ChinaBond Government Bond Yield Curve"
_PBC_HEADER = ["Yield Curve Name", "Date", "3M", "6M", "1Y", "3Y", "5Y", "7Y", "10Y", "30Y"]
_MAS = "https://eservices.mas.gov.sg/statistics/fdanet/SgsBenchmarkIssuePrices.aspx"


class _Tables(HTMLParser):
    """Each table as (id, rows), each cell repeated over its colspan."""

    def __init__(self, text):
        super().__init__()
        self.tables, self._cell = [], None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self.tables.append((attrs.get("id"), []))
        elif tag == "tr" and self.tables:
            self.tables[-1][1].append([])
        elif tag in ("td", "th") and self.tables and self.tables[-1][1]:
            self._cell, self._span = [], int(attrs.get("colspan") or 1)

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self.tables[-1][1][-1].extend([" ".join("".join(self._cell).split())] * min(self._span, 50))
            self._cell = None


def _add(table, tenor, day, cell):
    if cell in (None, "", "-"):
        return
    value = C.num(cell)
    if value is None:
        raise ValueError("Invalid daily yield")
    if table.setdefault(tenor, {}).setdefault(day, value) != value:
        raise ValueError("Conflicting yields for one session")


def _rows(table):
    return {tenor: tuple(Observation(day, value) for day, value in days.items()) for tenor, days in table.items()}


def _parse_pbc(raw):
    text = raw.decode("utf-8")
    rows = next((rows for _, rows in _Tables(text).tables if rows and rows[0] == _PBC_HEADER), None)
    if rows is None or len(rows) == 1 and "var flg = \"3\"" not in text:  # 3 is the page's own "no data"
        raise ValueError("Unexpected ChinaBond page")
    table = {}
    for name, day, *cells in rows[1:]:
        if name != _CURVE or len(cells) != 8:
            raise ValueError("Unexpected ChinaBond curve")
        for tenor, cell in zip((1, 3, 5, 7, 10, 30), cells[2:]):
            _add(table, tenor, session_date(day).isoformat(), cell)
    return table


def _parse_mof(raw):
    data = json.loads(raw)
    rows = data["heList"] or []  # null when the window has no session
    if not isinstance(rows, list) or data["flag"] != ("0" if rows else "1"):
        raise ValueError("Unexpected ChinaBond answer")
    table = {}
    for row in rows:
        if row["qxmc"] != _CURVE:
            raise ValueError("Unexpected ChinaBond curve")
        _add(table, 2, session_date(row["workTime"]).isoformat(), row["twoYear"])
    return table


def _month(two_year, first):
    """One calendar month of every tenor. No holiday, not even the Lunar New Year or October one, leaves twelve days
    without a session at either end, so an empty or cut month is a failure once it is that old."""
    now = yield_store.today()
    last = (first + dt.timedelta(days=31)).replace(day=1) - dt.timedelta(days=1)

    def run():
        end = min(last, now + dt.timedelta(days=1))
        raw = C._download((_MOF if two_year else _PBC).format(first, end), 60)
        try:
            table = _rows((_parse_mof if two_year else _parse_pbc)(raw))
            if any(not first.isoformat() <= row.date <= end.isoformat() for rows in table.values() for row in rows):
                raise ValueError("ChinaBond session outside the window")
        except (IndexError, KeyError, TypeError, ValueError) as exc:
            raise C.CompositeError("Unexpected ChinaBond yield response.", kind="upstream") from exc
        early = first + dt.timedelta(days=12)
        if early <= now:
            late = (min(last, now) - dt.timedelta(days=12)).isoformat()
            for tenor in (2,) if two_year else (1, 3, 5, 7, 10, 30):
                days = [row.date for row in table.get(tenor, ())]
                if not days or min(days) > early.isoformat() or max(days) < late:
                    raise C.CompositeError(f"ChinaBond returned incomplete yields for {first:%Y-%m}.", kind="upstream")
        return table

    ttl = 21600 if last < now - dt.timedelta(days=7) else 60
    return C.cached(("chinabond", two_year, first.isoformat()), ttl, run)


def _windows(key, lo, hi):
    """(rows, {month: error}). Finished months stay cached for every tenor, so a retry only asks for the rest."""
    first = max(session_date(lo), _CN_FIRST).replace(day=1)
    stop = min(session_date(hi), yield_store.today() + dt.timedelta(days=1))
    months = []
    while first <= stop:
        months.append(first)
        first = (first + dt.timedelta(days=31)).replace(day=1)

    def load(month):
        try:
            return _month(key.tenor == 2, month).get(key.tenor, ())
        except C.CompositeError as exc:
            return exc

    with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
        parts = dict(zip(months, pool.map(load, months)))
    failed = {f"{month:%Y-%m}": part for month, part in parts.items() if isinstance(part, C.CompositeError)}
    rows = [row for part in parts.values() if not isinstance(part, C.CompositeError) for row in part if lo <= row.date <= hi]
    return rows, failed


def china_daily(key, lo, hi):
    rows, failed = _windows(key, lo, hi)
    if failed:
        raise next(iter(failed.values()))
    return (row for row in rows if C.banded("yield_pct", row.yield_pct) is not None)


def china_history(key, start, end, store):
    """Only complete years are saved. An incomplete one still answers with its good months and names the others."""
    if session_date(start) > session_date(end):
        raise ValueError("Start is after end")
    start = max(start, _CN_FIRST.isoformat())
    end = min(end, (yield_store.today() + dt.timedelta(days=1)).isoformat())
    rows, ages, gaps, error, saved_at = [], [], [], None, None
    # Newest first, so a view that runs out of time on a first load still shows the current yield.
    for year in range(int(end[:4]), int(start[:4]) - 1, -1):
        lo, hi = max(start, f"{year}-01-01"), min(end, f"{year}-12-31")
        if lo > hi:
            continue
        try:
            part = store.history(key, lo, hi, china_daily)
        except C.CompositeError as exc:
            good, failed = _windows(key, lo, hi)
            if failed:
                error = error or exc
                gaps += [f"ChinaBond {month}" for month in failed]
            good = [row for row in good if C.banded("yield_pct", row.yield_pct) is not None]
            rows += good
            saved_at = saved_at or (time.time() if good else None)
            continue
        rows += part.rows
        saved_at = saved_at or part.saved_at
        if part.stale:
            ages.append(part.saved_at)
    if error and not rows:
        raise error
    C.note_partial(sorted(gaps))
    return YieldSeries(key, tuple(rows), min(ages, default=saved_at), bool(ages))


def _parse_mas(raw):
    rows = next((rows for name, rows in _Tables(raw.decode("utf-8")).tables
                 if name == "ContentPlaceHolder1_ClosingLevelsTable"), [])
    # The Price/Yield row has no first cell because the labels above it span two rows.
    tenors = next((row[1:] for row in rows if "10-Year" in row), [])
    kinds = next((row for row in rows if row and set(row) == {"Price", "Yield"}), [])
    columns = {i: int(name.removesuffix("-Year")) for i, (name, kind) in enumerate(zip(tenors, kinds), 1)
               if kind == "Yield" and name.endswith("-Year") and name != "1-Year"}
    if len(tenors) != len(kinds) or not columns or len(set(columns.values())) != len(columns):
        raise ValueError("Unexpected MAS benchmark table")
    table = {}
    for row in rows:
        if not row or not row[0][:1].isdigit():
            continue
        if len(row) != len(kinds) + 1:
            raise ValueError("Unexpected number of MAS columns")
        day = dt.datetime.strptime(row[0], "%d %b %Y").date().isoformat()
        for i, tenor in columns.items():
            _add(table, tenor, day, row[i])
    if not table:
        raise ValueError("Missing MAS sessions")
    return table


def _mas_window(key):
    def run():
        raw = C._download(_MAS, 60)
        try:
            return _rows(_parse_mas(raw))
        except (IndexError, ValueError) as exc:
            raise C.CompositeError("Unexpected MAS benchmark response.", kind="upstream") from exc

    rows = [row for row in C.cached(("mas-sgs",), 60, run).get(key.tenor, ())
            if C.banded("yield_pct", row.yield_pct) is not None]
    if not rows:
        raise C.CompositeError(f"MAS shows no {key.tenor}Y benchmark bid now.", kind="upstream")
    series = YieldSeries(key, tuple(rows))
    return {"saved_at": time.time(), "rows": [[r.date, r.yield_pct] for r in series.rows]}


def mas_history(key, start, end, store):
    """The page shows about six sessions. Older benchmark history is not published in a verified form."""
    return rolling_history(f"yields_v1_mas_{key.tenor}y", key, start, end, store, _mas_window)
