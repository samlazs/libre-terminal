"""CFTC positioning by type of trader, composite/rates/cot_engine.py, offline.

Every expected number below is worked out by hand from the fixture rows, not by the code under test. Live-shaped rows use the
CFTC's own figures of 16 December 2026."""

import datetime as dt
import urllib.parse

from _common import check, check_as_of, done, refused
from _fixtures import no_retry_delays, serve

import composite as C
import xwidgets
from composite.core import contract as K
from composite.rates import cot_engine as ce
from dashboards import layouts as L

TODAY = dt.date(2026, 12, 18)


def fresh():
    for d in (C._cache, C._neg, C._backoff):
        d.clear()
    for f in C.CACHE_DIR.glob("*.json"):
        f.unlink()
    C.reset_outbound()


def failed(fn, *a, **kw):
    """(error kind, message) of a call that must be refused with a plain error."""
    try:
        fn(*a, **kw)
    except C.CompositeError as e:
        return K.kind_of(e), str(e)
    return None, "answered"


def tff(code, day, oi, lev=(None, None), am=(None, None), dealer=(None, None)):
    """One TFF row as Socrata sends it: figures as text, absent when empty."""
    r = {"report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000", "cftc_contract_market_code": code, "open_interest_all": oi,
         "lev_money_positions_long": lev[0], "lev_money_positions_short": lev[1],
         "asset_mgr_positions_long": am[0], "asset_mgr_positions_short": am[1],
         "dealer_positions_long_all": dealer[0], "dealer_positions_short_all": dealer[1]}
    return {k: str(v) for k, v in r.items() if v is not None}


def ask(route, params, routes):
    fresh()
    with serve(routes) as rec:
        out = C.dispatch(route, dict(params, today=TODAY))
    out["_urls"] = [urllib.parse.unquote_plus(u) for u in rec.urls]
    return out


FUT, COMB = r"/resource/gpe5-46if\.json", r"/resource/yw9f-hn96\.json"
DFUT, DCOMB = r"/resource/72hh-3qpy\.json", r"/resource/kh3c-gbw2\.json"


def dis(code, day, oi, mm, prod, swap):
    """One disaggregated row, under the CFTC's own field names (two underscores in the swap dealers' short)."""
    r = {"report_date_as_yyyy_mm_dd": f"{day}T00:00:00.000", "cftc_contract_market_code": code, "open_interest_all": oi,
         "m_money_positions_long_all": mm[0], "m_money_positions_short_all": mm[1], "prod_merc_positions_long": prod[0],
         "prod_merc_positions_short": prod[1], "swap_positions_long_all": swap[0], "swap__positions_short_all": swap[1]}
    return {k: str(v) for k, v in r.items()}

# ================================================================ 1. dates: a week is seven days, not one row
D = ["2026-12-01", "2026-12-08", "2026-12-14", "2026-12-16"]
check(ce.week_before(D) == 1, "16 December (Wed) against 8 December (Tue, 8 days), not 14 December (2 days)")
check(ce.week_before(D[:3]) == 1, "14 December (Mon) against 8 December (6 days)")
check(ce.week_before(["2026-12-01", "2026-12-03", "2026-12-09"]) == 1, "two reports equally near 7 days: the newer")
check(ce.week_before(["2026-11-24", "2026-12-08"]) is None and ce.week_before(["2026-12-08"]) is None and ce.week_before([]) is None,
      "no report 6 to 8 days earlier: no weekly change")

