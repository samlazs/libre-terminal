"""Chat moderation (terminal/chat/moderation.py and its hooks in service.py / http_api.py), offline, against the
in-process fake relay of scripts/tests/nostr_fake_relay.py (ws://127.0.0.1 only; no outside network).

Covers: personal mutes (user, message, word) hiding room rows and unread counts without deleting anything, kept local
(no kind 10000 published or read, no kind-10000 subscription); there is no moderator: kind 43 / 44 / 10000 from
anyone, wrapped in the room or in clear text, are dropped and hide nothing, and moderator mutes left by an earlier
version are purged; a personal mute hides a user's DMs; wrapped kind-5 deletions honoured only from the author; the
outgoing room rate limit over HTTP; the incoming flood cap; the NIP-13 proof-of-work filter on the room wrap with its
committed target; honest relay health with one relay down; no leaked threads.
"""

import hashlib
import json
import os
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import crypto, dm, moderation  # noqa: E402
from chat import events as E  # noqa: E402
from chat import room as R  # noqa: E402
from chat.service import DM_RELAYS_SUB, DM_SUB, ROOM_SUB, ChatService  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())


def key(name):
    sk = hashlib.sha256(f"moderation test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")          # the owner of the service under test
SK_B, PK_B = key("bob")
SK_C, PK_C = key("carol")
SK_D, PK_D = key("dave")
SK_X, PK_X = key("erin")
SK_M, PK_M = key("mallory")        # a random user pretending to moderate
CH = K.GLOBAL_CHANNEL_ID
NOW = int(time.time())
PASS = None if os.name == "nt" else "test passphrase"


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def msg(sk, text, created_at=None, **kw):
    return E.build_channel_message(sk, CH, text, created_at=created_at if created_at is not None else NOW, **kw)


_SK = {PK_A: SK_A, PK_B: SK_B, PK_C: SK_C, PK_D: SK_D, PK_X: SK_X, PK_M: SK_M}
ROOM = R.derive_room()


def w(ev, **kw):
    """The room wrap (outer kind 42) carrying a signed inner event."""
    return R.wrap_room_event(ROOM, _SK[ev["pubkey"]], ev, **kw)


def room(svc):
    return svc.wait_for_events(cursor=0, scope="room", limit=1000)


def room_ids(svc):
    return {e["id"] for e in room(svc)["events"] if e["kind"] == K.KIND_CHANNEL_MESSAGE}


def stored_ids(svc):
    return {r["id"] for r in svc.store.query_events(0, "room", "", 5000)}


def health(svc, url):
    return next((h for h in svc.relay_health() if h["url"] == url), {})


