"""C5: every number column of every /x/* view declares its unit and convention (contract.COLUMNS, closed unit list), and
the data-meaning fixes of the agent audit (E5, E6, E8, E9, E10, E12, total-return basis), each with a hand-computed case."""

from _common import check, done

import columns
import composite as C
import xwidgets
from composite.core import contract as K

# ---- the registry: shape, closed units, real views
check(K.UNITS == ("tonnes_per_day", "mn_tonnes", "pct", "fraction", "bp", "x", "usd", "usd_bn", "ccy", "ccy_bn", "index", "count", "days", "years", "ratio", "date", "text"),
      "the closed unit list")
check(set(K.UNIT_MEANING) == set(K.UNITS), "every unit has its meaning written out")
bad = [(v, c, d) for v, cols in K.COLUMNS.items() for c, d in cols.items()
       if not (isinstance(d, tuple) and len(d) == 2 and d[0] in K.UNITS and (d[1] is None or (isinstance(d[1], str) and d[1].strip())))]
check(not bad, f"every entry is (unit from the list, convention text or None): {bad[:5]}")
check(set(K.COLUMNS) <= set(C.ROUTES), f"every declared view is a route: {sorted(set(K.COLUMNS) - set(C.ROUTES))}")
check(K.column_unit("comps", "mcap_usd") == K.COLUMNS["comps"]["mcap_usd"] and K.column_unit("comps", "nope") is None
      and K.column_unit("nope", "x") is None, "column_unit looks a column up, None when undeclared")

# ---- lint: every number column of every /x/* table (the widget schemas the page and the agent read) is declared
xw = xwidgets.widgets()
num_cols, missing, seen_views = 0, [], set()
for wid, w in xw.items():
    view = str(w.get("endpoint") or "").split("/x/")[-1]
    for c in (((w.get("data") or {}).get("table") or {}).get("columnsDefs") or []):
        if c.get("cellDataType") != "number":
            continue
        num_cols += 1
        seen_views.add(view)
        if K.column_unit(view, c["field"]) is None:
            missing.append(f"{view}.{c['field']}")
check(not missing, f"undeclared number columns: {missing}")
check(num_cols >= 195 and len(seen_views) >= 21, f"the lint saw the /x/* number columns ({num_cols} in {len(seen_views)} views)")

# ---- the registry agrees with what each table's format already says (a fraction is never declared percent, or back)
FORMAT_UNIT = {"fraction": "fraction", "percent": "pct", "bp": "bp", "x": "x"}
X_KIND_UNIT = {"tonnes/day": "tonnes_per_day", "USD bn": "usd_bn", "USD mn": "usd", "count": "count", "shares mn": "count", "days": "days", "ccy": "ccy", "ccy mn": "ccy", "index": "index", "per100": "usd"}
clash = []
for wid, w in xw.items():
    view = str(w.get("endpoint") or "").split("/x/")[-1]
    for c in (((w.get("data") or {}).get("table") or {}).get("columnsDefs") or []):
        if c.get("cellDataType") != "number" or not K.column_unit(view, c["field"]):
            continue
        unit = K.column_unit(view, c["field"])[0]
        fmt = columns.format_unit(c)
        x_kind = columns.X_UNITS.get(wid, {}).get(c["field"])
        want = FORMAT_UNIT.get(fmt) if fmt else X_KIND_UNIT.get(x_kind)
        if want and unit != want:
            clash.append(f"{view}.{c['field']}: declared {unit}, table format says {fmt or x_kind}")
check(not clash, f"registry and table formats agree: {clash}")

# ---- coverage: views with a table are declared; the rest answer charts or text (listed, not silently skipped)
tables = {v for v in seen_views}
undeclared_tables = sorted(tables - set(K.COLUMNS))
check(not undeclared_tables, f"every view with number columns has a COLUMNS entry: {undeclared_tables}")
declared_cols = sum(len(c) for c in K.COLUMNS.values())
print(f"units coverage: {num_cols} table number columns in {len(tables)} views, all declared; "
      f"{declared_cols} declared columns in {len(K.COLUMNS)} views; {len(set(C.ROUTES) - set(K.COLUMNS))} routes answer charts or text only")



def numeric_cols(rows):
    """Number columns that hold a value in an answer's rows (keys starting with _ are page hints, not columns)."""
    return {k for r in rows if isinstance(r, dict) for k, v in r.items()
            if not k.startswith("_") and isinstance(v, (int, float)) and not isinstance(v, bool)}


