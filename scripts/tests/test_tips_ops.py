"""Fitted TIPS curves and the New York Fed's repo operations (terminal/composite/rates/tips_ops.py), offline: a small file in
the Fed's layout with published values, and operation results in the shape the NY Fed's API sends."""

import json
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused

import composite as c
import xwidgets
from composite.rates import tips_ops as TO
from dashboards import layouts

# ================================================================ the TIPS file
COLS = ["BKEVEN5F05"] + [f"BKEVENPY{t:02d}" for t in TO.TENORS] + ["TIPS5F5"] + [f"TIPSPY{t:02d}" for t in TO.TENORS] + ["TIPSY10"]
NOTES = '"Note: This is not an official Federal Reserve statistical release."\n\nSeries,Compounding Convention,Mnemonic(s)\nPar,Coupon-Equivalent,TIPSPYXX\n\n'


def day(date, be=(), real=(), fill="1.5"):
    """One row: named tenors by hand, `fill` elsewhere. be and real: {5: "2.078", ..., "f": 5Y5Y forward}."""
    be, real = dict(be), dict(real)
    cells = [str(be.get("f", fill))] + [str(be.get(t, fill)) for t in TO.TENORS] + [str(real.get("f", fill))] + [str(real.get(t, fill)) for t in TO.TENORS] + ["9.9"]
    return ",".join([date, *cells]) + "\n"


HEAD = NOTES + "Date," + ",".join(COLS) + "\n"
NOV08 = day("2008-11-28", {5: "-1.71399999", 10: "0.36340001", 20: "0.78729999", "f": "2.56509995"}, {5: "3.81669998", 10: "3.34400010", 20: "3.12360001", "f": "2.79900002"})
MAR20 = day("2020-03-19", {5: "0.07320000", 10: "0.44830000", 20: "0.84390002", "f": "0.83730000"}, {5: "0.80500001", 10: "0.79430002", 20: "0.83300000", "f": "0.78329998"})
Y25 = day("2025-12-11", {5: "2.3"}, {2: "1.272", 20: "2.435"})
NOV26 = day("2026-11-10", {5: "2.212", 10: "2.178"}, {2: "2.736", 5: "2.578", 10: "2.817"})
HOL = "2026-11-11," + ",".join(["NA"] * len(COLS)) + "\n"
DEC04 = day("2026-12-04", {5: "2.069", 10: "2.063"}, {5: "2.747", 10: "2.951"})
DEC11 = day("2026-12-11", {2: "1.72809994", 5: "2.07829999", 10: "2.08629989", 20: "2.14030003", "f": "2.09509992"},
            {2: "2.95619988", 5: "2.65400004", 10: "2.84389996", 20: "3.14919996", "f": "3.06150007"})
FULL = HEAD + NOV08 + MAR20 + Y25 + NOV26 + HOL + DEC04 + DEC11


def tips(text, **params):
    c.reset_runtime_caches()
    tmp = make_tmp_dir()
    with patch.object(c, "CACHE_DIR", tmp), patch.object(c, "fetch", return_value=text.encode("utf-8")) as fetch:
        out = c.dispatch("tips_curve", params)
        check(fetch.call_args.args[0] == TO.TIPS_URL and fetch.call_args.kwargs == {"parse": "bytes"}, "one download of the Fed's file")
    return out, list(tmp.glob("fed_tips.json"))


check(c.provider_of(TO.TIPS_URL) == "fed_tips" and c.provider_of("https://www.federalreserve.gov/data/yield-curve-tables/feds200628.csv") == "default"
      and c.provider_of(TO.RP_URL.format(start="2026-12-01")) == "nyfed_rp"
      and c.provider_of("https://markets.newyorkfed.org/api/rates/secured/sofr/last/1.json") == "default", "two policies, by path")

