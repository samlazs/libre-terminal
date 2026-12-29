"""The Federal Reserve and ECB policy rates come from their own daily series where BIS runs a week behind: parsing, dates,
source and note of each rate, and the BIS rate under its own date when an official series does not answer.

The days and rates are those published on Monday 2026-12-21; expected values are typed by hand."""

import datetime as dt
import json
import time
from unittest.mock import patch

from _common import check, check_as_of, done, make_tmp_dir

import composite as C
import policy_path as pp
from composite.core import http as HTTP

MON = dt.date(2026, 12, 21)
BIS_D = {"US": [("2025-12-15", 3.625), ("2026-09-17", 3.875), ("2026-12-09", 3.875)],
         "XM": [("2025-12-15", 2.0), ("2026-06-17", 2.25), ("2026-09-16", 2.5), ("2026-12-15", 2.5)],
         "GB": [("2025-12-15", 4.0), ("2026-11-04", 3.75), ("2026-11-05", 4.0), ("2026-12-14", 4.0)]}
BIS_M = {k: [("2025-11", 3.0), ("2026-10", v[-1][1]), ("2026-11", v[-1][1])] for k, v in BIS_D.items()}


def fed(*days):
    return {"refRates": [{"effectiveDate": d, "type": "EFFR", "percentRate": e, "targetRateFrom": lo, "targetRateTo": hi} for d, e, lo, hi in days]}


FED = fed(("2026-12-18", 4.14, 4.0, 4.25), ("2026-12-10", 4.14, 4.0, 4.25), ("2026-12-09", 3.89, 3.75, 4.0), ("2025-12-17", 3.64, 3.5, 3.75))
HEAD = "KEY,FREQ,REF_AREA,CURRENCY,PROVIDER_FM,INSTRUMENT_FM,PROVIDER_FM_ID,DATA_TYPE_FM,TIME_PERIOD,OBS_VALUE\n"


def ecb(daily, changes=()):
    return HEAD + "".join(f"FM.{f}.U2.EUR.4F.KR.DFR.LEV,{f},U2,EUR,4F,KR,DFR,LEV,{d},{v}\n" for f, rows in (("B", changes), ("D", daily)) for d, v in rows)


ECB_DAYS = [("2025-12-19", 2), ("2026-06-17", 2.25), ("2026-09-15", 2.25), ("2026-09-16", 2.5), ("2026-12-21", 2.5), ("2026-12-22", 2.5)]
ECB = ecb(ECB_DAYS, [("2026-09-16", 2.5), ("2026-12-23", 2.75)])
DOWN = C.CompositeError("did not answer in time.", kind="timeout")


def ask(view, params=None, fed_body=FED, ecb_body=ECB, today=MON, daily=BIS_D, monthly=None, disk=None):
    """(answer, hosts asked, files saved) with the two official feeds faked where they are fetched."""
    asked = []

    def fetch(url, parse="bytes", **_):
        asked.append(url)
        body = fed_body if "newyorkfed" in url else ecb_body
        if isinstance(body, Exception):
            raise body
        return body

    def bis_daily():
        if isinstance(daily, Exception):
            raise daily
        return daily

    def bis_monthly():
        if isinstance(monthly, Exception):
            raise monthly
        return BIS_M
    C.reset_runtime_caches()
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", fetch), patch.object(C, "_today", lambda: today), \
            patch.object(C._contract, "latest_possible", lambda: (today + dt.timedelta(days=1)).isoformat()), \
            patch.object(C, "_bis_policy", bis_monthly), patch.object(C, "_bis_policy_daily", bis_daily):
        for name, days_old, value in disk or ():
            (C.CACHE_DIR / f"{name}.json").write_text(json.dumps({"t": time.time() - days_old * 86400, "v": value}), encoding="utf-8")
        out = C.dispatch(view, params or {})
        return out, asked, sorted(p.stem for p in C.CACHE_DIR.glob("*.json"))


def names(out):
    return [s["name"] for s in out["sources"]]


# ---- one path-scoped policy each
check(C.provider_of("https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate=2026-12-01") == "nyfed_effr"
      and C.provider_of("https://data-api.ecb.europa.eu/service/data/FM/D+B.U2.EUR.4F.KR.DFR.LEV") == "ecb_fm", "the two feeds have their own HTTP policy")
check(C.provider_of("https://markets.newyorkfed.org/api/rates/secured/sofr/search.json") == "default"
      and C.provider_of("https://markets.newyorkfed.org/api/pd/get/X.json") == "nyfed_pd"
      and C.provider_of("https://data-api.ecb.europa.eu/service/data/IRS/M.IT.L.L40.CI.0000.EUR.N.Z") == "default", "other files of those hosts keep theirs")
