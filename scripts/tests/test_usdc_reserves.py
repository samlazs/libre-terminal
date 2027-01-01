"""Two fixed public markets, with no network or wall-clock dependency."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, done

import composite as C
import usdc_reserves as reserves
import xwidgets

NOW = dt.datetime(2026, 12, 21, 0, 1, tzinfo=dt.timezone.utc)


def ask(*, target="Base", **changes):
    def fetch(url, **kw):
        base = url.endswith("network=base")
        network = "Base" if base else "Ethereum"
        chain, asset, pool = reserves.MARKETS[network]
        row = dict(chainId=chain, asset=asset, pool=pool, decimals=6, apy=3.25, variableBorrowApr=4.75,
                   active=True, paused=False, frozen=False, borrowEnabled=True, liquidity="123456789",
                   blockTimestampMs=int(NOW.timestamp() * 1000) - (0 if base else 120000))
        if network == target:
            row.update(changes)
        return {"resource": "aave.reserve", "state": "available", "freshness": "observed", "data": row}

    with patch.object(C, "fetch", side_effect=fetch), patch.object(reserves, "dt", wraps=dt) as clock:
        clock.timezone = dt.timezone
        clock.datetime.now.return_value = NOW
        clock.datetime.fromtimestamp.side_effect = dt.datetime.fromtimestamp
        return C.dispatch("usdc_reserves", {})


out = ask(frozen=True, borrowEnabled=False, apy=0)
check_as_of("usdc_reserves", out, "2026-12-21")
eth, base = out["results"]
check(eth["liquidity"] == 123.456789 and eth["supply_apy"] == 3.25 and eth["borrow_apr"] == 4.75, "units")
check(base["supply_apy"] == 0 and base["borrow_apr"] is None and "Frozen" in base["flags"], "zero and disabled differ")
check(eth["block_utc"] == "2026-12-20 23:59:00", "each row has its own block time")
check_as_of("usdc_reserves", ask(blockTimestampMs=0), "2026-12-20", "Ethereum alone")
for bad_chain in (True, 1.0):
    out = ask(target="Ethereum", chainId=bad_chain)
    check(out["status"] == "partial" and [r["network"] for r in out["results"]] == ["Base"],
          f"exclude non-integer Ethereum chain ID: {bad_chain!r}")
for bad in (dict(asset="other"), dict(pool="other"), dict(chainId=1), dict(decimals=18), dict(decimals=6.0),
            dict(blockTimestampMs=0), dict(apy=float("nan")), dict(liquidity="-1"), dict(paused=1)):
    out = ask(**bad)
    check(out["status"] == "partial" and out["results"] == [eth], f"exclude bad Base data: {bad}")
with patch.object(C, "fetch", side_effect=C.CompositeError("offline", kind="timeout")):
    try:
        C.dispatch("usdc_reserves", {})
    except C.CompositeError as exc:
        check(exc.kind == "upstream", "no invented data on outage")
    else:
        check(False, "outage should raise")
widget = xwidgets.widgets()["x_usdc_reserves"]
check({c["field"] for c in widget["data"]["table"]["columnsDefs"]} == set(eth), "every field is visible")
done("test_usdc_reserves")