def all_declared(view, rows):
    left = sorted(c for c in numeric_cols(rows) if K.column_unit(view, c) is None)
    check(not left, f"{view}: every number column in the fixture answer is declared ({left})")


def fresh():
    C._cache.clear(); C._backoff.clear(); C._neg.clear()


# ---- E5 / E6: country monitor. OECD unemployment arrives as a fraction (the provider divides OBS_VALUE by 100: 4.4% ->
# 0.044), carried with its series id, its month and the day the series was retrieved; declared fraction, never rescaled.
import composite.macro.views as V  # noqa: E402

UNE = {"United States": [["2026-09-01", 0.043], ["2026-10-01", 0.044]], "Japan": [["2026-10-01", 0.025]], "_retrieved": "2026-12-07"}
GDP = {"United States": [["2025-07-01", 100.0], ["2025-10-01", 100.5], ["2026-01-01", 101.0], ["2026-04-01", 101.5], ["2026-07-01", 102.0]]}
saved = {k: getattr(C, k) for k in ("_oecd_all", "_eurostat_latest", "_imf_cpi", "_policy_series", "global_yields")}
monitor = V.MONITOR
try:
    C._oecd_all = lambda path, start: GDP if path.endswith("real") else UNE
    C._eurostat_latest = lambda kind: {}
    C._imf_cpi = lambda keys, start: {"united_states": [["2026-10-01", 3.1]]}
    C._policy_series = lambda: {"US": [("2026-11-19", 3.625)]}
    C.global_yields = lambda **_: {"results": [{"key": "united_states", "m3": 3.70, "y10": 4.40, "as_of": "2026-11-21", "freq": "daily"}]}
    V.MONITOR = ["united_states", "japan", "germany"]
    fresh()
    cm = C.dispatch("country_monitor", {})
finally:
    V.MONITOR = monitor
    for k, v in saved.items():
        setattr(C, k, v)
rows = {r["key"]: r for r in cm["results"]}
us, jp, de = rows["united_states"], rows["japan"], rows["germany"]
check(us["unemp"] == 0.044 and jp["unemp"] == 0.025 and K.column_unit("country_monitor", "unemp")[0] == "fraction",
      f"unemployment kept as the fraction the source sends (0.044 = 4.4%), declared fraction ({us['unemp']})")
check(round(us["cpi_yoy"], 6) == 0.031 and round(us["gdp_yoy"], 6) == 0.02 and us["policy"] == 3.625 and us["slope"] == 70,
      "growth and inflation as fractions, policy and yields in percent, slope in bp: each as declared")
check([K.column_unit("country_monitor", c)[0] for c in ("gdp_yoy", "cpi_yoy", "unemp", "policy", "m3", "y10", "slope")]
      == ["fraction", "fraction", "fraction", "pct", "pct", "pct", "bp"], "country monitor: unit per column")
check(us["unemp_series"] == "OECD DF_IALFS_UNE_M: United States, monthly, seasonally adjusted, all persons 15+"
      and jp["unemp_series"].startswith("OECD DF_IALFS_UNE_M: Japan,"), f"unemployment series id per row ({us.get('unemp_series')})")
check(us["unemp_m"] == "2026-10" and us["unemp_vintage"] == "2026-12-07" and jp["unemp_vintage"] == "2026-12-07",
      "unemployment month and the vintage (day the series was retrieved) per row")
check(de.get("unemp") is None and de.get("unemp_series") is None and de.get("unemp_vintage") is None, "no figure: no series id or vintage either")
all_declared("country_monitor", cm["results"])
check(all(K.column_unit("country_monitor", c) for c in ("unemp_series", "unemp_vintage", "unemp_m")), "the new columns are declared (text, date)")

# ---- E12: the calendar's Fed consensus is the upper bound of the target range; the policy path is the expected effective
# rate (near the range midpoint); the BIS policy rate is the midpoint. Each says so.
import datetime as dt  # noqa: E402

import econcal  # noqa: E402

