"""Income statement chart fixtures in whole currency units, through strict dispatch."""

from unittest.mock import patch

from _common import check, check_as_of, covered, done, refused

import composite as C
from composite.core import contract as K
import xwidgets


def chart(**params):
    return C.dispatch("fundamental_chart", params)


def report(provider, ccy, rows):
    return dict(results=rows, currency=ccy, source_provider=provider,
                accounting_standard="US GAAP" if provider == "sec" else "Reported",
                sources=C.financials_sources({"source": provider}), notes=[], convention="Reported income")


for bad in ("", "revenue", "revenue, REVENUE", "revenue,other", "revenue,net_income,op_margin,net_margin,revenue_yoy"):
    refused("fundamental_chart", {"metrics": bad}, "input")
for key, value in (("period", "quarterly"), ("source", "yahoo"), ("include_ltm", "true"),
                   ("limit", 1), ("limit", "3.5"), ("limit", 21)):
    refused("fundamental_chart", {key: value}, "input")

sec = report("sec", "USD", [
    dict(period_ending="2026-03-31", fiscal_period="LTM", is_ltm=True, total_revenue=135e6, total_operating_income=27e6),
    dict(period_ending="2025-12-31", fiscal_period="FY", total_revenue=125e6, total_operating_income=30e6, net_income=15e6),
    dict(period_ending="2024-12-31", fiscal_period="FY", total_revenue=100e6, total_operating_income=20e6, net_income=12e6),
    dict(period_ending="2023-12-31", fiscal_period="FY", total_revenue=80e6),
])
with patch.object(C, "financials", return_value=sec) as fetch:
    us = chart(metrics="revenue,op_margin,net_margin,revenue_yoy", limit="2")
    fetch.assert_called_once_with(symbol="AAPL", statement="income", period="annual", source="auto", limit=3)
    covered("fundamental_chart", "us", us)
    check_as_of("fundamental_chart", us, "2026-03-31")
    first, fy, ltm = us["results"]
    check(first["revenue"] == 100 and first["op_margin"] == .20 and first["revenue_yoy"] == .25,
          "hidden lookback still supplies the first fiscal growth rate")
    check(fy == dict(period_ending="2025-12-31", period_label="FY 2025", currency="USD", revenue=125.0,
                     operating_income=30.0, net_income=15.0, op_margin=.24, net_margin=.12, revenue_yoy=.25, revenue_qoq=None),
          "SEC whole dollars to millions, operating and net margins and growth in fractions")
    check(ltm["period_label"] == "LTM to 2026-03-31" and ltm["revenue"] == 135 and ltm["revenue_yoy"] is None
          and ltm["revenue_qoq"] is None, "latest LTM stands alone")
    check(us["data"][0]["y"] == [100, 125, 135] and us["data"][3]["y"] == [.25, .25, None]
          and us["data"][3]["connectgaps"] is False, "chronological and no growth across LTM")
    check(us["layout"]["yaxis"]["title"]["text"] == "USD mn" and us["layout"]["yaxis2"]["tickformat"] == ".1%"
          and [t["yaxis"] for t in us["data"]] == ["y", "y2", "y2", "y2"], "unit-aware axes")
    annual = chart(metrics="revenue,revenue_qoq", include_ltm="no")
    check(annual["as_of"] == "2025-12-31" and all(r["revenue_qoq"] is None for r in annual["results"])
          and any("QoQ" in n for n in annual["notes"]), "no annual QoQ, omission of LTM also dates the answer")
    cash = chart(metrics="revenue,net_income")
    check("yaxis2" not in cash["layout"] and all(t["yaxis"] == "y" for t in cash["data"]), "one amount scale")

