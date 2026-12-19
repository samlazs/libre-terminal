"""Closed room over NIP-28 kind 42 (terminal/chat/room.py and the room parts of service.py), plus the DM flood and
decrypt-failure guards, offline, against the in-process fake relay of scripts/tests/nostr_fake_relay.py
(ws://127.0.0.1 only; no outside network).

Covers: the room id vector and slug separation; HKDF (RFC 5869) and key derivation; wrap / unwrap round trips for
kinds 42 and 5 with nothing readable on the outer event (inner kinds 43 / 44 refused both ways); the 2,000-byte inner text cap and the 16 KiB outer cap;
a relay that wants AUTH for gift wraps only; bad MAC / wrong room / garbage frames dropped without rows or logs;
cross-room replays and the 300-second outer / inner time gap; re-wrapped duplicates neither stored twice nor charged
to the flood limiter; the flood limiter keyed on the inner author; the live pre-decrypt cap (backfill exempt);
deterministic one-time keys and the clear outer deletion from any device of the author; the DM flood limiter keyed on the seal author; undecryptable DM spam counted in memory only; no leaked threads.
"""

import base64
import contextlib
import hashlib
import io
import json
import logging
import os
import sqlite3
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)
import redact  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import crypto  # noqa: E402
from chat import dm  # noqa: E402
from chat import events as E  # noqa: E402
from chat import http_api  # noqa: E402
from chat import moderation  # noqa: E402
from chat import room  # noqa: E402
from chat.service import ROOM_SUB, ChatService, room_sub_id  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"
from chat.store import ChatStore  # noqa: E402

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"room test key alice").digest()
SK_B = hashlib.sha256(b"room test key bob").digest()
SK_C = hashlib.sha256(b"room test key carol").digest()
SK_M = hashlib.sha256(b"room test key mallory").digest()
PK_A = crypto.get_public_key(SK_A).hex()
PK_B = crypto.get_public_key(SK_B).hex()
PK_C = crypto.get_public_key(SK_C).hex()
PK_M = crypto.get_public_key(SK_M).hex()
SECRETS = [SK_A.hex(), SK_B.hex(), SK_C.hex(), SK_M.hex()]
ROOM = room.derive_room()
OTHER = room.derive_room(K.ROOM_SEED, "other")
CH = K.GLOBAL_CHANNEL_ID
NOW = int(time.time())
PASS = None if os.name == "nt" else "test passphrase"
STRFRY_AUTH = "ERROR: auth-required: requested filter requires authentication"


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def raises(fn, exc):
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


def inner_msg(sk, text, created_at=None, channel=CH, **kw):
    return E.build_channel_message(sk, channel, text, created_at=NOW - 30 if created_at is None else created_at, **kw)


def wrapped(sk, text, created_at=None, **kw):
    inner = inner_msg(sk, text, created_at, **kw)
    return inner, room.wrap_room_event(ROOM, sk, inner)


def raw_wrap(payload, *, encrypt_to=ROOM, root=CH, created_at=None, eph=None, tamper=False):
    """An outer kind 42 built by hand: any payload (dict or text), encrypted to any room, tagged with any root."""
    eph = eph or crypto.generate_secret_key()
    text = payload if isinstance(payload, str) else _json(payload)
    content = crypto.nip44_encrypt(text, crypto.nip44_conversation_key(eph, encrypt_to.pk))
    if tamper:                                         # flip one bit of the MAC
        raw = bytearray(base64.b64decode(content))
        raw[-1] ^= 0x01
        content = base64.b64encode(bytes(raw)).decode("ascii")
    ts = (payload.get("created_at") if isinstance(payload, dict) else None) or NOW - 30
    return E.build_event(eph, 42, content, [["e", root, "", "root"]], created_at if created_at is not None else ts)


def make_service(relays, sk=None, **settings):
    d = make_tmp_dir("chat-room-")
    svc = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], **settings)
    if sk is not None:
        svc.import_identity(sk.hex(), PASS)
    return svc, d


def connected(svc, urls, timeout=8.0):
    def ok():
        h = {x["url"]: x for x in svc.relay_health()}
        return all(h.get(u, {}).get("connected") and h.get(u, {}).get("eose") for u in urls)
    return wait_until(ok, timeout)


def room_rows(svc):
    return svc.wait_for_events(cursor=0, scope="room", limit=1000)["events"]


def room_msgs(svc):
    return [r for r in room_rows(svc) if r["kind"] == 42]


def by_content(svc, text):
    return next((r for r in room_msgs(svc) if r["content"] == text), None)


def db_count(svc, where="1=1", args=()):
    rows = svc._sql(f"SELECT COUNT(*) FROM events WHERE {where}", args)
    return int(rows[0][0]) if rows else 0


@contextlib.contextmanager
def quiet_capture():
    """Capture stdout, stderr and every log record of the block."""
    out, err, records = io.StringIO(), io.StringIO(), []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append((record.name, record.getMessage()))

    grab = Grab(level=logging.DEBUG)
    root_logger = logging.getLogger()
    old = root_logger.level
    root_logger.addHandler(grab)
    root_logger.setLevel(logging.DEBUG)
    box = {"out": out, "err": err, "records": records}
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            yield box
    finally:
        root_logger.removeHandler(grab)
        root_logger.setLevel(old)


