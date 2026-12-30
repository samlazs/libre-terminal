"""Libre Chat unread counts, previews and read marks, offline (made-up keys, no relay).

Covers: a read mark never passes the newest stored message, never moves back when two windows report at once, and never
clears another room or thread; a muted person leaves no unread number and no preview in any list, and both return on
unmute; messages the owner sent under an earlier identity are not unread and still read as the owner's; all of it after
a restart.
"""

import hashlib
import threading

from _common import check, done, make_tmp_dir

from chat import constants as K  # noqa: E402
from chat import crypto, http_api  # noqa: E402
from chat.service import ChatService  # noqa: E402

PASS = "test passphrase"
_real_encrypt = crypto.nip49_encrypt
crypto.nip49_encrypt = lambda sk, pw, log_n=4, **kw: _real_encrypt(sk, pw, 4, **kw)      # a cheap scrypt
GLOBAL = K.GLOBAL_CHANNEL_ID


def key(name):
    sk = hashlib.sha256(f"unread test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")
_, PK_P = key("peer")
_, PK_Q = key("other peer")
_n = [0]


def add(svc, scope, peer, author, text="hello", tags=()):
    _n[0] += 1
    kind = K.KIND_CHANNEL_MESSAGE if scope == "room" else K.KIND_DM
    ev = {"id": f"{_n[0]:064x}", "kind": kind, "pubkey": author, "created_at": 1_800_000_000 + _n[0], "content": text,
          "tags": [list(t) for t in tags]}
    return svc.store.insert_event(ev, scope=scope, peer=peer)


def service(path=None, sk=SK_A):
    svc = ChatService(path or make_tmp_dir("chat-unread-"))
    if path is None:
        svc.import_identity(sk.hex(), PASS)
    else:
        svc.unlock_identity(PASS)
    return svc


def thread(svc, peer):
    return next(t for t in svc.list_dm_threads() if t["peer"] == peer)


def read(svc, body):
    keep, http_api._svc = http_api._svc, svc
    try:
        return http_api._read(body)[1]
    finally:
        http_api._svc = keep


def test_mark_stops_at_the_newest():
    svc = service()
    d = svc.store.dir
    for scope, peer, body in (("room", GLOBAL, {"scope": "room", "room_id": GLOBAL}), ("dm", PK_P, {"scope": "dm", "peer": PK_P})):
        last = add(svc, scope, peer, PK_P)
        for seq in (10 ** 9, 2 ** 80):
            check(read(svc, {**body, "seq": seq})["unread"][scope] == 0, f"{scope}: read up to the newest")
            check(svc.mark_read(scope, peer, seq)["seq"] == last, f"{scope}: a mark of {seq:.0e} stops at the newest message")
        add(svc, scope, peer, PK_P, "a later one")
        check(svc.unread_counts()[scope] == 1, f"{scope}: a message that comes later is unread")
    check(svc.mark_read("dm", PK_Q, 10 ** 9)["seq"] == 0, "a thread without messages gets no mark ahead of time")
    add(svc, "dm", PK_Q, PK_Q)
    svc.mark_read("dm", PK_P)
    check(svc.unread_counts() == {"room": 1, "dm": 1}, "reading one thread leaves the room and the other thread unread")
    svc.shutdown()
    svc = service(d)
    check(svc.unread_counts() == {"room": 1, "dm": 1} and thread(svc, PK_Q)["unread"] == 1, "the same after a restart")
    svc.shutdown()


