"""Stage 3 3a/14a (terminal/risk.py): frequency choice, returns, correlation, risk stats and the FX differential by hand."""

import datetime as dt
import math

from _common import check, check_as_of, covered, done

import composite as c
import risk as r

check(r.auto_freq(["SPY", "TLT", "GLD"])[0] == "daily" and r.auto_freq(["SPY", "BTC-USD"])[0] == "weekly" and r.auto_freq(["SAP.DE", "SIE.DE"])[0] == "daily"
      and r.auto_freq(["SPY", "SAP.DE"])[0] == "weekly" and r.auto_freq(["EURUSD=X", "GBPUSD=X"])[0] == "weekly", "daily only when every symbol closes in one market")
# 2026-11-02 is a Monday; week of 11-02: Mon..Sun, Friday 11-06 kept, Sunday dropped
cl = [(f"2026-11-{d:02d}", float(d)) for d in range(2, 16)]
check(r.resample(cl, "weekly") == [("2026-11-06", 6.0), ("2026-11-13", 13.0)], "weekly = Friday close, weekends ignored")
check(r.returns([("a", 100.0), ("b", 110.0), ("c", 99.0)]) == {"b": 0.10000000000000009, "c": -0.09999999999999998} or
      all(abs(x - y) < 1e-12 for x, y in zip(r.returns([("a", 100.0), ("b", 110.0), ("c", 99.0)]).values(), (0.1, -0.1))), "simple returns")
check(abs(r.corr([1, 2, 3, 4], [2, 4, 6, 8]) - 1) < 1e-12 and abs(r.corr([1, 2, 3, 4], [8, 6, 4, 2]) + 1) < 1e-12, "correlation +1 / -1")
check(r.max_drawdown([100, 120, 90, 130, 117]) == -25.0, "max drawdown 120 -> 90 = -25%")
check(abs(r.beta([0.02, -0.02, 0.04], [0.01, -0.01, 0.02]) - 2.0) < 1e-12, "beta of a 2x series = 2")

# risk_stats with stubs: returns +1%/-1% alternating daily -> sd = 0.01 x sqrt(n/(n-1))
D0 = dt.date(2026, 1, 5)
days = [D0 + dt.timedelta(days=i) for i in range(400) if (D0 + dt.timedelta(days=i)).weekday() < 5][:253]
px, p = [], 100.0
for i, d in enumerate(days):
    px.append((d.isoformat(), p))
    p *= 1.01 if i % 2 == 0 else 1 / 1.01
saved = c.history, c._fred
try:
    c.history = lambda syms, start: {s: list(px) for s in syms}
    c._fred = lambda ids, start: ({"DGS3MO": [(days[0].isoformat(), 4.0), (days[-1].isoformat(), 4.0)]}, {})
    out = r.risk_stats(symbols="AAA,BBB", benchmark="BBB", range="1Y", today=days[-1] + dt.timedelta(days=1))
    a = out["results"][0]
    rets = list(r.returns(px).values())
    sd = r.stdev(rets)
    check(a["vol"] == round(sd * math.sqrt(252) * 100, 2) and a["beta"] == 1.0, f"annualised vol x sqrt(252) = {a['vol']}%, beta 1 vs itself")
    check(a["sharpe"] == round((sum(rets) / len(rets) - 0.04 / 252) * 252 / (sd * math.sqrt(252)), 2), "Sharpe = mean excess x 252 / annual vol, rf 4%")
    check("daily: all close in the same market" in out["convention"] and "4.00%" in out["convention"], "convention names frequency and risk-free rate")
    ch = r.correlation(symbols="AAA,BBB", today=days[-1] + dt.timedelta(days=1))
    check(ch["data"][0]["z"] == [[1.0, 1.0], [1.0, 1.0]], "identical series correlate at 1")
finally:
    c.history, c._fred = saved

# FX: EUR 2Y 2.10 - US 2Y 3.60 = -150 bp; dates matched
check(r.differential([("d1", 2.10), ("d2", 2.20)], [("d1", 3.60), ("d3", 3.5)]) == [("d1", -150.0)], "base minus quote in bp, common dates only")
sp = [(f"d{i:03d}", 1.0 + 0.001 * i + (0.002 if i % 2 else 0)) for i in range(70)]
df = [(f"d{i:03d}", 10.0 * i + (20 if i % 2 else 0)) for i in range(70)]
rc = r.rolling_corr(sp, df)
check(len(rc) == 10 and rc[-1][1] > 0.99, "rolling 60-day correlation: same zig-zag moves correlate near +1")
check([x["name"] for x in r.fx_sources("EURUSD")] == ["Yahoo Finance", "Bundesbank", "FRED"], "EURUSD: Yahoo, Bundesbank 2Y, FRED DGS2")
check(r._mean([]) is None and r._mean([2.0, 4.0]) == 3.0 and r.stdev([]) is None and r.stdev([1.0]) is None and r.beta([], []) is None and r.beta([], [1.0, 2.0]) is None,
      "empty/short guards for _mean, stdev, and beta")
