"""Offline checks for discovery, immutable membership, and reconciled replay."""
from decimal import Decimal
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "terminal"))
from composite.markets import hyperliquid as H
from composite.markets import hyperliquid_collect as X

A, B = "0x" + "a"*40, "0x" + "b"*40


def trade(wallets, px="50000", sz="3"):
    return {"channel":"trades","data":[{"coin":"BTC","px":px,"sz":sz,"users":wallets}]}


def state(size=50, value=2500000):
    return {"time": 1000, "assetPositions":[{"position":{"coin":"BTC","szi":str(size),
            "positionValue":str(value),"unrealizedPnl":"0","leverage":{"value":3}}}]}


def fill(t, tid, start, sz, side="B", coin="BTC"):
    return {"time":t,"tid":tid,"startPosition":str(start),"sz":str(sz),"side":side,"coin":coin}


class CollectorTests(unittest.TestCase):
    def test_discovery_qualifies_by_position(self):
        scores={}
        X.candidates(trade([A,B]),scores)
        X.candidates(trade([A,B],sz="1"),scores)
        self.assertEqual(scores["BTC"], {A:Decimal("150000"),B:Decimal("150000")})
        self.assertEqual(X.choose(scores,lambda w:state(value=2500000 if w==A else 1000)),{"BTC":(A,)})
        with self.assertRaises((ValueError, KeyError)):
            X.choose(scores,lambda w:{})

    def test_candidate_cap_and_invalid_address(self):
        scores={}
        for i in range(60):
            X.candidates(trade(["0x"+f"{i:040x}","not an address"],sz=str(i+3)),scores)
        self.assertEqual(len(scores["BTC"]),X.CANDIDATE_LIMIT)
        self.assertIn("0x"+f"{59:040x}",scores["BTC"])

    def test_cohort_freeze(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H,"DB",pathlib.Path(d)/"x.sqlite"):
            X.publish({"BTC":(A,)},{"BTC":{A:100}})
            X.publish({"BTC":(B,)},{"BTC":{B:100}})
            self.assertEqual(X.auto_config("BTC"),(A,))
            X.publish({"BTC":(B,)},{"BTC":{B:100}},replace=True)
            self.assertEqual(X.auto_config("BTC"),(B,))
            X.publish({"BTC":()},{"BTC":{}},replace=True)
            self.assertEqual(X.auto_config("BTC"),(B,))

    def test_reverse_replay_and_gap(self):
        # Start 2, buy 3 -> 5, sell 7 -> -2; oldest retained other-coin fill is 100.
        fills=[fill(100,1,0,1,coin="ETH"),fill(300,2,2,3),fill(600,3,5,7,"A")]
        result=X.replay_sizes(fills,"BTC",Decimal(-2),1000,[50,100,200,400,700])
        self.assertEqual(result,{700:Decimal(-2),400:Decimal(5),200:Decimal(2)})
        self.assertEqual(X.replay_sizes(fills,"BTC",Decimal(-1),1000,[200,400,700]),{700:Decimal(-1)})

    def test_same_timestamp_chain(self):
        fills=[fill(100,1,0,1,coin="ETH"),fill(500,3,3,2),fill(500,2,1,2)]
        self.assertEqual(X.replay_sizes(fills,"BTC",5,1000,[300,700]),{700:Decimal(5),300:Decimal(1)})
        self.assertEqual(X.replay_sizes([], "BTC",5,1000,[300]),{})

    def test_collect_complete_and_failed_cohorts(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H,"DB",pathlib.Path(d)/"x.sqlite"), patch.object(H,"wallet_config",return_value=(A,)):
            def cohort(wallets, coin):
                if coin=="ETH": raise H.C.CompositeError("upstream",kind="upstream")
                return [{"side":"Short","notional":2000000,"pnl":99}], "2026-12-18T12:00:00+00:00"
            with patch.object(H,"_cohort",side_effect=cohort):
                report=X.collect_once()
            self.assertEqual(report["BTC"],"recorded")
            self.assertTrue(report["ETH"].startswith("failed:"))
            self.assertEqual(X.history("BTC")["results"][0]["net_usd"],-2000000)
            self.assertFalse(X.history("ETH")["results"])

    def test_chart_does_not_connect_missing_days(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H,"DB",pathlib.Path(d)/"x.sqlite"), patch.object(H,"wallet_config",return_value=(A,)):
            key=H.cohort_key((A,),"BTC")
            H.record(key,"2026-12-15T12:00:00+00:00",{"net_usd":-100})
            H.record(key,"2026-12-17T12:00:00+00:00",{"net_usd":-300})
            chart=X.history("BTC")["data"][0]
            self.assertEqual(chart["y"],[-100,None,-300])
            self.assertFalse(chart["connectgaps"])

    def test_backfill_no_missing_wallet_imputation(self):
        with tempfile.TemporaryDirectory() as d, patch.object(H,"DB",pathlib.Path(d)/"x.sqlite"), patch.object(H,"wallet_config",return_value=(A,B)), patch.object(X,"candles",return_value={300:Decimal(50000),700:Decimal(50000)}):
            def api(payload):
                if payload["type"]=="clearinghouseState": return state()
                return [fill(100,1,0,1,coin="ETH")] if payload["user"]==A else [fill(600,1,0,1,coin="ETH")]
            with patch.object(H,"_post",side_effect=api):
                self.assertEqual(X.backfill("BTC")["covered_days"],1)
            report=X.history("BTC")
            self.assertEqual(len(report["results"]),1)
            self.assertEqual(report["results"][0]["net_usd"],5000000)
            self.assertEqual(report["results"][0]["method"],"Reconstructed")


if __name__=="__main__":
    unittest.main()
