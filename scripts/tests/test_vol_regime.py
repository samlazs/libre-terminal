"""Hand-computed Cboe spot slopes and full-history percentile ranks, offline."""

from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as C
import vol_regime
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
    "COR1M": OHLC + "01/03/2006,23.5,23.5,23.5,23.5\n03/16/2020,90,97,85,96.59\n12/17/2026,12,13,10,11\n12/18/2026,16.42,17.51,12.09,12.70\n",
    "COR3M": OHLC + "01/03/2006,31.34,31.34,31.34,31.34\n12/18/2026,15.56,16.3,13.06,13.38\n",
    "DSPX": "DATE,DSPX\n06/19/2014,17.81\n02/08/2018,0.000000\n12/16/2026,39.15\n12/17/2026,37.77\n12/18/2026,35.29\n",
    "VIXEQ": "DATE,VIXEQ\n06/19/2014,20.78\n12/18/2026,39.26\n",
    "VXTLT": "DATE,VXTLT\n01/02/2004,12.37\n03/18/2020,52.9\n12/21/2026,12.00\n",
    "VXEEM": OHLC + "03/16/2011,29.18,34.32,28.53,32.86\n12/18/2026,29.29,32.78,27.32,27.32\n12/21/2026,28.24,29.85,27.34,27.62\n",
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
    corr = C.dispatch("vol_regime", {"view": "correlation", "range": "MAX"})
    check_as_of("vol_regime", corr, "2026-12-18", "correlation")
    # at or below the last close: COR1M 11 and 12.70 of 4 days, COR3M 1 of 2, DSPX 0, 17.81 and 35.29 of 5, VIXEQ 2 of 2
    check(corr["summary"] == {"cor1m": 12.7, "cor1m_pct": 50, "cor3m": 13.38, "cor3m_pct": 50, "dspx": 35.29, "dspx_pct": 60,
                              "vixeq": 39.26, "vixeq_pct": 100}, f"G1 #15: COR1M 12.70 and DSPX 35.29 with ranks ({corr['summary']})")
    check([t["name"] for t in corr["data"]] == ["COR1M", "COR3M", "DSPX", "VIXEQ"] and not any("yaxis" in t for t in corr["data"]), "four lines on one scale")
    check(corr["data"][2]["x"][1] == "2018-02-08" and corr["data"][2]["y"] == [17.81, 0, 39.15, 37.77, 35.29], "DSPX at its floor of 0 is a value")
    check(all(u == ("pct" if k.endswith("_pct") else "index") for k, u in corr["units"].items()) and "shapes" not in corr["layout"], "levels, not ratios")
    check(all(n in corr["convention"] for n in ("COR1M", "DSPX", "VIXEQ", "2018-02-08")) and "backwardation" not in corr["convention"].lower(), "each index is explained")
    check(corr["sources"] == C.static_sources("vol_regime", {"view": "correlation"}) and [s["url"] for s in corr["sources"]][2] == BASE + "DSPX_History.csv", "correlation sources")
    assets = C.dispatch("vol_regime", {"view": "assets"})
    check_as_of("vol_regime", assets, "2026-12-21", "assets")
    check(assets["summary"] == {"vxtlt": 12, "vxtlt_pct": 33.3, "vxeem": 27.62, "vxeem_pct": 66.7} and assets["data"][0]["x"] == ["2026-12-21"],
          "ranks use the whole history, the lines the last five years")
    check([s["url"][len(BASE):] for s in assets["sources"]] == ["VXTLT_History.csv", "VXEEM_History.csv"] and download.call_count == 12, "two more files, no other view's")
    check("price of the TLT fund" in assets["convention"] and "not basis points of yield" in assets["convention"], "VXTLT is price volatility")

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
                                ("tail", "SKEW", ["VVIX"]), ("tail", "VVIX", ["SKEW"]),
                                ("correlation", "COR1M", ["COR3M", "DSPX", "VIXEQ"]), ("assets", "VXTLT", ["VXEEM"])):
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
        elif view != "term":
            check(missing.lower() not in result["summary"] and result["layout"]["yaxis"]["title"]["text"] == "Index points", "the rest keep their scale")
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

# DSPX can be 0, on the newest day and on many; no other index can, and no day is given twice
def altered(view, **files):
    C.reset_runtime_caches()
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=fetch), patch.dict(FILES, **files):
        return C.dispatch("vol_regime", {"view": view, "range": "MAX"})


floor = altered("correlation", DSPX=FILES["DSPX"].replace("12/18/2026,35.29", "12/18/2026,0") + "".join(f"0{m}/09/2018,0\n" for m in (3, 4, 5)))
check(floor["status"] == "ok" and floor["summary"]["dspx"] == 0 and floor["summary"]["dspx_pct"] == 62.5, "newest DSPX at 0: 5 of 8 days at or below")
twice = altered("correlation", DSPX=FILES["DSPX"] + "02/08/2018,20\n")
check(twice["status"] == "partial" and "dspx" not in twice["summary"] and "DSPX" not in twice["convention"], "a day given twice refuses the file")
hole = altered("term", VIX=FILES["VIX"].replace("16,12,14\n", "16,12,0\n"))
check(hole["status"] == "partial" and [t["name"] for t in hole["data"]] == ["VIX3M/VIX6M"], "a VIX of 0 inside the history refuses the file")
below = altered("correlation", DSPX=FILES["DSPX"].replace("0.000000", "-1"))
check(below["status"] == "partial" and "dspx" not in below["summary"], "a negative DSPX refuses the file")
for view, names in vol_regime.SYMBOLS.items():
    for name in set(names) - {"DSPX"}:
        first = FILES[name].splitlines()[1]
        zeroed = altered(view, **{name: FILES[name].replace(first, first.rsplit(",", 1)[0] + ",0")})
        check(zeroed["status"] == "partial" and f"Cboe {name}" in " ".join(zeroed["notes"]) and name not in [t["name"] for t in zeroed["data"]], f"{name} at 0 refuses the file")
late = altered("correlation", DSPX=FILES["DSPX"].replace("12/18/2026,35.29\n", ""))
check_as_of("vol_regime", late, "2026-12-18", "DSPX a day behind")
check(late["status"] == "partial" and late["summary"]["dspx"] == 37.77 and "2026-12-17 | DSPX 37.77" in late["layout"]["annotations"][0]["text"], "a late index keeps its own date")

refused("vol_regime", {"view": "carry"}, "input")
refused("vol_regime", {"range": "2W"}, "input")
widget = xwidgets.widgets()["x_vol_regime"]
check(widget["endpoint"] == "/x/vol_regime" and widget["params"][0]["value"] == "term", "widget default")
check([o["value"] for o in widget["params"][0]["options"]] == list(vol_regime.SYMBOLS), "every view is offered, and only those")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "indices" for t in d["tabs"] if t["name"] == "Volatility")
check(tab["rows"][-2][-1]["ep"] == "cboe/futures/settlement_prices"
      and [item["ep"] for item in tab["rows"][-1]] == ["x:vol_regime"], "append after existing cards")
done("test_vol_regime")
