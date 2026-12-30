"""Pages of filings at the SEC: each fetched once, and ahead of the code that reads them.

The ratios read a company's figures one after the other, and which page comes next depends on the last. That order stays
as it is. Here the pages it will come to are fetched side by side meanwhile, at the pace the SEC allows, and kept for a few
minutes: the reader then finds them, and a page that serves two statements is asked for once.

A page fetched ahead that fails is no failure of the view: the reader asks for it and says what is missing. Only when the SEC
goes silent (SILENT pages in a row that were waited for in vain) are further pages refused for SILENT_S, so that a stalled source
costs a view one or two waits and not fifty.

Another AI app (C.OUTSIDE) finds the pages the terminal has, and no card waits for a page such an app is fetching: it takes one of
the places at the most, and what it waited for in vain, last in the line at the SEC, says nothing about the SEC."""

from __future__ import annotations

import contextvars
import threading
import time

import composite as C

from ..core.cache import ON_RESET, REFRESH_SINCE, pressed_since
from ..core.contract import kind_of, stopping, time_left
from .sec_events import PROVIDER

KEEP_S = 300.0                      # a filing does not change; its pages are only kept for the views asked for together
KEEP = 300                          # pages, read into rows (some 20 KB each)
SILENT, SILENT_S, WAITED_S = 3, 20.0, 5.0
DOUBT_S = 1.0                       # after a first page waited for in vain, how long the next is held back to see what becomes of those under way
WORKERS = 4                         # as many as the policy for EDGAR lets run at a time (sec_events.PROVIDER)

_guard, _slots = threading.Lock(), threading.BoundedSemaphore(WORKERS)
_kept = C.LRUDict(KEEP)             # url -> [future, asked at (monotonic), the same in ns, cut short by its own view's budget?, sent at]
_silent = [0.0, None, 0, 0.0, 0]    # until when no page is asked for, what the last timeout said, how many came in a row, when it was, the same in ns

AHEAD = contextvars.ContextVar("filing_pages_ahead", default=None)      # the Ahead of the view running in this context


def clear():
    with _guard:
        _kept.clear()
        _silent[:] = [0.0, None, 0, 0.0, 0]


ON_RESET.append(clear)


def once(url, fetch):
    """fetch() of this page, once for everyone who asks within KEEP_S; None is an answer too (no such page). A failure is not kept,
    and those who waited for it share it, unless only the budget of the view that asked had run out, or a person pressed refresh
    after it was asked for: then they ask themselves."""
    while True:
        since = REFRESH_SINCE.get()
        with _guard:
            at, name = _kept.get(url), C.lane(url)
            if name is not url and not (at and at[0].done()):
                at = _kept.get(name)                # of the other apps' own, also while it is under way
            if at and (time.monotonic() - at[1] > KEEP_S or (since is not None and at[0].done() and at[2] < since)):
                at = None
            mine = at is None
            if mine:
                at = _kept[name] = [C.cf.Future(), time.monotonic(), time.monotonic_ns(), False, time.monotonic()]
        if mine:
            break
        left = time_left()
        try:
            return _wait(at[0], left)
        except C.cf.TimeoutError:
            raise C.CompositeError("SEC EDGAR did not answer in time.", kind="timeout") from None
        except C.CompositeError:
            if not at[3] and not pressed_since(at[2]):
                raise
    try:
        got = _ask(at, fetch)
    except BaseException as e:
        left = time_left()
        at[3] = stopping() or (left is not None and left <= 0.5) or not isinstance(e, C.CompositeError)
        with _guard:
            if _kept.get(name) is at:
                _kept.pop(name)
            if name is url and not at[3] and kind_of(e) == "timeout" and time.monotonic() - at[4] >= WAITED_S:
                _silent[1:] = [str(e), _silent[2] + 1, time.monotonic(), time.monotonic_ns()]
                if _silent[2] >= SILENT:
                    _silent[0], _silent[2] = time.monotonic() + SILENT_S, 0
        at[0].set_exception(e if isinstance(e, C.CompositeError) else C.CompositeError("SEC EDGAR page could not be read.", kind="upstream"))
        raise
    with _guard:
        _silent[2] = 0
        if name is not url and _kept.get(name) is at:       # whole: from now on for everyone
            _kept.pop(name)
            if url not in _kept:
                _kept[url] = at
    at[0].set_result(got)
    return got


def _wait(future, left):
    """future.result(left), given up when the app that asked is gone."""
    end = None if left is None else time.monotonic() + left
    while C.OUTSIDE.get() is not None and not future.done() and (end is None or time.monotonic() < end):
        C.check_caller()
        C.cf.wait([future], timeout=0.1)
    return future.result(timeout=None if end is None else max(0.0, end - time.monotonic()))


def _ask(at, fetch):
    """fetch() when a place is free, and not while the SEC is silent, unless a person has pressed refresh since it went silent."""
    with C.outside_lane(PROVIDER):
        return _in_place(at, fetch)


def _in_place(at, fetch):
    left = time_left()
    if not _slots.acquire(timeout=600 if left is None else max(0.0, left)):
        raise C.CompositeError("SEC EDGAR did not answer in time (too many requests waiting).", kind="timeout")
    try:
        while True:
            with _guard:
                now, pressed = time.monotonic(), pressed_since(_silent[4])
                if now < _silent[0] and not pressed:
                    at[4] = now
                    raise C.CompositeError(_silent[1], kind="timeout")
                if pressed or not _silent[2] or now - _silent[3] >= DOUBT_S:
                    at[4] = now
                    break
            time.sleep(0.05)
        return fetch()
    finally:
        _slots.release()


def _quiet(fn, args):
    """Run fn for what it leaves in the caches. What it would say about its answer is said to the view when the view reads it."""
    for notes in (C._PARTIAL_NOTES, C._FALLBACK_NOTES, C._STALE_NOTES):
        notes.set(None)
    try:
        fn(*args)
    except C.CompositeError:
        pass  # lt-allow: a page fetched ahead that fails is no failure yet: the reader asks for it again and says what is missing


class Ahead:
    """The threads of one view that fetch what it will read later. close() drops what has not begun."""

    def __init__(self):
        self.lock, self.shared = threading.Lock(), {}
        self.jobs, self.pages, self.closed = C.cf.ThreadPoolExecutor(max_workers=8), C.cf.ThreadPoolExecutor(max_workers=WORKERS), False

    def once(self, key, fetch):
        """fetch() once for this view, for what is too large to keep after it."""
        with self.lock:
            f, mine = self.shared.get(key), key not in self.shared
            if mine:
                f = self.shared[key] = C.cf.Future()
        if mine:
            try:
                f.set_result(fetch())
            except BaseException as e:
                with self.lock:
                    self.shared.pop(key, None)          # asked again by the next, as without this
                f.set_exception(e)
        try:
            return f.result(timeout=time_left())
        except C.cf.TimeoutError:
            raise C.CompositeError("SEC EDGAR did not answer in time.", kind="timeout") from None

    def job(self, fn, *args):
        self._go(self.jobs, fn, args)

    def page(self, fn, *args):
        self._go(self.pages, fn, args)

    def _go(self, pool, fn, args):
        try:
            if not self.closed:
                pool.submit(_quiet, fn, args)
        except RuntimeError:                # closed by the view meanwhile
            pass

    def close(self):
        self.closed, self.shared = True, {}
        for pool in (self.jobs, self.pages):
            pool.shutdown(wait=False, cancel_futures=True)
