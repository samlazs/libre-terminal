"""Bank for International Settlements statistics, read from the keyless BIS SDMX service (one CSV per dataset).

/x/bis_global_liquidity  credit in U.S. dollars, euros and yen to non-bank borrowers outside each currency's home area
                         (WS_GLI): year-on-year growth, or one currency's amount split into loans and debt securities.
/x/bis_eer               broad effective exchange rates of 64 economies, real or nominal (WS_EER).
/x/bis_credit_cycle      credit-to-GDP gap (WS_CREDIT_GAP), private debt service ratio (WS_DSR) or real house prices (WS_SPP).

Quarterly figures are dated by the quarter's last day, monthly averages by the month's first day."""

from __future__ import annotations

import calendar
import csv
import datetime as dt
import io
import re

import composite as C

URL = "https://stats.bis.org/api/v1/data/{}/{}?format=csv&detail=dataonly"
TTL = 12 * 3600
SHORT_TTL = 600                     # a file without one of its usual areas is asked again after 10 minutes, not at every refresh
MAX_LINES = 8

# BIS reference area -> name: the 64 economies of the broad effective exchange rate basket (the euro area is XM)
AREAS = {
    "AE": "United Arab Emirates", "AR": "Argentina", "AT": "Austria", "AU": "Australia", "BA": "Bosnia and Herzegovina", "BE": "Belgium",
    "BG": "Bulgaria", "BR": "Brazil", "CA": "Canada", "CH": "Switzerland", "CL": "Chile", "CN": "China", "CO": "Colombia", "CY": "Cyprus",
    "CZ": "Czechia", "DE": "Germany", "DK": "Denmark", "DZ": "Algeria", "EE": "Estonia", "ES": "Spain", "FI": "Finland", "FR": "France",
    "GB": "United Kingdom", "GR": "Greece", "HK": "Hong Kong", "HR": "Croatia", "HU": "Hungary", "ID": "Indonesia", "IE": "Ireland",
    "IL": "Israel", "IN": "India", "IS": "Iceland", "IT": "Italy", "JP": "Japan", "KR": "South Korea", "LT": "Lithuania", "LU": "Luxembourg",
    "LV": "Latvia", "MA": "Morocco", "MK": "North Macedonia", "MT": "Malta", "MX": "Mexico", "MY": "Malaysia", "NL": "Netherlands",
    "NO": "Norway", "NZ": "New Zealand", "PE": "Peru", "PH": "Philippines", "PL": "Poland", "PT": "Portugal", "RO": "Romania", "RS": "Serbia",
    "RU": "Russia", "SA": "Saudi Arabia", "SE": "Sweden", "SG": "Singapore", "SI": "Slovenia", "SK": "Slovakia", "TH": "Thailand",
    "TR": "Turkey", "TW": "Taiwan", "US": "United States", "XM": "Euro area", "ZA": "South Africa",
}
KEYS = {name.lower().replace(" ", "_"): iso for iso, name in AREAS.items()}        # as the dashboards write a country
_ALIASES = {**KEYS, **{iso.lower(): iso for iso in AREAS}, "czech_republic": "CZ", "korea": "KR", "slovak_republic": "SK"}
COUNTRY_OPTIONS = [{"label": AREAS[iso], "value": key} for key, iso in sorted(KEYS.items())]

GLI_VIEWS = {"growth": "Growth y/y", "usd": "USD", "eur": "EUR", "jpy": "JPY"}
GLI_BORROWERS = {"USD": "the United States", "EUR": "the euro area", "JPY": "Japan"}
GLI_PARTS = {"G": "Bank loans", "D": "Debt securities"}
GLI_TOL = 1.0                       # millions: the parts are published to 0.001 and add up to the total within 0.002
EER_VIEWS = {"real": ("R", "Real"), "nominal": ("N", "Nominal")}
EER_DEFAULT = "united_states,euro_area,japan,united_kingdom,china,switzerland,canada"

