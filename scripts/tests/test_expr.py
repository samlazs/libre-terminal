"""terminal/expr.py: the safe arithmetic / financial expression evaluator (AST only, no eval).

Expected values are worked by hand:
  cagr(100, 146.41, 4): 146.41 / 100 = 1.4641 = 1.1 ** 4, so the rate is 0.1
  ratio(3710, 134.7): 27.54...; rounded to one decimal 27.5
  pct_change(200, 250): (250 - 200) / 200 = 0.25
  npv(0.10, -100, 60, 60): -100 + 60 / 1.1 + 60 / 1.21 = -100 + 54.545455 + 49.586777 = 4.132231
"""

from _common import check, done

from expr import ExprError, evaluate


def raises(text, vars=None):
    try:
        evaluate(text, vars)
    except ExprError:
        return True
    return False


# ---- arithmetic
check(evaluate("1 + 2 * 3") == 7, "precedence: 1 + 2 * 3 = 7")
check(evaluate("(1 + 2) * 3") == 9, "parentheses: (1 + 2) * 3 = 9")
check(evaluate("-4 + +2") == -2, "unary minus and plus")
check(evaluate("7 / 2") == 3.5, "true division")
check(evaluate("2 ** 10") == 1024, "power")
check(evaluate("2 ** -1") == 0.5, "negative exponent")
check(evaluate("10 - 4 - 3") == 3, "left-associative subtraction")

# ---- financial functions (hand-computed)
check(evaluate("cagr(100, 146.41, 4)") == 0.1, "cagr(100, 146.41, 4) = 0.1")
check(evaluate("round(ratio(3710, 134.7), 1)") == 27.5, "round(ratio(3710, 134.7), 1) = 27.5")
check(evaluate("pct_change(200, 250)") == 0.25, "pct_change(200, 250) = 0.25")
check(evaluate("round(npv(0.10, -100, 60, 60), 6)") == 4.132231, "npv(0.10, -100, 60, 60) = 4.132231")
check(evaluate("round(npv(0.10, [-100, 60, 60]), 6)") == 4.132231, "npv with the cash flows as a list")
check(evaluate("round(npv(0.10, (-100, 60, 60)), 6)") == 4.132231, "npv with the cash flows as a tuple")
check(evaluate("min(3, 1, 2)") == 1 and evaluate("max([3, 1, 2])") == 3, "min / max, variadic or a list")
check(evaluate("abs(-2.5)") == 2.5, "abs")
check(evaluate("avg(1, 2, 3, 4)") == 2.5 and evaluate("avg([2, 4])") == 3, "avg")
check(evaluate("sum(1, 2, 3)") == 6 and evaluate("sum((1, 2, 3))") == 6, "sum")
check(evaluate("round(2.675, 2)") in (2.67, 2.68) and evaluate("round(12.4)") == 12, "round")

# ---- named variables
v = {"revenue": 391035.0, "net_income": 93736.0, "shares": None}
check(round(evaluate("net_income / revenue", v), 4) == 0.2397, "variables: 93736 / 391035 = 0.2397")
check(evaluate("net_income / shares", v) is None, "a None variable gives None")
check(raises("net_income / missing", v), "an unknown name is an error")
check(raises("revenue"), "a name without variables is an error")

# ---- None, never an exception, for undefined arithmetic
check(evaluate("1 / 0") is None, "divide by zero -> None")
check(evaluate("ratio(5, 0)") is None, "ratio with a zero denominator -> None")
check(evaluate("pct_change(0, 5)") is None, "pct_change from zero -> None")
check(evaluate("cagr(-100, 150, 3)") is None and evaluate("cagr(100, 0, 3)") is None, "CAGR of non-positive values -> None")
check(evaluate("cagr(100, 150, 0)") is None and evaluate("cagr(100, 150, -2)") is None, "CAGR over non-positive periods -> None")
check(evaluate("cagr(x, 150, 3)", {"x": None}) is None, "CAGR with a None input -> None")
check(evaluate("1e300 * 1e300") is None and evaluate("1e300 ** 2") is None, "overflow -> None (never inf)")

# ---- escapes and bounds: ExprError
for bad in ("__import__('os')", "(1).__class__", "x.__class__", "lambda: 1", "[i for i in (1, 2)]", "(i for i in (1, 2))",
            "{1: 2}", "[1, 2][0]", "open('f')", "eval('1')", "'a'", "True", "1 if 1 else 2", "1 < 2", "1 and 2",
            "a := 1", "f'{1}'", "min(1, key=abs)", "sum(*[1, 2])", "2 ** 10000", "2 ** 101", "1 +", "", "   ",
            "import os", "[1, 2] + 3", "min"):
    check(raises(bad, {"x": 1}), f"rejected: {bad!r}")
