"""P3-04: the Country Monitor gives every number its period (policy rate included, from the BIS series date), and a
failed source makes the answer partial, names the source, and is held at most a minute. Hand-computed: US, Germany and
Japan; the IMF consumer-price source fails in the second run."""

import contextlib
import datetime as dt
import threading
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir
from _fixtures import no_retry_delays, serve

import composite as C
import composite.macro.views as V
from composite.macro import eurostat as E
from composite.core.cache import Partial

KEY = ("country_monitor",)
QTRS = ["2025-07-01", "2025-10-01", "2026-01-01", "2026-04-01", "2026-07-01"]
# real GDP levels: y/y = last / five quarters back - 1, typed by hand
GDP = {"United States": list(zip(QTRS, [100.0, 100.5, 101.0, 101.5, 102.0])),        # 102 / 100 - 1 = 2.0%
       "Germany": list(zip(QTRS, [200.0, 200.0, 201.0, 201.0, 202.0])),              # 202 / 200 - 1 = 1.0%
       "Japan": list(zip(QTRS, [500.0, 499.0, 498.0, 497.0, 497.5]))}                # 497.5 / 500 - 1 = -0.5%
# unemployment as the provider sends it: a fraction (openbb_oecd divides the OECD's percent by 100: 4.4% -> 0.044)
UNE = {"United States": [("2026-09-01", 0.043), ("2026-10-01", 0.044)], "Germany": [("2026-09-01", 0.036)], "Japan": [("2026-10-01", 0.025)]}
CPI = {"united_states": [("2026-09-01", 2.9), ("2026-10-01", 3.1)], "germany": [("2026-10-01", 2.3)], "japan": [("2026-09-01", 2.7)]}
POL = {"US": [("2026-10-29", 3.875), ("2026-11-19", 3.625)], "XM": [("2026-11-12", 2.0)], "JP": [("2026-10-31", 0.5)]}
GY = [{"key": "united_states", "m3": 3.70, "y10": 4.40, "as_of": "2026-11-21", "freq": "daily"},
      {"key": "germany", "m3": 1.90, "y10": 2.65, "as_of": "2026-11-21", "freq": "daily"},
      {"key": "japan", "m3": 0.45, "y10": 1.70, "as_of": "2026-11-20", "freq": "daily"}]


@contextlib.contextmanager
def sources(imf_down=False, today="2026-11-22"):
    def imf(keys, start):
        if imf_down:
            raise C.CompositeError("IMF did not answer in time.", kind="timeout")
        return CPI
    names = ("_oecd_all", "_eurostat_latest", "_imf_cpi", "_policy_series", "global_yields", "_today")
    saved, monitor = {k: getattr(C, k) for k in names}, V.MONITOR
    C._oecd_all = lambda path, start: GDP if path.endswith("real") else UNE
    C._eurostat_latest = lambda kind: {}
    C._imf_cpi, C._policy_series = imf, (lambda: POL)
    C.global_yields = lambda **_: {"results": GY}
    C._today = lambda: dt.date.fromisoformat(today)
    V.MONITOR = ["united_states", "germany", "japan"]
    try:
        yield
    finally:
        V.MONITOR = monitor
        for k, v in saved.items():
            setattr(C, k, v)


def fresh():
    C._cache.clear(); C._backoff.clear(); C._neg.clear()


fresh()
with sources():
    out = C.dispatch("country_monitor", {})
rows = {r["key"]: r for r in out["results"]}
us, de, jp = rows["united_states"], rows["germany"], rows["japan"]
check(round(us["gdp_yoy"], 6) == 0.02 and round(de["gdp_yoy"], 6) == 0.01 and round(jp["gdp_yoy"], 6) == -0.005, f"GDP y/y by hand: {us['gdp_yoy']}, {de['gdp_yoy']}, {jp['gdp_yoy']}")
check(us["gdp_q"] == de["gdp_q"] == jp["gdp_q"] == "2026 Q3", f"GDP period: the quarter of the last level ({us['gdp_q']})")
check((round(us["cpi_yoy"], 6), us["cpi_m"], round(de["cpi_yoy"], 6), de["cpi_m"], round(jp["cpi_yoy"], 6), jp["cpi_m"]) == (0.031, "2026-10", 0.023, "2026-10", 0.027, "2026-09"),
      "CPI y/y and its month per country")
