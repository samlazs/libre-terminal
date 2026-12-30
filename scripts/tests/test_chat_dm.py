"""NIP-17 private direct messages (terminal/chat/dm.py and the DM parts of service.py / http_api.py), offline, against
the in-process fake relay of scripts/tests/nostr_fake_relay.py (ws://127.0.0.1 only; no outside network).

Covers: NIP-44 v2 seal + NIP-59 gift wrap round trips in both directions and the self-copy read back by a second
instance of the sender; kind-10050 inbox relay discovery and routing (recipient copy to the recipient's inbox relay,
self-copy to the sender's own inbox relay); randomized created_at (up to two days back) surviving a stop and restart
through the 48 h + 10 min resume overlap; decrypt failures counted in memory (no row) without any log output; NIP-59
rejections (spoofed sender, signed rumor, tagged seal, wrong kinds, NIP-04 kind 4); DM threads, unread counts and read
marks; the HTTP routes (send with hex and npub peers, dms with the decrypt-failure count, read, feed); no leaked
threads.
"""

import base64
import contextlib
import hashlib
import io
import json
import logging
import os
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)

from chat import constants as K  # noqa: E402
from chat import crypto  # noqa: E402
from chat import dm  # noqa: E402
from chat import events as E  # noqa: E402
from chat import http_api  # noqa: E402
from chat.service import DM_RELAYS_SUB, DM_SUB, ChatService  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"dm test key alice").digest()
SK_B = hashlib.sha256(b"dm test key bob").digest()
SK_C = hashlib.sha256(b"dm test key carol").digest()
SK_M = hashlib.sha256(b"dm test key mallory").digest()
PK_A = crypto.get_public_key(SK_A).hex()
PK_B = crypto.get_public_key(SK_B).hex()
PK_C = crypto.get_public_key(SK_C).hex()
PK_M = crypto.get_public_key(SK_M).hex()
NOW = int(time.time())
SECRETS = [SK_A.hex(), SK_B.hex(), SK_C.hex(), SK_M.hex()]


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def make_service(relays, dm_relays=(), sk=None):
    d = make_tmp_dir("chat-dm-")
    svc = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], dm_relays=[r.url for r in dm_relays])
    if sk is not None:
        svc.import_identity(sk.hex(), None if os.name == "nt" else "test passphrase")
    return svc, d


def dm_rows(svc, peer=""):
    return svc.wait_for_events(cursor=0, scope="dm", peer=peer, limit=1000)["events"]


def dm_by_content(svc, text):
    return next((r for r in dm_rows(svc) if r["content"] == text), None)


def connected(svc, urls, timeout=8.0):
    """Every relay in urls connected and past EOSE on all of its subscriptions."""
    def ok():
        h = {x["url"]: x for x in svc.relay_health()}
        return all(h.get(u, {}).get("connected") and h.get(u, {}).get("eose") for u in urls)
    return wait_until(ok, timeout)


def last_req(relay, sub_id):
    return next((r for r in reversed(relay.reqs) if r[0] == sub_id), None)


def wraps_on(relay, p):
    return [e for e in relay.received_events
            if e.get("kind") == K.KIND_GIFT_WRAP and any(t[:2] == ["p", p] for t in e.get("tags", []))]


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def rumor_of(sk, recipient, content, *, created_at=None, pubkey=None, kind=K.KIND_DM, sign=False):
    """A rumor as an attacker might craft it: any claimed pubkey, any kind, optionally carrying a signature."""
    pub = pubkey or crypto.get_public_key(sk).hex()
    ts = created_at or NOW - 30
    tags = [["p", recipient, ""]]
    eid = crypto.compute_event_id(pub, ts, kind, tags, content)
    r = {"id": eid, "pubkey": pub, "created_at": ts, "kind": kind, "tags": tags, "content": content}
    if sign:
        r["sig"] = crypto.schnorr_sign(bytes.fromhex(eid), sk).hex()
    return r


def conv_of(sk, pubkey_hex, std=False):
    """The Libre Terminal DM conversation key, or (std) the plain NIP-44 one every other NIP-17 app uses."""
    if std:
        return crypto.nip44_conversation_key(sk, bytes.fromhex(pubkey_hex))
    return dm.dm_conversation_key(sk, pubkey_hex)


def seal_of(sk, rumor, recipient, *, kind=K.KIND_SEAL, tags=None, std=False):
    conv = conv_of(sk, recipient, std)
    return E.build_event(sk, kind, crypto.nip44_encrypt(_json(rumor), conv), tags or [], created_at=NOW - 40)