check(not raises("2 ** 100") and evaluate("2 ** 100") == 1.26765060022823e30, "the exponent cap is 100 inclusive (2 ** 100 to 15 digits)")
check(raises("1+" * 600 + "1"), "longer than 1000 characters")
check(raises("+".join(["1"] * 150)), "more than 200 nodes")
check(raises("(" * 30 + "1" + ")" * 30 + "+" + "-" * 30 + "1"), "deeper than 25 levels")
check(issubclass(ExprError, ValueError), "ExprError is a ValueError")

# ---- finance helpers (hand-computed; rates are fractions, prices per 100 face)
#   irr: -100 + 110 / (1 + r) = 0 -> r = 0.10
#   xirr: 2024 is a leap year, 366 days -> 1.1 ** (365 / 366) - 1 = 0.099714
#   bond 6% s.a., 5% yield, 2y: c 3, y 0.025, n 4: 3 * (1 - 1.025 ** -4) / 0.025 + 100 * 1.025 ** -4 = 101.880987;
#   Macaulay 3.830349 periods / 2 = 1.915175 y; modified 1.915175 / 1.025 = 1.868463; convexity 1922.676 * 1.025 ** -2 / P / 4 = 4.4906
#   Black-Scholes S 100, K 100, T 1, r 5%, vol 20%: d1 0.35, d2 0.15, call 10.4506, put 5.5735 (parity: C - P = 100 - 100 e^-0.05),
#   delta N(0.35) = 0.6368
#   wacc 60 / 100 * 10% + 40 / 100 * 5% * (1 - 25%) = 7.50%
check(round(evaluate("irr([-100, 110])"), 4) == 0.1 and round(evaluate("irr(-100, 110)"), 4) == 0.1, "irr([-100, 110]) = 10.00%")
check(round(evaluate("xirr([-100, 110], [20240101, 20250101])"), 6) == 0.099714, "xirr over 366 days = 9.9714%")
check(round(evaluate("bond_price(0.06, 0.05, 2)"), 3) == 101.881 and round(evaluate("bond_price(0.06, 0.05, 2, 2, 100)"), 3) == 101.881,
      "bond_price(6%, 5%, 2y, semiannual) = 101.881")
check(round(evaluate("mod_duration(0.06, 0.05, 2)"), 4) == 1.8685, "mod_duration = 1.8685")
check(round(evaluate("convexity(0.06, 0.05, 2)"), 4) == 4.4906, "convexity = 4.4906")
check(round(evaluate("bond_yield(101.880987, 0.06, 2)"), 6) == 0.05, "bond_yield inverts bond_price (5.000%)")
check(round(evaluate("bs_price(100, 100, 1, 0.05, 0.2)"), 4) == 10.4506 and round(evaluate("bs_price(100, 100, 1, 0.05, 0.2, 1)"), 4) == 10.4506,
      "Black-Scholes call 10.4506")
check(round(evaluate("bs_price(100, 100, 1, 0.05, 0.2, -1)"), 4) == 5.5735, "Black-Scholes put 5.5735")
g = evaluate("bs_greeks(100, 100, 1, 0.05, 0.2)")
check(isinstance(g, dict) and round(g["delta"], 4) == 0.6368 and set(g) == {"delta", "gamma", "vega", "theta", "rho"},
      f"bs_greeks call delta 0.6368 ({g})")
check(round(evaluate("bs_greeks(100, 100, 1, 0.05, 0.2, -1)")["delta"], 4) == -0.3632, "put delta = call delta - 1")
check(round(evaluate("wacc(60, 40, 0.10, 0.05, 0.25)"), 6) == 0.075, "wacc = 7.50%")
check(evaluate("irr([100, 110])") is None and evaluate("irr([-100, 230, -132])") is None, "irr: no sign change or two roots -> None")
check(evaluate("bs_price(100, 100, 0, 0.05, 0.2)") == 0.0 and evaluate("bond_price(0.06, -2, 2)") is None,
      "Black-Scholes at expiry = intrinsic (0 at the money) / a yield of -100% per period -> None")
for bad in ("bond_price(0.06, 0.05, 2.3)", "bond_price(0.06, 0.05, 2, 3)", "bs_price(100, 100, 1, 0.05, 0.2, 2)",
            "xirr([-100, 110], [20240101])", "xirr([-100, 110], [20241301, 20250101])", "bs_greeks(100, 100, 1, 0.05, 0.2) + 1",
            "rolling(1, mean, 3)", "lag(5)"):
    check(raises(bad), f"rejected: {bad!r}")

# ---- series (evaluate_series): elementwise with None propagated, windows, units by the caller
from expr import evaluate_series  # noqa: E402

