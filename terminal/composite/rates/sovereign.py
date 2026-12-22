"""Daily sovereign yields. Provider adapters supply one convention in percentage points."""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from decimal import Decimal
from typing import ClassVar

import composite as C

from .curve_sources import BOC_SERIES, _mof_daily, _VALET

# The BIS policy area in curve_sources.COUNTRIES is not a country identifier (e.g. XM).
COUNTRY_KEYS = {
    "US": "united_states", "DE": "germany", "UK": "united_kingdom", "CA": "canada", "JP": "japan",
    "SE": "sweden", "FR": "france", "NO": "norway", "AU": "australia", "ES": "spain", "CH": "switzerland",
    "CN": "china", "SG": "singapore", "IT": "italy", "NZ": "new_zealand", "BR": "brazil",
    "NL": "netherlands", "KR": "south_korea",
}

_US = (1, 2, 3, 5, 7, 10, 20, 30)
_BENCHMARKS = (2, 5, 10, 30)
# Only whole-year instruments. A symbol may exist on one feed and be absent on another.
TENORS = {
    ("official", "par", "US"): _US,
    ("treasury", "par", "US"): _US,
    ("fed", "par", "US"): _US,
    ("fred", "par", "US"): _US,
    ("official", "current issues", "DE"): _BENCHMARKS,
    ("bbssy", "current issues", "DE"): _BENCHMARKS,
    ("bbsis", "zero-coupon", "DE"): (*range(1, 11), 12, 15, 20, 25, 29, 30),
    **{(name, "zero-coupon", "UK"): (1, 2, 3, 4, 5, 7, 9, 10, 15, 20, 25, 29, 30, 40) for name in ("boe", "official")},
    **{(name, "par", "UK"): (5, 10, 20) for name in ("boe", "official")},
    **{(name, kind, "CA"): (2, 3, 5, 7, 10, 30)
       for name in ("boc", "official") for kind in ("bond yields", "benchmark")},
    **{(name, kind, "JP"): (*range(1, 11), 15, 20, 25, 30, 40)
       for name in ("mof", "official") for kind in ("bond yields", "constant maturity")},
    **{(name, "benchmark", "SE"): (2, 5, 7, 10) for name in ("riks", "official")},
    **{(name, "constant maturity", "FR"): (1, 2, 3, 5, 7, 10, 15, 20, 25, 30) for name in ("tec", "official")},
    **{(name, "generic", "NO"): (3, 5, 7, 10) for name in ("norges", "official")},
    **{(name, "zero-coupon", "NO"): (2, 10) for name in ("norges", "official")},
    **{(name, "benchmark", "AU"): (2, 3, 5, 10) for name in ("rba", "official")},
    **{(name, "benchmark", "ES"): (1, 3, 5, 10, 15, 30) for name in ("bde", "official")},
    **{(name, "zero-coupon", "CH"): (10,) for name in ("snb", "official")},
    **{(name, "government", "CN"): (1, 2, 3, 5, 7, 10, 30) for name in ("chinabond", "official")},
    **{(name, "dealer bid", "SG"): (2, 5, 10, 15, 20, 30, 50) for name in ("mas", "official")},
    **{("cnbc", "market", cc): _BENCHMARKS for cc in ("US", "CA", "UK", "JP", "DE", "FR", "IT", "ES")},
    **{("cnbc", "market", cc): (2, 5, 10) for cc in ("AU", "NZ")},
    **{("cnbc", "market", cc): (2, 10) for cc in ("CH", "CN", "BR", "SE", "NL")},
    ("cnbc", "market", "KR"): (5, 10),
}


@dataclass(frozen=True)
class YieldSymbol:
    country: str
    tenor: int

    def __post_init__(self):
        if type(self.tenor) is not int or not any(
            self.country == cc and self.tenor in years for (_, _, cc), years in TENORS.items()
        ):
            raise ValueError("Unsupported sovereign country or tenor")

    @property
    def symbol(self):
        return f"YIELD:{self.country}{self.tenor}Y"

    @property
    def country_key(self):
        return COUNTRY_KEYS[self.country]

    @property
    def iso2(self):
        return "GB" if self.country == "UK" else self.country

    @classmethod
    def from_country(cls, country, tenor):
        if country == "GB":
            return cls("UK", tenor)
        for cc, name in COUNTRY_KEYS.items():
            if country in (cc, name):
                return cls(cc, tenor)
        raise ValueError("Unknown sovereign country")