CAL = [{"id": "1", "date": "2026-12-09 14:00", "country": "United States", "currency": "USD", "event": "Fed Interest Rate Decision",
        "importance": "High", "actual": "", "consensus": "3.75%", "previous": "4.00%", "revised_from": "", "vs_consensus": "", "time_note": ""},
       {"id": "2", "date": "2026-12-09 14:30", "country": "United States", "currency": "USD", "event": "Fed Chair Powell Speaks",
        "importance": "High", "actual": "", "consensus": "", "previous": "", "revised_from": "", "vs_consensus": "", "time_note": ""},
       {"id": "3", "date": "2026-12-09 08:30", "country": "United States", "currency": "USD", "event": "Initial Jobless Claims",
        "importance": "Medium", "actual": "", "consensus": "220K", "previous": "216K", "revised_from": "", "vs_consensus": "", "time_note": ""}]
saved_fetch = econcal.fetch_investing
try:
    econcal.fetch_investing = lambda start, end: [dict(r) for r in CAL]
    fresh()
    cal = econcal.calendar(day="2026-12-09", today=dt.date(2026, 12, 8))
finally:
    econcal.fetch_investing = saved_fetch
by_event = {r["event"]: r for r in cal["results"]}
check(by_event["Fed Interest Rate Decision"]["convention"] == econcal.FED_UPPER and "upper bound" in econcal.FED_UPPER.lower()
      and "midpoint" in econcal.FED_UPPER, f"the Fed decision row says upper bound, and how policy_path differs ({by_event['Fed Interest Rate Decision'].get('convention')})")
cal_cols = {c["field"]: c for c in xw["x_econ_calendar"]["data"]["table"]["columnsDefs"]}
for f in ("actual", "consensus", "previous", "revised_from"):
    check(cal_cols[f].get("word") == [{"field": "convention", "is": econcal.FED_UPPER, "text": "upper bound"}, {"field": "convention", "is": econcal.ECB_MAIN, "text": "main refinancing"}] and cal_cols[f].get("tipField") == "convention",
          f"the calendar prints 'upper bound' beside the Fed's {f}, and the whole basis on hover ({cal_cols[f]})")
check("policy_path" not in econcal.FED_UPPER, f"a basis shown to a reader names no view by its code ({econcal.FED_UPPER})")
check(by_event["Fed Chair Powell Speaks"]["convention"] == "" and by_event["Initial Jobless Claims"]["convention"] == "",
      "other rows carry no convention")
check(by_event["Fed Interest Rate Decision"]["consensus"] == "3.75%", "the consensus text itself is never changed")
# The ECB has three key rates; the calendar lists the deposit and the marginal lending rate by name, at the same minute. The
# decision lies between them, so it is the main refinancing rate: said only where the answer itself shows it.
def decided(*rows, country="Euro Zone", ccy="EUR", **ask):
    """The basis of each row of a day whose calendar lists (event, actual, previous[, time]) rows."""
    listed = [dict(CAL[1], id=str(i), date=f"2026-12-17 {(r + ('08:15',))[3]}", country=country, currency=ccy, event=r[0], actual=r[1], previous=r[2], importance="High" if "Decision" in r[0] else "Low")
              for i, r in enumerate(rows)]
    try:
        econcal.fetch_investing = lambda start, end: [dict(r) for r in listed]
        fresh()
        return {r["event"]: r["convention"] for r in econcal.calendar(day="2026-12-17", today=dt.date(2026, 12, 17), **ask)["results"]}
    finally:
        econcal.fetch_investing = saved_fetch
MRO, LOW, HIGH = ("ECB Interest Rate Decision", "2.90%", "2.65%"), ("Deposit Facility Rate", "2.75%", "2.50%"), ("ECB Marginal Lending Facility", "3.15%", "2.90%")
got = decided(MRO, LOW, HIGH)
check(got == {MRO[0]: econcal.ECB_MAIN, LOW[0]: "", HIGH[0]: ""} and "main refinancing rate" in econcal.ECB_MAIN and "deposit facility rate" in econcal.ECB_MAIN, f"the ECB decision is named, the rates that name themselves are not ({got})")
check(decided(MRO, LOW, HIGH, importance="high") == {MRO[0]: econcal.ECB_MAIN}, "also when a filter leaves only the decision on screen")
check(decided((MRO[0], "", "2.65%"), (LOW[0], "", "2.50%"), (HIGH[0], "", "2.90%"))[MRO[0]] == econcal.ECB_MAIN, "before the decision the previous rates tell")
for why, rows in (("alone", (MRO,)), ("without the lending rate", (MRO, LOW)), ("without the deposit rate", (MRO, HIGH)), ("equal to the deposit rate", ((MRO[0], "2.75%", "2.50%"), LOW, HIGH)),
                  ("contradicted by the previous rates", ((MRO[0], "2.90%", "2.50%"), LOW, HIGH)), ("beside rates of another time", (MRO, LOW + ("09:00",), HIGH + ("09:00",))), ("without figures", ((MRO[0], "", ""), LOW, HIGH))):
    check(decided(*rows)[MRO[0]] == "", f"an ECB decision {why} stays unnamed")
