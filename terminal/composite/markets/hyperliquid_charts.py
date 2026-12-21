"""Asset charts built from native Hyperliquid data and local collector observations."""
from __future__ import annotations

import datetime as dt
import json
import math
import sqlite3

import composite as C
from composite.markets import hyperliquid as H, hyperliquid_collect as HC

DAY = 86400000
HOUR = 3600000
DAYS = 90


def static_sources(name=None, params=None):
    return H.static_sources()


def _day(ms):
    return dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).date().isoformat()


def _end():
    return int(H.now().timestamp() * 1000)


def _db_read():
    return sqlite3.connect(H.DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)


def _exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _grid(rows=90):
    end = H.now().date()
    return [(end - dt.timedelta(days=i)).isoformat() for i in reversed(range(rows + 1))]


def price_rows(raw, end):
    """Completed UTC daily OHLCV candles only; explicit price and volume units."""
    if not isinstance(raw, list):
        raise ValueError("Invalid candle response")
    values = {}
    for item in raw:
        t, close = item.get("t"), item.get("T")
        if type(t) is not int or type(close) is not int or t % DAY or close != t + DAY - 1 or close >= end:
            continue
        o, h, l, c, volume = (H._num(item.get(k)) for k in ("o", "h", "l", "c", "v"))
        if any(v is None or v <= 0 for v in (o, h, l, c)) or volume is None or volume < 0:
            continue
        if not (l <= min(o, c) <= max(o, c) <= h):
            continue
        values[_day(t)] = {"date": _day(t), "open": o, "high": h, "low": l, "close": c, "volume": volume}
    return values


def prices(coin):
    def pull():
        end = _end()
        try:
            return price_rows(H._post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d",
                              "startTime": end - (DAYS + 2) * DAY, "endTime": end}}), end)
        except (ValueError, TypeError, AttributeError, OverflowError) as err:
            raise C.CompositeError("Unexpected Hyperliquid candles.", kind="upstream") from err
    return C.cache("hl_prices_v1:" + coin, 300, pull)


def funding_days(raw, end):
    """Sum actual hourly funding prints by UTC timestamp day, only when all 24 hours exist."""
    if not isinstance(raw, list):
        raise ValueError("Invalid funding response")
    buckets = {}
    conflict = set()
    for item in raw:
        stamp, rate = item.get("time"), H._pct(item.get("fundingRate"))
        if type(stamp) is not int or rate is None or stamp >= end:
            continue
        hour = stamp // HOUR
        day = _day(hour * HOUR)
        by_hour = buckets.setdefault(day, {})
        if hour in by_hour and by_hour[hour] != rate:
            conflict.add(day)
        by_hour[hour] = rate
    today = _day(end)
    return {d: sum(hours.values()) for d, hours in buckets.items()
            if d < today and d not in conflict and len(hours) == 24}


def funding_pull(coin):
    end = _end()
    return funding_days(H._post({"type": "fundingHistory", "coin": coin,
                               "startTime": end - 7 * DAY, "endTime": end}), end)


def record_market(rows, stamp):
    """Latest native asset context receipt each UTC day, retained independently of wallets."""
    with HC._db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS market_daily (coin TEXT, day TEXT, stamp TEXT, oi_usd REAL, oi_base REAL, PRIMARY KEY(coin,day))")
        for r in rows:
            mark, oi = r.get("mark"), r.get("oi_usd")
            if mark is None or mark <= 0 or oi is None or oi < 0:
                continue
            db.execute("INSERT INTO market_daily VALUES (?,?,?,?,?) ON CONFLICT(coin,day) DO UPDATE SET stamp=excluded.stamp,oi_usd=excluded.oi_usd,oi_base=excluded.oi_base WHERE excluded.stamp > market_daily.stamp",
                       (r["coin"], stamp[:10], stamp, oi, oi / mark))


def collect_market():
    rows, stamp = H._market()
    record_market(rows, stamp)
    return len(rows)


def collect_funding():
    report = {}
    for coin in H.COINS:
        try:
            days = funding_pull(coin)
            with HC._db() as db:
                db.execute("CREATE TABLE IF NOT EXISTS funding_daily (coin TEXT, day TEXT, rate REAL, PRIMARY KEY(coin,day))")
                db.executemany("INSERT OR REPLACE INTO funding_daily VALUES (?,?,?)", [(coin,d,r) for d,r in days.items()])
            report[coin] = len(days)
        except (C.CompositeError, ValueError, TypeError, AttributeError, sqlite3.Error) as err:
            report[coin] = type(err).__name__
    return report