def wrap_of(seal, encrypt_to, *, p=None, eph=None, tamper=False, std=False):
    eph = eph or crypto.generate_secret_key()
    conv = conv_of(eph, encrypt_to, std)
    payload = crypto.nip44_encrypt(_json(seal), conv)
    if tamper:                                         # flip one bit of the MAC
        raw = bytearray(base64.b64decode(payload))
        raw[-1] ^= 0x01
        payload = base64.b64encode(bytes(raw)).decode("ascii")
    return E.build_event(eph, K.KIND_GIFT_WRAP, payload, [["p", p or encrypt_to]], created_at=NOW - 50)


def placeholders(svc):
    return [x for x in dm_rows(svc) if x["kind"] == K.KIND_GIFT_WRAP]


def raises(fn, exc):
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------------------------------------------
# library: rumor, seal, wrap, unwrap
# ---------------------------------------------------------------------------------------------------------------
def test_library():
    samples = [dm.randomized_timestamp(NOW) for _ in range(300)]
    check(all(NOW - 172800 <= s <= NOW for s in samples), "randomized created_at within 0..48 h back")
    check(len(set(samples)) > 250, "randomized created_at varies")
    check(abs(dm.randomized_timestamp() - (int(time.time()) - 86400)) <= 86401, "randomized_timestamp defaults to now")

    rumor = dm.build_rumor(PK_A, PK_B, "hello bob", relay="wss://inbox.example", created_at=NOW - 5)
    check(set(rumor) == {"id", "pubkey", "created_at", "kind", "tags", "content"} and "sig" not in rumor,
          "rumor is unsigned")
    check(rumor["kind"] == 14 and rumor["tags"][0] == ["p", PK_B, "wss://inbox.example"], "rumor kind 14 + p tag first")
    check(rumor["id"] == crypto.compute_event_id(PK_A, NOW - 5, 14, rumor["tags"], "hello bob"), "rumor id is NIP-01")
    reply = dm.build_rumor(PK_A, PK_B, "re", reply_to="ab" * 32, extra_tags=[["lt-card", "d", "c"]])
    check(reply["tags"] == [["p", PK_B, ""], ["e", "ab" * 32, "", "reply"], ["lt-card", "d", "c"]], "reply + extra tags")
    check(not any(t[0] == "client" for t in reply["tags"]), "no client tag")
    check(raises(lambda: dm.build_rumor(PK_A, PK_B, "x" * 2001), ValueError) is not None, "content over 2000 bytes refused")
    check(raises(lambda: dm.build_rumor(PK_A, PK_B, "é" * 1001), ValueError) is not None, "limit counts UTF-8 bytes")
    check(raises(lambda: dm.build_rumor(PK_A, "zz", "hi"), ValueError) is not None, "bad recipient refused")
    check(raises(lambda: dm.build_rumor(PK_A, PK_B, "hi", extra_tags=[["client", "x"]]), ValueError) is not None,
          "client tag refused")

    r, to_b, to_a = dm.wrap_dm_pair(SK_A, PK_B, "secret plans", reply_to="cd" * 32, now=NOW)
    for w, who in ((to_b, PK_B), (to_a, PK_A)):
        check(E.validate_event(w)[0] and w["kind"] == 1059 and w["tags"] == [["p", who]], "wrap signed, kind 1059, p tag")
        check(w["pubkey"] not in (PK_A, PK_B), "wrap signed by an ephemeral key")
        check(NOW - 172800 <= w["created_at"] <= NOW, "wrap created_at randomized")
        check("secret plans" not in _json(w), "no plaintext in the wrap")
    check(to_b["pubkey"] != to_a["pubkey"], "fresh ephemeral key per wrap")
    got = dm.unwrap_dm(SK_B, to_b)
    check(got["rumor"] == r and got["peer"] == PK_A and got["reply_to"] == "cd" * 32, "recipient unwraps the rumor")
    check(got["seal_pubkey"] == PK_A and got["wrap_id"] == to_b["id"], "seal pubkey and wrap id returned")
    mine = dm.unwrap_dm(SK_A, to_a)
    check(mine["rumor"]["id"] == r["id"] and mine["peer"] == PK_B, "self-copy unwraps to the recipient thread")
    note = dm.wrap_dm(SK_A, PK_A, dm.build_rumor(PK_A, PK_A, "note to self"))
    check(dm.unwrap_dm(SK_A, note)["peer"] == PK_A, "note to self -> own thread")
    check(raises(lambda: dm.wrap_dm(SK_A, PK_B, dm.build_rumor(PK_C, PK_B, "x")), ValueError) is not None,
          "wrap refuses a rumor of another author")

    # decryption failures: wrong key, tampered MAC
    e = raises(lambda: dm.unwrap_dm(SK_C, wrap_of(seal_of(SK_A, r, PK_B), PK_B, p=PK_C)), dm.DMDecryptError)
    check(e is not None, "wrap for someone else (wrong key) -> DMDecryptError")
    check(isinstance(e, ValueError) and not any(s in str(e) for s in SECRETS + ["secret plans"]), "error carries no secret")
    check(raises(lambda: dm.unwrap_dm(SK_B, wrap_of(seal_of(SK_A, r, PK_B), PK_B, tamper=True)), dm.DMDecryptError)
          is not None, "tampered MAC -> DMDecryptError")
    check(raises(lambda: dm.unwrap_dm(SK_B, wrap_of(seal_of(SK_A, r, PK_C), PK_B)), dm.DMDecryptError) is not None,
          "seal encrypted to another key -> DMDecryptError")

    # NIP-59 structural rejections
    def invalid(wrap, what):
        err = raises(lambda: dm.unwrap_dm(SK_B, wrap), dm.DMInvalidError)
        check(err is not None and not any(s in str(err) for s in SECRETS), what)

    spoof = rumor_of(SK_M, PK_B, "I am carol", pubkey=PK_C)
    invalid(wrap_of(seal_of(SK_M, spoof, PK_B), PK_B), "rumor.pubkey != seal.pubkey -> invalid")
    invalid(wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "signed", sign=True), PK_B), PK_B), "signed rumor -> invalid")
    invalid(wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "t"), PK_B, tags=[["p", PK_B]]), PK_B), "tagged seal -> invalid")
    invalid(wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "k"), PK_B, kind=14), PK_B), "seal kind 14 -> invalid")
    invalid(wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "k", kind=1), PK_B), PK_B), "rumor kind 1 -> invalid")
    invalid(wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "x" * 2001), PK_B), PK_B), "rumor over 2000 bytes -> invalid")
    bad_id = dict(rumor_of(SK_A, PK_B, "id"), id="00" * 32)
    invalid(wrap_of(seal_of(SK_A, bad_id, PK_B), PK_B), "rumor id mismatch -> invalid")
    invalid(wrap_of(seal_of(SK_A, "not an event", PK_B), PK_B), "seal of a non-object rumor -> invalid")
    invalid(dict(to_b, sig="00" * 64), "bad wrap signature -> invalid")
    invalid(wrap_of(seal_of(SK_A, r, PK_B), PK_B, p=PK_C), "wrap not addressed to me -> invalid")
    good_seal = seal_of(SK_A, r, PK_B)
    invalid(wrap_of(dict(good_seal, sig="00" * 64), PK_B), "bad seal signature -> invalid")
    nip04 = E.build_event(SK_A, 4, "abc?iv=def", [["p", PK_B]], created_at=NOW - 5)
    invalid(nip04, "NIP-04 kind 4 is not a gift wrap")

    # D4: both layers use the Libre Terminal key (the NIP-44 key mixed with the public room seed)
    plain = crypto.nip44_conversation_key(SK_A, bytes.fromhex(PK_B))
    lt = dm.dm_conversation_key(SK_A, PK_B)
    want = crypto.hkdf_expand(crypto.hkdf_extract(bytes.fromhex(K.ROOM_SEED), plain), b"libre-terminal/dm/v1", 32)
    check(lt == want and lt != plain and len(lt) == 32, "DM key = HKDF(ROOM_SEED, NIP-44 key, libre-terminal/dm/v1)")
    check(dm.dm_conversation_key(SK_B, PK_A) == lt, "the DM key is symmetric")
    check(raises(lambda: crypto.nip44_decrypt(to_b["content"], crypto.nip44_conversation_key(SK_B, bytes.fromhex(
        to_b["pubkey"]))), Exception) is not None, "a plain NIP-44 reader cannot open a Libre Terminal wrap")
    seal = json.loads(crypto.nip44_decrypt(to_b["content"], dm.dm_conversation_key(SK_B, to_b["pubkey"])))
    check(seal["kind"] == 13 and seal["pubkey"] == PK_A, "the wrap opens with the Libre Terminal key")
    check(raises(lambda: crypto.nip44_decrypt(seal["content"], crypto.nip44_conversation_key(SK_B, bytes.fromhex(PK_A))),
                 Exception) is not None, "nor the seal with the plain NIP-44 key")
    std_rumor = rumor_of(SK_A, PK_B, "from another app")
    std_wrap = wrap_of(seal_of(SK_A, std_rumor, PK_B, std=True), PK_B, std=True)
    e = raises(lambda: dm.unwrap_dm(SK_B, std_wrap), dm.DMDecryptError)
    check(e is not None and "from another app" not in str(e), "a standard NIP-17 wrap (plain NIP-44) -> DMDecryptError")
    check(raises(lambda: dm.unwrap_dm(SK_B, wrap_of(seal_of(SK_A, std_rumor, PK_B, std=True), PK_B)),
                 dm.DMDecryptError) is not None, "a Libre Terminal wrap around a standard seal -> DMDecryptError")
    check(raises(lambda: dm.unwrap_dm(SK_B, wrap_of(seal_of(SK_A, std_rumor, PK_B), PK_B, std=True)),
                 dm.DMDecryptError) is not None, "a standard wrap around a Libre Terminal seal -> DMDecryptError")


