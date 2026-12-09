"""SOFR and ESTR overnight-index swap curves as rows (/x/ois_curves).

Data: V5 `cftc/ois_curve` (CFTC swap-repository prints, DTCC public dissemination): par swap rates by tenor, each tenor
priced from the freshest day it traded in depth over a 7-day window and bootstrapped to discount factors; curve_type=zero
gives the annually compounded zero rate instead. USD swaps reference SOFR, EUR swaps ESTR; a row whose benchmark is not
the one its currency names is left out with a note (never relabelled). Rates in percent as the source gives them; the
day each tenor was priced is kept (priced_on, staleness_days), and tenors last priced more than STALE_DAYS before the
curve date are named in a note rather than dropped.
"""

from __future__ import annotations

import composite as C

CURVES = {"USD": "SOFR", "EUR": "ESTR"}
CURVE_TYPES = ("par", "zero")
STALE_DAYS = 7
CFTC_URL = "https://pddata.dtcc.com/ppd/cftcdashboard"
SOURCE = C.src("CFTC", "swap-repository prints (DTCC public dissemination): SOFR and ESTR overnight index swaps, rate by tenor, "
                       "each tenor priced from its freshest day of trades over 7 days", CFTC_URL)


def static_sources(name, params=None):
    return [SOURCE]


def _currencies(currency):
    asked = [c.strip().upper() for c in str(currency or "USD,EUR").replace(";", ",").split(",") if c.strip()] or ["USD", "EUR"]
    bad = [c for c in asked if c not in CURVES]
    if bad:
        raise C.CompositeError(f"Choose USD (SOFR) or EUR (ESTR): no OIS curve here for {', '.join(bad)}.", kind="input")
    return list(dict.fromkeys(asked))


def _int(v):
    v = C.num(v)
    return int(v) if v is not None else None


def curve_rows(ccy, raw, curve_type):
    """The rows of one currency's curve from the V5 answer, (rows, notes): pure, no network."""
    want = CURVES[ccy]
    rows, other = [], set()
    for r in raw or []:
        if not isinstance(r, dict):
            continue
        bench = str(r.get("benchmark") or "").upper()
        if bench != want:
            other.add(bench or "unnamed")
            continue
        rows.append({"benchmark": want, "currency": ccy, "tenor": str(r.get("tenor") or ""), "tenor_years": C.num(r.get("tenor_years")),
                     "maturity": str(r.get("maturity_date") or "")[:10] or None, "rate": C.num(r.get("rate")), "curve_type": curve_type,
                     "trades": _int(r.get("num_trades")), "priced_on": str(r.get("as_of_date") or "")[:10] or None,
                     "staleness_days": _int(r.get("staleness_days")), "curve_date": str(r.get("date") or "")[:10] or None})
    rows.sort(key=lambda x: x["tenor_years"] if x["tenor_years"] is not None else 1e9)
    notes = [f"{ccy}: rows on another benchmark ({', '.join(sorted(other))}) left out; this curve is {want} only."] if other else []
    old = [x["tenor"] for x in rows if (x["staleness_days"] or 0) > STALE_DAYS]
    if old:
        notes.append(f"{want}: {', '.join(old)} last priced more than {STALE_DAYS} days before the curve date (see priced_on).")
    blank = [x["tenor"] for x in rows if x["rate"] is None]
    if blank:
        notes.append(f"{want}: no rate at {', '.join(blank)} (the bootstrap gave none).")
    return rows, notes


def ois_curves(currency="USD,EUR", curve_type="par", **_):
    """SOFR (USD) and ESTR (EUR) OIS curves, one row per tenor: rate in percent, tenor in years, the day it was priced."""
    ccys = _currencies(currency)
    ct = str(curve_type or "par").strip().lower()
    if ct not in CURVE_TYPES:
        raise C.CompositeError("curve_type is par or zero.", kind="input")
    rows, notes, dates = [], [], []
    for ccy in ccys:
        try:
            raw = C.cached(("ois_curve", ccy, ct), 1800, lambda c=ccy: C.api(C.V5, "cftc/ois_curve", currency=c, curve_type=ct))
        except C.CompositeError as e:
            if len(ccys) == 1:
                raise
            C.partial_from(e, f"CFTC {CURVES[ccy]} OIS curve")
            continue
        got, n = curve_rows(ccy, raw, ct)
        rows += got
        notes += n
        dates += [x["curve_date"] for x in got if x["curve_date"]]
    if not rows:
        raise C.CompositeError(f"No {' or '.join(CURVES[c] for c in ccys)} OIS prints in the CFTC swap repository just now.", kind="upstream")
    out = {"results": rows, "sources": [SOURCE],
           "convention": f"{ct} rates, percent; tenor_years ACT/365F; fixed leg ACT/360 (USD, EUR)"}
    newest = C.newest_date(dates)
    if newest:
        out["as_of"] = newest
    if notes:
        out["notes"] = notes
    return out
