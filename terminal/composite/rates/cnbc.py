"""CNBC market quotes and roughly two years of daily yield bars. Undocumented and kept in memory only.

No figure here is mixed into an official series. A symbol is trusted only after its instrument is checked, because
CNBC resolves some codes to something else (SG10Y is an SBI index).
"""

from __future__ import annotations

import datetime as dt
import re
import statistics
import time
from dataclasses import dataclass
from decimal import Decimal
from zoneinfo import ZoneInfo

import composite as C

from .sovereign import TENORS, Observation, YieldKey, YieldSeries, session_date

_QUOTES = ("https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
           "?requestMethod=quick&output=json&symbols=")
_BARS = "https://ts-api.cnbc.com/harmony/app/charts/1Y.json?symbol="
_BATCH = 25
_ZONES = {
    "US": "America/New_York", "CA": "America/Toronto", "UK": "Europe/London", "JP": "Asia/Tokyo", "DE": "Europe/Berlin",
    "FR": "Europe/Paris", "IT": "Europe/Rome", "ES": "Europe/Madrid", "AU": "Australia/Sydney", "NZ": "Pacific/Auckland",
    "CH": "Europe/Zurich", "CN": "Asia/Shanghai", "BR": "America/Sao_Paulo", "SE": "Europe/Stockholm",
    "NL": "Europe/Amsterdam", "KR": "Asia/Seoul",
}


def _keys():
    return [YieldKey(*feed, tenor) for feed, tenors in TENORS.items() if feed[0] == "cnbc" for tenor in tenors]


@dataclass(frozen=True)
class Quote:
    """The latest market yield. observation.quote_ts keeps CNBC's own zone and observation.date is the local session."""

    key: YieldKey
    observation: Observation
    name: str
    issue_id: str

    def change(self, bars):
        """(session, bp) against the last daily close before the quote's session, or None when that is over a week old.

        CNBC's own previous close is not used: after the market closes it becomes the current session's close.
        """
        day = self.observation.date
        old = next((row for row in reversed(bars.rows) if row.date < day), None)
        if bars.key != self.key or old is None or session_date(day) - session_date(old.date) > dt.timedelta(days=7):
            return None
        return old.date, float(100 * (Decimal(str(self.observation.yield_pct)) - Decimal(str(old.yield_pct))))

    @property
    def age_seconds(self):
        return max(0.0, time.time() - dt.datetime.fromisoformat(self.observation.quote_ts).timestamp())


def _code(key):
    return f"{key.country}{key.tenor}Y"


def instrument_ok(country, tenor, item):
    """Symbol, type, tenor in the name, and country. Some rows say only "EU", so the exchange code decides."""
    iso2 = "GB" if country == "UK" else country
    return (item.get("symbol") == f"{country}{tenor}Y" and item.get("type") == "BOND"
            and item.get("subType") == "Government Bond" and item.get("countryCode") in (iso2, "EU")
            and re.fullmatch(rf"{iso2}{tenor}YT=[A-Z]+", str(item.get("feedSymbol"))) is not None
            and re.search(rf"(?<![0-9]){tenor}[ -]?(?:Y|yr|year)\b", str(item.get("name")), re.I) is not None)


def _pct(text):
    value = C.num(text[:-1]) if isinstance(text, str) and text.endswith("%") else None
    return value if value is not None and C.in_band("yield_pct", value) else None


def _session(moment, country):
    """Local session. North America trades overnight into its next day. Elsewhere a print before 07:00, or on a
    weekend, still belongs to the last session."""
    local = moment.astimezone(ZoneInfo(_ZONES[country]))
    if country in ("US", "CA"):
        return local.date() + dt.timedelta(days={5: -1, 6: 1}.get(local.weekday(), 0))
    day = (local - dt.timedelta(hours=7)).date()
    return day - dt.timedelta(days=max(0, day.weekday() - 4))


