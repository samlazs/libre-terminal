"""Market Scatter: dated local price returns against Yahoo Finance key statistics."""

from __future__ import annotations

import datetime as dt
import re
from statistics import median

import composite as C

UNIVERSES = {
    "megacaps": ("U.S. megacaps (sample)", "AAPL,MSFT,NVDA,GOOGL,AMZN,META,AVGO,TSLA,BRK-B,LLY,JPM,WMT"),
    "semis": ("Semiconductors (sample)", "NVDA,AVGO,AMD,QCOM,TXN,MU,INTC,ADI,AMAT,LRCX,KLAC,MRVL"),
    "software": ("Software (sample)", "MSFT,ORCL,CRM,ADBE,NOW,INTU,PANW,SNOW,CRWD,WDAY"),
    "healthcare": ("Health care (sample)", "LLY,UNH,JNJ,ABBV,MRK,TMO,ABT,ISRG,AMGN,DHR"),
}
HORIZONS = {"m1": "1M", "m3": "3M", "ytd": "YTD", "y1": "1Y"}
METRICS = {
    "pe": "P/E (TTM)", "fwd_pe": "Forward P/E", "ev_ebitda": "EV/EBITDA",
    "rev_growth": "Revenue growth (quarterly YoY)", "op_margin": "Operating margin (TTM)",
    "net_margin": "Net margin (TTM)", "roe": "Return on equity (TTM)",
}
MULTIPLES = {"pe", "fwd_pe", "ev_ebitda"}


def _universe(universe, symbols):
    if symbols and str(symbols).strip():
        syms = C._syms(symbols, cap=None)  # validate the entire list before comps applies its peer limit
        if not 2 <= len(syms) <= 20 or any(
            not C.is_security(s) or len(s) > 24 or not re.fullmatch(r"[A-Z0-9]+(?:[-&.][A-Z0-9]+)*", s)
            for s in syms
        ):
            raise C.CompositeError("Enter 2 to 20 distinct equity tickers, separated by commas.", kind="input")
        return "Custom sample", syms
    if universe not in UNIVERSES:
        raise C.CompositeError("Choose a sample universe or enter equity tickers.", kind="input")
    label, tickers = UNIVERSES[universe]
    return label, tickers.split(",")


def static_sources(name=None, p=None):
    p = p or {}
    raw = p.get("symbols")
    if raw and str(raw).strip():
        syms = [s for s in C._syms(raw, cap=20) if C.is_security(s)]
    else:
        tickers = (UNIVERSES.get(p.get("universe") or "megacaps") or ("", ""))[1]
        syms = [s for s in tickers.split(",") if s]
    return [C.yahoo_source(syms, "delayed daily closes, key statistics, company profiles and FX rates")]


def _figure(points, x, y, mx, my):
    # One scale across all sectors. Missing or non-positive market caps draw as hollow circles.
    top = max((r["mcap_usd"] for r in points if (r["mcap_usd"] or 0) > 0), default=1.0)
    highest = max(r[y] for r in points)
    sectors = {}
    for row in points:
        sectors.setdefault(row["sector"], []).append(row)
    traces = []
    yfmt = "%{y:,.1f}x" if y in MULTIPLES else "%{y:.1%}"
    for i, (sector, rows) in enumerate(sorted(sectors.items())):
        color = C.PALETTE[i % len(C.PALETTE)]
        for hollow in (False, True):
            group = [r for r in rows if (r["mcap_usd"] is None or r["mcap_usd"] <= 0) == hollow]
            if not group:
                continue
            marker = {"color": color, "opacity": 0.75, "line": {"width": 1, "color": color}}
            if hollow:
                marker.update(symbol="circle-open", size=12)
            else:
                marker.update(size=[r["mcap_usd"] for r in group], sizemode="area", sizeref=2 * top / 46**2, sizemin=6)
            traces.append({
                "type": "scatter", "mode": "markers+text", "name": sector, "legendgroup": sector,
                "showlegend": not hollow or len(group) == len(rows), "marker": marker,
                "x": [r["price_return"] for r in group], "y": [r[y] for r in group],
                "text": [r["symbol"] for r in group],
                "textposition": ["bottom center" if r[y] == highest else "top center" for r in group],
                "textfont": {"size": 10, "color": C.INK["text2"]},
                "customdata": [[r["symbol"], r["as_of"], r["mcap_usd"]] for r in group],
                "hovertemplate": "<b>%{text}</b> · %{customdata[1]}<br>" + HORIZONS[x] + " price return %{x:.1%}<br>"
                                 + METRICS[y] + " " + yfmt + "<br>"
                                 + ("Market cap unavailable" if hollow else "Market cap $%{customdata[2]:,.1f}bn")
                                 + "<extra>%{fullData.name}</extra>",
            })
    layout = C._layout(len(sectors) > 1, hovermode="closest", meta={"clickParam": "__open"})
    layout["xaxis"].update(title={"text": HORIZONS[x] + " price return (local currency)"}, tickformat=".1%")
    layout["yaxis"].update(title={"text": METRICS[y]}, zeroline=False,
                           **({"ticksuffix": "x"} if y in MULTIPLES else {"tickformat": ".1%"}))
    line = {"color": C.INK["muted"], "width": 1, "dash": "dash"}
    layout["shapes"] = [
        dict(type="line", xref="x", yref="paper", x0=mx, x1=mx, y0=0, y1=1, line=line, layer="below"),
        dict(type="line", xref="paper", yref="y", x0=0, x1=1, y0=my, y1=my, line=line, layer="below"),
    ]
    shown = f"{my:,.1f}x" if y in MULTIPLES else f"{my:.1%}"
    layout["annotations"] = [C._note(f"Medians ({len(points)} plotted) · {mx:.1%} / {shown}")]
    return traces, layout


