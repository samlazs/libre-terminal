"""Fitted TIPS curves since 1999 and the New York Fed's daily repo operations.

/x/tips_curve      Federal Reserve staff (Gurkaynak, Sack and Wright) curves fitted to TIPS, daily: par real yields and par
                   breakevens at 5, 10 and 20 years, the five-year rate five years ahead, or the whole 2- to 20-year curve.
                   The 15 MB file is read in memory and only the columns shown are kept (under 1 MB on disk).
/x/fed_operations  what the Desk's overnight repo (standing repo facility) and reverse repo operations took each day, and,
                   apart, the weekly H.4.1 balances of primary credit and central bank swap lines.

A day's operation is a flow on the day it was held; an H.4.1 figure is a balance on a Wednesday. They are never added."""

from __future__ import annotations

import csv
import datetime as dt
import io

import composite as C

TIPS_URL = "https://www.federalreserve.gov/data/yield-curve-tables/feds200805.csv"
TIPS_SRC = C.src("Federal Reserve", "TIPS yield curve and inflation compensation (staff research, FEDS 2008-05), daily since January 1999",
                 "https://www.federalreserve.gov/data/tips-yield-curve-and-inflation-compensation.htm")
TENORS = tuple(range(2, 21))
# (file column, legend name, group). Par yields and breakevens are coupon-equivalent; the last of each group is a forward rate
HISTORY = (("BKEVENPY05", "5Y", "breakeven"), ("BKEVENPY10", "10Y", "breakeven"), ("BKEVENPY20", "20Y", "breakeven"), ("BKEVEN5F05", "5Y5Y forward", "breakeven"),
           ("TIPSPY05", "5Y", "real"), ("TIPSPY10", "10Y", "real"), ("TIPSPY20", "20Y", "real"), ("TIPS5F5", "5Y5Y forward", "real"))
CURVE_DAYS = 400               # days of whole curves kept, enough to look a year back
TIPS_VIEWS = {"breakeven": "Breakevens", "real": "Real yields", "curve": "Curve today"}
TIPS_VIEW_OPTIONS = [{"label": v, "value": k} for k, v in TIPS_VIEWS.items()]

RP_URL = "https://markets.newyorkfed.org/api/rp/results/search.json?startDate={start}"
RP_START = "2013-09-23"        # first overnight reverse repo operation of the fixed-rate programme
REPO_START = "2019-09-17"      # repos before the September 2019 funding squeeze were tests of up to a few hundred million dollars
SRF_START = "2021-07-29"       # the standing repo facility's first day; earlier repos were temporary open market operations
RP_SRC = C.src("NY Fed", "Repo and reverse repo operation results: amounts accepted, by collateral", "https://www.newyorkfed.org/markets/desk-operations/repo")
H41_SERIES = (("Primary credit (discount window)", "WLCFLPCL", "primary_credit"), ("Central bank liquidity swaps", "SWPT", "cb_swaps"))
COLLATERAL = (("Treasury", "Treasuries"), ("Agency", "Agency debt"), ("Mortgage-Backed", "Agency MBS"))
OPS_VIEWS = {"repo": "Repo (SRF)", "rrp": "Reverse repo (ON RRP)", "h41": "H.4.1 balances"}
OPS_VIEW_OPTIONS = [{"label": v, "value": k} for k, v in OPS_VIEWS.items()]


def _h41_sources():
    return [C.src("FRED", f"{label}: H.4.1, Wednesday level, millions of dollars ({sid})", f"https://fred.stlouisfed.org/series/{sid}") for label, sid, _ in H41_SERIES]


def static_sources(name, params=None):
    if name == "tips_curve":
        return [TIPS_SRC]
    return _h41_sources() if str((params or {}).get("view") or "").lower() == "h41" else [RP_SRC]


def _choice(value, default, allowed, what):
    v = str(value or default).strip()
    v = next((a for a in allowed if a.lower() == v.lower()), None)
    if v is None:
        raise C.CompositeError(f"Choose {what}: {', '.join(allowed)}.", kind="input")
    return v