def parse_yield_symbol(symbol: str) -> YieldSymbol:
    match = isinstance(symbol, str) and re.fullmatch(r"YIELD:([A-Z]{2})([1-9][0-9]?)Y", symbol)
    if not match:
        raise ValueError("Expected YIELD: followed by a country and whole years, e.g. YIELD:US10Y")
    return YieldSymbol(match[1], int(match[2]))


def yield_alias(text: str) -> str | None:
    """Only bare, supported command aliases. None leaves the original route alone."""
    try:
        return parse_yield_symbol(f"YIELD:{text}").symbol
    except ValueError:
        return None


@dataclass(frozen=True)
class YieldKey:
    source: str
    convention: str
    country: str
    tenor: int

    def __post_init__(self):
        if not all(isinstance(part, str) for part in self.feed):
            raise ValueError("Expected a source, convention and country code")
        if type(self.tenor) is not int or self.tenor not in TENORS.get(self.feed, ()):
            raise ValueError("Unsupported sovereign feed, convention or tenor")

    @property
    def label(self):
        """Name the instrument behind the tenor alias, including the non-fixed Canadian long."""
        if self.country == "CA" and self.source in ("boc", "official"):
            return "long benchmark" if self.tenor == 30 else "benchmark"
        if self.country == "JP" and self.source in ("mof", "official"):
            return "semiannual constant maturity"
        if self.country == "ES" and self.source in ("bde", "official") and self.tenor == 1:
            return "12-month Treasury bill"
        if self.country == "AU" and self.source in ("rba", "official"):
            return "interpolated benchmark"
        if self.country == "CN" and self.source in ("chinabond", "official"):
            return "fitted government curve" + (", rounded to 0.01" if self.tenor == 2 else "")
        return self.convention

    @property
    def feed(self):
        return self.source, self.convention, self.country


def session_date(value: str) -> dt.date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected an ISO session date")
    return dt.date.fromisoformat(value)


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


@dataclass(frozen=True)
class Observation:
    """Local session date. yield_pct is the close, with optional genuine open/high/low."""

    date: str
    yield_pct: float
    open_pct: float | None = None
    high_pct: float | None = None
    low_pct: float | None = None
    quote_ts: str | None = None
    delay_seconds: float | None = None

    def __post_init__(self):
        session_date(self.date)
        if not _number(self.yield_pct):
            raise ValueError("Expected finite yield in percent")
        ohl = self.open_pct, self.high_pct, self.low_pct
        if any(x is not None for x in ohl):
            if not all(map(_number, ohl)) or not all(self.low_pct <= x <= self.high_pct for x in (self.open_pct, self.yield_pct)):
                raise ValueError("Incomplete or impossible OHLC")
        if self.quote_ts is not None:
            if not isinstance(self.quote_ts, str) or dt.datetime.fromisoformat(self.quote_ts).utcoffset() is None:
                raise ValueError("Expected a zoned quote timestamp")
        if self.delay_seconds is not None and (not _number(self.delay_seconds) or self.delay_seconds < 0):
            raise ValueError("Expected nonnegative quote delay in seconds")


@dataclass(frozen=True)
class YieldSeries:
    """One feed and convention throughout. Cache age is distinct from the last observation date."""

    key: YieldKey
    rows: tuple[Observation, ...]
    saved_at: float | None = None
    stale: bool = False
    frequency: ClassVar[str] = "daily"

    def __post_init__(self):
        if not isinstance(self.key, YieldKey):
            raise ValueError("Expected a single sovereign feed and tenor")
        by_date = {}
        for row in self.rows:
            if not isinstance(row, Observation) or by_date.setdefault(row.date, row) != row:
                raise ValueError("Invalid or conflicting daily observation")
        object.__setattr__(self, "rows", tuple(by_date[d] for d in sorted(by_date)))

    @property
    def as_of(self):
        return self.rows[-1].date if self.rows else None

    @property
    def age_seconds(self):
        return None if self.saved_at is None else max(0, time.time() - self.saved_at)


