"""Stablecoin supply, and what the bitcoin and ether networks say, from CoinMetrics' free community API.

/x/stablecoin_supply  USDT + USDC outstanding (SplyCur, tokens at the end of each UTC day) and the net issuance over 30 or 90 days:
                      supply on a day minus supply that many calendar days before. Burned tokens count against new ones.
/x/onchain_history    one measure of one coin by day: MVRV, exchange flows, active addresses, hash rate or issuance.
/x/onchain_metrics    all of them for both coins: the latest day, averages, and where the latest day stands in its own year.

SplyCur counts every token on the chains CoinMetrics follows, the issuer's own unsold stock included, and not every chain is
followed: issuers and other counters give other figures, at times a change of the other sign (checked 2026-12-22). MVRV = market value of the supply / its value at the
price each coin last moved at. Net flow = sent to exchanges - withdrawn from them, by the exchange addresses known today;
CoinMetrics marks flows "flash" (preliminary) and revises them. Hash rate is in TH/s at the source (EH/s here); ether has none since
it stopped being mined on 15 September 2022. Only metrics the free API serves are asked for: CapRealUSD and FeeTotUSD answer 403."""

from __future__ import annotations

import datetime as dt

import composite as C

API = "https://community-api.coinmetrics.io/v4/timeseries/asset-metrics"
TTL = 3 * 3600                      # one new day appears each night (UTC)
LAG = 3                             # days a series may end before the newest one; further behind, the answer says it is missing
STABLE = {"USDT": "2018-01-01", "USDC": "2018-10-01"}
COINS = {"BTC": "Bitcoin", "ETH": "Ether"}
STABLE_METRICS = ("SplyCur", "CapMrktCurUSD")
NETWORK_METRICS = ("CapMVRVCur", "FlowInExUSD", "FlowOutExUSD", "AdrActCnt", "HashRate", "IssTotUSD")
SINCE = "2016-01-01"
# measure -> (name, unit, factor from the source's unit, decimals)
MEASURES = {
    "mvrv": ("MVRV ratio", "x", 1, 2),
    "inflow": ("Exchange inflows", "USD mn", 1e-6, 0),
    "outflow": ("Exchange outflows", "USD mn", 1e-6, 0),
    "netflow": ("Net exchange flow", "USD mn", 1e-6, 0),
    "addresses": ("Active addresses", "thousand", 1e-3, 0),
    "hashrate": ("Hash rate", "EH/s", 1e-6, 0),
    "issuance": ("New coins issued", "USD mn", 1e-6, 1),
}
FIELDS = {"mvrv": "CapMVRVCur", "inflow": "FlowInExUSD", "outflow": "FlowOutExUSD", "addresses": "AdrActCnt", "hashrate": "HashRate", "issuance": "IssTotUSD"}
CHARTS = {"mvrv": "MVRV", "netflow": "Exchange flows", "addresses": "Addresses", "hashrate": "Hash rate", "issuance": "Issuance"}
VIEWS = {"supply": "Supply", "net30": "Net issuance 30D", "net90": "Net issuance 90D"}
LICENCE = "community data, CC BY-NC 4.0"
STABLE_SOURCE = C.src("CoinMetrics", f"USDT and USDC supply and market value, daily ({LICENCE})", "https://docs.coinmetrics.io/asset-metrics/supply/splycur")
NETWORK_SOURCE = C.src("CoinMetrics", f"Bitcoin and ether network data, daily ({LICENCE})", "https://coinmetrics.io/community-network-data/")
FLOW_NOTE = ("Exchange flows are preliminary: CoinMetrics revises them as it identifies addresses, and a very large day can be coins moving to or from wallets of an exchange that it has not identified yet.")


def static_sources(name, params=None):
    return [STABLE_SOURCE if name == "stablecoin_supply" else NETWORK_SOURCE]


