"""Pages of filings at the SEC: each fetched once, and ahead of the code that reads them.

The ratios read a company's figures one after the other, and which page comes next depends on the last. That order stays
as it is. Here the pages it will come to are fetched side by side meanwhile, at the pace the SEC allows, and kept for a few
minutes: the reader then finds them, and a page that serves two statements is asked for once.

A page fetched ahead that fails is no failure of the view: the reader asks for it and says what is missing. Only when the SEC
goes silent (SILENT pages in a row that were waited for in vain) are further pages refused for SILENT_S, so that a stalled source
costs a view one or two waits and not fifty."""

from __future__ import annotations

import contextvars
import threading
import time

import composite as C

from ..core.cache import REFRESH_SINCE
from ..core.contract import kind_of, stopping, time_left

KEEP_S = 300.0                      # a filing does not change; its pages are only kept for the views asked for together
KEEP = 300                          # pages, read into rows (some 20 KB each)
SILENT, SILENT_S, WAITED_S = 3, 20.0, 5.0
WORKERS = 6                         # more than the pace needs at a usual 0.4 s a page, enough when the SEC takes three times as long

_guard = threading.Lock()
_kept = C.LRUDict(KEEP)             # url -> [future, asked at (monotonic), the same in ns, cut short by its own view's budget?]
_silent = [0.0, None, 0]            # until when no page is asked for, what the last timeout said, and how many came in a row

AHEAD = contextvars.ContextVar("filing_pages_ahead", default=None)      # the Ahead of the view running in this context


def clear():
    with _guard:
        _kept.clear()
        _silent[:] = [0.0, None, 0]


def once(url, fetch):
    """fetch() of this page, once for everyone who asks within KEEP_S; None is an answer too (no such page). A failure is not kept,
    and those who waited for it share it, unless only the budget of the view that asked had run out: then they ask themselves."""
    while True:
        since = REFRESH_SINCE.get()
        with _guard:
            at = _kept.get(url)
            if at and (time.monotonic() - at[1] > KEEP_S or (since is not None and at[0].done() and at[2] < since)):
                at = None
            mine = at is None
            if mine:
                if time.monotonic() < _silent[0]:
                    raise C.CompositeError(_silent[1], kind="timeout")
                at = _kept[url] = [C.cf.Future(), time.monotonic(), time.monotonic_ns(), False]
        if mine:
            break
        left = time_left()
        try:
            return at[0].result(timeout=left)
        except C.cf.TimeoutError:
            raise C.CompositeError("SEC EDGAR did not answer in time.", kind="timeout") from None
        except C.CompositeError:
            if not at[3]:
                raise
    try:
        got = fetch()
    except BaseException as e:
        left = time_left()
        at[3] = stopping() or (left is not None and left <= 0.5) or not isinstance(e, C.CompositeError)
        with _guard:
            if _kept.get(url) is at:
                _kept.pop(url)
            if not at[3] and kind_of(e) == "timeout" and time.monotonic() - at[1] >= WAITED_S:
                _silent[1:] = [str(e), _silent[2] + 1]
                if _silent[2] >= SILENT:
                    _silent[0], _silent[2] = time.monotonic() + SILENT_S, 0
        at[0].set_exception(e if isinstance(e, C.CompositeError) else C.CompositeError("SEC EDGAR page could not be read.", kind="upstream"))
        raise
    with _guard:
        _silent[2] = 0
    at[0].set_result(got)
    return got


def _quiet(fn, args):
    """Run fn for what it leaves in the caches. What it would say about its answer is said to the view when the view reads it."""
    for notes in (C._PARTIAL_NOTES, C._FALLBACK_NOTES, C._STALE_NOTES):
        notes.set(None)
    try:
        fn(*args)
    except C.CompositeError:
        pass


class Ahead:
    """The threads of one view that fetch what it will read later. close() drops what has not begun."""

    def __init__(self):
        self.jobs, self.pages, self.closed = C.cf.ThreadPoolExecutor(max_workers=8), C.cf.ThreadPoolExecutor(max_workers=WORKERS), False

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
        self.closed = True
        for pool in (self.jobs, self.pages):
            pool.shutdown(wait=False, cancel_futures=True)