def chat_logs(box):
    return [m for n, m in box["records"] if not n.startswith("websockets")]


# ---------------------------------------------------------------------------------------------------------------
# 1. vectors and key derivation
# ---------------------------------------------------------------------------------------------------------------
def test_vectors():
    check(ROOM.room_id == K.GLOBAL_CHANNEL_ID == "9bd1a20d52af3a5619eb360b58c48db2b1ef8da04abb60590d8468e4e1a245ba",
          "derive_room(ROOM_SEED, 'global').room_id is the published vector")
    check(room.derive_room(K.ROOM_SEED, "global") == ROOM and ROOM.slug == "global", "derive_room is deterministic")
    check(ROOM.pk == crypto.get_public_key(ROOM.sk) and ROOM.room_id == ROOM.pk.hex(), "room id = public key")
    check(OTHER.room_id != ROOM.room_id and room.derive_room(K.ROOM_SEED, "x").room_id not in (ROOM.room_id,
          OTHER.room_id), "distinct slugs -> distinct rooms")
    check(K.LEGACY_PLACEHOLDER_CHANNEL_ID == hashlib.sha256(b"libre-terminal/global-room/placeholder/v1").hexdigest()
          and K.LEGACY_PLACEHOLDER_CHANNEL_ID != CH, "legacy placeholder id kept for migration only")
    check(not hasattr(K, "GLOBAL_CHANNEL_EVENT"), "no kind-40 creation event")
    check(K.ROOM_MAX_OUTER_BYTES == 16384 and K.ROOM_MAX_TS_SKEW_SEC == 300, "room limits")
    check(K.ROOM_PRE_DECRYPT_MAX == 60 and K.DM_PRE_DECRYPT_MAX == 60 and K.ROOM_PRE_DECRYPT_WINDOW_SEC == 1.0
          and K.DM_PRE_DECRYPT_WINDOW_SEC == 1.0, "pre-decrypt caps")
    check(len(K.ROOM_SEED) == 64 and not K.ROOM_SEED.lower().startswith("nsec1"), "room seed is plain hex, not nsec")
    check(redact.redact(f"seed {K.ROOM_SEED}") == f"seed {K.ROOM_SEED}" and K.ROOM_SEED not in redact._registered,
          "room seed is public: never registered or redacted")
    for bad_slug in ("", "Global", "-x", "a" * 65, "a b", "é", None):
        check(raises(lambda s=bad_slug: room.derive_room(K.ROOM_SEED, s), ValueError) is not None,
              f"bad slug {bad_slug!r} refused")
    for bad_seed in ("", "zz" * 32, K.ROOM_SEED.upper(), "ab" * 31, None):
        check(raises(lambda s=bad_seed: room.derive_room(s, "global"), ValueError) is not None,
              f"bad seed {str(bad_seed)[:10]!r} refused")
    # RFC 5869 test case 1
    ikm, salt, info = bytes([0x0b] * 22), bytes(range(13)), bytes(range(0xf0, 0xfa))
    prk = crypto.hkdf_extract(salt, ikm)
    check(prk.hex() == "077709362c2e32df0ddc3f0dc47bba6390b6c73bb50f9c3122ec844ad7c2b3e5", "HKDF-Extract RFC 5869")
    check(crypto.hkdf_expand(prk, info, 42).hex() == "3cb25f25faacd57a90434f64d0362f2a2d2d0a90cf1a5a4c5db02d56ecc4c5bf"
          "34007208d5b887185865", "HKDF-Expand RFC 5869")
    k1 = crypto.derive_secp256k1_key(b"ikm", b"info")
    check(len(k1) == 32 and 0 < int.from_bytes(k1, "big") and k1 == crypto.derive_secp256k1_key(b"ikm", b"info"),
          "derived key deterministic and valid")
    check(k1 != crypto.derive_secp256k1_key(b"ikm", b"info", salt=b"s"), "salt changes the key")
    check(k1 == crypto.hkdf_expand(crypto.hkdf_extract(b"", b"ikm"), b"info\x00", 32), "first counter wins")
    check({"hkdf_extract", "hkdf_expand", "derive_secp256k1_key"} <= set(crypto.__all__), "exported")
    eid = "ab" * 32
    e1 = room.derive_ephemeral_key(SK_A, eid)
    check(e1 == room.derive_ephemeral_key(SK_A, eid) and e1 != room.derive_ephemeral_key(SK_B, eid)
          and e1 != room.derive_ephemeral_key(SK_A, "cd" * 32), "one-time key: per author and inner id")
    check(e1 == crypto.derive_secp256k1_key(SK_A, f"lt/room-eph/v1/{eid}".encode()), "one-time key derivation")
    check(raises(lambda: room.derive_ephemeral_key(SK_A, "zz"), ValueError) is not None, "bad inner id refused")
    check(raises(lambda: room.derive_ephemeral_key(b"\x00" * 32, eid), ValueError) is not None, "bad key refused")
    check(ROOM.sk.hex() not in repr(ROOM), "a room key never prints its secret")


