"""A data service in a process of its own, for test_mcp_cli_places.py: the real request guard, provider places and fetch cache of
scripts/run_backend.py in front of a source that is slow for symbols named SLOW... GET /stats says who is at the source.

Usage: python _slow_service.py <port> <seconds a slow answer takes>"""

import asyncio
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "terminal")]

import run_backend as rb  # noqa: E402

PORT, SLOW = int(sys.argv[1]), float(sys.argv[2])
rb.install_thread_offload([])
rb.install_fetch_cache([])
rb.install_guard(str(PORT))

import uvicorn  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from openbb_core.provider.abstract import fetcher  # noqa: E402

lock, here, peak, asked = threading.Lock(), {}, {}, []


def ask(symbol: str) -> list:
    """The source itself, in a worker thread."""
    who = rb.CALLER_POOL.get()
    with lock:
        asked.append([who, symbol])
        here[who] = here.get(who, 0) + 1
        peak[who] = max(peak.get(who, 0), here[who])
    try:
        time.sleep(SLOW if symbol.startswith("SLOW") else 0.02)
        return [{"date": f"2026-12-{d:02d}", "close": 100.0 + d, "symbol": symbol} for d in range(1, 24)]
    finally:
        with lock:
            here[who] -= 1


def source(provider):
    """`ask` as a fetcher of this provider's package."""
    def call(symbol):
        return ask(symbol)
    call.__module__ = f"openbb_{provider}.models.fake"
    return call


class Series(fetcher.Fetcher):
    @staticmethod
    def transform_query(params, **_):
        return dict(params)

    @staticmethod
    async def aextract_data(query, credentials=None, **_):
        return await fetcher.maybe_coroutine(source("fred"), query["symbol"])

    @staticmethod
    def transform_data(query, data, **_):
        return data


Series.__module__ = "openbb_fred.models.fake"
app = FastAPI()


@app.get("/api/v1/equity/price/historical")
async def historical(symbol: str, provider: str = "yfinance"):
    rows = await asyncio.gather(*(fetcher.maybe_coroutine(source(provider), s) for s in symbol.split(",")))
    return {"results": [r for part in rows for r in part]}


@app.get("/api/v1/economy/fred_series")
async def kept(symbol: str):
    return {"results": await Series.fetch_data({"symbol": symbol})}


@app.get("/stats")
async def stats():
    with lock:
        return {"here": dict(here), "peak": dict(peak), "asked": list(asked)}


uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
