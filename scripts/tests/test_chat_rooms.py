"""Libre Chat rooms and chat list (D1 to D7 of the rooms design), offline, against the in-process fake relay of
scripts/tests/nostr_fake_relay.py (ws://127.0.0.1 only; no outside network).

Covers: D1 the chat is off for every new service object and `enabled` is never saved (a stale `enabled: true` is
ignored, no relay connection before enable()); D2 open / closed chats: a fresh enable subscribes to exactly the global
room and DMs, closing a room CLOSEs its REQ and nothing of it is stored afterwards (even an injected valid wrap),
DM-only (no kind-42 REQ) and room-only (no #p REQ, no kind-10050 publish) use, nothing open -> no subscription and no
connection, reopening resumes from the stored cursor, the global room cannot be left; D2b notify_closed none / all /
mentions for rooms and DMs; D3 named rooms (slug normalisation, round trip between two identities, per-room feed and
unread), private rooms (invite code format, round trip between two identities, a third identity without the code
reads nothing, secrets sealed at rest with DPAPI or under the identity key, locked until unlock, registered with the
redactor, never in status / feed / errors), leave and leave with history delete, and the POST /api/chat/rooms route;
D4 Libre-Terminal-only DMs (a standard NIP-17 wrap is counted, not stored; a Libre Terminal DM round-trips); D5 the
display name rides inside signed messages and rumors and is learned from them (no kind 0); D6 no kind 0 / 43 / 44 /
10000 is ever published; D7 the public footprint per chat; migration of an old settings file; no leaked threads.
"""

import hashlib
import json
import os
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)
import redact  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import crypto, dm, room  # noqa: E402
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
    sk = hashlib.sha256(f"rooms test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")
SK_C, PK_C = key("carol")
CH = K.GLOBAL_CHANNEL_ID
GLOBAL = room.derive_room()
NOW = int(time.time())
IS_WIN = os.name == "nt"
PASS = None if IS_WIN else "test passphrase"
SEEN: list = []                      # every value a service handed to on_secret


def on_secret(value):
    SEEN.append(value)
    redact.register_secret(value)
RELAYS: list = []                    # every fake relay, checked for forbidden kinds at the end
FORBIDDEN_KINDS = (0, 43, 44, 10000)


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
    except Exception:
        return None
    return None


def relay(**kw):
    r = FakeRelay(**kw).start()
    RELAYS.append(r)
    return r


def make_service(r, sk=None, **settings):
    d = make_tmp_dir("chat-rooms-")
    svc = ChatService(d, backoff_base=0.05, backoff_max=0.2, on_secret=on_secret)
    svc.update_settings(relays=[r.url], **settings)
    if sk is not None:
        svc.import_identity(sk.hex(), PASS)
    return svc, d


def health(svc, url):
    return next((h for h in svc.relay_health() if h["url"] == url), {})


def eose(svc, url, timeout=8.0):
    return wait_until(lambda: health(svc, url).get("eose"), timeout)


def inner_msg(sk, text, room_id=CH, created_at=None, **kw):
    return E.build_channel_message(sk, room_id, text, created_at=created_at if created_at is not None else NOW, **kw)


def wrap(rk, sk, inner):
    return room.wrap_room_event(rk, sk, inner)


def rows(svc, scope="room", peer=""):
    return svc.store.query_events(0, scope, peer, 5000)


def by_text(svc, text, scope="all"):
    return next((r for r in rows(svc, scope) if r["content"] == text), None)


def last_req(r, sub_id):
    return next((f for s, f in reversed(r.reqs) if s == sub_id), None)


def entry(svc, room_id):
    return next((x for x in svc.list_rooms() if x["id"] == room_id), None)


def api(method, path, body=None, query=""):
    st, j, hs = http_api.handle(method, path, query, json.dumps(body).encode() if body is not None else None)
    return st, j, hs


# ---------------------------------------------------------------------------------------------------------------
# D1. off at every start; enabled never saved
# ---------------------------------------------------------------------------------------------------------------
def test_off_at_launch():
    r = relay()
    svc, d = make_service(r, SK_A)
    try:
        check(svc.status()["enabled"] is False and r.connection_count() == 0, "a new service is off, no connection")
        svc.enable(PASS)
        check(svc.status()["enabled"] is True and wait_until(lambda: r.connection_count() >= 1), "enable connects")
        raw = json.loads((d / "settings.json").read_text(encoding="utf-8"))
        check("enabled" not in raw, f"enable writes no enabled flag (got {sorted(raw)})")
    finally:
        svc.shutdown()
    again = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    try:
        n = r.connection_count()
        time.sleep(0.3)
        check(again.status()["enabled"] is False and r.connection_count() == n,
              "restart of the service object -> enabled false, no reconnection")
        check(again.status()["identity"]["exists"] is True, "the identity persists")
    finally:
        again.shutdown()
    stale = make_tmp_dir("chat-rooms-stale-")
    (stale / "settings.json").write_text(json.dumps({"enabled": True, "relays": [r.url]}), encoding="utf-8")
    svc3 = ChatService(stale)
    try:
        time.sleep(0.2)
        check(svc3.status()["enabled"] is False and r.connection_count() == n, "a stale enabled: true is ignored")
        check("enabled" not in json.loads((stale / "settings.json").read_text(encoding="utf-8")),
              "and dropped from the file")
    finally:
        svc3.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# D2. open / closed chats
