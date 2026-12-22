"""Crop stocks against use around the world (USDA) and world food prices (FAO), both from public files without a key.

/x/crop_stocks_use   ending stocks in percent of a year's use, by marketing year: the main exporters, the world, the world without China
/x/crop_balances     the balance behind it for the newest marketing year: production, use, exports, stocks
/x/food_price_index  the FAO Food Price Index and its five groups, 2014-2016 = 100, or their change over a year

What counts as use depends on who is counted. A country uses what it consumes and what it ships abroad. For the world, exports
are another country's imports and already inside consumption, so use is consumption alone: adding exports would count them twice.
USDA's file has no world rows. Its published world totals are the sum over the countries; for grains it adds to consumption what the
marketing years of exporters and importers leave between them, world exports minus world imports (checked against the December 2026
circulars: corn 2025/26 1,306.109 + 15.628 = 1,321.737 million tonnes; soybeans are the plain sum)."""

from __future__ import annotations

import csv
import datetime as dt
import io
import zipfile
import zlib
from typing import NamedTuple

import composite as C

FILES = "https://apps.fas.usda.gov/psdonline/downloads/{}_csv.zip"
TTL = 6 * 3600                      # USDA replaces the files once a month, FAO its own as well
ATTRIBUTES = {"Production": "production", "Domestic Consumption": "consumption", "Imports": "imports", "Exports": "exports", "Ending Stocks": "stocks"}
FIGURES = tuple(ATTRIBUTES.values())
SHOWN = tuple(k for k in FIGURES if k != "imports")
YEARS = 5


class Crop(NamedTuple):
    label: str
    file: str
    code: str
    exporters: tuple    # USDA's main exporters
    trade_gap: bool     # world consumption is published with world exports minus world imports added
    since: int          # first marketing year whose countries add up to the world: none shown before it
    notes: tuple


GAP = "World consumption is USDA's published total: the countries' own plus world exports minus world imports, which differ because marketing years do not start together."
CROPS = {
    "corn": Crop("Corn", "psd_grains_pulses", "0440000", ("United States", "Brazil", "Argentina", "Ukraine"), True, 1960, (GAP,)),
    "soybeans": Crop("Soybeans", "psd_oilseeds", "2222000", ("United States", "Brazil", "Argentina", "Paraguay"), False, 1977, (
        "Brazil and Argentina are on the October to September year USDA puts them on, not their own harvest years: their stocks are counted in the middle of the season, "
        "months before the next harvest, and are far above what is left when it comes in.",
        "The world starts in 1977/78, the first year USDA's file has both of them; it gives no stocks for China before 1996/97.")),
    "wheat": Crop("Wheat", "psd_grains_pulses", "0410000", ("United States", "Argentina", "European Union", "Russia", "Ukraine", "Canada", "Australia"), True, 1960, (
        GAP, "The European Union starts in 1999/00 and is without the United Kingdom from 2016/17.")),
}
KEYS = {"World": "world", "World without China": "ex_china", "China": "china", "United States": "us", "Brazil": "brazil", "Argentina": "argentina",
        "Paraguay": "paraguay", "Ukraine": "ukraine", "European Union": "eu", "Russia": "russia", "Canada": "canada", "Australia": "australia"}
COUNTRIES = frozenset(KEYS) - {"World", "World without China"}

FAO_URL = "https://www.fao.org/media/docs/worldfoodsituationlibraries/wfs-library/food_price_indices_data.csv?download=true"
FAO_COLUMNS = {"Food Price Index": "food", "Cereals": "cereals", "Oils": "oils", "Meat": "meat", "Dairy": "dairy", "Sugar": "sugar"}
FAO_NAMES = {"food": "All food", "cereals": "Cereals", "oils": "Vegetable oils", "meat": "Meat", "dairy": "Dairy", "sugar": "Sugar"}
FAO_VIEWS = {"level": "Index", "yoy": "Change over a year"}
FAO_SOURCE = C.src("FAO", "Food Price Index and its five commodity groups, monthly, nominal, 2014-2016 = 100", "https://www.fao.org/worldfoodsituation/foodpricesindex/en/")


def _crop(crop):
    key = str(crop or "").strip().lower()
    if key not in CROPS:
        raise C.CompositeError("Choose corn, soybeans or wheat.", kind="input")
    return key


