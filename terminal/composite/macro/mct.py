"""New York Fed Multivariate Core Trend (MCT) inflation, read straight from the file behind its web chart.

/x/mct_inflation  trend:   the MCT estimate with its 68% band, beside 12-month headline and core PCE inflation.
                  sectors: goods, services ex. housing and housing contributions to the gap between the MCT and its
                           2017-2019 average, as published.
                  common:  the same contributions, each split into its common and its sector-specific part.

The file heads four columns with the same name, "MCT": the low end of the band, the estimate, the high end, and the
estimate minus its 2017-2019 average. They are told apart by their order and checked on every download: the estimate lies
inside the band, and minus the fourth column it gives the same average every month. A reordered file fails one of the two
and is refused instead of being drawn under the wrong names.
"""

import csv
import datetime as dt
import io

import composite as C

URL = "https://www.newyorkfed.org/medialibrary/Research/Interactives/Data/mct/mct-chart-data.csv"
SOURCE = C.src("NY Fed", "Multivariate Core Trend Inflation: estimate, probability band and sector contributions, monthly",
               "https://www.newyorkfed.org/research/policy/mct")
TTL = 6 * 3600

SECTORS = ("Goods", "Services ex. housing", "Housing")
PARTS = tuple(f"{sector}: {part}" for sector in SECTORS for part in ("Common", "Sector-specific"))
HEADER = ["Date", "MCT", "MCT", "MCT", "MCT", "Headline PCE inflation (YoY)", "Core PCE inflation (YoY)", *SECTORS, *PARTS]
FIELDS = ("lower", "mct", "upper", "gap", "headline", "core")
GROUPS = {"sectors": SECTORS, "common": PARTS}
VIEW_OPTIONS = [{"label": "Trend", "value": "trend"}, {"label": "Sectors", "value": "sectors"},
                {"label": "Common vs. specific", "value": "common"}]

BASE_YEARS = ("2017", "2019")
# Every column is rounded to 0.01 on its own. The most a complete month was off, 1960 to October 2026 (802 months):
# 0.01 for the estimate minus its average, 0.03 for the three sectors, 0.09 for the six parts.
GAP_TOL = 0.02
AVERAGE_SPAN = 0.05                 # the estimate minus the gap spans 0.01 in the right order; 0.28 or more in the orders the band check lets by
STACK_TOL = {"sectors": 0.05, "common": 0.12}


def static_sources(name, params=None):
    return [SOURCE]


def _bad(what):
    return C.CompositeError(f"The New York Fed's core trend inflation file {what}.", kind="upstream")


def _months(rows):
    """Every month from the first to the last one listed, ISO."""
    if not rows:
        return []
    day, last, out = dt.date.fromisoformat(min(rows)), dt.date.fromisoformat(max(rows)), []
    while day <= last:
        out.append(day.isoformat())
        day = C.minus_months(day, -1)
    return out


def _blank(day):
    return {"date": day, **dict.fromkeys(FIELDS), **{group: [None] * len(names) for group, names in GROUPS.items()}}