check(all(k in c.ROUTES for k in ("correlation", "risk_stats", "fx_rate_diff")), "routes")

# ---------------------------------------------------------------- Fama-French factor exposures
# least squares by hand: x 1..5, y 2 4 5 4 5 -> slope 6/10, intercept 4 - 0.6 x 3 = 2.2; residuals -0.8 0.6 1.0 -0.6 -0.2 (squares 2.4 of 6);
# s2 = 2.4 / 3 = 0.8; se(slope) = sqrt(0.8 / 10), se(intercept) = sqrt(0.8 x (1/5 + 9/10))
fit = r.ols([2, 4, 5, 4, 5], [[1, 2, 3, 4, 5]])
check(all(abs(a - b) < 1e-12 for a, b in zip(fit["coef"], (2.2, 0.6))) and abs(fit["r2"] - 0.6) < 1e-12 and fit["n"] == 5, "slope 0.6, intercept 2.2, R2 0.6")
check(abs(fit["t"][1] - 0.6 / math.sqrt(0.08)) < 1e-12 and abs(fit["t"][0] - 2.2 / math.sqrt(0.88)) < 1e-12, "classical t-statistics 2.12 and 2.35")
check(r.ols([1, 2, 4, 3, 5], [[1, 2, 3, 4, 5], [2, 4, 6, 8, 10]]) is None and r.ols([1, 2, 3], [[1, 2, 4], [3, 1, 2]]) is None and r.ols([1, 2, 3, 4], [[7, 7, 7, 7]]) is None,
      "collinear columns, too few points or a constant column: no regression")
check(r.ols([3, 3, 3, 3], [[1, 2, 3, 5]])["r2"] is None, "a return that never moves has no R2")
two = r.ols([1 + 2 * a - 3 * b for a, b in ((1, 0), (2, 1), (3, 5), (4, 2), (5, 7))], [[1, 2, 3, 4, 5], [0, 1, 5, 2, 7]])
check(all(abs(a - b) < 1e-9 for a, b in zip(two["coef"], (1, 2, -3))) and two["t"] == [None] * 3 and abs(two["r2"] - 1) < 1e-12, "an exact fit: coefficients 1, 2, -3 and no t-statistic")

check(r.monthly_returns([("2026-01-15", 90.0), ("2026-01-30", 100.0), ("2026-02-27", 110.0), ("2026-03-12", 121.0), ("2026-05-29", 130.0), ("2026-06-30", 117.0)])
      == {"2026-02": (110 / 100 - 1) * 100, "2026-06": (117 / 130 - 1) * 100}, "last closes of neighbouring months; March stops on the 12th, so neither it nor April and May has a return")
check([r.region_of(s) for s in ("QQQ", "BRK-B", "BRK.B", "SAP.DE", "7203.T", "RY.TO", "0700.HK", "005930.KS", "TEVA.TA", "^GDAXI", "^GSPC")]
      == ["america"] * 3 + ["europe", "japan", "north_america", "asia_pacific_ex_japan", "emerging", None, "europe", "america"], "factor region by listing")
check(r.region_of("^SP500TR") == r.region_of("^MID") == "america" and c.INDEX_BASIS["^SP500TR"] == "gross_tr", "U.S. indices; the total return one is not called a price index")
# Taiwan's last session before the Lunar New Year of 2009 was 21 January, ten days before the month's end
check(set(r.monthly_returns([("2008-12-31", 100.0), ("2009-01-21", 95.0), ("2009-02-27", 101.0)])) == {"2009-01", "2009-02"}, "a long holiday is still a month's end")
check(set(r.REGION_OF.values()) | set(r.INDEX_REGION.values()) <= set(r.REGIONS), "every listing leads to a region the library has")

LOADING = {"mkt": 1.2, "smb": -0.3, "hml": 0.45, "rmw": 0.1, "cma": -0.6, "mom": 0.25}


def months_to(last, n):
    return [r._month_shift(last, i - n + 1) for i in range(n)]


def factor_rows(last, n=70):
    """n months of made-up factors, percent; no two move alike. The oldest month misses its profitability figure."""
    out = {}
    for i, ym in enumerate(months_to(last, n)):
        out[ym] = {k: round(3 * math.sin((j + 1.3) * i + j * j), 2) for j, k in enumerate(r.FACTORS)} | {"rf": 0.3 + 0.01 * (i % 5)}
    out[months_to(last, n)[0]]["rmw"] = -99.99
    return out


