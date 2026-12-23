"""Valuation multiples beside the ratios of a company (ratios.py), on the statements those ratios come from.

  a period's column   the close of its last day, over the latest twelve months and balance sheet that were public that day:
                      for the SEC from the filing date or the form's deadline, whichever is earlier; Yahoo Finance names no filing
                      date, so its figures count from 90 days after the period. The year or quarter that ends that day is not in
                      its own multiple: nobody knew it yet. Valuation bands reads the same day in the same way
  the first column    the latest close, over the latest statements there are

Market value = close x shares, both on today's shares: the diluted average of the latest filing public that day (SEC), or the ordinary
shares of the balance sheet (Yahoo), scaled to the share or ADR quoted where the two are not the same. A price in another currency than
the statements is turned into theirs at the rate of its day. Lines (EBITDA, free cash flow, debt) are those of the grid."""

from __future__ import annotations

import datetime as dt

import composite as C

from . import financials as F
from . import statement_fx

MEASURES = ("pe", "ev_ebitda", "ev_sales", "pb", "ps", "fcf_yield")
CLOSE_AGE = 7                       # days: the last close before a weekend or a holiday is that day's


def _figures(year, balance):
    """The names valuation.multiple asks for, from the lines of the grid."""
    def first(of, *names):
        return next((of[n] for n in names if of.get(n) is not None), None)
    return {"net_income": first(year, "ni_common", "ni"), "revenue": year.get("revenue"), "operating_income": year.get("ebit"), "da": year.get("da"), "fcf": year.get("fcf"),
            "equity": first(balance, "common_equity", "equity"), "debt": balance.get("debt"), "cash": balance.get("cash")}


def _close(closes, day):
    """(day, close) of the last close up to `day`, or None."""
    got = next(((d, px) for d, px in reversed(closes) if d <= day), None)
    return got if got and px_ok(got[1]) and (F._d(day) - F._d(got[0])).days <= CLOSE_AGE else None


def px_ok(px):
    return C.num(px) is not None and px > 0


def _public(st, rows, today):
    """period end -> the first day its figures were public. rows: the SEC's own lines with their filing dates."""
    import valuation                # imported late: valuation.py imports composite
    seen = {}
    for r in rows:
        day = valuation.available(r["end"], r.get("filed"), r.get("form"), "annual" if r["end"] in st.years else "quarter")
        seen[r["end"]] = min(day, seen.get(r["end"], day))

    def public(end):
        if st.provider == "sec":
            day = seen.get(end) or valuation.available(end, None, "10-K" if end in st.years else "10-Q", "annual")
        else:
            day = F._d(end) + dt.timedelta(days=valuation.YAHOO_LAG)
        return min(day, today)      # what the source shows today is public today
    return public


def _known(st, on, public):
    """(period end, figures) of the latest twelve months public on the day `on`, or (None, {})."""
    import valuation
    for end in reversed(st.ends):
        if end > on.isoformat() or public(end) > on:
            continue
        if (on - F._d(end)).days > valuation.MAX_AGE:
            break
        year = st.year(end)
        if year.get("revenue") is not None or year.get("ni") is not None:
            return end, _figures(year, st.balance(end))
    return None, {}


