"""HTTP, OpenBB backend calls, URL downloads, and source-contract helpers."""

from __future__ import annotations

import contextlib
import contextvars
import http.client
import json
import os
import re
import selectors
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque

import admission
import composite as C
import local_paths
import sec_pace
import start_state
from version import VERSION

from . import contract as _contract
from .cache import REFRESH_SINCE, pressed_since, stamp

sec_pace.cover("http")              # each request to the SEC is counted where it is written, redirects included

# Backend ports: the launcher passes TERMINAL_V5_PORT / TERMINAL_V4_PORT when other ports are chosen.
V5 = f"http://127.0.0.1:{os.environ.get('TERMINAL_V5_PORT') or 6900}/api/v1"

V4 = f"http://127.0.0.1:{os.environ.get('TERMINAL_V4_PORT') or 6901}/api/v1"


class CompositeError(Exception):
    """A view could not answer. kind is one of core.contract.ERROR_KINDS (None: classified by the server);
    status overrides the HTTP status the UI server answers with (400 for input, 404 for an unknown view)."""

    def __init__(self, msg, *, transient=False, kind=None, retry_after=None, status=None):
        super().__init__(msg)
        self.kind = kind
        # with a kind, "worth retrying" follows from it (contract.RETRYABLE_KINDS); without one, the caller says
        self.transient = kind in ("upstream", "rate_limited", "timeout", "unavailable") if kind else bool(transient)
        self.retry_after = retry_after
        self.status = status


# ---------------------------------------------------------------- who asks: the terminal's own page, or another AI app
# server.py sets OUTSIDE for a request of another AI app (terminal/mcp_outside.py). The mark travels with the request's context, into
# worker threads too, and on to the data service (X-Terminal-Pool), so such a request only ever takes the places kept for it.
OUTSIDE: contextvars.ContextVar = contextvars.ContextVar("outside_caller", default=None)
_HELD: contextvars.ContextVar = contextvars.ContextVar("outside_lanes_held", default=frozenset())


class CallerGone(BaseException):
    """The app that asked has hung up. Not an Exception: no view may take it for a source that failed and go on or remember it."""


class OutsideCaller:
    """One request of another AI app: whether it still waits for the answer, and the connections opened for it. conn: its own
    connection, looked at by check() itself, for a request that no admission.Watch looks after."""

    def __init__(self, conn=None):
        self.gone, self.conn = False, conn
        self._lock = threading.Lock()
        self._socks: list = []

    def check(self):
        if self.gone or (self.conn is not None and admission.gone(self.conn)):
            raise CallerGone

    def track(self, sock):
        with self._lock:
            self._socks.append(sock)
        if self.gone:
            self.hang_up()

    def hang_up(self):
        """End the request: what it reads right now stops, and it asks nothing more."""
        self.gone = True
        with self._lock:
            socks, self._socks = self._socks, []
        for s in socks:
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)


def lane(key):
    """`key` for the page, a key of its own for other AI apps: they never hold a lock, a queue or a failure the page would meet."""
    return key if OUTSIDE.get() is None else ("outside", key)


def check_caller():
    caller = OUTSIDE.get()
    if caller is not None:
        caller.check()


def take(sem, timeout: float) -> bool:
    """sem.acquire(timeout), given up when the app that asked is gone."""
    caller = OUTSIDE.get()
    if caller is None:
        return sem.acquire(timeout=timeout)
    end = time.monotonic() + timeout
    while True:
        caller.check()
        left = end - time.monotonic()
        if sem.acquire(timeout=max(0.0, min(0.1, left))):
            return True
        if left <= 0:
            return False


@contextlib.contextmanager
def outside_lane(provider: str, timeout: float | None = None):
    """Before one of the places a provider's policy allows: other AI apps together take at most a quarter of them (at least one), so the
    page waits for one of their requests at the most. Held through a longer step, it is not taken twice. The page passes at once."""
    held = _HELD.get()
    cap = (PROVIDERS.get(provider) or PROVIDERS["default"])["max_concurrency"]
    if OUTSIDE.get() is None or not cap or provider in held:
        yield
        return
    left = _contract.time_left(timeout or 60.0)
    sem = _sem("outside:" + provider, max(1, cap // 4))
    if not take(sem, max(0.1, left)):
        raise _fail("This source is still busy with other questions from AI apps. Ask again shortly.", kind="timeout")
    token = _HELD.set(held | {provider})
    try:
        yield
    finally:
        _HELD.reset(token)
        sem.release()


def background(fn, *args, name=None):
    """Run fn beside the request, in a thread of its own that outlives it. Only the mark of who asked goes along: work started by another
    AI app takes that app's places, whether or not the app still waits."""
    caller = OutsideCaller() if OUTSIDE.get() is not None else None

    def run():
        OUTSIDE.set(caller)
        fn(*args)
    threading.Thread(target=run, daemon=True, name=name).start()


sec_pace.behind = lambda: OUTSIDE.get() is not None         # at the SEC they come after everything the terminal asks for itself
sec_pace.still_wanted = check_caller

_ORIG_URLOPEN = urllib.request.urlopen
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_RETRY_DELAYS = (0.4, 1.0)          # sleep before the 2nd, 3rd attempt (tests set zeros; the last value repeats)
_NO_RETRY_RE = re.compile(r"(?:[?&]provider=(?:oecd|nasdaq)(?:&|$)|/(?:oecd|nasdaq)/|sdmx\.oecd\.org|stats\.oecd\.org|api\.nasdaq\.com)", re.I)
DEFAULT_UA = "Mozilla/5.0 (compatible; terminal-ui)"
PYTHON_UA = f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]} LibreTerminal/{VERSION}"
BROWSER_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
COOLDOWN_CAP = 600.0                # seconds: a Retry-After longer than this is not believed
# nor a shorter one from these: the wait after the first refusal, the second in a row, the third and every later one. Google
# answers again within a minute or two of a passing burst (31 Dec 2026), and ten minutes without news were the price of one 429
COOLDOWN_STEPS = {"google_news": (60.0, 180.0, 600.0)}
_NET = "net"                        # in retry_on: connection errors and timeouts
# an answer the source cut off or garbled while it was read (RemoteDisconnected is a BadStatusLine): network failures.
# Other HTTPExceptions (InvalidURL, CannotSendRequest) are the client's own errors, never a provider outage.
_READ_FAILURES = (http.client.IncompleteRead, http.client.BadStatusLine, http.client.LineTooLong)