def closes_of(rets, rate=None, base=100.0):
    """Month-end closes that make these percent returns, with a mid-month price that must not count; in a currency worth `rate` dollars."""
    first = r._month_shift(min(rets), -1)
    level, out = base, []
    for ym in [first] + sorted(rets):
        level *= 1 + rets.get(ym, 0) / 100
        end = r._month_end(ym)
        end -= dt.timedelta(days=max(0, end.weekday() - 4))
        out += [(ym + "-10", level * 1.7), (end.isoformat(), level / (rate[ym] if rate else 1))]
    return out


def world(last, asked):
    table = factor_rows(last)
    used = {ym: f for ym, f in table.items() if f["rmw"] > -99}
    model = {ym: 0.2 + f["rf"] + sum(LOADING[k] * f[k] for k in LOADING) for ym, f in used.items()}      # 0.2% a month = 2.4% a year of alpha
    months = [r._month_shift(min(used), -1)] + sorted(used)
    eur = {ym: 1.10 + 0.05 * math.sin(i) for i, ym in enumerate(months)}
    yen = {ym: 1 / (150 + 10 * math.cos(i)) for i, ym in enumerate(months)}
    young = {ym: v for ym, v in model.items() if ym > r._month_shift(last, -20)}
    prices = {"AAA": closes_of(model), "SAP.DE": closes_of(model, eur), "7203.T": closes_of(model, yen), "NEW": closes_of(young), "^GSPC": closes_of(model),
              "FUND.L": closes_of(model), "EWG": closes_of(model), "^SP500TR": closes_of(model),
              "EURUSD=X": [(d, eur[d[:7]]) for d, _ in closes_of(model)], "JPY=X": [(d, 1 / yen[d[:7]]) for d, _ in closes_of(model)]}

    def api(base, path, **p):
        check(path == "famafrench/factors" and p["frequency"] == "monthly" and p["provider"] == "famafrench", "monthly Fama-French files")
        asked.append((p["region"], p["factor"]))
        if p["factor"] == "momentum":
            return [{"date": ym + "-01", "mom" if p["region"] == "america" else "wml": f["mom"]} for ym, f in table.items()]
        return [{"date": ym + "-01", "mkt_rf": f["mkt"], **{k: f[k] for k in ("smb", "hml", "rmw", "cma", "rf")}} for ym, f in table.items()]
    currency = {"SAP.DE": "EUR", "7203.T": "JPY"}
    return api, lambda syms, start, interval="1d": c.PriceHistory({s: [x for x in prices.get(s, []) if x[0] >= start.isoformat()] for s in syms}), \
        lambda syms: {s: {"currency": currency.get(s, "USD"), "type": "etf" if s in ("FUND.L", "EWG") else "index" if s.startswith("^") else "equity"} for s in syms}


def ask(view, last="2026-10", **params):
    asked, saved = [], (c.api, c.history, c._meta)
    c._cache.clear()
    try:
        c.api, c.history, c._meta = world(last, asked)
        return c.dispatch(view, params), asked
    finally:
        c.api, c.history, c._meta = saved
        c._cache.clear()


def fails(view, **params):
    try:
        ask(view, **params)
    except c.CompositeError as e:
        return e.kind
    return None


out, asked = ask("factor_exposures", symbols="AAA,SAP.DE,7203.T,NEW,^GSPC,BTC-USD,TEVA.TA")
rows = {x["symbol"]: x for x in out["results"]}
for sym in ("AAA", "SAP.DE", "7203.T"):
    check({k: rows[sym][k] for k in LOADING} == LOADING and rows[sym]["alpha"] == 2.4 and rows[sym]["r2"] == 1.0 and rows[sym]["months"] == 36,
          f"{sym}: the loadings it was built with, in dollars, alpha 12 x 0.2 = 2.4% a year")
check(sorted(set(asked)) == sorted((g, f) for g in ("america", "europe", "japan") for f in ("5_factors", "momentum")), "each listing is set against its own region's two files")
check(all(rows[s]["mkt"] is None and rows[s]["alpha"] is None and rows[s]["months"] is None for s in ("NEW", "BTC-USD", "TEVA.TA")), "a short history, a coin and a listing without factors stay blank")
notes = " ".join(out["notes"])
check("NEW (20)" in notes and "choose a region): TEVA.TA" in notes and "stock index: BTC-USD" in notes and "EUR, JPY are converted" in notes and "^GSPC: price index" in notes
      and "October 2026" in notes, "each blank, conversion and price index is said")
