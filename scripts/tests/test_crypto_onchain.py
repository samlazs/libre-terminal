"""Stablecoin supply and bitcoin and ether network data (terminal/crypto_onchain.py), offline: CoinMetrics' daily rows, figures worked out by hand."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as C
import crypto_onchain as co
import xwidgets

END = dt.date(2026, 12, 21)
DOWN = C.CompositeError("community-api.coinmetrics.io did not answer in time.", kind="timeout")
GONE = C.CompositeError("HTTP 404 from https://community-api.coinmetrics.io/v4/timeseries/asset-metrics", kind="not_covered")


def day(back, end=END):
    return (end - dt.timedelta(days=back)).isoformat()


def rows(asset, n, *, end=END, skip=(), **metrics):
    """n days to `end`; each metric is a function of how many days back, or a constant. The source sends numbers as text."""
    return [{"asset": asset, "time": day(i, end) + "T00:00:00.000000000Z", **{m: None if v is None else str(v) for m, f in metrics.items() for v in [f(i) if callable(f) else f]}}
            for i in reversed(range(n)) if i not in skip]


# the supplies of 2026-12-21, 2026-11-21 and 2026-09-22 as CoinMetrics gives them (SplyCur), and other days between them
USDT = {0: 177055559799.886229, 30: 180074420097.61212, 90: 189145624069.6997}
USDC = {0: 61536497705.2352315822936721608, 30: 60616736566.7732, 90: 65779436740.42892}
STABLE = {"usdt": rows("usdt", 120, SplyCur=lambda i: USDT.get(i, 180e9), CapMrktCurUSD=lambda i: 176858298418.09 if not i else 180e9),
          "usdc": rows("usdc", 120, SplyCur=lambda i: USDC.get(i, 62e9), CapMrktCurUSD=lambda i: 61524365081.11 if not i else 62e9)}
# bitcoin: MVRV 0.9051 on the last day, 1 before; flows 1165.2 in and 1164.4 out, then 400 in and 1100 out; hash rate in TH/s
COIN = {"btc": rows("btc", 400, CapMVRVCur=lambda i: 0.905148292390103318 if not i else 1, FlowInExUSD=lambda i: 400e6 if i else 1165219828.13, FlowOutExUSD=lambda i: 1100e6 if i else 1164432339.87,
                    AdrActCnt=lambda i: 700000 + 1000 * i if i else 603942, HashRate=lambda i: 789985162.29 if not i else 1000000000, IssTotUSD=lambda i: 16579804.45 if not i else 20000000),
        "eth": rows("eth", 400, end=END - dt.timedelta(days=1), CapMVRVCur=0.79, FlowInExUSD=300e6, FlowOutExUSD=lambda i: 306e6, AdrActCnt=788000, HashRate=lambda i: 900 if i > 350 else None, IssTotUSD=4.5e6)}


def ask(name, data, /, keep=False, **params):
    if not keep:
        C.reset_runtime_caches()
    asked = []

    def fetch(url, **kw):
        asked.append(url)
        check(C.provider_of(url) == "coinmetrics" and "CapRealUSD" not in url and "FeeTotUSD" not in url and "page_size=10000" in url, "free metrics, in one page")
        got = data[url.split("assets=")[1].split("&")[0]]
        if isinstance(got, Exception):
            raise got
        return got if isinstance(got, dict) else {"data": got}
    with patch.object(C, "fetch", side_effect=fetch), patch.object(C, "CACHE_DIR", ask.folder if keep else make_tmp_dir()):
        ask.folder = C.CACHE_DIR
        out = C.dispatch(name, params)
    ask.saved = sorted(p.name for p in ask.folder.glob("*.json"))
    return out, asked


def raised(kind, name, data, /, **params):
    try:
        ask(name, data, **params)
        check(False, f"{name}: an error expected")
    except C.CompositeError as e:
        check(C.kind_of(e) == kind, f"{name}: {kind} ({e})")
        return str(e)


def told(out, *what):
    return out["status"] == "partial" and all(any(w in n for n in out["notes"]) for w in what)


def trace(out, name):
    t = next(t for t in out["data"] if t["name"] == name)
    return dict(zip(t["x"], t["y"]))


check(C.provider_of("https://community-api.coinmetrics.io/v4/catalog/assets") == "default", "the policy is for the daily series only")

# ================================================================ stablecoins (G1 #10: USDT + USDC = SplyCur)
out, asked = ask("stablecoin_supply", STABLE)
check_as_of("stablecoin_supply", out, "2026-12-21")
s = out["summary"]
check(s["usdt_bn"] == 177.056 and s["usdc_bn"] == 61.536 and s["total_bn"] == 238.592, "177,055,559,800 + 61,536,497,705 = 238,592,057,505")
check(s["usdt_net_30d_bn"] == -3.019 and s["usdc_net_30d_bn"] == 0.92 and s["total_net_30d_bn"] == -2.099, "against 21 November: 240,691,156,664")
check(s["total_net_90d_bn"] == -16.333 and s["usdt_net_90d_bn"] == -12.09 and s["usdc_net_90d_bn"] == -4.243, "against 22 September: 254,925,060,810")
check(s["usdt_price"] == 0.9989 and s["usdc_price"] == 0.9998 and out["status"] == "ok", "market value / supply")
check([t["name"] for t in out["data"]] == ["Total", "USDT", "USDC"] and trace(out, "Total")["2026-12-21"] == 238.59 and len(asked) == 2, "three lines, two requests")
check(ask.saved == ["coinmetrics_usdc.json", "coinmetrics_usdt.json"], "saved whole")
net, asked = ask("stablecoin_supply", STABLE, keep=True, view="net30", range="1Y")
check(not asked, "the other views come from the same answers")
check(trace(net, "USDT")["2026-12-21"] == -3.02 and trace(net, "USDC")["2026-12-21"] == 0.92 and trace(net, "Total")["2026-12-21"] == -2.1 and net["layout"]["barmode"] == "relative", "30 days: stacked, with the total")
check(min(trace(net, "USDT")) == day(89) and min(trace(ask("stablecoin_supply", STABLE, view="net90")[0], "USDT")) == day(29), "from the first day that has one 30, or 90, days before")

late = {"usdt": STABLE["usdt"], "usdc": STABLE["usdc"][:-1]}
out, _ = ask("stablecoin_supply", late)
check_as_of("stablecoin_supply", out, "2026-12-21", "USDC a day behind")
text = out["layout"]["annotations"][0]["text"]
check(out["layout"]["annotations"][0]["yanchor"] == "top" and out["layout"]["yaxis"]["domain"] == [0, 0.8], "three lines of figures have their own room above the curves")
check(out["summary"]["total_bn"] == 242.0 and "Total 242.0 bn, 30D" in text and text.count("(to 2026-12-20)") == 2, f"the total ends with the shorter series, and says so ({text})")
check(out["summary"]["total_as_of"] == "2026-12-20" == out["summary"]["usdc_as_of"] and "usdt_as_of" not in out["summary"] and out["units"]["total_as_of"] == "date" and out["status"] == "ok", "a figure of another day than the answer's carries it; one day behind is no gap")
out, _ = ask("stablecoin_supply", {**STABLE, "usdc": STABLE["usdc"][:-4]})
check(told(out, "CoinMetrics USDC SplyCur after 2026-12-17"), "four days behind: said")
check(ask("stablecoin_supply", {**STABLE, "usdc": STABLE["usdc"][:-3]})[0]["status"] == "ok", "three days behind: not yet")
hole = {**STABLE, "usdt": rows("usdt", 120, skip=(30,), SplyCur=lambda i: USDT.get(i, 180e9), CapMrktCurUSD=180e9)}
out, _ = ask("stablecoin_supply", hole)
check("usdt_net_30d_bn" not in out["summary"] and "total_net_30d_bn" not in out["summary"] and out["summary"]["usdt_net_90d_bn"] == -12.09, "no figure 30 days before: blank, never the nearest day")

for lost in (DOWN, GONE):
    out, _ = ask("stablecoin_supply", {**STABLE, "usdc": lost})
    check(told(out, "CoinMetrics USDC") and [t["name"] for t in out["data"]] == ["USDT"] and "total_bn" not in out["summary"], "one coin alone is never a total")
    check(ask.saved == ["coinmetrics_usdt.json"], "the failure is not saved")
raised("timeout", "stablecoin_supply", {"usdt": DOWN, "usdc": DOWN})
paged = {"data": STABLE["usdt"], "next_page_token": "x"}
check(told(ask("stablecoin_supply", {**STABLE, "usdt": paged})[0], "CoinMetrics USDT"), "a history cut into pages is not taken as whole")
for bad in ({"data": []}, {"data": [{"asset": "usdt"}]}, {"data": [{"asset": "usdt", "time": "soon"}]}, {"error": 1}, {"data": STABLE["usdc"]}, {"data": [5]}):
    check(told(ask("stablecoin_supply", {**STABLE, "usdt": bad})[0], "CoinMetrics USDT"), f"unreadable: {str(bad)[:40]}")

# ================================================================ the table
out, asked = ask("onchain_metrics", COIN)
check_as_of("onchain_metrics", out, "2026-12-21", "bitcoin's last day; ether's is the day before")
by = {(r["coin"], r["measure"]): r for r in out["results"]}
check(len(asked) == 2 and len(by) == 13 and ("ETH", "Hash rate") not in by and out["status"] == "ok", "seven measures of bitcoin, six of ether: its hash rate ended in 2022, no gap")
m = by["BTC", "MVRV ratio"]
check(m["latest"] == 0.91 and m["avg_7d"] == 0.99 and m["avg_1y"] == 1.0 and m["rank_1y"] == 0.3 and m["date"] == "2026-12-21", f"(0.9051 + 6) / 7; the lowest of 365 days: 1 / 365 ({m})")
f = by["BTC", "Net flow to exchanges"]
check(f["latest"] == 1 and f["avg_7d"] == -600 and f["avg_30d"] == -677 and f["rank_1y"] == 100, f"1165.2 - 1164.4 = 0.8; (0.8 - 6 x 700) / 7; (0.8 - 29 x 700) / 30 ({f})")
h, a = by["BTC", "Hash rate"], by["BTC", "Active addresses"]
check(h["latest"] == 790 and h["avg_7d"] == 970 and h["unit"] == "EH/s", "789,985,162 TH/s = 790 EH/s; (790 + 6,000) / 7")
check(a["latest"] == 604 and a["avg_7d"] == 689 and a["unit"] == "thousand", "(603.942 + 6 x 700 + 21) / 7 = 689.3")
e = by["ETH", "Net flow to exchanges"]
check(e["latest"] == -6 and e["date"] == "2026-12-20" and by["ETH", "New coins issued"]["latest"] == 4.5, "each row carries its own day")
short = {**COIN, "eth": rows("eth", 20, CapMVRVCur=0.79, FlowInExUSD=3e8, FlowOutExUSD=3e8, AdrActCnt=788000, HashRate=None, IssTotUSD=4.5e6)}
r = next(r for r in ask("onchain_metrics", short)[0]["results"] if r["coin"] == "ETH")
check(r["avg_7d"] == 0.79 and r["avg_30d"] is None and r["avg_1y"] is None and r["rank_1y"] is None, "20 days: no month, no year")
gone = {**COIN, "btc": [{k: v for k, v in x.items() if k != "FlowOutExUSD"} for x in COIN["btc"]]}
out, _ = ask("onchain_metrics", gone)
got = {r["measure"] for r in out["results"] if r["coin"] == "BTC"}
check(told(out, "CoinMetrics BTC FlowOutExUSD") and "Sent to exchanges" in got and "Net flow to exchanges" not in got and ask.saved == ["coinmetrics_eth.json"], "half of a flow is no net flow, and nothing incomplete is saved")
check(told(ask("onchain_metrics", {**COIN, "eth": GONE})[0], "CoinMetrics ETH"), "one coin missing is said")
out, _ = ask("onchain_metrics", {**COIN, "btc": DOWN})
check_as_of("onchain_metrics", out, "2026-12-20", "ether alone")
check(told(out, "CoinMetrics BTC") and {r["coin"] for r in out["results"]} == {"ETH"}, "bitcoin down: ether alone, and said")

stalled = {**COIN, "btc": [{**x, "FlowInExUSD": None} if x["time"][:10] > "2026-12-01" else x for x in COIN["btc"]]}
out, _ = ask("onchain_metrics", stalled)
check(told(out, "CoinMetrics BTC FlowInExUSD after 2026-12-01") and "HashRate" not in str(out["notes"]), "a measure that stopped is said; ether's hash rate is no gap")

# ================================================================ the chart
check(told(ask("onchain_history", stalled, metric="netflow")[0], "CoinMetrics BTC FlowInExUSD after 2026-12-01"), "its chart says so")
check(ask("onchain_history", stalled, metric="mvrv")[0]["status"] == "ok", "another measure's chart is whole")
tiny = {**COIN, "btc": [{**x, "FlowInExUSD": "1000000", "FlowOutExUSD": "1300000"} for x in COIN["btc"]]}
out, _ = ask("onchain_history", tiny, metric="netflow")
check(str(out["summary"]["latest"]) == "0.0" and "-0" not in out["layout"]["annotations"][0]["text"].replace("2026-12-21", "") and "-0.0" not in str(out["data"][0]["y"]), "-0.3 mn is shown as 0, not -0")
out, _ = ask("onchain_history", COIN, metric="netflow", range="1Y")
check_as_of("onchain_history", out, "2026-12-21", "bitcoin")
check(trace(out, "Daily")["2026-12-20"] == -700 and trace(out, "7-day average")["2026-12-21"] == -600 and out["summary"]["inflow"] == 1165 and out["summary"]["outflow"] == 1164, "bars and their average")
check(len(trace(out, "Daily")) == 366 and min(trace(out, "Daily")) == "2025-12-21" and out["controls"]["range"] == "1Y", "one year")
out, _ = ask("onchain_history", COIN, currency="eth", metric="addresses", range="MAX")
check_as_of("onchain_history", out, "2026-12-20", "ether")
check(out["summary"] == {"latest": 788, "rank_1y": 100, "avg_7d": 788} and len(trace(out, "Daily")) == 400 and len(trace(out, "7-day average")) == 394, "an average needs its seven days")
out, _ = ask("onchain_history", COIN)
check(out["summary"] == {"latest": 0.91, "rank_1y": 0.3} and out["layout"]["shapes"][0]["y0"] == 1 and len(out["data"]) == 1, "MVRV, with the line at 1")
check(ask("onchain_history", gone, metric="addresses")[0]["status"] == "ok", "another measure's gap is not this chart's")
raised("upstream", "onchain_history", gone, metric="netflow")
check("not been mined since 15 September 2022" in raised("not_covered", "onchain_history", COIN, currency="ETH", metric="hashrate"), "ether's hash rate")

refused("onchain_history", {"currency": "DOGE"}, "input")
refused("onchain_history", {"metric": "nupl"}, "input")
refused("onchain_history", {"range": "2W"}, "input")
refused("stablecoin_supply", {"view": "net7"}, "input")
refused("stablecoin_supply", {"range": "1W"}, "input")
w = xwidgets.widgets()
check([o["value"] for o in w["x_stablecoin_supply"]["params"][0]["options"]] == list(co.VIEWS) and [o["value"] for o in w["x_onchain_history"]["params"][1]["options"]] == list(co.CHARTS), "every view is offered")
check({c["field"] for c in w["x_onchain_metrics"]["data"]["table"]["columnsDefs"]} | {"_fmt"} == set(by["BTC", "MVRV ratio"]), "every column is shown")
done("test_crypto_onchain")
