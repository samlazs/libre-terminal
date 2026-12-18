"""Offline checks for Selkie's direct Hyperliquid data pull."""
import datetime as dt
import importlib.util
import pathlib
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "terminal"))
import composite as C
from composite.markets import hyperliquid as h


class HyperliquidTests(unittest.TestCase):
    def test_asset_context(self):
        rows = h.market_rows([{"universe": [{"name": "BTC"}, {"name": "ETH"}]},
                              [{"markPx": "45000", "openInterest": "10", "funding": "0.0001"},
                               {"markPx": "3000", "openInterest": "2"}]])
        self.assertEqual(rows[0]["oi_usd"], 450000)
        self.assertEqual(rows[0]["funding_pct"], 0.01)
        self.assertIsNone(rows[1]["funding_pct"])
        with self.assertRaises(ValueError):
            h.market_rows([{"universe": []}, [{}]])

    def test_position(self):
        p = {"coin": "BTC", "szi": "-50", "positionValue": "2250000",
             "unrealizedPnl": "99000", "leverage": {"value": 10}, "liquidationPx": None}
        row = h.position({"assetPositions": [{"position": p}]}, "BTC")
        self.assertEqual(row["side"], "Short")
        self.assertIsNone(row["liquidation"])
        self.assertEqual(h.aggregate([row])["net_usd"], -2250000)
        self.assertEqual(h.aggregate([row])["short_pnl"], 99000)
        self.assertIsNone(h.position({"assetPositions": []}, "BTC"))
        with self.assertRaises(ValueError):
            h.position({}, "BTC")
        p["positionValue"] = "500000"
        self.assertIsNone(h.position({"assetPositions": [{"position": p}]}, "BTC"))

    def test_daily_streak(self):
        history = [("2026-12-18", {"net_usd": -10}), ("2026-12-17", {"net_usd": -20}),
                   ("2026-12-15", {"net_usd": -30})]
        self.assertEqual(h.short_streak(history, "2026-12-18"), 2)
        self.assertEqual(h.short_streak(history, "2026-12-19"), 0)
        self.assertNotEqual(h.cohort_key(("a",), "BTC"), h.cohort_key(("b",), "BTC"))

    def test_funding(self):
        rows = h.funding_rows([{"time": 3600000, "fundingRate": "-0.0001"}, {"time": 0, "fundingRate": "0"}])
        self.assertEqual([r["funding_pct"] for r in rows], [0, -0.01])

    def test_record(self):
        original = h.DB
        try:
            with tempfile.TemporaryDirectory() as folder:
                h.DB = pathlib.Path(folder) / "test.sqlite"
                h.record("a", "2026-12-18T12:00:00+00:00", {"net_usd": -2})
                rows = h.record("a", "2026-12-18T11:00:00+00:00", {"net_usd": 3})
                self.assertEqual(rows[0][1]["net_usd"], -2)
                self.assertEqual(len(h.record("b", "2026-12-18T13:00:00+00:00", {"net_usd": 5})), 1)
        finally:
            h.DB = original

if __name__ == "__main__":
    unittest.main()
