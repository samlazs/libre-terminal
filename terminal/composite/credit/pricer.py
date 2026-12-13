"""/x/mbs_pricer: pass-through or two-tranche sequential-pay pool pricer (PSA prepayments, CDR defaults, loss severity).
The arithmetic is terminal/securitized_math.py; this module reads the inputs and writes the card's markdown."""

from __future__ import annotations

import composite as C
import securitized_math as SM

SOURCE = C.src("Terminal", "calculation on the inputs entered (PSA prepayment and CDR default conventions, static cash flows)", "")
PSA_ROWS = (50, 100, 200, 300, 500)
SHIFTS_BP = (-100, -50, 0, 50, 100)
CDR_COLS = (0.0, 1.0, 2.0, 5.0, 10.0)
# input -> (default, low, high, what)
LIMITS = {"wac": (6.5, 0.01, 25.0, "gross coupon (WAC), percent"), "wam": (360, 1, 480, "remaining term (WAM), months"),
          "servicing": (0.5, 0.0, 5.0, "servicing and guarantee fee, percent"), "psa": (150, 0.0, 3000.0, "prepayment speed, PSA"),
          "cdr": (0.0, 0.0, 100.0, "annual default rate (CDR), percent"), "severity": (35.0, 0.0, 100.0, "loss severity, percent"),
          "wala": (0, 0, 480, "loan age (WALA), months"), "sub_pct": (0.0, 0.0, 99.0, "Sub B share of the pool, percent"),
          "price": (100.0, 1.0, 250.0, "price per 100 of face"), "ytm": (None, -20.0, 60.0, "yield, percent (bond-equivalent)")}


def _bad(msg):
    return C.CompositeError(msg, kind="input", status=400)


def read(name, raw):
    """One input as a number within its limits (the default when blank); an input error otherwise."""
    dflt, lo, hi, what = LIMITS[name]
    s = str(raw if raw is not None else "").strip().replace(",", "").rstrip("%")
    if s == "":
        return dflt
    try:
        v = float(s)
    except ValueError:
        raise _bad(f"Enter a number for the {what} ('{s[:20]}' is not one).") from None
    if not lo <= v <= hi:
        raise _bad(f"Enter a {what} between {lo:g} and {hi:g} (got {v:g}).")
    return int(v) if name in ("wam", "wala") else v


def _f(v, fmt, dash="–"):
    return dash if v is None else fmt.format(v)


def _win(w):
    return "–" if not w else f"{w[0]}–{w[1]}"


def credit_cell(base, psa, cdr, severity, price, sub_pct):
    """(yield %, principal loss %) at `price` of the pool (sub_pct 0) or of Sub B (sub_pct > 0) for one speed and default rate."""
    pool = SM.pool_cashflows(**base, psa=psa, cdr=cdr, severity=severity)
    if sub_pct > 0:
        b = SM.tranche_cashflows(pool, sub_pct, base["wac"], base["servicing"])["B"]
        return SM.yield_at(b["cf"], price, b["face"]), sum(b["writedown"]) / b["face"] * 100.0
    return SM.yield_at([x["cf"] for x in pool], price), sum(x["loss"] for x in pool)