# ================================================================ 2. percentile: one reading a week, over calendar years
# Tuesdays 2021-11-30 ... 2026-12-08, then Monday 14 and Wednesday 16 December 2026. Latest 20.
# 3Y window: after 2023-12-16. Tuesdays 2023-12-19 ... 2026-12-08 are 1,085 days = 155 weeks apart: 156, plus the last week = 157.
# 5Y window: after 2021-12-16. Tuesdays 2021-12-21 ... 2026-12-08 are 1,813 days = 259 weeks apart: 260, plus the last week = 261.
tuesdays = [dt.date(2021, 11, 30) + dt.timedelta(days=7 * i) for i in range(263)]
check(tuesdays[-1] == dt.date(2026, 12, 8), "fixture ends on 8 December 2026")
high_3y = set(tuesdays[-20:-10])                        # 10 readings above the latest inside 3 years
high_5y = high_3y | set(tuesdays[10:40])                # and 30 more between 3 and 5 years ago
pts = [(d.isoformat(), 30.0 if d in high_5y else 10.0) for d in tuesdays] + [("2026-12-14", 30.0), ("2026-12-16", 20.0)]
# at or below 20: 157 - 10 = 147 -> 93.63%; 261 - 40 = 221 -> 84.67%. The report of the 14th (30) is not the week's last: not counted
check(ce.percentile(pts, 3) == 93.6, f"3Y percentile 147 / 157 = 93.6 ({ce.percentile(pts, 3)})")
check(ce.percentile(pts, 5) == 84.7, f"5Y percentile 221 / 261 = 84.7 ({ce.percentile(pts, 5)})")
check(ce.percentile(pts[:-1], 3) == 100.0, "on the 14th that report was the latest, and tied with the highs")
check(ce.percentile(pts[4:], 5) is None and ce.percentile(pts[4:], 3) == 93.6, "history starting 12 days into the window: no 5Y percentile, 3Y stands")
check(ce.percentile(pts[:-1] + [("2026-12-16", None)], 3) is None and ce.percentile([], 3) is None, "a blank latest has no percentile")
check(ce.percentile(pts[:150] + pts[170:], 3) is None, "20 missing weeks of 157: under 90% covered, blank")

# ================================================================ 3. the table, on the CFTC's own figures
ES = [tff("13874A", "2026-12-08", 2157493, (269000, 497878), (1200000, 270119), (170000, 1010626)),
      tff("13874A", "2026-12-14", 2520349, (284137, 442514), (1120850, 220975), (165493, 1063525)),
      tff("13874A", "2026-12-16", 2648405, (285988, 462272), (1123758, 232881), (172743, 1068556))]
TEN = [tff("043602", "2026-12-08", 6313842, (500000, 3117385), (3500000, 275015), (100000, 711228)),
       tff("043602", "2026-12-16", 6315217, (561000, 3100222), (3469669, 275015), (150422, 711228))]
out = ask("tff_positions", {}, {FUT: ES + TEN})
check_as_of("tff_positions", out, "2026-12-16", "report of 16 December")
row = {r["code"]: r for r in out["results"]}
es, ten = row["13874A"], row["043602"]
# leveraged 285,988 - 462,272 = -176,284; / 2,648,405 = -6.656%. Asset managers 890,877 = 33.638%. Dealers -895,813 = -33.825%
check((es["oi"], es["lev_net"], es["am_net"], es["dealer_net"]) == (2648405, -176284, 890877, -895813), f"net = long - short ({es})")
check((es["lev_pct_oi"], es["am_pct_oi"], es["dealer_pct_oi"]) == (-6.66, 33.64, -33.82), f"net / open interest x 100 ({es})")
# against 8 December: leveraged -228,878 -> +52,594; share -10.609% -> +3.95 pp. The report of the 14th is not a week ago
check((es["week_ago"], es["lev_chg_1w"], es["am_chg_1w"]) == ("2026-12-08", 52594, -39004), f"1W change from 8 December ({es})")
check(es["lev_chg_1w_pp"] == 3.95, f"-6.656 - (-10.609) = +3.95 pp ({es['lev_chg_1w_pp']})")
check(all(es[f"{t}_pctl_{y}y"] is None for t in ("lev", "am", "dealer") for y in (3, 5)), "eight days of history: no percentile")
check((ten["lev_net"], ten["lev_pct_oi"], ten["lev_chg_1w"]) == (-2539222, -40.21, 78163), f"10-year leveraged funds ({ten})")
check([r["contract"] for r in out["results"]] == ["10Y T-note", "E-mini S&P 500"], "markets in curve order, then equity indices")
PINNED = [("134741", "rates"), ("042601", "rates"), ("044601", "rates"), ("043602", "rates"), ("043607", "rates"), ("020601", "rates"), ("020604", "rates"),
          ("13874A", "equity"), ("209742", "equity"), ("239742", "equity"), ("099741", "fx"), ("097741", "fx"), ("096742", "fx"), ("090741", "fx"),
          ("232741", "fx"), ("092741", "fx"), ("095741", "fx"), ("133741", "crypto"), ("146021", "crypto")]