out, saved = tips("\ufeff" + FULL, range="MAX")
tr = {t["name"].split("  ")[0]: t for t in out["data"]}
check_as_of("tips_curve", out, "2026-12-11", "breakevens")
check(list(tr) == ["5Y", "10Y", "20Y", "5Y5Y forward"] and tr["5Y"]["y"] == [-1.714, 0.073, 2.3, 2.212, 2.069, 2.078], "par breakevens, 2008 to 2026; the holiday is left out")
check(tr["5Y5Y forward"]["y"][-1] == 2.095 and tr["5Y5Y forward"]["name"] == "5Y5Y forward  2.10%" and tr["10Y"]["y"][0] == 0.363, "the forward is the file's own")
# 10Y: 2.086 - 2.063 = 2.3 bp on the week; against 10 November (the 11th, a month before, is a holiday): 2.086 - 2.178 = -9.2 bp
s = out["summary"]
check(s["breakeven_10y"] == 2.086 and s["breakeven_10y_chg_1w"] == 2.3 and s["breakeven_10y_chg_1m"] == -9.2 and s["real_10y_chg_1w"] == -10.7, f"moves in bp ({s})")
check(s["real_5y"] == 2.654 and s["real_20y"] == 3.149 and s["real_5y5y"] == 3.062 and out["units"]["real_10y"] == "pct" and out["units"]["real_10y_chg_1m"] == "bp", "real yields and units")
check(out["status"] == "ok" and len(saved) == 1 and any("not a forecast" in n for n in out["notes"]) and any("not an official" in n for n in out["notes"]), "saved, with what a breakeven is not")
kept = json.loads(saved[0].read_text(encoding="utf-8"))["v"]
check(len(kept["hist"]) == 6 and len(kept["hist"][0]) == 9 and [d for d, *_ in kept["curves"]] == ["2025-12-11", "2026-11-10", "2026-12-04", "2026-12-11"],
      "only the columns shown are kept, and whole curves for a little over a year")

out, _ = tips(FULL, view="real", range="1Y")
check([t["name"] for t in out["data"]] == ["5Y  2.65%", "10Y  2.84%", "20Y  3.15%", "5Y5Y forward  3.06%"] and out["data"][0]["x"][0] == "2025-12-11", "real yields over a year")
out, _ = tips(FULL, view="curve")
check_as_of("tips_curve", out, "2026-12-11", "curves")
check([t["name"] for t in out["data"]] == ["Real yield  2026-12-11", "Real yield 1M ago  2026-11-10", "Real yield 1Y ago  2025-12-11", "Breakeven  2026-12-11"], "today against a month and a year ago")
check(out["data"][0]["x"] == list(range(2, 21)) and out["data"][0]["y"][0] == 2.956 and out["data"][0]["y"][-1] == 3.149 and out["data"][2]["y"][0] == 1.272 and out["data"][3]["y"][0] == 1.728,
      "2 to 20 years, each from its own column")
short, _ = tips(HEAD + MAR20 + DEC11, view="curve")
check([t["name"] for t in short["data"]] == ["Real yield  2026-12-11", "Breakeven  2026-12-11"], "no earlier curve near the date: none drawn")
old, _ = tips(HEAD + NOV08 + MAR20)
check_as_of("tips_curve", old, "2020-03-19", "an older file")
check(old["summary"]["real_10y"] == 0.794 and old["summary"]["real_10y_chg_1m"] is None, "no change against a print twelve years old")
odd, _ = tips(HEAD + DEC04 + DEC11.replace("2.84389996", "284.389996"), view="real")
check(odd["summary"]["real_10y"] is None and odd["data"][1]["y"] == [2.951, None] and any("TIPSPY10 on 2026-12-11" in n for n in odd["notes"]), "an impossible yield is blank with a note")
for broken in ("", "<html>moved</html>", NOTES, HEAD, HEAD + HOL, HEAD + DEC11 + DEC11, HEAD + "2026-12-11,1,2\n", (HEAD + DEC11).replace("TIPSPY07", "TIPSPX07")):
    try:
        tips(broken)
        check(False, "an unreadable file must fail")
    except c.CompositeError as e:
        check(e.kind == "upstream", f"unreadable file: upstream ({e})")
refused("tips_curve", {"view": "zero"}, "input")
refused("tips_curve", {"range": "2W"}, "input")


# ================================================================ operations
def op(date, kind, amounts, rate=None, method="Full Allotment", note="", term="Overnight", status="Results", num="RP 1", names=("Treasury", "Agency", "Mortgage-Backed")):
    key = "percentOfferingRate" if method in ("Full Allotment", "Fixed Rate") else "minimumBidRate"
    return {"operationId": num, "auctionStatus": status, "operationDate": date, "operationType": kind, "operationMethod": method, "term": term, "note": note,
            "totalAmtAccepted": sum(a or 0 for a in amounts), "details": [{"securityType": n, "amtAccepted": a, **({key: rate} if rate else {})} for n, a in zip(names, amounts)]}