def _today(today):
    return dt.date.fromisoformat(str(today)[:10]) if today else dt.date.today()


# ---------------------------------------------------------------- fitted TIPS curves
def _pct(raw, col, day):
    """A yield of the file in percent, 3 decimals; None (noted when it is out of range) for anything else."""
    v = C.banded("yield_pct", raw, f"{col} on {day}")
    return None if v is None else round(v, 3)


def compact_tips(body):
    """The Fed's file (bytes) -> {"hist": [[day, one value per HISTORY column]], "curves": [[day, real yields, breakevens]]}.
    Days without any curve (holidays, "NA") are left out; the curves are those of the last CURVE_DAYS days."""
    lines = io.TextIOWrapper(io.BytesIO(body), encoding="utf-8-sig", errors="replace", newline="")
    names = next((next(csv.reader([line])) for line in lines if line.startswith("Date,")), [])       # below the file's own notes
    at = {n: i for i, n in enumerate(names)}
    curve_cols = [[f"{p}{t:02d}" for t in TENORS] for p in ("TIPSPY", "BKEVENPY")]
    if not {c for c, _, _ in HISTORY} | set(curve_cols[0]) | set(curve_cols[1]) <= set(at):
        raise C.CompositeError("The Federal Reserve's TIPS file does not have the columns this card reads.", kind="upstream")
    hist, raw = {}, {}
    try:
        for r in csv.reader(lines):
            if not r:
                continue
            day = dt.date.fromisoformat(r[0]).isoformat()
            if len(r) != len(names) or day in raw:
                raise ValueError
            raw[day] = [r[at[c]] for cols in curve_cols for c in cols]
            vals = [_pct(r[at[c]], c, day) for c, _, _ in HISTORY]
            if any(v is not None for v in vals):
                hist[day] = vals
    except (csv.Error, ValueError):
        raise C.CompositeError("The Federal Reserve's TIPS file could not be read.", kind="upstream") from None
    if not hist:
        raise C.CompositeError("The Federal Reserve's TIPS file has no yields in it.", kind="upstream")
    days = sorted(hist)
    since = (dt.date.fromisoformat(days[-1]) - dt.timedelta(days=CURVE_DAYS)).isoformat()
    n = len(TENORS)
    curves = []
    for d in days:
        if d >= since:
            row = [_pct(v, c, d) for v, c in zip(raw[d], curve_cols[0] + curve_cols[1])]
            curves.append([d, row[:n], row[n:]])
    return {"hist": [[d, *hist[d]] for d in days], "curves": curves}


def _tips():
    return C.cached_disk("fed_tips", 12 * 3600, lambda: compact_tips(C.fetch(TIPS_URL, parse="bytes")))


def _on_or_before(rows, period, slack=6):
    """The row on the calendar date `period` before the last one, or up to `slack` days earlier; None past that."""
    target = C.horizon_date(dt.date.fromisoformat(rows[-1][0]), period)
    row = next((r for r in reversed(rows) if r[0] <= target.isoformat()), None)
    return row if row and (target - dt.date.fromisoformat(row[0])).days <= slack else None


