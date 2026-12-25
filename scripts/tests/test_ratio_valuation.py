"""Valuation multiples of the ratio grid (terminal/composite/equity/ratio_valuation.py), offline. Expected figures worked by hand.

A U.S. filer, USD millions, calendar years, 10 million shares, quarters of revenue 25 and net income 5 (2025), 30 and 6 (2026):
  latest close 60 on 22 December 2026: market value 600. Twelve months to 30 September 2026 = 25 + 3 x 30 = 115, net income 5 + 18 = 23
  P/E 600 / 23 = 26.087; P/S 5.2174; debt 40, cash 10: EV 630; EBITDA 115 x 0.3 = 34.5: 18.261; FCF 115 x 0.15 = 17.25: 2.875%; P/B 600 / 80 = 7.5
  31 December 2025, close 50: the year was filed on 20 February 2026, so the twelve months public that day end on 30 September 2025:
  revenue 25 x 3 + 20 = 95, net income 15 + 4 = 19: P/E 500 / 19 = 26.316 (not 500 / 20 = 25, the year's own)

A company of Taiwan with an ADR for five shares: 1000 million shares, 200 ADRs; close 300 USD at 30 TWD = 9000 TWD; x 200 = 1.8 trillion TWD."""

import datetime as dt
from unittest.mock import patch

from _common import check, check_as_of, covered, done, refused

import composite as C
import valuation as V
from composite.equity import filed_lines
from composite.equity import financials as F
from composite.equity import ratio_valuation as W
from composite.equity import ratios as R
from composite.core import contract as K
from composite.equity import statement_fx

filed_lines.load = lambda sym: None          # the standard statements alone here; the filings' own lines: test_filed_lines.py
filed_lines.older = lambda sym, tags: []

TODAY = dt.date(2026, 12, 22)
M = 1e6


def near(a, b, tol=1e-3):
    return isinstance(a, float) and abs(a - b) <= tol


# ---------------------------------------------------------------- one measure of one day
f = {"net_income": 5.0, "equity": -1.0, "revenue": 50.0, "debt": 30.0, "cash": 10.0, "operating_income": 8.0, "da": 2.0, "fcf": -4.0}
got = {m: V.multiple(m, 100.0, f.get) for m in W.MEASURES}
check(got == {"pe": 20.0, "ev_ebitda": 12.0, "ev_sales": 2.4, "pb": V.NM, "ps": 2.0, "fcf_yield": -4.0}, f"each measure by hand, no book value: NM, a cash burn keeps its sign ({got})")
check(V.multiple("ev_ebitda", 100.0, {**f, "da": None, "ebitda": 6.0}.get) == 20.0 and V.multiple("ev_ebitda", 100.0, {**f, "debt": None}.get) is None and V.multiple("pe", None, f.get) is None and
      V.multiple("pe", 100.0, {}.get) is None and V.multiple("pe", 100.0, {"net_income": 0.0}.get) == V.NM and V.multiple("fcf_yield", 100.0, {"fcf": 0.0}.get) == 0.0, "blank for a missing figure, debt never taken as nil; nothing earned: NM")
check(V.NM == R.NM, "one word for it")

# FedEx moved its year end from May to December: its 10-Q of October 2026 gives the quarter to September 2025, which laps over those to August and November
fdx = ["2025-02-28", "2025-05-31", "2025-08-31", "2025-09-30", "2025-11-30", "2026-02-28", "2026-05-31", "2026-09-30"]
check([W.twelve_months(fdx, e) for e in ("2025-11-30", "2026-05-31")] == [["2025-11-30", "2025-08-31", "2025-05-31", "2025-02-28"], ["2026-05-31", "2026-02-28", "2025-11-30", "2025-08-31"]], "four quarters back to back")
check(len(W.twelve_months(["2025-12-27", "2026-03-21", "2026-06-13", "2026-09-05"], "2026-09-05")) == 4 == len(W.twelve_months(["2025-08-31", "2025-11-23", "2026-02-15", "2026-05-10"], "2026-05-10")), "PepsiCo and Costco: twelve and sixteen weeks")
frow = lambda e, r, fp="Q", **k: {"period_ending": e, "fiscal_period": fp, "total_revenue": r * M, "net_income": r * M / 20, **k}
st = R.Statements({"provider": "sec", "standard": "US GAAP", "annual": {"income": [frow("2025-05-31", 87926, "FY")], "cash": [], "balance": []}, "interim": {"cash": [], "balance": [], "income":
                   [frow(e, r, period_beginning=b) for b, e, r in (("2024-12-01", "2025-02-28", 22160), ("2025-03-01", "2025-05-31", 22220), ("2025-06-01", "2025-08-31", 22244), ("2025-07-01", "2025-09-30", 20432), ("2025-09-01", "2025-11-30", 23469))]}})
check(st.year("2025-11-30").get("revenue") == (22160 + 22220 + 22244 + 23469) * M and "twelve months" in R.why_blank("roe", {"now": {"ni": 1.0}, "bal": {"equity": 1.0}, "bal0": {"equity": 1.0}, "year": {}}), "and their sum, 90,093; without one the reason is that")

# ---------------------------------------------------------------- the grid of a U.S. filer
ENDS = [f"{y}-{d}" for y in (2024, 2025, 2026) for d in ("03-31", "06-30", "09-30", "12-31")][:11]


def lines(end, rev, kind):
    row = {"period_ending": end, "reported_currency": "USD"}
    money = {"income": {"total_revenue": rev, "total_operating_income": rev * .2, "net_income": rev * .2, "net_income_to_common": rev * .2, "depreciation_and_amortization": rev * .1, "total_pretax_income": rev * .25, "income_tax_expense": rev * .05},
             "cash": {"net_cash_from_operating_activities": rev * .25, "purchase_of_plant_property_and_equipment": -rev * .1, "depreciation_and_amortization": rev * .1},
             "balance": {"total_equity": 80.0, "total_common_equity": 80.0, "long_term_debt": 40.0, "current_portion_of_long_term_debt": 0.0, "cash_and_equivalents": 10.0, "total_assets": 200.0}}[kind]
    return row | {k: v * M for k, v in money.items()}


def rev(end):
    return {"2024": 20.0, "2025": 25.0, "2026": 30.0}[end[:4]]


def us():
    q = {s: [{**lines(e, rev(e), s), "fiscal_period": f"Q{ENDS.index(e) % 4 + 1}"} for e in reversed(ENDS)] for s in F.STATEMENTS}
    a = {s: [{**lines(f"{y}-12-31", 4 * rev(str(y)), s), "fiscal_period": "FY"} for y in (2025, 2024)] for s in F.STATEMENTS}
    return {"provider": "sec", "currency": "USD", "standard": "US GAAP", "annual": a, "interim": q}


FILED = {"2025-12-31": ("2026-02-20", "10-K"), "2024-12-31": ("2025-02-20", "10-K")}


def facts(shares=10.0, splits=()):
    """What valuation.sec_figures answers: a share count and the filing date of each report."""
    rows = []
    for e in ENDS:
        filed, form = FILED.get(e) or ((dt.date.fromisoformat(e) + dt.timedelta(days=35)).isoformat(), "10-Q")
        rows.append({"span": "quarter" if form == "10-Q" else "annual", "end": e, "begin": "", "value": shares * M, "filed": filed, "form": form})
    return {"shares": V._share_points(rows, list(splits)), "_annual": {"shares": rows, "net_income": rows}}


CLOSES = [("2024-12-31", 40.0), ("2025-09-30", 45.0), ("2025-12-31", 50.0), ("2026-02-20", 52.0), ("2026-06-30", 55.0), ("2026-09-30", 58.0), ("2026-12-22", 60.0)]


compared = []


def same_chart(sym, out, prof):
    """Valuation bands on the days of the grid's columns: the same multiple, or none where the grid has none. Called for every company of this file."""
    for m in ("pe", "ps", "pb") if C.is_bank(prof["industry"]) else V.MEASURES:
        try:
            chart = {r["date"]: r["multiple"] for r in V.bands(sym, m, "10", today=TODAY)["results"]}
        except C.CompositeError:
            chart = {}
        for col, v in zip(out["columns"], row(out, m) or ()):
            v = v if isinstance(v, float) and v <= V.MAX_MULT[m] else None
            on_chart = chart.get(col["price_date"])
            assert (v is None) == (on_chart is None) and (v is None or abs(v - on_chart) <= 6e-4), f"FAILED: {sym} {m} at {col['price_date']}: grid {v}, chart {on_chart}"
            compared.append(v)