BN = 10 ** 9
HISTORY = [op("2013-09-23", "Reverse Repo", [11809000000], 0.01, "Fixed Rate"),
           op("2018-05-01", "Repo", [100000000, 0, 0]),                                                             # a test before the 2019 operations
           op("2019-09-17", "Repo", [40850000000, 600000000, 11700000000], method="Multiple Price"),
           op("2020-03-17", "Repo", [100 * BN, 0, 0], method="Multiple Price"), op("2020-03-17", "Repo", [20 * BN, 0, 32 * BN], method="Multiple Price"),
           op("2020-03-17", "Repo", [500 * BN, 0, 0], term="Term"),
           op("2022-12-30", "Reverse Repo", [2553716000000], 4.3, "Fixed Rate"),
           op("2026-10-20", "Repo", [25000000, 19000000, 23000000], 4.0, note="<p>This operation is a Small Value Exercise (SVE); the daily operation still runs.</p>"),
           op("2026-12-18", "Repo", [0, 0, 0], 4.25)]
RECENT = [op("2026-12-21", "Repo", [0, 0, 0], status="Announced"), op("2026-12-21", "Repo", [3000000, 0, 0], 4.25),
          op("2026-12-21", "Reverse Repo", [296000000], 4.0, "Fixed Rate"),
          op("2026-12-18", "Repo", [0, 0, BN], 4.25), op("2026-12-18", "Repo", [1000000, 0, 0], 4.25), op("2026-12-18", "Reverse Repo", [468000000], 4.0, "Fixed Rate")]


def desk(recent=RECENT, history=HISTORY, **params):
    """One answer; recent/history: operations, or the error that request raises. Also the files saved."""
    c.reset_runtime_caches()
    tmp = make_tmp_dir()

    def fetch(url, **kw):
        ops = history if "startDate=2013" in url else recent
        if isinstance(ops, Exception):
            raise ops
        return {"repo": {"operations": ops}}
    with patch.object(c, "CACHE_DIR", tmp), patch.object(c, "fetch", side_effect=fetch):
        return c.dispatch("fed_operations", dict(params, today="2026-12-21")), len(list(tmp.glob("nyfed_rp.json")))


out, saved = desk(range="MAX")
bars = {t["name"]: t for t in out["data"]}
check_as_of("fed_operations", out, "2026-12-21", "repo")
check(bars["Treasuries"]["x"] == ["2019-09-17", "2020-03-17", "2026-12-18", "2026-12-21"] and bars["Treasuries"]["y"] == [40.85, 120.0, 0.001, 0.003],
      "operations of a day added up; tests, term and unfinished ones left out; the fresh answer replaces the saved day")
check(bars["Agency MBS"]["y"] == [11.7, 32.0, 1.0, 0.0] and bars["Agency debt"]["y"] == [0.6, 0.0, 0.0, 0.0] and out["layout"]["barmode"] == "stack", "stacked by collateral")
check(out["summary"] == {"accepted": 0.003, "rate": 4.25, "treasuries": 0.003, "agency_debt": 0.0, "agency_mbs": 0.0} and out["units"]["rate"] == "pct" and out["units"]["accepted"] == "usd_bn", f"latest day ({out['summary']})")
check(any("$152.0 bn on 2020-03-17" in n for n in out["notes"]) and any("temporary open market operations" in n for n in out["notes"]), "the peak, and what repos were before the facility")
check(any("1 operation reported so far, against 2" in n for n in out["notes"]) and saved == 1 and out["status"] == "ok", "a day still in progress is said")
out, _ = desk(range="1Y")
check(not any("temporary open market" in n for n in out["notes"]) and out["data"][0]["x"][0] == "2026-12-18", "a year of the standing facility")

out, _ = desk(view="rrp", range="5Y")
check_as_of("fed_operations", out, "2026-12-21", "reverse repo")
check(out["data"][0]["y"] == [2553.716, 0.468, 0.296] and out["summary"] == {"accepted": 0.296, "rate": 4.0}, "reverse repo in USD bn with its rate")
out, _ = desk(recent=c.CompositeError("slow", kind="timeout"), range="1Y")
check_as_of("fed_operations", out, "2026-12-18", "newest days not answering")
check(out["status"] == "partial", "saved days are shown, marked partial")
for kind in ("timeout", "rate_limited"):
    try:
        desk(history=c.CompositeError("down", kind=kind))
        check(False, "no history, no answer")
    except c.CompositeError as e:
        check(e.kind == kind, f"the source's own kind: {kind}")
