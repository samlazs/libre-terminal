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

done("test_expr")