check([(m.code, m.group) for m in ce.markets("tff")] == PINNED, "contract market codes as published by the CFTC, each in its group")
check(out["status"] == "partial" and any("SOFR 3-month (134741)" in n for n in out["notes"]), "contracts the CFTC sent nothing for are named")
check("spread positions are in neither side" in out["notes"][0] and "TFF-Futures-Only/gpe5-46if" in out["sources"][0]["url"], "definition and dataset")
u = out["_urls"][0]
check(len(out["_urls"]) == 1 and all(f"'{m.code}'" in u for m in ce.markets("tff")) and "'2015-01-01'" in u, f"one request by contract code ({u[:120]})")

# percentiles through the views, on the weeks counted in section 2. Leveraged long is 200 and short 0 throughout; open interest is
# 1,000 (20%) on 16 December, 2,000 (10%) in ordinary weeks and 500 (40%) in the marked ones, so net alone would tie every week
YEARS = [tff("13874A", d.isoformat(), 500 if d in high_5y else 2000, (200, 0), (0, 0), (0, 200)) for d in tuesdays] + [
    tff("13874A", "2026-12-14", 500, (200, 0), (0, 0), (0, 200)), tff("13874A", "2026-12-16", 1000, (200, 0), (0, 0), (0, 200))]
out = ask("tff_positions", {"group": "equity"}, {FUT: YEARS})
es = out["results"][0]
check((es["lev_pct_oi"], es["lev_pctl_3y"], es["lev_pctl_5y"]) == (20.0, 93.6, 84.7), f"net/OI ranked over 3 and over 5 years, each in its column ({es})")
# dealers mirror it at -20%: at or below are the marked weeks (-40%) and the latest itself: 11 / 157 = 7.0%, 41 / 261 = 15.7%
check((es["dealer_pctl_3y"], es["dealer_pctl_5y"], es["am_pctl_3y"]) == (7.0, 15.7, 100.0), f"dealers short: a low percentile; a flat group ties at 100 ({es})")
out = ask("cot_history", {"range": "5Y"}, {FUT: YEARS})
check("3Y percentile: Leveraged funds 94, Asset managers 100, Dealers 7" in out["layout"]["annotations"][0]["text"], f"the chart's note is the 3Y rank ({out['layout']['annotations']})")
check(out["summary"]["lev"]["pctl_5y"] == 84.7 and out["data"][0]["x"][0] == "2021-12-21", "5Y rank in the summary; the line starts inside five years")

# currencies and CME crypto. Euro and ether of 16 December are the CFTC's figures (the other rows are made up): euro leveraged funds
# 109,554 - 188,778 = -79,224 of 846,693 = -9.357%, asset managers 484,796 - 242,977 = +241,819 = 28.560%; ether 6,291 - 6,381 = -90 = -0.364%
FX = [tff("099741", "2026-12-08", 830000, (120000, 201580), (440000, 198512), (50000, 300000)),
      tff("099741", "2026-12-16", 846693, (109554, 188778), (484796, 242977), (50000, 300000)),
      tff("097741", "2026-12-16", 300000, (90000, 30000), (1, 1), (1, 1))]
