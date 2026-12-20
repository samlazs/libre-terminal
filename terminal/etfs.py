"""ETF holdings overlap from SEC N-PORT (Stage 3 13a).

/x/etf_overlap: the latest N-PORT portfolio of each fund (backend `etf/nport_disclosure`, provider sec). Holdings are
aggregated by CUSIP/ISIN, or by normalised name only for holdings without either ID. Weight overlap sums the smaller
weight for each shared net long. Unmatched weight sums net longs with no corresponding long in the other fund.
N-PORT is quarterly and made public about 60 days after the quarter: the period end is stated, never today's portfolio.
"""

import datetime as dt
import re

import composite as C

SOURCE = C.src("SEC", "Form N-PORT portfolio holdings (quarterly, public about 60 days after the quarter end)", "https://www.sec.gov/edgar/search/")


def _ident(v, n):
    v = str(v or "").strip().upper()
    return v if len(v) == n and v.strip("0") and v not in ("N/A", "NONE") else None


def _name(v):
    s = re.sub(r"[^A-Z0-9 ]", " ", str(v or "").upper())
    s = re.sub(r"\b(INC|CORP|CORPORATION|CO|LTD|PLC|THE|SA|NV|AG)\b", " ", s)
    return " ".join(s.split()) or None


def holdings(sym):
    """(rows [{name, cusip, isin, weight %}], metadata) for one fund, kept 12 hours on disk."""
    def run():
        j = C.api_full(C.V5, "etf/nport_disclosure", provider="sec", symbol=sym, _timeout=90) or {}
        rows = j.get("results") or []
        meta = (j.get("extra") or {}).get("results_metadata") or {}
        out = [{"name": r.get("name") or r.get("title"), "cusip": _ident(r.get("cusip"), 9), "isin": _ident(r.get("isin"), 12),
                "weight": float(r["weight"]) * 100} for r in rows if isinstance(r.get("weight"), (int, float))]
        if not out:
            raise C.CompositeError(f"SEC N-PORT has no holdings for {sym} (only registered funds file it; a UIT or a non-U.S. fund does not).")
        return {"rows": out, "meta": {k: meta.get(k) for k in ("fund_name", "period_ending")}}
    return C.cached_disk(C.disk_name("nport_", sym), 12 * 3600, run)


def _portfolios(a_rows, b_rows):
    """Resolve partial identifiers from unambiguous CUSIP/ISIN pairs in either filing, then sum lots per fund."""
    by_cusip, by_isin = {}, {}

    def identify(rows):
        lots = []
        for row in rows:
            c, i = _ident(row.get("cusip"), 9), _ident(row.get("isin"), 12)
            if c and i:
                by_cusip.setdefault(c, set()).add(i)
                by_isin.setdefault(i, set()).add(c)
            lots.append((c, i, row))
        return lots

    def aggregate(lots):
        positions = {}
        for c, i, row in lots:
            if c and not i and len(by_cusip.get(c, ())) == 1:
                i = next(iter(by_cusip[c]))
            if i and not c and len(by_isin.get(i, ())) == 1:
                c = next(iter(by_isin[i]))
            # Keep both identifiers in the key so a conflict in either prevents a match.
            # Anonymous rows still count towards unmatched weight, each in its own position.
            key = (c, i) if c or i else _name(row.get("name")) or object()
            name, weight = positions.get(key, (None, 0))
            positions[key] = (name or row.get("name") or c or i, weight + row["weight"])
        # Net lots before filtering: both overlap and unmatched weight use only net longs.
        return {key: pos for key, pos in positions.items() if pos[1] >= 1e-9}

    left, right = identify(a_rows), identify(b_rows)
    return aggregate(left), aggregate(right)


def _common(left, right):
    rows = [(name, weight, right[key][1]) for key, (name, weight) in left.items() if key in right]
    rows.sort(key=lambda x: -min(x[1], x[2]))
    return rows, sum(min(a, b) for _, a, b in rows), len(rows)


def overlap(a_rows, b_rows):
    """(common [(name, weight a %, weight b %)], weight overlap %, matched count)."""
    return _common(*_portfolios(a_rows, b_rows))


def _unmatched(positions, other):
    return round(sum(weight for key, (_, weight) in positions.items() if key not in other), 3)


def _period(fund):
    try:
        return dt.date.fromisoformat(str(fund["meta"].get("period_ending")).strip()[:10])
    except ValueError:
        return None


def etf_overlap(symbol="SPY", symbol2="QQQ", **_):
    a, b = (C._syms(symbol, 1) or ["SPY"])[0], (C._syms(symbol2, 1) or ["QQQ"])[0]
    if a == b:
        raise C.CompositeError("Pick two different funds (change Fund 2 on this card).")
    C.us_only([a, b], "SEC N-PORT fund holdings")
    with C.cf.ThreadPoolExecutor(max_workers=2) as ex:
        ha, hb = ex.map(holdings, (a, b))
    left, right = _portfolios(ha["rows"], hb["rows"])
    rows, w, n = _common(left, right)

    def share(symbol, positions):
        return f"{n / len(positions) * 100:.0f}% of {symbol}'s {len(positions)}" if positions else f"{symbol} has no long holdings"

    ua, ub = _unmatched(left, right), _unmatched(right, left)
    pa, pb = _period(ha), _period(hb)
    delta = (pb - pa).days if pa and pb else None
    out = [{"name": nm, "weight_a": round(x, 3), "weight_b": round(y, 3), "overlap": round(min(x, y), 3)} for nm, x, y in rows]
    if delta is None:
        asof = f"{a} {pa or 'date unavailable'}, {b} {pb or 'date unavailable'}"
    elif delta:
        asof = f"unequal reporting dates ({a} {pa}, {b} {pb}, {b} vs {a} {delta:+d} days)"
    else:
        asof = f"as of {pa}"
    conv = (f"{a} vs {b}: weight overlap {w:.1f}% · {n} common holdings ({share(a, left)}, {share(b, right)}) · "
            f"Unmatched weight: {a} {ua:.1f}%, {b} {ub:.1f}% · SEC N-PORT {asof} "
            "(quarterly, public about 60 days after the quarter; filing date not in the feed). "
            "Net long holdings only; short and flat positions excluded. "
            "Reported weights may include cash and derivatives. Derivative weights do not measure underlying exposure.")
    res = {"results": out, "sources": [SOURCE], "convention": conv, "columns": {"weight_a": f"{a} weight", "weight_b": f"{b} weight"},
           "metadata": {"unmatched_weight_a_pct": ua, "unmatched_weight_b_pct": ub, "date_delta_days": delta}}
    as_of = C.newest_date([d.isoformat() for d in (pa, pb) if d])
    if as_of:
        res["as_of"] = as_of
    else:
        res["as_of_na"] = f"SEC N-PORT gave no portfolio date for {a} or {b}."
    return res


def static_sources(name, p):
    return [SOURCE]