# ---------------------------------------------------------------------------------------------------------------
# 2. wrap / unwrap round trips and size caps
# ---------------------------------------------------------------------------------------------------------------
def test_wrap_round_trip():
    target = "77" * 32
    card = ["lt-card", "overview", "secret-card-id", "SECRETTICKER"]
    reply_id = "66" * 32
    inners = [
        inner_msg(SK_A, "plaintext words here", reply_to=reply_id, reply_pubkey=PK_B, extra_tags=[card]),
        E.build_delete(SK_A, [target], "deleting reason text", channel_id=CH, created_at=NOW - 20),
    ]
    check(room.INNER_KINDS == {42, 5, K.KIND_ROOM_META}, "inner kinds: message, deletion and the owner's room meta")
    for kind, tags in ((43, [["e", target]]), (44, [["p", PK_C]])):
        mod = E.build_event(SK_A, kind, '{"reason":"x"}', tags + [["e", CH, "", "root"]], NOW - 20)
        check(raises(lambda m=mod: room.wrap_room_event(ROOM, SK_A, m), ValueError) is not None,
              f"wrap refuses an inner kind {kind}")
        check(isinstance(raises(lambda m=mod: room.unwrap_room_event(ROOM, raw_wrap(m)), ValueError),
                         room.RoomInvalidError), f"unwrap refuses an inner kind {kind}")
    for inner in inners:
        outer = room.wrap_room_event(ROOM, SK_A, inner)
        blob = _json(outer)
        check(E.validate_event(outer, check_content_limit=False)[0] and outer["kind"] == 42,
              f"kind {inner['kind']}: outer is a valid kind 42")
        check(outer["tags"] == [["e", CH, "", "root"]], f"kind {inner['kind']}: only the room root tag")
        check(outer["created_at"] == inner["created_at"], "outer dated like the inner event")
        eph_pub = crypto.get_public_key(room.derive_ephemeral_key(SK_A, inner["id"])).hex()
        check(outer["pubkey"] == eph_pub and outer["pubkey"] != PK_A, "signed by the one-time key, not the author")
        leaks = [PK_A, PK_B, PK_C, inner["id"], inner["sig"], target, reply_id, "plaintext", "reason text",
                 "SECRETTICKER", "lt-card", "secret-card-id"]
        check(not [x for x in leaks if x in blob], f"kind {inner['kind']}: nothing readable on the outer event")
        res = room.unwrap_room_event(ROOM, outer)
        check(res["inner"] == inner and res["room_id"] == CH and res["outer_id"] == outer["id"]
              and res["outer_pubkey"] == outer["pubkey"], f"kind {inner['kind']}: round trip")
        check(res["reply_to"] == (reply_id if inner["kind"] == 42 else None), "reply_to only for messages")
        again = room.wrap_room_event(ROOM, SK_A, inner)
        check(again["pubkey"] == outer["pubkey"] and again["id"] != outer["id"], "re-wrap: same key, new outer id")
    # sizes
    big_inner, big_outer = wrapped(SK_A, "x" * 2000)
    size = len(_json(big_outer).encode("utf-8"))
    check(2000 < size <= K.ROOM_MAX_OUTER_BYTES, f"2,000-byte message wraps ({size} bytes outer)")
    check(room.unwrap_room_event(ROOM, big_outer)["inner"]["content"] == "x" * 2000, "2,000-byte message unwraps")
    too_long = inner_msg(SK_A, "x" * 2001)
    check(raises(lambda: room.wrap_room_event(ROOM, SK_A, too_long), ValueError) is not None,
          "2,001-byte message refused by wrap")
    forced = raw_wrap(too_long)
    check(isinstance(raises(lambda: room.unwrap_room_event(ROOM, forced), ValueError), room.RoomInvalidError),
          "2,001-byte inner refused by unwrap")
    fat = E.build_event(SK_A, 42, "x", [["e", CH, "", "root"]] + [["t", "y" * 500] for _ in range(31)], NOW - 30)
    check(raises(lambda: room.wrap_room_event(ROOM, SK_A, fat), ValueError) is not None, "outer > 16 KiB refused by wrap")
    huge = E.build_event(crypto.generate_secret_key(), 42, "A" * 17000, [["e", CH, "", "root"]], NOW - 30)
    check(isinstance(raises(lambda: room.unwrap_room_event(ROOM, huge), ValueError), room.RoomInvalidError),
          "outer > 16 KiB refused by unwrap")
    check(raises(lambda: room.unwrap_room_event(ROOM, big_outer, raw_bytes_len=K.ROOM_MAX_OUTER_BYTES + 1),
                 room.RoomInvalidError) is not None, "frame > 16 KiB refused")
    # wrap preconditions
    no_root = E.build_event(SK_A, 42, "x", [], NOW - 30)
    two_roots = E.build_event(SK_A, 42, "x", [["e", CH, "", "root"], ["e", "11" * 32, "", "root"]], NOW - 30)
    for bad, what in ((inner_msg(SK_B, "bob's"), "inner by another author"), (no_root, "no root"),
                      (two_roots, "conflicting roots"), (inner_msg(SK_A, "other", channel=OTHER.room_id), "other room"),
                      (E.build_event(SK_A, 1, "x", [["e", CH, "", "root"]], NOW - 30), "kind 1"),
                      (dict(inner_msg(SK_A, "x"), sig="00" * 64), "bad signature")):
        check(raises(lambda b=bad: room.wrap_room_event(ROOM, SK_A, b), ValueError) is not None, f"wrap refuses {what}")
    mined = room.wrap_room_event(ROOM, SK_A, inner_msg(SK_A, "with work"), pow_bits=8)
    check(moderation.check_pow(mined, 8) and room.unwrap_room_event(ROOM, mined)["inner"]["content"] == "with work",
          "proof of work on the outer event")


