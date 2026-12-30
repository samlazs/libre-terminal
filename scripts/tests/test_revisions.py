"""EPS consensus revisions (terminal/composite/equity/revisions.py), offline: Yahoo's published points, saved visit by visit."""

import datetime as dt
import json
import os
import time
from unittest.mock import patch

from _common import check, check_as_of, covered, done, make_tmp_dir, refused

import composite as c
import local_paths
import valuation
import xwidgets
from composite.equity import revisions as R
from dashboards import layouts

DAY = dt.date(2026, 12, 22)


def row(period, end, gaap=None, nongaap=None, ccy="USD", dflt="gaap", lrq="2026-09-30"):
    """One of Yahoo's estimate rows. gaap, nongaap: (mean, low, high, analysts, current, 7, 30, 60 and 90 days ago)."""
    out = {"period": period, "currency": ccy, "end_date": end, "default_methodology": dflt, "last_reported_quarter": lrq}
    names = ("mean", "low", "high", "n", "trend_current", "trend_7d", "trend_30d", "trend_60d", "trend_90d")
    for b, v in (("gaap", gaap), ("nongaap", nongaap)):
        if v:
            out.update({f"{b}_{k}": x for k, x in zip(names, v)})
            if b == dflt:
                out.update(mean=v[0], methodology=b)
    return out


# Apple, fiscal year to September 2027, on 22 December 2026, as Yahoo gave it
FY27 = row("0y", "2027-09-30", (9.43394, 8.16, 10.28, 40, 9.43394, 9.43644, 9.42944, 9.55, 9.60132), (9.41415, 8.2, 10.2, 38, 9.41415, 9.41678, 9.41941, 9.53, 9.5886))
GAAP, NON = "FY|2027-09-30|gaap|USD", "FY|2027-09-30|nongaap|USD"


def visit(raw, day=DAY, sym="AAPL"):
    with patch.object(c, "_today", lambda: day):
        return R.remember(sym, raw)


def raw(*rows, hist=()):
    return {"eps": list(rows), "hist": list(hist), "trend": [], "rev": [], "revs": []}