# ---------------------------------------------------------------------------------------------------------------
# round trip through a relay, self-copy on a second instance
# ---------------------------------------------------------------------------------------------------------------
def test_round_trip():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    bob, _ = make_service([r], sk=SK_B)
    alice2 = None
    try:
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "both connected past EOSE")
        req = last_req(r, DM_SUB)
        check(req is not None and req[1] == [{"kinds": [1059], "#p": [req[1][0]["#p"][0]], "limit": 500}]
              and req[1][0]["#p"][0] in (PK_A, PK_B), "DM REQ: kind 1059 addressed to me, limit 500, no since")
        rel = last_req(r, DM_RELAYS_SUB)
        check(rel is not None and rel[1][0]["kinds"] == [10050] and rel[1][0]["limit"] == 5, "own kind-10050 REQ")

        res = alice.send_dm(PK_B, "hi bob")
        check(set(res) >= {"id", "event", "seq", "relays", "self_relays", "has_inbox"} and res["has_inbox"] is False,
              "send_dm answer shape (no inbox relays -> pool relays)")
        check(res["event"]["kind"] == 14 and "sig" not in res["event"], "the stored event is the rumor")
        check(res["relays"].get(r.url, {}).get("status") == "ok" and res["self_relays"].get(r.url, {}).get("status") == "ok",
              "recipient copy and self-copy acknowledged")
        check(len(wraps_on(r, PK_B)) == 1 and len(wraps_on(r, PK_A)) == 1, "one wrap each for bob and alice")
        got = wait_until(lambda: dm_by_content(bob, "hi bob"))
        check(got and got["peer"] == PK_A and got["pubkey"] == PK_A and got["kind"] == 14 and got["id"] == res["id"],
              "bob decrypts alice's message into the alice thread")
        mine = dm_by_content(alice, "hi bob")
        check(mine and mine["peer"] == PK_B and mine["seq"] == res["seq"], "alice stores her own message locally")

        back = bob.send_dm(PK_A, "hi alice", reply_to=res["id"])
        got = wait_until(lambda: dm_by_content(alice, "hi alice"))
        check(got and got["peer"] == PK_B and got["reply_to"] == res["id"], "reply reaches alice with its reply link")
        time.sleep(0.3)
        check(len([x for x in dm_rows(alice) if x["id"] == back["id"]]) == 1, "no duplicate rows")
        check(len([x for x in dm_rows(alice) if x["id"] == res["id"]]) == 1, "own self-copy echo not duplicated")

        # a second instance of alice reads her self-copy and bob's answer from the relay
        alice2, _ = make_service([r], sk=SK_A)
        alice2.enable()
        rows = wait_until(lambda: len(dm_rows(alice2)) >= 2 and dm_rows(alice2))
        by = {x["content"]: x for x in rows or []}
        check("hi bob" in by and by["hi bob"]["peer"] == PK_B and by["hi bob"]["pubkey"] == PK_A,
              "self-copy decrypted by a second instance into the bob thread")
        check("hi alice" in by and by["hi alice"]["peer"] == PK_B, "bob's answer on the second instance")
        check(len(rows) == 2, "exactly the two messages")
        check(alice.dropped == 0 and bob.dropped == 0, "nothing dropped on a clean round trip")
    finally:
        for s in (alice, bob, alice2):
            if s is not None:
                s.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# kind-10050 inbox relays