# ---------------------------------------------------------------- daily series
def _daily(asset, metrics, since):
    """{metric: {day: value}} of one asset, every day since `since` that the source has."""
    def load():
        got = C.fetch(f"{API}?assets={asset.lower()}&metrics={','.join(metrics)}&frequency=1d&start_time={since}&page_size=10000", parse="json")
        rows = got.get("data") if isinstance(got, dict) else None
        if not isinstance(rows, list) or not rows or got.get("next_page_token"):        # a second page would mean days left out
            raise C.CompositeError(f"CoinMetrics sent no complete daily history for {asset}.", kind="upstream")
        out = {m: {} for m in metrics}
        for r in rows:
            try:
                day = dt.date.fromisoformat(r["time"][:10]).isoformat()
                if r["asset"] != asset.lower():
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise C.CompositeError(f"CoinMetrics sent a daily history that could not be read for {asset}.", kind="upstream") from None
            for m in metrics:
                v = C.num(r.get(m))
                if v is not None and v >= 0:
                    out[m][day] = round(v, 4) if m == "CapMVRVCur" else round(v)
        return C.Partial(out) if _lost(asset, out) else out         # held briefly; which measure, the view says when it shows it
    return C.cached_disk(f"coinmetrics_{asset.lower()}", TTL, load)


def _lost(asset, data):
    """The metrics the source sent no figure of, named for the reader. Ether's hash rate is none of them: it ended in 2022."""
    return [f"CoinMetrics {asset} {m}" for m, s in data.items() if not s and (asset, m) != ("ETH", "HashRate")]


def _behind(data):
    """The metrics of {asset: series} that stopped more than LAG days before the newest of them all, with their last day."""
    ends = {(a, m): max(s) for a, g in data.items() for m, s in g.items() if s and (a, m) != ("ETH", "HashRate")}
    floor = _before(max(ends.values()), LAG) if ends else ""
    return [f"CoinMetrics {a} {m} after {day}" for (a, m), day in ends.items() if day < floor]


def _both(assets, metrics, since):
    """{asset: series}; what did not come is named as missing. Raises when nothing did."""
    def one(asset):
        try:
            return _daily(asset, metrics, since[asset])
        except C.CompositeError as e:
            C.note_partial([f"CoinMetrics {asset}"])          # whatever the reason: the series exists
            return e
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        got = dict(zip(assets, ex.map(one, assets)))
    good = {a: g for a, g in got.items() if not isinstance(g, C.CompositeError)}
    if not good:
        raise next(iter(got.values()))
    C.note_partial([m for a, g in good.items() for m in _lost(a, g)] + _behind(good))
    return good


def _r(v, digits):
    """Rounded, and never minus zero."""
    return round(v, digits) + 0.0


def _before(day, n):
    return (dt.date.fromisoformat(day) - dt.timedelta(days=n)).isoformat()


def change(series, n):
    """{day: value - value n calendar days before}, on the days that have both."""
    return {d: v - series[b] for d, v in series.items() for b in [_before(d, n)] if b in series}


def average(series, day, n):
    """The mean of the n calendar days ending on `day`; None when one is missing."""
    got = [series.get(_before(day, i)) for i in range(n)]
    return None if None in got else sum(got) / n


def rank(series, day, n=365):
    """Percent of the n days ending on `day` at or below its value; None with a day missing."""
    got = [series.get(_before(day, i)) for i in range(n)]
    return None if None in got else 100 * sum(v <= got[0] for v in got) / n


def _range(rng, last):
    rng = str(rng or "").upper()
    if rng not in C.DAILY_RANGES:
        raise C.CompositeError(f"Choose a range: {', '.join(C.DAILY_RANGES)}.", kind="input")
    return rng, "" if rng == "MAX" else C.horizon_date(dt.date.fromisoformat(last), rng).isoformat()


def _line(name, series, start, color, digits, unit, **extra):
    days = sorted(d for d in series if d >= start)
    line = {"color": color, "width": extra.pop("width", 2)}
    return {"type": "scatter", "mode": "lines" if len(days) > 1 else "markers", "name": name, "x": days, "y": [_r(series[d], digits) for d in days], "line": line,
            "hovertemplate": f"%{{y:,.{digits}f}}{unit}<extra>{name}</extra>", **extra}


