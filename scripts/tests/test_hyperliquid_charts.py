"""Offline regression checks for native charting and streaming aggregation."""
import pathlib
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "terminal"))
from composite.markets import hyperliquid as H, hyperliquid_charts as CH, hyperliquid_flow as FL


class ChartTests(unittest.TestCase):
    def test_completed_candle(self):
        raw = [{"t":0,"T":CH.DAY-1,"o":"10","h":"12","l":"9","c":"11","v":"123"},
               {"t":CH.DAY,"T":2*CH.DAY-1,"o":"10","h":"12","l":"9","c":"11","v":"123"}]
        self.assertEqual(list(CH.price_rows(raw, CH.DAY+100)), ["1970-01-01"])
        self.assertEqual(CH.price_rows(raw, CH.DAY)["1970-01-01"]["volume"],123)

    def test_funding_full_days(self):
        raw = [{"time":i*CH.HOUR, "fundingRate":"0.0001"} for i in range(24)]
        self.assertAlmostEqual(CH.funding_days(raw, CH.DAY)["1970-01-01"], .24)
        self.assertEqual(CH.funding_days(raw[:-1], CH.DAY), {})

    def test_oi_latest(self):
        with tempfile.TemporaryDirectory() as td, patch.object(H,"DB",pathlib.Path(td)/"test.db"), patch.object(H,"CLOUD_READ",False):
            CH.record_market([{"coin":"BTC","mark":100,"oi_usd":200}], "2025-01-01T22:00:00+00:00")
            CH.record_market([{"coin":"BTC","mark":100,"oi_usd":100}], "2025-01-01T10:00:00+00:00")
            with CH._db_read() as db:
                self.assertEqual(db.execute("SELECT oi_usd,oi_base FROM market_daily").fetchone(),(200,2))

    def test_liquidation(self):
        bins, omitted = CH.liquidation_bins([{"liquidation":91,"notional":200,"side":"Long"},{"liquidation":None,"notional":100,"side":"Short"}],100)
        self.assertEqual(bins[-5]["Long"],200)
        self.assertEqual(omitted,1)

    def test_combined(self):
        missing = dict(market={}, funding={}, observed={}, reconstructed={})
        with patch.object(CH,"local_data",return_value=missing), patch.object(CH,"prices",return_value={CH._grid()[-2]:{"open":1,"high":2,"low":1,"close":2}}), patch.object(CH.C,"cache",return_value={}):
            chart=CH.combined()
            self.assertEqual(chart["status"],"partial")
            self.assertEqual(chart["layout"]["xaxis"]["anchor"],"y4")
            self.assertEqual(chart["data"][3]["yaxis"],"y3")
            self.assertTrue(all(v is None for v in chart["data"][3]["y"]))

    def test_trade_complete_dedup_and_gap(self):
        f = FL.Flow()
        f.on_message({"channel":"subscriptionResponse","data":{"subscription":{"type":"trades","coin":"BTC"}}}, 1)
        def trade(hour, side, tid):
            return {"channel":"trades","data":[{"coin":"BTC","time":hour+5,"side":side,"tid":tid,"px":"10","sz":"2"}]}
        f.on_message(trade(0,"B",1),5)
        f.on_message(trade(FL.HOUR,"B",2),FL.HOUR+5)
        f.on_message(trade(FL.HOUR,"B",2),FL.HOUR+5)
        f.on_message(trade(FL.HOUR,"A",3),FL.HOUR+10)
        self.assertEqual(f.complete(2*FL.HOUR), [])
        self.assertEqual(f.complete(2*FL.HOUR+FL.GRACE), [("BTC",FL.HOUR,20,20,2)])
        self.assertEqual(FL.series({0:(20,5),2:(3,8)},[0,1,2]),([15,None,-5],[15,None,-5]))


if __name__ == "__main__":
    unittest.main()
