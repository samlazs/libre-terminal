"""The corporate credit cycle since 1973 and what dealers trade in securitized products each week.

/x/credit_cycle         the Federal Reserve staff's Gilchrist-Zakrajsek (GZ) corporate bond spread, its excess bond premium and
                        the recession probability implied by that premium: monthly, one CSV file (updated each month).
/x/dealer_transactions  primary dealers' weekly transactions in ABS, non-agency MBS and agency pass-throughs, TBA cash trades and
                        dollar rolls apart (NY Fed Primary Dealer Statistics, FR 2004B, millions of dollars, shown in USD bn).

The GZ spread is a research estimate built from single bonds against matched Treasuries: it is never joined to the ICE BofA
option-adjusted spreads (three years on FRED), which measure something else."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

from . import dealers

EBP_URL = "https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv"
EBP_PAGE = "https://www.federalreserve.gov/econres/notes/feds-notes/updating-the-recession-risk-and-the-excess-bond-premium-20161006.html"
EBP_SRC = C.src("Federal Reserve", "GZ corporate bond spread, excess bond premium and model-implied recession probability, monthly "
                "staff estimates since January 1973", EBP_PAGE)
EBP_HEADER = ("date", "gz_spread", "ebp", "est_prob")
VIEWS = {"spread": "Spread and premium", "prob": "Recession risk"}
VIEW_OPTIONS = [{"label": v, "value": k} for k, v in VIEWS.items()]

PD_SRC = C.src("NY Fed", "Primary Dealer Statistics (FR 2004B): weekly transactions in ABS, non-agency MBS and agency pass-through MBS, "
               "millions of dollars", dealers.PD_PAGE)
RANGES = {"1Y": 12, "3Y": 36, "5Y": 60, "10Y": 120, "MAX": None}
SPLIT = "2022-01-05"          # first week of the form that reports specified pools apart from TBAs
GROUPS = {
    "credit": ("ABS and non-agency MBS", [("ABS", "PDTRAB-TOT"), ("Non-agency RMBS", "PDTRMBSNA-R"), ("Non-agency CMBS", "PDTRMBSNA-O")]),
    "tba": ("agency pass-through MBS", [("TBA cash", "PDTRMBSRPT-CT"), ("TBA dollar rolls", "PDTRMBSRPT-DRT"),
                                        ("Specified pools, cash", "PDTRMBSRPT-SPCT")]),
}
GROUP_OPTIONS = [{"label": "ABS & non-agency", "value": "credit"}, {"label": "TBA & pools", "value": "tba"}]


def static_sources(name, params=None):
    return [EBP_SRC if name == "credit_cycle" else PD_SRC]


# ---------------------------------------------------------------- GZ spread and excess bond premium
def parse_ebp(text):
    """The Fed's file -> [[month, GZ spread bp, excess bond premium bp, recession probability %]] oldest first. The file gives
    percentage points and a 0-1 probability. A month without a spread at the end of the file is not published yet."""
    reader = csv.DictReader(io.StringIO(str(text).lstrip("\ufeff")))
    rows = {}
    try:
        if not set(EBP_HEADER) <= set(reader.fieldnames or ()):
            raise ValueError
        for r in reader:
            day = dt.date.fromisoformat(str(r["date"]).strip()[:10]).isoformat()
            if day in rows:
                raise ValueError
            gz, ebp, prob = (C.num(r[k]) for k in EBP_HEADER[1:])
            prob = prob if prob is not None and 0 <= prob <= 1 else None
            rows[day] = [day, *(None if v is None else round(v * 100, 1) for v in (gz, ebp, prob))]
    except (csv.Error, TypeError, ValueError):
        raise C.CompositeError("The Federal Reserve's excess bond premium file could not be read.", kind="upstream") from None
    out = [rows[d] for d in sorted(rows)]
    while out and out[-1][1] is None:
        out.pop()
    if not out:
        raise C.CompositeError("The Federal Reserve's excess bond premium file has no monthly values.", kind="upstream")
    if None in out[-1]:
        C.note_partial([f"the premium or probability for {out[-1][0][:7]}"])
    return out


def _ebp():
    return C.cached_disk("fed_ebp", 6 * 3600, lambda: parse_ebp(C.fetch(EBP_URL, parse="text")))


def _months_ago(rows, col, months):
    """Change of a column against the month exactly `months` earlier (None when either is missing)."""
    then = C.minus_months(dt.date.fromisoformat(rows[-1][0]), months).isoformat()
    base = next((r[col] for r in reversed(rows) if r[0] == then), None)
    return None if base is None or rows[-1][col] is None else round(rows[-1][col] - base, 1)


def credit_cycle(view="spread", range="MAX", shade="rec", **_):
    """GZ spread with the excess bond premium (bp), or the recession probability the premium implies (%)."""
    v = str(view or "spread").strip().lower()
    if v not in VIEWS:
        raise C.CompositeError("Choose spread or prob for the credit cycle.", kind="input")
    rng = str(range or "MAX").strip().upper()
    if rng not in C.MONTHLY_RANGES:
        raise C.CompositeError("Choose a range of 3Y, 5Y, 10Y, 20Y or MAX.", kind="input")
    history = _ebp()
    last, rows = history[-1], history
    if rng != "MAX":
        start = C.minus_months(dt.date.fromisoformat(last[0]), 12 * C.RANGE_YEARS[rng]).isoformat()
        rows = [r for r in history if r[0] >= start]
    dates = [r[0] for r in rows]
    summary = {"gz_spread": last[1], "ebp": last[2], "recession_prob": last[3], "gz_chg_1m": _months_ago(history, 1, 1),
               "gz_chg_12m": _months_ago(history, 1, 12), "ebp_chg_12m": _months_ago(history, 2, 12)}

    def line(name, col, color, unit, width=1.8, **extra):
        return {"type": "scatter", "mode": "lines", "name": name, "x": dates, "y": [r[col] for r in rows],
                "line": {"color": color, "width": width}, "hovertemplate": "%{y:,.0f}" + unit + "<extra>" + name.split("  ")[0] + "</extra>", **extra}

    lay = C._layout(v == "spread")
    lay["xaxis"]["hoverformat"] = "%b %Y"
    month = dt.date.fromisoformat(last[0]).strftime("%b %Y")
    if v == "spread":
        tail = ["" if x is None else f"  {x:+,.0f} bp" if signed else f"  {x:,.0f} bp" for x, signed in ((last[1], False), (last[2], True))]
        traces = [line("GZ spread" + tail[0], 1, C.INK["text"], " bp"), line("Excess bond premium" + tail[1], 2, C.PALETTE[1], " bp")]
        lay["yaxis"].update(ticksuffix=" bp", zeroline=True, zerolinecolor=C.INK["muted"])
        moves = [f"{k} {summary[f]:+,.0f} bp" for k, f in (("1M", "gz_chg_1m"), ("12M", "gz_chg_12m")) if summary[f] is not None]
        text = " | ".join([f"{month}  GZ spread", *moves])
    else:
        traces = [line("Recession probability", 3, C.PALETTE[0], "%")]
        lay["yaxis"].update(ticksuffix="%", rangemode="tozero")
        text = f"{month}  {last[3]:.0f}% chance of a recession starting within 12 months" if last[3] is not None else month
    lay["annotations"] = [C._note(text)]
    sources = [EBP_SRC]
    if str(shade or "").lower() == "rec":
        sources = sources + C.add_recession_shading(lay, dates[0], dates[-1])
    return {"data": traces, "layout": lay, "summary": summary, "sources": sources, "as_of": last[0],
            "notes": ["Staff research estimates, re-estimated over the whole history each month. Not the ICE BofA option-adjusted spreads: "
                      "other bonds, other method, so the two never join."],
            "units": {**dict.fromkeys(("gz_spread", "ebp", "gz_chg_1m", "gz_chg_12m", "ebp_chg_12m"), "bp"), "recession_prob": "pct"},
            "convention": "Monthly, basis points (the file's percentage points x 100). GZ spread: U.S. nonfinancial corporate bonds over Treasuries with the "
                          "same cash flows. Excess bond premium: the part of it that expected default does not explain. Probability: percent chance, from "
                          "the premium, that a recession starts within 12 months.",
            "controls": {"freq": "monthly", "ranges": C.MONTHLY_RANGES, "range": rng}}


# ---------------------------------------------------------------- weekly dealer transactions
def dealer_transactions(group="credit", range="3Y", today=None, **_):
    """Primary dealers' transactions during each week ended Wednesday (USD bn) in one family of securitized products."""
    g = str(group or "credit").strip().lower()
    if g not in GROUPS:
        raise C.CompositeError("Choose credit or tba for the dealer transactions.", kind="input")
    rng = str(range or "3Y").strip().upper()
    if rng not in RANGES:
        raise C.CompositeError("Choose a range of 1Y, 3Y, 5Y, 10Y or MAX.", kind="input")
    today = dt.date.fromisoformat(str(today)[:10]) if today else dt.date.today()
    start = C.minus_months(today, RANGES[rng]).isoformat() if RANGES[rng] else ""
    title, members = GROUPS[g]

    def _one(item):
        label, key = item
        try:
            return label, dict(dealers._series(key)), None
        except C.CompositeError as e:
            C.partial_from(e, f"NY Fed {key}")
            return label, None, e

    with C.cf.ThreadPoolExecutor(max_workers=len(members)) as ex:
        fetched = list(ex.map(_one, members))
    errors = [e for _, _, e in fetched if e]
    if len(errors) == len(members):
        kinds = {C.kind_of(e) for e in errors}                # one shared cause keeps its own kind and message
        raise errors[0] if len(kinds) == 1 else C.CompositeError(f"The NY Fed's dealer transactions did not answer: {errors[0]}", kind="upstream")
    missing = [label for label, _, e in fetched if e]
    got = [(label, pts) for label, pts, _ in fetched if pts and max(pts) >= start]
    ended = [f"{label} (last {max(pts)})" for label, pts, _ in fetched if pts and max(pts) < start]
    if not got:
        raise C.CompositeError(f"The NY Fed has no transactions in {title} since {start}.", kind="not_covered")
    # Every member is drawn on the same weeks: one the NY Fed withholds in a member ("*") is a gap, never a line across it
    weeks = sorted({d for _, pts in got for d in pts if d >= start})
    summary, traces, held = {}, [], []
    for i, (label, _) in enumerate(members):
        pts = next((p for k, p in got if k == label), None)
        if pts is None:
            continue
        key = label.lower().replace(",", "").replace("-", "_").replace(" ", "_")
        newest = max(pts)
        since = (dt.date.fromisoformat(newest) - dt.timedelta(weeks=52)).isoformat()
        year = [v for d, v in pts.items() if d > since]                   # the 52 weeks up to and with the newest one
        summary[key], summary[key + "_avg_52w"] = pts[newest], round(sum(year) / len(year), 3)
        x, y = [], []
        for d in weeks:
            if g == "tba" and d == SPLIT and x and label != "Specified pools, cash":
                x.append(d)              # the cash and roll lines change meaning here: no segment joins the two forms
                y.append(None)
            if d >= min(pts):
                x.append(d)
                y.append(pts.get(d))
        blank = [d for d in weeks if min(pts) <= d < newest and d not in pts]
        if blank:
            held.append(f"{label} {', '.join(blank)}" if len(blank) <= 3 else f"{label} {len(blank)} weeks (last {blank[-1]})")
        traces.append({"type": "scatter", "mode": "lines", "name": f"{label}  ${pts[newest]:,.1f}bn", "x": x, "y": y, "connectgaps": False,
                       "line": {"width": 1.8, "color": C.PALETTE[i]}, "hovertemplate": "$%{y:,.2f} bn<extra>" + label + "</extra>"})
    as_of = max(max(pts) for _, pts in got)
    lay = C._layout(True)
    lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", rangemode="tozero",
                        title={"text": "traded during the week, USD bn", "font": {"size": 10}})
    lay["shapes"] = [{"type": "line", "xref": "x", "yref": "paper", "x0": b, "x1": b, "y0": 0, "y1": 1,
                      "line": {"color": C.INK["muted"], "width": 1, "dash": "dot"}} for b in dealers.SERIES_BREAKS if weeks[0] < b]
    lay["annotations"] = [C._note(f"NY Fed primary dealers, week ended {as_of}" + (" · dotted: reporting-form change" if lay["shapes"] else ""))]
    notes = ["Purchases plus sales over the week, not netted. Each primary dealer reports its own side, so a trade between two of them counts twice."]
    if g == "tba":
        notes.append("Cash trades settle once; a dollar roll sells one settlement month and buys a later one, a financing trade. The lines are "
                     "separate volumes, never added up.")
        if weeks[0] < SPLIT:
            notes.append("Before 5 January 2022 the form had no line for specified pools: the TBA lines include them, and break there. Dollar rolls "
                         "of specified pools, small and often withheld since, are not drawn.")
    if held:
        notes.append("Left blank where the NY Fed withholds the week: " + "; ".join(held) + ".")
    if ended:
        notes.append("Nothing in this range from: " + ", ".join(ended) + ".")
    older = [f"{label} to {max(pts)}" for label, pts in got if max(pts) < as_of]
    if older:
        notes.append("Latest week withheld or not in yet: " + ", ".join(older) + ".")
    if missing:
        notes.append("Not available right now: " + ", ".join(missing) + ".")
    return {"data": traces, "layout": lay, "summary": summary, "sources": [PD_SRC], "as_of": as_of, "notes": notes,
            "units": dict.fromkeys(("transactions", *summary), "usd_bn"),
            "convention": "Primary dealers' cumulative outright transactions over the week ended Wednesday, purchases plus sales at principal value "
                          "(face x price, no accrued interest), USD bn (NY Fed millions / 1,000)",
            "controls": {"freq": "weekly", "ranges": list(RANGES), "range": rng}}
