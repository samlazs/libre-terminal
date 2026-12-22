"""IMF PortWatch chokepoint shipping volume fetcher and monitor view."""

from __future__ import annotations

import datetime as dt

import composite as C

# vessels_*: ships per day; capacity_tanker: estimated tanker cargo in metric tons per day (openbb_imf model, audit C10), separate from vessel counts
PORTWATCH_FIELDS = ("vessels_total", "vessels_tanker", "vessels_container", "vessels_dry_bulk", "capacity_tanker")


def _chokepoints():
    """{"<chokepoint>:<field>": [[date, ships per day]]} since 2023 from IMF PortWatch, kept 12 hours."""
    def run():
        rows = C.api(C.V5, "economy/shipping/chokepoint_volume", provider="imf", start_date="2023-01-01")
        out = {}
        for r in rows or []:
            name, d = r.get("chokepoint"), str(r.get("date"))[:10]
            for f in PORTWATCH_FIELDS:
                v = C.num(r.get(f))
                if name and v is not None:
                    out.setdefault(f"{name}:{f}", []).append([d, v])
        for k in out:
            out[k].sort()
        if not out:
            raise C.CompositeError("IMF PortWatch returned no chokepoint data.")
        return out
    return C.cached_disk("chokepoints", 12 * 3600, run)


# ---------------------------------------------------------------- monitors
CHOKEPOINT_ORDER = ["Strait of Hormuz", "Bab el-Mandeb Strait", "Suez Canal", "Cape of Good Hope", "Bosporus Strait", "Panama Canal", "Malacca Strait", "Taiwan Strait",
                    "Gibraltar Strait", "Dover Strait", "Oresund Strait", "Korea Strait"]


WINDOW = 30                 # days in each average
THIN = 20                   # observed days below which an average is flagged and its year-on-year change left blank
BASELINE = ("2023-01-01", "2023-10-31")
BASELINE_DAYS = 304
MIN_BASELINE = 0.9          # share of the baseline's days that must be there
STOPPED = 7                 # days a row may end before the newest one (a weekly release) before that is said
SHIPS = (("vessels_total", "total", "All ships"), ("vessels_tanker", "tanker", "Tankers"),
         ("vessels_container", "container", "Container ships"), ("vessels_dry_bulk", "dry_bulk", "Dry bulk"))


def _mean(vals):
    return sum(vals) / len(vals)


def _window(pts, end):
    """{date: value} of one series over the WINDOW days to `end`, the row's own last day (never the series' own)."""
    start = (end - dt.timedelta(days=WINDOW)).isoformat()
    return {d: v for d, v in pts if start < d <= end.isoformat()}


def _year_change(pts, now):
    """(change, days compared): the days of the window that also exist 365 days earlier, against those same days."""
    had = dict(pts)
    pairs = [(v, had[y]) for d, v in now.items() if (y := (dt.date.fromisoformat(d) - dt.timedelta(days=365)).isoformat()) in had]
    base = sum(b for _, b in pairs)
    return (sum(a for a, _ in pairs) / base - 1 if base else None), len(pairs)


def chokepoint_monitor(**_):
    """Ships per day through each chokepoint: last 30 days vs a year earlier and vs before the Red Sea attacks (Jan-Oct 2023).

    Every figure of a row covers the same 30 days, to the newest day any of its series has; a year earlier compares only
    days both windows hold. The days behind each average are counted, and fewer than THIN are said."""
    c = C._chokepoints()
    names = sorted({k.split(":")[0] for k in c}, key=lambda n: (CHOKEPOINT_ORDER.index(n) if n in CHOKEPOINT_ORDER else 99, n))
    newest = max((pts[-1][0] for pts in c.values() if pts), default=None)
    rows, thin, stopped = [], [], []
    for n in names:
        series = {f: pts for f in PORTWATCH_FIELDS if (pts := c.get(f"{n}:{f}"))}
        if not series:
            continue
        end = dt.date.fromisoformat(max(pts[-1][0] for pts in series.values()))
        row = {"chokepoint": n, "as_of": end.isoformat()}
        said = []
        if (dt.date.fromisoformat(newest) - end).days > STOPPED:
            stopped.append(n)
            said.append(f"No data after {end.isoformat()}: these are the {WINDOW} days to then, not the latest.")
        for f, lab, what in SHIPS:
            pts = series.get(f)
            if not pts:
                continue
            now = _window(pts, end)
            change, matched = _year_change(pts, now)
            row[lab] = round(_mean(now.values()), 1) if now else None
            row[lab + "_1y"] = change if matched >= THIN else None
            if lab == "total":
                row["days"], row["days_1y"] = len(now), matched
            if lab in ("total", "tanker"):
                pre = [v for d, v in pts if BASELINE[0] <= d <= BASELINE[1]]
                whole = len(pre) >= MIN_BASELINE * BASELINE_DAYS
                row[lab + "_pre"] = _mean(now.values()) / _mean(pre) - 1 if whole and sum(pre) and len(now) >= THIN else None
                if len(pre) < BASELINE_DAYS:
                    said.append(f"{what}: {len(pre)} of {BASELINE_DAYS} days in Jan-Oct 2023" + ("." if whole else ", not compared."))
                if whole and not sum(pre):
                    said.append(f"{what}: none in Jan-Oct 2023, no change to give.")
            if change is None and matched >= THIN:
                said.append(f"{what}: none a year earlier, no change to give.")
            if len(now) < WINDOW or matched < WINDOW:
                said.append(f"{what}: {len(now)} of {WINDOW} days, {matched} with the same day a year earlier"
                            + (" (thin)." if min(len(now), matched) < THIN else "."))
            if min(len(now), matched) < THIN:
                thin.append(n)
        if tonnes := series.get("capacity_tanker"):
            now = _window(tonnes, end)
            row["tanker_tonnes"] = round(_mean(now.values()), 1) if now else None
            row["tonnes_as_of"] = tonnes[-1][0]
            if len(now) < WINDOW:
                said.append(f"Tanker tonnes: {len(now)} of {WINDOW} days" + (" (thin)." if len(now) < THIN else "."))
            if len(now) < THIN:
                thin.append(n)
        row["note"] = " ".join(said) or None
        rows.append(row)
    out = {"results": rows, "notes": [f"Every average in a row covers the {WINDOW} days to its As of date. A year earlier: only days "
                                      f"that have an observation 365 days before. Fewer than {THIN} days is thin: the change is left blank."]}
    warn = [f"Fewer than {THIN} observed days behind a figure: {', '.join(dict.fromkeys(thin))}"] if thin else []
    if stopped:
        warn.append(f"No recent data: {', '.join(stopped)}")
    if warn:
        out["warning"] = "; ".join(warn) + " (see Note)"
    return out