check((us["unemp"], us["unemp_m"], de["unemp"], de["unemp_m"], jp["unemp"], jp["unemp_m"]) == (0.044, "2026-10", 0.036, "2026-09", 0.025, "2026-10"),
      "unemployment (a fraction, as declared) and its month")
check((us["policy"], us["policy_d"], de["policy"], de["policy_d"], jp["policy"], jp["policy_d"]) == (3.625, "2026-11-19", 2.0, "2026-11-12", 0.5, "2026-10-31"),
      "policy rate and its BIS date (euro area rate for Germany)")
check((us["slope"], de["slope"], jp["slope"]) == (70, 75, 125) and us["rates_as_of"] == "2026-11-21" and jp["rates_as_of"] == "2026-11-20", "10Y-3M in bp and the rates' date")
check(out["status"] == "ok" and not out.get("notes") and out["as_of"] == "2026-11-21", "all sources answered: status ok, dated by the newest figure")
# ---- what Global Yields says of a row stays with it: a fresh policy rate or neighbour does not hide older yields
fresh()
with sources():
    C.global_yields = lambda **_: {"results": [dict(GY[0], source="US Treasury (par)"),
                                               {"key": "germany", "m3": 2.1, "y10": 2.65, "as_of": "2026-11-20", "freq": "daily", "_m3_kind": "interbank", "note": "3M = interbank rate, monthly 2026-10", "source": "Bundesbank (current issues)"},
                                               {"key": "japan", "m3": 0.4, "y10": 1.6, "as_of": "2026-08", "freq": "monthly", "_m3_kind": "interbank", "note": "older data; 3M = interbank rate", "source": "OECD (monthly averages)"}]}
    old = C.dispatch("country_monitor", {})
    fresh()
    C.global_yields = lambda **_: {"results": [{"key": "japan", "m3": 2.1, "y10": 2.9, "as_of": "2026-11-20", "freq": "daily", "_m3_kind": "interbank", "_m3_month": "2026-08",
                                                "note": "older 3M data; 3M = interbank rate, monthly 2026-08"}]}
    check(C.dispatch("country_monitor", {})["notes"] == ["Older 3-month and 10-year rates: Japan 3M 2026-08"], "an old 3M beside a daily 10Y is named too")
o_us, o_de, o_jp = ({r["key"]: r for r in old["results"]}[k] for k in ("united_states", "germany", "japan"))
check((o_us["rates_src"], o_us["rates_basis"], o_us["slope"]) == ("daily", "US Treasury (par)", 70), "a daily row: its basis, and a slope from a bill yield")
check((o_de["rates_src"], o_de["rates_basis"]) == ("daily (3M = interbank rate, monthly 2026-10)", "Bundesbank (current issues)") and "slope" not in o_de, "a monthly interbank 3M is named and gives no slope")
check(o_jp["rates_src"] == "monthly (older data; 3M = interbank rate)" and o_jp["rates_as_of"] == "2026-08", "the stale warning stays on the row")
check(old["as_of"] == "2026-11-21" and old["notes"] == ["Older 3-month and 10-year rates: Japan 2026-08"], "and beside the answer's newer date")

# every number column has its period column in the declared table
import xwidgets  # noqa: E402
cols = [c["field"] for c in next(w for w in xwidgets.widgets().values() if w["widgetId"] == "x_country_monitor")["data"]["table"]["columnsDefs"]]
PERIOD = {"gdp_yoy": "gdp_q", "cpi_yoy": "cpi_m", "hicp_yoy": "hicp_m", "unemp": "unemp_m", "policy": "policy_d", "m3": "rates_as_of", "y10": "rates_as_of", "slope": "rates_as_of"}
check(all(f in cols and PERIOD[f] in cols for f in PERIOD), f"every number column has its period column ({cols})")

