"""Comparison chart of Yahoo symbols, FRED series and daily sovereign yields."""

from __future__ import annotations

import datetime as dt
import re

import composite as C
from redact import redact

from ..core.comparison import Observation, compare as compare_point
from ..rates import yield_chart as Y
from . import cboe

CHART_VIEWS = {"price", "pct", "ratio", "spread", "indicative", "dd"}


NO_DRAWDOWN = "Drawdown is shown for prices only (not for yields or FRED series)."
VOL_INDICES = {"^VIX", "^VXN", "^VXD", "^VVIX", "^MOVE", "^VSTOXX"}


def _energy_delivery(symbol):
    """NYMEX month codes identify delivery, not the (often earlier) last trading day."""
    match = re.fullmatch(r"(CL|NG|RB|HO)([FGHJKMNQUVXZ])([0-9]{2})(?:\.NYM)?", symbol)
    if not match:
        return None
    root, code, year = match.groups()
    month = "FGHJKMNQUVXZ".index(code) + 1
    return root, f"20{year}-{month:02d}"


def _spread_unit(sym, meta):
    if C.is_yield(sym):
        return "yield_pct"
    if sym in C.FUTURES_UNITS:
        return C.FUTURES_UNITS[sym]
    if sym.startswith("FRED:"):
        return ""
    if sym in VOL_INDICES:
        return "vol pts"
    cur = (meta.get(sym) or {}).get("currency") or ""
    if sym.startswith("^"):
        return f"{cur} index points" if cur else ""
    return cur


def _clean_comp_error(err: str) -> str:
    txt = redact(str(err or ""))
    txt = re.sub(r"\s+\bfrom\s+https?://\S+", "", txt, flags=re.I)
    txt = re.sub(r"\s*\(?https?://[^\s)]+\)?", "", txt, flags=re.I)
    txt = re.sub(r"\s+", " ", txt).strip(" .:")
    if len(txt) > 80:
        txt = txt[:79].rstrip() + "…"
    return txt


RETURN_VIEWS = ("pct", "dd")             # the views basis=total applies to (a price or ratio chart stays on prices)


def _total_rows(rows):
    """OHLC rows with the close replaced by the total-return level (distributions reinvested, core/series.total_return)."""
    divs = {r[0]: r[6] for r in rows if len(r) > 6 and r[6]}
    if not divs:
        return rows
    tr = dict(C.total_return([(r[0], r[4]) for r in rows], divs))
    return [r[:4] + [tr.get(r[0], r[4])] + r[5:] for r in rows]


NOTE_LINE = 0.045            # height of one line of the chart's own text, as a share of the plot