def test_two_windows_mark():
    svc = service()
    seqs = [add(svc, "room", GLOBAL, PK_P) for _ in range(40)]
    real, gate = svc.store.get_meta, threading.Barrier(2)

    def slow(k, default=None):                          # both windows look at the mark before either moves it
        v = real(k, default)
        if k == "read_seq:room":
            try:
                gate.wait(0.3)
            except threading.BrokenBarrierError:
                pass
        return v
    svc.store.get_meta = slow
    done_first = threading.Event()

    def newer():
        svc.mark_read("room", GLOBAL, seqs[-1])
        done_first.set()

    real_set = svc.store.set_meta

    def set_meta(k, v):                                 # the older report is written last
        if k == "read_seq:room" and int(v) == seqs[5]:
            done_first.wait(3)
        real_set(k, v)
    svc.store.set_meta = set_meta
    ts = [threading.Thread(target=newer), threading.Thread(target=svc.mark_read, args=("room", GLOBAL, seqs[5]))]
    [t.start() for t in ts]
    [t.join() for t in ts]
    del svc.store.get_meta, svc.store.set_meta
    check(svc.unread_counts()["room"] == 0, f"two windows never move a mark back (got {svc.unread_counts()['room']} unread)")
    svc.shutdown()


def test_muted_leaves_nothing():
    svc = service()
    d = svc.store.dir
    add(svc, "dm", PK_P, PK_P, "first secret line")
    add(svc, "dm", PK_P, PK_A, "my answer")
    add(svc, "dm", PK_P, PK_P, "last secret line")
    add(svc, "dm", PK_Q, PK_Q, "an earlier friend")
    add(svc, "dm", PK_P, PK_P, "newest secret line")
    before = thread(svc, PK_P)
    check(before["unread"] == 3 and before["preview"] == "newest secret line"
          and svc.list_dm_threads()[0]["peer"] == PK_P, f"before the mute (got {before})")
    svc.add_mute("pubkey", PK_P)
    for label in ("muted", "after a restart"):
        t = thread(svc, PK_P)
        check((t["unread"], t["preview"], t["last_ts"], t["last_mine"], t.get("muted")) == (0, "", 0, False, True),
              f"{label}: no count, no preview, no time (got {t})")
        check([x["peer"] for x in svc.list_dm_threads()] == [PK_Q, PK_P], f"{label}: a muted thread does not rise to the top")
        check(svc.unread_counts()["dm"] == sum(x["unread"] for x in svc.list_dm_threads()) == 1, f"{label}: total and rows agree")
        check("secret line" not in repr(svc.list_dm_threads()) + repr(svc.search_events("secret")) + repr(svc.export_history())
              + repr(svc.wait_for_events(0)), f"{label}: nothing of it in lists, search, export or feed")
        svc.shutdown()
        svc = service(d)
    svc.remove_mute("pubkey", PK_P)
    t = thread(svc, PK_P)
    check((t["unread"], t["preview"], t.get("muted")) == (3, "newest secret line", False), "unmuting brings both back")
    svc.shutdown()


def test_new_identity_unread():
    svc = service()
    d = svc.store.dir
    add(svc, "dm", PK_P, PK_P)
    add(svc, "dm", PK_P, PK_A, "sent under the first key")
    add(svc, "room", GLOBAL, PK_A, "room post under the first key", [("p", PK_B, "")])
    add(svc, "room", GLOBAL, PK_P)
    want = svc.unread_counts()
    check(want == {"room": 1, "dm": 1}, f"one of each is unread (got {want})")
    svc.store.set_meta("own_keys", None)                # a folder written before keys were remembered
    svc.import_identity(SK_B.hex(), PASS, replace=True)
    for label in ("after a change of identity", "and a restart"):
        check(svc.unread_counts() == want and thread(svc, PK_P)["unread"] == 1, f"{label}: own old messages are not unread")
        check(svc.unread_mentions() == 0 and thread(svc, PK_P)["last_mine"] is True, f"{label}: and still read as the owner's")
        svc.shutdown()
        svc = service(d)
    add(svc, "room", GLOBAL, PK_P, "to the new key", [("p", PK_B, "")])
    check(svc.unread_mentions() == 1 and svc.unread_counts()["room"] == 2, "a mention of the present key counts")
    svc.shutdown()


if __name__ == "__main__":
    test_mark_stops_at_the_newest()
    test_two_windows_mark()
    test_muted_leaves_nothing()
    test_new_identity_unread()
    done("test_chat_unread")
