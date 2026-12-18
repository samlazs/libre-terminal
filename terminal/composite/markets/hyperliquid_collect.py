"""Opt-in native Hyperliquid discovery, collection and conservative historical replay."""
from __future__ import annotations

import datetime as dt
import json
import re
import sqlite3
import time
from decimal import Decimal, InvalidOperation

import composite as C
from composite.markets import hyperliquid as H

WS_URL = "wss://api.hyperliquid.xyz/ws"
TRADE_MIN = 100_000
CANDIDATE_LIMIT = 40
HISTORY_LIMIT = 2000  # official userFills endpoint: latest 2,000 across all assets
DAY = 86400000
ADDRESS = re.compile(r"0x[0-9a-f]{40}")


def _db():
    if H.CLOUD_READ:
        return sqlite3.connect(H.DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    H.DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(H.DB, timeout=5)
    db.execute("CREATE TABLE IF NOT EXISTS auto_cohort (coin TEXT PRIMARY KEY, created TEXT, wallets TEXT, candidates INTEGER)")
    db.execute("CREATE TABLE IF NOT EXISTS replay (cohort TEXT, day TEXT, data TEXT, PRIMARY KEY(cohort, day))")
    return db


def _address(value):
    return value.lower() if isinstance(value, str) and ADDRESS.fullmatch(value.lower()) else None


def dec(value):
    try:
        v = Decimal(str(value))
        if v.is_finite():
            return v
    except (InvalidOperation, ValueError):
        pass
    raise ValueError("Invalid numeric field")


def candidates(message, scores):
    """Bounded top trade-notional candidates per coin; dedup by wallet, not inferred holdings."""
    if message.get("channel") != "trades" or not isinstance(message.get("data"), list):
        return
    for trade in message["data"]:
        coin, users = trade.get("coin"), trade.get("users")
        if coin not in H.COINS or not isinstance(users, list) or len(users) != 2:
            continue
        try:
            px, sz = dec(trade["px"]), dec(trade["sz"])
            notional = px * sz
        except (ValueError, KeyError):
            continue
        if px <= 0 or sz <= 0 or notional < TRADE_MIN:
            continue
        scores.setdefault(coin, {})
        table = scores[coin]
        for raw in users:
            addr = _address(raw)
            if addr:
                table[addr] = max(table.get(addr, Decimal(0)), notional)
        if len(table) > CANDIDATE_LIMIT:
            scores[coin] = dict(sorted(table.items(), key=lambda pair: (-pair[1], pair[0]))[:CANDIDATE_LIMIT])


def discover_stream(seconds=120, connect=None):
    """Collect live public trades (no private account authentication); no auto-download."""
    if not 10 <= seconds <= 3600:
        raise ValueError("Discovery seconds must be 10–3600")
    if connect is None:
        try:
            from websockets.sync.client import connect
        except ImportError as err:
            raise RuntimeError("Install optional websockets >=15,<17 for the collector.") from err
    scores = {}
    deadline = time.monotonic() + seconds
    # A connection loss aborts discovery; an incomplete window is not silently published.
    with connect(WS_URL, open_timeout=10, close_timeout=3, max_size=2**20) as ws:
        for coin in H.COINS:
            ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": coin}}))
        while time.monotonic() < deadline:
            try:
                raw = ws.recv(timeout=max(0.01, min(5, deadline - time.monotonic())))
            except TimeoutError:
                continue
            candidates(json.loads(raw), scores)
    return scores


def choose(scores, state=None):
    """Check current positions, not trade size, to qualify whales. No partial selection."""
    if state is None:
        state = lambda wallet: H._post({"type": "clearinghouseState", "user": wallet})
    wallets = sorted({w for table in scores.values() for w in table})
    states = {w: state(w) for w in wallets}
    result = {}
    for coin, table in scores.items():
        qualifying = []
        for wallet in table:
            p = H.position(states[wallet], coin)
            if p is not None:
                qualifying.append((p["notional"], wallet))
        qualifying.sort(key=lambda item: (-item[0], item[1]))
        result[coin] = tuple(w for _, w in qualifying[:H.MAX_WALLETS])
    return result


def publish(cohorts, scores, replace=False):
    """Freeze discovery cohorts until explicit refresh. Empty samples never erase cohorts."""
    stamp = H.now().isoformat()
    with _db() as db:
        for coin, wallets in cohorts.items():
            if not wallets:
                continue
            sql = "INSERT OR REPLACE" if replace else "INSERT OR IGNORE"
            db.execute(f"{sql} INTO auto_cohort VALUES (?, ?, ?, ?)",
                       (coin, stamp, json.dumps(wallets), len(scores[coin])))


def auto_config(coin):
    if not H.DB.exists():
        return ()
    with _db() as db:
        row = db.execute("SELECT wallets FROM auto_cohort WHERE coin=?", (coin,)).fetchone()
    if row is None:
        return ()
    raw = json.loads(row[0])
    if not isinstance(raw, list) or len(raw) > H.MAX_WALLETS or any(not _address(v) for v in raw):
        raise ValueError("Invalid local discovered cohort")
    return tuple(sorted(set(w.lower() for w in raw)))


def discover(seconds=120, replace=False):
    scores = discover_stream(seconds)
    cohorts = choose(scores)
    publish(cohorts, scores, replace)
    return {coin: {"candidates": len(scores.get(coin, {})), "qualifying": len(cohorts.get(coin, ())),
                   "active": len(auto_config(coin))} for coin in H.COINS}


def collect_once():
    """Persistent snapshots independent of whether the terminal dashboard is open."""
    report = {}
    for coin in H.COINS:
        try:
            wallets = H.wallet_config(coin)
            if not wallets:
                report[coin] = "no cohort"
                continue
            rows, stamp = H._cohort(wallets, coin)
            H.record(H.cohort_key(wallets, coin), stamp, H.aggregate(rows))
            report[coin] = "recorded"
        except (C.CompositeError, ValueError, OSError, sqlite3.Error) as err:
            report[coin] = f"failed: {type(err).__name__}"
    return report


def signed_position(state, coin):
    """Raw signed size before whale threshold filtering, with exchange snapshot time."""
    if not isinstance(state, dict) or not isinstance(state.get("assetPositions"), list):
        raise ValueError("Missing complete account state")
    at = state.get("time")
    if type(at) is not int or at <= 0:
        raise ValueError("Missing exchange timestamp")
    positions = [p["position"] for p in state["assetPositions"] if p["position"]["coin"] == coin]
    if len(positions) > 1:
        raise ValueError("Duplicate position")
    return (dec(positions[0]["szi"]) if positions else Decimal(0)), at


def replay_sizes(raw, coin, current, at, cutoffs):
    """Reverse fills from an anchored account size; no claims before oldest retained fill.

    Same-millisecond trades must form an unambiguous chain. A mismatch truncates
    earlier inference. Daily sizes are emitted only after all intervening fills
    reconcile. The oldest returned timestamp itself is not covered.
    """
    if not isinstance(raw, list) or not raw or len(raw) > HISTORY_LIMIT:
        return {}
    if any(type(f.get("time")) is not int or type(f.get("tid")) is not int for f in raw):
        raise ValueError("Invalid fill identifiers")
    oldest = min(f["time"] for f in raw)
    groups = {}
    seen = {}
    for f in raw:
        if f.get("coin") != coin or f["time"] > at:
            continue
        key = (f["time"], f["tid"])
        start, size, side = dec(f["startPosition"]), dec(f["sz"]), f["side"]
        if size <= 0 or side not in ("A", "B"):
            raise ValueError("Invalid fill direction or size")
        end = start + (size if side == "B" else -size)
        pair = start, end
        if key in seen:
            if seen[key] != pair:
                raise ValueError("Conflicting duplicate fill")
            continue
        seen[key] = pair
        groups.setdefault(key[0], []).append(pair)
    times = sorted(groups, reverse=True)
    n = 0
    size = dec(current)
    result = {}
    for cutoff in sorted(set(cutoffs), reverse=True):
        if cutoff >= at or cutoff <= oldest:
            continue
        while n < len(times) and times[n] > cutoff:
            remaining = list(groups[times[n]])
            while remaining:
                match = [i for i, (_, end) in enumerate(remaining) if end == size]
                if len(match) != 1:
                    return result
                size, _ = remaining.pop(match[0])
            n += 1
        result[cutoff] = size
    return result


def candles(coin, days, end):
    rows = H._post({"type": "candleSnapshot", "req": {"coin": coin, "interval": "1d",
                  "startTime": end - days * DAY, "endTime": end}})
    if not isinstance(rows, list):
        raise ValueError("Invalid candles")
    result = {}
    for row in rows:
        t, close_time = row.get("t"), row.get("T")
        if type(t) is not int or type(close_time) is not int or t % DAY or close_time != t + DAY - 1 or close_time >= end:
            continue
        price = dec(row["c"])
        if price > 0:
            result[close_time] = price
    return result


def backfill(coin, days=90):
    """Reconstruct only common covered closes using current fixed membership and traded close price."""
    coin = H._coin(coin)
    if not 1 <= days <= 365:
        raise ValueError("Days must be 1–365")
    wallets = H.wallet_config(coin)
    if not wallets:
        raise ValueError("No cohort; run discover first")
    end = int(H.now().timestamp() * 1000)
    px = candles(coin, days, end)
    if not px:
        raise ValueError("No completed daily candles")
    per_wallet = []
    for wallet in wallets:
        state = H._post({"type": "clearinghouseState", "user": wallet})
        size, at = signed_position(state, coin)
        fills = H._post({"type": "userFills", "user": wallet, "aggregateByTime": False})
        per_wallet.append(replay_sizes(fills, coin, size, at, px))
    results = []
    for cutoff, price in sorted(px.items()):
        if not all(cutoff in values for values in per_wallet):
            continue
        notionals = [v[cutoff] * price for v in per_wallet]
        qualified = [v for v in notionals if abs(v) >= H.THRESHOLD]
        long = sum((v for v in qualified if v > 0), Decimal(0))
        short = -sum((v for v in qualified if v < 0), Decimal(0))
        day = dt.datetime.fromtimestamp(cutoff / 1000, dt.timezone.utc).date().isoformat()
        results.append((day, {"long_usd": float(long), "short_usd": float(short),
                              "net_usd": float(long - short), "wallets": len(wallets)}))
    key = H.cohort_key(wallets, coin)
    with _db() as db:
        db.execute("DELETE FROM replay WHERE cohort=?", (key,))
        db.executemany("INSERT INTO replay VALUES (?, ?, ?)", [(key, day, json.dumps(row)) for day, row in results])
    return {"coin": coin, "wallets": len(wallets), "requested_days": days, "covered_days": len(results)}


def history(coin="BTC"):
    coin = H._coin(coin)
    wallets = H.wallet_config(coin)
    notes = ["Fixed current cohort, USD 1m position threshold. Observations and reconstructed daily closes are separate.",
             "Historical replay uses retained fills and traded close prices, not historical mark prices. Survivor-selected cohort; no historical PnL or liquidation estimates.",
             "No interpolation: gaps mean missing, not flat. Neither series represents the whole venue."]
    if not wallets or not H.DB.exists():
        return {"data": [], "results": [], "as_of_na": "No cohort history yet", "status": "partial",
                "sources": H.static_sources(), "notes": notes}
    key = H.cohort_key(wallets, coin)
    with _db() as db:
        has_daily = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='daily'").fetchone()
        observed = db.execute("SELECT day,data FROM daily WHERE cohort=? ORDER BY day", (key,)).fetchall() if has_daily else []
        replayed = db.execute("SELECT day,data FROM replay WHERE cohort=? ORDER BY day", (key,)).fetchall()
    rows = [dict(json.loads(data), date=day, method=method)
            for method, series in (("Observed", observed), ("Reconstructed", replayed)) for day, data in series]
    if not rows:
        return {"data": [], "results": [], "as_of_na": "No cohort history yet", "status": "partial",
                "sources": H.static_sources(), "notes": notes}
    # Plot on a complete daily date grid; Plotly otherwise connects across missing dates.
    first, last = map(dt.date.fromisoformat, (min(r["date"] for r in rows), max(r["date"] for r in rows)))
    dates = [(first + dt.timedelta(days=i)).isoformat() for i in range((last-first).days + 1)]
    chart = []
    for method in ("Observed", "Reconstructed"):
        values = {r["date"]: r["net_usd"] for r in rows if r["method"] == method}
        if values:
            chart.append({"type": "scatter", "mode": "lines+markers", "name": method,
                          "x": dates, "y": [values.get(d) for d in dates], "connectgaps": False})
    layout = C._layout(True)
    layout["yaxis"]["title"] = {"text": "Net qualifying notional (USD)"}
    return {"data": chart, "layout": layout, "results": rows, "as_of": last.isoformat(),
            "sources": H.static_sources(), "notes": notes}


def static_sources(name=None, params=None):
    return H.static_sources()
