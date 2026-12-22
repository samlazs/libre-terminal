"""Offline checks of the New York Fed core trend inflation view against months copied from the published file."""

import itertools
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as c
import xwidgets
from composite.macro import mct
from dashboards import layouts

# The file's own four heading rows and published months: low, estimate, high, gap, headline, core, 3 sectors, 6 parts
HEAD = """\ufeffSection/Chart Name,,MCT Common to all,,,,Trend Inflation,,Sector Aggs,,,Sector Specifc,,,,,
Top-Level-Route,,MCT,MCT,MCT,MCT,trend-inflation,trend-inflation,decompositions#sector-aggregates,decompositions#sector-aggregates,decompositions#sector-aggregates,decompositions#sector-specific,decompositions#sector-specific,decompositions#sector-specific,decompositions#sector-specific,decompositions#sector-specific,decompositions#sector-specific
Radio Button Routes,,,,,,,,,,,all: goods,all: goods,all: services-ex-housing,all: services-ex-housing,all: housing,all: housing
column name,Date,MCT,MCT,MCT,MCT,Headline PCE inflation (YoY),Core PCE inflation (YoY),Goods,Services ex. housing,Housing,Goods: Common,Goods: Sector-specific,Services ex. housing: Common,Services ex. housing: Sector-specific,Housing: Common,Housing: Sector-specific
"""
NOV74 = ",1974-11-01,9.33,9.73,10.1,7.9,11.5,9.88,3.96,3.39,0.55,3.92,0.03,3.19,0.19,0.2,0.35\n"
JUN22 = ",2022-06-01,5.33,5.65,5.99,3.83,7.22,5.3,1.27,1.62,0.92,1.25,0,1.21,0.4,0.44,0.48\n"
OCT25 = ",2025-10-01,2.18,2.48,2.79,0.66,2.66,2.7,0.41,0.46,-0.22,0.17,0.23,0.19,0.27,0.08,-0.3\n"
SEP26 = ",2026-09-01,2.83,3.15,3.5,1.32,3.67,3.14,0.67,0.61,0.04,0.36,0.28,0.39,0.21,0.16,-0.13\n"
OCT26 = ",2026-10-01,2.96,3.34,3.73,1.51,3.84,3.26,0.75,0.68,0.07,0.44,0.28,0.47,0.19,0.2,-0.13\n"
REAL = {row[1:11]: row for row in (NOV74, JUN22, OCT25, SEP26, OCT26)}


def flat(day):
    """A month at the published 2017-2019 average, 1.83, so with no gap and no contributions."""
    return f",{day},1.5,1.83,2.1,0,2,1.8,0,0,0,0,0,0,0,0,0\n"


def months(first, last="2026-10"):
    return [f"{y}-{m:02d}-01" for y in range(1974, 2027) for m in range(1, 13) if first <= f"{y}-{m:02d}" <= last]


# every month from November 1974, the published ones as they are and flat ones between them
ROWS = {day: REAL.get(day) or flat(day) for day in months("1974-11")}
FULL = HEAD + "".join(ROWS.values())


def at(chart, name, day):
    """A series' value in one month."""
    trace = next(t for t in chart["data"] if t["name"] == name)
    return trace["y"][trace["x"].index(day)]


def swap(text, order):
    """The same file with its four MCT columns (low, estimate, high, gap = 0 1 2 3) listed in another order."""
    head, body = text[:len(HEAD)], text[len(HEAD):].splitlines()
    out = []
    for line in body:
        cells = line.split(",")
        cells[2:6] = [cells[2 + i] for i in order]
        out.append(",".join(cells) + "\n")
    return head + "".join(out)


def ask(text, params=None):
    """One answer from this file, with an empty cache; also how many files the disk cache then holds."""
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=text):
        out = c.dispatch("mct_inflation", params or {})
        return out, len(list(c.CACHE_DIR.glob("*.json")))


def upstream(text, what):
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=text):
        try:
            c.dispatch("mct_inflation", {})
        except c.CompositeError as exc:
            check(exc.kind == "upstream" and not list(c.CACHE_DIR.glob("*.json")), f"{what}: upstream error, nothing saved")
            return
    check(False, f"{what}: must be refused")


# ---- one path-scoped policy
check(c.provider_of(mct.URL) == "nyfed_mct", "the core trend file has its own HTTP policy")
check(c.provider_of("https://www.newyorkfed.org/medialibrary/interactives/sce/data.xlsx") == "default"
      and c.provider_of("https://markets.newyorkfed.org/api/pd/get/X.json") == "nyfed_pd", "other New York Fed files keep theirs")