CYCLE_VIEWS = {"gap": "Credit-to-GDP gap", "dsr": "Debt service", "property": "Real house prices"}
CYCLE_DEFAULT = "united_states,germany,japan,china"
WHAT = {"eer": "effective exchange rate", "gap": "credit-to-GDP gap", "dsr": "debt service ratio", "property": "real house price index"}
# the areas each file holds (2026-12-21): one of them missing means a file cut short, any other country is not covered
COVERED = {"eer": frozenset(AREAS), **{k: frozenset(AREAS) - set(without.split()) for k, without in {
    "gap": "AE BA BG CY DZ EE HR IS LT LV MA MK MT PE PH RO RS SI SK TW",
    "dsr": "AE AR AT BA BG CL CO CY DZ EE GR HR IE IL IS LT LU LV MA MK MT NZ PE PH RO RS SA SG SI SK TW XM",
    "property": "AE AR BA DZ SA TW"}.items()}}
BUFFER_GUIDE = (2, 10)              # the gap, in points, where the Basel III countercyclical buffer guide starts and stops rising
CYCLE_NOTES = {
    "gap": "Credit to households and nonfinancial firms from all lenders, percent of GDP, minus its long-run trend, in percentage points. The trend is the "
           "Basel III one (one-sided Hodrick-Prescott filter, lambda 400,000), a statistical benchmark, not a forecast. Dotted lines: the Basel buffer guide "
           "starts at a gap of 2 points and is at its maximum from 10.",
    "dsr": "Interest and principal due by households and nonfinancial firms, percent of their income. BIS methods and national data differ: compare a country "
           "with its own average, not its level with another country's.",
    "property": "Residential property prices deflated by consumer prices, index 2010 = 100. The kind of dwelling and area covered differ by country.",
}

SOURCES = {
    "bis_global_liquidity": C.src("BIS", "Global liquidity indicators (WS_GLI): credit to non-bank borrowers outside the currency's home area",
                                  "https://data.bis.org/topics/GLI"),
    "bis_eer": C.src("BIS", "Effective exchange rates (WS_EER), broad basket of 64 economies, monthly averages", "https://data.bis.org/topics/EER"),
    "gap": C.src("BIS", "Credit-to-GDP gaps (WS_CREDIT_GAP), private nonfinancial sector, all lenders", "https://data.bis.org/topics/CREDIT_GAPS"),
    "dsr": C.src("BIS", "Debt service ratios (WS_DSR), private nonfinancial sector", "https://data.bis.org/topics/DSR"),
    "property": C.src("BIS", "Selected residential property prices (WS_SPP), real", "https://data.bis.org/topics/RPP"),
}


def static_sources(name, params=None):
    if name == "bis_credit_cycle":
        return [SOURCES.get(str((params or {}).get("view") or "gap").strip().lower(), SOURCES["gap"])]
    return [SOURCES[name]]


# ---------------------------------------------------------------- the client
def _day(period):
    """2026-Q2 -> 2026-06-30 (its last day), 2026-11 -> 2026-11-01; ValueError for anything else."""
    m = re.fullmatch(r"(\d{4})-Q([1-4])", period or "")
    if m:
        year, month = int(m[1]), 3 * int(m[2])
        return dt.date(year, month, calendar.monthrange(year, month)[1]).isoformat()
    if not re.fullmatch(r"\d{4}-\d{2}", period or ""):
        raise ValueError(period)
    return dt.date.fromisoformat(period + "-01").isoformat()


def _period(day):
    """How a figure's date is written on a card: 2026 Q2 for a quarter's last day, Nov 2026 for a month."""
    d = dt.date.fromisoformat(day)
    return d.strftime("%b %Y") if d.day == 1 else f"{d.year} Q{d.month // 3}"


