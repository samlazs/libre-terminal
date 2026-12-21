"""Hand-calculated Treasury monitor parsing and calculation cases."""
import importlib.util
import pathlib
import sys
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
# Pure calculations can be tested independently of external feeds.
if "composite" not in sys.modules:
    sys.modules["composite"] = types.ModuleType("composite")
spec = importlib.util.spec_from_file_location("treasury_monitor", ROOT / "terminal/composite/macro/treasury_monitor.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

ARCHIVE = '''"Historical data","Millions of dollars"
"Ireland",11401,"2015-01","150,000","100,000","50,000"
"Grand Total",99996,"2015-01","6,000,000","5,000,000","1,000,000"
"Ireland",11401,"2025-10","300,000","200,000","100,000"
"Grand Total",99996,"2025-10","8,000,000","7,000,000","1,000,000"
'''
CURRENT = """country\tcountry_code\tdate\tfor_treas_pos\tfor_treas_net\tfor_lt_treas_pos\tfor_lt_treas_net\tfor_lt_treas_valchg\tfor_st_treas_pos\tfor_st_treas_net
Ireland\t11401\t2025-10\t310000\tn.a.\t210000\tn.a.\tn.a.\t100000\tn.a.
Grand Total\t99996\t2025-10\t8000000\tn.a.\t7000000\tn.a.\tn.a.\t1000000\tn.a.
Ireland\t11401\t2026-09\t350000\t2000\t240000\t1000\t10000\t110000\t1000
Grand Total\t99996\t2026-09\t9000000\t0\t7900000\t0\t0\t1100000\t0
Ireland\t11401\t2026-10\t360000\t3000\t240000\t1000\t6000\t120000\t2000
Grand Total\t99996\t2026-10\t9000000\t4000\t7800000\t1000\t0\t1200000\t3000
"""

class TestTreasuryMonitor(unittest.TestCase):
    def setUp(self):
        self.rows = m.combine(m.parse_table(ARCHIVE, historical=True), m.parse_table(CURRENT))
        self.ireland = {r["date"]: r for r in self.rows if r["country"] == "Ireland"}

    def test_merge_and_units(self):
        self.assertEqual(self.ireland["2015-01-31"]["holdings"], 150)
        self.assertEqual(self.ireland["2025-10-31"]["holdings"], 310)
        self.assertEqual(m._latest(self.rows), "2026-10-31")

    def test_reported_sales_not_changes(self):
        r = self.ireland["2026-10-31"]
        self.assertEqual(r["change_mom"], 10)
        self.assertEqual(r["change_yoy"], 50)
        self.assertEqual(r["net_sales"], 3)
        self.assertEqual(r["share"], 4)

    def test_missing_is_not_zero(self):
        self.assertIsNone(self.ireland["2015-01-31"]["net_sales"])
        self.assertIsNone(self.ireland["2025-10-31"]["change_mom"])
        self.assertEqual(m._amount("0"), 0)
        self.assertIsNone(m._amount("n.a."))

    def test_invalid_source(self):
        with self.assertRaises(ValueError):
            m.parse_table("<html>error</html>")

if __name__ == "__main__":
    unittest.main()
