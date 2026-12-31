"""The previous session's close where Yahoo's daily prices miss it (standard library only; used by the data service and the views).

Some mornings Yahoo's daily bars hold an empty bar for the session before: on 2026-12-23 every U.S. and Canadian symbol and most
indices had none for 2026-12-22, so "1 day" ran from 2026-12-21 (NVDA -1.7% for +3.0%). The same answer's header carries the
quote: the last price, its time and its change. Price minus change is the close of the session before the quoted one. (Its
field chartPreviousClose can be older: ^HSI and ^AXJO gave 2026-12-18's.)

On an ex-dividend day every previous close Yahoo gives is reduced by the dividend, and its answer does not say so (probed
2026-12-23: NVDS 24.17 for a close of 26.64). So a close is put back only when Yahoo's hourly prices of that same day agree with
it (agrees); otherwise the day stays empty and the change over it is not shown. A close Yahoo sends later replaces it."""

import contextlib
import datetime as dt
import json
import math
import os
import threading
from pathlib import Path
from typing import NamedTuple
from zoneinfo import ZoneInfo

# Yahoo suffix: (time zone, regular close, home index). Early closes (24 December...) are not known here.
EXCHANGES = {
    "": ("America/New_York", "16:00", "^GSPC", "S&P 500"), "TO": ("America/Toronto", "16:00", "^GSPTSE", "S&P/TSX"), "V": ("America/Toronto", "16:00", "^GSPTSE", "S&P/TSX"),
    "L": ("Europe/London", "16:35", "^FTSE", "FTSE 100"), "DE": ("Europe/Berlin", "17:35", "^GDAXI", "DAX"), "F": ("Europe/Berlin", "20:00", "^GDAXI", "DAX"),
    "PA": ("Europe/Paris", "17:35", "^FCHI", "CAC 40"), "AS": ("Europe/Amsterdam", "17:35", "^AEX", "AEX"), "BR": ("Europe/Brussels", "17:35", "^BFX", "BEL 20"),
    "MI": ("Europe/Rome", "17:35", "FTSEMIB.MI", "FTSE MIB"), "MC": ("Europe/Madrid", "17:35", "^IBEX", "IBEX 35"), "SW": ("Europe/Zurich", "17:30", "^SSMI", "SMI"),
    "ST": ("Europe/Stockholm", "17:30", "^OMX", "OMX Stockholm 30"), "CO": ("Europe/Copenhagen", "17:00", "^OMXC25", "OMX Copenhagen 25"), "HE": ("Europe/Helsinki", "18:30", "^OMXH25", "OMX Helsinki 25"),
    "OL": ("Europe/Oslo", "16:25", "OSEBX.OL", "Oslo Børs"), "VI": ("Europe/Vienna", "17:35", "^ATX", "ATX"), "LS": ("Europe/Lisbon", "16:35", "PSI20.LS", "PSI"),
    "T": ("Asia/Tokyo", "15:30", "^N225", "Nikkei 225"), "HK": ("Asia/Hong_Kong", "16:10", "^HSI", "Hang Seng"), "KS": ("Asia/Seoul", "15:30", "^KS11", "KOSPI"), "KQ": ("Asia/Seoul", "15:30", "^KQ11", "KOSDAQ"),
    "TW": ("Asia/Taipei", "13:30", "^TWII", "TAIEX"), "SS": ("Asia/Shanghai", "15:00", "000001.SS", "Shanghai Composite"), "SZ": ("Asia/Shanghai", "15:00", "399001.SZ", "Shenzhen Component"),
    "NS": ("Asia/Kolkata", "15:30", "^NSEI", "Nifty 50"), "BO": ("Asia/Kolkata", "15:30", "^BSESN", "Sensex"), "AX": ("Australia/Sydney", "16:10", "^AXJO", "S&P/ASX 200"),
    "SI": ("Asia/Singapore", "17:16", "^STI", "Straits Times"), "SA": ("America/Sao_Paulo", "18:00", "^BVSP", "Bovespa"), "MX": ("America/Mexico_City", "15:00", "^MXX", "IPC Mexico"),
}
_INDEX_ZONE = {v[2]: v[0] for v in reversed(EXCHANGES.values()) if v[2].startswith("^")}
KEEP_DAYS = 45                   # how long a close put back is remembered while Yahoo's bar stays empty


def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) else None


def _pos(v):
    v = _num(v)
    return v if v is not None and v > 0 else None


_EPOCH = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def date_of(stamp, tz):
    """The day of a Unix time in a zone. Windows' own conversion refuses times before 1970 (^GSPC's bars start in 1927)."""
    return (_EPOCH + dt.timedelta(seconds=int(stamp))).astimezone(tz).date()