# ---------------------------------------------------------------------------------------------------------------
# 4 / 5. unwrap failures, cross-room replay, time gap
# ---------------------------------------------------------------------------------------------------------------
def test_unwrap_failures():
    inner = inner_msg(SK_A, "secret plaintext")
    errs = []

    def fails(outer, exc, what):
        e = raises(lambda: room.unwrap_room_event(ROOM, outer), ValueError)
        check(isinstance(e, exc), f"{what} -> {exc.__name__} (got {type(e).__name__})")
        errs.append(str(e))

    fails(raw_wrap(inner, tamper=True), room.RoomDecryptError, "bad MAC")
    fails(raw_wrap(inner, encrypt_to=OTHER), room.RoomDecryptError, "wrong room key")
    eph = crypto.generate_secret_key()
    fails(E.build_event(eph, 42, "!!not nip44!!", [["e", CH, "", "root"]], NOW - 30), room.RoomDecryptError, "garbage")
    fails(raw_wrap("[1,2]"), room.RoomInvalidError, "inner not an object")
    fails(raw_wrap("{not json"), room.RoomInvalidError, "inner not JSON")
    fails(raw_wrap(dict(inner, content="changed")), room.RoomInvalidError, "inner id mismatch")
    fails(raw_wrap(E.build_event(SK_A, 1, "kind one", [["e", CH, "", "root"]], NOW - 30)), room.RoomInvalidError,
          "inner kind 1")
    fails(raw_wrap(E.build_event(SK_A, 42, "no root", [], NOW - 30)), room.RoomInvalidError, "inner without root")
    fails(dict(room.wrap_room_event(ROOM, SK_A, inner), sig="00" * 64), room.RoomInvalidError, "bad outer signature")
    fails(raw_wrap(inner, root=OTHER.room_id), room.RoomInvalidError, "outer tagged for another room")
    fails(E.build_event(eph, 1, "x", [["e", CH, "", "root"]], NOW - 30), room.RoomInvalidError, "outer kind 1")
    # cross-room replay: an inner signed for "other" wrapped into "global"
    other_inner = inner_msg(SK_A, "said in other", channel=OTHER.room_id)
    check(room.unwrap_room_event(OTHER, room.wrap_room_event(OTHER, SK_A, other_inner))["inner"] == other_inner,
          "the other room reads its own message")
    fails(raw_wrap(other_inner), room.RoomInvalidError, "cross-room replay")
    fails(room.wrap_room_event(OTHER, SK_A, other_inner), room.RoomInvalidError, "other room's wrap in global")
    # outer / inner time gap
    base = inner_msg(SK_A, "timed", created_at=NOW - 1000)
    for gap, ok in ((300, True), (-300, True), (301, False), (-301, False), (0, True)):
        outer = room.wrap_room_event(ROOM, SK_A, base, created_at=base["created_at"] + gap)
        e = raises(lambda o=outer: room.unwrap_room_event(ROOM, o), ValueError)
        check((e is None) == ok, f"|outer - inner| = {gap:+d} s {'accepted' if ok else 'refused'}")
    check(not [m for m in errs if any(s in m for s in ("secret plaintext", ROOM.sk.hex(), *SECRETS))],
          "error messages carry no plaintext or key")


# ---------------------------------------------------------------------------------------------------------------
# 3. a relay that wants AUTH for gift wraps only
# ---------------------------------------------------------------------------------------------------------------
def test_auth_read_kinds():
    r = FakeRelay(auth_read_kinds={K.KIND_GIFT_WRAP}, auth_msg=STRFRY_AUTH).start()
    pre_inner, pre_outer = wrapped(SK_C, "stored before")
    r.add_event(pre_outer)
    reader, _ = make_service([r])
    alice, _ = make_service([r], sk=SK_A)
    bob, _ = make_service([r], sk=SK_B)
    try:
        reader.enable()
        check(connected(reader, [r.url]), "read-only service connected and past EOSE")
        check(wait_until(lambda: by_content(reader, "stored before")), "read-only: room readable without AUTH")
        check(r.auth_events == [], "no AUTH without an identity")
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "both unlocked services past EOSE")
        check(wait_until(lambda: {e["pubkey"] for e in r.auth_events} >= {PK_A, PK_B}),
              "the gift-wrap REQ was refused, then AUTHed")
        check(r.connection_count() == 3, "room and DMs share one connection per service")
        room_reqs = [q for q in r.reqs if q[0] == ROOM_SUB]
        check(room_reqs and all(q[1] == [{"kinds": [42], "#e": [CH], "limit": 500}] for q in room_reqs),
              "room REQ: wraps of this room only")
        check(wait_until(lambda: by_content(bob, "stored before")), "unlocked: room backfill")
        sent = alice.send_room_message("hello room")
        check(sent["relays"][r.url]["status"] == "ok", "room message accepted unauthenticated (write)")
        got = wait_until(lambda: by_content(bob, "hello room"))
        check(got and got["id"] == sent["event"]["id"] and got["pubkey"] == PK_A, "bob reads alice's room message")
        check(wait_until(lambda: by_content(reader, "hello room")), "the read-only service too")
        alice.send_dm(PK_B, "private hello")
        check(wait_until(lambda: any(x["content"] == "private hello" for x in
                                     bob.wait_for_events(0, scope="dm", limit=100)["events"])),
              "DM round trip after AUTH on the same connection")
        check(len(r.auth_events) == 2, "one AUTH per unlocked service")
    finally:
        for s in (reader, alice, bob):
            s.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# 4. garbage dropped silently; cleartext kinds never honoured