def run(sym, got, closes=CLOSES, period="annual", prof=None, splits=(), figures=None, fx=None, est=None, route=None):
    prof = {"industry": "Software", "currency": "USD", "market_cap": 600 * M, **(prof or {})}

    def answer(v):
        if isinstance(v, Exception):
            raise v
        return v
    C.reset_runtime_caches()
    notes = []
    with patch.object(F, "statement_set", lambda s, source="auto": got), patch.object(C, "_today", lambda: TODAY), patch.object(V, "_splits", lambda s, ttl=0: list(answer(splits))), \
            patch.object(V, "_sec_rows", lambda *a, **k: []), patch.object(V, "_profile", lambda s: prof), patch.object(C, "history", lambda syms, start: {syms[0]: answer(closes)}), \
            patch.object(V, "sec_figures", lambda s, items=None: figures(s, items) if callable(figures) else answer(figures or facts())), patch.object(statement_fx, "rates", lambda a, b, start: answer(fx)), \
            patch.object(R.earnings, "estimates_raw", lambda s: answer(est or C.CompositeError("no estimates", kind="not_covered"))), patch.object(C, "note_partial", lambda m: notes.append(("part", m[0]))), \
            patch.object(C, "partial_from", lambda e, what: notes.append((C.kind_of(e), what))):
        out = C.dispatch("ratios", {"symbol": sym, "period": period, **route}) if route is not None else R.ratios(sym, period)
        kept = list(notes)
        if isinstance(out, dict) and out.get("rows") and closes and not isinstance(closes, Exception):
            same_chart(sym, out, prof)
        notes[:] = kept
    return out, [n for n in notes if n != ("not_covered", "Yahoo Finance's consensus estimates")]


def row(out, key):
    return next((r["values"] for r in out["rows"] if r["key"] == key), None)


out, missing = run("USCO", us())
check([c["key"] for c in out["columns"]] == ["LTM", "2025-12-31", "2024-12-31"] and missing == [], f"{out['columns']} {missing}")
for k, v in {"pe": 600 / 23, "ps": 600 / 115, "ev_ebitda": 630 / 34.5, "ev_sales": 630 / 115, "pb": 7.5, "fcf_yield": 2.875}.items():
    check(near(row(out, k)[0], v), f"today: {k} {v:.4f} by hand ({row(out, k)})")
check(near(row(out, "pe")[1], 500 / 19) and near(row(out, "ps")[1], 500 / 95), f"at the year end only the figures filed by then count, not the year's own ({row(out, 'pe')})")
check([(c["price_date"], c["close"], c["figures_to"]) for c in out["columns"]] == [("2026-12-22", 60.0, "2026-09-30"), ("2025-12-31", 50.0, "2025-09-30"), ("2024-12-31", 40.0, None)],
      f"each column names its close and the end of its figures ({out['columns']})")
check(row(out, "pe")[2] is None, "2024's quarters do not reach back a year before September 2024: blank, not the year filed later")
check([r["section"] for r in out["rows"]][0] == "Valuation" and {s["name"] for s in out["sources"]} == {"SEC", "Yahoo Finance"} and out["price_currency"] == "USD", f"first section, both sources named ({out['sources']})")
check(any("public by then" in n and "from the day each was filed" in n for n in out["notes"]), "the convention is said")

out, _ = run("USCO", us(), period="quarter")
at = {c["key"]: i for i, c in enumerate(out["columns"])}
# 30 June 2026, close 55: figures to 31 March 2026 = 25 x 3 + 30 = 105, net income 21
check(near(row(out, "pe")[at["2026-06-30"]], 550 / 21) and out["columns"][at["2026-06-30"]]["figures_to"] == "2026-03-31" and row(out, "pe")[at["2026-03-31"]] is None,
      f"a quarter's column; no close within a week of 31 March: blank ({row(out, 'pe')})")

# a 2-for-1 split in 2026: closes and share counts both on today's shares
out, _ = run("SPLT", us(), splits=[("2026-03-02", 2.0)], figures=facts(5.0, [("2026-03-02", 2.0)]), prof={"market_cap": None})
check(near(row(out, "pe")[1], 500 / 19), f"5 million shares before the split are 10 today ({row(out, 'pe')})")

# filed long after the deadline: not public before, as in the bands. 31 December 2025, close 50, the quarter to September filed in February
late = facts()
for r in late["_annual"]["net_income"]:
    if r["end"] == "2025-09-30":
        r["filed"] = "2026-02-25"
out, _ = run("LATE", us(), figures=late, period="quarter")
i = [c["key"] for c in out["columns"]].index("2025-12-31")
check(out["columns"][i]["figures_to"] == "2025-06-30" and near(row(out, "ps")[i], 500 / 90), f"the report before it: 25 x 2 + 20 x 2 ({out['columns'][i]})")

def years_ahead(eps, rev, ccy="USD", rev_ccy="USD", n=(12, 2), **kw):
    ends = ("2026-12-31", "2027-12-31")
    return {"eps": [{"period": p, "end_date": e, "mean": v, "number_of_analysts": k, "currency": ccy, "methodology": "nongaap", "default_methodology": "nongaap"} for p, e, v, k in zip(("0y", "+1y"), ends, eps, n)],
            "rev": [{"period": p, "mean": v, "number_of_analysts": 9, "currency": rev_ccy} for p, v in zip(("0y", "+1y"), rev)], **kw}


# ---------------------------------------------------------------- a business sold: filings that state some past periods again and others not
def grid(quarters=(), years=()):
    """us() with other revenue in some periods, as the source gives them today; net income and the rest stay."""
    got = us()
    for part, other in (("interim", dict(quarters)), ("annual", dict(years))):
        for r in got[part]["income"]:
            r["total_revenue"] = other.get(r["period_ending"], r["total_revenue"] / M) * M
    return got


def yahoo(shares=1000.0):
    def r(end, s, k):
        return {"period_ending": end, **{a: b * M for a, b in {"income": {"total_revenue": 400e3 * k, "net_income": 100e3 * k, "net_income_attributable_to_common_shareholders": 100e3 * k, "operating_income": 120e3 * k, "reconciled_depreciation": 30e3 * k},
                "cash": {"operating_cash_flow": 90e3 * k, "capital_expenditure": -45e3 * k}, "balance": {"common_stock_equity": 450e3, "total_common_equity": 450e3, "long_term_debt": 60e3, "current_debt": 0.0, "cash_and_cash_equivalents": 10e3,
                "ordinary_shares_number": shares}}[s].items()}}
    q = ("2026-09-30", "2026-06-30", "2026-03-31", "2025-12-31", "2025-09-30")
    return {"provider": "yfinance", "currency": "TWD", "standard": "Reported", "annual": {s: [r("2025-12-31", s, 1.0), r("2024-12-31", s, .5)] for s in F.STATEMENTS}, "interim": {s: [r(e, s, .3) for e in q] for s in F.STATEMENTS}}


def named(got):
    """The same statements with a line of a discontinued business, too small to weigh on a margin."""
    for r in got["annual"]["income"] + got["interim"]["income"]:
        r["net_income_discontinued"] = 0.01 * M
    return got


def filings(first=(), again=(), more=()):
    """facts() with the revenue of every filing. first: {period: revenue when first filed}, the grid's otherwise; again: [(period, day, revenue)] stated again. A fourth
    quarter is the year less three quarters, as valuation derives it."""
    first, days, rows = dict(first), {}, []
    for e in ENDS:
        filed, _ = FILED.get(e) or ((dt.date.fromisoformat(e) + dt.timedelta(days=35)).isoformat(), "")
        days[e] = [(filed, first.get(e, rev(e) * (4 if e in FILED else 1)))] + [(d, v) for p, d, v in again if p == e]
    for e, told in days.items():
        for filed, v in told:
            begin = f"{e[:4]}-01-01" if e in FILED else (dt.date.fromisoformat(e) - dt.timedelta(days=89)).isoformat()
            rows.append({"span": "annual" if e in FILED else "quarter", "end": e, "begin": begin, "value": v * M, "filed": filed, "form": "10-K" if e in FILED else "10-Q"})
    points = V.ttm_pit(rows)
    for e in FILED:
        for filed, v in days[e]:
            three = [[x for d, x in days[q] if d <= filed][-1] for q in ENDS if q[:4] == e[:4] and q != e]
            rows.append({"span": "quarter", "end": e, "begin": "", "value": (v - sum(three)) * M, "filed": filed, "form": "10-K"})
    return facts() | {"revenue": points, "operating_income": [("2025-09-30", 30 * M, dt.date(2025, 11, 4))], "da": [], "_annual": facts()["_annual"] | {"revenue": rows + list(more)}}


def cell(out, key, column):
    return (row(out, key) or [None] * len(out["columns"]))[[c["key"] for c in out["columns"]].index(column)]        # a row with no figure at all is left out


def said(out, words):
    return any(words in n for n in out["notes"])


