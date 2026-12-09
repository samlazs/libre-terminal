"""Safe arithmetic and financial expressions: parsed with ast (mode "eval") and walked node by node. Nothing is ever
passed to eval or exec, and only the nodes below are accepted: numbers, + - * / **, unary + and -, parentheses,
list and tuple literals of numbers (as function arguments), named variables and a fixed set of functions.

    evaluate("cagr(100, 146.41, 4)")                       -> 0.1
    evaluate("net_income / revenue", {"revenue": 391035, "net_income": 93736})

Finance helpers (rates are fractions, 0.05 = 5%; bond prices per 100 face; years x freq a whole number of periods):
    irr(flows) xirr(flows, yyyymmdd dates) wacc(E, D, re, rd, tax) bond_price(coupon, ytm, years, freq=2, face=100)
    bond_yield(price, coupon, years, freq=2, face=100) mod_duration(coupon, ytm, years, freq=2) convexity(...)
    bs_price(S, K, T, r, vol, cp=1 call | -1 put, q=0) bs_greeks(same) -> {delta, gamma, vega, theta, rho}
evaluate_series() takes variables that are aligned series (lists) and works elementwise (None propagated), adding
lag, diff, pct_change (%), rolling(x, mean|std|min|max|sum, n), zscore(x, n), rebase(x, 100), cumret(% returns),
corr(x, y, n), beta(y, x, n), ols(y, x1, ...), log, exp, abs.

A syntax error, anything outside the grammar (attributes, subscripts, imports, lambdas, comprehensions, strings,
comparisons, keyword arguments), an unknown name, or a bound exceeded raises ExprError. Arithmetic that has no
answer (division by zero, a CAGR of non-positive values or periods, a None input, an overflow) gives None, never an
exception and never NaN or Inf. Results are rounded to 15 significant digits, so float noise (0.1 + 2e-17) is not shown.
"""

from __future__ import annotations

import ast
import math
from collections import deque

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


class _Multi(dict):
    """Several named results of one function (bs_greeks): only a whole expression, never an operand."""


class Vec(tuple):
    """A series aligned with the other series of the expression (floats or None): evaluate_series only."""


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


def _log(*a):
    v = _arity("log", a, 1)
    return None if v is None or v[0] <= 0 else math.log(v[0])


def _exp(*a):
    v = _arity("exp", a, 1)
    return None if v is None else math.exp(v[0])


def _npv_at(rate, flows, times):
    return sum(cf / (1.0 + rate) ** t for cf, t in zip(flows, times))


def _sign_changes(flows, times):
    signs = [1 if f > 0 else -1 for _, f in sorted(zip(times, flows)) if f]
    return sum(1 for a, b in zip(signs, signs[1:]) if a != b)


def _solve_rate(flows, times):
    """The one rate in (-99%, 1000%] where the cash flows' present value is zero; None when there is none or more
    than one. One sign change in the flows (in time order) means exactly one root (Descartes' rule of signs, which holds
    for any real exponents); with several, a fine grid must show exactly one sign change of the present value, else
    None (two roots closer than one grid cell are the one case a grid cannot see)."""
    if _sign_changes(flows, times) > 1:
        grid = [-0.99 + i * 0.002 for i in range(495)] + [0.01 * 1.01 ** i for i in range(1, 700)] + [10.0]
    else:
        grid = [-0.99 + i * 0.01 for i in range(100)] + [0.01 * 1.05 ** i for i in range(1, 160)] + [10.0]
    grid = sorted(set(round(g, 12) for g in grid if g <= 10.0))
    vals = []
    for g in grid:
        try:
            vals.append(_npv_at(g, flows, times))
        except (OverflowError, ZeroDivisionError):
            vals.append(None)
    brackets = [(grid[i], grid[i + 1]) for i in range(len(grid) - 1)
                if vals[i] is not None and vals[i + 1] is not None and (vals[i] == 0 or vals[i] * vals[i + 1] < 0)]
    if len(brackets) != 1:
        return None
    lo, hi = brackets[0]
    flo = _npv_at(lo, flows, times)
    if flo == 0:
        return lo
    for _ in range(200):
        mid = (lo + hi) / 2
        fm = _npv_at(mid, flows, times)
        if fm == 0 or hi - lo < 1e-15:
            return mid
        if flo * fm < 0:
            hi = mid
        else:
            lo, flo = mid, fm
    return (lo + hi) / 2


