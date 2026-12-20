"""On-demand sovereign history, independent of the rolling curve snapshot cache."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from dataclasses import asdict, dataclass, replace

import composite as C
from composite.core.cache import REFRESH_SINCE, _neg_check, _neg_store

from .sovereign import Loader, Observation, YieldKey, YieldSeries, session_date

VERSION = 1
today = dt.date.today


@dataclass(frozen=True)
class _Partition:
    series: YieldSeries
    stamp: float
    refreshed: int = -1


def _read(path, key, year):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != VERSION or data["key"] != asdict(key):
            return None
        stamp = data["saved_at"]
        if type(stamp) not in (int, float) or not 0 < stamp <= time.time():
            return None
        rows = tuple(Observation(**r) for r in data["rows"])
        if not rows or any(int(r.date[:4]) != year for r in rows):
            return None
        return _Partition(YieldSeries(key, rows, stamp), C._mono(stamp))
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _write(path, series):
    # _write_json is best effort and swallows OSError. Only promote a confirmed write.
    data = {"version": VERSION, "key": asdict(series.key), "saved_at": series.saved_at,
            "rows": [{k: v for k, v in asdict(row).items() if v is not None} for row in series.rows]}
    try:
        C._write_json(path, data)
        return json.loads(path.read_text(encoding="utf-8")) == data
    except (OSError, ValueError):
        return False


class YieldStore:
    """Completed calendar years are immutable. Refresh the current year's tail with overlap.

    A former tail remains a fallback until a full fetch seals that year on its next read.
    Locks are striped to bound memory even when many different year ranges are requested.
    """

    def __init__(self, tail_ttl=3600):
        self.tail_ttl = tail_ttl
        self._memory = C.LRUDict(128)
        self._locks = [threading.Lock() for _ in range(64)]

    def history(self, key: YieldKey, start: str, end: str, fetch: Loader) -> YieldSeries:
        first, last = session_date(start), session_date(end)
        if first > last:
            raise ValueError("Start is after end")
        now = today()
        folder = C.CACHE_DIR / f"yields-v{VERSION}" / C.disk_name("", "_".join(key.feed) + f"_{key.tenor}Y")
        rows, stale_times = [], []
        saved_at = None
        for year in range(first.year, min(last, now).year + 1):
            with self._locks[hash((folder, year)) % len(self._locks)]:
                part = self._year(folder, key, year, now, fetch)
            visible = [r for r in part.rows if start <= r.date <= end]
            if visible:
                rows.extend(visible)
                saved_at = part.saved_at
            if part.stale:
                stale_times.append(part.saved_at)
        return YieldSeries(key, tuple(rows), min(stale_times, default=saved_at), bool(stale_times))

    def _year(self, folder, key, year, now, fetch):
        tail = year == now.year
        tail_path = folder / f"tail-{year}.json"
        path = tail_path if tail else folder / f"{year}.json"
        with C._guard:
            saved = self._memory.get(path)
        if saved is None:
            saved = _read(path, key, year)
            if saved:
                with C._guard:
                    self._memory[path] = saved
        if not tail and saved:
            return saved.series
        if not tail:
            saved = _read(tail_path, key, year)

        def stale():
            # A forced failure invalidates freshness even if the original TTL outlasts the cooldown.
            C._note_stale_ts(saved.series.saved_at)
            series = replace(saved.series, stale=True)
            if tail:
                with C._guard:
                    self._memory[path] = replace(saved, series=series)
            return series

        # Share the core negative cache, including Retry-After, across manual clicks.
        failure_key = ("yield", path)
        try:
            _neg_check(failure_key)
        except C.CompositeError:
            if saved:
                return stale()
            raise
        since = REFRESH_SINCE.get()
        if saved and tail and not saved.series.stale and time.monotonic() - saved.stamp < self.tail_ttl:
            if since is None or saved.refreshed >= since:
                return saved.series

        first = dt.date(year, 1, 1)
        if saved and tail:
            first = max(first, session_date(saved.series.as_of) - dt.timedelta(days=14))
        lo, hi = first.isoformat(), (now if tail else dt.date(year, 12, 31)).isoformat()
        try:
            fresh = self._fetch(key, lo, hi, fetch)
            if saved and (not fresh.rows or fresh.as_of < saved.series.as_of):
                raise C.CompositeError("Refresh omitted the latest saved yield.", kind="upstream")
            if not fresh.rows:
                return fresh
        except C.CompositeError as exc:
            _neg_store(failure_key, exc)
            if saved:
                return stale()
            raise

        merged = {r.date: r for r in saved.series.rows} if saved else {}
        merged.update((r.date, r) for r in fresh.rows)
        series = YieldSeries(key, tuple(merged.values()), time.time())
        if not _write(path, series):
            if saved:
                return stale()
            # A first fetch still has useful data even without a writable cache.
            return fresh
        entry = _Partition(series, time.monotonic(), time.monotonic_ns() if since is not None else -1)
        with C._guard:
            C._neg.pop(failure_key, None)
            self._memory[path] = entry
        return series

    @staticmethod
    def _fetch(key, lo, hi, fetch):
        try:
            result = C._collect(lambda: YieldSeries(key, tuple(fetch(key, lo, hi))))
            if isinstance(result, C.Partial):
                C._serve(result)
                raise C.CompositeError("Incomplete sovereign yield refresh.", kind="upstream")
            if any(not lo <= r.date <= hi for r in result.rows):
                raise ValueError("Observation outside requested window")
            return result
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            raise C.CompositeError("Invalid sovereign yield response.", kind="upstream") from exc


HISTORY = YieldStore()