def tips_curve(view="breakeven", range="10Y", **_):
    """Fitted par breakevens or par real yields through time, with the 5Y5Y forward; or the 2- to 20-year curves."""
    v = _choice(view, "breakeven", list(TIPS_VIEWS), "a view")
    rng = _choice(range, "10Y", C.DAILY_RANGES, "a range")
    data = _tips()
    hist, curves = data["hist"], data["curves"]
    last = hist[-1]
    week, month = _on_or_before(hist, "1W"), _on_or_before(hist, "1M")
    summary = {}
    for i, (_, label, group) in enumerate(HISTORY, 1):
        key = f"{group}_{label.split(' ')[0].lower()}"
        summary[key] = last[i]
        for name, base in (("chg_1w", week), ("chg_1m", month)):
            summary[f"{key}_{name}"] = round((last[i] - base[i]) * 100, 1) if base and None not in (base[i], last[i]) else None
    units = {k: "bp" if "_chg_" in k else "pct" for k in summary}
    lay = C._layout(True)
    lay["yaxis"].update(ticksuffix="%", zeroline=True, zerolinecolor=C.INK["muted"])
    notes = ["Staff research, not an official statistic: the whole file can be revised."]
    if v == "curve":
        now, then = curves[-1], [(p, _on_or_before(curves, k)) for p, k in (("1M ago", "1M"), ("1Y ago", "1Y"))]
        picks = [("Real yield", now, 1, C.INK["text"], "solid", 2.4)]
        picks += [(f"Real yield {p}", c, 1, C.PALETTE[i], "solid", 1.4) for i, (p, c) in enumerate(then) if c]
        picks += [("Breakeven", now, 2, C.PALETTE[2], "dash", 2.0)]
        traces = [{"type": "scatter", "mode": "lines+markers", "name": f"{name}  {c[0]}", "x": list(TENORS), "y": c[k], "line": {"color": color, "width": w, "dash": dash},
                   "marker": {"size": 4, "color": color}, "hovertemplate": "%{y:.2f}%<extra>" + name + "</extra>"} for name, c, k, color, dash, w in picks]
        lay["xaxis"].update(ticksuffix="Y", title={"text": "years to maturity", "font": {"size": 10}})
        lay["annotations"] = [C._note(f"Par curves fitted to TIPS, 2 to 20 years · {now[0]}")]
        as_of, controls = now[0], {"freq": "daily", "ranges": []}
        units["curve"] = "pct"
    else:
        start = "" if rng == "MAX" else C.horizon_date(dt.date.fromisoformat(last[0]), rng).isoformat()
        rows = [r for r in hist if r[0] >= start]
        x = [r[0] for r in rows]
        traces = []
        for i, (_, label, group) in enumerate(HISTORY, 1):
            if group == v:
                tail = "" if last[i] is None else f"  {last[i]:.2f}%"
                traces.append({"type": "scatter", "mode": "lines", "name": label + tail, "x": x, "y": [r[i] for r in rows], "connectgaps": False,
                               "line": {"width": 1.5, "color": C.PALETTE[len(traces)]}, "hovertemplate": "%{y:.2f}%<extra>" + label + "</extra>"})
        moves = [f"{p} {summary[f'{v}_10y_{k}']:+.0f} bp" for p, k in (("1W", "chg_1w"), ("1M", "chg_1m")) if summary[f"{v}_10y_{k}"] is not None]
        lay["annotations"] = [C._note(" | ".join([f"{last[0]}  10Y {'breakeven' if v == 'breakeven' else 'real yield'}", *moves]))]
        as_of, controls = last[0], {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}
        if v == "breakeven":
            notes.append("A breakeven also holds an inflation risk premium and the poorer liquidity of TIPS (late 2008, March 2020): it is not a forecast of inflation.")
    return {"data": traces, "layout": lay, "summary": summary, "sources": [TIPS_SRC], "as_of": as_of, "notes": notes, "units": units,
            "convention": "Percent. 5Y, 10Y, 20Y and the curves: par yields, coupon-equivalent (semiannual). Breakeven: fitted nominal par yield minus TIPS par "
                          "yield. 5Y5Y forward: the coupon-equivalent rate over years 5 to 10, a forward and not a par yield. Changes in bp.",
            "controls": controls}


# ---------------------------------------------------------------- New York Fed operations
def _is_test(o, details):
    """A small value exercise. Its note says so, or its number is 99 ("RP 111820 99") and it is under $1 bn (the whole reverse
    repo of 17 July 2023, $1,728 bn, is number 99 too), or it is a reverse repo against agency MBS: the daily facility takes
    Treasuries only, and the 2017-2019 exercises carry an ordinary number and no text."""
    return ("small value exercise" in str(o.get("note") or "").lower()
            or (str(o.get("operationId") or "").split()[-1:] == ["99"] and (C.num(o.get("totalAmtAccepted")) or 0) < 1e9)
            or (o.get("operationType") == "Reverse Repo" and any(d.get("securityType") != "Treasury" for d in details)))


