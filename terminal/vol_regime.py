"""Daily Cboe spot volatility slopes, tail indicators, implied correlation and dispersion, and cross-asset volatility."""

import csv
import datetime as dt
import io

import composite as C

BASE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/"
SYMBOLS = {"term": ("VIX", "VIX3M", "VIX9D", "VIX6M"), "tail": ("VVIX", "SKEW"),
           "correlation": ("COR1M", "COR3M", "DSPX", "VIXEQ"), "assets": ("VXTLT", "VXEEM")}
RATIOS = (("VIX", "VIX3M"), ("VIX9D", "VIX"), ("VIX3M", "VIX6M"))
# Cboe's method sets DSPX to 0 when index variance exceeds that of its stocks: a value (published 2018-02-08). Any other index at 0 is a bad file.
CAN_BE_ZERO = {"DSPX"}
# What each index of the level views measures (Cboe index pages)
MEANS = {
    ("COR1M", "COR3M"): "COR1M and COR3M are the average correlation of the largest S&P 500 stocks that option prices imply over one and three months (100 = all move together).",
    ("DSPX",): "DSPX is the 30-day dispersion of S&P 500 stocks that options imply, in volatility points: high when stocks are expected to part ways. "
               "Cboe sets it to 0 when the index's variance exceeds the weighted average of its stocks; it published 0 on 2018-02-08.",
    ("VIXEQ",): "VIXEQ is the average 30-day implied volatility of single S&P 500 stocks, before the diversification that makes the VIX lower.",
    ("VXTLT",): "VXTLT is the 30-day implied volatility of the price of the TLT fund (Treasuries of 20 years and more), in percent a year, not basis points of yield.",
    ("VXEEM",): "VXEEM is the 30-day implied volatility of emerging-market stocks, from options on the EEM fund.",
}


def static_sources(name, params=None):
    view = (params or {}).get("view")
    view = view if view in SYMBOLS else "term"
    return [C.src("Cboe", f"{symbol} daily closes", f"{BASE}{symbol}_History.csv") for symbol in SYMBOLS[view]]


def _closes(symbol):
    text = C.fetch(f"{BASE}{symbol}_History.csv", parse="text")
    reader = csv.reader(io.StringIO(text.lstrip("\ufeff")), strict=True)
    prices = {}
    try:
        header = [field.strip().upper() for field in next(reader, [])]
        # The four term indices publish OHLC. VVIX and SKEW label the value with the index symbol.
        if not header or header[0] != "DATE" or len(set(header)) != len(header):
            raise ValueError
        column = header.index("CLOSE") if "CLOSE" in header else header.index(symbol)
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError
            date = row[0].strip()
            if len(date) != 10:
                raise ValueError
            if date[2] == date[5] == "/":
                date = f"{date[6:]}-{date[:2]}-{date[3:5]}"
            if dt.date.fromisoformat(date).isoformat() != date:
                raise ValueError
            value = C.num(row[column])
            if value is None or value < 0 or (value == 0 and symbol not in CAN_BE_ZERO) or date in prices:
                raise ValueError
            prices[date] = value
        if not prices:
            raise ValueError
    except (csv.Error, ValueError, OverflowError):
        raise C.CompositeError(f"Cboe returned an invalid or empty {symbol} history.", kind="upstream") from None
    return prices


def _download(view):
    prices = {}
    with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {name: pool.submit(_closes, name) for name in SYMBOLS[view]}
        # Record failures on the cache caller's thread so partial results never reach disk.
        for name, future in futures.items():
            try:
                prices[name] = future.result()
            except C.CompositeError as e:
                C.partial_from(e, f"Cboe {name}")

    latest = {name: max(values) for name, values in prices.items()}
    if latest:
        last = max(latest.values())
        C.note_partial([f"Cboe {name} for {last}" for name, date in latest.items() if date < last])

    series = prices
    if view == "term":
        series = {}
        for a, b in RATIOS:
            if a not in prices or b not in prices:
                continue
            ratio = {d: value / prices[b][d] for d, value in prices[a].items() if d in prices[b]}
            if ratio:
                series[f"{a}/{b}"] = ratio
            else:
                C.note_partial([f"overlapping Cboe {a}/{b} closes"])
    if not series:
        raise C.CompositeError(f"No usable Cboe {view} history.", kind="upstream")
    return series