def parse(text):
    """CSV text -> months in date order: {date, lower, mct, upper, gap, headline, core, sectors: [3], common: [6]}.
    A breakdown that does not add up to the published gap is blanked for that month; a month the file skips is a blank row."""
    try:
        table = list(csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True))
    except csv.Error:
        raise _bad("could not be read") from None
    head = next((i for i, r in enumerate(table) if [c.strip() for c in r[1:]] == HEADER), None)
    if head is None:
        raise _bad("changed its columns")
    rows = {}
    for record in table[head + 1:]:
        if not any(c.strip() for c in record):
            continue
        try:
            day = dt.date.fromisoformat(record[1].strip())
        except (IndexError, ValueError):
            raise _bad("has a row without a readable date") from None
        if day.day != 1 or day > dt.date.today() or day.isoformat() in rows or len(record) != len(HEADER) + 1:
            raise _bad("has a repeated, incomplete or misdated month")
        values = [C.num(v) for v in record[2:]]
        row = {"date": day.isoformat(), **dict(zip(FIELDS, values))}
        row["sectors"], row["common"] = values[6:9], values[9:15]
        if None not in (row["lower"], row["mct"], row["upper"]) and not row["lower"] <= row["mct"] <= row["upper"]:
            raise _bad("no longer lists the band around the estimate in the usual order")
        rows[row["date"]] = row
    implied = [r["mct"] - r["gap"] for r in rows.values() if None not in (r["mct"], r["gap"])]
    if implied and max(implied) - min(implied) > AVERAGE_SPAN:
        raise _bad("no longer lists the estimate and its gap from the average in the usual order")
    history = [rows.get(day) or _blank(day) for day in _months(rows)]
    base = [r["mct"] for r in history if BASE_YEARS[0] <= r["date"][:4] <= BASE_YEARS[1]]
    average = sum(base) / 36 if len(base) == 36 and None not in base else None
    for r in history:
        gap_ok = None not in (average, r["mct"], r["gap"]) and abs(r["mct"] - average - r["gap"]) <= GAP_TOL
        for group, names in GROUPS.items():
            if not gap_ok or None in r[group] or abs(sum(r[group]) - r["gap"]) > STACK_TOL[group]:
                r[group] = [None] * len(names)
        if not gap_ok:
            r["gap"] = None
    return history


def _download():
    history = parse(C.fetch(URL, parse="text"))
    published = len(history)
    while history and history[-1]["mct"] is None:       # date the answer by the newest estimate
        history.pop()
    if not history:
        raise _bad("has no estimates")
    last = history[-1]
    if len(history) < published:
        C.note_partial(["the newest core trend month"])
    if None in (last["lower"], last["upper"], last["headline"], last["core"]):
        C.note_partial(["the newest band or PCE inflation figures"])
    if any(None in last[group] for group in GROUPS):
        C.note_partial(["the newest sector contributions"])
    return history


def _when(rows, missing):
    """"2024-03" or "3 months from 2024-03": the rows for which missing(row) holds (None when none do)."""
    months = [r["date"][:7] for r in rows if missing(r)]
    return None if not months else months[0] if len(months) == 1 else f"{len(months)} months from {months[0]}"


def _change(rows, months):
    """The MCT now minus the MCT exactly this many months before, percentage points (None without that month)."""
    last = rows[-1]
    then = C.minus_months(dt.date.fromisoformat(last["date"]), months).isoformat()
    before = next((r["mct"] for r in reversed(rows) if r["date"] == then), None)
    return None if before is None else round(last["mct"] - before, 2)


def _line(name, dates, values, color, width=1.6, unit="%", **line):
    return {"type": "scatter", "mode": "lines" if len(dates) > 1 else "markers", "name": name, "x": dates, "y": values,
            "line": {"color": color, "width": width, **line}, "connectgaps": False,
            "hovertemplate": ("%{y:.2f}%" if unit == "%" else "%{y:+.2f} pp") + f"<extra>{name}</extra>"}


def _trend(rows, dates):
    edge = {"type": "scatter", "mode": "lines", "x": dates, "line": {"width": 0}, "connectgaps": False}
    return [
        {**edge, "name": "68% band, high", "y": [r["upper"] for r in rows], "showlegend": False,
         "hovertemplate": "%{y:.2f}%<extra>68% band, high</extra>"},
        {**edge, "name": "68% band", "y": [r["lower"] for r in rows], "fill": "tonexty", "fillcolor": "rgba(57,135,229,0.25)",
         "hovertemplate": "%{y:.2f}%<extra>68% band, low</extra>"},
        _line("Headline PCE, 12-month", dates, [r["headline"] for r in rows], C.PALETTE[3], dash="dot"),
        _line("Core PCE, 12-month", dates, [r["core"] for r in rows], C.PALETTE[1]),
        _line("MCT", dates, [r["mct"] for r in rows], C.PALETTE[0], width=2.5),
    ]


