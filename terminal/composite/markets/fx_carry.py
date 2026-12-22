"""What a currency's forwards pay to hold it against the dollar, annualized: /x/fx_carry.

carry = -(F - S) / F x basis / days   for a pair quoted in dollars per unit (EUR/USD, GBP/USD, AUD/USD, NZD/USD)
        +(F - S) / F x basis / days   for a pair quoted in units per dollar (USD/JPY, USD/CHF, USD/CAD, USD/MXN)

Positive: holding the currency through the forward earns that much a year if spot does not move. basis is the currency's own
money-market year (365 for GBP, CAD, AUD and NZD, 360 for the others); days run from the pair's spot date to the forward's.

F and its dates are deliverable forwards reported to the swap data repository under CFTC rules (V5 `cftc/fx_forward_trades`),
the last DAYS weekdays with a published file. Forward points are a few tenths of a percent, less than spot moves in a day, so
a day's median forward against a day's median spot is mostly noise. Each trade is set against spot at its own minute instead:
the Yahoo Finance 5-minute price, moved by the median gap between the repository's own spot-dated trades and that price.
The figure shown is the median trade's own, so spot, forward and days on a row give back its carry.

OIS-implied carry: the same formula on the forward that covered interest parity gives from the two currencies' overnight index
swaps of the same term (V5 `cftc/ois_curve`). Blank without a swap of that term: an overnight fixing never stands in for it."""

from __future__ import annotations

import bisect
import datetime as dt
import math
import statistics
from typing import NamedTuple
from zoneinfo import ZoneInfo

import composite as C


class Ccy(NamedTuple):
    name: str
    symbol: str             # Yahoo Finance
    direct: bool            # quoted in dollars per unit
    basis: int              # days in the currency's money-market year
    ois: str = ""           # overnight index of its swaps, "" where the backend has no 1- and 3-month swaps for it
    lag: int = 2            # business days from trade to spot date


CCYS = {
    "EUR": Ccy("Euro", "EURUSD=X", True, 360, "ESTR"),
    "GBP": Ccy("British pound", "GBPUSD=X", True, 365, "SONIA"),
    "AUD": Ccy("Australian dollar", "AUDUSD=X", True, 365),
    "NZD": Ccy("New Zealand dollar", "NZDUSD=X", True, 365),
    "JPY": Ccy("Japanese yen", "JPY=X", False, 360, "TONA"),
    "CHF": Ccy("Swiss franc", "CHF=X", False, 360),
    "CAD": Ccy("Canadian dollar", "CAD=X", False, 365, "CORRA", 1),
    "MXN": Ccy("Mexican peso", "MXN=X", False, 360),
}
OIS_BASIS = {"USD": 360, "EUR": 360, "GBP": 365, "JPY": 365, "CAD": 365}       # year of the swap's own rate (TONA is ACT/365F)
TENORS = {"3M": (80, 100), "1M": (25, 36)}      # days from spot date to the forward's date that count as that term
TENOR_OPTIONS = [{"label": k, "value": k} for k in TENORS]
DAYS = 5                    # weekdays of trades pooled
MIN_TRADES = 3              # distinct trades below which a figure is left blank
MIN_USD = 100_000           # smaller prints are retail and rounded
MAX_CARRY = 30.0            # percent a year: a print beyond it is at an old or mistyped rate
SPOT_GAP = 0.01             # a spot-dated trade further than this from the market is not at market
NEW_YORK = ZoneInfo("America/New_York")
BAR_SECONDS = 600           # the 5-minute price must have begun at most this long before the trade
CFTC_SRC = C.src("CFTC", "Swap data repository (DTCC public dissemination): deliverable FX forwards", "https://pddata.dtcc.com/ppd/cftcdashboard")
YAHOO_SRC = C.src("Yahoo Finance", "5-minute spot prices", "https://finance.yahoo.com/currencies/")
OIS_SRC = C.src("CFTC", "Overnight index swaps by term, for the OIS-implied carry", "https://pddata.dtcc.com/ppd/cftcdashboard")


