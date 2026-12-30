"""Libre Chat after days away, against the in-process fake relay (made-up keys): no missed message is lost, none is marked
read that nobody was shown.

Covers: 1,200 missed messages from a relay that gives 500 at a time; the relay's place kept until the last page, also when
the connection ends in the middle, the relay refuses a page or never answers it, or the disk is full; many messages in one
second; answers cut short; a relay that ignores the page limits; direct messages; what a read without a number covers;
a read refused while an older unread message is not shown; the first unread message; the same over HTTP.
"""

import hashlib
import json
import os
import sqlite3
import threading
import time
from concurrent.futures import ProcessPoolExecutor

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

from nostr_fake_relay import FakeRelay, matches  # noqa: E402

from chat import backfill, crypto, dm, http_api, room  # noqa: E402
from chat import constants as K  # noqa: E402
from chat import events as E  # noqa: E402
from chat.service import DM_SUB, ROOM_SUB, ChatService  # noqa: E402

K.GLOBAL_POW_BITS = 0                                  # the proof of work is not what is tested here
PASS = "test passphrase"
_real_encrypt = crypto.nip49_encrypt
crypto.nip49_encrypt = lambda sk, pw, log_n=4, **kw: _real_encrypt(sk, pw, 4, **kw)      # a cheap scrypt
GLOBAL = K.GLOBAL_CHANNEL_ID
ROOM = room.derive_room()
NOW = int(time.time())


def key(name):
    sk = hashlib.sha256(f"missed test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")


