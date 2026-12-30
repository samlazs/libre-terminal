"""Nostr relay connections for the opt-in chat: one daemon thread per relay (websockets sync client).

Each connection reconnects with exponential backoff (2 -> 4 -> ... -> 60 s, +-20 % jitter, reset after 30 s
connected), re-sends its subscriptions on every connect (built fresh by the `subscriptions(relay_url)` callback so
`since` cursors move forward), and hands every EVENT / EOSE / OK / CLOSED / NOTICE to one shared inbox read with
`recv()`. NIP-42: a relay's AUTH challenge is only remembered; the client signs and sends AUTH only after a CLOSED or
OK false whose message starts with "auth-required:" (including strfry's "ERROR: auth-required:"), then retries that REQ or EVENT once.

Nothing waits for a connection: a frame is taken only while the relay is connected, and what was not sent when the
connection ends is dropped and reported (on_unsent), so no event goes out by itself after a reconnect. Subscriptions are
built anew on every connect.
"""

import json
import logging
import queue
import random
import threading
import time
from collections import OrderedDict
from urllib.parse import urlsplit

from websockets.sync.client import connect

from .events import is_hex64

# The websockets library logs a full traceback when a relay misses a keepalive ping; the relay thread already records
# the failure in last_error and reconnects, so its own log records are dropped instead of filling ui.log.
_WS_LOG = logging.getLogger("libre_chat.websockets")
_WS_LOG.addHandler(logging.NullHandler())
_WS_LOG.propagate = False

OPEN_TIMEOUT = 10
CLOSE_TIMEOUT = 3
MAX_FRAME = 65536
IO_POLL_SEC = 0.05
OUTBOX_SIZE = 1000
SENT_MEMORY = 2 * OUTBOX_SIZE     # an answer may come late: more than can wait to be sent
AUTH_REQUIRED = "auth-required:"


def is_auth_required(message: str) -> bool:
    """True for 'auth-required:...' or strfry's 'ERROR: auth-required:...' (never arbitrary substrings)."""
    text = message.lstrip()
    if text[:6].upper() == "ERROR:":
        text = text[6:].lstrip()
    return text.startswith(AUTH_REQUIRED)


def _short_error(exc: BaseException) -> str:
    text = f"{type(exc).__name__}: {exc}"
    return text[:200]


