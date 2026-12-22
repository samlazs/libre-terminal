"""Offline BIS checks: figures typed from the published CSV files of 2026-12-21, gaps, lagging countries, faults and wiring."""

import re
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused
from _fixtures import fault, no_retry_delays, serve

import composite as c
import xwidgets
from composite.macro import bis_macro as bis
from dashboards import layouts


def rows(head, lines):
    return (head + "\n" + "\n".join(lines) + "\n").encode()


def ask(view, params, routes):
    """The answer on an empty cache, with canned BIS files; (answer, requested URLs)."""
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve(routes) as rec:
        return c.dispatch(view, params), rec.calls, len(list(c.CACHE_DIR.glob("*.json")))


def fails(view, params, routes, kind, what):
    try:
        ask(view, params, routes)
    except c.CompositeError as e:
        check(e.kind == kind, f"{what}: {kind} (got {e.kind}: {e})")
        return str(e)
    check(False, what + ": must fail")


# ---- client
check(c.provider_of(bis.URL.format("WS_GLI", "x")) == "bis_sdmx", "the BIS statistics API has its own HTTP policy")
check(c.provider_of("https://stats.bis.org/api/v2/data/dataflow/BIS/WS_CBPOL/1.0/D.?format=csv") == "default"
      and c.provider_of("https://data.bis.org/topics/GLI") == "default", "policy rates and pages keep the default one")
check([bis._day(p) for p in ("2026-Q1", "2026-Q2", "2025-Q4", "2024-02")] == ["2026-03-31", "2026-06-30", "2025-12-31", "2024-02-01"],
      "a quarter is dated by its last day, a month by its first")
check([bis._period(d) for d in ("2026-03-31", "2025-12-31", "2026-11-01")] == ["2026 Q1", "2025 Q4", "Nov 2026"], "dates in words")
check(bis._calendar("2025-09-30", "2026-06-30") == ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30"]
      and bis._calendar("2025-11-01", "2026-02-01") == ["2025-11-01", "2025-12-01", "2026-01-01", "2026-02-01"], "every quarter end or month")

# ---- global liquidity
GH = "FREQ,CURR_DENOM,BORROWERS_CTY,BORROWERS_SECTOR,LENDERS_SECTOR,L_POS_TYPE,L_INSTR,UNIT_MEASURE,TIME_PERIOD,OBS_VALUE"
GLI = {("USD", "B", "771"): {"2026-Q1": "7.4", "2026-Q2": "8.052"}, ("EUR", "B", "771"): {"2026-Q1": "12.1", "2026-Q2": "13.847"},
       ("JPY", "B", "771"): {"2026-Q1": "6.5", "2026-Q2": "7.224"},
       ("USD", "B", "USD"): {"2025-Q4": "14700000", "2026-Q2": "15143764.724"}, ("USD", "G", "USD"): {"2025-Q4": "6700000", "2026-Q2": "6940853.782"},
       ("USD", "D", "USD"): {"2025-Q4": "7900000", "2026-Q2": "8202910.942"},
       **{(ccy, k, ccy): {"2026-Q2": v} for ccy, vs in (("EUR", ("5395333.807", "2140613.835", "3254719.972")),
                                                       ("JPY", ("70227963.862", "44819018.595", "25408945.267"))) for k, v in zip("BGD", vs)}}


def gli(data):
    return {r"/api/v1/data/WS_GLI/Q\.USD\+EUR\+JPY\.3P\.N\.\.I\.\.\?format=csv": rows(GH, [f"Q,{ccy},3P,N,{'B' if k == 'G' else 'A'},I,{k},{unit},{p},{v}" for (ccy, k, unit), pts in data.items() for p, v in pts.items()])}


growth, calls, saved = ask("bis_global_liquidity", {}, gli(GLI))
check_as_of("bis_global_liquidity", growth, "2026-06-30")
check(calls == 1 and saved == 1, "one request, kept on disk")
check([t["y"] for t in growth["data"]] == [[7.4, 8.052], [12.1, 13.847], [6.5, 7.224]] and growth["data"][0]["x"] == ["2026-03-31", "2026-06-30"],
      "published growth of dollar, euro and yen credit")
check(growth["data"][0]["name"] == "USD  +8.1%" and "outside the United States" in growth["data"][0]["hovertemplate"] and growth["summary"]["eur_yoy"] == 13.847
      and set(growth["units"].values()) == {"pct"} and growth["layout"]["yaxis"]["ticksuffix"] == "%", "growth in percent")
