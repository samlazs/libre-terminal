"""Reported income history with distinct axes for reporting currency and fractions."""

from __future__ import annotations

import datetime as dt
import re

import composite as C
from composite.core import contract as K
from .financials import MAX_LIMIT, QUARTER, SOURCES, YAHOO_MAX_LIMIT, _is_quarter, _periods, _year_ago

AMOUNTS = {"revenue": "Revenue", "operating_income": "Operating income", "net_income": "Net income"}
METRICS = {**AMOUNTS, "op_margin": "Operating margin", "net_margin": "Net margin",
           "revenue_yoy": "Revenue YoY", "revenue_qoq": "Revenue QoQ"}


def _choice(value, choices, name):
    value = str(value).strip().lower()
    if value not in choices:
        raise C.CompositeError(f"Choose {name}: {', '.join(choices)}.", kind="input")
    return value


def _growth(current, prior):
    base = C.num(prior.get("total_revenue"))
    return C.num(current / base - 1) if (current or 0) > 0 and (base or 0) > 0 else None


# Yahoo often omits both labels. In that case the periods still have to pass the span and end-date tests.
NEXT_QUARTER = {"Q1": "Q2", "Q2": "Q3", "Q3": "Q4", "Q4": "Q1", None: None}


def _history(rows, annual, ltm, limit, provider, ccy):
    fiscal, trailing = [], []
    for row in rows:
        if row.get("is_ltm") or row.get("fiscal_period") == "LTM":
            trailing.append(row)
        else:
            fiscal.append(row)
    by_end = {dt.date.fromisoformat(r["period_ending"]): r for r in fiscal}
    if annual:
        comparable = {d: r for d, r in by_end.items() if r.get("fiscal_period") in (None, "FY")}
    else:
        # Prefer a discrete quarter to a cumulative statement ending on the same date.
        comparable = {p.end: p.row for p in _periods(fiscal)
                      if _is_quarter(p) and p.row.get("fiscal_period") in NEXT_QUARTER}
        by_end.update(comparable)

    dates = sorted(by_end)
    output = []
    for i in range(max(0, len(dates) - limit), len(dates)):
        end = dates[i]
        row = by_end[end]
        fp = row.get("fiscal_period")
        yoy = qoq = None
        if end in comparable:
            revenue = C.num(row.get("total_revenue"))
            for earlier in reversed(dates[:i]):
                prior = comparable.get(earlier)
                if prior and _year_ago(end, earlier) and (annual or fp == prior.get("fiscal_period")):
                    yoy = _growth(revenue, prior)
                    break
            if not annual and i:
                previous = dates[i - 1]
                prior = comparable.get(previous)
                if (prior and QUARTER[0] <= (end - previous).days <= QUARTER[1]
                        and (not row.get("period_beginning") or row["period_beginning"] == (previous + dt.timedelta(days=1)).isoformat())
                        and NEXT_QUARTER[prior.get("fiscal_period")] == fp):
                    qoq = _growth(revenue, prior)
        label = f"FY {end.year}" if annual else end.strftime("%b %Y")
        if output and output[-1]["period_label"] == label:
            label += f" ({end})"
        output.append(_point(row, label, provider, ccy, yoy, qoq))
    if annual and ltm and trailing:
        latest = max(trailing, key=lambda r: r["period_ending"])
        if not dates or latest["period_ending"] > dates[-1].isoformat():
            output.append(_point(latest, "LTM to " + latest["period_ending"], provider, ccy, None, None))
    return output


def _point(row, label, provider, ccy, yoy, qoq):
    revenue = C.num(row.get("total_revenue"))
    operating = C.num(row.get("total_operating_income" if provider == "sec" else "operating_income"))
    net = C.num(row.get("net_income"))

    def millions(value):
        return value / 1e6 if ccy and value is not None else None

    def margin(value):
        return C.num(value / revenue) if value is not None and (revenue or 0) > 0 else None

    return {"period_ending": row["period_ending"], "period_label": label, "currency": ccy,
            "revenue": millions(revenue), "operating_income": millions(operating), "net_income": millions(net),
            "op_margin": margin(operating), "net_margin": margin(net), "revenue_yoy": yoy, "revenue_qoq": qoq}


