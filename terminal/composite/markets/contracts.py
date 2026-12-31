"""The contract behind a front-month future, and that contract's own closes.

Yahoo's continuous symbols (NG=F) join one delivery month to the next: on the day the front month changes, their history sets the new
contract's price beside the old one's (2026-12-30: natural gas -10.36%, February 2.761 against January 3.080, while February itself
went from 2.766 to 2.748). A difference between two contracts is not a price move, so no change is counted over the continuous
symbol: its price says which dated contract is at the front now, and every change comes from the closes of that one contract.

The month is found by price, not by Yahoo's name for it: on 2026-12-30 PL=F was still called "Platinum Jan 27" at April's price.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from typing import NamedTuple
from zoneinfo import ZoneInfo

import composite as C

from .curves_comm import MONTHS, _session

QUARTERLY = "HMUZ"
# root: (Yahoo's exchange suffix, delivery months that trade). Metals: every month, the thin ones can be at the front for some days.
ROOTS = {
    **{r: ("NYM", MONTHS) for r in ("CL", "BZ", "NG", "RB", "HO", "TTF", "PL", "PA", "MCL", "QM", "QG")},
    **{r: ("CMX", MONTHS) for r in ("GC", "SI", "HG", "MGC", "SIL")},
    **{r: ("CBT", "HKNUZ") for r in ("ZC", "ZW", "KE", "ZO")}, "ZS": ("CBT", "FHKNQUX"), "ZM": ("CBT", "FHKNQUVZ"), "ZL": ("CBT", "FHKNQUVZ"),
    "KC": ("NYB", "HKNUZ"), "SB": ("NYB", "HKNV"), "CT": ("NYB", "HKNVZ"), "CC": ("NYB", "HKNUZ"), "OJ": ("NYB", "FHKNUX"),
    "LE": ("CME", "GJMQVZ"), "HE": ("CME", "GJKMNQVZ"), "GF": ("CME", "FHJKQUVX"),
    **{r: ("CME", QUARTERLY) for r in ("ES", "NQ", "RTY", "NKD", "MES", "MNQ", "M2K", "6E", "6J", "6B", "6C", "6A", "6S", "6N", "6M")},
    **{r: ("CBT", QUARTERLY) for r in ("YM", "MYM", "ZT", "ZF", "ZN", "TN", "ZB", "UB")},
    **{r: ("CME", MONTHS) for r in ("BTC", "ETH", "MBT", "MET")},
}
AHEAD = 5                    # delivery months looked at from this one: Brent trades two months ahead
MOST = 20                    # symbols Yahoo answers in one request
CLOSE_TO = 0.0005            # two answers a moment apart: how far the front's price may be from its contract's
NEW_YORK = ZoneInfo("America/New_York")


class Front(NamedTuple):
    contract: str | None     # Yahoo's symbol of the dated contract; None when no month has the front's price
    month: str | None        # "Feb 2027"
    closes: list             # [(session, close)] of that contract; only the last price when the contract is not known


def is_future(symbol) -> bool:
    return str(symbol or "").upper().endswith("=F")


def candidates(symbol, today):
    """[(Yahoo's symbol, "Feb 2027")] of the contracts that can be at the front on `today`, nearest first."""
    root = symbol.upper()[:-2]
    if root not in ROOTS:
        return []
    suffix, cycle = ROOTS[root]
    first, out = today.year * 12 + today.month - 1, []
    for k in range(first, first + 13):
        if MONTHS[k % 12] in cycle and (k < first + AHEAD or len(out) < 3):
            out.append((f"{root}{MONTHS[k % 12]}{k // 12 % 100:02d}.{suffix}", dt.date(k // 12, k % 12 + 1, 1).strftime("%b %Y")))
    return out


def session_day(ts):
    """The session a bar belongs to: Yahoo dates a settled bar 00:00 and the running one by its last trade; from 18:00 New York the next session trades."""
    when = dt.datetime.fromtimestamp(ts, NEW_YORK)
    day = when.date()
    if when.hour < 18:
        return day.isoformat()
    day += dt.timedelta(days=1)
    while not _session(day):
        day += dt.timedelta(days=1)
    return day.isoformat()


def bars(answer):
    """[(session, close)] of one symbol in a spark answer. A settled close is not replaced by a later trade of the same session."""
    out, settled = {}, set()
    for ts, close in zip(answer.get("timestamp") or [], answer.get("close") or [], strict=False):
        t, c = C.num(ts), C.num(close)
        if t is None or c is None:
            continue
        day = session_day(int(t))
        if day in settled:
            continue
        out[day] = c
        at = dt.datetime.fromtimestamp(int(t), NEW_YORK)
        if (at.hour, at.minute) == (0, 0):
            settled.add(day)
    return sorted(out.items())


def front(name, answers, months, known=None):
    """Which of `months` has the front's price, and its closes. Never a mix: without a match only the price is given.

    known: the contract that was at the front when Yahoo was last asked; it stands where the continuous symbol is empty for a moment
    (CT=F at the start of an evening session)."""
    own = bars(answers.get(name) or {})
    if not own:
        month = dict(months).get(known)
        ser = bars(answers.get(known) or {}) if month else []
        return Front(known, month, ser) if ser else None
    day, price = own[-1]
    found = []
    for symbol, month in months:
        ser = bars(answers.get(symbol) or {})
        close = dict(ser).get(day)
        if close is not None and price:
            found.append((abs(close / price - 1), symbol, month, ser))
    found.sort(key=lambda f: f[0])
    if not found or found[0][0] > CLOSE_TO or len(found) > 1 and found[1][0] <= 3 * found[0][0]:
        before = dict(own[:-1])                                     # two months at one price: the one the front followed the day before
        same = [f for f in found if f[0] == 0 and any(before.get(d) == c for d, c in f[3][-4:] if d < day)]
        if len(same) != 1:
            return Front(None, None, own[-1:])
        found = same
    _, symbol, month, ser = found[0]
    return Front(symbol, month, ser)


def _spark(symbols):
    url = "https://query1.finance.yahoo.com/v8/finance/spark?symbols=" + urllib.parse.quote(",".join(symbols)) + "&range=2y&interval=1d"
    return C.fetch(url, provider="yahoo_chart", parse="json", timeout=12) or {}


def read(symbols, today=None, known=None):
    """{symbol: Front} for the futures in `symbols`; a symbol Yahoo sends nothing for is left out. known: {symbol: the contract last seen there}."""
    today = today or dt.datetime.now(NEW_YORK).date()
    months = {s: candidates(s, today) for s in dict.fromkeys(symbols)}
    # a front and its months stay in one request, so that their prices are of one moment
    batches, batch = [], []
    for s, near in months.items():
        group = [s, *(c for c, _ in near)]
        if batch and len(batch) + len(group) > MOST:
            batches.append(batch)
            batch = []
        batch = batch + group
    batches += [batch] if batch else []
    answers, failed = {}, None
    with C.cf.ThreadPoolExecutor(max_workers=4) as ex:
        for job in [ex.submit(_spark, b) for b in batches]:
            try:
                answers.update(job.result())
            except C.CompositeError as e:
                failed = e
    if failed and not answers:
        raise failed
    if failed:
        C.partial_from(failed, "Yahoo Finance futures")
    out = {s: front(s, answers, near, (known or {}).get(s)) for s, near in months.items()}
    return {s: f for s, f in out.items() if f}