# ---- one source failed: partial, the source named, the CPI cells blank, held at most a minute
fresh()
with sources(imf_down=True):
    out = C.dispatch("country_monitor", {})
    rows = {r["key"]: r for r in out["results"]}
    check(all(rows[k].get("cpi_yoy") is None and rows[k].get("cpi_m") is None for k in rows), "CPI blank for every country when the IMF failed")
    check(rows["united_states"]["policy"] == 3.625 and round(rows["germany"]["gdp_yoy"], 6) == 0.01, "the other sources still answer")
    check(out["status"] == "partial" and any("IMF consumer prices" in n for n in out.get("notes") or []), f"status partial with the source named: {out.get('status')} {out.get('notes')}")
    hit = C._cache.get(KEY)
    check(hit and isinstance(hit[1], Partial) and hit[1].short, "the partial answer is cached as a short Partial")
    C._cache[KEY] = (hit[0] - 59, hit[1])
    check(C.dispatch("country_monitor", {})["status"] == "partial", "still served from the cache at 59 s")
with sources():
    C._cache[KEY] = (C._cache[KEY][0] - 2, C._cache[KEY][1])        # now 61 s old: the sources are asked again
    out = C.dispatch("country_monitor", {})
check(out["status"] == "ok" and round(out["results"][0]["cpi_yoy"], 6) == 0.031, "after 60 s the sources are asked again and the IMF answers")
# ---- each of the other sources failing alone: partial, and that source named
def down(*_a, **_k):
    raise C.CompositeError("Source did not answer in time.", kind="timeout")


for name, label, blank in (("_policy_series", "policy rates (BIS)", "policy"), ("global_yields", "3-month and 10-year rates", "y10")):
    fresh()
    with sources():
        saved_fn = getattr(C, name)
        setattr(C, name, down)
        try:
            out = C.dispatch("country_monitor", {})
        finally:
            setattr(C, name, saved_fn)
    check(out["status"] == "partial" and any(label in n for n in out["notes"]) and all(r.get(blank) is None for r in out["results"]),
          f"{label} failed: partial, named, its cells blank ({out.get('notes')})")
fresh()
with sources():
    real_all = C._oecd_all
    C._oecd_all = lambda path, start: down() if path.endswith("real") else UNE
    try:
        out = C.dispatch("country_monitor", {})
    finally:
        C._oecd_all = real_all
check(out["status"] == "partial" and any("OECD real GDP" in n for n in out["notes"]) and all(r.get("gdp_yoy") is None and r.get("gdp_q") is None for r in out["results"])
      and out["results"][0]["unemp"] == 0.044, f"OECD real GDP failed: partial, named, GDP blank, unemployment kept ({out.get('notes')})")
fresh()
with sources():
    old_gdp = GDP
    try:
        GDP = {"United States": [("2025-04-01", 99)] + old_gdp["United States"][1:],
               "Germany": [("2025-09-30", 100), ("2026-07-01", 102)]}
        rows = {r["key"]: r for r in C.dispatch("country_monitor", {})["results"]}
        check(rows["united_states"]["gdp_yoy"] is None, "five observations but no prior-year Q3: unavailable")
        check(round(rows["germany"]["gdp_yoy"], 6) == 0.02, "same calendar quarter despite gaps and differing days")
    finally:
        GDP = old_gdp

# ---- an old figure is named although the answer is dated by a fresh yield: hand-counted days after the period's end
fresh()
with sources():
    out = C.dispatch("country_monitor", {})
check(out["convention"] == "Newest figures: real GDP 2026 Q3, national consumer prices 2026-10, unemployment 2026-10, policy rate 2026-11-19, yields 2026-11-21; "
      "each row has its own periods. Unemployment is seasonally adjusted.", f"the newest period of each indicator ({out['convention']})")
for today, want in (("2026-12-14", []),                                                     # 30 September + 75 days, 31 October + 44, 12 November + 32
                    ("2026-12-15", ["Older national consumer prices: Japan 2026-09", "Older unemployment: Germany 2026-09"]),
                    ("2026-12-16", ["Older national consumer prices: Japan 2026-09", "Older unemployment: Germany 2026-09", "Older policy rate: Japan 2026-10-31"])):
    fresh()
    with sources(today=today):
        out = C.dispatch("country_monitor", {})
    check((out.get("notes") or []) == want and out["status"] == "ok", f"{today}: {out.get('notes')}")
    check_as_of("country_monitor", out, "2026-11-21", "dated by the newest yield, the older figures named")
