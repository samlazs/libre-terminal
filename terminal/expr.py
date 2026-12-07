"""Safe arithmetic and financial expressions: parsed with ast (mode "eval") and walked node by node. Nothing is ever
passed to eval or exec, and only the nodes below are accepted: numbers, + - * / **, unary + and -, parentheses,
list and tuple literals of numbers (as function arguments), named variables and a fixed set of functions.

    evaluate("cagr(100, 146.41, 4)")                       -> 0.1
    evaluate("net_income / revenue", {"revenue": 391035, "net_income": 93736})

A syntax error, anything outside the grammar (attributes, subscripts, imports, lambdas, comprehensions, strings,
comparisons, keyword arguments), an unknown name, or a bound exceeded raises ExprError. Arithmetic that has no
answer (division by zero, a CAGR of non-positive values or periods, a None input, an overflow) gives None, never an
exception and never NaN or Inf. Results are rounded to 15 significant digits, so float noise (0.1 + 2e-17) is not shown.
"""

from __future__ import annotations

import ast

from composite.core.num import finite

MAX_LEN = 1000                  # characters
MAX_NODES = 200                 # AST nodes
MAX_DEPTH = 25                  # nesting levels
MAX_EXP = 100                   # |exponent| of **
MAX_ROUND = 12                  # decimal places round() may ask for


class ExprError(ValueError):
    """The expression is not valid, not allowed, or too large."""


class _Seq(tuple):
    """A list or tuple literal: only a function argument, never an operand."""


def _flat(args):
    """Variadic numbers or a single list / tuple of numbers."""
    if len(args) == 1 and isinstance(args[0], _Seq):
        return list(args[0])
    if any(isinstance(a, _Seq) for a in args):
        raise ExprError("Give the values either one by one or as a single list.")
    return list(args)


def _nums(name, args, at_least=1):
    vals = _flat(args)
    if len(vals) < at_least:
        raise ExprError(f"{name}() needs at least {at_least} value{'s' if at_least > 1 else ''}.")
    return None if any(v is None for v in vals) else vals


def _arity(name, args, n):
    if len(args) != n or any(isinstance(a, _Seq) for a in args):
        raise ExprError(f"{name}() takes {n} number{'s' if n > 1 else ''}.")
    return None if any(a is None for a in args) else args


def _min(*a):
    v = _nums("min", a)
    return None if v is None else min(v)


def _max(*a):
    v = _nums("max", a)
    return None if v is None else max(v)


def _sum(*a):
    v = _nums("sum", a)
    return None if v is None else sum(v)


def _avg(*a):
    v = _nums("avg", a)
    return None if v is None else sum(v) / len(v)


def _abs(*a):
    v = _arity("abs", a, 1)
    return None if v is None else abs(v[0])


def _round(*a):
    if len(a) not in (1, 2) or any(isinstance(x, _Seq) for x in a):
        raise ExprError("round() takes a number and, optionally, the decimal places.")
    if any(x is None for x in a):
        return None
    nd = 0 if len(a) == 1 else a[1]
    if nd != int(nd) or not 0 <= nd <= MAX_ROUND:
        raise ExprError(f"round(): decimal places must be a whole number from 0 to {MAX_ROUND}.")
    return float(round(a[0], int(nd)))


def _cagr(*a):
    """Compound annual growth rate: (end / start) ** (1 / periods) - 1; None unless start, end and periods are positive."""
    v = _arity("cagr", a, 3)
    if v is None:
        return None
    start, end, periods = v
    if start <= 0 or end <= 0 or periods <= 0:
        return None
    return (end / start) ** (1.0 / periods) - 1.0


def _pct_change(*a):
    """(new - old) / |old|, as a fraction; None when old is zero."""
    v = _arity("pct_change", a, 2)
    if v is None or v[0] == 0:
        return None
    return (v[1] - v[0]) / abs(v[0])


def _ratio(*a):
    v = _arity("ratio", a, 2)
    if v is None or v[1] == 0:
        return None
    return v[0] / v[1]


def _npv(*a):
    """Net present value at `rate` per period; the first cash flow is at time 0 (undiscounted)."""
    if len(a) < 2 or isinstance(a[0], _Seq):
        raise ExprError("npv() takes a rate and at least one cash flow.")
    flows = _nums("npv", a[1:])
    rate = a[0]
    if flows is None or rate is None or rate <= -1:
        return None
    return sum(cf / (1.0 + rate) ** t for t, cf in enumerate(flows))


