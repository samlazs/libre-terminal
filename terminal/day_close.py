"""The previous session's close where Yahoo's daily prices miss it (standard library only; used by the data service and the views).

Some mornings Yahoo's daily bars hold an empty bar for the session before: 2026-12-23 every U.S. and Canadian symbol and most
indices had none for 2026-12-22, so "1 day" ran from 2026-12-21 (NVDA -1.7% for +3.0%). The same answer's header carries the
quote: the last price, its time and its change. Price minus change is the close of the session before the quoted one. It is used
only for that session, and a close Yahoo sends later replaces it. (Its field chartPreviousClose can be older: ^HSI and ^AXJO
gave 2026-12-18's.)"""

import datetime as dt
import json
import math
import os
import threading
from pathlib import Path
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


def zone(symbol):
    """The time zone a symbol's sessions are dated in."""
    s = str(symbol or "").upper()
    return ZoneInfo(_INDEX_ZONE.get(s) or EXCHANGES.get(s.rsplit(".", 1)[1] if "." in s else "", EXCHANGES[""])[0])


def around_the_clock(symbol, kind=""):
    """Coins and currency pairs: no exchange session whose close Yahoo could miss (pairs get their own 17:00 New York closes)."""
    s = str(symbol or "").upper()
    return s.endswith(("=X", "-USD", "-USDT", "-EUR", "-GBP", "-BTC")) or str(kind).upper() in ("CURRENCY", "CRYPTOCURRENCY")


def same(a, b):
    """Two closes that differ only by rounding."""
    return abs(a - b) <= max(1e-5 * abs(b), 0.00051)


def previous(last, change=None, percent=None, hint=2):
    """The close `last` is counted from, by the quote's own change (rounded to 3 decimals) and percent (3 decimals); None when they disagree."""
    last, change, percent, hint = _pos(last), _num(change), _num(percent), int(_num(hint) or 2)
    found = []
    if change is not None and change < last if last else False:
        found.append((0.001, last - change))
    if last and percent is not None and percent > -100:
        base = last / (1 + percent / 100)
        found.append((base * 5e-6 / (1 + percent / 100) + 5e-7, base))
    if not found or (len(found) == 2 and abs(found[0][1] - found[1][1]) > 2 * (found[0][0] + found[1][0])):
        return None
    err, value = min(found)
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
            except OSError:
                tmp.unlink(missing_ok=True)


def put_back(chart, kept=None):
    """({row: close}, chart) for one symbol's daily chart answer (chart.result[0]): the empty bars whose close is known.

    - the quoted session itself, when its bar is there without a price and the quote says it traded;
    - the session before it, from the quote's own change;
    - an earlier one put back before (kept) that Yahoo still leaves empty.
    A bar that has a close is never touched. An empty bar on a day the exchange was shut stays empty: the quote then counts
    from the last close there is. So does one before a split, where the quote's side of the split is not known."""
    chart = chart if isinstance(chart, dict) else {}
    meta = chart.get("meta") or {}
    symbol = str(meta.get("symbol") or "").upper()
    if str(meta.get("dataGranularity") or "").lower() != "1d" or around_the_clock(symbol, meta.get("instrumentType")):
        return {}
    stamps = chart.get("timestamp") or []
    closes = (((chart.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
    if not stamps or len(stamps) != len(closes):
        return {}
    try:
        tz = ZoneInfo(str(meta.get("exchangeTimezoneName") or "").strip())
    except Exception:  # noqa: BLE001 - without the zone no bar has a day
        return {}
    dates = [dt.datetime.fromtimestamp(t, tz).date() for t in stamps]
    days = [d.isoformat() for d in dates]
    have = {days[i]: _pos(closes[i]) for i in range(len(days)) if _pos(closes[i])}
    weekends = any(dt.date.fromisoformat(d).weekday() > 4 for d in have)          # Riyadh and others trade on Sundays
    empty = {days[i]: i for i in range(len(days)) if days[i] not in have and (weekends or dates[i].weekday() < 5)}
    if not empty or not have:
        return {}
    splits = [dt.datetime.fromtimestamp(int(s["date"]), tz).date().isoformat() for s in ((chart.get("events") or {}).get("splits") or {}).values() if _num(s.get("date"))]
    known = {d: v for d, v in (kept.of(symbol) if kept else {}).items() if d in empty and not any(d < s for s in splits)}
    out, q = dict(known), quoted(meta)
    if q:
        day, last, prev, moved = q
        before = max((d for d in have if d < day), default=None)
        if str(meta.get("instrumentType")).upper() == "MUTUALFUND":
            # a fund's value is published the morning after its session: it belongs to the first one after the close it counts from
            newest = max(have)
            due = min((d for d in empty if newest < d <= day), default=None)
            if due and moved and prev and same(prev, have[newest]):
                out[due] = last
        elif before:
            if day in empty and moved and 0.2 < last / have[before] < 5:
                out[day] = last
            gap = max((d for d in empty if before < d < day), default=None)
            if (gap and (day in have or day in out) and moved and prev and not same(prev, have[before]) and 0.2 < prev / have[before] < 5
                    and not any(before < s <= day for s in splits)):
                out[gap] = known[gap] = prev
    if kept:
        kept.set(symbol, known)
    return {empty[d]: v for d, v in out.items()}


def spark_quote(symbol, answer):
    """(exchange day, last price, previous close or None) from Yahoo's many-symbol quote answer (spark, one day); None without a price."""
    q = answer if isinstance(answer, dict) else {}
    stamps, closes = q.get("timestamp") or [], q.get("close") or []
    last, at = _pos(closes[-1]) if closes else None, _pos(stamps[-1]) if stamps else None
    if last is None or at is None:
        return None
    when = dt.datetime.fromtimestamp(at, zone(symbol))
    if when.hour >= 17 and str(symbol).upper().endswith((".NYB", "=F")):
        return None
    full, change, prev = _num(q.get("fulldayPrice")), _num(q.get("fulldayChange")), _pos(q.get("chartPreviousClose"))
    if full is not None and change is not None and abs(full - last) < 0.0011:
        counted = last - change
        if prev is None or abs(prev - counted) > 0.0011 + 1e-5 * counted:
            prev = round(counted, 6) if change and counted > 0 else None
    return when.date().isoformat(), last, prev


def since(before, day):
    """The day of the close before, when a weekday lies between the two: a holiday, or a session Yahoo gives no price for. The change then covers both."""
    a, b = dt.date.fromisoformat(before), dt.date.fromisoformat(day)
    return before if any((a + dt.timedelta(days=i)).weekday() < 5 for i in range(1, (b - a).days)) else None


def weekday_before(day):
    d = dt.date.fromisoformat(day) - dt.timedelta(days=1)
    while d.weekday() > 4:
        d -= dt.timedelta(days=1)
    return d.isoformat()