for today, want in (("2027-03-14", False), ("2027-03-15", True)):                           # 30 September + 165 and + 166 days
    fresh()
    with sources(today=today):
        notes = C.dispatch("country_monitor", {})["notes"]
    check(("Older real GDP: United States 2026 Q3, Germany 2026 Q3, Japan 2026 Q3" in notes) is want, f"{today}: {notes}")
check([V._period_end(p).isoformat() for p in ("2026 Q4", "2026 Q1", "2024-02", "2026-12", "2026-10-29")]
      == ["2026-12-31", "2026-03-31", "2024-02-29", "2026-12-31", "2026-10-29"], "the last day of a quarter, a month and a day")

# ---- what Global Yields says of its whole answer: a substitute curve, a saved copy
fresh()
with sources():
    C.global_yields = lambda **_: {"results": GY, "fallback": C.FALLBACK_US_CURVE}
    check(C.dispatch("country_monitor", {}).get("fallback") == C.FALLBACK_US_CURVE, "a substitute U.S. curve is said here too")
    fresh()
    saved_at = dt.datetime(2026, 11, 19, 12).timestamp()
    C.global_yields = lambda **_: C.cached(("test_yields",), 900, lambda: (C._note_stale_ts(saved_at), {"results": GY})[1])
    out = C.dispatch("country_monitor", {})
    check(out["status"] == "stale" and "2026-11-19" in str(out.get("stale")), f"yields from a saved copy: {out['status']} {out.get('stale')}")

# ---- the OECD is asked for the seasonally adjusted rate, kept apart from an unadjusted file saved earlier
asked = []
fresh()
with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "api", lambda _b, path, **kw: asked.append((path, kw.get("seasonal_adjustment")))
                                                                or [{"country": "Japan", "date": "2026-10-01", "value": 0.024}]):
    for path in ("economy/unemployment", "economy/gdp/real"):
        V._oecd_all(path, "2024-01-01")
    kept = sorted(p.stem for p in C.CACHE_DIR.glob("*.json"))
check(asked == [("economy/unemployment", "true"), ("economy/gdp/real", None)] and kept == ["oecd_economy_gdp_real_2024", "oecd_economy_unemployment_sa_2024"], f"{asked} {kept}")
fresh()

# ================================================================ Eurostat, ahead of the OECD for its countries
check(C.provider_of(E._url("gdp", "2025-Q1")) == "eurostat" and C.provider_of("https://ec.europa.eu/commission/presscorner/x") == "default",
      "the statistics API has its own HTTP policy, the rest of the site the default one")
check(E._url("unemp", "2025-01") == "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/une_rt_m?format=JSON&lang=EN&freq=M&unit=PC_ACT&s_adj=SA&age=TOTAL"
      "&sex=T&geo=EA21&geo=DE&geo=FR&geo=IT&geo=ES&geo=SE&geo=CH&sinceTimePeriod=2025-01", "one category per dimension, seven areas")
AREAS = "geo=EA21&geo=DE&geo=FR&geo=IT&geo=ES&geo=SE&geo=CH"
check([E._url(k, "x").split("/")[-1] for k in ("gdp", "hicp")] == [f"namq_10_gdp?format=JSON&lang=EN&freq=Q&unit=CLV_PCH_SM&s_adj=SCA&na_item=B1GQ&{AREAS}&sinceTimePeriod=x",
      f"prc_hicp_minr?format=JSON&lang=EN&freq=M&unit=RCH_A&coicop18=TOTAL&{AREAS}&sinceTimePeriod=x"],
      "growth against the same quarter a year earlier, seasonally and calendar adjusted; the annual rate of the all-items index")
P = C.PROVIDERS["eurostat"]
check(sum(P["timeout"]) <= 12 and P["attempts"] == 2 and P["max_concurrency"] == 3, "a hanging Eurostat costs about 13 seconds, all three files together")