check(set(HTTP.PROVIDERS["nyfed_pd"]) == set(HTTP.PROVIDERS["nyfed_effr"]) == set(HTTP.PROVIDERS["ecb_fm"]), "every policy field stated")
check(HTTP.PROVIDERS["ecb_fm"]["timeout"] * HTTP.PROVIDERS["ecb_fm"]["attempts"] < C._contract.budget_for("policy_rates") - 10, "a silent ECB leaves the card time to answer")

# ---- policy rates: the decision BIS does not have yet
out, asked, saved = ask("policy_rates")
row = {r["code"]: r for r in out["results"]}
check_as_of("policy_rates", out, "2026-12-21", "the ECB's rate of today")
us, ea, gb = row["US"], row["XM"], row["GB"]
check((us["rate"], us["as_of"], us["previous"], us["last_move"], us["last_move_bp"]) == (4.125, "2026-12-18", 3.875, "2026-12-10", 25),
      f"Fed: midpoint of 4.00-4.25 from 10 December, where BIS still has 3.875: {us}")
check(us["chg_1y"] == 50 and us["note"] == "midpoint of the 4.00\u20134.25% target range; effective rate 4.14%", f"Fed: 4.125 - 3.625 a year ago = 50 bp: {us}")
check((ea["rate"], ea["as_of"], ea["last_move"], ea["chg_1y"]) == (2.5, "2026-12-21", "2026-09-16", 50), f"ECB: today's rate, not tomorrow's: {ea}")
check(ea["note"] == "deposit facility rate; 2.75% from 2026-12-23", "ECB: the decided change is said, not applied")
check((us["vs_us"], ea["vs_us"], gb["vs_us"]) == (0, -162.5, -12.5), "differentials against the new Fed rate: 2.5 - 4.125 and 4.0 - 4.125, to the tenth of a basis point")
check(gb["as_of"] == "2026-12-14" and "note" not in gb and names(out) == ["BIS", "NY Fed", "ECB"] and out["status"] == "ok", "the others stay with BIS")
check(len(asked) == 2 and saved == ["ecb_dfr_daily", "fed_target_daily"], "one request to each, both kept on disk")
check("startDate=2025-11-16&endDate=2026-12-21" in "".join(asked) and "D+B.U2.EUR.4F.KR.DFR.LEV?startPeriod=2025-11-16" in "".join(asked), "400 days asked for")

out, _, _ = ask("policy_rates", today=dt.date(2026, 12, 23), ecb_body=ecb(ECB_DAYS + [("2026-12-23", 2.75), ("2026-12-24", 2.75)], [("2026-12-23", 2.75)]))
ea = next(r for r in out["results"] if r["code"] == "XM")
check_as_of("policy_rates", out, "2026-12-23", "the day the ECB change takes effect")
check((ea["rate"], ea["last_move"], ea["last_move_bp"], ea["note"]) == (2.75, "2026-12-23", 25, "deposit facility rate"), f"the change applies on its day: {ea}")

# ---- one way to write a policy rate, in the table, the legend and the hover: 4.125, never 4.12 here and 4.13 there
from composite.rates import policy as PR  # noqa: E402

check([PR.rate_text((lo + hi) / 2) for lo, hi in ((4.0, 4.25), (3.75, 4.0), (5.25, 5.5), (5.0, 5.25))] == ["4.125", "3.875", "5.375", "5.125"], "midpoints of the ranges: three decimals")
check([PR.rate_text(v) for v in (2.75, 2, 0.5, -0.1, 14.75, 0)] == ["2.75", "2.00", "0.50", "-0.10", "14.75", "0.00"], "two decimals where that is the figure")
hist, _, _ = ask("policy_rate_history", {"central_bank": "US,XM", "start": "2025"})
fed_line, ecb_line = hist["data"]
check(fed_line["name"] == "United States  4.125% midpoint" and ecb_line["name"].endswith("  2.50%"), f"the legend: {fed_line['name']} | {ecb_line['name']}")
check(fed_line["text"][-1] == "4.125" and fed_line["y"][-1] == 4.125 and fed_line["hovertemplate"].startswith("%{text}%") and len(fed_line["text"]) == len(fed_line["y"]), "the hover: the same figure as the legend")
import xwidgets  # noqa: E402