class _RelayConn(threading.Thread):
    def __init__(self, pool: "RelayPool", url: str, n: int):
        super().__init__(name=f"chat-relay-{n}", daemon=True)
        self.pool = pool
        self.url = url
        self.halt = threading.Event()
        self.outbox: queue.Queue = queue.Queue(maxsize=OUTBOX_SIZE)
        self._gate = threading.Lock()           # taking frames vs. the end of the connection
        self.local = (urlsplit(url).hostname or "") in ("127.0.0.1", "localhost")
        self.ws = None
        # status (read by other threads; plain attribute writes)
        self.connected = False
        self.connected_since = 0.0
        self.ever_connected = False
        self.reconnects = 0
        self.failures = 0
        self.last_error = ""
        self.last_notice = ""
        self.auth_state = "none"
        # per-connection state, used only on this thread
        self.subs: dict[str, list] = {}
        self.challenge: str | None = None
        self.authed = False
        self.auth_event_id: str | None = None
        self.auth_retried: set = set()
        self.pending_after_auth: list = []
        self.sent_events: OrderedDict = OrderedDict()

    # ------------------------------------------------------------------ public (any thread)
    def enqueue(self, msg: list) -> bool:
        """False when the relay is not connected (or its queue is full): the frame is not taken."""
        with self._gate:
            if not self.connected:
                return False
            try:
                self.outbox.put_nowait(msg)
                return True
            except queue.Full:
                return False

    def _end_connection(self) -> None:
        """Not connected any more: what is still waiting to be sent is dropped, and each event of it reported."""
        dropped = []
        with self._gate:
            self.connected = False
            while True:
                try:
                    dropped.append(self.outbox.get_nowait())
                except queue.Empty:
                    break
        self.ws = None
        for msg in dropped:
            if msg[0] == "EVENT":
                self.pool._unsent(self.url, msg[1]["id"])

    def status(self) -> dict:
        if self.connected:
            state = "connected"
        elif not self.ever_connected and self.failures == 0:
            state = "connecting"
        else:
            state = "down"
        return {"url": self.url, "state": state, "connected": self.connected,
                "since": self.connected_since if self.connected else 0,
                "reconnects": self.reconnects, "failures": self.failures, "last_error": self.last_error,
                "last_notice": self.last_notice, "auth": self.auth_state}

    # ------------------------------------------------------------------ thread
    def _backoff(self, attempt: int) -> None:
        delay = min(self.pool.backoff_base * (2 ** max(0, attempt - 1)), self.pool.backoff_max)
        self.halt.wait(delay * random.uniform(0.8, 1.2))

    def run(self) -> None:
        attempt = 0
        while not self.halt.is_set():
            try:
                ws = connect(self.url, open_timeout=self.pool.open_timeout, close_timeout=CLOSE_TIMEOUT,
                             max_size=MAX_FRAME, proxy=None if self.local else True, user_agent_header=None, logger=_WS_LOG)
            except Exception as exc:
                self.last_error = _short_error(exc)
                self.failures += 1
                attempt += 1
                self._backoff(attempt)
                continue
            if self.halt.is_set():
                ws.close()
                break
            started = time.monotonic()
            self._reset_connection_state()
            self.ws = ws
            if self.ever_connected:
                self.reconnects += 1
            self.ever_connected = True
            self.connected_since = time.time()
            with self._gate:
                self.connected = True
            try:
                self._send_subscriptions(ws)
                self._io_loop(ws)
            except Exception as exc:
                if not self.halt.is_set():
                    self.last_error = _short_error(exc)
            finally:
                self._end_connection()
                try:
                    ws.close()
                except Exception:
                    pass
            if self.halt.is_set():
                break
            if time.monotonic() - started >= self.pool.stable_after:
                attempt = 0
            attempt += 1
            self._backoff(attempt)

    def _reset_connection_state(self) -> None:
        self.subs = {}
        self.challenge = None
        self.authed = False
        self.auth_event_id = None
        self.auth_retried = set()
        self.pending_after_auth = []
        self.auth_state = "none"

    def _send(self, ws, msg: list) -> None:
        if msg and msg[0] == "EVENT" and len(msg) > 1 and isinstance(msg[1], dict):
            self.sent_events[msg[1].get("id")] = msg[1]
            while len(self.sent_events) > SENT_MEMORY:
                self.sent_events.popitem(last=False)
        ws.send(json.dumps(msg, ensure_ascii=False, separators=(",", ":")))

    def _send_subscriptions(self, ws) -> None:
        subs = self.pool.subscriptions(self.url) if self.pool.subscriptions else []
        self.subs = {sub_id: list(filters) for sub_id, filters in subs or []}
        # in-order marker: the reader resets its per-subscription state (EOSE, cursor tracking) before new answers
        self.pool._deliver(self, ["_CONNECTED", list(self.subs), dict(self.subs)], 0)
        for sub_id, filters in self.subs.items():
            self._send(ws, ["REQ", sub_id, *filters])

    def _io_loop(self, ws) -> None:
        while not self.halt.is_set():
            while True:
                try:
                    msg = self.outbox.get_nowait()
                except queue.Empty:
                    break
                if msg == ["__resubscribe__"]:
                    for sub_id in list(self.subs):
                        self._send(ws, ["CLOSE", sub_id])
                    self._send_subscriptions(ws)
                else:
                    self._send(ws, msg)
            try:
                data = ws.recv(timeout=IO_POLL_SEC, decode=False)
            except TimeoutError:
                continue
            self._handle(ws, data)

    # ------------------------------------------------------------------ inbound
    def _handle(self, ws, data) -> None:
        if isinstance(data, str):
            data = data.encode("utf-8", "replace")
        size = len(data)
        try:
            msg = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return
        if not isinstance(msg, list) or not msg or not isinstance(msg[0], str):
            return
        typ = msg[0]
        if typ == "AUTH":
            if len(msg) >= 2 and isinstance(msg[1], str) and 0 < len(msg[1]) <= 512:
                self.challenge = msg[1]          # remembered only; answered after an auth-required refusal
                if self.auth_state == "none":
                    self.auth_state = "challenged"
            return
        if typ == "OK":
            if len(msg) < 3 or not is_hex64(msg[1]) or not isinstance(msg[2], bool):
                return
            eid, ok = msg[1], msg[2]
            message = msg[3] if len(msg) > 3 and isinstance(msg[3], str) else ""
            ok = ok or message.lower().startswith("duplicate:")      # the relay has it already
            if self.auth_event_id is not None and eid == self.auth_event_id:
                self._auth_result(ws, ok, message)
                return
            if not ok and is_auth_required(message) and self._try_auth(ws, ("EVENT", eid, message)):
                return
            if self.sent_events.pop(eid, None) is None and not self.pool._expects(self.url, eid):
                return                          # an answer to nothing sent here: it would claim a message as the owner's
            self.pool._on_ok(self.url, eid, ok, message)
            self.pool._deliver(self, ["OK", eid, ok, message], size)
            return
        if typ == "CLOSED":
            if len(msg) < 2 or not isinstance(msg[1], str):
                return
            message = msg[2] if len(msg) > 2 and isinstance(msg[2], str) else ""
            if (is_auth_required(message) and msg[1] in self.subs
                    and self._try_auth(ws, ("REQ", msg[1], message))):
                self.pool._deliver(self, ["_ASKED_AGAIN", msg[1]], 0)       # at once: a page may end before the login is answered
                return
            self.pool._deliver(self, ["CLOSED", msg[1], message], size)
            return
        if typ == "NOTICE":
            if len(msg) >= 2 and isinstance(msg[1], str):
                self.last_notice = msg[1][:200]
                self.pool._deliver(self, ["NOTICE", msg[1]], size)
            return
        if typ in ("EVENT", "EOSE"):
            self.pool._deliver(self, msg, size)

    def _try_auth(self, ws, item: tuple) -> bool:
        """Answer the stored challenge once for this REQ/EVENT. -> True when a retry is now pending."""
        key = item[:2]
        if key in self.auth_retried or self.challenge is None or self.pool.signer is None or self.authed:
            return False
        if item[0] == "EVENT" and item[1] not in self.sent_events:
            return False
        self.auth_retried.add(key)
        self.pending_after_auth.append(item)
        if self.auth_event_id is not None:      # an AUTH is already on its way; retry when it is answered
            return True
        try:
            ev = self.pool.signer(self.url, self.challenge)
        except Exception:
            ev = None
        if not ev:
            self.pending_after_auth.remove(item)
            return False
        self.auth_event_id = ev["id"]
        self.auth_state = "sent"
        self._send(ws, ["AUTH", ev])
        return True

    def _auth_result(self, ws, ok: bool, message: str) -> None:
        self.auth_event_id = None
        self.authed = ok
        self.auth_state = "ok" if ok else "failed"
        pending, self.pending_after_auth = self.pending_after_auth, []
        for kind, key, original in pending:
            if kind == "REQ":
                if ok and key in self.subs:
                    self.pool._deliver(self, ["_ASKED_AGAIN", key], 0)      # what was said before the login counts no more
                    self._send(ws, ["REQ", key, *self.subs[key]])
                else:
                    self.pool._deliver(self, ["CLOSED", key, original], 0)
            else:
                ev = self.sent_events.get(key)
                if ok and ev is not None:
                    self._send(ws, ["EVENT", ev])
                else:
                    self.pool._on_ok(self.url, key, False, original)
                    self.pool._deliver(self, ["OK", key, False, original], 0)


