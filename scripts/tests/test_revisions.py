"""EPS consensus revisions (terminal/composite/equity/revisions.py), offline: Yahoo's published points, saved visit by visit."""

import datetime as dt
import json
import os
import time
from unittest.mock import patch

from _common import check, done, make_tmp_dir

import composite as c
import local_paths
from composite.equity import revisions as R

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
    real = type(file).read_text
    with patch.object(type(file), "read_text", autospec=True, side_effect=lambda p, *a, **k: (_ for _ in ()).throw(PermissionError()) if p == file else real(p, *a, **k)):
        check(GAAP in visit(raw(FY27)), "today is still answered")
    check(file.read_text(encoding="utf-8") == whole, "a file in use is left alone")
    file.write_text(whole.replace('"version": 1', '"version": 2'), encoding="utf-8")
    visit(raw(FY27))
    check('"version": 2' in file.read_text(encoding="utf-8"), "a newer version's file too")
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
done("test_revisions")
