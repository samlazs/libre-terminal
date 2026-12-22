"""U.S. customs duties as the Treasury receives them, from the Monthly Treasury Statement, table 4 (Fiscal Data, keyless).

/x/customs_duties  gross receipts, refunds and net receipts by month, or net receipts of each fiscal year month by month against
                   the years before. U.S. dollars, not seasonally adjusted, from March 2015.

This is cash: duties paid in and refunds paid out in a month, whenever the goods entered. It is neither the tariff rate in law nor
the effective rate (duties over the value of imports), and it can be negative when refunds exceed receipts."""

from __future__ import annotations

import datetime as dt
import urllib.parse

import composite as C

URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/mts/mts_table_4"
QUERY = {"filter": "classification_desc:eq:Customs Duties", "sort": "record_date", "page[size]": "1000"}
TTL = 6 * 3600
VIEWS = {"monthly": "By month", "fytd": "Fiscal year to date"}
RANGES = ["1Y", "3Y", "5Y", "10Y", "MAX"]
FISCAL_YEARS = 5                    # lines in the fiscal-year view
FISCAL_MONTHS = ["Oct", "Nov", "Dec", "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep"]
SPANS = {"month": "current_month", "fytd": "current_fytd", "prior": "prior_fytd"}      # ours -> the table's column prefix
SOURCE = C.src("U.S. Treasury Fiscal Data", "Monthly Treasury Statement, table 4: customs duties, gross receipts, refunds and net receipts (mts_table_4)",
               "https://fiscaldata.treasury.gov/datasets/monthly-treasury-statement/")
CONVENTION = ("USD bn, not seasonally adjusted. Net receipts = gross receipts minus refunds, as cash in the month it is paid, whenever the goods entered. "
              "Neither the tariff rate in law nor the effective rate (duties over the value of imports). The U.S. fiscal year starts on 1 October.")


def static_sources(name, params=None):
    return [SOURCE]


# ---------------------------------------------------------------- the statement
def _amounts(row, span):
    """[gross, refunds, net] in dollars, or three None when one is missing or they do not add up to the dollar."""
    out = [C.num(row.get(f"{SPANS[span]}_{part}_amt")) for part in ("gross_rcpt", "refund", "net_rcpt")]
    return out if None not in out and abs(out[0] - out[1] - out[2]) <= 1 else [None] * 3


def _read(body):
    """[{"date": month end, "month" | "fytd" | "prior": [gross, refunds, net]}, ...], oldest first, one row per month."""
    bad = C.CompositeError("The Treasury's customs duties file could not be read.", kind="upstream")
    rows = {}
    try:
        data = body["data"]
        if len(data) != int(body["meta"]["total-count"]):
            raise C.CompositeError(f"The Treasury sent {len(data)} of {body['meta']['total-count']} months of customs duties.", kind="upstream")
        for r in data:
            day = dt.date.fromisoformat(r["record_date"])
            if r["classification_desc"] != "Customs Duties" or r["data_type_cd"] != "D" or (day + dt.timedelta(days=1)).day != 1 or day in rows:
                raise bad
            rows[day] = {"date": day.isoformat(), **{span: _amounts(r, span) for span in SPANS}}
    except (KeyError, TypeError, ValueError):
        raise bad from None
    out = [rows[day] for day in sorted(rows)]
    while out and None in out[-1]["month"] + out[-1]["fytd"]:      # dated by the last whole month, and asked again soon
        C.note_partial([f"customs duties for {out.pop()['date'][:7]}"])
    if not out:
        raise C.CompositeError("The Treasury's customs duties file has no figures.", kind="upstream")
    if None in out[-1]["prior"]:
        C.note_partial([f"customs duties a year before {out[-1]['date'][:7]}"])
    return out


def _file():
    def run():
        try:
            return _read(C.fetch(URL + "?" + urllib.parse.urlencode(QUERY), parse="json"))
        except C.CompositeError as e:
            if getattr(e, "http_status", None) in (400, 404):      # this request is fixed: "no data" is the service's failure
                raise C.CompositeError("The Treasury has no customs duties data right now.", kind="upstream") from None
            raise
    return C.cached_disk("customs_duties", TTL, run)


# ---------------------------------------------------------------- the view
def _fiscal(date):
    """(fiscal year, months into it) of a month end: 2026-11-30 -> (2027, 2)."""
    year, month = int(date[:4]), int(date[5:7])
    return (year + 1, month - 9) if month > 9 else (year, month + 3)


def _yoy(now, before):
    """Percent change, or None unless both amounts are above zero."""
    return round((now / before - 1) * 100, 1) if now is not None and before is not None and now > 0 and before > 0 else None


def _bn(dollars):
    return None if dollars is None else round(dollars / 1e9, 3)


def _usd(dollars):
    return "n/a" if dollars is None else f"{'−' if dollars < 0 else ''}${abs(dollars) / 1e9:,.1f} bn"


def _table_row(r):
    names = ("gross_bn", "refunds_bn", "net_bn")
    return {"month": r["date"][:7], **dict(zip(names, map(_bn, r["month"]))), **{"fytd_" + n: _bn(v) for n, v in zip(names, r["fytd"])},
            "prior_fytd_net_bn": _bn(r["prior"][2]), "fytd_net_yoy": _yoy(r["fytd"][2], r["prior"][2]), "fytd_gross_yoy": _yoy(r["fytd"][0], r["prior"][0])}


