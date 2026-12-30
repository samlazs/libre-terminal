"""Financial ratios (terminal/composite/equity/ratios.py) from one source's three statements, offline. Every expected
figure is worked by hand from the rows below.

AAPL, SEC, USD millions as filed (fiscal years to 26 September 2026 and 27 September 2025):
  debt 1997 + 9906 + 68208 = 80111 and 7979 + 12350 + 78328 = 98657
  invested 80111 + 112093 - 36305 = 155899 and 98657 + 73733 - 35934 = 136456, average 146177.5
  NOPAT 158063 x (1 - 27062 / 159237) = 131200.6; ROIC 131200.6 / 146177.5 = 89.754%
  ROE 132175 / ((112093 + 73733) / 2 = 92913) = 142.257%; FCF 145097 - 9041 = 136056, 28.414% of 478834
  net debt / EBITDA (80111 - 36305) / (158063 + 13423) = 43806 / 171486 = 0.25545

JPM, SEC, USD millions as filed (2025 and 2024):
  efficiency 95640 / (95443 + 87004) = 52.421%; equity / assets 362438 / 4424900 = 8.191%
  loans / deposits 1467664 / 2559320 = 57.346% on the filing's total: its two deposit lines, 2036071, are the U.S. offices only
  provision / average loans 14212 / ((1467664 + 1323643) / 2) = 1.0183%"""

import datetime as dt
import urllib.parse
from unittest.mock import patch

from _common import check, done

import composite as C
import valuation
from _fixtures import no_retry_delays, serve
from composite.equity import filed_lines
from composite.equity import financials as F
from composite.equity import ratio_rules as RULES
from composite.equity import ratios as R

TODAY = dt.date(2026, 12, 22)
M = 1e6
filed_lines.load = lambda sym: None          # the standard statements alone here; the filings' own lines: test_filed_lines.py
filed_lines.older = lambda sym, tags: []


def near(a, b, tol=1e-3):
    return isinstance(a, float) and abs(a - b) <= tol


# ---------------------------------------------------------------- arithmetic
check(R.ratio(0.0, 5.0) == 0.0 and R.ratio(5.0, 0.0) == R.NM and R.ratio(5.0, -1.0) == R.NM and R.ratio(None, 0.0) is None and R.ratio(1.0, None) is None, "zero is a number, a denominator at or below zero is NM, a missing line is blank")
check(near(R.growth(110.0, 100.0), 10) and R.growth(5.0, -3.0) == R.NM and R.growth(None, 3.0) is None and near(R.growth(-3.0, 6.0), -150), "growth from a loss means nothing; into a loss it does")
check(R.tax_rate(40.0, 100.0) == 0.35 and R.tax_rate(-5.0, 100.0) == 0.0 and R.tax_rate(5.0, -10.0) == 0.0 and R.tax_rate(None, 10.0) is None, "tax rate from 0 to 35%")
check(R.year_ago("2026-09-26", ["2025-09-27", "2025-06-28", "2024-09-28"]) == "2025-09-27" and R.year_ago("2026-03-31", ["2025-06-30"]) is None, "a year before, 52 weeks or 53")

# ---------------------------------------------------------------- one source's lines
sec_income = {"total_revenue": 100.0, "total_operating_income": 20.0, "depreciation_and_amortization": 5.0, "net_income": 12.0, "net_income_to_noncontrolling_interest": 2.0, "net_income_to_common": 9.5,
              "diluted_eps": 0.95, "weighted_ave_diluted_shares_os": 10.0, "total_pretax_income": 16.0, "income_tax_expense": 4.0}
f = R.flows("sec", sec_income, {"net_cash_from_operating_activities": 30.0, "purchase_of_plant_property_and_equipment": -8.0, "depreciation_and_amortization": 5.1})
check(f["ni"] == 10.0 and f["ebitda"] == 25.1 and f["fcf"] == 22.0 and f["capex"] == 8.0 and f["nopat"] == 15.0 and f["eps"] == 0.95, f"net income without the minority's part, capital expenditure an outflow ({f})")
# a business sold: the part of profit and cash that revenue of 100 leaves out. 3 of net income, 4 of cash flow; a filing that does not split its cash flows; a line of another filing
sale = {"total_revenue": 100.0, "net_income": 12.0, "net_income_continuing": 9.0, "net_income_discontinued": 3.0}
cash = {"net_cash_from_operating_activities": 30.0, "net_cash_from_continuing_operating_activities": 26.0, "net_cash_from_discontinued_operating_activities": 4.0}
same = {"net_cash_from_operating_activities": 30.0, "net_cash_from_continuing_operating_activities": 30.0}
gone = [tuple(R.flows("sec", a, b)[k] for k in ("ni_gone", "cash_gone")) for a, b in ((sale, cash), (sale, same), (sale, same | {"net_cash_from_discontinued_operating_activities": 0.0}), ({**sale, "net_income": 9.0}, cash),
        ({**sale, "net_income": 9.9, "net_income_discontinued": 0.9}, same), ({**sale, "net_income_discontinued": 0.0}, same), ({k: v for k, v in sale.items() if k != "net_income_discontinued"}, same), ({"total_revenue": 100.0, "net_income": 12.0}, same), (sale | {"total_revenue": None}, cash))]
check(gone == [(True, True), (True, True), (True, False), (False, True), *[(False, False)] * 5], f"{gone}: a gap without a discontinued line is the part of the minority")
gone = [tuple(R.flows("yfinance", {"total_revenue": 100.0, "net_income": 12.0, "net_income_discontinuous_operations": a}, {"operating_cash_flow": 30.0, "cash_from_discontinued_operating_activities": b})[k] for k in ("ni_gone", "cash_gone"))
        for a, b in ((3.0, 4.0), (-3.0, None), (0.5, 0.5), (None, None))]
check(gone == [(True, True), (True, True), (False, False), (False, False)], f"Yahoo's lines ({gone})")
sale["depreciation_and_amortization"] = 5.0
check([R.flows("sec", sale | {"total_operating_income": 20.0}, c)["ebitda"] for c in (same, cash)] == [None, 25.0], "depreciation of cash flows that do not tell the two apart has the business sold")
check(R.sold({}, {}, year={"ocf_sold": None}, lighter12=True) == {"net_debt_ebitda"} and R.sold({}, {}, year={"ocf_sold": 0.1}, lighter12=True) == set(), "a quarter's column has the EBITDA of twelve months")
check("net_margin" in R.sold({"ocf_sold": 0.1}, {}, True) and "net_margin" not in R.sold({"ocf_sold": 0.1, "ni_sold": -0.3}, {}, True), "profit of the whole company over the revenue of what remains, unless the filing says how little of it was sold")
check(R.sold({"ocf_sold": None, "ni_sold": 0.1}, {}, True) == {"ebitda_margin", "fcf_margin", "capex_revenue", "ocf_yoy", "fcf_yoy"} and R.sold({"ocf_sold": 0.1, "ni_sold": 0.1}, {"ocf_sold": None}, True, True) == {"ocf_yoy", "fcf_yoy"} and R.sold({"ocf_sold": 0.1, "ni_sold": 0.1}, {}, True) == set(),
      "revenue of a later filing beside cash flows as first filed")
check(R.sold({"ni_gone": True, "cash_gone": True}, {}) == {"net_margin", "fcf_margin", "capex_revenue", "ocf_yoy", "fcf_yoy"} and R.sold({}, {"ni_gone": True, "cash_gone": True}) == {"ocf_yoy", "fcf_yoy"} and R.sold({}, {}) == set(), "margins of the period, growth from it and to it")
f = R.flows("sec", {"total_revenue": 15655e6, "net_income": 1769e6, "net_income_to_common": 2.37}, {})
check(f["ni_common"] is None and R.flows("sec", {"net_income": 1769e6, "net_income_to_common": 1759e6}, {})["ni_common"] == 1759e6, "2.37 dollars a share on the line of the total is not 2.37 dollars of net income")
f = R.flows("sec", sec_income, {"net_cash_from_operating_activities": 30.0, "depreciation_and_amortization": 9.0})
check(f["fcf"] is None and f["capex"] is None and f["da"] is None and f["ebitda"] is None, "no capital expenditure named: no free cash flow; two unlike depreciations: neither")
check(R.flows("sec", {}, {"net_cash_from_operating_activities": 30.0, "purchase_of_plant_property_and_equipment": 8.0})["fcf"] is None, "an outflow with the wrong sign is not guessed at")
check(R.flows("sec", {**sec_income, "diluted_eps": 0.26}, {})["eps"] is None, "0.26 a share against 9.5 / 10 = 0.95: an EPS on other shares is dropped")
f = R.flows("yfinance", {"operating_revenue": 5437.3, "gross_profit": 5320.6, "cost_of_revenue": 428.8, "operating_income": 2593.8, "total_operating_income_as_reported": 2260.6}, {"free_cash_flow": 3994.8, "operating_cash_flow": 3994.8})
check(near(f["revenue"], 5749.4) and f["ebit"] == 2260.6 and f["fcf"] is None, "Yahoo: all revenue, operating income as reported, and its own free cash flow is not used when no capital expenditure is named")

