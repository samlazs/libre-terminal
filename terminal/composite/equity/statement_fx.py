"""Statements shown in another currency than the one they are reported in (IAS 21 / ASC 830 translation, for reading only).

  flows (income statement, cash flow), per-share figures     the average of the daily rates over the period of the column
  balances, and the cash at the end of a period              the rate of the period's last day (or the last one before it)
  the cash at the start of a period                          the rate of the last day before the period
  share counts, rates                                        unchanged

The reported rows are never changed: convert() answers new ones. A last-twelve-months column is translated as one period of
twelve months. A column whose period has no rate is left blank and said. Rates: the ECB's daily reference rates (30 currencies
against the euro, since 1999); for a currency the ECB does not publish (TWD, SAR, CLP) Yahoo Finance's daily closes against the
dollar, for both sides, so that one column never mixes two sources."""

from __future__ import annotations

import bisect
import csv
import datetime as dt
import io
import statistics
import zipfile

import composite as C

CHOICES = ("reported", "USD", "EUR", "GBP", "JPY")
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
ECB_PAGE = "https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html"
ECB_SRC = C.src("ECB", "euro foreign exchange reference rates, daily", ECB_PAGE)
YAHOO_SRC = C.src("Yahoo Finance", "daily exchange rates against the dollar", C.YAHOO_URL)
TTL = 12 * 3600
MAX_AGE = 7                             # days: the last rate before a holiday or a weekend is good for them, not for longer
MAX_GAP = 14                            # days without a rate inside a period after which its average is not one
JUMP = 0.2                              # a close further than this from the median of the five around it is a bad tick


def _ecb():
    """{currency: [[date, units per euro], ...]} oldest first, the whole history (one file of 0.6 MB, replaced on working days)."""
    def run():
        raw = C.fetch(ECB_URL, timeout=30)
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z:
                text = z.read(z.namelist()[0]).decode("utf-8-sig")
        except (zipfile.BadZipFile, IndexError, UnicodeDecodeError) as e:
            raise C.CompositeError(f"The ECB's file of exchange rates could not be read ({type(e).__name__}).", kind="upstream") from None
        out = {}
        for r in csv.DictReader(io.StringIO(text)):
            for ccy, v in r.items():
                x = C.num(v) if ccy and len(ccy) == 3 else None
                if x is not None and x > 0:
                    out.setdefault(ccy, []).append([r["Date"], x])
        if not out.get("USD"):
            raise C.CompositeError("The ECB's file of exchange rates holds no rates.", kind="upstream")
        return {c: sorted(v) for c, v in out.items()}
    return C.cached_disk("ecb_fx_history", TTL, run)


def _clean(pts):
    """Yahoo closes without the odd tick on a wrong scale."""
    out = []
    for i, (d, v) in enumerate(pts):
        near = statistics.median(x for _, x in pts[max(0, i - 2):i + 3])
        if near > 0 and abs(v / near - 1) <= JUMP:
            out.append((d, v))
    return out


class Rates:
    """Units of one currency per unit of another, day by day, from one source."""

    def __init__(self, pts, source, name):
        self.days, self.values = [d for d, _ in pts], [v for _, v in pts]
        self.source, self.name = source, name

    def on(self, day):
        """The rate of a day, or the last one up to a week before it (weekend, holiday)."""
        i = bisect.bisect_right(self.days, day.isoformat()) - 1
        return self.values[i] if i >= 0 and (day - dt.date.fromisoformat(self.days[i])).days <= MAX_AGE else None

    def average(self, begin, end):
        """The mean of the daily rates from begin to end; None unless they cover the period."""
        i, j = bisect.bisect_left(self.days, begin.isoformat()), bisect.bisect_right(self.days, end.isoformat())
        marks = [begin] + [dt.date.fromisoformat(d) for d in self.days[i:j]] + [end]
        if i >= j or any((b - a).days > MAX_GAP for a, b in zip(marks, marks[1:])):
            return None
        return sum(self.values[i:j]) / (j - i)


def _cross(a, b):
    """[(date, b per a)] on the days both series have; a, b: [(date, units per the common base)]."""
    of = {d: v for d, v in a}
    return [(d, v / of[d]) for d, v in b if of.get(d)]