def _calendar(rows, span):
    """Every month from the first to the last: one the Treasury file lacks is a gap, never skipped over."""
    have, out = {r["date"][:7]: r for r in rows}, []
    year, month = int(rows[0]["date"][:4]), int(rows[0]["date"][5:7])
    while not out or out[-1][0] < rows[-1]["date"][:7]:
        key = f"{year}-{month:02d}"
        out.append((key, have[key][span] if key in have else [None] * 3))
        year, month = year + month // 12, month % 12 + 1
    return out


def _by_month(months):
    x = [m + "-01" for m, _ in months]
    last = months[-1][1]
    bars = [{"type": "bar", "name": f"{name}  {_usd(last[i])}", "x": x, "y": [None if v[i] is None else round(sign * v[i] / 1e9, 3) for _, v in months],
             "marker": {"color": C.PALETTE[i]}, "hovertemplate": "%{y:,.1f}<extra>" + name + "</extra>"}
            for i, name, sign in ((0, "Gross receipts", 1), (1, "Refunds", -1))]
    line = {"type": "scatter", "mode": "lines", "name": f"Net receipts  {_usd(last[2])}", "x": x, "y": [_bn(v[2]) for _, v in months], "connectgaps": False,
            "line": {"color": C.INK["text"], "width": 2}, "hovertemplate": "%{y:,.1f}<extra>Net receipts</extra>"}
    layout = C._layout(True, barmode="relative", bargap=0.15)
    layout["xaxis"].update(type="date", hoverformat="%b %Y")
    return [*bars, line], layout


def _by_year(rows):
    years = {}
    for r in rows:
        year, n = _fiscal(r["date"])
        years.setdefault(year, [None] * 12)[n - 1] = _bn(r["fytd"][2])
    shown, traces = sorted(y for y, v in years.items() if any(a is not None for a in v))[-FISCAL_YEARS:], []
    for i, year in enumerate(reversed(shown)):
        y = years[year]
        end = max(n for n, v in enumerate(y) if v is not None)
        name = f"FY{year}  {_usd(y[end] * 1e9)}" + ("" if end == 11 else f" (to {FISCAL_MONTHS[end]})")
        traces.append({"type": "scatter", "mode": "lines+markers" if i == 0 else "lines", "name": name, "x": FISCAL_MONTHS, "y": y, "connectgaps": False,
                       "line": {"color": C.PALETTE[i], "width": 3 if i == 0 else 1.5}, "hovertemplate": f"%{{y:,.1f}}<extra>FY{year}</extra>"})
    layout = C._layout(True)
    layout["xaxis"].update(type="category", categoryorder="array", categoryarray=FISCAL_MONTHS)
    return traces, layout


def customs_duties(view="monthly", range="5Y", **_):
    view, rng = str(view or "").strip().lower(), str(range or "").upper()
    if view not in VIEWS:
        raise C.CompositeError("Choose customs duties by month or for the fiscal year to date (monthly or fytd).", kind="input")
    if rng not in RANGES:
        raise C.CompositeError(f"Choose a range of {', '.join(RANGES)}.", kind="input")
    rows = _file()
    last, notes = rows[-1], []
    year, n = _fiscal(last["date"])
    months = _calendar(rows, "month" if view == "monthly" else "fytd")
    months = months if view == "monthly" and rng == "MAX" else months[-12 * C.RANGE_YEARS[rng]:] if view == "monthly" else months[-(12 * (FISCAL_YEARS - 1) + n):]
    first = months[0][0]
    whole = {r["date"][:7] for r in rows if not any(None in r[span] for span in SPANS)}
    lost = [m for m, _ in months if m not in whole]                # the table and the headline show all three spans
    if lost:
        notes.append(f"Blank in whole or in part, missing or not adding up in the statement: {', '.join(lost)}.")
    if view == "monthly":
        traces, layout = _by_month(months)
        below = [m for m, v in months if v[2] is not None and v[2] < 0]
        if below:
            notes.append(f"Refunds exceeded gross receipts in {', '.join(below)}: net receipts below zero.")
    else:
        traces, layout = _by_year(rows)
    values = [v for t in traces for v in t["y"] if v is not None]
    low, high = min(0, *values), max(0, *values)
    layout["yaxis"].update(ticksuffix=" bn", tickformat="$,~f", range=[low * 1.1, high + (high - low) * 0.3])        # room for the headline
    summary = _table_row(last)
    yoy = summary["fytd_net_yoy"]
    change = "" if yoy is None else f" ({yoy:+.1f}%)".replace("-", "−")
    head = C._note(f"{dt.date.fromisoformat(last['date']):%b %Y}: net {_usd(last['month'][2])} = gross {_usd(last['month'][0])} − refunds {_usd(last['month'][1])}<br>"
                   f"FY{year} to date ({n} month{'s' if n > 1 else ''}): net {_usd(last['fytd'][2])}, a year earlier {_usd(last['prior'][2])}{change}")
    head.update(x=0, xanchor="left", y=1, yanchor="top", align="left", font={"color": C.INK["text2"], "size": 11})
    layout["annotations"] = [head]
    return {"data": traces, "layout": layout, "summary": summary, "results": [_table_row(r) for r in reversed(rows) if r["date"][:7] >= first],
            "notes": notes, "sources": [SOURCE], "as_of": last["date"], "convention": CONVENTION,
            "units": {k: "pct" if k.endswith("_yoy") else "usd_bn" for k in summary if k != "month"},
            "controls": {"freq": "monthly", "ranges": RANGES if view == "monthly" else [], "range": rng}}
