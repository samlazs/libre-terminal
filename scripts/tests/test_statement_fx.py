"""Company financials shown in another currency: flows and per-share figures at the average of the daily rates of the period,
balances at the rate of the balance sheet date, share counts and rates unchanged, the reported rows never touched.

Every figure is worked by hand. Rates: one fixing every Thursday.
  dollars per euro: 2024 1.05 | 2025 by quarter 1.00, 1.10, 1.20, 1.30 (13 Thursdays each) | 2026 1.40
  yen per euro:     2024 150  | 2025 and 2026 160
SAP.DE in USD   FY2025 (1 January to 31 December): mean (1.00 + 1.10 + 1.20 + 1.30) / 4 = 1.15
                  revenue 36800 x 1.15 = 42320, diluted EPS 6.25 x 1.15 = 7.1875, diluted shares 1168, tax rate 0.28
                FY2024: 34176 x 1.05 = 35884.8
                LTM to 2026-09-30 (from 2025-10-01): (13 x 1.30 + 39 x 1.40) / 52 = 1.375; revenue 37200 x 1.375 = 51150
                balance sheet 2025-12-31: the fixing of 25 December, 1.30: total assets 70000 x 1.30 = 91000, shares 1229 unchanged
                cash flow FY2025: operating cash flow 9000 x 1.15 = 10350; cash at the start 9600 x 1.05 = 10080 (rate of 31 December
                2024), at the end 8200 x 1.30 = 10660
7203.T in EUR   FY to 2025-12-31 at 160 yen: 3200000 / 160 = 20000; in USD 3200000 x 1.15 / 160 = 23000
TSM in USD      the ECB has no TWD: Yahoo's 32 TWD per dollar: 3200000 / 32 = 100000
LTM cash flow   the cash at the start and the end of the twelve months, never the sum of four quarters' balances
"""

import copy
import datetime as dt
import io
import urllib.parse
import zipfile
from unittest.mock import patch

from _common import check, check_as_of, done, refused

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import financials as F
from composite.equity import statement_fx as X