# ---------------------------------------------------------------------------------------------------------------
def test_inbox_relays():
    shared, inbox_b, inbox_a = FakeRelay().start(), FakeRelay().start(), FakeRelay().start()
    bob, _ = make_service([shared], dm_relays=[inbox_b], sk=SK_B)
    alice, _ = make_service([shared], dm_relays=[inbox_a], sk=SK_A)
    try:
        bob.enable()
        alice.enable()
        check(connected(bob, [shared.url, inbox_b.url]), "bob connected to the shared relay and his inbox")
        check(connected(alice, [shared.url, inbox_a.url]), "alice connected to the shared relay and her inbox")
        check(last_req(inbox_b, "room") is None and last_req(inbox_b, DM_SUB) is not None,
              "an inbox-only relay carries the DM subscriptions, not the room")
        pub = bob.publish_dm_relays()
        check(pub["event"]["kind"] == 10050 and pub["event"]["tags"] == [["relay", inbox_b.url]], "kind 10050 built")
        check(wait_until(lambda: any(e.get("kind") == 10050 for e in shared.events)),
              "bob's inbox list reached the shared relay")
        check(bob.get_peer_dm_relays(PK_B) == [inbox_b.url], "own inbox list cached")

        res = alice.send_dm(PK_B, "to your inbox")
        check(res["has_inbox"] is True, "alice discovered bob's inbox relay")
        check(alice.get_peer_dm_relays(PK_B) == [inbox_b.url], "discovered inbox cached")
        check(len(wraps_on(inbox_b, PK_B)) == 1, "bob's copy delivered to his inbox relay")
        check(wraps_on(shared, PK_B) == [] and wraps_on(inbox_a, PK_B) == [], "bob's copy only on his inbox relay")
        check(len(wraps_on(inbox_a, PK_A)) == 1, "alice's self-copy on her own inbox relay")
        check(wraps_on(shared, PK_A) == [] and wraps_on(inbox_b, PK_A) == [], "self-copy only on alice's inbox")
        check(res["relays"].get(inbox_b.url, {}).get("status") == "ok", "short-lived publish acknowledged")
        check(inbox_b.url not in alice._pool.relays(), "bob's inbox was never added to alice's pool")
        got = wait_until(lambda: dm_by_content(bob, "to your inbox"))
        check(got and got["peer"] == PK_A, "bob reads the message from his inbox relay")
        threads = alice.list_dm_threads()
        check(threads and threads[0]["peer"] == PK_B and threads[0]["has_inbox"] is True, "thread shows the inbox")
        n = len(wraps_on(inbox_b, PK_B))
        alice.send_dm(PK_B, "second")
        check(len(wraps_on(inbox_b, PK_B)) == n + 1, "cached inbox reused for the next message")
    finally:
        alice.shutdown()
        bob.shutdown()
        for r in (shared, inbox_b, inbox_a):
            r.stop()