class RelayPool:
    """Connections to a set of relays. Thread-safe."""

    def __init__(self, *, subscriptions=None, signer=None, on_answer=None, on_unsent=None, expects=None,
                 backoff_base: float = 2.0, backoff_max: float = 60.0, stable_after: float = 30.0, open_timeout: float = OPEN_TIMEOUT, inbox_size: int = 5000):
        self.subscriptions = subscriptions      # callable(relay_url) -> [(sub_id, [filter, ...]), ...]
        self.signer = signer                    # callable(relay_url, challenge) -> signed kind-22242 event | None
        self.on_answer = on_answer              # callable(relay_url, event_id, ok, message), before publish() returns
        self.on_unsent = on_unsent              # callable(relay_url, event_id): taken, but the connection ended first
        self.expects = expects                  # callable(relay_url, event_id) -> an answer is still awaited
        self.backoff_base = float(backoff_base)
        self.backoff_max = float(backoff_max)
        self.stable_after = float(stable_after)
        self.open_timeout = open_timeout
        self._conns: dict[str, _RelayConn] = {}
        self._lock = threading.Lock()
        self._inbox: queue.Queue = queue.Queue(maxsize=inbox_size)
        self._stop = threading.Event()
        self._pub_cond = threading.Condition()
        self._pending: dict[str, dict] = {}
        self._n = 0

    @staticmethod
    def _halt_conn(c: _RelayConn) -> None:
        c.halt.set()
        ws = c.ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    # ------------------------------------------------------------------ relays
    def set_relays(self, urls) -> None:
        if self._stop.is_set():
            return
        wanted = list(dict.fromkeys(urls))
        with self._lock:
            removed = [c for u, c in self._conns.items() if u not in wanted]
            for c in removed:
                del self._conns[c.url]
                self._halt_conn(c)
            for u in wanted:
                if u not in self._conns:
                    self._n += 1
                    c = _RelayConn(self, u, self._n)
                    self._conns[u] = c
                    c.start()
        self._join(removed, 3.0)

    def relays(self) -> list[str]:
        with self._lock:
            return list(self._conns)

    def refresh_subscriptions(self, relay_urls=None) -> None:
        """Rebuild and re-send every subscription (CLOSE + REQ) on the given or all relays."""
        for c in self._targets(relay_urls):
            c.enqueue(["__resubscribe__"])

    def send(self, relay_url: str, msg: list) -> bool:
        with self._lock:
            c = self._conns.get(relay_url)
        return c.enqueue(msg) if c else False

    def _targets(self, relay_urls) -> list:
        with self._lock:
            return [c for u, c in self._conns.items() if relay_urls is None or u in relay_urls]

    # ------------------------------------------------------------------ publish
    def publish(self, event: dict, relay_urls=None, timeout: float = 4.0, before=None) -> dict:
        """Send EVENT to the relays; wait up to timeout for one OK true or an answer from all of them. before(relay_url,
        event_id) runs right before a relay gets it; when it answers False that relay does not get it.
        -> {relay_url: {"status": "ok" | "rejected" | "pending", "message": str}}"""
        eid = event["id"]
        targets = self._targets(relay_urls)
        statuses = {c.url: {"status": "pending", "message": ""} for c in targets}
        if not targets:
            return statuses
        live_urls: set[str] = set()
        with self._pub_cond:
            self._pending[eid] = statuses
        for c in targets:
            if not c.connected:
                with self._pub_cond:
                    statuses[c.url] = {"status": "pending", "message": "relay disconnected"}
            elif before is not None and not before(c.url, eid):
                with self._pub_cond:
                    statuses[c.url] = {"status": "pending", "message": "not sent: it could not be noted"}
            elif c.enqueue(["EVENT", event]):
                live_urls.add(c.url)
            else:
                gone = not c.connected
                self._unsent(c.url, eid)
                with self._pub_cond:
                    statuses[c.url] = {"status": "pending", "message": "relay disconnected" if gone else "send queue full"}
        deadline = time.monotonic() + max(0.0, timeout)
        with self._pub_cond:
            try:
                if not live_urls:
                    return {u: dict(s) for u, s in statuses.items()}
                while not self._stop.is_set():
                    if (any(statuses[u]["status"] == "ok" for u in live_urls)
                            or all(statuses[u]["status"] != "pending" or statuses[u]["message"] for u in live_urls)):
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._pub_cond.wait(remaining)
                return {u: dict(s) for u, s in statuses.items()}
            finally:
                if self._pending.get(eid) is statuses:
                    del self._pending[eid]

    def _unsent(self, url: str, eid: str) -> None:
        if self.on_unsent is not None:
            self.on_unsent(url, eid)
        with self._pub_cond:
            st = self._pending.get(eid)
            if st is not None and url in st and st[url]["status"] == "pending":
                st[url] = {"status": "pending", "message": "relay disconnected"}
                self._pub_cond.notify_all()

    def _expects(self, url: str, eid: str) -> bool:
        return self.expects is not None and bool(self.expects(url, eid))

    def _on_ok(self, url: str, eid: str, ok: bool, message: str) -> None:
        if self.on_answer is not None:
            self.on_answer(url, eid, ok, message)
        with self._pub_cond:
            st = self._pending.get(eid)
            if st is not None and url in st and st[url]["status"] == "pending":
                st[url] = {"status": "ok" if ok else "rejected", "message": message}
                self._pub_cond.notify_all()

    # ------------------------------------------------------------------ inbox
    def _deliver(self, conn: _RelayConn, msg: list, size: int) -> None:
        item = (conn.url, msg, size)
        while not (self._stop.is_set() or conn.halt.is_set()):
            try:
                self._inbox.put(item, timeout=0.2)
                return
            except queue.Full:
                continue

    def recv(self, timeout: float = 0.5):
        """Next (relay_url, message, frame_bytes) from any relay, or None after timeout."""
        try:
            return self._inbox.get(timeout=timeout)
        except queue.Empty:
            return None

    # ------------------------------------------------------------------ status and shutdown
    def status(self) -> dict:
        with self._lock:
            conns = list(self._conns.values())
        return {c.url: c.status() for c in conns}

    def stop(self, timeout: float = 3.0) -> None:
        self._stop.set()
        with self._lock:
            conns = list(self._conns.values())
            self._conns.clear()
        for c in conns:
            self._halt_conn(c)
        with self._pub_cond:
            self._pub_cond.notify_all()
        self._join(conns, timeout)

    @staticmethod
    def _join(conns, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        for c in conns:
            if c.is_alive():
                c.join(max(0.0, deadline - time.monotonic()))