def zone(symbol):
    """The time zone a symbol's sessions are dated in, None when not known here."""
    s = str(symbol or "").upper()
    if s == "^NZ50" or s.endswith(".NZ"):         # a day ahead of most of the world's quotes
        return ZoneInfo("Pacific/Auckland")
    if s.startswith("^"):
        name = _INDEX_ZONE.get(s)
    else:
        name = EXCHANGES.get(s.rsplit(".", 1)[1] if "." in s and not s.endswith(".NYB") else "", (None,))[0]
    return ZoneInfo(name) if name else None


def around_the_clock(symbol, kind=""):
    """Coins and currency pairs: no exchange session whose close Yahoo could miss (pairs get their own 17:00 New York closes)."""
    s = str(symbol or "").upper()
    return s.endswith(("=X", "-USD", "-USDT", "-EUR", "-GBP", "-BTC")) or str(kind).upper() in ("CURRENCY", "CRYPTOCURRENCY")


def same(a, b):
    """Two closes that differ only by rounding (of the third decimal; under 50 cents of less)."""
    return abs(a - b) <= max(1e-5 * abs(b), min(0.00051, 0.001 * abs(b)))


def previous(last, change=None, percent=None, hint=2):
    """The close `last` is counted from. The percent decides (3 decimals); the change only sharpens it where the two agree: Yahoo's
    "fullday" change drifts after hours (IWN 2026-12-23: 0.77 for the 0.74 of the regular session)."""
    last, change, percent, hint = _pos(last), _num(change), _num(percent), int(_num(hint) or 2)
    if last is None or percent is None or percent <= -100:
        return None
    grown = 1 + percent / 100
    value, err = last / grown, last * 5e-6 / grown ** 2 + 5e-7
    if change is not None and change < last and err > 0.001 and abs(last - change - value) <= err + 0.001:
        value, err = last - change, 0.001
    tick = round(value, hint)
    return tick if tick > 0 and abs(tick - value) <= err else round(value, 6)


def quoted(meta):
    """(exchange day, last price, previous close or None, whether the price moved) of a Yahoo chart header; None without a dated price.

    The change must be the regular session's: Yahoo's "fullday" one also counts trading before and after hours. A future (and the
    dollar index) trades into the evening, which belongs to the next session: from 17:00 its quote is not dated here."""
    meta = meta if isinstance(meta, dict) else {}
    last, at = _pos(meta.get("regularMarketPrice")), _pos(meta.get("regularMarketTime"))
    if last is None or at is None:
        return None
    try:
        tz = ZoneInfo(str(meta["exchangeTimezoneName"]).strip())
    except Exception:  # noqa: BLE001 - a missing or unknown zone: Yahoo's offset instead
        offset = _num(meta.get("gmtoffset"))
        if offset is None:
            return None
        tz = dt.timezone(dt.timedelta(seconds=int(offset)))
    when = dt.datetime.fromtimestamp(at, tz)
    if when.hour >= 17 and (str(meta.get("instrumentType")).upper() == "FUTURE" or str(meta.get("symbol") or "").upper().endswith((".NYB", "=F"))):
        return None
    full, percent = _num(meta.get("fulldayPrice")), _num(meta.get("regularMarketChangePercent"))
    change = _num(meta.get("fulldayChange")) if full is not None and abs(full - last) < 0.0011 else None
    return when.date().isoformat(), last, previous(last, change, percent, meta.get("priceHint")), bool(change or percent)


class Kept:
    """The closes put back, on disk: the quote names a session's close for one day only, and Yahoo may leave its bar empty for longer."""

    def __init__(self, path=None):
        self.path, self.lock, self.data = Path(path) if path else None, threading.Lock(), None

    def _load(self):
        if self.data is None:
            try:
                got = json.loads(self.path.read_text(encoding="utf-8")) if self.path else {}
                self.data = {str(s): {str(d): float(v) for d, v in days.items() if _pos(v)} for s, days in got.items()}
            except (OSError, ValueError, TypeError, AttributeError):
                self.data = {}
        return self.data

    def of(self, symbol):
        with self.lock:
            return dict(self._load().get(symbol) or {})

    def set(self, symbol, days):
        """Replace what is remembered of a symbol (days: {iso day: close})."""
        oldest = (dt.date.today() - dt.timedelta(days=KEEP_DAYS)).isoformat()
        days = {d: v for d, v in days.items() if d >= oldest}
        with self.lock:
            data = self._load()
            if (data.get(symbol) or {}) == days:
                return
            data.pop(symbol, None)
            if days:
                data[symbol] = days
            for s in [s for s, had in data.items() if max(had, default="") < oldest]:
                del data[s]
            if not self.path:
                return
            tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps(data), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:                       # it stays known until the restart, and is asked for again after it
                with contextlib.suppress(OSError):
                    tmp.unlink(missing_ok=True)


