#!/usr/bin/env python3
"""Read-only public-data collector; run independently of the Libre Terminal UI."""
import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "terminal"))
from composite.markets import hyperliquid as H
from composite.markets import hyperliquid_collect as HLC


def show(data):
    print(json.dumps(data, sort_keys=True), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    discover = sub.add_parser("discover", help="Scan live public trades and check current whale positions")
    discover.add_argument("--seconds", type=int, default=120)
    discover.add_argument("--refresh", action="store_true", help="Replace non-empty discovered cohorts; starts a separate history for changed membership")
    sub.add_parser("collect", help="Collect one snapshot of each active cohort")
    run = sub.add_parser("run", help="Discover missing cohorts and collect periodically until stopped")
    run.add_argument("--interval", type=int, default=300)
    run.add_argument("--seconds", type=int, default=120)
    backfill = sub.add_parser("backfill", help="Reconcile recent official fills for a fixed wallet cohort")
    backfill.add_argument("--coin", choices=H.COINS, default="BTC")
    backfill.add_argument("--days", type=int, default=90)
    args = parser.parse_args()
    if args.action == "discover":
        show(HLC.discover(args.seconds, args.refresh))
    elif args.action == "collect":
        show(HLC.collect_once())
    elif args.action == "backfill":
        show(HLC.backfill(args.coin, args.days))
    else:
        if not 60 <= args.interval <= 86400:
            parser.error("--interval must be 60–86400 seconds")
        if not 10 <= args.seconds <= 3600:
            parser.error("--seconds must be 10–3600")
        next_discovery = 0
        while True:
            # Retry missing cohorts no more than hourly; don't rotate existing constituents.
            if time.monotonic() >= next_discovery and any(not H.wallet_config(c) for c in H.COINS):
                try:
                    show({"discovery": HLC.discover(args.seconds)})
                except Exception as err:
                    # Explicit operational error, no partial cohort published.
                    show({"discovery_error": type(err).__name__, "detail": str(err)[:200]})
                next_discovery = time.monotonic() + 3600
            show({"snapshots": HLC.collect_once()})
            time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("Collector stopped.", flush=True)