check(decided(("Interest Rate Decision", "6.00%", "5.50%"), ("Reverse REPO Rate", "3.35%", "3.35%"), ("Cash Reserve Ratio", "3.00%", "3.00%"), country="India", ccy="INR")["Interest Rate Decision"] == ""
      and decided(("BoE Interest Rate Decision", "4.00%", "4.00%"), country="United Kingdom", ccy="GBP")["BoE Interest Rate Decision"] == "", "a bank whose rate the source does not tell stays unnamed")
# what explains a figure names columns of its own table, so an export can carry it
for wid, w in xw.items():
    defs = (w["data"].get("table") or {}).get("columnsDefs") or []
    have = {c["field"] for c in defs}
    named = {f for c in defs for f in [*c.get("explains", []), *([c["tipField"]] if c.get("tipField") else []), *(x["field"] for x in ([c["word"]] if isinstance(c.get("word"), dict) else c.get("word", [])))]}
    check(named <= have, f"{wid}: explanations point at its own columns ({named - have})")
explained = {w: {c["field"] for c in xw[w]["data"]["table"]["columnsDefs"] if c.get("explains")} for w in ("x_country_monitor", "x_consensus", "x_bond_lookup", "x_econ_calendar", "x_board")}
check(explained == {"x_country_monitor": {"gdp_series", "hicp_series", "unemp_series", "unemp_vintage"}, "x_consensus": {"basis"}, "x_bond_lookup": {"risk_basis"}, "x_econ_calendar": {"time_note"}, "x_board": {"basis", "stale", "as_of", "note"}},
      f"hidden columns that say what a figure is are marked ({explained})")
check("upper bound" in K.column_unit("econ_calendar", "consensus")[1] and "midpoint" in K.column_unit("policy_path_table", "rate")[1]
      and "midpoint" in K.column_unit("policy_rates", "rate")[1] and "midpoint" in K.column_unit("country_monitor", "policy")[1],
      "registry: calendar consensus = upper bound; policy path = effective rate near the midpoint; BIS policy rate = midpoint")

# ---- E10: FINRA's reported `yield` vs our computed `ytm`; yield to call and to worst for callables. By hand: a 2-year 6%
# semiannual bond at 101.881 on a coupon date: 3 x (1 - 1.025^-4) / 0.025 + 100 / 1.025^4 = 101.881 -> YTM 5.000%.
# Callable at 100 in one year: 101.881 = 3 / v + 103 / v^2 -> v = (3 + sqrt(9 + 4 x 101.881 x 103)) / (2 x 101.881)
# = 1.020308 -> YTC = 2 x 0.020308 = 4.06%; YTW = min(5.000, 4.06) = 4.06%.
import bonds  # noqa: E402

BASE = {"coupon": 6.0, "price": 101.881, "maturity": "2028-01-15", "last_trade": "2026-01-15", "coupon_type": "Fixed Plain Vanilla", "yield": 4.07}
plain, call, nodate = dict(BASE, callable="no"), dict(BASE, callable="yes, from 2027-01-15"), dict(BASE, callable="yes")
bonds.enrich([plain, call, nodate], {})
check(abs(plain["ytm"] - 5.0) < 0.0005 and abs(call["ytm"] - 5.0) < 0.0005, f"YTM 5.000% ({plain['ytm']})")
check(plain["ytc"] is None and plain["ytw"] == plain["ytm"] and plain["ytw_basis"] == "to maturity (not callable)",
      f"a bullet: no call, yield to worst = YTM ({plain.get('ytc')}, {plain.get('ytw')}, {plain.get('ytw_basis')})")
check(abs(call["ytc"] - 4.06) <= 0.01 and abs(call["ytw"] - 4.06) <= 0.01 and call["ytw"] == call["ytc"],
      f"callable at 100 in 1 year: YTC 4.06%, YTW 4.06% ({call.get('ytc')}, {call.get('ytw')})")
