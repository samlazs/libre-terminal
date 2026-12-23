"""Valuation multiples beside the ratios of a company (ratios.py), on the statements those ratios come from.

  a period's column   the close of its last day, over the latest twelve months and balance sheet that were public that day:
                      for the SEC from the day of the first filing; Yahoo Finance names no filing
                      date, so its figures count from 90 days after the period. The year or quarter that ends that day is not in
                      its own multiple: nobody knew it yet. Valuation bands reads the same day in the same way
  the first column    the latest close, over the latest statements there are

Market value = close x shares, both on today's shares: the diluted average of the latest filing public that day (SEC), or the ordinary
shares of the balance sheet (Yahoo), scaled to the share or ADR quoted where the two are not the same. A price in another currency than
the statements is turned into theirs at the rate of its day. Lines (EBITDA, free cash flow, debt) are those of the grid."""

from __future__ import annotations

import datetime as dt
import urllib.parse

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
    for r in rows:                  # its first filing, however late: as in the bands
        day = F._d(r["filed"]) if r.get("filed") else valuation.available(r["end"], None, r.get("form"), "annual" if r["end"] in st.years else "quarter")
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


class Restated:
    """The SEC states past years again without a business sold or spun off. A company that still had it on the day of a column is measured by
    the figures filed by then, one that had parted with it by those stated since: its twelve months filed by then add quarters with the
    business to quarters without, the revenue of no company."""

    def __init__(self, sym, st, revenue, rows, splits):
        import valuation
        self.sym, self.st, self.rows, self.splits = sym, st, rows or [], splits or []
        self.told, self.more, self.then_ends, self.blank = valuation.AsOf(revenue or []), None, [], []
        # only a tag that means the same revenue as the grid's can tell
        newest = next(((p, e) for e in reversed(st.ends[-4:]) for p in reversed(self.told.pts) if p[0] == e), None)
        self.known = newest is not None and self._same(newest[0][1], st.year(newest[1]).get("revenue"))

    @staticmethod
    def _same(told, now):
        return None not in (told, now) and abs(told - now) <= 0.01 * abs(now)

    def _footing(self, on, end):
        """"now": the latest quarter filed by then is as stated today, the sale was behind the company. "then": it is not, and a year earlier that
        quarter was as first filed: nothing sold in the twelve months. None: something was, in them or before the day, so the filings are of another company."""
        quarters = {}
        for r in sorted(self.rows, key=lambda r: r.get("filed") or ""):
            if r["span"] == "quarter" and r.get("filed") and F._d(r["filed"]) <= on:
                quarters.setdefault(r["end"], []).append(r["value"])
        if self._same(quarters.get(end, [None])[-1], self.st.quarter(end).get("revenue")):
            return "now"
        before = next((v for e, v in quarters.items() if F.YEAR_AGO[0] <= (F._d(end) - F._d(e)).days <= F.YEAR_AGO[1]), None)
        parted = any(end < d <= on.isoformat() for d, _ in self.splits)          # Yahoo lists a spin-off as a split: after the figures, before the price
        return "then" if before and not parted and self._same(before[0], before[-1]) else None

    def at(self, on, end, figures):
        """The figures of the twelve months to `end` that go with the market value of the day `on`."""
        import valuation
        point = self.told.at(on) if self.known else None
        if not point or point[0] != end or figures.get("revenue") is None or self._same(point[1], figures["revenue"]):
            return figures
        footing = self._footing(on, end)
        if footing == "now":
            return figures
        if footing is None:
            self.blank.append(end)
            return {**figures, "revenue": None, "operating_income": None, "da": None, "fcf": None}
        if self.more is None:
            got, err = F._attempt(valuation.sec_figures, self.sym, items=("operating_income", "da"))
            if err is not None:
                C.partial_from(err, "the figures filed before a business was sold")
            self.more = {k: valuation.AsOf((got or {}).get(k) or []) for k in ("operating_income", "da")}
        self.then_ends.append(end)
        first = {k: s.at(on) for k, s in self.more.items()}
        return {**figures, "revenue": point[1], "fcf": None, **{k: q[1] if q and q[0] == end else None for k, q in first.items()}}

    def notes(self):
        def days(ends):
            return ", ".join(sorted(set(ends)))
        return ([f"Revenue of the twelve months to {days(self.then_ends)} was stated again later without a business sold or spun off since: the multiples of those days use the revenue, "
                 "operating income and depreciation filed by then, and the free cash flow yield is left blank."] if self.then_ends else []) + \
               ([f"EV multiples, P/S and free cash flow yield over the twelve months to {days(self.blank)} are left blank: a business was sold in or near them, and the filings do not give one revenue "
                 "for the company of that day."] if self.blank else [])


