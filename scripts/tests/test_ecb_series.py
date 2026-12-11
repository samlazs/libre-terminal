"""Euro-area 10-year yields and spreads come from the ECB's own convergence-criterion series (IRS), keyless and a month
fresher than FRED's OECD mirror (IRLTLT01*); the U.K. line stays on FRED. Values below are hand-computed."""

from _common import check, done, make_tmp_dir

import composite as c

IRS = "IRS.M.{}.L.L40.CI.0000.EUR.N.Z"

# ---- parsing the data-only CSV: monthly periods become month starts, blank and non-numeric values are dropped
txt = ("KEY,FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\n"
       "IRS.M.IT,M,IT,2026-11,4.497\n"
       "IRS.M.IT,M,IT,2026-09,\n"
       "IRS.M.IT,M,IT,2026-10,4.68\n"
       "IRS.M.IT,M,IT,2026-08,NaN\n")
check(c.parse_ecb_csv(txt) == [["2026-10-01", 4.68], ["2026-11-01", 4.497]], "ECB CSV: month starts, oldest first, blanks dropped")
check(c.parse_ecb_csv("") == [], "an empty answer parses to no points")

# ---- the curated sets: euro-area legs on the ECB, no OECD mirror left for them
legs = [sid for _l, sid, _m in c.MACRO_SETS["euro_10y"][3]] + [p for _l, sid, _m in c.MACRO_SETS["euro_spreads"][3] for p in sid[5:].split("-", 1)]
check(all(s == "ECB:" + IRS.format(cc) for s, cc in zip(legs[:4], ("DE", "FR", "IT", "ES"))), "euro_10y: Germany, France, Italy, Spain from ECB IRS")
check(legs[4] == "IRLTLT01GBM156N", "euro_10y: the U.K. (outside the IRS euro set) stays on FRED")
check(not any(s.startswith("IRLTLT01") and not s.endswith("GBM156N") for s in legs), "no euro-area OECD mirror series remains")
check(all(m == 100 for _l, _s, m in c.MACRO_SETS["euro_spreads"][3]) and c.MACRO_SETS["euro_spreads"][1] == " bp", "spreads stay in bp")

