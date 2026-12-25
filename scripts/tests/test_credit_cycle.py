"""The credit cycle (Fed GZ spread and excess bond premium) and weekly dealer transactions in securitized products
(terminal/composite/credit/cycle_flows.py), offline. The Fed months are the published ones except November 2025 (round figures); dealer weeks mix published and made-up values."""

import re
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir, refused
from _fixtures import no_retry_delays, serve

import composite as c
import xwidgets
from composite.credit import cycle_flows as CF
from dashboards import layouts

# ================================================================ the Fed file: percentage points and a 0-1 probability
HEAD = "date,gz_spread,ebp,est_prob\n"
JAN73 = "1973-01-01,1.1307714053429057,-0.04645670406769597,0.18263642236763708\n"
OCT08 = "2008-10-01,7.1380297704125555,3.41943442056339,0.9997211738974257\n"
APR20 = "2020-04-01,2.885220268986319,0.6556325516490129,0.490902538683648\n"
NOV25 = "2025-11-01,1.0,-0.2,0.1\n"
SEP26 = "2026-09-01,0.9267986333868166,-0.3849709493463589,0.09161243343850262\n"
OCT26 = "2026-10-01,1.0178225951406572,-0.2582627633018715,0.12067619614881347\n"
NOV26 = "2026-11-01,1.084729713000313,-0.07229472449092134,0.1741625372468493\n"
FULL = HEAD + JAN73 + OCT08 + APR20 + NOV25 + SEP26 + OCT26 + NOV26
USREC = [("2007-11-01", 0.0), ("2007-12-01", 1.0), ("2009-06-01", 1.0), ("2009-07-01", 0.0)]


def ask(text, **params):
    """One answer from this file with empty caches, and how many files it left on disk."""
    c.reset_runtime_caches()
    tmp = make_tmp_dir()
    with patch.object(c, "CACHE_DIR", tmp), patch.object(c, "fetch", return_value=text), patch.object(c, "_fred_points", return_value=USREC):
        return c.dispatch("credit_cycle", params), len(list(tmp.glob("fed_ebp.json")))


check(c.provider_of(CF.EBP_URL) == "fed_ebp" and c.provider_of("https://www.federalreserve.gov/econres/notes/feds-notes/other.htm") == "default"
      and c.provider_of("https://www.federalreserve.gov/releases/z1/current/z1_csv_files.zip") == "fed_z1", "the policy covers that one file")

out, saved = ask("\ufeff" + FULL)
gz, ebp = out["data"]
check_as_of("credit_cycle", out, "2026-11-01")
check(saved == 1 and out["status"] == "ok", "a complete file is kept on disk")
check(gz["x"][0] == "1973-01-01" and gz["y"] == [113.1, 713.8, 288.5, 100.0, 92.7, 101.8, 108.5], "GZ spread: percentage points x 100 = bp, since 1973")
check(ebp["y"] == [-4.6, 341.9, 65.6, -20.0, -38.5, -25.8, -7.2], "excess bond premium in bp")
check(gz["name"] == "GZ spread  108 bp" and ebp["name"] == "Excess bond premium  -7 bp", f"names say the last month ({gz['name']}, {ebp['name']})")
# 108.5 - 101.8 = 6.7; against November 2025: 108.5 - 100.0 = 8.5 and -7.2 - (-20.0) = 12.8
check(out["summary"] == {"gz_spread": 108.5, "ebp": -7.2, "recession_prob": 17.4, "gz_chg_1m": 6.7, "gz_chg_12m": 8.5, "ebp_chg_12m": 12.8},
      f"changes against the same months ({out['summary']})")
check(out["units"]["gz_spread"] == "bp" and out["units"]["recession_prob"] == "pct" and out["controls"] == {"freq": "monthly", "ranges": c.MONTHLY_RANGES, "range": "MAX"}, "units and controls")
check([(s["x0"], s["x1"]) for s in out["layout"]["shapes"]] == [("2007-12-01", "2009-07-01")] and [s["name"] for s in out["sources"]] == ["Federal Reserve", "FRED"], "recessions shaded by default, with their source")
check(any("ICE BofA" in n and "never join" in n for n in out["notes"]) and not any("ICE" in str(t.get("name")) for t in out["data"]), "never joined to the ICE spreads")

