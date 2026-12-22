"""Offline IMF World Economic Outlook checks: figures typed from the published file of 2026-10-13, split fiscal years, economies
without projections, faults and wiring."""

from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused
from _fixtures import fault, no_retry_delays, serve

import composite as c
import xwidgets
from composite.macro import imf_fiscal as imf
from dashboards import layouts

NS = 'xmlns:message="http://www.sdmx.org/resources/sdmxml/schemas/v2_1/message"'
ROUTE = r"^https://api\.imf\.org/external/sdmx/2\.1/data/IMF\.RES,WEO/\.GGXWDG_NGDP\+GGXCNL_NGDP\.A$"
CODE = {v: k for k, v in imf.CODES.items()}
DATA = {
    ("USA", "debt"): ("2025", {2014: 104.5, 2024: 122.334277, 2025: 124.376732, 2026: 126.790227, 2031: 145.032981}),
    ("DEU", "debt"): ("2025", {2024: 61.405604, 2025: 62.658294, 2026: 64.564421}),
    ("JPN", "debt"): ("2024", {2023: 220.078316, 2024: 213.588773, 2025: 204.775338, 2026: 199.369134}),
    ("IND", "debt"): ("FY2024/25", {2023: 84.7, 2024: 84.805205, 2025: 84.260729, 2026: 83.079461}),
    ("ECU", "debt"): ("2025", {2024: 54.1, 2025: 52.9}),
    ("USA", "balance"): ("2025", {2024: -7.815748, 2025: -7.05768, 2026: -8.544444, 2031: -8.383971}),
    ("JPN", "balance"): ("2024", {2024: -1.656744, 2025: -0.709152}),
    ("G163", "balance"): ("2025", {2025: -3.002095, 2026: -3.592984}),
}


def weo(data=DATA, updated="2026-10-13T02:00:00Z", pad=True, scale="0", freq="A"):
    """The SDMX-ML file: a Group element with the label and a Series element with the figures, for every economy it always holds."""
    if pad:
        data = {**{(i, k): ("2010", {2010: 1.0}) for k in imf.VIEWS for i in imf.COVERED[k]}, **data}
    out = [f'<?xml version="1.0" encoding="UTF-8"?><message:StructureSpecificData {NS}><message:Header/><message:DataSet UPDATE_DATE="{updated}">']
    for (iso, kind), (label, points) in data.items():
        key = f'COUNTRY="{iso}" INDICATOR="{CODE.get(kind, kind)}"'
        out.append(f'<Group {key}' + (f' LATEST_ACTUAL_ANNUAL_DATA="{label}"' if label else "") + "/>")
        out.append(f'<Series {key} FREQUENCY="{freq}" SCALE="{scale}">' + "".join(f'<Obs TIME_PERIOD="{y}" OBS_VALUE="{v}"/>' for y, v in points.items()) + "</Series>")
    return ("".join(out) + "</message:DataSet></message:StructureSpecificData>").encode()


def ask(params, body):
    """The answer on an empty cache: (answer, requests, files kept on disk)."""
    c.reset_runtime_caches()
    c.reset_outbound()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({ROUTE: body}) as rec, no_retry_delays():
        return c.dispatch("imf_fiscal", params), rec.calls, len(list(c.CACHE_DIR.glob("*.json")))


def fails(params, body, kind, what):
    try:
        ask(params, body)
    except c.CompositeError as e:
        check(e.kind == kind, f"{what}: {kind} (got {e.kind}: {e})")
        return str(e)
    check(False, what + ": must fail")


# ---- client
check(c.provider_of(imf.URL) == "imf_weo", "the World Economic Outlook has its own HTTP policy")
check(c.provider_of("https://api.imf.org/external/sdmx/3.0/data/dataflow/IMF.STA/CPI") == "default" and c.provider_of("https://portwatch.imf.org/") == "default",
      "other IMF addresses keep the default one")
check([imf._last_actual(x) for x in ("2025", "FY2024/25", "", None, "n/a", "2025 (prel.)")] == [2025, 2024, None, None, None, None], "the IMF's year labels")