def make_service(relays, **settings):
    svc = ChatService(make_tmp_dir("chat-mod-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], **settings)
    svc.import_identity(SK_A.hex(), PASS)
    svc.enable(PASS)
    for r in relays:
        check(wait_until(lambda r=r: health(svc, r.url).get("eose")), f"connected with EOSE on {r.url}")
    return svc


def forced_wrap(inner):
    """An outer room wrap around any signed inner event (room.wrap_room_event refuses kinds other than 42 and 5)."""
    eph = crypto.generate_secret_key()
    content = crypto.nip44_encrypt(json.dumps(inner, separators=(",", ":")), crypto.nip44_conversation_key(eph, ROOM.pk))
    return E.build_event(eph, K.KIND_CHANNEL_MESSAGE, content, [["e", CH, "", "root"]], inner["created_at"])


def received(relay, kind):
    return [e for e in relay.received_events if isinstance(e, dict) and e.get("kind") == kind]


def mine_with_commit(sk, text, need_bits, commit):
    """A room message whose id has >= need_bits zero bits but whose nonce tag commits to `commit`."""
    pub = crypto.get_public_key(sk).hex()
    base = [["e", CH, "", "root"]]
    for n in range(500000):
        tags = base + [["nonce", str(n), str(commit)]]
        eid = crypto.compute_event_id(pub, NOW, K.KIND_CHANNEL_MESSAGE, tags, text)
        if moderation.leading_zero_bits(eid) >= need_bits:
            return {"id": eid, "pubkey": pub, "created_at": NOW, "kind": K.KIND_CHANNEL_MESSAGE, "tags": tags,
                    "content": text, "sig": crypto.schnorr_sign(bytes.fromhex(eid), sk).hex()}
    raise AssertionError("no lucky id found")


def wrap_with_commit(sk, inner, need_bits, commit):
    """A room wrap of inner whose outer id has >= need_bits zero bits but whose nonce tag commits to `commit`."""
    eph = R.derive_ephemeral_key(sk, inner["id"])
    pub = crypto.get_public_key(eph).hex()
    content = crypto.nip44_encrypt(json.dumps(inner, separators=(",", ":")),
                                   crypto.nip44_conversation_key(eph, ROOM.pk))
    ts = inner["created_at"]
    for n in range(500000):
        tags = [["e", CH, "", "root"], ["nonce", str(n), str(commit)]]
        eid = crypto.compute_event_id(pub, ts, K.KIND_CHANNEL_MESSAGE, tags, content)
        if moderation.leading_zero_bits(eid) >= need_bits:
            return {"id": eid, "pubkey": pub, "created_at": ts, "kind": K.KIND_CHANNEL_MESSAGE, "tags": tags,
                    "content": content, "sig": crypto.schnorr_sign(bytes.fromhex(eid), eph).hex()}
    raise AssertionError("no lucky id found")


# ---------------------------------------------------------------------------------------------------------------
# library
# ---------------------------------------------------------------------------------------------------------------
def test_library():
    check(moderation.leading_zero_bits("00" * 32) == 256, "all-zero id -> 256 bits")
    check(moderation.leading_zero_bits("ff" + "00" * 31) == 0, "0xff first -> 0 bits")
    check(moderation.leading_zero_bits("000f" + "ff" * 30) == 12, "0x000f -> 12 bits")
    check(moderation.leading_zero_bits("0080" + "ff" * 30) == 8, "0x0080 -> 8 bits")
    check(moderation.leading_zero_bits("01" + "ff" * 31) == 7, "0x01 -> 7 bits")
    check(moderation.leading_zero_bits("zz") == 0, "junk -> 0")
    ev = moderation.mine_pow_event(SK_B, K.KIND_CHANNEL_MESSAGE, "mined", [["e", CH, "", "root"]], 10, created_at=NOW)
    check(E.validate_event(ev, now=NOW) == (True, ""), "a mined event validates")
    check(moderation.leading_zero_bits(ev["id"]) >= 10 and ev["tags"][-1][0] == "nonce" and ev["tags"][-1][2] == "10",
          "mined id meets its committed target")
    check(moderation.check_pow(ev, 10) and moderation.check_pow(ev, 0) and moderation.check_pow({}, 0), "check_pow ok")
    check(not moderation.check_pow(msg(SK_B, "plain"), 1), "no nonce -> fails any positive target")
    lucky = mine_with_commit(SK_B, "lucky", 8, 4)
    check(not moderation.check_pow(lucky, 8) and moderation.check_pow(lucky, 4), "committed target below min -> fails")
    bad = dict(ev, tags=ev["tags"][:-1] + [["nonce", "1", "x"]])
    check(not moderation.check_pow(bad, 1), "a non-numeric committed target fails")

    t = [0.0]
    lim = moderation.IncomingFloodLimiter(max_events=3, window_sec=10.0, clock=lambda: t[0])
    check([lim.allow("room", PK_B) for _ in range(4)] == [True, True, True, False], "3 per window, then refused")
    check(lim.allow("dm", PK_B) and lim.allow("room", PK_C), "separate keys per scope and pubkey")
    t[0] = 10.5
    check(lim.allow("room", PK_B), "the window slides")
    small = moderation.IncomingFloodLimiter(max_events=1, window_sec=10.0, max_keys=50, clock=lambda: t[0])
    for i in range(500):
        small.allow("room", f"{i:064x}")
    check(len(small) == 50, "LRU bound on keys (pubkey rotation cannot exhaust memory)")
    check(moderation.IncomingFloodLimiter().max_keys == 5000, "default bound 5000 keys")

    for name in ("parse_mute_list", "encrypt_private_items", "split_mutes", "MODERATOR_SOURCES"):
        check(not hasattr(moderation, name), f"D6: no {name} (no mute list, no moderator)")
    for name in ("build_profile", "build_hide_message", "build_mute_user", "build_mute_list"):
        check(not hasattr(E, name), f"D5/D6: no builder {name}")
    for name in ("MODERATOR_PUBKEY", "KIND_PROFILE", "KIND_HIDE_MESSAGE", "KIND_MUTE_USER", "KIND_MUTE_LIST"):
        check(not hasattr(K, name), f"D5/D6: no constant {name}")

    row = {"id": "cd" * 32, "pubkey": PK_B, "content": "Buy SCAM now", "scope": "room"}
    dm_row = dict(row, scope="dm")
    pw = [{"source": "self", "target_type": "word", "target": "scam"}]
    pp = [{"source": "self", "target_type": "pubkey", "target": PK_B}]
    pe = [{"source": "self", "target_type": "event", "target": "cd" * 32}]
    check(moderation.is_event_muted(row, pw), "personal word, case-insensitive")
    check(not moderation.is_event_muted(dm_row, pw), "personal words never hide private messages")
    check(moderation.is_event_muted(dm_row, pp) and moderation.is_event_muted(row, pp),
          "a personally muted user is hidden in the room and in private messages")
    check(moderation.is_event_muted(row, pe) and moderation.is_event_muted(dm_row, pe), "a hidden message, in a room or a private thread")
    check(not moderation.is_event_muted(row, [{"source": "self", "target_type": "word", "target": ""}]),
          "an empty word never matches")
    check(not moderation.is_event_muted(dict(row, scope="deletion"), pp), "other scopes are never muted")


# ---------------------------------------------------------------------------------------------------------------
# a. personal mutes
# ---------------------------------------------------------------------------------------------------------------
def test_personal_mutes():
    with FakeRelay() as r:
        svc = make_service([r])
        try:
            subs = dict(svc._build_subscriptions(r.url))
            check(set(subs) == {ROOM_SUB, DM_SUB, DM_RELAYS_SUB}, f"D6: no mute-list or moderator REQ (got {set(subs)})")
            check(not [f for sid, fs in r.reqs for f in fs if 10000 in f.get("kinds", []) or 0 in f.get("kinds", [])],
                  "no kind 0 / 10000 ever asked of the relay")
            b1, b2, b3 = msg(SK_B, "hello all"), msg(SK_B, "buy SCAM coin"), msg(SK_B, "last one")
            c1 = msg(SK_C, "hi from carol")
            for ev in (b1, b2, c1, b3):
                r.add_event(w(ev))
            every = {b1["id"], b2["id"], b3["id"], c1["id"]}
            check(wait_until(lambda: room_ids(svc) == every), "four room messages")
            check(svc.unread_counts()["room"] == 4, "four unread")

            mutes = svc.add_mute("pubkey", PK_C, "noise")
            check(any(m["target"] == PK_C and m["source"] == "self" for m in mutes), "add_mute returns the self list")
            check(room_ids(svc) == every - {c1["id"]} and svc.unread_counts()["room"] == 3, "muted user hidden + unread")
            svc.add_mute("word", "Scam")
            check(room_ids(svc) == {b1["id"], b3["id"]} and svc.unread_counts()["room"] == 2, "muted word hidden")
            svc.add_mute("event", b1["id"])
            check(room_ids(svc) == {b3["id"]} and svc.unread_counts()["room"] == 1, "hidden message")
            check(stored_ids(svc) >= every, "nothing deleted from the store")
            time.sleep(0.3)
            check(r.received_events == [], "D6: mutes are local: nothing published (no 10000, 43, 44 or 42)")
            items = {(m["target_type"], m["target"]) for m in svc.store.list_mutes("self")}
            check(items == {("pubkey", PK_C), ("event", b1["id"]), ("word", "scam")}, f"local mute list (got {items})")

            # pollers never spin on a hidden row: the cursor passes it
            svc.add_mute("event", b3["id"])
            res = room(svc)
            top = max(x["seq"] for x in svc.store.query_events(0, "room", "", 5000))
            check(res["events"] == [] and res["cursor"] == top, f"all hidden -> no rows, cursor at the top ({res})")
            t0 = time.monotonic()
            res2 = svc.wait_for_events(cursor=0, wait_sec=0.3, scope="room")
            check(res2["events"] == [] and res2["cursor"] == top and time.monotonic() - t0 >= 0.25,
                  "a long-poll over hidden rows waits instead of spinning")

            for tt, tg in (("pubkey", PK_C), ("word", "scam"), ("event", b1["id"]), ("event", b3["id"])):
                svc.remove_mute(tt, tg)
            check(room_ids(svc) == every and svc.unread_counts()["room"] == 4, "unmuting restores everything")
            check(svc.store.list_mutes("self") == [], "no self mutes left")

            # a kind 10000 of the owner's own key (as another app would publish) is never read
            dropped0 = svc.dropped
            r.inject(E.build_event(SK_A, 10000, "", [["p", PK_B]], NOW + 60))
            check(wait_until(lambda: svc.dropped > dropped0), "an injected mute list is dropped")
            time.sleep(0.2)
            check(room_ids(svc) == every and svc.store.list_mutes("self") == [], "and changes nothing")
            check(r.received_events == [], "still nothing published")
        finally:
            svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# b. no moderator: kinds 43 / 44 / 10000 dropped, legacy moderator mutes purged; c. kind-5 author check
# ---------------------------------------------------------------------------------------------------------------
def test_no_moderator_and_deletions():
    with FakeRelay() as r:
        d = make_tmp_dir("chat-mod-legacy-")
        legacy = ChatService(d)                     # an earlier version's database with moderator mutes
        legacy.store.set_mute("moderator", "pubkey", PK_B)
        legacy.store.set_mute("moderator_actions", "event", "ab" * 32)
        legacy.store.set_mute("self", "word", "kept")
        legacy.store.set_meta("mute_list_ts:moderator", NOW)
        legacy.shutdown()
        (d / "settings.json").write_text(json.dumps({"use_moderator": True, "moderator_pubkey": PK_M,
                                                     "relays": [r.url]}), encoding="utf-8")
        svc = ChatService(d, backoff_base=0.05, backoff_max=0.2)
        try:
            check([(m["source"], m["target"]) for m in svc.store.list_mutes()] == [("self", "kept")],
                  "D6 migration: moderator mutes purged, the owner's kept")
            check(svc.store.get_meta("mute_list_ts:moderator") is None, "and the moderator list timestamp")
            check(not any("moderator" in k for k in svc.status()["settings"]), "no moderator setting")
            try:
                svc.update_settings(moderator_pubkey=PK_M)
                check(False, "moderator_pubkey refused")
            except ValueError:
                check(True, "moderator_pubkey refused")
            svc.remove_mute("word", "kept")
            svc.import_identity(SK_A.hex(), PASS)
            svc.enable(PASS)
            check(wait_until(lambda: health(svc, r.url).get("eose")), "connected with EOSE")
            subs = dict(svc._build_subscriptions(r.url))
            check(set(subs) == {ROOM_SUB, DM_SUB, DM_RELAYS_SUB}, "no moderator REQ even with an old moderator_pubkey")
            b1, c1, d1, x1 = (msg(SK_B, "bob here"), msg(SK_C, "carol one"), msg(SK_D, "dave here"),
                              msg(SK_X, "hello from erin"))
            for ev in (b1, c1, d1, x1):
                r.add_event(w(ev))
            every = {e["id"] for e in (b1, c1, d1, x1)}
            check(wait_until(lambda: room_ids(svc) == every), "four room messages")

            dropped0 = svc.dropped
            root = [["e", CH, "", "root"]]
            fakes = [forced_wrap(E.build_event(sk, 44, '{"reason":"x"}', [["p", PK_X]] + root, NOW))
                     for sk in (SK_M, SK_B)]
            fakes += [forced_wrap(E.build_event(sk, 43, '{"reason":"x"}', [["e", x1["id"]]] + root, NOW))
                      for sk in (SK_M, SK_B)]
            fakes += [E.build_event(SK_M, 10000, "", [["p", PK_X], ["word", "hello"]], NOW),
                      E.build_event(SK_M, 44, "", [["p", PK_X]] + root, NOW),
                      E.build_event(SK_M, 43, "", [["e", x1["id"]]] + root, NOW),
                      E.build_event(SK_M, 0, '{"name":"spoof"}', [], NOW)]
            for ev in fakes:
                r.inject(ev)
            check(wait_until(lambda: svc.dropped >= dropped0 + len(fakes)),
                  f"wrapped and clear 43 / 44, 10000 and kind 0 all dropped ({svc.dropped - dropped0} of {len(fakes)})")
            time.sleep(0.2)
            check(room_ids(svc) == every and svc.store.list_mutes() == [], "and nothing is hidden by them")
            check(svc.store.get_profiles([PK_M]) == {}, "a kind 0 is never read")
            check(svc.unread_counts()["room"] == 4, "all four unread")

            # a personal mute hides the user's DMs too
            _rumor, wrap, _self = dm.wrap_dm_pair(SK_B, PK_A, "private hello")
            r.add_event(wrap)
            check(wait_until(lambda: [e for e in svc.wait_for_events(0, scope="dm")["events"]
                                      if e["pubkey"] == PK_B]), "Bob's DM arrives")
            check(svc.unread_counts()["dm"] == 1, "and counts as unread")
            svc.add_mute("pubkey", PK_B)
            check(not [e for e in svc.wait_for_events(0, scope="dm")["events"] if e["pubkey"] == PK_B]
                  and svc.unread_counts()["dm"] == 0, "a personal mute hides the user's DMs")
            svc.remove_mute("pubkey", PK_B)

            # c. kind 5: only the author's deletion counts
            r.add_event(w(E.build_delete(SK_M, [x1["id"]], "not yours", channel_id=CH)))
            r.add_event(E.build_delete(SK_X, [x1["id"]], "clear text"))
            time.sleep(0.4)
            row = svc.store.get_event(x1["id"])
            check(row and not row["deleted"] and row["content"] == "hello from erin",
                  "another user's kind 5 and a cleartext kind 5 ignored")
            r.add_event(w(E.build_delete(SK_X, [x1["id"]], "mine", channel_id=CH)))
            check(wait_until(lambda: svc.store.get_event(x1["id"])["deleted"]), "the author's kind 5 deletes")
            check(not [e for e in r.received_events if e.get("kind") in (0, 43, 44, 10000)],
                  "no kind 0 / 43 / 44 / 10000 published")
        finally:
            svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# e. incoming flood cap; f. proof of work; g. relay health
# ---------------------------------------------------------------------------------------------------------------
def test_flood_cap():
    with FakeRelay() as r:
        svc = make_service([r])
        # the same 10 per 10 s rule on a frozen clock: all 15 fall inside one window however slowly they arrive
        svc._flood = moderation.IncomingFloodLimiter(10, 10.0, clock=lambda: 0.0)
        try:
            burst = [msg(SK_B, f"flood {i}", created_at=NOW - 100 + i) for i in range(15)]
            dropped0 = svc.dropped
            wraps = [w(ev) for ev in burst]
            for ev in wraps:
                r.add_event(ev)
            check(wait_until(lambda: svc.dropped >= dropped0 + 5), "five dropped")
            time.sleep(0.3)
            ids = stored_ids(svc)
            check(ids == {e["id"] for e in burst[:10]}, f"the first 10 stored, the rest never reach the DB ({len(ids)})")
            check(svc.dropped == dropped0 + 5, "exactly five dropped")
            other = msg(SK_C, "not flooding")
            r.add_event(w(other))
            check(wait_until(lambda: other["id"] in stored_ids(svc)), "a second pubkey is still accepted")
        finally:
            svc.shutdown()


def test_pow_filter():
    with FakeRelay() as r:
        svc = make_service([r], pow_min=8)
        try:
            dropped0 = svc.dropped
            plain = msg(SK_B, "no work")
            lucky_inner = msg(SK_B, "lucky low commit")
            lucky = wrap_with_commit(SK_B, lucky_inner, 8, 4)
            good_inner = msg(SK_B, "real work")
            good = w(good_inner, pow_bits=8)
            check(moderation.leading_zero_bits(lucky["id"]) >= 8, "the lucky wrap id has >= 8 zero bits")
            check(moderation.check_pow(good, 8) and not moderation.check_pow(good_inner, 8),
                  "the work is on the outer wrap")
            for ev in (w(plain), lucky, good):
                r.add_event(ev)
            check(wait_until(lambda: good_inner["id"] in stored_ids(svc)), "valid nonce with target 8 accepted")
            check(wait_until(lambda: svc.dropped >= dropped0 + 2), "two dropped")
            ids = stored_ids(svc)
            check(plain["id"] not in ids and lucky_inner["id"] not in ids, "no nonce and a low committed target dropped")
        finally:
            svc.shutdown()


def test_relay_health():
    good, bad = FakeRelay().start(), FakeRelay().start()
    svc = None
    try:
        svc = make_service([good, bad])
        bad.drop_clients()
        bad.stop()
        check(wait_until(lambda: health(svc, bad.url).get("state") == "down" and health(svc, bad.url)["last_error"],
                         timeout=15.0), f"the stopped relay is reported down ({health(svc, bad.url)})")
        h = health(svc, good.url)
        check(h["state"] == "connected" and h["connected"], f"the live relay is connected ({h})")
        res = svc.send_room_message("still delivered")
        check(res["relays"].get(good.url, {}).get("status") == "ok", f"delivered to the live relay ({res['relays']})")
        check(wait_until(lambda: res["outer"]["id"] in good.published_ids()), "the live relay has it")
        check(health(svc, bad.url)["state"] == "down", "the down relay stays down")
    finally:
        if svc is not None:
            svc.shutdown()
        good.stop()
        bad.stop()


# ---------------------------------------------------------------------------------------------------------------
# d. outgoing rate limit and the mute route over HTTP
# ---------------------------------------------------------------------------------------------------------------
def test_http():
    import http.client

    import server

    class Srv(server.ThreadingHTTPServer):
        daemon_threads = True

    relay = FakeRelay().start()
    httpd = Srv(("127.0.0.1", 0), server.Handler)
    port = httpd.server_address[1]
    th = threading.Thread(target=httpd.serve_forever, name="mod-http", daemon=True)
    th.start()
    host = f"127.0.0.1:{port}"

    def api(method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
        h = {"Host": host, "Origin": f"http://{host}", "Sec-Fetch-Site": "same-origin"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            h["Content-Type"] = "application/json"
        try:
            c.request(method, path, body=data, headers=h)
            resp = c.getresponse()
            raw = resp.read()
            return resp.status, {k.lower(): v for k, v in resp.getheaders()}, json.loads(raw) if raw else None
        finally:
            c.close()

    try:
        local_paths.CHAT_DIR.mkdir(parents=True, exist_ok=True)
        (local_paths.CHAT_DIR / "settings.json").write_text(json.dumps({"relays": [relay.url]}), encoding="utf-8")
        st, _, j = api("POST", "/api/chat/enable", {"enabled": True})
        check(st == 200 and j["enabled"] is True, f"enabled over HTTP (got {st})")
        st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_A.hex(), "passphrase": PASS,
                                                       "replace": True})
        check(st == 200 and j["pubkey"] == PK_A, f"identity imported (got {st})")
        check(wait_until(lambda: api("GET", "/api/chat/status")[2]["relays"][0]["connected"]), "connected")
        from chat import http_api
        http_api._room_bucket._clock = lambda: 0.0      # frozen: no refill between the sends, however slowly they go
        try:
            http_api._room_bucket.reset()
            codes = []
            for i in range(6):
                st, hs, j = api("POST", "/api/chat/send", {"scope": "room", "content": f"rapid {i}"})
                codes.append(st)
            check(codes[:5] == [200] * 5, f"five rapid sends pass (got {codes})")
            check(codes[5] == 429 and j["code"] == "rate_limited" and int(hs.get("retry-after", "0")) >= 1,
                  f"the sixth -> 429 rate_limited with Retry-After (got {codes[5]} {j})")
        finally:
            http_api._room_bucket._clock = time.monotonic
            http_api._room_bucket.reset()

        n_sent = len(relay.received_events)
        st, _, j = api("POST", "/api/chat/mute", {"action": "hide", "event_id": "ab" * 32})
        check(st == 200 and any(m["target"] == "ab" * 32 for m in j["mutes"]), "hide over HTTP goes through add_mute")
        time.sleep(0.3)
        check(len(relay.received_events) == n_sent, "hiding publishes nothing (no 10000, no 43)")
        st, _, j = api("POST", "/api/chat/mute", {"action": "unmute", "event_id": "ab" * 32})
        check(st == 200 and j["mutes"] == [], "unmute over HTTP")
    finally:
        try:
            from chat import http_api
            http_api.shutdown()
        except ImportError:
            pass
        httpd.shutdown()
        httpd.server_close()
        th.join(5)
        relay.stop()


if __name__ == "__main__":
    test_library()
    test_personal_mutes()
    test_no_moderator_and_deletions()
    test_flood_cap()
    test_pow_filter()
    test_relay_health()
    test_http()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_moderation")
