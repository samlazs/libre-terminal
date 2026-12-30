"""Private room owner and rotation (terminal/chat/room.py and the room parts of service.py / http_api.py), offline,
against the in-process fake relay of scripts/tests/nostr_fake_relay.py.

Covers: the owner carried by invite codes (TLV 2; codes without it still open), the new invite sealed under the old
room secret (another secret cannot open it), the signed inner lt-room-meta event (an older client ignores it; a
member who joined from a code without an owner learns the owner from it, the earliest self-signed claim wins);
remove_member by the owner (new room, old room read-only and unsubscribed, a rotate DM to every remaining member seen
posting, none to the removed member, a note for silent members); a rotate DM from a non-owner ignored; the owner's
rotate DM moving a member automatically; sending in a read-only room refused; the HTTP actions members /
remove_member; the new room secret never in a plain file.
"""

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)

from chat import constants as K  # noqa: E402
from chat import crypto, dm, http_api  # noqa: E402
from chat import events as E  # noqa: E402
from chat import room as R  # noqa: E402
from chat.service import ChatService  # noqa: E402

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"rotate test alice").digest()
SK_B = hashlib.sha256(b"rotate test bob").digest()
SK_C = hashlib.sha256(b"rotate test carol").digest()
SK_D = hashlib.sha256(b"rotate test dave").digest()
PK_A, PK_B, PK_C, PK_D = (crypto.get_public_key(k).hex() for k in (SK_A, SK_B, SK_C, SK_D))
PASS = None if os.name == "nt" else "test passphrase"


