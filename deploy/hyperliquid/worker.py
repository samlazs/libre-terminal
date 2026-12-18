"""Railway Hyperliquid worker: discovery, collection, initial replay and optional export."""
from __future__ import annotations

import hmac
import json
import os
import pathlib
import re
import signal
import sqlite3
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "terminal"))
from composite.markets import hyperliquid as H
from composite.markets import hyperliquid_collect as HC
from composite.markets import hyperliquid_charts as CH, hyperliquid_flow as FLOW

MAX_EXPORT = 32 * 1024 * 1024
STOP = threading.Event()
EXPORT_SLOT = threading.BoundedSemaphore(1)
LAST_LOOP = time.monotonic()


def log(**fields):
    print(json.dumps(fields, sort_keys=True), flush=True)


def bounded_env(name, default, low, high):
    value = int(os.environ.get(name, default))
    if not low <= value <= high:
        raise ValueError(f"{name} must be {low}–{high}")
    return value


def validate_volume():
    mount = os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    if not mount or pathlib.Path(mount).resolve() != H.DB.parent.resolve():
        raise RuntimeError("Attach a Railway volume at /data and set TERMINAL_LOCAL_DIR=/data")
    if not H.DB.parent.is_dir():
        raise RuntimeError("Volume directory is not available")
    if H.CLOUD_READ:
        raise RuntimeError("Worker must not use desktop cloud-read mode")
    with tempfile.NamedTemporaryFile(dir=H.DB.parent):
        pass


def backfill_due(coin, wallets, days):
    key = H.cohort_key(wallets, coin)
    with HC._db() as db:
        db.execute("CREATE TABLE IF NOT EXISTS worker_backfill (cohort TEXT PRIMARY KEY, days INTEGER)")
        done = db.execute("SELECT days FROM worker_backfill WHERE cohort=?", (key,)).fetchone()
    if done == (days,):
        return
    report = HC.backfill(coin, days)
    with HC._db() as db:
        db.execute("INSERT OR REPLACE INTO worker_backfill VALUES (?,?)", (key, days))
    log(backfill=report)


def snapshot_bytes():
    if not H.DB.is_file():
        raise FileNotFoundError("No database yet")
    if H.DB.stat().st_size > MAX_EXPORT:
        raise ValueError("Database exceeds export limit")
    with tempfile.TemporaryDirectory() as working:
        target = pathlib.Path(working) / "snapshot.sqlite3"
        source = sqlite3.connect(H.DB.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        dest = sqlite3.connect(target)
        try:
            source.backup(dest)
        finally:
            dest.close()
            source.close()
        if target.stat().st_size > MAX_EXPORT:
            raise ValueError("Snapshot exceeds export limit")
        return target.read_bytes()


def handler(token):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(10)

        def log_message(self, fmt, *args):
            pass  # do not log provided paths, headers or authentication material

        def send_data(self, status, data, kind="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/healthz":
                # Liveness only, not a claim that upstream data are healthy.
                alive = time.monotonic() - LAST_LOOP < 3 * 3600 and not STOP.is_set()
                self.send_data(200 if alive else 503, b'{"ok":true}' if alive else b'{"ok":false}')
                return
            if self.path != "/snapshot" or not token:
                self.send_data(404, b'{"error":"not found"}')
                return
            auth = self.headers.get("Authorization", "")
            if not hmac.compare_digest(auth.encode(), ("Bearer " + token).encode()):
                self.send_data(401, b'{"error":"unauthorized"}')
                return
            if not EXPORT_SLOT.acquire(blocking=False):
                self.send_data(503, b'{"error":"export busy"}')
                return
            try:
                data = snapshot_bytes()
            except (OSError, sqlite3.Error, ValueError):
                self.send_data(503, b'{"error":"snapshot unavailable"}')
            else:
                self.send_data(200, data, "application/vnd.sqlite3")
            finally:
                EXPORT_SLOT.release()
    return Handler


def run():
    global LAST_LOOP
    validate_volume()
    interval = bounded_env("HL_INTERVAL_SECONDS", "300", 60, 3600)
    seconds = bounded_env("HL_DISCOVERY_SECONDS", "120", 10, 600)
    days = bounded_env("HL_BACKFILL_DAYS", "90", 0, 365)
    port = bounded_env("PORT", "8080", 1, 65535)
    token = os.environ.get("HL_EXPORT_TOKEN", "")
    if token and not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token):
        raise ValueError("HL_EXPORT_TOKEN must be 32–128 URL-safe characters")
    server = ThreadingHTTPServer(("0.0.0.0", port), handler(token))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    signal.signal(signal.SIGTERM, lambda *_: STOP.set())
    signal.signal(signal.SIGINT, lambda *_: STOP.set())
    next_discovery = next_backfill = next_funding = 0
    if os.environ.get("HL_CVD_ENABLED", "0") == "1":
        threading.Thread(target=FLOW.run, args=(STOP, log), daemon=True).start()
    log(worker="started", interval_seconds=interval, backfill_days=days, export_enabled=bool(token))
    try:
        while not STOP.is_set():
            LAST_LOOP = time.monotonic()
            try:
                log(market_rows=CH.collect_market())
            except Exception as err:
                log(market_error=type(err).__name__)
            if time.monotonic() >= next_funding:
                try:
                    log(funding_days=CH.collect_funding())
                except Exception as err:
                    log(funding_error=type(err).__name__)
                next_funding = time.monotonic() + 21600
            if time.monotonic() >= next_discovery:
                try:
                    if any(not H.wallet_config(c) for c in H.COINS):
                        log(discovery=HC.discover(seconds))
                except Exception as err:
                    log(discovery_error=type(err).__name__)
                next_discovery = time.monotonic() + 3600
            if STOP.is_set():
                break
            try:
                log(snapshots=HC.collect_once())
            except Exception as err:
                log(collection_error=type(err).__name__)
            if days and time.monotonic() >= next_backfill:
                for coin in H.COINS:
                    if STOP.is_set():
                        break
                    try:
                        wallets = H.wallet_config(coin)
                        if wallets:
                            backfill_due(coin, wallets, days)
                    except Exception as err:
                        log(backfill_error=type(err).__name__, coin=coin)
                next_backfill = time.monotonic() + 3600
            LAST_LOOP = time.monotonic()
            STOP.wait(interval)
    finally:
        server.shutdown()
        server.server_close()
        log(worker="stopped")


if __name__ == "__main__":
    run()