defs = {w: {c["field"]: c for c in d["data"]["table"].get("columnsDefs") or []} for w, d in xwidgets.widgets().items()}
for wid, field, who in (("x_policy_rates", "rate", ("code", "US")), ("x_policy_rates", "previous", None), ("x_global_yields", "policy", ("key", "united_states")), ("x_country_monitor", "policy", ("key", "united_states"))):
    c = defs[wid][field]
    check((c["decimalPlaces"], c["maxDecimals"], c["suffix"]) == (2, 3, "%"), f"{wid}.{field}: two decimals, three where needed")
    check((c.get("word") or {}).get("text") == ("midpoint" if who else None) and (not who or (c["word"]["field"], c["word"]["is"]) == who and who[0] in defs[wid]), f"{wid}.{field}: the Fed's figure says midpoint")
check("maxDecimals" not in defs["x_global_yields"]["y10"], "market yields keep their own decimals")

# ---- an official series that does not answer, or answers nonsense: BIS under its own date, said
out, _, saved = ask("policy_rates", ecb_body=DOWN)
ea = next(r for r in out["results"] if r["code"] == "XM")
check_as_of("policy_rates", out, "2026-12-18", "ECB down: the Fed's day is the newest")
check((ea["rate"], ea["as_of"]) == (2.5, "2026-12-15") and "note" not in ea and names(out) == ["BIS", "NY Fed"], f"ECB down: BIS and its date: {ea}")
check(out["status"] == "fallback" and out["notes"] == ["BIS policy rate for the euro area used instead: the ECB's own series is not available just now"],
      f"and the answer says so: {out.get('notes')}")
check(saved == ["fed_target_daily"], "a failure is not saved")
for bad_fed, bad_ecb, what in (({"results": []}, "<!DOCTYPE html><html></html>", "an empty body and a web page"),
                               ([], HEAD, "a list and a file with no rows"),
                               (fed(("2026-12-18", 4.14, None, None)), ecb([("2026-12-21", "NaN")]), "a range and a rate left out"),
                               ({"refRates": [None, "x", {}]}, HEAD + "x" * 140000, "a null row and an endless field"),
                               ({"refRates": {"effectiveDate": "2026-12-18"}}, HEAD + "a\rb,c\n", "an object for the list and a stray carriage return")):
    out, _, saved = ask("policy_rates", fed_body=bad_fed, ecb_body=bad_ecb)
    got = {r["code"]: (r["rate"], r["as_of"]) for r in out["results"]}
    check(got["US"] == (3.875, "2026-12-09") and got["XM"] == (2.5, "2026-12-15") and names(out) == ["BIS"] and len(out["notes"]) == 2 and not saved, f"{what}: BIS for both")

# ---- never an older official series over a newer BIS one, and the official ones carry on without BIS's daily file
out, _, _ = ask("policy_rates", fed_body=fed(("2026-12-08", 3.89, 3.75, 4.0)))
us = next(r for r in out["results"] if r["code"] == "US")
check((us["rate"], us["as_of"]) == (3.875, "2026-12-09") and "NY Fed" not in names(out), "BIS is newer: BIS")
out, _, _ = ask("policy_rates", daily=C.CompositeError("BIS down", kind="upstream"))
got = {r["code"]: (r["rate"], r["as_of"], r.get("note")) for r in out["results"]}
check(got["US"][:2] == (4.125, "2026-12-18") and got["GB"] == (4.0, "2026-11", "month-end value") and out["status"] == "partial", f"BIS daily down: {got}")

out, _, _ = ask("policy_rates", monthly=C.CompositeError("BIS down", kind="upstream"))
check(out["status"] == "partial" and {r["code"]: r["rate"] for r in out["results"]} == {"US": 4.125, "XM": 2.5, "GB": 4.0}, "BIS monthly down: the daily rates stay")
try:
    ask("policy_rates", fed_body=DOWN, ecb_body=DOWN, daily=C.CompositeError("BIS down", kind="upstream"), monthly=C.CompositeError("BIS down", kind="upstream"))
    check(False, "nothing answers: an error")
except C.CompositeError as e:
    check(e.kind == "upstream", "nothing answers: the BIS error")

# ---- a saved copy after a failure: a change it names applies from its day; one older than BIS is left out, and that is said
copy = {"pts": [["2026-12-15", 2.5], ["2026-12-21", 2.5], ["2026-12-22", 2.5]], "changes": [["2026-09-16", 2.5], ["2026-12-23", 2.75]]}
out, _, _ = ask("policy_rates", today=dt.date(2026, 12, 26), ecb_body=DOWN, disk=[("ecb_dfr_daily", 5, copy)])
ea = next(r for r in out["results"] if r["code"] == "XM")
check((ea["rate"], ea["as_of"], ea["last_move"], ea["vs_us"]) == (2.75, "2026-12-23", "2026-12-23", -137.5) and "showing the copy saved" in out["stale"], f"saved copy past a change: {ea}")
out, _, _ = ask("policy_rates", ecb_body=DOWN, disk=[("ecb_dfr_daily", 19, {"pts": [["2026-12-02", 2.5]], "changes": []})])
ea = next(r for r in out["results"] if r["code"] == "XM")
check(ea["as_of"] == "2026-12-15" and not out.get("stale") and out["status"] == "fallback" and "ECB" not in names(out), f"old saved copy: BIS, said, not called stale: {out.get('notes')}")