def rates(frm, to, start):
    """The daily rates that turn `frm` into `to`, back to `start`."""
    a, x = C.MINOR_UNITS.get(frm, (frm, 1))
    b, y = C.MINOR_UNITS.get(to, (to, 1))
    if a != frm or b != to:
        if a == b:
            return Rates([((start + dt.timedelta(days=i)).isoformat(), x/y)
                          for i in range((C._today() - start).days + 1)], ECB_SRC, "currency subunits")
        fx = rates(a, b, start)
        return Rates(list(zip(fx.days, [v*x/y for v in fx.values])), fx.source, fx.name)
    ecb = None
    try:
        ecb = _ecb()
    except C.CompositeError as e:
        why = f"the ECB did not answer just now ({C.kind_of(e).replace('_', ' ')})"
    else:
        # a currency the ECB stopped publishing (RUB in 2022) is not one it publishes
        newest = ecb["USD"][-1][0]
        if all(c == "EUR" or (ecb.get(c) and ecb[c][-1][0] == newest) for c in (frm, to)):
            base = [[d, 1.0] for d, _ in ecb["USD"]]
            return Rates(_cross(ecb.get(frm, base), ecb.get(to, base)), ECB_SRC, "ECB reference rates")
    syms = [c + "=X" for c in (frm, to) if c != "USD"]
    hist = C.history(syms, start - dt.timedelta(days=MAX_AGE))
    if any(not hist.get(s) for s in syms):
        raise C.CompositeError(f"No exchange rate from {frm} to {to} answered just now. Pick Reported, or press reload in a minute.", kind="upstream")
    if ecb is None:
        C.note_fallback("Yahoo Finance exchange rates", why)
    got = {c: _clean(hist[c + "=X"]) for c in (frm, to) if c != "USD"}
    base = [(d, 1.0) for d, _ in next(iter(got.values()))]
    return Rates(_cross(got.get(frm, base), got.get(to, base)), YAHOO_SRC, "Yahoo Finance closes")


def _translate(row, statement, begin, fx, frm, to, kinds):
    """One row in `to`, with the rates it used in words."""
    end = dt.date.fromisoformat(row["period_ending"])
    close = fx.on(end)
    flow = close if statement == "balance" else fx.average(begin, end) if begin else None
    opening = fx.on(begin - dt.timedelta(days=1)) if begin and statement == "cash" else None
    out = dict(row, currency=to, presentation_currency=to)
    for k, v in row.items():
        kind = kinds(k) if isinstance(v, float) else None
        rate = {"flow": flow, "opening": opening, "closing": close}.get(kind)
        if kind:
            out[k] = None if rate is None else C.num(v * rate)
    used = close if statement == "balance" else flow
    words = f"on {end}" if statement == "balance" else f"average of the daily rates {begin} to {end}"
    out["fx_note"] = f"1 {frm} = {used:.6g} {to}, {words}" if used is not None else f"no {frm}/{to} rate for this period"
    return out, used is not None


def convert(out, to, starts, kinds):
    """An answer of financials() in `to`: starts, the first day of each row's period (or None); kinds(field), how a
    line is translated: flow | opening | closing, or None for one that has no currency."""
    rows, statement = out["results"], out["statement"]
    if not out.get("currency"):
        raise C.CompositeError(f"The source does not name the currency of these figures, so they cannot be shown in {to}. Pick Reported.", kind="not_covered")
    named = [r.get("reported_currency") or out["currency"] for r in rows]
    if set(named) == {to}:
        return out
    first = min([b for b in starts if b] + [dt.date.fromisoformat(r["period_ending"]) for r in rows])
    fx = {c: rates(c, to, first) for c in dict.fromkeys(named) if c != to}
    new, blank = [], []
    for r, begin, frm in zip(rows, starts, named):
        if frm == to:
            new.append(dict(r, currency=to, presentation_currency=to))
            continue
        got, ok = _translate(r, statement, begin, fx[frm], frm, to, kinds)
        new.append(got)
        if not ok:
            blank.append(r["period_ending"])
    source = " and ".join(dict.fromkeys(x.name for x in fx.values()))
    how = "at the rate of each balance sheet date" if statement == "balance" else \
        "at the average of the daily rates of each period" + (" (cash at the start and the end: the rate of that day, so the lines no longer add up to them)" if statement == "cash" else "")
    note = f"Shown in {to}, translated from {', '.join(fx)} {how}, {source}: not figures the company reported. Growth rates include the move of the currency."
    notes = list(out.get("notes") or []) + [note] + ([f"No exchange rate for the periods to {', '.join(blank)}: left blank."] if blank else [])
    return dict(out, results=new, currency=to, notes=notes, sources=list(out["sources"]) + [x for x in C.uniq_sources([f.source for f in fx.values()]) if x not in out["sources"]],
                convention=f"{out['convention']}; shown in {to} {how}, {source}")


def static_sources(currency):
    return [ECB_SRC] if str(currency or "reported").upper() in CHOICES else []