def local_data(coin):
    data = {"market": {}, "funding": {}, "observed": {}, "reconstructed": {}}
    if not H.DB.exists():
        return data
    wallets = H.wallet_config(coin)
    with _db_read() as db:
        if _exists(db, "market_daily"):
            data["market"] = {d: (oi, base) for d, oi, base in db.execute(
                "SELECT day,oi_usd,oi_base FROM market_daily WHERE coin=? ORDER BY day DESC LIMIT 100", (coin,))}
        if _exists(db, "funding_daily"):
            data["funding"] = dict(db.execute("SELECT day,rate FROM funding_daily WHERE coin=? ORDER BY day DESC LIMIT 100", (coin,)))
        if wallets:
            key = H.cohort_key(wallets, coin)
            for table, field in (("daily", "observed"), ("replay", "reconstructed")):
                if _exists(db, table):
                    data[field] = {d: json.loads(v) for d,v in db.execute(
                        f"SELECT day,data FROM {table} WHERE cohort=? ORDER BY day DESC LIMIT 100", (key,))}
    return data


def _line(name, dates, vals, color=None, axis=None, kind="scatter"):
    trace = {"type":kind, "name":name, "x":dates, "y":vals}
    if kind == "scatter":
        trace.update(mode="lines+markers", connectgaps=False, marker={"size":3})
        if color:
            trace["line"] = {"color":color}
    elif color:
        trace["marker"] = {"color":color}
    if axis:
        trace.update(xaxis="x", yaxis=axis)
    return trace


def _candles(rows, dates):
    return {"type":"candlestick", "name":"Perp price (USD)", "x":dates,
            **{k:[rows.get(d, {}).get(k) for d in dates] for k in ("open","high","low","close")},
            "increasing":{"line":{"color":C.UP}}, "decreasing":{"line":{"color":C.DOWN}}}


def panels(titles):
    layout = C._layout(True)
    layout["xaxis"].update(rangeslider={"visible":False}, type="date", anchor=f"y{len(titles)}")
    layout["margin"]["l"] = 85
    axes = layout.pop("yaxis")
    height = 1 / len(titles)
    for i, title in enumerate(titles):
        axis = "yaxis" + (str(i+1) if i else "")
        layout[axis] = dict(axes, title={"text":title},
                            domain=[max(0, 1-(i+1)*height+0.035), 1-i*height-0.01], anchor="x")
    return layout


def asset(coin="BTC"):
    coin = H._coin(coin)
    rows = prices(coin)
    if not rows:
        raise C.CompositeError("No complete asset candles.", kind="upstream")
    dates = _grid()
    trace = _candles(rows, dates)
    volume = _line("Volume (base units)", dates, [rows.get(d,{}).get("volume") for d in dates], C.PALETTE[0], "y2", "bar")
    return {"data":[trace, volume], "layout":panels(["USD", "Volume (base)"]), "results":list(rows.values()),
            "as_of":max(rows), "sources":static_sources(), "notes":["Native perpetual traded price; completed UTC daily candles only. Volume is in base asset units."]}


def combined(coin="BTC"):
    coin = H._coin(coin)
    dates = _grid()
    local = local_data(coin)
    notes = ["Native perpetual candles, closed UTC dates only. OI is the latest collected USD notional on each day, not exchange-wide historical reconstruction.",
             "Whale observations and historical replay shown separately; fixed tracked cohort, not venue-wide. Funding sums 24 distinct hourly prints by UTC date.",
             "Latest observation today may be intraday; absent observations stay blank."]
    partial = False
    try:
        px = prices(coin)
    except C.CompositeError:
        px = {}
        partial = True
        notes.append("Native candle request unavailable.")
    try:
        funding = dict(local["funding"])
        funding.update(C.cache("hl_funding_days_v1:"+coin, 300, lambda:funding_pull(coin)))
    except (C.CompositeError, ValueError, TypeError, AttributeError):
        funding = dict(local["funding"])
        partial = True
        notes.append("Live funding request unavailable; stored funding only.")
    traces = [_candles(px, dates),
              _line("Observed net whale notional",dates,[local["observed"].get(d,{}).get("net_usd") for d in dates],C.PALETTE[0],"y2"),
              _line("Reconstructed net whale notional",dates,[local["reconstructed"].get(d,{}).get("net_usd") for d in dates],C.PALETTE[1],"y2"),
              _line("Open interest (USD)",dates,[local["market"].get(d,(None,None))[0] for d in dates],C.PALETTE[2],"y3"),
              _line("Funding sum (%)",dates,[funding.get(d) for d in dates],C.PALETTE[3],"y4","bar")]
    have = [d for d in dates if d in px or any(d in local[k] for k in ("observed","reconstructed","market")) or d in funding]
    if not have:
        return empty(notes)
    if any(not local[k] for k in ("observed","market")):
        partial = True
        notes.append("Whale and/or OI history will populate after the worker collects observations.")
    return {"data":traces,"layout":panels(["Price USD","Whale net USD","OI USD","Funding %"]),
            "as_of":max(have),"status":"partial" if partial else "ok","sources":static_sources(),"notes":notes}