# ---------------------------------------------------------------------------------------------------------------
# randomized created_at across stop and restart
# ---------------------------------------------------------------------------------------------------------------
def test_restart_resume():
    r = FakeRelay().start()
    real = dm.randomized_timestamp

    def wrap_at(text, ts):
        dm.randomized_timestamp = lambda now=None: ts
        try:
            return dm.wrap_dm(SK_A, PK_B, dm.build_rumor(PK_A, PK_B, text, created_at=NOW - 20))
        finally:
            dm.randomized_timestamp = real

    first = [wrap_at(f"before {i}", NOW - 50 + i) for i in range(3)]
    for w in first:
        r.add_event(w)
    bob, d = make_service([r], sk=SK_B)
    try:
        bob.enable()
        check(wait_until(lambda: len(dm_rows(bob)) == 3) and connected(bob, [r.url]), "initial DMs received")
        check(wait_until(lambda: bob.store.get_cursor(r.url, DM_SUB) == NOW - 48), "DM cursor = newest wrap after EOSE")
    finally:
        bob.shutdown()
    # while bob is away: wraps dated far before the cursor (randomized up to two days back)
    away = [wrap_at("away 1", NOW - 100000), wrap_at("away 2", NOW - 172000), wrap_at("away 3", NOW - 700)]
    for w in away:
        r.add_event(w)
    bob2 = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    try:
        bob2.unlock_identity(None if os.name == "nt" else "test passphrase")
        bob2.enable()
        check(connected(bob2, [r.url]), "restarted and past EOSE")
        req = last_req(r, DM_SUB)
        check(req[1][0].get("since") == NOW - 48 - K.DM_RESUME_OVERLAP_SEC == NOW - 48 - 173400,
              "restart REQ resumes 48 h + 10 min before the cursor")
        rows = wait_until(lambda: len(dm_rows(bob2)) >= 6 and dm_rows(bob2))
        time.sleep(0.3)
        rows = dm_rows(bob2)
        texts = sorted(x["content"] for x in rows)
        check(texts == sorted([f"before {i}" for i in range(3)] + ["away 1", "away 2", "away 3"]),
              f"no loss across the restart (got {texts})")
        check(len({x["id"] for x in rows}) == len(rows) == 6, "no duplicates across the restart")
        live = wrap_at("live", NOW - 150000)
        r.add_event(live)
        check(wait_until(lambda: dm_by_content(bob2, "live")), "a live wrap dated two days back is still stored")
    finally:
        bob2.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# decrypt failures and NIP-59 rejections inside the service