NAMED = {"short_term_debt"}
bal = {"long_term_debt": 68208.0, "short_term_debt": 1997.0, "current_portion_of_long_term_debt": 9906.0, "total_equity": 112093.0, "cash_and_equivalents": 36305.0}
b = R.balances("sec", bal, NAMED, {})
check(b["debt"] == 80111.0 and b["invested"] == 155899.0 and b["net_debt"] == 43806.0, f"debt from its three lines ({b['debt']})")
check(R.balances("sec", bal, NAMED, None)["debt"] is None and R.balances("sec", bal, NAMED, {}, "IFRS")["debt"] is None, "no debt while the filing's own lines do not answer, nor from the standard lines of an IFRS filing")
# (long, current portion, short), named, the filing's own lines -> debt. Balance sheets as filed, USD millions
for who, lines, named, tags, want in (
        ("Apple 2026", (68208, 9906, 1997), NAMED, {"whole": 78114, "later": 68208}, 80111),
        ("Union Pacific 2025: the long-term line is the total", (31814, 1520, 0), set(), {"whole": 31814}, 31814),
        ("Union Pacific 2024: it is not", (29767, 1425, 0), set(), {"whole": 31192}, 31192),
        ("Occidental 2025: the total beside its own long-term part", (21397, 1773, None), set(), {"whole": 21397, "later": 20623}, 21397),
        ("Occidental 2024: the total, its long-term part close by", (25324, 1138, None), set(), {"whole": 25324, "later": 24978}, 25324),
        ("Qualcomm 2024: the total's name on the long-term part, the rest said apart", (13270, 1364, None), set(), {"whole": 13270, "later": 13270, "due": 1364}, 14634),
        ("McDonald's 2025: the same, and no word on what is due", (39973, 725, 798), NAMED, {"whole": 39973, "later": 39973}, None),
        ("Home Depot, February 2025: leases in the lines, not in the total", (48485, 4582, 316), NAMED, {"whole": 51365, "leased": 48485, "leases": True}, 51681),
        ("Target, January 2021: the same", (11536, 1144, None), set(), {"whole": 10643, "leased": 11536, "leases": True}, 10643),
        ("Target, October 2026: no total to take the leases out with", (14187, 1143, None), set(), {"leased": 14187, "leases": True}, None),
        ("Occidental, September 2026: leases in the long-term part too", (11625, 205, None), set(), {"whole": 10895, "later": 11625, "leased": 11625, "leases": True}, 10895),
        ("Qualcomm 2026: commercial paper that only the filing's own line holds", (12620, 1993, None), set(), {"whole": 12620, "later": 12620, "due": 2492}, 15112),
        ("RTX 2025: no sign of leases on any day", (34288, 3412, 204), NAMED, {"leased": 34288}, 37904),
        ("a total that is only a part of the debt", (34503, 2000, 0), set(), {"whole": 4000}, 36503),
        ("AbbVie 2025: other borrowings beside the total", (64503, 6056, 2499), NAMED, {"whole": 64503}, 67002),
        ("IBM 2025: one amount on both current lines", (54836, 6424, 6424), NAMED, {"later": 54836}, 61260),
        ("Johnson & Johnson 2025: the short-term line holds the current portion", (39438, 2000, 8495), NAMED, {"whole": 41438, "later": 39438, "due": 8500}, 47938),
        ("PepsiCo 2025: no current line but the filing's own", (42321, None, None), set(), {"whole": 46351, "later": 42321, "due": 6861}, 49182),
        ("GE 2024: the current portion from the total", (17234, None, 0), NAMED, {"whole": 19273}, 19273),
        ("Meta 2025: nothing due", (58744, None, None), set(), {"whole": 58744, "later": 58744}, 58744),
        ("Chevron 2024: 12,656 due within a year against lines of 8,418", (20135, 4012, 4406), NAMED, {"due": 12656}, None),
        ("Caterpillar 2025: no word on the current portion", (30696, None, 5514), NAMED, {"later": 30696}, None),
        ("Comcast without its own line", (92979, None, None), set(), {}, None),
        ("a short-term line named on other days", (100, 5, None), NAMED, {}, None), ("never named", (100, 5, None), set(), {}, 105),
        ("short-term debt alone", (None, None, 517), NAMED, {}, None), ("no debt, said", (0, 0, 0), set(), {}, 0)):
    got = R.sec_debt(*(None if v is None else float(v) for v in lines), named, **{k: v if isinstance(v, bool) else float(v) for k, v in tags.items()})
    check(got == want, f"{who}: {want} ({got})")
y = {"long_term_debt": 26771.3, "total_debt": 29345.8, "capital_lease_obligations": 551.1, "total_common_equity": 39438.7, "total_equity_non_controlling_interests": 40124.0, "cash_and_cash_equivalents": 434.8, "preferred_securities_outside_stock_equity": 10.0}
b = R.balances("yfinance", y, {"current_debt"})
check(near(b["debt"], 28794.7) and near(b["invested"], 28794.7 + 40124.0 + 10 - 434.8) and near(R.balances("yfinance", {**y, "current_debt": 2023.4}, {"current_debt"})["debt"], 28794.7), "Yahoo: its total without leases when a line is missing, the same as the two lines")

# ---------------------------------------------------------------- splits: NVIDIA, 10-for-1 on 10 June 2024, its 2024 year restated and its 2023 year not
years = [("2026-01-25", 24514.0), ("2025-01-26", 24804.0), ("2024-01-28", 24940.0), ("2023-01-29", 2507.0), ("2022-01-30", 2535.0)]
check(list(R.share_factors(years, [("2021-07-20", 4.0), ("2024-06-10", 10.0)]).values()) == [1.0, 1.0, 1.0, 10.0, 10.0], "only the years still on the old shares are restated")
check(list(R.share_factors(years, None).values()) == [1.0, 1.0, 1.0, None, None], "splits did not answer: nothing across the jump")
check(list(R.share_factors([("2025-12-31", 436.0), ("2024-12-31", 218.0)], []).values()) == [1.0, 1.0], "twice the shares and no split: they were sold")
check(list(R.share_factors([("2025-12-31", 908.0), ("2020-12-31", 345.0)], [("2021-11-15", 1.032)]).values()) == [1.0, 1.0], "a spin-off in Yahoo's list is no split")
check(list(R.share_factors([("2025-12-31", None), ("2023-12-31", 10.0)], [("2024-06-10", 2.0)]).values()) == [1.0, None], "a split and no share count: unknown")
# Honeywell, 29 June 2026: one share for two and a business spun off, 0.9535 in Yahoo's list; diluted shares 638.4m to March, 318.6m to June, and the quarter to September 2025 stated again (319.4m)
hon = [("2025-06-30", 320.5), ("2025-09-30", 319.4), ("2025-12-31", 642.8), ("2026-03-31", 638.4), ("2026-06-30", 318.6), ("2026-09-30", 319.2)]
shares_only = R.share_splits([("2025-10-30", 1.061), ("2026-06-29", 0.9534883720930233)], hon)
check(shares_only == [("2026-06-29", 0.5)] and list(R.share_factors(hon[::-1], shares_only).values()) == [1.0, 1.0, 0.5, 0.5, 1.0, 1.0], f"the split alone, for the periods not stated again ({shares_only})")
# from 2027 on every count of before is stated again, 1:1 with those after. The shares outstanding, 633.7m on the 10-Q to March 2026 and 316.9m to June, stay as they were filed
again = [(e, n if n < 400 else n / 2) for e, n in hon]
check(R.share_splits([("2026-06-29", 0.9534883720930233)], sorted([*again, ("2026-03-31", 633.7), ("2026-06-30", 316.9)])) == [("2026-06-29", 0.5)], "the split is still seen, and found done in each count")
check(list(R.share_factors(again[::-1], [("2026-06-29", 0.5)]).values()) == [1.0] * 6, "so nothing is halved twice")
check(R.ratio(5.0, R.capital({"invested": -1400.0, "assets": 86220.0}, {"invested": 2063.0, "assets": 54398.0}), 100) == R.NM and R.capital({"invested": 40.0, "assets": 100.0}, {"invested": 20.0, "assets": 100.0}) == 30.0,
      "GE Vernova: 331.5 of invested capital beside 70,309 of assets, no return of 853%")