Y24, Y25, K25 = "2024-12-31", "2025-12-31", "2026-02-20"
Q24, Q25 = [e for e in ENDS if e[:4] == "2024" and e != Y24], [e for e in ENDS if e[:4] == "2025" and e != Y25]
# sold in January 2026. The 10-K for 2025 states 2025 without it (100, its quarters 25) and 2024 again (160, now 80), but not the quarters of 2024 (40).
# On 31 December 2025 the company had it: 50 x 3 + 40 = 190 in the twelve months to September
had = {**dict.fromkeys(Q24, 40.0), Y24: 160.0, **dict.fromkeys(Q25, 50.0)}
sold, was = filings(had, [(e, K25, 25.0) for e in Q25] + [(Y24, K25, 80.0)]), dict.fromkeys([*Q24, Y24], 40.0)
out, _ = run("SPUN", grid(was), figures=sold)
check(near(row(out, "ps")[1], 500 / 190) and near(row(out, "ev_sales")[1], 530 / 190) and row(out, "ev_ebitda")[1] is None and row(out, "fcf_yield")[1] is None and near(row(out, "pe")[1], 500 / 19) and near(row(out, "ps")[0], 600 / 115),
      f"market value of the day over the revenue known that day; no depreciation first filed: blank ({row(out, 'ps')})")
check(said(out, "Revenue of the twelve months to 2025-09-30 was stated again later"), f"{out['notes']}")
check(near(row(out, "revenue_yoy")[1], 25.0) and row(out, "revenue_yoy")[0] is None and near(row(out, "operating_margin")[0], 23 / 115 * 100),
      f"100 over 80, both as the 10-K for 2025 has them; the twelve months to September 2026 over 25 x 3 + 40 of a year before: no growth of any company ({row(out, 'revenue_yoy')})")
out, _ = run("SPUN", grid(was, {Y24: 160.0}), figures=sold)
check(cell(out, "revenue_yoy", Y25) is None and said(out, "growth, margins and returns that would mix the two are left blank (LTM to 2026-09-30, FY 2025-12-31)"), f"the source still gives 2024 with the business: 100 / 160 is no growth ({row(out, 'revenue_yoy')})")
out, _ = run("SPUN", grid(was), figures=filings({**had, "2026-09-30": 45.0}, [(e, K25, 25.0) for e in Q25]))
check(near(row(out, "ps")[1], 500 / (75 + 40)) and row(out, "revenue_yoy")[0] is not None and not said(out, "stated"), f"a tag that is not the grid's revenue today tells nothing about the past ({row(out, 'ps')})")
out, _ = run("USCO", us(), figures=filings())
check(near(row(out, "ps")[1], 500 / 95) and near(row(out, "revenue_yoy")[0], (115 / 95 - 1) * 100) and not said(out, "stated"), "nothing stated again: nothing blank")

# sold in the summer of 2025: the quarter to September is filed without it, the two before with it. 25 + 50 x 2 + 40 is the revenue of no company
summer = [("2024-09-30", "2025-11-04", 20.0), *((e, K25, 25.0) for e in Q25[:2]), (Y24, K25, 80.0)]
out, _ = run("PAST", named(us()), figures=filings({**had, "2025-09-30": 25.0}, summer + [(e, K25, 20.0) for e in Q24[:2]]))
check(near(row(out, "ps")[1], 500 / 95) and row(out, "fcf_yield")[1] is None and row(out, "ev_ebitda")[1] is None and row(out, "fcf_yield")[0] is not None and near(row(out, "revenue_yoy")[0], (115 / 95 - 1) * 100) and not said(out, "stated"), f"all stated again since: the company without it, as it was that day already; its cash flows, never stated again, still have it ({row(out, 'ps')})")
apart = named(us())
for r in apart["interim"]["cash"] + apart["annual"]["cash"]:
    r["net_cash_from_discontinued_operating_activities"], r["net_cash_from_continuing_operating_activities"] = 0.0, r["net_cash_from_operating_activities"]
out, _ = run("PAST", apart, figures=filings({**had, "2025-09-30": 25.0}, summer + [(e, K25, 20.0) for e in Q24[:2]]))
check(near(row(out, "fcf_yield")[1], 95 * .15 / 500 * 100) and near(row(out, "ev_ebitda")[1], 530 / 28.5), f"unless the filing tells the two apart ({row(out, 'fcf_yield')})")
# the first quarters of 2024 are not: 80 - 40 - 40 - 20 makes the last one -20, and no sum over it holds. Only the P/E stays
out, _ = run("HALF", grid({Q24[0]: 40.0, Q24[1]: 40.0, Y24: -20.0}), figures=filings({**had, "2025-09-30": 25.0}, summer))
check([row(out, k)[1] for k in ("ps", "ev_sales", "ev_ebitda", "fcf_yield")] == [None] * 4 and near(row(out, "pe")[1], 500 / 19) and said(out, "over the twelve months to 2025-09-30 are left blank"), f"blank, said ({row(out, 'ps')})")

# DuPont spun off Qnity in November 2025: revenue of 2024, 12,386 as first filed, stands as 6,719 in the 10-K for 2025, beside a balance sheet of December 2024 with all of it. Here half
# the revenue of 2024 went, and the business with it in January 2026: the balance sheets of both years have it, revenue of neither
out, _ = run("SPUN", grid(was), figures=filings(had, [(e, K25, 25.0) for e in Q25] + [(Y24, K25, 80.0), (Y25, K25, 100.0)]))
check(cell(out, "roic", Y25) is None and cell(out, "asset_turnover", Y25) is None and said(out, "still has a business sold") and cell(out, "roa", Y25) is not None and cell(out, "debt_equity", Y25) is not None,
      "no revenue or profit without a business over capital with it; net income and equity have it both")

# another business gone in the summer of 2026: the 10-Q to September states that quarter without it (12) and the one a year before (10), nothing else.
# The source works out 100 - 25 - 25 - 10 = 40 for the last quarter of 2025, and 12 + 30 + 30 + 40 for twelve months
mixed = {**was, "2025-09-30": 10.0, Y25: 40.0, "2026-09-30": 12.0}
twice = filings({**had, "2026-09-30": 12.0}, [(e, K25, 25.0) for e in Q25] + [(Y24, K25, 80.0), ("2025-09-30", "2026-11-04", 10.0)])
out, _ = run("TWICE", grid(mixed), figures=twice)
check([cell(out, k, "LTM") for k in ("ps", "ev_ebitda", "fcf_yield", "revenue_yoy", "net_margin", "asset_turnover", "roic")] == [None] * 7 and near(cell(out, "pe", "LTM"), 600 / 23) and near(cell(out, "net_margin", Y25), 20.0),
      f"today's column too ({[cell(out, k, 'LTM') for k in ('ps', 'net_margin')]})")
check(said(out, "over the twelve months to 2026-09-30 are left blank") and said(out, "left blank (LTM to 2026-09-30)"), f"{out['notes']}")
out, _ = run("TWICE", grid(mixed), figures=twice, period="quarter")
check(near(cell(out, "revenue_yoy", "2026-09-30"), 20.0) and near(cell(out, "revenue_yoy", "2026-06-30"), 20.0) and cell(out, "revenue_yoy", Y25) is None and cell(out, "net_margin", Y25) is None and cell(out, "net_margin", "2026-09-30") is not None,
      f"a quarter beside that of a year before, both as one filing has them ({row(out, 'revenue_yoy')})")
# 30 June 2026: figures to March, 100 + 30 - 25 = 105 whatever the last quarter of 2025 is said to be
check(near(cell(out, "ps", "2026-06-30"), 550 / 105) and cell(out, "asset_turnover", "2026-06-30") is None and said(out, "still has a business sold") and cell(out, "ps", "2026-09-30") is None and cell(out, "pe", "2026-09-30") is not None, f"the fiscal year and the quarters since are on one footing ({row(out, 'ps')})")

# BDX: sold in 2026 before its 10-K, whose year no filing has stated again. The last quarter the filings lead to is not the one of the grid
only = filings({**had, Y25: 170.0}, [("2024-09-30", "2025-11-04", 20.0)])
out, _ = run("LAST", grid({**was, "2024-09-30": 20.0, **dict.fromkeys(Q25, 50.0), Y25: 9.0}, {Y25: 170.0}), figures=only, period="quarter")
check([cell(out, k, Y25) for k in ("operating_margin", "net_margin", "revenue_yoy")] == [None] * 3 and cell(out, "operating_margin", "2025-09-30") is not None, f"170 - 150 = 20 as filed, 9 in the grid ({row(out, 'operating_margin')})")


def told(first, again, quarters=(), years=(), by="9999"):
    """Restated of these filings, as far as they are out by a day."""
    got = filings(first, again)
    return W.Restated("X", R.Statements(grid(quarters, years)), got["revenue"], [r for r in got["_annual"]["revenue"] if r["filed"] <= by])


