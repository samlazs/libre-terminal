"""On-demand sovereign history, independent of the rolling curve snapshot cache."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from contextvars import ContextVar
from dataclasses import asdict, dataclass, replace

import composite as C
from composite.core.cache import REFRESH_SINCE, _neg_check, _neg_store

from .sovereign import Loader, Observation, YieldKey, YieldSeries, session_date

VERSION = 1
today = dt.date.today
_APAC = {"AU", "CN", "JP", "KR", "NZ", "SG"}


# Only an ordinary incremental tail may skip an archive covering already saved sessions.
_OVERLAP = ContextVar("yield_overlap", default=None)


def archive_start(key, lo):
    overlap = _OVERLAP.get()
    if overlap and overlap[:2] == (key, lo):
        return session_date(overlap[2]) + dt.timedelta(days=1)
    return session_date(lo)


@dataclass(frozen=True)
class _Partition:
    series: YieldSeries
    stamp: float
    refreshed: int = -1
    through: str = ""
    fallbacks: tuple = ()
    blanked: tuple = ()

    def serve(self):
        return _serve(self.series, self.fallbacks, self.blanked)


def _serve(series, fb, bn):
    if fb or bn:
        return C._serve(C.Partial(series, fallbacks=fb, blanked=bn))
    return series


def _read(path, key, year):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data["version"] != VERSION or data["key"] != asdict(key):
            return None
        stamp = data["saved_at"]
        if type(stamp) not in (int, float) or not 0 < stamp <= time.time() + 60:
            return None
        rows = tuple(Observation(**r) for r in data["rows"])
        if not rows or any(int(r.date[:4]) != year for r in rows):
            return None
        return _Partition(YieldSeries(key, rows, stamp), C._mono(stamp), through=data.get("through", ""),
                          fallbacks=tuple(data.get("fb", ())), blanked=tuple(data.get("bn", ())))
    except (OSError, KeyError, TypeError, ValueError, OverflowError):
        return None


def _write(path, entry):
    series = entry.series
    # _write_json is best effort and swallows OSError. Only promote a confirmed write.
    data = {"version": VERSION, "key": asdict(series.key), "saved_at": series.saved_at,
            "through": entry.through, "fb": list(entry.fallbacks), "bn": list(entry.blanked),
            "rows": [{k: v for k, v in asdict(row).items() if v is not None} for row in series.rows]}
    try:
        C._write_json(path, data)
        return json.loads(path.read_text(encoding="utf-8")) == data
    except (OSError, ValueError):
        return False


class YieldStore:
    """Keep the previous year refreshable through January 21 for publication lags.

    A former tail remains a fallback until a full fetch seals that year on its next read.
    Locks are striped to bound memory even when many different year ranges are requested; other AI apps have half of them for themselves.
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
        horizon = now + dt.timedelta(days=1) if key.country in _APAC else now
        folder = C.CACHE_DIR / f"yields-v{VERSION}" / C.disk_name("", "_".join(key.feed) + f"_{key.tenor}Y")
        rows, stale_times = [], []
        saved_at = None
        for year in range(first.year, min(last, horizon).year + 1):
            try:
                with self._locks[hash(C.lane((folder, year))) % 32 + (0 if C.OUTSIDE.get() is None else 32)]:
                    part = self._year(folder, key, year, now, horizon, fetch)
            except C.CompositeError:
                # Until its first session is saved, a failing new year must not hide the saved ones.
                if not rows or year < now.year or year == now.year and (now.month > 1 or now.day > 21):
                    raise
                C._note_stale_ts(saved_at)
                stale_times.append(saved_at)
                continue
            visible = [r for r in part.rows if start <= r.date <= end]
            if visible:
                rows.extend(visible)
                saved_at = part.saved_at
            if part.stale:
                stale_times.append(part.saved_at)
        return YieldSeries(key, tuple(rows), min(stale_times, default=saved_at), bool(stale_times))

    def _year(self, folder, key, year, now, horizon, fetch):
        grace = year == now.year - 1 and now.month == 1 and now.day <= 21
        tail = year >= now.year or grace
        hi = min(horizon, dt.date(year, 12, 31)).isoformat()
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
            return saved.serve()
        if not tail:
            saved = _read(tail_path, key, year)

        def stale():
            # A forced failure invalidates freshness even if the original TTL outlasts the cooldown.
            C._note_stale_ts(saved.series.saved_at)
            entry = replace(saved, series=replace(saved.series, stale=True))
            if tail:
                with C._guard:
                    self._memory[path] = entry
            return entry.serve()

        # Share the core negative cache: a rate limit and a disk that takes nothing hold for manual clicks too.
        failure_key = ("yield", path)
        try:
            _neg_check(failure_key)
        except C.CompositeError:
            if saved:
                return stale()
            raise
        since = REFRESH_SINCE.get()
        # First January read requests the entire prior year, even if December's tail is warm.
        overlap = saved and tail and (not grace or saved.through == hi)
        if overlap and not saved.series.stale and time.monotonic() - saved.stamp < self.tail_ttl:
            if since is None or saved.refreshed >= since:
                return saved.serve()

        first = dt.date(year, 1, 1)
        if overlap:
            first = max(first, session_date(saved.series.as_of) - dt.timedelta(days=14))
        lo = first.isoformat()
        try:
            incremental = overlap and not grace and since is None
            token = _OVERLAP.set((key, lo, saved.series.as_of) if incremental else None)
            try:
                fresh, fb, bn = self._fetch(key, lo, hi, fetch)
            finally:
                _OVERLAP.reset(token)
            if saved and (not fresh.rows or fresh.as_of < saved.series.as_of):
                raise C.CompositeError("Refresh omitted the latest saved yield.", kind="upstream")
            if not fresh.rows:
                return _serve(fresh, fb, bn)
        except C.CompositeError as exc:
            _neg_store(failure_key, exc)
            if saved:
                return stale()
            raise

        merged = {r.date: r for r in saved.series.rows} if saved else {}
        # Notes are partition-wide. Keep them while any saved session survives the merge.
        if saved and merged.keys() - {r.date for r in fresh.rows}:
            fb = tuple(dict.fromkeys(saved.fallbacks + fb))
            bn = tuple(dict.fromkeys(saved.blanked + bn))
        merged.update((r.date, r) for r in fresh.rows)
        series = YieldSeries(key, tuple(merged.values()), time.time())
        entry = _Partition(series, time.monotonic(), time.monotonic_ns() if since is not None else -1, hi, fb, bn)
        if not _write(path, entry):
            _neg_store(failure_key, C.CompositeError("Could not save yield history."), for_all=True)
            if saved:
                return stale()
            # A first fetch still has useful data even without a writable cache.
            return _serve(fresh, fb, bn)
        with C._guard:
            C._neg.pop(failure_key, None)
            self._memory[path] = entry
        return entry.serve()

    @staticmethod
    def _fetch(key, lo, hi, fetch):
        try:
            result = C._collect(lambda: YieldSeries(key, tuple(fetch(key, lo, hi))))
            fb = bn = ()
            if isinstance(result, C.Partial):
                partial = result
                result = partial.value
                if partial.short:
                    raise C.CompositeError("Incomplete sovereign yield refresh.", kind="upstream")
                fb, bn = tuple(partial.fallbacks), tuple(partial.blanked)
            if any(not lo <= r.date <= hi for r in result.rows):
                raise ValueError("Observation outside requested window")
            return result, fb, bn
        except (OSError, TypeError, ValueError, OverflowError) as exc:
            raise C.CompositeError("Invalid sovereign yield response.", kind="upstream") from exc


HISTORY = YieldStore()