def empty(notes):
    return {"data":[],"layout":C._layout(False),"results":[],"as_of_na":"No observations yet","status":"partial","sources":static_sources(),"notes":notes}


def metrics(coin="BTC", metric="oi"):
    coin = H._coin(coin)
    data = local_data(coin)
    dates = _grid()
    if metric == "oi":
        series = [("OI USD", [data["market"].get(d,(None,None))[0] for d in dates])]
        unit = "USD"
        notes = ["Latest observed open interest, base quantity × mark. USD changes include price movements."]
    elif metric == "pnl":
        series = [(name,[data["observed"].get(d,{}).get(k) for d in dates]) for name,k in
                  (("Long unrealised P&L","long_pnl"),("Short unrealised P&L","short_pnl"))]
        unit = "USD"
        notes = ["Unrealised P&L from actual tracked positions only. No historical P&L reconstruction."]
    elif metric == "ratio":
        def ratio(r):
            long, short = r.get("long_usd"), r.get("short_usd")
            return long / short if long is not None and short is not None and short > 0 else None
        series = [(label,[ratio(data[k].get(d,{})) for d in dates]) for label,k in
                  (("Observed long/short notional","observed"),("Reconstructed long/short notional","reconstructed"))]
        unit = "Long/short (x)"
        notes = ["Long USD notional divided by short USD notional; undefined when short notional is zero. Fixed tracked cohort."]
    else:
        raise C.CompositeError("Choose oi, pnl or ratio.",kind="input")
    if not any(v is not None for _, vals in series for v in vals):
        return empty(notes+["Waiting for collected observations."])
    asof = max(d for i,d in enumerate(dates) if any(v[i] is not None for _,v in series))
    layout = C._layout(True)
    layout["yaxis"]["title"] = {"text":unit}
    return {"data":[_line(name,dates,vals,C.PALETTE[i]) for i,(name,vals) in enumerate(series)],
            "layout":layout,"as_of":asof,"sources":static_sources(),"notes":notes}


def liquidation_bins(rows, mark):
    """Current position notional grouped by estimated liquidation level, not expected liquidation proceeds."""
    if mark is None or mark <= 0:
        raise ValueError("Missing mark")
    bins = {}
    omitted = 0
    for row in rows:
        px, value = row.get("liquidation"), row.get("notional")
        if px is None or px <= 0 or value is None or value < 0 or row.get("side") not in ("Long","Short"):
            omitted += 1
            continue
        # 2% mark-relative bin; integer floor preserves negative direction.
        idx = math.floor((px / mark - 1) * 50)
        bucket = bins.setdefault(idx,{"Long":0.0,"Short":0.0})
        bucket[row["side"]] += value
    return bins, omitted


def liquidation(coin="BTC"):
    coin = H._coin(coin)
    market = H.hyperliquid_market()
    positions = H.hyperliquid_positions(coin)
    mark = next((r["mark"] for r in market["results"] if r["coin"]==coin),None)
    notes = ["Estimated liquidation prices for observed tracked whale positions. No actual liquidation orders or whole-exchange coverage.",
             "Heatmap intensity = current USD notional of positions within each 2% mark-relative liquidation bucket. Levels can move with collateral."]
    if not positions["results"] or not mark:
        return empty(notes+["No tracked positions or mark available."])
    bins, omitted = liquidation_bins(positions["results"],mark)
    if not bins:
        return empty(notes+["No usable liquidation estimates."])
    if omitted:
        notes.append(f"{omitted} positions with unavailable estimates excluded.")
    indices = sorted(bins)
    labels = [f"{i*2:+d}% to {(i+1)*2:+d}%" for i in indices]
    z = [[bins[i][side] for i in indices] for side in ("Long","Short")]
    layout=C._layout(False)
    layout["xaxis"].update(type="category",title={"text":"Distance from current mark"})
    return {"data":[{"type":"heatmap","x":labels,"y":["Long","Short"],"z":z,"colorscale":"YlOrRd",
                     "colorbar":{"title":"USD"},"hovertemplate":"%{y} %{x}: $%{z:,.0f}<extra></extra>"}],
            "layout":layout,"as_of":positions["as_of"],"status":"partial" if omitted else "ok",
            "sources":static_sources(),"notes":notes}