# ---------------------------------------------------------------------------------------------------------------
def test_open_close():
    r = relay()
    early = inner_msg(SK_B, "before enable", created_at=NOW - 50)
    r.add_event(wrap(GLOBAL, SK_B, early))
    svc, d = make_service(r, SK_A)
    try:
        svc.enable(PASS)
        check(eose(svc, r.url), "connected, EOSE")
        check(r.live_subs() == {ROOM_SUB, DM_SUB, DM_RELAYS_SUB},
              f"fresh enable: exactly the global room and DM subscriptions (got {r.live_subs()})")
        check(last_req(r, ROOM_SUB) == [{"kinds": [42], "#e": [CH], "limit": 500}], "global room filter")
        check(last_req(r, DM_SUB) == [{"kinds": [1059], "#p": [PK_A], "limit": 500}], "DM filter")
        check(wait_until(lambda: by_text(svc, "before enable")), "backfill stored")
        check(wait_until(lambda: svc.store.get_cursor(r.url, ROOM_SUB) == NOW - 50), "cursor saved at EOSE")
        g = entry(svc, CH)
        check(g["open"] is True and g["removable"] is False and g["unread"] == 1, f"global entry ({g})")

        # leave global -> refused
        check(raises(lambda: svc.leave_room(CH), ValueError) is not None, "the global room cannot be left")
        check(raises(lambda: svc.leave_room(CH, delete_history=True), ValueError) is not None, "nor deleted")

        # close global: its REQ is CLOSEd; nothing of it is stored afterwards
        n_close = r.closes.count(ROOM_SUB)
        svc.set_room_open(CH, False)
        check(wait_until(lambda: r.closes.count(ROOM_SUB) > n_close and r.live_subs() == {DM_SUB, DM_RELAYS_SUB}),
              f"closing the global room CLOSEs its REQ (live {r.live_subs()})")
        check(entry(svc, CH)["unread"] == 0 and svc.unread_counts()["room"] == 0, "a closed room counts no unread")
        later = inner_msg(SK_B, "after close", created_at=NOW - 10)
        later_wrap = wrap(GLOBAL, SK_B, later)
        r.add_event(later_wrap)
        dropped0 = svc.dropped
        r.push_raw(json.dumps(["EVENT", ROOM_SUB, wrap(GLOBAL, SK_B, inner_msg(SK_B, "forced in", created_at=NOW - 9))]))
        check(wait_until(lambda: svc.dropped > dropped0), "a valid wrap pushed on the closed subscription is dropped")
        time.sleep(0.3)
        check(by_text(svc, "after close") is None and by_text(svc, "forced in") is None,
              "nothing for the closed room is stored")
        check(raises(lambda: svc.send_room_message("x"), ValueError) is not None, "no posting in a closed room")

        # DM-only: no kind-42 REQ at all
        check(not [f for s, fs in r.reqs[-2:] for f in fs if 42 in f.get("kinds", [])], "DM-only: no room REQ")
        check(all(42 not in f.get("kinds", []) for s in r.live_subs() for f in (last_req(r, s) or [])),
              "DM-only: no live kind-42 subscription")

        # close DMs too: no subscription, no connection
        svc.update_settings(dms_open=False)
        check(wait_until(lambda: r.client_count() == 0 and r.live_subs() == set()),
              "everything closed -> zero subscriptions and no connection")
        check(svc.relay_health() == [], "nothing to connect to")
        check(raises(lambda: svc.send_dm(PK_B, "x"), ValueError) is not None, "no DM while DMs are closed")
        check(raises(lambda: svc.publish_dm_relays([r.url]), ValueError) is not None, "no kind 10050 while closed")

        # reopen the global room only: room-only, resumes from the stored cursor
        n_req = len(r.reqs)
        svc.set_room_open(CH, True)
        check(wait_until(lambda: r.live_subs() == {ROOM_SUB}), f"room-only: just the room REQ (got {r.live_subs()})")
        req = last_req(r, ROOM_SUB)
        check(req == [{"kinds": [42], "#e": [CH], "limit": 500, "since": NOW - 50 - K.RESUME_OVERLAP_SEC}],
              f"reopen resumes at cursor - overlap (got {req})")
        check(not [f for s, fs in r.reqs[n_req:] for f in fs if "#p" in f], "room-only: no #p gift-wrap REQ")
        check(wait_until(lambda: by_text(svc, "after close")), "the message sent while closed arrives on reopen")
        time.sleep(0.2)
        check(not [e for e in r.received_events if e.get("kind") == K.KIND_DM_RELAYS], "room-only: no kind 10050")
        saved = json.loads((d / "settings.json").read_text(encoding="utf-8"))
        check(saved["dms_open"] is False and saved["rooms"][0]["open"] is True, "open / closed state is saved")
    finally:
        svc.shutdown()
    again = ChatService(d)
    try:
        check(again.status()["dms_open"] is False and again.list_rooms()[0]["open"] is True,
              "closed state persists across sessions")
    finally:
        again.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# D2b. notifications while closed