# ---- debt
debt, calls, saved = ask({"country": "united_states,germany,japan,india"}, weo())
check_as_of("imf_fiscal", debt, "2025-12-31")
check((calls, saved, debt["status"]) == (1, 1, "ok"), "one request, kept on disk")
solid = [t for t in debt["data"] if t["line"].get("dash") is None]
dashed = [t for t in debt["data"] if t["line"].get("dash") == "dash"]
check([t["name"] for t in solid] == ["United States  124.4% (2025), 145.0% (2031 proj.)", "Germany  62.7% (2025), 64.6% (2026 proj.)",
                                     "Japan  213.6% (2024), 199.4% (2026 proj.)", "India  84.8% (2024), 83.1% (2026 proj.)"], "latest actual figure and last projection")
check([t["x"][-1] for t in solid] == [2025, 2025, 2024, 2024] and [t["x"][0] for t in dashed] == [2025, 2025, 2024, 2024],
      "each line turns to dashes after its own latest actual year")
check(solid[2]["y"] == [220.078316, 213.588773] and dashed[2]["y"] == [213.588773, 204.775338, 199.369134], "published figures, unrounded")
check(dashed[0]["y"] == [124.376732, 126.790227, None, None, None, None, 145.032981], "missing years stay a gap")
check(dashed[0]["hoverinfo"][:2] == ["none", "all"] and all(not t["showlegend"] and t["legendgroup"] == s["legendgroup"] for s, t in zip(solid, dashed)),
      "the joining year is named once, and both parts hide together")
check(debt["layout"]["shapes"][0]["x0"] == 2025 and debt["layout"]["annotations"][0]["x"] == 2025, "divider at the newest actual year")
check(debt["notes"] == ["Latest actual year according to the IMF: Japan 2024, India FY2024/25. Later years are dashed.",
                        "A split fiscal year counts as actual only up to its first calendar year."], "earlier actual years are named")
check(debt["summary"][2] == {"country": "Japan", "latest_actual": "2024", "level_year": 2024, "level": 213.588773, "projection_year": 2026, "projection": 199.369134}, "summary")
check(solid[0]["x"][0] == 2024 and ask({"country": "USA", "range": "MAX"}, weo())[0]["data"][0]["x"][0] == 2014, "the range counts back from the newest actual year")
check("13 Oct 2026" in debt["convention"] and "Gross debt" in debt["convention"] and debt["units"] == {"level": "pct", "projection": "pct"}
      and debt["layout"]["yaxis"]["ticksuffix"] == "%", "edition, definition and unit")
check(debt["sources"] == c.static_sources("imf_fiscal"), "IMF attribution")

# ---- balance
bal, _, _ = ask({"view": "balance", "country": "USA,euro_area"}, weo())
check(bal["data"][0]["name"] == "United States  -7.1% (2025), -8.4% (2031 proj.)" and bal["data"][2]["name"] == "Euro area  -3.0% (2025), -3.6% (2026 proj.)", "signed deficits")
check("below zero is a deficit" in bal["convention"] and bal["notes"] == [], "sign stated")
old, _, _ = ask({"view": "balance", "country": "japan"}, weo())
check_as_of("imf_fiscal", old, "2024-12-31", "Japan alone: actual data end a year earlier")
check(old["notes"] == [] and old["layout"]["shapes"][0]["x0"] == 2024, "nothing older to name")

# ---- coverage
ends, _, _ = ask({"country": "ecuador"}, weo())
check(ends["notes"] == ["No projections in this edition for Ecuador."] and "shapes" not in ends["layout"] and len(ends["data"]) == 1
      and ends["data"][0]["name"] == "Ecuador  52.9% (2025)" and ends["summary"][0]["projection"] is None, "an economy without projections")