FUNCTIONS = {"min": _min, "max": _max, "abs": _abs, "round": _round, "avg": _avg, "sum": _sum,
             "cagr": _cagr, "pct_change": _pct_change, "ratio": _ratio, "npv": _npv}

_BIN = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow)
_UNARY = (ast.UAdd, ast.USub)
_ALLOWED = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant, ast.Name, ast.Call, ast.List, ast.Tuple, ast.Load) + _BIN + _UNARY


def _depth(node, level=1):
    if level > MAX_DEPTH:
        raise ExprError(f"The expression is nested more than {MAX_DEPTH} levels deep.")
    for ch in ast.iter_child_nodes(node):
        _depth(ch, level + 1)


def _check(tree):
    n = 0
    for node in ast.walk(tree):
        n += 1
        if n > MAX_NODES:
            raise ExprError(f"The expression has more than {MAX_NODES} parts.")
        if not isinstance(node, _ALLOWED):
            raise ExprError(f"Not allowed in an expression: {type(node).__name__}.")
        if isinstance(node, ast.Constant) and (isinstance(node.value, bool) or not isinstance(node.value, (int, float))):
            raise ExprError("Only numbers are allowed as constants.")
        if isinstance(node, ast.Name) and node.id.startswith("_"):
            raise ExprError(f"Unknown name: {node.id}.")
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in FUNCTIONS:
                raise ExprError(f"Unknown function: {ast.unparse(node.func)[:40]}.")
            if node.keywords or any(isinstance(x, ast.Starred) for x in node.args):
                raise ExprError(f"{node.func.id}(): positional numbers only.")
    _depth(tree)


def _num(v):
    """A plain number from the tree or a variable: float, or None for None / non-finite."""
    if v is None:
        return None
    if isinstance(v, _Seq):
        raise ExprError("A list can only be a function argument.")
    return finite(v)


def _eval(node, names):
    if isinstance(node, ast.Expression):
        return _eval(node.body, names)
    if isinstance(node, ast.Constant):
        return finite(node.value)
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ExprError(f"Unknown name: {node.id}.")
        v = names[node.id]
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ExprError(f"{node.id} is not a number.")
        return finite(v) if v is not None else None
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [_eval(e, names) for e in node.elts]
        if any(isinstance(i, _Seq) for i in items):
            raise ExprError("Lists cannot be nested.")
        return _Seq(items)
    if isinstance(node, ast.UnaryOp):
        v = _num(_eval(node.operand, names))
        if v is None:
            return None
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _num(_eval(node.left, names)), _num(_eval(node.right, names))
        if isinstance(node.op, ast.Pow) and b is not None and abs(b) > MAX_EXP:
            raise ExprError(f"Exponents are limited to {MAX_EXP} either way.")
        if a is None or b is None:
            return None
        try:
            if isinstance(node.op, ast.Add):
                r = a + b
            elif isinstance(node.op, ast.Sub):
                r = a - b
            elif isinstance(node.op, ast.Mult):
                r = a * b
            elif isinstance(node.op, ast.Div):
                r = a / b
            else:
                r = a ** b
        except (ZeroDivisionError, OverflowError):
            return None
        return None if isinstance(r, complex) else finite(r)
    if isinstance(node, ast.Call):
        args = [_eval(x, names) for x in node.args]
        try:
            r = FUNCTIONS[node.func.id](*args)
        except (ZeroDivisionError, OverflowError):
            return None
        return None if r is None or isinstance(r, complex) else finite(r)
    raise ExprError(f"Not allowed in an expression: {type(node).__name__}.")


def evaluate(text: str, vars: dict[str, float | int | None] | None = None) -> float | None:
    """The value of `text` (see the module docstring): a finite float, or None when the arithmetic has no answer."""
    if not isinstance(text, str):
        raise ExprError("The expression must be text.")
    if len(text) > MAX_LEN:
        raise ExprError(f"The expression is longer than {MAX_LEN} characters.")
    if not text.strip():
        raise ExprError("The expression is empty.")
    try:
        tree = ast.parse(text.strip(), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError) as e:
        raise ExprError(f"Not a valid expression: {getattr(e, 'msg', None) or type(e).__name__}.") from None
    _check(tree)
    names = dict(vars or {})
    out = _eval(tree, names)
    if isinstance(out, _Seq):
        raise ExprError("The expression gives a list, not a number.")
    out = finite(out)
    return None if out is None else float(f"{out:.15g}")