def _shares(sym, st, splits, prof, price_ccy, last):
    """(share counts on today's shares of the kind quoted, the SEC's rows with filing dates, (its revenue of twelve months as filed, the rows of it), sources, scale), or a
    CompositeError that says why not."""
    import valuation

    from . import ratios as R
    revenue = [], []
    if st.provider == "sec":
        try:
            got = valuation.sec_figures(sym, items=("shares", "net_income", "revenue"))
        except valuation.SplitsUnavailable as e:
            raise C.CompositeError("Yahoo Finance's stock splits did not answer", kind=C.kind_of(e)) from None
        pts, rows, sources, revenue = got.get("shares") or [], [r for v in got["_annual"].values() for r in v], [valuation.SEC_SRC], (got.get("revenue"), got["_annual"].get("revenue"))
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
    if st.provider != "sec" and not (prof or {}).get("market_cap"):
        raise C.CompositeError(f"Yahoo Finance names no market value of {sym} just now, so whether its share count is that of the share quoted cannot be checked", kind="not_covered")
    scale = valuation._adr_scale({"shares": sorted(pts)}, prof, price_ccy, last)
    if scale != 1.0:
        if st.provider == "sec":
            raise C.CompositeError(f"the share count in the filings of {sym}, which the figures per share here are on, is not that of the share quoted", kind="not_covered")
        pts = [(e, n * scale, a) for e, n, a in pts]
    return pts, rows, revenue, sources, scale


def snapshots(sym, st, currency, ends, splits, prof):
    """{"cells": [{measure: number, None or NM}], "days": [{"price_date", "close", "figures_to"}], "price_currency", "scale", "why", "notes", "sources"}: first the
    latest close, then one for each day in `ends`. why: the reason when no share count can be used, the cells are blank then and the price is for
    the forward P/E. Raises a CompositeError when there is no price or exchange rate, or a source did not answer."""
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
    why = None
    try:
        pts, rows, (revenue, filed_revenue), sources, scale = _shares(sym, st, splits, prof, quoted, closes[-1][1])
    except C.CompositeError as e:
        if C.kind_of(e) != "not_covered":
            raise
        # a company that files quarters with the SEC has no ADR: its estimates are for the share quoted. Elsewhere that is not known
        why, pts, rows, (revenue, filed_revenue), sources, scale = str(e).rstrip("."), [], [], ([], []), [], 1.0 if st.provider == "sec" else None
    fx = None if major == currency else statement_fx.rates(major, currency, start)
    public = _public(st, rows, today)
    # Yahoo's balances count from the day their statements do; the SEC's share counts carry their own dates
    shares = valuation.AsOf(pts if st.provider == "sec" else [(e, n, public(e)) for e, n, _ in pts])
    restated = Restated(sym, st, revenue, filed_revenue, splits)
    cells, days = [], []
    for on in [today, *(F._d(e) for e in ends)]:
        last = _close(closes, on.isoformat())
        end, figures = _known(st, on, public)
        if on < today and end:
            figures = restated.at(on, end, figures)
        count, rate = shares.at(on), None if last is None else 1.0 if fx is None else fx.on(F._d(last[0]))
        cap = None if last is None or count is None or rate is None else last[1] * unit * rate * count[1]
        got = {m: None if cap is None else valuation.multiple(m, cap, figures.get) for m in MEASURES}
        cells.append({m: valuation.NM if m.startswith("ev_") and isinstance(v, float) and v < 0 else v for m, v in got.items()})       # more net cash than market value
        ev = None if None in (cap, figures.get("debt"), figures.get("cash")) else cap + figures["debt"] - figures["cash"]
        days.append({"price_date": last and last[0], "close": last and last[1], "figures_to": end, "ev": ev, "price_rate": unit * rate if rate else None})
    if why:
        return {"cells": cells, "days": days, "price_currency": quoted, "scale": scale, "why": why, "notes": [], "sources": [valuation.YAHOO_SRC, *([fx.source] if fx else [])]}
    how = "the day each was filed" if st.provider == "sec" else f"{valuation.YAHOO_LAG} days after the period, as Yahoo Finance names no filing date; years stated again since are shown as they are now"
    notes = [f"Valuation: first column at the latest close ({days[0]['price_date'] or 'none'}) over the latest twelve months. Period columns at the close of their last day over the twelve months and balance "
             f"public by then (from {how}), so not over the period's own figures, which came out later."]
    if fx is not None:
        notes.append(f"Prices in {major} are turned into {currency} at the rate of each day ({fx.name}) for the multiples.")
    if scale != 1.0:
        notes.append(f"For the multiples, share counts are scaled to the share or ADR quoted ({scale:.4g} for each ordinary share). Figures per share are per ordinary share: not to be set against the quote.")
    notes += restated.notes()
    late = [d["price_date"] for d, c in zip(days, cells) if d["price_rate"] and d["figures_to"] and all(v is None for v in c.values())]
    if late:
        notes.append(f"No multiples at {', '.join(late)}: the filings public by then give no share count.")
    return {"cells": cells, "days": days, "price_currency": quoted, "scale": scale, "why": None, "notes": notes,
            "sources": C.uniq_sources([valuation.YAHOO_SRC, *sources, *([fx.source] if fx else [])])}