def _bars(name, series, start, color, digits, unit, **extra):
    days = sorted(d for d in series if d >= start)
    return {"type": "bar", "name": name, "x": days, "y": [_r(series[d], digits) for d in days], "marker": {"color": color, "line": {"width": 0}},
            "hovertemplate": f"%{{y:+,.{digits}f}}{unit}<extra>{name}</extra>", **extra}


def _caption(layout, text):
    """The chart's own line of figures above the curves, in room kept for it: at the bottom right it covered their last days."""
    layout["annotations"] = [{**C._note(text), "name": "band", "y": 1, "yanchor": "top", "align": "right"}]
    layout["yaxis"]["domain"] = [0, round(1 - 0.02 - 0.06 * (1 + text.count("<br>")), 2)]


# ---------------------------------------------------------------- stablecoins
def stablecoin_supply(view="supply", range="3Y", **_):
    view = str(view or "supply").strip().lower()
    if view not in VIEWS:
        raise C.CompositeError(f"Choose a view: {', '.join(VIEWS)}.", kind="input")
    _range(range, "2026-01-01")                   # a bad range is refused before anything is asked for
    data = _both(tuple(STABLE), STABLE_METRICS, STABLE)
    supply = {a: {d: v / 1e9 for d, v in data[a]["SplyCur"].items() if v > 0} for a in data}
    supply = {a: s for a, s in supply.items() if s}
    if not supply:
        raise C.CompositeError("CoinMetrics sent no stablecoin supply.", kind="upstream")
    if len(supply) == len(STABLE):
        supply["Total"] = {d: v + supply["USDC"][d] for d, v in supply["USDT"].items() if d in supply["USDC"]}
    last = max(max(s) for s in supply.values() if s)
    rng, start = _range(range, last)
    summary, units, parts = {}, {}, []
    for a, s in supply.items():
        if not s:
            continue
        day, key = max(s), a.lower()
        summary[f"{key}_bn"], units[f"{key}_bn"] = round(s[day], 3), "count"
        if day < last:
            summary[f"{key}_as_of"], units[f"{key}_as_of"] = day, "date"
        text = f"{a} {s[day]:,.1f} bn"
        moves = {n: change(s, n).get(day) for n in (30, 90)}
        for n, v in moves.items():
            if v is not None:
                summary[f"{key}_net_{n}d_bn"], units[f"{key}_net_{n}d_bn"] = _r(v, 3), "count"
        text += "".join(f", {n}D {_r(v, 1):+,.1f}" for n, v in moves.items() if v is not None)
        cap = data[a]["CapMrktCurUSD"].get(day) if a in data else None
        if cap:
            summary[f"{key}_price"], units[f"{key}_price"] = round(cap / data[a]["SplyCur"][day], 4), "usd"
        parts.append(text + (f" (to {day})" if day < last else ""))
    layout, traces = C._layout(True), []
    _caption(layout, f"{last} · " + "<br>".join(reversed(parts)))
    colors = dict(zip(("Total", "USDT", "USDC"), C.PALETTE))
    if view == "supply":
        traces = [_line(a, supply[a], start, colors[a], 2, " bn") for a in ("Total", "USDT", "USDC") if supply.get(a)]
        layout["yaxis"]["title"] = {"text": "Supply (bn tokens)", "font": {"size": 10}}
    else:
        n = int(view[3:])
        moves = {a: change(s, n) for a, s in supply.items()}
        traces = [_bars(a, moves[a], start, colors[a], 2, " bn") for a in STABLE if moves.get(a)]
        if moves.get("Total"):
            traces.append(_line("Total", moves["Total"], start, C.INK["text"], 2, " bn", width=1.5))
        layout["barmode"], layout["bargap"] = "relative", 0
        layout["yaxis"]["title"] = {"text": f"{n}D net issuance (bn tokens)", "font": {"size": 10}}
    if not traces:
        raise C.CompositeError("CoinMetrics' stablecoin history is too short for that view.", kind="upstream")
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "as_of": last, "sources": static_sources("stablecoin_supply"),
            "convention": "Tokens outstanding at the end of each UTC day, one token issued at one dollar. Net issuance is the change in supply over 30 or 90 calendar days: new tokens minus burned ones",
            "notes": ["CoinMetrics counts every token on the chains it follows, the issuer's own unsold stock included; it does not follow every chain, so the issuers' figures differ.",
                      "Net issuance therefore also moves when an issuer mints or burns its own stock, or when the chains followed change: it is not money flowing into or out of crypto."],
            "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}


