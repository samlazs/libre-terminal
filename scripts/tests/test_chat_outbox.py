"""Libre Chat sending, against the in-process fake relay (made-up keys): the state shown for a message is always true.

Covers: two clicks on one message, also in two programs within one second; the same words many times in one second; a client_id used
for another content, chat, kind of chat or identity; a late yes, also after thousands of other messages; the message coming back from a
relay; every relay saying no; a message that nobody has is taken back without a trace; too old; deleted; a full disk;
nothing taken while a relay is away goes out when it comes back; the same over HTTP. test_chat_outbox_kill.py stops the
program in the middle.
"""

import hashlib
import json
import os
import sqlite3
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

from nostr_fake_relay import FakeRelay  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import crypto, dm, http_api, outbox, room  # noqa: E402
from chat import events as E  # noqa: E402
from chat import service as service_module  # noqa: E402
from chat.relay import RelayPool, _RelayConn  # noqa: E402
from chat.service import ChatService  # noqa: E402

K.GLOBAL_POW_BITS = 0                                  # the proof of work is not what is tested here
K.PUBLISH_WAIT_SEC = 1.0
PASS = "test passphrase"
_real_encrypt = crypto.nip49_encrypt
crypto.nip49_encrypt = lambda sk, pw, log_n=4, **kw: _real_encrypt(sk, pw, 4, **kw)      # a cheap scrypt
GLOBAL = K.GLOBAL_CHANNEL_ID


def key(name):
    sk = hashlib.sha256(f"outbox test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")
SK_C, PK_C = key("carol")
TEXT = "the one message"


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


# ---------------------------------------------------------------------------------------------------------------
# the service
# ---------------------------------------------------------------------------------------------------------------
def make(relays, sk=SK_A, path=None, enable=True):
    svc = ChatService(path or make_tmp_dir("chat-outbox-"), backoff_base=0.05, backoff_max=0.1)
    if path is None:
        svc.update_settings(relays=[r.url if hasattr(r, "url") else r for r in relays], sync_devices=False, dm_strangers="allow")
        svc.import_identity(sk.hex(), PASS)
    else:
        svc.unlock_identity(PASS)
    if enable:
        svc.enable()
        up = [r.url for r in relays if hasattr(r, "url") and r._server is not None]
        assert wait_until(lambda: all(h["eose"] for h in svc.relay_health() if h["url"] in up)), "connected"
    return svc


def send(svc, scope="room", text=TEXT, cid="message-0001", **kw):
    return svc.send_dm(PK_B, text, client_id=cid, **kw) if scope == "dm" else svc.send_room_message(text, client_id=cid, **kw)


def sent_to(r):
    """The messages a relay was given, own copies and other traffic left out."""
    return [e for e in r.received_events if e["kind"] == 42 or (e["kind"] == 1059 and ["p", PK_B] in e["tags"])]


def seen_by_reader(relays, scope):
    """How often someone who reads all these relays sees the message."""
    ids = []
    for r in relays:
        for e in r.events:
            if scope == "room" and e["kind"] == 42:
                inner = room.unwrap_room_event(room.derive_room(), e)["inner"]
            elif scope == "dm" and e["kind"] == 1059 and ["p", PK_B] in e["tags"]:
                inner = dm.unwrap_dm(SK_B, e)["rumor"]
            else:
                continue
            ids += [inner["id"]] if inner["content"] == TEXT else []
    return len(set(ids))


def refusal(fn):
    try:
        fn()
    except (ValueError, ConnectionError) as e:
        return getattr(e, "code", "") or str(e)
    return "went through"


def test_offline_then_user():
    r = FakeRelay().start()
    svc = make([r])
    try:
        url, port = r.url, r._server.socket.getsockname()[1]
        r.stop()
        r.drop_clients()
        check(wait_until(lambda: not svc._online()), "the relay is gone")
        got = send(svc)
        check(got["send"]["state"] == "waiting" and got["seq"] and got["send"]["can_retry"] and got["send"]["can_take_back"],
              f"written offline: kept, waiting (got {got['send']})")
        check(refusal(lambda: svc.send_room_message("no name")) == "Disconnected from all relays", "without a client_id it is refused, as before")
        check(send(svc)["send"]["state"] == "waiting", "sent again offline: still waiting, not a second one")
        back = FakeRelay()
        from websockets.sync.server import serve
        back._server = serve(back._handler, "127.0.0.1", port, compression=None, max_size=2 ** 20)
        threading.Thread(target=back._server.serve_forever, daemon=True).start()
        back.url = url
        check(wait_until(lambda: svc._online()), "the relay is back")
        time.sleep(0.4)
        check(back.published_ids() == [] and svc.send_state(client_id="message-0001")["state"] == "waiting", "nothing went out by itself")
        check(svc.retry_send("message-0001")["send"]["state"] == "accepted" and len(back.published_ids()) == 1, "the user sends it")
        back.stop()
    finally:
        svc.shutdown()