# One outbound policy per provider. timeout: seconds per attempt (a tuple: per attempt); attempts: tries in all;
# retry_on: HTTP statuses (and "net") worth another attempt; max_concurrency: requests in flight at once (None: no
# cap); min_interval: seconds kept between one request's end and the next one's start (not for the SEC's hosts, which all share the
# pace of sec_pace.py); cooldown_on_429: seconds the
# provider is not asked after a 429 without Retry-After (Retry-After wins, capped at COOLDOWN_CAP; 0: no cooldown);
# down_for: seconds the provider is skipped after every attempt failed; ua: User-Agent.
PROVIDERS = {
    "backend":     dict(timeout=45, attempts=3, retry_on=(502, 503, 504, _NET), max_concurrency=None, min_interval=0.0,
                        cooldown_on_429=30, down_for=0, ua="openbb-terminal-ui"),
    # OECD and Nasdaq (direct, or through the backend's provider=oecd / provider=nasdaq) are never retried
    "oecd":        dict(timeout=60, attempts=1, retry_on=(), max_concurrency=None, min_interval=0.0, cooldown_on_429=600,
                        down_for=0, ua="openbb-terminal-ui"),
    "nasdaq":      dict(timeout=45, attempts=1, retry_on=(), max_concurrency=None, min_interval=0.0, cooldown_on_429=120,
                        down_for=0, ua="openbb-terminal-ui",
                        # the data service's own gate in front of Nasdaq (scripts/run_backend.py NASDAQ_*; a test keeps them equal):
                        # slots in flight, seconds between starts, cooldown after a 429 (Retry-After kept within min..max),
                        # longest wait for a slot when the request gives no timeout
                        backend_gate=dict(max_concurrency=4, min_gap=0.15, cooldown=120.0, retry_after_min=30.0,
                                          retry_after_max=600.0, slot_wait=10.0)),
    # FRED's edge stalls browser-like agents and answers the plain Python one; it is not retried on 429
    "fred":        dict(timeout=(15, 25), attempts=2, retry_on=(408, 500, 502, 503, 504, _NET), max_concurrency=4,
                        min_interval=0.0, cooldown_on_429=60, down_for=120,
                        ua=f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]}"),
    # multpl.com: one try (as before the shared client); when it does not answer, its other series fail at once for 2 min.
    # Its outages are a server that accepts no connection (2026-12-05 to 21): connect=3 finds that in 3 s, while a page that is
    # only slow keeps the full 20 s. A card asks for up to 4 series: 4 slots, so none waits for another's timeout
    "multpl":      dict(timeout=20, connect=3, attempts=1, retry_on=(), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=300, down_for=120,
                        ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    # Google News answers 429 to a burst (probed: the 4th query within a few seconds): one at a time, 2.5 s apart, and after a
    # 429 no card asks it anything for 1 minute, then 3, then 10 while it goes on refusing (COOLDOWN_STEPS)
    "google_news": dict(timeout=15, attempts=1, retry_on=(), max_concurrency=1, min_interval=2.5, cooldown_on_429=60,
                        down_for=0, ua="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"),
    # www.eia.gov and api.eia.gov let the plain Python agent in, as FRED does, and answer 403 to a browser's or an unknown program's name (30 Dec 2026)
    "eia":         dict(timeout=60, attempts=2, retry_on=(408, 502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=60, down_for=0, ua=PYTHON_UA),
    # Yahoo v8 single-day chart metadata (active futures settlement base): bounded concurrency, no retries
    "yahoo_chart": dict(timeout=8, attempts=1, retry_on=(), max_concurrency=6, min_interval=0.0,
                        cooldown_on_429=60, down_for=0, ua=BROWSER_UA),
    # Investing.com's calendar service (a page of 200 rows per request): answers 429 to a burst (~13 pages 0.3 s apart,
    # probed 2026-12-04), so one page at a time, a second apart
    "investing":   dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=1.0,
                        cooldown_on_429=300, down_for=120, ua=BROWSER_UA),
    # Robert Shiller's ie_data.xls (shillerdata.com page, file on img1.wsimg.com): the multpl.com fallback; one try,
    # one download at a time, and an unreachable site is skipped for 2 min
    "shiller":     dict(timeout=20, attempts=1, retry_on=(), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=BROWSER_UA),
    # FINRA's public CDN (daily Reg SHO short volume files, ~0.5 MB each): four at a time, one retry; a missing day's
    # file answers 404 (weekend, holiday, not yet published) and is never retried
    "finra_cdn":   dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # FINRA consolidated short interest uses the query API, separate from the daily volume CDN.
    "finra_api":   dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=2, min_interval=0.1,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # Fed Z.1 bulk CSV ZIP (one ~8 MB static file per release, kept on disk 12 h): one download at a time, one retry
    "fed_z1":      dict(timeout=60, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # Fed staff excess bond premium (one ~45 KB CSV, replaced monthly). Only that file: other federalreserve.gov pages keep the default
    "fed_ebp":     dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # Fed staff TIPS curves (one 15 MB CSV, read in memory and reduced; replaced about weekly). Only that file
    "fed_tips":    dict(timeout=35, attempts=1, retry_on=(), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # NY Fed Markets API, repo and reverse repo results (all since 2013 in one 5 MB answer once a day, then ten days at a time)
    "nyfed_rp":    dict(timeout=30, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=120, down_for=60, ua=DEFAULT_UA),
    # NY Fed Markets API, primary dealer statistics (one small JSON per series; down_for=0 so one bad series never blocks the group)
    "nyfed_pd":    dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # NY Fed Markets API, effective federal funds rate with the target range (one small JSON)
    "nyfed_effr":  dict(timeout=12, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=120, down_for=120, ua=DEFAULT_UA),
    # ECB Data Portal, financial-market data (FM: the key interest rates): answers in 4 to 20 s, or not at all (probed
    # 2026-12-19 and 21). One try, then the views use the BIS series for 5 min without waiting again
    "ecb_fm":      dict(timeout=20, attempts=1, retry_on=(), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=300, ua=DEFAULT_UA),
    # SEC EDGAR full-text search index (efts.sec.gov): SEC fair access, under 10 requests a second; the caller sends the
    # SEC User-Agent naming the tool and a contact (composite/equity/sec_events.SEC_UA)
    # It answers 500 to many a first query (8 of 23 probed 2026-12-22) and the same query again works: three tries, and one that
    # fails must not block the others (down_for=0)
    "sec_efts":    dict(timeout=20, attempts=3, retry_on=(500, 502, 503, 504, _NET), max_concurrency=2, min_interval=0.12,
                        cooldown_on_429=600, down_for=0, ua=DEFAULT_UA),
    # Government Publishing Office: bill status files, the Congressional Record (public files, no key)
    "govinfo":     dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=300, down_for=0, ua=DEFAULT_UA),
    # House of Representatives document site: floor schedule and committee calendar, small pages
    "house_docs":  dict(timeout=12, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=300, down_for=60, ua=DEFAULT_UA),
    # Voteview (UCLA) roll-call files, one CSV per chamber and Congress, up to 9 MB
    "voteview":    dict(timeout=30, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=2, min_interval=0.0,
                        cooldown_on_429=300, down_for=60, ua=DEFAULT_UA),
    # USAspending API v2 (Treasury): each question takes 1 to 15 s
    "usaspending": dict(timeout=40, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=6, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # Cboe daily volatility index histories, up to four files for a spot curve
    "cboe_cdn":    dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # New York Fed core trend inflation (one ~70 KB CSV per monthly release)
    "nyfed_mct":   dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # Treasury Office of Financial Research daily Financial Stress Index CSV
    "ofr_fsi":     dict(timeout=20, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # BIS statistics API v1 (one CSV of up to 1 MB per dataset, kept 12 h): answers in 0.4 to 4 s (probed 2026-12-21).
    # down_for=0: a dataset that fails must not blank the others. The policy rates use API v2 under the default policy
    "bis_sdmx":    dict(timeout=18, attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=3, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=DEFAULT_UA),
    # IMF SDMX 2.1, World Economic Outlook only (one 1.2 MB file per edition, kept 12 h): answers in 1 to 2 s (probed 2026-12-22;
    # the IMF DataMapper took 11 to 45 s and refuses browser-like agents). The backend's own IMF requests are not covered here
    "imf_weo":     dict(timeout=20, attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    # Eurostat statistics API (three small JSON files for the Country Monitor, kept 6 h): answers in about 1 s (probed 2026-12-22).
    # Three at once beside the view's other sources, about 13 s when it hangs: the OECD's figures stand when it does not answer
    "eurostat":    dict(timeout=(8, 4), attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=3, min_interval=0.0,
                        cooldown_on_429=300, down_for=60, ua=DEFAULT_UA),
    # SEC BDC Data Sets (www.sec.gov monthly ZIPs, read by byte ranges of up to 4 MB): one request at a time; the caller sends the
    # SEC User-Agent. Only that folder: EDGAR and the rest of www.sec.gov keep their own policy
    "sec_bdc":     dict(timeout=45, attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=1, min_interval=0.12,
                        cooldown_on_429=600, down_for=60, ua=DEFAULT_UA),
    # SEC Form 13F Data Sets (www.sec.gov quarterly ZIPs of ~110 MB, read by byte ranges of 8 MB): the same rules, only for those files
    "sec_13f":     dict(timeout=45, attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=1, min_interval=0.12,
                        cooldown_on_429=600, down_for=60, ua=DEFAULT_UA),
    # FDIC BankFind Suite API (banks.data.fdic.gov, redirected to api.fdic.gov)
    "fdic":        dict(timeout=40, attempts=2, retry_on=(408, 502, 503, 504, _NET), max_concurrency=4, min_interval=0.0,
                        cooldown_on_429=120, down_for=0, ua=BROWSER_UA),
    # Anonymous SWEA group and single-series requests draw from the same two rolling quotas.
    "riksbank":    dict(timeout=60, attempts=1, retry_on=(), max_concurrency=1, min_interval=0.0,
                        cooldown_on_429=60, down_for=0, ua=DEFAULT_UA),
    # CNBC quotes and daily yield bars (two hosts, undocumented): one shared policy, so a 429 on either stops both
    "cnbc":        dict(timeout=10, attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=2, min_interval=0.1,
                        cooldown_on_429=300, down_for=0, ua=DEFAULT_UA),
    # Yahoo Finance earnings-call transcripts (composite/equity/transcripts.py): cookie and crumb, asked with curl_cffi in a session
    # of its own, never yfinance's. A JSON of about 1 MB in 0.1 to 0.8 s (probed 2026-12-22). down_for=0: a refused crumb (401) is
    # asked again with a new one at once
    "yahoo_transcript": dict(timeout=(12, 6), attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=2, min_interval=0.0,
                             cooldown_on_429=300, down_for=0, ua=BROWSER_UA),
    # DefeatBeta's transcript archive on Hugging Face: byte ranges of a 2.3 GB file, up to 4 MB each. Only that data set
    "hf_defeatbeta": dict(timeout=20, attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=2, min_interval=0.0,
                          cooldown_on_429=300, down_for=60, ua=DEFAULT_UA),
    # Crypto venues' public market data, small JSON answers in 0.2 to 0.3 s (probed 2026-12-22). OKX allows 20 requests in 2 s per
    # address and is asked 14 at once a minute; Bybit answers 403 to some countries; Deribit's ticker allows one request a second, its book
    # summaries 20. Only these paths of the three hosts
    **{k: dict(timeout=(6, 4), attempts=2, retry_on=(502, 503, 504, _NET), max_concurrency=8, min_interval=0.0, cooldown_on_429=60,
               down_for=0, ua=DEFAULT_UA) for k in ("okx", "bybit", "deribit_api")},
    # CoinMetrics community API: ten years of a coin by day is one 2 MB answer in 0.5 to 1 s (probed 2026-12-22), kept 3 h. It allows
    # 6,000 requests in 20 s
    "coinmetrics": dict(timeout=(20, 12), attempts=2, retry_on=(500, 502, 503, 504, _NET), max_concurrency=2, min_interval=0.0,
                        cooldown_on_429=60, down_for=60, ua=DEFAULT_UA),
    # USDA Foreign Agricultural Service PSD bulk CSV ZIPs: bounded single attempt with short connect timeout and 2 min outage gate
    "usda_fas":    dict(timeout=35, connect=5, attempts=1, retry_on=(), max_concurrency=2, min_interval=0.0,
                        cooldown_on_429=300, down_for=120, ua=DEFAULT_UA),
    "default":     dict(timeout=60, attempts=2, retry_on=(408, 502, 503, 504, _NET), max_concurrency=None, min_interval=0.0,
                        cooldown_on_429=60, down_for=0, ua=DEFAULT_UA),
}

_state_lock = threading.Lock()
_cool: dict = {}                    # cooldown key -> monotonic time the provider may be asked again
_refusals: dict = {}                # cooldown key -> refusals (429) in a row
_down: dict = {}                    # provider -> (monotonic time it may be asked again, message, when that was noted in ns)
_sems: dict = {}                    # provider -> BoundedSemaphore
_pace: dict = {}                    # provider -> monotonic time the next request may start
_refused: dict = {}                 # local data service (C.V5, C.V4) -> (monotonic time it last refused a connection, message, the same time in ns)
REFUSED_FOR_S = 1.5                 # that long its other requests fail at once: Windows takes 2 s to say a local port is closed


# Quota usage survives cache invalidation and manual refresh. Only the last day's cap can matter.
_riks_calls = deque(maxlen=1000)


def _reserve_riks_call():
    """Count attempts, including failures. Recheck a preceding request's 429 after taking the slot."""
    with _state_lock:
        now = time.monotonic()
        until = _cool.get("riksbank", 0.0)
        if len(_riks_calls) >= 5:
            until = max(until, _riks_calls[-5] + 60)
        if len(_riks_calls) == _riks_calls.maxlen:
            until = max(until, _riks_calls[0] + 86400)
        if until > now:
            raise _fail("Riksbank request limit reached.", kind="rate_limited", retry_after=until - now)
        _riks_calls.append(now)


def _no_retry(url: str) -> bool:
    return bool(_NO_RETRY_RE.search(str(url or "")))


def provider_of(url: str) -> str:
    """The policy a URL falls under (PROVIDERS key)."""
    u = str(url or "")
    low = u.lower()
    if re.search(r"[?&]provider=oecd(?:&|$)|/oecd/|oecd\.org", low):
        return "oecd"
    if re.search(r"[?&]provider=nasdaq(?:&|$)|/nasdaq/|api\.nasdaq\.com", low):
        return "nasdaq"
    if u.startswith((C.V5, C.V4)):
        return "backend"
    host = low.split("/")[2] if "://" in low else ""
    if host == "api.riksbank.se":
        return "riksbank"
    if host.endswith("stlouisfed.org"):
        return "fred"
    if host in ("www.eia.gov", "api.eia.gov"):
        return "eia"
    if host.endswith("multpl.com"):
        return "multpl"
    if host == "news.google.com":
        return "google_news"
    if host.endswith("investing.com"):
        return "investing"
    if host.endswith("shillerdata.com"):
        return "shiller"
    if host == "cdn.finra.org":
        return "finra_cdn"
    path = urllib.parse.urlsplit(low).path if "://" in low else ""
    if host == "cdn.cboe.com" and path.startswith("/api/global/us_indices/daily_prices/"):
        return "cboe_cdn"
    if host == "api.finra.org" and path.startswith("/data/group/otcmarket/name/consolidatedshortinterest"):
        return "finra_api"
    if host == "www.federalreserve.gov" and path.startswith("/releases/z1/"):
        return "fed_z1"
    if host == "www.federalreserve.gov" and path == "/econres/notes/feds-notes/ebp_csv.csv":
        return "fed_ebp"
    if host == "www.federalreserve.gov" and path == "/data/yield-curve-tables/feds200805.csv":
        return "fed_tips"
    if host == "markets.newyorkfed.org" and path.startswith("/api/pd/"):
        return "nyfed_pd"
    if host == "markets.newyorkfed.org" and path.startswith("/api/rp/"):
        return "nyfed_rp"
    if host == "markets.newyorkfed.org" and path.startswith("/api/rates/unsecured/effr/"):
        return "nyfed_effr"
    if host == "data-api.ecb.europa.eu" and path.startswith("/service/data/fm/"):
        return "ecb_fm"
    # by path: CNBC's news feeds keep the default policy
    if (host == "quote.cnbc.com" and path.startswith("/quote-html-webservice/")
            or host == "ts-api.cnbc.com" and path.startswith("/harmony/app/charts/")):
        return "cnbc"
    if host == "www.newyorkfed.org" and path.startswith("/medialibrary/research/interactives/data/mct/"):
        return "nyfed_mct"
    if host == "www.financialresearch.gov" and path.startswith("/financial-stress-index/"):
        return "ofr_fsi"
    if host == "stats.bis.org" and path.startswith("/api/v1/data/"):
        return "bis_sdmx"
    if host == "api.imf.org" and path.startswith("/external/sdmx/2.1/data/imf.res,weo/"):
        return "imf_weo"
    if host == "ec.europa.eu" and path.startswith("/eurostat/api/dissemination/"):
        return "eurostat"
    if host == "community-api.coinmetrics.io" and path == "/v4/timeseries/asset-metrics":
        return "coinmetrics"
    if host == "www.okx.com" and path.startswith(("/api/v5/public/", "/api/v5/market/index-tickers")):
        return "okx"
    if host == "api.bybit.com" and path.startswith("/v5/market/tickers"):
        return "bybit"
    if host == "www.deribit.com" and path == "/api/v2/public/get_book_summary_by_currency":
        return "deribit_api"
    if host == "efts.sec.gov":
        return "sec_efts"
    if host == "www.sec.gov" and path.startswith("/files/datastandardsinnovation/data/") and path.endswith("_bdc.zip"):
        return "sec_bdc"
    if host == "www.sec.gov" and path.startswith("/files/") and "/form-13f-data-sets/" in path and path.endswith("_form13f.zip"):
        return "sec_13f"
    if host == "www.govinfo.gov":
        return "govinfo"
    if host == "docs.house.gov":
        return "house_docs"
    if host == "voteview.com":
        return "voteview"
    if host == "api.usaspending.gov":
        return "usaspending"
    if host in ("banks.data.fdic.gov", "api.fdic.gov"):
        return "fdic"
    if host == "finance.yahoo.com" and path == "/xhr/transcript":
        return "yahoo_transcript"
    if host == "huggingface.co" and path.startswith(("/datasets/defeatbeta/yahoo-finance-data/", "/api/datasets/defeatbeta/yahoo-finance-data/")):
        return "hf_defeatbeta"
    if host == "apps.fas.usda.gov":
        return "usda_fas"
    return "default"


def _cool_key(url: str, provider: str) -> str:
    """What a 429 blocks: a named provider as a whole; the backend per upstream provider; anything else per host."""
    if provider == "backend":
        m = re.search(r"[?&]provider=([\w-]+)", url)
        return "backend:" + (m.group(1).lower() if m else urllib.parse.urlsplit(url).path)
    if provider == "default":
        return "host:" + (urllib.parse.urlsplit(url).hostname or "")
    return provider


def reset_outbound(provider: str | None = None) -> None:
    """Forget cooldowns, outages and pacing (all, or one provider's): after a restart, and between tests."""
    with _state_lock:
        if provider in (None, "backend"):
            _refused.clear()
        for d in (_cool, _refusals, _down, _pace):
            for k in [k for k in d if provider is None or k == provider or str(k).startswith(provider + ":")]:
                d.pop(k, None)


def cooling(provider: str) -> float:
    """Seconds until this provider may be asked again after it refused; 0 when it may be asked now."""
    with _state_lock:
        return max(0.0, _cool.get(provider, 0.0) - time.monotonic())


def _sem(provider: str, cap):
    with _state_lock:
        s = _sems.get(provider)
        if s is None or getattr(s, "_cap", None) != cap:
            s = _sems[provider] = threading.BoundedSemaphore(cap)
            s._cap = cap
        return s


def _retry_after(headers) -> float | None:
    """Seconds from a Retry-After header (delta-seconds or an HTTP date); None when absent or unreadable."""
    raw = (headers.get("Retry-After") if headers is not None else None) or ""
    raw = str(raw).strip()
    if not raw:
        return None
    if raw.isdigit():
        return float(raw)
    try:
        import email.utils
        when = email.utils.parsedate_to_datetime(raw)
        return max(0.0, when.timestamp() - time.time())
    except (TypeError, ValueError, IndexError, OverflowError):
        return None


def _status_kind(code: int) -> str | None:
    """The error kind of an HTTP status from a source (contract.ERROR_KINDS)."""
    if code == 429:
        return "rate_limited"
    if code in (408, 504):
        return "timeout"
    if code == 404:
        return "not_covered"
    if code in (400, 422):
        return None                  # a backend's 400/422 is often a provider's own error: the server reads its message once
    return "upstream"


def _net_kind(e) -> str:
    """timeout for a connect/read timeout, upstream for anything else that kept the answer from arriving."""
    reason = getattr(e, "reason", e)
    if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
        return "timeout"
    return "upstream"


def _parse_json(body: bytes, url: str):
    """Parse a JSON answer. NaN/Infinity become None (a number is either right or blank), and a body that is not JSON
    (an HTML error or login page, a truncated answer) is a transient CompositeError, never a raw ValueError."""
    try:
        return json.loads(body, parse_constant=lambda _c: None)
    except (ValueError, UnicodeDecodeError):
        head = body[:200].lstrip().lower()
        what = "an HTML page" if head.startswith((b"<!doctype", b"<html", b"<")) else "a reply that is not JSON"
        raise C.CompositeError(f"{C._which(url)} answered with {what} instead of data.", kind="upstream") from None


def _tracked(base, caller):
    """An http.client connection that ends when the app it is opened for has gone (OutsideCaller.hang_up)."""
    class Connection(base):
        def connect(self):
            caller.check()
            super().connect()
            caller.track(self.sock)

        def getresponse(self):              # looked at now and then: Windows does not wake a read when its own side is shut down
            end = time.monotonic() + (self.sock.gettimeout() or 60.0)
            with selectors.DefaultSelector() as sel:
                sel.register(self.sock, selectors.EVENT_READ)
                while not sel.select(0.2):
                    caller.check()
                    if time.monotonic() > end:
                        raise TimeoutError("timed out")
            return super().getresponse()
    return Connection


class _TrackedHTTP(urllib.request.HTTPHandler):
    def __init__(self, caller):
        super().__init__()
        self.connection = _tracked(http.client.HTTPConnection, caller)

    def http_open(self, req):
        return self.do_open(self.connection, req)


class _TrackedHTTPS(urllib.request.HTTPSHandler):
    def __init__(self, caller, context):
        super().__init__(context=context)
        self.context, self.connection = context, _tracked(http.client.HTTPSConnection, caller)

    def https_open(self, req):
        return self.do_open(self.connection, req, context=self.context)


class _ShortConnect(urllib.request.HTTPSHandler):
    """HTTPS whose server must accept the connection within `limit` seconds; the TLS handshake and the answer keep the
    request's own timeout (a server that is only slow is not a server that is down)."""

    def __init__(self, limit, context):
        super().__init__(context=context)
        self.context = context

        class Connection(http.client.HTTPSConnection):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                opened = self._create_connection

                def accept(address, timeout, *rest):
                    sock = opened(address, min(limit, timeout), *rest)
                    sock.settimeout(timeout)
                    return sock
                self._create_connection = accept
        self.connection = Connection

    def https_open(self, req):
        return self.do_open(self.connection, req, context=self.context)


# What failed while the view of this context ran, as a set of: "refused" (the data service took no connection), "local" (it, or the
# optional V4, broke off or said nothing), "other" (any source that was reached or asked on its own, also through the data service).
FAILURES = contextvars.ContextVar("view_failures", default=None)


def note_failure(e, what):
    """Say on the error itself, and to the running view, what failed."""
    e.failed = what
    seen = FAILURES.get()
    if seen is not None and what:
        seen.add(what)
    return e


def failed_in(e):
    """"refused", "local", "other" or None: what the error itself says, then the one it was made from. Views put failures into
    words of their own ("Yahoo returned no prices")."""
    for _ in range(20):
        if e is None:
            return None
        if getattr(e, "failed", None):
            return e.failed
        e = e.__cause__ or e.__context__
    return None


def cause_of(e):
    """failed_in(e), or for an error made later and apart, what failed in this view when that was the data service alone."""
    seen = FAILURES.get() or set()
    return failed_in(e) or (None if "other" in seen else "refused" if "refused" in seen else "local" if seen else None)


def _transport(req, timeout, context=None):
    """The single outbound seam: every request is opened here (through fetch).
    Offline tests inject faults by replacing composite._transport (scripts/tests/_fixtures.py)."""
    url, caller = req.full_url, OUTSIDE.get()
    if caller is not None and urllib.request.urlopen is _ORIG_URLOPEN and not getattr(req, "connect_timeout", None):
        direct = [urllib.request.ProxyHandler({})] if url.startswith((C.V5, C.V4)) else []
        return urllib.request.build_opener(*direct, _TrackedHTTP(caller), _TrackedHTTPS(caller, context)).open(req, timeout=timeout)
    if url.startswith((C.V5, C.V4)) and urllib.request.urlopen is _ORIG_URLOPEN:
        return _LOCAL_OPENER.open(req, timeout=timeout)     # bypass corporate/system proxies on loopback requests
    if context is not None and getattr(req, "connect_timeout", None):
        return urllib.request.build_opener(_ShortConnect(req.connect_timeout, context)).open(req, timeout=timeout)
    if context is not None:
        return urllib.request.urlopen(req, timeout=timeout, context=context)
    return urllib.request.urlopen(req, timeout=timeout)


def _fail(msg, *, kind, http_status=None, retry_after=None):
    e = C.CompositeError(msg, kind=kind, retry_after=retry_after)
    e.http_status = http_status
    return e


def _read_capped(r, max_bytes, label):
    """The body of an answer that may not be larger than max_bytes: refused by its declared length, or as soon as it runs over."""
    declared = str((r.headers or {}).get("Content-Length") or "") if getattr(r, "headers", None) is not None else ""
    size = int(declared) if declared.isdigit() else None
    body = b"" if size is not None and size > max_bytes else r.read(max_bytes + 1)
    if len(body) > max_bytes or (size or 0) > max_bytes:
        raise _fail(f"{label} answered with more than the {max_bytes:,} bytes expected.", kind="upstream")
    if size is not None and len(body) < size:             # read(n) does not say so itself
        raise http.client.IncompleteRead(body, size - len(body))
    return body


def fetch(url, **how):
    """_fetch, with the failure noted for the view that asked (failed_in, cause_of)."""
    try:
        with sec_pace.asking():
            return _fetch(url, **how)
    except CompositeError as e:
        if not getattr(e, "failed", None):
            note_failure(e, "local" if url.startswith((C.V5, C.V4)) and not getattr(e, "http_status", None) and e.kind in ("upstream", "timeout") else "other")
        raise


def _fetch(url, *, provider=None, parse="bytes", timeout=None, data=None, ua=None, headers=None, headers_out=None,
           max_bytes=None, status=None, opener=None):
    """GET (or POST `data`) one URL under its provider's policy; the one place the terminal opens a connection.

    parse: "json" (NaN -> None; empty body -> {"results": []}; non-JSON -> upstream error), "text" (UTF-8) or "bytes".
    timeout: overall seconds for all attempts (default: the policy's per-attempt timeouts).
    max_bytes: a longer answer is refused without being read whole. status: the only success status accepted (206 for a byte
    range: a server that ignores Range would send the whole file). opener: opens the request instead of composite._transport
    (a client of its own, e.g. curl_cffi), under the same policy.
    Raises CompositeError with a kind (and .http_status when the source answered with an error status)."""
    pname = provider or provider_of(url)
    check_caller()
    with outside_lane(pname, timeout):
        return _ask(url, pname, parse, timeout, data, ua, headers, headers_out, max_bytes, status, opener)


def _ask(url, pname, parse, timeout, data, ua, headers, headers_out, max_bytes, status, opener):
    """_fetch, once a request of another AI app has its turn at this provider."""
    pol = PROVIDERS.get(pname) or PROVIDERS["default"]
    per = pol["timeout"] if isinstance(pol["timeout"], (tuple, list)) else (pol["timeout"],) * pol["attempts"]
    attempts = max(1, min(pol["attempts"], len(per)))
    if pname == "backend" and _no_retry(url):
        attempts = 1
    # the fetch's own budget: every attempt's full timeout plus the pauses between them, so it never cuts its own last attempt
    pauses = sum(_RETRY_DELAYS[min(i, len(_RETRY_DELAYS) - 1)] for i in range(attempts - 1)) if _RETRY_DELAYS else 0.0
    budget = float(timeout) if timeout else float(sum(per[:attempts])) + pauses
    deadline = time.monotonic() + max(1.0, budget)
    outer = deadline if timeout else None                 # a limit set from outside (caller's timeout, view deadline)
    is_local = url.startswith((C.V5, C.V4))
    to_sec = sec_pace.is_sec(url)
    label = C._which(url)
    ckey = _cool_key(url, pname)
    left = _contract.time_left()                          # a view's deadline (dispatch): never wait past it
    if left is not None:
        if left <= 0.5:
            raise _fail(f"{label} could not be asked in time (this view's time budget ran out).", kind="timeout")
        view_end = time.monotonic() + left
        deadline = min(deadline, view_end)
        outer = view_end if outer is None else min(outer, view_end)

    base = (C.V5 if url.startswith(C.V5) else C.V4) if is_local else None
    now = time.monotonic()
    with _state_lock:
        until = _cool.get(ckey, 0.0)
        down = _down.get(pname)
        refused = _refused.get(base) if base else None
    if refused and now < refused[0] + REFUSED_FOR_S and not pressed_since(refused[2]):
        raise note_failure(_fail(refused[1], kind="upstream"), "refused" if base == C.V5 else "local")
    if base and (taken := start_state.port_taken(local_paths.RUN_DIR, "v5" if base == C.V5 else "v4")):      # what answers there is another program
        raise note_failure(_fail(f"{label} is not running: {taken['why']}.", kind="upstream"), "refused" if base == C.V5 else "local")
    if now < until:                                       # cooling down after a 429: no network I/O at all
        left = until - now
        raise _fail(f"{label} is limiting requests; try again in ~{int(left) + 1} s.", kind="rate_limited", retry_after=left)
    if down and now < down[0] and not pressed_since(down[2]):
        raise _fail(down[1], kind="upstream")

    h = {"User-Agent": ua or pol["ua"], "Accept": "application/json" if parse == "json" else "*/*"}
    if pname == "nasdaq" and not is_local:
        # api.nasdaq.com (Akamai) silently tarpits direct urllib requests that omit Accept-Language (probed 2026-12-20).
        h["Accept-Language"] = "en-US,en;q=0.9"
    if is_local:
        h["X-Terminal-Pool"] = "outside" if OUTSIDE.get() is not None else "x"
        if REFRESH_SINCE.get() is not None and url.startswith(C.V5 + "/"):
            h["X-Terminal-Refresh"] = "1"
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    req.connect_timeout = pol.get("connect")
    ctx = C._ssl_context() if url.lower().startswith("https://") else None
    sem = _sem(pname, pol["max_concurrency"]) if pol["max_concurrency"] else None
    retry_on = set(pol["retry_on"])
    last: CompositeError | None = None
    outage_err: CompositeError | None = None   # the latest error that showed the provider failing (marks it down). A
                            # timeout counts only when the attempt had the provider's full per-attempt timeout: one cut short
                            # by a view's deadline (or a caller's shorter budget) says nothing about the provider
    for attempt in range(attempts):
        if attempt:
            delay = _RETRY_DELAYS[min(attempt - 1, len(_RETRY_DELAYS) - 1)] if _RETRY_DELAYS else 0.0
            if delay > 0:
                time.sleep(min(delay, max(0.0, deadline - time.monotonic())))
        check_caller()
        if to_sec:                      # every policy, host and kind of file of the SEC takes its turn at one pace (sec_pace.py), and
            try:                        # before a place of its policy: whoever has least time left goes first
                sec_pace.OURS.turn(until=deadline)
            except sec_pace.TooLate:
                if last is not None:
                    break
                raise _fail(f"{label} did not answer in time (too many requests waiting).", kind="timeout") from None
        now = time.monotonic()
        rem = deadline - now
        if rem <= 0 and attempt:
            break
        full = per[min(attempt, len(per) - 1)]
        this_timeout = max(1.0, min(full, rem) if not timeout else rem)
        limited = outer is not None and outer - now < full - 1e-6     # an outside limit left this attempt less than its own
        if sem is not None and not take(sem, max(0.1, rem)):
            raise _fail(f"{label} did not answer in time (too many requests waiting).", kind="timeout")
        try:
            if pname == "riksbank":
                _reserve_riks_call()
            if pol["min_interval"] and not to_sec:
                while True:             # re-check: a sleep may wake early (Windows), and min_interval must still hold
                    with _state_lock:
                        now = time.monotonic()
                        wait = _pace.get(pname, 0.0) - now
                        if wait <= 0:   # taken at once, so requests in other slots keep the interval too
                            _pace[pname] = now + pol["min_interval"]
                            break
                    time.sleep(wait)
            if sem is not None:         # a request that waited for its slot must see a 429 received meanwhile
                with _state_lock:
                    left = _cool.get(ckey, 0.0) - time.monotonic()
                if left > 0:
                    raise _fail(f"{label} is limiting requests; try again in ~{int(left) + 1} s.", kind="rate_limited",
                                retry_after=left)
            try:
                with (opener or C._transport)(req, this_timeout, ctx) as r:
                    if status is not None and getattr(r, "status", None) != status:
                        raise _fail(f"{label} answered HTTP {getattr(r, 'status', None)} where {status} was asked for.", kind="upstream")
                    if headers_out is not None and getattr(r, "headers", None) is not None and hasattr(r.headers, "items"):
                        headers_out.update({k.lower(): v for k, v in r.headers.items()})
                    body = r.read() if max_bytes is None else _read_capped(r, max_bytes, label)
                    if is_local and getattr(r, "headers", None):
                        stale = r.headers.get("X-Terminal-Stale")
                        if stale:
                            # A V5 fallback must not be saved as a fresh, complete dataset by an outer cache.
                            C.note_partial([f"fresh observations ({stale})"])
            finally:
                if pol["min_interval"] and not to_sec:
                    with _state_lock:
                        _pace[pname] = time.monotonic() + pol["min_interval"]
        except CompositeError:
            raise
        except sec_pace.TooLate:        # a redirect whose turn comes too late
            raise _fail(f"{label} did not answer in time (too many requests waiting).", kind="timeout") from None
        except sec_pace.NoTurns as e:   # a program beside the terminal, which has gone: nothing was asked
            raise _fail(str(e), kind="unavailable") from None
        except urllib.error.HTTPError as e:
            check_caller()
            raw = b""
            try:
                raw = e.read() or b""
            except Exception:  # noqa: BLE001
                pass
            detail = None
            if parse == "json":
                try:
                    detail = json.loads(raw).get("detail")
                except Exception:  # noqa: BLE001
                    detail = None
            # the data service wraps a source's refusal in a 500: it holds the source's cards back like the refusal itself
            limited_there = is_local and e.code >= 500 and bool(_contract._RATE_RE.search(str(detail or "")))
            if e.code == 429 or limited_there:
                ra = _retry_after(e.headers)
                steps = COOLDOWN_STEPS.get(pname, (0.0,))
                with _state_lock:
                    turn = _refusals[ckey] = _refusals.get(ckey, 0) + 1
                cool = max(min(COOLDOWN_CAP, ra if ra is not None else float(pol["cooldown_on_429"] or 0)), steps[min(turn, len(steps)) - 1])
                if cool > 0:
                    with _state_lock:
                        _cool[ckey] = max(_cool.get(ckey, 0.0), time.monotonic() + cool)
            if parse == "json":
                msg = str(detail) if detail else f"HTTP {e.code} from {url.split('?')[0]}"
            else:
                msg = f"{urllib.parse.urlsplit(url).hostname} is not reachable ({e})."
            kind = "rate_limited" if limited_there else _status_kind(e.code)
            last = outage_err = _fail(msg, kind=kind, http_status=e.code, retry_after=_retry_after(e.headers) if kind == "rate_limited" else None)
            if e.code in retry_on and not limited_there and attempt + 1 < attempts and time.monotonic() < deadline:
                continue
            break
        except (urllib.error.URLError, TimeoutError, OSError, *_READ_FAILURES) as e:
            # read timeouts are not URLErrors; a body the source cut off (IncompleteRead) is an HTTPException. Any other
            # HTTPException (InvalidURL: a URL the client refuses to send) is our own error: 'internal' below
            check_caller()                # broken off because the app that asked has gone: says nothing about the source
            kind = _net_kind(e)
            reason = getattr(e, "reason", e)
            cut_short = kind == "timeout" and limited
            who = label if parse == "json" else urllib.parse.urlsplit(url).hostname
            if kind == "timeout":
                msg = f"{who} did not answer in time" + (" (this request's time budget ran out)." if cut_short else ".")
            elif isinstance(e, http.client.HTTPException):
                msg = f"{who} cut its answer short ({type(e).__name__})."
            else:
                msg = f"{who} is not reachable ({reason if parse == 'json' else e})."
            last = _fail(msg, kind=kind)
            if base and isinstance(reason, ConnectionRefusedError):
                with _state_lock:
                    _refused[base] = (time.monotonic(), msg, stamp())
                note_failure(last, "refused" if base == C.V5 else "local")
            if not cut_short:
                outage_err = last
            if _NET in retry_on and attempt + 1 < attempts and time.monotonic() < deadline:
                continue
            break
        except Exception as e:  # noqa: BLE001
            check_caller()
            raise _fail(f"{urllib.parse.urlsplit(url).hostname} could not be read ({type(e).__name__}).", kind="internal") from None
        else:
            with _state_lock:
                _refusals.pop(ckey, None)
            if parse == "json":
                return {"results": []} if not body.strip() else _parse_json(body, url)
            if parse == "text":
                return body.decode("utf-8", "replace")
            return body
        finally:
            if sem is not None:
                sem.release()
    assert last is not None
    o = outage_err      # its own text is what other views see for down_for seconds, never this view's budget message
    if pol["down_for"] and o is not None and o.kind in ("upstream", "timeout") and getattr(o, "http_status", None) not in (400, 404, 429):
        with _state_lock:
            _down[pname] = (time.monotonic() + pol["down_for"], str(o), stamp())
    raise last


def http_json(url, timeout=45, headers_out=None):
    """A JSON answer (backend or public API) under the URL's provider policy; see fetch."""
    if headers_out is not None:
        return C.fetch(url, parse="json", timeout=timeout, headers_out=headers_out)
    return C.fetch(url, parse="json", timeout=timeout)


def _which(url):
    return "OpenBB V5 backend" if url.startswith(C.V5) else "OpenBB V4 backend" if url.startswith(C.V4) else url.split("/")[2]


def api_full(base, path, _timeout=45, **params):
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    j = C.http_json(f"{base}/{path}?{q}", timeout=_timeout)
    return j if isinstance(j, dict) else {"results": j}


def api(base, path, _timeout=45, _headers_out=None, **params):
    q = urllib.parse.urlencode({k: v for k, v in params.items() if v not in (None, "")})
    if _headers_out is not None:
        j = C.http_json(f"{base}/{path}?{q}", timeout=_timeout, headers_out=_headers_out)
    else:
        j = C.http_json(f"{base}/{path}?{q}", timeout=_timeout)
    return j.get("results", j) if isinstance(j, dict) else j


# ---------------------------------------------------------------- source contract
# Every view answers with "sources": [{name, detail, url}] describing what this answer was actually built from.
# The card header shows the distinct names ("FRED · EIA"); its source panel lists every entry with a link.
def src(name, detail="", url=""):
    return {"name": name, "detail": detail, "url": url}


def uniq_sources(items):
    out, seen = [], set()
    for s in items:
        if s and (s["name"], s["detail"]) not in seen:
            seen.add((s["name"], s["detail"]))
            out.append(s)
    return out


YAHOO_URL = "https://finance.yahoo.com/"


def yahoo_source(symbols, what="delayed daily closes"):
    syms = list(dict.fromkeys(s for s in symbols if s))
    shown = ", ".join(syms[:14]) + (f" and {len(syms) - 14} more" if len(syms) > 14 else "")
    return C.src("Yahoo Finance", f"{what}: {shown}" if shown else what,
               C.YAHOO_URL + "quote/" + urllib.parse.quote(syms[0]) if len(syms) == 1 else C.YAHOO_URL)


_SSL = []


def _ssl_context():
    """Verify certificates against certifi's bundle when it is installed (it ships with the backends' environment):
    some official sites (Bundesbank, SNB) send incomplete certificate chains that Python's default store rejects."""
    with C._guard:                                 # built once, even when the first callers arrive together
        if not C._SSL:
            try:
                import certifi
                C._SSL.append(ssl.create_default_context(cafile=certifi.where()))
            except Exception:  # noqa: BLE001
                C._SSL.append(ssl.create_default_context())
        return C._SSL[0]


def _download(url, timeout=60, data=None, ua=None):
    """Raw bytes from a public source under the URL's provider policy; see fetch."""
    return C.fetch(url, parse="bytes", timeout=timeout, data=data, ua=ua)