# ---- fetch: the ECB is asked once per series (data-only CSV); an unknown series is not_covered, not an outage
tmp = make_tmp_dir("ecb-")
saved = c.CACHE_DIR, c.fetch, c._ecb_one, c._fred_any
asked = []
try:
    c.CACHE_DIR = tmp
    c._cache.clear()

    def fake_fetch(url, **kw):
        asked.append(url)
        if ".XX." in url:
            e = c.CompositeError("HTTP 404", kind="upstream")
            e.http_status = 404
            raise e
        return txt
    c.fetch = fake_fetch
    got = c._ecb_one(IRS.format("IT"))
    check(got["pts"] == [["2026-10-01", 4.68], ["2026-11-01", 4.497]] and got["meta"]["units"] == "percent", "one ECB series: points and units")
    check(asked == ["https://data-api.ecb.europa.eu/service/data/IRS/M.IT.L.L40.CI.0000.EUR.N.Z?format=csvdata&detail=dataonly"], "the ECB URL: flow / key, data-only CSV")
    try:
        c._ecb_one(IRS.format("XX"))
        check(False, "an unknown ECB series raises")
    except c.CompositeError as e:
        check(e.kind == "not_covered" and "no series" in str(e), "an unknown ECB series is not_covered")
    # a dataflow without a known unit is refused before any request: EUR/USD (EXR) labelled "percent" would read "1.08%"
    asked.clear()
    try:
        c._ecb_one("EXR.M.USD.EUR.SP00.A")
        check(False, "an unsupported ECB dataflow raises")
    except c.CompositeError as e:
        check(e.kind == "not_covered" and "EXR" in str(e) and "IRS" in str(e), "an unsupported ECB dataflow is not_covered and names the supported ones")
    check(asked == [], "an unsupported ECB dataflow asks the ECB nothing")

    # ---- the spread chart: Italy minus Germany, month by month (hand-computed: Oct 4.680 - 3.416 = 1.264; Nov 4.497 - 3.293 = 1.204)
    ECB = {IRS.format("IT"): [["2026-10-01", 4.68], ["2026-11-01", 4.497]],
           IRS.format("DE"): [["2026-09-01", 3.474], ["2026-10-01", 3.416], ["2026-11-01", 3.293]],
           IRS.format("FR"): [["2026-11-01", 4.81]], IRS.format("ES"): [["2026-11-01", 3.888]]}
    c._ecb_one = lambda key: {"pts": ECB[key], "meta": {"title": "", "units": "percent"}}

    def no_fred(ids, start):
        raise AssertionError("FRED asked for " + ",".join(ids))
    c._fred_any = no_fred
    sid = "DIFF:ECB:" + IRS.format("IT") + "-ECB:" + IRS.format("DE")
    data, _m = c._series([sid], "2026-01-01")
    check([d for d, _v in data[sid]] == ["2026-10-01", "2026-11-01"], "BTP-Bund: only months both legs have")
    check(all(abs(v - w) < 1e-9 for (_d, v), w in zip(data[sid], (1.264, 1.204))), "BTP-Bund: 1.264 then 1.204 points (126.4 / 120.4 bp)")
    data, _m = c._series([sid], "2026-11-01")
    check(len(data[sid]) == 1 and abs(data[sid][0][1] - 1.204) < 1e-9, "the chart start cuts the spread too")

    # ---- the yields chart: four ECB lines and the U.K. from FRED in one call
    c._fred_any = lambda ids, start: ({i: [["2026-10-01", 5.3393]] for i in ids}, {})
    ids = [s for _l, s, _m in c.MACRO_SETS["euro_10y"][3]]
    data, _m = c._series(ids, "2026-01-01")
    check(data["ECB:" + IRS.format("FR")] == [["2026-11-01", 4.81]] and data["IRLTLT01GBM156N"] == [["2026-10-01", 5.3393]], "euro_10y: ECB and FRED lines side by side")

    # ---- the chart: the card is dated 2026-11 by the ECB lines; the U.K. line, a month behind on FRED, says so in its legend
    out = c.macro_chart(preset="euro_10y", since="2026")
    by = {t["name"].split("  ")[0]: t["name"] for t in out["data"]}
    check(out["as_of"].startswith("2026-11"), "euro_10y: dated by the newest line, 2026-11")
    check(by["United Kingdom"] == "United Kingdom  5.34% (latest 2026-10)", f"the U.K. line names its older month ({by['United Kingdom']})")
    check(by["Germany"] == "Germany  3.29%" and by["Italy"] == "Italy  4.50%", "lines up to date carry no tag")
finally:
    c.CACHE_DIR, c.fetch, c._ecb_one, c._fred_any = saved
    c._cache.clear()

# ---- sources: named ECB, linked to the series page on the ECB Data Portal
s = c.series_source("ECB:" + IRS.format("IT"))
check(s["name"] == "ECB" and s["url"] == "https://data.ecb.europa.eu/data/datasets/IRS/" + IRS.format("IT"), "ECB series link to the Data Portal")
check("convergence" in s["detail"], "the ECB series says what it is")
s = c.series_source("DIFF:ECB:" + IRS.format("IT") + "-ECB:" + IRS.format("DE"))
check(s["name"] == "ECB" and s["detail"] == f"calculated: {IRS.format('IT')} minus {IRS.format('DE')}", "a spread names the ECB and how it is calculated")
check(c.series_source("DIFF:DGS10-DGS2")["name"] == "FRED", "a FRED spread still names FRED")
names = {x["name"] for x in c.static_sources("macro_chart", {"preset": "euro_10y"})}
check(names == {"ECB", "FRED"}, f"euro_10y names the ECB and FRED ({names})")
check({x["name"] for x in c.static_sources("macro_chart", {"preset": "euro_spreads"})} == {"ECB"}, "euro_spreads names only the ECB")

done("test_ecb_series")
