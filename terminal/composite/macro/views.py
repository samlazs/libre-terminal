"""Macro chart, seasonal alignment, country monitor, and IMF CPI history."""

from __future__ import annotations

import datetime as dt
import hashlib

import composite as C
from . import eurostat
from ..core.comparison import Observation, compare
from ..core.num import in_band

_COMMERCIAL = "EIA:PET.WCESTUS1.W"


def _weekly_crude(points):
    """Commercial crude excluding SPR. Compare Friday-to-Friday changes in the same ISO week, prior five years."""
    stocks = {dt.date.fromisoformat(d): v for d, v in points}
    changes = {}
    for day, stock in stocks.items():
        previous = stocks.get(day - dt.timedelta(days=7))
        if previous is not None:
            changes[day.isocalendar()] = (stock - previous) / 1000  # EIA thousand barrels -> million barrels
    out = {}
    for day in stocks:
        year, week, weekday = day.isocalendar()
        delta = changes.get((year, week, weekday))
        sample = [changes[(y, week, weekday)] for y in range(year - 5, year) if (y, week, weekday) in changes]
        avg = sum(sample) / len(sample) if sample else None
        detail = {"unit": "mn bbl", "date": day.isoformat(), "period": f"W{week:02}", "series": "commercial_crude_ex_spr"}
        diff = compare(Observation(delta, **detail), Observation(avg, **detail), "seasonal")["value"]
        out[day.isoformat()] = {"week_ending": day.isoformat(), "change_mn_bbl": round(delta, 3) if delta is not None else None,
                                "seasonal_change_mn_bbl": round(avg, 3) if avg is not None else None, "change_sample_n": len(sample),
                                "vs_seasonal_mn_bbl": round(diff, 3) if diff is not None else None}
    return out


def _show_crude(out, changes):
    last = changes[max(changes)]
    delta, diff = last["change_mn_bbl"], last["vs_seasonal_mn_bbl"]
    move = f"{delta:+.2f} mn bbl" if delta is not None else "unavailable"
    gap = f"{diff:+.2f} mn bbl" if diff is not None else "unavailable"
    note = f"Ex-SPR · {last['week_ending']} · 1W {move}<br>vs seasonal {gap} (n={last['change_sample_n']}/5)"
    out["layout"].setdefault("annotations", []).append(C._note(note))
    out["convention"] = ("Commercial crude excluding SPR, million barrels. Weekly change minus the mean change for the same "
                         "ISO week in the prior five years, with exact seven-day pairs only.")


def _custom_suffix(sid, units):
    """Resolve each custom series independently, including keyless FRED downloads."""
    unit = str(units or "").strip().lower()
    if unit in ("percent", "%") or (not unit and C.is_yield("FRED:" + sid)):
        return "%"
    if unit in ("basis points", "bp"):
        return " bp"
    if unit.startswith("percent of "):
        return "% " + str(units).strip()[8:]
    return ""


