"""The 'Original filing' link of each column of an SEC statement (Company > Financials): the report whose own period is the
column's, never a later one that repeats it, never an amendment, and none on the last-twelve-months column.

Fixture company 320193, fiscal years to the last Saturday of September:
  10-K 0000320193-25-000026 for 2025-09-27 | 10-K/A -000030 for the same period | 10-K 0000320193-24-000079 for 2024-09-28
  10-Q 0000320193-25-000006 for 2024-12-28 | 10-K for 2023-09-30 only in the history of total assets (0000320193-23-000123),
  where the 2024 report also gives the balance of 2023-09-30 as its comparative
"""

import urllib.parse
from unittest.mock import patch

from _common import check, check_as_of, done

import composite as C
from _fixtures import no_retry_delays, serve
from composite.equity import financials as F
from composite.equity import statement_filings as L

FILED = [("10-K/A", "2025-09-27", "2025-12-01", "0000320193-25-000030"), ("8-K", "2025-10-30", "2025-10-30", "0000320193-25-000024"),
         ("10-K", "2025-09-27", "2025-10-31", "0000320193-25-000026"), ("10-Q", "2024-12-28", "2025-01-31", "0000320193-25-000006"),
         ("10-K", "2024-09-28", "2024-11-01", "0000320193-24-000079")]


def submissions(rows, older=True):
    keys = ("form", "reportDate", "filingDate", "accessionNumber")
    return {"filings": {"recent": {k: [r[i] for r in rows] for i, k in enumerate(keys)}, "files": [{"name": "x"}] if older else []}}


ASSETS = {"units": {"USD": [
    {"end": "2023-09-30", "val": 364980, "accn": "0000320193-23-000123", "form": "10-K", "filed": "2023-11-03"},
    {"end": "2022-09-24", "val": 352583, "accn": "0000320193-23-000123", "form": "10-K", "filed": "2023-11-03"},
    {"end": "2023-09-30", "val": 364980, "accn": "0000320193-24-000079", "form": "10-K", "filed": "2024-11-01"},
    {"end": "2024-09-28", "val": 359241, "accn": "0000320193-24-000079", "form": "10-K", "filed": "2024-11-01"},
    {"end": "2023-09-30", "val": 364980, "accn": "0000320193-24-000008", "form": "10-Q", "filed": "2024-02-02"},
    {"end": "2023-12-30", "val": 344085, "accn": "0000320193-24-000008", "form": "10-Q", "filed": "2024-02-02"}]}}


def rows(*ends, fp="FY", ccy="USD"):
    return [{"period_ending": e, "fiscal_period": fp, "total_revenue": 100000, "total_assets": 300000, "reported_currency": ccy} for e in ends]


FY = ("2025-09-27", "2024-09-28", "2023-09-30", "2022-09-24")
QUARTERS = [("2024-12-28", "Q1"), ("2025-03-29", "Q2"), ("2025-06-28", "Q3"), ("2025-09-27", "Q4"), ("2025-12-27", "Q1")]


def backend(url):
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
    if q["provider"] == "yfinance":
        return {"results": rows("2025-12-31")} if "metrics" not in url else {"results": [{"currency": "EUR"}]}
    return {"results": rows(*FY) if q["period"] == "annual" else [rows(e, fp=fp)[0] for e, fp in QUARTERS]}


def run(sub=None, assets=None, **kw):
    C._cache.clear()
    C.reset_outbound()
    for pat in ("fin_*.json", "sec_submissions*.json", "sec_assets*.json", "sec_company_tickers*.json", "ecb_fx*.json"):
        for f in C.CACHE_DIR.glob(pat) if C.CACHE_DIR.exists() else ():
            f.unlink()
    routes = {r"/equity/fundamental/": backend, r"company_tickers\.json": {"0": {"ticker": "AAPL", "cik_str": 320193}, "1": {"ticker": "XOM", "cik_str": 2115436}},
              r"/submissions/": sub or submissions(FILED), r"us-gaap/Assets\.json": assets or ASSETS}
    with no_retry_delays(), serve(routes) as rec:
        return C.dispatch("financials", {"symbol": "AAPL", **kw}), rec


def link(r):
    return (r.get("filing_url") or "").rsplit("/", 1)[-1].replace("-index.htm", "") or None