# ---------------------------------------------------------------------------------------------------------------
def test_notify_closed():
    r = relay()
    alice, _ = make_service(r, SK_A)
    try:
        alice.enable(PASS)
        check(eose(alice, r.url), "connected")
        alice.set_room_open(CH, False)
        check(wait_until(lambda: ROOM_SUB not in r.live_subs()), "closed + none: no room REQ")
        check(raises(lambda: alice.set_room_notify(CH, "loud"), ValueError) is not None, "an invalid value refused")

        n_req = sum(1 for s, _ in r.reqs if s == ROOM_SUB)
        g = alice.set_room_notify(CH, "all")
        check(g["open"] is False and g["notify_closed"] == "all", "closed + all")
        check(wait_until(lambda: ROOM_SUB in r.live_subs() and sum(1 for s, _ in r.reqs if s == ROOM_SUB) > n_req),
              "closed + all keeps a room REQ")
        m1 = inner_msg(SK_B, "plain while closed", created_at=int(time.time()) - 5)
        r.add_event(wrap(GLOBAL, SK_B, m1))
        check(wait_until(lambda: by_text(alice, "plain while closed")), "the message is stored")
        check(wait_until(lambda: entry(alice, CH)["unread"] == 1) and alice.unread_counts()["room"] == 1,
              "and the unread count rises")
        check(raises(lambda: alice.send_room_message("x"), ValueError) is not None, "still closed for posting")

        alice.set_room_notify(CH, "mentions")
        check(entry(alice, CH)["unread"] == 0 and alice.unread_counts()["room"] == 0,
              "closed + mentions: a plain message does not count")
        m2 = inner_msg(SK_B, "plain again", created_at=int(time.time()) - 4)
        r.add_event(wrap(GLOBAL, SK_B, m2))
        check(wait_until(lambda: by_text(alice, "plain again")), "a non-mention is still stored")
        check(entry(alice, CH)["unread"] == 0 and alice.unread_mentions() == 0, "and leaves the counts unchanged")
        m3 = inner_msg(SK_B, "hey alice", created_at=int(time.time()) - 3, extra_tags=[["p", PK_A, ""]])
        r.add_event(wrap(GLOBAL, SK_B, m3))
        check(wait_until(lambda: by_text(alice, "hey alice")), "the mention is stored")
        check(wait_until(lambda: alice.unread_mentions() == 1) and entry(alice, CH)["unread"] == 1
              and entry(alice, CH)["mentions"] == 1 and alice.unread_counts()["room"] == 1,
              "a mention raises unread and unread_mentions")

        n_close = r.closes.count(ROOM_SUB)
        alice.set_room_notify(CH, "none")
        check(wait_until(lambda: r.closes.count(ROOM_SUB) > n_close and ROOM_SUB not in r.live_subs()),
              "back to none while closed CLOSEs the REQ")
        check(alice.unread_counts()["room"] == 0 and alice.unread_mentions() == 0, "and the counts go to zero")

        # DMs closed: none -> no DM REQ; all -> kept, counted
        alice.update_settings(dms_open=False)
        check(wait_until(lambda: DM_SUB not in r.live_subs()), "DMs closed + none: no DM REQ")
        check(raises(lambda: alice.update_settings(dms_notify_closed="loud"), ValueError) is not None, "bad value refused")
        alice.update_settings(dms_notify_closed="all")
        check(wait_until(lambda: DM_SUB in r.live_subs()), "DMs closed + all: the DM REQ is kept")
        _rumor, to_a, _ = dm.wrap_dm_pair(SK_B, PK_A, "dm while closed")
        r.add_event(to_a)
        check(wait_until(lambda: by_text(alice, "dm while closed", "dm")), "the DM is stored")
        check(alice.unread_counts()["dm"] == 1, "and counted")
        check(raises(lambda: alice.send_dm(PK_B, "x"), ValueError) is not None, "sending still needs DMs open")
        check(raises(lambda: alice.publish_dm_relays([r.url]), ValueError) is not None, "no kind 10050 while closed")
        alice.update_settings(dms_notify_closed="mentions")
        check(alice.unread_counts()["dm"] == 1, "for DMs mentions counts like all")
        alice.update_settings(dms_notify_closed="none")
        check(wait_until(lambda: DM_SUB not in r.live_subs()) and alice.unread_counts()["dm"] == 0,
              "DMs back to none: unsubscribed, no unread")
        st = alice.status()
        check(st["dms_open"] is False and st["dms_notify_closed"] == "none", "status carries the DM state")
    finally:
        alice.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# D3. named rooms