check(R.share_splits([("2026-06-01", 1.241)], [("2025-05-31", 243.0), ("2026-05-31", 239.0), ("2026-08-31", 240.0)]) == [] and R.share_splits([("2025-11-03", 2.39), ("2024-06-10", 10.0)], [("2025-09-30", 419.0), ("2025-12-31", 419.1)]) == [("2024-06-10", 10.0)],
      "FedEx without FedEx Freight, DuPont without Qnity: as many shares as before; a split stays")
# Stanley Black & Decker 2022: 1,062.5 with the security business sold, 6.76 a share on 156.6m; the source's line for the common shareholders is of what was kept, 164.3
f = R.flows("sec", {"total_revenue": 16947.4e6, "net_income": 1062.7e6, "net_income_continuing": 170.3e6, "net_income_discontinued": 892.4e6, "net_income_to_common": 164.3e6, "diluted_eps": 6.76, "weighted_ave_diluted_shares_os": 156.553e6}, {})
check((f["eps"], f["ni_common"]) == (6.76, f["ni"]), f"the EPS filed stays, and P/E is over the same profit ({f['eps']}, {f['ni_common']})")
check(R.share_splits(None, hon) is None and R.share_splits([("2026-06-29", 0.9534883720930233)], []) == [], "no list: not known; no count: a spin-off leaves the shares as they are")
check(list(R.share_factors([("2026-09-30", 753.0), ("2025-12-31", None), ("2025-09-30", 814.0), ("2024-12-31", 34.1)], [("2026-04-06", 25.0)]).values()) == [1.0, None, 1.0, 25.0], "Booking, 25-for-1: a period without a count is passed over")


# the SEC did not answer when asked for the filings: the source's own line of depreciation can be a part of it (AMD 2022: 439 of 4,174), so no EBITDA is worked out
got = {"provider": "sec", "standard": "US GAAP", "annual": {"income": [{"period_ending": "2022-12-31", "fiscal_period": "FY", "total_revenue": 23601e6, "total_operating_income": 1264e6}],
       "cash": [{"period_ending": "2022-12-31", "fiscal_period": "FY", "depreciation_and_amortization": 439e6}], "balance": []}, "interim": {"income": [], "cash": [], "balance": []}}
st = R.Statements(got)
alone = st.year("2022-12-31")["ebitda"]
st.unread = True
check((alone, st.year("2022-12-31")["ebitda"], st.year("2022-12-31")["ebit"]) == (1703e6, None, 1264e6), "blank until the filings answer; operating income stays")


# ---------------------------------------------------------------- through the engine
def srow(end, **kw):
    return {"period_ending": end, "reported_currency": "USD", "fiscal_period": "FY", **{k: v * M if k != "diluted_eps" else v for k, v in kw.items()}}


def inc(end, rev, ebit, pre, tax, ni, eps, sh, da, gross, cogs, **kw):
    return srow(end, total_revenue=rev, total_operating_income=ebit, total_pretax_income=pre, income_tax_expense=tax, net_income=ni, net_income_to_common=ni, diluted_eps=eps, weighted_ave_diluted_shares_os=sh,
                depreciation_and_amortization=da, total_gross_profit=gross, total_cost_of_revenue=cogs, **kw)


def cf(end, ocf, capex, da):
    return srow(end, net_cash_from_operating_activities=ocf, purchase_of_plant_property_and_equipment=-capex, depreciation_and_amortization=da)


def bs(end, cp, cpl, ltd, cash, eq, assets, ca, cl, inv):
    return srow(end, short_term_debt=cp, current_portion_of_long_term_debt=cpl, long_term_debt=ltd, cash_and_equivalents=cash, total_equity=eq, total_common_equity=eq, total_assets=assets, total_current_assets=ca,
                total_current_liabilities=cl, net_inventory=inv)


AAPL = {
    ("income", "annual"): [inc("2026-09-26", 478834, 158063, 159237, 27062, 132175, 8.98, 14720.3, 13423, 233602, 245232), inc("2025-09-27", 416161, 133050, 132729, 20719, 112010, 7.46, 15004.7, 11698, 195201, 220960)],
    ("cash", "annual"): [cf("2026-09-26", 145097, 9041, 13423), cf("2025-09-27", 111482, 12715, 11698)],
    ("balance", "annual"): [bs("2026-09-26", 1997, 9906, 68208, 36305, 112093, 404548, 173857, 169915, 14541), bs("2025-09-27", 7979, 12350, 78328, 35934, 73733, 359241, 147957, 165631, 5718)],
}
# a company with a June year: four quarters each way, so LTM to December = FY26 60 + 40 (Sep, Dec) - 28 (a year before)
QEND = ["2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
REV = [10, 12, 13, 14, 14, 15, 15, 16, 20]


def qrow(kind, i):
    end, rev = QEND[i], float(REV[i])
    row = {"income": lambda: inc(end, rev, rev / 5, rev / 5, rev / 20, rev * .15, rev * .015, 10, rev / 10, rev / 2, rev / 2), "cash": lambda: cf(end, rev / 4, rev / 10, rev / 10),
           "balance": lambda: bs(end, 0, 1, 9 + i, 5, 50 + 2 * i, 100 + 4 * i, 30, 20, 5)}[kind]()
    return {**row, "fiscal_period": f"Q{(i % 4) + 1}"}


def total(kind, last):
    return F._combine([(qrow(kind, i), 1) for i in range(last - 3, last + 1)], [qrow(kind, last)], F._fields([qrow(kind, last)])) | {"period_ending": QEND[last], "fiscal_period": "FY", "reported_currency": "USD"}


JUNE = {(k, "quarterly"): [qrow(k, i) for i in range(9)] for k in ("income", "cash", "balance")} | {(k, "annual"): [total(k, 7), total(k, 3)] for k in ("income", "cash")} | \
    {("balance", "annual"): [{**qrow("balance", i), "fiscal_period": "FY"} for i in (7, 3)]}


def run(sym, data, period="annual", source="auto", splits=(), whole=None, fails=(), industry="Consumer Electronics", view=None):
    """data: {(statement, provider's period): rows} for the SEC, {(statement, period, "yf"): rows} for Yahoo; a statement missing answers 404.
    whole: {day: value} of the SEC's long-term debt, or {tag: {day: value}}, or an exception; view: what to ask instead of the grid."""
    asked = []

    def answer(url):
        u = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(u.query))
        st = u.path.rsplit("/", 1)[-1]
        asked.append((st, q["provider"], q["period"]))
        if (st, q["provider"]) in fails:
            return "http5xx"
        rows = data.get((st, q["period"]) if q["provider"] == "sec" else (st, q["period"], "yf"))
        return {"results": rows, "extra": {}} if rows else "http404"
    by_tag = whole if whole and not isinstance(whole, Exception) and "Deposits" in whole else {"LongTermDebt": whole or {}}

    def sec_rows(_sym, tags, instant=False, **kw):
        if isinstance(whole, Exception):
            raise whole
        if kw.get("point_in_time"):
            return []               # the revenue of every filing: test_ratio_valuation
        check(kw.get("strict") is True, "a request that failed is not taken for an empty answer")
        return [{"end": d, "value": v, "span": "instant"} for d, v in by_tag.get(tags[0], {}).items()]
    C.reset_runtime_caches()
    for p in C.CACHE_DIR.glob("finset_*.json") if C.CACHE_DIR.exists() else []:
        p.unlink()
    with no_retry_delays(), serve({r"/equity/fundamental/": answer}), patch.object(C, "_today", lambda: TODAY), patch.object(valuation, "_splits", lambda s, ttl=0: list(splits)), \
            patch.object(valuation, "_sec_rows", sec_rows), patch.object(valuation, "_profile", lambda s: {"industry": industry}), \
            patch.object(F, "yahoo_currencies", lambda s: {"": data.get("ccy", "EUR")}), \
            patch.object(R.earnings, "estimates_raw", side_effect=C.CompositeError("none", kind="not_covered")):
        try:
            return view() if view else R.ratios(sym, period, source), asked
        except C.CompositeError as e:
            return e, asked


