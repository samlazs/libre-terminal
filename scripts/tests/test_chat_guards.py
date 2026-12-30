"""Libre Chat ingestion guards, offline, against the in-process fake relay of scripts/tests/nostr_fake_relay.py.

Covers: kind 10050 honoured only on the owner's inbox-list subscription while DMs are subscribed, or on an inbox
lookup for that author (anything else dropped and not remembered); close / leave / DMs-closed racing an event in
flight (a deterministic hook inside the service, no sleeps): nothing stored and no cursor written once the chat is
closed, leave with history delete leaves no row behind, and stopping the pool never clears the subscription state of
a pool a concurrent enable() started; a gift wrap that arrives while the key is locked is not remembered, so it is
stored once unlocked; a relay that never sends EOSE gets the live caps after the REQ limit plus a margin; private
room secrets are re-sealed under a new identity (or the replace is refused while they cannot be opened), and secrets
that cannot be opened are never overwritten (409 room_secrets_unreadable).
"""

import hashlib
import json
import os
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)

from chat import constants as K  # noqa: E402
from chat import crypto, dm, moderation, room  # noqa: E402
from chat import events as E  # noqa: E402
from chat import http_api  # noqa: E402
from chat.service import DM_RELAYS_SUB, DM_SUB, ROOM_SUB, ChatService, room_sub_id  # noqa: E402
from chat.store import ROOMS_DPAPI, ROOMS_SEALED, ChatStore  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())


def key(name):
    sk = hashlib.sha256(f"guards test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")
SK_C, PK_C = key("carol")
CH = K.GLOBAL_CHANNEL_ID
GLOBAL = room.derive_room()
IS_WIN = os.name == "nt"
PASS = None if IS_WIN else "test passphrase"
RELAYS: list = []


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def raises(fn, exc=Exception):
    try:
        fn()
    except exc as e:
        return e
    return None


def relay(**kw):
    r = FakeRelay(**kw).start()
    RELAYS.append(r)
    return r


def make_service(r, sk=None, *, d=None, **settings):
    d = d or make_tmp_dir("chat-guards-")
    svc = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    if r is not None:
        svc.update_settings(relays=[r.url], **settings)
    if sk is not None:
        svc.import_identity(sk.hex(), PASS)
    return svc, d


def health(svc, url):
    return next((h for h in svc.relay_health() if h["url"] == url), {})


def eose(svc, url, timeout=8.0):
    return wait_until(lambda: health(svc, url).get("eose"), timeout)


def by_text(svc, text, scope="all"):
    return next((r for r in svc.store.query_events(0, scope, "", 5000) if r["content"] == text), None)


def msg(sk, text, room_id=CH, created_at=None):
    return E.build_channel_message(sk, room_id, text, created_at=created_at or int(time.time()))


def frame(sub_id, ev):
    return json.dumps(["EVENT", sub_id, ev])


class Hook:
    """Runs `action` once, the first time the service reaches `stage` (optionally for one key)."""

    def __init__(self, stage, action, key=None):
        self.stage, self.action, self.key = stage, action, key
        self.fired = threading.Event()

    def __call__(self, stage, key):
        if stage != self.stage or (self.key is not None and key != self.key) or self.fired.is_set():
            return
        self.fired.set()
        self.action()