COIN = [tff("146021", "2026-12-08", 24000, (9000, 9836)), tff("146021", "2026-12-16", 24709, (6291, 6381)), tff("133741", "2026-12-16", 20000, (5000, 9000))]
out = ask("tff_positions", {"group": "fx"}, {FUT: FX + COIN + ES})
eur, jpy = out["results"]
check((eur["contract"], eur["code"], jpy["code"]) == ("Euro", "099741", "097741"), "currencies only, euro first")
check((eur["lev_net"], eur["lev_pct_oi"], eur["lev_chg_1w"]) == (-79224, -9.36, 2356), f"euro, leveraged funds ({eur})")
check((eur["am_net"], eur["am_pct_oi"], eur["am_chg_1w"]) == (241819, 28.56, 331), f"euro, asset managers ({eur})")
check(jpy["lev_pct_oi"] == 20.0 and jpy["lev_chg_1w"] is None, "long yen futures = long the yen; no earlier report, no change")
check(any("long the named currency" in n and "over the counter" in n for n in out["notes"]) and not any("offshore" in n for n in out["notes"]), "OTC currency trading is outside this report, and said")
out = ask("tff_positions", {"group": "crypto"}, {FUT: FX + COIN + ES})
btc, eth = out["results"]
check((btc["lev_pct_oi"], eth["lev_net"], eth["lev_pct_oi"], eth["lev_chg_1w"]) == (-20.0, -90, -0.36, 746), f"bitcoin then ether ({btc}, {eth})")
check(any("offshore exchanges are outside this report" in n and "micro contracts" in n and "not shown here" in n for n in out["notes"])
      and not any("named currency" in n for n in out["notes"]), "offshore crypto is outside the report; micro contracts are in it but not on the card")
for group, codes in (("fx", FX), ("crypto", COIN)):
    text = " ".join(ask("tff_positions", {"group": group, "basis": "combined"}, {COMB: codes})["notes"])
    check("Futures + options" in text and "futures only" not in text.lower(), f"{group}, combined: no note says futures only ({text})")
out = ask("tff_positions", {"group": "equity"}, {FUT: FX + COIN + ES})
check(not any("outside this report" in n for n in out["notes"]) and len(out["results"]) == 1, "index futures carry neither scope note")
out = ask("cot_history", {"code": "146021"}, {FUT: COIN})
check(out["data"][0]["y"] == [-3.48, -0.36] and any("offshore" in n for n in out["notes"]), "ether history: -836 / 24,000 = -3.48%")

# futures only and combined: separate datasets, caches and sources, never one in the other's place
fresh()
comb = [tff("13874A", "2026-12-16", 3825777, (300000, 473222), (1100000, 211007), (200000, 1094960))]
with serve({FUT: ES, COMB: comb}) as rec:
    fut_out = C.dispatch("tff_positions", {"group": "equity", "today": TODAY})
    comb_out = C.dispatch("tff_positions", {"group": "equity", "basis": "combined", "today": TODAY})
    again = C.dispatch("tff_positions", {"group": "equity", "today": TODAY})
check((fut_out["results"][0]["lev_pct_oi"], comb_out["results"][0]["lev_pct_oi"], again["results"][0]["lev_pct_oi"]) == (-6.66, -4.53, -6.66),
      "each basis keeps its own figures (-173,222 / 3,825,777 = -4.53%)")
check(comb_out["sources"][0]["url"].endswith("TFF-Combined/yw9f-hn96") and "futures + options" in comb_out["convention"], "combined names its own dataset")

# a contract missing from the newest report keeps its own date, and the note says so; the as-of is the newest report
out = ask("tff_positions", {"group": "rates"}, {FUT: TEN[:1] + [tff("042601", "2026-12-14", 1000, (1, 2))]})
check_as_of("tff_positions", out, "2026-12-14", "report of 14 December")
check(any("Not in the 2026-12-14 report" in n and "10Y T-note (2026-12-08)" in n for n in out["notes"]), f"the older contract is named ({out['notes']})")