def cells(out, key):
    """The row's values; all blank when the row is left out. Without the first column where it repeats the fiscal year, for today's multiples."""
    return next((r["values"] for r in out["rows"] if r["key"] == key), [None] * len(out["columns"]))[len(out["columns"]) - len(periods(out)):]


def periods(out):
    """The keys of the columns, without a first one that repeats the fiscal year."""
    cols = out["columns"]
    return [c["key"] for c in (cols[1:] if out["period"] == "annual" and len(cols) > 1 and cols[0]["period_ending"] == cols[1]["period_ending"] else cols)]


out, asked = run("AAPL", AAPL)
check([c["key"] for c in out["columns"]] == ["LTM", "2026-09-26", "2025-09-27"] and periods(out) == ["2026-09-26", "2025-09-27"] and all(r["values"][0] == r["values"][1] for r in out["rows"]) and out["currency"] == "USD" and out["source_provider"] == "sec" and out["as_of"] == "2026-09-26", f"the fiscal year is the latest twelve months: the first column repeats it ({out['columns']})")
want = {"revenue_yoy": 15.0598, "ebit_yoy": 18.7997, "eps_yoy": 20.3753, "roic": 89.7543, "roe": 142.2567, "roa": 34.6111, "fcf_margin": 28.4140, "net_debt_ebitda": 0.2555, "debt_equity": 0.7147, "current_ratio": 1.0232,
        "quick_ratio": 0.9376, "asset_turnover": 1.2539, "inventory_turnover": 24.2096, "ebitda_margin": 35.8133, "eps": 8.98, "fcf_share": 9.2427, "capex_revenue": 1.8881}
for k, v in want.items():
    check(near(cells(out, k)[0], v, 2e-3), f"AAPL {k} {v} by hand ({cells(out, k)[0]})")
check(cells(out, "roic")[1] is None and cells(out, "roe")[1] is None and cells(out, "revenue_yoy")[1] is None and near(cells(out, "debt_equity")[1], 1.3380), "the oldest year has no year before: no growth and no average, its leverage stays")
check(cells(out, "interest_coverage") == [None, None] and cells(out, "book_share") == [None, None], "interest and shares outstanding not in the statements: blank")
check(not {"interest_coverage", "book_share"} & {r["key"] for r in out["rows"]} and any("Interest coverage: The statements do not give, or leave open: interest expense. Book value / share: " in n for n in out["notes"]) and "nii_yoy" not in {r["key"] for r in out["rows"]},
      f"rows without a figure are left out and named ({out['notes']})")
check(set(asked) == {(s, "sec", p) for s in F.STATEMENTS for p in ("annual", "quarterly")}, "one source asked")

# the last twelve months
out, _ = run("JUNE", JUNE)
check([c["key"] for c in out["columns"]] == ["LTM", "2026-06-30", "2025-06-30"] and out["columns"][0]["period_ending"] == "2026-09-30", f"{out['columns']}")
# LTM revenue 15 + 15 + 16 + 20 = 66 against 12 + 13 + 14 + 14 = 53; net income 9.9 over equity (66 + 58) / 2 = 62
check(near(cells(out, "revenue_yoy")[0], 24.5283) and near(cells(out, "revenue_yoy")[1], 60 / 49 * 100 - 100), f"LTM against the twelve months a year earlier ({cells(out, 'revenue_yoy')})")
check(near(cells(out, "roe")[0], 9.9 / 62 * 100) and near(cells(out, "roe")[1], 9.0 / 60 * 100), f"over the average of the latest quarter and the same one a year before ({cells(out, 'roe')})")
# debt 0 + 1 + 17 = 18, cash 5, EBITDA 66 x 0.3 = 19.8
check(near(cells(out, "net_debt_ebitda")[0], 13 / 19.8) and near(cells(out, "current_ratio")[0], 1.5), "latest quarter's balance over twelve months of EBITDA")
out, _ = run("JUNE", JUNE, "quarter")
check([c["key"] for c in out["columns"]] == ["LTM", *QEND[:0:-1]], f"eight quarters ({[c['key'] for c in out['columns']]})")
check(near(cells(out, "revenue_yoy")[1], 20 / 14 * 100 - 100) and near(cells(out, "eps")[1], 0.3) and near(cells(out, "eps")[0], 0.99) and near(cells(out, "gross_margin")[1], 50.0), "a quarter's growth and margin are its own")
check(near(cells(out, "roe")[2], 9.0 / 60 * 100) and cells(out, "asset_turnover")[-1] is None and near(cells(out, "roe")[5], 7.95 / 54 * 100) and cells(out, "roe")[6] is None and near(cells(out, "net_debt_ebitda")[6], 8 / 14.7), "returns over four quarters and a year-old balance, or blank")
hole = {**JUNE, ("income", "quarterly"): [r for r in JUNE["income", "quarterly"] if r["period_ending"] != "2025-12-31"]}
out, _ = run("JUNE", hole, "quarter")
check("2025-12-31" not in [c["key"] for c in out["columns"]] and near(cells(out, "roe")[2], 9.0 / 60 * 100) and cells(out, "roe")[3] is None, "a quarter missing: the twelve months over it are blank, the fiscal year stays")

# half-year reports are no quarters
half = {("income", "annual", "yf"): [{"period_ending": f"{y}-12-31", "operating_revenue": 50.0 + y - 2020, "net_income": 9.0} for y in (2025, 2024)],
        ("income", "quarter", "yf"): [{"period_ending": e, "operating_revenue": r, "net_income": 5.0} for e, r in (("2026-06-30", 30.0), ("2025-12-31", 28.0), ("2025-06-30", 27.0), ("2024-12-31", 26.0))],
        ("cash", "annual", "yf"): [{"period_ending": "2025-12-31", "operating_cash_flow": 10.0, "capital_expenditure": -4.0}], ("balance", "annual", "yf"): [{"period_ending": "2025-12-31", "total_assets": 80.0}], "ccy": "GBP"}
err, _ = run("ABC.L", half, "quarter")
check(isinstance(err, C.CompositeError) and err.kind == "not_covered" and "half year" in str(err), f"no quarters made out of half years ({err})")
out, asked = run("ABC.L", half)
check(periods(out)[0] == "LTM" and near(cells(out, "net_margin")[0], 9 / 58 * 100) and {a[1] for a in asked} == {"yfinance"} and out["currency"] == "GBP",
      f"55 + 30 - 27 = 58: twelve months from two halves, Yahoo only for London ({cells(out, 'net_margin')})")

# one source or the other, never both
whole_yf = {(s, "annual", "yf"): [{**r} for r in half[s, "annual", "yf"]] for s in F.STATEMENTS}
part = {("income", "annual"): AAPL["income", "annual"], ("balance", "annual"): AAPL["balance", "annual"], **whole_yf}
out, _ = run("PART", part)
check(out["source_provider"] == "yfinance" and out["columns"][0]["period_ending"] == "2025-12-31", "the SEC has no cash flow statement: all three from Yahoo")
err, _ = run("PART", part, source="sec")
check(isinstance(err, C.CompositeError) and "cash flow" in str(err), "asked for the SEC alone: refused, not filled")
old = {(s, "annual"): [{**r, "period_ending": f"{int(r['period_ending'][:4]) - 2}{r['period_ending'][4:]}"} for r in rows] for (s, _), rows in AAPL.items()}
check(run("OLD", {**old, **whole_yf})[0]["source_provider"] == "yfinance" and run("OLD", old)[0]["source_provider"] == "sec", "SEC statements that stop two years ago give way to newer ones, and stay when there are none")
out, _ = run("DOWN", {**AAPL, **whole_yf}, fails=(("cash", "sec"),))
check(out["source_provider"] == "yfinance", "the SEC failing on one statement: all three from Yahoo")
for words, kind in (("Could not find CIK for symbol: NONE", "not_covered"), ("SEC request failed with HTTP 404: https://data.sec.gov/", "not_covered"), ("The backend did not answer", "upstream")):
    def nothing(sym, statement, provider, period, limit, words=words):
        if provider == "sec":
            raise C.CompositeError(words, kind="upstream")
        return [], {}
    C.reset_runtime_caches()
    with patch.object(F, "_get", nothing):
        try:
            F.statement_set("NONE")
            got = None
        except C.CompositeError as e:
            got = e
    check(got is not None and C.kind_of(got) == kind and ("data.sec.gov" not in str(got)), f"{words}: {kind} ({got})")
