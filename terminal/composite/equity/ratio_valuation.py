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

import bisect
import datetime as dt
import urllib.parse

import composite as C

from . import financials as F
from . import statement_fx

MEASURES = ("pe", "ev_ebitda", "ev_sales", "pb", "ps", "fcf_yield")
TWELVE_MONTHS = 360                 # days after a spin-off by which twelve months are all of after it
CLOSE_AGE = 7                       # days: the last close before a weekend or a holiday is that day's


def _figures(year, balance):
    """The names valuation.multiple asks for, from the lines of the grid. No free cash flow when a business sold since is in it and not in revenue."""
    def first(of, *names):
        return next((of[n] for n in names if of.get(n) is not None), None)
    return {"net_income": first(year, "ni_common", "ni"), "revenue": year.get("revenue"), "operating_income": year.get("ebit"), "da": year.get("da"), "fcf": None if year.get("cash_gone") and not year.get("cash_clean") else year.get("fcf"),
            "equity": first(balance, "common_equity", "equity"), "debt": balance.get("debt"), "no_debt": balance.get("no_debt"), "cash": balance.get("cash"),
            "split": year.get("ocf_sold") is not None}      # do the cash flows tell a business sold apart?


def _close(closes, day):
    """(day, close) of the last close up to `day`, or None."""
    got = next(((d, px) for d, px in reversed(closes) if d <= day), None)
    return got if got and px_ok(got[1]) and (F._d(day) - F._d(got[0])).days <= CLOSE_AGE else None


def twelve_months(ends, end):
    """The quarters among `ends` that make the twelve months to `end`, latest first. After a change of the fiscal year a later filing gives quarters that lap over
    those of before (FedEx: one to September 2025 between those to August and to November); one a month off is not of the row."""
    return sorted((e for e in ends if 0 <= (days := (F._d(end) - F._d(e)).days) < 300 and abs(days - round(days / 91.3) * 91.3) < 26), reverse=True)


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
        year, balance = st.year(end), st.balance(end)
        if year.get("revenue") is not None or year.get("ni") is not None:
            figures = _figures(year, balance) | {"leased": bool(balance.get("leased"))}
            told = st.filed.as_known(on.isoformat(), end, st.ebit, figures["revenue"]) if getattr(st, "filed", None) else None
            if told:            # the filings out by that day make the twelve months up on one footing
                if told["operating_income"] is None and st.ebit == "operating_income" and Restated._same(told["revenue"], figures["revenue"]):
                    told["operating_income"] = figures["operating_income"]
                figures |= told | {"told": True}
            return end, figures
    return None, {}


def sale(st, day):
    """Do the statements name net income or cash flow of a discontinued business within some two years of `day`?"""
    from . import ratios as R
    lines = [n for s in ("income", "cash") for k in ("ni_sold", "ocf_sold") for n in R.LINES[st.provider][s].get(k, ())]
    return any(C.num(r.get(n)) and abs((F._d(r["period_ending"]) - F._d(day)).days) <= 800 for part in (st.annual, st.interim) for s in ("income", "cash") for r in part[s] for n in lines)


def spun_off(splits, counts=(), st=None):
    """The days of spin-offs: Yahoo lists them among the splits, as the odd ratio that takes the business out of older prices (1.323, or 0.9535 with a reverse
    split on the same day). A split is a small fraction. A small step up that is none can be a share dividend too: that one comes again a
    year later (3% every spring) or raises the share count. What the counts do not tell yet is held to be a spin-off.
    counts: rows of the diluted share count as the SEC has them. st: Yahoo's statements, whose share counts are stated again after a share dividend and tell nothing: there
    a step of whole percents is a spin-off only beside a discontinued business."""
    def fraction(r, below):
        return any(abs(x * q - round(x * q)) <= 2e-4 * x * q for x in (r, 1 / r) if x >= 1 for q in range(1, below))

    def dividend(day, r):
        rows = sorted((c["filed"], c["end"], c["value"]) for c in counts if c.get("filed") and c["value"] > 0 and (c["span"] != "quarter" or not str(c.get("form") or "").startswith("10-K")))
        before = next((v for f, _, v in reversed(rows) if f < day), None)
        after = next((v for f, e, v in rows if f >= day and e >= day), None)
        return bool(before and after) and abs(after / before - r) < abs(after / before - 1)

    def given(day, r):
        return dividend(day, r) if st is None else abs(r * 100 - round(r * 100)) < 0.05 and not sale(st, day)

    def yearly(day, r):
        return r < 1.15 and any(1 < x < 1.15 and F.YEAR_AGO[0] <= abs((F._d(d) - F._d(day)).days) <= F.YEAR_AGO[1] for d, x in splits)
    return [d for d, r in splits or [] if r > 0 and not fraction(r, 5 if 1 < r < 1.5 else 6 if r > 1 else 11) and not (abs(r * 10 - round(r * 10)) < 1e-3 and r >= 1.5) and not (1 < r < 1.5 and (yearly(d, r) or given(d, r)))]


