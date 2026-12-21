"""Foreign holdings and reported transactions in US Treasuries (TIC Tables 3 and 3D)."""

from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import re

import composite as C

ROOT = "https://ticdata.treasury.gov/resource-center/data-chart-center/tic/Documents/"
CURRENT_URL = ROOT + "slt_table3.txt"
HISTORY_URL = ROOT + "slt3d_globl.csv"
SOURCE_NAME = "U.S. Treasury TIC"

COUNTRIES = ("Ireland", "United Kingdom", "Belgium", "Luxembourg", "Switzerland",
             "France", "Germany", "Japan", "China, Mainland")
WORLD = "Grand Total"
EUROPE = "Total Europe"
GROUPS = {
    "hubs": ("Ireland", "United Kingdom", "Belgium", "Luxembourg", "Switzerland"),
    "global": ("Japan", "China, Mainland", "United Kingdom", "Ireland", "France", "Germany"),
    "regions": (EUROPE, WORLD),
}
METRICS = {
    "holdings": ("Holdings (USD bn)", "holdings"),
    "share": ("Share of foreign holdings (%)", "share"),
    "change_yoy": ("12-month holdings change (USD bn)", "change_yoy"),
    "net_sales": ("Reported net purchases (USD bn)", "net_sales"),
}
NOTES = [
    "TIC attributes holdings to reporting locations, which can differ from ultimate beneficial ownership.",
    "Holdings changes include valuation effects and other adjustments; they are not transaction flows.",
    "Reported net sales to foreign residents are available in Table 3 from February 2023; older values are unavailable.",
    "The Treasury identifies a June 2021 holdings series break associated with revisions, including Ireland and the UK.",
    "Europe is the published TIC regional aggregate, not a sum of the displayed countries or the European Union.",
]


def sources():
    return [C.src(SOURCE_NAME, "Table 3: current monthly holdings and reported net sales", CURRENT_URL),
            C.src(SOURCE_NAME, "Table 3D: historical monthly holdings", HISTORY_URL)]


def static_sources(name=None, params=None):
    return sources()


def _amount(raw):
    """Preserve zero; do not impute suppressed or missing records."""
    value = str(raw).strip().replace(",", "")
    if not re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?", value):
        return None
    return float(value) / 1000  # official source is USD million; views use USD billion.


def _date(value):
    value = str(value).strip()
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        return None
    try:
        year, month = map(int, value.split("-"))
        return dt.date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    except ValueError:
        return None


def parse_table(text, *, historical=False):
    """Parse documented raw six-column CSV or current nine-column TSV; ignore preamble."""
    data = {}
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), delimiter="," if historical else "\t")
    for row in reader:
        if len(row) < (6 if historical else 9):
            continue
        name, code, month = (s.strip() for s in row[:3])
        date = _date(month)
        if date is None or not code.isdigit() or not name:
            continue
        if name not in COUNTRIES + (WORLD, EUROPE):
            continue
        key = (name, date)
        record = {"country": name, "date": date, "holdings": _amount(row[3]),
                  "long_term": _amount(row[4 if historical else 5]),
                  "short_term": _amount(row[5 if historical else 8]),
                  "net_sales": None if historical else _amount(row[4])}
        if key in data and data[key] != record:
            raise ValueError(f"Conflicting TIC rows: {name}, {date}")
        data[key] = record
    if not data or not any(name == WORLD for name, _ in data):
        raise ValueError("Treasury dataset lacks expected country/global rows")
    return data


def _shift_month(iso, months):
    day = dt.date.fromisoformat(iso)
    n = day.year * 12 + day.month - 1 + months
    year, m0 = divmod(n, 12)
    return dt.date(year, m0 + 1, calendar.monthrange(year, m0 + 1)[1]).isoformat()


def combine(history, current):
    # Current source replaces archived positions at overlapping dates.
    merged = dict(history)
    merged.update(current)
    rows = []
    for (country, date), row in sorted(merged.items(), key=lambda item: (item[0][1], item[0][0])):
        holding = row["holdings"]
        total = merged.get((WORLD, date), {}).get("holdings")
        prev_m = merged.get((country, _shift_month(date, -1)), {}).get("holdings")
        prev_y = merged.get((country, _shift_month(date, -12)), {}).get("holdings")
        rows.append(dict(row,
                         share=holding / total * 100 if holding is not None and total else None,
                         change_mom=holding - prev_m if holding is not None and prev_m is not None else None,
                         change_yoy=holding - prev_y if holding is not None and prev_y is not None else None))
    return rows


def _load():
    def download():
        try:
            old = parse_table(C.fetch(HISTORY_URL, provider="treasury_tic", parse="bytes").decode("utf-8-sig"), historical=True)
            new = parse_table(C.fetch(CURRENT_URL, provider="treasury_tic", parse="bytes").decode("utf-8-sig"))
            return combine(old, new)
        except (ValueError, UnicodeError) as err:
            raise C.CompositeError("Unable to parse the published TIC tables; format or coverage may have changed.",
                                   kind="upstream") from err
    return C.cache("selkie_tic_tables_v1", 86400, download, disk=True)


def _latest(rows):
    dates = [row["date"] for row in rows if row["country"] == WORLD and row["holdings"] is not None]
    if not dates:
        raise C.CompositeError("No reported global Treasury holdings are available.", kind="upstream")
    return max(dates)


def treasury_monitor(group="hubs", metric="holdings", since="2015"):
    if group not in GROUPS or metric not in METRICS or not re.fullmatch(r"[0-9]{4}", str(since)):
        raise C.CompositeError("Choose a supported country group, metric and four-digit start year.", kind="input")
    rows = _load()
    newest = _latest(rows)
    label, field = METRICS[metric]
    countries = GROUPS[group]
    dates = sorted({r["date"] for r in rows if r["date"] >= str(since) + "-01-01" and r["date"] <= newest})
    by_key = {(r["country"], r["date"]): r for r in rows}
    traces = []
    table = []
    for n, country in enumerate(countries):
        vals = [by_key.get((country, d), {}).get(field) for d in dates]
        if any(v is not None for v in vals):
            traces.append({"type": "scatter", "mode": "lines", "name": country,
                           "x": dates, "y": vals, "connectgaps": False,
                           "line": {"color": C.PALETTE[n % len(C.PALETTE)], "width": 2}})
    for date in reversed(dates):
        for country in countries:
            if (country, date) in by_key:
                table.append(by_key[(country, date)])
    if not traces:
        raise C.CompositeError("No observations for the selected period and metric.", kind="input")
    layout = C._layout(len(traces) > 1)
    layout["yaxis"]["title"] = {"text": label}
    return {"data": traces, "layout": layout, "results": table, "sources": sources(),
            "as_of": newest, "notes": NOTES}


def treasury_monitor_summary():
    rows = _load()
    newest = _latest(rows)
    results = [r for r in rows if r["date"] == newest and r["country"] in (EUROPE,) + COUNTRIES]
    results.sort(key=lambda r: r["holdings"] if r["holdings"] is not None else -1, reverse=True)
    missing = [c for c in (EUROPE,) + COUNTRIES if not any(r["country"] == c and r["holdings"] is not None for r in results)]
    return {"results": results, "as_of": newest, "sources": sources(),
            "status": "partial" if missing else "ok",
            "notes": NOTES + (["Missing latest holdings: " + ", ".join(missing)] if missing else [])}
