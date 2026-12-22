"""Hand-computed Cboe spot slopes and full-history percentile ranks, offline."""

from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as C
import xwidgets
from dashboards import layouts

BASE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/"
OHLC = "DATE,OPEN,HIGH,LOW,CLOSE\n"
FILES = {
    "VIX": "\ufeff" + OHLC + "03/16/2020,40,70,40,60\n12/17/2026,15,16,12,14\n12/18/2026,21,22,17,17.39\n",
    "VIX3M": OHLC + "2020-03-16,40,42,35,40\n2026-12-18,22,23,19,20.29\n",
    "VIX9D": OHLC + "12/17/2026,17,18,14,14\n12/18/2026,18,19,13,14.29\n",
    "VIX6M": OHLC + "12/18/2026,23,24,21,22.32\n",
    "VVIX": "DATE,VVIX\n03/06/2006,90\n03/16/2020,150\n12/17/2026,90\n",
    "SKEW": "DATE,SKEW\n1990-01-02,120\n2006-03-06,150\n2020-03-16,130\n2026-12-17,140\n",
}


def fetch(url, *, parse):
    assert parse == "text" and url.startswith(BASE) and url.endswith("_History.csv")
    return FILES[url[len(BASE):-len("_History.csv")]]


check(C.provider_of(BASE + "VIX_History.csv") == "cboe_cdn", "Cboe daily prices use a dedicated policy")
for url in ("https://cdn.cboe.com/api/global/us_indices/daily_prices_other/a.csv",
            "https://cdn.cboe.com/api/global/delayed_quotes/options/SPX.json", BASE.replace("cdn.", "www.")):
    check(C.provider_of(url) == "default", "unrelated Cboe requests keep the default policy")

with patch.object(C, "fetch", side_effect=fetch) as download, patch.object(C, "cached_disk", wraps=C.cached_disk) as cache:
    term = C.dispatch("vol_regime", {})
    check_as_of("vol_regime", term, "2026-12-18")
    s = term["summary"]
    check(s["vix_vix3m"] == 0.857 and s["regime"] == "Contango", "G1 #9: 17.39 / 20.29")
    check(s["vix9d_vix"] == 0.822 and s["vix3m_vix6m"] == 0.909, "short and long slopes")
    check(s["vix_vix3m_pct"] == 50 and term["data"][0]["x"] == ["2026-12-18"], "rank includes 2020 outside 5Y")
    check(term["controls"] == {"freq": "daily", "ranges": C.DAILY_RANGES, "range": "5Y"}, "daily controls")
    check(term["units"]["vix_vix3m"] == "ratio" and term["units"]["vix_vix3m_pct"] == "pct", "ratio and rank units")
    check(term["layout"]["shapes"][0]["y0"] == term["layout"]["shapes"][0]["y1"] == 1
          and "VX futures carry" in term["convention"], "spot curve threshold and scope")
    check(term["sources"] == C.static_sources("vol_regime") and len(term["sources"]) == 4, "term attribution")
    C._cache.clear()
    history = C.dispatch("vol_regime", {"range": "MAX"})
    check(history["data"][0]["y"] == [1.5, 0.857] and history["data"][1]["y"] == [1, 0.822],
          "each ratio matches dates independently without forward filling")
    check(download.call_count == 4 and cache.call_args.args[1] == 21600, "six-hour cache across ranges")
    tail = C.dispatch("vol_regime", {"view": "tail", "range": "MAX"})
    check_as_of("vol_regime", tail, "2026-12-17")
    check(tail["summary"] == {"vvix": 90, "vvix_pct": 66.7, "skew": 140, "skew_pct": 75},
          "inclusive ranks count tied VVIX and the longer SKEW history")
    check(tail["data"][1]["x"][0] == "1990-01-02" and tail["data"][1]["yaxis"] == "y2"
          and tail["layout"]["yaxis2"]["side"] == "right", "independent tail histories and scales")
    check(tail["layout"]["margin"]["r"] == 48 and tail["layout"]["yaxis"]["tickfont"]["color"] == C.PALETTE[0]
          and tail["layout"]["yaxis2"]["tickfont"]["color"] == C.PALETTE[1], "tail axis space and tick colors")
    check(tail["units"] == {"vvix": "index", "skew": "index", "vvix_pct": "pct", "skew_pct": "pct"}, "tail units")
    check(tail["sources"] == C.static_sources("vol_regime", {"view": "tail"}) and download.call_count == 6,
          "fetch and cite only the two tail indices")

for close, regime in (("30", "Backwardation"), ("20.29", "Flat"), ("20.291", "Backwardation")):
    C.reset_runtime_caches()
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
            patch.dict(FILES, VIX=FILES["VIX"].replace("17.39", close)):
        check(C.dispatch("vol_regime", {})["summary"]["regime"] == regime, "classify before rounding")