def market_scatter(universe="megacaps", symbols=None, x="m3", y="fwd_pe", **_):
    """Pair each ticker's local price return with one fundamental metric, retaining omitted rows in the table."""
    if x not in HORIZONS or y not in METRICS:
        raise C.CompositeError("Choose a return horizon and a supported fundamental metric.", kind="input")
    label, syms = _universe(universe, symbols)
    if symbols and str(symbols).strip():
        # A fund can have valid ticker syntax and price history. Reuse the quote cache shared with comps.
        meta = C._meta(syms)
        non_equities = C.TYPE_NAMES.keys() - {"equity"}
        other = [s for s in syms if (meta.get(s) or {}).get("type") in non_equities]
        if other:
            raise C.CompositeError("Choose equity tickers. Yahoo identifies other instruments for " + ", ".join(other) + ".", kind="input")
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        f_hist = ex.submit(C.history, syms, dt.date.today() - dt.timedelta(days=410))
        f_comps = ex.submit(C.comps, symbol=syms[0], peers=",".join(syms[1:]))
        hist = f_hist.result()
        got = f_comps.result()
    metrics = {r["symbol"]: r for r in got["results"] if not r.get("_pin")}
    sectors = got.get("peer_sectors") or {}
    newest = max((hist[s][-1][0] for s in syms if hist.get(s)), default=None)
    cutoff = (dt.date.fromisoformat(newest) - dt.timedelta(days=C.STALE_ROW_DAYS)).isoformat() if newest else None
    rows, points = [], []
    for s in syms:
        m = metrics.get(s, {})
        bars = hist.get(s) or []
        date = bars[-1][0] if bars else None
        why = [m["note"]] if m.get("note") else []
        ret = C.num(C._ret(bars, HORIZONS[x]))
        if date and date < cutoff:
            why.append(f"stale price on {date} (more than {C.STALE_ROW_DAYS} days behind the sample)")
            ret = None
        elif ret is None:
            why.append(f"missing prices for {HORIZONS[x]} return")
        row = {"symbol": s, "name": m.get("name") or s, "sector": (sectors.get(s) or {}).get("sector") or "Other",
               "currency": m.get("currency"), "as_of": date, "price_return": round(ret, 12) if ret is not None else None,
               **{k: C.num(m.get(k)) for k in METRICS}, "mcap_usd": C.num(m.get("mcap_usd"))}
        if row[y] is None:
            why.append("missing " + METRICS[y])
        if ret is not None and row[y] is not None:
            points.append(row)
            if row["mcap_usd"] is None or row["mcap_usd"] <= 0:
                why.append("market cap unavailable (hollow marker)")
        row["note"] = "; ".join(why) or None
        rows.append(row)
    if len(points) < 2:
        raise C.CompositeError(f"At least two stocks need both a recent {HORIZONS[x]} price return and {METRICS[y]}. "
                               "Try another metric or sample.", kind="not_covered")
    mx, my = median(r["price_return"] for r in points), median(r[y] for r in points)
    data, layout = _figure(points, x, y, mx, my)
    return {
        "data": data, "layout": layout, "results": rows, "universe": label, "x": x, "y": y, "median_x": mx, "median_y": my,
        "as_of": max(r["as_of"] for r in points), "sources": static_sources(p={"universe": universe, "symbols": symbols}),
        "convention": f"{HORIZONS[x]} local-currency price return only, excluding dividends and FX effects.",
        "notes": [f"{label} · {len(points)} of {len(rows)} stocks plotted. Dashed lines show medians of plotted pairs only.",
                  "Bubble area shows market cap in USD billions at the latest exchange rate. Hollow circles lack a market cap.",
                  "Dates refer to prices. Yahoo Finance key statistics on the Y-axis are undated."],
    }