# ---------------------------------------------------------------------------------------------------------------
def test_service_failures_and_rejections():
    r = FakeRelay().start()
    bob, _ = make_service([r], sk=SK_B)
    out, err = io.StringIO(), io.StringIO()
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append((record.name, record.getMessage()))

    grab = Grab(level=logging.DEBUG)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(grab)
    root.setLevel(logging.DEBUG)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            bob.enable()
            check(connected(bob, [r.url]), "bob connected")
            good = rumor_of(SK_A, PK_B, "readable")
            wrong_key = wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_C, "for carol only"), PK_C), PK_C, p=PK_B)
            tampered = wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "tampered text"), PK_B), PK_B, tamper=True)
            r.add_event(wrong_key)
            r.add_event(tampered)
            check(wait_until(lambda: bob.dm_decrypt_failed == 2), "decrypt failures counted")
            check(placeholders(bob) == [] and bob.store.get_event(wrong_key["id"]) is None
                  and bob.store.get_event(tampered["id"]) is None, "no placeholder row stored")
            r.inject(wrong_key)
            time.sleep(0.2)
            check(bob.dm_decrypt_failed == 2 and bob.status()["dm_decrypt_failed"] == 2, "a replay is not counted twice")
            dropped0 = bob.dropped
            attacks = [
                wrap_of(seal_of(SK_M, rumor_of(SK_M, PK_B, "spoofed carol", pubkey=PK_C), PK_B), PK_B),
                wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "signed rumor", sign=True), PK_B), PK_B),
                wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "tagged seal"), PK_B, tags=[["p", PK_B]]), PK_B),
                wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "seal kind"), PK_B, kind=1), PK_B),
                wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_B, "rumor kind", kind=1), PK_B), PK_B),
            ]
            for a in attacks:
                r.add_event(a)
            nip04 = E.build_event(SK_A, 4, "abc?iv=def", [["p", PK_B]], created_at=NOW - 5)
            r.inject(nip04)
            check(wait_until(lambda: bob.dropped >= dropped0 + len(attacks) + 1), "every attack dropped")
            r.add_event(wrap_of(seal_of(SK_A, good, PK_B), PK_B))
            got = wait_until(lambda: dm_by_content(bob, "readable"))
            check(got and got["peer"] == PK_A, "the feed continues after failures and attacks")
            rows = bob.wait_for_events(0, scope="dm", limit=1000)["events"]
            contents = {x["content"] for x in rows}
            check(not contents & {"spoofed carol", "signed rumor", "tagged seal", "seal kind", "rumor kind",
                                  "for carol only", "tampered text"}, "no rejected or undecryptable text stored")
            check(all(x["peer"] != PK_C for x in rows), "no spoofed carol thread")
            check(bob.store.get_event(nip04["id"]) is None, "NIP-04 kind 4 ignored")
            check(len(rows) == 1, "only the readable message is stored")
            check(bob.errors == 0, "no internal errors")
    finally:
        root.removeHandler(grab)
        root.setLevel(old_level)
        bob.shutdown()
        r.stop()
    check(out.getvalue() == "" and err.getvalue() == "", "nothing printed")
    check([m for n, m in records if not n.startswith("websockets")] == [], "nothing logged by the chat")
    check(not any(t in m for _, m in records for t in ("tampered text", "for carol only", *SECRETS)),
          "no plaintext or key in any log record")


# ---------------------------------------------------------------------------------------------------------------
# threads, unread counts, read marks, HTTP routes
# ---------------------------------------------------------------------------------------------------------------
def api(method, path, body=None, query=""):
    raw = None if body is None else json.dumps(body).encode("utf-8")
    st, j, _ = http_api.handle(method, path, query, raw)
    for s in SECRETS:
        check(s not in _json(j), "no secret key in an answer")
    return st, j