# ---------------------------------------------------------------------------------------------------------------
# 1. kind 10050 only where it was asked for
# ---------------------------------------------------------------------------------------------------------------
def test_dm_relays_scope():
    r = relay()
    svc, _ = make_service(r, SK_A, dms_open=False)
    try:
        svc.enable(PASS)
        check(eose(svc, r.url), "connected (global room open, DMs closed)")
        bob_list = E.build_dm_relays(SK_B, ["wss://inbox.example"])
        own_list = E.build_dm_relays(SK_A, ["wss://mine.example"])
        d0 = svc.dropped
        for sub in ("x", ROOM_SUB, DM_RELAYS_SUB, "dmr-000000000000"):
            r.push_raw(frame(sub, bob_list))
        r.push_raw(frame(DM_RELAYS_SUB, own_list))
        check(wait_until(lambda: svc.dropped >= d0 + 5), f"every misplaced kind 10050 is dropped ({svc.dropped - d0})")
        check(svc.store.get_meta(f"dm_relays:{PK_B}") is None and svc.store.get_meta(f"dm_relays:{PK_A}") is None,
              "no inbox list is stored from another subscription or while DMs are closed")
        svc.update_settings(dms_open=True)
        check(eose(svc, r.url), "DMs open")
        d1 = svc.dropped
        r.push_raw(frame(DM_RELAYS_SUB, bob_list))
        check(wait_until(lambda: svc.dropped > d1), "another author's list on the owner's inbox subscription: dropped")
        r.push_raw(frame(DM_RELAYS_SUB, own_list))
        check(wait_until(lambda: svc.store.get_meta(f"dm_relays:{PK_A}")),
              "the owner's own list on its subscription is stored (it was not remembered when dropped)")
        check(svc.store.get_meta(f"dm_relays:{PK_B}") is None, "bob's list still not stored")
        # an inbox lookup takes the looked-up author only
        r.add_event(E.build_dm_relays(SK_C, ["wss://carol.example"]))
        got = svc.discover_dm_relays(PK_C, timeout=3.0)
        check(got == ["wss://carol.example"], f"an inbox lookup stores the looked-up author's list (got {got})")
        svc._discovery["dmr-feedfeedfeed"] = {r.url}
        svc._discovery_authors["dmr-feedfeedfeed"] = PK_C
        d2 = svc.dropped
        r.push_raw(frame("dmr-feedfeedfeed", bob_list))
        check(wait_until(lambda: svc.dropped > d2) and svc.store.get_meta(f"dm_relays:{PK_B}") is None,
              "another author's list on a lookup subscription is dropped")
    finally:
        svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# 2. close / leave / DMs closed racing an event in flight
# ---------------------------------------------------------------------------------------------------------------
def test_close_races():
    r = relay()
    svc, _ = make_service(r, SK_A)
    try:
        named = svc.join_named_room("race-desk")["id"]
        rk = svc.room_key(named)
        sid = room_sub_id(named)
        svc.enable(PASS)
        check(eose(svc, r.url), "connected")

        # a) closed between "which room is this" and the write: nothing stored, not remembered
        svc._race_hook = Hook("room", lambda: svc.set_room_open(named, False), named)
        r.add_event(room.wrap_room_event(rk, SK_B, msg(SK_B, "in flight a", named)))
        check(wait_until(svc._race_hook.fired.is_set), "the hook fired")
        time.sleep(0.2)
        check(by_text(svc, "in flight a") is None, "a room closed before the write stores nothing")
        svc._race_hook = None
        svc.set_room_open(named, True)
        check(wait_until(lambda: by_text(svc, "in flight a")), "reopened: the same event is stored (not remembered)")

        # b) leave with history delete while an insert holds the write lock: no row is left behind
        done_leave = {}

        def leave_in_background():
            t = threading.Thread(target=lambda: done_leave.update(svc.leave_room(named, delete_history=True)))
            t.start()
            done_leave["thread"] = t

        svc._race_hook = Hook("room-locked", leave_in_background, named)
        r.add_event(room.wrap_room_event(rk, SK_B, msg(SK_B, "in flight b", named)))
        check(wait_until(svc._race_hook.fired.is_set), "the hook fired inside the write")
        check(wait_until(lambda: "thread" in done_leave), "leave started")
        done_leave["thread"].join(8)
        check(done_leave.get("left") is True, "leave finished")
        check(svc.store.query_events(0, "room", named, 100) == [], "no row of the left room survives")
        time.sleep(0.2)
        check(svc.store.get_cursor(r.url, sid) is None, "and no cursor")
        svc._race_hook = None

        # c) the EOSE cursor of a room closed meanwhile is not written
        svc.join_named_room("race-desk")
        check(wait_until(lambda: svc.store.query_events(0, "room", named, 100)), "rejoined: backfill stored")
        svc.leave_room(named, delete_history=True)
        check(svc.store.get_cursor(r.url, sid) is None, "cursor gone after leave_delete")
        svc._race_hook = Hook("cursor", lambda: svc.set_room_open(named, False), sid)
        svc.join_named_room("race-desk")
        check(wait_until(svc._race_hook.fired.is_set), "the EOSE cursor hook fired")
        time.sleep(0.2)
        check(svc.store.get_cursor(r.url, sid) is None, "no cursor is written for a room closed meanwhile")
        svc._race_hook = None

        # d) DMs closed while a gift wrap is in flight
        _rumor, to_a, _ = dm.wrap_dm_pair(SK_B, PK_A, "dm in flight")
        svc._race_hook = Hook("dm", lambda: svc.update_settings(dms_open=False))
        r.add_event(to_a)
        check(wait_until(svc._race_hook.fired.is_set), "the DM hook fired")
        time.sleep(0.2)
        check(by_text(svc, "dm in flight", "dm") is None, "DMs closed before the write: nothing stored")
        svc._race_hook = None
        svc.update_settings(dms_open=True)
        check(wait_until(lambda: by_text(svc, "dm in flight", "dm")), "reopened: the wrap is stored")

        # e) stopping the pool never clears the state of a pool a concurrent enable() started
        svc._race_hook = Hook("pool-stopped", lambda: (svc.enable(PASS), eose(svc, r.url)))
        svc.disable()
        check(svc._race_hook.fired.is_set() and svc.status()["enabled"] is True, "re-enabled during the stop")
        check(eose(svc, r.url, 3.0), "the new pool's subscription state survives the old pool's stop")
        svc._race_hook = None
    finally:
        svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# 3. a gift wrap received while locked is not remembered