prob, _ = ask(FULL, view="prob", range="10Y", shade="none")
check(len(prob["data"]) == 1 and prob["data"][0]["x"][0] == "2020-04-01" and prob["data"][0]["y"] == [49.1, 10.0, 9.2, 12.1, 17.4], "the 0-1 probability as percent, last ten years")
check("12M recession probability: 17%" in prob["layout"]["annotations"][0]["text"] and "shapes" not in prob["layout"] and len(prob["sources"]) == 1, "no shading when it is off")

old, _ = ask(HEAD + OCT08 + SEP26 + "2026-10-01,,,\n")
check_as_of("credit_cycle", old, "2026-09-01", "newest month still empty")
check(old["summary"]["gz_chg_1m"] is None and old["summary"]["gz_chg_12m"] is None, "a change needs the exact month")
part, saved = ask(HEAD + OCT26 + "2026-11-01,1.08,,0.17\n")
check(part["status"] == "partial" and saved == 0 and part["summary"]["ebp"] is None and part["data"][1]["name"] == "Excess bond premium", "a last month without its premium: partial, not saved")
odd, _ = ask(HEAD + OCT26 + NOV26.replace("0.1741625372468493", "17.4"), view="prob")
check(odd["summary"]["recession_prob"] is None and odd["data"][0]["y"] == [12.1, None], "a probability above 1 is not a probability")

for broken in ("", "<html>moved</html>", HEAD, "date,gz_spread\n2026-11-01,1.0\n", HEAD + NOV26 + NOV26, HEAD + "Nov 2026,1,1,0.1\n"):
    try:
        ask(broken)
        check(False, "an unreadable file must fail")
    except c.CompositeError as e:
        check(e.kind == "upstream", f"unreadable file: upstream ({e})")
refused("credit_cycle", {"view": "oas"}, "input")
refused("credit_cycle", {"range": "2W"}, "input")

# ================================================================ weekly dealer transactions, $mn, weeks ended Wednesday
PD = {"PDTRAB-TOT": {"2020-03-18": "4435", "2025-12-10": "9000", "2026-11-25": "6774", "2026-12-02": "*", "2026-12-09": "3984"},
      "PDTRMBSNA-R": {"2020-03-18": "2162", "2026-11-25": "3461", "2026-12-02": "521", "2026-12-09": "2556"},
      "PDTRMBSNA-O": {"2020-03-18": "1384", "2026-11-25": "672", "2026-12-02": "1000"},
      "PDTRMBSRPT-CT": {"2020-03-18": "327455", "2021-12-29": "84792", "2022-01-05": "195849", "2026-12-02": "143157", "2026-12-09": "281228"},
      "PDTRMBSRPT-DRT": {"2020-03-18": "91239", "2021-12-29": "38470", "2022-01-05": "111478", "2026-12-02": "126751", "2026-12-09": "266892"},
      "PDTRMBSRPT-SPCT": {"2022-01-05": "27604", "2026-12-02": "28239", "2026-12-09": "98381"}}
TODAY = "2026-12-21"


def trades(down=(), **params):
    def answer(url):
        key = re.search(r"/api/pd/get/([A-Z0-9\-]+)\.json", url).group(1)
        return "http5xx" if key in down else {"pd": {"timeseries": [{"asofdate": d, "keyid": key, "value": v} for d, v in PD[key].items()]}}
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), serve({r"markets\.newyorkfed\.org/api/pd/get/": answer}), no_retry_delays():
        res = c.dispatch("dealer_transactions", dict(params, today=TODAY))
    return res, {t["name"].split("  ")[0]: t for t in res["data"]}


out, tr = trades(range="1Y")
check_as_of("dealer_transactions", out, "2026-12-09", "credit products")
check(tr["ABS"]["x"] == ["2026-11-25", "2026-12-02", "2026-12-09"] and tr["ABS"]["y"] == [6.774, None, 3.984] and tr["ABS"]["name"] == "ABS  $4.0bn",
      "ABS $3,984 mn = $3.984 bn; the withheld week is a gap, not a line across it")
