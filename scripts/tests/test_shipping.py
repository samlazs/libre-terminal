"""PortWatch chokepoint monitor, composite/geo/shipping.py: one window per row, matched days a year earlier, counted samples.

Expected figures are worked out by hand from the fixture series."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, done

import composite as C
import xwidgets
from composite.core import contract as K

END = dt.date(2026, 12, 13)
YEAR = dt.timedelta(days=365)


def days(first, last, v, skip=()):
    """[[date, v]] for every day from first to last except those in skip."""
    n = (last - first).days + 1
    return [[d.isoformat(), v] for d in (first + dt.timedelta(days=i) for i in range(n)) if d not in skip]


def window(end, v, n=30, skip=()):
    return days(end - dt.timedelta(days=n - 1), end, v, skip)


def ask(series):
    C._cache.clear()
    with patch.object(C, "_chokepoints", return_value=series):
        out = C.dispatch("chokepoint_monitor", {})
    return out, {r["chokepoint"]: r for r in out["results"]}


BASE = days(dt.date(2023, 1, 1), dt.date(2023, 10, 31), 50.0)
FULL = BASE + window(END - YEAR, 40.0) + window(END, 30.0)

# ---- whole windows: nothing to flag
out, by = ask({"Suez Canal:vessels_total": FULL, "Panama Canal:vessels_total": BASE + window(END - YEAR, 20.0) + window(END, 25.0)})
check_as_of("chokepoint_monitor", out, "2026-12-13", "whole windows")
suez, panama = by["Suez Canal"], by["Panama Canal"]
check(suez["total"] == 30.0 and abs(suez["total_1y"] + 0.25) < 1e-9 and abs(suez["total_pre"] + 0.40) < 1e-9, "30 against 40 and 50")
check(panama["total"] == 25.0 and abs(panama["total_1y"] - 0.25) < 1e-9 and abs(panama["total_pre"] + 0.50) < 1e-9, "25 against 20 and 50")
check(suez["days"] == suez["days_1y"] == 30 and suez["note"] is None and "warning" not in out, "30 of 30 days, no flag")

# ---- the window ends on the row's newest day for every series: a series that stopped is not averaged over older days
stopped = BASE + window(END - YEAR, 10.0, 60) + window(END - dt.timedelta(days=12), 12.0, 40)          # last day 1 December
out, by = ask({"Suez Canal:vessels_total": FULL, "Suez Canal:vessels_tanker": stopped,
               "Suez Canal:vessels_container": BASE + window(END - dt.timedelta(days=45), 9.0)})
r = by["Suez Canal"]
check(r["tanker"] == 12.0 and r["tanker_1y"] is None and r["tanker_pre"] is None, "18 days are shown; no change from them")
check("Tankers: 18 of 30 days, 18 with the same day a year earlier (thin)." in r["note"], f"18 days: 14 Nov to 1 Dec ({r['note']})")
check(r["container"] is None and r["container_1y"] is None and "Container ships: 0 of 30 days" in r["note"], "a series 45 days old has no latest average")
check("Suez Canal" in out["warning"] and r["total_1y"] == suez["total_1y"], "the thin figures are flagged on the card, the whole ones stay")

# ---- a year earlier compares the same days only: ten busy days missing now must not count in the base
busy = [END - dt.timedelta(days=i) for i in range(10)]
prior = [[d, 100.0 if dt.date.fromisoformat(d) + YEAR in busy else 40.0] for d, _ in window(END - YEAR, 0.0)]
now = window(END - dt.timedelta(days=10), 30.0, 20)
out, by = ask({"Suez Canal:vessels_total": BASE + prior + now, "Suez Canal:vessels_dry_bulk": BASE + window(END - YEAR, 5.0) + window(END, 5.0)})
r = by["Suez Canal"]
check(r["days"] == 20 and r["days_1y"] == 20 and abs(r["total_1y"] + 0.25) < 1e-9, f"30 against 40 on 20 shared days, not against the 60 of the whole month ({r['total_1y']})")
check("(thin)" not in r["note"] and "All ships: 20 of 30 days, 20 with the same day a year earlier." in r["note"] and "warning" not in out, "20 days are counted, not thin")
hole = {END - YEAR - dt.timedelta(days=i) for i in range(11)}
out, by = ask({"Panama Canal:vessels_total": BASE + window(END - YEAR, 40.0, skip=hole) + window(END, 30.0)})
r = by["Panama Canal"]
check(r["days"] == 30 and r["days_1y"] == 19 and r["total"] == 30.0 and r["total_1y"] is None and abs(r["total_pre"] + 0.40) < 1e-9, "19 shared days: no year-on-year, the rest stays")

# ---- the 2023 baseline must be whole; a zero base gives no change
half = days(dt.date(2023, 6, 1), dt.date(2023, 10, 31), 50.0)
out, by = ask({"Suez Canal:vessels_total": half + FULL[len(BASE):], "Panama Canal:vessels_total": BASE + window(END - YEAR, 0.0) + window(END, 3.0)})
check(by["Suez Canal"]["total_pre"] is None and "153 of 304 days in Jan-Oct 2023" in by["Suez Canal"]["note"], "June to October is not the January to October average")
p = by["Panama Canal"]
check(p["total_1y"] is None and p["days_1y"] == 30 and p["note"] == "All ships: none a year earlier, no change to give.", f"no change against zero ships ({p['note']})")
for n, kept in ((274, True), (273, False)):                  # 90% of 304 days is 273.6
    out, by = ask({"Suez Canal:vessels_total": BASE[:n] + FULL[len(BASE):]})
    r = by["Suez Canal"]
    check((r["total_pre"] is not None) is kept and f"{n} of 304 days in Jan-Oct 2023" in r["note"] and ("not compared" in r["note"]) is not kept, f"{n} baseline days")
out, by = ask({"Suez Canal:vessels_total": [[d, 0.0] for d, _ in BASE] + FULL[len(BASE):]})
check(by["Suez Canal"]["total_pre"] is None and "none in Jan-Oct 2023" in by["Suez Canal"]["note"], "a zero 2023 base says so")
out, by = ask({"Suez Canal:vessels_total": [[d, 0.0] for d, _ in BASE[:290]] + FULL[len(BASE):]})
check("290 of 304 days in Jan-Oct 2023. All ships: none in Jan-Oct 2023" in by["Suez Canal"]["note"], "a zero base with days missing says both")
out, by = ask({"Suez Canal:vessels_total": [[d, 0.0] for d, _ in BASE[:273]] + FULL[len(BASE):]})
check(by["Suez Canal"]["note"] == "All ships: 273 of 304 days in Jan-Oct 2023, not compared.", "too few days: the base itself is not described")

# ---- a chokepoint whose data stopped is said to be old, not shown as the latest
out, by = ask({"Suez Canal:vessels_total": BASE + window(dt.date(2026, 6, 1), 60.0), "Panama Canal:vessels_total": FULL})
check("No data after 2026-06-01" in by["Suez Canal"]["note"] and "No recent data: Suez Canal" in out["warning"] and by["Panama Canal"]["note"] is None, "a stopped series is flagged")
for late, flagged in ((7, False), (8, True)):
    out, by = ask({"Suez Canal:vessels_total": BASE + window(END - YEAR, 40.0, 60) + window(END - dt.timedelta(days=late), 30.0), "Panama Canal:vessels_total": FULL})
    check(("warning" in out) is flagged and (by["Suez Canal"]["note"] is not None) is flagged, f"{late} days behind the newest")

# ---- tanker cargo: the row's window, its own last day said
out, by = ask({"Suez Canal:vessels_total": FULL, "Suez Canal:capacity_tanker": window(END - dt.timedelta(days=15), 100000.0, 40)})
r = by["Suez Canal"]
check(r["tanker_tonnes"] == 100000.0 and r["tonnes_as_of"] == "2026-11-28" and "Tanker tonnes: 15 of 30 days (thin)." in r["note"], "cargo to 28 November: 15 days")
out, by = ask({"Malacca Strait:vessels_total": window(dt.date(2026, 11, 2), 200.0), "Suez Canal:vessels_total": window(dt.date(2026, 10, 30), 60.0)})
check_as_of("chokepoint_monitor", out, "2026-11-02", "the newest row")
check(by["Suez Canal"]["as_of"] == "2026-10-30" and by["Suez Canal"]["days"] == 30, "each row keeps its own window")

cols = {c["field"]: c for c in xwidgets.widgets()["x_chokepoints"]["data"]["table"]["columnsDefs"]}
check(cols["days"]["unit"] == cols["days_1y"]["unit"] == "count" and cols["note"]["showIfAny"] and all(K.column_unit("chokepoint_monitor", f) for f in ("days", "days_1y")),
      "sample counts are columns with a unit; the note shows only when a row has one")
done("test_shipping")