class Ask(NamedTuple):
    """A close the header gives for an empty bar, to be held against that day's hourly prices."""
    symbol: str
    day: str
    row: int
    close: float
    limit: float                 # how far (in price) the last hourly price may lie from it
    cents: bool                  # a price quoted in cents: one with more decimals was reduced by a dividend
    zone: str


def _limit(chart, kind, close, dates, tz, gap):
    """How far the last hourly price of a day may lie from its close: the closing auction moves a price a little, a dividend more.
    When a payer's next dividend is due, less than half of it; without a year of history to tell a payer, hardly at all."""
    if kind not in ("EQUITY", "ETF"):
        return 0.01 * close
    paid = sorted((date_of(d["date"], tz), float(d["amount"])) for d in ((chart.get("events") or {}).get("dividends") or {}).values()
                  if _num(d.get("date")) and _pos(d.get("amount")))
    if any(d.isoformat() > gap for d, _ in paid):
        return 0.0                                # the quote's previous close is less this dividend
    if paid:
        gaps = sorted((b[0] - a[0]).days for a, b in zip(paid, paid[1:], strict=False))
        if not gaps or (dates[-1] - paid[-1][0]).days >= 0.7 * gaps[len(gaps) // 2]:
            return min(paid[-1][1] / 2, 0.004 * close)
    elif (dates[-1] - dates[0]).days < 360:
        return max(0.001 * close, min(0.0051, 0.01 * close))
    return max(0.004 * close, min(0.0101, 0.01 * close))


def coin_opens(bars, closes):
    """{row: close} for a coin's empty bars. It trades without a pause and Yahoo opens each day at the close of the day before: where the
    whole answer shows that (three days at least, none that differs), the open after an empty bar is the close that is missing."""
    opens = bars.get("open") or []
    if len(opens) != len(closes):
        return {}
    pairs = [(_pos(closes[i]), _pos(opens[i + 1])) for i in range(len(closes) - 1)]
    told = [same(a, b) for a, b in pairs if a and b][-20:]
    if len(told) < 3 or not all(told):
        return {}
    return {i: b for i, (a, b) in enumerate(pairs) if not a and b and i == len(pairs) - 1}


def put_back(chart, kept=None):
    """({row: close}, Ask or None) for one symbol's daily chart answer (chart.result[0]): the empty bars whose close is known.

    - the quoted session itself, when its bar is there without a price and the quote says it traded;
    - an earlier one put back before (kept) that Yahoo still leaves empty;
    - the session before the quoted one, from the quote's own change: an Ask, until the day's hourly prices agree with it.
    A bar that has a close is never touched. An empty bar on a day the exchange was shut stays empty: the quote then counts from
    the last close there is."""
    nothing = {}, None
    chart = chart if isinstance(chart, dict) else {}
    meta = chart.get("meta") or {}
    symbol, kind = str(meta.get("symbol") or "").upper(), str(meta.get("instrumentType") or "").upper()
    if str(meta.get("dataGranularity") or "").lower() != "1d":
        return nothing
    stamps = chart.get("timestamp") or []
    bars = ((chart.get("indicators") or {}).get("quote") or [{}])[0] or {}
    closes = bars.get("close") or []
    if kind == "CRYPTOCURRENCY":
        return coin_opens(bars, closes), None
    if around_the_clock(symbol, kind):
        return nothing
    if not stamps or len(stamps) != len(closes):
        return nothing
    name = str(meta.get("exchangeTimezoneName") or "").strip()
    try:
        tz = ZoneInfo(name)
    except Exception:  # noqa: BLE001 - without the zone no bar has a day
        return nothing
    known = kept.of(symbol) if kept else {}
    if not known and all(_pos(c) for c in closes):
        return nothing                            # nothing is missing, the usual case
    dates = [date_of(t, tz) for t in stamps]
    days = [d.isoformat() for d in dates]
    have = {days[i]: _pos(closes[i]) for i in range(len(days)) if _pos(closes[i])}
    weekends = any(dt.date.fromisoformat(d).weekday() > 4 for d in have)          # Riyadh and others trade on Sundays
    empty = {days[i]: i for i in range(len(days)) if days[i] not in have and (weekends or dates[i].weekday() < 5)}
    if any(d in have for d in known):
        kept.set(symbol, {d: v for d, v in known.items() if d not in have})       # Yahoo has sent the real close
    if not empty or not have:
        return nothing
    splits = [date_of(s["date"], tz).isoformat() for s in ((chart.get("events") or {}).get("splits") or {}).values() if _num(s.get("date"))]
    out, ask = {d: v for d, v in known.items() if d in empty and not any(d < s for s in splits)}, None
    q = quoted(meta)
    if q:
        day, last, prev, moved = q
        before = max((d for d in have if d < day), default=None)
        if kind == "MUTUALFUND":
            # a fund's value is published the morning after its session: it belongs to the first one after the close it counts from
            newest = max(have)
            due = min((d for d in empty if newest < d <= day), default=None)
            if due and moved and prev and same(prev, have[newest]):
                out[due] = last
        elif before:
            if day in empty and moved and 0.2 < last / have[before] < 5:
                out[day] = last
            gap = max((d for d in empty if before < d < day), default=None)
            if (gap and gap not in out and (day in have or day in out) and prev and not same(prev, have[before]) and 0.2 < prev / have[before] < 5
                    and not any(before < s <= day for s in splits)):
                cents = kind in ("EQUITY", "ETF") and prev >= 1 and str(meta.get("currency")).upper() in ("USD", "CAD")
                # an unmoved quote can be one Yahoo has already reset for the next day: only the same price proves it
                ask = Ask(symbol, gap, empty[gap], prev, _limit(chart, kind, prev, dates, tz, gap) if moved else 0.0, cents, name)
    return {empty[d]: v for d, v in out.items()}, ask


def bare(chart, known=None):
    """{row: close} of the newest daily bars that have a close but no open, high or low (^STOXX50E on the evening of 2026-12-23: 0, 0, 0
    and 6241.50): every reader drops such a bar, and the session with it. One that repeats the close before (known: {row: close} put back)
    may be a holiday's, and one newer than the quote is no session yet: both are left out."""
    meta, out = chart.get("meta") or {}, {}
    if str(meta.get("dataGranularity") or "").lower() != "1d" or around_the_clock(meta.get("symbol"), meta.get("instrumentType") or ""):
        return out
    quote = ((chart.get("indicators") or {}).get("quote") or [{}])[0] or {}
    closes = list(quote.get("close") or [])
    for i, close in (known or {}).items():
        closes[i] = close
    q, stamps = quoted(meta), chart.get("timestamp") or []
    for i in range(max(1, len(closes) - 30), len(closes)):
        if q and i < len(stamps) and date_of(stamps[i], ZoneInfo(meta["exchangeTimezoneName"])).isoformat() > q[0]:
            break
        if i not in (known or {}) and _pos(closes[i]) and not all(_pos((quote.get(k) or closes)[i]) for k in ("open", "high", "low")):
            before = next((c for c in reversed(closes[:i]) if _pos(c)), None)
            if before and not same(closes[i], before):
                out[i] = closes[i]
    return out


def agrees(ask, answer):
    """Whether the hourly prices of the day (spark, 5 days) show that it traded and closed where the quote says."""
    q, tz = answer if isinstance(answer, dict) else {}, ZoneInfo(ask.zone)
    traded = [v for t, v in zip(q.get("timestamp") or [], q.get("close") or [], strict=False)
              if _pos(v) and date_of(t, tz).isoformat() == ask.day]
    if not traded:
        return False
    off = abs(traded[-1] - ask.close)
    if same(traded[-1], ask.close):
        return True
    return off <= ask.limit and not (ask.cents and abs(ask.close * 100 - round(ask.close * 100)) > 0.011)


def counts_from(symbol, answer, day, last, base, dividend=0):
    """Whether the quote of `day` (Yahoo's many-symbol answer: spark, one day) counts from the close `base`: no session lies between the two.

    Only the quote's own change says so; chartPreviousClose can be older. On an ex-dividend day the change counts from the close less
    the dividend. Where the exchange's time zone is not known here, `day` is the quote's date wherever it was between 8:00 and 19:00."""
    q, s = answer if isinstance(answer, dict) else {}, str(symbol).upper()
    price, change, percent = _pos(q.get("fulldayPrice")), _num(q.get("fulldayChange")), _num(q.get("fulldayChangePercent"))
    if price is None or change is None:
        return False
    counted = previous(price, change, percent) if percent is not None else price - change
    stamps = q.get("timestamp") or []
    if not stamps:                               # a fund: its value has no time, so it must be the last bar's
        if not same(price, last):
            return False
    else:
        tz = zone(s)
        at = _EPOCH + dt.timedelta(seconds=int(stamps[-1]))
        here = [at.astimezone(tz)] if tz else [w for w in (at + dt.timedelta(hours=h) for h in range(-8, 10)) if 8 <= w.hour < 19]
        if day not in {w.date().isoformat() for w in here}:
            return False
        if s.endswith((".NYB", "=F")) and at.astimezone(ZoneInfo(EXCHANGES[""][0])).hour >= 17:
            return False
    return bool(counted and same(counted, base - dividend))


def since(before, day):
    """The day of the close before, when a weekday lies between the two: a holiday, or a session Yahoo gives no price for. The change then covers both."""
    a, b = dt.date.fromisoformat(before), dt.date.fromisoformat(day)
    return before if any((a + dt.timedelta(days=i)).weekday() < 5 for i in range(1, (b - a).days)) else None
