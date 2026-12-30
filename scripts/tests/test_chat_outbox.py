"""Libre Chat sending, against the in-process fake relay (made-up keys): the state shown for a message is always true.

Covers: nothing taken while a relay is away goes out when it comes back; what was not sent when a connection ends is
reported as not sent.
"""

import os
import threading
import time

from _common import check, done

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

from nostr_fake_relay import FakeRelay  # noqa: E402

from chat import crypto  # noqa: E402
from chat import events as E  # noqa: E402
from chat.relay import RelayPool, _RelayConn  # noqa: E402


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


# ---------------------------------------------------------------------------------------------------------------
# nothing goes out by itself after a reconnect
# ---------------------------------------------------------------------------------------------------------------
def test_dropped_queue():
    r = FakeRelay().start()
    unsent, sk = [], crypto.generate_secret_key()
    pool = RelayPool(backoff_base=0.05, backoff_max=0.1)
    pool.on_unsent = lambda url, eid: unsent.append((url, eid))
    hold, ended = threading.Event(), []
    real = _RelayConn._io_loop

    def io_loop(self, ws):                              # the connection ends before the queue is looked at
        hold.wait(5)
        ended.append(1)
        if len(ended) > 1:
            return real(self, ws)
        raise ConnectionError("the line went dead")
    _RelayConn._io_loop = io_loop
    try:
        pool.set_relays([r.url])
        check(wait_until(lambda: pool.status()[r.url]["connected"]), "connected")
        ev = E.build_event(sk, 1, "sent just before the line went dead", [])
        out = []
        t = threading.Thread(target=lambda: out.append(pool.publish(ev, timeout=5)))
        t.start()
        check(wait_until(lambda: pool._conns[r.url].outbox.qsize() == 1), "the event waits in the queue")
        t0 = time.monotonic()
        hold.set()
        t.join(8)
        check(out[0][r.url] == {"status": "pending", "message": "relay disconnected"} and time.monotonic() - t0 < 3,
              f"the sender is told at once (got {out})")
        check(unsent == [(r.url, ev["id"])], f"and the event is reported as not sent (got {unsent})")
        check(wait_until(lambda: r.connection_count() == 2 and pool.status()[r.url]["connected"]), "the relay is back")
        time.sleep(0.4)
        check(r.published_ids() == [], f"nothing went out by itself after the reconnect (got {len(r.published_ids())})")
        res = pool.publish(ev, timeout=3)
        check(res[r.url]["status"] == "ok" and r.published_ids() == [ev["id"]], "sent again by the user, it arrives once")
    finally:
        _RelayConn._io_loop = real
        hold.set()
        pool.stop()
        r.stop()


def test_taken_only_while_connected():
    pool = RelayPool(backoff_base=5, backoff_max=5)
    try:
        pool.set_relays(["ws://127.0.0.1:9"])           # nobody listens there
        check(wait_until(lambda: pool.status()["ws://127.0.0.1:9"]["failures"]), "the relay is down")
        check(pool.send("ws://127.0.0.1:9", ["REQ", "x", {}]) is False and pool._conns["ws://127.0.0.1:9"].outbox.empty(),
              "a frame for a relay that is down is refused, not kept")
    finally:
        pool.stop()


if __name__ == "__main__":
    test_dropped_queue()
    test_taken_only_while_connected()
    done("test_chat_outbox")