# ---------------------------------------------------------------------------------------------------------------
def test_garbage_dropped():
    r = FakeRelay().start()
    bob, _ = make_service([r], sk=SK_B)
    try:
        with quiet_capture() as box:
            bob.enable()
            check(connected(bob, [r.url]), "bob connected")
            inner = inner_msg(SK_A, "garbage plaintext")
            eph = crypto.generate_secret_key()
            junk = [
                raw_wrap(inner, tamper=True),
                raw_wrap(inner, encrypt_to=OTHER),
                E.build_event(eph, 42, "garbage frame", [["e", CH, "", "root"]], NOW - 30),
                raw_wrap("[1]"),
                inner_msg(SK_A, "cleartext 42 in the room"),                          # not wrapped
                E.build_delete(SK_A, ["55" * 32], "", channel_id=CH, created_at=NOW - 20),
                E.build_event(SK_M, 43, '{"reason":""}', [["e", "55" * 32], ["e", CH, "", "root"]], NOW - 20),
                E.build_event(SK_M, 44, '{"reason":""}', [["p", PK_C]], NOW - 20),
                raw_wrap(E.build_event(SK_M, 44, '{"reason":""}', [["p", PK_C], ["e", CH, "", "root"]], NOW - 20)),
            ]
            for j in junk:
                r.inject(j)
            r.push_raw('["EVENT","room",{"kind":42}]')
            r.push_raw('["EVENT","room",[]]')
            sentinel_inner, sentinel = wrapped(SK_C, "sentinel")
            r.inject(sentinel)
            check(wait_until(lambda: by_content(bob, "sentinel")), "the sentinel after junk arrives")
            time.sleep(0.2)
            check(db_count(bob) == 1 and room_msgs(bob)[0]["id"] == sentinel_inner["id"],
                  f"exactly one row in the store (got {db_count(bob)})")
            check(bob.store.list_mutes() == [], "kinds 43 / 44, clear or wrapped, hide nothing")
            check(bob.errors == 0 and bob.dm_decrypt_failed == 0, "no internal errors")
    finally:
        bob.shutdown()
        r.stop()
    check(box["out"].getvalue() == "" and box["err"].getvalue() == "", "nothing printed")
    check(chat_logs(box) == [], f"nothing logged by the chat (got {chat_logs(box)[:3]})")


# ---------------------------------------------------------------------------------------------------------------
# 6 / 7. re-wrapped duplicates and the per-author flood limiter
# ---------------------------------------------------------------------------------------------------------------
def test_dedupe_and_flood():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    alice._flood = moderation.IncomingFloodLimiter(10, 10.0, clock=lambda: 0.0)     # one 10 s window, however slow the run
    try:
        alice.enable()
        check(connected(alice, [r.url]), "alice connected")
        # ten messages, each wrapped twice: all stored once, and the copies burn no flood quota
        inners = [inner_msg(SK_B, f"dup {i}", created_at=NOW - 60 + i) for i in range(10)]
        outers = []
        for inner in inners:
            outers += [room.wrap_room_event(ROOM, SK_B, inner), room.wrap_room_event(ROOM, SK_B, inner)]
        check(len({o["id"] for o in outers}) == 20, "twenty distinct outer events")
        for o in outers:
            r.add_event(o)
        check(wait_until(lambda: len(room_msgs(alice)) == 10), "ten messages stored")
        time.sleep(0.3)
        check(db_count(alice, "kind=42") == 10, "each re-wrapped inner stored once")
        extra_inner, extra = wrapped(SK_B, "one too many")
        r.add_event(extra)
        _, carol = wrapped(SK_C, "carol meanwhile")
        r.add_event(carol)
        check(wait_until(lambda: by_content(alice, "carol meanwhile")), "carol accepted")
        check(by_content(alice, "one too many") is None, "bob's eleventh message dropped by the flood limiter")
    finally:
        alice.shutdown()
        r.stop()
    # fifteen rapid messages over fifteen one-time keys: the limiter follows the inner author
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    alice._flood = moderation.IncomingFloodLimiter(10, 10.0, clock=lambda: 0.0)     # one 10 s window, however slow the run
    try:
        alice.enable()
        check(connected(alice, [r.url]), "alice connected")
        burst = [wrapped(SK_B, f"burst {i}", created_at=NOW - 40 + i)[1] for i in range(15)]
        check(len({o["pubkey"] for o in burst}) == 15, "fifteen distinct outer keys")
        for o in burst:
            r.add_event(o)
        _, carol = wrapped(SK_C, "carol after burst")
        r.add_event(carol)
        check(wait_until(lambda: by_content(alice, "carol after burst")), "carol accepted after bob's burst")
        time.sleep(0.3)
        bobs = [x for x in room_msgs(alice) if x["pubkey"] == PK_B]
        check(len(bobs) == 10, f"ten of bob's fifteen stored (got {len(bobs)})")
    finally:
        alice.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# 8. live pre-decrypt cap; backfill exempt