def outage(url, *, parse):
    if url == f"{BASE}{missing}_History.csv":
        raise C.CompositeError("Cboe unavailable", kind="upstream")
    return fetch(url, parse=parse)


for view, missing, expected in (("term", "VIX6M", ["VIX/VIX3M", "VIX9D/VIX"]),
                                ("term", "VIX", ["VIX3M/VIX6M"]),
                                ("tail", "SKEW", ["VVIX"]), ("tail", "VVIX", ["SKEW"])):
    C.reset_runtime_caches()
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=outage):
        result = C.dispatch("vol_regime", {"view": view})
        check(result["status"] == "partial" and f"Cboe {missing}" in " ".join(result["notes"]),
              f"identify the missing {missing} history")
        check([t["name"] for t in result["data"]] == expected, f"keep usable traces without {missing}")
        check(not list(C.CACHE_DIR.glob("*.json")), "never persist partial prices")
        if view == "tail":
            check(result["layout"]["yaxis"]["title"]["text"] == expected[0] and "yaxis2" not in result["layout"],
                  "a lone tail series uses its own scale")
        elif missing == "VIX":
            check("regime" not in result["summary"] and result["data"][0]["mode"] == "markers",
                  "a secondary ratio alone does not determine the regime")
        else:
            check(result["summary"]["regime"] == "Contango", "the primary slope survives a VIX6M outage")

C.reset_runtime_caches()
with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
        patch.dict(FILES, VVIX="DATE,VVIX\n12/17/2026,90\n"):
    point = C.dispatch("vol_regime", {"view": "tail"})
    check(point["data"][0]["mode"] == "markers" and point["data"][0]["y"] == [90]
          and point["summary"]["vvix_pct"] == 100, "single close visible with inclusive rank")

C.reset_runtime_caches()
with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
        patch.dict(FILES, VIX=FILES["VIX"].replace("12/18/2026", "12/15/2026")):
    staggered = C.dispatch("vol_regime", {"range": "MAX"})
    check_as_of("vol_regime", staggered, "2026-12-18")
    check(staggered["status"] == "partial" and not list(C.CACHE_DIR.glob("*.json")), "retry staggered histories")
    check([t["x"][-1] for t in staggered["data"]] == ["2020-03-16", "2026-12-17", "2026-12-18"]
          and staggered["summary"]["regime"] == "Backwardation"
          and "2020-03-16 | Backwardation" in staggered["layout"]["annotations"][0]["text"], "date each latest same-day ratio")

C.reset_runtime_caches()
with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
        patch.dict(FILES, SKEW=FILES["SKEW"] + "2026-12-18,145\n"):
    staggered = C.dispatch("vol_regime", {"view": "tail"})
    check_as_of("vol_regime", staggered, "2026-12-18")
    check(staggered["status"] == "partial" and staggered["summary"]["vvix"] == 90
          and staggered["summary"]["skew"] == 145 and not list(C.CACHE_DIR.glob("*.json")),
          "tail indicators keep their own latest closes during staggered releases")

# With neither VIX nor VIX3M usable, no ratio can be computed.
for bad in ("", "<html>busy</html>", OHLC, "DATE,OPEN\n12/18/2026,12\n", OHLC + "02/30/2026,1,2,1,2\n",
            FILES["VIX"] + "12/19/2026,20,21\n", FILES["VIX"] + "12/18/2026,21,22,17,18\n",
            FILES["VIX"].replace("17.39", "NaN"), FILES["VIX"].replace("17.39", "0"),
            FILES["VIX"].replace("03/16/2020", "03/16/20")):
    C.reset_runtime_caches()
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
            patch.dict(FILES, VIX=bad, VIX3M=""):
        try:
            C.dispatch("vol_regime", {})
            check(False, "reject invalid prices")
        except C.CompositeError as exc:
            check(exc.kind == "upstream", "Cboe CSV error")
        check(not list(C.CACHE_DIR.glob("*.json")), "never persist an incomplete set of prices")

C.reset_runtime_caches()
with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), \
        patch.dict(FILES, VVIX="", SKEW=FILES["SKEW"].replace("DATE,SKEW", "DATE,VVIX")):
    try:
        C.dispatch("vol_regime", {"view": "tail"})
        check(False, "reject a mislabeled tail series")
    except C.CompositeError as exc:
        check(exc.kind == "upstream" and not list(C.CACHE_DIR.glob("*.json")), "no cache on a wrong symbol")

refused("vol_regime", {"view": "carry"}, "input")
refused("vol_regime", {"range": "2W"}, "input")
widget = xwidgets.widgets()["x_vol_regime"]
check(widget["endpoint"] == "/x/vol_regime" and widget["params"][0]["value"] == "term", "widget default")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "indices" for t in d["tabs"] if t["name"] == "Volatility")
check(tab["rows"][-2][-1]["ep"] == "cboe/futures/settlement_prices"
      and [item["ep"] for item in tab["rows"][-1]] == ["x:vol_regime"], "append after existing cards")
done("test_vol_regime")