mixed = {k: [r if i == 0 else {**r, "reported_currency": "EUR"} for i, r in enumerate(v)] for k, v in AAPL.items()}
out, _ = run("CCY", mixed)
check(len(periods(out)) == 1 and cells(out, "revenue_yoy") == [None], "a year in another currency is no part of the series")
short = {**AAPL, ("income", "annual"): [AAPL["income", "annual"][0], {**AAPL["income", "annual"][1], "period_beginning": "2025-07-01"}]}
out, _ = run("SHORT", short)
check(len(periods(out)) == 1 and cells(out, "revenue_yoy") == [None], "a change of year end: three months are not set against twelve")
nci = {**AAPL, ("balance", "annual"): [{**r, "noncontrolling_interests": 7e9} for r in AAPL["balance", "annual"]]}
check(cells(run("NCI", nci)[0], "roe")[0] is None, "minority interests in the balance sheet and none in the income statement: net income is not split by a guess")
meta = {**AAPL, ("balance", "annual"): [bs("2026-09-26", 0, 100, 900, 100, 1000, 3000, 9, 9, 1), {k: v for k, v in bs("2025-09-27", 0, 0, 800, 100, 1000, 3000, 9, 9, 1).items() if k != "current_portion_of_long_term_debt"}]}
check(cells(run("META", meta)[0], "debt_equity") == [1.0, None] and cells(run("META", meta, whole={"2025-09-27": 850 * M})[0], "debt_equity") == [1.0, 0.85], "the part due within a year from the filing's own total")
split = {**AAPL, ("income", "annual"): [AAPL["income", "annual"][0], {**AAPL["income", "annual"][1], "diluted_eps": 29.84, "weighted_ave_diluted_shares_os": 15004.7e6 / 4}]}
out, _ = run("SPLIT", split, splits=[("2026-02-02", 4.0)])
check(cells(out, "eps") == [8.98, 7.46] and near(cells(out, "eps_yoy")[0], 20.3753, 2e-3) and any("split" in n for n in out["notes"]), f"4-for-1: the older year on today's shares ({cells(out, 'eps')})")
for bad in ({"period": "monthly"}, {"source": "bloomberg"}, {"symbol": ""}):
    try:
        R.ratios(**{"symbol": "AAPL", **bad})
        check(False, f"refused {bad}")
    except C.CompositeError as e:
        check(e.kind == "input", f"{bad} refused")

# ---------------------------------------------------------------- kinds of company
check([RULES.kind_of(x) for x in ("Banks - Diversified", "Banks - Regional", "REIT - Retail", "REIT - Mortgage", "Real Estate Services", "Credit Services", "Capital Markets", "", None)] ==
      ["bank", "bank", "reit", "mortgage_reit", "general", "general", "general", "general", "general"], "kind from the industry")
check(all(h <= set(R.METRICS) and set(o) == {m[0] for m in R.METRICS.values()} for h, o, _ in RULES.RULES.values()), "every rule names ratios and sections there are")
blank = {k: [None, None] for k in R.METRICS}
shown, left = RULES.layout("general", R.METRICS, {**blank, "inventory_turnover": ["NM", None], "eps_yoy": ["NM", None], "net_margin": [0.0, None], "roic": [None, -3.0]})
check(shown == ["eps_yoy", "net_margin", "roic"] and "inventory_turnover" in left and "roe" in left and not {"nii_yoy", "loans_deposits"} & {*shown, *left}, f"zero, a loss and NM are figures; no inventory is no row ({shown})")

JPM = {("income", "annual"): [srow("2025-12-31", total_revenue=182447, net_income=57048, net_income_to_common=55681, total_pretax_income=72600, income_tax_expense=15552, net_interest_income=95443, total_noninterest_income=87004,
                                   total_noninterest_expense=95640, provision_for_credit_losses=14212, total_operating_income=1, total_interest_expense=99000),
                              srow("2024-12-31", total_revenue=177556, net_income=58471, total_pretax_income=75081, income_tax_expense=16610, net_interest_income=92583, total_noninterest_income=84973,
                                   total_noninterest_expense=91797, provision_for_credit_losses=10678, total_operating_income=1)],
       ("cash", "annual"): [cf("2025-12-31", -147782, 9, 7900), cf("2024-12-31", -42012, 9, 7900)],
       ("balance", "annual"): [srow("2025-12-31", total_assets=4424900, total_equity=362438, net_loans_and_leases=1467664, loans_and_leases=1408905, interest_bearing_deposits=1452729, noninterest_bearing_deposits=583342,
                                    long_term_debt=433000, cash_and_equivalents=343000),
                               srow("2024-12-31", total_assets=4002814, total_equity=344758, net_loans_and_leases=1323643, interest_bearing_deposits=1345914, noninterest_bearing_deposits=592500, long_term_debt=401000,
                                    cash_and_equivalents=469000)]}
BANK = "Banks - Diversified"
DEP = {"Deposits": {"2025-12-31": 2559320 * M, "2024-12-31": 2406032 * M}}
out, _ = run("JPM", JPM, whole=DEP, industry=BANK)
for k, v in {"nii_yoy": 3.0891, "efficiency": 52.4207, "equity_assets": 8.1909, "loans_deposits": 57.3459, "provision_loans": 1.0183, "roe": 57048 / ((362438 + 344758) / 2) * 100}.items():
    check(near(cells(out, k)[0], v, 2e-3), f"JPM {k} {v} by hand ({cells(out, k)[0]})")
check(not RULES.RULES["bank"][0] & {r["key"] for r in out["rows"]} and out["company_kind"] == "bank" and any(n.startswith("Bank:") for n in out["notes"]) and cells(out, "provision_loans")[1] is None,
      "a bank: nothing on EBITDA, free cash flow, working capital or ROIC")
out, _ = run("JPM", JPM, whole={"Deposits": {}}, industry=BANK)
check("loans_deposits" not in {r["key"] for r in out["rows"]} and near(cells(out, "provision_loans")[0], 1.0183), "no total of deposits in the filing: no ratio from its parts")
got, _ = run("JPM", JPM, whole=C.CompositeError("Unexpected Error", kind="upstream"), industry=BANK, view=lambda: C.dispatch("roic_dupont", {"symbol": "JPM"}))
check(got["status"] == "partial" and near(got["results"][0]["roe"], 16.1336, 2e-3) and got["results"][0]["roic"] is None, f"the deposits did not answer: said, the rest stays ({got['status']}, {got.get('notes')})")
negative = {**JPM, ("income", "annual"): [{**JPM["income", "annual"][0], "provision_for_credit_losses": -9256 * M}, JPM["income", "annual"][1]]}
check(near(cells(run("JPM", negative, whole=DEP, industry=BANK)[0], "provision_loans")[0], -0.6632), "a release of provisions is a negative figure")

out, _ = run("O", AAPL, industry="REIT - Retail")
sections = list(dict.fromkeys(r["section"] for r in out["rows"]))
check(sections[:2] == ["Financial health", "Cash flow and per share"] and not RULES.WORKING_CAPITAL & {r["key"] for r in out["rows"]} and any("AFFO" in n for n in out["notes"]) and near(cells(out, "net_debt_ebitda")[0], 0.2555),
      f"a REIT: leverage and cash flow first ({sections})")