def macro_chart(preset="credit_spreads", series=None, since="2015", transform=None, **kw):
    """Curated economic chart: a named set of series (FRED, EIA, Yahoo, PortWatch, GPR), or any FRED series IDs.
    `range` (1Y, 3Y, 5Y, 10Y, 20Y, MAX) from the card's control strip wins over `since` (a year)."""
    custom = C._split(series)
    if custom:
        title, suffix, default_tf, items = "Custom series", "", None, [(None, s if ":" in s else s.upper(), 1) for s in custom[:8]]
    elif preset in C.MACRO_SETS:
        title, suffix, default_tf, items = C.MACRO_SETS[preset]
    else:
        raise C.CompositeError(f"Unknown chart '{preset}'.")
    tf = (transform or default_tf or "level").lower()
    tf = tf if tf in ("level", "yoy", "index", "seasonal") else "level"
    rng = str(kw.get("range") or "").upper() or None
    show_from = C.range_start(rng, since)
    fetch_from = show_from
    if tf == "yoy":
        fetch_from = f"{int(show_from[:4]) - 1}{show_from[4:]}"
    elif tf == "seasonal":                       # the current year against the five before it, whatever the range
        fetch_from = min(show_from, f"{dt.date.today().year - 6}-01-01")
    crude = not custom and preset in ("crude_stocks", "crude_stocks_seasonal") and tf in ("level", "seasonal")
    if crude and tf == "level":
        fetch_from = f"{max(1, int(show_from[:4]) - 6):04d}-01-01"
    data, meta = C._series([i[1] for i in items], fetch_from)
    changes = _weekly_crude(data.get(_COMMERCIAL, [])) if crude else {}
    levels = {sid: meta.get(sid, {}).get("units") for _, sid, _ in items}
    suffixes = {sid: _custom_suffix(sid, u) if custom else suffix for sid, u in levels.items()}
    transforms = {sid: C.transform_unit(s, default_tf, tf) for sid, s in suffixes.items()}
    axis_units = {t[0] for t in transforms.values()}
    mixed = len(axis_units) > 1 or (custom and tf == "level" and len(set(levels.values())) > 1)
    axis_unit = "" if mixed else next(iter(axis_units), "")
    level_title = None
    first = next((data.get(i[1]) for i in items if data.get(i[1])), [])
    freq = C.freq_of(first)
    raw = [v for i in items for _, v in data.get(i[1], [])]
    positive = bool(raw) and min(raw) > 0
    yoy_ok = all(C.yoy_difference(s, default_tf) or all(v > 0 for _, v in data.get(sid, [])) for sid, s in suffixes.items())
    valid = ["level"] + (["yoy"] if (raw and yoy_ok) or default_tf == "yoy" else []) + (["index"] if positive else []) \
        + (["seasonal"] if len(items) == 1 and freq in ("daily", "weekly", "monthly") else [])
    controls = {"freq": freq, "ranges": C.FREQ_RANGES[freq], "range": rng, "since": since, "transforms": valid, "transform": tf}
    if tf == "seasonal":
        label, sid, mult = items[0]
        out = C._seasonal(label or sid, [[d, v * mult] for d, v in data.get(sid, [])], transforms[sid][0], source_id=sid)
        if changes:
            # Week 53 folds into 52 only for the level chart. Keep the actual ISO week for the comparison.
            current = C.seasonal_bucket(max(changes), False)[0]
            by_period = {}
            for d in sorted(changes):
                year, week = C.seasonal_bucket(d, False)
                if year == current:
                    by_period[f"Week {week}"] = changes[d]
            for row in out["results"]:
                row.update(by_period.get(row["period"], {}))
            _show_crude(out, changes)
        controls["ranges"] = []                 # a seasonal chart always shows one year against the previous five
        obs = data.get(sid) or []               # dated by the last observation (the chart's x is a template year)
        return dict(out, sources=[C.series_source(sid, meta.get(sid))], controls=controls,
                    **({"as_of": obs[-1][0]} if obs else {"as_of_na": f"No observations for {sid}."}))
    traces, table, forecast_shown, last_actual, ends = [], {}, False, [], []
    for n, (label, sid, mult) in enumerate(items):
        unit, _, yoy_diff = transforms[sid]
        pts = [[d, v * mult] for d, v in data.get(sid, [])]
        if tf == "yoy":
            pts = C._yoy(pts, diff=yoy_diff)
        elif tf == "index" and pts:
            base = next((v for d, v in pts if d >= show_from and v), None)
            pts = [[d, v / base * 100] for d, v in pts] if base else pts
        pts = [p for p in pts if p[0] >= show_from]
        if not pts:
            continue
        name = label or (meta.get(sid, {}).get("title") or sid)[:60]
        if mixed:
            shown_unit = unit.strip() or levels[sid] or "unit unavailable"
            name += f" ({shown_unit})"
        # EIA STEO series run to the end of next year: from the current month on they are forecasts (dashed), and the
        # legend shows the latest actual month, never the last forecast
        actual, ahead = (pts, [])
        if str(sid).startswith("EIA:STEO."):
            cut = C._month_start()
            actual, ahead = [p for p in pts if p[0] < cut], [p for p in pts if p[0] >= cut]
            forecast_shown = forecast_shown or bool(ahead and actual)
        ref = actual or pts
        last = ref[-1][1]
        if actual:
            last_actual.append(actual[-1][0])          # the answer is dated by observations, never by a forecast month
        # counts in thousands (JOLTS 7,523k) are whole numbers: no ".00" (review A5 printed "7,523.00k")
        dec = 0 if unit.strip() == "k" else 2
        label_txt = f"{name}  {last:,.0f} bp" if unit.strip() == "bp" else f"{name}  {last:,.2f} pp" if unit.strip() == "pp" else \
            f"{name}  {last:,.{dec}f}{unit.strip() if unit.strip() in ('%', 'k') else ''}"
        if ahead and actual:
            label_txt += f" (latest actual {actual[-1][0][:7]})"
        color = C.PALETTE[n % len(C.PALETTE)]
        traces.append({"type": "scatter", "mode": "lines", "name": label_txt, "x": [p[0] for p in ref], "y": [round(p[1], 4) for p in ref],
                       "line": {"width": 2, "color": color}, "connectgaps": True, "hovertemplate": f"%{{y:,.{dec}f}}" + unit + "<extra>" + name + "</extra>"})
        if actual and not ahead:              # an EIA line split into actual and forecast already names its latest actual month
            ends.append((traces[-1], ref[-1][0]))
        if ahead and actual:
            joined = actual[-1:] + ahead
            traces.append({"type": "scatter", "mode": "lines", "name": f"{name} (EIA forecast)", "showlegend": False, "x": [p[0] for p in joined],
                           "y": [round(p[1], 4) for p in joined], "line": {"width": 2, "color": color, "dash": "dash"}, "connectgaps": True,
                           "hovertemplate": f"%{{y:,.{dec}f}}" + unit + "<extra>" + name + " (forecast)</extra>"})
        for d, v in pts:
            table.setdefault(d, {"date": d})[name] = round(v, 4)
    if not traces:
        raise C.CompositeError("No observations in the selected period.")
    # a line that stops four weeks or more before the newest one says so: its legend value is older than the card's date
    # (euro_10y: the ECB lines run to 2026-11, the U.K. on FRED to 2026-10)
    newest = max(last_actual, default="")
    for t, d in ends:
        if (dt.date.fromisoformat(newest[:10]) - dt.date.fromisoformat(d[:10])).days >= 28:
            t["name"] += f" (latest {d[:7]})"
    lay = C._layout(len(traces) > 1)
    lay["yaxis"]["ticksuffix"] = axis_unit
    if axis_unit.strip():     # a suffix already names the unit: no SI letter on top (JOLTS 6,000 thousand read "6kk"; review A5)
        lay["yaxis"]["tickformat"] = ",~f"
    if not mixed and not axis_unit.strip():     # no unit suffix: say on the axis what the numbers are
        units = {(meta.get(i[1], {}).get("units") or "").strip() for i in items} - {""}
        level_title = "Index (start = 100)" if tf == "index" else units.pop() if len(units) == 1 else None
    if level_title:
        lay["yaxis"]["title"] = {"text": level_title[:60], "font": {"size": 10}}
    if mixed:
        lay["annotations"] = [C._note("Series use different units. See each legend entry.")]
    if forecast_shown:
        lay.setdefault("annotations", []).append(C._note("Dashed: EIA forecast"))
    ice = [d for i in items if str(i[1]).startswith("BAML") for d, _ in data.get(i[1], [])[:1]]
    first = min(ice) if ice else ""
    if first and first[:10] > (dt.date.fromisoformat(show_from[:10]) + dt.timedelta(days=365)).isoformat():
        # FRED serves ICE BofA indices for the last three years only (probed 2026-11-18: BAMLH0A0HYM2 from 2023-11-20):
        # "Max" cannot reach 2024's start, and the chart says why (review F3)
        lay.setdefault("annotations", []).append(C._note(f"ICE BofA data on FRED: last 3 years only (from {first[:10]})"))
    used = C.uniq_sources(C.series_source(i[1], meta.get(i[1])) for i in items)
    if str(kw.get("shade") or "").lower() == "rec":
        xs = [x for t in traces for x in t["x"]]
        used += C.add_recession_shading(lay, min(xs), max(xs))
    out = {"data": traces, "layout": lay, "results": [table[d] for d in sorted(table, reverse=True)],
           "sources": used, "controls": controls, "as_of": C.newest_date(last_actual)}
    if changes and max(changes) in table:
        for row in out["results"]:
            row.update(changes.get(row["date"], {}))
        _show_crude(out, changes)
    cut = [meta.get(i[1], {}).get("truncated") for i in items if meta.get(i[1], {}).get("truncated")]
    if cut:
        out["truncated"] = "; ".join(dict.fromkeys(cut))
    return out