mixed, _, _ = ask({"country": "japan,venezuela"}, weo())
check(mixed["notes"][0] == "The IMF publishes no gross debt for Venezuela." and mixed["status"] == "ok", "an economy the IMF does not cover")
fails({"country": "yemen"}, weo(), "not_covered", "no debt figure for the only economy asked")
unsaid, _, _ = ask({"country": "germany"}, weo({**DATA, ("DEU", "debt"): ("", DATA["DEU", "debt"][1])}))
check(unsaid["notes"] == ["The IMF does not name the latest actual year of Germany: dashed from 2026."] and unsaid["data"][0]["x"] == [2024, 2025], "no label")
short, _, saved = ask({"country": "united_states"}, weo(pad=False))
check(short["status"] == "partial" and saved == 0 and len(short["data"]) == 2, "a file cut short is partial and not kept on disk")
fails({"country": "canada"}, weo(pad=False), "upstream", "a country missing from a short file is the file's fault")
many, _, _ = ask({"country": ",".join(list(imf.ECONOMIES)[:10])}, weo())
check(len(many["summary"]) == 8 and "left out: Antigua and Barbuda, Australia." in " ".join(many["notes"]), "at most eight lines, the rest named")
check("proj." not in ask({"country": "USA,DEU,IND,ECU,JPN"}, weo())[0]["data"][0]["name"], "five lines or more: short legends")
check(len(imf.ECONOMIES) == len(imf.KEYS) == len(imf.COUNTRY_OPTIONS) == 198 and [len(imf.COVERED[k]) for k in imf.VIEWS] == [194, 198], "198 economies")
check(imf._economies("Czech_Republic,South Korea,turkiye,G163,korea") == ["CZE", "KOR", "TUR", "G163"], "dashboard keys, codes and names")
names = {o["value"] for o in imf.COUNTRY_OPTIONS}
check(set(imf.DEFAULT.split(",")) <= names and all(imf._economies(k) for k in names), "every option is accepted")
c.reset_runtime_caches()
with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({ROUTE: weo()}) as rec:
    got = [c.dispatch("imf_fiscal", {"country": "USA", "view": v})["summary"][0]["level"] for v in ("debt", "balance", "debt")]
    check(got == [124.376732, -7.05768, 124.376732] and rec.calls == 1, "one file for both views, kept apart")

# ---- faults
good = weo()
for what, broken in (("an HTML page", b"<html><body>down</body></html>"), ("not XML", b"down"), ("a cut file", good[:-200]), ("no series", weo({}, pad=False)),
                     ("no edition date", weo(updated="")), ("a scaled series", weo(scale="6")), ("another frequency", weo(freq="Q")),
                     ("an unknown indicator", weo({("USA", "NGDP_RPCH"): ("2025", {2025: 2.0})})), ("a repeated series", good.replace(b"</message:DataSet>",
                      b'<Series COUNTRY="USA" INDICATOR="GGXWDG_NGDP" FREQUENCY="A" SCALE="0"/></message:DataSet>')),
                     ("an unreadable year", good.replace(b'"2031"', b'"2031-Q1"'))):
    fails({}, broken, "upstream", what)
for kind, expected in (("http429", "rate_limited"), ("http5xx", "upstream"), ("http404", "upstream"), ("timeout", "timeout")):
    c.reset_runtime_caches()
    c.reset_outbound()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), no_retry_delays(), fault(kind):
        try:
            c.dispatch("imf_fiscal", {})
            check(False, f"{kind} must fail")
        except c.CompositeError as e:
            check(c.core.contract.kind_of(e) == expected, f"{kind} is {expected} (got {e.kind})")
c.reset_outbound()
refused("imf_fiscal", {"view": "net"}, "input")
refused("imf_fiscal", {"range": "5Y"}, "input")
refused("imf_fiscal", {"country": "united_states,atlantis"}, "input")

# ---- wiring
w = xwidgets.widgets()["x_imf_fiscal"]
check(w["endpoint"] == "/x/imf_fiscal" and w["source"] == ["IMF"] and next(p for p in w["params"] if p["paramName"] == "view")["value"] == "debt", "card")
snap = next(t for d in layouts.DASHBOARDS if d["id"] == "macro-country" for t in d["tabs"] if t["name"] == "Snapshot")["auto"]
check([(i["ep"], i["params"]["view"]) for i in snap[-2:]] == [("x:imf_fiscal", "debt"), ("x:imf_fiscal", "balance")], "Snapshot: appended last")
done("test_imf_fiscal")