# ---------------------------------------------------------------------------------------------------------------
def test_pre_decrypt_cap():
    r = FakeRelay().start()
    backlog = [wrapped(SK_A if i % 2 else SK_C, f"backlog {i}", created_at=NOW - 500 + i)[1] for i in range(70)]
    for o in backlog:
        r.add_event(o)
    svc, _ = make_service([r])
    clock = [0.0]
    svc._room_pre_decrypt = moderation.IncomingFloodLimiter(K.ROOM_PRE_DECRYPT_MAX, K.ROOM_PRE_DECRYPT_WINDOW_SEC,
                                                            clock=lambda: clock[0])
    try:
        svc.enable()
        check(connected(svc, [r.url]), "connected")
        check(wait_until(lambda: len(room_msgs(svc)) == 70), "seventy backfilled wraps all stored")
        check(svc.pre_decrypt_dropped == 0, "backfill before EOSE is never throttled")
        eph = crypto.generate_secret_key()
        frames = [E.build_event(eph, 42, f"garbage {i}", [["e", CH, "", "root"]], NOW - 30) for i in range(70)]
        for f in frames:
            r.inject(f)
        check(wait_until(lambda: svc.pre_decrypt_dropped == 10), f"ten of seventy live frames refused before "
              f"decryption (got {svc.pre_decrypt_dropped})")
        late_inner, late = wrapped(SK_A, "inside the capped second")
        r.inject(late)
        check(wait_until(lambda: svc.pre_decrypt_dropped == 11), "a genuine wrap is capped too while live")
        clock[0] = 2.0
        r.inject(late)
        check(wait_until(lambda: by_content(svc, "inside the capped second")),
              "a refused wrap was not remembered: it is accepted once the window has passed")
    finally:
        svc.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# 9. deletions: wrapped inner kind 5 and the clear outer kind 5 from any device of the author
# ---------------------------------------------------------------------------------------------------------------
def test_deletion_paths():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    alice2, _ = make_service([r], sk=SK_A)
    bob, _ = make_service([r], sk=SK_B)
    try:
        for s in (alice, alice2, bob):
            s.enable()
        check(all(connected(s, [r.url]) for s in (alice, alice2, bob)), "three services connected")
        sent = alice.send_room_message("to be deleted")
        inner, outer = sent["event"], sent["outer"]
        check(outer["pubkey"] == crypto.get_public_key(room.derive_ephemeral_key(SK_A, inner["id"])).hex(),
              "the wrap is signed by the derived one-time key")
        check(r.published_ids().count(outer["id"]) == 1 and inner["id"] not in r.published_ids(),
              "only the wrap reaches the relay")
        check(alice.store.get_outer_ref(inner["id"]) == (outer["id"], outer["pubkey"]), "outer ref stored")
        check(wait_until(lambda: by_content(bob, "to be deleted")), "bob received it")
        check(wait_until(lambda: by_content(alice2, "to be deleted")), "alice's second device received it")
        check(bob.store.get_outer_ref(inner["id"]) == (outer["id"], outer["pubkey"]), "receivers keep the outer ref")
        res = alice.delete_message(inner["id"], "typo")
        d_in, d_out, d_clear = res["event"], res["outer"], res["outer_delete"]
        check(d_in["kind"] == 5 and d_in["pubkey"] == PK_A and d_in["content"] == "typo"
              and d_in["tags"] == [["e", inner["id"]], ["k", "42"], ["e", CH, "", "root"]], "wrapped inner kind 5")
        check(d_out["kind"] == 42 and d_out["tags"] == [["e", CH, "", "root"]] and "typo" not in _json(d_out),
              "the inner deletion travels wrapped")
        check(d_clear["kind"] == 5 and d_clear["pubkey"] == outer["pubkey"] and d_clear["content"] == ""
              and d_clear["tags"] == [["e", outer["id"]], ["k", "42"]], "clear outer kind 5 by the one-time key")
        check(E.validate_event(d_clear)[0], "the clear deletion is valid")
        check(res["relays"][r.url]["status"] == "ok" and res["outer_relays"][r.url]["status"] == "ok",
              "both deletions published")
        check(d_clear["id"] in r.published_ids() and d_out["id"] in r.published_ids(), "the relay received both")
        check(PK_A not in _json(d_clear) and inner["id"] not in _json(d_clear), "the clear deletion names no author")
        check(wait_until(lambda: (bob.store.get_event(inner["id"]) or {}).get("deleted")),
              "bob applied the wrapped deletion")
        check(wait_until(lambda: (alice2.store.get_event(inner["id"]) or {}).get("deleted")),
              "the second device applied it too")
        # the second device deletes a message it only received
        sent2 = alice.send_room_message("deleted from the other device")
        check(wait_until(lambda: by_content(alice2, "deleted from the other device")), "second device has it")
        res2 = alice2.delete_message(sent2["event"]["id"])
        clear2 = res2["outer_delete"]
        check(clear2 is not None and clear2["pubkey"] == sent2["outer"]["pubkey"]
              and clear2["tags"][0] == ["e", sent2["outer"]["id"]] and clear2["content"] == "",
              "any device of the author can sign the matching clear deletion")
        check(wait_until(lambda: (bob.store.get_event(sent2["event"]["id"]) or {}).get("deleted")),
              "bob applied the second device's deletion")
        # nothing known about the wrap: no clear deletion
        res3 = alice.delete_message("88" * 32)
        check(res3["outer_delete"] is None and res3["outer_relays"] == {}, "unknown wrap: wrapped deletion only")
        check(raises(lambda: bob.delete_message(inner["id"]), ValueError) is not None, "others' messages refused")
    finally:
        for s in (alice, alice2, bob):
            s.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# 11. DM flood keyed on the seal author; live DM pre-decrypt cap
