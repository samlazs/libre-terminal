"""Offline checks of the weekly oil scorecard (EIA Weekly Petroleum Status Report): file layout, same-week comparisons worked out
by hand, week 53, missing weeks, the API standing in, faults and wiring."""

import datetime as dt
import json
import time
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir
from _fixtures import fault, no_retry_delays, serve

import composite as c
import xlrd
import xwidgets
from composite.core import contract as K
from composite.macro import energy_desk as e
from dashboards import layouts

EPOCH = dt.date(1899, 12, 30)
FILE = r"^https://www\.eia\.gov/dnav/pet/hist_xls/%sw\.xls$"
# the Fridays of ISO week 50: thousand barrels then, and the change from the Friday before
WEEK50 = {"2021-12-17": (400000, 1000), "2022-12-16": (410000, 2000), "2023-12-15": (420000, 3000), "2024-12-13": (430000, 4000), "2025-12-12": (440000, 5000),
          "2026-12-11": (399000, -3000)}


def stocks(last="2026-12-11", drop=()):
    """{Friday: thousand barrels} since 2020, flat at 405,000 but for week 50 and the week before it."""
    out, day = {}, dt.date(2020, 1, 3)
    while day.isoformat() <= last:
        out[day.isoformat()] = 405000.0
        day += dt.timedelta(days=7)
    for d, (level, change) in WEEK50.items():
        if d <= last:
            out[d] = float(level)
            out[(dt.date.fromisoformat(d) - dt.timedelta(days=7)).isoformat()] = float(level - change)
    return {d: v for d, v in out.items() if d not in drop}


class Sheet:
    """One sheet as xlrd gives it: "Data 1" of a history file."""

    def __init__(self, code, unit, data):
        self.rows = [["Back to Contents", "Data 1"], ["Sourcekey", code], ["Date", f"Weekly figures  ({unit})"]] + \
            [[float((dt.date.fromisoformat(d) - EPOCH).days), v] for d, v in data.items()]
        self.nrows = len(self.rows)

    def cell_value(self, i, j):
        return self.rows[i][j]

    def cell_type(self, i, j):
        v = self.rows[i][j]
        return xlrd.XL_CELL_EMPTY if v is None else xlrd.XL_CELL_TEXT if isinstance(v, str) else xlrd.XL_CELL_DATE if j == 0 else xlrd.XL_CELL_NUMBER


class Book:
    datemode = 0

    def __init__(self, sheet):
        self.sheet = sheet

    def sheet_by_name(self, name):
        check(name == "Data 1", "the data sheet")
        return self.sheet


def book_of(data, code=None, unit=None):
    """xlrd.open_workbook for files whose body is their own series key."""
    def open_workbook(file_contents):
        key = file_contents.decode()
        s = e.SERIES[key]
        return Book(Sheet(code or s.code, unit or s.published.strip("()"), data[key]))
    return open_workbook


UTIL = {d: 90.0 + i % 3 for i, d in enumerate(stocks())} | {"2026-12-04": 97.7, "2026-12-11": 96.9} | {d: v for d, v in zip(list(WEEK50)[:5], (90.0, 91.0, 92.0, 93.0, 94.0))}


def files(**over):
    return {**{k: stocks() for k in e.SERIES if k != "utilization"}, "utilization": UTIL, **over}


def ask(data=None, missing=(), api=None, **book):
    """(answer, what was fetched) on an empty cache; `missing` files answer nothing."""
    c.reset_runtime_caches()
    c.reset_outbound()
    routes = {FILE % s.code: k.encode() for k, s in e.SERIES.items() if k not in missing}

    def no_key(sid):
        raise c.CompositeError("Missing credential 'eia_api_key'.")
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "_eia_one", api or no_key), patch.object(xlrd, "open_workbook", book_of(data or files(), **book)), \
            serve(routes) as rec, no_retry_delays():
        return c.dispatch("oil_scorecard", {}), rec.calls


# ---- one series by hand: week 50 of 2021 to 2025 averages (400 + 410 + 420 + 430 + 440) / 5 = 420 and rose 3 on average
f = e.figures([[d, v] for d, v in stocks().items()], 1e-3)
check(f["week"] == "2026-12-11" and abs(f["level"] - 399) < 1e-9 and abs(f["chg"] + 3) < 1e-9 and abs(f["chg_avg"] - 3) < 1e-9, "399 mn bbl, down 3 against a usual rise of 3")
check(abs(f["avg_5y"] - 420) < 1e-9 and abs(f["vs_avg"] + 21) < 1e-9 and abs(f["vs_avg_pct"] + 5) < 1e-9 and (f["low_5y"], f["high_5y"]) == (400, 440)
      and abs(f["vs_1y"] + 41) < 1e-9, "21 mn bbl or 5% under the average, 41 under last year")