# published figures of 2026-12-22, in Eurostat's own order of areas; None: not published yet
FILES = {"gdp": (["2026-Q2", "2026-Q3"], {"EA21": [1.2, 1.3], "DE": [1.0, 1.1], "ES": [2.6, 2.7], "FR": [0.5, -0.2], "IT": [1.1, 0.9], "SE": [3.2, 2.8], "CH": [2.3, 2.6]}),
         "unemp": (["2026-09", "2026-10", "2026-11"], {"EA21": [6.5, 6.6, None], "DE": [4.1, 4.1, None], "ES": [10.3, 10.3, None], "FR": [8.3, 8.3, None],
                                                        "IT": [6.4, 6.5, None], "SE": [8.5, 8.2, 8.6], "CH": [5.6, None, None]}),
         "hicp": (["2026-10", "2026-11"], {"EA21": [4.0, 3.7], "DE": [2.9, 2.7], "ES": [4.9, 4.1], "FR": [3.7, 3.1], "IT": [5.6, 5.6], "SE": [0.6, 1.6], "CH": [1.6, 1.5]})}


def stat(kind, change=None, **over):
    """The JSON-stat file Eurostat sends: values numbered row by row, a missing one left out."""
    times, rows = FILES[kind]
    rows = {**rows, **over}
    rows = {g: v for g, v in rows.items() if v is not None}
    fixed = E.DATASETS[kind][2]
    cat = lambda codes: {"category": {"index": {c: i for i, c in enumerate(codes)}}}
    body = {"updated": "2026-12-18T11:00:00+0100", "id": [*fixed, "geo", "time"], "size": [1] * len(fixed) + [len(rows), len(times)],
            "dimension": {**{d: cat([c]) for d, c in fixed.items()}, "geo": cat(rows), "time": cat(times)},
            "value": {str(i * len(times) + j): v for i, vals in enumerate(rows.values()) for j, v in enumerate(vals) if v is not None},
            "status": {str(len(times) + len(times) - 1): "p"}}                     # Germany's last figure is provisional
    if change:
        change(body)
    return body


def feed(gdp=None, unemp=None, hicp=None):
    given = {"namq_10_gdp": gdp or stat("gdp"), "une_rt_m": unemp or stat("unemp"), "prc_hicp_minr": hicp or stat("hicp")}
    return {rf"^https://ec\.europa\.eu/eurostat/api/dissemination/statistics/1\.0/data/{code}\?": body for code, body in given.items()}


EU_MONITOR = ["united_states", "euro_area", "germany", "france", "sweden", "switzerland", "united_kingdom"]
O_GDP = {"United States": GDP["United States"], "Euro area": list(zip(QTRS, [100, 100, 100, 100, 101.4])), "Germany": GDP["Germany"],
         "France": list(zip(QTRS, [100, 100, 100, 100, 99.7])), "United Kingdom": list(zip(QTRS, [100, 100, 100, 100, 101.9]))}
O_UNE = {"United States": [("2026-11-01", 0.040)], "Euro area": [("2026-10-01", 0.066)], "France": [("2026-10-01", 0.083)], "Sweden": [("2026-10-01", 0.082)],
         "United Kingdom": [("2026-08-01", 0.046)], "_retrieved": "2026-12-21"}
I_CPI = {"united_states": [("2026-11-01", 3.677)], "euro_area": [("2026-11-01", 3.654)], "france": [("2026-10-01", 3.398)], "germany": [("2026-11-01", 2.608)]}


def europe(files, today="2026-12-22", oecd=(O_GDP, O_UNE), cpi=I_CPI):
    """(answer, rows by country, saved files, requests) with Eurostat answered at the HTTP seam."""
    C.reset_runtime_caches(); C.reset_outbound()
    with sources(today=today), patch.object(C, "CACHE_DIR", make_tmp_dir()), no_retry_delays(), serve(files) as rec:
        C._eurostat_latest = E.latest
        C._oecd_all = lambda path, start: oecd[0] if path.endswith("real") else oecd[1]
        C._imf_cpi = lambda keys, start: cpi
        V.MONITOR = EU_MONITOR
        out = C.dispatch("country_monitor", {})
        return out, {r["key"]: r for r in out["results"]}, sorted(p.stem for p in C.CACHE_DIR.glob("*.json")), rec.calls


