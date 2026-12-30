"""How fast the terminal may ask the SEC (sec.gov and every host under it).

The SEC allows 10 requests a second from one address, whatever they ask for and whichever program asks. The page server and the
data services are separate processes, so each has a fixed share, and the shares together never pass TOTAL. Inside a process every
request to the SEC goes through one Pace (OURS), whatever provider policy, view or library it comes from, in two steps:
  turn()    before a connection is looked for: a queue, whoever has least time left first.
  sent()    right before the request is written to its connection, inside the library. Here the requests are kept further
            apart than a second divided by the share, so no second of the clock holds more of them than the share.
Another AI app comes after everything the terminal asks for itself (behind). What it asks through the page server or a data service
counts there. Its own program (terminal/mcp_server.py), of which any number may run, has no share: it borrows each turn from the page
server right before it writes (Borrowed, lend), out of the page server's share.
A redirect that a library follows by itself, and a request it repeats, come through both like any other: cover() hooks each
library where one request is written, not where a caller asks for a page."""

from __future__ import annotations

import asyncio
import bisect
import contextlib
import contextvars
import functools
import http.client
import importlib.util
import itertools
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import local_paths

TOTAL = 9
SHARES = {"page": 6, "v5": 3, "v4": 1}          # the page server gives one of its six to the legacy service where that runs
MARGIN = 1.05                                   # the requests of one share spread over this many seconds, not over exactly one
PATIENCE_S = 30.0                               # the time left of a request that does not say: it is overtaken by others, not for ever


def legacy_runs() -> bool:
    return (os.environ.get("TERMINAL_WITH_V4", "").strip().lower() in ("1", "true", "yes")
            or (local_paths.RUN_DIR / "v4.json").exists())


def share(process: str) -> int:
    """Requests a second for this process: "page", "v5" or "v4"."""
    return SHARES[process] - (1 if process == "page" and legacy_runs() else 0)


def is_sec(url) -> bool:
    try:
        return is_sec_host(urllib.parse.urlsplit(str(url)).hostname)
    except ValueError:
        return False


def is_sec_host(host) -> bool:
    host = (host or "").rstrip(".").lower()
    return host == "sec.gov" or host.endswith(".sec.gov")


class TooLate(Exception):
    """The turn of a request comes after the moment it was given (no OSError: urllib would wrap it into one of its own)."""


class NoTurns(Exception):
    """The page server that lends the turns does not answer (Borrowed)."""


behind = lambda: False                          # is the request under way here one of another AI app? It waits while any other does.  # noqa: E731
still_wanted = lambda: None                     # raises when nobody waits for that request any more  # noqa: E731

_held = contextvars.ContextVar("sec_turn", default=(False, None))       # of the request under way here: has it had its turn, and until when may it wait