# ---- trend: the four columns named MCT are low, estimate, high and gap
trend, saved = ask(FULL)
check_as_of("mct_inflation", trend, "2026-10-01")
check(trend["status"] == "ok" and saved == 1 and not trend.get("notes"), "a complete file is saved")
check(trend["summary"] == {"mct": 3.34, "lower": 2.96, "upper": 3.73, "headline": 3.84, "core": 3.26, "gap": 1.51,
                           "chg_1m": 0.19, "chg_12m": 0.86}, "October 2026: 3.34 - 3.15 = 0.19 and 3.34 - 2.48 = 0.86 pp")
by_name = {t["name"]: t for t in trend["data"]}
check([t["name"] for t in trend["data"]] == ["68% band, high", "68% band", "Headline PCE, 12-month", "Core PCE, 12-month", "MCT"],
      "band behind the lines")
check((by_name["68% band"]["y"][-1], by_name["MCT"]["y"][-1], by_name["68% band, high"]["y"][-1]) == (2.96, 3.34, 3.73)
      and by_name["68% band"]["fill"] == "tonexty" and trend["data"][1]["name"] == "68% band", "the band is filled from low to high")
check((by_name["Headline PCE, 12-month"]["y"][-1], by_name["Core PCE, 12-month"]["y"][-1]) == (3.84, 3.26), "12-month PCE inflation")
check(trend["controls"] == {"freq": "monthly", "ranges": c.MONTHLY_RANGES, "range": "10Y"}
      and by_name["MCT"]["x"][0] == "2016-10-01" and len(by_name["MCT"]["x"]) == 121, "ten years by default, both ends included")
check(trend["units"]["mct"] == "pct" and trend["units"]["gap"] == trend["units"]["contributions"] == "pp"
      and "annual rate (not a 12-month rate)" in trend["convention"] and "2017–2019" in trend["convention"], "units and basis are stated")
check(trend["sources"] == c.static_sources("mct_inflation") and trend["sources"][0]["name"] == "NY Fed", "attribution")
check("3.34%" in trend["layout"]["annotations"][0]["text"] and "2.96–3.73%" in trend["layout"]["annotations"][0]["text"], "latest figures")

# ---- contributions: signed stacks that add up to the published gap
for view, names in (("sectors", mct.SECTORS), ("common", mct.PARTS)):
    chart, _ = ask(FULL, {"view": view, "range": "MAX"})
    *bars, line = chart["data"]
    check([b["name"] for b in bars] == list(names) and all(b["type"] == "bar" for b in bars)
          and chart["layout"]["barmode"] == "relative", f"{view}: contributions stack above and below zero")
    check(line["name"] == "MCT minus 2017–2019 average" and line["x"][0] == "1974-11-01"
          and (line["y"][0], line["y"][-1]) == (7.9, 1.51), f"{view}: the gap is overlaid")
    for day, gap in (("1974-11-01", 7.9), ("2022-06-01", 3.83), ("2025-10-01", 0.66), ("2026-10-01", 1.51)):
        i = line["x"].index(day)
        check(line["y"][i] == gap and abs(sum(b["y"][i] for b in bars) - gap) <= 0.1, f"{view} add up on {day}")
sectors, _ = ask(FULL, {"view": "sectors", "range": "3y"})
check([b["y"][-1] for b in sectors["data"][:3]] == [0.75, 0.68, 0.07] and at(sectors, "Housing", "2025-10-01") == -0.22
      and sectors["data"][0]["x"] == months("2023-10"), "October 2026: 0.75 + 0.68 + 0.07 = 1.50 of 1.51")
common, _ = ask(FULL, {"view": "common", "range": "3Y"})
check([b["y"][-1] for b in common["data"][:6]] == [0.44, 0.28, 0.47, 0.19, 0.2, -0.13], "parts in the published order")
check([b["marker"]["color"] for b in common["data"][:6:2]] == [b["marker"]["color"] for b in sectors["data"][:3]]
      and common["data"][1]["marker"]["color"] == "rgba(57,135,229,0.5)", "a sector keeps its colour, its specific part is paler")

# ---- one download serves every view and range
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=FULL) as fetch, \
        patch.object(c, "cached_disk", wraps=c.cached_disk) as cache:
    for params in ({}, {"view": "sectors"}, {"view": "common", "range": "MAX"}):
        c.dispatch("mct_inflation", params)
    c._cache.clear()
    c.dispatch("mct_inflation", {"range": "20Y"})
    check(fetch.call_count == 1 and fetch.call_args.args[0] == mct.URL and cache.call_args.args[1] == 6 * 3600, "one file, six hours")

# ---- a newer row without an estimate does not date the answer; the change needs the exact month
prior, saved = ask(FULL.replace(OCT26, ",2026-10-01" + "," * 15 + "\n").replace(ROWS["2026-08-01"], "").replace(ROWS["2025-09-01"], ""))
check_as_of("mct_inflation", prior, "2026-09-01", "newest month still empty")
check(prior["status"] == "partial" and saved == 0, "an unfinished month is asked for again")
check(prior["summary"]["mct"] == 3.15 and prior["summary"]["chg_1m"] is None and prior["summary"]["chg_12m"] is None,
      "no change without the month it counts from")