# ---- annual: each year its own report, the LTM column none
out, rec = run()
check_as_of("financials", out, "2025-12-27", "with filing links")
got = {r["period_ending"]: r for r in out["results"]}
check(out["results"][0]["fiscal_period"] == "LTM" and "filing_url" not in out["results"][0], "LTM blends several reports: no link")
check(got["2025-09-27"]["filing_url"] == "https://www.sec.gov/Archives/edgar/data/320193/000032019325000026/0000320193-25-000026-index.htm",
      f"FY2025: the 10-K, not its amendment ({got['2025-09-27'].get('filing_url')})")
check((got["2025-09-27"]["filing_form"], got["2025-09-27"]["filing_date"]) == ("10-K", "2025-10-31"), "with its form and the day it was filed")
check(link(got["2024-09-28"]) == "0000320193-24-000079", "FY2024: its own 10-K")
check(link(got["2023-09-30"]) == "0000320193-23-000123", f"FY2023, past the recent list: the report of that year, not the later ones that repeat its balance ({link(got['2023-09-30'])})")
check("filing_url" not in got["2022-09-24"], "FY2022 is only a comparative of a later report: no link")
check(out["status"] == "ok", "complete")

# ---- balance sheet: the latest quarter is one report; quarters: the fourth is in the 10-K
out, _ = run(sub=submissions(FILED + [("10-Q", "2025-12-27", "2026-01-30", "0000320193-26-000005")]), statement="balance")
check(out["results"][0]["fiscal_period"] == "MRQ" and link(out["results"][0]) == "0000320193-26-000005", "MRQ: the 10-Q it is from")
out, _ = run(period="quarter")
got = {r["period_ending"]: link(r) for r in out["results"]}
check(got["2025-09-27"] == "0000320193-25-000026" and got["2024-12-28"] == "0000320193-25-000006" and got["2025-03-29"] is None, f"quarters ({got})")

# ---- a translated statement keeps its links
with patch("composite.equity.statement_fx.rates", return_value=type("R", (), {"average": lambda s, a, b: 0.5, "on": lambda s, d: 0.5, "source": C.src("x"), "name": "x"})()):
    out, _ = run(currency="EUR")
check(link(out["results"][1]) == "0000320193-25-000026" and out["results"][1]["total_revenue"] == 50000, "in euros: the same links")

# ---- everything found in the recent list: the history is not asked; Yahoo's figures have no report behind them
full = submissions(FILED + [("10-K", "2023-09-30", "2023-11-03", "0000320193-23-000123"), ("10-K", "2022-09-24", "2022-10-28", "0000320193-22-000106")])
out, rec = run(sub=full)
check(link(out["results"][-1]) == "0000320193-22-000106" and not any("Assets.json" in u for u in rec.urls), "all in the recent list: one request")
out, rec = run(source="yfinance")
check(all("filing_url" not in r for r in out["results"]) and not any("sec.gov" in u for u in rec.urls), "Yahoo's statements: no link, SEC not asked")

# ---- the older reports do not answer: the links from the recent list stay
out, _ = run(assets="http5xx")
got = {r["period_ending"]: link(r) for r in out["results"]}
check(got["2025-09-27"] == "0000320193-25-000026" and got["2023-09-30"] is None and out["status"] == "partial" and any("older original filings" in n for n in out["notes"]),
      f"history down: only its links are missing, said ({got}, {out['notes']})")

# ---- the filing list does not answer: the statement stands, the missing links are said
out, _ = run(sub="http5xx")
check(out["status"] == "partial" and len(out["results"]) == 5 and all("filing_url" not in r for r in out["results"])
      and any("links to the original filings" in n for n in out["notes"]), f"no filing list: figures without links, said ({out['status']}, {out['notes']})")

# ---- the nearest period, the same day first, the earliest filed first, a yearly column only from a yearly report
r = [("2025-12-31", "2026-02-10", "b", "10-K", "1"), ("2025-12-28", "2026-02-11", "a", "10-K", "1"), ("2025-12-28", "2026-03-01", "c", "10-K", "1")]
check(L.match(r, "2025-12-28", True)[2] == "a" and L.match(r, "2025-12-30", True)[2] == "b" and L.match(r, "2025-12-10", True) is None, "match: day, then nearness, then filing date")
check(L.match([("2025-12-31", "2026-02-10", "q", "10-Q", "1")], "2025-12-31", True) is None, "a 10-Q is not the report of a fiscal year")