# the first business out in the 10-Qs of 2025 (40 to 30), a second in the 10-K for 2025, which leaves 80 of 160 and not 120: the quarters of 2025 (23) still have it
steps = [(e, (dt.date.fromisoformat(e) + dt.timedelta(days=400)).isoformat(), 30.0) for e in Q24]
one, two = (told({**had, **dict.fromkeys(Q25, 23.0), Y25: 80.0}, [*steps, (Y24, K25, left)], {**dict.fromkeys(Q24, 30.0), **dict.fromkeys(Q25, 23.0), Y25: 11.0}, {Y25: 80.0}, by="2026-03-01") for left in (120.0, 80.0))
check(len(one.starts) == 1 and one.footings("quarter", Y25) == {1} and two.starts == [one.starts[0], K25] and two.footings("quarter", Y25) == set(), f"{one.starts} {two.starts}")
# cash flows are taken to still have a business when a tenth or more of revenue went, or beside a discontinued line; a change of accounting is neither
small, large = (told({Q25[1]: v}, [(Q25[1], "2026-08-04", 25.0)]) for v in (26.0, 28.0))
check([r.lighter("quarter", Q25[1]) for r in (small, large)] == [False, True] and not large.lighter("quarter", Q25[0]) and not large.lighter("quarter", None), "26 to 25, 28 to 25")
r = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 27.0)])
r.lighter, r._cut = (lambda span, e: False), (lambda *_a: True)
check([round(x, 3) for x in r.heavier("2026-06-30", Q25[1])] == [0.0, 0.036] and R.uneven(r, "2026-06-30", Q25[1])[0] == {} and set(R.uneven(r, "2026-06-30", Q25[1])[1]) == {"roic", "asset_turnover", "inventory_turnover"},
      "a business of 3.6% of revenue in one of the two balance sheets: shown, and marked")
# a change of accounting for insurers: 28 to 25 of revenue, and net income another
r = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
for income, cut in (((5.0, 5.2), True), ((5.0, 6.0), False), ((5.0,), True)):
    r.income = {("quarter", Q25[1]): [(f"202{5 + i}-08-04", v * M) for i, v in enumerate(income)]}
    check(r.lighter("quarter", Q25[1]) is cut and r.leaves(dt.date(2026, 6, 30), "2026-03-31") == ("revenue" if cut else None), f"net income {income}")
# the 10-Q to June 2026 states June 2025 again: what the figures to March have was gone by 30 June, not by 31 May. In Yahoo's list or not
check(r.leaves(dt.date(2026, 5, 31), "2026-03-31") is None and r.leaves(dt.date(2026, 6, 30), "2025-12-31") is None and r.leaves(dt.date(2026, 12, 22), "2026-09-30") is None, "only that quarter tells")
poor = us()
next(b for b in poor["interim"]["balance"] if b["period_ending"] == "2026-06-30")["total_equity"] = 70 * M
r.st = R.Statements(poor)
check(r.leaves(dt.date(2026, 6, 30), "2026-03-31") == "all", "an eighth of the equity went with it: a spin-off")
next(x for x in poor["interim"]["income"] if x["period_ending"] == "2026-06-30")["net_income"] = -10 * M
lossy = R.Statements(poor)
r.st = lossy
check(lossy.quarter("2026-06-30")["ni"] == -10 * M and r.leaves(dt.date(2026, 6, 30), "2026-03-31") == "revenue", "10 of the equity lost in the quarter and not spun off: P/E and P/B stay")
poor = us()
next(b for b in poor["interim"]["balance"] if b["period_ending"] == "2026-06-30")["total_equity"] = 70 * M
# beside a discontinued line a small cut with another net income is a change of accounting (Genworth); a proxy statement's net income is not asked
line = told({Q25[1]: 26.0}, [(Q25[1], "2026-08-04", 25.0)])
line.st = R.Statements(named(us()))
for income, cut in (((5.0, 5.2), True), ((5.0, 9.0), False)):
    line.income = {("quarter", Q25[1]): [(f"202{5 + i}-08-04", v * M) for i, v in enumerate(income)]}
    check(line.lighter("quarter", Q25[1]) is cut and (line.leaves(dt.date(2026, 6, 30), "2026-03-31") is not None) is cut, f"26 to 25, net income {income}")
late = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
late.income = {("quarter", Q25[1]): [("2025-08-04", 5 * M), ("2027-02-20", 9 * M)]}
check(not late.lighter("quarter", Q25[1]), "revenue stated again before net income is: the later one tells (Brighthouse)")
late = told({Q25[1]: 28.0}, [])
late.income, late.known = {("quarter", Q25[1]): [("2025-08-04", 5 * M), ("2027-02-20", 9 * M)]}, True
check(not late.lighter("quarter", Q25[1]), "nor when no filing has the revenue of the grid")
proxy = W.Restated("X", R.Statements(us()), [], [], income=[{"span": "annual", "end": Y25, "filed": d, "value": v, "form": f} for d, v, f in ((K25, 20 * M, "10-K"), ("2026-04-01", 20.0, "DEF 14A"))])
check(proxy.income == {("annual", Y25): [(K25, 20 * M)]}, f"{proxy.income}")
# sold before March 2026, whose 10-Q states March 2025 again: that the next one does so for June is no second sale
again = told({Q25[0]: 28.0, Q25[1]: 28.0}, [(Q25[0], "2026-05-05", 25.0), (Q25[1], "2026-08-04", 25.0)])
check(len(again.starts) == 1 and again.leaves(dt.date(2026, 3, 31), Y25) == "revenue" and again.leaves(dt.date(2026, 6, 30), "2026-03-31") is None, f"{again.starts}")
check(again._left(again.starts[0]) == 1 - 25 / 28 and again._left("2026-08-04") == 1 - 25 / 28 and again._left("2026-08-05") == 0.0, "the part of revenue that a filing left out")
bigger = told({Q25[0]: 28.0, Q25[1]: 40.0}, [(Q25[0], "2026-05-05", 25.0), (Q25[1], "2026-08-04", 25.0)])
check(bigger.leaves(dt.date(2026, 6, 30), "2026-03-31") == "revenue", "an eighth went first, then three: a second business")
nothing = told({Q25[0]: 28.0, Q25[1]: 28.0}, [(Q25[0], "2026-05-05", 25.0), (Q25[1], "2026-08-04", 25.0)])
nothing.income = {("quarter", Q25[0]): [("2025-05-05", 5 * M), ("2026-05-05", 9 * M)]}
check(nothing.leaves(dt.date(2026, 6, 30), "2026-03-31") == "revenue", "the footing before began with a change of accounting: this is the first sale")
# held for sale: revenue has left it out since the 10-Q to March, the price has not
owned = us()
next(x for x in owned["interim"]["income"] if x["period_ending"] == "2026-06-30").update({"net_income_continuing": 4 * M, "net_income_discontinued": 2 * M})
again.st = R.Statements(owned)
check(again._held("2026-06-30") and not again._held("2026-09-30") and again.leaves(dt.date(2026, 6, 30), "2026-03-31") == "revenue", "still earning in the quarter after: not gone")
# more than a tenth gone beside a discontinued line is a sale whatever net income did; the net income of the two filings is asked, not one of before or after
line = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
line.income = {("quarter", Q25[1]): [("2025-08-04", 5 * M), ("2026-08-04", 9 * M)]}
check(not line.lighter("quarter", Q25[1]), "no discontinued line: accounting")
line.st = R.Statements(named(us()))
check(line.lighter("quarter", Q25[1]), "beside one: a sale")
line = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
for rows, cut in (((("2025-08-04", 5), ("2026-08-04", 5), ("2027-02-20", 9)), True), ((("2025-08-04", 5), ("2026-08-04", 9), ("2027-02-20", 5)), False)):
    line.income = {("quarter", Q25[1]): [(d, v * M) for d, v in rows]}
    check(line.lighter("quarter", Q25[1]) is cut, f"{rows}")
check(line._cut("quarter", Q25[1], ("2026-08-04", 28.0), ("2027-02-20", 25.0)) is False and line._cut("quarter", Q25[1], ("2025-08-04", 28.0), ("2027-02-20", 25.0)) is True, "from the filing before, not from the first")
# a loss that is less than three quarters of the equity gone does not explain it (TDS)
for ni, how in ((-10, "revenue"), (-8, "revenue"), (-7, "all"), (5, "all")):
    fell = us()
    next(b for b in fell["interim"]["balance"] if b["period_ending"] == "2026-06-30")["total_equity"] = 70 * M
    next(x for x in fell["interim"]["income"] if x["period_ending"] == "2026-06-30")["net_income"] = ni * M
    r.st = R.Statements(fell)
    check(r.leaves(dt.date(2026, 6, 30), "2026-03-31") == how, f"10 of 80 gone, net income {ni}")