# boundary: a missing side or open interest is blank, never zero; an impossible figure is blanked and named
bad = [tff("13874A", "2026-12-16", 1000, (300, None), (1500, 200), (0, 100)), tff("209742", "2026-12-16", 0, (10, 20)),
       {"report_date_as_yyyy_mm_dd": "n/a", "cftc_contract_market_code": "13874A"}]
out = ask("tff_positions", {"group": "equity"}, {FUT: bad})
es, nq = out["results"]
three = ask("tff_positions", {"group": "equity"}, {FUT: [tff("13874A", "2026-12-16", 100, (300, 300), (300, 300), (300, 300))]})
check(sum(n.count("E-mini S&P 500 2026-12-16") for n in three["notes"]) == 1, f"one report with six bad figures is named once ({three['notes']})")
other = ask("tff_positions", {"group": "rates"}, {FUT: bad + TEN})
check(not any("left blank: E-mini" in n for n in other["notes"]), f"another market's blanked figure is not this table's ({other['notes']})")
check(es["lev_net"] is None and es["lev_pct_oi"] is None, "no short side: no net")
check(es["am_net"] is None and any("above open interest left blank: E-mini S&P 500 2026-12-16" in n for n in out["notes"]), f"1,500 long of 1,000 open: blank ({out['notes']})")
check((es["dealer_net"], es["dealer_pct_oi"]) == (-100, -10.0), "a reported zero counts")
check(nq["oi"] is None and nq["lev_net"] == -10 and nq["lev_pct_oi"] is None, "no open interest: net stands, share blank")

part = ask("tff_positions", {"group": "equity"}, {FUT: ES + [tff("209742", "2026-12-16", 10, (1, 2)), tff("239742", "2026-12-16", 10, (1, 2))]})
check(part["status"] == "ok" and not any("SOFR" in n for n in part["notes"]), f"contracts missing elsewhere do not make this table partial ({part['notes']})")
check(failed(C.dispatch, "tff_positions", {"today": "abc"})[0] == "input", "a date that is none is an input error")
fresh()
with serve({FUT: ES}) as rec:
    text_day = C.dispatch("tff_positions", {"group": "equity", "today": "2026-12-18"})
    check(text_day["as_of"] == "2026-12-16" and rec.calls == 1, "a date given as text works")

# commodities, disaggregated report. WTI of 16 December as the CFTC gives it: managed money 142,987 - 143,632 = -645 of 1,832,155 = -0.035%;
# producers 651,349 - 258,481 = +392,868 = 21.443%; swap dealers 144,297 - 575,040 = -430,743 = -23.510%. Other rows are made up
OIL = [dis("067651", "2026-12-08", 1850000, (140000, 145920), (650000, 264551), (140000, 584028)),
       dis("067651", "2026-12-14", 1840000, (1, 2), (3, 4), (5, 6)),
       dis("067651", "2026-12-16", 1832155, (142987, 143632), (651349, 258481), (144297, 575040))]