out, _ = run("AGNC", AAPL, industry="REIT - Mortgage")
check("Financial health" in [r["section"] for r in out["rows"]] and not {"roic", "ebitda_margin", "net_debt_ebitda", "loans_deposits"} & {r["key"] for r in out["rows"]} and near(cells(out, "equity_assets")[0], 27.7082, 2e-3), "a mortgage REIT is financed like a bank")
loss = {**AAPL, ("income", "annual"): [{**AAPL["income", "annual"][0], "net_income": -9e9, "net_income_to_common": -9e9, "diluted_eps": -0.611, "total_operating_income": -4e9, "depreciation_and_amortization": 1e9},
                                       {**AAPL["income", "annual"][1], "net_income": -5e9, "net_income_to_common": -5e9, "diluted_eps": -0.333}],
        ("cash", "annual"): [{**AAPL["cash", "annual"][0], "depreciation_and_amortization": 1e9}, AAPL["cash", "annual"][1]]}
out, _ = run("LOSS", loss)
check(cells(out, "eps_yoy") == [R.NM, None] and cells(out, "net_debt_ebitda")[0] == R.NM and near(cells(out, "net_margin")[0], -1.8796) and near(cells(out, "roe")[0], -9.6865) and near(cells(out, "fcf_margin")[0], 28.414),
      "losses keep their negative margins and returns; growth from one and leverage over one are NM")

# ---------------------------------------------------------------- the DuPont card is the grid
for sym, data, industry, extra in (("AAPL", AAPL, "Consumer Electronics", {}), ("JUNE", JUNE, "Software", {}), ("JPM", JPM, BANK, {"whole": DEP}), ("LOSS", loss, "Software", {}), ("META", meta, "Internet", {})):
    grid, _ = run(sym, data, industry=industry, **extra)
    card, _ = run(sym, data, industry=industry, view=lambda s=sym: C.dispatch("roic_dupont", {"symbol": s}), **extra)
    at = {k: i for i, k in enumerate(periods(grid))}
    same = [(r["fiscal_year_end"], k) for r in card["results"] for k in ("net_margin", "asset_turnover", "roe", "roic")
            if not (industry == BANK and k == "roic") and r[k] != (None if (g := cells(grid, k)[at[r["fiscal_year_end"]]]) == R.NM else g)]
    check(card["status"] == "ok" and not same and len(card["results"]) == len([k for k in periods(grid) if k != "LTM"]), f"{sym}: DuPont card and ratio grid agree ({same}, {card['status']})")
    r = card["results"][0]
    check(abs(r["net_margin"] * r["asset_turnover"] * r["equity_multiplier"] - r["roe"]) < 0.05, f"{sym}: the three parts multiply to ROE")

# a tag request that failed for a reason of its own is raised to a caller that asks to know
with patch.object(C, "api", side_effect=C.CompositeError("Bad tag", kind="input")):
    try:
        valuation._sec_rows("STRICT", ["Deposits"], True, cache_key="strict", strict=True)
        check(False, "raised")
    except C.CompositeError as e:
        check(e.kind == "input", "strict: the failure is raised")
    check(valuation._sec_rows("STRICT", ["Deposits"], True, cache_key="lenient") == [], "without strict: empty, as before")

# ---------------------------------------------------------------- a split inside the year: only filed periods are restated, the rest is built from them
def per_share_set(shares, eps, base_shares, base_eps):
    """The June company with other share counts and EPS (income 0.015 a unit of revenue on 10 shares), its fiscal Q4 rows wrong as the source's are."""
    inc_q = [{**r, "weighted_ave_diluted_shares_os": None if n is None else n * M, "diluted_eps": e, "net_income_to_common": None} for r, n, e in zip(JUNE["income", "quarterly"], shares, eps)]
    for r, n, e in zip(inc_q, shares, eps):
        r["net_income"] = r["net_income_to_common"] = None if None in (n, e) else n * e * M
    for i in (3, 7):                            # a fourth quarter's amounts are the year less three quarters
        inc_q[i]["net_income"] = inc_q[i]["net_income_to_common"] = (base_shares[i == 3] * base_eps[i == 3] * M) - sum(r["net_income"] for r in inc_q[i - 3:i])
    inc_y = [{**r, "weighted_ave_diluted_shares_os": n * M, "diluted_eps": e, "net_income": n * e * M, "net_income_to_common": n * e * M} for r, n, e in zip(JUNE["income", "annual"], base_shares, base_eps)]
    return {**JUNE, ("income", "quarterly"): inc_q, ("income", "annual"): inc_y}


# 2-for-1 on 15 January 2026. Quarters to September 2024 ... September 2026; the filings restate from September 2025 on; fiscal 2026 restated, 2025 not.
SPLIT = per_share_set([10, 10, 10, 71, 20, 20, 20, None, 20], [.2, .2, .2, .03, .1, .15, .1, None, .2], [20, 10], [.5, .8])
out, _ = run("SPLT", SPLIT, "quarter", splits=[("2026-01-15", 2.0)])
# Q4 to June 2026 = (0.5 x 20 - 2 - 3 - 2) / 20 = 0.15; Q4 to June 2025 = (0.8 x 10 - 3 x 2) / 20 = 0.1; LTM = 0.15 + 0.1 + 0.15 + 0.2 = 0.6
check([None if v is None else round(v, 6) for v in cells(out, "eps")] == [.6, .2, .15, .1, .15, .1, .1, .1, .1], f"EPS on today's shares, fourth quarters from restated figures ({cells(out, 'eps')})")
check(near(cells(out, "eps_yoy")[1], 100.0) and near(cells(out, "eps_yoy")[2], 50.0) and near(cells(out, "eps_yoy")[0], 50.0), f"growth across the split ({cells(out, 'eps_yoy')})")
# free cash flow of the quarter to September 2025: 14 / 4 - 14 / 10 = 2.1 over 20 shares; twelve months 66 x 0.15 = 9.9 over 20
check(near(cells(out, "fcf_share")[5], 0.105) and near(cells(out, "fcf_share")[0], 0.495) and near(cells(out, "fcf_share")[6], 2.1 / 20), f"free cash flow a share on one basis ({cells(out, 'fcf_share')})")
# shares sold in the year: 10, 10, 20 and 20 of them, average 15; losses of 3 a quarter: -0.8 a share for the year; Q4 -3 / 20 = -0.15, not -0.8 + 0.3 + 0.3 + 0.15 = -0.05
ipo = per_share_set([10, 10, 10, 10, 10, 10, 20, None, 20], [.2, .2, .2, .2, -.3, -.3, -.15, None, -.15], [15, 10], [-.8, .8])
out, _ = run("IPO", ipo, "quarter")
check(near(cells(out, "eps")[2], -.15) and near(cells(out, "eps")[0], -.75), f"a fourth quarter after a share sale ({cells(out, 'eps')})")
half_way = per_share_set([10, 10, 10, 10, 10, 10, 20, None, 20], [.2, .2, .2, .2, .2, .3, .1, None, .2], [20, 10], [.5, .8])
out, _ = run("HALF", half_way, splits=[("2026-02-15", 2.0)])
check(near(cells(out, "eps")[0], .6) and near(cells(out, "fcf_share")[0], 0.495) and near(cells(out, "eps")[2], .4), f"a split inside the twelve months: every quarter on today's shares ({cells(out, 'eps')}, {cells(out, 'fcf_share')})")

transition = {**JUNE, ("income", "annual"): [{**JUNE["income", "annual"][0], "period_beginning": "2026-01-01"}, JUNE["income", "annual"][1]]}
out, _ = run("TRANS", transition)
check(periods(out) == ["2025-06-30"], f"a six-month year is no base for the last twelve months ({[c['key'] for c in out['columns']]})")

# which source, and what is said about it
yf_new = {(s, "annual", "yf"): [{**r, "period_ending": e} for r, e in zip(half[s, "annual", "yf"] * 2, ("2026-09-26", "2025-09-27"))] for s in F.STATEMENTS}


def asked_set(standard, words, yahoo_fails=False):
    def get(sym, statement, provider, period, limit):
        if provider == "yfinance":
            if yahoo_fails:
                raise C.CompositeError("Too many requests", kind="rate_limited")
            return [r | {"reported_currency": "DKK"} for r in yf_new[statement, "annual", "yf"]], {}
        if period != "annual":
            raise C.CompositeError(words, kind="upstream")
        return AAPL[statement, "annual"], {}
    C.reset_runtime_caches()
    for p in C.CACHE_DIR.glob("finset_*.json") if C.CACHE_DIR.exists() else []:
        p.unlink()
    with patch.object(F, "_get", get), patch.object(F, "_standard", lambda extra: (standard, None)), patch.object(C, "_today", lambda: TODAY), \
            patch.object(valuation, "_profile", lambda s: {}), patch.object(valuation, "_sec_rows", lambda *a, **k: []), patch.object(valuation, "_splits", lambda *a, **k: []):
        return C.dispatch("roic_dupont", {"symbol": "NVO"})