class Restated:
    """The SEC states past periods again without a business sold or spun off, but not all of them and not at once: a 10-Q the quarter of the year
    before, a 10-K the two years before. The statements then carry some periods with the business and others without, and a sum or a
    comparison of the two is no figure of any company. Told by the revenue of every filing: each filing stands on a footing, counted up by one on
    the first day a period was stated again, and a figure stands on that of the filings that give it. Only figures with a footing in common go
    together. None for the footings of a figure: the filings do not tell."""
    OWN = ("gross_margin", "ebitda_margin", "operating_margin", "net_margin", "fcf_margin", "efficiency", "fcf_share", "capex_revenue")        # of the period of the column
    TWELVE = ("roic", "asset_turnover", "inventory_turnover", "net_debt_ebitda", "interest_coverage")
    GROWTH = ("revenue_yoy", "ebit_yoy", "ocf_yoy", "fcf_yoy")

    def __init__(self, sym, st, revenue, rows, silent=False, gone=(), spun=(), income=()):
        """silent: the filings did not answer, so what may mix footings is taken to. gone: spin-offs of a company on Yahoo's statements, which name no
        filings: quarters of before one are not known to be stated again; the fiscal year with it and the two before it are. spun: those of a filer with the SEC.
        income: its rows of net income, which a sale leaves as it was and a change of accounting does not."""
        import valuation
        self.silent, self.gone, self.spun = silent, gone, spun
        self.sym, self.st, self.told = sym, st, valuation.AsOf(revenue or [])
        self.more, self.then_ends, self.blank, self.unsure = None, [], [], []
        self.filed = {}         # {("quarter" or "annual", period end): [(day filed, revenue)]}, oldest first
        self.income = {}
        for of, told in ((self.filed, rows), (self.income, income)):
            for r in sorted(told or [], key=lambda r: r.get("filed") or ""):
                if r.get("filed") and not str(r.get("form") or "").startswith("DEF"):       # a proxy statement has a net income of its own
                    of.setdefault((r["span"], r["end"]), []).append((r["filed"], r["value"]))
        self.starts = self._starts()
        # only a tag that means the same revenue as the grid's can tell: by the newest quarter, or year of a company without quarters
        newest = next((("quarter", e) for e in reversed(st.ends) if e not in st.years and e in st.quarters["income"] and ("quarter", e) in self.filed), None) or \
            next((("annual", e) for e in st.years if ("annual", e) in self.filed), None)
        self.tells = bool(newest) and self._same(self.filed[newest][-1][1], (st.quarter if newest[0] == "quarter" else st.year)(newest[1]).get("revenue"))
        self.known = bool(self.starts) and self.tells

    @staticmethod
    def _same(told, now):
        return None not in (told, now) and abs(told - now) <= 0.01 * abs(now)

    def _starts(self):
        """The first day of each footing after the first. Filings go on for a year to state again what an earlier footing gave; that a figure
        given on the present footing is stated again starts the next. So does a year that shrinks by another part than its quarters had: a second
        business went before the first was out of every period."""
        def part(end, by):
            pairs = []              # (before the present footing, on it)
            for (span, e), told in self.filed.items():
                if span == "quarter" and 0 < (F._d(end) - F._d(e)).days < 300:
                    old, new = ([v for d, v in told if low <= d < high] for low, high in (("", starts[-1]), (starts[-1], by)))
                    pairs += [(old[-1], new[-1])] if old and new else []
            was = sum(a for a, _ in pairs)
            return sum(b for _, b in pairs) / was if len(pairs) > 1 and was > 0 else None

        starts = []
        for day, replaced, end, left in sorted((b[0], a[0], end if span == "annual" else "", b[1] / a[1] if a[1] else 0.0) for (span, end), rows in self.filed.items() if span == "annual" or ("annual", end) not in self.filed
                                    for a, b in zip(rows, rows[1:]) if not self._same(b[1], a[1])):
            if not starts or replaced >= starts[-1] or (end and day > starts[-1] and (of := part(end, day)) is not None and abs(left - of) > 0.03):
                starts.append(day)
        return starts

    def _footing(self, day):
        return bisect.bisect_right(self.starts, day)

    def _year_on(self, span, end):
        """The day the same period of the next year was first filed: with this one beside it."""
        return next((rows[0][0] for (s, e), rows in self.filed.items() if s == span and F.YEAR_AGO[0] <= (F._d(e) - F._d(end)).days <= F.YEAR_AGO[1]), None)

    def _version(self, span, end, by=None):
        """(revenue, footings) of a period as last filed by the day `by`, or each of them."""
        rows, out = self.filed.get((span, end)) or [], []
        fourth = span == "quarter" and ("annual", end) in self.filed
        beside = None if fourth else self._year_on(span, end)
        for i, (day, value) in enumerate(rows):
            if by is not None and (day > by or (i + 1 < len(rows) and rows[i + 1][0] <= by)):
                continue
            until = beside if beside and beside > day and (i + 1 == len(rows) or beside < rows[i + 1][0]) else day      # given again, and the same
            on = set(range(self._footing(day), self._footing(until) + 1))
            if fourth:          # no filing gives it: the year less its three quarters, as they stood that day
                for s, e in [("annual", end), *(("quarter", e) for e in twelve_months([e for s, e in self.filed if s == "quarter"], end) if e != end)]:
                    on &= set().union(*(f for _, f in self._version(s, e, day)))
            out.append((value, on))
        return out

    def footings(self, span, end):
        """Those of the figure in the grid."""
        now = (self.st.year if span == "annual" else self.st.quarter)(end).get("revenue")
        fits = [on for value, on in self._version(span, end) if self._same(value, now)]
        if fits:
            return set().union(*fits)
        # a fourth quarter that is not the one the filings lead to was worked out over two footings
        return set() if span == "quarter" and end in self.st.years and ("quarter", end) in self.filed and now is not None else None

    @staticmethod
    def _common(all_of):
        told = [f for f in all_of if f is not None]
        return set.intersection(*told) if told else None

    def twelve(self, end):
        """The footings of the twelve months to `end` in the grid; empty when they cannot be added up."""
        if not self.known or end is None:
            return None
        if end in self.st.years:
            return self.footings("annual", end)
        four = twelve_months(self.st.quarters["income"], end)
        on, base = self._common([self.footings("quarter", e) for e in four]), next((e for e in four if e in self.st.years), None)
        if on == set() and base:        # a fourth quarter over two footings can still leave a sound sum: the fiscal year, plus the quarters since, less those of a year before
            year = [e for e in twelve_months(self.st.quarters["income"], base) if e != base]
            parts = [self.st.year(base).get("revenue"), self.st.quarter(base).get("revenue"), *(self.st.quarter(e).get("revenue") for e in year)]
            if len(year) == 3 and None not in parts and self._same(sum(parts[1:]), parts[0]):
                return self._common([self.footings("annual", base), *(self.footings("quarter", e) for e in {*four, *year} - {base} if (e in four) != (e in year))])
        return on

    def _spanned(self, end, days):
        """Was a business spun off in the `days` to `end`? Only for Yahoo's quarters."""
        return end is not None and end not in self.st.years and any(0 <= (F._d(end) - F._d(g)).days < days for g in self.gone)

    def _older(self, end, ago):
        """Was the year `end` stated again after a spin-off and the one before it not? A 10-K gives three years."""
        bases = {min((y for y in self.st.years if y >= g), default=None) for g in self.gone} - {None}
        return end in self.st.years and ago is not None and any((F._d(b) - F._d(end)).days < 915 < (F._d(b) - F._d(ago)).days for b in bases)

    def _parted(self, span, end, ago):
        """Was the period first filed after a spin-off, and the one it is compared with neither filed nor given again since? So after a change of the fiscal year."""
        now, was = (self.filed.get((span, e)) if e else None for e in (end, ago))
        beside = self._year_on(span, ago) if ago else None
        return bool(now and was) and any(was[-1][0] < g <= now[0][0] and (beside is None or beside < g) for g in self.spun)

    def blanks(self, end, ago, quarterly):
        """The ratios of a column that would mix footings, or that may."""
        if self.silent or self.gone:
            filed = quarterly != (end in self.st.years)         # a fiscal year, or one of the three quarters a filing gives
            year = end not in self.st.years if self.silent else self._spanned(end, TWELVE_MONTHS)
            # Yahoo's last quarter is the year, perhaps stated again, less three quarters of before
            own = not filed if self.silent else year if not quarterly else end in self.st.years and any(-TWELVE_MONTHS - 45 < (F._d(end) - F._d(g)).days < TWELVE_MONTHS for g in self.gone)
            grown = self.silent or own or self._spanned(end, TWELVE_MONTHS if quarterly else 2 * TWELVE_MONTHS) or self._older(end, ago)
            return {k for names, on in ((self.OWN, own), (self.GROWTH, grown), (self.TWELVE, year)) if on for k in names}
        parted = set(self.GROWTH) if self.tells and self._parted("quarter" if quarterly else "annual", end, ago) else set()
        if not self.known:
            return parted
        year = self.twelve(end)
        own, before = (self.footings("quarter", end), self.footings("quarter", ago) if ago else None) if quarterly else (year, self.twelve(ago))
        return {k for names, on in ((self.OWN, own), (self.GROWTH, self._common([own, before])), (self.TWELVE, year)) if on == set() for k in names} | parted

    def heavier(self, end, ago):
        """(of the balance sheet of the day, of that of a year before: the part that is a business which the twelve months to `end` leave out). A later filing takes a business out of
        past revenue and profit, not out of the balance sheet of then: its part of revenue stands for that of the assets. One held for sale is out of revenue at once and in the assets until it goes."""
        def cut(e):
            """(part of the revenue a later filing took out, the day it did)"""
            rows = self.filed.get(("annual" if e in self.st.years else "quarter", e)) or []
            return (1 - rows[-1][1] / rows[0][1], next(d for d, v in rows if self._same(v, rows[-1][1]))) if len(rows) > 1 and self._cut("annual" if e in self.st.years else "quarter", e, rows[0], rows[-1]) else (0.0, "")

        def held(e):
            return self.st.filed.apart(e) if e and getattr(self.st, "filed", None) else 0.0
        if not self.known:
            return held(end), held(ago)
        now, (before, day), on = cut(end)[0] if self.lighter("annual" if end in self.st.years else "quarter", end) else 0.0, cut(ago) if ago else (0.0, ""), self.twelve(end)
        return max(now, held(end)), max(before if on is None or not on or max(on) >= self._footing(day) else 0.0, held(ago))

    def holds(self, gone, on, end):
        """Do the figures to `end`, the latest public on the day `on`, still have a business spun off on the day `gone`? They do until a filing states a
        period again, or all twelve months are of after it. A fiscal year of Yahoo's is without it."""
        if gone > end:
            return True
        if any(gone <= s <= on.isoformat() for s in (self.starts if self.tells else [])) or (self.st.provider != "sec" and end in self.st.years):
            return False
        return (F._d(end) - F._d(gone)).days < TWELVE_MONTHS

    def lighter(self, span, end):
        """Is the revenue of the grid that of a later filing, without a business the first one had? Its cash flow statement is not stated again as a
        rule: cash flow and depreciation still have the business. Revenue is stated again for other reasons too: see _cut."""
        if end is None or not (self.known or self.silent):
            return False
        if self.silent:
            return sale(self.st, end)
        if span == "annual" and end not in self.st.years:
            # the fiscal year before and the quarters since, less those of a year before: what those are is in the footings
            base, four = max((y for y in self.st.years if y < end), default=""), twelve_months(self.st.quarters["income"], end)
            return bool(base and self.lighter("annual", base)) or any(self.lighter("quarter", e) for e in four if e > base) or \
                any(q.get("cash_gone") and q.get("ocf_sold") is None and not self.lighter("quarter", e) for e in four for q in [self.st.quarter(e)])
        rows, now = self.filed.get((span, end)), (self.st.year if span == "annual" else self.st.quarter)(end).get("revenue")
        return bool(rows) and now is not None and self._cut(span, end, rows[0], next(((d, now) for d, v in reversed(rows) if self._same(v, now)), ("", now)))        # the grid has it from elsewhere: no day

    def _cut(self, span, end, was, now):
        """Did a business leave the revenue of a period between two filings, each (day, revenue)? A sale leaves net income as it was, a change of accounting does not. Without a
        discontinued business in the statements both must tell: more than a tenth of revenue gone, and the same net income. With one, either."""
        told = self.income.get((span, end)) or []
        a = next((v for d, v in reversed(told) if d <= was[0]), None)
        b = dict(told).get(now[0], told[-1][1] if told else None)       # a quarter's revenue can be stated again before its net income is
        kept, big = None in (a, b) or abs(b - a) <= 0.05 * abs(a), now[1] < 0.9 * was[1]
        return now[1] < was[1] and not self._same(was[1], now[1]) and ((kept or big) if sale(self.st, end) else (kept and big))

    def _of(self, end):
        return self.st.quarter(end) if end in self.st.quarters["income"] else self.st.year(end)

    def _held(self, end):
        """Does the period have the income or cash flow of a business that its revenue leaves out: one held for sale, or sold in it?"""
        return bool(self._of(end).get("ni_gone") or self._of(end).get("cash_gone"))

    def _left(self, day):
        """The largest part of a period's revenue that the filing of that day left out as a business gone, or 0."""
        return max((1 - b[1] / a[1] for k, rows in self.filed.items() for a, b in zip(rows, rows[1:]) if b[0] == day and self._cut(*k, a, b)), default=0.0)

    def leaves(self, on, end):
        """Was a business gone from the quarter after `end`, over by the day `on`, when that quarter was first filed? Yahoo's list does not have every spin-off.
        "all" when a tenth of the equity went with it, as in a spin-off, and not for three quarters in a loss: then no multiple holds. "revenue" when it was sold: income and equity stay.
        None when the filing of `end` was without it already, as each 10-Q after states one more quarter again: but not for a larger part of revenue, nor while the business
        still earns in the quarter after, as one held for sale does: that one is in the price."""
        after = next((e for e in self.st.ends if e > end), None)
        first, public = (min((rows[0][0] for (_, e), rows in self.filed.items() if e == x), default=None) for x in (after, end))
        if not self.known or first is None or after > on.isoformat() or (getattr(self.st, "filed", None) and self.st.filed.held(after)):       # held for sale that day: not gone yet, and in the price
            return None
        began = self.starts[self._footing(first) - 1] if self._footing(first) else None
        beside = [(k, *([(d, v) for d, v in rows if part(d)] for part in (lambda d: d < first, lambda d: d == first))) for k, rows in self.filed.items()
                  if F.YEAR_AGO[0] <= (F._d(after) - F._d(k[1])).days <= F.YEAR_AGO[1]]
        part, (span, ago), left = max(((1 - new[-1][1] / old[-1][1], k, new[-1][1]) for k, old, new in beside if old and new and self._cut(*k, old[-1], new[-1])), default=(None, ("", ""), None))
        if part is None:
            return None
        if span == "quarter" and public and getattr(self.st, "filed", None) and self.st.filed.led_to(ago, public, left):      # a larger part of this quarter than of others, but the same business
            return None
        now = self._of(after)
        if began and public and began <= public and part < 1.5 * self._left(began) and not self._held(after):
            return None
        was, left = (self.st.balance(e).get("equity") for e in (end, after))
        fell = was - left if was and left is not None else 0.0
        return "all" if fell > 0.1 * abs(was or 0.0) and -(now.get("ni") or 0.0) < 0.75 * fell else "revenue"

    def at(self, on, end, figures):
        """The figures of the twelve months to `end` that go with the market value of the day `on`."""
        import valuation
        if self.silent and not (on >= C._today() and end in self.st.years):
            self.unsure.append(on.isoformat())
            return {**figures, "revenue": None, "operating_income": None, "da": None, "fcf": None, "mixed": True}
        if not self.known or figures.get("revenue") is None:
            return figures
        if figures.get("told"):
            if on < C._today() and self.leaves(on, end):
                self.blank.append(end)
                return {**figures, "revenue": None, "operating_income": None, "da": None, "fcf": None, "mixed": True}
            return figures
        point, grid, day = self.told.at(on), self.twelve(end), on.isoformat()
        if on < C._today() and point and point[0] == end and not self._same(point[1], figures["revenue"]):
            if grid and self._footing(day) in grid:
                return self._apart(figures, end)
            then = self._common([set().union(*(f for _, f in self._version("quarter", e, day))) for e in twelve_months([e for s, e in self.filed if s == "quarter"], end)])
            if then or end in self.st.years:
                if self.more is None:
                    got, err = F._attempt(valuation.sec_figures, self.sym, items=("operating_income", "da"))
                    if err is not None:
                        C.partial_from(err, "the figures filed before a business was sold")
                    self.more = {k: valuation.AsOf((got or {}).get(k) or []) for k in ("operating_income", "da")}
                self.then_ends.append(end)
                first = {k: s.at(on) for k, s in self.more.items()}
                return {**figures, "revenue": point[1], "fcf": None, **{k: q[1] if q and q[0] == end else None for k, q in first.items()}}
            grid = set()
        if grid == set() or (on < C._today() and self.leaves(on, end)):
            self.blank.append(end)
            return {**figures, "revenue": None, "operating_income": None, "da": None, "fcf": None, "mixed": True}
        return self._apart(figures, end)

    def earns(self, gone, end):
        """Does net income of the twelve months to `end` have that of a business spun off in them, on the day `gone`? No filing states it again without."""
        if not 0 <= (F._d(end) - F._d(gone)).days < TWELVE_MONTHS:
            return False
        year = self.st.year(end)
        sold, ni = year.get("ni_sold"), year.get("ni")
        return self.st.provider == "sec" if sold is None or ni is None else abs(sold) > 0.01 * abs(ni)

    def _apart(self, figures, end):
        """Without the cash flows of twelve months of which a quarter was stated again: the price can be of after the sale even when none of them is."""
        again = self.lighter("annual", end) or any(self.lighter("quarter", e) for e in twelve_months(self.st.quarters["income"], end))
        return {**figures, "da": None, "fcf": None, "cash_mixed": True} if again and not figures.get("split") else figures

    def notes(self):
        def days(ends):
            return ", ".join(sorted(set(ends)))
        return ([f"Revenue of the twelve months to {days(self.then_ends)} was stated again later, as after a business is sold or spun off: the multiples of those days use the revenue, "
                 "operating income and depreciation filed by then, and the free cash flow yield is left blank."] if self.then_ends else []) + \
               ([f"EV multiples, P/S and free cash flow yield over the twelve months to {days(self.blank)} are left blank: a filing around then states some periods again, as after a business is "
                 "sold or spun off, and others not."] if self.blank else []) + \
               ([f"EV multiples, P/S and free cash flow yield at {days(self.unsure)} are left blank: SEC EDGAR did not say which periods were stated again since."] if self.unsure else [])