GOLD = [dis("088691", "2026-12-14", 400000, (150000, 50000), (10000, 90000), (20000, 120000))]
CORN = [dis("002602", "2026-12-08", 1000000, (200000, 300000), (400000, 500000), (150000, 50000))]
out = ask("disagg_positions", {}, {DFUT: OIL + GOLD + CORN})
check_as_of("disagg_positions", out, "2026-12-16", "WTI of 16 December")
wti = out["results"][0]
check([(r["code"], r["group"]) for r in out["results"]] == [("067651", "Energy"), ("088691", "Metals"), ("002602", "Agriculture")], "energy, metals, agriculture")
check((wti["oi"], wti["mm_net"], wti["prod_net"], wti["swap_net"]) == (1832155, -645, 392868, -430743), f"net by group ({wti})")
check((wti["mm_pct_oi"], wti["prod_pct_oi"], wti["swap_pct_oi"]) == (-0.04, 21.44, -23.51), f"net / open interest x 100 ({wti})")
check((wti["mm_chg_1w"], wti["prod_chg_1w"], wti["swap_chg_1w"], wti["week_ago"]) == (5275, 7419, 13285, "2026-12-08"), f"against 8 December ({wti})")
check("Disaggregated-Futures-Only/72hh-3qpy" in out["sources"][0]["url"] and "'067651'" in out["_urls"][0] and "067411" not in out["_urls"][0], "its own dataset, NYMEX WTI")
check(any("Gold (2026-12-14), Corn (2026-12-08)" in n for n in out["notes"]) and any("ICE's WTI contract" in n for n in out["notes"]), f"older contracts and scope ({out['notes']})")
out = ask("disagg_positions", {"group": "metals", "basis": "combined"}, {DCOMB: GOLD})
check_as_of("disagg_positions", out, "2026-12-14", "gold, combined")
check((out["results"][0]["mm_pct_oi"], out["results"][0]["swap_pct_oi"]) == (25.0, -25.0) and out["sources"][0]["url"].endswith("Disaggregated-Combined/kh3c-gbw2")
      and not any("WTI" in n for n in out["notes"]), "metals from the combined dataset, without the oil note")
check([(m.code, m.group) for m in ce.markets("disagg")] == [
    ("067651", "energy"), ("023651", "energy"), ("111659", "energy"), ("022651", "energy"), ("088691", "metals"), ("084691", "metals"), ("085692", "metals"),
    ("002602", "agri"), ("005602", "agri"), ("001602", "agri"), ("057642", "agri")], "contract market codes as published by the CFTC")
out = ask("cot_history", {"code": "067651"}, {DFUT: OIL})
check([t["name"] for t in out["data"]] == ["Managed money  -0.04%", "Producers and merchants  +21.4%", "Swap dealers  -23.5%"] and out["as_of"] == "2026-12-16",
      f"the chart reads the report the contract is in ({[t['name'] for t in out['data']]})")

check(any("ICE's WTI" in n for n in out["notes"]) and not any("Henry Hub" in n for n in out["notes"]), "WTI history: the WTI note only")
GAS = [dis("023651", "2026-12-16", 1511518, (100000, 338685), (60000, 28735), (231072, 26754))]
out = ask("cot_history", {"code": "023651"}, {DFUT: GAS})
check(any("cash-settled Henry Hub contracts, on ICE" in n for n in out["notes"]) and not any("WTI" in n for n in out["notes"]), "gas history: the Henry Hub note only")
out = ask("disagg_positions", {"group": "energy"}, {DFUT: OIL + GAS})
check(sum("not shown here" in n for n in out["notes"]) == 2 and any("Selected contracts" in n for n in out["notes"]), "energy table: both notes, and that it is a selection")
check({m.code: m.label for m in ce.MARKETS} == {
    "134741": "SOFR 3-month", "042601": "2Y T-note", "044601": "5Y T-note", "043602": "10Y T-note", "043607": "Ultra 10Y T-note",
    "020601": "30Y T-bond", "020604": "Ultra T-bond", "13874A": "E-mini S&P 500", "209742": "E-mini Nasdaq-100", "239742": "E-mini Russell 2000",
    "099741": "Euro", "097741": "Japanese yen", "096742": "British pound", "090741": "Canadian dollar", "232741": "Australian dollar",
    "092741": "Swiss franc", "095741": "Mexican peso", "133741": "CME bitcoin", "146021": "CME ether", "067651": "WTI crude",
    "023651": "Natural gas (Henry Hub)", "111659": "RBOB gasoline", "022651": "Heating oil (ULSD)", "088691": "Gold", "084691": "Silver",
    "085692": "Copper", "002602": "Corn", "005602": "Soybeans", "001602": "Wheat (Chicago SRW)", "057642": "Live cattle"}, "every contract under its own name")