# ---------------------------------------------------------------------------------------------------------------
def test_dm_flood_and_cap():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    alice._flood = moderation.IncomingFloodLimiter(10, 10.0, clock=lambda: 0.0)     # one 10 s window, however slow the run
    try:
        alice.enable()
        check(connected(alice, [r.url]), "alice connected")
        rumors = [dm.build_rumor(PK_B, PK_A, f"dm {i}", created_at=NOW - 100 + i) for i in range(15)]
        frames = []
        for i, rm in enumerate(rumors):
            frames += [dm.wrap_dm(SK_B, PK_A, rm) for _ in range(2 if i < 5 else 1)]
        check(len({f["pubkey"] for f in frames}) == len(frames) == 20, "twenty wraps, twenty one-time keys")
        for f in frames:
            r.add_event(f)
        _, to_alice, _ = dm.wrap_dm_pair(SK_C, PK_A, "carol dm")
        r.add_event(to_alice)

        def dms():
            return alice.wait_for_events(0, scope="dm", limit=1000)["events"]

        check(wait_until(lambda: any(x["content"] == "carol dm" for x in dms())), "carol's DM accepted")
        time.sleep(0.3)
        got = sorted(x["content"] for x in dms() if x["pubkey"] == PK_B)
        check(got == sorted(f"dm {i}" for i in range(10)),
              f"ten of bob's DMs stored, duplicates not charged (got {len(got)})")
    finally:
        alice.shutdown()
        r.stop()
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    clock = [0.0]
    alice._dm_pre_decrypt = moderation.IncomingFloodLimiter(K.DM_PRE_DECRYPT_MAX, K.DM_PRE_DECRYPT_WINDOW_SEC,
                                                            clock=lambda: clock[0])
    try:
        alice.enable()
        check(connected(alice, [r.url]), "alice connected")
        eph = crypto.generate_secret_key()
        junk = [E.build_event(eph, K.KIND_GIFT_WRAP, f"junk {i}", [["p", PK_A]], NOW - 30) for i in range(70)]
        for j in junk:
            r.add_event(j)
        check(wait_until(lambda: alice.pre_decrypt_dropped == 10), f"ten of seventy live gift wraps refused before "
              f"any check (got {alice.pre_decrypt_dropped})")
        clock[0] = 2.0
        _, real, _ = dm.wrap_dm_pair(SK_B, PK_A, "after the cap")
        r.add_event(real)
        check(wait_until(lambda: any(x["content"] == "after the cap" for x in
                                     alice.wait_for_events(0, scope="dm", limit=100)["events"])),
              "DMs flow again after the window")
    finally:
        alice.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# 12. undecryptable DM spam: counted in memory, no rows, no logs
# ---------------------------------------------------------------------------------------------------------------
def api(method, path, body=None, query=""):
    raw = None if body is None else json.dumps(body).encode("utf-8")
    st, j, _ = http_api.handle(method, path, query, raw)
    for s in SECRETS:
        check(s not in _json(j), "no secret key in an answer")
    return st, j