def seasonal_bucket(iso, monthly):
    """(year, bucket) for a seasonal chart: (calendar year, month) for monthly data, else (ISO year, ISO week) with
    week 53 folded into 52. Dec 29-31 can belong to week 1 of the next ISO year and Jan 1-3 to week 52/53 of the
    previous one, so the ISO year (not the calendar year) must key the week."""
    d = dt.date.fromisoformat(str(iso)[:10])
    if monthly:
        return d.year, d.month
    iy, iw, _ = d.isocalendar()
    return iy, min(iw, 52)


def _seasonal(name, pts, unit, years=5, source_id=None):
    """Current year against last year and the previous five-year range, by week (or month)."""
    if len(pts) < 30:
        raise C.CompositeError("Not enough history for a seasonal view.")
    gaps = sorted((dt.date.fromisoformat(b[0]) - dt.date.fromisoformat(a[0])).days for a, b in zip(pts[-40:], pts[-39:]))
    monthly = gaps[len(gaps) // 2] > 20

    def xdate(b):
        return f"2000-{b:02d}-15" if monthly else (dt.date(2000, 1, 3) + dt.timedelta(weeks=b - 1)).isoformat()

    by_year = {}
    for d, v in pts:                                   # in date order, so a week keeps its last value
        y, b = C.seasonal_bucket(d, monthly)
        by_year.setdefault(y, {})[b] = v
    cur = max(by_year)
    prev = [y for y in range(cur - years, cur) if y in by_year]
    if not prev:
        raise C.CompositeError("Not enough history for a seasonal view.")
    xs = sorted({b for y in prev for b in by_year[y]})
    band = [(b, [by_year[y][b] for y in prev if b in by_year[y]]) for b in xs]
    lo = [min(v) for _, v in band]; hi = [max(v) for _, v in band]; avg = [sum(v) / len(v) for _, v in band]
    X = [xdate(b) for b in xs]
    rng = f"{prev[0]}–{prev[-1]}"
    traces = [
        {"type": "scatter", "mode": "lines", "x": X, "y": hi, "line": {"width": 0}, "showlegend": False, "hoverinfo": "skip", "name": "max"},
        {"type": "scatter", "mode": "lines", "x": X, "y": lo, "line": {"width": 0}, "fill": "tonexty", "fillcolor": "rgba(137,135,129,0.22)", "name": f"5-year range ({rng})",
         "hovertemplate": "%{y:,.1f}" + unit + "<extra>5-yr low</extra>"},
        {"type": "scatter", "mode": "lines", "x": X, "y": [round(v, 3) for v in avg], "line": {"width": 1.5, "dash": "dot", "color": C.INK["text2"]}, "name": "5-year average",
         "customdata": [len(v) for _, v in band], "hovertemplate": "%{y:,.1f}" + unit + "<extra>5-yr average · n=%{customdata}</extra>"},
    ]
    for y, color, width in ((cur - 1, C.PALETTE[1], 1.5), (cur, C.PALETTE[0], 2.5)):
        if y in by_year:
            bs = sorted(by_year[y])
            last = by_year[y][bs[-1]]
            traces.append({"type": "scatter", "mode": "lines", "x": [xdate(b) for b in bs], "y": [by_year[y][b] for b in bs], "line": {"width": width, "color": color},
                           "name": f"{y}  {last:,.1f}{unit.strip() if len(unit.strip()) <= 2 else ''}", "hovertemplate": "%{y:,.1f}" + unit + f"<extra>{y}</extra>"})
    lay = C._layout(True)
    lay["xaxis"].update({"type": "date", "tickformat": "%b", "range": ["2000-01-01", "2000-12-31"], "dtick": "M1"})
    lay["yaxis"]["ticksuffix"] = unit
    rows = []
    for b, vals in band:
        rows.append({"period": ("Month " if monthly else "Week ") + str(b), f"{cur}": by_year.get(cur, {}).get(b), f"{cur - 1}": by_year.get(cur - 1, {}).get(b),
                     "sample_n": len(vals), "avg_5y": round(sum(vals) / len(vals), 3), "min_5y": min(vals), "max_5y": max(vals)})
    return {"data": traces, "layout": lay, "results": rows}


# ---------------------------------------------------------------- country monitor (Bloomberg ECST-style actuals, no consensus)
MONITOR = ["united_states", "euro_area", "germany", "france", "italy", "spain", "united_kingdom", "japan", "china", "canada", "india", "brazil", "south_korea",
           "australia", "mexico", "switzerland", "sweden"]

MONITOR_LABELS = {"euro_area": "Euro area"}


def _imf_cpi(keys, start):
    """{country key: [[date, yoy %], ...]} consumer-price inflation from the IMF (the euro area only exists as the harmonised index)."""
    keys = sorted(set(keys))

    def run():
        out = {}
        plain = [k for k in keys if k != "euro_area"]
        calls = ([dict(country=",".join(plain))] if plain else []) + ([dict(country="euro_area", harmonized="true")] if "euro_area" in keys else [])
        for kw in calls:
            try:
                rows = C.api(C.V5, "economy/cpi", provider="imf", start_date=start, **kw) or []
            except C.CompositeError as e:
                C.partial_from(e, "IMF consumer prices" + (" (euro area)" if kw.get("harmonized") else ""))
                continue
            names = kw["country"].split(",")
            for r in rows:
                v = r.get("value")
                try:
                    vf = float(v)
                except (TypeError, ValueError):
                    continue
                if C.num(vf) is None:
                    continue
                key = C._imf_key(r.get("country"), r.get("country_code"), names)
                if key:
                    out.setdefault(key, []).append([str(r.get("date"))[:10], round(vf * 100, 3)])
        for k in out:
            out[k].sort()
        if not out:
            raise C.CompositeError("IMF returned no consumer-price data.")
        return out
    return C.cached_disk("imf_cpi_" + hashlib.sha1(",".join(keys).encode()).hexdigest()[:10] + "_" + start[:4], 12 * 3600, run)


IMF_ISO3 = {"united_states": "USA", "euro_area": "G163", "germany": "DEU", "france": "FRA", "italy": "ITA", "spain": "ESP", "united_kingdom": "GBR", "japan": "JPN", "china": "CHN",
            "canada": "CAN", "india": "IND", "brazil": "BRA", "south_korea": "KOR", "australia": "AUS", "mexico": "MEX", "switzerland": "CHE", "sweden": "SWE"}


def _imf_key(name, code, asked):
    for k in asked:
        if IMF_ISO3.get(k) == code or (name and C._oecd_key(name.split(",")[0]) == k):
            return k
    if len(asked) == 1:
        return asked[0]
    return None


# Asked of the OECD beyond countries and dates: unemployment seasonally adjusted, the rate statistical offices headline
OECD_OPTIONS = {"economy/unemployment": {"seasonal_adjustment": "true"}}


def _oecd_all(path, start):
    """One OECD request for every country (kept 12 hours on disk): {oecd country name: [[date, value], ...]}, plus
    "_retrieved": the day the request was answered (the vintage of these figures)."""
    options = OECD_OPTIONS.get(path, {})

    def run():
        rows = C.api(C.V5, path, provider="oecd", country="all", start_date=start, end_date=dt.date.today().isoformat(), **options)
        out = {}
        for r in rows or []:
            try:
                vf = float(r.get("value"))
            except (TypeError, ValueError):
                continue
            if C.num(vf) is not None:
                out.setdefault(str(r.get("country")).replace("’", "'"), []).append([str(r.get("date"))[:10], vf])
        for k in out:
            out[k].sort()
        if not out:
            raise C.CompositeError("OECD returned no data.")
        out["_retrieved"] = dt.date.today().isoformat()
        return out
    return C.cached_disk("oecd_" + path.replace("/", "_") + ("_sa" if options else "") + "_" + start[:4], 12 * 3600, run)


def _oecd_name(series, key):
    """The OECD country name a Terminal country key matches in an _oecd_all answer, or None."""
    by = {C._oecd_key(n): n for n in series if not n.startswith("_")}
    return by.get(C.OECD_ALIAS.get(key, key)) or by.get(key)


def _oecd_for(series, key):
    return series.get(_oecd_name(series, key)) or []


# what /economy/unemployment (provider oecd) asks for with OECD_OPTIONS: the OECD's monthly unemployment-rate dataflow
UNEMP_SERIES = "OECD DF_IALFS_UNE_M: {}, monthly, seasonally adjusted, all persons 15+"

# period column -> (indicator, days after the end of its period from which the figure is old). A quarter's growth is out within
# about ten weeks and the next quarter's two to five months after it; the slowest offices publish a month's prices or jobs within
# seven weeks. The yields' age is judged by Global Yields.
INDICATORS = {"gdp_q": ("real GDP", 165), "cpi_m": ("national consumer prices", 75),
              "hicp_m": ("harmonised consumer prices", 75), "unemp_m": ("unemployment", 75), "policy_d": ("policy rate", 45)}


def _period_end(period):
    """The last day of a period written 2026 Q3, 2026-10 or 2026-10-29."""
    if "Q" in period:
        year, month = int(period[:4]), 3 * int(period[-1])
    elif len(period) == 7:
        year, month = int(period[:4]), int(period[5:])
    else:
        return dt.date.fromisoformat(period[:10])
    return dt.date(year + month // 12, month % 12 + 1, 1) - dt.timedelta(days=1)


def _old_figures(rows):
    """One note per indicator naming the countries whose latest figure is old: the answer is dated by its newest figure, which
    is a yield or a policy rate and says nothing about growth, prices or jobs."""
    today, notes = C._today(), []
    for field, (what, days) in INDICATORS.items():
        old = [f"{r['country']} {r[field]}" for r in rows if r.get(field) and (today - _period_end(r[field])).days > days]
        if old:
            notes.append(f"Older {what}: {', '.join(old)}")
    return notes


def _newest_figures(rows):
    """The newest period of each indicator, for the line under the table."""
    parts = [f"{what} {max(r[field] for r in rows if r.get(field))}" for field, what in
             [(f, w) for f, (w, _) in INDICATORS.items()] + [("rates_as_of", "yields")] if any(r.get(field) for r in rows)]
    return f"Newest figures: {', '.join(parts)}; each row has its own periods. " if parts else ""


def _eurostat_figure(file, country, other):
    """(period, percent, flag) of a country in a Eurostat file, unless the other source already has a later period."""
    hit = file.get("rows", {}).get(country)
    return hit if hit and hit[0] >= (other or "") else None


def _own_yield(country):
    """The 10-year yield of one country, as global_yields has it, without asking for the other forty."""
    found = C.yield_curve_table(country=country, compare="")
    ten = min((r for r in found["results"] if abs(r["maturity_years"] - 10) <= 1), key=lambda r: abs(r["maturity_years"] - 10), default=None)
    return {"results": [{"key": country, "y10": ten["yield"], "as_of": ten["as_of"], "source": ten["source"]}] if ten else [], "sources": found["sources"]}


def country_monitor(country=None, **_):
    """Latest actuals by country: real GDP growth, inflation, unemployment, policy rate, 3-month and 10-year rates. Growth and
    unemployment come from Eurostat for its countries, else from the OECD. National and harmonised inflation are two columns:
    the baskets differ, and the euro area only has the second. country: this one alone, without its 3-month rate, much sooner."""
    if country and country not in MONITOR:
        raise C.CompositeError(f"No country figures for '{country}'. Available: {', '.join(MONITOR)}", kind="input")
    shown = [country] if country else MONITOR

    def run():
        start = f"{dt.date.today().year - 2}-01-01"
        with C.cf.ThreadPoolExecutor(max_workers=len(eurostat.DATASETS) + 3) as ex:      # each source beside the others: a slow one takes none of their time
            asked = {kind: ex.submit(C._safe, C._eurostat_latest, kind, missing=f"Eurostat {what}") for kind, (_, what, *_) in eurostat.DATASETS.items()}
            beside = [ex.submit(C._safe, C._imf_cpi, MONITOR, start, missing="IMF consumer prices"), ex.submit(C._safe, C._policy_series, *([[C.COUNTRIES[country][3]]] if country else []), missing="policy rates (BIS)"),
                      ex.submit(C._safe, _own_yield, country, missing="10-year rate") if country else ex.submit(C._safe, C.global_yields, missing="3-month and 10-year rates")]
            gdp, une = (C._safe(C._oecd_all, p, start, missing=label) or {}
                        for p, label in (("economy/gdp/real", "OECD real GDP"), ("economy/unemployment", "OECD unemployment")))
            cpi, pol, yields = (job.result() or {} for job in beside)
        gy = {r["key"]: r for r in yields.get("results", [])}
        eu, eu_used = {kind: job.result() or {} for kind, job in asked.items()}, set()
        rows, late, banks, dates = [], [], [], []                    # dates: every data point shown, for the answer's as_of
        for k in shown:
            label, _, _, iso = C.COUNTRIES.get(k, (k.replace("_", " ").title(), None, None, None))
            row = {"country": MONITOR_LABELS.get(k, label), "key": k}
            g, own, quarter = C._oecd_for(gdp, k), None, None
            if g:
                quarter = C._quarter(g[-1][0])
                prior = str(int(quarter[:4]) - 1) + quarter[4:]
                base = next((C.num(v) for d, v in reversed(g[:-1]) if C._quarter(d) == prior), None)
                latest = C.num(g[-1][1])
                own = latest / base - 1 if base and latest is not None else None
                row["gdp_yoy"] = None
            good = own is not None and in_band("gdp_yoy_pct", own)
            e = _eurostat_figure(eu["gdp"], k, quarter if good else None)
            if e and good and not in_band("gdp_yoy_pct", e[1] / 100):
                C.note_fallback(f"OECD real GDP for {row['country']}", "Eurostat's figure is not plausible")
                e = None
            growth = C.banded("gdp_yoy_pct", e[1] / 100 if e else own, row["country"])      # one of the two is shown, so one is judged
            if g and not e and own is None:
                C.note_blank(f"GDP growth for {row['country']} left blank: the OECD has no usable level for {quarter} or {prior}")
            if growth is not None:
                row["gdp_yoy"], row["gdp_q"] = growth, e[0] if e else quarter
                row["gdp_series"] = eurostat.series("gdp", k, e[2]) if e else f"OECD DF_QNA: {_oecd_name(gdp, k)}, from chain-linked volumes, seasonally adjusted"
                eu_used.update(["gdp"] if e else [])
            if row.get("gdp_q"):
                dates.append(f"{row['gdp_q'][:4]}-{3 * int(row['gdp_q'][-1]) - 2:02d}-01")
            c = cpi.get(k) or []
            if c:                                         # the IMF has the harmonised index alone for the euro area
                field = "hicp" if k == "euro_area" else "cpi"
                row[field + "_yoy"], row[field + "_m"] = c[-1][1] / 100, c[-1][0][:7]
                if field == "hicp":
                    row["hicp_series"] = "IMF consumer prices: Euro area, harmonised index, annual rate of change"
                dates.append(c[-1][0])
            e = _eurostat_figure(eu["hicp"], k, row.get("hicp_m"))
            if e:
                row["hicp_yoy"], row["hicp_m"], row["hicp_series"] = e[1] / 100, e[0], eurostat.series("hicp", k, e[2])
                eu_used.add("hicp")
                dates.append(e[0])
            u = C._oecd_for(une, k)
            if u:                                         # a fraction (the provider divides the OECD's percent by 100)
                row["unemp"], row["unemp_m"] = u[-1][1], u[-1][0][:7]
                row["unemp_series"] = UNEMP_SERIES.format(_oecd_name(une, k))
                row["unemp_vintage"] = str(une.get("_retrieved") or "")[:10] or None     # older disk copies: not recorded
            e = _eurostat_figure(eu["unemp"], k, row.get("unemp_m"))
            if e:
                row["unemp"], row["unemp_m"], row["unemp_series"] = e[1] / 100, e[0], eurostat.series("unemp", k, e[2])
                row["unemp_vintage"] = eu["unemp"]["updated"]
                eu_used.add("unemp")
            if row.get("unemp_m"):
                dates.append(row["unemp_m"])
            ser = pol.get(iso) if iso else None
            if ser:
                row["policy"], row["policy_d"] = ser[-1][1], str(ser[-1][0])[:10]      # the rate and its date
                banks.append(iso)
                dates.append(ser[-1][0])
            y = gy.get(k)
            if y:
                row["m3"], row["y10"], row["rates_as_of"] = y.get("m3"), y.get("y10"), y.get("as_of")
                # what Global Yields says of the row: "older data", or whose 3-month rate it is
                row["rates_src"] = str(y.get("freq") or "") + (f" ({y['note']})" if y.get("note") else "")
                row["rates_basis"] = y.get("source")      # who publishes the yields, and what kind they are
                dates.append(y.get("as_of"))
                if "older data" in str(y.get("note")):
                    late.append(f"{row['country']} {y.get('as_of')}")
                if "older 3M data" in str(y.get("note")):
                    late.append(f"{row['country']} 3M {y.get('_m3_month')}")
                # a sovereign slope needs a bill yield, not an interbank rate
                if y.get("_m3_kind") != "interbank" and row["m3"] is not None and row["y10"] is not None:
                    row["slope"] = round((row["y10"] - row["m3"]) * 100)
            rows.append(row)
        newest = C.newest_date(str(d) for d in dates if d)
        unused = [C.BIS_SOURCE, C.FED_SOURCE, C.ECB_SOURCE] + [s for kind, s in eurostat.SOURCES.items() if kind not in eu_used]
        others = [s for s in C.static_sources("country_monitor") if s not in unused and not (country and s in C.static_sources("global_yields"))] + (yields.get("sources") or [] if country else [])
        notes = (["Older 3-month and 10-year rates: " + ", ".join(late)] if late else []) + _old_figures(rows)
        return {"results": rows, "sources": others + C.policy_sources(pol.get("__meta__"), banks),
                "convention": _newest_figures(rows) + "Unemployment is seasonally adjusted.",
                **({"notes": notes} if notes else {}), **({"fallback": yields["fallback"]} if yields.get("fallback") else {}),
                **({"as_of": newest} if newest else {"as_of_na": "No country figure answered just now."})}
    return C.cached(("country_monitor", country) if country else ("country_monitor",), 1800, run)


IMF_CPI_SOURCE = C.src("IMF", "Consumer prices, year over year (euro area: HICP)", "https://data.imf.org/")


def cpi_history(country="united_states", start="2015", **kw):
    """Consumer-price inflation (year over year) for the countries you pick (IMF; the euro area is the harmonised index)."""
    keys = [k for k in C._split(country) if k][:8] or ["united_states"]
    start_iso = C.range_start(kw.get("range"), start)
    data = C._imf_cpi(keys, f"{max(start_iso[:4], '1990')}-01-01")
    traces, missing = [], []
    for i, k in enumerate(keys):
        pts = [p for p in data.get(k) or [] if p[0] >= start_iso]
        name = MONITOR_LABELS.get(k) or (C.COUNTRIES[k][0] if k in C.COUNTRIES else k.replace("_", " ").title())
        if not pts:
            missing.append(name)
            continue
        traces.append({"type": "scatter", "mode": "lines", "name": f"{name}  {pts[-1][1]:.1f}% ({pts[-1][0][:7]})", "x": [p[0] for p in pts], "y": [p[1] for p in pts],
                       "line": {"width": 2, "color": C.PALETTE[len(traces) % len(C.PALETTE)]}, "hovertemplate": "%{y:.1f}%<extra>" + name + "</extra>"})
    if not traces:
        raise C.CompositeError("IMF has no consumer-price series for: " + ", ".join(missing))
    lay = C._layout(len(traces) > 1)
    lay["yaxis"]["ticksuffix"] = "%"
    if missing:
        lay["annotations"] = [C._note("No data: " + ", ".join(missing))]
    return {"data": traces, "layout": lay, "sources": [IMF_CPI_SOURCE], "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": kw.get("range")}}
