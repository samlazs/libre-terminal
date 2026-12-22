"""Offline OFR FSI checks against daily observations published by Treasury."""

from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as c
import xwidgets
from dashboards import layouts

URL = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"
CATEGORIES = ["Credit", "Equity valuation", "Safe assets", "Funding", "Volatility"]
REGIONS = ["United States", "Other advanced economies", "Emerging markets"]
HEADER = ",".join(["Date", "OFR FSI", *CATEGORIES, *REGIONS]) + "\n"
PEAK = "2008-10-10,29.32,8.039,2.893,-0.269,9.582,9.075,13.279,13.596,2.445\n"
MONTH = "2026-11-16,-1.555,-0.904,-0.405,-0.289,-0.128,0.171,-0.837,-0.262,-0.456\n"
WEEK = "2026-12-09,-1.728,-0.777,-0.356,-0.306,-0.238,-0.052,-0.953,-0.333,-0.442\n"
LAST = "2026-12-16,-1.294,-0.677,-0.273,-0.309,-0.131,0.096,-0.621,-0.25,-0.423\n"

check(c.provider_of(URL) == "ofr_fsi", "the FSI download has its own HTTP policy")
check(c.provider_of("https://www.financialresearch.gov/other/data.csv") == "default",
      "unrelated OFR downloads use the default policy")
with patch.object(c, "fetch", return_value="\ufeff" + HEADER + LAST + PEAK + MONTH + WEEK) as fetch, \
        patch.object(c, "cached_disk", wraps=c.cached_disk) as cache:
    default = c.dispatch("ofr_fsi", {})
    check_as_of("ofr_fsi", default, "2026-12-16")
    check(default["controls"] == {"freq": "daily", "ranges": c.DAILY_RANGES, "range": "5Y"}
          and default["data"][0]["x"] == ["2026-11-16", "2026-12-09", "2026-12-16"], "default daily window")
    check(default["data"][0]["name"] == "Credit" and default["data"][0]["y"][-1] == -0.677, "category default")
    check(default["summary"] == {"level": -1.294, "chg_1w": 0.434, "chg_1m": 0.261}, "calendar changes in points")
    check(set(default["units"].values()) == {"index"} and "2-business-day" in default["convention"], "units and lag")
    check(default["sources"] == c.static_sources("ofr_fsi") and default["sources"][0]["name"] == "OFR", "OFR attribution")
    c._cache.clear()
    for view, names in (("categories", CATEGORIES), ("regions", REGIONS)):
        chart = c.dispatch("ofr_fsi", {"view": view, "range": "MAX"})
        *bars, line = chart["data"]
        check([b["name"] for b in bars] == names and all(b["type"] == "bar" for b in bars)
              and chart["layout"]["barmode"] == "relative", "stack positive and negative contributions separately")
        check(line["type"] == "scatter" and line["name"] == "OFR FSI" and line["x"][0] == "2008-10-10", "composite overlay")
        for i, expected in ((0, 29.32), (-1, -1.294)):
            check(line["y"][i] == expected and abs(sum(b["y"][i] for b in bars) - expected) <= 0.005,
                  f"{view} reconcile on {line['x'][i]}")
    check(fetch.call_count == 1 and fetch.call_args.args[0] == URL and cache.call_args.args[1] == 6 * 3600,
          "one six-hour disk cache shared across ranges and views")

for broken in ("", "<html>unavailable</html>", HEADER, HEADER + LAST.replace("-1.294", "NaN"), HEADER + "broken,row\n",
               HEADER + PEAK + "2026-12-16,-1.294\n"):
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=broken):
        try:
            c.dispatch("ofr_fsi", {})
            check(False, "unusable CSV must fail")
        except c.CompositeError as exc:
            check(exc.kind == "upstream" and not list(c.CACHE_DIR.glob("*.json")), "no corrupt disk entry")

for bad in ("", "bad", "inf", "8.5"):
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=HEADER + PEAK + LAST.replace("-0.677", bad)):
        out = c.dispatch("ofr_fsi", {})
        check(out["status"] == "partial" and not list(c.CACHE_DIR.glob("*.json")), "incomplete downloads stay off disk")
        check(all(t["y"][-1] is None for t in out["data"][:-1]) and out["data"][-1]["y"][-1] == -1.294,
              "blank the incomplete stack while preserving the published composite")
        check(out["summary"]["chg_1w"] is None and out["summary"]["chg_1m"] is None, "no changes against a years-old print")
        check(c.dispatch("ofr_fsi", {"view": "regions"})["data"][0]["y"][-1] == -0.621, "unaffected regions survive")

c.reset_runtime_caches()
gaps = HEADER + LAST + MONTH.replace("-0.904", "") + WEEK.replace("-1.728", "bad")
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=gaps) as fetch, \
        patch.object(c, "cached_disk", wraps=c.cached_disk) as cache:
    recent = c.dispatch("ofr_fsi", {})
    check(recent["status"] == "ok" and cache.call_args.args[1] == 6 * 3600, "historical gaps keep the six-hour TTL")
    c._cache.clear()
    history = c.dispatch("ofr_fsi", {"range": "MAX"})
    check(fetch.call_count == 1 and history["status"] == "ok", "historical gaps survive a disk cache hit")
    check(history["data"][0]["y"] == [None, None, -0.677] and history["data"][-1]["y"] == [-1.555, None, -1.294],
          "leave missing historical levels and unreconciled stacks blank")
    check(history["summary"]["chg_1w"] is None and history["summary"]["chg_1m"] == 0.261, "changes need valid levels")

c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=HEADER + WEEK + LAST.replace("-1.294", "")):
    prior = c.dispatch("ofr_fsi", {"view": "regions"})
    check_as_of("ofr_fsi", prior, "2026-12-09", "missing latest index level")
    check(prior["status"] == "partial" and not list(c.CACHE_DIR.glob("*.json")), "retry missing latest index level")

# The published regional figures for 2018-11-01 sum to -1.731, versus a composite of -1.623.
mismatch = "2018-11-01,-1.623,-0.256,0.377,-0.138,-0.511,-1.095,-0.837,-0.84,-0.054\n"
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", return_value=HEADER + mismatch + LAST) as fetch:
    recent = c.dispatch("ofr_fsi", {"view": "regions"})
    check(recent["status"] == "ok" and not recent.get("notes"), "historical discrepancy outside the window")
    c._cache.clear()
    history = c.dispatch("ofr_fsi", {"view": "regions", "range": "MAX"})
    check(fetch.call_count == 1 and history["data"][0]["y"] == [None, -0.621], "cache only reconciled historical stacks")
    check("2018-11-01" in history["notes"][0] and history["data"][-1]["y"][0] == -1.623, "disclose the missing stack")
    categories = c.dispatch("ofr_fsi", {"range": "MAX"})
    check(not categories.get("notes") and categories["data"][0]["y"][0] == -0.256, "valid categories remain available")

refused("ofr_fsi", {"view": "countries"}, "input")
refused("ofr_fsi", {"range": "2W"}, "input")
widget = xwidgets.widgets()["x_ofr_fsi"]
check(widget["endpoint"] == "/x/ofr_fsi" and widget["params"][0]["value"] == "categories", "widget and default view")
risk = next(t for d in layouts.DASHBOARDS if d["id"] == "markets" for t in d["tabs"] if t["name"] == "Risk & Geopolitics")
check([[item["ep"] for item in row] for row in risk["rows"][-2:]] == [["x:chokepoint_monitor", "x:macro_chart"], ["x:ofr_fsi"]],
      "new row after both existing risk cards")
done("test_ofr_fsi")