check(call["ytw_basis"] == "to the 2027-01-15 call at 100" and call["yield"] == 4.07,
      f"the basis is named and FINRA's reported yield stays as reported ({call.get('ytw_basis')})")
check(nodate["ytc"] is None and nodate["ytw"] is None and "no call date" in nodate["ytw_basis"],
      f"callable with no call date: no YTC/YTW, and why ({nodate.get('ytw_basis')})")
disc = dict(BASE, price=98.0, callable="yes, from 2027-01-15")
bonds.enrich([disc], {})
check(disc["ytc"] > disc["ytm"] and disc["ytw"] == disc["ytm"] and disc["ytw_basis"].startswith("to maturity"),
      f"a discount callable: the worst is to maturity ({disc['ytm']}, {disc['ytc']})")
check(K.column_unit("bond_lookup", "yield")[1].startswith("FINRA's reported") and K.column_unit("bond_lookup", "ytm")[1].startswith("computed")
      and all(K.column_unit("bond_lookup", c)[0] == "pct" for c in ("yield", "ytm", "ytc", "ytw")), "registry: reported yield vs computed yields, all percent")

# ---- E9: G-spread against the par curve linearly interpolated at the bond's maturity, not the nearest tenor. By hand:
# 5Y 4.00%, 7Y 4.20%, a 6-year 5.35% bond at par (YTM 5.35%): benchmark 4.00 + 0.20 x (6.0014 - 5) / 2 = 4.100%, G = 125 bp.
six = {"coupon": 5.35, "price": 100.0, "maturity": "2032-06-15", "last_trade": "2026-06-15", "coupon_type": "Fixed Plain Vanilla", "callable": "no"}
bonds.enrich([six], {"2026-06-12": [(2.0, 3.8), (5.0, 4.0), (7.0, 4.2), (10.0, 4.4)]})
check(abs(six["ytm"] - 5.35) < 0.0005 and six["benchmark_yield"] == 4.1 and six["g_spread"] == 125.0,
      f"benchmark 4.10% interpolated between 5Y and 7Y, G-spread 125 bp ({six['benchmark_yield']}, {six['g_spread']})")
check(six["benchmark"] == "7Y" and "not the G-spread" in K.column_unit("bond_lookup", "benchmark")[1],
      "the nearest tenor (7Y; 7Y alone would give 115 bp) is kept for reference and declared as not the G-spread's benchmark")
check(six["g_basis"] == "interpolated at the maturity · earlier benchmark 2026-06-12 vs trade 2026-06-15", f"g_basis interpolated ({six['g_basis']})")
# beyond the curve (40Y bond, curve ends at 30Y): the 30Y yield, said so; never a silent flat extrapolation
far = {"coupon": 5.5, "price": 100.0, "maturity": "2066-06-15", "last_trade": "2026-06-15", "coupon_type": "Fixed Plain Vanilla", "callable": "no"}
bonds.enrich([far], {"2026-06-12": [(1 / 12, 4.3), (30.0, 4.8)]})
check(far["benchmark_yield"] == 4.8 and far["g_spread"] == 70.0 and "beyond the curve" in far["g_basis"] and "30Y" in far["g_basis"],
      f"40Y bond: vs the 30Y, labelled ({far['g_basis']})")