def static_sources(name, params=None):
    return [CFTC_SRC, YAHOO_SRC, OIS_SRC]


def carry_pct(spot, forward, days, ccy):
    """Annualized carry of holding the currency against the dollar, percent."""
    c = CCYS[ccy]
    return (-1 if c.direct else 1) * (forward - spot) / forward * c.basis / days * 100


def parity_forward(spot, days, ccy, r_usd, r_ccy):
    """The forward covered interest parity gives from two simple rates in percent, in the pair's own quote."""
    usd, own = 1 + r_usd / 100 * days / OIS_BASIS["USD"], 1 + r_ccy / 100 * days / OIS_BASIS[ccy]
    return spot * usd / own if CCYS[ccy].direct else spot * own / usd


def spot_date(at, lag):
    """The day a spot trade struck at `at` settles: `lag` weekdays after its trade date, over Christmas Day and New Year's Day too.
    The market's day ends at 17:00 in New York: a trade after that, or on a Sunday evening, belongs to the next weekday."""
    ny = at.astimezone(NEW_YORK)
    day = ny.date() + dt.timedelta(days=ny.hour >= 17)
    while day.weekday() > 4:
        day += dt.timedelta(days=1)
    while lag:
        day += dt.timedelta(days=1)
        if day.weekday() < 5 and (day.month, day.day) not in ((12, 25), (1, 1)):
            lag -= 1
    return day


def read_trades(rows):
    """Forward prints -> {currency: [[execution time, settlement date, rate in the pair's own quote]]}, one per distinct trade.

    One order split over several accounts is reported once an account, at one rate: same day, same date, same rate is one trade."""
    out, seen = {}, set()
    for r in rows:
        legs = {str(r.get(f"notional_currency_{i}") or ""): C.num(r.get(f"notional_{i}")) for i in (1, 2)}
        ccy = next((k for k in legs if k in CCYS), None)
        if ccy is None or set(legs) != {ccy, "USD"} or r.get("product_type") != "Forward" or r.get("action_type") != "NEWT" or r.get("event_type") != "TRAD":
            continue
        own, usd, stated = legs[ccy], legs["USD"], C.num(r.get("exchange_rate"))
        if not own or own <= 0 or not usd or usd < MIN_USD or not stated or stated <= 0:
            continue
        paid = usd / own if CCYS[ccy].direct else own / usd
        rate = min((stated, 1 / stated), key=lambda v: abs(math.log(v / paid)))      # reported either way round
        when, due = str(r.get("execution_timestamp") or ""), str(r.get("expiration_date") or "")[:10]
        key = (ccy, when[:10], due, round(rate, 6))
        if abs(math.log(rate / paid)) > 0.002 or key in seen:
            continue
        try:
            dt.date.fromisoformat(due)
            at = dt.datetime.fromisoformat(when.replace("Z", "+00:00"))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        seen.add(key)
        out.setdefault(ccy, []).append([at.isoformat(), due, rate])
    return out


def read_bars(j):
    """A Yahoo chart answer -> ([bar start, epoch seconds], [close])."""
    try:
        r = j["chart"]["result"][0]
        bars = [(int(t), C.num(p)) for t, p in zip(r["timestamp"], r["indicators"]["quote"][0]["close"])]
    except (KeyError, IndexError, TypeError, ValueError):
        raise C.CompositeError("Yahoo Finance's 5-minute prices could not be read.", kind="upstream") from None
    bars = [(t, p) for t, p in bars if p is not None and p > 0]
    return [t for t, _ in bars], [p for _, p in bars]


def priced(trades, bars, ccy):
    """[(trade day, days from spot date, forward, spot at that minute)], and the number of spot-dated trades behind that spot.

    None of them when fewer than MIN_TRADES spot-dated trades say where the repository's spot stands against the price."""
    times, closes = bars
    got, gaps = [], []
    for when, due, rate in trades:
        at = dt.datetime.fromisoformat(when)
        i = bisect.bisect_right(times, at.timestamp()) - 1
        if i < 0 or at.timestamp() - times[i] > BAR_SECONDS:
            continue
        days = (dt.date.fromisoformat(due) - spot_date(at, CCYS[ccy].lag)).days
        if days <= 0:
            if abs(rate / closes[i] - 1) <= SPOT_GAP:
                gaps.append(rate / closes[i] - 1)
        else:
            got.append((at.date().isoformat(), days, rate, closes[i]))
    if len(gaps) < MIN_TRADES:
        return [], len(gaps)
    shift = 1 + statistics.median(gaps)
    return [(d, n, f, s * shift) for d, n, f, s in got], len(gaps)


