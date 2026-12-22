"""Stage 3 item 4: bond arithmetic (terminal/bond_math.py), TRACE enrichment, pricer and debt maturity wall, by hand."""

import datetime as dt

from _common import check, done

import bond_math as bm
import bonds
import xwidgets
import composite as c

D = dt.date
check(bm.d360(D(2026, 1, 31), D(2026, 3, 1)) == 31 and bm.d360(D(2026, 6, 15), D(2026, 8, 15)) == 60, "30/360 day counts")
check(abs(bm.price(0.05, 5.0, D(2026, 8, 15), D(2031, 6, 15))[1] - 2.5 * 60 / 180) < 1e-12, "accrued 2 months into a 5% coupon = 0.8333")
y = bm.ytm(100.0, 5.0, D(2026, 6, 15), D(2031, 6, 15))
check(abs(y - 0.05) < 1e-9, "a 5% bond at par on a coupon date yields 5%")
# 2-year 5% par bond: Macaulay 1.92801 years, modified 1.88099, convexity 4.53114 (closed forms, semiannual), DV01 0.0188099
k = bm.risk(0.05, 5.0, D(2026, 6, 15), D(2028, 6, 15))
check(abs(k["mod_duration"] - 1.88099) < 1e-4 and abs(k["convexity"] - 4.53114) < 1e-2 and abs(k["dv01"] - 0.0188099) < 1e-6, "duration, convexity, DV01: " + str(k))
check(bm.isin_us("037833100") == "US0378331005", "ISIN from CUSIP (Apple common: US0378331005)")
check(bm.benchmark_tenor(6.1) == 7 and bm.benchmark_tenor(1.2) == 2 and bm.benchmark_tenor(28) == 30, "nearest on-the-run tenor")

# enrichment: G-spread = our yield - par curve at the remaining maturity (2Y 4.0%, 10Y 4.5% -> 5Y 4.1875%)
rows = [{"coupon": 5.0, "price": 100.0, "maturity": "2031-06-15", "last_trade": "2026-06-15", "coupon_type": "Fixed Plain Vanilla", "callable": "yes, from 2031-03-15"},
        {"coupon": 5.0, "price": 99.0, "maturity": "2031-06-15", "last_trade": "2026-06-15", "coupon_type": "Floating", "callable": "no"}]
bonds.enrich(rows, {"2026-06-12": [(2.0, 4.0), (10.0, 4.5)]})
check(rows[0]["ytm"] == 5.0 and rows[0]["g_spread"] == 81.3 and rows[0]["benchmark"] == "5Y" and rows[0]["risk_basis"] == "to maturity; call ignored",
      "G-spread 5.000 - 4.1875 = 81.3 bp (curve from the last day before the trade); callable flagged: " + str(rows[0]))
check(rows[1]["ytm"] is None and rows[1]["risk_basis"] == "not fixed rate: not computed", "floating coupon: no yield math")
check(rows[0]["benchmark_date"] == "2026-06-12" and rows[1]["benchmark_date"] is None, "actual benchmark date only for priced spreads")
r2 = [dict(rows[0], last_trade="2026-07-15")]
bonds.enrich(r2, {"2026-06-12": [(2.0, 4.0)]})
check(r2[0]["benchmark_date"] is None, "no stale benchmark date on reused row")
check(r2[0]["g_spread"] is None and r2[0]["ytm"] is not None, "no par curve within 7 days of the trade: no G-spread")

# 5.25% at par minus the 4.10% Treasury rate = 115 bp, even on a callable.
widgets = xwidgets.widgets()
cols = {col["field"]: col for col in widgets["x_bond_lookup"]["data"]["table"]["columnsDefs"]}
check("Nominal YTM Spread (ignores call optionality)" in cols["g_spread"]["headerName"], "nominal spread label is visible")
check(any(p["paramName"] == "settlement" for p in widgets["x_bond_pricer"]["params"]), "settlement is overridable")
callable_row = dict(rows[0], coupon=5.25)
bonds.enrich([callable_row], {"2026-06-12": [(2, 4.1), (10, 4.1)]})
check(callable_row["g_spread"] == 115 and "2026-06-12" in callable_row["g_basis"] and "2026-06-15" in callable_row["g_basis"],
      "nominal spread flags a prior benchmark, names both dates and ignores call optionality")

