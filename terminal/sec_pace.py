"""How fast the terminal may ask the SEC (sec.gov and every host under it).

The SEC allows 10 requests a second from one address, whatever they ask for and whichever program asks. The page server and the
data services are separate processes, so each has a fixed share, and the shares together never pass TOTAL. Inside a process every
request to the SEC takes its turn at one Pace, whatever provider policy, view or library it comes from: Pace keeps the
starts further apart than a second divided by the share, so no second of the clock holds more of them than the share."""

from __future__ import annotations

import asyncio
import functools
import os
import threading
import time
import urllib.parse

import local_paths

TOTAL = 9
SHARES = {"page": 6, "v5": 3, "v4": 1}          # the page server gives one of its six to the legacy service where that runs
MARGIN = 1.05                                   # the starts of one share spread over this many seconds, not over exactly one


def legacy_runs() -> bool:
    return (os.environ.get("TERMINAL_WITH_V4", "").strip().lower() in ("1", "true", "yes")
            or (local_paths.RUN_DIR / "v4.json").exists())


def share(process: str) -> int:
    """Requests a second for this process: "page", "v5" or "v4"."""
    return SHARES[process] - (1 if process == "page" and legacy_runs() else 0)


def is_sec(url) -> bool:
    try:
        host = (urllib.parse.urlsplit(str(url)).hostname or "").rstrip(".").lower()
    except ValueError:
        return False
    return host == "sec.gov" or host.endswith(".sec.gov")


class Pace:
    """Turns, in the order they were asked for. rate: a function giving the requests a second."""

    def __init__(self, rate):
        self.rate, self.lock = rate, threading.Lock()
        self.next, self.last = 0.0, float("-inf")       # when the next turn is due; when the last one was really taken

    def _due(self, until):
        gap = MARGIN / self.rate()
        with self.lock:
            due = max(time.monotonic(), self.next)
            if until is not None and due > until:
                return None                             # nobody waits for a turn that comes too late, and nobody loses one to it
            self.next = due + gap
        return due

    def _wait(self, due):
        """Seconds still to wait; 0 takes the turn. A thread that woke late pushes the next one back, so two never close up."""
        gap = MARGIN / self.rate()
        with self.lock:
            now = time.monotonic()
            left = max(due, self.last + gap) - now
            if left <= 0:
                self.last = now
                self.next = max(self.next, now + gap)
                return 0.0
        return left

    def wait(self, until=None) -> bool:
        """Block until this request may go; False when that would be after `until` (monotonic)."""
        due = self._due(until)
        if due is None:
            return False
        while (left := self._wait(due)) > 0:
            time.sleep(left)
        return True

    async def wait_async(self) -> None:
        due = self._due(None)
        while (left := self._wait(due)) > 0:
            await asyncio.sleep(left)

    def also(self, count: int) -> None:
        """Requests a library sent by itself after its turn (redirects it followed)."""
        if count > 0:
            with self.lock:
                self.next = max(self.next, time.monotonic()) + count * MARGIN / self.rate()


def cover(pace: Pace, *libraries: str) -> None:
    """Make these HTTP libraries take a turn before each request to the SEC, at the call all their users go through."""
    for name in libraries:
        _COVER[name](pace)


def _requests(pace):
    from requests.sessions import Session
    send = Session.send

    @functools.wraps(send)
    def paced(self, request, **kw):                     # a redirect comes through here again
        if is_sec(request.url):
            pace.wait()
        return send(self, request, **kw)
    Session.send = paced


def _aiohttp(pace):
    from aiohttp import ClientSession
    ask = ClientSession._request

    @functools.wraps(ask)
    async def paced(self, method, url, **kw):
        if not is_sec(url):
            return await ask(self, method, url, **kw)
        await pace.wait_async()
        r = await ask(self, method, url, **kw)
        pace.also(len(getattr(r, "history", ()) or ()))
        return r
    ClientSession._request = paced


def _urllib(pace):
    from urllib.request import OpenerDirector
    opened = OpenerDirector.open

    @functools.wraps(opened)
    def paced(self, fullurl, *a, **kw):                 # a redirect comes through here again
        if is_sec(getattr(fullurl, "full_url", fullurl)):
            pace.wait()
        return opened(self, fullurl, *a, **kw)
    OpenerDirector.open = paced


def _httpx(pace):
    import httpx
    send, asend = httpx.Client._send_single_request, httpx.AsyncClient._send_single_request

    @functools.wraps(send)
    def paced(self, request):                           # one hop, redirects included
        if is_sec(request.url):
            pace.wait()
        return send(self, request)

    @functools.wraps(asend)
    async def apaced(self, request):
        if is_sec(request.url):
            await pace.wait_async()
        return await asend(self, request)
    httpx.Client._send_single_request, httpx.AsyncClient._send_single_request = paced, apaced


_COVER = {"requests": _requests, "aiohttp": _aiohttp, "urllib": _urllib, "httpx": _httpx}

PAGE = Pace(lambda: share("page"))              # the page server's; a data service makes its own (scripts/run_backend.py)
