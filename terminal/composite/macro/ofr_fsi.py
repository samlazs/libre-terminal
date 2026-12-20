"""Treasury's daily OFR Financial Stress Index and its two additive decompositions."""

import csv
import datetime as dt
import io

import composite as C

URL = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"
GROUPS = {
    "categories": ("Credit", "Equity valuation", "Safe assets", "Funding", "Volatility"),
    "regions": ("United States", "Other advanced economies", "Emerging markets"),
}
LAG = "2-business-day publication lag"
SOURCE = C.src("OFR", "Financial Stress Index and daily contributions by category and region", URL)


def static_sources(name, params=None):
    return [SOURCE]


def _download():
    text = C.fetch(URL, parse="text")
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    required = {"Date", "OFR FSI", *GROUPS["categories"], *GROUPS["regions"]}
    rows = {}
    try:
        if not required.issubset(reader.fieldnames or []):
            raise ValueError
        for record in reader:
            day = dt.date.fromisoformat(record["Date"]).isoformat()
            if day in rows or None in record:
                raise ValueError
            level = C.num(record["OFR FSI"])
            if level is None:
                C.note_partial(["some OFR index observations"])
                continue
            row = {"date": day, "level": level}
            for group, names in GROUPS.items():
                values = [C.num(record[name]) for name in names]
                # A partial stack would imply a misleading total. Test each breakdown independently.
                if None in values:
                    C.note_partial(["some OFR contributions"])
                if None in values or abs(sum(values) - level) > 0.005:
                    values = [None] * len(names)
                row[group] = values
            rows[day] = row
    except (csv.Error, TypeError, ValueError):
        raise C.CompositeError("OFR returned an invalid Financial Stress Index CSV.", kind="upstream") from None
    if not rows:
        raise C.CompositeError("OFR returned no Financial Stress Index observations.", kind="upstream")
    history = [rows[day] for day in sorted(rows)]
    # A numeric disagreement in old published data (e.g. 2018-11-01 regions) is a historical gap.
    # Retry incomplete current releases instead of storing them for six hours.
    if any(history[-1][group][0] is None for group in GROUPS):
        C.note_partial(["latest OFR contributions"])
    return history


def _change(rows, period):
    """Use the print on or before the calendar target, allowing a long holiday weekend."""
    target = C.horizon_date(dt.date.fromisoformat(rows[-1]["date"]), period)
    cutoff = target.isoformat()
    for row in reversed(rows):
        if row["date"] <= cutoff:
            if (target - dt.date.fromisoformat(row["date"])).days <= 4:
                return round(rows[-1]["level"] - row["level"], 3)
            break
    return None


def ofr_fsi(view="categories", range="5Y", **_):
    if not isinstance(view, str) or view not in GROUPS:
        raise C.CompositeError("Choose categories or regions for OFR stress attribution.", kind="input")
    rng = str(range).upper()
    if rng not in C.DAILY_RANGES:
        raise C.CompositeError("Choose an OFR range of 1Y, 3Y, 5Y, 10Y or MAX.", kind="input")
    rows = C.cached_disk("ofr_fsi", 6 * 3600, _download)
    last = rows[-1]
    if rng != "MAX":
        start = C.horizon_date(dt.date.fromisoformat(last["date"]), rng).isoformat()
        rows = [r for r in rows if r["date"] >= start]
    dates = [r["date"] for r in rows]
    gaps = [r["date"] for r in rows if r[view][0] is None]
    notes = []
    if gaps:
        when = gaps[0] if len(gaps) == 1 else f"{len(gaps)} dates beginning {gaps[0]}"
        notes.append(f"OFR contributions omitted on {when} because they are incomplete or do not sum to the index.")
    traces = [{"type": "bar", "name": name, "x": dates, "y": [r[view][i] for r in rows],
               "marker": {"color": C.PALETTE[i]}, "hovertemplate": "%{y:.3f}<extra>" + name + "</extra>"}
              for i, name in enumerate(GROUPS[view])]
    traces.append({"type": "scatter", "mode": "lines" if len(rows) > 1 else "markers", "name": "OFR FSI",
                   "x": dates, "y": [r["level"] for r in rows], "line": {"color": C.INK["text"], "width": 2},
                   "hovertemplate": "%{y:.3f}<extra>OFR FSI</extra>"})
    summary = {"level": last["level"], "chg_1w": _change(rows, "1W"), "chg_1m": _change(rows, "1M")}
    changes = [f"{period} {value:+.3f}" if value is not None else f"{period} n/a"
               for period, value in (("1W", summary["chg_1w"]), ("1M", summary["chg_1m"]))]
    layout = C._layout(True, barmode="relative", bargap=0)
    layout["annotations"] = [C._note(f"{last['date']}  OFR FSI {last['level']:.3f} | {' | '.join(changes)} | {LAG}")]
    return {"data": traces, "layout": layout, "summary": summary, "notes": notes, "sources": [SOURCE], "as_of": last["date"],
            "units": {key: "index" for key in (*summary, "contributions")},
            "convention": f"Index points. Calendar changes use the last print on or up to four days before the target. OFR has a {LAG}.",
            "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}