def ecb_zip(drop=()):
    rows, d = [], dt.date(2024, 1, 4)
    while d <= dt.date(2026, 10, 1):
        usd = {2024: 1.05, 2026: 1.40}.get(d.year) or 1.0 + 0.1 * ((d.month - 1) // 3)
        if d not in drop:
            rows.append(f"{d},{usd:.2f},{150 if d.year == 2024 else 160},N/A,")
        d += dt.timedelta(days=7)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("eurofxref-hist.csv", "Date,USD,JPY,RUB,\n" + "\n".join(reversed(rows)))
    return buf.getvalue()


INC = [{"period_ending": "2025-12-31", "total_revenue": 36800, "diluted_eps": 6.25, "diluted_average_shares": 1168, "tax_rate_for_calcs": 0.28},
       {"period_ending": "2024-12-31", "total_revenue": 34176, "diluted_eps": 2.68, "diluted_average_shares": 1175, "tax_rate_for_calcs": 0.30}]
INC_Q = [{"period_ending": e, "total_revenue": v, "diluted_eps": 1.5, "diluted_average_shares": 1168}
         for e, v in (("2025-09-30", 9100), ("2025-12-31", 9700), ("2026-03-31", 9000), ("2026-06-30", 9200), ("2026-09-30", 9300))]
BAL = [{"period_ending": "2025-12-31", "total_assets": 70000, "ordinary_shares_number": 1229}]
CASH = [{"period_ending": "2025-12-31", "operating_cash_flow": 9000, "beginning_cash_position": 9600, "end_cash_position": 8200}]
CASH_Q = [{"period_ending": e, "operating_cash_flow": 2000, "beginning_cash_position": a, "end_cash_position": b}
          for e, a, b in (("2025-12-31", 8100, 8200), ("2026-03-31", 8200, 8900), ("2026-06-30", 8900, 8500), ("2026-09-30", 8500, 9400))]
YEN = [{"period_ending": "2025-12-31", "total_revenue": 3200000}]
AAPL = [{"period_ending": "2025-09-27", "total_revenue": 416161, "reported_currency": "USD", "fiscal_period": "FY"}]
DATA = {("income", "SAP.DE", "annual"): INC, ("income", "SAP.DE", "quarter"): INC_Q, ("balance", "SAP.DE", "annual"): BAL,
        ("cash", "SAP.DE", "annual"): CASH, ("cash", "SAP.DE", "quarter"): CASH_Q, ("income", "7203.T", "annual"): YEN,
        ("income", "TSM", "annual"): YEN, ("income", "AAPL", "annual"): AAPL, ("income", "LADA.ME", "annual"): YEN}
CCY = {"SAP.DE": "EUR", "7203.T": "JPY", "TSM": "TWD", "LADA.ME": "RUB"}


def backend(url):
    u = urllib.parse.urlparse(url)
    q = dict(urllib.parse.parse_qsl(u.query))
    if u.path.endswith("/metrics"):
        return {"results": [{"symbol": q["symbol"], "currency": CCY.get(q["symbol"])}]}
    got = DATA.get((u.path.rsplit("/", 1)[-1], q["symbol"], q["period"]))
    return {"results": got} if got is not None else "http404"


def run(symbol, statement="income", ecb=None, yahoo=None, **kw):
    C._cache.clear()
    C.reset_outbound()
    if C.CACHE_DIR.exists():
        for f in [*C.CACHE_DIR.glob("fin_*.json"), *C.CACHE_DIR.glob("ecb_fx*.json")]:
            f.unlink()
    with no_retry_delays(), serve({r"/equity/fundamental/": backend, r"eurofxref-hist\.zip": ecb_zip() if ecb is None else ecb}) as rec, \
            patch.object(C, "history", yahoo or (lambda syms, start: {s: [] for s in syms})):
        out = C.dispatch("financials", {"symbol": symbol, "statement": statement, "source": "yfinance" if symbol == "TSM" else "auto", **kw})
    return out, rec


def near(a, b):
    return a is not None and abs(a - b) < 1e-6


# ---- euros in dollars: flows at the average of the year, shares and rates as they are
out, _ = run("SAP.DE", currency="USD")
check_as_of("financials", out, "2026-09-30", "SAP.DE in USD")
ltm, fy25, fy24 = out["results"]
check(near(fy25["total_revenue"], 42320) and near(fy25["diluted_eps"], 7.1875), f"FY2025 at 1.15: revenue 42320, EPS 7.1875 ({fy25['total_revenue']}, {fy25['diluted_eps']})")
check(fy25["diluted_average_shares"] == 1168 and fy25["tax_rate_for_calcs"] == 0.28, "share counts and the tax rate are not translated")
check(near(fy24["total_revenue"], 35884.8), f"FY2024, no year before it in the source: twelve months at 1.05 ({fy24['total_revenue']})")
check(ltm["fiscal_period"] == "LTM" and near(ltm["total_revenue"], 51150), f"LTM: twelve months at 1.375 ({ltm['total_revenue']})")
check(out["currency"] == "USD" and out["reported_currency"] == "EUR" and all(r["reported_currency"] == "EUR" and r["presentation_currency"] == "USD" for r in out["results"]),
      "the answer is in USD and still says the company reports in EUR")
check(fy25["fx_note"] == "1 EUR = 1.15 USD, average of the daily rates 2025-01-01 to 2025-12-31", f"each column names its rate ({fy25['fx_note']})")
check(any("not figures the company reported" in n for n in out["notes"]) and "shown in USD" in out["convention"], "said on the card")
check([s["name"] for s in out["sources"]] == ["Yahoo Finance", "ECB"] and out["status"] == "ok", "both sources named")

# ---- the balance sheet at the rate of its date, the cash of the cash flow at the rates of its own days
out, _ = run("SAP.DE", "balance", currency="USD")
check_as_of("financials", out, "2025-12-31", "SAP.DE balance in USD")
r = out["results"][0]
check(near(r["total_assets"], 91000) and r["ordinary_shares_number"] == 1229, f"balance at 1.30, the last fixing before the date ({r['total_assets']})")
check(r["fx_note"] == "1 EUR = 1.3 USD, on 2025-12-31", r["fx_note"])
out, _ = run("SAP.DE", "cash", currency="USD")
ltm, r = out["results"]
check(near(r["operating_cash_flow"], 10350) and near(r["beginning_cash_position"], 10080) and near(r["end_cash_position"], 10660),
      f"cash flow: 9000 x 1.15, start 9600 x 1.05, end 8200 x 1.30 ({r})")

# ---- reported: the LTM column carries balances, never their sum, and nothing is asked of the ECB
out, rec = run("SAP.DE", "cash")
ltm = out["results"][0]
check(ltm["operating_cash_flow"] == 8000 and ltm["beginning_cash_position"] == 8100 and ltm["end_cash_position"] == 9400,
      f"LTM cash: 8100 at the start of the four quarters, 9400 at the end ({ltm['beginning_cash_position']}, {ltm['end_cash_position']})")
check(out["currency"] == "EUR" and "presentation_currency" not in ltm and not any("ecb" in u for u in rec.urls), "reported: no rate asked, no row changed")
fy = {"period_ending": "2025-06-30", "cash_at_beginning_of_period": 10.0, "cash_at_end_of_period": 20.0, "x": 100.0}
ytd = [{"period_ending": "2026-03-31", "period_beginning": "2025-07-01", "cash_at_beginning_of_period": 20.0, "cash_at_end_of_period": 26.0, "x": 90.0},
       {"period_ending": "2025-03-31", "period_beginning": "2024-07-01", "cash_at_beginning_of_period": 10.0, "cash_at_end_of_period": 17.0, "x": 70.0}]
got, _ = F.ltm(fy, ytd)
check((got["x"], got["cash_at_beginning_of_period"], got["cash_at_end_of_period"]) == (120.0, 17.0, 26.0), f"year-to-date LTM: from 17 a year ago to 26 ({got})")

# ---- yen in euros and in dollars, quarters by their own length
out, _ = run("7203.T", currency="eur")
check(near(out["results"][0]["total_revenue"], 20000) and out["currency"] == "EUR", f"yen in euros at 160 ({out['results'][0]['total_revenue']})")
out, _ = run("7203.T", currency="USD")
check(near(out["results"][0]["total_revenue"], 23000), f"yen in dollars, the cross of each day ({out['results'][0]['total_revenue']})")
out, _ = run("SAP.DE", period="quarter", currency="USD")
q = {r["period_ending"]: r for r in out["results"]}
check(near(q["2025-12-31"]["total_revenue"], 9700 * 1.3) and "2025-10-01 to 2025-12-31" in q["2025-12-31"]["fx_note"], "a quarter at its own average")
check(near(q["2025-09-30"]["total_revenue"], 9100 * 1.2) and "2025-07-01" in q["2025-09-30"]["fx_note"], f"the oldest quarter: as long as the same one a year later ({q['2025-09-30']['fx_note']})")
check([str(b) for b in F._starts([{"period_ending": "2026-06-30"}, {"period_ending": "2025-12-31"}, {"period_ending": "2025-09-30"}], "quarter")]
      == ["2026-04-01", "2025-10-01", "2025-07-02"], "a quarter the source lacks does not stretch the one after it")
check([str(b) for b in F._starts([{"period_ending": "2026-06-30"}, {"period_ending": "2025-12-31"}], "quarter")] == ["2026-01-01", "2025-07-03"], "half-yearly reports")
q = [{"period_ending": e, "fiscal_period": f} for e, f in (("2024-12-31", "Q4"), ("2024-06-30", "Q2"), ("2023-12-31", "Q4"), ("2023-06-30", "Q2"))]
check([str(b) for b in F._starts(q, "quarter")] == ["2024-07-01", "2024-01-01", "2023-07-01", "2022-12-31"], f"half years a source labels Q2 and Q4 (HSBC) are half years ({F._starts(q, 'quarter')})")
q = [{"period_ending": e, "fiscal_period": f} for e, f in (("2026-08-30", "Q4"), ("2026-05-10", "Q3"), ("2026-02-15", "Q2"), ("2025-11-23", "Q1"), ("2025-08-31", "Q4"))]
check([str(b) for b in F._starts(q, "quarter")] == ["2026-05-11", "2026-02-16", "2025-11-24", "2025-09-01", "2025-05-12"], f"a fourth quarter of 16 weeks (Costco), the oldest as long as a year later ({F._starts(q, 'quarter')})")
check(F._starts([{"period_ending": "2026-06-30"}], "quarter") == [None], "a lone interim without a label: its length is not guessed")

q = [{"period_ending": e, "fiscal_period": f} for e, f in (("2025-03-31", "Q1"), ("2024-12-31", "Q4"), ("2024-06-30", "H1"))]
check(str(F._starts(q, "quarter")[2]) == "2024-01-01", "a half year said to be one, among quarters")

# ---- the same currency: nothing to translate
out, rec = run("AAPL", currency="USD")
check(out["results"][0]["total_revenue"] == 416161 and "fx_note" not in out["results"][0] and not any("ecb" in u for u in rec.urls), "USD in USD: the reported rows")

# ---- a rate that is missing: blank and said, never yesterday's or another period's
gone = {dt.date(2025, 5, 1) + dt.timedelta(days=7 * i) for i in range(3)}
out, _ = run("SAP.DE", ecb=ecb_zip(gone), currency="USD")
ltm, fy25, fy24 = out["results"]
check(fy25["total_revenue"] is None and fy25["diluted_average_shares"] == 1168 and near(ltm["total_revenue"], 51150), "three weeks without a fixing: that year is blank")
check(any("No exchange rate for the periods to 2025-12-31: left blank." in n for n in out["notes"]), f"said ({out['notes']})")

# ---- a currency the ECB does not publish (never, or no longer): Yahoo for both sides; the ECB down: Yahoo, said
days = [(dt.date(2023, 12, 1) + dt.timedelta(days=i)).isoformat() for i in range(1060)]


def yahoo(syms, start):
    level = {"TWD=X": 32.0, "RUB=X": 80.0, "EUR=X": 0.8}
    out = {s: [(d, level[s]) for d in days] for s in syms}
    if "TWD=X" in out:
        out["TWD=X"][400] = (days[400], 3200.0)            # a tick on the wrong scale
    return out


out, rec = run("TSM", yahoo=yahoo, currency="USD")
check(near(out["results"][0]["total_revenue"], 100000) and out["status"] == "ok", f"TWD at Yahoo's 32, the bad tick left out ({out['results'][0]['total_revenue']})")
check([s["name"] for s in out["sources"]] == ["Yahoo Finance", "Yahoo Finance"] and "Yahoo Finance closes" in out["convention"], "Yahoo named as the source of the rate")
out, _ = run("LADA.ME", yahoo=yahoo, currency="EUR")
check(near(out["results"][0]["total_revenue"], 3200000 / 80 * 0.8), "RUB: the ECB stopped in 2022, both sides from Yahoo")
out, _ = run("SAP.DE", ecb="http5xx", yahoo=yahoo, currency="USD")
check(near(out["results"][1]["total_revenue"], 36800 / 0.8) and out["status"] == "fallback", f"the ECB does not answer: Yahoo, said ({out['status']}, {out['notes']})")

# ---- no rate at all, no currency named, a currency not offered
for kw, kind in (({"ecb": "http5xx"}, "upstream"), ):
    try:
        run("SAP.DE", currency="USD", **kw)
        got = "answered"
    except C.CompositeError as e:
        got = C.kind_of(e)
    check(got == kind, f"no exchange rate: an error, not figures in the wrong currency ({got})")
refused("financials", {"symbol": "SAP.DE", "currency": "BTC"}, "input")
try:
    X.convert({"results": [], "statement": "income", "currency": None}, "USD", [], None)
    got = "answered"
except C.CompositeError as e:
    got = C.kind_of(e)
check(got == "not_covered", f"a source that names no currency is not translated ({got})")

# ---- the reported answer in the cache is never changed by a translation
base = {"results": [dict(INC[0], total_revenue=36800.0, reported_currency="EUR")], "statement": "income", "currency": "EUR", "convention": "c", "sources": [F.YAHOO_SRC]}
kept = copy.deepcopy(base)
with patch.object(X, "rates", return_value=X.Rates([(d, 1.5) for d in days], X.ECB_SRC, "ECB")):
    new = X.convert(base, "USD", [dt.date(2025, 1, 1)], F._fx_kind)
check(base == kept and near(new["results"][0]["total_revenue"], 55200), "convert answers new rows")

done("test_statement_fx")