check(growth["sources"] == c.static_sources("bis_global_liquidity") and growth["status"] == "ok" and growth["notes"] == [], "BIS attribution")
check("several months after" in growth["convention"], "the lag is stated")

usd, _, _ = ask("bis_global_liquidity", {"view": "usd"}, gli(GLI))
loans, bonds, total = usd["data"]
check(usd["summary"] == {"total_tn": 15.144, "yoy": 8.052, "loans_tn": 6.941, "securities_tn": 8.203}, "dollar amounts in trillions")
check(total["x"] == ["2025-12-31", "2026-03-31", "2026-06-30"] and total["y"] == [14.7, None, 15.1438], "a skipped quarter stays a gap")
check(loans["y"] == [None, None, 6.9409] and bonds["y"] == [None, None, 8.2029] and "2025 Q4" in usd["notes"][0],
      "parts that do not add up (6.7 + 7.9, not 14.7) are blank, and said so")
check(usd["units"]["total_tn"] == "USD tn" and usd["layout"]["annotations"][0]["text"] == "2026 Q2  USD 15.1 tn, +8.1% y/y", "currency named")
jpy, _, _ = ask("bis_global_liquidity", {"view": "jpy"}, gli(GLI))
check(jpy["summary"]["total_tn"] == 70.228 and jpy["units"]["loans_tn"] == "JPY tn" and jpy["notes"] == [], "yen in yen")

check([re.search("credit outside (.*)<", t["hovertemplate"])[1] for t in growth["data"]] == ["the United States", "the euro area", "Japan"], "home areas in the hover")
old = {**{k: {"2010-Q1": "1000000", **v} for k, v in GLI.items()}, ("USD", "D", "USD"): {"2010-Q1": "400000", "2026-Q2": "8202910.942"},
       ("USD", "G", "USD"): {"2010-Q1": "600002", "2026-Q2": "6940853.782"}}
for view in ("growth", "usd"):
    short, whole = (ask("bis_global_liquidity", {"view": view, "range": r}, gli(old))[0] for r in ("5Y", "MAX"))
    check(len([v for v in short["data"][-1]["y"] if v is not None]) < len([v for v in whole["data"][-1]["y"] if v is not None])
          and whole["data"][0]["x"][0] == "2010-03-31" and short["data"][0]["x"][0] >= "2021-06-30", f"{view}: the range cuts the chart")
check(whole["data"][0]["y"][0] is None and whole["data"][2]["y"][0] == 1.0, "parts 2 million off the total are left blank")

late, _, _ = ask("bis_global_liquidity", {}, gli({**GLI, ("JPY", "B", "771"): {"2026-Q1": "6.5", "2026-Q2": "NaN"}}))
check(late["notes"] == ["Latest figure older than 2026 Q2: JPY 2026 Q1."] and late["data"][2]["y"] == [6.5], "a currency that lags is named")
older, _, _ = ask("bis_global_liquidity", {}, gli({k: {"2026-Q1": "7"} for k in GLI}))
check_as_of("bis_global_liquidity", older, "2026-03-31", "previous quarter")
partial, _, saved = ask("bis_global_liquidity", {}, gli({k: v for k, v in GLI.items() if k != ("JPY", "B", "771")}))
check(partial["status"] == "partial" and "JPY growth" in partial["notes"][0] and len(partial["data"]) == 2 and saved == 0,
      "a missing currency makes the answer partial and is not kept on disk")

# ---- effective exchange rates
EH = "FREQ,EER_TYPE,EER_BASKET,REF_AREA,TIME_PERIOD,OBS_VALUE"
EER = {"US": {"2025-11": "108.0", "2026-09": "107.08", "2026-11": "109.43"}, "XM": {"2026-10": "101.76", "2026-11": "100.6"}, "JP": {"2026-10": "66.97"},
       "TR": {"2026-11": "55.5"}}


def padded(data, kind, period, key=lambda a: a):
    """The file with every area it always holds: those a test does not name have one old figure."""
    return {**{key(a): {period: "1"} for a in bis.COVERED[kind]}, **data}


def eer(data, kind="R", pad=True):
    data = padded(data, "eer", "2010-01") if pad else data
    return {rf"/WS_EER/M\.{kind}\.B\.\?": rows(EH, [f"M,{kind},B,{a},{p},{v}" for a, pts in data.items() for p, v in pts.items()])}