# ---------------------------------------------------------------------------------------------------------------
def test_locked_wrap_not_remembered():
    r = relay()
    svc, _ = make_service(r)
    try:
        svc.enable(PASS)
        check(eose(svc, r.url), "connected without an identity")
        _rumor, to_a, _ = dm.wrap_dm_pair(SK_B, PK_A, "sent while locked")
        d0 = svc.dropped
        r.push_raw(frame(DM_SUB, to_a))
        check(wait_until(lambda: svc.dropped > d0), "a wrap that cannot be opened yet is dropped")
        svc.import_identity(SK_A.hex(), PASS)
        check(wait_until(lambda: svc._sub_state.get((r.url, DM_SUB), {}).get("eose")) and eose(svc, r.url), "unlocked, and private messages asked for")
        r.push_raw(frame(DM_SUB, to_a))
        check(wait_until(lambda: by_text(svc, "sent while locked", "dm")), "the same wrap delivered again is stored")
    finally:
        svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# 4. a relay that never sends EOSE
# ---------------------------------------------------------------------------------------------------------------
def test_missing_eose():
    r = relay(send_eose=False)
    total = 700
    now = int(time.time())
    for i in range(total):              # well-formed but unsigned: they reach the pre-decrypt cap, then fail
        ev = {"pubkey": PK_B, "created_at": now - 5, "kind": 42, "tags": [["e", CH, "", "root"]], "content": f"junk {i:036}", "sig": "00" * 64}
        r.add_event({"id": crypto.compute_event_id(*(ev[k] for k in ("pubkey", "created_at", "kind", "tags", "content"))), **ev})
    svc, _ = make_service(r, SK_A, dms_open=False)
    # the same live cap on a frozen clock: its window never rolls over mid-run, however slowly the 700 arrive
    svc._room_pre_decrypt = moderation.IncomingFloodLimiter(K.ROOM_PRE_DECRYPT_MAX, K.ROOM_PRE_DECRYPT_WINDOW_SEC, clock=lambda: 0.0)
    try:
        svc.enable(PASS)
        check(wait_until(lambda: svc.dropped >= total, 25.0), f"all {total} handled ({svc.dropped})")
        limit = K.REQ_LIMIT + K.BACKFILL_MARGIN
        capped = svc.pre_decrypt_dropped
        check(capped >= total - limit - K.ROOM_PRE_DECRYPT_MAX,
              f"past {limit} events without EOSE the live cap applies (capped {capped})")
        check(capped <= total - limit, f"not before ({capped} <= {total - limit})")
    finally:
        svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# 5. room secrets across identity changes, and unreadable secrets
# ---------------------------------------------------------------------------------------------------------------
def test_secrets_reseal():
    svc, d = make_service(None, SK_A)
    svc.store.seal_with_dpapi = False
    rid = svc.create_private_room("Reseal")["id"]
    secret = room.decode_invite(svc.invite_code(rid))[0]
    svc.import_identity(SK_B.hex(), PASS, replace=True)
    s = ChatStore(d)
    try:
        check(s.load_room_secrets(SK_B) == {rid: secret}, "replacing the identity re-seals the secrets under the new key")
        check(s.load_room_secrets(SK_A) is None, "the old key no longer opens them")
    finally:
        s.close()
    check(svc.room_key(rid) is not None and svc.invite_code(rid), "the room stays usable")
    svc.shutdown()
    locked = ChatService(d)                     # identity not unlocked yet: secrets cannot be re-sealed
    locked.store.seal_with_dpapi = False
    try:
        before = (d / ROOMS_SEALED).read_bytes()
        e = raises(lambda: locked.import_identity(SK_C.hex(), PASS, replace=True), ValueError)
        check(e is not None and "unlock" in str(e), f"replace refused while the secrets are sealed and locked ({e})")
        check((d / ROOMS_SEALED).read_bytes() == before, "the sealed file is untouched")
        locked.unlock_identity(PASS)
        check(locked.status()["identity"]["pubkey"] == PK_B, "the identity was not replaced")
    finally:
        locked.shutdown()