# a call a month away: YTC solved (no bracket blank); discount -> worst is maturity, premium -> worst is the call (negative)
SHORT = {"maturity": "2036-01-15", "last_trade": "2026-01-15", "coupon_type": "Fixed Plain Vanilla", "callable": "yes, from 2026-02-15"}
dsc, prm = dict(SHORT, coupon=5.0, price=80.0), dict(SHORT, coupon=8.0, price=108.0)
bonds.enrich([dsc, prm], {})
check(dsc["ytc"] is not None and dsc["ytc"] > 500 and dsc["ytw"] == dsc["ytm"], f"short call, discount: YTC ~582%, YTW = YTM ({dsc['ytc']}, {dsc['ytw']})")
check(prm["ytc"] is not None and prm["ytc"] < -60 and prm["ytw"] == prm["ytc"], f"short call, premium: YTW = YTC ~ -68.8% ({prm['ytc']})")
# end-to-end select() -> enrich(): select() sets call_date to plain ISO YYYY-MM-DD (not "from ...")
raw_finra = [
    {"issuer_name": "TEST CORP", "coupon_rate": 6.0, "price": 101.881, "maturity_date": "2028-01-15",
     "last_trade_date": "2026-01-15", "coupon_type": "Fixed Plain Vanilla", "last_sale_yield": 4.07,
     "is_callable": True, "call_date": "2027-01-15", "cusip": "037833100"},
    {"issuer_name": "TEST CORP", "coupon_rate": 6.0, "price": 101.881, "maturity_date": "2028-01-15",
     "last_trade_date": "2026-01-15", "coupon_type": "Fixed Plain Vanilla", "last_sale_yield": 5.00,
     "is_callable": False, "call_date": None, "cusip": "037833101"},
    {"issuer_name": "TEST CORP", "coupon_rate": 6.0, "price": 101.881, "maturity_date": "2028-01-15",
     "last_trade_date": "2026-01-15", "coupon_type": "Fixed Plain Vanilla", "last_sale_yield": 4.07,
     "is_callable": True, "call_date": None, "cusip": "037833102"},
]
kept_finra, _ = bonds.select(raw_finra, today=dt.date(2026, 1, 20))
bonds.enrich(kept_finra, {})
by_cusip = {r["cusip"]: r for r in kept_finra}
c_row, b_row, n_row = by_cusip["037833100"], by_cusip["037833101"], by_cusip["037833102"]
check(c_row["call_date"] == "2027-01-15" and abs(c_row["ytm"] - 5.0) < 0.0005
      and abs(c_row["ytc"] - 4.06) <= 0.01 and c_row["ytw"] == c_row["ytc"]
      and c_row["ytw_basis"] == "to the 2027-01-15 call at 100",
      f"select()->enrich() callable: YTM 5.000%, YTC/YTW 4.06% ({c_row.get('ytc')}, {c_row.get('ytw')}, {c_row.get('ytw_basis')})")
check(b_row["ytc"] is None and b_row["ytw"] == b_row["ytm"], "select()->enrich() bullet: ytc None, ytw = ytm")
check(n_row["ytc"] is None and n_row["ytw"] is None and "no call date" in n_row["ytw_basis"],
      "select()->enrich() callable without call_date: ytc/ytw None")
all_declared("bond_lookup", [plain, call, nodate, disc, six] + kept_finra)

# ---- E8 comps: one plausibility rule for every multiple: a real value is kept; blank only what cannot be right (not a
# finite number, a zero or negative denominator, or outside a band registered for a known source error), always with a
# note; and a 20% trimmed mean next to the median.
# By hand: [10, 12, 14, 16, 100] -> median 14; 20% trimmed: drop floor(0.2 x 5) = 1 at each end -> (12 + 14 + 16) / 3 = 14.0.
import composite.equity.comps as CM  # noqa: E402


def collect(fn):
    """(value, blank notes) of fn run as a request would run it."""
    r = C._collect(fn)
    return (r.value, list(r.blanked)) if isinstance(r, C.Partial) else (r, [])


st = {r["_stat"]: r for r in CM.peer_stats([{"pe": v} for v in (10, 12, 100, 14, 16)])}
check(st["median"]["pe"] == 14 and st["trimmed"]["pe"] == 14.0 and st["mean"]["pe"] == 30.4,
      f"median 14, 20% trimmed mean 14.0, mean 30.4 ({st['median']['pe']}, {st['trimmed']['pe']}, {st['mean']['pe']})")
check([r["_stat"] for r in CM.peer_stats([])] == ["median", "trimmed", "mean", "high", "low"], "the trimmed mean sits next to the median")
four = {r["_stat"]: r["pe"] for r in CM.peer_stats([{"pe": v} for v in (10, 20, 30, 60)])}
check(four["trimmed"] == 30.0, "fewer than five values: floor(0.2 x 4) = 0 trimmed, the plain mean (30)")
got_v, got_b = collect(lambda: [CM.multiple("pe", 900.0, "TINY"), CM.multiple("pe", -12.0, "LOSS"), CM.multiple("pb", 0.0, "ZERO"),
                                 CM.multiple("ev_sales", float("nan"), "NAN"), CM.multiple("fwd_pe", None, "NONE"),
                                 CM.multiple("ev_ebitda", 150.0, "HIGH"), CM.multiple("ev_ebitda", 350.0, "BAD")])