real, calls, saved = ask("bis_eer", {"country": "united_states,euro_area,japan"}, eer(EER))
check_as_of("bis_eer", real, "2026-11-01")
us, ea, jp = real["data"]
check(us["x"][0] == "2025-11-01" and us["x"][-3:] == ["2026-09-01", "2026-10-01", "2026-11-01"] and us["y"][-3:] == [107.08, None, 109.43], "a missing month is a gap")
check(us["name"] == "United States  109.4" and ea["name"] == "Euro area  100.6" and real["summary"][1]["chg_12m"] is None, "no change without the month a year earlier")
check(real["summary"][0] == {"country": "United States", "date": "2026-11-01", "level": 109.43, "chg_12m": 1.3}, "109.43 / 108 - 1 = 1.3%")
check(real["notes"] == ["Latest figure older than Nov 2026: Japan Oct 2026."] and real["status"] == "ok", "a lagging country is dated")
short, _, kept = ask("bis_eer", {}, eer(EER, pad=False))
check(short["status"] == "partial" and kept == 0 and any("arrived without the effective exchange rate for United Kingdom, China, Switzerland, Canada" in n for n in short["notes"])
      and any("and 55 more" in n for n in short["notes"]), "a file cut short is partial, not kept on disk, and never called a lack of coverage")
check("2020 = 100" in real["layout"]["yaxis"]["title"]["text"] and "64 economies" in real["convention"] and "consumer prices" in real["convention"], "basis stated")
check((calls, saved) == (1, 1), "one request for every country")
nominal, _, _ = ask("bis_eer", {"view": "nominal", "country": "JP,turkey,japan"}, eer({"JP": {"2026-09": "70"}, "TR": {"2026-10": "14.3"}}, "N"))
check_as_of("bis_eer", nominal, "2026-10-01", "nominal, other countries")
check([t["name"] for t in nominal["data"]] == ["Japan  70.0", "Turkey  14.3"] and "consumer prices" not in nominal["convention"], "codes and names, no repeats")
many, _, _ = ask("bis_eer", {"country": ",".join(list(bis.AREAS)[:10])}, eer({a: {"2026-11": "100"} for a in bis.AREAS}))
check(len(many["data"]) == 8 and "left out: Canada, Switzerland." in many["notes"][0], "at most eight lines, the rest named")
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({**eer({"US": {"2026-11": "109"}}), **eer({"US": {"2026-11": "111"}}, "N")}):
    check([c.dispatch("bis_eer", {"country": "US", "view": v})["summary"][0]["level"] for v in ("real", "nominal", "real")] == [109, 111, 109], "real and nominal kept apart")
long = {"US": {f"{y}-{m:02d}": "100" for y in range(2018, 2027) for m in range(1, 12)}}
ranged, _, _ = ask("bis_eer", {"country": "US", "range": "3Y"}, eer(long))
check(ranged["data"][0]["x"][0] == "2023-11-01" and ranged["controls"] == {"freq": "monthly", "ranges": c.MONTHLY_RANGES, "range": "3Y"}, "range from the newest month")
check(len(bis.AREAS) == 64 and len(bis.COUNTRY_OPTIONS) == 64 and bis._areas("czech_republic,South Korea,ZA", "") == ["CZ", "KR", "ZA"], "64 economies, dashboard keys")
check(set(bis.EER_DEFAULT.split(",")) <= {o["value"] for o in bis.COUNTRY_OPTIONS}, "the default countries are in the list")

# ---- credit and property cycles
def flow(name, area_first, data):
    kind = {"WS_CREDIT_GAP": "gap", "WS_DSR": "dsr", "WS_SPP": "property"}[name]
    for unit in (("628",), ("771",)) if kind == "property" else ((),):
        data = padded(data, kind, "2010-Q1", lambda a, unit=unit: (a, *unit))
    head = {"WS_CREDIT_GAP": "FREQ,BORROWERS_CTY,TC_BORROWERS,TC_LENDERS,CG_DTYPE", "WS_DSR": "FREQ,BORROWERS_CTY,DSR_BORROWERS",
            "WS_SPP": "FREQ,REF_AREA,VALUE,UNIT_MEASURE"}[name] + ",TIME_PERIOD,OBS_VALUE"
    key = {"gap": r"Q\.\.P\.A\.C", "dsr": r"Q\.\.P", "property": r"Q\.\.R\.628\+771"}[kind]
    return {rf"/{name}/{key}\?format=csv": rows(head, [f"Q,{area_first.format(*k)},{p},{v}" for k, pts in data.items() for p, v in pts.items()])}