def filed_again(sym, st, splits):
    """Restated of this company. It needs neither a price nor a share count, so the ratios can lean on it without them."""
    import valuation
    if st.provider != "sec":
        return Restated(sym, st, [], [], gone=spun_off(splits, st=st))
    got, err = F._attempt(valuation.sec_figures, sym, items=("revenue", "net_income"))
    if err is not None:
        C.partial_from(err, "the filings that state past periods again")
    rows = (got or {}).get("_annual") or {}
    return Restated(sym, st, (got or {}).get("revenue"), rows.get("revenue"), income=rows.get("net_income"), silent=err is not None and C.kind_of(err) not in ("not_covered", "input"),
                    spun=spun_off(splits))


def _shares(sym, st, splits, prof, price_ccy, last):
    """(share counts on today's shares of the kind quoted, the SEC's rows with filing dates, those of its share count, sources, scale), or a CompositeError that says why not."""
    import valuation

    from . import ratios as R
    filed = []
    if st.provider == "sec":
        try:
            got = valuation.sec_figures(sym, items=("shares", "net_income"))
        except valuation.SplitsUnavailable as e:
            raise C.CompositeError("Yahoo Finance's stock splits did not answer", kind=C.kind_of(e)) from None
        pts, rows, sources, filed = got.get("shares") or [], [r for v in got["_annual"].values() for r in v], [valuation.SEC_SRC], got["_annual"].get("shares") or []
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
    if st.provider == "sec" and any(str(r.get("form", "")).startswith(("20-F", "40-F")) for r in rows):
        adjusted, scale = valuation.quoted_shares(got, prof, price_ccy, last)
        return adjusted["shares"], rows, filed, sources, scale
    scale = valuation._adr_scale({"shares": sorted(pts)}, prof, price_ccy, last, domestic=st.provider == "sec")
    if scale != 1.0:
        if st.provider == "sec":
            raise C.CompositeError(f"the share count in the filings of {sym}, which the figures per share here are on, is not that of the share quoted", kind="not_covered")
        pts = [(e, n * scale, a) for e, n, a in pts]
    return pts, rows, filed, sources, scale