check(got_v == [900.0, None, None, None, None, 150.0, None], f"kept: P/E 900x, EV/EBITDA 150x; blank: negative, zero, NaN, missing, 350x ({got_v})")
check(got_b == ["P/E for LOSS left blank: earnings zero or negative (-12x)", "P/B for ZERO left blank: book value zero or negative (0x)",
                "EV/sales for NAN left blank: not a finite number", C.band_note("ev_ebitda", 350.0, "BAD")],
      f"one note per source error, none for a missing figure ({got_b})")
one = {"currency": "USD", "market_cap": 100e9, "enterprise_value": 110e9, "enterprise_to_ebitda": 150.0, "enterprise_to_revenue": 80.0,
       "price_to_book": 150.0}
ev_v, ev_b = collect(lambda: CM._ev_parts(one, "USD", {"USD": 1.0}, "HIGH"))
check((ev_v["ev_ebitda"], ev_v["ev_sales"], ev_v["pb"]) == (150.0, 80.0, 150.0) and not ev_b,
      f"EV/EBITDA 150x, EV/sales 80x, P/B 150x are real values: kept, no note ({ev_v['ev_ebitda']}, {ev_b})")
lev = {"currency": "USD", "market_cap": 10e9, "enterprise_value": 45e9, "enterprise_to_ebitda": 45.0}
e = CM._ev_parts(lev, "USD", {"USD": 1.0}, "LEV")      # net debt 45 - 10 = 35, EBITDA 45 / 45 = 1 -> 35.0x
check(abs(e["nd_ebitda"] - 35.0) < 1e-9, f"net debt / EBITDA 35x is kept (no cap at 30x) ({e['nd_ebitda']})")
neg = {"currency": "USD", "market_cap": 100e9, "enterprise_value": 110e9, "enterprise_to_ebitda": -8.0}
ev_v, ev_b = collect(lambda: CM._ev_parts(neg, "USD", {"USD": 1.0}, "NEG"))
check(ev_v["ev_ebitda"] is None and ev_v["nd_ebitda"] is None and ev_b == ["EV/EBITDA for NEG left blank: EBITDA zero or negative (-8x)"],
      f"negative EBITDA: EV/EBITDA blank with the note ({ev_b})")
check(all(K.column_unit("comps", f) for f in CM.COMP_FIELDS) and K.column_unit("comps", "mcap_usd")[0] == "usd_bn",
      "every comps figure is declared; market cap in USD billions (usd_bn)")

# ---- total-return basis: basis=price|total (default price, declared in the answer) for risk_stats, correlation and chart.
# By hand: closes 100 -> 102 with a 1.00 distribution on the day of the 102 close: price return 102 / 100 - 1 = 2.0%;
# total return, the distribution reinvested at the ex-date close (the Terminal's one convention, core/series.total_return):
# (102 + 1) / 100 - 1 = 3.00%.
import risk  # noqa: E402

T0 = dt.date(2026, 11, 2)                                     # a Monday: four weekdays
DAYS = [(T0 + dt.timedelta(days=i)).isoformat() for i in range(4)]
CLOSES = [100.0, 100.0, 102.0, 102.0]


def fake_history(syms, start, interval="1d"):
    h = C.PriceHistory({s: list(zip(DAYS, CLOSES if s == "AAA" else [50.0, 51.0, 50.5, 51.5])) for s in syms})
    h.divs = {"AAA": {DAYS[2]: 1.0}} if "AAA" in syms else {}
    return h


saved_r = C.history, C._fred
try:
    C.history = fake_history
    C._fred = lambda ids, start: ({"DGS3MO": [(DAYS[0], 4.0), (DAYS[-1], 4.0)]}, {})
    fresh()
    px = risk.risk_stats(symbols="AAA,^GSPC", benchmark="^GSPC", range="6M", freq="daily", today=T0 + dt.timedelta(days=5))
    fresh()
    tr = risk.risk_stats(symbols="AAA,^GSPC", benchmark="^GSPC", range="6M", freq="daily", basis="total", today=T0 + dt.timedelta(days=5))
finally:
    C.history, C._fred = saved_r
a_px, a_tr = px["results"][0], tr["results"][0]
check(px["basis"] == "price" and a_px["ret_1y"] == 2.0, f"default basis price: 100 -> 102 = 2.0% ({px.get('basis')}, {a_px['ret_1y']})")
check(tr["basis"] == "total" and a_tr["ret_1y"] == 3.0,
      f"basis total: (102 + 1) / 100 - 1 = 3.00% ({tr.get('basis')}, {a_tr['ret_1y']})")