def test_bound():
    r = FakeRelay().start()
    svc = make([r])
    try:
        other = svc.join_named_room("rates")["id"]
        check(send(svc)["send"]["state"] == "accepted", "sent")
        n = len(r.published_ids())
        for what, fn in (("another content", lambda: send(svc, text="something else")),
                         ("another room", lambda: send(svc, room_id=other)),
                         ("a private thread", lambda: send(svc, "dm")),
                         ("another reply", lambda: send(svc, reply_to="ab" * 32))):
            check(refusal(fn) == "client_id_mismatch", f"{what}: refused (got {refusal(fn)})")
        check(send(svc)["send"]["state"] == "accepted" and len(r.published_ids()) == n, "the same again: nothing is sent")
        card = [["lt-card", "dash1", "card1"]]          # a room id is a valid person too
        send(svc, cid="message-0009", extra_tags=card)
        n = len(r.published_ids())
        check(refusal(lambda: svc.send_dm(GLOBAL, TEXT, extra_tags=card, client_id="message-0009")) == "client_id_mismatch" and len(r.published_ids()) == n,
              "the same name, words and number, but private instead of in a room: refused")
        for bad in ("short", "x" * 65, "with space", 5):
            check("client_id must be" in refusal(lambda bad=bad: send(svc, cid=bad)), f"client_id {str(bad)[:12]!r}: refused")
        offline = svc.outbox.asked
        svc.outbox.asked = lambda *a: (_ for _ in ()).throw(sqlite3.OperationalError("disk full"))
        got = send(svc, "dm", cid="message-0002")
        check(got["send"]["state"] == "waiting" and len(r.published_ids()) == n + 1,
              f"a relay that cannot be noted as asked gets nothing but the owner's own copy (got {got['send']})")
        svc.outbox.asked = offline
        svc.import_identity(SK_C.hex(), PASS, replace=True)
        check(wait_until(lambda: svc._online()), "still connected")
        check(refusal(lambda: send(svc, "dm", cid="message-0002")) == "client_id_mismatch"
              and refusal(lambda: svc.retry_send("message-0002")) == "other_identity", "never under another identity")
        check(refusal(lambda: send(svc, cid="message-0003", identity=PK_A)) == "other_identity",
              "a message written under the earlier identity is not sent under the new one")
        check(svc.unsettled_sends() == [], "nor listed there")
        svc.import_identity(SK_A.hex(), PASS, replace=True)
        check([m["client_id"] for m in svc.unsettled_sends()] == ["message-0002"], "back under the first one it is")
    finally:
        svc.shutdown()
        r.stop()