check(e._place(f) == "Below" and e._place(dict(f, level=400)) == "Within" and e._place(dict(f, level=440.1)) == "Above" and e._place(dict(f, low_5y=None)) is None, "against the five years' range")
f = e.figures([[d, v] for d, v in stocks(drop=("2023-12-15",)).items()], 1e-3)
check(f["avg_5y"] is None and f["vs_avg"] is None and f["vs_avg_pct"] is None and f["chg_avg"] is None and abs(f["chg"] + 3) < 1e-9 and abs(f["vs_1y"] + 41) < 1e-9,
      "a missing year: no average of four, the rest stands")
f = e.figures([[d, v] for d, v in stocks(drop=("2026-12-04",)).items()], 1e-3)
check(f["chg"] is None and abs(f["vs_avg"] + 21) < 1e-9, "no week before: no change over two weeks in its place")
# 2026 has a week 53 (the Friday 2027-01-01), compared with week 52 of the years before
long = stocks("2027-01-01") | {"2021-12-31": 300000.0, "2022-12-30": 310000.0, "2023-12-29": 320000.0, "2024-12-27": 330000.0, "2025-12-26": 340000.0, "2027-01-01": 416000.0}
f = e.figures([[d, v] for d, v in long.items()], 1e-3)
check(f["week"] == "2027-01-01" and abs(f["avg_5y"] - 320) < 1e-9 and abs(f["vs_avg_pct"] - 30) < 1e-9 and abs(f["chg"] - 11) < 1e-9, "week 53 against the usual week 52")

# ---- the table
check({k: (s.code, s.published) for k, s in e.SERIES.items()} == {
    "crude": ("WCESTUS1", "(Thousand Barrels)"), "cushing": ("W_EPC0_SAX_YCUOK_MBBL", "(Thousand Barrels)"), "gasoline": ("WGTSTUS1", "(Thousand Barrels)"),
    "distillate": ("WDISTUS1", "(Thousand Barrels)"), "utilization": ("WPULEUS3", "(Percent)")}, "crude without the reserve, total gasoline, distillate, percent utilization")
out, calls = ask()
check(len(out["notes"]) == 1, "nothing missing, nothing said")
rows = {next(k for k, s in e.SERIES.items() if s.label == r["name"]): r for r in out["results"]}
check(list(rows) == ["crude", "cushing", "gasoline", "distillate", "utilization"] and calls == 5 and out["status"] == "ok", "five series, one public file each, no key")
check({k: rows["crude"][k] for k in ("level", "chg", "chg_avg", "avg_5y", "vs_avg", "vs_avg_pct", "low_5y", "high_5y", "vs_1y", "range_5y", "unit", "week_ending")}
      == {"level": 399.0, "chg": -3.0, "chg_avg": 3.0, "avg_5y": 420.0, "vs_avg": -21.0, "vs_avg_pct": -5.0, "low_5y": 400.0, "high_5y": 440.0, "vs_1y": -41.0,
          "range_5y": "Below", "unit": "mn bbl", "week_ending": "2026-12-11"}, "crude in million barrels")
u = rows["utilization"]
check(u["level"] == 96.9 and u["chg"] == -0.8 and u["avg_5y"] == 92.0 and u["vs_avg"] == 4.9 and u["vs_1y"] == 2.9 and u["vs_avg_pct"] is None and u["unit"] == "% of capacity"
      and u["range_5y"] == "Above", "utilization in points of capacity, never a percent of a percent")
check("not a surprise" in out["notes"][0] and "Friday" in out["convention"], "no consensus: said")
check_as_of("oil_scorecard", out, "2026-12-11", "week ending 11 December")
old = {k: {d: v for d, v in s.items() if d <= "2026-03-13"} for k, s in files().items()}
out, _ = ask(dict(old, gasoline={d: v for d, v in stocks().items() if d <= "2026-03-06"}))
check_as_of("oil_scorecard", out, "2026-03-13", "week ending 13 March")
check(any("Gasoline (2026-03-06)" in n for n in out["notes"]), "a series a week behind is named")