check(px["results"][1]["ret_1y"] == tr["results"][1]["ret_1y"] == 3.0 and "^GSPC" in tr["convention"] and "price only" in tr["convention"],
      f"an index has no distributions: price return on both bases, and the answer says so ({tr['convention']})")
check("total return" in tr["convention"] and "price change" in px["convention"], "the convention names the basis")
check(any("reinvested" in x["detail"] for x in tr["sources"]) and not any("reinvested" in x["detail"] for x in px["sources"]),
      "the source line says which closes were used")
try:
    risk.risk_stats(symbols="AAA", basis="adjusted")
    check(False, "an unknown basis is refused")
except C.CompositeError as e:
    check(K.kind_of(e) == "input" and "price or total" in str(e), f"an unknown basis is an input error ({e})")
all_declared("risk_stats", tr["results"])

# correlation: a distribution moves only AAA's return on its ex-day; the answer declares its basis
try:
    C.history = lambda syms, start, interval="1d": _corr_hist(syms)
    DAYS12 = [(T0 + dt.timedelta(days=i)).isoformat() for i in range(20) if (T0 + dt.timedelta(days=i)).weekday() < 5]

    def _corr_hist(syms):
        base = [100.0 + (i % 3) for i in range(len(DAYS12))]
        h = C.PriceHistory({s: list(zip(DAYS12, base)) for s in syms})
        h.divs = {"AAA": {DAYS12[4]: 2.0}}
        return h
    fresh()
    c_px = risk.correlation(symbols="AAA,BBB", range="6M", freq="daily", today=T0 + dt.timedelta(days=21))
    fresh()
    c_tr = risk.correlation(symbols="AAA,BBB", range="6M", freq="daily", basis="total", today=T0 + dt.timedelta(days=21))
finally:
    C.history = saved_r[0]
check(c_px["basis"] == "price" and c_px["data"][0]["z"][0][1] == 1.0, "price basis: identical closes correlate at 1")
check(c_tr["basis"] == "total" and c_tr["data"][0]["z"][0][1] < 1.0 and "total return" in c_tr["layout"]["annotations"][0]["text"],
      f"total basis: AAA's distribution changes its returns, and the note says total return ({c_tr['data'][0]['z'][0][1]})")

# chart, view pct: the same 100 -> 102 with 1.00 on the 102 day; ^GSPC stays a price line on either basis
today = dt.date.today()
CD = [(today - dt.timedelta(days=n)).isoformat() for n in (12, 11, 10, 9)]


def fake_ohlc(symbol, start, interval):
    if symbol == "AAA":
        return [[d, c_, c_, c_, c_, 1000, 1.0 if d == CD[2] else None] for d, c_ in zip(CD, CLOSES)]
    return [[d, c_, c_, c_, c_, 1000, None] for d, c_ in zip(CD, [50.0, 51.0, 50.5, 51.5])]


saved_o = C._ohlc
try:
    C._ohlc = fake_ohlc
    fresh()
    ch_px = C.dispatch("chart", {"symbol": "AAA", "compare": "^GSPC", "view": "pct", "period": "1M"})
    fresh()
    ch_tr = C.dispatch("chart", {"symbol": "AAA", "compare": "^GSPC", "view": "pct", "period": "1M", "basis": "total"})
    fresh()
    ch_pr = C.dispatch("chart", {"symbol": "AAA", "view": "price", "period": "1M", "basis": "total"})
finally:
    C._ohlc = saved_o
last = lambda out, i: out["data"][i]["y"][-1]  # noqa: E731
check(ch_px["basis"] == "price" and last(ch_px, 0) == 2.0, f"chart, price basis: +2.0% ({last(ch_px, 0)})")
check(ch_tr["basis"] == "total" and last(ch_tr, 0) == 3.0 and last(ch_tr, 1) == last(ch_px, 1) == 3.0,
      f"chart, total basis: AAA (102 + 1) / 100 - 1 = +3.00%, ^GSPC +3.0% price on both ({last(ch_tr, 0)}, {last(ch_tr, 1)})")
check("Total return" in ch_tr["layout"]["annotations"][0]["text"] and "^GSPC" in ch_tr["layout"]["annotations"][0]["text"],
      "the chart's note says total return and names the price-only line")
check(ch_pr["basis"] == "price" and "price" in ch_pr["layout"]["annotations"][0]["text"].lower(),
      "a price (candle) chart stays on prices and says total return applies to the return views")

done("test_units")