check(tr["Non-agency RMBS"]["y"] == [3.461, 0.521, 2.556] and tr["Non-agency CMBS"]["y"] == [0.672, 1.0, None], "a member a week behind ends a week earlier")
check(any("withholds the week: ABS 2026-12-02." in n for n in out["notes"]), f"the withheld week is said ({out['notes']})")
check(any("Non-agency CMBS to 2026-12-02" in n for n in out["notes"]) and any("counts twice" in n for n in out["notes"]), "the notes name it, and say volumes are gross")
# 52 weeks up to 9 December 2026 start with 17 December 2025: 10 December 2025 is the 53rd. (6.774 + 3.984) / 2 = 5.379
check(out["summary"]["abs"] == 3.984 and out["summary"]["abs_avg_52w"] == 5.379, f"52-week average ({out['summary']})")
check(set(out["units"].values()) == {"usd_bn"} and out["layout"]["shapes"] == [] and out["controls"]["range"] == "1Y", "USD bn, no form change inside a year")

out, tr = trades(group="tba", range="10Y")
check_as_of("dealer_transactions", out, "2026-12-09", "TBAs")
check(tr["TBA cash"]["y"] == [327.455, 84.792, None, 195.849, 143.157, 281.228] and tr["TBA cash"]["x"][1:4] == ["2021-12-29", "2022-01-05", "2022-01-05"],
      "TBA cash breaks where specified pools leave the line")
check(tr["TBA dollar rolls"]["y"][-1] == 266.892 and tr["TBA dollar rolls"]["name"] == "TBA dollar rolls  $266.9bn" and len(out["data"]) == 3, "dollar rolls are their own line, no total")
check(tr["Specified pools, cash"]["y"] == [27.604, 28.239, 98.381] and tr["Specified pools, cash"]["x"][0] == "2022-01-05", "specified pools from the 2022 form")
check([s["x0"] for s in out["layout"]["shapes"]] == ["2022-01-05", "2024-07-03"] and any("Before 5 January 2022" in n for n in out["notes"]), "both later form changes marked")
out, tr = trades(group="tba", range="3Y")
check(None not in tr["TBA cash"]["y"] and not any("Before 5 January 2022" in n for n in out["notes"]), "no break when the range starts after it")

out, tr = trades(down=("PDTRMBSNA-R",), range="1Y")
check(out["status"] == "partial" and "Non-agency RMBS" not in tr and any("Non-agency RMBS" in n for n in out["notes"]), "one series down: partial and named")
for kind in ("upstream", "timeout", "rate_limited", "unavailable"):
    c.reset_runtime_caches()
    with patch.object(c, "CACHE_DIR", make_tmp_dir()), patch.object(c, "fetch", side_effect=c.CompositeError(f"NY Fed: {kind}", kind=kind)):
        try:
            c.dispatch("dealer_transactions", {"today": TODAY})
            check(False, "every series down must fail")
        except c.CompositeError as e:
            check(e.kind == kind and "sent no" not in str(e), f"every series down for one reason: {kind} ({e.kind}: {e})")
with patch.dict(PD, {"PDTRAB-TOT": {"2020-03-18": "4435"}}):
    out, tr = trades(range="1Y")
    check("ABS" not in tr and any("Nothing in this range from: ABS (last 2020-03-18)" in n for n in out["notes"]), "a series that ended is named")
refused("dealer_transactions", {"group": "corporates"}, "input")
refused("dealer_transactions", {"range": "2W"}, "input")

# ================================================================ wiring
cards = xwidgets.widgets()
check(cards["x_credit_cycle"]["endpoint"] == "/x/credit_cycle" and cards["x_dealer_transactions"]["endpoint"] == "/x/dealer_transactions", "two cards")
check(next(p for p in cards["x_credit_cycle"]["params"] if p["paramName"] == "shade")["value"] == "rec", "the card opens with recessions shaded")
credit = next(d for d in layouts.DASHBOARDS if d["id"] == "credit")
spreads = next(t for t in credit["tabs"] if t["name"] == "Spreads")
row = next(r for r in spreads["rows"] if any(e["ep"] == "x:credit_cycle" for e in r))
check([e["params"].get("preset") or e["ep"] for e in row] == ["credit_regions", "x:credit_cycle"], "Credit > Spreads: the cycle beside the spreads by region")
done("test_credit_cycle")