def _closed(country, day):
    """Weekends and the main fixed closures, on which CNBC still files stray prints. One-off holidays are not listed."""
    if day.weekday() > 4:
        return True
    from bonds import _good_friday, _settlement_day

    friday = _good_friday(day.year)
    if country == "US":  # the Treasury market can open on Good Friday
        return day != friday and not _settlement_day(day)
    fixed, monday = (day.month, day.day), day.weekday() == 0
    euro = country in ("DE", "FR", "IT", "ES", "NL")
    if fixed == (1, 1) or fixed == (12, 25) and country not in ("JP", "CN"):
        return True
    if country in ("UK", "AU", "NZ") and (  # substitutes for a holiday on a weekend
            monday and day.month == 1 and day.day <= 3 or day.weekday() < 2 and fixed in ((12, 27), (12, 28))):
        return True
    if day == friday:
        return country not in ("JP", "CN", "KR")
    if day == friday + dt.timedelta(days=3) or fixed == (12, 26):
        return euro or country in ("UK", "CH", "SE", "AU", "NZ")
    if country == "UK":
        return monday and (day.month == 5 and (day.day <= 7 or day.day >= 25) or day.month == 8 and day.day >= 25)
    if country == "SE" and day.month == 6 and day.weekday() == 4 and 19 <= day.day <= 25:
        return True
    return fixed == (5, 1) and (euro or country == "SE")


def _parse_quote(key, item):
    if not instrument_ok(key.country, key.tenor, item):
        raise ValueError("Different instrument")
    moment = dt.datetime.fromisoformat(item["last_time"])
    last = _pct(item.get("last"))
    if moment.utcoffset() is None or moment.timestamp() > time.time() + 300 or last is None or not item.get("issue_id"):
        raise ValueError("No dated yield")
    day = _session(moment, key.country).isoformat()
    ohl = [_pct(item.get(name)) for name in ("open", "high", "low")]
    if None in ohl or not ohl[2] <= min(ohl[0], last) <= max(ohl[0], last) <= ohl[1]:
        ohl = [None] * 3
    observation = Observation(day, last, *ohl, quote_ts=moment.isoformat(),
                              delay_seconds=0 if item.get("realTime") == "true" else None)
    return Quote(key, observation, item["name"], str(item["issue_id"]))


def _all_quotes():
    """Every supported symbol in two requests, so any mix of cards shares one short-lived batch."""
    keys, found = _keys(), {}
    for i in range(0, len(keys), _BATCH):
        batch = {_code(key): key for key in keys[i:i + _BATCH]}
        data = C.fetch(_QUOTES + "%7C".join(batch), parse="json")
        try:
            items = data["FormattedQuoteResult"]["FormattedQuote"]
            for item in items if isinstance(items, list) else [items]:
                key = batch.get(item.get("symbol"))
                try:
                    if key is not None:
                        found[key] = _parse_quote(key, item)
                except (KeyError, TypeError, ValueError):
                    continue  # quote() reports this symbol alone
        except (AttributeError, KeyError, TypeError) as exc:
            raise C.CompositeError("Unexpected CNBC quote response.", kind="upstream") from exc
    if not found:
        raise C.CompositeError("CNBC returned no usable sovereign quote.", kind="upstream")
    return found


def quote(key):
    if key.source != "cnbc":
        raise ValueError("Expected a CNBC feed")
    found = C.cached(("cnbc-quotes",), 20, _all_quotes).get(key)
    if found is None:
        raise C.CompositeError(f"CNBC has no usable quote for {_code(key)} now.", kind="upstream")
    return found