def vol_regime(view="term", range="5Y", **_):
    if view not in SYMBOLS:
        raise C.CompositeError(f"Choose {', '.join(SYMBOLS)} for Cboe volatility.", kind="input")
    rng = str(range).upper()
    if rng not in C.DAILY_RANGES:
        raise C.CompositeError("Choose a range of 1Y, 3Y, 5Y, 10Y or MAX.", kind="input")
    term = view == "term"
    series = C.cached_disk(f"vol_regime_{view}", 6 * 3600, lambda: _download(view))
    ends = {max(values) for values in series.values()}
    last = max(ends)
    start = "" if rng == "MAX" else C.horizon_date(dt.date.fromisoformat(last), rng).isoformat()
    layout = C._layout(True)
    traces, labels, summary, units = [], [], {}, {}
    digits = 3 if term else 2
    names = [f"{a}/{b}" for a, b in RATIOS] if term else SYMBOLS[view]
    for i, name in enumerate(names):
        values = series.get(name, {})
        dates = sorted(d for d in values if d >= start)
        if not dates:
            continue
        key = name.lower().replace("/", "_")
        level = values[dates[-1]]
        summary[key] = round(level, digits)
        units[key] = "ratio" if term else "index"
        label = f"{name} {level:.{digits}f}"
        if not term or i == 0:
            rank = 100 * sum(v <= level for v in values.values()) / len(values)
            summary[key + "_pct"] = round(rank, 1)
            units[key + "_pct"] = "pct"
            label += f" (rank {rank:.1f}%)"
        if name == "VIX/VIX3M":
            regime = "Backwardation" if level > 1 else "Contango" if level < 1 else "Flat"
            summary["regime"] = regime
            units["regime"] = "text"
            label = f"{regime} | {label}"
        if len(ends) > 1 or not labels:
            label = f"{dates[-1]} | {label}"
        labels.append(label)
        traces.append({"type": "scatter", "mode": "lines" if len(dates) > 1 else "markers", "name": name,
                       "x": dates, "y": [round(values[d], digits) for d in dates],
                       "line": {"color": C.PALETTE[i], "width": 2 if i == 0 else 1.5},
                       "hovertemplate": "%{y:." + str(digits) + "f}<extra>" + name + "</extra>"})

    if term:
        layout["yaxis"]["title"] = {"text": "Spot index ratio"}
        layout["shapes"] = [{"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": 1, "y1": 1,
                             "line": {"color": C.INK["text2"], "width": 1, "dash": "dash"}}]
        note = labels[0]
        if len(labels) > 1:
            note += "<br>" + " | ".join(labels[1:])
        convention = ("Same-day spot index ratios, distinct from tradable VX futures carry. "
                      "VIX/VIX3M above 1 indicates backwardation, below 1 contango.")
    elif view == "tail":
        for i, trace in enumerate(traces):
            color = trace["line"]["color"]
            if i:
                trace["yaxis"] = "y2"
                layout["margin"]["r"] = 48
                layout["yaxis2"] = {"overlaying": "y", "side": "right", "showgrid": False,
                                    "zeroline": False, "automargin": True}
            axis = layout["yaxis2" if i else "yaxis"]
            axis["title"] = {"text": trace["name"], "font": {"color": color}}
            axis["tickfont"] = {"color": color}
        note = " | ".join(labels)
        convention = "Index points."
        if len(traces) == 2:
            convention += " VVIX on the left axis and SKEW on the right."
    else:
        layout["yaxis"]["title"] = {"text": "Index points"}
        note = "<br>".join(" | ".join(pair) for pair in (labels[:2], labels[2:]) if pair)
        drawn = {t["name"] for t in traces}
        convention = " ".join(["Index points."] + [text for names, text in MEANS.items() if drawn & set(names)])
    layout["annotations"] = [C._note(note)]
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "as_of": last,
            "sources": static_sources("vol_regime", {"view": view}),
            "convention": convention + " Ranks show the percent of each full history at or below its latest value.",
            "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}