def term(points, ccy, tenor):
    """The median trade of a term: {carry, low, high (the middle half of the trades), spot, forward, days, trades, trade_date}.
    Only the count when there are fewer than MIN_TRADES."""
    lo, hi = TENORS[tenor]
    got = sorted((carry_pct(round(s, 6), round(f, 6), n, ccy), d, n, round(f, 6), round(s, 6)) for d, n, f, s in points if lo <= n <= hi)
    got = [g for g in got if abs(g[0]) <= MAX_CARRY]
    n = len(got)
    if n < MIN_TRADES:
        return {"trades": n}
    carry, _, days, forward, spot = got[(n - 1) // 2]
    return {"carry": round(carry, 2) + 0.0, "low": round(got[n // 4][0], 2) + 0.0, "high": round(got[n - 1 - n // 4][0], 2) + 0.0, "spot": spot,
            "forward": forward, "days": days, "trades": n, "trade_date": max(g[1] for g in got)}


def _weekdays(today):
    """The last DAYS weekdays before `today`: the repository's file for a day is published after that day ends (UTC)."""
    out, d = [], today
    while len(out) < DAYS:
        d -= dt.timedelta(days=1)
        if d.weekday() < 5:
            out.append(d.isoformat())
    return out


def _day(day):
    """One day's trades; {} on a day without a file (a holiday, or yesterday's not out yet)."""
    def load():
        try:
            rows = C.api(C.V5, "cftc/fx_forward_trades", date=day, action_type="NEWT", product_type="Forward")
        except C.CompositeError as e:
            if "no ppd file" in str(e).lower() or C.kind_of(e) == "not_covered":
                return {}
            raise
        return read_trades(rows)
    try:
        return C.cached(("fx_forwards", day), 3 * 3600, load)
    except C.CompositeError as e:
        C.partial_from(e, f"CFTC forwards of {day}")
        return e


def _bars(ccy, first, last):
    start = int(dt.datetime.fromisoformat(first + "T00:00:00+00:00").timestamp())
    end = int(dt.datetime.fromisoformat(last + "T00:00:00+00:00").timestamp()) + 86400
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{CCYS[ccy].symbol}?period1={start}&period2={end}&interval=5m"
    return C.cached(("fx_5m", ccy, start, end), 12 * 3600, lambda: read_bars(C.fetch(url, provider="yahoo_chart", parse="json", timeout=8)))


def _ois(ccy, first):
    """{tenor: (rate in percent, day)} of the currency's 1- and 3-month overnight index swaps traded since `first`."""
    raw = C.cached(("ois_curve", ccy, "par"), 1800, lambda: C.api(C.V5, "cftc/ois_curve", currency=ccy, curve_type="par"))
    out = {}
    for r in raw if isinstance(raw, list) else []:
        rate, day = C.banded("yield_pct", r.get("rate"), f"{ccy} OIS {r.get('tenor')}"), str(r.get("as_of_date") or "")[:10]
        if r.get("tenor") in TENORS and rate is not None and day >= first:
            out[r["tenor"]] = (rate, day)
    return out


def fx_carry(tenor="3M", today=None, **_):
    """One row per currency, highest carry first; a currency without enough trades of the term keeps its row, blank."""
    t = str(tenor or "3M").strip().upper()
    if t not in TENORS:
        raise C.CompositeError(f"Choose a term: {', '.join(TENORS)}.", kind="input")
    today = dt.date.fromisoformat(str(today)[:10]) if today else dt.datetime.now(dt.timezone.utc).date()
    days = _weekdays(today)
    swaps = ["USD", *(k for k, c in CCYS.items() if c.ois)]

    def swap(ccy):
        try:
            return _ois(ccy, days[-1])
        except C.CompositeError as e:
            C.partial_from(e, f"CFTC {ccy} overnight index swaps")
            return {}

    def spot(ccy):
        try:
            return _bars(ccy, days[-1], days[0])
        except C.CompositeError as e:
            C.partial_from(e, f"Yahoo Finance {ccy} spot")
            return e

    with C.cf.ThreadPoolExecutor(max_workers=6) as ex:
        files, bars, curves = ex.map(_day, days), ex.map(spot, CCYS), ex.map(swap, swaps)
        files, bars, curves = list(files), dict(zip(CCYS, bars)), dict(zip(swaps, curves))
    errors = [f for f in files if isinstance(f, C.CompositeError)]
    files = [f for f in files if not isinstance(f, C.CompositeError) and f]
    if not files:
        raise errors[0] if errors else C.CompositeError(f"The swap data repository has no FX forwards since {days[-1]}.", kind="not_covered")
    if all(isinstance(b, C.CompositeError) for b in bars.values()):
        raise next(iter(bars.values()))
    rows, thin, unanchored = [], [], []
    for ccy, c in CCYS.items():
        row = {"currency": ccy, "name": c.name, "pair": f"{ccy}/USD" if c.direct else f"USD/{ccy}", "basis": f"ACT/{c.basis}" + ("F" if c.basis == 365 else "")}
        rows.append(row)
        if isinstance(bars[ccy], C.CompositeError):
            continue
        points, anchors = priced([x for f in files for x in f.get(ccy, ())], bars[ccy], ccy)
        if anchors < MIN_TRADES:
            unanchored.append(ccy)
            continue
        row.update(term(points, ccy, t))
        if row.get("carry") is None:
            thin.append(f"{ccy} ({row['trades']})")
            continue
        usd, own = curves["USD"].get(t), curves.get(ccy, {}).get(t)
        if usd and own:
            fair = carry_pct(row["spot"], parity_forward(row["spot"], row["days"], ccy, usd[0], own[0]), row["days"], ccy)
            row.update(ois_carry=round(fair, 2) + 0.0, gap_bp=round((carry_pct(row["spot"], row["forward"], row["days"], ccy) - fair) * 100))
    rows.sort(key=lambda r: (r.get("carry") is None, -(r.get("carry") or 0)))
    dates = [r["trade_date"] for r in rows if r.get("trade_date")]
    if not dates:
        raise C.CompositeError(f"Fewer than {MIN_TRADES} forwards of {t} in every currency since {days[-1]}.", kind="not_covered")
    lo, hi = TENORS[t]
    notes = [f"Indicative: medians of reported trades of the last {DAYS} weekdays, {lo} to {hi} days from spot date, USD {MIN_USD:,} or more. Not dealer quotes, "
             "and not executable.",
             "Spot is the Yahoo Finance price of the trade's own minutes, moved by the median gap to the repository's spot-dated trades.",
             "Carry is not a forecast: a move in spot can outweigh a year of it. Low and high bound the middle half of the trades."]
    if thin:
        notes.append(f"Blank with fewer than {MIN_TRADES} distinct trades: {', '.join(thin)}.")
    if unanchored:
        notes.append(f"Blank without {MIN_TRADES} spot-dated trades to place spot: {', '.join(unanchored)}.")
    no_ois = [r["currency"] for r in rows if r.get("carry") is not None and r.get("ois_carry") is None]
    if no_ois:
        notes.append(f"No {t} overnight index swap this week for: {', '.join(no_ois)}. An overnight fixing is never used in its place.")
    return {"results": rows, "as_of": max(dates), "sources": static_sources("fx_carry"), "notes": notes,
            "convention": "Percent a year, long the currency against the dollar: -(F-S)/F for dollars per unit, +(F-S)/F for units per dollar, times 360 or 365 "
                          "over the days from spot date; weekends, 25 December and 1 January are the only holidays counted"}
