"""Commodity futures term structure (/x/futures_term_structure): the shape of six Yahoo curves, one row each.

Prices are the dated contracts of the backend's curve route (bid/ask mid, else the previous settlement, each row saying which).
Front is the nearest delivery month of the contract's cycle whose last trading day has not passed, Next the one after it, 6M the
cycle month six months after the front (five or seven where six is not listed). A month the source does not quote is never
replaced by a neighbour, and a mid is never set against a settlement: the figure stays blank and the row says why.
The slope describes today's quotes. It is not a roll return.
"""

from __future__ import annotations

import datetime as dt
import urllib.parse
from typing import NamedTuple

import composite as C

QUOTE_TTL = 120             # the backend keeps a Yahoo curve as long
MID, SETTLE = "bid/ask mid", "previous close"
FAR = 6                     # months from the front to the 6M contract
MONTHS = "FGHJKMNQUVXZ"
FLAT = 0.05                 # % a year: a slope that prints as 0.0 is neither contango nor backwardation


class Root(NamedTuple):
    symbol: str
    label: str
    group: str
    cycle: str              # delivery months followed
    expiry: str             # last trading day rule (_last_trade)
    suffix: str             # Yahoo's exchange suffix
    dp: int


# Gold and copper also list every other month; those barely trade, so the active months are followed. Copper's five and gold's
# six, crude and gas monthly, soybeans' seven and coffee's five are the exchanges' own (CME Group, ICE Futures U.S.).
ROOTS = (
    Root("CL", "WTI crude", "energy", MONTHS, "crude", "NYM", 2),
    Root("NG", "Natural gas (Henry Hub)", "energy", MONTHS, "gas", "NYM", 3),
    Root("GC", "Gold", "metals", "GJMQVZ", "metal", "CMX", 2),
    Root("HG", "Copper", "metals", "HKNUZ", "metal", "CMX", 4),
    Root("ZS", "Soybeans", "agri", "FHKNQUX", "grain", "CBT", 2),
    Root("KC", "Coffee (arabica)", "agri", "HKNUZ", "coffee", "NYB", 2),
)
GROUPS = {"all": "All", "energy": "Energy", "metals": "Metals", "agri": "Agriculture"}
GROUP_OPTIONS = [{"label": v, "value": k} for k, v in GROUPS.items()]


# ---------------------------------------------------------------- delivery months and last trading days
def _session(day):
    """A day on the U.S. futures exchanges' calendar: no weekend and none of their holidays (bank-only holidays trade)."""
    from bonds import _good_friday                  # imported late: bonds.py imports composite
    if day.weekday() >= 5 or day == _good_friday(day.year):
        return False
    m, d, monday = day.month, day.day, day.weekday() == 0
    if monday and ((m in (1, 2) and 15 <= d <= 21) or (m == 5 and d >= 25) or (m == 9 and d <= 7)):
        return False                                # Martin Luther King, Presidents, Memorial and Labor Day
    if m == 11 and day.weekday() == 3 and 22 <= d <= 28:
        return False                                # Thanksgiving
    for month, date in ((1, 1), (6, 19), (7, 4), (12, 25)):
        fixed = dt.date(day.year, month, date)
        shift = 1 if fixed.weekday() == 6 else -1 if fixed.weekday() == 5 and month != 1 else 0
        if day == fixed + dt.timedelta(days=shift):
            return False
    return True


def _back(day, n):
    """The n-th session before day."""
    while n:
        day -= dt.timedelta(days=1)
        n -= _session(day)
    return day