LEASED = "Debt with finance leases: the filings here do not give it without them on every day shown."
EBIT = {"ebit": "On profit before tax + interest expense: the company states no operating income.",
        "ebit_core": "On profit before tax, interest expense and gains on investments: the company states no operating income.",
        "ebit_net": "On profit before tax and net interest: the company states neither operating income nor interest expense."}
MIXED = "A filing around then states some periods again, as after a business is sold or spun off, and others not: the two do not add up to twelve months of one company."
NEEDS = {"pe": (("net_income", "net income"),), "ev_ebitda": (("debt", "debt"), ("cash", "cash"), ("operating_income", "operating income"), ("da", "all depreciation and amortization")),
         "ev_sales": (("debt", "debt"), ("cash", "cash"), ("revenue", "revenue")), "pb": (("equity", "equity"),), "ps": (("revenue", "revenue"),), "fcf_yield": (("fcf", "operating cash flow and capital expenditure"),)}


def reasons(day, last, end, count, cap, figures, parted, unlike, earned):
    """{measure: why it is blank on that day}, in plain words, for each measure that lacks something."""
    if last is None:
        whole = f"No closing price on {day}: the share was not quoted yet, or the source does not go back that far."
    elif not end:
        whole = f"No twelve months of figures were public by {day}."
    elif parted:
        whole = f"A business was spun off by {day} that the figures public that day still have: the price is without it."
    elif unlike:
        whole = "A business was spun off since, which the closes of before are adjusted for and the share counts are not."
    elif cap is None:
        whole = f"The filings public by {day} give no share count under the names read here." if count is None else f"No exchange rate for {day}."
    else:
        whole = None
    out = {}
    for m, lines in NEEDS.items():
        lack = [name for k, name in lines if figures.get(k) is None]
        if whole:
            out[m] = whole
        elif m == "pe" and earned:
            out[m] = "Net income of the twelve months still has that of a business spun off in them."
        elif lack and figures.get("held") and m not in ("pe", "pb"):
            out[m] = "A business was held for sale at the date of the latest figures public by then, which leave its revenue out: the price has it, or what it was sold for."
        elif lack and figures.get("mixed") and m not in ("pe", "pb"):
            out[m] = MIXED
        elif lack and figures.get("cash_mixed"):
            out[m] = "Cash flow and depreciation of the twelve months still have a business sold or spun off that revenue leaves out."
        elif "debt" in lack and figures.get("no_debt"):
            other = [name for name in lack if name != "debt"]
            out[m] = f"Debt left open: {figures['no_debt']}." + (f" Also missing: {', '.join(other)}." if other else "")
        elif lack:
            out[m] = f"The filings public by {day} do not give, or leave open: {', '.join(lack)}."
    return out