check("The file has no estimate or band for 2 months from 2025-09: left blank." in prior["notes"] and at(prior, "MCT", "2026-08-01") is None
      and not any(t["connectgaps"] for t in prior["data"]), "months the file skips are blank and named, never drawn through")
holed, _ = ask(FULL.replace("3.83,7.22,5.3,", "3.83,7.22,,"))
check(holed["notes"] == ["The file has no 12-month PCE inflation for 2022-06: left blank."] and holed["status"] == "ok"
      and at(holed, "MCT", "2022-06-01") == 5.65, "a month without PCE inflation is named")
newest, saved = ask(FULL.replace("1.51,3.84,3.26,", "1.51,3.84,,"))
check(newest["status"] == "partial" and saved == 0, "the newest month without core PCE is asked for again")
bandless, saved = ask(FULL.replace("2.96,3.34,3.73", ",3.34,"))
check(bandless["status"] == "partial" and saved == 0 and bandless["summary"]["mct"] == 3.34
      and "band 2" not in bandless["layout"]["annotations"][0]["text"], "an estimate without its band is asked for again")

# ---- a breakdown that does not add up, or lacks a part, is blank for that month only
off, _ = ask(FULL.replace("3.84,3.26,0.75,", "3.84,3.26,0.95,"), {"view": "sectors"})
check([b["y"][-1] for b in off["data"][:3]] == [None] * 3 and at(off, "Goods", "2026-09-01") == 0.67 and off["data"][3]["y"][-1] == 1.51
      and off["status"] == "partial" and "2026-10" in off["notes"][0], "sectors 0.2 off the gap are not drawn")
off, _ = ask(FULL.replace("0.44,0.28,0.47", "0.64,0.28,0.47"), {"view": "common"})
check([b["y"][-1] for b in off["data"][:6]] == [None] * 6 and at(off, "Goods: Common", "2026-09-01") == 0.36, "nor are parts 0.24 off")
hole, saved = ask(FULL.replace("5.3,1.27,1.62,", "5.3,1.27,,"), {"view": "sectors"})
check(hole["status"] == "ok" and saved == 1 and "2022-06" in hole["notes"][0] and at(hole, "Goods", "2022-06-01") is None
      and hole["data"][0]["y"][-1] == 0.75, "an old gap is disclosed and the file is still saved")
check(not ask(FULL.replace("5.3,1.27,1.62,", "5.3,1.27,,"), {"view": "common"})[0].get("notes"), "the other breakdown is unaffected")

# ---- a gap measured from another average is not labelled 2017-2019
def higher(row, by=0.2):
    """The row with its gap and its goods contribution counted from an average this much lower."""
    cells = row.split(",")
    for i in (5, 8):
        cells[i] = f"{float(cells[i]) + by:.2f}"
    return ",".join(cells)


shifted = HEAD + "".join(map(higher, ROWS.values()))
for text, what in ((shifted, "another average"), (FULL.replace(ROWS["2018-05-01"], ""), "a month of 2017-2019 missing")):
    moved, saved = ask(text, {"view": "sectors"})
    check(moved["status"] == "partial" and saved == 0 and moved["summary"]["gap"] is None
          and all(v is None for t in moved["data"] for v in t["y"]) and moved["summary"]["mct"] == 3.34, f"{what}: no contributions")

# ---- unusable files
upstream("", "an empty file")
upstream("<html>unavailable</html>", "a web page")
upstream(HEAD, "headings only")
upstream(FULL.replace("Goods,Services ex. housing,Housing,", "Services ex. housing,Goods,Housing,"), "reordered sectors")
for order in itertools.permutations(range(4)):
    if order != (0, 1, 2, 3):
        upstream(swap(FULL, order), f"MCT columns in the order {order}")
upstream(FULL + OCT26, "a month listed twice")
upstream(FULL.replace("2026-10-01", "10/1/2026"), "another date format")
upstream(FULL.replace("2026-10-01", "2026-10-15"), "a date inside the month")
for far in ("2099-10-01", "9999-12-01"):
    upstream(FULL.replace("2026-10-01", far), f"a month in the future ({far})")
upstream(FULL.replace("0.2,-0.13\n", "0.2\n"), "a short row")

refused("mct_inflation", {"view": "supercore"}, "input")
refused("mct_inflation", {"range": "1Y"}, "input")

# ---- the card: appended after every existing one, so no saved card id changes
widget = xwidgets.widgets()["x_mct_inflation"]
check(widget["endpoint"] == "/x/mct_inflation" and widget["params"][0]["value"] == "trend", "widget and default view")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "macro-us" for t in d["tabs"] if t["name"] == "Inflation")
check([item["ep"] for item in tab["rows"][-1]] == ["x:mct_inflation"] and len(tab["rows"]) == 4, "a new last row")
done("test_mct")