def _shares(sym, st, splits, prof, price_ccy, last):
    """(AsOf share counts on today's shares of the kind quoted, rows with filing dates, sources), or a CompositeError that says why not."""
    import valuation

    from . import ratios as R
    if st.provider == "sec":
        got = valuation.sec_figures(sym, items=("shares", "net_income"))
        pts, rows, sources = got.get("shares") or [], [r for v in got["_annual"].values() for r in v], [valuation.SEC_SRC]
    else:
        ends = sorted((e for e, r in st.pool.items() if (C.num(r.get("ordinary_shares_number")) or 0) > 0), reverse=True)
        if ends and splits is None:
            raise C.CompositeError("Yahoo Finance's stock splits did not answer", kind="upstream")
        if ends and any(d > ends[0] and max(r, 1 / r) >= R.SPLIT for d, r in splits if r > 0):
            raise C.CompositeError(f"{sym} split its shares after the latest balance sheet", kind="not_covered")
        counts = [(e, float(st.pool[e]["ordinary_shares_number"])) for e in ends]
        factors = R.share_factors(counts, splits)
        pts = [(e, n * factors[e], F._d(e)) for e, n in reversed(counts) if factors[e]]
        rows, sources = [], []
    if not pts:
        raise C.CompositeError(f"{F.LABELS[st.provider]} gives no share count for {sym}", kind="not_covered")
    scale = valuation._adr_scale({"shares": sorted(pts)}, prof, price_ccy, last)
    if scale != 1.0:
        if st.provider == "sec":
            raise C.CompositeError(f"the share count in the filings of {sym} is not that of the share quoted", kind="not_covered")
        pts = [(e, n * scale, a) for e, n, a in pts]
    return pts, rows, sources, scale


def snapshots(sym, st, currency, ends, splits, prof):
    """{"cells": [{measure: number, None or NM}], "days": [{"price_date", "close", "figures_to"}], "price_currency", "scale", "notes", "sources"}: first the latest
    close, then one for each day in `ends`. Raises a CompositeError when there is no price, share count or exchange rate at all."""
    import valuation
    today = C._today()
    quoted = (prof or {}).get("currency")
    if not quoted:
        raise C.CompositeError(f"Yahoo Finance did not name the currency {sym} is quoted in", kind="upstream")
    major, unit = C.MINOR_UNITS.get(quoted) or (quoted, 1.0)
    start = min([F._d(e) for e in ends] + [today]) - dt.timedelta(days=CLOSE_AGE + 3)
    closes = (C.history([sym], start) or {}).get(sym) or []
    if not closes:
        raise C.CompositeError(f"Yahoo Finance returned no prices for {sym}", kind="upstream")
    pts, rows, sources, scale = _shares(sym, st, splits, prof, quoted, closes[-1][1])
    fx = None if major == currency else statement_fx.rates(major, currency, start)
    public = _public(st, rows, today)
    # Yahoo's balances count from the day their statements do; the SEC's share counts carry their own dates
    shares = valuation.AsOf(pts if st.provider == "sec" else [(e, n, public(e)) for e, n, _ in pts])
    cells, days = [], []
    for on in [today, *(F._d(e) for e in ends)]:
        last = _close(closes, on.isoformat())
        end, figures = _known(st, on, public)
        count, rate = shares.at(on), None if last is None else 1.0 if fx is None else fx.on(F._d(last[0]))
        cap = None if last is None or count is None or rate is None else last[1] * unit * rate * count[1]
        got = {m: None if cap is None else valuation.multiple(m, cap, figures.get) for m in MEASURES}
        cells.append({m: valuation.NM if m.startswith("ev_") and isinstance(v, float) and v < 0 else v for m, v in got.items()})       # more net cash than market value
        days.append({"price_date": last and last[0], "close": last and last[1], "figures_to": end, "market_cap": cap, "price_rate": unit * rate if rate else None})
    how = "their filing date, or the deadline of the form where that is earlier" if st.provider == "sec" else f"{valuation.YAHOO_LAG} days after the period, as Yahoo Finance names no filing date"
    notes = [f"Valuation: first column at the latest close ({days[0]['price_date'] or 'none'}) over the latest twelve months. Period columns at the close of their last day over the twelve months and balance "
             f"public by then (from {how}), so not over the period's own figures, which came out later."]
    if fx is not None:
        notes.append(f"Prices in {major} are turned into {currency} at the rate of each day ({fx.name}) for the multiples.")
    if scale != 1.0:
        notes.append(f"Share counts are scaled to the share or ADR quoted ({scale:.4g} quoted for each ordinary share).")
    return {"cells": cells, "days": days, "price_currency": quoted, "scale": scale, "notes": notes,
            "sources": C.uniq_sources([valuation.YAHOO_SRC, *sources, *([fx.source] if fx else [])])}