# ---- a company that changed its reporting currency: the SEC backend names the most frequent one on every row
dated = [{"period_ending": e, "reported_currency": "EUR", "net_income": 1.0} for e in ("2025-12-31", "2024-12-31", "2023-12-31")]
with patch.object(L, "currencies", return_value={"2025-12-31": {"USD"}, "2024-12-31": {"USD"}, "2023-12-31": {"EUR"}}) as asked:
    try:
        F._one_currency("ARGX", dated, "IFRS")
        check(False, "a latest year filed in dollars is not shown as euros")
    except C.CompositeError as e:
        check(C.kind_of(e) == "not_covered" and "ARGX changed its reporting currency to USD" in str(e) and "http" not in str(e), f"latest year in another currency: refused with the reason ({e})")
    check(F._one_currency("ARGX", dated[2:], "IFRS") == dated[2:], "years filed in the currency named stay")
with patch.object(L, "currencies", return_value={"2025-12-31": {"EUR", "USD"}, "2024-12-31": {"EUR"}, "2023-12-31": {"DKK"}}) as asked:
    check(F._one_currency("X", dated, "US GAAP") == dated[:2], "a convenience translation is no change of currency; an older year in another one is left out")
    F._one_currency("AAPL", [dict(r, reported_currency="USD") for r in dated], "US GAAP")
    check(asked.call_count == 1, "a U.S. company is not asked about")
with patch.object(F.C, "api_full", return_value={"results": [dict(r) for r in dated]}), patch.object(L, "currencies", return_value={"2023-12-31": {"DKK"}}):
    got, extra = F._get("X", "income", "sec", "annual", 5)
    check(len(got) == 2 and extra["other_currency"] == ["2023-12-31"], f"the year left out is named ({extra})")
# a company that moved from IFRS in euros to US GAAP in dollars: most of its tags are US GAAP, the euro years still are not dollars
moved = [dict(r, reported_currency="USD") for r in dated]
tags = {"results_metadata": {"fields": {"net_income": {"sources": {"2025-12-31": "us-gaap:ProfitLoss", "2024-12-31": "us-gaap:ProfitLoss", "2023-12-31": "ifrs-full:ProfitLoss"}}}}}
with patch.object(F.C, "api_full", return_value={"results": moved, "extra": tags}), patch.object(L, "currencies", return_value={"2023-12-31": {"EUR"}, "2024-12-31": {"EUR", "USD"}}):
    got, extra = F._get("CRH", "cash", "sec", "annual", 5)
    check(F._standard(tags)[0] == "US GAAP" and [r["period_ending"] for r in got] == ["2025-12-31", "2024-12-31"] and extra["other_currency"] == ["2023-12-31"],
          f"a euro year among US GAAP ones in dollars is left out and named ({got}, {extra.get('other_currency')})")
with patch.object(F, "_get", lambda sym, s, *a: (moved, {"x": ["ifrs-full:Revenue" if s == "income" else "us-gaap:Assets"]})):
    try:
        F._set_of("CRH", "sec")
        check(False, "statements on two accounting standards are no set")
    except C.CompositeError as e:
        check(C.kind_of(e) == "not_covered" and "different accounting standards" in str(e), f"two standards: not covered, not an outage ({C.kind_of(e)}: {e})")
C.reset_runtime_caches()
C._backoff.clear()
C.reset_outbound()
for f in C.CACHE_DIR.glob("sec_assets*.json"):
    f.unlink()
old, new = ({"units": {u: [{"end": e, "accn": "1", "form": "20-F", "filed": e}]}} for u, e in (("JPY", "2020-03-31"), ("USD", "2025-03-31")))
with no_retry_delays(), serve({r"us-gaap/Assets": old, r"ifrs-full/Assets": new, r"company_tickers\.json": {"0": {"ticker": "AAPL", "cik_str": 320193}}}):
    check(L.currencies("AAPL") == {"2020-03-31": {"JPY"}, "2025-03-31": {"USD"}}, "a company that moved to other accounting standards: both histories")
with patch.object(L, "currencies", return_value={}):
    check(F._one_currency("X", dated, "IFRS") == dated, "nothing on record: the source's word stands")

done("test_statement_filings")