def static_sources(name, params=None):
    if name == "food_price_index":
        return [FAO_SOURCE]
    crop = CROPS.get(str((params or {}).get("crop") or "").strip().lower(), CROPS["corn"])
    return [C.src("USDA Foreign Agricultural Service", f"Production, Supply and Distribution: {crop.label.lower()}, every country ({crop.file}.csv)",
                  "https://apps.fas.usda.gov/psdonline/app/index.html#/app/downloads")]


# ---------------------------------------------------------------- USDA
def read_balance(body, crop):
    """{"report": "YYYY-MM", "years": {marketing year: {country or "World": {production, consumption, imports, exports, stocks}}}} in thousand
    tonnes, from the zipped file of the crop's group. The world is the sum of every country."""
    years, report = {}, ""
    try:
        with zipfile.ZipFile(io.BytesIO(body)) as z, z.open(z.namelist()[0]) as raw:
            lines = io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")
            head = next(csv.reader([next(lines)]))
            # 600,000 rows or more, of which one crop is a few percent: only its lines are taken apart
            for r in csv.DictReader((line for line in lines if crop.code in line), fieldnames=head):
                what = ATTRIBUTES.get(r["Attribute_Description"])
                if r["Commodity_Code"] != crop.code or not what:
                    continue
                if r["Unit_Description"] != "(1000 MT)":
                    raise ValueError("another unit")
                value, year = float(r["Value"]), years.setdefault(r["Market_Year"], {})
                report = max(report, f"{int(r['Calendar_Year']):04d}-{int(r['Month']):02d}")
                for name in ("World", r["Country_Name"]) if r["Country_Name"] in COUNTRIES else ("World",):
                    cell = year.setdefault(name, dict.fromkeys(FIGURES))
                    cell[what] = (cell[what] or 0.0) + value
        newest = years[max(years)]
        if any(newest.get(name, {}).get(k) is None for name in ("World", "China", *crop.exporters) for k in FIGURES):
            raise ValueError("a main country is missing")
    except (zipfile.BadZipFile, zlib.error, EOFError, StopIteration, IndexError, KeyError, TypeError, ValueError, csv.Error) as e:
        raise C.CompositeError(f"USDA's file for {crop.label.lower()} is not in its usual form.", kind="upstream") from e
    return {"report": report, "years": years}


def balance(key):
    crop = CROPS[key]
    return C.cached_disk("psd_balance_" + key, TTL, lambda: read_balance(C.fetch(FILES.format(crop.file), timeout=40), crop))


def region(years, year, name, crop):
    """One region's balance with its use in a marketing year, or None when a figure is missing."""
    rows = years.get(year) or {}
    out = dict(rows.get("World" if name.startswith("World") else name) or {})
    if not out or None in out.values():
        return None
    if name.startswith("World"):
        if int(year) < crop.since:
            return None
        if crop.trade_gap:
            out["consumption"] += out["exports"] - out["imports"]
    if name == "World without China":
        china = rows.get("China") or {}
        if not china or None in china.values():
            return None
        out = {k: out[k] - china[k] for k in FIGURES}
    out["use"] = out["consumption"] + (0 if name.startswith("World") else out["exports"])
    return out


def ratio(years, year, name, crop):
    """Ending stocks in percent of the year's use. Stocks of exactly zero are not an estimate (China's soybeans before 1996/97): blank."""
    b = region(years, year, name, crop)
    return b["stocks"] / b["use"] * 100 if b and b["use"] > 0 and b["stocks"] > 0 else None


def marketing(year):
    return f"{year}/{(int(year) + 1) % 100:02d}"


def _notes(data, crop):
    return [_estimates(data), *crop.notes, CHINA_NOTE]


def _names(crop):
    return ("World", "World without China", *crop.exporters, "China")


USE = ("Stocks to use = stocks at the end of the marketing year / the year's use. A country's use is its consumption plus its exports; the world's is consumption alone, because one "
       "country's exports are another's imports. The marketing years are those USDA counts each country in (U.S. corn and soybeans from September, wheat from June), so the world adds up "
       "years that do not start together")
CHINA_NOTE = ("Without China: China holds a large share of the world's stocks and exports almost none, so its stocks and consumption are taken out. What the others ship to China is not in their consumption, "
              "so the ratio is on the high side for soybeans, of which China buys most.")
LINES = (*C.PALETTE, C.INK["text"], C.INK["muted"])           # wheat has ten


def _month(ym):
    return f"{dt.date.fromisoformat(ym + '-01'):%B %Y}"