out, r, kept, calls = europe(feed())
check(out["status"] == "ok" and calls == 3 and kept == ["eurostat_gdp", "eurostat_hicp", "eurostat_unemp"], f"three files, kept on disk ({out['status']} {calls} {kept})")
check_as_of("country_monitor", out, "2026-11-21", "Eurostat's months never pass the newest yield")
got = {k: tuple(round(r[k][f], 6) if isinstance(r[k].get(f), float) else r[k].get(f) for f in ("gdp_yoy", "gdp_q", "hicp_yoy", "hicp_m", "unemp", "unemp_m")) for k in EU_MONITOR}
check(got == {"united_states": (0.02, "2026 Q3", None, None, 0.04, "2026-11"), "united_kingdom": (0.019, "2026 Q3", None, None, 0.046, "2026-08"),
              "euro_area": (0.013, "2026 Q3", 0.037, "2026-11", 0.066, "2026-10"), "germany": (0.011, "2026 Q3", 0.027, "2026-11", 0.041, "2026-10"),
              "france": (-0.002, "2026 Q3", 0.031, "2026-11", 0.083, "2026-10"), "sweden": (0.028, "2026 Q3", 0.016, "2026-11", 0.086, "2026-11"),
              "switzerland": (0.026, "2026 Q3", 0.015, "2026-11", 0.056, "2026-09")}, f"Eurostat's rate over its own months, the OECD elsewhere: {got}")
check((round(r["france"]["cpi_yoy"], 6), r["france"]["cpi_m"]) == (0.03398, "2026-10") and "cpi_yoy" not in r["euro_area"] and "hicp_yoy" not in r["united_states"],
      "national and harmonised inflation never share a column: France has both, the euro area only the second")
check(r["germany"]["gdp_series"] == "Eurostat namq_10_gdp: DE, chain-linked volumes, seasonally and calendar adjusted (provisional)"
      and r["france"]["gdp_series"].endswith("calendar adjusted") and r["united_states"]["gdp_series"] == "OECD DF_QNA: United States, from chain-linked volumes, seasonally adjusted"
      and r["euro_area"]["hicp_series"] == "Eurostat prc_hicp_minr: EA21, all items, annual rate of change", "each figure names its series and Eurostat's flag")
check((r["sweden"]["unemp_series"], r["sweden"]["unemp_vintage"], r["united_kingdom"]["unemp_vintage"]) ==
      ("Eurostat une_rt_m: SE, monthly, seasonally adjusted, all persons 15-74", "2026-12-18", "2026-12-21"), "the release of each source")
check([s["name"] for s in out["sources"]][:5] == ["OECD", "Eurostat", "Eurostat", "Eurostat", "IMF"], "every source used is listed")
check([n for n in out["notes"] if "unemployment" in n] == ["Older unemployment: Switzerland 2026-09, United Kingdom 2026-08"], f"{out['notes']}")

# a later period at the other source is not hidden behind Eurostat's
late = {"gdp": ["2026-Q1", "2026-Q2"], "unemp": ["2026-07", "2026-08", "2026-09"], "hicp": ["2026-09", "2026-10"]}


def older(kind):
    return stat(kind, lambda b: b["dimension"]["time"]["category"].update(index={t: i for i, t in enumerate(late[kind])}))


out, r, _, _ = europe(feed(*(older(k) for k in ("gdp", "unemp", "hicp"))))
check((round(r["euro_area"]["gdp_yoy"], 6), r["euro_area"]["gdp_q"], r["euro_area"]["unemp"], round(r["euro_area"]["hicp_yoy"], 6), r["euro_area"]["hicp_m"])
      == (0.014, "2026 Q3", 0.066, 0.03654, "2026-11") and r["euro_area"]["gdp_series"].startswith("OECD") and r["euro_area"]["hicp_series"].startswith("IMF"),
      f"the OECD's and the IMF's later periods stand ({r['euro_area']})")
check((round(r["sweden"]["gdp_yoy"], 6), r["sweden"]["gdp_q"], r["sweden"]["hicp_m"]) == (0.028, "2026 Q2", "2026-10"), "Eurostat still answers where it is alone")