def _first(k):
    return dt.date(k // 12, k % 12 + 1, 1)


def _last_trade(rule, k):
    """Last trading day of the contract delivering in month k (year x 12 + month - 1), by the exchange's rule."""
    if rule == "crude":                             # 3 sessions before the 25th of the month before (before the last session up to it)
        day = _first(k - 1).replace(day=25)
        return _back(day if _session(day) else _back(day, 1), 3)
    if rule == "gas":                               # 3 sessions before delivery starts
        return _back(_first(k), 3)
    if rule == "metal":                             # the third last session of the delivery month
        return _back(_first(k + 1), 3)
    if rule == "grain":                             # the session before the 15th
        return _back(_first(k).replace(day=15), 1)
    return _back(_first(k + 1), 9)                  # coffee: 8 sessions before the last one of the month


def _listed(root, day):
    """The next cycle months still trading on `day`, nearest first."""
    k = day.year * 12 + day.month - 1
    return [m for m in range(k, k + 26) if MONTHS[m % 12] in root.cycle and _last_trade(root.expiry, m) >= day]


def _legs(root, day):
    """(front, next, six months out) delivery months due on `day`; the last is None when the cycle has none within a month of it."""
    months = _listed(root, day)
    front = months[0]
    far = min((m for m in months if abs(m - front - FAR) <= 1), key=lambda m: (abs(m - front - FAR), m), default=None)
    return front, months[1], far


def _name(k):
    return _first(k).strftime("%b %Y")


def _trade_date(now=None):
    """The session a quote belongs to: the evening session from 18:00 New York is the next day's."""
    if now is None:
        from zoneinfo import ZoneInfo
        now = dt.datetime.now(ZoneInfo("America/New_York"))
    return (now + dt.timedelta(hours=6)).date()


# ---------------------------------------------------------------- quotes
def _quotes(root, day):
    """{delivery month: (price, basis)} of the backend's Yahoo curve; a row without a stated basis is not used.
    The backend drops a contract whose own request failed and does not say so. The months due on `day` are the liquid ones, so
    one that is missing makes the answer partial (and held short), never "not quoted"."""
    def run():
        out = {}
        for r in C.api(C.V5, "derivatives/futures/curve", _timeout=30, provider="yfinance", symbol=root.symbol) or []:
            when, price, basis = str(r.get("expiration") or ""), C.num(r.get("price")), r.get("basis")
            if len(when) >= 7 and when[:4].isdigit() and when[5:7].isdigit() and price is not None and price > 0 and basis in (MID, SETTLE):
                out[int(when[:4]) * 12 + int(when[5:7]) - 1] = (price, basis)
        if not out:
            raise C.CompositeError(f"Yahoo Finance sent no {root.label} contracts.", kind="upstream")
        C.note_partial([f"Yahoo Finance ({root.label} {_name(k)})" for k in _legs(root, day) if k is not None and k not in out])
        return out
    return C.cache(("futures_curve", root.symbol, day.isoformat()), QUOTE_TTL, run)


def _last_day(root, k):
    """The New York day the contract last traded, from Yahoo's chart of that contract."""
    symbol = f"{root.symbol}{MONTHS[k % 12]}{k // 12 % 100:02d}.{root.suffix}"

    def run():
        j = C.fetch(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=1d&interval=1d",
                    provider="yahoo_chart", parse="json", timeout=8)
        meta = (((j.get("chart") or {}).get("result") or [{}])[0] or {}).get("meta") or {}
        at, off = C.num(meta.get("regularMarketTime")), C.num(meta.get("gmtoffset"))
        if at is None or off is None or meta.get("symbol") != symbol:
            raise C.CompositeError(f"Yahoo Finance gave {symbol} no trade date.", kind="upstream")
        return dt.datetime.fromtimestamp(at + off, dt.timezone.utc).date().isoformat()
    return C.cache(("futures_day", symbol), QUOTE_TTL, run)


# ---------------------------------------------------------------- one row
def slope(front, far, months):
    """Price difference over the front as a simple rate, % a year: (far / front - 1) x 12 / months x 100."""
    return (far / front - 1) * 12 / months * 100


def shape(pct):
    return None if pct is None else "Flat" if abs(pct) < FLAT else "Contango" if pct > 0 else "Backwardation"


def term_row(root, quotes, day):
    front, nxt, far = _legs(root, day)
    (p1, b1), (p2, b2), (p6, b6) = (quotes.get(k) or (None, None) for k in (front, nxt, far))
    why = [f"No quote received for {_name(k)}." for k, p in ((front, p1), (nxt, p2), (far, p6)) if k is not None and p is None]
    if far is None:
        why.append("No delivery month five to seven months after the front.")
    mixed = [_name(k) for k, b in ((nxt, b2), (far, b6)) if b1 and b and b != b1]
    if mixed:
        why.append(f"{_name(front)} is a {b1}, {' and '.join(mixed)} a {SETTLE if b1 == MID else MID}: not compared.")
    spread = pct = None
    if b1 and b1 == b2:                             # one curve answer, one unit, one basis; Yahoo gives the legs no dates to match
        spread = round(p1 - p2, 6)
    if b1 and b1 == b6:
        pct = round(slope(p1, p6, far - front), 2)
    bases = {b for b in (b1, b2, b6) if b}
    price = {"decimalPlaces": root.dp}
    return {"contract": root.label, "root": root.symbol, "structure": shape(pct), "slope": pct,
            "front_month": _name(front), "front": p1, "next_month": _name(nxt), "next": p2,
            "spread": spread, "far_month": _name(far) if far is not None else None, "far": p6,
            "unit": C.FUTURES_UNITS[root.symbol + "=F"], "basis": "mixed" if len(bases) > 1 else next(iter(bases), None), "as_of": None, "note": " ".join(why) or None,
            "_fmt": {k: price for k in ("front", "next", "spread", "far")}}


# ---------------------------------------------------------------- the view
def _choice(group):
    g = str(group or "all").strip().lower()
    if g not in GROUPS:
        raise C.CompositeError(f"Choose a group: {', '.join(GROUPS)}.", kind="input", status=400)
    return [r for r in ROOTS if g in ("all", r.group)]


def futures_term_structure(group="all", now=None):
    """Front, next and six-month contract of each commodity curve, with the calendar spread and annualised slope."""
    roots = _choice(group)
    day = _trade_date(now)

    def one(root):
        try:
            quotes = _quotes(root, day)
            row = term_row(root, quotes, day)
        except C.CompositeError:                    # these six are always listed: "not found" is a failure too
            C.note_partial([f"Yahoo Finance ({root.label} curve)"])
            return None
        front = _legs(root, day)[0]
        if row["front"] is not None and quotes[front][1] == SETTLE:            # its last trade can be a session after that settlement
            row["note"] = " ".join(filter(None, [row["note"], "Yahoo Finance does not date the front's previous close."]))
        elif row["front"] is not None:
            try:
                row["as_of"] = _last_day(root, front)
            except C.CompositeError:
                C.note_partial([f"Yahoo Finance ({root.label} trade date)"])
        return row

    with C.cf.ThreadPoolExecutor(max_workers=len(roots)) as ex:
        rows = [r for r in ex.map(one, roots) if r]
    if not rows:
        raise C.CompositeError("Yahoo Finance sent no futures curves just now. Press reload in a minute.", kind="upstream")
    notes = ["Slope = (6M / front - 1) x 12 / months between the two deliveries, a simple rate: the shape of today's quotes. "
             "It is not a roll return and not a forecast.",
             "Front = the nearest delivery month still trading. Gold and copper: active months only (gold Feb, Apr, Jun, Aug, Oct, Dec; "
             "copper Mar, May, Jul, Sep, Dec).",
             "A bid/ask mid is a current, delayed quote; a previous close is the last settlement. The two are never set against each other."]
    if {"NG", "ZS"} & {r.symbol for r in roots}:
        notes.append("Natural gas and soybean curves are seasonal: six months out is another season or another crop, so the slope is not storage cost alone.")
    out = {"results": rows, "sources": static_sources("futures_term_structure", {"group": group}), "notes": notes,
           "convention": "Front - next in the row's unit (+ = front dearer). 6M slope in % a year (+ = contango)"}
    day_of = C.newest_date(r["as_of"] for r in rows)
    out.update({"as_of": day_of} if day_of else {"as_of_na": "Yahoo Finance gave these quotes no date just now."})
    return out


def static_sources(name, params=None):
    return [C.yahoo_source([r.symbol + "=F" for r in _choice((params or {}).get("group"))], "dated futures contracts, delayed quotes")]