GAP = flow("WS_CREDIT_GAP", "{},P,A,C", {("US",): {"2026-Q1": "-9.5505", "2026-Q2": "-9.4095"}, ("DE",): {"2026-Q1": "-4.1777", "2026-Q2": "-3.6301"},
                                         ("JP",): {"2026-Q1": "5.7792", "2026-Q2": "4.9925"}, ("CN",): {"2026-Q1": "-5.1768", "2026-Q2": "-7.6847"}})
DSR = flow("WS_DSR", "{},P", {("US",): {"1999-Q1": "15.2", "2025-Q4": "14.4", "2026-Q1": "14.2"}, ("DE",): {"2026-Q1": "12.1"}})
SPP = flow("WS_SPP", "{},R,{}", {("DE", "628"): {"2025-Q4": "128.9", "2026-Q1": "128.2063", "2026-Q2": "127.0802"}, ("US", "771"): {"2026-Q1": "-2.0"}, ("DE", "771"): {"2026-Q1": "-0.4", "2026-Q2": "-1.9499"},
                                 ("JP", "628"): {"2025-Q3": "121.0", "2025-Q4": "121.4739"}, ("JP", "771"): {"2025-Q4": "2.4318"}, ("US", "628"): {"2026-Q2": "154.2147"}})
gap, calls, saved = ask("bis_credit_cycle", {}, GAP)
check_as_of("bis_credit_cycle", gap, "2026-06-30")
check([t["name"] for t in gap["data"]] == ["United States  -9.4 pp", "Germany  -3.6 pp", "Japan  +5.0 pp", "China  -7.7 pp"]
      and gap["data"][0]["y"] == [-9.5505, -9.4095], "published gaps, in points")
check([s["y0"] for s in gap["layout"]["shapes"]] == [2, 10] and "400,000" in gap["convention"] and "several months" in gap["convention"], "Basel guide and trend stated")
check((calls, saved) == (1, 1) and gap["units"] == {"level": "pp"}, "one request for every country, kept on disk")
dsr, _, _ = ask("bis_credit_cycle", {"view": "dsr", "country": "united_states,germany,greece"}, DSR)
check_as_of("bis_credit_cycle", dsr, "2026-03-31", "debt service")
check(dsr["summary"][0]["vs_average"] == -0.4 and dsr["data"][0]["name"] == "United States  14.2% (-0.4 pp vs avg since 1999)",
      "14.2 against the average of 15.2, 14.4 and 14.2 (14.6)")
check(dsr["notes"] == ["BIS publishes no debt service ratio for Greece."] and "own average" in dsr["convention"], "no level comparison across countries")
check(dsr["data"][0]["x"][0] == "2025-12-31", "the 20-year window drops 1999, the average keeps it")
homes, _, _ = ask("bis_credit_cycle", {"view": "property", "country": "germany,japan,united_states"}, SPP)
check_as_of("bis_credit_cycle", homes, "2026-06-30", "house prices")
check([t["name"] for t in homes["data"]] == ["Germany  127.1 (-1.9% y/y)", "Japan  121.5 (+2.4% y/y)", "United States  154.2"], "BIS's own change of the same quarter, else none")
check(homes["notes"] == ["Latest figure older than 2026 Q2: Japan 2025 Q4."] and "2010 = 100" in homes["layout"]["yaxis"]["title"]["text"], "a lagging country is dated")
check([c.static_sources("bis_credit_cycle", {"view": v})[0]["url"].rsplit("/")[-1] for v in bis.CYCLE_VIEWS] == ["CREDIT_GAPS", "DSR", "RPP"]
      and homes["sources"][0]["url"].endswith("/RPP"), "each measure names its own dataset")
check([len(bis.COVERED[k]) for k in ("eer", "gap", "dsr", "property")] == [64, 44, 32, 58], "areas in each file")
cut = {k: b"\n".join(ln for ln in v.split(b"\n") if b",DE,R,771" not in ln) for k, v in SPP.items()}
half, _, saved = ask("bis_credit_cycle", {"view": "property", "country": "germany"}, cut)
check(half["status"] == "partial" and saved == 0 and half["data"][0]["name"] == "Germany  127.1", "a missing change makes the answer partial")
check([o["layout"]["yaxis"].get("ticksuffix") for o in (gap, dsr, homes)] == [" pp", "%", None] and gap["controls"]["range"] == "20Y", "axis units, 20 years by default")
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({**GAP, **DSR, **SPP}):
    check([c.dispatch("bis_credit_cycle", {"country": "germany", "view": v})["summary"][0]["level"] for v in ("gap", "dsr", "property", "gap")]
          == [-3.6301, 12.1, 127.0802, -3.6301], "each measure keeps its own copy")