# Eurostat down, short or changed: the OECD's figures stand, the answer is partial, nothing is saved
for what, files, asks in (("down", {}, 3), ("a dimension with two categories", feed(*(stat(k, lambda b: b["dimension"]["freq"]["category"]["index"].update(X=1)) for k in FILES)), 3),
                          ("another category than asked", feed(*(stat(k, lambda b: b["dimension"]["unit"]["category"].update(index={"I15": 0})) for k in FILES)), 3),
                          ("a value outside the table", feed(*(stat(k, lambda b: b["value"].update({"99": 1.0})) for k in FILES)), 3),
                          ("a period of another kind", feed(*(stat(k, lambda b: b["dimension"]["time"]["category"].update(index={"2026": 0, "2025": 1, "2024": 2})) for k in FILES)), 3),
                          ("no figures", feed(*(stat(k, lambda b: b.update(value={})) for k in FILES)), 3)):
    out, r, kept, calls = europe(files)
    check(out["status"] == "partial" and all(n in out["notes"][-1] for n in ("Eurostat real GDP", "Eurostat unemployment", "Eurostat harmonised consumer prices")) and not kept and calls == asks,
          f"{what}: partial, three files named, none saved ({out['status']} {out['notes']} {kept} {calls})")
    check((round(r["germany"]["gdp_yoy"], 6), r["euro_area"]["unemp"], round(r["euro_area"]["hicp_yoy"], 6)) == (0.01, 0.066, 0.03654) and "hicp_yoy" not in r["germany"]
          and "gdp_yoy" not in r["switzerland"] and "Eurostat" not in [s["name"] for s in out["sources"]], f"{what}: OECD and IMF figures, no Eurostat source")
out, r, kept, _ = europe(feed(gdp=stat("gdp", FR=None)))
check(out["status"] == "partial" and "Eurostat real GDP for France" in out["notes"][-1] and "eurostat_gdp" not in kept and "eurostat_hicp" in kept
      and r["france"]["gdp_series"].startswith("OECD") and r["germany"]["gdp_series"].startswith("Eurostat"), f"a file without France: {out['notes']} {kept}")
out, r, _, _ = europe(feed(gdp=stat("gdp", DE=[1.0, 110.0])))
check(round(r["germany"]["gdp_yoy"], 6) == 0.01 and out["status"] == "fallback" and "OECD real GDP for Germany used instead: Eurostat's figure is not plausible" in str(out["notes"])
      and "left blank" not in str(out["notes"]), f"an impossible growth rate is refused and said, the OECD's stands ({out['notes']})")
out, r, _, _ = europe(feed(gdp=stat("gdp", SE=[1.0, 110.0])))
check(r["sweden"].get("gdp_yoy") is None and "gdp_q" not in r["sweden"] and any("GDP growth for Sweden left blank" in n for n in out["notes"]), f"with no other source it is blank, and said ({out['notes']})")

wild = {**O_GDP, "Germany": list(zip(QTRS, [100, 100, 100, 100, 300]))}
out, r, _, _ = europe(feed(), oecd=(wild, O_UNE))
check(round(r["germany"]["gdp_yoy"], 6) == 0.011 and "left blank" not in str(out["notes"]) and out["status"] == "ok", f"an impossible OECD figure nobody sees is not reported ({out['notes']})")
out, r, _, _ = europe({}, oecd=(wild, O_UNE))
check(r["germany"]["gdp_yoy"] is None and "gdp_q" not in r["germany"] and "GDP growth for Germany left blank" in str(out["notes"]), f"without Eurostat it is blank, and said ({out['notes']})")
out, r, _, _ = europe(feed(older("gdp")), oecd=(wild, O_UNE))
check((round(r["germany"]["gdp_yoy"], 6), r["germany"]["gdp_q"]) == (0.011, "2026 Q2") and "left blank" not in str(out["notes"]), f"an impossible later OECD figure does not hide Eurostat's ({r['germany']})")
out, r, _, _ = europe(feed(), oecd=({**O_GDP, "United Kingdom": O_GDP["United Kingdom"][1:], "Germany": O_GDP["Germany"][1:]}, O_UNE))
check(r["united_kingdom"]["gdp_yoy"] is None and "gdp_q" not in r["united_kingdom"] and round(r["germany"]["gdp_yoy"], 6) == 0.011
      and [n for n in out["notes"] if "left blank" in n] == ["GDP growth for United Kingdom left blank: the OECD has no usable level for 2026 Q3 or 2025 Q3"], f"no year-earlier quarter: blank, and said once ({out['notes']})")