# ---- history: only the banks drawn are asked
out, asked, _ = ask("policy_rate_history", {"central_bank": "US,XM", "start": "2025"})
check_as_of("policy_rate_history", out, "2026-12-21", "history to the ECB's today")
last = {t["name"].split("  ")[0]: (t["x"][-1], t["y"][-1]) for t in out["data"]}
check(last == {"United States": ("2026-12-18", 4.125), "Euro area": ("2026-12-21", 2.5)} and names(out) == ["BIS", "NY Fed", "ECB"], f"history: {last}")
out, asked, _ = ask("policy_rate_history", {"central_bank": "US", "start": "2025"}, ecb_body=DOWN)
check_as_of("policy_rate_history", out, "2026-12-18", "the Fed alone")
check(len(asked) == 1 and names(out) == ["BIS", "NY Fed"] and out["status"] == "ok", "the ECB is neither asked nor mentioned for the Fed")
out, asked, _ = ask("policy_rate_history", {"central_bank": "GB", "start": "2025"})
check_as_of("policy_rate_history", out, "2026-12-14", "the Bank of England from BIS")
check(not asked and names(out) == ["BIS"], "no official feed asked for the Bank of England")
out, _, _ = ask("policy_rate_history", {"central_bank": "XM", "start": "2020"})
check(out["notes"] == ["Euro area: main refinancing rate before 2024-09-18, deposit facility rate since."], "the euro-area line changes instrument in 2024: said")

# ---- the views that show the latest policy rate name the series they used
gy = dict(curves=lambda keys, dates=None, us_source="auto", benchmarks=False: {k: {"2026-12-18": [(2.0, 4.0), (10.0, 4.5)]} for k in ("united_states", "germany", "united_kingdom")},
          rates_by_country=lambda **_: {"results": [], "sources": []})
with patch.multiple(C, **gy):
    out, _, _ = ask("global_yields")
    got = {r["key"]: (r["policy"], r["policy_as_of"]) for r in out["results"]}
    check(got == {"united_states": (4.125, "2026-12-18"), "germany": (2.5, "2026-12-21"), "united_kingdom": (4.0, "2026-12-14")}, f"global yields: {got}")
    check({"BIS", "NY Fed", "ECB"} <= set(names(out)) and not any(k.startswith("_") for r in out["results"] for k in r), "global yields: three policy sources, nothing internal")
    out, _, _ = ask("global_yields", ecb_body=DOWN)
    check("ECB" not in names(out) and out["status"] == "fallback" and "the ECB" in out["notes"][0], f"global yields, ECB down: {out.get('notes')}")
monitor = dict(gy, _eurostat_latest=lambda *_: {}, _oecd_all=lambda *_: {}, _imf_cpi=lambda *_: {})
with patch.multiple(C, **monitor):
    out, _, _ = ask("country_monitor")
    got = {r["key"]: (r.get("policy"), r.get("policy_d")) for r in out["results"]}
    check_as_of("country_monitor", out, "2026-12-21", "the ECB's rate is the newest figure")
    check(got["united_states"] == (4.125, "2026-12-18") and got["germany"] == (2.5, "2026-12-21") and {"BIS", "NY Fed", "ECB"} <= set(names(out)), f"country monitor: {got}")
with patch.multiple(C, **dict(monitor, global_yields=lambda **_: {"results": []})):
    out, _, _ = ask("country_monitor", ecb_body=DOWN, fed_body=DOWN)
    check_as_of("country_monitor", out, "2026-12-15", "both down: the BIS date")
    check(out["status"] == "fallback" and len(out["notes"]) == 2 and "NY Fed" not in names(out), f"country monitor says it itself: {out.get('notes')}")