def bp_change(series: YieldSeries, old_session: str, new_session: str) -> float | None:
    """A move requires both requested closes in the same series. Never substitute adjacent dates."""
    if old_session >= new_session:
        return None
    closes = {r.date: r.yield_pct for r in series.rows if r.date in (old_session, new_session)}
    if len(closes) != 2:
        return None
    return float(100 * (Decimal(str(closes[new_session])) - Decimal(str(closes[old_session]))))


# Each adapter returns the complete requested inclusive window in percentage points.
Loader = Callable[[YieldKey, str, str], Iterable[Observation]]


def _us_daily(key, start, end):
    from .treasury import daily

    return daily(key, start, end)


def _de_daily(key, start, end):
    from .bundesbank import daily

    return daily(key, start, end)


def _uk_daily(key, start, end):
    from .gilts import daily

    return daily(key, start, end)


def _valet_batch(key, lo, hi):
    """Keep outliers dated until the corresponding year collects its own notes."""
    code = next(s for s, tenor in BOC_SERIES.items() if tenor == key.tenor)
    raw = C._download(f"{_VALET}{code}/json?start_date={lo}&end_date={hi}", 60)
    try:
        rows = json.loads(raw)["observations"]
        if not isinstance(rows, list):
            raise ValueError("Expected Valet observations")
        for row in rows:
            day, cell = row["d"], row[code]["v"]
            if cell in ("", None):
                continue
            value = C.num(cell)
            if not lo <= day <= hi or value is None:
                raise ValueError("Invalid Valet observation")
            yield Observation(day, value)
    except (KeyError, TypeError, ValueError) as exc:
        raise C.CompositeError("Unexpected Bank of Canada benchmark response.", kind="upstream") from exc


def _se_daily(key, start, end):
    from .nordic_swiss import swea_daily

    return swea_daily(key, start, end)


def _tec_bde_daily(key, start, end):
    from .tec_bde import daily

    return daily(key, start, end)


def _au_daily(key, start, end):
    from .rba_norges import rba_daily

    return rba_daily(key, start, end)


def _no_daily(key, start, end):
    from .rba_norges import norges_daily

    return norges_daily(key, start, end)


LOADERS: dict[tuple[str, str, str], Loader] = {
    **{(name, "par", "US"): _us_daily for name in ("treasury", "fed", "fred")},
    ("bbssy", "current issues", "DE"): _de_daily,
    ("bbsis", "zero-coupon", "DE"): _de_daily,
    ("boe", "zero-coupon", "UK"): _uk_daily,
    ("boe", "par", "UK"): _uk_daily,
    ("boc", "bond yields", "CA"): _valet_batch,
    ("mof", "bond yields", "JP"): _mof_daily,
    ("riks", "benchmark", "SE"): _se_daily,
    ("tec", "constant maturity", "FR"): _tec_bde_daily,
    ("bde", "benchmark", "ES"): _tec_bde_daily,
    ("rba", "benchmark", "AU"): _au_daily,
    ("norges", "generic", "NO"): _no_daily,
    ("norges", "zero-coupon", "NO"): _no_daily,
}


# No request before a feed starts. These whole-history feeds are then loaded once for every missing year.
_FIRST = {
    ("boc", "bond yields", "CA"): "2001-01-01",
    ("riks", "benchmark", "SE"): "1987-01-01",
    ("tec", "constant maturity", "FR"): "2004-11-03",
    ("tec", "constant maturity", "FR", 25): "2006-10-24",
    ("tec", "constant maturity", "FR", 30): "2006-10-02",
    ("bde", "benchmark", "ES"): "2000-01-03",
    ("rba", "benchmark", "AU"): "2013-09-02",
    ("rba", "benchmark", "AU", 10): "2013-05-20",
    ("norges", "generic", "NO"): "2019-01-02",
    ("norges", "zero-coupon", "NO"): "2015-01-02",
}


def _us_official(key, start, end, store):
    from .treasury import official

    return official(key, start, end, store)


def _de_official(key, start, end, store):
    from .bundesbank import official

    return official(key, start, end, store)