# ---------------------------------------------------------------------------------------------------------------
def test_named_rooms():
    r = relay()
    alice, _ = make_service(r, SK_A)
    bob, _ = make_service(r, SK_B)
    try:
        check(raises(lambda: alice.join_named_room("bad name!"), ValueError) is not None, "a bad name is refused")
        check(raises(lambda: alice.join_named_room(""), ValueError) is not None, "an empty name is refused")
        ra = alice.join_named_room("  Macro Desk ")
        rb = bob.join_named_room("macro-desk")
        macro = room.derive_room(K.ROOM_SEED, "macro-desk")
        check(ra["id"] == rb["id"] == macro.room_id and ra["kind"] == "named" and ra["name"] == "macro-desk"
              and ra["removable"] is True, f"the name is normalised to one slug ({ra})")
        check(alice.join_named_room("GLOBAL")["id"] == CH and len(alice.list_rooms()) == 2,
              "the name global is the global room (not a second entry)")
        for s in (alice, bob):
            s.enable(PASS)
        check(eose(alice, r.url) and eose(bob, r.url), "connected")
        sid = room_sub_id(macro.room_id)
        check(last_req(r, sid) == [{"kinds": [42], "#e": [macro.room_id], "limit": 500}], "the named room REQ")
        sent = alice.send_room_message("macro only", room_id=macro.room_id)
        check(sent["outer"]["tags"] == [["e", macro.room_id, "", "root"]], "the wrap names only the room id")
        check(wait_until(lambda: by_text(bob, "macro only")), "bob reads alice in the named room")
        got = by_text(bob, "macro only")
        check(got["peer"] == macro.room_id, "stored under the room id")
        check(bob.wait_for_events(0, scope="room", peer=CH)["events"] == [], "the global feed has nothing of it")
        check(entry(bob, macro.room_id)["unread"] == 1 and entry(bob, CH)["unread"] == 0, "per-room unread")
        bob.mark_read("room", macro.room_id)
        check(entry(bob, macro.room_id)["unread"] == 0, "a per-room read mark")
        bob.send_room_message("reply in macro", room_id=macro.room_id)
        check(wait_until(lambda: by_text(alice, "reply in macro")), "and back")
        check(bob.search_events("macro", scope="room", peer=macro.room_id)["events"], "per-room search")
        check([x["content"] for x in bob.export_history(scope="room", peer=macro.room_id)] == ["macro only",
                                                                                                "reply in macro"],
              "per-room export")
        # leave keeps history; leave with delete removes it
        left = bob.leave_room(macro.room_id)
        check(left["left"] is True and entry(bob, macro.room_id) is None, "leave removes the room from the list")
        check(wait_until(lambda: sid not in r.live_subs() or len([1 for x in r.live_subs() if x == sid]) <= 1),
              "its subscription stops")
        check(rows(bob, "room", macro.room_id), "leave keeps its history")
        bob.join_named_room("macro-desk")
        res = bob.leave_room(macro.room_id, delete_history=True)
        check(res["deleted"] >= 2 and rows(bob, "room", macro.room_id) == [], "leave_delete removes its history")
        check(bob.store.get_cursor(r.url, sid) is None, "and its cursors")
        check(raises(lambda: bob.leave_room(macro.room_id), ValueError) is not None, "leaving twice -> unknown room")
    finally:
        alice.shutdown()
        bob.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# D3. private rooms
# ---------------------------------------------------------------------------------------------------------------
def test_invite_codes():
    secret = hashlib.sha256(b"private room secret").digest()
    code = room.encode_invite(secret, "Trading desk")
    check(code.startswith("ltroom1") and code == code.lower(), "invite code: bech32 ltroom1...")
    check(room.decode_invite(code) == (secret, "Trading desk"), "decodes to (secret, name)")
    check(room.decode_invite(code.upper()) == (secret, "Trading desk"), "upper case accepted")
    check(room.decode_invite(room.encode_invite(secret)) == (secret, ""), "a name is optional")
    long = room.encode_invite(secret, "é" * 40)
    check(len(room.decode_invite(long)[1].encode("utf-8")) <= 32, "the name is cut to 32 bytes")
    raw = crypto._bech32_decode_bytes(code)[1]
    check(raw[:2] == bytes([0, 32]) and raw[2:34] == secret and raw[34] == 1, "TLV 0 = secret, 1 = name")
    bad = [code[:-1] + ("q" if code[-1] != "q" else "p"), code.replace("ltroom1", "nsec1", 1), "ltroom1", "", None, 5,
           crypto._bech32_encode("ltroom", crypto._tlv(0, b"x" * 31)),
           crypto._bech32_encode("ltroom", crypto._tlv(1, b"name only")),
           crypto._bech32_encode("lroom", crypto._tlv(0, secret)),
           crypto.nip19_encode("nsec", secret)]
    for b in bad:
        e = raises(lambda b=b: room.decode_invite(b), ValueError)
        check(e is not None and str(e) == "not a valid room invite code" and secret.hex() not in str(e),
              f"a bad code is refused without echo ({str(b)[:12]!r})")
    rk = room.derive_private_room(secret, "Desk")
    want = crypto.derive_secp256k1_key(bytes.fromhex(K.ROOM_SEED) + secret, b"libre-terminal/private-room/v1")
    check(rk.sk == want and rk.kind == "private" and rk.room_id == crypto.get_public_key(want).hex(),
          "private room key = HKDF(ROOM_SEED || secret, libre-terminal/private-room/v1)")
    check(secret.hex() not in repr(rk) and rk.sk.hex() not in repr(rk) and rk.sk.hex() not in str(rk),
          "a room key never prints its key")
    check(room.derive_private_room(secret, "other name").room_id == rk.room_id, "the name is not part of the key")
    check(raises(lambda: room.derive_private_room(b"x" * 31), ValueError) is not None, "a short secret refused")
    check(room.normalize_slug(" Macro  Desk ") == "macro-desk" and room.clean_room_name("a‮b\x00c") == "abc",
          "slug and name cleaning")
    out = redact.redact(f"code {code} end")
    check(code not in out and redact.MASK in out, "the redactor masks an invite code by pattern")