def day_totals(j):
    """Operation results -> {day: {"repo": [Treasuries, agency debt, agency MBS] USD bn, "n": repo operations, "repo_rate": %,
    "rrp": USD bn, "rrp_rate": %}}. Overnight operations with results only; the Desk's tests are left out (see _is_test)."""
    ops = ((j or {}).get("repo") or {}).get("operations")
    if not isinstance(ops, list):
        raise C.CompositeError("The NY Fed's operation results could not be read.", kind="upstream")
    out = {}
    for o in ops:
        day, details = str(o.get("operationDate") or "")[:10], o.get("details") or []
        if o.get("auctionStatus") != "Results" or o.get("term") != "Overnight" or _is_test(o, details) or len(day) != 10:
            continue
        if any(C.num(v) is None for v in (o.get("totalAmtAccepted"), *(d.get("amtAccepted") for d in details))):
            C.note_blank(f"NY Fed operation of {day} left out: an amount is missing.")
            continue
        got = {d.get("securityType"): C.num(d.get("amtAccepted")) for d in details}
        first = details[0] if details else {}
        rate = next((r for r in (C.num(first.get(k)) for k in ("percentOfferingRate", "minimumBidRate", "percentAwardRate")) if r is not None), None)
        row = out.setdefault(day, {})
        if o.get("operationType") == "Repo" and day >= REPO_START:
            row["n"] = row.get("n", 0) + 1
            row["repo"] = [round(a + (got.get(k) or 0) / 1e9, 6) for a, (k, _) in zip(row.get("repo") or [0, 0, 0], COLLATERAL)]
            row["repo_rate"] = rate if rate is not None else row.get("repo_rate")
        elif o.get("operationType") == "Reverse Repo":
            row["rrp"] = round(row.get("rrp", 0) + C.num(o["totalAmtAccepted"]) / 1e9, 6)
            row["rrp_rate"] = rate if rate is not None else row.get("rrp_rate")
    return {d: r for d, r in sorted(out.items()) if r}


def _operations(today):
    """Every day since 2013 (kept a day on disk), with the last ten days, or all since an older saved copy, asked again every 15 minutes."""
    def load(start):
        got = day_totals(C.fetch(RP_URL.format(start=start), parse="json", timeout=35))
        if not got:
            raise C.CompositeError("The NY Fed sent no repo operations.", kind="upstream")
        return got
    days = dict(C.cached_disk("nyfed_rp", 24 * 3600, lambda: load(RP_START)))
    recent = min((today - dt.timedelta(days=10)).isoformat(), max(days))
    try:
        days.update(C.cached(("nyfed_rp", recent), 900, lambda: load(recent)))
    except C.CompositeError as e:
        C.partial_from(e, "the NY Fed's latest operations")
    return days


def _h41(start):
    def load():
        got, _ = C._fred_any([sid for _, sid, _ in H41_SERIES], start)
        out = {sid: [(d[:10], round(v / 1e3, 3)) for d, v in got.get(sid) or [] if v is not None] for _, sid, _ in H41_SERIES}
        C.note_partial([f"FRED {sid}" for sid, pts in out.items() if not pts])      # inside the cache, so a hole is held a minute, not three hours
        return out
    return C.cached(("fed_h41", start), 3 * 3600, load)