class Pace:
    """rate: a function giving the requests a second."""

    def __init__(self, rate):
        self.rate, self.lock = rate, threading.Lock()
        self.queue, self.count = [], itertools.count()  # those waiting for their turn: (behind the others?, until, order of asking)
        self.next = 0.0                                 # when the next turn is due
        self.last = float("-inf")                       # when a request was last written

    def _enter(self, until):
        me = (bool(behind()), time.monotonic() + PATIENCE_S if until is None else until, next(self.count))
        with self.lock:
            bisect.insort(self.queue, me)
        return me

    def _leave(self, me):
        with self.lock:
            if me in self.queue:
                self.queue.remove(me)

    def _step(self, me, until):
        """Seconds to sleep before asking again; 0 is the turn, None says it would come after `until`."""
        gap = MARGIN / self.rate()
        with self.lock:
            now, place = time.monotonic(), self.queue.index(me)
            due = max(now, self.next) + place * gap
            if until is not None and due > until:
                return None                             # nobody waits for a turn that comes too late, and nobody loses one to it
            if place or due > now:
                return min(due - now, gap)              # not longer: those in front may give up
            self.queue.remove(me)
            self.next = now + gap
        return 0.0

    def wait(self, until=None) -> bool:
        """Block until it is this request's turn; False when that would be after `until` (monotonic)."""
        me = self._enter(until)
        try:
            while left := self._step(me, until):
                time.sleep(left)
                still_wanted()
        finally:
            self._leave(me)
        return left is not None

    async def wait_async(self, until=None) -> bool:
        me = self._enter(until)
        try:
            while left := self._step(me, until):
                await asyncio.sleep(left)
                still_wanted()
        finally:
            self._leave(me)
        return left is not None

    def turn(self, until=None) -> None:
        """wait(), unless the request under way has had its turn already. until: also for the redirects that follow it."""
        had, before = _held.get()
        until = before if until is None else until
        if not had:
            if not self.wait(until):
                raise TooLate("too many requests waiting for the SEC")
            _held.set((True, until))

    async def turn_async(self) -> None:
        had, until = _held.get()
        if not had:
            if not await self.wait_async(until):
                raise TooLate("too many requests waiting for the SEC")
            _held.set((True, until))

    def _write(self):
        """Seconds until a request may be written; 0 takes the place."""
        gap = MARGIN / self.rate()
        with self.lock:
            now = time.monotonic()
            left = self.last + gap - now
            if left > 0:
                return left
            self.last = now
        return 0.0

    def sent(self) -> None:
        """The last thing before a request is written. The next one from here needs a turn of its own."""
        self.turn()
        while left := self._write():
            time.sleep(left)
        _held.set((False, _held.get()[1]))

    async def sent_async(self) -> None:
        await self.turn_async()
        while left := self._write():
            await asyncio.sleep(left)
        _held.set((False, _held.get()[1]))


FRESH_S = 0.1                                   # a borrowed turn that took longer to arrive is given up: the seconds counted here would not be the SEC's
LEND_PATH = "/api/sec-turn"
_local = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def lend(seconds: float) -> dict:
    """The page server's side: one turn of OURS for a program that writes its request as soon as it hears of it. `waited` lets that
    program tell how long the word took. TooLate when none comes free within `seconds`."""
    came = time.monotonic()
    with asking():
        OURS.turn(until=came + max(0.0, min(float(seconds), PATIENCE_S)))
        OURS.sent()
    return {"waited": time.monotonic() - came}


class Borrowed:
    """In place of a Pace in a program beside the terminal: each request takes its turn from the page server at port().
    still_wanted: raises when nobody waits for the request any more."""

    def __init__(self, port, still_wanted=lambda: None):
        self.port, self.still_wanted = port, still_wanted

    def turn(self, until=None) -> None:
        """Nothing is taken yet: a turn is only good at the moment it is given. Notes how long the request may wait."""
        _held.set((True, _held.get()[1] if until is None else until))

    def sent(self) -> None:
        until = _held.get()[1] or time.monotonic() + PATIENCE_S
        while True:
            self.still_wanted()
            asked = time.monotonic()
            if asked >= until or (waited := self._ask(until - asked)) is None:
                raise TooLate("too many requests waiting for the SEC")
            if time.monotonic() - asked - waited <= FRESH_S:
                return

    def _ask(self, seconds):
        """How long the page server waited for the turn it gives, None when it has none in time."""
        req = urllib.request.Request(f"http://127.0.0.1:{self.port()}{LEND_PATH}", data=json.dumps({"seconds": seconds}).encode(),
                                     headers={"Content-Type": "application/json"})
        try:
            with _local.open(req, timeout=seconds + 5) as r:
                return float(json.loads(r.read(1000))["waited"])
        except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError) as e:
            self.still_wanted()
            if getattr(e, "code", None) == 504:
                return None
            raise NoTurns("Libre Terminal did not answer, and only it may ask the SEC. Is it still running?") from None


