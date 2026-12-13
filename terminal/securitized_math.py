"""Cash flows, price and yield of a mortgage or asset-backed pool and of a two-tranche sequential-pay structure.
Standard library only; the arithmetic behind /x/mbs_pricer (composite/credit/pricer.py).

Conventions (stated on the card):
- Monthly level-pay collateral: gross rate `wac`, remaining term `wam` months, loan age `wala` months at the start.
- Prepayments: PSA (100 PSA = CPR rising 0.2% a month of loan age to 6% at month 30, then flat); SMM = 1 - (1 - CPR)^(1/12).
- Defaults: a constant annual default rate (CDR), monthly MDR = 1 - (1 - CDR)^(1/12), taken from the performing balance at
  the start of each month; a defaulted loan pays no interest, recovers (1 - severity) of its balance that same month (no
  recovery lag), and the rest is a principal loss.
- Investors receive the net coupon (wac - servicing) on the performing balance, plus all principal and recoveries.
- Price per 100 of current face, settled on a payment date (no accrued interest, no payment delay).
- Yield: bond-equivalent (semiannual) yield of the monthly cash flows: 1 + m = (1 + y/2)^(1/6).
- Duration and convexity are static: cash flows held fixed while the yield moves (no prepayment response to rates).
- Two tranches: Senior A = (1 - sub) of the pool, Sub B = sub. Principal and recoveries pay A first, then B; losses write
  down B first, then A; interest pays A first, so an interest shortfall (defaulted loans) falls on B.
"""

from __future__ import annotations

import math

PSA_RAMP_MONTHS = 30
PSA_BASE_CPR = 6.0                  # percent a year at 100 PSA from month 30 of loan age


def smm(cpr_pct: float) -> float:
    """Single monthly mortality (fraction) from an annual CPR in percent."""
    c = min(max(float(cpr_pct), 0.0), 100.0) / 100.0
    return 1.0 - (1.0 - c) ** (1.0 / 12.0)


def mdr(cdr_pct: float) -> float:
    """Monthly default rate (fraction) from an annual CDR in percent (the same conversion as SMM)."""
    return smm(cdr_pct)


def psa_cpr(age_month: int, psa: float) -> float:
    """CPR in percent for a loan in its age_month-th month (1 = first) at `psa` percent of the PSA benchmark."""
    a = max(int(age_month), 0)
    return max(float(psa), 0.0) / 100.0 * PSA_BASE_CPR * min(a, PSA_RAMP_MONTHS) / PSA_RAMP_MONTHS


def monthly_from_bey(y_pct: float) -> float | None:
    """Monthly rate from a bond-equivalent yield in percent: (1 + y/2)^(1/6) - 1; None at or below -200%."""
    base = 1.0 + float(y_pct) / 200.0
    return None if base <= 0.0 else base ** (1.0 / 6.0) - 1.0


def bey_from_monthly(m: float) -> float:
    """Bond-equivalent yield in percent from a monthly rate: 2 x ((1 + m)^6 - 1) x 100."""
    return 200.0 * ((1.0 + m) ** 6 - 1.0)


def pool_cashflows(wac, wam, servicing=0.0, psa=0.0, cdr=0.0, severity=0.0, wala=0, balance=100.0):
    """Monthly pool cash flows, one dict per month: balance (start), default, loss, sched, prepay, recovery, principal
    (sched + prepay + recovery), interest (net coupon on the performing balance), cf (interest + principal), end."""
    r = float(wac) / 1200.0
    net = (float(wac) - float(servicing)) / 1200.0
    d = mdr(cdr)
    sev = min(max(float(severity), 0.0), 100.0) / 100.0
    b = float(balance)
    out = []
    n_total = int(wam)
    for t in range(1, n_total + 1):
        if b <= 1e-12:
            break
        default = b * d
        b1 = b - default
        n = n_total - t + 1
        pmt = b1 * r / (1.0 - (1.0 + r) ** -n) if r > 0 else b1 / n
        sched = min(b1, max(0.0, pmt - b1 * r))
        prepay = (b1 - sched) * smm(psa_cpr(int(wala) + t, psa))
        recovery = default * (1.0 - sev)
        loss = default * sev
        interest = b1 * net
        principal = sched + prepay + recovery
        end = b1 - sched - prepay
        out.append({"month": t, "balance": b, "default": default, "loss": loss, "sched": sched, "prepay": prepay,
                    "recovery": recovery, "principal": principal, "interest": interest, "cf": interest + principal, "end": end})
        b = end
    return out


def tranche_cashflows(pool, sub_pct, wac, servicing=0.0, balance=100.0):
    """Split pool cash flows (pool_cashflows) into Senior A and Sub B: {"A": {...}, "B": {...}}, each with face, and per
    month lists of interest, principal, writedown and cf."""
    sub = min(max(float(sub_pct), 0.0), 100.0) / 100.0
    net = (float(wac) - float(servicing)) / 1200.0
    a, b = float(balance) * (1.0 - sub), float(balance) * sub
    res = {k: {"face": f, "interest": [], "principal": [], "writedown": [], "cf": []} for k, f in (("A", a), ("B", b))}
    for p in pool:
        avail = p["interest"]
        ia = min(a * net, avail)
        ib = min(b * net, max(0.0, avail - ia))
        wb = min(b, p["loss"])
        wa = min(a, p["loss"] - wb)
        a_left, b_left = a - wa, b - wb
        pa = min(a_left, p["principal"])
        pb = min(b_left, p["principal"] - pa)
        for k, i, pr, w in (("A", ia, pa, wa), ("B", ib, pb, wb)):
            res[k]["interest"].append(i)
            res[k]["principal"].append(pr)
            res[k]["writedown"].append(w)
            res[k]["cf"].append(i + pr)
        a, b = a_left - pa, b_left - pb
    return res