out, _ = ask(files(crude=stocks(drop=("2023-12-15",)), gasoline=stocks(drop=("2026-12-04",)), distillate=stocks() | {"2026-12-18": 0.0}))
got = out["results"]
check(got[0]["avg_5y"] is None and got[2]["chg"] is None and any("missing from EIA's figures (Crude oil, commercial, Gasoline)" in n for n in out["notes"]), "a blank comparison is explained")
check(got[3]["week_ending"] == "2026-12-11" and got[3]["level"] == 399.0, "a stock of zero is no figure")

# ---- a file that does not answer: EIA's API with a key, else a blank row and a partial answer
out, _ = ask(missing=("cushing",), api=lambda sid: {"pts": [[d, v] for d, v in stocks().items()]} if sid == "PET.W_EPC0_SAX_YCUOK_MBBL.W" else check(False, sid))
check(out["status"] == "fallback" and out["results"][1]["level"] == 399.0 and any("EIA's API used instead" in n for n in out["notes"]), "the API stands in and it is said")
out, _ = ask(missing=("cushing",))
check(out["status"] == "partial" and out["results"][1].get("level") is None and out["results"][0]["level"] == 399.0 and any("Cushing" in n for n in out["notes"]), "no key: blank and named")
# the API's own cache can hold a much older copy than the one kept from the file: the newer one stays, whichever way the API is late
def outage(api_pts, api_saved, own=True):
    """Crude with its file down: the copy kept from the file is 2 hours old, the API's copy api_saved seconds old and the API itself down."""
    c.reset_runtime_caches()
    folder, now = make_tmp_dir(), time.time()
    if own:
        (folder / "eia_wpsr_crude.json").write_text(json.dumps({"t": now - 7200, "v": sorted([d, v] for d, v in stocks().items())}), encoding="utf-8")
    (folder / "eia_PET_WCESTUS1_W.json").write_text(json.dumps({"t": now - api_saved, "v": {"pts": sorted([d, v] for d, v in api_pts.items()), "meta": {}}}), encoding="utf-8")
    routes = {FILE % s.code: k.encode() for k, s in e.SERIES.items() if k != "crude"}
    with patch.object(c, "CACHE_DIR", folder), patch.object(c, "_eia_key", lambda: "k"), patch.object(c.time, "sleep", lambda _s: None), patch.object(xlrd, "open_workbook", book_of(files())), \
            serve(routes), no_retry_delays():
        return c.dispatch("oil_scorecard", {})


for what, saved in (("an old copy, the API down", 20 * 86400), ("an answer from before the release", 600)):
    out = outage(stocks("2026-11-27"), saved)
    check(out["results"][0]["week_ending"] == "2026-12-11" and out["results"][0]["chg"] == -3.0 and out["status"] == "stale" and "API" not in str(out["notes"]) and "20 days" not in str(out),
          f"{what}: the newer copy of the file is kept ({out['status']}, {out['results'][0]})")
out = outage(stocks(), 600, own=False)
check(out["status"] == "fallback" and out["results"][0]["level"] == 399.0, "a fresh answer of the API still stands in")
out = outage(stocks("2026-11-27"), 20 * 86400, own=False)
check(out["status"] == "partial" and out["results"][0].get("level") is None and "20 days" not in str(out), "an old copy alone is not the week's report: blank and named")
for what, kw in (("another series", {"code": "WCRSTUS1"}), ("another unit", {"unit": "Million Barrels"}), ("no weeks", {"data": {k: {} for k in e.SERIES}})):
    try:
        ask(**kw)
        check(False, what + " must fail")
    except c.CompositeError as err:
        check(err.kind == "upstream" and "usual form" in str(err), what + ": refused, not shown")
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "_eia_one", side_effect=c.CompositeError("Missing credential")), fault("http5xx"), no_retry_delays():
    try:
        c.dispatch("oil_scorecard", {})
        check(False, "EIA down must fail")
    except c.CompositeError as err:
        check("credential" not in str(err), f"the card reports the file, not a missing key ({err})")

# ---- wiring
w = xwidgets.widgets()["x_oil_scorecard"]
fields = {x["field"] for x in w["data"]["table"]["columnsDefs"]}
check(fields == set(rows["crude"]) and fields - {"name", "unit", "range_5y"} == set(K.COLUMNS["oil_scorecard"]), "every column is declared, and none shows by accident")
oil = next(t for d in layouts.DASHBOARDS if d["id"] == "energy" for t in d["tabs"] if t["name"] == "Oil")
check(oil["auto"][-1]["ep"] == "x:oil_scorecard", "appended after the cards already on Energy > Oil")
done("test_energy_desk")