def series(flow, key, dims):
    """{"value of dims[0].value of dims[1]...": [[date, value], ...]} for one BIS dataset, in date order."""
    bad = C.CompositeError(f"The BIS {flow} file could not be read.", kind="upstream")
    try:
        text = C.fetch(URL.format(flow, key), parse="text")
    except C.CompositeError as e:
        if getattr(e, "http_status", None) == 404:            # these keys are fixed: "no data" is the service's failure
            raise C.CompositeError(f"The BIS service has no data for {flow} right now.", kind="upstream") from None
        raise
    out, today = {}, C._today().isoformat()
    if not text.endswith("\n"):                               # every BIS file ends its last row: this one was cut inside a number
        raise bad
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")), strict=True)
        if not {*dims, "TIME_PERIOD", "OBS_VALUE"}.issubset(reader.fieldnames or []):
            raise bad
        for r in reader:
            if None in r or None in r.values():
                raise bad
            day, value = _day(r["TIME_PERIOD"]), C.num(r["OBS_VALUE"])
            if day > today:
                raise bad
            points = out.setdefault(".".join(r[d] for d in dims), {})
            if day in points:
                raise bad
            points[day] = value
    except (csv.Error, ValueError):
        raise bad from None
    out = {k: [[d, v] for d, v in sorted(p.items()) if v is not None] for k, p in out.items()}
    out = {k: p for k, p in out.items() if p}
    if not out:
        raise C.CompositeError(f"The BIS {flow} file has no figures.", kind="upstream")
    return out


# ---------------------------------------------------------------- shared by the views
def _range(value, allowed):
    rng = str(value or "").upper()
    if rng not in allowed:
        raise C.CompositeError(f"Choose a range of {', '.join(allowed)}.", kind="input")
    return rng


def _areas(country, default):
    """BIS areas for the countries asked, in order, without repeats; an unknown name is an input error."""
    out, unknown = [], []
    for word in C._split(country) or C._split(default):
        iso = _ALIASES.get(word.strip().lower().replace(" ", "_"))
        if iso is None:
            unknown.append(word)
        elif iso not in out:
            out.append(iso)
    if unknown:
        raise C.CompositeError(f"Choose countries from the list; not in it: {', '.join(unknown)[:80]}.", kind="input")
    return out


def _whole(data, kind, prefixes=("",)):
    """The file's series, marked partial (so never kept on disk) when an area it always holds is missing."""
    lost = sorted(AREAS[a] for a in COVERED[kind] if any(p + a not in data for p in prefixes))
    if lost:
        C.note_partial([f"BIS {WHAT[kind]} for {', '.join(lost[:5])}" + (f" and {len(lost) - 5} more" if len(lost) > 5 else "")])
    return data


def _covered(data, country, default, kind):
    """([areas with figures, at most MAX_LINES], notes) for the countries asked."""
    asked, what = _areas(country, default), WHAT[kind]
    have = [a for a in asked if data.get(a)]
    lost = [AREAS[a] for a in asked if a not in have and a in COVERED[kind]]
    none = [AREAS[a] for a in asked if a not in have and a not in COVERED[kind]]
    if not have and lost:
        raise C.CompositeError(f"The BIS file arrived without the {what} for {', '.join(lost)}.", kind="upstream")
    if not have:
        raise C.CompositeError(f"BIS publishes no {what} for {', '.join(none)}.", kind="not_covered")
    notes = [f"The BIS file arrived without the {what} for {', '.join(lost)}."] if lost else []
    notes += [f"BIS publishes no {what} for {', '.join(none)}."] if none else []
    if len(have) > MAX_LINES:
        notes.append(f"Showing the first {MAX_LINES} countries; left out: {', '.join(AREAS[a] for a in have[MAX_LINES:])}.")
    return have[:MAX_LINES], notes


def _window(points, newest, rng):
    """The points of a range chip, counted back from the newest figure shown."""
    if rng == "MAX":
        return points
    start = C.minus_months(dt.date.fromisoformat(newest), 12 * C.RANGE_YEARS[rng]).isoformat()
    return [p for p in points if p[0] >= start]


def _calendar(first, last):
    """Every month (from a first of the month) or quarter end between two dates, so a period BIS skips stays a gap."""
    d, out = dt.date.fromisoformat(first), []
    step = 1 if d.day == 1 else 3
    while d.isoformat() <= last:
        out.append(d.isoformat())
        n = d.year * 12 + d.month - 1 + step
        year, month = n // 12, n % 12 + 1
        d = dt.date(year, month, 1 if step == 1 else calendar.monthrange(year, month)[1])
    return out


