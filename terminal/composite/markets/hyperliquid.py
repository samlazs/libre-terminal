"""Selkie Research — read-only Hyperliquid public API analytics."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import sqlite3

import composite as C
from local_paths import LOCAL

URL = "https://api.hyperliquid.xyz/info"
DOCS = "https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals"
WALLETS = LOCAL / "hyperliquid-wallets.json"
CLOUD_READ = os.environ.get("HL_CLOUD_READ") == "1"
DB = LOCAL / ("hyperliquid-cloud.sqlite3" if CLOUD_READ else "hyperliquid-cohort.sqlite3")
COINS = ("BTC", "ETH", "SOL", "HYPE")
THRESHOLD = 1_000_000  # USD notional, per position
MAX_WALLETS = 20


def static_sources(name=None, params=None):
    return [C.src("Hyperliquid", "Public mainnet perpetuals info API", DOCS)]


def now():
    return dt.datetime.now(dt.timezone.utc)


def _coin(coin):
    coin = str(coin).upper()
    if coin not in COINS:
        raise C.CompositeError("Choose BTC, ETH, SOL or HYPE.", kind="input")
    return coin


def _post(payload):
    return C.fetch(URL, provider="hyperliquid", parse="json", data=json.dumps(payload).encode(),
                   headers={"Content-Type": "application/json"})


def _num(value):
    return C.num(value)


def _pct(value):
    n = _num(value)
    return n * 100 if n is not None else None


def market_rows(payload):
    if not isinstance(payload, list) or len(payload) != 2 or not isinstance(payload[0], dict):
        raise ValueError("Invalid asset context response")
    universe, ctxs = payload[0].get("universe"), payload[1]
    if not isinstance(universe, list) or not isinstance(ctxs, list) or len(universe) != len(ctxs):
        raise ValueError("Asset context length mismatch")
    rows = []
    for asset, ctx in zip(universe, ctxs):
        if asset.get("isDelisted") or asset.get("name") not in COINS:
            continue
        mark, oi = _num(ctx.get("markPx")), _num(ctx.get("openInterest"))
        rows.append({"coin": asset["name"], "mark": mark, "oracle": _num(ctx.get("oraclePx")),
                     "oi_usd": mark * oi if mark is not None and oi is not None else None,
                     "volume_usd": _num(ctx.get("dayNtlVlm")), "funding_pct": _pct(ctx.get("funding")),
                     "premium_pct": _pct(ctx.get("premium"))})
    if not rows:
        raise ValueError("No matching perpetuals")
    return rows


def _market():
    try:
        return market_rows(_post({"type": "metaAndAssetCtxs"})), now().isoformat()
    except (ValueError, TypeError, AttributeError) as err:
        raise C.CompositeError("Unexpected Hyperliquid market data format.", kind="upstream") from err


def hyperliquid_market():
    rows, stamp = C.cache("hl_market_v1", 60, _market)
    return {"results": rows, "as_of": stamp, "sources": static_sources(),
            "notes": ["Main dex only. Open interest is base units × mark price; one side of matched contracts.",
                      "Funding is hourly percent; positive means longs pay shorts. Receipt timestamp, not an exchange event timestamp."]}


def funding_rows(payload):
    if not isinstance(payload, list):
        raise ValueError("Invalid funding response")
    out = {}
    for item in payload:
        rate, stamp = _pct(item.get("fundingRate")), item.get("time")
        if rate is None or not isinstance(stamp, int):
            continue
        date = dt.datetime.fromtimestamp(stamp / 1000, dt.timezone.utc).isoformat()
        out[date] = {"date": date, "funding_pct": rate}
    return [out[k] for k in sorted(out)]


def hyperliquid_funding(coin="BTC"):
    coin = _coin(coin)
    def load():
        end = int(now().timestamp() * 1000)
        try:
            return funding_rows(_post({"type": "fundingHistory", "coin": coin,
                                       "startTime": end - 7 * 86400000, "endTime": end}))
        except (ValueError, TypeError, AttributeError, OverflowError) as err:
            raise C.CompositeError("Unexpected Hyperliquid funding history.", kind="upstream") from err
    rows = C.cache("hl_funding_v1:" + coin, 300, load)
    if not rows:
        raise C.CompositeError("No funding observations returned.", kind="upstream")
    layout = C._layout(False)
    layout["yaxis"]["title"] = {"text": "Hourly funding (%)"}
    return {"data": [{"type": "bar", "name": coin, "x": [r["date"] for r in rows],
                      "y": [r["funding_pct"] for r in rows]}], "layout": layout, "results": rows,
            "as_of": rows[-1]["date"], "sources": static_sources(),
            "notes": ["Past seven days of observed hourly funding; missing hours are not filled."]}


def wallet_config(coin="BTC"):
    if CLOUD_READ or not WALLETS.exists():
        from composite.markets.hyperliquid_collect import auto_config
        try:
            return auto_config(_coin(coin))
        except (ValueError, OSError, sqlite3.Error) as err:
            raise C.CompositeError("Local discovered cohort unavailable.", kind="unavailable") from err
    try:
        values = json.loads(WALLETS.read_text(encoding="utf-8"))
        if not isinstance(values, list) or any(not isinstance(v, str) or not re.fullmatch(r"0x[0-9a-fA-F]{40}", v) for v in values):
            raise ValueError("Invalid wallet list")
        wallets = tuple(sorted(set(v.lower() for v in values)))
        if len(wallets) > MAX_WALLETS:
            raise ValueError("Too many wallets")
        return wallets
    except (OSError, ValueError) as err:
        raise C.CompositeError("Configure local/hyperliquid-wallets.json as a JSON list of up to 20 public account addresses.", kind="input") from err


def position(payload, coin):
    """Distinguish a valid flat account from a malformed or incomplete response."""
    if not isinstance(payload, dict) or not isinstance(payload.get("assetPositions"), list):
        raise ValueError("Invalid account state")
    found = [p["position"] for p in payload["assetPositions"] if p["position"]["coin"] == coin]
    if not found:
        return None
    if len(found) != 1:
        raise ValueError("Duplicate position")
    p = found[0]
    size, value, pnl = (_num(p.get(k)) for k in ("szi", "positionValue", "unrealizedPnl"))
    if size is None or value is None or value < 0 or pnl is None:
        raise ValueError("Missing position size, value or PnL")
    if not size or value < THRESHOLD:
        return None
    return {"side": "Long" if size > 0 else "Short", "notional": value, "pnl": pnl,
            "leverage": _num((p.get("leverage") or {}).get("value")), "entry": _num(p.get("entryPx")),
            "liquidation": _num(p.get("liquidationPx"))}


def aggregate(rows):
    long = [r for r in rows if r["side"] == "Long"]
    short = [r for r in rows if r["side"] == "Short"]
    l, s = sum(r["notional"] for r in long), sum(r["notional"] for r in short)
    return {"long_usd": l, "short_usd": s, "net_usd": l - s,
            "long_pnl": sum(r["pnl"] for r in long), "short_pnl": sum(r["pnl"] for r in short),
            "long_count": len(long), "short_count": len(short)}


def cohort_key(wallets, coin):
    return hashlib.sha256(("v1|" + coin + "|" + str(THRESHOLD) + "|" + "|".join(wallets)).encode()).hexdigest()


def record(key, stamp, stats):
    """One latest complete snapshot per UTC day. Different wallet lists never mix."""
    if CLOUD_READ:
        raise ValueError("Cloud snapshots are read-only")
    DB.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB, timeout=3) as db:
        db.execute("CREATE TABLE IF NOT EXISTS daily (cohort TEXT, day TEXT, stamp TEXT, data TEXT, PRIMARY KEY(cohort, day))")
        db.execute("INSERT INTO daily VALUES (?, ?, ?, ?) ON CONFLICT(cohort, day) DO UPDATE SET stamp=excluded.stamp,data=excluded.data WHERE excluded.stamp > daily.stamp",
                   (key, stamp[:10], stamp, json.dumps(stats)))
        return [(day, json.loads(data)) for day, data in db.execute(
            "SELECT day,data FROM daily WHERE cohort=? ORDER BY day DESC LIMIT 730", (key,))]


def short_streak(history, day):
    streak = 0
    expected = dt.date.fromisoformat(day)
    for date, data in history:
        if date != expected.isoformat() or data["net_usd"] >= 0:
            break
        streak += 1
        expected -= dt.timedelta(days=1)
    return streak


def _cohort(wallets, coin):
    rows = []
    for wallet in wallets:
        try:
            row = position(_post({"type": "clearinghouseState", "user": wallet}), coin)
        except (ValueError, TypeError, AttributeError, KeyError) as err:
            raise C.CompositeError("Unexpected wallet data; no incomplete cohort total was saved.", kind="upstream") from err
        if row:
            rows.append(dict(row, wallet=wallet))
    return rows, now().isoformat()


def _cloud_summary(coin, wallets):
    notes = ["Downloaded Railway snapshot; not a new local observation.",
             "Tracked cohort only. Missing days break observed streaks; reconstructed days are excluded."]
    try:
        with sqlite3.connect(DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=3) as db:
            exists = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='daily'").fetchone()
            rows = db.execute("SELECT day, stamp, data FROM daily WHERE cohort=? ORDER BY day DESC LIMIT 730",
                              (cohort_key(wallets, coin),)).fetchall() if exists else []
    except sqlite3.Error as err:
        raise C.CompositeError("Cloud snapshot unavailable.", kind="unavailable") from err
    if not rows:
        return {"results": [], "status": "partial", "as_of_na": "No collected cloud snapshot",
                "sources": static_sources(), "notes": notes}
    day, stamp, raw = rows[0]
    history = [(date, json.loads(data)) for date, _, data in rows]
    age = (now() - dt.datetime.fromisoformat(stamp)).total_seconds()
    stats = dict(json.loads(raw), coin=coin, wallets=len(wallets),
                 observed_short_days=short_streak(history, day))
    if age > 900:
        notes.append("Downloaded snapshot is older than 15 minutes; sync again for a new observation.")
    return {"results": [stats], "as_of": stamp, "status": "stale" if age > 900 else "ok",
            "sources": static_sources(), "notes": notes}


def hyperliquid_whales(coin="BTC"):
    coin = _coin(coin)
    wallets = wallet_config(coin)
    if not wallets:
        return {"results": [], "status": "partial", "as_of_na": "No wallet cohort configured",
                "sources": static_sources(), "notes": ["Run scripts/collect_hyperliquid.py discover or configure local/hyperliquid-wallets.json. No exchange-wide coverage is implied."]}
    if CLOUD_READ:
        return _cloud_summary(coin, wallets)
    rows, stamp = C.cache("hl_cohort_v1:" + cohort_key(wallets, coin), 300, lambda: _cohort(wallets, coin))
    stats = aggregate(rows)
    notes = [f"Tracked cohort only: {len(wallets)} configured addresses; positions of at least USD 1 million in selected coin.",
             "Account snapshots may be several minutes apart. Liquidation prices are estimates, not actual liquidation orders."]
    streak = None
    try:
        history = record(cohort_key(wallets, coin), stamp, stats)
        streak = short_streak(history, stamp[:10])
    except (OSError, sqlite3.Error):
        notes.append("Local history unavailable; streak omitted.")
    summary = dict(stats, coin=coin, observed_short_days=streak, wallets=len(wallets))
    return {"results": [summary], "as_of": stamp, "sources": static_sources(), "notes": notes + [
        "Consecutive observed UTC days only: daily snapshots, not continuous intraday exposure. Missing days break the streak. No backfill."],
        "status": "partial" if streak is None else "ok"}


def hyperliquid_positions(coin="BTC"):
    coin = _coin(coin)
    wallets = wallet_config(coin)
    if not wallets:
        return {"results": [], "status": "partial", "as_of_na": "No wallet cohort configured", "sources": static_sources(),
                "notes": ["Run the collector discovery or configure local/hyperliquid-wallets.json."]}
    rows, stamp = C.cache("hl_cohort_v1:" + cohort_key(wallets, coin), 300, lambda: _cohort(wallets, coin))
    return {"results": sorted(rows, key=lambda r: r["notional"], reverse=True), "as_of": stamp,
            "sources": static_sources(), "notes": ["Tracked cohort, positions of at least USD 1 million. Leverage is the reported position setting, not effective gross leverage.",
                                                  "Liquidation prices can change with margin, collateral and other positions; they are not a full market liquidation map."]}