def _figure(rows, metrics, ccy):
    money = any(k in AMOUNTS for k in metrics)
    dual = money and any(k not in AMOUNTS for k in metrics)
    unit = f"{ccy} mn" if ccy else "Currency unavailable"
    layout = C._layout(True, barmode="group")
    layout["xaxis"].update(type="category")
    if money:
        layout["yaxis"].update(title={"text": unit}, separatethousands=True)
    if dual:
        layout["yaxis2"] = dict(overlaying="y", side="right", showgrid=False, zeroline=False, automargin=True)
    if dual or not money:
        layout["yaxis2" if dual else "yaxis"].update(title={"text": "%"}, tickformat=".1%")
    traces = []
    for key in metrics:
        trace = {"name": METRICS[key], "x": [r["period_label"] for r in rows], "y": [r[key] for r in rows],
                 "customdata": [r["period_ending"] for r in rows]}
        if key in AMOUNTS:
            trace.update(type="bar", yaxis="y", hovertemplate="%{y:,.2f} " + unit + " (%{customdata})<extra>%{fullData.name}</extra>")
        else:
            trace.update(type="scatter", mode="lines+markers", connectgaps=False, yaxis="y2" if dual else "y",
                         hovertemplate="%{y:.1%} (%{customdata})<extra>%{fullData.name}</extra>")
        traces.append(trace)
    return traces, layout


def fundamental_chart(symbol="AAPL", source="auto", period="annual", metrics="revenue,op_margin", limit=10, include_ltm="yes", **_):
    """Plot two to four income metrics, keeping a separate latest LTM point outside fiscal comparisons."""
    sym = (C._syms(symbol, 1) or [""])[0]
    if not sym:
        raise C.CompositeError("Enter a ticker.", kind="input")
    source = _choice(source, SOURCES, "a source")
    period = _choice(period, ("annual", "quarter"), "a period")
    include_ltm = _choice(include_ltm, ("yes", "no"), "whether to include LTM")
    try:
        n = int(str(limit).strip())
    except ValueError:
        n = 0
    if not 2 <= n <= 20:
        raise C.CompositeError("Enter a whole number of periods from 2 to 20.", kind="input")
    selected = list(dict.fromkeys(k.strip().lower() for k in str(metrics).split(",")))
    if not 2 <= len(selected) <= 4 or any(k not in METRICS for k in selected):
        raise C.CompositeError(f"Choose 2 to 4 distinct metrics from {', '.join(METRICS)}.", kind="input")

    annual = period == "annual"
    yahoo = source == "yfinance" or (source == "auto" and C.non_us_listing(sym))
    fetch_limit = min(n + (1 if annual else 4), YAHOO_MAX_LIMIT if yahoo else MAX_LIMIT)
    report = C.financials(symbol=sym, statement="income", period=period, source=source, limit=fetch_limit)
    provider = report["source_provider"]
    notes = list(report.get("notes") or [])
    ccy = report.get("currency")
    if not re.fullmatch("[A-Z]{3}", str(ccy or "")):
        ccy = None
        notes.append(K.CCY_BLANK_NOTE)
    if annual and "revenue_qoq" in selected:
        notes.append("Revenue QoQ is blank for annual periods. Select quarterly to compare consecutive quarters.")
    rows = _history(report["results"], annual, include_ltm == "yes", n, provider, ccy)
    missing_revenue = all(C.num(r.get("total_revenue")) is None for r in report["results"])
    if not any(r[k] is not None for r in rows for k in selected):
        if missing_revenue and any(r["operating_income"] is not None or r["net_income"] is not None for r in rows):
            raise C.CompositeError(f"No total revenue reported for {sym}. Try operating_income and net_income.", kind="not_covered")
        raise C.CompositeError(f"No data for the selected metrics for {sym} in these periods.", kind="not_covered")
    if missing_revenue:
        notes.append("The statement has no total revenue. Revenue, margins and growth are blank.")
    data, layout = _figure(rows, selected, ccy)
    convention = report["convention"]
    if rows[-1]["period_label"].startswith("LTM"):
        convention += ". Latest LTM is separate from fiscal years and excluded from growth"
    else:
        convention = convention.split("; LTM")[0]
    convention += ". Amounts in millions. Margins and growth shown as percentages."
    return {"data": data, "layout": layout, "results": rows, "metrics": selected, "currency": ccy,
            "source_provider": provider, "accounting_standard": report["accounting_standard"], "period": period,
            "convention": convention, "sources": report["sources"], "as_of": rows[-1]["period_ending"], "notes": notes}