check_as_of("factor_exposures", out, "2026-10-31", "factors to October, the month's end")
covered("factor_exposures", "us", out)
covered("factor_exposures", "eur", out)
out, _ = ask("factor_exposures", last="2026-02", symbols="AAA", window="60M")
check(out["results"][0]["months"] == 60 and out["results"][0]["hml"] == 0.45, "60 months")
check_as_of("factor_exposures", out, "2026-02-28", "factors to February")
out, asked = ask("factor_exposures", symbols="AAA", region="developed")
check(out["results"][0]["region"] == "Developed markets" and {g for g, _ in asked} == {"developed"}, "a chosen region replaces the listing's")
check(fails("factor_exposures", symbols="EURUSD=X,GC=F") == "input" and fails("factor_exposures", symbols="AAA", window="7M") == "input"
      and fails("factor_exposures", symbols="AAA", region="mars") == "input" and fails("factor_exposures", symbols="NEW") == "not_covered", "refusals name their kind")

# a fund listed outside the U.S. says nothing of what it holds: no region is guessed
out, _ = ask("factor_exposures", symbols="AAA,FUND.L,GONE,^SP500TR")
rows, notes = {x["symbol"]: x for x in out["results"]}, " ".join(out["notes"])
check(rows["FUND.L"]["mkt"] is None and rows["FUND.L"]["region"] == "" and "choose the region of their stocks): FUND.L" in notes, "a London-listed fund is left blank and named")
check(rows["GONE"]["mkt"] is None and "returned no prices: GONE" in notes and "months of returns out of" not in notes, "no prices is not a short history")
check(rows["^SP500TR"]["alpha"] == 2.4 and "price index" not in notes, "a total return index is not called a price index")
out, asked = ask("factor_exposures", symbols="FUND.L", region="america")
check(out["results"][0]["mkt"] == 1.2 and {g for g, _ in asked} == {"america"}, "with a region chosen the fund is measured")
check(fails("factor_exposures", symbols="FUND.L") == "input" and fails("factor_history", symbol="FUND.L") == "input" and fails("factor_history", symbol="GONE") == "not_covered"
      and fails("factor_exposures", symbols="GONE") == "not_covered", "alone: refused with what to do")
out, _ = ask("factor_history", symbol="EWG", range="3Y")
check(any("EWG is set against the factors of its listing, U.S." in x for x in out["notes"]), "a U.S.-listed fund is told whose factors it has")
out, _ = ask("factor_exposures", symbols=",".join(["AAA"] + [f"X{i}" for i in range(20)]))
check(len(out["results"]) == 20 and any("Left out: X19." in x for x in out["notes"]), "symbols beyond the twentieth are named")

out, _ = ask("factor_history", symbol="AAA", range="3Y")
check(any("The line starts in January 2024" in x for x in out["notes"]), "a line shorter than the range says why")
check(len(out["data"]) == 8 and out["data"][0]["x"][-1] == "2026-10-31" and all(abs(v - 1.2) < 1e-9 for v in out["data"][0]["y"]) and out["data"][0]["name"] == "Market +1.20",
      "the market loading is 1.2 in every window")
# 69 usable months (February 2021 on) and the 36th of them is January 2024; the 3-year range starts in November 2023
check(out["data"][0]["x"][0] == "2024-01-31" and len(out["data"][0]["x"]) == 34 and out["summary"]["alpha"] == 2.4 and out["summary"]["mom"] == 0.25,
      "the line starts with the first full window")
check_as_of("factor_history", out, "2026-10-31", "U.S. stock")
covered("factor_history", "us", out)
out, asked = ask("factor_history", last="2026-06", symbol="SAP.DE", window="24M", range="MAX")
check({g for g, _ in asked} == {"europe"} and out["summary"]["mkt"] == 1.2 and out["summary"]["alpha"] == 2.4 and "EUR are converted" in " ".join(out["notes"]), "SAP in dollars on European factors")
check_as_of("factor_history", out, "2026-06-30", "factors to June")
covered("factor_history", "eur", out)
check(fails("factor_history", symbol="TEVA.TA") == "input" and fails("factor_history", symbol="NEW") == "not_covered" and fails("factor_history", symbol="AAA", range="2D") == "input", "history: refusals")
check([x["name"] for x in r.static_sources("factor_history", {"region": "europe"})] == ["Fama-French", "Yahoo Finance"], "sources named without a request")
check([["Europe" in x["detail"] for x in r.static_sources("factor_history", p)] for p in ({"symbol": "ALPHA.AT"}, {"symbol": "QQQ"})] == [[True, False], [False, False]], "an error cites the region's own file")
done("test_risk")