def test_private_rooms():
    r = relay()
    alice, da = make_service(r, SK_A)
    bob, _ = make_service(r, SK_B)
    carol, _ = make_service(r, SK_C)
    try:
        for s in (alice, bob, carol):
            s.enable(PASS)
            check(eose(s, r.url), "connected")
        n_seen = len(SEEN)
        made = alice.create_private_room("Desk ‮one")
        rid = made["id"]
        check(made["kind"] == "private" and made["name"] == "Desk one" and made["open"] is True
              and made["locked"] is False, f"a private room is created ({made})")
        code = alice.invite_code(rid)
        secret, name = room.decode_invite(code)
        check(name == "Desk one" and room.derive_private_room(secret).room_id == rid, "the invite code opens the room")
        check(secret.hex() in SEEN[n_seen:] and code in SEEN[n_seen:], "the secret and its code are registered")
        check(redact.redact(secret.hex()) != secret.hex(), "the raw secret is masked once registered")
        # at rest: sealed, never in settings.json
        settings_text = (da / "settings.json").read_text(encoding="utf-8")
        check(rid in settings_text and secret.hex() not in settings_text and code not in settings_text,
              "settings.json lists the room id, never the secret")
        sealed = da / (ROOMS_DPAPI if IS_WIN else ROOMS_SEALED)
        blob = sealed.read_bytes()
        check(sealed.exists() and secret.hex().encode() not in blob and secret not in blob and b"ltroom" not in blob,
              f"the secret is sealed at rest in {sealed.name}")
        # never in status, feed or errors
        for what, obj in (("status", alice.status()), ("rooms", alice.list_rooms()),
                          ("feed", alice.wait_for_events(0))):
            text = json.dumps(obj)
            check(secret.hex() not in text and code not in text and code.upper() not in text, f"no secret in the {what}")
        check(raises(lambda: alice.invite_code(CH), ValueError) is not None, "the global room has no invite code")

        joined = bob.join_invite(code)
        check(joined["id"] == rid and joined["name"] == "Desk one", "bob joins with the code")
        check(bob.join_invite(code.upper())["id"] == rid and len(bob.list_rooms()) == 2, "joining twice is harmless")
        check(eose(bob, r.url), "bob subscribed")
        check(wait_until(lambda: last_req(r, room_sub_id(rid))) == [{"kinds": [42], "#e": [rid], "limit": 500}],
              f"the private room REQ (got {last_req(r, room_sub_id(rid))})")
        a1 = alice.send_room_message("desk secret plan", room_id=rid)
        check(wait_until(lambda: by_text(bob, "desk secret plan")), "bob reads alice in the private room")
        bob.send_room_message("desk reply", room_id=rid)
        check(wait_until(lambda: by_text(alice, "desk reply")), "alice reads bob")
        check(a1["outer"]["tags"] == [["e", rid, "", "root"]] and "Desk" not in json.dumps(a1["outer"]),
              "the wrap carries the room id only")

        # carol, without the code: no subscription, no rows; no key she can derive opens the wraps
        time.sleep(0.3)
        check(by_text(carol, "desk secret plan") is None and by_text(carol, "desk reply") is None,
              "carol stores nothing of the private room")
        check(entry(carol, rid) is None, "carol does not list it")
        wraps = [e for e in r.events if e.get("kind") == 42 and ["e", rid, "", "root"] in e.get("tags", [])]
        check(len(wraps) == 3, "three wraps on the relay (two messages and the owner's lt-room-meta)")
        guesses = [room.derive_room(K.ROOM_SEED, "desk-one"), room.derive_room(K.ROOM_SEED, "global"),
                   room.derive_private_room(hashlib.sha256(b"guess").digest())]
        for g in guesses:
            for w in wraps:
                e = raises(lambda g=g, w=w: room.unwrap_room_event(g, w), ValueError)
                check(isinstance(e, (room.RoomDecryptError, room.RoomInvalidError)), "a guessed key opens nothing")
        forged = guesses[2]._replace(room_id=rid)
        check(all(isinstance(raises(lambda w=w: room.unwrap_room_event(forged, w), ValueError), room.RoomDecryptError)
                  for w in wraps), "knowing the public room id is not enough")
        opened = [room.unwrap_room_event(room.derive_private_room(secret), w)["inner"] for w in wraps]
        check([(i["kind"], i["content"]) for i in opened] == [(K.KIND_ROOM_META, ""), (42, "desk secret plan"),
                                                            (42, "desk reply")], "the code holder's key opens them")
        check(room.meta_owner(opened[0]) == alice.status()["identity"]["pubkey"], "the meta names its creator")

        # locked secrets: a NIP-44 sealed copy under the identity key opens only once unlocked
        d2 = make_tmp_dir("chat-rooms-nip44-")
        s2 = ChatService(d2)
        s2.store.seal_with_dpapi = False
        e = raises(lambda: s2.join_invite(code), ValueError)
        check(e is not None and "unlock" in str(e) and code not in str(e), "without an unlocked identity: refused")
        s2.import_identity(SK_C.hex(), PASS)
        s2.join_invite(code)
        blob2 = (d2 / ROOMS_SEALED).read_text(encoding="ascii")
        check(not (d2 / ROOMS_DPAPI).exists() and secret.hex() not in blob2, "sealed with NIP-44 under the identity")
        s2.shutdown()
        s3 = ChatService(d2)
        s3.store.seal_with_dpapi = False
        try:
            locked = entry(s3, rid)
            check(locked and locked["locked"] is True and s3.room_key(rid) is None, "locked until the identity opens")
            check(room_sub_id(rid) not in dict(s3._build_subscriptions(r.url)), "a locked room has no subscription")
            check(raises(lambda: s3.invite_code(rid), ValueError) is not None, "no invite code while locked")
            s3.unlock_identity(PASS) if not IS_WIN else s3.unlock_identity(None)
            check(entry(s3, rid)["locked"] is False and s3.room_key(rid).room_id == rid, "unlocked -> the room opens")
            check(s3.invite_code(rid) == room.encode_invite(secret, "Desk one", owner=PK_A),
                  "and its code (naming the owner) is available")
        finally:
            s3.shutdown()
        s4 = ChatStore(d2)
        try:
            check(s4.load_room_secrets(SK_B) is None and s4.load_room_secrets(None) is None,
                  "another identity or none cannot open the sealed secrets")
            check(s4.load_room_secrets(SK_C) == {rid: secret}, "the right identity can")
        finally:
            s4.close()

        # leave forgets the secret
        bob.leave_room(rid)
        check(rid not in (bob.store.load_room_secrets() or {}) and bob.room_key(rid) is None, "leave forgets the secret")
        check(raises(lambda: bob.invite_code(rid), ValueError) is not None, "no code after leaving")
    finally:
        for s in (alice, bob, carol):
            s.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# the rooms route