eur_rows = [
    dict(period_ending="2026-06-30", total_revenue=100e6, operating_income=-5e6, net_income=-3e6),
    dict(period_ending="2026-03-31", total_revenue=80e6, operating_income=10e6),
    dict(period_ending="2025-12-31", total_revenue=70e6),
    dict(period_ending="2025-09-30", total_revenue=60e6),
    dict(period_ending="2025-06-30", total_revenue=50e6),
]
yahoo = report("yfinance", "EUR", eur_rows)
with patch.object(C, "financials", return_value=yahoo) as fetch:
    eur = chart(symbol="SAP.DE", period="quarter", metrics="op_margin,revenue_qoq", limit=2)
    fetch.assert_called_once_with(symbol="SAP.DE", statement="income", period="quarter", source="auto", limit=5)
    covered("fundamental_chart", "eur", eur)
    check_as_of("fundamental_chart", eur, "2026-06-30")
    prev, last = eur["results"]
    check(prev["revenue"] == 80 and last["revenue"] == 100 and last["operating_income"] == -5
          and last["revenue_qoq"] == .25 and last["op_margin"] == -.05 and last["revenue_yoy"] == 1,
          "Yahoo quarter loss, QoQ and year-ago quarter in EUR")
    check("yaxis2" not in eur["layout"] and eur["layout"]["yaxis"]["tickformat"] == ".1%"
          and all(t["yaxis"] == "y" for t in eur["data"]), "one percentage scale")
    check(eur["source_provider"] == "yfinance" and eur["currency"] == "EUR" and eur["accounting_standard"] == "Reported"
          and eur["sources"] == yahoo["sources"], "statement metadata retained")

# Live Yahoo SAP.DE can report operating revenue alone. It is not a substitute for total revenue.
income_only = [dict(period_ending="2026-09-30", operating_revenue=90e6, operating_income=15e6, net_income=10e6)]
with patch.object(C, "financials", return_value=report("yfinance", "EUR", income_only)):
    refused("fundamental_chart", {"symbol": "SAP.DE", "period": "quarter", "metrics": "revenue,net_margin,revenue_qoq"}, "not_covered")
    income = chart(symbol="SAP.DE", period="quarter", metrics="operating_income,net_income")
    check(income["results"][0]["revenue"] is None and income["results"][0]["net_margin"] is None
          and income["results"][0]["net_income"] == 10 and any("total revenue" in n for n in income["notes"]),
          "reported income available independently of missing total revenue")

for ccy in (None, "yen"):
    with patch.object(C, "financials", return_value=dict(yahoo, currency=ccy)):
        missing = chart(period="quarter")
        check(K.CCY_BLANK_NOTE in missing["notes"] and missing["currency"] is None
              and all(r[k] is None for r in missing["results"] for k in ("revenue", "operating_income", "net_income"))
              and not any(missing["data"][0]["y"]) and missing["data"][1]["y"][-1] == -.05,
              "unnamed amounts blank in both table and traces, ratios retained")
        refused("fundamental_chart", {"metrics": "revenue,net_income", "period": "quarter"}, "not_covered")


def fallback(**params):
    C.note_fallback("Yahoo Finance statements", "SEC EDGAR has no income statement")
    return dict(yahoo, notes=["Statement note"])


with patch.object(C, "financials", fallback):
    sub = chart(period="quarter")
    check(sub["status"] == "fallback" and "Statement note" in sub["notes"] and any("SEC EDGAR" in n for n in sub["notes"]),
          "both statement and dispatch fallback notes survive")


def quarter_rows(rows):
    with patch.object(C, "financials", return_value=report("yfinance", "EUR", rows)):
        return chart(symbol="SAP.DE", period="quarter")["results"]


for value in (0, -10e6):
    bad = quarter_rows([eur_rows[0], dict(eur_rows[1], total_revenue=value), eur_rows[2]])
    check(bad[-2]["op_margin"] is None and bad[-2]["revenue_qoq"] is None and bad[-1]["revenue_qoq"] is None,
          "nonpositive revenue never supplies a margin or growth comparison")
q2 = dict(eur_rows[0], fiscal_period="Q2")
q1 = dict(eur_rows[1], fiscal_period="Q1")
for prior in (dict(eur_rows[2], fiscal_period="Q4"), dict(q1, fiscal_period="Q4"), dict(q1, period_beginning="2025-10-01")):
    check(quarter_rows([q2, prior])[-1]["revenue_qoq"] is None, "no comparison across a gap, label mismatch or YTD flow")
check(quarter_rows([dict(q2, period_beginning="2026-03-15"), q1])[-1]["revenue_qoq"] is None,
      "no growth across overlapping three-month flows")
check(quarter_rows([q2, dict(q2, period_beginning="2026-01-01", total_revenue=180e6), q1])[-1]["revenue_qoq"] == .25,
      "discrete quarter wins over same-date cumulative flow")
check(quarter_rows([q2, dict(eur_rows[-1], fiscal_period="Q3")])[-1]["revenue_yoy"] is None,
      "year-ago date alone cannot override mismatched labels")

widget = xwidgets.widgets()["x_fundamental_chart"]
check([c["field"] for c in widget["data"]["table"]["columnsDefs"]] == list(fy), "table columns match the fixed schema")
done("fundamental_chart")