def price_at(cfs, y_pct, face=100.0):
    """Price per 100 of face of monthly cash flows (month 1 first) at a bond-equivalent yield in percent."""
    if not face:
        return None
    m = monthly_from_bey(y_pct)
    if m is None or m <= -1.0:
        return None
    try:
        pv = sum(cf / (1.0 + m) ** t for t, cf in enumerate(cfs, start=1))
    except OverflowError:
        return None
    return pv / float(face) * 100.0 if math.isfinite(pv) else None


def yield_at(cfs, price, face=100.0):
    """Bond-equivalent yield in percent that prices the cash flows at `price` per 100 of face; None when none does."""
    if not face or not cfs or not any(c > 0 for c in cfs):
        return None
    target = float(price) * float(face) / 100.0

    def pv(m):
        try:
            v = sum(cf / (1.0 + m) ** t for t, cf in enumerate(cfs, start=1))
        except OverflowError:
            return math.inf
        return v if math.isfinite(v) else math.inf

    hi = 0.5                                  # monthly rate: about +1,600% bond-equivalent
    f_hi = pv(hi) - target
    lo, f_lo = None, None
    for cand in (-0.09, -0.20, -0.35, -0.50):  # widen down to ~-99.7% BEY for severely written-down tranches
        f_c = pv(cand) - target
        if not math.isfinite(f_c):
            continue
        lo, f_lo = cand, f_c
        if f_lo * f_hi <= 0:
            break
    if lo is None or f_lo * f_hi > 0:
        return None
    for _ in range(200):
        mid = (lo + hi) / 2.0
        f_mid = pv(mid) - target
        if abs(f_mid) < 1e-11 or hi - lo < 1e-14:
            break
        if (f_mid > 0) == (f_lo > 0):
            lo, f_lo = mid, f_mid
        else:
            hi = mid
    return bey_from_monthly((lo + hi) / 2.0)


def wal(principal):
    """Weighted-average life in years of monthly principal flows (losses are not principal received); None without any."""
    tot = sum(principal)
    if tot <= 1e-12:
        return None
    return sum(t * p for t, p in enumerate(principal, start=1)) / tot / 12.0


def risk(cfs, y_pct, face=100.0, bump_bp=1.0):
    """Static modified duration (years) and convexity at a bond-equivalent yield, by central differences of +/- bump_bp."""
    h = bump_bp / 100.0                        # in yield percent
    p0, up, dn = price_at(cfs, y_pct, face), price_at(cfs, y_pct + h, face), price_at(cfs, y_pct - h, face)
    if not p0 or up is None or dn is None:
        return {"mod_duration": None, "convexity": None}
    dy = h / 100.0                             # as a fraction
    return {"mod_duration": (dn - up) / (2.0 * p0 * dy), "convexity": (up + dn - 2.0 * p0) / (p0 * dy * dy)}


def window(principal):
    """(first, last) month with principal received, or None."""
    months = [t for t, p in enumerate(principal, start=1) if p > 1e-9]
    return (months[0], months[-1]) if months else None


def analyze(wac, wam, servicing=0.0, psa=0.0, cdr=0.0, severity=0.0, wala=0, price=None, ytm=None, sub_pct=0.0):
    """Everything the pricer shows for one scenario: pool (and tranche) price, yield, WAL, duration, convexity, loss.
    Exactly one of price / ytm drives the pool; tranches are valued at the same price per 100 of their face."""
    pool = pool_cashflows(wac, wam, servicing, psa, cdr, severity, wala)
    cfs = [p["cf"] for p in pool]
    if ytm is not None:
        y = float(ytm)
        px = price_at(cfs, y)
    else:
        px = float(price if price is not None else 100.0)
        y = yield_at(cfs, px)
    out = {"pool": {"face": 100.0, "price": px, "yield": y, "wal": wal([p["principal"] for p in pool]),
                    "loss_pct": sum(p["loss"] for p in pool), "window": window([p["principal"] for p in pool]),
                    **(risk(cfs, y) if y is not None else {"mod_duration": None, "convexity": None})},
           "months": len(pool)}
    if float(sub_pct or 0) > 0:
        tr = tranche_cashflows(pool, sub_pct, wac, servicing)
        for k in ("A", "B"):
            t = tr[k]
            if t["face"] <= 1e-12:
                continue
            ty = yield_at(t["cf"], px, t["face"]) if px is not None else None
            out[k] = {"face": t["face"], "price": px, "yield": ty, "wal": wal(t["principal"]),
                      "loss_pct": sum(t["writedown"]) / t["face"] * 100.0, "window": window(t["principal"]),
                      **(risk(t["cf"], ty, t["face"]) if ty is not None else {"mod_duration": None, "convexity": None})}
    return out


def finite_or_none(v, nd=None):
    """A finite float (rounded to nd places) or None."""
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return round(float(v), nd) if nd is not None else float(v)