def mbs_pricer(wac="6.5", wam="360", servicing="0.5", psa="150", cdr="0", severity="35", price="", ytm="", sub_pct="0", wala="0", **_):
    """Price <-> yield of a mortgage / ABS pool at a PSA speed and a CDR, with WAL, duration, convexity and principal loss,
    a Senior A / Sub B split when sub_pct > 0, and PSA x yield-shift and PSA x CDR tables."""
    v = {k: read(k, raw) for k, raw in (("wac", wac), ("wam", wam), ("servicing", servicing), ("psa", psa), ("cdr", cdr),
                                         ("severity", severity), ("wala", wala), ("sub_pct", sub_pct), ("price", price), ("ytm", ytm))}
    if v["servicing"] >= v["wac"]:
        raise _bad("Enter a servicing fee below the gross coupon (WAC): the investor coupon is WAC minus servicing.")
    base = dict(wac=v["wac"], wam=v["wam"], servicing=v["servicing"], wala=v["wala"])
    a = SM.analyze(**base, psa=v["psa"], cdr=v["cdr"], severity=v["severity"], price=v["price"], ytm=v["ytm"], sub_pct=v["sub_pct"])
    pool = a["pool"]
    if pool["yield"] is None or pool["price"] is None:
        raise _bad(f"No yield solves price {v['price']:g} for these cash flows: enter another price or a yield.")
    how = f"from the yield entered ({v['ytm']:.3f}%)" if v["ytm"] is not None else f"from the price entered ({pool['price']:.3f})"
    net = v["wac"] - v["servicing"]
    tranched = v["sub_pct"] > 0
    title = "Two-tranche sequential pay (Senior A / Sub B)" if tranched else "Pass-through"
    md = [f"### {title}: {v['wac']:g}% WAC, {net:g}% net, {v['wam']} months",
          f"{v['psa']:g} PSA · {v['cdr']:g} CDR · {v['severity']:g}% severity · loan age {v['wala']} months · {how}. "
          "Price per 100 of face, bond-equivalent yield, no payment delay; duration and convexity hold cash flows fixed.", ""]
    cols = [("Pool", pool)] + [(lbl, a[k]) for k, lbl in (("A", f"Senior A ({100 - v['sub_pct']:g}%)"), ("B", f"Sub B ({v['sub_pct']:g}%)")) if k in a]
    md += ["| Measure | " + " | ".join(c[0] for c in cols) + " |", "|---|" + "---:|" * len(cols)]
    rows = [("Price (per 100 face)", "price", "{:,.3f}"), ("Yield", "yield", "{:.3f}%"), ("WAL (years)", "wal", "{:.2f}"),
            ("Principal window (months)", "window", None), ("Modified duration", "mod_duration", "{:.2f}"),
            ("Convexity", "convexity", "{:.2f}"), ("Principal loss", "loss_pct", "{:.2f}%")]
    for label, key, fmt in rows:
        md.append(f"| {label} | " + " | ".join(_win(c[1].get(key)) if fmt is None else _f(c[1].get(key), fmt) for c in cols) + " |")
    if tranched:
        md.append(f"\nCredit enhancement of Senior A: {v['sub_pct']:g}% subordination. Losses write down Sub B first; principal "
                  "pays Senior A first. Both tranches valued at the pool's price per 100 of their own face.")
    # PSA x yield shift: the pool's price
    psas = sorted(set(PSA_ROWS) | {v["psa"]})
    md += ["", f"**Pool price by prepayment speed and yield move** (yield {pool['yield']:.3f}% ± bp, {v['cdr']:g} CDR)", "",
           "| PSA | " + " | ".join(f"{s:+d} bp" for s in SHIFTS_BP) + " |", "|---:|" + "---:|" * len(SHIFTS_BP)]
    for p in psas:
        cfs = [x["cf"] for x in SM.pool_cashflows(**base, psa=p, cdr=v["cdr"], severity=v["severity"])]
        cells = [_f(SM.price_at(cfs, pool["yield"] + s / 100.0), "{:,.2f}") for s in SHIFTS_BP]
        md.append(f"| {'**' + format(p, 'g') + '**' if p == v['psa'] else format(p, 'g')} | " + " | ".join(cells) + " |")
    # PSA x CDR: yield and principal loss at the entered price, of Sub B when tranched
    who = "Sub B" if tranched and "B" in a else "Pool"
    cdrs = sorted(set(CDR_COLS) | {v["cdr"]})
    md += ["", f"**{who} yield / principal loss at price {pool['price']:,.2f}, by speed and default rate** ({v['severity']:g}% severity)", "",
           "| PSA | " + " | ".join(f"{c:g} CDR" for c in cdrs) + " |", "|---:|" + "---:|" * len(cdrs)]
    for p in psas:
        cells = []
        for c in cdrs:
            y, loss = credit_cell(base, p, c, v["severity"], pool["price"], v["sub_pct"] if who == "Sub B" else 0.0)
            cells.append(f"{_f(y, '{:.2f}%')} / {loss:.1f}%")
        md.append(f"| {'**' + format(p, 'g') + '**' if p == v['psa'] else format(p, 'g')} | " + " | ".join(cells) + " |")
    md.append("\nConstant CDR (no SDA ramp), recoveries the month a loan defaults, no servicer advances. A model of the inputs, "
              "not a market quote.")
    return {"content": "\n".join(md), "sources": [SOURCE],
            "inputs": {k: v[k] for k in ("wac", "wam", "servicing", "psa", "cdr", "severity", "wala", "sub_pct")},
            "results": [{"tranche": k, **{f: SM.finite_or_none(m.get(f), 6) for f in ("price", "yield", "wal", "mod_duration", "convexity", "loss_pct")}}
                        for k, m in (("pool", pool), ("senior_a", a.get("A")), ("sub_b", a.get("B"))) if m]}


def static_sources(name, params=None):
    return [SOURCE]