# ---------------------------------------------------------------------------------------------------------------
def test_rooms_route():
    r = relay()
    keep = http_api._svc
    svc, _ = make_service(r, SK_A)
    http_api._svc = svc
    try:
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "join_name", "name": "x"})
        check(st == 409 and j["code"] == "disabled", "the route is closed while the chat is off")
        svc.enable(PASS)
        st, j, _ = api("GET", "/api/chat/status")
        check(st == 200 and not any("moderator" in k for k in j) and "channel_id" not in j, "no moderator fields")
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "join_name", "name": "Rates Desk"})
        check(st == 200 and j["ok"] and j["room"]["name"] == "rates-desk" and len(j["rooms"]) == 2, f"join_name ({j})")
        named = j["room"]["id"]
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "create_private", "name": "Ops"})
        check(st == 200 and j["room"]["kind"] == "private", "create_private")
        priv = j["room"]["id"]
        st, j, hs = api("POST", "/api/chat/rooms", {"action": "invite_code", "room_id": priv})
        code = j["code"]
        check(st == 200 and set(j) == {"code"} and hs.get("Cache-Control") == "no-store", "invite_code -> {code}")
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "join_invite", "code": code})
        check(st == 200 and j["room"]["id"] == priv and len(j["rooms"]) == 3, "join_invite of a known room reopens it")
        for action in ("close", "open"):
            st, j, _ = api("POST", "/api/chat/rooms", {"action": action, "room_id": named})
            check(st == 200 and j["room"]["open"] is (action == "open"), f"{action}")
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "notify", "room_id": named, "notify_closed": "mentions"})
        check(st == 200 and j["room"]["notify_closed"] == "mentions", "notify")
        bad = [({"action": "notify", "room_id": named, "notify_closed": "loud"}, 400, "bad_request"),
               ({"action": "notify", "room_id": named}, 400, "bad_request"),
               ({"action": "leave", "room_id": CH}, 400, "not_removable"),
               ({"action": "leave_delete", "room_id": CH}, 400, "not_removable"),
               ({"action": "open", "room_id": "ab" * 32}, 404, "unknown_room"),
               ({"action": "open", "room_id": "zz"}, 400, "bad_request"),
               ({"action": "close"}, 400, "room_required"),
               ({"action": "invite_code", "room_id": named}, 400, "bad_request"),
               ({"action": "join_invite", "code": "ltroom1qqqq"}, 400, "invalid_invite"),
               ({"action": "join_invite", "code": 5}, 400, "invalid_invite"),
               ({"action": "join_name", "name": "no way!"}, 400, "bad_request"),
               ({"action": "join_name"}, 400, "bad_request"),
               ({"action": "explode"}, 400, "bad_request"),
               ({"action": "join_global"}, 400, "bad_request")]
        for body, code_st, code_word in bad:
            st, j, _ = api("POST", "/api/chat/rooms", body)
            check(st == code_st and j.get("code") == code_word and "ltroom1" not in json.dumps(j)[30:]
                  if body.get("action") != "join_invite" else st == code_st and j.get("code") == code_word,
                  f"{str(body)[:60]} -> {code_st} {code_word} (got {st} {j})")
        # room_id rules on send / read / feed
        st, j, _ = api("POST", "/api/chat/send", {"scope": "room", "content": "where?"})
        check(st == 400 and j["code"] == "room_required", "send without room_id while several rooms -> 400")
        st, j, _ = api("GET", "/api/chat/feed", query="cursor=0&wait=0&scope=room")
        check(st == 400 and j["code"] == "room_required", "feed scope room without room_id -> 400")
        st, j, _ = api("GET", "/api/chat/feed", query=f"cursor=0&wait=0&scope=room&room_id={'ab' * 32}")
        check(st == 404 and j["code"] == "unknown_room", "feed of an unknown room -> 404")
        st, j, _ = api("GET", "/api/chat/feed", query=f"cursor=0&wait=0&scope=dm&room_id={CH}")
        check(st == 400, "room_id with scope dm -> 400")
        st, j, _ = api("POST", "/api/chat/read", {"scope": "room"})
        check(st == 400 and j["code"] == "room_required", "read without room_id -> 400")
        st, j, _ = api("POST", "/api/chat/read", {"scope": "room", "room_id": named})
        check(st == 200 and "rooms" in j, "read a room")
        check(eose(svc, r.url), "connected")
        api("POST", "/api/chat/rooms", {"action": "close", "room_id": named})
        http_api._room_bucket.reset()
        st, j, _ = api("POST", "/api/chat/send", {"scope": "room", "room_id": named, "content": "x"})
        check(st == 409 and j["code"] == "room_closed", f"send in a closed room -> 409 room_closed (got {st} {j})")
        http_api._room_bucket.reset()
        st, j, _ = api("POST", "/api/chat/send", {"scope": "room", "room_id": priv, "content": "ops note"})
        check(st == 200, f"send in the private room (got {st} {j})")
        st, j, _ = api("POST", "/api/chat/delete", {"id": j["id"]})
        check(st == 200, f"delete finds the message's room by itself (got {st} {j})")
        st, j, _ = api("POST", "/api/chat/settings", {"dms_open": False})
        check(st == 200 and j["dms_open"] is False, "settings dms_open")
        http_api._dm_bucket.reset()
        st, j, _ = api("POST", "/api/chat/send", {"scope": "dm", "peer": PK_B, "content": "x"})
        check(st == 409 and j["code"] == "dms_closed", f"DM while closed -> 409 dms_closed (got {st} {j})")
        st, j, _ = api("POST", "/api/chat/settings", {"dms_notify_closed": "never"})
        check(st == 400 and j["code"] == "invalid_settings", "an invalid dms_notify_closed -> 400")
        st, j, _ = api("POST", "/api/chat/identity", {"action": "profile", "name": "Alice A"})
        check(st == 200 and set(j) == {"pubkey", "npub", "name"} and j["name"] == "Alice A", "profile: name only")
        st, j, _ = api("POST", "/api/chat/rooms", {"action": "leave_delete", "room_id": priv})
        check(st == 200 and j["left"] is True and [x["id"] for x in j["rooms"]] == [CH, named], "leave_delete")
        bodies = json.dumps(svc.status()) + json.dumps(svc.wait_for_events(0))
        check(code not in bodies, "the code is in no status or feed")
    finally:
        svc.shutdown()
        http_api._svc = keep