def _irr(*a):
    """Internal rate of return per period (the first cash flow at time 0); None unless exactly one rate solves it."""
    flows = _nums("irr", a, 2)
    if flows is None or not (any(f < 0 for f in flows) and any(f > 0 for f in flows)):
        return None
    return _solve_rate(flows, list(range(len(flows))))


def _date_of(v):
    import datetime as _dt  # noqa: PLC0415
    if v is None or v != int(v) or not 19000101 <= v <= 21001231:
        raise ExprError("xirr() dates are numbers like 20240131 (yyyymmdd).")
    v = int(v)
    try:
        return _dt.date(v // 10000, v // 100 % 100, v % 100)
    except ValueError:
        raise ExprError(f"xirr(): {v} is not a date (yyyymmdd).") from None


def _xirr(*a):
    """Annual rate solving sum(cf / (1 + r) ** (days / 365)) = 0 (actual/365 from the first date)."""
    if len(a) != 2 or not all(isinstance(x, _Seq) for x in a) or len(a[0]) != len(a[1]) or len(a[0]) < 2:
        raise ExprError("xirr() takes a list of cash flows and a list of as many yyyymmdd dates.")
    days = [_date_of(d) for d in a[1]]
    flows = list(a[0])
    if any(f is None for f in flows) or not (any(f < 0 for f in flows) and any(f > 0 for f in flows)):
        return None
    t0 = min(days)
    return _solve_rate(flows, [(d - t0).days / 365.0 for d in days])


def _wacc(*a):
    """E / (E + D) * re + D / (E + D) * rd * (1 - tax)."""
    v = _arity("wacc", a, 5)
    if v is None:
        return None
    e, d, re_, rd, tax = v
    if e < 0 or d < 0 or e + d <= 0:
        return None
    return e / (e + d) * re_ + d / (e + d) * rd * (1 - tax)


def _bond_args(name, a, lead):
    if not lead + 1 <= len(a) <= lead + 3 or any(isinstance(x, _Seq) for x in a):
        raise ExprError(f"{name}() takes {lead + 1} to {lead + 3} numbers.")
    if any(x is None for x in a):
        return None
    freq = a[lead + 1] if len(a) > lead + 1 else 2
    face = a[lead + 2] if len(a) > lead + 2 else 100.0
    if freq not in (1, 2, 4, 12):
        raise ExprError(f"{name}(): freq is 1, 2, 4 or 12 coupons a year.")
    n = a[lead] * freq
    if n <= 0 or abs(n - round(n)) > 1e-9 or n > 1200:
        raise ExprError(f"{name}(): years x freq must be a whole number of coupon periods (1 to 1200).")
    return list(a[:lead]), int(round(n)), int(freq), float(face)


def _flows(coupon, n, freq, face):
    c = face * coupon / freq
    return [c + (face if t == n else 0.0) for t in range(1, n + 1)]


def _price(cfs, y, freq):
    if y / freq <= -1:
        return None
    v = 1.0 / (1.0 + y / freq)
    try:
        return sum(cf * v ** t for t, cf in enumerate(cfs, 1))
    except OverflowError:
        return math.inf             # a yield near -100% over many periods: the price bound of the search


def _bond_price(*a):
    """Price per `face` on a coupon date: coupon and yield as fractions, compounded `freq` times a year."""
    p = _bond_args("bond_price", a, 2)
    if p is None:
        return None
    (coupon, ytm), n, freq, face = p
    return _price(_flows(coupon, n, freq, face), ytm, freq)


def _bond_yield(*a):
    """The yield (fraction, compounded `freq` times a year) at which bond_price equals `price`."""
    p = _bond_args("bond_yield", a, 2)
    if p is None:
        return None
    (price, coupon), n, freq, face = p
    if price <= 0:
        return None
    cfs = _flows(coupon, n, freq, face)
    lo, hi = -0.99 * freq, 10.0
    if not _price(cfs, hi, freq) <= price <= _price(cfs, lo, freq):
        return None
    for _ in range(300):
        mid = (lo + hi) / 2
        if _price(cfs, mid, freq) > price:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-15:
            break
    return (lo + hi) / 2


def _duration_parts(name, a):
    p = _bond_args(name, a, 2)
    if p is None:
        return None
    (coupon, ytm), n, freq, face = p
    cfs = _flows(coupon, n, freq, face)
    price = _price(cfs, ytm, freq)
    if not price:
        return None
    return cfs, ytm, freq, price


def _mod_duration(*a):
    """Modified duration in years: Macaulay duration / (1 + ytm / freq)."""
    p = _duration_parts("mod_duration", a)
    if p is None:
        return None
    cfs, y, f, price = p
    v = 1.0 / (1.0 + y / f)
    mac = sum(t * cf * v ** t for t, cf in enumerate(cfs, 1)) / price / f
    return mac / (1.0 + y / f)


def _convexity(*a):
    """Convexity in years squared: sum t (t + 1) cf v ** (t + 2) / (price freq ** 2)."""
    p = _duration_parts("convexity", a)
    if p is None:
        return None
    cfs, y, f, price = p
    v = 1.0 / (1.0 + y / f)
    return sum(t * (t + 1) * cf * v ** (t + 2) for t, cf in enumerate(cfs, 1)) / price / f ** 2


def _ncdf(x):
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def _bs_args(name, a):
    if not 5 <= len(a) <= 7 or any(isinstance(x, _Seq) for x in a):
        raise ExprError(f"{name}() takes S, K, T (years), r, vol and optionally cp (1 call, -1 put) and q.")
    if any(x is None for x in a):
        return None
    s_, k, t, r, vol = a[:5]
    cp = a[5] if len(a) > 5 else 1
    q = a[6] if len(a) > 6 else 0.0
    if cp not in (1, -1):
        raise ExprError(f"{name}(): cp is 1 (call) or -1 (put).")
    if s_ <= 0 or k <= 0 or t <= 0 or vol <= 0:
        return None
    d1 = (math.log(s_ / k) + (r - q + vol * vol / 2) * t) / (vol * math.sqrt(t))
    return s_, k, t, r, vol, int(cp), q, d1, d1 - vol * math.sqrt(t)


def _bs_price(*a):
    """Black-Scholes(-Merton) price of a European option (continuous rate r and dividend yield q, fractions). At
    expiry (T = 0) or with no volatility the price is its limit: max(cp x (S e^-qT - K e^-rT), 0)."""
    if 5 <= len(a) <= 7 and not any(x is None or isinstance(x, _Seq) for x in a):
        s_, k, t, r, vol = a[:5]
        cp = a[5] if len(a) > 5 else 1
        q = a[6] if len(a) > 6 else 0.0
        if cp in (1, -1) and s_ > 0 and k > 0 and t >= 0 and vol >= 0 and (t == 0 or vol == 0):
            return max(cp * (s_ * math.exp(-q * t) - k * math.exp(-r * t)), 0.0)
    p = _bs_args("bs_price", a)
    if p is None:
        return None
    s_, k, t, r, _vol, cp, q, d1, d2 = p
    return cp * (s_ * math.exp(-q * t) * _ncdf(cp * d1) - k * math.exp(-r * t) * _ncdf(cp * d2))


def _bs_greeks(*a):
    """{delta, gamma, vega (per vol point), theta (per calendar day), rho (per rate point)} of bs_price."""
    p = _bs_args("bs_greeks", a)
    if p is None:
        return None
    s_, k, t, r, vol, cp, q, d1, d2 = p
    pdf = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    dq, dr, st = math.exp(-q * t), math.exp(-r * t), math.sqrt(t)
    theta = (-s_ * dq * pdf * vol / (2 * st) - cp * r * k * dr * _ncdf(cp * d2) + cp * q * s_ * dq * _ncdf(cp * d1)) / 365
    return _Multi(delta=cp * dq * _ncdf(cp * d1), gamma=dq * pdf / (s_ * vol * st), vega=s_ * dq * pdf * st / 100,
                  theta=theta, rho=cp * k * t * dr * _ncdf(cp * d2) / 100)


FUNCTIONS = {"min": _min, "max": _max, "abs": _abs, "round": _round, "avg": _avg, "sum": _sum,
             "cagr": _cagr, "pct_change": _pct_change, "ratio": _ratio, "npv": _npv, "log": _log, "exp": _exp,
             "irr": _irr, "xirr": _xirr, "wacc": _wacc, "bond_price": _bond_price, "bond_yield": _bond_yield,
             "mod_duration": _mod_duration, "convexity": _convexity, "bs_price": _bs_price, "bs_greeks": _bs_greeks}

# ------------------------------------------------------------------ series (evaluate_series)
MAX_WINDOW = 5_000              # rolling windows, lags and differences
ROLL_OPS = ("mean", "std", "min", "max", "sum")
SERIES_FUNCS = frozenset({"log", "exp", "abs", "lag", "diff", "pct_change", "rolling", "zscore", "rebase", "cumret", "corr",
                          "beta", "ols"})
_SERIES_ONLY = frozenset({"lag", "diff", "rolling", "zscore", "rebase", "cumret", "corr", "beta", "ols"})


def _window(name, v, lo=1):
    if v is None or isinstance(v, (Vec, _Seq)) or v != int(v) or not lo <= v <= MAX_WINDOW:
        raise ExprError(f"{name}(): the window is a whole number from {lo} to {MAX_WINDOW}.")
    return int(v)


def _vec(name, v):
    if not isinstance(v, Vec):
        raise ExprError(f"{name}() needs a series (a column variable).")
    return v


def _map1(v, fn):
    out = []
    for x in v:
        try:
            out.append(None if x is None else fn(x))
        except (ValueError, ZeroDivisionError, OverflowError):
            out.append(None)
    return Vec(out)


def _shift(v, k):
    return Vec([None] * k + list(v[:-k])) if k < len(v) else Vec([None] * len(v))


def _rolling(v, op, n):
    """Trailing windows of n values; a window holding a gap is None. min / max by monotonic queues, the rest by sums."""
    out = [None] * len(v)
    gaps = 0
    if op in ("min", "max"):
        q: deque = deque()
        better = (lambda a, b: a <= b) if op == "min" else (lambda a, b: a >= b)
        for i, x in enumerate(v):
            if x is None:
                gaps += 1
            else:
                while q and better(x, v[q[-1]]):
                    q.pop()
                q.append(i)
            if i >= n and v[i - n] is None:
                gaps -= 1
            while q and q[0] <= i - n:
                q.popleft()
            if i >= n - 1 and not gaps and q:
                out[i] = v[q[0]]
        return out
    anchor = next((x for x in v if x is not None), 0.0)
    s1 = s2 = 0.0
    for i, x in enumerate(v):
        if x is None:
            gaps += 1
        else:
            s1 += x - anchor
            s2 += (x - anchor) ** 2
        if i >= n:
            old = v[i - n]
            if old is None:
                gaps -= 1
            else:
                s1 -= old - anchor
                s2 -= (old - anchor) ** 2
        if i < n - 1 or gaps:
            continue
        if op == "sum":
            out[i] = s1 + n * anchor
        elif op == "mean":
            out[i] = s1 / n + anchor
        elif n > 1:
            var = (s2 - s1 * s1 / n) / (n - 1)
            out[i] = math.sqrt(var) if var > 1e-12 * max(1.0, s2 / n) else 0.0
    return out


def _pair_windows(x, y, n):
    """Per trailing window of n paired values: (n, mean x, mean y, sxx, syy, sxy) or None when it holds a gap."""
    out = []
    for i in range(len(x)):
        if i < n - 1:
            out.append(None)
            continue
        xs, ys = x[i - n + 1:i + 1], y[i - n + 1:i + 1]
        if any(a is None for a in xs) or any(b is None for b in ys):
            out.append(None)
            continue
        mx, my = sum(xs) / n, sum(ys) / n
        out.append((mx, my, sum((a - mx) ** 2 for a in xs), sum((b - my) ** 2 for b in ys),
                    sum((a - mx) * (b - my) for a, b in zip(xs, ys))))
    return out


def _ols(y, xs, fits):
    """Least squares of y on the xs with an intercept over rows where all are present: fitted values (a series) and
    {intercept, coefs, r2, n} appended to fits."""
    rows = [i for i in range(len(y)) if y[i] is not None and all(x[i] is not None for x in xs)]
    k = len(xs) + 1
    if len(rows) <= k:
        fits.append({"intercept": None, "coefs": [None] * len(xs), "r2": None, "n": len(rows)})
        return Vec([None] * len(y))
    a = [[0.0] * (k + 1) for _ in range(k)]
    for i in rows:
        z = [1.0] + [x[i] for x in xs]
        for r in range(k):
            for c in range(k):
                a[r][c] += z[r] * z[c]
            a[r][k] += z[r] * y[i]
    for col in range(k):                                        # Gauss-Jordan with partial pivoting
        piv = max(range(col, k), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            fits.append({"intercept": None, "coefs": [None] * len(xs), "r2": None, "n": len(rows),
                         "note": "The regressors are collinear."})
            return Vec([None] * len(y))
        a[col], a[piv] = a[piv], a[col]
        for r in range(k):
            if r != col:
                f = a[r][col] / a[col][col]
                for c in range(col, k + 1):
                    a[r][c] -= f * a[col][c]
    beta = [a[r][k] / a[r][r] for r in range(k)]
    fitted = [None if i not in set(rows) else beta[0] + sum(b * x[i] for b, x in zip(beta[1:], xs)) for i in range(len(y))]
    my = sum(y[i] for i in rows) / len(rows)
    sst = sum((y[i] - my) ** 2 for i in rows)
    sse = sum((y[i] - fitted[i]) ** 2 for i in rows)
    fits.append({"intercept": _tidy(beta[0]), "coefs": [_tidy(b) for b in beta[1:]],
                 "r2": _tidy(1 - sse / sst) if sst else None, "n": len(rows)})
    return Vec(fitted)


def _series_call(name, node, args, names):
    """A function given at least one series."""
    if name == "rolling":
        if len(args) != 3:
            raise ExprError("rolling() takes a series, one of mean, std, min, max, sum, and a window: rolling(x, mean, 20).")
        return Vec(_rolling(_vec("rolling", args[0]), args[1], _window("rolling", args[2], 2 if args[1] == "std" else 1)))
    if name in ("log", "exp", "abs"):
        if len(args) != 1:
            raise ExprError(f"{name}() takes one series.")
        fn = {"log": lambda x: math.log(x) if x > 0 else None, "exp": math.exp, "abs": abs}[name]
        return _map1(_vec(name, args[0]), fn)
    if name in ("lag", "diff", "pct_change"):
        if not 1 <= len(args) <= 2:
            raise ExprError(f"{name}() takes a series and optionally a number of periods: {name}(x, 1).")
        v = _vec(name, args[0])
        k = _window(name, args[1]) if len(args) == 2 else 1
        prev = _shift(v, k)
        if name == "lag":
            return prev
        if name == "diff":
            return Vec([None if a is None or b is None else a - b for a, b in zip(v, prev)])
        return Vec([None if a is None or b is None or b == 0 else (a - b) / abs(b) * 100 for a, b in zip(v, prev)])
    if name == "zscore":
        if len(args) != 2:
            raise ExprError("zscore() takes a series and a window: zscore(x, 60).")
        v = _vec("zscore", args[0])
        n = _window("zscore", args[1], 2)
        m, sd = _rolling(v, "mean", n), _rolling(v, "std", n)
        return Vec([None if x is None or a is None or not b else (x - a) / b for x, a, b in zip(v, m, sd)])
    if name == "rebase":
        if len(args) != 2 or isinstance(args[1], Vec) or args[1] is None:
            raise ExprError("rebase() takes a series and a base number: rebase(x, 100).")
        v = _vec("rebase", args[0])
        first = next((x for x in v if x is not None), None)
        if not first:
            return Vec([None] * len(v))
        return Vec([None if x is None else x / first * args[1] for x in v])
    if name == "cumret":
        if len(args) != 1:
            raise ExprError("cumret() takes one series of % returns: cumret(pct_change(x)).")
        out, level, started = [], 1.0, False
        for r in _vec("cumret", args[0]):
            if r is None:
                out.append(None if not started else (level - 1) * 100)
                continue
            started = True
            level *= 1 + r / 100
            out.append((level - 1) * 100)
        return Vec(out)
    if name in ("corr", "beta"):
        if len(args) != 3:
            raise ExprError(f"{name}() takes two series and a window: {name}(y, x, 60).")
        a, b = _vec(name, args[0]), _vec(name, args[1])
        n = _window(name, args[2], 3)
        out = []
        for w in _pair_windows(b, a, n) if name == "beta" else _pair_windows(a, b, n):
            if w is None:
                out.append(None)
                continue
            _mx, _my, sxx, syy, sxy = w
            if name == "beta":
                out.append(sxy / sxx if sxx else None)
            else:
                out.append(sxy / math.sqrt(sxx * syy) if sxx and syy else None)
        return Vec(out)
    if name == "ols":
        if len(args) < 2 or len(args) > 6:
            raise ExprError("ols() takes y and one to five regressors: ols(y, x1, x2).")
        return _ols(_vec("ols", args[0]), [_vec("ols", x) for x in args[1:]], names["__ctx"]["fits"])
    raise ExprError(f"{name}() takes numbers, not a series.")


# ------------------------------------------------------------------ the tree walk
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
            if not isinstance(node.func, ast.Name) or (node.func.id not in FUNCTIONS and node.func.id not in SERIES_FUNCS):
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
    if isinstance(v, _Multi):
        raise ExprError("bs_greeks() gives several values; use it as the whole expression.")
    return finite(v)


def _arith(op, a, b):
    if a is None or b is None:
        return None
    try:
        if isinstance(op, ast.Add):
            r = a + b
        elif isinstance(op, ast.Sub):
            r = a - b
        elif isinstance(op, ast.Mult):
            r = a * b
        elif isinstance(op, ast.Div):
            r = a / b
        else:
            r = a ** b
    except (ZeroDivisionError, OverflowError):
        return None
    return None if isinstance(r, complex) else finite(r)


def _operand(v):
    return v if isinstance(v, Vec) else _num(v)


def _eval(node, names):
    if isinstance(node, ast.Expression):
        return _eval(node.body, names)
    if isinstance(node, ast.Constant):
        return finite(node.value)
    if isinstance(node, ast.Name):
        if node.id not in names:
            raise ExprError(f"Unknown name: {node.id}.")
        v = names[node.id]
        if isinstance(v, Vec):
            return v
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float))):
            raise ExprError(f"{node.id} is not a number.")
        return finite(v) if v is not None else None
    if isinstance(node, (ast.List, ast.Tuple)):
        items = [_eval(e, names) for e in node.elts]
        if any(isinstance(i, (_Seq, Vec, _Multi)) for i in items):
            raise ExprError("Lists hold numbers only (no nested lists or series).")
        return _Seq(items)
    if isinstance(node, ast.UnaryOp):
        v = _operand(_eval(node.operand, names))
        if isinstance(v, Vec):
            return Vec([None if x is None else (-x if isinstance(node.op, ast.USub) else x) for x in v])
        if v is None:
            return None
        return -v if isinstance(node.op, ast.USub) else v
    if isinstance(node, ast.BinOp):
        a, b = _operand(_eval(node.left, names)), _operand(_eval(node.right, names))
        if isinstance(node.op, ast.Pow) and b is not None and not isinstance(b, Vec) and abs(b) > MAX_EXP:
            raise ExprError(f"Exponents are limited to {MAX_EXP} either way.")
        if isinstance(node.op, ast.Pow) and isinstance(b, Vec):
            raise ExprError("An exponent is a number, not a series.")
        if isinstance(a, Vec) or isinstance(b, Vec):
            n = len(a) if isinstance(a, Vec) else len(b)
            av = a if isinstance(a, Vec) else [a] * n
            bv = b if isinstance(b, Vec) else [b] * n
            return Vec([_arith(node.op, x, y) for x, y in zip(av, bv)])
        return _arith(node.op, a, b)
    if isinstance(node, ast.Call):
        name = node.func.id
        if name == "rolling" and len(node.args) == 3:
            sel = node.args[1]
            if not isinstance(sel, ast.Name) or sel.id not in ROLL_OPS:
                raise ExprError("rolling(): the second argument is one of mean, std, min, max, sum.")
            args = [_eval(node.args[0], names), sel.id, _eval(node.args[2], names)]
        else:
            args = [_eval(x, names) for x in node.args]
        if any(isinstance(x, _Multi) for x in args):
            raise ExprError("bs_greeks() gives several values; use it as the whole expression.")
        if name in _SERIES_ONLY or any(isinstance(x, Vec) for x in args):
            if name not in SERIES_FUNCS:
                raise ExprError(f"{name}() takes numbers, not a series.")
            return _series_call(name, node, args, names)
        try:
            r = FUNCTIONS[name](*args)
        except (ZeroDivisionError, OverflowError, ValueError) as e:
            if isinstance(e, ExprError):
                raise
            return None
        if isinstance(r, _Multi):
            return _Multi({k: finite(v) for k, v in r.items()})
        return None if r is None or isinstance(r, complex) else finite(r)
    raise ExprError(f"Not allowed in an expression: {type(node).__name__}.")