def _line(name, legend, points, color, fmt, unit=""):
    by = dict(points)
    dates = _calendar(points[0][0], points[-1][0])
    return {"type": "scatter", "mode": "lines" if len(points) > 1 else "markers", "name": legend, "x": dates, "y": [by.get(d) for d in dates],
            "line": {"color": color, "width": 2}, "connectgaps": False, "hovertemplate": f"%{{y:{fmt}}}{unit}<extra>{name}</extra>"}


def _year_before(points):
    """The value exactly twelve months before the newest one, or None."""
    last = dt.date.fromisoformat(points[-1][0])
    return dict(points).get(C.minus_months(last, 12).isoformat())


def _late(ends):
    """A note naming the lines that stop before the newest one: ends is {name: newest date}."""
    newest = max(ends.values())
    late = [f"{name} {_period(day)}" for name, day in ends.items() if day < newest]
    return [f"Latest figure older than {_period(newest)}: {', '.join(late)}."] if late else []


def _time_axis(layout):
    layout["xaxis"]["hoverformat"] = "%b %Y"
    return layout


# ---------------------------------------------------------------- global liquidity
def _gli():
    """{"USD.B.771": points, ...}: currency . instrument (B all credit, G loans, D securities) . unit (771 = % y/y, else millions)."""
    def run():
        out = series("WS_GLI", "Q.USD+EUR+JPY.3P.N..I..", ("CURR_DENOM", "L_INSTR", "UNIT_MEASURE"))
        lost = [f"{ccy} {unit}" for ccy in GLI_BORROWERS for unit, keys in (("growth", ["B.771"]), ("amounts", [f"{k}.{ccy}" for k in "BGD"]))
                if any(f"{ccy}.{k}" not in out for k in keys)]
        if lost:
            C.note_partial([f"BIS {what}" for what in lost])
        return out
    return C.cached_disk("bis_gli", TTL, run)


def _gli_growth(data, rng):
    found = {c: data[f"{c}.B.771"] for c in GLI_BORROWERS if data.get(f"{c}.B.771")}
    if not found:
        raise C.CompositeError("BIS sent no growth of foreign-currency credit.", kind="upstream")
    newest = max(p[-1][0] for p in found.values())
    traces = []
    for i, ccy in enumerate(GLI_BORROWERS):
        points = _window(found.get(ccy) or [], newest, rng)
        if points:
            name = f"{ccy} credit outside {GLI_BORROWERS[ccy]}"
            traces.append(_line(name, f"{ccy}  {points[-1][1]:+.1f}%", points, C.PALETTE[i], "+.1f", "%"))
    layout = _time_axis(C._layout(True))
    layout["yaxis"].update(ticksuffix="%", zeroline=True, zerolinecolor=C.INK["muted"])
    summary = {f"{c.lower()}_yoy": p[-1][1] for c, p in found.items()}
    return traces, layout, newest, summary, dict.fromkeys(summary, "pct"), _late({c: p[-1][0] for c, p in found.items()})


