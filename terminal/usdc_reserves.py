"""Native USDC on Aave V3. Two fixed markets, queried only when the table is requested."""

import datetime as dt
import math

import composite as C

MARKETS = {
    "Ethereum": (1, "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2"),
    "Base": (8453, "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913", "0xa238dd80c259a72e81d7e4664a9801593f98d1c5"),
}


def static_sources(name, params=None):
    return [C.src("Bitpont", f"Aave V3 USDC on {network}", f"https://www.bitpont.com/earn/{network.lower()}/aave/usdc/")
            for network in MARKETS]


def _reserve(network):
    chain, asset, pool = MARKETS[network]
    try:
        doc = C.fetch("https://www.bitpont.com/api/v1/read/aave.reserve?network=" + network.lower(),
                      parse="json", timeout=8, max_bytes=65536)
        if (doc["resource"], doc["state"], doc["freshness"]) != ("aave.reserve", "available", "observed"):
            return None
        row = doc["data"]
        if type(row["chainId"]) is not int or type(row["decimals"]) is not int:
            return None
        if (row["chainId"], row["asset"].lower(), row["pool"].lower(), row["decimals"]) != (chain, asset, pool, 6):
            return None
        stamp = row["blockTimestampMs"]
        if type(stamp) is not int or not -30000 <= dt.datetime.now(dt.timezone.utc).timestamp() * 1000 - stamp <= 300000:
            return None
        balance = row["liquidity"]
        if not isinstance(balance, str) or len(balance) > 78 or not balance.isascii() or not balance.isdigit():
            return None
        rates = [row["apy"], row["variableBorrowApr"]]
        if not all(type(v) in (float, int) and math.isfinite(v) and v >= 0 for v in rates):
            return None
        if not all(type(row[k]) is bool for k in ("active", "paused", "frozen", "borrowEnabled")):
            return None
        flags = [label for label, on in (("Inactive", not row["active"]), ("Paused", row["paused"]),
                 ("Frozen", row["frozen"]), ("Borrowing off", not row["borrowEnabled"])) if on]
        when = dt.datetime.fromtimestamp(stamp / 1000, dt.timezone.utc)
        return {"network": network, "supply_apy": rates[0], "borrow_apr": rates[1] if row["borrowEnabled"] else None,
                "liquidity": int(balance) / 1_000_000, "flags": ", ".join(flags) or "Active",
                "block_utc": when.strftime("%Y-%m-%d %H:%M:%S")}
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        return None


def usdc_reserves(**_):
    rows = []
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        jobs = {n: ex.submit(_reserve, n) for n in MARKETS}
        for network, job in jobs.items():
            try:
                row = job.result()
            except C.CompositeError:
                C.note_partial([f"USDC on {network}"])
                continue
            if row is None:
                C.note_partial([f"USDC on {network}"])
            else:
                rows.append(row)
    if not rows:
        raise C.CompositeError("No current Aave USDC reserves available from Bitpont.", kind="upstream")
    return {"results": rows, "as_of": max(r["block_utc"] for r in rows)[:10],
            "sources": static_sources("usdc_reserves"),
            "convention": "Supply APY includes compounding. Variable borrow APR does not. Liquidity is the reserve balance in USDC, not a withdrawal quote."}