# ---- policy path: rate and source from one reading, and only the bank shown is asked
P = [("2026-12-23", "2027-01-27"), ("2027-01-27", "2027-03-17")]
prints = [{"start_date": a, "end_date": b, "rate": 4.0, "num_trades": 5, "as_of_date": "2026-12-18", "date": "2026-12-18"} for a, b in P]
with patch.object(C, "api", lambda *_a, **_k: prints), patch.object(pp.ois_calendar, "periods", lambda _c: P), \
        patch.object(pp, "_fixing_with_src", lambda *_: (None, False)), patch.object(pp, "fed_range", lambda: None):
    for ccy, fed_b, ecb_b, want in (("USD", FED, ECB, (4.125, "NY Fed", 1)), ("EUR", FED, ECB, (2.5, "ECB", 1)), ("GBP", DOWN, DOWN, (4.0, "BIS", 0)), ("USD", DOWN, ECB, (3.875, "BIS", 1))):
        out, asked, _ = ask("policy_path_table", {"currency": ccy, "today": MON}, fed_body=fed_b, ecb_body=ecb_b)
        check((out["results"][0]["rate"], names(out)[1], len(asked)) == want, f"policy path {ccy}: {out['results'][0]} {names(out)} {len(asked)}")
        check((out["status"] == "fallback") == (want[:2] == (3.875, "BIS")), f"policy path {ccy}: status {out['status']}")

    # B-S1: fresh USD/EUR policy path skips BIS completely and never leaks BIS stale warnings when BIS is down/stale
    bis_hits = []
    def stale_bis_daily():
        bis_hits.append("daily")
        C._note_stale_ts(time.time() - 3 * 86400)
        return BIS_D
    def stale_bis_monthly():
        bis_hits.append("monthly")
        C._note_stale_ts(time.time() - 3 * 86400)
        return BIS_M
    for ccy in ("USD", "EUR"):
        bis_hits.clear()
        C.reset_runtime_caches()
        with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", lambda url, **_: FED if "newyorkfed" in url else ECB), \
                patch.object(C, "_today", lambda: MON), patch.object(C._contract, "latest_possible", lambda: "2026-12-22"), \
                patch.object(C, "_bis_policy", stale_bis_monthly), patch.object(C, "_bis_policy_daily", stale_bis_daily):
            out = C.dispatch("policy_path_table", {"currency": ccy, "today": MON})
        check(not bis_hits and "stale" not in out and out["status"] == "ok",
              f"B-S1 {ccy}: fresh official feed skips BIS and carries no false stale banner ({bis_hits}, {out.get('stale')})")

    # Even when an official feed is a saved copy (so BIS IS checked for freshness), unused BIS stale warning must not leak
    bis_hits.clear()
    C.reset_runtime_caches()
    fed_copy = {"pts": [["2026-12-10", 4.125], ["2026-12-18", 4.125]], "note": "midpoint of the 4.00\u20134.25% target range"}
    with patch.object(C, "CACHE_DIR", make_tmp_dir()), patch.object(C, "fetch", side_effect=DOWN), \
            patch.object(C, "_today", lambda: MON), patch.object(C._contract, "latest_possible", lambda: "2026-12-22"), \
            patch.object(C, "_bis_policy", stale_bis_monthly), patch.object(C, "_bis_policy_daily", stale_bis_daily):
        (C.CACHE_DIR / "fed_target_daily.json").write_text(json.dumps({"t": time.time() - 3600, "v": fed_copy}), encoding="utf-8")
        out = C.dispatch("policy_path_table", {"currency": "USD", "today": MON})
    check(bis_hits and "NY Fed" in names(out) and "BIS" not in names(out) and "3 days old" not in str(out.get("stale") or ""),
          f"B-S1 saved NY Fed beats older stale BIS without leaking BIS stale note ({out.get('stale')})")

    # Complete BIS outage without cache: GBP must surface status="partial" with BIS note, while USD/EUR stay status="ok"
    bis_err = C.CompositeError("BIS down", kind="upstream")
    gbp_out, _, _ = ask("policy_path_table", {"currency": "GBP", "today": MON}, fed_body=FED, ecb_body=ECB, daily=bis_err, monthly=bis_err)
    check(gbp_out["status"] == "partial" and any("BIS policy rate (Bank of England)" in n for n in gbp_out.get("notes") or []),
          f"S1 GBP reports partial with missing BIS note on complete BIS outage ({gbp_out.get('status')}, {gbp_out.get('notes')})")
    for ccy in ("USD", "EUR"):
        ok_out, _, _ = ask("policy_path_table", {"currency": ccy, "today": MON}, fed_body=FED, ecb_body=ECB, daily=bis_err, monthly=bis_err)
        check(ok_out["status"] == "ok" and "stale" not in ok_out,
              f"S1 {ccy} remains ok during complete BIS outage ({ok_out.get('status')}, {ok_out.get('notes')})")

done("test_policy_overlay")