def _gli_amount(data, ccy, rng):
    total = data.get(f"{ccy}.B.{ccy}")
    if not total:
        raise C.CompositeError(f"BIS sent no amount of {ccy} credit.", kind="upstream")
    newest, parts = total[-1][0], {k: dict(data.get(f"{ccy}.{k}.{ccy}") or []) for k in GLI_PARTS}
    shown = dict(_window(total, newest, rng))
    dates = _calendar(min(shown), newest)
    # a stack that does not add up to the published total would mislead: the total stays, its parts are left blank
    split = {d for d in dates if d in shown and all(d in p for p in parts.values()) and abs(sum(p[d] for p in parts.values()) - shown[d]) <= GLI_TOL}
    traces = [{"type": "bar", "name": GLI_PARTS[k], "x": dates, "y": [round(p[d] / 1e6, 4) if d in split else None for d in dates],
               "marker": {"color": C.PALETTE[i]}, "hovertemplate": "%{y:,.2f} tn<extra>" + GLI_PARTS[k] + "</extra>"}
              for i, (k, p) in enumerate(parts.items())]
    traces.append({"type": "scatter", "mode": "lines" if len(shown) > 1 else "markers", "name": "Total", "x": dates,
                   "y": [round(shown[d] / 1e6, 4) if d in shown else None for d in dates], "connectgaps": False,
                   "line": {"color": C.INK["text"], "width": 2}, "hovertemplate": "%{y:,.2f} tn<extra>Total</extra>"})
    growth = dict(data.get(f"{ccy}.B.771") or []).get(newest)
    summary = {"total_tn": round(total[-1][1] / 1e6, 3), "yoy": growth,
               **{f"{key}_tn": round(parts[k][newest] / 1e6, 3) if newest in split else None for k, key in (("G", "loans"), ("D", "securities"))}}
    layout = _time_axis(C._layout(True, barmode="stack", bargap=0.15))
    layout["yaxis"].update(title={"text": f"{ccy} tn"}, tickformat=",")
    text = f"{_period(newest)}  {ccy} {summary['total_tn']:,.1f} tn" + (f", {growth:+.1f}% y/y" if growth is not None else "")
    layout["annotations"] = [dict(C._note(text), x=0, y=1, xanchor="left", yanchor="top")]
    blank = [d for d in dates if d in shown and d not in split]
    notes = [f"Loans and securities left blank where they are missing or do not add up to the total: "
             f"{_period(blank[0]) if len(blank) == 1 else f'{len(blank)} quarters from {_period(blank[0])}'}."] if blank else []
    return traces, layout, newest, summary, {**dict.fromkeys(summary, f"{ccy} tn"), "yoy": "pct"}, notes


def bis_global_liquidity(view="growth", range="10Y", **_):
    view = str(view or "").strip().lower()
    if view not in GLI_VIEWS:
        raise C.CompositeError("Choose growth, usd, eur or jpy for global liquidity.", kind="input")
    rng = _range(range, C.QUARTERLY_RANGES)
    data = _gli()
    traces, layout, newest, summary, units, notes = _gli_growth(data, rng) if view == "growth" else _gli_amount(data, view.upper(), rng)
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "notes": notes, "as_of": newest,
            "sources": static_sources("bis_global_liquidity"),
            "convention": "Loans to, and debt securities issued by, non-bank borrowers resident outside the currency's home area; amounts at quarter "
                          "end in that currency, growth against a year earlier is the rate BIS publishes, which can differ, even in "
                          "sign, from the change between two of the amounts. Quarterly, published several months after the quarter.",
            "controls": {"freq": "quarterly", "ranges": C.QUARTERLY_RANGES, "range": rng}}


# ---------------------------------------------------------------- effective exchange rates
def bis_eer(country=EER_DEFAULT, view="real", range="10Y", **_):
    view = str(view or "").strip().lower()
    if view not in EER_VIEWS:
        raise C.CompositeError("Choose real or nominal effective exchange rates.", kind="input")
    rng = _range(range, C.MONTHLY_RANGES)
    _areas(country, EER_DEFAULT)                              # an unknown country is refused before BIS is asked
    code, kind = EER_VIEWS[view]
    data = C.cached_disk(f"bis_eer_{view}", TTL, lambda: _whole(series("WS_EER", f"M.{code}.B.", ("REF_AREA",)), "eer"), partial_ttl=SHORT_TTL)
    shown, notes = _covered(data, country, EER_DEFAULT, "eer")
    ends = {AREAS[a]: data[a][-1][0] for a in shown}
    newest, traces, summary = max(ends.values()), [], []
    for i, area in enumerate(shown):
        points, name = data[area], AREAS[area]
        level, before = points[-1][1], _year_before(points)
        change = round(100 * (level / before - 1), 1) if before else None
        summary.append({"country": name, "date": points[-1][0], "level": level, "chg_12m": change})
        points = _window(points, newest, rng)
        if points:
            traces.append(_line(name, f"{name}  {level:.1f}", points, C.PALETTE[i], ".1f"))
    layout = _time_axis(C._layout(True))
    layout["yaxis"]["title"] = {"text": f"{kind}, 2020 = 100"}
    return {"data": traces, "layout": layout, "summary": summary, "units": {"level": "index", "chg_12m": "pct"}, "notes": notes + _late(ends),
            "as_of": newest, "sources": static_sources("bis_eer"),
            "convention": f"{kind} effective exchange rate, index 2020 = 100, monthly average; up = the currency is stronger. Trade-weighted against the "
                          "broad basket of 64 economies" + (", adjusted for relative consumer prices." if view == "real" else "."),
            "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": rng}}