# ---------------------------------------------------------------- bitcoin and ether
def _measures(asset, raw):
    """{measure: {day: value in its display unit}} of the measures a coin has."""
    got = {k: raw.get(f) or {} for k, f in FIELDS.items()}
    got["netflow"] = {d: v - got["outflow"][d] for d, v in got["inflow"].items() if d in got["outflow"]}
    if asset == "ETH":
        got["hashrate"] = {}        # it ended with the days of mining: never a figure of 2022 as the latest
    return {k: {d: v * MEASURES[k][2] for d, v in s.items()} for k, s in got.items() if s}


def onchain_metrics(**_):
    """One row per coin and measure."""
    data = _both(tuple(COINS), NETWORK_METRICS, dict.fromkeys(COINS, SINCE))
    rows = []
    for asset, raw in data.items():
        got = _measures(asset, raw)
        for key, (name, unit, _, digits) in MEASURES.items():
            s = got.get(key)
            if not s:
                continue
            day = max(s)
            fmt = {"decimalPlaces": digits, "signed": key == "netflow"}
            row = {"coin": asset, "measure": name, "unit": unit, "latest": _r(s[day], digits), "rank_1y": rank(s, day), "date": day,
                   "_fmt": dict.fromkeys(("latest", "avg_7d", "avg_30d", "avg_1y"), fmt)}
            for col, n in (("avg_7d", 7), ("avg_30d", 30), ("avg_1y", 365)):
                v = average(s, day, n)
                row[col] = None if v is None else _r(v, digits)
            row["rank_1y"] = None if row["rank_1y"] is None else round(row["rank_1y"], 1)
            rows.append(row)
    if not rows:
        raise C.CompositeError("CoinMetrics sent no network data.", kind="upstream")
    return {"results": rows, "as_of": max(r["date"] for r in rows), "sources": static_sources("onchain_metrics"),
            "notes": [FLOW_NOTE, "Ether has no hash rate: it has not been mined since 15 September 2022."],
            "convention": "UTC days. MVRV = market value of the supply / its value at the price each coin last moved at. Net flow = sent to exchanges - withdrawn from them, moves between exchanges left out, "
                          "positive when coins move onto exchanges. Rank = percent of the last 365 days at or below the latest"}