def test_threads_unread_http():
    r = FakeRelay().start()
    alice, _ = make_service([r], sk=SK_A)
    carol, _ = make_service([r], sk=SK_C)
    try:
        http_api.service().update_settings(relays=[r.url])      # never the default public relays
        st, j = api("POST", "/api/chat/enable", {"enabled": True})
        check(st == 200, f"enable over HTTP (got {st} {j})")
        st, j = api("POST", "/api/chat/settings", {"relays": [r.url]})
        check(st == 200, "relays set over HTTP")
        st, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_B.hex(),
                                                   "passphrase": None if os.name == "nt" else "test passphrase"})
        check(st == 200 and j["pubkey"] == PK_B, f"bob imported over HTTP (got {st} {j})")
        bob = http_api.service()
        alice.enable()
        carol.enable()
        check(connected(bob, [r.url]) and connected(alice, [r.url]) and connected(carol, [r.url]), "all connected")
        check(wait_until(lambda: last_req(r, DM_SUB) is not None and any(
            q[0] == DM_SUB and q[1][0]["#p"] == [PK_B] for q in r.reqs)), "unlocking starts the DM subscription at once")

        st, j = api("GET", "/api/chat/status")
        check(st == 200 and j["unread"] == {"room": 0, "dm": 0}, f"no unread yet (got {j.get('unread')})")
        a1 = alice.send_dm(PK_B, "one")
        alice.send_dm(PK_B, "two")
        carol.send_dm(PK_B, "from carol")
        check(wait_until(lambda: len([x for x in dm_rows(bob) if x["kind"] == 14]) == 3), "bob received three DMs")
        check(bob.unread_counts() == {"room": 0, "dm": 3}, f"three unread DMs (got {bob.unread_counts()})")
        st, j = api("GET", "/api/chat/status")
        check(j["unread"] == {"room": 0, "dm": 3}, "status carries the unread counts")
        alice.send_room_message("room hello")
        check(wait_until(lambda: bob.unread_counts()["room"] == 1), "a room message is unread")

        st, j = api("GET", "/api/chat/dms")
        threads = j["threads"]
        check(st == 200 and sorted(t["peer"] for t in threads) == sorted([PK_A, PK_C]), f"two threads (got {threads})")
        by = {t["peer"]: t for t in threads}
        check(by[PK_A]["unread"] == 2 and by[PK_C]["unread"] == 1, "per-thread unread counts")
        check(by[PK_A]["npub"] == crypto.nip19_encode("npub", PK_A) and by[PK_A]["has_inbox"] is False, "thread fields")
        check(all(threads[i]["last_ts"] >= threads[i + 1]["last_ts"] for i in range(len(threads) - 1)),
              "threads newest first")
        check(bob.list_dm_threads() == threads, "HTTP threads = service threads")

        # replies over HTTP, hex and npub peers; own messages are never unread
        st, j = api("POST", "/api/chat/send", {"scope": "dm", "peer": PK_A, "content": "hex reply", "reply_to": a1["id"]})
        check(st == 200 and E.is_hex64(j["id"]) and j["relays"].get(r.url) == "ok", f"DM over HTTP to a hex peer ({st} {j})")
        got = wait_until(lambda: dm_by_content(alice, "hex reply"))
        check(got and got["peer"] == PK_B and got["reply_to"] == a1["id"], "alice got the hex-addressed reply")
        st, j = api("POST", "/api/chat/send", {"scope": "dm", "peer": crypto.nip19_encode("npub", PK_C),
                                               "content": "npub reply"})
        check(st == 200, f"DM over HTTP to an npub peer ({st} {j})")
        check(wait_until(lambda: dm_by_content(carol, "npub reply")), "carol got the npub-addressed reply")
        check(bob.unread_counts()["dm"] == 3, "own messages are not unread")
        for bad in ({"scope": "dm", "peer": "zz", "content": "x"}, {"scope": "dm", "peer": "npub1qqqq", "content": "x"},
                    {"scope": "dm", "peer": crypto.nip19_encode("note", bytes.fromhex(PK_A)), "content": "x"},
                    {"scope": "dm", "content": "x"}):
            st, j = api("POST", "/api/chat/send", bad)
            check(st == 400 and j["code"] == "invalid_message", f"bad DM peer {str(bad)[:50]} -> 400 (got {st} {j})")

        # read marks
        api("GET", "/api/chat/feed", query="cursor=0&scope=all")           # a page shows them, then marks them read
        st, j = api("POST", "/api/chat/read", {"scope": "dm", "peer": PK_A})
        check(st == 200 and j["ok"] is True and j["unread"] == {"room": 1, "dm": 1}, f"alice thread read (got {st} {j})")
        st, j = api("POST", "/api/chat/read", {"scope": "room"})
        check(st == 200 and j["unread"] == {"room": 0, "dm": 1}, "room read")
        carol_rows = [x for x in dm_rows(bob, PK_C) if x["pubkey"] == PK_C]
        st, j = api("POST", "/api/chat/read", {"scope": "dm", "peer": crypto.nip19_encode("npub", PK_C),
                                               "seq": carol_rows[-1]["seq"] - 1})
        check(st == 200 and j["unread"]["dm"] == 1, "a watermark before the message keeps it unread")
        st, j = api("POST", "/api/chat/read", {"scope": "dm", "peer": PK_C, "seq": carol_rows[-1]["seq"]})
        check(st == 200 and j["unread"] == {"room": 0, "dm": 0}, "explicit seq marks it read")
        st, j = api("POST", "/api/chat/read", {"scope": "dm", "peer": PK_C, "seq": 1})
        check(st == 200 and j["unread"]["dm"] == 0, "a read mark never moves back")
        for bad in ({"scope": "everything"}, {"scope": "dm"}, {"scope": "dm", "peer": "zz"},
                    {"scope": "room", "seq": -1}, {"scope": "room", "seq": "5"}, {"scope": "room", "seq": True}):
            st, j = api("POST", "/api/chat/read", bad)
            check(st == 400 and j["code"] == "bad_request", f"bad read {bad} -> 400 (got {st} {j})")
        st, j = api("GET", "/api/chat/read")
        check(st == 405, "GET on the read route -> 405")
        alice.send_dm(PK_B, "three")
        check(wait_until(lambda: bob.unread_counts()["dm"] == 1), "a new message is unread again")
        check({t["peer"]: t["unread"] for t in bob.list_dm_threads()} == {PK_A: 1, PK_C: 0}, "thread unread after read")

        # decrypt failures through the HTTP feed
        bad = wrap_of(seal_of(SK_A, rumor_of(SK_A, PK_C, "x"), PK_C), PK_C, p=PK_B)
        r.add_event(bad)
        check(wait_until(lambda: bob.dm_decrypt_failed == 1), "decrypt failure counted")
        check(bob.store.get_event(bad["id"]) is None, "no placeholder row")
        st, j = api("GET", "/api/chat/feed", query="cursor=0&wait=0&scope=dm")
        check(st == 200 and set(j) == {"cursor", "events", "profiles", "relays", "errors"}, "feed keys unchanged")
        check(not [e for e in j["events"] if e.get("decrypt_failed") or e["kind"] != 14], "the feed carries messages only")
        st, j = api("GET", "/api/chat/dms")
        check(st == 200 and j["decrypt_failed"] == 1, "dms carries the decrypt-failure count")
        st, j = api("GET", "/api/chat/status")
        check(st == 200 and j["dm_decrypt_failed"] == 1, "status carries the decrypt-failure count")
        check(bob.unread_counts()["dm"] == 1 and all(t["peer"] for t in bob.list_dm_threads()),
              "failures are neither unread nor a thread")
        st, j = api("GET", "/api/chat/feed", query=f"cursor=0&wait=0&scope=dm&peer={PK_A}")
        check(st == 200 and {e["content"] for e in j["events"]} >= {"one", "two", "hex reply", "three"}, "per-thread feed")
    finally:
        http_api.shutdown()
        alice.shutdown()
        carol.shutdown()
        r.stop()


