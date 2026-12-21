"""Daily Cboe spot volatility slopes and tail indicators."""

import csv
import datetime as dt
import io

import composite as C

BASE = "https://cdn.cboe.com/api/global/us_indices/daily_prices/"
SYMBOLS = {"term": ("VIX", "VIX3M", "VIX9D", "VIX6M"), "tail": ("VVIX", "SKEW")}
RATIOS = (("VIX", "VIX3M"), ("VIX9D", "VIX"), ("VIX3M", "VIX6M"))


def static_sources(name, params=None):
    view = "tail" if (params or {}).get("view") == "tail" else "term"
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
            if value is None or value <= 0 or date in prices:
                raise ValueError
            prices[date] = value
        if not prices:
            raise ValueError
    except (csv.Error, ValueError, OverflowError):
        raise C.CompositeError(f"Cboe returned an invalid or empty {symbol} history.", kind="upstream") from None
    return prices


def _download(view):
    symbols = SYMBOLS[view]
    with C.cf.ThreadPoolExecutor(max_workers=4) as pool:
        prices = dict(zip(symbols, pool.map(_closes, symbols)))
    # Publish and cache the set together. During a staggered release retain the last complete snapshot.
    if len({max(series) for series in prices.values()}) != 1:
        raise C.CompositeError("Cboe histories end on different dates. Waiting for a complete release.", kind="upstream")
    if view == "tail":
        return prices
    return {f"{a}/{b}": {d: value / prices[b][d] for d, value in prices[a].items() if d in prices[b]}
            for a, b in RATIOS}


def vol_regime(view="term", range="5Y", **_):
    if view not in ("term", "tail"):
        raise C.CompositeError("Choose term or tail for Cboe volatility.", kind="input")
    rng = str(range).upper()
    if rng not in C.DAILY_RANGES:
        raise C.CompositeError("Choose a range of 1Y, 3Y, 5Y, 10Y or MAX.", kind="input")
    term = view == "term"
    series = C.cached_disk(f"vol_regime_{view}", 6 * 3600, lambda: _download(view))
    last = max(series["VIX/VIX3M" if term else "VVIX"])
    start = "" if rng == "MAX" else C.horizon_date(dt.date.fromisoformat(last), rng).isoformat()
    layout = C._layout(True)
    traces, labels, summary, units = [], [], {}, {}
    digits = 3 if term else 2
    for i, (name, values) in enumerate(series.items()):
        key = name.lower().replace("/", "_")
        level = values[last]
        summary[key] = round(level, digits)
        units[key] = "ratio" if term else "index"
        label = f"{name} {level:.{digits}f}"
        if not term or i == 0:
            rank = 100 * sum(v <= level for v in values.values()) / len(values)
            summary[key + "_pct"] = round(rank, 1)
            units[key + "_pct"] = "pct"
            label += f" (rank {rank:.1f}%)"
        labels.append(label)
        dates = sorted(d for d in values if d >= start)
        traces.append({"type": "scatter", "mode": "lines" if len(dates) > 1 else "markers", "name": name,
                       "x": dates, "y": [round(values[d], digits) for d in dates],
                       "line": {"color": C.PALETTE[i], "width": 2 if i == 0 else 1.5},
                       "hovertemplate": "%{y:." + str(digits) + "f}<extra>" + name + "</extra>"})

    if term:
        slope = series["VIX/VIX3M"][last]
        regime = "Backwardation" if slope > 1 else "Contango" if slope < 1 else "Flat"
        summary["regime"] = regime
        units["regime"] = "text"
        layout["yaxis"]["title"] = {"text": "Spot index ratio"}
        layout["shapes"] = [{"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": 1, "y1": 1,
                             "line": {"color": C.INK["text2"], "width": 1, "dash": "dash"}}]
        note = f"{last} | {regime} | {labels[0]}<br>{labels[1]} | {labels[2]}"
        convention = ("Same-day spot index ratios, distinct from tradable VX futures carry. "
                      "VIX/VIX3M above 1 indicates backwardation, below 1 contango.")
    else:
        traces[1]["yaxis"] = "y2"
        layout["yaxis"]["title"] = {"text": "VVIX", "font": {"color": C.PALETTE[0]}}
        layout["yaxis2"] = {"title": {"text": "SKEW", "font": {"color": C.PALETTE[1]}},
                            "overlaying": "y", "side": "right", "showgrid": False, "zeroline": False, "automargin": True}
        note = f"{last} | {labels[0]} | {labels[1]}"
        convention = "Index points. VVIX on the left axis and SKEW on the right."
    layout["annotations"] = [C._note(note)]
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "as_of": last,
            "sources": static_sources("vol_regime", {"view": view}),
            "convention": convention + " Ranks show the percent of each full history at or below its latest value.",
            "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}