def wait_until(fn, timeout=15.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def make_service(relays, sk, **settings):
    svc = ChatService(make_tmp_dir("chat-rotate-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], **settings)
    svc.import_identity(sk.hex(), PASS)
    return svc


def connected(svc, urls, timeout=15.0):
    def ok():
        h = {x["url"]: x for x in svc.relay_health()}
        return all(h.get(u, {}).get("connected") and h.get(u, {}).get("eose") for u in urls)
    return wait_until(ok, timeout)


def rows(svc, scope, peer=""):
    return svc.wait_for_events(0, scope=scope, peer=peer, limit=1000)["events"]


def by_text(svc, scope, text, peer=""):
    return next((x for x in rows(svc, scope, peer) if x["content"] == text), None)


def raises(fn, exc=ValueError):
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


def entry(svc, room_id):
    return next((x for x in svc.list_rooms() if x["id"] == room_id), None)


def wraps_to(relay, pubkey):
    return [e for e in relay.events if e.get("kind") == K.KIND_GIFT_WRAP and ["p", pubkey] in e.get("tags", [])]


def test_library():
    secret = R.new_room_secret()
    code = R.encode_invite(secret, "Desk", owner=PK_A)
    info = R.decode_invite_info(code)
    check(info == {"secret": secret, "name": "Desk", "owner": PK_A}, "an invite code carries the owner")
    check(R.decode_invite(code) == (secret, "Desk"), "the two-value reader of earlier versions still reads it")
    legacy = R.encode_invite(secret, "Desk")
    check(R.decode_invite_info(legacy)["owner"] is None, "a code without an owner says so")
    check(raises(lambda: R.encode_invite(secret, "Desk", owner="xyz")), "a bad owner key is refused")

    new = R.new_room_secret()
    new_code = R.encode_invite(new, "Desk", owner=PK_A)
    sealed = R.seal_rotation(secret, new_code)
    check(new_code not in sealed and new.hex() not in sealed, "the sealed invite shows nothing")
    check(len(sealed.encode()) <= K.MAX_TAG_ELEM_BYTES, "the sealed invite fits in one tag value")
    check(R.open_rotation(secret, sealed) == new_code, "the old room secret opens the new invite")
    check(raises(lambda: R.open_rotation(R.new_room_secret(), sealed)), "another secret cannot open it")

    rk = R.derive_private_room(secret, "Desk")
    meta = R.build_room_meta(SK_A, rk.room_id)
    check(meta["kind"] == K.KIND_ROOM_META and [K.ROOM_META_TAG, PK_A] in meta["tags"], "lt-room-meta names its signer")
    outer = R.wrap_room_event(rk, SK_A, meta)
    check(outer["kind"] == K.KIND_CHANNEL_MESSAGE and E.validate_event(outer)[0], "it travels in an ordinary room wrap")
    check(R.unwrap_room_event(rk, outer)["inner"]["id"] == meta["id"], "members open it")


def test_rotation():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    carol = make_service([r], SK_C)
    dave = make_service([r], SK_D)
    svcs = (alice, bob, carol, dave)
    try:
        for s in svcs:
            s.enable()
        check(all(connected(s, [r.url]) for s in svcs), "all connected")
        desk = alice.create_private_room("Desk")
        rid = desk["id"]
        check(desk["owner"] == PK_A and desk["is_owner"], "the creator owns the room")
        code = alice.invite_code(rid)
        check(R.decode_invite_info(code)["owner"] == PK_A, "the owner's invite code names the owner")
        secret = alice._room_secrets[rid]
        bob.join_invite(code)
        carol.join_invite(code)
        dave.join_invite(R.encode_invite(secret, "Desk"))       # a code of an earlier version: no owner inside
        check(entry(bob, rid)["owner"] == PK_A and not entry(bob, rid)["is_owner"], "bob takes the owner from the code")
        check(wait_until(lambda: entry(dave, rid)["owner"] == PK_A),
              "dave learns the owner from the signed lt-room-meta in the room")
        check(not rows(dave, "room", rid), "lt-room-meta is not a message row")

        # a forged, later claim does not displace the earliest one
        rk = dave.room_key(rid)
        fake = R.build_room_meta(SK_C, rid)
        r.add_event(R.wrap_room_event(rk, SK_C, fake))
        bob.send_room_message("bob here", room_id=rid)
        carol.send_room_message("carol here", room_id=rid)
        check(wait_until(lambda: by_text(alice, "room", "bob here", rid) and by_text(alice, "room", "carol here", rid)
                         and by_text(dave, "room", "carol here", rid)), "messages arrive")
        check(entry(dave, rid)["owner"] == PK_A, "a later lt-room-meta from a member changes nothing")

        m = alice.room_members(rid)
        check(m["is_owner"] and m["owner"] == PK_A and {x["pubkey"] for x in m["members"]} == {PK_B, PK_C},
              f"members seen posting (got {m})")
        check(raises(lambda: bob.remove_member(rid, PK_C)), "a member who is not the owner cannot remove anyone")
        check(raises(lambda: alice.remove_member(rid, PK_A)), "the owner cannot remove themselves")

        # a rotate DM from a non-owner is ignored
        evil = R.new_room_secret()
        evil_code = R.encode_invite(evil, "Desk", owner=PK_C)
        # Filing the DM precedes processing its rotation tag. Wait for the
        # latter before changing the trust fixture, and for the async self-copy
        # before counting wraps destined for the removed member.
        processed = threading.Event()
        on_rotate = bob._on_room_rotate

        def observed_rotate(*args):
            result = on_rotate(*args)
            processed.set()
            return result

        bob._on_room_rotate = observed_rotate
        prior = len(wraps_to(r, PK_C))
        carol.send_dm(PK_B, "we moved", extra_tags=[[K.ROOM_ROTATE_TAG, rid, R.seal_rotation(secret, evil_code)]])
        check(wait_until(lambda: by_text(bob, "dmreq", "we moved") or by_text(bob, "dm", "we moved")),
              "carol's DM arrives")
        check(processed.wait(15), "bob processed the non-owner rotation")
        bob._on_room_rotate = on_rotate
        check(wait_until(lambda: len(wraps_to(r, PK_C)) > prior), "relay has carol's self-copy")
        evil_id = R.derive_private_room(evil, "Desk").room_id
        check(entry(bob, evil_id) is None and not entry(bob, rid)["read_only"], "a rotation from a non-owner is ignored")
        # an owner learned only from an in-room claim (owner_at > 0) never moves anyone: the claim could be backdated
        with bob._state_lock:
            for x in bob._settings["rooms"]:
                if x["id"] == rid:
                    x.update(owner=PK_C, owner_at=5)
        check(bob._on_room_rotate(PK_C, rid, R.seal_rotation(secret, evil_code)) is False and entry(bob, evil_id) is None,
              "a rotation from an owner known only by an in-room claim is not followed")
        with bob._state_lock:
            for x in bob._settings["rooms"]:
                if x["id"] == rid:
                    x.update(owner=PK_C)
                    x.pop("owner_at", None)
        check(bob._on_room_rotate(PK_C, rid, R.seal_rotation(secret, evil_code)) is False, "an owner with no owner_at is not trusted (fail closed)")
        with bob._state_lock:
            for x in bob._settings["rooms"]:
                if x["id"] == rid:
                    x.update(owner=PK_A, owner_at=0)
        # a move into a room that itself already moved (A -> B -> A) is refused; so is a chain past ROTATE_MAX_PER_OWNER
        loop = R.new_room_secret()
        loop_id = R.derive_private_room(loop, "Desk").room_id
        base_entry = dict(entry(bob, rid))
        fake = {"id": loop_id, "kind": "private", "name": "Desk", "open": True, "notify_closed": base_entry.get("notify_closed"),
                "owner": PK_A, "owner_at": 0, "moved_to": rid}
        with bob._state_lock:
            bob._settings["rooms"].append(dict(fake))
        check(bob._on_room_rotate(PK_A, rid, R.seal_rotation(secret, R.encode_invite(loop, "Desk", owner=PK_A))) is False,
              "a rotation into a room already moved is refused (no A <-> B loop)")
        with bob._state_lock:
            bob._settings["rooms"] = [x for x in bob._settings["rooms"] if x["id"] != loop_id]
            for i in range(K.ROTATE_MAX_PER_OWNER):
                bob._settings["rooms"].append(dict(fake, id=f"{i:064x}", moved_to=rid))
        fresh = R.new_room_secret()
        check(bob._on_room_rotate(PK_A, rid, R.seal_rotation(secret, R.encode_invite(fresh, "Desk", owner=PK_A))) is False
              and entry(bob, R.derive_private_room(fresh, "Desk").room_id) is None,
              f"after {K.ROTATE_MAX_PER_OWNER} moves by one owner, further moves are refused")
        with bob._state_lock:
            bob._settings["rooms"] = [x for x in bob._settings["rooms"] if not (x.get("moved_to") == rid and x["id"] != rid)]

        carol_wraps = len(wraps_to(r, PK_C))
        res = alice.remove_member(rid, PK_C)
        new_id = res["room"]["id"]
        check(res["old_room"] == rid and new_id != rid and res["room"]["owner"] == PK_A, "a new room, same owner")
        check(res["notified"] == [PK_B] and not res["failed"], f"only bob is told (got {res})")
        check("fresh invite" in res["note"], "the answer says silent members need a fresh invite")
        old = entry(alice, rid)
        check(old["read_only"] and old["moved_to"] == new_id, "the owner's old room is read-only")
        check(raises(lambda: alice.send_room_message("still here?", room_id=rid)), "no posting in the old room")

        check(wait_until(lambda: (entry(bob, new_id) or {}).get("locked") is False), "bob moves to the new room")
        check(wait_until(lambda: entry(bob, rid)["moved_to"] == new_id), "and then the old one is marked")
        b_old, b_new = entry(bob, rid), entry(bob, new_id)
        check(b_old["read_only"] and b_old["moved_to"] == new_id, "bob's old room is read-only")
        check(b_new["owner"] == PK_A and b_new["open"], "bob's new room is open with the same owner")
        check(raises(lambda: bob.send_room_message("old?", room_id=rid)), "bob cannot post in the old room")
        check(by_text(bob, "room", "bob here", rid), "the old room's history stays readable")
        bob.send_room_message("moved fine", room_id=new_id)
        check(wait_until(lambda: by_text(alice, "room", "moved fine", new_id)), "bob and alice talk in the new room")
        # the relay serves every client: dave (not moved) and carol (removed) still read the old room there
        old_sub = "room-" + rid[:16]
        check(all(old_sub not in [sid for sid, _f in s._build_subscriptions(r.url)] for s in (alice, bob)),
              "a read-only room is no longer subscribed by the moved members")
        check(old_sub in [sid for sid, _f in dave._build_subscriptions(r.url)], "a member who was not moved still is")
        check(wait_until(lambda: r.closes.count(old_sub) >= 2), "the moved members CLOSE the old room's REQ")

        # opened with her key: a slow run may hold a copy that her own device sent to itself
        senders = {dm.unwrap_dm(SK_C, w, kinds=(K.KIND_DM, K.KIND_SYNC))["seal_pubkey"] for w in wraps_to(r, PK_C)[carol_wraps:]}
        check(senders <= {PK_C}, "the removed member receives no rotate DM")
        check(entry(carol, new_id) is None, "carol is not in the new room")
        check(entry(dave, new_id) is None and not entry(dave, rid)["read_only"],
              "a member never seen posting is not moved (needs a fresh invite)")

        # the new secret never lands in a plain file
        new_secret = alice._room_secrets[new_id]
        forms = [new_secret.hex().encode(), R.encode_invite(new_secret, "Desk", owner=PK_A).encode(),
                 R.encode_invite(new_secret, "Desk").encode(), R.encode_invite(new_secret, "").encode()]
        for s in svcs:
            for root, _dirs, files in os.walk(s.store.dir):
                for f in files:
                    try:
                        data = Path(root, f).read_bytes()
                    except OSError:
                        continue
                    check(not any(x in data for x in forms), f"no plain new room secret in {f}")

        # leaving the old read-only room keeps the new one
        bob.leave_room(rid)
        check(entry(bob, new_id) is not None and bob.room_key(new_id) is not None, "leaving the old room is harmless")
    finally:
        for s in svcs:
            s.shutdown()
        r.stop()


def api(method, path, body=None):
    raw = None if body is None else json.dumps(body).encode("utf-8")
    st, j, _hs = http_api.handle(method, path, "", raw)
    check(SK_A.hex() not in json.dumps(j), "no secret key in an answer")
    return st, j


def test_http():
    r = FakeRelay().start()
    bob = make_service([r], SK_B)
    try:
        svc = http_api.service()
        svc.update_settings(relays=[r.url])
        st, _j = api("POST", "/api/chat/enable", {"enabled": True})
        check(st == 200, "chat enabled over HTTP")
        svc.import_identity(SK_A.hex(), PASS)
        bob.enable()
        check(connected(svc, [r.url]) and connected(bob, [r.url]), "connected")
        st, j = api("POST", "/api/chat/rooms", {"action": "create_private", "name": "Ops"})
        check(st == 200 and j["room"]["is_owner"], "create_private answers the owner flag")
        rid = j["room"]["id"]
        st, j = api("POST", "/api/chat/rooms", {"action": "invite_code", "room_id": rid})
        bob.join_invite(j["code"])
        bob.send_room_message("hi ops", room_id=rid)
        check(wait_until(lambda: by_text(svc, "room", "hi ops", rid)), "bob posts")
        st, j = api("POST", "/api/chat/rooms", {"action": "members", "room_id": rid})
        check(st == 200 and [x["pubkey"] for x in j["members"]] == [PK_B] and j["is_owner"],
              f"members over HTTP (got {st} {j})")
        st, j = api("POST", "/api/chat/rooms", {"action": "remove_member", "room_id": rid,
                                                 "pubkey": "nothex"})
        check(st == 400, "a bad member key is refused")
        st, j = api("POST", "/api/chat/rooms", {"action": "remove_member", "room_id": rid,
                                                 "pubkey": PK_B})
        check(st == 200 and j["notified"] == [] and j["room"]["is_owner"], f"remove_member over HTTP (got {st} {j})")
        check("code" not in j and all("secret" not in x for x in j["rooms"]), "no secret in the answer")
        old = next(x for x in j["rooms"] if x["id"] == rid)
        check(old["read_only"] and old["moved_to"] == j["room"]["id"], "the room list shows the old room read-only")
        st, j = api("POST", "/api/chat/send", {"scope": "room", "room_id": rid, "content": "x"})
        check(st == 400, "posting in a read-only room over HTTP is refused")
        st, s = api("POST", "/api/chat/settings", {"sync_devices": False})
        check(st == 200 and s["identity"]["sync_devices"] is False, f"sync_devices over /settings (got {st} {s})")
    finally:
        bob.shutdown()
        http_api.shutdown()
        r.stop()


if __name__ == "__main__":
    test_library()
    test_rotation()
    test_http()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10)
    extra = [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(leaked is not False and not extra, f"no leaked threads {[t.name for t in extra]}")
    done("test_chat_rotate")