a_ = [1.0, 2.0, 4.0, None, 8.0]
b_ = [1.0, 1.0, 1.0, 1.0, 2.0]
out, info = evaluate_series("a - b", {"a": a_, "b": b_}, 5)
check(out == [0.0, 1.0, 3.0, None, 6.0], f"a - b elementwise, None propagated ({out})")
check(evaluate_series("a * 100", {"a": a_}, 5)[0] == [100.0, 200.0, 400.0, None, 800.0], "a scalar broadcasts")
check(evaluate_series("lag(a)", {"a": a_}, 5)[0] == [None, 1.0, 2.0, 4.0, None], "lag")
check(evaluate_series("diff(a)", {"a": a_}, 5)[0] == [None, 1.0, 2.0, None, None], "diff")
check(evaluate_series("pct_change(a)", {"a": a_}, 5)[0] == [None, 100.0, 100.0, None, None], "pct_change in percent")
check(evaluate_series("rolling(b, sum, 2)", {"b": b_}, 5)[0] == [None, 2.0, 2.0, 2.0, 3.0], "rolling sum")
check(evaluate_series("rolling(b, max, 3)", {"b": b_}, 5)[0] == [None, None, 1.0, 1.0, 2.0], "rolling max")
check(evaluate_series("rolling(a, mean, 2)", {"a": a_}, 5)[0] == [None, 1.5, 3.0, None, None], "rolling mean skips windows with a gap")
sd = evaluate_series("rolling(c, std, 3)", {"c": [2.0, 4.0, 6.0, 8.0]}, 4)[0]
check(sd[:2] == [None, None] and sd[2] == 2.0 and sd[3] == 2.0, f"rolling sample std ({sd})")
zs = evaluate_series("zscore(c, 3)", {"c": [2.0, 4.0, 6.0, 8.0]}, 4)[0]
check(zs == [None, None, 1.0, 1.0], f"rolling zscore ({zs})")
check(evaluate_series("rebase(c, 100)", {"c": [2.0, 4.0, 6.0]}, 3)[0] == [100.0, 200.0, 300.0], "rebase to 100")
check(evaluate_series("cumret(r)", {"r": [None, 10.0, 10.0]}, 3)[0] == [None, 10.0, 21.0], "cumret compounds % returns")
cr = evaluate_series("corr(x, y, 3)", {"x": [1.0, 2.0, 3.0, 4.0], "y": [2.0, 4.0, 6.0, 7.0]}, 4)[0]
check(cr[:2] == [None, None] and cr[2] == 1.0 and round(cr[3], 6) == 0.981981, f"rolling corr ({cr})")
bt = evaluate_series("beta(y, x, 3)", {"x": [1.0, 2.0, 3.0, 4.0], "y": [2.0, 4.0, 6.0, 7.0]}, 4)[0]
check(bt == [None, None, 2.0, 1.5], f"rolling beta of y on x ({bt})")
fit, info = evaluate_series("ols(y, x)", {"x": [1.0, 2.0, 3.0, 4.0], "y": [3.0, 5.0, 7.0, 9.0]}, 4)
check(fit == [3.0, 5.0, 7.0, 9.0] and info["fits"][0]["intercept"] == 1.0 and info["fits"][0]["coefs"] == [2.0]
      and info["fits"][0]["r2"] == 1.0 and info["fits"][0]["n"] == 4, f"ols y = 1 + 2x ({info})")
check(evaluate_series("abs(log(exp(a)))", {"a": [-1.0, 0.0]}, 2)[0] == [1.0, 0.0], "log / exp / abs elementwise")
for bad, v in (("a + 1", {"a": 1.0}), ("rolling(a, median, 2)", {"a": a_}), ("rolling(a, mean, 0)", {"a": a_}),
               ("min(a)", {"a": a_}), ("cagr(a, 2, 3)", {"a": a_})):
    try:
        evaluate_series(bad, v, 5)
        check(False, f"series rejected: {bad!r}")
    except ExprError:
        check(True, f"series rejected: {bad!r}")

# review edge cases: a root near 9.8 is seen (two roots -> None), long monthly bond does not overflow, BS limits
check(evaluate("irr([-1, 11.9, -11.88])") is None, "irr with roots 10% and 980%: two roots -> None")
check(round(evaluate("bond_yield(100, 0.05, 30, 12)"), 6) == 0.05, "30y monthly par bond: yield 5% (no overflow)")
check(round(evaluate("bs_price(110, 100, 0, 0.05, 0.2)"), 4) == 10.0 and round(evaluate("bs_price(90, 100, 0, 0.05, 0.2)"), 4) == 0.0,
      "at expiry: intrinsic value 10 / 0")
# 100 - 100 e^-0.05 = 4.8771
check(round(evaluate("bs_price(100, 100, 1, 0.05, 0)"), 4) == 4.8771, "no volatility: S - K e^-rT = 4.8771")

done("test_expr")