YEARLY = "No quarterly filing dates found for NVO. Only period='annual' may be available."
out = asked_set("IFRS", YEARLY)
check(out["currency"] == "DKK" and out["status"] == "fallback" and any("only the yearly statements" in n for n in out["notes"]), f"a foreign filer with yearly statements only: Yahoo's set, said ({out['status']}, {out.get('notes')})")
out = asked_set("IFRS", YEARLY, yahoo_fails=True)
check(out["currency"] == "USD" and out["status"] == "partial" and out["results"][0]["roic"] is None and out["results"][0]["roe"] is not None, f"Yahoo fails: the SEC's set stays, its debt unknown, and the answer is not kept as whole ({out['status']}, {out.get('notes')})")
out = asked_set("US GAAP", "Unexpected Error")
check(out["currency"] == "USD" and out["status"] == "partial" and any("quarterly income statement" in n for n in out["notes"]), "a quarterly statement that failed is said")
C.reset_runtime_caches()

check(R.holds_leases({"a": {"current_portion_of_long_term_debt": 2130.0}}, {"leased": {"a": 14326.0}, "whole": {"a": 14398.0}}) and
      not R.holds_leases({"a": {"current_portion_of_long_term_debt": 1520.0}}, {"leased": {"a": 30294.0}, "whole": {"a": 31814.0, "b": 5.0}}), "Target's lines hold leases, Union Pacific's do not")

# Yahoo's words for a company that never split
C.reset_runtime_caches()
with patch.object(C, "api", side_effect=C.CompositeError("No split data found for CRWV")):
    check(valuation._splits("NEVERSPLIT") == [], "no split data is an answer: no splits")

# ---------------------------------------------------------------- Fail-closed debt engine: cross-source block, cascades across all cards, mortgage REIT & bank
def _stub_filed(debt_map):
    """Minimal Filed stub exposing debt(end) -> (val, leased, why) with cik set for cross-check testing."""
    class StubFiled:
        cik = 999
        stock = True
        reports = {}
        own = {e: type("R", (), {"filed": "2026-11-03", "yearly": True, "stock": lambda *a: None})() for e in debt_map}
        def basis(self): return "operating_income"
        def _ahead(self, *_a): return None
        def begin(self, *_a): return None
        def debt(self, end): return debt_map.get(end, (None, False, "the balance sheet of the filing could not be read"))
        def leases(self, end): return None
        def cash(self, end): return None
        def goods(self, end): return None
        def loans(self, end): return None
        def shares(self, end): return (None, None)
        def all_revenue(self, end, quarter, rev): return rev
        def period(self, *_a): return None
        def year(self, *_a): return None
        def sale(self, *_a): return (False, False)
        def interest_line(self): return (None, (), False)
        def part_cost(self): return None
        def eps_kept(self, *_a): return None
        def apart(self, *_a): return 0.0
        def held(self, *_a): return False
        def held_out(self, *_a): return False
        def as_known(self, *_a): return None
        def series(self, since): return {"debt": [(e, v[0], dt.date(2026, 11, 3)) for e, v in sorted(debt_map.items()) if e >= since]}
    return StubFiled()


# 1. Cross-source block rules (block only; never supply or clear)
st_x = R.Statements({"provider": "sec", "standard": "US GAAP", "annual": {"income": AAPL["income", "annual"], "cash": AAPL["cash", "annual"], "balance": AAPL["balance", "annual"]}, "interim": {"income": [], "cash": [], "balance": []}})
# Yahoo reports materially higher ex-lease debt (120B vs 80.1B filing) -> blocked to None with reason
st_x.use_filings(_stub_filed({"2026-09-26": (80111 * M, False, None)}), kind="general", cross_debt={"2026-09-30": (120000 * M, 125000 * M)})
bx = st_x.balance("2026-09-26")
check(bx["debt"] is None and bx["invested"] is None and bx["net_debt"] is None and "Yahoo Finance" in (bx.get("no_debt") or "") and "higher" in bx["no_debt"],
      f"cross-source higher debt blocks filing figure ({bx.get('no_debt')})")
# Yahoo reports materially lower total debt incl. leases (50B vs 80.1B filing) on general corporate -> blocked
st_x.use_filings(_stub_filed({"2026-09-26": (80111 * M, False, None)}), kind="general", cross_debt={"2026-09-26": (48000 * M, 50000 * M)})
bx = st_x.balance("2026-09-26")
check(bx["debt"] is None and "lower" in (bx.get("no_debt") or ""), f"cross-source lower debt blocks general corporate ({bx.get('no_debt')})")
# Mortgage REIT (STWD): Yahoo drops repo/securitized debt (13.2B vs 22.1B SEC) -> NOT blocked; undercount IS still blocked
st_x.use_filings(_stub_filed({"2026-09-26": (22094.24 * M, False, None)}), kind="mortgage_reit", cross_debt={"2026-09-26": (13204 * M, 13204 * M)})
check(near(st_x.balance("2026-09-26")["debt"], 22094.24 * M), "mortgage REIT: lower Yahoo total debt is not blocked")
st_x.use_filings(_stub_filed({"2026-09-26": (10000 * M, False, None)}), kind="mortgage_reit", cross_debt={"2026-09-26": (22094 * M, 22094 * M)})
check(st_x.balance("2026-09-26")["debt"] is None and "higher" in (st_x.balance("2026-09-26").get("no_debt") or ""), "mortgage REIT: higher Yahoo ex-lease debt still blocks undercount")
# Never supply or clear: filing returned None -> Yahoo CANNOT supply debt
st_x.use_filings(_stub_filed({"2026-09-26": (None, False, "the debt lines on the balance sheet could not be told with certainty")}), kind="general", cross_debt={"2026-09-26": (80111 * M, 80111 * M)})
bx = st_x.balance("2026-09-26")
check(bx["debt"] is None and "could not be told" in (bx.get("no_debt") or ""), "second source never supplies or clears a blank filing debt")
# Period gap > 10 days -> ignored
st_x.use_filings(_stub_filed({"2026-09-26": (80111 * M, False, None)}), kind="general", cross_debt={"2026-10-20": (120000 * M, 125000 * M)})
check(near(st_x.balance("2026-09-26")["debt"], 80111 * M), "period gap > 10d does not falsely block")
# _cross_debt currency filter: ignores non-matching currency rows
C.reset_runtime_caches()
for p in C.CACHE_DIR.glob("ydebt1_*.json") if C.CACHE_DIR.exists() else []:
    p.unlink()
with patch.object(F, "_get", lambda sym, s, prov, per, lim: ([{"period_ending": "2026-09-26", "reported_currency": "EUR", "total_debt": 200e9, "capital_lease_obligations": 0.0}], {})):
    check(R._cross_debt("EURONLY", "USD") == {}, "_cross_debt ignores balance sheets in another currency")