def chart(symbol="^GSPC", compare=None, view="price", period="1Y", studies="candles,volume,ma50,ma200", shade=None, basis="price", source="official", **_):
    """Price chart for any Yahoo symbol, FRED series or sovereign yield (YIELD:US10Y): candles + volume + moving averages, overlays, % change, ratio or spread,
    drawdown from the running high, log scale, optional U.S. recession shading. basis=total: the % change and drawdown
    views use total return (distributions reinvested) for stocks and funds; the answer's `basis` says which was used.
    source is for YIELD: symbols: "official" reads official daily closes only. "auto", which the card sends, draws CNBC's
    daily market bars where they cover the range and gives its last quote apart (rates/yield_chart.py)."""
    asked = str(basis or "price").strip().lower()
    source = str(source or "official").strip().lower()
    if source not in ("auto", "official"):
        raise C.CompositeError(f"Unknown source {source!r}: auto or official.", kind="input")
    if asked not in ("price", "total"):
        raise C.CompositeError(f"Unknown basis {basis!r}: price or total.", kind="input")
    main = (C._syms(symbol, 1) or ["^GSPC"])[0]
    others = [c for c in C._syms(compare, 7) if c != main]
    view = str(view or "price").lower()
    view = view if view in CHART_VIEWS else "price"
    period = str(period or "1Y").upper()
    st = {s.lower() for s in C._split(studies)}
    log = "log" in st and view != "dd"
    indicative = view == "indicative"
    if indicative:
        view = "spread"
    if view in ("ratio", "spread") and not others:
        raise C.CompositeError("Type a second symbol in 'Compare with' to plot a ratio or a spread.")
    delivery = None
    if view == "spread":
        near, far = _energy_delivery(main), _energy_delivery(others[0])
        if near or far:
            if not near or not far or near[0] != far[0] or near[1] >= far[1]:
                raise C.CompositeError("Use two NYMEX deliveries of the same contract, nearer first (e.g. CLG27 and CLH27).", kind="input")
            delivery = near, far
            main = main.split(".")[0] + ".NYM"
            others[0] = others[0].split(".")[0] + ".NYM"
    yields = [s for s in [main] + others if Y.is_yield_symbol(s)]
    extra = len(others) > 1
    if yields and view in ("ratio", "spread"):
        others = others[:1]                      # the only leg used: another yield must not decide its source
        yields = [s for s in yields if s in (main, others[0])]
    if view == "dd" and len(yields) > len(others):
        raise C.CompositeError(NO_DRAWDOWN, kind="input")       # before any source is asked
    for s in yields if view in ("ratio", "spread") else [main] if main in yields else []:
        Y.parse(s)
    today = C._today()
    # Weekly labels can conceal closes from different days. Contract spreads and yields use daily bars even on Max.
    weekly = period == "MAX" and not delivery and not yields
    start = C.horizon_date(today, period) if period != "MAX" else dt.date.fromisoformat(Y.FIRST_DAY) if yields else dt.date(1970, 1, 1)
    want_ma = view not in ("pct", "dd") and bool({"ma50", "ma200"} & st)
    lead = 0 if weekly else 420 if (want_ma and "ma200" in st) else 120 if want_ma else 10
    fetch_start = (start - dt.timedelta(days=lead)).isoformat()
    iso = start.isoformat()

    def load(s):
        if s.startswith("FRED:"):
            return [[d, None, None, None, v, None] for d, v in C._fred_points(s[5:], fetch_start)]
        return C._ohlc(s, max(fetch_start, "1970-01-01") if yields else fetch_start, "1W" if weekly else "1d")

    series, errors, main_err = {}, [], None
    lines, refused, markets, yield_notes = {}, {}, {}, []
    beside = {"market" if s in C.YIELD_SYMBOLS else "official" for s in [main] + others if s not in yields and C.is_yield(s)}
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {s: ex.submit(load, s) for s in [main] + others if s not in yields}
        if yields:
            lines, refused, markets, yield_notes = Y.chart_yields(yields, iso, fetch_start, source, same_kind=view in ("ratio", "spread"), beside=beside)
            series.update({s: line.rows for s, line in lines.items()})
        for s in [main] + others:
            try:
                if s in refused:
                    raise refused[s]
                if s in futs:
                    series[s] = futs[s].result()
            except C.CompositeError as e:
                errors.append(str(e) if s in refused and Y.short_name(s) in str(e) else f"{s}: {e}")
                if s == main:
                    main_err = e
    if not series.get(main):
        raise C.CompositeError("; ".join(errors) or f"No observations for {main}.",
                               kind=getattr(main_err, "kind", None),
                               retry_after=getattr(main_err, "retry_after", None))
    if view in ("ratio", "spread") and not series.get(others[0]):
        why = refused.get(others[0])
        raise C.CompositeError(f"Could not load a comparison symbol to plot a {view} against {main}." + (f" {why}" if why else ""),
                               kind=getattr(why, "kind", None), retry_after=getattr(why, "retry_after", None))
    others = [s for s in others if series.get(s)]
    comparison_unit = ""
    unit = "weeks" if weekly else "days"
    traces, table, notes = [], {}, []
    yref = {}

    def regular(dates):
        """True when the points are daily bars (weekly bars for MAX), so an n-point average is an n-day (n-week) one: the
        median gap is at most 3 days (5 to 10 days for weekly). FRED series come at their own frequency, never
        resampled: a monthly series, or a daily one on the weekly MAX chart, gets no average."""
        ds = sorted({str(d)[:10] for d in dates})
        if len(ds) < 3:
            return False
        try:
            gaps = sorted((dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days for a, b in zip(ds, ds[1:]))
        except ValueError:
            return False
        med = gaps[len(gaps) // 2]
        return 5 <= med <= 10 if weekly else med <= 3

    def window(rows):
        return [r for r in rows if iso <= r[0] <= today.isoformat()]

    def add_mas(dates_all, vals_all, label):
        if not {"ma50", "ma200"} & st:
            return
        if not regular(dates_all):
            notes.append(f"No moving averages for {label}: not a {'weekly' if weekly else 'daily'} series")
            return
        short = []
        for key, n, color in (("ma50", 50, "#c98500"), ("ma200", 200, "#9085e9")):
            if key not in st:
                continue
            ma = C._sma(vals_all, n)
            pts = [(d, m) for d, m in zip(dates_all, ma) if iso <= d <= today.isoformat() and m is not None]
            if not pts:
                continue
            name = f"{n}-{unit[:-1]} avg"
            if yields and period != "MAX" and (dt.date.fromisoformat(pts[0][0]) - start).days > Y.EDGE_DAYS:
                short.append(f"{n}-{unit[:-1]} average from {pts[0][0]}")       # no bars before the range to start it with
            traces.append({"type": "scatter", "mode": "lines", "name": name, "x": [p[0] for p in pts], "y": [round(p[1], 6) for p in pts],
                           "line": {"width": 1.4, "color": color}, "hovertemplate": "%{y:,.4~f}<extra>" + name + "</extra>"})
            for d, m in pts:
                table.setdefault(d, {"date": d})[col(label, f"{n}{unit[0]} avg")] = round(m, 6)
        notes.extend(short)

    basis = "total" if asked == "total" and view in RETURN_VIEWS else "price"
    if basis == "total" and len(lines) == len(series):
        basis = "price"
        notes.append("Yields have no total return")
    elif basis == "total":
        price_only = [s for s in [main] + others if s.startswith("FRED:") or C.is_yield(s) or not C.is_security(s)]
        series = {s: (rows if s in price_only else _total_rows(rows)) for s, rows in series.items()}
        notes.append("Total return (distributions reinvested)" + (f"; price only (no distributions): {', '.join(price_only)}" if price_only else ""))
    elif asked == "total":
        notes.append("Prices: total return applies to the % change and drawdown views")
    joined = [s for s in series if s.upper().endswith("=F")]
    if joined:                                       # the boards' changes are of one contract (contracts.py); a picture of years is of the front month's price
        notes.append(f"{', '.join(joined)}: price of the front month, which jumps where one contract follows another")
    bounds = {}
    for s, bars in series.items():
        pts = window(bars)
        bounds[s] = {"requested_start": iso, "requested_end": today.isoformat(), "count": len(pts),
                     "base": pts[0][0] if pts else None, "end": pts[-1][0] if pts else None}
        if not pts and bars:
            msg = f"{s}: Last seen {bars[-1][0]} · outside range"
            if s == main:
                raise C.CompositeError(msg, kind="not_covered")
            notes.append(msg)
        elif len(pts) == 1:
            notes.append(f"{s} {pts[0][0]}: Need two prices")
    if view in ("ratio", "spread") and not bounds[others[0]]["count"]:
        raise C.CompositeError("No common prices in this range.", kind="not_covered")
    others = [s for s in others if bounds[s]["count"]]
    main_rows = series[main]

    def shown(s):
        """A yield is named with its source and convention, since the same tenor differs by tens of basis points."""
        return f"{lines[s].name} · {lines[s].label}" if s in lines else s

    def col(s, what):
        """A table column's name: a yield says its unit."""
        return f"{lines[s].name} {what} %" if s in lines else f"{s} {what}"

    if view == "price":
        rows = window(main_rows)
        pct = "%" if main in lines else ""           # every yield is in percent
        whole = [r for r in rows if r[1] is not None and r[2] is not None and r[3] is not None]
        # a few market sessions keep only their close (rates/cnbc.py): drawn as points between the candles, never as flat candles
        has_ohlc = len(whole) == len(rows) or main in lines and len(whole) > len(rows) / 2
        if "candles" in st and has_ohlc and len(rows) > 1:
            traces.append({"type": "candlestick", "name": shown(main), "x": [r[0] for r in whole], "open": [r[1] for r in whole], "high": [r[2] for r in whole],
                           "low": [r[3] for r in whole], "close": [r[4] for r in whole],
                           "increasing": {"line": {"color": C.UP, "width": 1}, "fillcolor": C.UP}, "decreasing": {"line": {"color": C.DOWN, "width": 1}, "fillcolor": C.DOWN}})
            alone = [r for r in rows if len(whole) < len(rows) and None in r[1:4]]
            if alone:
                traces.append({"type": "scatter", "mode": "markers", "name": f"{lines[main].name} close only", "showlegend": False, "x": [r[0] for r in alone], "y": [r[4] for r in alone],
                               "marker": {"size": 5, "color": C.PALETTE[0]}, "hovertemplate": "%{y:,.4~f}%<extra>" + lines[main].name + " close only</extra>"})
        else:
            traces.append({"type": "scatter", "mode": "lines", "name": shown(main), "x": [r[0] for r in rows], "y": [r[4] for r in rows],
                           "line": {"width": 2, "color": C.PALETTE[0]}, "hovertemplate": "%{y:,.4~f}" + pct + "<extra>" + main + "</extra>"})
        for r in rows:
            row = table.setdefault(r[0], {"date": r[0]})
            if has_ohlc:
                row.update({col(main, "open"): r[1], col(main, "high"): r[2], col(main, "low"): r[3]})
            row[col(main, "close")] = r[4]
            if r[5] is not None:
                row[f"{main} volume"] = r[5]
        add_mas([r[0] for r in main_rows], [r[4] for r in main_rows], main)
        for i, s in enumerate(others):
            pts = window(series[s])
            same = main in lines and s in lines          # two yields share the left axis: their levels compare
            tr = {"type": "scatter", "mode": "lines", "name": shown(s) + ("" if same else " (right)"), "x": [r[0] for r in pts], "y": [r[4] for r in pts],
                  "line": {"width": 1.6, "color": C.PALETTE[(i + 1) % len(C.PALETTE)]}, "hovertemplate": "%{y:,.4~f}" + ("%" if s in lines else "") + "<extra>" + s + "</extra>"}
            traces.append(tr if same else dict(tr, yaxis="y3"))
            for r in pts:
                table.setdefault(r[0], {"date": r[0]})[col(s, "close")] = r[4]
            if not same:
                yref["y3"] = True
        if "volume" in st and any(r[5] for r in rows):
            traces.append({"type": "bar", "name": "Volume", "x": [r[0] for r in rows], "y": [r[5] for r in rows], "yaxis": "y2", "showlegend": False,
                           "marker": {"color": [C.UP if (r[1] is None or r[4] >= r[1]) else C.DOWN for r in rows], "opacity": 0.45},
                           "hovertemplate": "%{y:,.3s}<extra>Volume</extra>"})
            yref["y2"] = True
    elif view == "pct":
        all_y = all(C.is_yield(s) for s in [main] + others)
        windows = {s: window(series[s]) for s in [main] + others}
        comparable = [{r[0] for r in pts} for pts in windows.values() if len(pts) > 1]
        common = sorted(set.intersection(*comparable)) if len(comparable) > 1 else []
        if len(comparable) > 1 and len(common) < 2:
            raise C.CompositeError("Need two prices on common dates inside the range.", kind="not_covered")
        for i, (s, pts) in enumerate(windows.items()):
            if len(pts) == 1:
                d, value = pts[0][0], pts[0][4]
                traces.append({"type": "scatter", "mode": "markers", "name": s, "x": [d], "y": [100 if log else 0],
                               "hovertemplate": f"{value:,.4f} · Need two prices<extra>{s}</extra>"})
                table.setdefault(d, {"date": d})[col(s, "close")] = value
                continue
            if common:
                pts = [r for r in pts if common[0] <= r[0] <= common[-1]]
            elif pts[0][0] > iso and (C.is_yield(s) or (not others and period != "1Y")):
                # Keep the prior close for a non-trading start. One-year price
                # returns use the first close inside the year across Company.
                pts = [r for r in series[s] if r[0] < iso][-1:] + pts
            bounds[s].update(base=pts[0][0], end=pts[-1][0])
            base = pts[0][4]
            if not base and not C.is_yield(s):
                continue
            if C.is_yield(s):                     # a yield moves in basis points, not in percent of itself
                ys = [round((r[4] - base) * 100, 1) + 0.0 for r in pts]
                tr = {"name": f"{shown(s)}  {ys[-1]:+.1f} bp" if s in lines else f"{s}  {ys[-1]:+.0f} bp", "hovertemplate": "%{y:+.0f} bp<extra>" + s + "</extra>"}
                if not all_y:
                    tr["yaxis"] = "y2"
                    yref["y2bp"] = True
                column = Y.short_name(s) + " (bp)"
            else:
                ys = [round((r[4] / base) * 100 if log else (r[4] / base - 1) * 100, 4) for r in pts]
                last = (pts[-1][4] / base - 1) * 100
                tr = {"name": f"{s}  {last:+.1f}%", "hovertemplate": ("%{y:,.1f}" if log else "%{y:+.2f}%") + "<extra>" + s + "</extra>"}
                column = s + (" (start = 100)" if log else " %")
            traces.append(dict({"type": "scatter", "mode": "lines", "x": [r[0] for r in pts], "y": ys, "line": {"width": 2, "color": C.PALETTE[i % len(C.PALETTE)]}}, **tr))
            for r, y in zip(pts, ys):
                table.setdefault(r[0], {"date": r[0]})[column] = y
        if all_y:
            log = False
    elif view == "dd":
        skipped = []
        for i, s in enumerate([main] + others):
            pts = [r for r in window(series[s]) if r[4]]
            if C.is_yield(s) or s.startswith("FRED:") or not pts or min(r[4] for r in pts) <= 0:
                skipped.append(s)                 # a drawdown is a price concept: not for yields or economic series
                continue
            ys = [round(v, 3) for v in C.drawdown([r[4] for r in pts])]
            worst = min(ys)
            at = pts[ys.index(worst)][0]
            tr = {"type": "scatter", "mode": "lines", "name": f"{s}  {ys[-1]:.1f}% (max {worst:.1f}% on {at})", "x": [r[0] for r in pts], "y": ys,
                  "line": {"width": 1.6 if i else 2, "color": C.PALETTE[i % len(C.PALETTE)]}, "hovertemplate": "%{y:.1f}%<extra>" + s + "</extra>"}
            if not others:
                tr.update({"fill": "tozeroy", "fillcolor": "rgba(217,89,38,0.18)"})
            traces.append(tr)
            for r, y in zip(pts, ys):
                table.setdefault(r[0], {"date": r[0]})[s + " drawdown %"] = y
        if not traces:
            raise C.CompositeError(NO_DRAWDOWN, kind="input")
        if skipped:
            notes.append("No drawdown for " + ", ".join(skipped) + " (not a price)")
        notes.append("Drawdown from the running high within the range")
    else:
        other = others[0]
        if delivery:
            root = delivery[0][0]
            units = [C.FUTURES_UNITS[root + "=F"].replace("$", "USD")] * 2
            notes.append(f"{root} {delivery[0][1]} − {delivery[1][1]} · common daily bars")
        elif view == "spread":
            need_meta = [s for s in (main, other) if not s.startswith("FRED:") and not C.is_yield(s)
                         and s not in C.FUTURES_UNITS and s not in VOL_INDICES and (C.is_security(s) or s.startswith("^"))]
            meta = C._meta(need_meta) if need_meta else {}
            units = [_spread_unit(s, meta) for s in (main, other)]
            if not units[0] or units[0] != units[1]:
                raise C.CompositeError("Spread requires matching known units and quote currencies. Use Price to overlay.", kind="input")
        else:
            # A raw quote ratio is explicitly in units of the two named symbols, with no FX conversion.
            units = ["quote", "quote"]
            notes.append("Ratio of quoted levels (no currency conversion)")

        def leg(rows, index):
            extra = {}
            if delivery:
                root, month = delivery[index]
                extra = {"currency": "USD", "series": root, "period": month}
            return {r[0]: Observation(r[4], units[index], r[0], **extra) for r in rows}

        left, right = leg(main_rows, 0), leg(series[other], 1)
        dates_all, vals_all = [], []
        for day in sorted(left.keys() & right.keys()):
            point = compare_point(left[day], right[day], "calendar_spread" if delivery else view)
            if point["status"] == "ok":
                dates_all.append(day)
                vals_all.append(point["value"])
                comparison_unit = point["unit"]
        if not dates_all:
            raise C.CompositeError(f"{main} and {other} have no usable dates in common.")
        a, b = Y.short_name(main), Y.short_name(other)
        name = f"{a} / {b}" if view == "ratio" else f"{a} − {b} ({comparison_unit})"
        if lines:
            yield_notes.insert(0, f"{shown(main)} {'/' if view == 'ratio' else '−'} {shown(other)}")
        if indicative and not delivery:
            latest = compare_point(left[max(left)], right[max(right)], "spread", "indicative")
            if latest["status"] == "indicative":
                first, second = latest["inputDates"]
                notes.append(f"Indicative {latest['value']:+.4g} {latest['unit']} · {a} {first} · {b} {second}")
            elif latest["status"] == "unavailable":
                notes.append("Indicative unavailable (more than one missed weekday or 72 hours)")
        pts = [(d, v) for d, v in zip(dates_all, vals_all) if iso <= d <= today.isoformat()]
        if not pts and delivery:
            raise C.CompositeError("No common delivery contract prices in this range.", kind="not_covered")
        if not pts:
            raise C.CompositeError("No common prices in this range.", kind="not_covered")
        if len(pts) == 1:
            notes.append("Need two prices for a change")
        precision = 4 if delivery else 6   # NYMEX energy quotes use at most four decimal places
        traces.append({"type": "scatter", "mode": "lines", "name": name, "x": [p[0] for p in pts], "y": [round(p[1], precision) for p in pts],
                       "line": {"width": 2, "color": C.PALETTE[0]}, "hovertemplate": "%{y:,.4~f}<extra>" + name + "</extra>"})
        for d, v in pts:
            table.setdefault(d, {"date": d})[name] = round(v, precision)
            if delivery:
                table[d].update({main: round(left[d].value, precision), other: round(right[d].value, precision)})
        add_mas(dates_all, vals_all, name)
        if extra:
            notes.append(f"{view.title()} uses the first comparison symbol only ({other}).")
        if view == "spread" and log:
            log = False
            notes.append("Log scale is off for a spread.")

    for trace in traces:
        if trace.get("mode") == "lines" and len(trace.get("x", [])) == 1:
            trace["mode"] = "markers"
    # the legend names a yield's source and convention, also when it is alone
    lay = C._layout(bool(yields) or len([t for t in traces if t.get("showlegend") is not False]) > 1)
    lay["xaxis"]["rangeslider"] = {"visible": False}
    lay["xaxis"]["type"] = "date"
    if view == "pct":
        all_y = all(C.is_yield(s) for s in [main] + others)
        lay["yaxis"]["ticksuffix"] = " bp" if all_y else "" if log else "%"
        lay["yaxis"]["zeroline"] = not log
        if yref.get("y2bp"):
            lay["yaxis2"] = {"overlaying": "y", "side": "right", "ticksuffix": " bp", "showgrid": False, "zeroline": False, "automargin": True}
            lay["margin"]["r"] = 52
    if view == "spread":
        lay["yaxis"]["ticksuffix"] = " " + comparison_unit
    if view == "dd":
        lay["yaxis"]["ticksuffix"] = "%"
        lay["yaxis"]["zeroline"] = True
    if view == "price" and main in lines:
        lay["yaxis"]["ticksuffix"] = "%"
    if log and yields and any(y is not None and y <= 0 for t in traces if t.get("yaxis") != "y2" for y in (t.get("y") or t.get("low") or [])):
        log = False
        notes.append("Log scale is off: a yield is zero or negative in this range.")
    if log:
        lay["yaxis"]["type"] = "log"
    if yref.get("y2"):
        lay["yaxis"]["domain"] = [0.24, 1]
        lay["yaxis2"] = {"domain": [0, 0.18], "showgrid": False, "zeroline": False, "tickformat": "~s", "nticks": 3, "linecolor": "rgba(0,0,0,0)", "automargin": True}
    if yref.get("y3"):
        lay["yaxis3"] = {"overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True, "linecolor": "rgba(0,0,0,0)", "type": "log" if log else "linear"}
        lay["margin"]["r"] = 52
    all_syms = [main] + others
    # hide weekends only when no series trades on them (Tadawul, Kuwait, Egypt and crypto do)
    weekend_bars = any(dt.date.fromisoformat(r[0][:10]).weekday() >= 5 for s in all_syms for r in window(series[s]))
    if not weekly and period in ("1M", "3M", "6M", "YTD", "1Y") and not weekend_bars and not any(s.startswith("FRED:") for s in all_syms):
        lay["xaxis"]["rangebreaks"] = [{"bounds": ["sat", "mon"]}]
    if errors:
        cleaned = "; ".join(c for c in (_clean_comp_error(e) for e in errors) if c)
        msg = "Could not load comparison: " + (cleaned or "unavailable")
        if len(msg) > 180:
            msg = msg[:179].rstrip() + "…"
        notes.append(msg)
    if weekly:
        notes.append("Weekly bars")
    # CNBC's last quotes stand beside the lines and enter no figure of them
    quotes = {s: markets[s] for s in all_syms if s in markets and markets[s].quote} if view in ("price", "pct") else {}
    text = [Y.quote_line(lines[s].name, m) for s, m in list(quotes.items())[:3]] + yield_notes[:3] + ([" · ".join(notes)] if notes else [])
    if text:
        lay["annotations"] = [dict(C._note("<br>".join(text)), y=1, yanchor="top", align="right")]
        if yields:                               # several lines of text: a band of their own above the lines, never over them
            lay["annotations"][0]["name"] = "band"
            for axis in [v for k, v in lay.items() if k.startswith("yaxis") and v.get("domain", [0, 1])[1] == 1]:
                axis["domain"] = [axis.get("domain", [0, 1])[0], 1 - NOTE_LINE * len(text)]
    yahoo = [s for s in all_syms if not s.startswith("FRED:") and s not in lines]
    used = (cboe.sources(yahoo) if yahoo else []) + [C.series_source(s[5:]) for s in all_syms if s.startswith("FRED:")] \
        + [x for s in all_syms if s in lines for x in lines[s].sources]
    if any(lines[s].official for s in quotes):
        used += [x for s in quotes for x in Y.sources_for(s, "auto")[:1]]
    if str(shade or "").lower() == "rec":
        xs = [x for t in traces for x in (t.get("x") or [])]
        if xs:
            used += C.add_recession_shading(lay, min(xs), max(xs))
    out = {"data": traces, "layout": lay, "bounds": bounds, "results": [table[d] for d in sorted(table, reverse=True)], "sources": C.uniq_sources(used), "basis": basis}
    if yields:
        out["notes"] = list(dict.fromkeys(yield_notes))
    if quotes:
        out["quotes"] = [Y.quote_row(lines[s].name, m) for s, m in quotes.items()]
        drawn = C.newest_date(d for d in table)
        as_of = C.newest_date([drawn, *(m.quote.observation.date for m in quotes.values())])
        out["as_of"] = as_of and C._contract.reader_date(as_of) or as_of
        official = C.newest_date(lines[s].rows[-1][0] for s in lines if lines[s].official)
        newest = official or C.newest_date(line.rows[-1][0] for line in lines.values())
        if newest and newest < out["as_of"][:10]:              # a fresher quote must not date the line
            out["yield_as_of"] = newest
            if official:
                out["notes"].append(f"Newest official yield: {official}")
        # each market line by itself: a current line must not hide one that stopped
        out["notes"] += [f"{lines[s].name}: newest CNBC daily bar {lines[s].rows[-1][0]}" for s, m in quotes.items()
                         if not lines[s].official and lines[s].rows[-1][0] < m.quote.observation.date]
    return out