def _tidy(v):
    v = finite(v)
    return None if v is None else float(f"{v:.15g}")


def _parse(text: str):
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
    return tree


def evaluate(text: str, vars: dict[str, float | int | None] | None = None):
    """The value of `text` (see the module docstring): a finite float, None when the arithmetic has no answer, or
    {name: float | None} for a function with several results (bs_greeks)."""
    tree = _parse(text)
    names = {k: v for k, v in (vars or {}).items() if not isinstance(v, (list, tuple))}
    for k, v in (vars or {}).items():
        if isinstance(v, (list, tuple)):
            raise ExprError(f"{k} is not a number.")
    names["__ctx"] = {"fits": []}
    out = _eval(tree, names)
    if isinstance(out, _Seq):
        raise ExprError("The expression gives a list, not a number.")
    if isinstance(out, Vec):
        raise ExprError("The expression gives a series; give column variables to get a dataset.")
    if isinstance(out, _Multi):
        return {k: _tidy(v) for k, v in out.items()}
    return _tidy(out)


def evaluate_series(text: str, vars: dict, length: int) -> tuple:
    """([value or None] * length, {fits: [...]}) of `text` where list variables are aligned series of `length` values
    (numbers or None) and other variables numbers; ols() adds {intercept, coefs, r2, n} to fits."""
    tree = _parse(text)
    names: dict = {}
    has_series = False
    for k, v in (vars or {}).items():
        if isinstance(v, (list, tuple)):
            if len(v) != length:
                raise ExprError(f"Series {k} has {len(v)} values, not {length}.")
            names[k] = Vec(finite(x) for x in v)
            has_series = True
        else:
            names[k] = v
    if not has_series:
        raise ExprError("evaluate_series needs at least one series variable.")
    names["__ctx"] = {"fits": []}
    out = _eval(tree, names)
    if not isinstance(out, Vec):
        raise ExprError("This expression gives one number, not a series; use its columns inside series functions.")
    return [_tidy(v) for v in out], {"fits": names["__ctx"]["fits"]}