def test_dm_decrypt_fail_spam():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    try:
        with quiet_capture() as box:
            http_api.service().update_settings(relays=[r.url])
            st, _ = api("POST", "/api/chat/enable", {"enabled": True})
            check(st == 200, "enabled over HTTP")
            st, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_B.hex(), "passphrase": PASS})
            check(st == 200 and j["pubkey"] == PK_B, "bob imported over HTTP")
            bob = http_api.service()
            alice.enable()
            check(connected(bob, [r.url]) and connected(alice, [r.url]), "connected")
            wraps = []
            for i in range(50):
                _, for_carol, _ = dm.wrap_dm_pair(SK_A, PK_C, f"undecryptable {i}")
                eph = crypto.generate_secret_key()
                wraps.append(E.build_event(eph, K.KIND_GIFT_WRAP, for_carol["content"], [["p", PK_B]], NOW - 60))
            for w in wraps:
                r.add_event(w)
            check(wait_until(lambda: bob.dm_decrypt_failed == 50), f"fifty failures counted (got "
                  f"{bob.dm_decrypt_failed})")
            r.inject(wraps[0])
            r.inject(wraps[1])
            time.sleep(0.3)
            check(bob.dm_decrypt_failed == 50, "a replayed wrap is not counted twice")
            check(db_count(bob) == 0, f"no row stored for undecryptable wraps (got {db_count(bob)})")
            check(bob.unread_counts() == {"room": 0, "dm": 0} and bob.list_dm_threads() == [],
                  "no unread and no thread")
            alice.send_dm(PK_B, "real dm")
            check(wait_until(lambda: any(x["content"] == "real dm" for x in
                                         bob.wait_for_events(0, scope="dm", limit=100)["events"])),
                  "a real DM still arrives")
            check(db_count(bob) == 1 and bob.unread_counts()["dm"] == 1, "only the real DM is stored")
            st, j = api("GET", "/api/chat/status")
            check(st == 200 and j["dm_decrypt_failed"] == 50, "status exposes the counter")
            st, j = api("GET", "/api/chat/dms")
            check(st == 200 and j["decrypt_failed"] == 50 and [t["peer"] for t in j["threads"]] == [PK_A],
                  "dms exposes the counter")
            st, j = api("GET", "/api/chat/feed", query="cursor=0&wait=0&scope=dm")
            check(st == 200 and set(j) == {"cursor", "events", "profiles", "relays", "errors"}
                  and [e["content"] for e in j["events"]] == ["real dm"], "feed: unchanged keys, the real DM only")
    finally:
        http_api.shutdown()
        alice.shutdown()
        r.stop()
    check(box["out"].getvalue() == "" and box["err"].getvalue() == "", "nothing printed")
    check(chat_logs(box) == [], "nothing logged by the chat")
    check(not any(t in m for _, m in box["records"] for t in ("undecryptable", *SECRETS)), "no plaintext in logs")


# ---------------------------------------------------------------------------------------------------------------
# service settings and store migration
# ---------------------------------------------------------------------------------------------------------------
def test_settings_and_migration():
    d = make_tmp_dir("chat-room-mig-")
    (d / "settings.json").write_text(json.dumps({"channel_id": K.LEGACY_PLACEHOLDER_CHANNEL_ID}), encoding="utf-8")
    svc = ChatService(d)
    try:
        st = svc.store.load_settings()
        check("channel_id" not in st and [(r["id"], r["kind"], r["open"]) for r in st["rooms"]] == [(CH, "global", True)],
              "a legacy channel id migrates to the global room, open")
        check(svc.channel_id == CH and [r["id"] for r in svc.status()["rooms"]] == [CH], "service lists the global room")
        for bad in ({"channel_id": CH}, {"channel_id": "ab" * 32}):
            check(raises(lambda b=bad: svc.update_settings(**b), ValueError) is not None, f"{bad} is no setting any more")
        check(svc.status()["dm_decrypt_failed"] == 0, "status carries the decrypt-failure counter")
        svc.join_named_room("Other")
        subs = dict(svc._build_subscriptions("wss://relay.example"))
        sid = room_sub_id(OTHER.room_id)
        check(sid != ROOM_SUB and sid.startswith("room-") and subs[sid][0]["#e"] == [OTHER.room_id]
              and subs[ROOM_SUB][0]["#e"] == [CH], "a named room gets its own subscription beside the global room")
    finally:
        svc.shutdown()
    # an older database gains the outer columns
    old_dir = make_tmp_dir("chat-room-olddb-")
    conn = sqlite3.connect(str(old_dir / "chat.db"))
    conn.executescript("CREATE TABLE events (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE, "
                       "kind INTEGER NOT NULL, pubkey TEXT NOT NULL, created_at INTEGER NOT NULL, received_at INTEGER "
                       "NOT NULL, scope TEXT NOT NULL, peer TEXT NOT NULL DEFAULT '', reply_to TEXT, content TEXT NOT "
                       "NULL, tags_json TEXT NOT NULL, raw_json TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0);")
    conn.execute("INSERT INTO events (id, kind, pubkey, created_at, received_at, scope, content, tags_json, raw_json) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", ("44" * 32, 42, PK_A, NOW, NOW, "room", "old", "[]", "{}"))
    conn.commit()
    conn.close()
    svc = ChatService(old_dir)
    try:
        row = svc.store.get_event("44" * 32)
        check(row and row["content"] == "old" and set(row) == {"seq", "id", "kind", "pubkey", "created_at",
                                                               "received_at", "scope", "peer", "reply_to", "content",
                                                               "tags", "deleted", "edited_at"}
              and row["edited_at"] == 0, "old rows read (edited_at added by the migration)")
        check(svc.store.get_outer_ref("44" * 32) == ("", ""), "old rows carry no outer ref")
    finally:
        svc.shutdown()
    again = ChatStore(old_dir)
    try:
        check(again.latest_seq() == 1 and again.get_outer_ref("44" * 32) == ("", ""), "the migration is idempotent")
    finally:
        again.close()


if __name__ == "__main__":
    test_vectors()
    test_wrap_round_trip()
    test_unwrap_failures()
    test_auth_read_kinds()
    test_garbage_dropped()
    test_dedupe_and_flood()
    test_pre_decrypt_cap()
    test_deletion_paths()
    test_dm_flood_and_cap()
    test_dm_decrypt_fail_spam()
    test_settings_and_migration()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_room")