# pricer: from a typed yield, the price is recomputed; scenarios move the price the right way
saved = bonds._prices
try:
    bonds._prices = lambda **kw: [{"issuer_name": "TEST CO", "coupon_rate": 5.0, "maturity_date": "2031-06-15", "coupon_type": "Fixed Plain Vanilla",
                                   "price": 100.0, "last_trade_date": "2026-06-10", "is_callable": False}]
    for trade, settle in (("2026-06-12", "2026-06-15"), ("2026-06-18", "2026-06-22"), ("2026-07-02", "2026-07-06"),
                          ("2026-04-02", "2026-04-06"), ("2026-11-10", "2026-11-12"), ("2026-12-31", "2027-01-04")):
        out = bonds.pricer(cusip="123456AB1", today=D.fromisoformat(trade))
        check("Settlement " + settle in out["content"] and "T+1" in out["content"], f"{trade}: T+1 is {settle}")
        check(out["as_of"] == "2026-06-10", "price date remains the TRACE observation, never future settlement")
    md = bonds.pricer(cusip="123456AB1", today=D(2026, 6, 12))["content"]
    check("| Clean price | 100.000 |" in md and "| Yield to maturity | 5.000% |" in md and "| Accrued interest | 0.0000 |" in md, "pricer from the last sale")
    accrued = bonds.pricer(cusip="123456AB1", today=D(2026, 6, 15))["content"]
    check("Settlement 2026-06-16" in accrued and "| Accrued interest | 0.0139 |" in accrued,
          "one accrual day at 5% on 100 par: 2.50 / 180 = 0.0139")
    up = [line for line in md.splitlines() if line.startswith("| +100 bp")][0]
    check("-" in up.split("|")[4] and "6.000%" in up, "+100 bp: price down: " + up)
    md2 = bonds.pricer(cusip="123456AB1", ytm="5", today=D(2026, 6, 15), settlement="2026-06-15")["content"]
    check("Settlement 2026-06-15" in md2 and "override" in md2, "explicit settlement overrides T+1")
    # +/-200 bp on a 1-year bond at a coupon date: two cash flows, by hand
    def shocks(coupon, ytm):
        bonds._prices = lambda **kw: [{"issuer_name": "TEST CO", "coupon_rate": coupon, "maturity_date": "2027-06-15", "coupon_type": "Fixed Plain Vanilla",
                                       "price": 100.0, "last_trade_date": "2026-06-10", "is_callable": False}]
        text = bonds.pricer(cusip="123456AB1", ytm=ytm, settlement="2026-06-15")["content"]
        cells = [[x.strip() for x in line.strip("|").split("|")] for line in text.splitlines() if " bp |" in line]
        return {row[0]: row[1:] for row in cells}, text
    got, text = shocks(6.5, "6.5")
    # 3.25 / 1.0225 + 103.25 / 1.0225**2 = 101.934; 3.25 / 1.0425 + 103.25 / 1.0425**2 = 98.121
    check(list(got) == ["-200 bp", "-100 bp", "-50 bp", "+50 bp", "+100 bp", "+200 bp"], "six moves, from the largest fall to the largest rise")
    check(got["-200 bp"] == ["4.500%", "101.934", "+1.934"] and got["+200 bp"] == ["8.500%", "98.121", "-1.879"], f"6.5% coupon at par: {got}")
    check("below 0%" not in text, "no floor note when every yield stays positive")
    got, text = shocks(0.5, "1.5")
    # 0.25 / 1.0075 + 100.25 / 1.0075**2 = 99.011; at 3.5%: 0.25 / 1.0175 + 100.25 / 1.0175**2 = 97.077; at 0.5%: 100
    check(got["-200 bp"] == ["below 0%", "–", "–"] and got["-100 bp"] == ["0.500%", "100.000", "+0.989"]
          and got["+200 bp"] == ["3.500%", "97.077", "-1.934"], f"0.5% coupon at 1.5%: {got}")
    check("-200 bp would take the yield below 0%: no price shown." in text, "the blank row is explained")
    got, _ = shocks(0.5, "2")
    check(got["-200 bp"][:2] == ["0.000%", "100.500"], f"2% less 200 bp is 0%: the cash flows undiscounted ({got['-200 bp']})")
    got, text = shocks(0.5, "-0.4")
    check([got[k][0] for k in got] == ["below 0%"] * 3 + ["0.100%", "0.600%", "1.600%"] and "already below 0%" in text, "a negative yield still prices the moves up")
    # solved from a price: a 2% bond at par is a hair off 2%, and at 97.074 a 0.5% two-year bond yields 1.99995%, shown as 2.000%
    def from_price(coupon, price):
        bonds._prices = lambda **kw: [{"issuer_name": "TEST CO", "coupon_rate": coupon, "maturity_date": "2028-06-15", "coupon_type": "Fixed Plain Vanilla",
                                       "price": 100.0, "last_trade_date": "2026-06-10", "is_callable": False}]
        text = bonds.pricer(cusip="123456AB1", price=price, settlement="2026-06-15")["content"]
        return next([x.strip() for x in line.strip("|").split("|")][1:] for line in text.splitlines() if line.startswith("| -200 bp"))
    check(from_price(2.0, "100") == ["0.000%", "104.000", "+4.000"], f"four coupons of 1 and par, undiscounted: {from_price(2.0, '100')}")
    check(from_price(0.5, "97.074")[0] == "0.000%", f"the cut is at the precision shown: {from_price(0.5, '97.074')}")
    check(shocks(0.5, "2%")[0] == shocks(0.5, "2")[0], "a typed % sign is read")
    check([bonds._num_in(x, "price", -9, 9999) for x in ("1234.5", "+4.", ".5", "-1.25 %", " ", None)] == [1234.5, 4, 0.5, -1.25, None, None], "plain decimals, blank is blank")
    check("typed (0.000%)" in shocks(0.5, "-0.0001")[1], "no negative zero")
    # 0.5% over two years at 101 = 4 x 0.25 + 100: exactly 0%, solved from the price
    bonds._prices = lambda **kw: [{"issuer_name": "TEST CO", "coupon_rate": 0.5, "maturity_date": "2028-06-15", "coupon_type": "Fixed Plain Vanilla",
                                   "price": 101.0, "last_trade_date": "2026-06-10", "is_callable": False}]
    zero = bonds.pricer(cusip="123456AB1", settlement="2026-06-15")["content"]
    check("| Yield to maturity | 0.000% |" in zero and "already below" not in zero and "would take the yield below 0%" in zero, "a 0% yield is not a negative one")
    for kind, typed in (("ytm", "nan"), ("ytm", "inf"), ("ytm", "-202"), ("ytm", "1e200"), ("ytm", "two"), ("price", "-5"), ("price", "par"),
                        ("ytm", "1,5"), ("price", "99,5"), ("price", "98,50"), ("price", "0"), ("price", "10000"),
                        ("price", "5,125"), ("price", "0,500"), ("ytm", "1_5")):
        try:
            bonds.pricer(cusip="123456AB1", settlement="2026-06-15", **{kind: typed})
            check(False, f"reject {kind} {typed}")
        except c.CompositeError as exc:
            check(exc.kind == "input", f"{kind} {typed}: an input error, not a figure for another yield")
    bonds._prices = lambda **kw: [{"issuer_name": "TEST CO", "coupon_rate": 5.0, "maturity_date": "2031-06-15", "coupon_type": "Fixed Plain Vanilla",
                                   "price": 100.0, "last_trade_date": "2026-06-10", "is_callable": False}]
    for invalid in ("2026-02-29", "2026-06-19", "2026-06-20", "2031-06-16", "yesterday"):
        try:
            bonds.pricer(cusip="123456AB1", settlement=invalid)
            check(False, f"reject invalid settlement {invalid}")
        except c.CompositeError as exc:
            check("settlement" in str(exc).lower(), f"settlement error names the field: {invalid}")
    check("| Clean price | 100.000 |" in md2, "typed yield 5% -> price 100")
    bonds._prices = lambda **kw: [{"cusip": "345370CR9"}]
    try:
        bonds.pricer(cusip="123456AB1")
        check(False, "mismatched instrument must not be priced")
    except c.CompositeError as exc:
        check(exc.kind == "upstream", "provider CUSIP mismatch is an upstream error")