THIN = 3                            # fewer analysts than this are said
FORWARD = {"forward_pe": ("P/E", "latest close / consensus diluted EPS of that fiscal year"),
           "forward_ev_sales": ("EV / Sales", "(market value today + debt - cash and equivalents of the latest balance sheet) / consensus revenue of that fiscal year")}


def forward(sym, est, worth, currency, hidden=()):
    """Today's price over Yahoo's consensus for the next fiscal years (earnings.annual_estimates): {"columns", "rows", "basis", "notes", "sources"}, or None
    without a figure. Only today's: what the consensus was in the past is not known, so there is no history of forward multiples.
    An EPS counts only when it is known to be for the share quoted: an ADR whose EPS is in the currency of the statements can be per ordinary share."""
    import valuation
    now, est_rows, notes = worth["days"][0], est["rows"], []
    major, unit = C.MINOR_UNITS.get(worth["price_currency"]) or (worth["price_currency"], 1.0)
    price = None
    if now["close"] is None or not est["eps_currency"]:
        pass
    elif est["eps_currency"] == major and (worth["scale"] == 1.0 or major != currency):
        price = now["close"] * unit
    elif est["eps_currency"] == currency and worth["scale"] == 1.0 and now["price_rate"]:
        price = now["close"] * now["price_rate"]
    elif any(r["eps"] is not None for r in est_rows):
        notes.append(f"No forward P/E: Yahoo Finance's EPS estimates of {sym} are in {est['eps_currency']} and do not say whether they are for the share or ADR quoted.")
    ev = now["ev"] if est["revenue_currency"] == currency and (now["ev"] or 0) > 0 else None
    values = {"forward_pe": [None if None in (price, r["eps"]) else valuation.NM if r["eps"] <= 0 else price / r["eps"] for r in est_rows],
              "forward_ev_sales": [None if ev is None or not r["revenue"] or r["revenue"] <= 0 else ev / r["revenue"] for r in est_rows]}
    shown = [k for k in FORWARD if k[len("forward_"):] not in hidden and any(v is not None for v in values[k])]
    if not shown:
        return {"columns": [], "rows": [], "basis": est["basis"], "notes": notes, "sources": []} if notes else None
    columns = [{"key": f"FY+{r['years_ahead']}E", "period_ending": r["end"], "eps": r["eps"], "eps_analysts": r["eps_n"], "revenue": r["revenue"], "revenue_analysts": r["revenue_n"],
                "thin": any(n is not None and n < THIN for n in (r["eps_n"], r["revenue_n"]))} for r in est_rows]
    thin = [c["key"] for c in columns if c["thin"]]
    if thin:
        notes.append(f"Forward multiples: fewer than {THIN} analysts for {' and '.join(thin)}.")
    return {"columns": columns, "basis": est["basis"], "eps_currency": est["eps_currency"], "revenue_currency": est["revenue_currency"], "notes": notes,
            "rows": [{"key": k, "label": FORWARD[k][0], "unit": "x", "formula": FORWARD[k][1], "values": [round(v, 4) if isinstance(v, float) else v for v in values[k]]} for k in shown],
            "sources": [C.src("Yahoo Finance", f"consensus estimates{f' ({est['basis']} EPS)' if est['basis'] else ''}", f"{C.YAHOO_URL}quote/{urllib.parse.quote(sym)}/analysis")]}