tmp = make_tmp_dir()
with patch.object(c, "CACHE_DIR", tmp):
    out = visit(raw(FY27))
    told = "2026-12-22"
    check(out[GAAP] == [["2026-09-23", 9.60132, None, None, None, told], ["2026-10-23", 9.55, None, None, None, told], ["2026-11-22", 9.42944, None, None, None, told],
                        ["2026-12-15", 9.43644, None, None, None, told], ["2026-12-22", 9.43394, 8.16, 10.28, 40]], f"Yahoo's 90, 60, 30 and 7 days ago, then today ({out[GAAP]})")
    check(out[NON][-1] == ["2026-12-22", 9.41415, 8.2, 10.2, 38] and len(out) == 2, "each basis its own series")
    file = next(tmp.glob("consrev_*.json"))
    check(json.loads(file.read_text(encoding="utf-8"))["series"] == out and file.name.startswith("consrev_AAPL_"), "saved")
    before = file.read_bytes()
    visit(raw(FY27))
    check(file.read_bytes() == before, "the same day twice changes nothing")
    # two days on, a cut: Yahoo's own points now fall within 3 days of what is saved
    out = visit(raw(row("0y", "2027-09-30", (9.30, 8.0, 10.1, 41, 9.30, 9.43, 9.42, 9.5, 9.6))), dt.date(2026, 12, 24))
    check([p[0] for p in out[GAAP]][-2:] == ["2026-12-22", "2026-12-24"] and len(out[GAAP]) == 6 and len(out[NON]) == 5, "one more day; a basis Yahoo leaves out keeps its history")
    # six weeks away: Yahoo's 7- and 30-day points fill the hole; its older ones too, where nothing was saved within 3 days
    out = visit(raw(row("0y", "2027-09-30", (9.1, 8.0, 9.9, 41, 9.1, 9.15, 9.2, 9.44, 9.45))), dt.date(2027, 2, 4))
    check([p[0] for p in out[GAAP]] == ["2026-09-23", "2026-10-23", "2026-11-06", "2026-11-22", "2026-12-06", "2026-12-15", "2026-12-22", "2026-12-24", "2027-01-05", "2027-01-28", "2027-02-04"], f"a hole filled ({[p[0] for p in out[GAAP]]})")
    # a flat run keeps its first and last day
    for d in (5, 6, 7, 8):
        out = visit(raw(row("0y", "2027-09-30", (9.1, 8.0, 9.9, 41))), dt.date(2027, 2, d))
    check([p[0] for p in out[GAAP]][-3:] == ["2027-01-28", "2027-02-04", "2027-02-08"], "the same figure five days running: two points")

    check(visit(raw(row("0q", "2026-09-30", (2.0, 1, 3, 9, 2.0, 2.0, 2.0, 2.0, 2.0)), hist=[{"date": "2026-10-30", "eps_actual": 2.02}]), sym="DONE") == {}, "a quarter already reported is not a forecast")
    odd = visit(raw(row("+1q", "2027-03-31", (2.31, 2.0, 2.6, 9, 0.58, 0.57, 0.56, 0.55, 0.5))), sym="TTWO")["Q|2027-03-31|gaap|USD"]
    check(odd == [["2026-12-22", 2.31, 2.0, 2.6, 9]], "a trend that is another series than the consensus says nothing of its past")
    check(visit(raw(row("0y", None, (1, 1, 1, 1)), row("+1y", "2028-09-30", (1, 1, 1, 1), ccy=None), {"period": "0y", "mean": 3.0, "end_date": "2027-09-30", "currency": "USD"}), sym="X") == {}, "no period end, no currency or no basis: not saved")
    sap = visit(raw(row("0y", "2026-12-31", None, (7.16914, 6.75, 7.98318, 24, 7.16914, 7.16644, 7.16315, 7.13783, 7.13426), ccy="EUR", dflt="nongaap")), sym="SAP.DE")
    check(sap["FY|2026-12-31|nongaap|EUR"][0][1] == 7.13426 and len(sap["FY|2026-12-31|nongaap|EUR"]) == 5, "SAP in euros")

    # the file is never overwritten when it cannot be read, or is a newer version's
    whole = file.read_text(encoding="utf-8")
    real = type(file).read_bytes
    with patch.object(type(file), "read_bytes", autospec=True, side_effect=lambda p, *a, **k: (_ for _ in ()).throw(PermissionError()) if p == file else real(p, *a, **k)):
        check(GAAP in visit(raw(FY27)), "today is still answered")
    check(file.read_text(encoding="utf-8") == whole, "a file in use is left alone")
    file.write_text(whole.replace('"version": 1', '"version": 2'), encoding="utf-8")
    visit(raw(FY27))
    check('"version": 2' in file.read_text(encoding="utf-8"), "a newer version's file too")
    file.write_bytes(b"\xff\xfe{")
    check(GAAP in visit(raw(FY27)) and json.loads(file.read_text(encoding="utf-8"))["version"] == 1, "a file that is no text is replaced")
    file.write_text('{"version": 1, "symbol": "AAPL", "series": {"' + GAAP + '": [["2026-01-05", "9", null, null, null], ["2026-13-01", 9.0, null, null, null], ["2026-02-02", 9.0, null, null, null], 7]}}', encoding="utf-8")
    check([p[0] for p in visit(raw(FY27))[GAAP]][0] == "2026-02-02", "a damaged snapshot is dropped alone")
    many = {f"FY|{y}-09-30|gaap|USD": [["2020-01-01", 1.0, None, None, None]] for y in range(1990, 2025)}
    file.write_text(json.dumps({"version": 1, "symbol": "AAPL", "series": many}), encoding="utf-8")
    visit(raw(FY27))
    kept = json.loads(file.read_text(encoding="utf-8"))["series"]
    check(len(kept) == R.MAX_SERIES and GAAP in kept and "FY|2003-09-30|gaap|USD" in kept and "FY|2002-09-30|gaap|USD" not in kept, "the oldest periods go first")
long = [[(dt.date(2020, 1, 1) + dt.timedelta(days=2 * i)).isoformat(), float(i), None, None, None] for i in range(900)]
check(len(R.merged(long, [["2026-12-22", 1.0, None, None, None]])) == R.MAX_POINTS, "bounded")

# ================================================================ the cache cleaning
check(local_paths.prune_local.__defaults__[-1] == 250.0, "local/cache may take 250 MB")
root = make_tmp_dir()
(root / "cache").mkdir()
names = {"consrev_AAPL_x.json": 90, "h1d_old.json": 2, "h1d_new.json": 0}
for name, age in names.items():
    (root / "cache" / name).write_bytes(b"x" * 700)
    os.utime(root / "cache" / name, (time.time() - age * 86400 - 5,) * 2)
with patch.multiple(local_paths, CACHE_DIR=root / "cache", LOGS_DIR=root / "l", STATE_DIR=root / "s", RUN_DIR=root / "r", LOCAL=root):
    check(local_paths.prune_local(max_cache_mb=1500 / 1024 / 1024) == 1 and sorted(p.name for p in (root / "cache").iterdir()) == ["consrev_AAPL_x.json", "h1d_new.json"],
          "the consensus history outlives both the 30 days and the size limit")