finally:
    bonds._prices = saved

# maturity wall: latest 10-K period of the first-year tag; a tag missing that year -> blank bar
facts = {bonds.WALL[0][0]: [{"form": "10-K", "value": 10e9, "period_ending": "2025-12-31", "reported_date": "2026-02-09", "cik": 732717},
                            {"form": "10-K", "value": 8e9, "period_ending": "2024-12-31", "reported_date": "2025-02-10"}],
         bonds.WALL[5][0]: [{"form": "10-K", "value": 100e9, "period_ending": "2025-12-31", "reported_date": "2026-02-09"}]}
end, filed, cik, pts = bonds.wall_points(facts)
check(end == "2025-12-31" and filed == "2026-02-09" and cik == 732717 and pts[0] == ("Year 1", 10e9) and pts[1] == ("Year 2", None) and pts[5][1] == 100e9,
      "maturity wall from the latest 10-K")
# a schedule older than the latest 10-K is not a maturity wall (TTWO: last tagged in the 10-K filed 2018-05-18, latest 10-K filed
# 2026-05-22); the same annual report or one a few weeks later (a late tag) is not stale
check(bonds.wall_is_stale("2018-05-18", "2026-05-22") and not bonds.wall_is_stale("2026-11-03", "2026-11-03")
      and not bonds.wall_is_stale("2026-02-10", "2026-03-20") and bonds.wall_is_stale("2025-02-11", "2026-02-10")
      and not bonds.wall_is_stale("bad", "2026-03-31"), "stale schedule: a later annual report (over 300 days), not the same one")
check(bonds.latest_10k_filed({bonds.LATEST_10K_TAG: [{"form": "10-K", "value": 1, "period_ending": "2025-03-31", "reported_date": "2026-05-22"},
                                                     {"form": "10-Q", "value": 1, "period_ending": "2026-09-30", "reported_date": "2026-11-05"},
                                                     {"form": "10-K/A", "value": 1, "period_ending": "2025-03-31", "reported_date": "2026-08-01"},
                                                     {"form": "10-K", "value": 1, "period_ending": "2024-03-31", "reported_date": "2025-05-20"}]}) == "2026-05-22"
      and bonds.latest_10k_filed({}) is None, "latest original 10-K filing date (10-Qs and amendments ignored)")
check(all(k in c.ROUTES for k in ("bond_pricer", "debt_maturity_wall")) and c.static_sources("bond_lookup")[-1]["name"] == "FRED", "routes and sources")

check(bm.isin_us("12345*AB1") is None and bm.isin_us("1234@#AB1") is None, "private-placement CUSIP characters give no ISIN, never an error")

done("test_bond_math")