def fed_operations(view="repo", range="1Y", today=None, **_):
    """USD bn accepted in the Desk's overnight operations by day, or two H.4.1 lending balances by week."""
    v = _choice(view, "repo", list(OPS_VIEWS), "a view")
    rng = _choice(range, "1Y", C.DAILY_RANGES, "a range")
    today = _today(today)
    start = "" if rng == "MAX" else C.horizon_date(today, rng).isoformat()
    lay = C._layout(v != "rrp")
    lay["yaxis"].update(tickprefix="$", ticksuffix=" bn", tickformat=",~f", rangemode="tozero")
    summary, notes, traces = {}, [], []

    if v == "h41":
        got, sources = _h41(start or "2002-12-18"), _h41_sources()
        for i, (label, sid, key) in enumerate(H41_SERIES):
            pts = got.get(sid) or []
            if not pts:
                notes.append(f"Not available right now: {label}.")
            else:
                summary[key] = pts[-1][1]
                traces.append({"type": "scatter", "mode": "lines", "name": f"{label}  ${pts[-1][1]:,.1f}bn", "x": [d for d, _ in pts], "y": [y for _, y in pts],
                               "line": {"width": 1.8, "color": C.PALETTE[i]}, "hovertemplate": "$%{y:,.2f} bn<extra>" + label + "</extra>"})
        if not traces:
            raise C.CompositeError("FRED sent no H.4.1 balances.", kind="upstream")
        as_of, freq = max(t["x"][-1] for t in traces), "weekly"
        text = f"H.4.1, Wednesday level · {as_of}"
        convention = "Amount outstanding on Wednesday, USD bn (H.4.1 millions / 1,000)"
        notes.append("Balances outstanding on Wednesdays, not daily operations: loans to banks at the discount window, and dollars lent to foreign central banks.")
    else:
        rows = [(d, r) for d, r in _operations(today).items() if v in r and d >= start]
        if not rows:
            raise C.CompositeError(f"The NY Fed held no such operation since {start}.", kind="not_covered")
        x, (as_of, last), sources, freq = [d for d, _ in rows], rows[-1], [RP_SRC], "daily"
        rate = last.get(v + "_rate")
        summary = {"accepted": round(sum(last["repo"]), 3) if v == "repo" else last["rrp"], "rate": rate}
        tail = f" at {rate:.2f}%" if rate is not None else ""
        convention = "Amount accepted in that day's overnight operations, USD bn; the rate is the operation's offering (or minimum bid) rate, percent"
        if v == "repo":
            for i, (_, label) in enumerate(COLLATERAL):
                summary[label.lower().replace(" ", "_")] = last["repo"][i]
                traces.append({"type": "bar", "name": label, "x": x, "y": [r["repo"][i] for _, r in rows], "marker": {"color": C.PALETTE[i], "line": {"width": 0}},
                               "hovertemplate": "$%{y:,.3f} bn<extra>" + label + "</extra>"})
            lay.update(barmode="stack", bargap=0)
            text = f"{as_of}  ${summary['accepted']:,.3f} bn lent against collateral{tail}"
            if len(rows) > 1 and last["n"] < rows[-2][1]["n"]:
                notes.append(f"{as_of}: {last['n']} operation reported so far, against {rows[-2][1]['n']} the day before.")
            if rng == "MAX":
                notes.append("Starts on 17 September 2019: the repos before the funding squeeze of that month were small tests.")
            if x[0] < SRF_START:
                notes.append("Before 29 July 2021, when the standing repo facility began, these were temporary open market operations; term repos are left out.")
            peak = max(rows, key=lambda p: sum(p[1]["repo"]))
            notes.append(f"Largest day shown: ${sum(peak[1]['repo']):,.1f} bn on {peak[0]}. The Desk lends cash overnight; small value exercises (tests) are left out.")
        else:
            traces.append({"type": "scatter", "mode": "lines", "name": "Overnight reverse repo", "x": x, "y": [r["rrp"] for _, r in rows], "fill": "tozeroy",
                           "line": {"width": 1.5, "color": C.PALETTE[0]}, "hovertemplate": "$%{y:,.3f} bn<extra>Overnight reverse repo</extra>"})
            text = f"{as_of}  ${summary['accepted']:,.3f} bn placed at the Fed{tail}"
            notes.append("Cash money funds, banks and dealers place at the Fed overnight against Treasuries; term operations and small value exercises are left out.")
    lay["annotations"] = [C._note(text)]
    return {"data": traces, "layout": lay, "summary": summary, "sources": sources, "as_of": as_of, "notes": notes,
            "units": {k: "pct" if k == "rate" else "usd_bn" for k in (*summary, "amount")}, "convention": convention,
            "controls": {"freq": freq, "ranges": C.DAILY_RANGES, "range": rng}}