class Reader:
    """The multiples of one company on any day since `start`, from the figures public that day: the grid reads its columns here and Valuation bands every
    day of its chart, so the two cannot differ. Raises a CompositeError when there is no exchange rate, or a source did not answer. last: the latest close.
    why: the reason when no share count can be used: every multiple is blank then."""

    def __init__(self, sym, st, currency, splits, prof, restated, start, last):
        import valuation
        self.today, self.quoted = C._today(), (prof or {}).get("currency")
        if not self.quoted:
            raise C.CompositeError(f"Yahoo Finance did not name the currency {sym} is quoted in", kind="upstream")
        self.st, self.restated, self.why = st, restated, None
        self.major, self.unit = C.MINOR_UNITS.get(self.quoted) or (self.quoted, 1.0)
        try:
            pts, rows, counts, self.sources, self.scale = _shares(sym, st, splits, prof, self.quoted, last)
        except C.CompositeError as e:
            if C.kind_of(e) != "not_covered":
                raise
            # a company that files quarters with the SEC has no ADR: its estimates are for the share quoted. Elsewhere that is not known
            self.why, pts, rows, counts, self.sources, self.scale = str(e).rstrip("."), [], [], [], [], 1.0 if st.provider == "sec" else None
        self.fx = None if self.major == currency else statement_fx.rates(self.major, currency, start)
        self.public = _public(st, rows, self.today)
        # Yahoo's balances count from the day their statements do; the SEC's share counts carry their own dates
        pts = pts if st.provider == "sec" else [(e, n, self.public(e)) for e, n, _ in pts]
        self.shares = valuation.AsOf(pts)
        self.gone = spun_off(splits, counts) if st.provider == "sec" else restated.gone
        # the days on which the answer for a price can change: between two of them only the price moves
        old = dt.timedelta(days=valuation.MAX_AGE + 1)
        self.turns = sorted({x for e in st.ends for x in (F._d(e), self.public(e), F._d(e) + old)} | {x for e, _, day in pts for x in (day, F._d(e) + old)} | {self.today}
                            | {F._d(d) for d in (*restated.starts, *self.gone, *(r.filed for r in (st.filed.reports.values() if getattr(st, "filed", None) else ())))})
        self._read = {}

    def _figures_on(self, on):
        """(period end, figures, share count, {"parted", "unlike", "earned"}) of a day, whatever the price."""
        text, sec = on.isoformat(), self.st.provider == "sec"
        end, figures = _known(self.st, on, self.public)
        count, flags = self.shares.at(on), set()
        if end and count is not None:
            if any(d <= text and self.restated.holds(d, on, end) for d in self.gone) or (on < self.today and self.restated.leaves(on, end) == "all"):
                flags.add("parted")         # in the figures and not in the price
            elif not sec and any(d > text for d in self.gone):
                flags.add("unlike")
            else:
                figures = self.restated.at(on, end, figures)
                if any(d <= text and self.restated.earns(d, end) for d in self.gone):
                    flags.add("earned")
                    figures = {**figures, "net_income": None}
        return end, figures, count, flags

    def on(self, on, last):
        """{"end", "count", "rate", "cap", "figures", "flags"} of the day `on` with the close last: (day, price) or None."""
        turn = bisect.bisect_right(self.turns, on)
        if turn not in self._read:
            self._read[turn] = self._figures_on(on)
        end, figures, count, flags = self._read[turn]
        rate = None if last is None else 1.0 if self.fx is None else self.fx.on(F._d(last[0]))
        cap = None if last is None or count is None or rate is None else last[1] * self.unit * rate * count[1]
        flags = flags if cap is not None else set()
        if flags & {"parted", "unlike"}:
            cap = None
        elif end and cap is not None and getattr(self.st, "filed", None) and self.st.filed.held_out(end, cap) and not figures.get("mixed"):
            flags, figures = flags | {"held"}, {**figures, "revenue": None, "operating_income": None, "da": None, "fcf": None, "held": True}
        return {"end": end, "count": count, "rate": rate, "cap": cap, "figures": figures, "flags": flags}

    @staticmethod
    def multiple(measure, x):
        import valuation
        return None if x["cap"] is None else valuation.multiple(measure, x["cap"], x["figures"].get)

    @staticmethod
    def why_blank(on, last, x):
        return reasons(on.isoformat(), last, x["end"], x["count"], x["cap"], x["figures"], *(f in x["flags"] for f in ("parted", "unlike", "earned")))

    def marks(self, x):
        return {m: t for t, on, names in ((LEASED, x["figures"].get("leased"), ("ev_ebitda", "ev_sales")), (EBIT.get(self.st.ebit), self.st.ebit in EBIT, ("ev_ebitda",))) if on for m in names}