def _estimates(data):
    newest = max(data["years"])
    return (f"{marketing(newest)} is USDA's projection and {marketing(str(int(newest) - 1))} its latest estimate, from the report of {_month(data['report'])}. "
            "Both are revised every month.")


def crop_stocks_use(crop="corn", range="20Y", **_):
    key, rng = _crop(crop), str(range or "").upper()
    crop = CROPS[key]
    if rng not in C.ANNUAL_RANGES:
        raise C.CompositeError(f"Choose a range of {', '.join(C.ANNUAL_RANGES)}.", kind="input")
    data = balance(key)
    newest = max(data["years"])
    years = [y for y in sorted(data["years"]) if rng == "MAX" or int(y) > int(newest) - C.RANGE_YEARS[rng]]
    x, traces, table = [marketing(y) for y in years], [], {}
    for i, name in enumerate(_names(crop)):
        values = [ratio(data["years"], y, name, crop) for y in years]
        values = table[KEYS[name]] = [None if v is None else round(v, 1) for v in values]
        line = {"color": LINES[i], "width": 3 if name == "World without China" else 2}
        trace = {"type": "scatter", "mode": "lines", "name": name if values[-1] is None else f"{name}  {values[-1]:.1f}%", "x": x, "y": values, "connectgaps": False,
                 "line": dict(line, dash="dot") if name == "World" else line, "hovertemplate": f"%{{y:.1f}}%<extra>{name}</extra>"}
        # China's own ratio is several times the others' and would flatten them: one click away in the legend
        traces.append(dict(trace, visible="legendonly") if name == "China" else trace)
    layout = C._layout(True)
    layout["xaxis"].update(type="category", nticks=12)
    layout["yaxis"].update(ticksuffix="%", rangemode="tozero", title={"text": "Ending stocks, % of use"})
    layout["annotations"] = [C._note(f"{marketing(newest)} is a projection, {_month(data['report'])} report")]
    return {"data": traces, "layout": layout, "results": [{"marketing_year": y, **{k: v[i] for k, v in table.items()}} for i, y in reversed(list(enumerate(x)))],
            "as_of": data["report"], "sources": static_sources("crop_stocks_use", {"crop": key}), "notes": _notes(data, crop), "convention": USE + ".",
            "units": dict.fromkeys(table, "pct"), "controls": {"freq": "annual", "ranges": C.ANNUAL_RANGES, "range": rng}}


def crop_balances(crop="corn", **_):
    """One row per region for the newest marketing year."""
    key = _crop(crop)
    crop, data = CROPS[key], balance(key)
    years, newest = data["years"], max(data["years"])
    before = [str(int(newest) - i) for i in (1, 2, 3, 4, 5)]
    world = years[newest]["World"]["stocks"]
    rows = []
    for name in _names(crop):
        b, now = region(years, newest, name, crop), ratio(years, newest, name, crop)
        past = [ratio(years, y, name, crop) for y in before]
        avg = None if None in past else sum(past) / YEARS
        show = lambda v, places=1: None if v is None else round(v, places) + 0.0  # noqa: E731
        rows.append({"region": name, "marketing_year": marketing(newest), **{k: show(b[k] / 1000) for k in SHOWN}, "stocks_to_use": show(now),
                     "last_year": show(past[0]), "chg": show(now - past[0]) if None not in (now, past[0]) else None, "avg_5y": show(avg),
                     "vs_avg": show(now - avg) if None not in (now, avg) else None, "stocks_share": show(b["stocks"] / world * 100)})
    return {"results": rows, "as_of": data["report"], "sources": static_sources("crop_balances", {"crop": key}), "notes": _notes(data, crop),
            "convention": f"{crop.label}, marketing year {marketing(newest)}, million tonnes. {USE}. 5Y average: the five marketing years before"}


# ---------------------------------------------------------------- FAO
def read_fao(text):
    """[[YYYY-MM, {food, cereals, oils, meat, dairy, sugar}], ...], oldest first."""
    try:
        lines = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        at = next(i for i, r in enumerate(lines) if r and r[0].strip() == "Date")
        if not any("2014-2016=100" in "".join(r).replace(" ", "") for r in lines[:at]):
            raise ValueError("another base period")
        cols = {key: [c.strip() for c in lines[at]].index(name) for name, key in FAO_COLUMNS.items()}
        out = {}
        for r in lines[at + 1:]:
            if r and r[0].strip():
                month = dt.datetime.strptime(r[0].strip(), "%Y-%m").strftime("%Y-%m")
                out[month] = {k: C.num(r[i]) for k, i in cols.items()}
        if not out or out[max(out)]["food"] is None:
            raise ValueError("no figures")
    except (StopIteration, IndexError, ValueError, csv.Error) as e:
        raise C.CompositeError("The FAO's food price file is not in its usual form.", kind="upstream") from e
    return [[m, out[m]] for m in sorted(out)]