# ---------------------------------------------------------------- credit and property cycles
def _cycle(view):
    """{area: points}, and for real house prices {area: BIS's own year-on-year change}."""
    flow, key, dims = {"gap": ("WS_CREDIT_GAP", "Q..P.A.C", ("BORROWERS_CTY",)), "dsr": ("WS_DSR", "Q..P", ("BORROWERS_CTY",)),
                       "property": ("WS_SPP", "Q..R.628+771", ("UNIT_MEASURE", "REF_AREA"))}[view]
    data = C.cached_disk(f"bis_{view}", TTL, lambda: _whole(series(flow, key, dims), view, ("628.", "771.") if view == "property" else ("",)),
                         partial_ttl=SHORT_TTL)
    if view != "property":
        return data, {}
    return tuple({k[4:]: p for k, p in data.items() if k[:4] == unit} for unit in ("628.", "771."))


def bis_credit_cycle(country=CYCLE_DEFAULT, view="gap", range="20Y", **_):
    view = str(view or "").strip().lower()
    if view not in CYCLE_VIEWS:
        raise C.CompositeError("Choose the credit-to-GDP gap, debt service or real house prices (gap, dsr or property).", kind="input")
    rng = _range(range, C.QUARTERLY_RANGES)
    _areas(country, CYCLE_DEFAULT)                            # an unknown country is refused before BIS is asked
    data, growth = _cycle(view)
    shown, notes = _covered(data, country, CYCLE_DEFAULT, view)
    ends = {AREAS[a]: data[a][-1][0] for a in shown}
    newest, traces, summary = max(ends.values()), [], []
    brief = len(shown) > 4                                    # many lines: the legend keeps to the names and levels
    for i, area in enumerate(shown):
        points, name = data[area], AREAS[area]
        day, level = points[-1]
        row = {"country": name, "date": day, "level": level}
        if view == "gap":
            legend, fmt, unit, extra = f"{level:+.1f} pp", "+.1f", " pp", ""
        elif view == "dsr":
            mean = sum(v for _, v in points) / len(points)
            row.update(vs_average=round(level - mean, 1), average_since=points[0][0])
            legend, fmt, unit, extra = f"{level:.1f}%", ".1f", "%", f" ({level - mean:+.1f} pp vs avg since {points[0][0][:4]})"
        else:
            row["chg_12m"] = dict(growth.get(area) or []).get(day)
            legend, fmt, unit, extra = f"{level:.1f}", ".1f", "", f" ({row['chg_12m']:+.1f}% y/y)" if row["chg_12m"] is not None else ""
        summary.append(row)
        points = _window(points, newest, rng)
        if points:
            traces.append(_line(name, f"{name}  {legend}{'' if brief else extra}", points, C.PALETTE[i], fmt, unit))
    layout = _time_axis(C._layout(True))
    if view == "property":
        layout["yaxis"]["title"] = {"text": "Real, 2010 = 100"}
    else:
        layout["yaxis"]["ticksuffix"] = " pp" if view == "gap" else "%"
    if view == "gap":
        layout["yaxis"].update(zeroline=True, zerolinecolor=C.INK["muted"])
        layout["shapes"] = [{"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": y, "y1": y, "layer": "below",
                             "line": {"color": C.INK["text2"], "width": 1, "dash": "dot"}} for y in BUFFER_GUIDE]
    units = {"gap": {"level": "pp"}, "dsr": {"level": "pct", "vs_average": "pp"}, "property": {"level": "index", "chg_12m": "pct"}}[view]
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "notes": notes + _late(ends), "as_of": newest,
            "sources": static_sources("bis_credit_cycle", {"view": view}),
            "convention": CYCLE_NOTES[view] + " Quarterly, published several months after the quarter.",
            "controls": {"freq": "quarterly", "ranges": C.QUARTERLY_RANGES, "range": rng}}