# in January the last figures are of the year before; a file short of a country is asked again after ten minutes, a whole one after six hours
seen, held = [], {}
with patch.object(C, "_today", lambda: dt.date(2027, 1, 4)), patch.object(C, "fetch", lambda url, **_: seen.append(url) or stat("hicp" if "hicp" in url else "gdp" if "gdp" in url else "unemp")), \
        patch.object(C, "cached_disk", lambda name, ttl, fn, partial_ttl=None: held.update({name: (ttl, partial_ttl)}) or fn()):
    for kind in FILES:
        E.latest(kind)
check([u.split("sinceTimePeriod=")[1] for u in seen] == ["2026-Q1", "2026-01", "2026-01"], f"{[u[-20:] for u in seen]}")
check(set(held.values()) == {(21600, 600)}, f"{held}")
out, _, _, _ = europe(feed(), today="2027-02-14")                                            # 30 November + 76 days
check("Older harmonised consumer prices: Euro area 2026-11, Germany 2026-11, France 2026-11, Sweden 2026-11, Switzerland 2026-11" in out["notes"], f"{out['notes']}")

# the three files are asked beside the other sources: a slow Eurostat takes none of their time
gate = threading.Event()
fresh()
with sources(today="2026-12-22"):
    def slow(kind):
        return {} if gate.wait(5) else (_ for _ in ()).throw(AssertionError("Eurostat was waited for before the yields were asked"))
    C._eurostat_latest = slow
    C.global_yields = lambda **_: gate.set() or {"results": GY}
    check(C.dispatch("country_monitor", {})["status"] == "ok", "the yields are asked while Eurostat is still answering")
check(C._contract.budget_for("country_monitor") == C._contract.budget_for("global_yields"), "the view that holds Global Yields has its time budget")
fresh()

# one country alone (the first page asks so): the same figures, without the curves and the central banks of the others
fresh()
with sources(today="2026-12-22"):
    asked = {"banks": [], "curves": []}
    banks = C._policy_series
    C.global_yields = lambda **_: (_ for _ in ()).throw(AssertionError("forty other countries were asked"))
    C._policy_series = lambda *codes: asked["banks"].append(codes) or banks()
    with patch.object(C, "yield_curve_table", lambda country, **_: asked["curves"].append(country) or {"sources": [C.src("Japan MoF")], "results": [
            {"maturity": m, "maturity_years": y, "yield": v, "as_of": "2026-11-20", "source": "Japan MoF (bond yields)"} for m, y, v in (("9Y", 9.0, 1.6), ("10Y", 10.0, 1.7), ("20Y", 20.0, 2.4))]}):
        one = C.dispatch("country_monitor", {"country": "japan"})
    C.global_yields = lambda **_: {"results": GY}
    whole = next(r for r in C.dispatch("country_monitor", {})["results"] if r["key"] == "japan")
    same = ("gdp_yoy", "gdp_q", "cpi_yoy", "cpi_m", "unemp", "unemp_m", "policy", "policy_d", "y10", "rates_as_of")
    check(len(one["results"]) == 1 and all(one["results"][0][k] == whole[k] for k in same) and one["results"][0]["y10"] == 1.7, f"one country has the figures of the whole table: {one['results']} {whole}")
    check(asked == {"banks": [(["JP"],), ()], "curves": ["japan"]}, f"and only its own curve and central bank are asked: {asked}")
    check([s["name"] for s in one["sources"]].count("Japan MoF") == 1 and "US Treasury" not in str(one["sources"]), f"and only its sources are named: {one['sources']}")
    try:
        C.dispatch("country_monitor", {"country": "atlantis"})
        error = None
    except C.CompositeError as e:
        error = e
    check(error is not None and error.kind == "input" and "atlantis" in str(error), "a country it does not have is refused by name")
fresh()

done("test_country_monitor")