fresh()                                                                       # both reports from one cache folder: never one in the other's place
with serve({FUT: ES, DFUT: OIL}):
    pair = [C.dispatch(v, {"today": TODAY}) for v in ("tff_positions", "disagg_positions", "tff_positions")]
check([[r["code"] for r in p["results"]] for p in pair] == [["13874A"], ["067651"], ["13874A"]], "each report keeps its own cache")

# ================================================================ 4. the history chart
out = ask("cot_history", {"range": "1Y"}, {FUT: [tff("13874A", "2024-01-02", 1000, (900, 100)), tff("13874A", "2026-06-02", 1000, (100, 200))] + ES})
check_as_of("cot_history", out, "2026-12-16", "E-mini S&P 500")
lev = out["data"][0]
check(lev["name"] == "Leveraged funds  -6.7%" and [t["name"].split("  ")[0] for t in out["data"]] == ["Leveraged funds", "Asset managers", "Dealers"], f"one line per group ({lev['name']})")
# 2024 is outside 1Y; 2 June -> 8 December is over 21 days without a report: the line breaks instead of joining them
check(lev["x"] == ["2026-06-02", "2026-12-08", "2026-12-08", "2026-12-14", "2026-12-16"] and lev["y"] == [-10.0, None, -10.61, -6.28, -6.66], f"net / OI by report date ({lev['x']}, {lev['y']})")
lo, hi = out["layout"]["yaxis"]["range"]
check(lo < -40 and 33.64 < hi < 60, f"every line inside the axis, room for the note below ({lo}, {hi})")
check(out["summary"]["open_interest"] == 2648405 and out["summary"]["am"]["net"] == 890877 and out["contract"] == "E-mini S&P 500", "summary of the latest report")
check(out["controls"] == {"freq": "semiweekly", "ranges": ["1Y", "3Y", "5Y", "10Y"], "range": "1Y"} and out["units"]["pct_oi"] == "%", "controls and units")
out = ask("cot_history", {"code": "043602", "basis": "combined"}, {COMB: TEN[:1]})
check_as_of("cot_history", out, "2026-12-08", "10-year, combined")
check(out["data"][0]["y"] == [-41.45] and "10Y T-note · futures + options" in out["layout"]["annotations"][0]["text"], "(500,000 - 3,117,385) / 6,313,842 = -41.45%")

# ================================================================ 5. refusals
for params in ({"group": "bonds"}, {"basis": "both"}, {"bogus": "1"}):
    refused("tff_positions", params, "input")
    refused("disagg_positions", params, "input")
refused("tff_positions", {"group": "energy"}, "input")
refused("disagg_positions", {"group": "fx"}, "input")
for params in ({"code": "067411"}, {"range": "2Y"}, {"basis": "x"}):
    refused("cot_history", params, "input")
for body, what in (("html_body", "a web page"), ({"error": True, "message": "No such column"}, "an error object"), ([], "no rows"), ("http5xx", "HTTP 5xx"),
                   ([tff("13874A", "2026-12-16", 10, (1, 2))] * ce.LIMIT, "an answer cut at the row limit")):
    fresh()
    with no_retry_delays(), serve({FUT: body}):
        kind, msg = failed(C.dispatch, "tff_positions", {"today": TODAY})
    check(kind in K.RETRYABLE_KINDS and "Traceback" not in msg, f"{what}: an upstream error ({kind}: {msg[:80]})")
fresh()
with serve({FUT: ES}):
    kind, msg = failed(C.dispatch, "cot_history", {"code": "042601", "today": TODAY})
check(kind == "upstream" and "2Y T-note (042601)" in msg, f"a contract without rows is an error, not an empty chart ({kind}: {msg})")