# ---------------------------------------------------------------------------------------------------------------
# D4 / D5. Libre-Terminal-only DMs; names inside messages
# ---------------------------------------------------------------------------------------------------------------
def test_dms_and_names():
    r = relay()
    alice, _ = make_service(r, SK_A)
    bob, _ = make_service(r, SK_B)
    try:
        bob.update_profile("Bob \x07Builder")
        for s in (alice, bob):
            s.enable(PASS)
            check(eose(s, r.url), "connected")
        check(not [f for _, fs in r.reqs for f in fs if 0 in f.get("kinds", [])], "D5: no kind 0 REQ")
        # a standard NIP-17 wrap (plain NIP-44 both layers), as another Nostr app sends it
        rumor = dm.build_rumor(PK_B, PK_A, "from a plain client", created_at=NOW - 10)
        plain = crypto.nip44_conversation_key(SK_B, bytes.fromhex(PK_A))
        seal = E.build_event(SK_B, 13, crypto.nip44_encrypt(json.dumps(rumor), plain), [], NOW - 20)
        eph = crypto.generate_secret_key()
        outer = E.build_event(eph, 1059, crypto.nip44_encrypt(json.dumps(seal), crypto.nip44_conversation_key(
            eph, bytes.fromhex(PK_A))), [["p", PK_A]], NOW - 30)
        f0 = alice.dm_decrypt_failed
        r.add_event(outer)
        check(wait_until(lambda: alice.dm_decrypt_failed == f0 + 1), "D4: a standard NIP-17 wrap is counted")
        check(by_text(alice, "from a plain client", "dm") is None and rows(alice, "dm") == [], "and never stored")
        # a Libre Terminal DM round-trips, carrying the sender's name
        res = bob.send_dm(PK_A, "lt to lt")
        check(["name", "Bob Builder"] in res["event"]["tags"], "D5: the rumor carries the name")
        check(wait_until(lambda: by_text(alice, "lt to lt", "dm")), "D4: a Libre Terminal DM arrives")
        check(alice.store.get_profiles([PK_B])[PK_B]["name"] == "Bob Builder", "D5: the name is learned from the DM")
        wrap_ev = next(e for e in r.received_events if e.get("kind") == 1059 and ["p", PK_A] in e["tags"])
        check(wrap_ev["tags"] == [["p", PK_A]], "D7: the gift wrap carries the real p tag only")
        alice.send_dm(PK_B, "and back")
        check(wait_until(lambda: by_text(bob, "and back", "dm")), "and back")
        # names in room messages: newest wins, sanitised
        time.sleep(1.1)                  # a name is replaced only by a strictly newer signed time
        bob.update_profile("B2")
        bob.send_room_message("room hello")
        check(wait_until(lambda: alice.store.get_profiles([PK_B])[PK_B]["name"] == "B2"), "a newer name replaces")
        old = inner_msg(SK_B, "older", created_at=NOW - 3600, extra_tags=[["name", "Old Name"]])
        r.add_event(wrap(GLOBAL, SK_B, old))
        check(wait_until(lambda: by_text(alice, "older")), "an older message arrives")
        check(alice.store.get_profiles([PK_B])[PK_B]["name"] == "B2", "an older name does not replace a newer one")
        long_name = inner_msg(SK_C, "carol speaks", created_at=int(time.time()),
                              extra_tags=[["name", "C‮" + "x" * 100]])
        r.add_event(wrap(GLOBAL, SK_C, long_name))
        check(wait_until(lambda: alice.store.get_profiles([PK_C]).get(PK_C)), "carol's name learned")
        got = alice.store.get_profiles([PK_C])[PK_C]["name"]
        check(got == ("C" + "x" * 63) and len(got) == 64, f"names are sanitised and cut to 64 (got {got!r})")
        check(alice.update_profile("x" * 64)["name"] == "x" * 64, "64 characters accepted")
        check(raises(lambda: alice.update_profile("x" * 65), ValueError) is not None, "65 refused")
        time.sleep(0.2)
        check(not [e for e in r.received_events if e.get("kind") == 0], "D5: no kind 0 ever published")
        kinds = {e.get("kind") for e in r.received_events}
        check(kinds <= {42, 1059}, f"D7: the public footprint is wraps only here (got {kinds})")
    finally:
        alice.shutdown()
        bob.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# migration of an old settings file