def test_send_dm_guards():
    svc, _ = make_service([])
    try:
        check(raises(lambda: svc.send_dm(PK_B, "x"), ValueError) is not None, "no identity -> ValueError")
        svc.import_identity(SK_A.hex(), None if os.name == "nt" else "test passphrase")
        e = raises(lambda: svc.send_dm(PK_B, "x"), ValueError)
        check(e is not None and str(e) == "chat is not enabled", "chat off -> ValueError")
        check(raises(lambda: svc.send_dm("zz", "x"), ValueError) is not None, "bad peer -> ValueError")
        check(svc.list_dm_threads() == [] and svc.unread_counts() == {"room": 0, "dm": 0}, "empty store")
        check(raises(lambda: svc.mark_read("dm", "zz"), ValueError) is not None, "mark_read checks the peer")
        subs = dict(svc._build_subscriptions("wss://relay.example"))
        check(subs[DM_SUB] == [{"kinds": [1059], "#p": [PK_A], "limit": 500}], "DM filter once unlocked")
        check(subs[DM_RELAYS_SUB] == [{"kinds": [10050], "authors": [PK_A], "limit": 5}], "inbox-list filter")
        svc.store.update_cursor("wss://relay.example", DM_SUB, NOW - 1000)
        subs = dict(svc._build_subscriptions("wss://relay.example"))
        check(subs[DM_SUB][0]["since"] == NOW - 1000 - 173400, "DM resume = cursor - 173400")
    finally:
        svc.shutdown()
    locked = ChatService(make_tmp_dir("chat-dm-"))
    try:
        check(DM_SUB not in dict(locked._build_subscriptions("wss://relay.example")), "no DM REQ while locked")
    finally:
        locked.shutdown()


def test_inbox_external_auth():
    shared = FakeRelay().start()
    inbox_err = FakeRelay(auth_required="write", auth_msg="ERROR: auth-required: inbox auth").start()
    inbox_spoof = FakeRelay(auth_required="write", auth_msg="blocked: auth-required: spoof").start()
    shared.add_event(E.build_dm_relays(SK_B, [inbox_err.url]))
    shared.add_event(E.build_dm_relays(SK_C, [inbox_spoof.url]))
    alice, _ = make_service([shared], sk=SK_A)
    try:
        alice.enable()
        check(connected(alice, [shared.url]), "connected")
        res = alice.send_dm(PK_B, "to auth inbox")
        check(res["relays"].get(inbox_err.url, {}).get("status") == "ok",
              "external inbox publish retries after ERROR: auth-required:")
        check([e["pubkey"] for e in inbox_err.auth_events] == [PK_A], "one AUTH sent to external inbox")

        res2 = alice.send_dm(PK_C, "to spoof inbox")
        check(res2["relays"].get(inbox_spoof.url, {}).get("status") == "rejected",
              "spoofed external inbox stays rejected")
        check(inbox_spoof.auth_events == [], "spoofed substring on external inbox never sends AUTH")
    finally:
        alice.shutdown()
        for r in (shared, inbox_err, inbox_spoof):
            r.stop()


if __name__ == "__main__":
    test_library()
    test_round_trip()
    test_inbox_relays()
    test_restart_resume()
    test_service_failures_and_rejections()
    test_threads_unread_http()
    test_send_dm_guards()
    test_inbox_external_auth()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_dm")