def test_two_clicks():
    r = FakeRelay().start()
    svc = make([r])
    try:
        out = []
        ts = [threading.Thread(target=lambda: out.append(send(svc)["send"]["state"])) for _ in range(5)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        check(out == ["accepted"] * 5 and len(r.published_ids()) == 1, f"five clicks at once: one message (got {out} {len(r.published_ids())})")
        a, b = svc.send_room_message("ok"), svc.send_room_message("ok")
        check(a["event"]["id"] != b["event"]["id"] and b["seq"], "the same words written twice are two messages")
    finally:
        svc.shutdown()
        r.stop()


class OneSecond:
    """Every message is written in the same second."""

    def __init__(self, now=None):
        self.now = now or int(time.time())

    def __enter__(self):
        self.real = service_module.fresh
        service_module.fresh = lambda build, exists: outbox.fresh(build, exists, self.now)

    def __exit__(self, *_):
        service_module.fresh = self.real


def in_two_programs(r, scope, cids, policy=None):
    """Two programs on one folder send the same words in the same second, each having looked before the other one wrote. -> their
    answers"""
    r.ok_policy = policy
    a = make([r])
    b = make([r], path=a.store.dir)
    out, both = {}, threading.Barrier(2)
    for svc in (a, b):
        def file_send(*args, real=svc._file_send, first=[True], **kw):  # noqa: B006
            if first:
                first.clear()
                both.wait(5)
            return real(*args, **kw)
        svc._file_send = file_send

    def go(svc, name, cid):
        try:
            out[name] = send(svc, scope, cid=cid)
        except Exception as e:  # noqa: BLE001
            out[name] = e
    try:
        with OneSecond():
            ts = [threading.Thread(target=go, args=(svc, n, cid)) for n, (svc, cid) in enumerate(zip((a, b), cids, strict=True))]
            [t.start() for t in ts]
            [t.join() for t in ts]
        rows = a._sql("SELECT COUNT(*) FROM outbox")[0][0], a._sql("SELECT COUNT(*) FROM events WHERE scope=?", (scope,))[0][0]
        return out[0], out[1], rows
    finally:
        a.shutdown()
        b.shutdown()


def test_two_programs_one_second():
    r = FakeRelay().start()
    try:
        for scope in ("room", "dm"):
            for policy, state in ((None, "accepted"), (lambda ev: (False, "no"), "refused"), (lambda ev: None, "unknown")):
                with r.lock:
                    r.received_events.clear()
                    r.events.clear()
                one_, two, rows = in_two_programs(r, scope, ("message-0001", "message-0001"), policy)
                check(isinstance(one_, dict) and isinstance(two, dict), f"{scope}: both answer (got {one_!r:.100} {two!r:.100})")
                sent = sent_to(r)
                check(rows == (1, 1) and len(sent) == 1, f"{scope}, {state}: one message, one wrap (got {rows}, {len(sent)})")
                check(one_["send"]["seq"] == two["send"]["seq"] and one_["seq"] == two["seq"] is not None and one_["event"]["id"] == two["event"]["id"]
                      and one_["send"]["state"] == two["send"]["state"] == state, f"{scope}: the same answer, {state} (got {one_['send']} {two['send']})")
            with r.lock:
                r.received_events.clear()
                r.events.clear()
            one_, two, rows = in_two_programs(r, scope, ("message-0001", "message-0002"))
            check(rows == (2, 2) and len({e["id"] for e in sent_to(r)}) == 2 and one_["event"]["id"] != two["event"]["id"]
                  and one_["send"]["state"] == two["send"]["state"] == "accepted", f"{scope}: under two names they are two messages, each filed (got {rows})")
    finally:
        r.stop()


def test_many_in_one_second():
    r = FakeRelay().start()
    svc = make([r])
    try:
        now = int(time.time())
        for scope in ("room", "dm"):
            with OneSecond(now):
                got = [send(svc, scope, cid=f"bump-{scope}-{i:02}") for i in range(13)]
                check(all(g["seq"] for g in got) and [g["send"]["client_id"] for g in got] == [f"bump-{scope}-{i:02}" for i in range(13)]
                      and len({g["event"]["created_at"] for g in got}) == 13, f"{scope}: thirteen times the same words in one second: each its own message")
        check(len({e["id"] for e in sent_to(r)}) == 26 and svc._sql("SELECT COUNT(*) FROM outbox")[0][0] == 26, "every wrap that went out is on file")
        outbox.FRESH_SEC, keep = 13, outbox.FRESH_SEC
        n = len(r.received_events)
        with OneSecond(now):
            check("many times" in refusal(lambda: send(svc, cid="bump-room-99")) and len(r.received_events) == n, "without a free second nothing is sent")
        outbox.FRESH_SEC = keep
    finally:
        svc.shutdown()
        r.stop()


def raw(r, *msg):
    r.push_raw(json.dumps(list(msg)))


def test_answers():
    r = FakeRelay(ok_policy=lambda ev: None).start()
    svc = make([r])
    try:
        late = send(svc)
        outer = late["outer"]["id"]
        check(late["send"]["state"] == "unknown" and not late["send"]["can_take_back"], "no answer in time: unknown")
        check(refusal(lambda: svc.take_back("message-0001")) == "may_have_arrived", "a message that may have arrived is not taken back")
        conn = svc._pool._conns[r.url]
        for i in range(2500):                           # as many others as it takes to forget the first one
            conn.sent_events[f"{i:064x}"] = {"id": f"{i:064x}"}
        conn.sent_events.pop(outer, None)
        raw(r, "OK", "cd" * 32, True, "")
        raw(r, "OK", outer, True, "")
        check(wait_until(lambda: svc.send_state(client_id="message-0001")["state"] == "accepted"), "a late yes counts, however late")
        raw(r, "OK", outer, False, "changed my mind")
        time.sleep(0.2)
        check(svc.send_state(client_id="message-0001")["state"] == "accepted", "and is not taken back by a later no")

        got = send(svc, cid="message-0002", text="comes back")
        check(got["send"]["state"] == "unknown", "asked, no answer")
        r.add_event(got["outer"])                       # the relay had it all along
        check(wait_until(lambda: svc.send_state(client_id="message-0002")["state"] == "accepted"), "it comes back from the relay: accepted")

        got = send(svc, cid="message-0003", text="comes back after a restart")
        d = svc.store.dir
        svc.shutdown()
        with r.lock:
            r.events.append(got["outer"])
        svc = make([r], path=d)
        check(wait_until(lambda: svc.send_state(client_id="message-0003")["state"] == "accepted"), "also after a restart")

        r.ok_policy = lambda ev: (False, "blocked: not here")
        got = send(svc, cid="message-0004", text="refused")["send"]
        check(got["state"] == "refused" and got["can_retry"] and got["relays"][r.url] == {"status": "rejected", "message": "blocked: not here"},
              f"every relay said no: refused, with its words (got {got})")
        r.ok_policy = lambda ev: None
        check(svc.retry_send("message-0004")["send"]["state"] == "unknown", "asked again without an answer: unknown again")
        raw(r, "OK", svc.outbox.get("message-0004")["outer_id"], False, "duplicate: have it")
        check(wait_until(lambda: svc.send_state(client_id="message-0004")["state"] == "accepted"), "a relay that has it already has accepted it")
        check(svc.send_state(event_id="ab" * 32) is None, "a message not sent from here has no state")
    finally:
        svc.shutdown()
        r.stop()


def test_take_back_and_old():
    r = FakeRelay(ok_policy=lambda ev: (False, "no")).start()
    svc = make([r])
    try:
        got = send(svc, text="nobody has this")
        n = len(r.published_ids())
        check(b"nobody has this" in table_dump(svc.store.dir).encode(), "it is stored")
        res = svc.delete_message(got["event"]["id"])
        check(res["event"]["id"] == "" and len(r.published_ids()) == n, "deleting a message nobody has tells no relay about it")
        left = table_dump(svc.store.dir)
        check(not [x for x in ("nobody has this", "message-0001", got["event"]["id"], got["outer"]["id"]) if x in left], "and leaves no trace")
    finally:
        svc.shutdown()
        r.stop()

    r = FakeRelay(ok_policy=lambda ev: None).start()
    svc = make([r])
    try:
        for cid, text in (("message-0001", "soon too old"), ("message-0002", "deleted"), ("message-0003", "sent just in time")):
            send(svc, cid=cid, text=text)
        svc.delete_message(svc.send_state(client_id="message-0002")["id"])
        check(refusal(lambda: svc.retry_send("message-0002")) == "message_gone" and "message-0002" not in
              [m["client_id"] for m in svc.unsettled_sends()], "a deleted message is not sent again")
        made, n = svc.send_state(client_id="message-0003")["created_at"], len(r.published_ids())
        svc._clock = lambda: made + outbox.RETRY_SEC
        r.ok_policy = None
        check(svc.retry_send("message-0003")["send"]["state"] == "accepted", "ten minutes later it still goes out")
        svc._clock = lambda: made + outbox.RETRY_SEC + 1
        m = svc.send_state(client_id="message-0001")
        check(m["too_old"] and not m["can_retry"] and m["state"] == "unknown" and refusal(lambda: svc.retry_send("message-0001")) == "too_old"
              and refusal(lambda: send(svc, text="soon too old")) == "too_old" and len(r.published_ids()) == n + 1,
              f"after that it is too old, and still unknown (got {m})")
        svc.leave_room(svc.join_named_room("rates")["id"], delete_history=True)
        rid = svc.join_named_room("rates")["id"]
        send(svc, cid="message-0004", room_id=rid)
        svc.leave_room(rid, delete_history=True)
        check(svc.send_state(client_id="message-0004") is None and "message-0004" not in table_dump(svc.store.dir), "a room left with its history takes these with it")
    finally:
        svc.shutdown()
        r.stop()


def table_dump(path):
    db = sqlite3.connect(str(path / "chat.db"))
    try:
        return "\n".join(db.iterdump())
    finally:
        db.close()


def test_own_after_change():
    """A room message that no relay ever answered is still the owner's own after a change of identity and a restart."""
    r = FakeRelay(ok_policy=lambda ev: None).start()
    svc = make([r])
    d = svc.store.dir
    try:
        send(svc)
        svc.import_identity(SK_C.hex(), PASS, replace=True)
        svc.shutdown()
        svc = make([r], path=d, enable=False)
        check(svc.unread_counts() == {"room": 0, "dm": 0}, f"not unread (got {svc.unread_counts()})")
    finally:
        svc.shutdown()
        r.stop()


def test_http():
    r = FakeRelay().start()
    svc = make([r])
    keep, http_api._svc = http_api._svc, svc

    def api(method, path, body=None, query=""):
        http_api._room_bucket.reset()
        http_api._dm_bucket.reset()
        st, j, _ = http_api.handle(method, path, query, json.dumps(body).encode() if body is not None else None)
        return st, j
    try:
        r.ok_policy = lambda ev: None
        body = {"scope": "room", "content": TEXT, "client_id": "message-0001", "identity": PK_A}
        st, j = api("POST", "/api/chat/send", body)
        check(st == 200 and (j["state"], j["client_id"], j["can_retry"]) == ("unknown", "message-0001", True), f"the answer has the state (got {st} {j})")
        st, j = api("GET", "/api/chat/outbox")
        check(st == 200 and [(m["state"], m["scope"], m["peer"]) for m in j["messages"]] == [("unknown", "room", GLOBAL)], f"the list (got {j})")
        r.ok_policy = None
        st, j = api("POST", "/api/chat/outbox", {"action": "retry", "client_id": "message-0001"})
        check(st == 200 and j["message"]["state"] == "accepted" and j["message"]["relays"][r.url]["status"] == "ok", f"retry (got {st} {j})")
        check(api("GET", "/api/chat/outbox")[1]["messages"] == [] and api("GET", "/api/chat/outbox", query="client_id=message-0001")[1]["messages"][0]["state"]
              == "accepted", "accepted ones leave the list and can still be asked for")
        for b, want in (({**body, "content": "x"}, (409, "client_id_mismatch")), ({**body, "identity": PK_B, "client_id": "message-0009"}, (409, "other_identity")),
                        ({**body, "client_id": "no"}, (400, "invalid_message")), ({**body, "identity": "zz"}, (400, "invalid_message")),
                        ({"scope": "dm", "peer": PK_B, "content": "x", "edit": "ab" * 32, "client_id": "message-0008"}, (400, "invalid_message"))):
            st, j = api("POST", "/api/chat/send", b)
            check((st, j["code"]) == want, f"{want[1]} (got {st} {j})")
        for b, want in (({"action": "retry", "client_id": "message-0777"}, (404, "unknown_message")), ({"action": "take_back", "client_id": "message-0001"},
                        (409, "may_have_arrived")), ({"action": "nope"}, (400, "bad_request")), ({"action": "retry"}, (400, "bad_request"))):
            st, j = api("POST", "/api/chat/outbox", b)
            check((st, j["code"]) == want, f"{want[1]} (got {st} {j})")
        real = svc.store.insert_event
        svc.store.insert_event = lambda *a, **kw: (_ for _ in ()).throw(sqlite3.OperationalError("database or disk is full"))
        n = len(r.published_ids())
        st, j = api("POST", "/api/chat/send", {"scope": "room", "content": "no room for it"})
        svc.store.insert_event = real
        check((st, j["code"]) == (500, "save_failed") and len(r.published_ids()) == n, f"a full disk: nothing is sent, and it says so (got {st} {j})")
    finally:
        http_api._svc = keep
        svc.shutdown()
        r.stop()


if __name__ == "__main__":
    test_offline_then_user()
    test_bound()
    test_two_clicks()
    test_two_programs_one_second()
    test_many_in_one_second()
    test_answers()
    test_take_back_and_old()
    test_own_after_change()
    test_http()
    test_dropped_queue()
    test_taken_only_while_connected()
    done("test_chat_outbox")