# ---------------------------------------------------------------------------------------------------------------
def test_migration():
    d = make_tmp_dir("chat-rooms-mig-")
    old = {"enabled": True, "use_moderator": True, "moderator_pubkey": "ab" * 32,
           "channel_id": K.LEGACY_PLACEHOLDER_CHANNEL_ID, "relays": ["wss://relay.example"], "pow_min": 4}
    (d / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    pre = ChatStore(d)
    for i, (who, text) in enumerate(((PK_B, "old one"), (PK_B, "old two"), (PK_C, "old three"))):
        ev = {"id": f"{i + 1:064x}", "pubkey": who, "created_at": NOW - 100 + i, "kind": 42,
              "tags": [["e", CH, "", "root"]], "content": text, "sig": "00" * 64}
        pre.insert_event(ev, scope="room", peer=CH)
    pre.set_meta("read_seq:room", 2)
    pre.set_mute("moderator", "pubkey", PK_C)
    pre.close()
    svc = ChatService(d)
    try:
        saved = json.loads((d / "settings.json").read_text(encoding="utf-8"))
        check(not {"enabled", "use_moderator", "moderator_pubkey", "channel_id"} & set(saved),
              f"legacy keys dropped from the file (got {sorted(saved)})")
        check(saved["relays"] == ["wss://relay.example"] and saved["pow_min"] == 4, "other settings kept")
        check([(x["id"], x["open"]) for x in saved["rooms"]] == [(CH, True)] and saved["dms_open"] is True,
              "migrated: rooms = [global open], dms_open = true")
        st = svc.status()
        check(st["enabled"] is False, "still off at start")
        check(entry(svc, CH)["unread"] == 1, "the old global read mark still counts")
        check(len(rows(svc)) == 3 and svc.store.list_mutes() == [], "history kept, moderator mutes gone")
    finally:
        svc.shutdown()


if __name__ == "__main__":
    try:
        test_off_at_launch()
        test_open_close()
        test_notify_closed()
        test_named_rooms()
        test_invite_codes()
        test_private_rooms()
        test_rooms_route()
        test_dms_and_names()
        test_migration()
        bad = [(r.url, e.get("kind")) for r in RELAYS for e in r.received_events if e.get("kind") in FORBIDDEN_KINDS]
        check(not bad, f"D6: no kind 0 / 43 / 44 / 10000 was ever published (got {bad[:3]})")
    finally:
        for r in RELAYS:
            r.stop()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_rooms")