def _uk_official(key, start, end, store):
    feed = YieldKey("boe", key.convention, key.country, key.tenor)
    return store.history(feed, start, end, _uk_daily)


def _batch_years(loader, end, earliest):
    """Load once on the first cache miss. YieldStore still seals and refreshes each year separately."""
    from . import yield_store

    years = {}
    error = None
    loaded = False

    def partition(key, lo, hi):
        nonlocal loaded, error
        if hi < earliest:
            return ()
        if error is not None:
            raise error
        if not loaded:
            # hi may already be tomorrow for markets ahead of the local date.
            through = max(hi, min(end[:4] + "-12-31", yield_store.today().isoformat()))
            try:
                for row in loader(key, max(lo, earliest), through):
                    years.setdefault(row.date[:4], []).append(row)
            except C.CompositeError as exc:
                error = exc
                raise
            loaded = True
        # Band inside this year's YieldStore._fetch so its notes travel only with that partition.
        return (row for row in years.get(lo[:4], ())
                if lo <= row.date <= hi and C.banded("yield_pct", row.yield_pct) is not None)

    return partition


def _single_official(key, start, end, store):
    source = {"CA": "boc", "JP": "mof", "SE": "riks", "CH": "snb", "FR": "tec", "ES": "bde", "AU": "rba",
              "NO": "norges", "CN": "chinabond", "SG": "mas"}[key.country]
    feed = YieldKey(source, key.convention, key.country, key.tenor)
    return _history(feed, start, end, store)


OFFICIAL_LOADERS = {
    ("official", "par", "US"): _us_official,
    ("official", "current issues", "DE"): _de_official,
    ("official", "zero-coupon", "UK"): _uk_official,
    ("official", "par", "UK"): _uk_official,
    ("official", "bond yields", "CA"): _single_official,
    ("official", "bond yields", "JP"): _single_official,
    ("official", "benchmark", "SE"): _single_official,
    ("official", "zero-coupon", "CH"): _single_official,
    ("official", "constant maturity", "FR"): _single_official,
    ("official", "benchmark", "ES"): _single_official,
    ("official", "benchmark", "AU"): _single_official,
    ("official", "generic", "NO"): _single_official,
    ("official", "zero-coupon", "NO"): _single_official,
    ("official", "government", "CN"): _single_official,
    ("official", "dealer bid", "SG"): _single_official,
}


def load_yield(symbol: str, start: str, end: str, *, source: str, convention: str, store=None) -> YieldSeries:
    """Validate before dispatch. Chart selection and fallback are separate from single-feed loading."""
    from .yield_store import HISTORY

    if (source in ("official", "snb") and isinstance(symbol, str) and symbol != "YIELD:CH10Y"
            and re.fullmatch(r"YIELD:CH[1-9][0-9]?Y", symbol)):
        raise C.CompositeError("SNB publishes only the 10Y spot in this feed.", kind="not_covered")
    parsed = parse_yield_symbol(symbol)
    key = YieldKey(source, convention, parsed.country, parsed.tenor)
    # Existing benchmark and constant-maturity names share the bond-yield partitions.
    if (key.country, key.convention) in (("CA", "benchmark"), ("JP", "constant maturity")):
        key = YieldKey(source, "bond yields", parsed.country, parsed.tenor)
    if key.feed in OFFICIAL_LOADERS:
        return OFFICIAL_LOADERS[key.feed](key, start, end, store or HISTORY)
    return _history(key, start, end, store or HISTORY)


def _history(key, start, end, store):
    if key.source == "snb":
        from .nordic_swiss import snb_history

        return snb_history(key, start, end, store)
    if key.source == "cnbc":
        from .cnbc import history

        return history(key, start, end)
    if key.source in ("chinabond", "mas"):
        from .chinabond_mas import china_history, mas_history

        return (china_history if key.source == "chinabond" else mas_history)(key, start, end, store)
    loader = LOADERS.get(key.feed)
    if loader is None:
        raise C.CompositeError("No daily loader for this sovereign feed.", kind="not_covered")
    first = _FIRST.get((*key.feed, key.tenor)) or _FIRST.get(key.feed)
    if first:
        loader = _batch_years(loader, end, first)
    return store.history(key, start, end, loader)