# ================================================================ a split breaks the line
def pt(day, mean, told=None):
    return [day, mean, None, None, None, told] if told else [day, mean, mean - 1, mean + 1, 9]


line = [pt("2024-03-20", 24.0, "2024-05-30"), pt("2024-05-30", 27.0), pt("2024-06-10", 27.1), pt("2024-06-14", 2.71), pt("2024-06-15", 2.72), pt("2024-06-20", 2.75)]
runs, left = R.across_splits(line, [("2024-06-10", 10.0)])
check([[p[0] for p in r] for r in runs] == [["2024-03-20", "2024-05-30"], ["2024-06-15", "2024-06-20"]] and left == ["2024-06-10", "2024-06-14"], f"10-for-1 on 10 June: two runs, five days left out ({runs}, {left})")
runs, left = R.across_splits([pt("2024-04-01", 2.4, "2024-06-30"), pt("2024-06-23", 2.7, "2024-06-30"), pt("2024-06-30", 2.8)], [("2024-06-10", 10.0)])
check([p[0] for r in runs for p in r] == ["2024-06-23", "2024-06-30"] and left == ["2024-04-01"], "a point from before the split told after it: either basis, so left out")
check(R.across_splits(line, []) == ([line], []) and R._times(10.0) == "10-for-1" and R._times(0.1) == "1-for-10" and R._times(1.5) == "1.5-for-1", "no split, one run")
run = [pt("2026-09-23", 9.60132), pt("2026-11-22", 9.42944), pt("2026-12-22", 9.43394)]
check(R._moved(run, 30) == 0.0045 and R._moved(run, 90) == -0.16738 and R._moved(run, 60) is None and R._moved(run[-1:], 30) is None, "30 and 90 days by hand; no point near 60 days: blank")


# ================================================================ the card
def ask(sym, answer, day=DAY, splits=(), **kw):
    c.reset_runtime_caches()
    kw.setdefault("period", "0y")
    with patch.object(c, "_today", lambda: day), patch.object(c._contract, "latest_possible", lambda: (day + dt.timedelta(days=1)).isoformat()), patch.object(c, "_est_raw", lambda s: answer), \
            patch.object(valuation, "_splits", side_effect=splits if isinstance(splits, Exception) else None, return_value=list(splits) if not isinstance(splits, Exception) else None):
        return c.dispatch("consensus_revisions", {"symbol": sym, **kw})