for bad in ([], [op("2026-12-18", "Repo", [0, 0, 0], term="Term")]):
    try:
        desk(history=bad)
        check(False, "no operation at all must fail")
    except c.CompositeError as e:
        check(e.kind == "upstream", "an empty answer is the source's failure")

# the tests whose note does not say so: number 99 (7 October and 18 November 2020), or a reverse repo against MBS (22 May 2017)
quiet = [op("2020-10-07", "Repo", [0, 0, 0]), op("2020-10-07", "Repo", [23000000, 15000000, 21000000], num="RP 100720 99"),
         op("2020-11-18", "Reverse Repo", [0], num="RP 111820 1"), op("2020-11-18", "Reverse Repo", [103000000], num="RP 111820 99"),
         op("2017-05-22", "Reverse Repo", [185031000000], num="RP 052217 1"), op("2017-05-22", "Reverse Repo", [21000000], names=("Mortgage-Backed",))]
got = TO.day_totals({"repo": {"operations": quiet}})
check(got["2020-10-07"]["repo"] == [0, 0, 0] and got["2020-11-18"]["rrp"] == 0 and got["2017-05-22"]["rrp"] == 185.031, f"unlabelled tests are left out ({got})")
got = TO.day_totals({"repo": {"operations": [op("2023-07-17", "Reverse Repo", [1728322000000], num="RP 071723 99")]}})
check(got["2023-07-17"]["rrp"] == 1728.322, f"the whole reverse repo of 17 July 2023 is number 99, and no test ({got})")
out, _ = desk(recent=RECENT[1:3] + [op("2026-12-18", "Repo", [0, 0, None], 4.25)], range="1Y")
check(any("2026-12-18 left out: an amount is missing" in n for n in out["notes"]), "an amount the NY Fed leaves empty is not read as zero")
old = [o for o in HISTORY if o["operationDate"] < "2026-11-01"]
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", side_effect=lambda url, **k: asked.append(url) or {"repo": {"operations": old if "2013" in url else RECENT}}):
    asked = []
    c.dispatch("fed_operations", {"today": "2026-12-21"})
check(asked[1].endswith("startDate=2022-12-30"), f"a history that ends early is asked again from its last day, no month is skipped ({asked})")

FRED = {"WLCFLPCL": [("2026-12-09", 8859.0), ("2026-12-16", 8921.0)], "SWPT": [("2026-12-09", 121.0)]}


def balances(got):
    c.reset_runtime_caches()
    with patch.object(c, "_fred_any", return_value=(got, {})):
        return c.dispatch("fed_operations", {"view": "h41", "today": "2026-12-21"})


out = balances(FRED)
check_as_of("fed_operations", out, "2026-12-16", "weekly balances")
check(out["data"][0]["y"] == [8.859, 8.921] and out["data"][1]["y"] == [0.121] and out["summary"] == {"primary_credit": 8.921, "cb_swaps": 0.121}, "millions / 1,000")
check([x["name"] for x in out["sources"]] == ["FRED", "FRED"] and out["controls"]["freq"] == "weekly" and all(t["type"] == "scatter" for t in out["data"])
      and any("not daily operations" in n for n in out["notes"]), "balances stay apart from the operations")
out = balances(dict(FRED, SWPT=[]))
check(out["status"] == "partial" and any("Central bank liquidity swaps" in n for n in out["notes"]), "a missing balance is named")
check(next(v[1].short for k, v in c._cache.items() if k[0] == "fed_h41"), "and asked again within a minute, not kept three hours")
refused("fed_operations", {"view": "srf"}, "input")
refused("fed_operations", {"range": "2W"}, "input")

# ================================================================ wiring
cards = xwidgets.widgets()
check(cards["x_tips_curve"]["endpoint"] == "/x/tips_curve" and cards["x_fed_operations"]["endpoint"] == "/x/fed_operations", "two cards")
rates = next(d for d in layouts.DASHBOARDS if d["id"] == "rates")
for tab, ep in (("United States", "x:tips_curve"), ("Money Markets", "x:fed_operations")):
    auto = next(t for t in rates["tabs"] if t["name"] == tab)["auto"]
    check((auto[-1] if isinstance(auto[-1], str) else auto[-1]["ep"]) == ep, f"last on Rates > {tab}, so no card id moves")
done("test_tips_ops")