def wait_until(fn, timeout=10.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def message(text, at):
    inner = E.build_event(SK_B, K.KIND_CHANNEL_MESSAGE, text, [["e", GLOBAL, "", "root"]], at)
    return room.wrap_room_event(ROOM, SK_B, inner, created_at=at)


class Relay(FakeRelay):
    """A relay that gives at most `cap` stored messages, the newest ones; on_page(n, filter) may answer page n itself
    ("drop", "refuse", "silent", "ignore" the time limit, or a number: give only so many)."""

    def __init__(self, cap, on_page=None):
        super().__init__(max_limit=cap)
        self.cap, self.on_page, self.pages = cap, on_page, []

    def _on_message(self, client, raw):
        msg = json.loads(raw)
        if msg[0] != "REQ" or "until" not in msg[2]:
            return super()._on_message(client, raw)
        self.pages.append(msg[2])
        act = self.on_page(len(self.pages), msg[2]) if self.on_page else None
        if act == "drop":
            client.conn.close(code=1012, reason="restart")
        elif act == "refuse":
            self._send(client, ["CLOSED", msg[1], "error: try later"])
        elif act == "ignore":
            msg[2] = {k: v for k, v in msg[2].items() if k != "until"}
            super()._on_message(client, json.dumps(msg))
        elif isinstance(act, int):
            with self.lock:
                evs = sorted((e for e in self.events if matches(msg[2], e)), key=lambda e: -e["created_at"])[:act]
            for e in evs:
                self._send(client, ["EVENT", msg[1], e])
            self._send(client, ["EOSE", msg[1]])
        elif act != "silent":
            super()._on_message(client, raw)


def visitor(relay, path=None, start=True):
    svc = ChatService(path or make_tmp_dir("chat-missed-"), backoff_base=0.05, backoff_max=0.1)
    if path is None:
        svc.import_identity(SK_A.hex(), PASS)
        svc.update_settings(relays=[relay.url], dm_relays=[relay.url])
    if start:
        svc.enable(PASS)
    return svc


def ended(svc, relay, sub=ROOM_SUB):
    return svc._sub_state.get((relay.url, sub), {}).get("eose")


def been_there(relay, at):
    """A visitor who read the first message of the room and left. -> (folder, the relay's place)."""
    relay.events.append(message("the first", at))
    svc = visitor(relay)
    check(wait_until(lambda: svc.store.get_cursor(relay.url, ROOM_SUB) == at), "the first visit reads up to the newest")
    check(relay.pages == [], "and asks for nothing older: a first visit starts with the newest messages")
    svc.shutdown()
    return svc.store.dir


def texts(svc, scope="room"):
    return {r[0] for r in svc._sql("SELECT content FROM events WHERE scope=? AND pubkey=?", (scope, PK_B))}


def history(svc):
    return svc.unread_state("room")["history"]


def http(svc, method, path, body=None, query=""):
    keep, http_api._svc = http_api._svc, svc
    try:
        return http_api.handle(method, path, query, None if body is None else json.dumps(body).encode())[:2]
    finally:
        http_api._svc = keep


# ---------------------------------------------------------------------------------------------------------------
# every missed message is fetched, or the relay's place is kept
# ---------------------------------------------------------------------------------------------------------------
def test_1200_missed():
    n, first = 1200, NOW - 90_000
    gate, seen = threading.Event(), []
    relay = Relay(K.REQ_LIMIT, lambda i, f: (gate.wait(60), None)[1] if i == 1 else None).start()
    svc = None
    try:
        check(K.REQ_LIMIT == 500, "a relay is asked for 500 messages at a time")
        path = been_there(relay, first)
        with ProcessPoolExecutor(4) as pool:                            # signing 1,200 messages takes a while
            relay.events += pool.map(message, [f"missed {i}" for i in range(n)], [first + 700 + i * 60 for i in range(n)], chunksize=50)
        svc = visitor(relay, path)
        check(wait_until(lambda: len(texts(svc)) == 501 and relay.pages, 40), f"the newest 500 come first (got {len(texts(svc))})")
        check(history(svc) == "loading", "the room says that older ones are still being fetched")
        check(svc.store.get_cursor(relay.url, ROOM_SUB) == first, "the relay's place is kept meanwhile")
        st, j = http(svc, "GET", "/api/chat/feed", query="cursor=0&scope=room&limit=200")
        seen += [e["content"] for e in j["events"]]
        st, j = http(svc, "POST", "/api/chat/read", {"scope": "room"})
        check(st == 200 and j["unread"]["room"] == 501 - len(seen), f"only what was handed out is read (got {st} {j['unread']})")
        gate.set()
        check(wait_until(lambda: history(svc) == "complete", 40), f"then everything is here (got {history(svc)})")
        check(texts(svc) == {"the first"} | {f"missed {i}" for i in range(n)}, f"none of 1,200 is lost (got {len(texts(svc))})")
        check(svc.unread_counts()["room"] == n + 1 - len(seen), "the late ones are unread, also those older than what was read")
        check(wait_until(lambda: svc.store.get_cursor(relay.url, ROOM_SUB) == first + 700 + (n - 1) * 60), "now the place moves on")
        check(len(relay.pages) <= 6, f"in few requests (got {len(relay.pages)})")
        cur = 0
        while True:
            st, j = http(svc, "GET", "/api/chat/feed", query=f"cursor={cur}&scope=room&limit=200")
            if not j["events"]:
                break
            seen += [e["content"] for e in j["events"] if e["content"] not in seen]
            cur = j["cursor"]
            st, k = http(svc, "POST", "/api/chat/read", {"scope": "room"})
            check(k["unread"]["room"] == n + 1 - len(seen), f"after {len(seen)} shown the rest is unread (got {k['unread']})")
        check(len(seen) == n + 1 and k["unread"]["room"] == 0, "all shown, all read")
    finally:
        gate.set()
        if svc is not None:
            svc.shutdown()
        relay.stop()


def missed(on_page, n=45, cap=10, step=60, burst=None):
    """n messages missed on a relay that gives `cap` at a time. -> (relay, service, first time, last time)."""
    first = NOW - 80_000
    relay = Relay(cap, on_page).start()
    path = been_there(relay, first)
    times = [first + 700 + (i if burst is None else i // burst) * step for i in range(n)]
    relay.events += [message(f"missed {i}", at) for i, at in enumerate(times)]
    return relay, visitor(relay, path), first, times[-1]


def end(relay, svc):
    svc.shutdown()
    relay.stop()


def everything(n=45):
    return {"the first"} | {f"missed {i}" for i in range(n)}


def test_connection_ends_in_the_middle():
    places = []
    relay = svc = None

    def on_page(i, _):
        if i in (2, 5):
            places.append(relay.held())
            return "drop"
        return None
    first = NOW - 80_000
    relay = Relay(10, on_page).start()
    path = been_there(relay, first)
    relay.held = lambda: sqlite3.connect(os.path.join(path, "chat.db")).execute("SELECT last_ts FROM relay_cursors WHERE sub_name='room'").fetchall()
    relay.events += [message(f"missed {i}", first + 700 + i * 60) for i in range(45)]
    svc = visitor(relay, path)
    try:
        check(wait_until(lambda: history(svc) == "complete" and texts(svc) == everything()), f"after two lost connections nothing is missing (got {len(texts(svc))})")
        check(places == [[(first,)]] * 2, f"each new connection starts from the old place (got {places})")
        check(relay.connection_count() == 4, f"two reconnects (got {relay.connection_count()})")
    finally:
        end(relay, svc)


def test_page_refused_then_a_new_visit():
    relay, svc, first, last = missed(lambda i, _: "refuse" if i == 2 else None)
    try:
        check(wait_until(lambda: history(svc) == "partial"), f"a refused page: the room says that something is missing (got {history(svc)})")
        relay.add_event(message("live meanwhile", NOW - 10))
        check(wait_until(lambda: "live meanwhile" in texts(svc)), "new messages come in all the same")
        check(svc.store.get_cursor(relay.url, ROOM_SUB) == first, "the place is kept, also past a live message")
        svc.shutdown()
        svc = visitor(relay, svc.store.dir)
        check(wait_until(lambda: texts(svc) == everything() | {"live meanwhile"}), f"the next visit fetches the rest (got {len(texts(svc))})")
        check(wait_until(lambda: svc.store.get_cursor(relay.url, ROOM_SUB) == NOW - 10), "then the place moves on")
    finally:
        end(relay, svc)


def test_page_never_answered():
    backfill.PAGE_WAIT_SEC, keep = 0.3, backfill.PAGE_WAIT_SEC
    relay, svc, first, _ = missed(lambda i, _: "silent" if i == 1 else None)
    try:
        check(wait_until(lambda: history(svc) == "partial"), "a page without an answer is given up")
        check(svc.store.get_cursor(relay.url, ROOM_SUB) == first and not svc._page_now, "the place is kept")
    finally:
        backfill.PAGE_WAIT_SEC = keep
        end(relay, svc)


def test_many_in_one_second_and_short_answers():
    for name, kw in (("seven in each second", {"on_page": None, "burst": 7}),
                     ("answers cut short", {"on_page": lambda i, _: (3, 7, 2, 9)[i % 4]}),
                     ("exactly one second per answer: nobody can tell that it is all", {"on_page": None, "burst": 10, "n": 40, "state": "partial"})):
        state = kw.pop("state", "complete")
        relay, svc, _, last = missed(**kw)
        want = everything(kw.get("n", 45))
        try:
            check(wait_until(lambda: history(svc) == state), f"{name}: {state} (got {history(svc)})")
            check(texts(svc) == want, f"{name}: none lost (missing {len(want - texts(svc))})")
            check(wait_until(lambda: svc.store.get_cursor(relay.url, ROOM_SUB) == last), f"{name}: the place moves on")
        finally:
            end(relay, svc)


def test_relay_that_ignores_the_limits():
    relay, svc, first, last = missed(lambda i, _: "ignore")
    try:
        check(wait_until(lambda: history(svc) == "partial"), "a relay that does not page: the room says so")
        n = len(relay.pages)
        time.sleep(0.4)
        check(n <= 3 and len(relay.pages) == n, f"and it is not asked forever (got {len(relay.pages)})")
        check(wait_until(lambda: svc.store.get_cursor(relay.url, ROOM_SUB) == last), "its place moves on: asking again would not help")
    finally:
        end(relay, svc)
    backfill.BACKFILL_MAX_EVENTS, keep = 25, backfill.BACKFILL_MAX_EVENTS
    relay, svc, _, _ = missed(None)
    try:
        check(wait_until(lambda: history(svc) == "partial") and 25 <= len(texts(svc)) < 46, "a history without end is cut")
    finally:
        backfill.BACKFILL_MAX_EVENTS = keep
        end(relay, svc)


def test_disk_full_while_reading():
    first = NOW - 80_000
    relay = Relay(500).start()
    path = been_there(relay, first)
    relay.events += [message(f"missed {i}", first + 700 + i * 60) for i in range(6)]
    svc = visitor(relay, path, start=False)
    real = svc.store.insert_event

    def full(ev, **kw):
        if ev["content"] == "missed 3":
            raise sqlite3.OperationalError("database or disk is full")
        return real(ev, **kw)
    svc.store.insert_event = full
    svc.enable(PASS)
    try:
        check(wait_until(lambda: history(svc) == "partial" and len(texts(svc)) == 6), f"one message could not be saved (got {len(texts(svc))})")
        check(svc.store.get_cursor(relay.url, ROOM_SUB) == first, "the place is kept")
        svc.store.insert_event = real
        relay.drop_clients()
        check(wait_until(lambda: texts(svc) == everything(6) and history(svc) == "complete"), "the next connection brings it")
    finally:
        end(relay, svc)


def test_direct_messages():
    K.REQ_LIMIT, keep = 10, K.REQ_LIMIT
    relay = Relay(10).start()
    svc = visitor(relay, start=False)
    try:
        svc.set_contact(PK_B, "Bob")
        svc.update_settings(dms_open=True)
        svc.store.update_cursor(relay.url, DM_SUB, NOW - 5000)          # was here before
        rumors = [dm.build_rumor(PK_B, PK_A, f"missed {i}", created_at=NOW - 4000 + i) for i in range(35)]
        relay.events += [dm.wrap_dm(SK_B, PK_A, r) for r in rumors]
        svc.enable(PASS)
        check(wait_until(lambda: svc.unread_state("dm", PK_B)["history"] == "complete"), "every page of private messages was read")
        check(len(texts(svc, "dm")) == 35, f"none of 35 is lost (got {len(texts(svc, 'dm'))})")
        check(len(relay.pages) >= 3 and all(f["#p"] == [PK_A] and (f["since"] == NOW - 5000 - K.DM_RESUME_OVERLAP_SEC if "since" in f else f["limit"] < 10) for f in relay.pages),
              "each page asks for the same messages")
        check(wait_until(lambda: relay.live_subs() == {ROOM_SUB, DM_SUB, "dm_relays"}), f"no page stays open (got {relay.live_subs()})")
    finally:
        K.REQ_LIMIT = keep
        end(relay, svc)


# ---------------------------------------------------------------------------------------------------------------
# what counts as read
# ---------------------------------------------------------------------------------------------------------------
_n = [0]


def add(svc, peer, text, at, scope="room"):
    _n[0] += 1
    kind = K.KIND_CHANNEL_MESSAGE if scope == "room" else K.KIND_DM
    ev = {"id": f"{_n[0]:064x}", "kind": kind, "pubkey": PK_B, "created_at": at, "content": text, "tags": []}
    return svc.store.insert_event(ev, scope=scope, peer=peer)


def offline():
    svc = ChatService(make_tmp_dir("chat-missed-"))
    svc.import_identity(SK_A.hex(), PASS)
    return svc


def test_read_covers_what_was_handed_out():
    svc = offline()
    seqs = [add(svc, GLOBAL, f"m{i}", NOW + i) for i in range(6)]
    left = lambda: svc.unread_state("room")["unread"]  # noqa: E731
    svc.wait_for_events(seqs[3], 0, "room", GLOBAL)                      # the page got only the newest two
    check(svc.handed_out("room", GLOBAL, 0) == 0, "a gap: nothing may be marked")
    svc.wait_for_events(0, 0, "room", GLOBAL, 2)
    check(svc.handed_out("room", GLOBAL, 0) == seqs[1], "up to the gap")
    svc.wait_for_events(seqs[1], 0, "all", "", 2)
    check(svc.handed_out("room", GLOBAL, 0) >= seqs[5], "the gap is closed by a feed of every chat")
    svc.mark_read("room", "", svc.handed_out("room", GLOBAL, 0))
    late = add(svc, GLOBAL, "late", NOW + 1)
    check(left() == 1 and svc.handed_out("room", GLOBAL, 0) < late, "a message that comes later is not covered")
    other = add(svc, PK_B, "private", NOW, "dm")
    svc.wait_for_events(0, 0, "room", GLOBAL)
    check(svc.handed_out("dm", PK_B, 0) < other, "another chat's history covers no private message")
    svc.wait_for_events(0, 0, "dm", PK_B)
    check(svc.handed_out("dm", PK_B, 0) >= other, "its own does")
    for i in range(500):
        svc._note_handed("room", GLOBAL, i * 10 + 10_000, i * 10 + 10_001)
        svc._note_handed("dm", f"{i:064x}", 0, 5)
        svc._note_handed("dm", f"{i + 500:064x}", 0, 5)
    check(len(svc._handed) <= 513 and max(len(v) for v in svc._handed.values()) <= 64, "the notes stay small")
    svc.shutdown()


def test_read_waits_for_the_history():
    svc = offline()
    last = [add(svc, GLOBAL, f"m{i}", NOW + i) for i in range(3)][-1]
    t = threading.Timer(0.3, lambda: svc.wait_for_events(0, 0, "room", GLOBAL))      # the page asked for both at once
    t.start()
    t0 = time.monotonic()
    check(svc.handed_out("room", GLOBAL) >= last and time.monotonic() - t0 < 1.2, "a read right after the history request covers it")
    svc.mark_read("room", "", last)
    t0 = time.monotonic()
    svc.handed_out("room", GLOBAL)
    check(time.monotonic() - t0 < 0.3, "without unread messages it does not wait")
    svc.shutdown()


def test_first_unread_and_from():
    svc = offline()
    seqs = [add(svc, GLOBAL, f"m{i}", NOW + 100 + i) for i in range(4)]
    old = add(svc, GLOBAL, "older, fetched later", NOW + 50)
    s = svc.unread_state("room")
    check(s["unread"] == 5 and s["first_unread"]["seq"] == old and s["from_seq"] == seqs[0] and s["read_seq"] == 0,
          f"the first unread is the oldest by time (got {s})")
    check(s["history"] == "offline", f"without a relay nobody knows more (got {s['history']})")
    for body, code in (({"from": seqs[2]}, 400), ({"seq": seqs[1], "from": seqs[2]}, 400), ({"seq": 5, "from": -1}, 400),
                       ({"seq": 5, "from": True}, 400), ({"seq": 5, "from": "1"}, 400)):
        svc_read = lambda: http_read(svc, {"scope": "room", **body})  # noqa: E731, B023
        check(svc_read()[0] == code, f"{body} -> {code}")
    st, j = http_read(svc, {"scope": "room", "seq": seqs[3], "from": seqs[2]})
    check(st == 409 and j["code"] == "older_unread" and j["first_unread"]["seq"] == seqs[0] and svc.unread_state("room")["unread"] == 5,
          f"refused while two older ones are not shown; nothing is marked (got {st} {j})")
    st, j = http_read(svc, {"scope": "room", "seq": seqs[3], "from": seqs[0]})
    check(st == 200 and set(j) == {"ok", "unread", "unread_mentions", "rooms"} and j["unread"]["room"] == 1,
          f"shown from the first one on: read; the late one stays unread (got {st} {j})")
    st, j = http_read(svc, {"scope": "room", "seq": old, "from": old})
    check(st == 200 and j["unread"]["room"] == 0 and svc.unread_state("room")["first_unread"] is None, "then that one")
    a = add(svc, PK_B, "one", NOW, "dm")
    b = add(svc, PK_B, "two", NOW + 1, "dm")
    st, j = http_read(svc, {"scope": "dm", "peer": PK_B, "seq": b, "from": b})
    check(st == 409 and j["first_unread"]["seq"] == a, "the same in a private thread")
    svc.add_mute("pubkey", PK_B)
    s = svc.unread_state("dm", PK_B)
    st, j = http_read(svc, {"scope": "dm", "peer": PK_B, "seq": b, "from": b})
    check(s["unread"] == 0 and s["first_unread"] is None and st == 200 and svc.unread_state("dm", PK_B)["read_seq"] == 0,
          "a muted person's thread has no first unread and keeps its mark")
    svc.shutdown()


def http_read(svc, body):
    keep, http_api._svc = http_api._svc, svc
    try:
        return http_api._read(body)[:2]
    except http_api.ApiError as e:
        return e.status, {**e.extra, "code": e.code}
    finally:
        http_api._svc = keep


def test_unread_route():
    relay = Relay(500).start()
    relay.events.append(message("hello", NOW - 50))
    svc = visitor(relay)
    try:
        check(wait_until(lambda: history(svc) == "complete" and texts(svc)), "connected")
        st, j = http(svc, "GET", "/api/chat/unread", query="scope=room")
        check(st == 200 and set(j) == {"scope", "peer", "unread", "first_unread", "from_seq", "read_seq", "history"}
              and j["unread"] == 1 and set(j["first_unread"]) == {"id", "seq", "created_at"} and j["first_unread"]["created_at"] == NOW - 50
              and j["history"] == "complete", f"GET unread (got {st} {j})")
        for q, code in (("", 400), ("scope=all", 400), ("scope=dm&peer=zz", 400), (f"scope=room&room_id={'ab' * 32}", 404)):
            check(http(svc, "GET", "/api/chat/unread", query=q)[0] == code, f"GET unread ?{q[:30]} -> {code}")
        check(http(svc, "POST", "/api/chat/unread", {})[0] == 405, "GET only")
        st, j = http(svc, "POST", "/api/chat/read", {"scope": "room", "seq": 9, "from": 9})
        check(st == 409 and j["first_unread"]["created_at"] == NOW - 50 and j["code"] == "older_unread" and j["detail"], f"refused over HTTP (got {st} {j})")
        t0 = time.monotonic()
        st, j = http(svc, "POST", "/api/chat/read", {"scope": "room"})
        check(st == 200 and j["unread"]["room"] == 1 and time.monotonic() - t0 < 4, "a read by a page that was given nothing marks nothing")
    finally:
        end(relay, svc)


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_")]:
        t0 = time.monotonic()
        t()
        if os.environ.get("CHAT_TEST_TIMES"):
            print(f"{t.__name__} {time.monotonic() - t0:.1f} s")
    done("test_chat_missed")