fails("bis_credit_cycle", {"view": "dsr", "country": "greece"}, DSR, "not_covered", "no debt service ratio for the only country asked")
refused("bis_credit_cycle", {"view": "ratio"}, "input")
refused("bis_credit_cycle", {"country": "atlantis"}, "input")
refused("bis_credit_cycle", {"range": "3Y"}, "input")

# ---- faults
for name, good in (("bis_global_liquidity", gli(GLI)), ("bis_eer", eer(EER)), ("bis_credit_cycle", GAP)):
    path, body = next(iter(good.items()))
    first = body.rstrip().split(b"\n")[-1]
    for what, broken in (("an HTML page", b"<html>down</html>"), ("no rows", body.split(b"\n")[0] + b"\n"), ("a cut row", body + b"Q,US"), ("a cut number", body.rstrip()[:-1]),
                         ("a repeated row", body + first + b"\n"), ("an unreadable period", body + re.sub(rb"20\d\d-Q?\d+", b"2026-Q7", first) + b"\n"),
                         ("a future period", body + re.sub(rb"20\d\d-Q?\d+", b"2199-01", first) + b"\n"), ("a renamed column", body.replace(b"OBS_VALUE", b"VALUE"))):
        fails(name, {}, {path: broken}, "upstream", f"{name}, {what}")
    c.reset_runtime_caches()
    for kind, expected in (("http429", "rate_limited"), ("http5xx", "upstream"), ("http404", "upstream"), ("timeout", "timeout")):
        c.reset_runtime_caches()
        c.reset_outbound()
        with patch.object(c, "CACHE_DIR", make_tmp_dir()), no_retry_delays(), fault(kind):
            try:
                c.dispatch(name, {})
                check(False, f"{name}: {kind} must fail")
            except c.CompositeError as e:
                check(c.core.contract.kind_of(e) == expected, f"{name}: {kind} is {expected} (got {e.kind})")
    c.reset_outbound()
fails("bis_eer", {"country": "canada"}, eer(EER, pad=False), "upstream", "a country missing from a short file")
refused("bis_global_liquidity", {"view": "gbp"}, "input")
refused("bis_global_liquidity", {"range": "3Y"}, "input")
refused("bis_eer", {"view": "narrow"}, "input")
refused("bis_eer", {"range": "2W"}, "input")
refused("bis_eer", {"country": "united_states,atlantis"}, "input")

# ---- how long a short file is kept
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve(eer(EER, pad=False)) as rec:
    calls = []
    for age in (0, 599, 601):                     # seconds since the short file came
        if age:
            key = ("disk", "bis_eer_real")
            c._cache[key] = (c._cache[key][0] - (age - 599 * (age > 599)), c._cache[key][1])
        c.dispatch("bis_eer", {})
        calls.append(rec.calls)
    check(calls == [1, 1, 2], f"a short file is asked again after ten minutes, not before (requests: {calls})")
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve(cut) as rec:
    calls = []
    for age in (0, 599, 601):                     # seconds since the short file came
        if age:
            key = ("disk", "bis_property")
            c._cache[key] = (c._cache[key][0] - (age - 599 * (age > 599)), c._cache[key][1])
        c.dispatch("bis_credit_cycle", {"view": "property", "country": "germany"})
        calls.append(rec.calls)
    check(calls == [1, 1, 2], f"a short file is asked again after ten minutes, not before (requests: {calls})")

# ---- wiring
widgets = xwidgets.widgets()
for name, view in (("bis_global_liquidity", "growth"), ("bis_eer", "real"), ("bis_credit_cycle", "gap")):
    w = widgets["x_" + name]
    check(w["endpoint"] == "/x/" + name and w["source"] == ["BIS"] and next(p for p in w["params"] if p["paramName"] == "view")["value"] == view, f"{name}: card")
dash = {d["id"]: {t["name"]: t for t in d["tabs"]} for d in layouts.DASHBOARDS}
check([i["ep"] for i in dash["fx"]["History & Reference"]["rows"][1]] == ["x:bis_eer", "x:macro_chart"], "Currencies: the BIS rates in the former card's place")
check([i["ep"] for i in dash["macro-country"]["External Accounts"]["auto"] if isinstance(i, dict)][-2:] == ["x:bis_global_liquidity", "x:bis_credit_cycle"],
      "External Accounts: appended last")
check([i["params"]["view"] for i in dash["macro-country"]["Snapshot"]["auto"] if isinstance(i, dict) and i["ep"] == "x:bis_credit_cycle"] == ["gap", "property"],
      "Snapshot: credit gap and house prices")
done("test_bis_macro")
