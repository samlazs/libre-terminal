"""/x/dealer_securitized: primary dealers' weekly net positions in securitized products (NY Fed Primary Dealer Statistics,
keyless JSON API; millions of dollars, positions as of Wednesday close), shown in USD bn.

Net position = long minus short, so a short in TBAs (dealers hedging specified pools) is below zero. The TBA / specified-pool
split starts with the January 2022 reporting form; the NY Fed marks reporting-form changes as series breaks."""

from __future__ import annotations

import datetime as dt

import composite as C

PD_URL = "https://markets.newyorkfed.org/api/pd/get/{key}.json"
PD_PAGE = "https://www.newyorkfed.org/markets/counterparties/primary-dealers-statistics"
RANGES = {"1Y": 12, "3Y": 36, "5Y": 60, "10Y": 120}
# group -> (label, [(series label, NY Fed key)]); the first series of a group drawn as the total when it is one
GROUPS = {
    "abs": ("Asset-backed securities", [("Total ABS", "PDPOSABS-TOT"), ("Auto loans", "PDPOSABS-ALB"), ("Credit cards", "PDPOSABS-CCB"),
                                        ("Student loans", "PDPOSABS-SLB"), ("Other ABS", "PDPOSABS-OAB")]),
    "non_agency": ("Non-agency MBS", [("Non-agency residential MBS", "PDPOSMBSNA-R"), ("Non-agency CMBS", "PDPOSMBSNA-O")]),
    "agency_mbs": ("Agency MBS", [("Total agency MBS", "PDPOSMBS-TOT"), ("TBAs", "PDPOSMBSFGS-TBA"), ("Specified pools", "PDPOSMBSFGS-ST"),
                                  ("Agency CMBS", "PDPOSMBSFGS-C"), ("Other agency residential (CMOs)", "PDPOSMBSFGS-OR")]),
}
GROUP_OPTIONS = [{"label": v[0], "value": k} for k, v in GROUPS.items()]
SERIES_BREAKS = ("2015-01-01", "2022-01-05", "2024-07-03")      # NY Fed reporting-form changes (its seriesbreaks list)
SRC = C.src("NY Fed", "Primary Dealer Statistics: weekly net positions (long minus short) in ABS, non-agency and agency MBS, "
            "millions of dollars", PD_PAGE)


def parse_pd(j, key):
    """NY Fed PD answer -> [(as-of date, USD bn)] oldest first; values come in millions of dollars."""
    pts = {}
    for r in ((j or {}).get("pd") or {}).get("timeseries") or []:
        if str(r.get("keyid") or key) != key:
            continue
        d, v = str(r.get("asofdate") or "")[:10], C.num(r.get("value"))
        if len(d) == 10 and v is not None:
            pts[d] = round(v / 1e3, 3)
    return sorted(pts.items())


def _series(key):
    def load():
        pts = parse_pd(C.fetch(PD_URL.format(key=key), parse="json", timeout=30), key)
        if not pts:
            raise C.CompositeError(f"The NY Fed sent no rows for {key}.", kind="upstream")
        return pts
    return [tuple(p) for p in C.cached_disk("nyfed_pd_" + key, 6 * 3600, load)]


def dealer_securitized(group="abs", range="3Y", today=None, **_):
    """Weekly primary-dealer net positions (USD bn) in one family of securitized products."""
    g = str(group or "abs").strip().lower()
    if g not in GROUPS:
        raise C.CompositeError(f"Choose a group: {', '.join(GROUPS)} ('{g[:30]}' is not one).", kind="input", status=400)
    rng = str(range or "3Y").strip().upper()
    rng = rng if rng in RANGES else "3Y"
    today = dt.date.fromisoformat(str(today)[:10]) if today else dt.date.today()
    start = C.minus_months(today, RANGES[rng]).isoformat()
    title, members = GROUPS[g]

    def _one(item):
        label, key = item
        try:
            return label, [(d, v) for d, v in _series(key) if d >= start], None
        except C.CompositeError as e:
            C.partial_from(e, f"NY Fed {key}")
            return label, None, label

    with C.cf.ThreadPoolExecutor(max_workers=min(4, len(members))) as ex:
        fetched = list(ex.map(_one, members))
    traces, newest, missing = [], [], []
    for i, (label, pts, err_label) in enumerate(fetched):
        if err_label:
            missing.append(err_label)
            continue
        if not pts:
            continue
        newest.append(pts[-1][0])
        total = label.startswith("Total")
        color = C.PALETTE[i % len(C.PALETTE)]
        traces.append({"type": "scatter", "mode": "lines", "name": f"{label}  {pts[-1][1]:+,.1f}bn", "x": [d for d, _ in pts], "y": [v for _, v in pts],
                       "line": {"width": 2.4 if total else 1.5, "color": C.INK["text"] if total else color},
                       "hovertemplate": "%{y:+,.2f} bn<extra>" + label + "</extra>"})
    if not traces:
        raise C.CompositeError(f"The NY Fed sent no {title} positions since {start}.", kind="upstream")
    as_of = max(newest)
    lay = C._layout(True)
    lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", zeroline=True, zerolinecolor=C.INK["muted"],
                        title={"text": "net position, USD bn (short < 0)", "font": {"size": 10}})
    lay["shapes"] = [{"type": "line", "xref": "x", "yref": "paper", "x0": b, "x1": b, "y0": 0, "y1": 1,
                      "line": {"color": C.INK["muted"], "width": 1, "dash": "dot"}} for b in SERIES_BREAKS if b >= start]
    lay["annotations"] = [C._note(f"NY Fed primary dealers, Wednesday close · to {as_of}" + (" · dotted: reporting-form change" if lay["shapes"] else ""))]
    notes = ["Net = long minus short, at market value. Positions of the primary dealers only, not the whole market."]
    if g == "agency_mbs":
        notes.append("TBAs and specified pools are reported separately from January 2022; the total can differ from the sum of the "
                     "lines shown (the NY Fed's own total).")
    if missing:
        notes.append("Not available right now: " + ", ".join(missing) + ".")
    return {"data": traces, "layout": lay, "sources": [SRC], "as_of": as_of, "notes": notes, "units": {"net_position": "usd_bn"},
            "convention": "primary dealers' net positions (long minus short), USD bn (NY Fed millions / 1,000), weekly as of Wednesday",
            "controls": {"freq": "weekly", "ranges": list(RANGES), "range": rng}}


def static_sources(name, params=None):
    return [SRC]