def _clean(key, bars, last):
    """Drop impossible bars and isolated closes, and keep only the close where a high or low is a stray print."""
    good = {}
    for day, (open_, high, low, close) in bars.items():
        if None not in (open_, high, low, close) and low <= min(open_, close) <= max(open_, close) <= high \
                and all(C.in_band("yield_pct", value) for value in (high, low)):
            good[day] = (open_, high, low, close)
    days = sorted(good)
    if not days:
        raise ValueError("No usable bars")
    # Wide enough for the real reversals and extremes of April 2025 (2.4 usual ranges at AU10Y, 3.2 at US2Y).
    usual = statistics.median(good[day][1] - good[day][2] for day in days)
    limit, wick = max(0.15, 2.6 * usual), max(0.25, 4 * usual)
    closes = [good[day][3] for day in days] + [last]
    rows, stray = [], 0
    for i, day in enumerate(days):
        open_, high, low, close = good[day]
        gaps = [close - closes[j] for j in (i - 1, i + 1) if j >= 0]
        # The last bar is only followed by a session still trading, which confirms no reversal unless it is extreme.
        bound = 3 * limit if i == len(days) - 1 else limit
        isolated = min(gaps) > bound or max(gaps) < -bound
        # A move that mostly lasts is news, not a stray print.
        if isolated and (gaps[0] - gaps[-1]) / gaps[0] < 0.5:
            continue
        if high - max(open_, close) > wick or min(open_, close) - low > wick:
            stray += 1
            rows.append(Observation(day, close))
        else:
            rows.append(Observation(day, close, open_, high, low))
    dropped = len(bars) - len(rows)
    if dropped + stray > 0.05 * len(bars):
        raise ValueError("Too many implausible bars")
    if dropped:
        C.note_blank(f"{dropped} implausible CNBC sessions left out for {_code(key)}")
    if stray:
        C.note_blank(f"{stray} CNBC sessions for {_code(key)} show only the close: "
                     "the high or low is too far from the rest of the session")
    return rows


def _check_sessions(days, filed, latest):
    first, last = days[0], days[-1]
    if first == last:
        raise ValueError("Implausible coverage")
    weekdays = sum((first + dt.timedelta(days=i)).weekday() < 5 for i in range((last - first).days + 1))
    longest = max((b - a).days for a, b in zip(days, days[1:]))  # eleven around the Lunar New Year
    if (last - first).days < 300 or len(days) < 0.85 * weekdays or longest > 14 or (latest - last).days > 10:
        raise ValueError("Implausible coverage")
    # New Zealand sessions are often filed under the previous day, which fills Sunday and empties Friday.
    if sum(day.weekday() == 6 and day - dt.timedelta(days=2) not in filed for day in filed) > 5:
        raise ValueError("Ambiguous session dates")


def _daily(key):
    q = quote(key)
    data = C.fetch(_BARS + _code(key), parse="json")
    latest = session_date(q.observation.date)
    try:
        chart = data.get("barData") or {}
        if chart.get("status") == "ERROR" or not chart.get("priceBars"):
            raise ValueError("No bars")
        # The bars carry no type or country. They must name the very issue whose quote passed that check.
        if str(chart["symbol"]) != q.issue_id or chart["companyName"].casefold() != q.name.casefold():
            raise ValueError("Different instrument")
        bars, filed = {}, set()
        for bar in chart["priceBars"]:
            stamp = str(bar["tradeTime"])
            if not re.fullmatch(r"[0-9]{8}000000", stamp):
                raise ValueError("Not a daily bar")
            day = dt.date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
            filed.add(day)
            if day > latest or _closed(key.country, day):
                continue
            prices = tuple(C.num(bar[name]) for name in ("open", "high", "low", "close"))
            if bars.setdefault(day.isoformat(), prices) != prices:
                raise ValueError("Conflicting bars for one session")
        rows = _clean(key, bars, q.observation.yield_pct)
        _check_sessions(sorted(session_date(row.date) for row in rows), filed, latest)
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise C.CompositeError(f"CNBC daily bars for {_code(key)} are not usable ({exc}).", kind="upstream") from exc
    return YieldSeries(key, tuple(rows), time.time())


def history(key, start, end):
    """The covered part of the window. The last bar may still be trading when its date is the quote's."""
    if session_date(start) > session_date(end):
        raise ValueError("Start is after end")
    series = C.cached(("cnbc-bars", _code(key)), 300, lambda: _daily(key))
    return YieldSeries(key, tuple(row for row in series.rows if start <= row.date <= end), series.saved_at)