def test_secrets_unreadable():
    r = relay()
    svc, d = make_service(r, SK_A)
    svc.store.seal_with_dpapi = False
    rid = svc.create_private_room("Broken")["id"]
    svc.shutdown()
    sealed = d / ROOMS_SEALED
    sealed.write_bytes(b"not a sealed blob")
    broken, _ = make_service(None, d=d)
    broken.store.seal_with_dpapi = False
    keep = http_api._svc
    http_api._svc = broken
    try:
        broken.enable(PASS)
        check(broken.list_rooms()[1]["locked"] is True, "the room stays locked")
        for fn in (lambda: broken.create_private_room("New"),
                   lambda: broken.join_invite(room.encode_invite(hashlib.sha256(b"other").digest(), "Other"))):
            e = raises(fn, ValueError)
            check(e is not None and str(e) == "room secrets unreadable", f"refused while unreadable ({e})")
        check(sealed.read_bytes() == b"not a sealed blob", "the file is never overwritten")
        st, j, _ = http_api.handle("POST", "/api/chat/rooms", "", json.dumps({"action": "create_private"}).encode())
        check(st == 409 and j["code"] == "room_secrets_unreadable", f"HTTP 409 room_secrets_unreadable ({st} {j})")
        broken.leave_room(rid)
        check(sealed.read_bytes() == b"not a sealed blob", "leaving the room keeps the file")
        broken.import_identity(SK_B.hex(), PASS, replace=True)
        check(sealed.read_bytes() == b"not a sealed blob", "replacing the identity keeps the file")
    finally:
        http_api._svc = keep
        broken.shutdown()
    if IS_WIN:                                  # DPAPI: an unreadable blob is unreadable without any key
        d2 = make_tmp_dir("chat-guards-dpapi-")
        (d2 / ROOMS_DPAPI).write_bytes(b"garbage")
        s2 = ChatService(d2)
        try:
            e = raises(lambda: s2.join_invite(room.encode_invite(hashlib.sha256(b"x").digest())), ValueError)
            check(e is not None and str(e) == "room secrets unreadable", f"a corrupt DPAPI file is unreadable ({e})")
            check((d2 / ROOMS_DPAPI).read_bytes() == b"garbage", "and kept")
        finally:
            s2.shutdown()


def test_secrets_locked_leave():
    """Review follow-up: a private room cannot be left while its sealed secrets are not loaded, and unlocking loads
    sealed secrets even when no private room is listed (so the state never stays "locked" while unlocked)."""
    svc, d = make_service(None, SK_A)
    svc.store.seal_with_dpapi = False
    rid = svc.create_private_room("Kept")["id"]
    svc.shutdown()
    locked = ChatService(d)
    locked.store.seal_with_dpapi = False
    try:
        before = (d / ROOMS_SEALED).read_bytes()
        e = raises(lambda: locked.leave_room(rid), ValueError)
        check(e is not None and "unlock" in str(e), f"leaving a private room while locked is refused ({e})")
        check((d / ROOMS_SEALED).read_bytes() == before, "the sealed file is untouched")
        check(any(r["id"] == rid for r in locked.list_rooms()), "the room stays listed")
        locked.unlock_identity(PASS)
        check(locked.room_key(rid) is not None, "unlocking opens the room")
        locked.leave_room(rid)
        check(not any(r["id"] == rid for r in locked.list_rooms()), "left once unlocked")
    finally:
        locked.shutdown()
    again = ChatService(d)                      # sealed file present, no private room listed, identity locked
    again.store.seal_with_dpapi = False
    try:
        again.unlock_identity(PASS)
        made = again.create_private_room("After")
        check(again.room_key(made["id"]) is not None, "after unlock a private room can be created (secrets loaded)")
    finally:
        again.shutdown()


if __name__ == "__main__":
    try:
        test_dm_relays_scope()
        test_close_races()
        test_locked_wrap_not_remembered()
        test_missing_eose()
        test_secrets_reseal()
        test_secrets_unreadable()
        test_secrets_locked_leave()
    finally:
        for r in RELAYS:
            r.stop()
    wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()], 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_guards")