# 2. Fail-closed cascade across /x/ratios, forward EV/Sales, /x/roic_dupont, and valuation._with_filings
fail_why = "the debt lines on the balance sheet could not be told with certainty"
fail_filed = _stub_filed({"2026-09-26": (None, False, fail_why), "2025-09-27": (None, False, fail_why)})
with patch.object(filed_lines, "load", lambda sym: fail_filed), patch.object(R, "_cross_debt", lambda sym, ccy: {}), \
        patch.object(C, "history", lambda syms, start: {syms[0]: [("2026-12-22", 250.0), ("2026-09-25", 240.0), ("2025-09-26", 200.0)]}), \
        patch.object(valuation, "sec_figures", lambda sym, items=None: {"shares": [("2026-09-26", 15000 * M, dt.date(2026, 11, 3))], "revenue": [], "_annual": {}}):
    grid, _ = run("FAILDEBT", AAPL)
    for k in ("debt_equity", "net_debt_ebitda", "roic", "ev_ebitda", "ev_sales"):
        row = next((r for r in grid["rows"] if r["key"] == k), None)
        check(row is None or all(v is None for v in row["values"]), f"cascade to blank: {k} must have no figure when debt is open ({row})")
    # verify non-debt metrics remain intact
    check(cells(grid, "roe")[0] is not None and cells(grid, "gross_margin")[0] is not None and cells(grid, "current_ratio")[0] is not None,
          "non-debt ratios stay populated when debt fails closed")
    # check exact why reason propagated to blank ratios and valuation multiples
    (_, st_fail, cols_fail, _), _ = run("FAILDEBT", AAPL, view=lambda: R.engine("FAILDEBT", "annual", "sec", "general"))
    for k in ("debt_equity", "net_debt_ebitda", "roic"):
        w = R.why_blank(k, cols_fail[0])
        check("Debt left open" in w and fail_why in w, f"plain-English debt reason on {k}: {w}")
    # valuation multiples (EV/EBITDA, EV/Sales) cascade to blank with exact debt reason while P/E stays intact
    from composite.equity import ratio_valuation as RV
    with patch.object(C, "_today", lambda: TODAY), patch.object(valuation, "_splits", lambda s, ttl=0: []), \
            patch.object(valuation, "sec_figures", lambda sym, items=None: {"shares": [("2026-09-26", 15000 * M, dt.date(2026, 11, 3))], "revenue": [], "_annual": {}}):
        rdr = RV.Reader("FAILDEBT", st_fail, "USD", [], {"currency": "USD"}, RV.Restated("FAILDEBT", st_fail, [], []), dt.date(2025, 1, 1), 250.0)
        last = (TODAY.isoformat(), 250.0)
        x_fail = rdr.on(TODAY, last)
        vals_fail = {m: rdr.multiple(m, x_fail) for m in ("ev_ebitda", "ev_sales", "pe")}
        why_fail = rdr.why_blank(TODAY, last, x_fail)
        check(vals_fail["ev_ebitda"] is None and vals_fail["ev_sales"] is None and vals_fail["pe"] is not None
              and "Debt left open" in (why_fail.get("ev_ebitda") or "") and fail_why in why_fail["ev_ebitda"]
              and "Debt left open" in (why_fail.get("ev_sales") or "") and fail_why in why_fail["ev_sales"],
              f"EV multiples cascade to blank with debt reason while P/E stays ({vals_fail}, {why_fail})")
    # DuPont card cascades invested_capital and roic to None with note
    dup, _ = run("FAILDEBT", AAPL, view=lambda: C.dispatch("roic_dupont", {"symbol": "FAILDEBT"}))
    check(all(r["roic"] is None and r["invested_capital"] is None for r in dup["results"]) and dup["results"][0]["roe"] is not None
          and "debt left open" in dup["note"].lower(), f"DuPont cascades debt failure to blank with note ({dup['note']})")
    # valuation._with_filings replaces debt even when all values are None (never falls back to single-tag INSTANT debt)
    raw_figs = {"debt": [("2026-09-26", 1234 * M, dt.date(2026, 11, 3))], "cash": [("2026-09-26", 36305 * M, dt.date(2026, 11, 3))]}
    patched = valuation._with_filings("FAILDEBT", raw_figs, ["debt", "cash"], dt.date(2025, 1, 1))
    check(patched["debt"] and all(v is None for _, v, _ in patched["debt"]), f"_with_filings replaces single-tag debt with None ({patched['debt']})")

# valuation._with_filings also fails closed when filed_lines.load raises CompositeError
with patch.object(filed_lines, "load", side_effect=C.CompositeError("SEC unavailable", kind="upstream")):
    raw_figs = {"debt": [("2026-09-26", 1234 * M, dt.date(2026, 11, 3))]}
    patched = valuation._with_filings("FAILDEBT", raw_figs, ["debt"], dt.date(2025, 1, 1))
    check(patched["debt"] == [("0001-01-01", None, dt.date.min)], f"_with_filings fails closed on SEC error ({patched['debt']})")

# 3. Mortgage REIT (STWD) computes debt_equity from filed.debt() while hiding EV/ROIC/ND-EBITDA; Bank (JPM) omits all debt ratios
stwd_bs = {("income", "annual"): [srow("2025-12-31", total_revenue=2000, net_income=400, total_operating_income=600, total_pretax_income=450, income_tax_expense=50),
                                  srow("2024-12-31", total_revenue=1900, net_income=380, total_operating_income=550, total_pretax_income=420, income_tax_expense=40)],
           ("cash", "annual"): [cf("2025-12-31", 500, 10, 20), cf("2024-12-31", 450, 10, 20)],
           ("balance", "annual"): [srow("2025-12-31", total_assets=62489.37, total_equity=6795.52, total_liabilities=55693.85, cash_and_equivalents=500),
                                   srow("2024-12-31", total_assets=61800.14, total_equity=6437.11, total_liabilities=55363.03, cash_and_equivalents=400)]}
stwd_filed = _stub_filed({"2025-12-31": (22094.24 * M, False, None), "2024-12-31": (17342.67 * M, False, None)})
with patch.object(filed_lines, "load", lambda sym: stwd_filed), patch.object(R, "_cross_debt", lambda sym, ccy: {"2025-12-31": (13204 * M, 13204 * M)}):
    out_stwd, _ = run("STWD", stwd_bs, industry="REIT - Mortgage")
    check(near(cells(out_stwd, "debt_equity")[0], 22094.24 / 6795.52, 1e-3) and near(cells(out_stwd, "debt_equity")[1], 17342.67 / 6437.11, 1e-3)
          and not {"roic", "ev_ebitda", "ev_sales", "net_debt_ebitda"} & {r["key"] for r in out_stwd["rows"]},
          f"STWD mortgage REIT: debt_equity from filed.debt() ({cells(out_stwd, 'debt_equity')}), EV/ROIC/ND-EBITDA hidden")
with patch.object(filed_lines, "load", lambda sym: _stub_filed({"2025-12-31": (500000 * M, False, None)})), patch.object(R, "_cross_debt", lambda sym, ccy: {}):
    out_jpm, _ = run("JPM", JPM, whole=DEP, industry=BANK)
    check(not {"debt_equity", "net_debt_ebitda", "roic", "ev_ebitda", "ev_sales"} & {r["key"] for r in out_jpm["rows"]},
          "JPM bank: debt_equity and all corporate debt/EV/ROIC metrics omitted")
# 4. SEC EDGAR filed_lines outage (st.unread=True) fails closed on debt rather than falling back to unverified tags
with patch.object(filed_lines, "load", side_effect=C.CompositeError("SEC 504", kind="upstream")):
    out_unread, _ = run("UNREAD", AAPL)
    for k in ("debt_equity", "net_debt_ebitda", "roic"):
        row = next((r for r in out_unread["rows"] if r["key"] == k), None)
        check(row is None or all(v is None for v in row["values"]), f"SEC outage fails closed on {k} ({row})")
# 5. Review R1 Minor #3: when st.with_leases is True, a period with leased=False and no disclosed finance leases fails closed (never mixes bases)
mix_filed = _stub_filed({"2026-09-26": (80000 * M, True, None), "2025-09-27": (90000 * M, False, None)})
st_mix = R.Statements({"provider": "sec", "standard": "US GAAP", "annual": {"income": AAPL["income", "annual"], "cash": AAPL["cash", "annual"], "balance": AAPL["balance", "annual"]}, "interim": {"income": [], "cash": [], "balance": []}})
st_mix.use_filings(mix_filed, kind="general", cross_debt={})
b_new, b_old = st_mix.balance("2026-09-26"), st_mix.balance("2025-09-27")
check(st_mix.with_leases and b_new["debt"] == 80000 * M and b_new["leased"] is True
      and b_old["debt"] is None and b_old["invested"] is None and b_old["net_debt"] is None
      and "finance leases" in (b_old.get("no_debt") or ""),
      f"with_leases unreconciled period fails closed instead of mixing bases ({b_old.get('debt')}, {b_old.get('no_debt')})")
mix_filed.leases = lambda end: 2000 * M if end == "2025-09-27" else None
b_old_ok = st_mix.balance("2025-09-27")
check(b_old_ok["debt"] == 92000 * M and b_old_ok["leased"] is True, "with_leases period with disclosed finance leases adds them cleanly")
done("test_ratios")