# ================================================================ 6. widgets, units and places
xw = xwidgets.widgets()
tab = xw["x_tff_positions"]
cols = {c["field"]: c for c in tab["data"]["table"]["columnsDefs"]}
check(set(cols) == set(row["13874A"]), f"the table declares exactly the columns of a row ({set(cols) ^ set(row['13874A'])})")
unit = {"net": "count", "pct_oi": "percent", "chg_1w": "count", "chg_1w_pp": "pp", "pctl_3y": "score", "pctl_5y": "score"}
check(all(cols[f"{t}_{k}"]["unit"] == v for t in ("lev", "am", "dealer") for k, v in unit.items()) and cols["oi"]["unit"] == "count", "every number column carries its unit")
check(all(K.column_unit("tff_positions", f) for f, c in cols.items() if c["cellDataType"] == "number"), "and its declared convention")
chart = xw["x_cot_history"]
check(tab["titleParam"] == "group" and {o["value"] for o in tab["params"][0]["options"]} == {"all", "rates", "equity", "fx", "crypto"}, "the table's title names its market group")
check(chart["titleParam"] == "code" and {o["value"]: o["label"] for o in chart["params"][0]["options"]}["13874A"] == "E-mini S&P 500 (13874A)",
      "the chart's title names its contract")
check(all(" · " not in o["label"] for o in chart["params"][0]["options"]), "the page cuts a title before ' · ': no label has one")
check(len(ce.BY_CODE) == len(ce.MARKETS) and "067411" not in ce.BY_CODE, "each contract code once; never ICE WTI")
dtab = xw["x_disagg_positions"]
dcols = {c["field"]: c for c in dtab["data"]["table"]["columnsDefs"]}
check(set(dcols) == set(wti) and all(dcols[f"{t}_{k}"]["unit"] == v for t in ("mm", "prod", "swap") for k, v in unit.items()), "commodity table: the columns of a row, with units")
check(all(K.column_unit("disagg_positions", f) for f, c in dcols.items() if c["cellDataType"] == "number"), "and their conventions")
check({o["value"] for o in dtab["params"][0]["options"]} == {"all", "energy", "metals", "agri"} and dtab["titleParam"] == "group", "its market groups")
check(C.static_sources("disagg_positions", {})[0]["url"].endswith("72hh-3qpy") and C.static_sources("cot_history", {"code": "088691"})[0]["url"].endswith("72hh-3qpy"), "commodity sources")
for name in ("tff_positions", "disagg_positions", "cot_history"):
    check(all(s["name"] == "CFTC" and s["url"].startswith("https://publicreporting.cftc.gov/") for s in C.static_sources(name, {})), f"{name}: sources known without fetching")
check(C.static_sources("cot_history", {"basis": "combined"})[0]["url"].endswith("yw9f-hn96"), "static source follows the basis")


def eps(did, name):
    t = next(t for t in next(d for d in L.DASHBOARDS if d["id"] == did)["tabs"] if t["name"] == name)
    return [s["ep"] if isinstance(s, dict) else s for s in t["auto"]]


check(eps("futures", "Positioning (COT)")[-2:] == ["x:tff_positions", "x:cot_history"]
      and eps("crypto", "Board")[-5:] == ["x:tff_positions", "x:cot_history", "x:crypto_perps", "x:stablecoin_supply", "x:onchain_history"]
      and eps("rates", "United States")[-2:] == ["x:tff_positions", "x:tips_curve"]
      and eps("fx", "Forwards, Vol & Positioning")[-3:] == ["x:tff_positions", "x:cot_history", "x:fx_carry"],
      "last on their tabs, only later cards after them, so the ids of the cards before them do not move")
check(all(eps(*t)[-2:] == ["x:disagg_positions", "x:cot_history"] for t in (("commodities", "Positioning"), ("agri", "Markets")))
      and eps("energy", "Oil")[-3:] == ["x:disagg_positions", "x:cot_history", "x:oil_scorecard"] and eps("energy", "Natural Gas & LNG")[-1] == "x:cot_history",
      "commodity positions last on their tabs, only later cards after them")
done("test_cot_engine")