def _stack(rows, dates, view):
    traces = []
    for i, name in enumerate(GROUPS[view]):
        color = C.PALETTE[i if view == "sectors" else i // 2]        # a sector keeps its colour in both views
        if view == "common" and i % 2:                  # its sector-specific part is paler, in the legend too
            color = "rgba({},{},{},0.5)".format(*bytes.fromhex(color[1:]))
        traces.append({"type": "bar", "name": name, "x": dates, "y": [r[view][i] for r in rows], "marker": {"color": color},
                       "hovertemplate": "%{y:+.2f} pp<extra>" + name + "</extra>"})
    traces.append(_line("MCT minus 2017–2019 average", dates, [r["gap"] for r in rows], C.INK["text"], width=2, unit="pp"))
    return traces


def mct_inflation(view="trend", range="10Y", **_):
    if not isinstance(view, str) or view not in ("trend", *GROUPS):
        raise C.CompositeError("Choose trend, sectors or common for core trend inflation.", kind="input")
    rng = str(range).upper()
    if rng not in C.MONTHLY_RANGES:
        raise C.CompositeError("Choose a range of 3Y, 5Y, 10Y, 20Y or MAX.", kind="input")
    history = C.cached_disk("mct_inflation", TTL, _download)
    last, rows = history[-1], history
    if rng != "MAX":
        start = C.minus_months(dt.date.fromisoformat(last["date"]), 12 * C.RANGE_YEARS[rng]).isoformat()
        rows = [r for r in history if r["date"] >= start]
    dates = [r["date"] for r in rows]
    summary = {k: last[k] for k in ("mct", "lower", "upper", "headline", "core", "gap")}
    summary.update(chg_1m=_change(history, 1), chg_12m=_change(history, 12))

    notes = []
    layout = C._layout(True)
    layout["xaxis"]["hoverformat"] = "%b %Y"
    month = dt.date.fromisoformat(last["date"]).strftime("%b %Y")
    if view == "trend":
        traces = _trend(rows, dates)
        layout["yaxis"]["ticksuffix"] = "%"
        band = f" (68% band {last['lower']:.2f}–{last['upper']:.2f}%)" if None not in (last["lower"], last["upper"]) else ""
        moves = [f"{label} {summary[key]:+.2f} pp" for label, key in (("1M", "chg_1m"), ("12M", "chg_12m")) if summary[key] is not None]
        text = " | ".join([f"{month}  MCT {last['mct']:.2f}%{band}", *moves])
        for what, keys in (("estimate or band", ("lower", "mct", "upper")), ("12-month PCE inflation", ("headline", "core"))):
            when = _when(rows, lambda r, keys=keys: any(r[k] is None for k in keys))
            if when:
                notes.append(f"The file has no {what} for {when}: left blank.")
    else:
        traces = _stack(rows, dates, view)
        layout.update(barmode="relative", bargap=0)
        layout["yaxis"].update(ticksuffix=" pp", zeroline=True, zerolinecolor=C.INK["muted"])
        text = f"{month}  MCT {last['mct']:.2f}%" + (f", {last['gap']:+.2f} pp from its 2017–2019 average" if last["gap"] is not None else "")
        when = _when(rows, lambda r: None in r[view])
        if when:
            notes.append(f"Contributions left blank for {when}: missing, or they do not add up to the published gap.")
    layout["annotations"] = [C._note(text)]
    return {"data": traces, "layout": layout, "summary": summary, "notes": notes, "sources": [SOURCE], "as_of": last["date"],
            "units": {**dict.fromkeys(("mct", "lower", "upper", "headline", "core"), "pct"),
                      **dict.fromkeys(("gap", "chg_1m", "chg_12m", "contributions"), "pp")},
            "convention": "MCT: the persistent part of monthly core PCE inflation, percent at an annual rate (not a 12-month rate). "
                          "Contributions: percentage points of the MCT minus its 2017–2019 average. The whole history is re-estimated at "
                          "each release, so changes compare months within the latest estimate.",
            "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": rng}}