def _before(month, n):
    y, m = divmod(int(month[:4]) * 12 + int(month[5:]) - 1 - n, 12)
    return f"{y:04d}-{m + 1:02d}"


def _change(rows, month, key, n):
    """Percent change over n months, None when either month is missing."""
    now, then = rows.get(month, {}).get(key), rows.get(_before(month, n), {}).get(key)
    return None if now is None or not then else round((now / then - 1) * 100, 1) + 0.0


def food_price_index(view="level", range="10Y", **_):
    view, rng = str(view or "").strip().lower(), str(range or "").upper()
    if view not in FAO_VIEWS:
        raise C.CompositeError("Choose the index or its change over a year (level or yoy).", kind="input")
    if rng not in C.MONTHLY_RANGES:
        raise C.CompositeError(f"Choose a range of {', '.join(C.MONTHLY_RANGES)}.", kind="input")
    data = C.cached_disk("fao_food_prices", TTL, lambda: read_fao(C.fetch(FAO_URL, parse="text", timeout=25)))
    rows, last = dict(data), data[-1][0]
    first = data[0][0] if rng == "MAX" else _before(last, 12 * C.RANGE_YEARS[rng])
    months, m = [], last
    while m >= max(first, data[0][0]):                       # every month: one the file lacks is a gap
        months.append(m)
        m = _before(m, 1)
    months.reverse()
    traces = []
    for i, (key, name) in enumerate(FAO_NAMES.items()):
        y = [rows.get(m, {}).get(key) if view == "level" else _change(rows, m, key, 12) for m in months]
        end = "" if y[-1] is None else f"  {y[-1]:.1f}" if view == "level" else f"  {y[-1]:+.1f}%"
        traces.append({"type": "scatter", "mode": "lines", "name": name + end, "x": [m + "-01" for m in months], "y": y, "connectgaps": False,
                       "line": {"color": C.INK["text"], "width": 3} if key == "food" else {"color": C.PALETTE[i - 1], "width": 1.5},
                       "hovertemplate": ("%{y:.1f}" if view == "level" else "%{y:+.1f}%") + f"<extra>{name}</extra>"})
    now, peak = rows[last]["food"], max((m for m in rows if rows[m]["food"] is not None), key=lambda m: rows[m]["food"])
    mom, yoy = _change(rows, last, "food", 1), _change(rows, last, "food", 12)
    said = lambda v: "n/a" if v is None else f"{v:+.1f}%".replace("-", "\u2212")  # noqa: E731
    top = "its highest on record" if peak == last else f"{said((now / rows[peak]['food'] - 1) * 100)} from its peak ({rows[peak]['food']:.1f}, {_month(peak)})"
    layout = C._layout(True)
    layout["xaxis"].update(type="date", hoverformat="%b %Y")
    layout["yaxis"].update(title={"text": "2014-2016 = 100" if view == "level" else "Change over a year"}, ticksuffix="" if view == "level" else "%")
    layout["annotations"] = [C._note(f"{_month(last)}: {now:.1f}, {said(mom)} on the month, {said(yoy)} on the year, {top}")]
    table = [{"month": m, **rows.get(m, dict.fromkeys(FAO_NAMES)), "food_mom": _change(rows, m, "food", 1), "food_yoy": _change(rows, m, "food", 12)} for m in reversed(months)]
    end_day = dt.date.fromisoformat(_before(last, -1) + "-01") - dt.timedelta(days=1)
    return {"data": traces, "layout": layout, "summary": table[0], "results": table, "as_of": end_day.isoformat(), "sources": [FAO_SOURCE],
            "notes": ["The latest months are often revised with the next release, usually on the first Friday of the month."],
            "units": {**dict.fromkeys(FAO_NAMES, "index"), "food_mom": "pct", "food_yoy": "pct"},
            "convention": "International prices of food commodities in U.S. dollars, 2014-2016 = 100, not adjusted for inflation. All food is the average of the five groups weighted by "
                          "their export shares of 2014-2016. These are wholesale export prices, not what shoppers pay",
            "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": rng}}
