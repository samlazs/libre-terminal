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
    return {r"/WS_GLI/": rows(GH, [f"Q,{ccy},3P,N,{'B' if k == 'G' else 'A'},I,{k},{unit},{p},{v}" for (ccy, k, unit), pts in data.items() for p, v in pts.items()])}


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


def eer(data, kind="R"):
    return {rf"/WS_EER/M\.{kind}\.B\.\?": rows(EH, [f"M,{kind},B,{a},{p},{v}" for a, pts in data.items() for p, v in pts.items()])}


real, calls, saved = ask("bis_eer", {}, eer(EER))
check_as_of("bis_eer", real, "2026-11-01")
us, ea, jp = real["data"]
check(us["x"][0] == "2025-11-01" and us["x"][-3:] == ["2026-09-01", "2026-10-01", "2026-11-01"] and us["y"][-3:] == [107.08, None, 109.43], "a missing month is a gap")
check(us["name"] == "United States  109.4" and ea["name"] == "Euro area  100.6" and real["summary"][1]["chg_12m"] is None, "no change without the month a year earlier")
check(real["summary"][0] == {"country": "United States", "date": "2026-11-01", "level": 109.43, "chg_12m": 1.3}, "109.43 / 108 - 1 = 1.3%")
check(any("Japan Oct 2026" in n for n in real["notes"]) and any("no effective exchange rate for United Kingdom, China, Switzerland, Canada" in n for n in real["notes"]),
      "a lagging country is dated and the uncovered ones are named")
check("2020 = 100" in real["layout"]["yaxis"]["title"]["text"] and "64 economies" in real["convention"] and "consumer prices" in real["convention"], "basis stated")
check((calls, saved) == (1, 1), "one request for every country")
nominal, _, _ = ask("bis_eer", {"view": "nominal", "country": "JP,turkey,japan"}, eer({"JP": {"2026-09": "70"}, "TR": {"2026-10": "14.3"}}, "N"))
check_as_of("bis_eer", nominal, "2026-10-01", "nominal, other countries")
check([t["name"] for t in nominal["data"]] == ["Japan  70.0", "Turkey  14.3"] and "consumer prices" not in nominal["convention"], "codes and names, no repeats")
many, _, _ = ask("bis_eer", {"country": ",".join(list(bis.AREAS)[:10])}, eer({a: {"2026-11": "100"} for a in bis.AREAS}))
check(len(many["data"]) == 8 and "left out: Canada, Switzerland." in many["notes"][0], "at most eight lines, the rest named")
c.reset_runtime_caches()
long = {"US": {f"{y}-{m:02d}": "100" for y in range(2018, 2027) for m in range(1, 12)}}
ranged, _, _ = ask("bis_eer", {"country": "US", "range": "3Y"}, eer(long))
check(ranged["data"][0]["x"][0] == "2023-11-01" and ranged["controls"] == {"freq": "monthly", "ranges": c.MONTHLY_RANGES, "range": "3Y"}, "range from the newest month")
check(len(bis.AREAS) == 64 and len(bis.COUNTRY_OPTIONS) == 64 and bis._areas("czech_republic,South Korea,ZA", "") == ["CZ", "KR", "ZA"], "64 economies, dashboard keys")
check(set(bis.EER_DEFAULT.split(",")) <= {o["value"] for o in bis.COUNTRY_OPTIONS}, "the default countries are in the list")

# ---- faults
for name, good in (("bis_global_liquidity", gli(GLI)), ("bis_eer", eer(EER))):
    path, body = next(iter(good.items()))
    first = body.split(b"\n")[1]
    for what, broken in (("an HTML page", b"<html>down</html>"), ("no rows", body.split(b"\n")[0] + b"\n"), ("a cut row", body + b"Q,US"),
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
fails("bis_eer", {"country": "canada"}, eer(EER), "not_covered", "a country BIS does not cover")
refused("bis_global_liquidity", {"view": "gbp"}, "input")
refused("bis_global_liquidity", {"range": "3Y"}, "input")
refused("bis_eer", {"view": "narrow"}, "input")
refused("bis_eer", {"range": "2W"}, "input")
refused("bis_eer", {"country": "united_states,atlantis"}, "input")

# ---- wiring
widgets = xwidgets.widgets()
for name, view in (("bis_global_liquidity", "growth"), ("bis_eer", "real")):
    w = widgets["x_" + name]
    check(w["endpoint"] == "/x/" + name and w["source"] == ["BIS"] and next(p for p in w["params"] if p["paramName"] == "view")["value"] == view, f"{name}: card")
dash = {d["id"]: {t["name"]: t for t in d["tabs"]} for d in layouts.DASHBOARDS}
check([i["ep"] for i in dash["fx"]["History & Reference"]["rows"][1]] == ["x:bis_eer", "x:macro_chart"], "Currencies: the BIS rates in the former card's place")
check([i["ep"] for i in dash["macro-country"]["External Accounts"]["auto"] if isinstance(i, dict)][-1] == "x:bis_global_liquidity", "External Accounts: appended last")
done("test_bis_macro")