def onchain_history(currency="BTC", metric="mvrv", range="3Y", **_):
    asset, metric = str(currency or "BTC").strip().upper(), str(metric or "mvrv").strip().lower()
    if asset not in COINS:
        raise C.CompositeError(f"Choose a coin: {', '.join(COINS)}.", kind="input")
    if metric not in CHARTS:
        raise C.CompositeError(f"Choose a measure: {', '.join(CHARTS)}.", kind="input")
    _range(range, "2026-01-01")
    if (asset, metric) == ("ETH", "hashrate"):
        raise C.CompositeError("Ether has no hash rate: it has not been mined since 15 September 2022.", kind="not_covered")
    raw = _daily(asset, NETWORK_METRICS, SINCE)
    used = ("FlowInExUSD", "FlowOutExUSD") if metric == "netflow" else (FIELDS[metric],)
    C.note_partial([b for b in _behind({asset: raw}) if b.split()[2] in used])
    got = _measures(asset, raw)
    s = got.get(metric)
    if not s:
        raise C.CompositeError(f"CoinMetrics sent no {MEASURES[metric][0]} of {COINS[asset]}.", kind="upstream")
    last = max(s)
    rng, start = _range(range, last)
    name, unit, _, digits = MEASURES[metric]
    suffix = "" if unit == "x" else f" {unit}"
    sign = "+" if metric == "netflow" else ""
    layout, notes = C._layout(True), []
    layout["yaxis"]["title"] = {"text": "MVRV ratio" if unit == "x" else unit, "font": {"size": 10}}
    summary, units = {"latest": _r(s[last], digits), "rank_1y": rank(s, last)}, {"latest": "ratio" if unit == "x" else "count", "rank_1y": "pct"}
    if metric == "mvrv":
        traces = [_line(name, s, start, C.PALETTE[0], digits, suffix)]
        layout["shapes"] = [{"type": "line", "xref": "paper", "x0": 0, "x1": 1, "y0": 1, "y1": 1, "line": {"color": C.INK["text2"], "width": 1, "dash": "dash"}}]
    else:
        week = {d: v for d in s for v in [average(s, d, 7)] if v is not None}
        traces = [_bars("Daily", s, start, C.PALETTE[0], digits, suffix, opacity=0.6) if metric == "netflow"
                  else _line("Daily", s, start, C.PALETTE[0], digits, suffix, width=1, opacity=0.45)]
        if week:
            traces.append(_line("7-day average", week, start, C.PALETTE[1] if metric == "netflow" else C.PALETTE[0], digits, suffix))
            if last in week:
                summary["avg_7d"], units["avg_7d"] = _r(week[last], digits), "count"
        layout["bargap"] = 0
    def _usd_mn(v, signed=False):
        if signed:
            return f"+${v:,.0f} mn" if v > 0 else f"-${abs(v):,.0f} mn" if v < 0 else "$0 mn"
        return f"${v:,.0f} mn"

    summary = {k: v for k, v in summary.items() if v is not None}
    if metric == "netflow":
        text = f"{COINS[asset]} · {last} · {name} {_usd_mn(summary['latest'], signed=True)}"
        if "avg_7d" in summary:
            text += f" · 7-day average {_usd_mn(summary['avg_7d'], signed=True)}"
    else:
        text = f"{COINS[asset]} · {last} · {name} {summary['latest']:{sign},.{digits}f}{suffix}"
        if "avg_7d" in summary:
            text += f" · 7-day average {summary['avg_7d']:{sign},.{digits}f}"
    if "rank_1y" in summary:
        text += f" · 1-year rank {summary['rank_1y']:.0f}%"
        summary["rank_1y"] = round(summary["rank_1y"], 1)
    if metric == "netflow":
        text += f"<br>Inflows {_usd_mn(got['inflow'][last])} · Outflows {_usd_mn(got['outflow'][last])}"
        summary.update(inflow=round(got["inflow"][last]), outflow=round(got["outflow"][last]))
        units.update(inflow="count", outflow="count")
        notes = [FLOW_NOTE]
    _caption(layout, text)
    meaning = {"mvrv": "Market value of the supply / its value at the price each coin last moved at. Below 1 (dashed), coins are on average held at a loss",
               "netflow": "USD sent to exchange addresses minus USD withdrawn from them, by UTC day; moves between exchanges are left out. Positive: coins moving onto exchanges",
               "addresses": "Addresses that sent or received that UTC day, each counted once",
               "hashrate": "Mean rate estimated from the blocks found that UTC day, so single days are noisy",
               "issuance": "New coins created that UTC day, in dollars of the day"}[metric]
    return {"data": traces, "layout": layout, "summary": summary, "units": units, "as_of": last, "sources": static_sources("onchain_history"), "convention": meaning,
            "notes": notes, "controls": {"freq": "daily", "ranges": C.DAILY_RANGES, "range": rng}}