SAP = row("0y", "2026-12-31", None, (7.16914, 6.75, 7.98318, 24, 7.16914, 7.16644, 7.16315, 7.13783, 7.13426), ccy="EUR", dflt="nongaap")
with patch.object(c, "CACHE_DIR", make_tmp_dir()):
    out = ask("AAPL", raw(FY27))
    check_as_of("consensus_revisions", out, "2026-12-22", "AAPL, asked today")
    covered("consensus_revisions", "us", out)
    mean = out["data"][-1]
    check(mean["x"] == ["2026-09-23", "2026-10-23", "2026-11-22", "2026-12-15", "2026-12-22"] and mean["y"] == [9.60132, 9.55, 9.42944, 9.43644, 9.43394], f"Yahoo's 90-day points as they are ({mean['y']})")
    check(mean["marker"]["symbol"] == ["circle-open"] * 4 + ["circle"] and len(out["data"]) == 1, "told later: open; no band from one day")
    s = out["summary"]
    check((s["period"], s["basis"], s["low"], s["high"], s["analysts"], s["chg_30d"], s["chg_90d"], s["days_seen"]) == ("FY Sep 2027", "GAAP", 8.16, 10.28, 40, 0.0045, -0.16738, 1), f"summary ({s})")
    check(out["controls"] == {"basis": "gaap", "period": "0y"} and out["currency"] == "USD" and [x["name"] for x in out["sources"]] == ["Yahoo Finance"], "one source, basis and currency named")
    check(ask("AAPL", raw(FY27), basis="nongaap")["data"][-1]["y"][-1] == 9.41415, "the other basis is another line")
    out = ask("AAPL", raw(row("0y", "2027-09-30", (9.30, 8.0, 10.1, 41, 9.30, 9.43, 9.42, 9.5, 9.6))), dt.date(2026, 12, 24))
    check(len(out["data"]) == 3 and out["data"][1]["x"] == ["2026-12-22", "2026-12-24"] and out["data"][1]["y"] == [10.28, 10.1] and out["data"][0]["y"] == [8.16, 8.0], "two days asked: the range as a band, over those days only")
    # 4-for-1 on 4 January 2027
    out = ask("AAPL", raw(row("0y", "2027-09-30", (9.40, 8.0, 10.1, 41))), dt.date(2027, 1, 6), splits=[("2027-01-04", 4.0)])
    check(out["summary"]["last_day"] == "2026-12-24" and out["data"][-1]["name"] == "Mean  9.30 USD on 2026-12-24", f"two days after a split the last sure figure carries its day ({out['data'][-1]['name']})")
    cut = raw(row("0y", "2027-09-30", (2.33, 2.0, 2.5, 41, 2.33, 2.32, 2.31, 2.36, 2.37)))
    out = ask("AAPL", cut, dt.date(2027, 1, 20), splits=[("2020-08-31", 4.0), ("2027-01-04", 4.0), ("2027-06-01", 2.0)])
    mean = out["data"][-1]
    hole = mean["y"].index(None)
    check(mean["y"][hole - 1] == 9.30 and mean["y"][hole + 1:] == [2.32, 2.33] and mean["connectgaps"] is False, f"the line stops at the split and starts again on the new shares ({mean['x']}, {mean['y']})")
    check(len(out["layout"]["shapes"]) == 1 and any("4-for-1 split on 2027-01-04" in n for n in out["notes"]) and out["summary"]["chg_30d"] is None, "one split inside the line: named, and no change measured across it")
    band = [t for t in out["data"][:-1]]
    check(len(band) == 2 and band[0]["x"] == ["2026-12-22", "2026-12-24"] and band[1]["fill"] == "tonexty", "one day asked since the split: no band there, and none across it")
    stuck = raw(row("0y", "2027-09-30", (9.30, 8.0, 10.1, 41)))
    try:
        ask("NEW", stuck, dt.date(2027, 1, 5), splits=[("2027-01-04", 4.0)])
        check(False, "refused")
    except c.CompositeError as e:
        check(e.kind == "not_covered" and "2027-01-04" in str(e), "the day after a split, with nothing older: said, not drawn")
    out = ask("AAPL", raw(FY27), splits=c.CompositeError("down", kind="upstream"))
    check(out["status"] == "partial" and "could not be checked" in " ".join(out["notes"]), "splits did not answer: partial, and said")
    out = ask("SAP.DE", raw(SAP), dt.date(2026, 12, 19))
    check_as_of("consensus_revisions", out, "2026-12-19", "SAP, asked on the 19th")
    covered("consensus_revisions", "eur", out)
    check(out["currency"] == "EUR" and out["summary"]["basis"] == "Non-GAAP" and out["data"][-1]["y"][0] == 7.13426 and "EUR" in out["layout"]["yaxis"]["title"]["text"], "SAP in euros")
    out = ask("GAAPONLY", raw(row("0y", "2027-09-30", (2.0, 1, 3, 9))), basis="nongaap")
    check("showing GAAP" in out["notes"][0] and out["controls"]["basis"] == "gaap", "a basis Yahoo lacks: the other one, said")
    over = raw(row("0q", "2026-09-30", (2.0, 1, 3, 9)), row("0y", "2026-09-30", (8.0, 7, 9, 9)), hist=[{"date": "2026-10-30", "eps_actual": 2.02}])
    told = [(over, {}, "not_covered", "already reported"), (raw(row("0q", "2026-09-30", (2.0, 1, 3, 9)), hist=[{"date": "2026-10-30", "eps_actual": 2.02}]), {"period": "0q"}, "not_covered", "already reported on 2026-10-30"),
            (raw(FY27), {"period": "+1y"}, "not_covered", "no EPS consensus"), (raw(row("0y", "2027-09-30", (9, 8, 10, 4), ccy=None)), {}, "not_covered", "currency"),
            ({**raw(), "_failed": ["eps"]}, {}, "upstream", "did not answer")]
    for answer, kw, kind, words in told:
        try:
            ask("ODD", answer, **kw)
            check(False, f"refused: {words}")
        except c.CompositeError as e:
            check(c.kind_of(e) == kind and words in str(e), f"{words} ({c.kind_of(e)}: {e})")
    refused("consensus_revisions", {"symbol": "AAPL", "period": "5y"}, "input")
    check(ask("AAPL", raw(row("+1y", "2028-09-30", (10.1, 9, 11, 30))), period=" 1y")["summary"]["period"] == "FY Sep 2028", "a plus sign lost in the address")

cards = xwidgets.widgets()
check(cards["x_consensus_revisions"]["endpoint"] == "/x/consensus_revisions", "the card")
tab = next(t for d in layouts.DASHBOARDS if d["id"] == "eq-company" for t in d["tabs"] if t["name"] == "Estimates")
held = [[card["ep"] for card in r] for r in tab["rows"] if any(card.get("ep") == "x:consensus_revisions" for card in r)]
check(held == [["equity/estimates/price_target", "x:consensus_revisions"]], f"once on Company > Estimates, beside the analyst actions ({held})")
done("test_revisions")
