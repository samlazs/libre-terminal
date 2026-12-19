"""Offline regression tests for historical portfolio stress analysis."""
import datetime as dt
import math
import pathlib
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[2]/"terminal"))
from _common import covered, check_as_of
import composite as C
import stress_test as S


class StressTests(unittest.TestCase):
    def test_weights_and_limit(self):
        self.assertEqual(S.weights_for("30,70",2),[.3,.7])
        self.assertEqual(S.weights_for("",2),[.5,.5])
        for bad in ["30,50","-1,101","nan,100","50,25,25"]:
            with self.assertRaises(C.CompositeError):
                S.weights_for(bad,2)
        self.assertEqual(len(S.parse_symbols(",".join("S"+str(i) for i in range(60)))),60)
        with self.assertRaises(C.CompositeError):
            S.parse_symbols("SPY,SPY")
        with self.assertRaises(C.CompositeError):
            S.parse_symbols(",".join("S"+str(i) for i in range(61)))

    def test_common_intervals(self):
        series={"A":[("2020-01-01",10),("2020-01-02",20),("2020-01-03",30)],
                "B":[("2020-01-01",10),("2020-01-03",20)]}
        dates,px=S.common_prices(series,["A","B"],"2020-01-01","2020-01-03","daily")
        self.assertEqual(dates,["2020-01-01","2020-01-03"])
        self.assertEqual([S.returns(x) for x in px],[[2],[1]])

    def test_portfolio_paths_and_rebalancing(self):
        px=[[10,20,10],[10,10,20]]
        dates=["2020-01-01","2020-02-01","2020-03-01"]
        lines,hold=S.normalized(px,100,[.5,.5],dates,"hold")
        self.assertEqual(lines,[[100,200,100],[100,100,200]])
        self.assertEqual(hold,[100,150,150])
        _,monthly=S.normalized(px,100,[.5,.5],dates,"monthly")
        self.assertEqual(monthly,[100,150,187.5])
        self.assertEqual(S.drawdown_details([100,120,60,120],["2020-01-01","2020-01-02","2020-01-03","2020-01-04"]),(-50.0,"2020-01-03",2))
        self.assertEqual(S.drawdown_details([100,110],dates[:2])[2],0)

    def test_correlation_and_contribution(self):
        px=[[100,110,99,108.9,100],[100,110,99,108.9,100]]
        self.assertAlmostEqual(S.correlation_matrix(px)[0][1],1)
        rc=S.contributions(px,[.25,.75])
        self.assertAlmostEqual(sum(rc),100)
        self.assertAlmostEqual(rc[0],25)
        self.assertIsNone(S.contributions([[100,100,100,100]],[1]))

    def test_metrics_and_small_sample(self):
        vals=[100,90,100]
        m=S.metrics(vals,["2020-01-01","2020-01-02","2020-01-03"],252)
        self.assertAlmostEqual(m[1],-10)
        self.assertEqual(m[3],2)
        self.assertIsNone(m[7]) # no short period annualized CAGR
        self.assertIsNone(m[9]) # no small sample VaR

    def test_all_modes_and_missing_history(self):
        start=dt.date(2019,1,1)
        days=[(start+dt.timedelta(days=i)).isoformat() for i in range(460)]
        history={"SPY":[(d,100+i*.2+math.sin(i)) for i,d in enumerate(days)],
                 "BTC-USD":[(d,100+i*.1+2*math.cos(i)) for i,d in enumerate(days)]}
        with patch.object(C,"history",return_value=history):
            for mode in S.MODES:
                with self.subTest(mode=mode):
                    result=C.dispatch("portfolio_stress",{"analysis":mode})
                    self.assertTrue(result["data"])
                    self.assertTrue(result["sources"])
                    self.assertTrue(result["as_of"])
            out=C.dispatch("portfolio_stress",{})
            covered("portfolio_stress","us",out)
            check_as_of("portfolio_stress",out,"2020-03-31")
            with self.assertRaises(C.CompositeError):
                S.stress_test(symbols="SPY,MISSING")

        with patch.object(C,"history",return_value={"7203.T":history["SPY"],"SPY":history["SPY"]}):
            out=C.dispatch("portfolio_stress",{"symbols":"7203.T,SPY"})
            covered("portfolio_stress","jpy",out)
            self.assertTrue(any("no FX conversion" in n for n in out["notes"]))

    def test_widget(self):
        import xwidgets
        found=[w for w in xwidgets.widgets().values() if w.get("widgetId")=="x_portfolio_stress"]
        self.assertEqual(len(found),1)
        self.assertEqual(found[0]["endpoint"],"/x/portfolio_stress")


if __name__=="__main__":
    unittest.main()
