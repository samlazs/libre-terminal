"""Optional native trade stream. Persist only fully observed UTC hourly buckets."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import time

import composite as C
from composite.markets import hyperliquid as H, hyperliquid_collect as HC, hyperliquid_charts as CH

HOUR = CH.HOUR
MAX_TRADES = 200000
GRACE = 5000


class Flow:
    def __init__(self):
        self.ack = {}
        self.buckets = {}
        self.closed = {}

    def on_message(self, msg, now):
        data = msg.get("data")
        if msg.get("channel") == "subscriptionResponse":
            sub = data.get("subscription", {}) if isinstance(data, dict) else {}
            if sub.get("type") == "trades" and sub.get("coin") in H.COINS:
                self.ack.setdefault(sub["coin"], now)
        if msg.get("channel") != "trades" or not isinstance(data, list):
            return
        for trade in data:
            coin, stamp = trade.get("coin"), trade.get("time")
            if coin not in self.ack or type(stamp) is not int:
                continue
            hour = stamp // HOUR * HOUR
            if (hour < self.ack[coin] or hour <= self.closed.get(coin, -1)
                    or stamp > now + GRACE or hour < now - 2*HOUR):
                continue
            key = coin, hour
            bucket = self.buckets.setdefault(key, [0.0, 0.0, set(), True])
            tid, side = trade.get("tid"), trade.get("side")
            px, sz = H._num(trade.get("px")), H._num(trade.get("sz"))
            if (type(tid) is not int or side not in ("A", "B") or px is None or sz is None
                    or px <= 0 or sz <= 0 or len(bucket[2]) >= MAX_TRADES):
                bucket[3] = False
                continue
            identity = (stamp, tid)
            if identity in bucket[2]:
                continue
            bucket[2].add(identity)
            bucket[0 if side == "B" else 1] += px * sz

    def complete(self, now):
        records = []
        for (coin, hour), b in list(self.buckets.items()):
            if now < hour + HOUR + GRACE:
                continue
            del self.buckets[coin, hour]
            self.closed[coin] = max(hour, self.closed.get(coin, -1))
            if b[3] and b[2]:
                records.append((coin, hour, b[0], b[1], len(b[2])))
        return records


def persist(records, now):
    if not records:
        return
    with HC._db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS flow_hourly (coin TEXT, hour INTEGER, buy_usd REAL, sell_usd REAL, trades INTEGER, PRIMARY KEY(coin,hour))")
        db.executemany("INSERT OR IGNORE INTO flow_hourly VALUES (?,?,?,?,?)", records)
        db.execute("DELETE FROM flow_hourly WHERE hour < ?", (now - 90*24*HOUR,))


def run(stop, log):
    from websockets.sync.client import connect
    delay = 2
    while not stop.is_set():
        try:
            flow = Flow()
            with connect(HC.WS_URL, open_timeout=10, close_timeout=3, max_size=2**20,
                         ping_interval=20, ping_timeout=20) as ws:
                for coin in H.COINS:
                    ws.send(json.dumps({"method":"subscribe","subscription":{"type":"trades","coin":coin}}))
                log(cvd="connected")
                delay = 2
                while not stop.is_set():
                    try:
                        message = json.loads(ws.recv(timeout=5))
                    except TimeoutError:
                        message = None
                    now = int(time.time()*1000)
                    if message is not None:
                        flow.on_message(message, now)
                    persist(flow.complete(now), now)
        except Exception as err:
            log(cvd_error=type(err).__name__)
        # Discard pending buckets after any disconnect or process stop.
        stop.wait(delay)
        delay = min(60, delay*2)


def series(rows, hours):
    cumulative = 0.0
    net, cvd = [], []
    for hour in hours:
        if hour not in rows:
            net.append(None)
            cvd.append(None)
            cumulative = 0.0
        else:
            buy, sell = rows[hour]
            value = buy - sell
            cumulative += value
            net.append(value)
            cvd.append(cumulative)
    return net, cvd


def view(coin="BTC"):
    coin = H._coin(coin)
    notes = ["Signed USD taker notional (buy minus sell), not position changes. Native trade stream; no historical backfill.",
             "Only full connected UTC hours retained; missing hours remain blank and cumulative volume delta resets after each gap.",
             "Optional Railway collector: HL_CVD_ENABLED=1. Stream interruptions, late trades and overflow can cause omissions."]
    if not H.DB.exists():
        return CH.empty(notes)
    end = CH._end() // HOUR * HOUR
    hours = list(range(end - 168*HOUR, end, HOUR))
    with CH._db_read() as db:
        if not CH._exists(db, "flow_hourly"):
            return CH.empty(notes)
        rows = {h:(b,s) for h,b,s in db.execute("SELECT hour,buy_usd,sell_usd FROM flow_hourly WHERE coin=? AND hour>=? AND hour<?", (coin,hours[0],end))}
    if not rows:
        return CH.empty(notes)
    dates = [dt.datetime.fromtimestamp(h/1000, dt.timezone.utc).isoformat() for h in hours]
    net, cvd = series(rows,hours)
    return {"data":[CH._line("CVD (USD)",dates,cvd,C.PALETTE[0]),
                    CH._line("Hourly delta (USD)",dates,net,C.PALETTE[1],"y2","bar")],
            "layout":CH.panels(["Cumulative USD","Hourly USD"]), "as_of":dt.datetime.fromtimestamp((max(rows)+HOUR)/1000,dt.timezone.utc).isoformat(),
            "status":"partial" if len(rows)<len(hours) else "ok","sources":H.static_sources(),"notes":notes}