def daily(reader, closes, measure):
    """[(day, multiple, NM or None, why it is blank, mark)] for each close, oldest first, from the first day with twelve months of public figures on; the latest close is today's, as in the grid."""
    out = []
    for i, (day, px) in enumerate(closes):
        on, last = F._d(day), (day, px) if px_ok(px) else None
        if i == len(closes) - 1 and (reader.today - on).days <= CLOSE_AGE:
            on = reader.today
        x = reader.on(on, last)
        if not out and not x["end"]:
            continue
        v = reader.multiple(measure, x)
        out.append((day, v, reader.why_blank(on, last, x).get(measure) if v is None else None, reader.marks(x).get(measure)))
    return out


def snapshots(sym, st, currency, ends, splits, prof, restated):
    """{"cells": [{measure: number, None or NM}], "days": [{"price_date", "close", "figures_to"}], "price_currency", "scale", "why", "notes", "sources"}: first the
    latest close, then one for each day in `ends`. why: the reason when no share count can be used, the cells are blank then and the price is for
    the forward P/E. restated: filed_again(). Raises a CompositeError when there is no price or exchange rate, or a source did not answer."""
    import valuation
    today = C._today()
    if not (prof or {}).get("currency"):
        raise C.CompositeError(f"Yahoo Finance did not name the currency {sym} is quoted in", kind="upstream")
    start = min([F._d(e) for e in ends] + [today]) - dt.timedelta(days=CLOSE_AGE + 3)
    closes = (C.history([sym], start) or {}).get(sym) or []
    if not closes:
        raise C.CompositeError(f"Yahoo Finance returned no prices for {sym}", kind="upstream")
    reader = Reader(sym, st, currency, splits, prof, restated, start, closes[-1][1])
    why, fx, scale, quoted, major, sources = reader.why, reader.fx, reader.scale, reader.quoted, reader.major, reader.sources
    cells, days, whys, marks, on_days = [], [], [], [], {"parted": [], "unlike": [], "earned": [], "held": []}
    for on in [today, *(F._d(e) for e in ends)]:
        last = _close(closes, on.isoformat())
        x = reader.on(on, last)
        for f in x["flags"]:
            on_days[f].append(on.isoformat())
        whys.append(reader.why_blank(on, last, x))
        marks.append(reader.marks(x))
        cells.append({m: reader.multiple(m, x) for m in MEASURES})
        cap, figures = x["cap"], x["figures"]
        ev = None if None in (cap, figures.get("debt"), figures.get("cash")) else cap + figures["debt"] - figures["cash"]
        days.append({"price_date": last and last[0], "close": last and last[1], "figures_to": x["end"], "ev": ev, "price_rate": reader.unit * x["rate"] if x["rate"] else None})
    parted, unlike, earned, held = (on_days[f] for f in ("parted", "unlike", "earned", "held"))
    if why:
        return {"cells": cells, "days": days, "price_currency": quoted, "scale": scale, "why": why, "whys": whys, "marks": marks, "notes": [], "sources": [valuation.YAHOO_SRC, *([fx.source] if fx else [])]}
    how = "the day each was filed" if st.provider == "sec" else f"{valuation.YAHOO_LAG} days after the period, as Yahoo Finance names no filing date; years stated again since are shown as they are now"
    notes = [f"Valuation: first column at the latest close ({days[0]['price_date'] or 'none'}) over the latest twelve months. Period columns at the close of their last day over the twelve months and balance "
             f"public by then (from {how}), so not over the period's own figures, which came out later."]
    if fx is not None:
        notes.append(f"Prices in {major} are turned into {currency} at the rate of each day ({fx.name}) for the multiples.")
    if scale != 1.0:
        notes.append(f"For the multiples, share counts are scaled to the share or ADR quoted ({scale:.4g} for each ordinary share). Figures per share are per ordinary share: not to be set against the quote.")
    notes += restated.notes()
    if parted:
        notes.append(f"No multiples at {', '.join(parted)}: a business was spun off by then that the figures public that day still have.")
    if earned:
        notes.append(f"No P/E at {', '.join(earned)}: net income of the twelve months still has that of a business spun off in them.")
    if held:
        notes.append(f"EV multiples, P/S and free cash flow yield at {', '.join(held)} are left blank: a business held for sale is in the price and no longer in revenue.")
    if unlike:
        notes.append(f"No multiples at {', '.join(unlike)}: a business was spun off since, which Yahoo Finance's closes of before are adjusted for and its share counts are not.")
    late = [d["price_date"] for d, c, on in zip(days, cells, [today.isoformat(), *ends]) if on not in (*parted, *unlike) and d["price_rate"] and d["figures_to"] and all(v is None for v in c.values())]
    if late:
        notes.append(f"No multiples at {', '.join(late)}: the filings public by then give no share count.")
    return {"cells": cells, "days": days, "price_currency": quoted, "scale": scale, "why": None, "whys": whys, "marks": marks, "notes": notes,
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
    if est["eps_currency"] in C.MINOR_UNITS:
        eps_major, scale = C.MINOR_UNITS[est["eps_currency"]]
        est = dict(est, eps_currency=eps_major)
        est_rows = [dict(r, eps=r["eps"] * scale if r["eps"] is not None else None) for r in est_rows]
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