@contextlib.contextmanager
def asking():
    """Around one call of a library: a turn taken for it, and not used, ends with it."""
    token = _held.set((False, _held.get()[1]))
    try:
        yield
    finally:
        _held.reset(token)


def cover(*libraries: str) -> None:
    """Send every request of these HTTP libraries to the SEC through OURS, once each. "http" is Python's own (urllib) and what requests is built on.
    One that is not installed here sends nothing."""
    for name in libraries:
        if name not in _covered and importlib.util.find_spec(name) is not None:
            _COVER[name]()
            _covered.add(name)


def _http():
    from http.client import HTTPConnection
    end = HTTPConnection.endheaders

    @functools.wraps(end)
    def paced(self, *a, **kw):                          # every request of every connection, once its headers are complete
        line = (self._buffer[0] if self._buffer else b"").split(b" ")       # a plain proxy is asked for the whole address
        if is_sec_host(getattr(self, "_tunnel_host", None) or self.host) or (len(line) > 1 and is_sec(line[1].decode("latin-1"))):
            OURS.turn()
            if self.sock is None and self.auto_open:
                self.connect()                          # may take a while: not between sent() and the request
            OURS.sent()
        return end(self, *a, **kw)
    HTTPConnection.endheaders = paced


def _requests():
    from requests.sessions import Session
    send = Session.send

    @functools.wraps(send)
    def paced(self, request, **kw):                     # a redirect comes through here again
        if not is_sec(request.url):
            return send(self, request, **kw)
        with asking():
            OURS.turn()                                 # before its connection is opened: that would be idle meanwhile
            return send(self, request, **kw)
    Session.send = paced
    cover("http")


def _aiohttp():
    from aiohttp import BaseConnector, ClientRequest, ClientSession
    ask, connect, send = ClientSession._request, BaseConnector.connect, ClientRequest.send

    @functools.wraps(ask)
    async def asked(self, method, url, **kw):
        if not is_sec(url):
            return await ask(self, method, url, **kw)
        with asking():
            await OURS.turn_async()                     # here the time limit of the request has not begun
            return await ask(self, method, url, **kw)

    @functools.wraps(connect)
    async def connected(self, req, *a, **kw):           # each redirect
        if is_sec(req.url):
            await OURS.turn_async()
        return await connect(self, req, *a, **kw)

    @functools.wraps(send)
    async def paced(self, conn):
        if is_sec(self.url):
            await OURS.sent_async()
        return await send(self, conn)
    ClientSession._request, BaseConnector.connect, ClientRequest.send = asked, connected, paced


WRITES = ("http11.send_request_headers.started", "http2.send_request_headers.started")      # httpcore says so right before it does


def _httpx():
    import httpx
    send, asend = httpx.Client._send_single_request, httpx.AsyncClient._send_single_request

    @functools.wraps(send)
    def paced(self, request):                           # one hop, redirects included
        if not is_sec(request.url):
            return send(self, request)
        before = request.extensions.get("trace")

        def trace(name, info):
            if name in WRITES:
                OURS.sent()
            if before:
                before(name, info)
        with asking():
            OURS.turn()
            request.extensions = {**request.extensions, "trace": trace}
            return send(self, request)

    @functools.wraps(asend)
    async def apaced(self, request):
        if not is_sec(request.url):
            return await asend(self, request)
        before = request.extensions.get("trace")

        async def trace(name, info):
            if name in WRITES:
                await OURS.sent_async()
            if before:
                await before(name, info)
        with asking():
            await OURS.turn_async()
            request.extensions = {**request.extensions, "trace": trace}
            return await asend(self, request)
    httpx.Client._send_single_request, httpx.AsyncClient._send_single_request = paced, apaced


_COVER = {"http": _http, "requests": _requests, "aiohttp": _aiohttp, "httpx": _httpx}
_covered = set()

OURS = Pace(lambda: share("page"))              # of this process: the page server's, unless a data service says otherwise (scripts/run_backend.py)