one = filings({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
for of, kept in ((us(), True), (poor, False)):
    out, _ = run("APTX", of, figures=one, period="quarter")
    check(cell(out, "ps", "2026-06-30") is None and cell(out, "ev_sales", "2026-06-30") is None and (cell(out, "pe", "2026-06-30") is not None) is kept and said(out, "No multiples at 2026-06-30") is not kept, f"{row(out, 'pe')} {out['notes']}")
small.st = R.Statements(named(us()))
check(small.lighter("quarter", Q25[1]), "beside a discontinued line")
# twelve months to March 2026 are 2025 and a quarter less one of a year before; that June 2025 was stated again in August is not in them. It is in those to June 2025
check([large.lighter("annual", e) for e in ("2026-03-31", Q25[1], Y25)] == [False, True, False], "only what enters the sum")
year = told({Y25: 160.0}, [(Y25, "2026-11-04", 100.0)])
check([year.lighter("annual", e) for e in ("2026-03-31", Y25, Q25[2])] == [True, True, False], "the fiscal year does")
apart = us()
next(r for r in apart["interim"]["income"] if r["period_ending"] == Q25[2]).update({"net_income_continuing": 3 * M, "net_income_discontinued": 2 * M})
r = told({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)])
r.st = R.Statements(apart)
check([r.lighter("annual", e) for e in ("2026-03-31", "2026-06-30", "2026-09-30")] == [True, True, False], "a quarter whose profit has the business sold: so do its cash flows, for as long as it is one of the four")
r = told({Q25[2]: 28.0}, [(Q25[2], "2026-11-04", 25.0)])
r.st = R.Statements(apart)
check(r._apart({"fcf": 1.0, "da": 1.0}, "2026-03-31") == {"fcf": None, "da": None, "cash_mixed": True} and r._apart({"fcf": 1.0, "da": 1.0, "split": True}, "2026-03-31")["fcf"] == 1.0, "a price can be of after the sale all the same")
check(not r.lighter("annual", "2026-03-31") and r.lighter("quarter", Q25[2]), "the line came with the quarter as stated again: the fiscal year has the business in all of it")

# spun off in June 2026: the quarter to September first filed after it, the one it is set against before it and never given again (another fiscal calendar)
late = told({}, [])
late.filed.pop(("quarter", "2026-09-30")), late.filed.update({("quarter", "2026-09-30"): [("2026-11-04", 30 * M)]})
late.spun = ["2026-06-28"]
check(late.blanks("2026-09-30", "2025-09-30", True) == set(), "given again beside it: one footing")
late._year_on = lambda span, end: "2025-11-04"
check(late.blanks("2026-09-30", "2025-09-30", True) == set(W.Restated.GROWTH) and late.blanks("2026-06-30", "2025-06-30", True) == set(W.Restated.GROWTH) and late.blanks("2026-03-31", "2025-03-31", True) == set(), "not given again: no growth")
# within 1% is the same figure; a year stated again starts a footing on its own; a figure given again beside the next year stands on that filing's footing too
check(told({Q25[0]: 25.2}, [(Q25[0], K25, 25.0)]).starts == [] and told({Q25[0]: 26.0}, [(Q25[0], K25, 25.0)]).starts == [K25] and told({Y24: 90.0}, [(Y24, K25, 80.0)]).starts == [K25], "what counts as stated again")
r = told({Q25[0]: 50.0}, [(Q25[0], K25, 25.0)])
check(r.footings("quarter", Q25[1]) == {0, 1} and r.footings("quarter", Q24[1]) == {0} and r.footings("quarter", Q25[0]) == {1} and r.footings("quarter", "2026-03-31") == {1}, "June 2025 is given again, the same, in August 2026")
check(r.blanks("2026-03-31", Q25[0], True) == set() and r.blanks(Q25[0], Q24[0], True) == {*W.Restated.GROWTH, *W.Restated.TWELVE}, "growth and twelve months over two footings")
check(two.blanks(Y25, Y24, True) == {*W.Restated.OWN, *W.Restated.GROWTH} and two.blanks("2026-09-30", "2025-09-30", False) == {*W.Restated.OWN, *W.Restated.GROWTH, *W.Restated.TWELVE}, "a last quarter over two footings, and twelve months with it")
check({"gross_margin", "ebitda_margin", "operating_margin", "net_margin", "fcf_margin", "capex_revenue"} <= set(W.Restated.OWN) and {"ebit_yoy", "ocf_yoy", "fcf_yoy"} <= set(W.Restated.GROWTH) and
      {"roic", "asset_turnover", "inventory_turnover", "net_debt_ebitda", "interest_coverage"} == set(W.Restated.TWELVE), "what is over revenue, and what is over twelve months of the business")
# the grid's last quarter is neither the filings' nor the year less three quarters: nothing can be said of twelve months with it
odd = told(had | {"2026-09-30": 12.0}, [(e, K25, 25.0) for e in Q25] + [(Y24, K25, 80.0)], {**was, Y25: 60.0, "2026-09-30": 12.0})
check(odd.twelve("2026-03-31") == set(), f"{odd.twelve('2026-03-31')}")
check(W.Restated("X", R.Statements(us()), None, None).blanks("2026-09-30", None, False) == set(), "no filings: nothing told, nothing blank")

# every period stated again since: the grid holds together, but on 31 December 2025 the company still had the business
out, _ = run("FULL", us(), figures=filings(had, [(e, K25, 25.0) for e in Q25] + [(e, K25, 20.0) for e in Q24] + [(Y24, K25, 80.0)]))
check(near(row(out, "ps")[1], 500 / 190) and near(row(out, "revenue_yoy")[0], (115 / 95 - 1) * 100) and near(row(out, "ps")[0], 600 / 115), f"over the revenue of then ({row(out, 'ps')})")
# a fiscal year is what its 10-K says, whatever its quarters stand on
y = told({**had, Y25: 100.0}, [(Y24, K25, 80.0), (Y25, "2026-11-04", 90.0)], years={Y25: 90.0})
y.told = V.AsOf([(Y25, 100 * M, dt.date(2026, 2, 20))])
with patch.object(V, "sec_figures", lambda s, items=None: {}):
    check(y.at(dt.date(2026, 3, 31), Y25, {"revenue": 90 * M, "fcf": 1.0}) == {"revenue": 100 * M, "fcf": None, "operating_income": None, "da": None}, "the revenue filed by then")
check(W._figures({"fcf": 5.0, "cash_gone": True}, {})["fcf"] is None and W._figures({"fcf": 5.0}, {})["fcf"] == 5.0, "cash of a business sold is no yield of what remains")

# without a price, a share count or a rate the ratios still do not mix footings; nor without quarters
for what, kw in {"price": {"closes": C.CompositeError("down", kind="timeout")}, "currency": {"prof": {"currency": None}}, "count": {"prof": {"market_cap": 600 * M * 1500}}}.items():
    out, _ = run("SPUN", grid(was, {Y24: 160.0}), figures=sold, **kw)
    check(row(out, "pe") is None and cell(out, "revenue_yoy", Y25) is None and said(out, "would mix the two"), f"no {what}: {row(out, 'revenue_yoy')}")
# the filings of revenue did not answer: what may mix is blank, what one filing gives stays
def some(sym, items=None):
    if "revenue" in items:
        raise C.CompositeError("SEC down", kind="upstream")
    return sold


for period, kept, lost in (("annual", (Y25, Y24), "LTM"), ("quarter", ("2026-06-30", "2025-09-30"), Y25)):
    out, missing = run("DOWN", grid(was), figures=some, period=period)
    check([cell(out, "net_margin", c) is None for c in (*kept, lost)] == [False, False, True] and row(out, "revenue_yoy") is None and row(out, "ps") is None and near(cell(out, "pe", "LTM"), 600 / 23) and
              ("upstream", "the filings that state past periods again") in missing and said(out, "SEC EDGAR did not say which past periods") and said(out, "are left blank: SEC EDGAR did not say which periods"), f"{period}: {row(out, 'net_margin')} {missing}")
kept, _ = run("DOWN", grid(was), figures=some)
lost, _ = run("DOWN", named(grid(was)), figures=some)
check([cell(kept, k, Y25) is None for k in ("fcf_margin", "ebitda_margin", "net_debt_ebitda", "operating_margin")] == [False] * 4 and [cell(lost, k, Y25) is None for k in ("fcf_margin", "ebitda_margin", "net_debt_ebitda", "operating_margin")] == [True] * 3 + [False] and
      said(kept, "P/S and free cash flow yield at 2025-12-31, 2026-12-22 are left blank"), f"a fiscal year of a company that sold a business: its cash flows may still have it ({lost['notes']})")
yearly = grid(was, {Y24: 160.0})
yearly["interim"] = {s: [] for s in F.STATEMENTS}
out, _ = run("YEAR", yearly, figures=sold)
check(cell(out, "revenue_yoy", Y25) is None and said(out, "would mix the two"), f"100 / 160 without quarterly statements ({row(out, 'revenue_yoy')})")

# profit of the business sold, 30 of 100, beside revenue without it
part = grid()
for r in part["annual"]["income"]:
    r["net_income_discontinued"] = 30 * M if r["period_ending"] == Y25 else 0.0
    r["net_income_continuing"] = r["net_income"] - r["net_income_discontinued"]
out, _ = run("SOLD", part, figures=filings())
check(cell(out, "net_margin", Y25) is None and cell(out, "fcf_margin", Y25) is None and near(cell(out, "operating_margin", Y25), 20.0) and near(cell(out, "net_margin", Y24), 20.0) and near(cell(out, "pe", Y25), 500 / 19) and
      said(out, "that revenue leaves out, there or a year before: margins with them and the growth of cash flows are left blank (FY 2025-12-31)"), f"{row(out, 'net_margin')} {out['notes']}")

# spun off after the figures of the day and before its price: they have the business and the price has not
odd = [(f"20{2 * i:02d}-06-01", r) for i, r in enumerate((1.061, 1.323, 1.281, 6.665, 0.9534883720930233, 2.39, 1.011, 1.253, 1.128, 1.714, 1.111))]
check(W.spun_off([*odd, *(("1990-01-01", r) for r in (1.25, 1.3333, 4 / 3, 1.5, 5 / 3, 1.75, 2.0, 2.5, 3.0, 7.0, 10.0, 0.5, 0.125, 1 / 15, 2 / 3))]) == [d for d, _ in odd] and W.spun_off(None) == [],
      f"an odd ratio is a spin-off, a small fraction a split ({W.spun_off(odd)})")
counted = [{"span": "quarter", "end": e, "value": v, "filed": f, "form": "10-Q"} for e, f, v in (("2021-09-30", "2021-11-04", 100.0), ("2022-03-31", "2022-05-04", 100.4))]
check(W.spun_off([("2022-03-01", 1.03)], counted) == ["2022-03-01"] and W.spun_off([("2022-03-01", 1.03)], [counted[0], {**counted[1], "value": 102.6}]) == [], "3% more shares: a share dividend; as many as before: a spin-off")
check(W.spun_off([("2022-03-01", 1.12)], counted[:1]) == W.spun_off([("2022-03-01", 1.1)]) == ["2022-03-01"], "the counts do not tell yet: held to be a spin-off")
plain = R.Statements(yahoo())
gone = yahoo()
gone["annual"]["income"][0]["net_income_discontinuous_operations"] = 5.0 * M
gone = R.Statements(gone)
steps = [("2024-06-10", 1.1), ("2021-06-08", 1.4003), ("2026-05-08", 1.49), ("2025-11-03", 1.196)]
check(W.spun_off(steps, st=plain) == ["2025-11-03"] and W.spun_off(steps, st=gone) == ["2024-06-10", "2026-05-08", "2025-11-03"], f"Yahoo: whole percents are shares given, but beside a discontinued business within some two years ({W.spun_off(steps, st=gone)})")
check(W.spun_off([("2024-06-10", r) for r in (1.6, 1.7, 1.8, 1.9, 2.1)]) == [], "17 for 10")
check(W.spun_off([("2023-07-27", 1.0379), ("2024-07-26", 1.02), ("2025-07-22", 1.01)]) == [] and W.spun_off([("2023-01-04", 1.281), ("2024-01-10", 1.253)]) == ["2023-01-04", "2024-01-10"], "shares given every summer; two large businesses a year apart")
for ratio in (1.323, 6.665, 0.9535):
    out, _ = run("LEFT", grid(was), figures=sold, splits=[("2025-10-02", ratio)])
    check([row(out, k)[1] for k in W.MEASURES] == [None] * 6 and near(row(out, "pe")[0], 600 / 23) and said(out, "No multiples at 2025-12-31: a business was spun off by then") and not said(out, "give no share count") and not said(out, "filed by then"), f"{row(out, 'pe')} {out['notes']}")
for ratio in (1.5, 2.0):
    check(near(row(run("LEFT", grid(was), figures=sold, splits=[("2025-10-02", ratio)])[0], "ps")[1], 500 / 190), "a split is not one")
# spun off on 2 February 2026 and out of revenue since: net income of the twelve months still has its profit, until they are all of after that day
for sold_part, shown in ((2.0, False), (0.01, True), (None, False)):
    profit = us()
    for x in profit["interim"]["income"] + profit["annual"]["income"]:
        if x["period_ending"] == "2026-03-31" and sold_part is not None:
            x.update({"net_income_continuing": (6 - sold_part) * M, "net_income_discontinued": sold_part * M})
        elif sold_part is not None:
            x.update({"net_income_continuing": x["net_income"], "net_income_discontinued": 0.0})
    out, _ = run("MMMX", profit, figures=filings({Q25[1]: 28.0}, [(Q25[1], "2026-08-04", 25.0)]), splits=[("2026-02-02", 1.196)], period="quarter")
    check((cell(out, "pe", "LTM") is not None) is shown and cell(out, "pb", "LTM") is not None and said(out, "No P/E at 2026-12-22") is not shown, f"{sold_part}: {row(out, 'pe')} {out['notes']}")
r = W.Restated("X", R.Statements(us()), [], [])
check([r.earns(d, "2026-09-30") for d in ("2025-09-30", "2025-11-03", "2026-09-30", "2026-10-01")] == [False, True, True, False], "of the twelve months to that day")
out, _ = run("TODAY", us(), figures=filings(), splits=[("2026-10-01", 6.665)], est=years_ahead((2.5, 3.0), (126 * M, 140 * M)))
check([(row(out, k) or [None])[0] for k in W.MEASURES] == [None] * 6 and [r["key"] for r in out["forward"]["rows"]] == ["forward_pe"] and near(cell(out, "pe", Y25), 500 / 19), f"today's price without it, the latest figures with it; before it both have it ({row(out, 'pe')})")
# two days before the quarter ended: its 10-Q still has the business, the next one states it again
h = told({**had, "2026-09-30": 12.0}, [(e, K25, 25.0) for e in Q25] + [(Y24, K25, 80.0), ("2025-09-30", "2026-11-04", 10.0)], mixed)
day = dt.date.fromisoformat
check([h.holds("2026-06-28", day(on), end) for on, end in (("2026-06-30", "2026-03-31"), ("2026-09-30", "2026-06-30"), ("2026-11-03", "2026-06-30"), ("2026-11-04", "2026-09-30"))] == [True, True, True, False], "until the day a filing states a period again")
check(h.holds("2025-10-02", day(K25), "2025-09-30"), "figures of before it have it, whatever was filed since")
quiet = told({}, [])
check([quiet.holds("2026-02-10", day(on), end) for on, end in (("2026-05-10", "2026-03-31"), ("2026-11-10", "2026-09-30"), ("2027-05-10", "2027-03-31"))] == [True, True, False], "nothing stated again: until all twelve months are of after it")
check([h.holds("2025-06-20", day("2025-12-31"), "2025-09-30")] == [True], "stated again within the year after")

# the filings give a share count from 2026 on only
short = facts()
short["shares"] = [p for p in short["shares"] if p[0] >= "2026"]
check(any("No multiples at 2025-12-31: the filings public by then give no share count" in n for n in run("GAPS", us(), figures=short)[0]["notes"]), "a column without a share count is explained")

# losses, more cash than market value
bad = us()
for s in ("annual", "interim"):
    for r in bad[s]["income"]:
        r["net_income"] = r["net_income_to_common"] = -M
    for r in bad[s]["balance"]:
        r["cash_and_equivalents"] = 900 * M
out, _ = run("LOSS", bad)
check(row(out, "pe")[:2] == [R.NM, R.NM] and row(out, "ev_ebitda")[0] == R.NM and row(out, "ev_sales")[0] == R.NM and near(row(out, "ps")[0], 600 / 115), "a loss, and more net cash than market value: NM; price to sales stays")

# the shares of the filing are not the shares quoted: nothing is guessed
out, missing = run("CLSA", us(), prof={"market_cap": 600 * M * 1500})
check(not {"pe", "ps"} & {r["key"] for r in out["rows"]} and near(row(out, "net_margin")[0], 20.0) and any("Valuation multiples are not shown: the share count in the filings of CLSA" in n for n in out["notes"]) and missing == [] and
      not any("P/E" in n for n in out["notes"]), f"the ratios stay and the reason is said ({out['notes']})")
for what, kw in {"prices": {"closes": C.CompositeError("Yahoo Finance did not answer", kind="timeout")}, "the profile": {"prof": {"currency": None}}, "share counts": {"figures": C.CompositeError("SEC down", kind="upstream")}}.items():
    out, missing = run("DOWN", us(), **kw)
    check(missing and missing[-1][0] in ("timeout", "upstream") and missing[-1][1] == "valuation multiples" and near(row(out, "roe")[0], 23 / 80 * 100) and row(out, "pe") is None, f"{what} did not answer: partial, the ratios stay ({missing})")
bank, _ = run("BANK", us(), prof={"industry": "Banks - Regional"})
check({r["key"] for r in bank["rows"] if r["section"] == "Valuation"} == {"pe", "pb", "ps"}, "a bank: no enterprise value, no free cash flow yield")


# ---------------------------------------------------------------- Yahoo's statements: an ADR quoted in another currency
fx = statement_fx.Rates([("2024-12-31", 33.0), ("2025-12-31", 32.0), ("2026-12-22", 30.0)], statement_fx.YAHOO_SRC, "Yahoo Finance closes")
ADR = {"prof": {"industry": "Semiconductors", "market_cap": 200 * M * 300}, "fx": fx, "closes": [("2024-12-31", 100.0), ("2025-12-31", 200.0), ("2026-12-22", 300.0)]}
out, _ = run("TWCO", yahoo(), **ADR)
# today: 1.8 trillion TWD over 4 x 30 = 120 billion of net income; end of 2025: 200 x 32 x 200 = 1.28 trillion over 2024's 50 billion, as 2025's count from 31 March 2026
check(near(row(out, "pe")[0], 15.0) and near(row(out, "ps")[0], 1800 / 480) and near(row(out, "ev_ebitda")[0], 1850 / 180) and near(row(out, "fcf_yield")[0], 54 / 1800 * 100), f"in the currency of the statements, on the ADRs there would be ({row(out, 'pe')})")
check(near(row(out, "pe")[1], 1280 / 50) and out["columns"][1]["figures_to"] == "2024-12-31", f"at the rate of that day, over the year public by then ({row(out, 'pe')})")
check(out["columns"][0]["figures_to"] == "2026-09-30", "83 days after the quarter: what the source shows today is public today")
check(any("90 days after the period" in n and "stated again since" in n for n in out["notes"]) and any("Prices in USD are turned into TWD" in n for n in out["notes"]) and any("(0.2 for each ordinary share). Figures per share are per ordinary share" in n for n in out["notes"]), f"all three are said ({out['notes']})")
out, _ = run("LON.L", {**yahoo(), "currency": "GBP"}, closes=[("2026-12-22", 1500.0)], prof={"currency": "GBp", "market_cap": 1000 * M * 15})
check(near(row(out, "ps")[0], 15 * 1000 / 480e3, 1e-4) and not any("turned into" in n for n in out["notes"]), "a price in pence over figures in pounds")
for splits in ([("2026-11-02", 3.0)], None):
    if splits is None:
        with patch.object(R, "_splits", lambda s: None):
            out, missing = run("TWCO", yahoo(), **ADR)
        check(missing[-1][0] == "upstream" and row(out, "pe") is None, "splits not known: no multiple, asked again")
    else:
        out, missing = run("TWCO", yahoo(), splits=splits, **ADR)
        check(missing == [] and any("split its shares after the latest balance sheet" in n for n in out["notes"]), f"a split since the last balance sheet: not known which shares it counts ({missing})")

for day in ("2026-02-02", "2026-07-01"):
    out, _ = run("TWCO", yahoo(), splits=[(day, 1.323)], **ADR)
    check(row(out, "pe") is None and any("No multiples at 2025-12-31: a business was spun off since" in n for n in out["notes"]) and any("No multiples at 2026-12-22: a business was spun off by then" in n for n in out["notes"]),
          f"Yahoo's share counts of before a spin-off are not on the footing of its closes, and twelve months that reach back over it may still have the business ({out['notes']})")
    check([cell(out, k, "LTM") for k in ("operating_margin", "asset_turnover")] == [None] * 2 and near(cell(out, "operating_margin", "2025-12-31"), 30.0) and near(cell(out, "revenue_yoy", "2025-12-31"), 100.0) and
          any("Yahoo Finance does not say which periods of before still have it" in n for n in out["notes"]), f"fiscal years stay ({row(out, 'operating_margin')})")
# a 10-K gives three years: 2025, with the spin-off in it, 2024 and 2023 are without the business, 2022 is as it was
four = R.Statements({**yahoo(), "annual": {k: [{**v[0], "period_ending": f"{y}-12-31"} for y in (2025, 2024, 2023, 2022)] for k, v in yahoo()["annual"].items()}})
y = W.Restated("X", four, [], [], gone=["2025-11-03"])
check([y.blanks(f"{a}-12-31", f"{a - 1}-12-31", False) for a in (2025, 2024, 2023)] == [set(), set(), set(W.Restated.GROWTH)] and W.Restated("X", four, [], [], gone=["2026-02-03"]).blanks("2023-12-31", "2022-12-31", False) == set(),
      "growth of the oldest of them; a spin-off since the latest fiscal year has changed none yet")
out, _ = run("TWCO", yahoo(), splits=[("2026-07-01", 1.323)], period="quarter", **ADR)
check([cell(out, "operating_margin", c) is None for c in ("2026-09-30", "2026-06-30", "2025-12-31")] == [False, False, True] and row(out, "revenue_yoy") is None, f"the last quarter of the year before is worked out from it ({row(out, 'operating_margin')})")

# ---------------------------------------------------------------- forward multiples: today's price over the consensus of the years ahead
out, missing = run("USCO", us(), est=years_ahead((2.5, 3.0), (126 * M, 140 * M)))
fw = out["forward"]
# close 60 / 2.5 and / 3; EV 630 / 126 and / 140
check({r["key"]: r["values"] for r in fw["rows"]} == {"forward_pe": [24.0, 20.0], "forward_ev_sales": [5.0, 4.5]} and fw["basis"] == "Non-GAAP" and missing == [], f"by hand ({fw})")
check([(c["key"], c["period_ending"], c["eps_analysts"], c["revenue_analysts"], c["thin"]) for c in fw["columns"]] == [("FY+1E", "2026-12-31", 12, 9, False), ("FY+2E", "2027-12-31", 2, 9, True)] and
      any("fewer than 3 analysts for FY+2E" in n for n in out["notes"]) and any("consensus" in s["detail"] for s in out["sources"]), "analysts by year, thin coverage said, the source named")
fw = run("LOSS", us(), est=years_ahead((-1.0, 0.0), (126 * M, 140 * M), rev_ccy="EUR"))[0]["forward"]
check([(r["key"], r["values"]) for r in fw["rows"]] == [("forward_pe", [R.NM, R.NM])], "a loss expected: NM; revenue in another currency than the statements: no multiple")
check([r["key"] for r in run("BANK", us(), prof={"industry": "Banks - Regional"}, est=years_ahead((2.5, 3.0), (126 * M, 140 * M)))[0]["forward"]["rows"]] == ["forward_pe"], "a bank: no enterprise value")
check(run("NONE", us())[0]["forward"] is None and run("NONE", us(), est=years_ahead((None, None), (None, None)))[0]["forward"] is None, "no estimates: no forward part")
out, missing = run("DOWN", us(), est=C.CompositeError("throttled", kind="rate_limited"))
check(out["forward"] is None and missing == [("rate_limited", "Yahoo Finance's consensus estimates")] and row(out, "pe"), f"estimates did not answer: partial, the grid stays ({missing})")
check(run("PART", us(), est=years_ahead((2.5, 3.0), (None, None), _failed=["rev"]))[1] == [("part", "Yahoo Finance's consensus estimates")] and run("PART", us(), est=years_ahead((2.5, 3.0), (1.0, 1.0), _failed=["trend"]))[1] == [], "only a part that is used is missed")
# the ADR: EPS in dollars, the currency it is quoted in and not that of its statements, is for the ADR; in TWD it can be for the ordinary share
out, _ = run("TWCO", yahoo(), est=years_ahead((20.0, 25.0), (500e3 * M, 600e3 * M), rev_ccy="TWD"), **ADR)
check([r["values"] for r in out["forward"]["rows"]] == [[15.0, 12.0], [3.7, round(1850 / 600, 4)]], f"300 / 20 and 1850 / 500 billion ({out['forward']})")
out, _ = run("TWCO", yahoo(), est=years_ahead((100.0, 120.0), (None, None), ccy="TWD"), **ADR)
check(out["forward"] is None and any("do not say whether they are for the share or ADR quoted" in n for n in out["notes"]), "not known which share: left out, said")
out, _ = run("ONE", yahoo(200.0), est=years_ahead((600.0, 900.0), (None, None), ccy="TWD"), **ADR)
check([r["values"] for r in out["forward"]["rows"]] == [[15.0, 10.0]], f"an ADR for one share: 300 USD x 30 / 600 TWD ({out['forward']})")


# no share count to use: no multiple of the past, but the forward P/E needs none
out, missing = run("VCO", us(), figures={"shares": [], "_annual": {}}, est=years_ahead((2.5, 3.0), (126 * M, 140 * M)))
check([(r["key"], r["values"]) for r in out["forward"]["rows"]] == [("forward_pe", [24.0, 20.0])] and row(out, "pe") is None and any("gives no share count for VCO" in n for n in out["notes"]) and missing == [], f"{out['forward']} {missing}")
# Yahoo names no market value: the ADR cannot be told from the ordinary share, so nothing is shown rather than five times too much
out, _ = run("TWCO", yahoo(), **{**ADR, "prof": {"industry": "Semiconductors", "market_cap": None}}, est=years_ahead((100.0, 120.0), (None, None), ccy="TWD"))
check(row(out, "pe") is None and out["forward"] is None and any("names no market value" in n for n in out["notes"]), f"{out['notes']}")

# ---------------------------------------------------------------- the route: one row a period, a column a ratio
out, _ = run("USCO", us(), route={}, est=years_ahead((2.5, 3.0), (126 * M, 140 * M)))
check_as_of("ratios", out, "2026-09-30", "USCO: twelve months to the latest quarter")
covered("ratios", "us", out)
now, fy25, fy24 = out["results"]
check([r["period"] for r in out["results"]] == ["LTM", "FY", "FY"] and near(now["pe"], 600 / 23) and near(fy25["pe"], 500 / 19) and (fy25["price_date"], fy25["figures_to"], fy25["close"]) == ("2025-12-31", "2025-09-30", 50.0), f"{fy25}")
check([m["key"] for m in out["metrics"]][:6] == list(W.MEASURES) and all(m["key"] in now and m["formula"] for m in out["metrics"]) and {m["unit"] for m in out["metrics"]} <= {"x", "pct", "ccy"} and out["forward"]["rows"], "what each column is, in the order shown")
check(all(k in K.COLUMNS["ratios"] for k in R.METRICS) and out["currency"] == "USD" and out["status"] == "ok", "a unit for every ratio")
out, _ = run("LOSS", bad, route={"period": "quarter"})
check_as_of("ratios", out, "2026-09-30", "LOSS: the quarters")
check([r["period"] for r in out["results"]][:3] == ["LTM", "Q", "Q"] and out["results"][0]["pe"] is None and "pe" in out["results"][0]["nm"] and "pe" not in out["results"][3]["nm"], f"NM: blank in its column and named in the row; a blank is not NM ({out['results'][3]})")
out, _ = run("TWCO", yahoo(), route={}, **ADR)
check_as_of("ratios", out, "2026-09-30", "an ADR on Yahoo's statements")
out, _ = run("SAP.DE", {**yahoo(), "currency": "EUR"}, route={}, closes=[("2026-12-22", 300.0)], prof={"currency": "EUR", "market_cap": 1000 * M * 300})
check_as_of("ratios", out, "2026-09-30", "SAP.DE: Yahoo's statements in EUR")
covered("ratios", "eur", out)
check(out["currency"] == "EUR" and near(out["results"][0]["book_share"], 450.0), f"450 billion over 1000 million shares ({out['results'][0]})")
# in dollars: book value at the rate of its day; ratios unchanged
usd = statement_fx.Rates([((dt.date(2023, 12, 25) + dt.timedelta(days=i)).isoformat(), 1.1 if i < 1000 else 1.2) for i in range(1100)], statement_fx.ECB_SRC, "ECB reference rates")
new, _ = run("SAP.DE", {**yahoo(), "currency": "EUR"}, route={"currency": "usd"}, closes=[("2026-12-22", 300.0)], prof={"currency": "EUR", "market_cap": 1000 * M * 300}, fx=usd)
check(new["currency"] == "USD" and new["reported_currency"] == "EUR" and [r["book_share"] for r in new["results"]] == [540.0, 495.0, 495.0] and new["results"][0]["pe"] == out["results"][0]["pe"] and new["results"][0]["roe"] == out["results"][0]["roe"] and
      any("translated from EUR" in n for n in new["notes"]) and "ECB" in [s["name"] for s in new["sources"]], f"1.2 on 30 September 2026, 1.1 before 20 September ({[r['book_share'] for r in new['results']]})")
with patch.object(statement_fx, "rates", lambda a, b, start: usd):
    rows, notes, _ = R._translate([{"period": "LTM", "period_ending": "2026-09-30", "eps": 2.0}, {"period": "FY", "period_ending": "2025-12-31", "eps": 1.0}, {"period": "FY", "period_ending": "2020-12-31", "eps": 1.0}], "EUR", "USD", False)
# 1 October 2025 to 30 September 2026: 354 days at 1.1 and 11 at 1.2
check(near(rows[0]["eps"], 2 * (1.1 * 354 + 1.2 * 11) / 365, 1e-4) and rows[1]["eps"] == 1.1 and rows[2]["eps"] is None and any("2020-12-31: left blank" in n for n in notes), f"earnings at the average rate of the period ({rows}, {notes})")
# quarters in another currency: three months at their own average; no rates: the grid stays, in the currency reported
q, _ = run("SAP.DE", {**yahoo(), "currency": "EUR"}, route={"currency": "USD", "period": "quarter"}, closes=[("2026-12-22", 300.0)], prof={"currency": "EUR", "market_cap": 1000 * M * 300}, fx=usd)
check(q["results"][1]["period"] == "Q" and q["results"][1]["book_share"] == 540.0 and q["currency"] == "USD", f"{q['results'][1]}")
kept, missing = run("SAP.DE", {**yahoo(), "currency": "EUR"}, route={"currency": "USD"}, closes=[("2026-12-22", 300.0)], prof={"currency": "EUR", "market_cap": 1000 * M * 300}, fx=C.CompositeError("down", kind="upstream"))
check(kept["currency"] == "EUR" and near(kept["results"][0]["book_share"], 450.0) and missing[-1][0] == "upstream" and "stay in EUR" in missing[-1][1], f"no rates: said, as reported ({missing})")

# ---------------------------------------------------------------- the currency of Yahoo's statements is that of their amounts, not of the country
series = {"timeseries": {"result": [{"annualTotalRevenue": [None, {"asOfDate": "2024-12-31", "currencyCode": "ARS"}, {"asOfDate": "2025-12-31", "currencyCode": "USD"}]}, {"meta": {}, "quarterlyNetIncome": [{"asOfDate": "2026-09-30", "currencyCode": "USD"}]}]}}
with patch.object(C, "cached_disk", lambda name, ttl, fn: fn()), patch.object(C, "fetch", lambda url, **k: series):
    named = F.yahoo_currencies("YPFX")
    check(named == {"2024-12-31": "ARS", "2025-12-31": "USD", "2026-09-30": "USD", "": "USD"}, f"{named}")
    with patch.object(C, "api_full", lambda *a, **k: {"results": [{"period_ending": "2024-12-31", "total_revenue": 9.0}, {"period_ending": "2025-12-31", "total_revenue": 5.0}]}):
        rows, extra = F._get("YPFX", "income", "yfinance", "annual", 5)
check([(r["period_ending"], r["reported_currency"]) for r in rows] == [("2025-12-31", "USD")] and extra["other_currency"] == ["2024-12-31"], f"a year in pesos is no part of a series in dollars ({rows}, {extra})")
with patch.object(C, "cached_disk", lambda name, ttl, fn: fn()), patch.object(C, "fetch", lambda url, **k: {"timeseries": {"result": []}}):
    check(F.yahoo_currencies("NONE") == {}, "no currency named: none guessed")
    try:
        V._yahoo_pack("NONE", "USD")
        got = None
    except C.CompositeError as e:
        got = e
    check(got is not None and got.kind == "not_covered" and "does not name the currency" in str(got), f"bands: no rate of one taken for granted ({got})")
asked = []
with patch.object(F, "yahoo_currencies", side_effect=C.CompositeError("slow", kind="timeout")), patch.object(C, "api_full", lambda *a, **k: {"results": [{"period_ending": "2025-12-31", "total_revenue": 5.0}]}), \
        patch.object(C, "partial_from", lambda e, what: asked.append((C.kind_of(e), what))):
    rows, _ = F._get("SLOW", "income", "yfinance", "annual", 5)
    check(len(rows) == 1 and rows[0]["reported_currency"] is None and asked == [("timeout", "the currency of Yahoo Finance's statements")], f"the statement stays, without a currency, and it is said ({rows}, {asked})")
    try:
        F._set_of("SLOW", "yfinance")
        got = None
    except C.CompositeError as e:
        got = e
    check(got is not None and got.kind == "timeout", f"no ratio over amounts of an unknown currency, asked again later ({got})")

for p in ({"currency": "CHF"}, {"period": "monthly"}, {"source": "bloomberg"}):
    refused("ratios", {"symbol": "AAPL", **p}, "input")
refused("ratios", {"symbol": "SAP.DE", "source": "sec"}, "not_covered")
C.reset_runtime_caches()
check(sum(v is not None for v in compared) > 200 and compared.count(None) > 100, f"grid and chart compared on every day above: {len(compared)} cells, {compared.count(None)} of them blank in both")

done("test_ratio_valuation")
