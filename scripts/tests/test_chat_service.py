"""Libre Chat (Nostr) backend core (terminal/chat/{events,store,relay,service}.py), offline, against the in-process fake relay
of scripts/tests/nostr_fake_relay.py (ws://127.0.0.1 only; no outside network).

Covers: event builders and strict validation, the relay URL guard, the identity store (DPAPI on Windows, NIP-49 on
every system), settings, the SQLite store and its retention caps, subscriptions with EOSE, de-duplication across
relays, resistance to forged events poisoning the de-duplication cache, publish acknowledgements, reconnects,
`since` resume, NIP-42 AUTH only after `auth-required:`, and shutdown waking a blocked long-poll.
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
from chat import crypto  # noqa: E402
from chat import events as E  # noqa: E402
from chat import room  # noqa: E402
from chat.relay import is_auth_required  # noqa: E402
from chat.service import ChatService  # noqa: E402
from chat.store import ChatStore, sanitize_settings  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"test key a").digest()
SK_B = hashlib.sha256(b"test key b").digest()
PK_A = crypto.get_public_key(SK_A).hex()
PK_B = crypto.get_public_key(SK_B).hex()
CH = K.GLOBAL_CHANNEL_ID
NOW = int(time.time())
IS_WIN = os.name == "nt"
PASS = None if IS_WIN else "test passphrase"


def wait_until(fn, timeout=10.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def msg(sk, text, created_at=None, channel=CH, **kw):
    return E.build_channel_message(sk, channel, text, created_at=created_at if created_at is not None else NOW, **kw)


_SK = {PK_A: SK_A, PK_B: SK_B}
ROOM = room.derive_room()


def w(ev):
    """The room wrap (outer kind 42) carrying a signed inner event of key A or B."""
    return room.wrap_room_event(ROOM, _SK[ev["pubkey"]], ev)


def raw_wrap(inner):
    """An outer kind 42 for the room carrying any inner object (even an invalid one)."""
    eph = crypto.generate_secret_key()
    text = json.dumps(inner, ensure_ascii=False, separators=(",", ":"))
    content = crypto.nip44_encrypt(text, crypto.nip44_conversation_key(eph, ROOM.pk))
    return E.build_event(eph, 42, content, [["e", CH, "", "root"]], NOW - 30)


def resign(sk, ev):
    """Recompute id and signature after editing fields (a well-formed, validly signed event)."""
    ev = dict(ev)
    ev["pubkey"] = crypto.get_public_key(sk).hex()
    ev["id"] = crypto.compute_event_id(ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"])
    ev["sig"] = crypto.schnorr_sign(bytes.fromhex(ev["id"]), sk).hex()
    return ev


def room_rows(svc, cursor=0):
    return svc.wait_for_events(cursor=cursor, scope="room", limit=1000)["events"]


def collect(svc, n, timeout=8.0):
    """Long-poll until at least n room rows are stored; returns all room rows."""
    end = time.monotonic() + timeout
    rows = room_rows(svc)
    while len(rows) < n and time.monotonic() < end:
        cur = rows[-1]["seq"] if rows else 0
        svc.wait_for_events(cursor=cur, wait_sec=0.5, scope="room")
        rows = room_rows(svc)
    return rows


def make_service(relays, **kw):
    d = make_tmp_dir("chat-svc-")
    svc = ChatService(d, backoff_base=0.05, backoff_max=0.2, **kw)
    svc.update_settings(relays=[r.url for r in relays])
    return svc, d


def health(svc, url):
    for h in svc.relay_health():
        if h["url"] == url:
            return h
    return {}


def eose(svc, url):
    return wait_until(lambda: health(svc, url).get("eose"), 8.0)


# ---------------------------------------------------------------------------------------------------------------
# constants and local paths
# ---------------------------------------------------------------------------------------------------------------
def test_constants_and_paths():
    check(local_paths.CHAT_DIR == local_paths.LOCAL / "chat", "CHAT_DIR lives in local/chat")
    local_paths.ensure()
    check(not local_paths.CHAT_DIR.exists(), "ensure() does not create the opt-in chat folder")
    check(isinstance(CH, str) and len(CH) == 64 and all(c in "0123456789abcdef" for c in CH),
          "GLOBAL_CHANNEL_ID is 64 lowercase hex")
    check(K.DEFAULT_RELAYS == ("wss://relay.primal.net", "wss://relay.nostr.com",
                               "wss://relay.snort.social", "wss://relay.nostr.wirednet.jp"), "default relays")
    check(K.LEGACY_DEFAULT_RELAYS == ("wss://relay.damus.io", "wss://nos.lol",
                                      "wss://relay.snort.social", "wss://offchain.pub"), "legacy default relays")
    check(K.MAX_RELAYS == 8 and K.MAX_DM_RELAYS == 3, "relay caps")
    check(K.MAX_CONTENT_BYTES == 2000 and K.MAX_EVENT_BYTES == 65536 and K.MAX_TAGS == 32, "limits")
    check(K.KIND_DM_RELAYS == 10050 and K.KIND_AUTH == 22242 and K.KIND_CHANNEL_MESSAGE == 42, "kinds")


# ---------------------------------------------------------------------------------------------------------------
# events
# ---------------------------------------------------------------------------------------------------------------
def test_builders():
    ev = msg(SK_A, "hello", relay="wss://relay.example")
    check(E.validate_event(ev, now=NOW) == (True, ""), "channel message validates")
    check(ev["kind"] == 42 and ev["pubkey"] == PK_A, "kind and pubkey")
    check(ev["tags"] == [["e", CH, "wss://relay.example", "root"]], "root e tag")
    check(E.extract_channel_refs(ev) == (CH, None), "root ref")
    rid = "ab" * 32
    rep = msg(SK_B, "re", reply_to=rid, reply_pubkey=PK_A, extra_tags=[["t", "x"]])
    check(rep["tags"] == [["e", CH, "", "root"], ["e", rid, "", "reply"], ["p", PK_A, ""], ["t", "x"]], "reply tags")
    check(E.extract_channel_refs(rep) == (CH, rid), "reply ref")
    positional = resign(SK_A, dict(ev, tags=[["e", CH], ["e", rid]]))
    check(E.extract_channel_refs(positional) == (CH, rid), "positional e tags (deprecated form)")
    check(E.extract_channel_refs({"tags": "junk"}) == (None, None), "junk tags -> no refs")

    built = [
        E.build_delete(SK_A, [ev["id"]], "oops"),
        E.build_channel_create(SK_A, "room", "about"),
        E.build_channel_meta(SK_A, CH, "room", "about"),
        ev, rep,
        E.build_dm_relays(SK_A, ["wss://a.example", "wss://b.example"]),
        E.build_auth_event(SK_A, "wss://a.example", "challenge-1"),
    ]
    for b in built:
        check(E.validate_event(b)[0], f"kind {b['kind']} builds a valid event")
        check(not any(t and t[0] == "client" for t in b["tags"]), f"kind {b['kind']} has no client tag")
    check([b["kind"] for b in built] == [5, 40, 41, 42, 42, 10050, 22242], "builder kinds")
    check(not [n for n in ("build_profile", "build_hide_message", "build_mute_user", "build_mute_list") if hasattr(E, n)],
          "D5/D6: no builder for kind 0, 43, 44 or 10000")
    check(["e", ev["id"]] in built[0]["tags"] and ["k", "42"] in built[0]["tags"], "delete tags")
    check(built[5]["tags"] == [["relay", "wss://a.example"], ["relay", "wss://b.example"]], "10050 uses relay tags")
    check(built[6]["tags"] == [["relay", "wss://a.example"], ["challenge", "challenge-1"]], "auth tags")
    check(built[6]["content"] == "", "auth content empty")


def test_validate():
    good = msg(SK_A, "hello")
    v = E.validate_event
    check(v(good, now=NOW)[0], "good")
    bad_sig = dict(good, sig="00" * 64)
    check(not v(bad_sig, now=NOW)[0], "bad signature rejected")
    check(v(bad_sig, now=NOW, verify_sig=False)[0], "verify_sig=False skips the signature only")
    check(not v(dict(good, content="changed"), now=NOW)[0], "id mismatch rejected")
    check(not v(dict(good, id=good["id"].upper()), now=NOW)[0], "uppercase id rejected")
    check(not v(dict(good, pubkey="zz" * 32), now=NOW)[0], "non-hex pubkey rejected")
    check(not v(dict(good, sig=good["sig"][:-2]), now=NOW)[0], "short sig rejected")
    t = dict(good)
    t["created_at"] = True
    check(not v(t, now=NOW)[0], "bool created_at rejected")
    t = dict(good)
    t["kind"] = 42.0
    check(not v(t, now=NOW)[0], "float kind rejected")
    check(not v(dict(good, tags=[["e", 1]]), now=NOW)[0], "non-string tag element rejected")
    check(not v(dict(good, tags="x"), now=NOW)[0], "non-list tags rejected")
    check(not v(resign(SK_A, dict(good, tags=[[]])), now=NOW)[0], "empty tag rejected")
    big = resign(SK_A, dict(good, content="x" * 2001))
    check(not v(big, now=NOW)[0], "content > 2000 bytes rejected for kind 42")
    check(v(resign(SK_A, dict(good, content="x" * 2000)), now=NOW)[0], "content of exactly 2000 bytes accepted")
    check(not v(resign(SK_A, dict(good, content="é" * 1001)), now=NOW)[0], "content limit counts UTF-8 bytes")
    prof = resign(SK_A, dict(good, kind=0, tags=[], content=json.dumps({"about": "x" * 3000})))
    check(v(prof, now=NOW)[0], "kind 0 not bound by the text content limit")
    check(not v(resign(SK_A, dict(good, tags=[["t", str(i)] for i in range(33)])), now=NOW)[0], "33 tags rejected")
    check(v(resign(SK_A, dict(good, tags=[["t", str(i)] for i in range(32)])), now=NOW)[0], "32 tags accepted")
    check(not v(resign(SK_A, dict(good, tags=[["t", "y" * 513]])), now=NOW)[0], "tag element > 512 bytes rejected")
    check(v(resign(SK_A, dict(good, tags=[["t", "y" * 512]])), now=NOW)[0], "tag element of 512 bytes accepted")
    check(not v(resign(SK_A, dict(good, created_at=NOW + 901)), now=NOW)[0], "future event rejected")
    check(v(resign(SK_A, dict(good, created_at=NOW + 900)), now=NOW)[0], "900 s skew accepted")
    check(not v(resign(SK_A, dict(good, created_at=K.MIN_CREATED_AT - 1)), now=NOW)[0], "too old rejected")
    huge = resign(SK_A, dict(good, kind=1, content="z" * 70000))
    check(not v(huge, now=NOW)[0], "event over 64 KiB rejected")
    check(not v(good, now=NOW, raw_bytes_len=65537)[0], "frame over 64 KiB rejected")
    junk = [None, 1, "x", [], {}, {"id": None}, dict(good, content="\ud800"), dict(good, tags=[["\ud800"]]),
            dict(good, kind=-1), dict(good, kind=70000), {k: good[k] for k in good if k != "sig"}]
    for j in junk:
        try:
            ok, why = v(j, now=NOW)
            check(ok is False and isinstance(why, str) and why, f"junk rejected: {str(j)[:40]}")
        except Exception as exc:  # pragma: no cover - the check below reports it
            check(False, f"validate_event raised {type(exc).__name__}")


def test_relay_url_guard():
    g = E.validate_relay_url
    check(g("wss://Relay.Example.COM/") == "wss://relay.example.com", "wss normalized")
    check(g("wss://relay.example.com:7447/path") == "wss://relay.example.com:7447/path", "port and path kept")
    for bad in ["http://relay.example.com", "ws://relay.example.com", "wss://", "wss://user:pw@relay.example",
                "wss://relay.example/#x", "wss://relay example", "ftp://x", "", None, 5, "wss://relay.example:99999",
                "ws://127.0.0.1.evil.example", "ws://localhost.evil.example"]:
        try:
            g(bad, allow_local_ws=True)
            check(False, f"rejected {bad!r}")
        except ValueError:
            check(True, f"rejected {bad!r}")
    for local in ["ws://127.0.0.1:7777", "ws://localhost:7777"]:
        try:
            g(local, allow_local_ws=False)
            check(False, f"{local} rejected without opt-in")
        except ValueError:
            check(True, f"{local} rejected without opt-in")
        check(g(local, allow_local_ws=True) == local, f"{local} allowed with opt-in")
        check(g(local) == local, f"{local} allowed by TERMINAL_CHAT_ALLOW_LOCAL_WS=1")
    old = os.environ.pop("TERMINAL_CHAT_ALLOW_LOCAL_WS")
    try:
        try:
            g("ws://127.0.0.1:7777")
            check(False, "env unset -> local ws rejected")
        except ValueError:
            check(True, "env unset -> local ws rejected")
        os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "true"
        try:
            g("ws://127.0.0.1:7777")
            check(False, "env must be exactly 1")
        except ValueError:
            check(True, "env must be exactly 1")
    finally:
        os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = old


# ---------------------------------------------------------------------------------------------------------------
# store
# ---------------------------------------------------------------------------------------------------------------
def test_identity_store():
    d = make_tmp_dir("chat-id-") / "chat"
    st = ChatStore(d)
    check(not d.exists(), "store folder created lazily")
    check(st.identity_format() is None and st.load_identity() is None, "no identity yet")
    sk = SK_A
    nsec = crypto.nip19_encode("nsec", sk)
    st.save_identity_nip49(sk, "correct horse")
    raw = (d / "identity.ncryptsec").read_text(encoding="utf-8")
    check(raw.startswith("ncryptsec1"), "NIP-49 file holds an ncryptsec string")
    check(sk.hex() not in raw and nsec not in raw, "no plaintext secret in the NIP-49 file")
    check(st.identity_format() == "ncryptsec", "format reported")
    check(st.load_identity_nip49("correct horse") == sk, "NIP-49 round trip")
    check(st.load_identity(passphrase="correct horse") == sk, "load_identity with passphrase")
    for pw in ("wrong", ""):
        try:
            st.load_identity_nip49(pw)
            check(False, "wrong passphrase rejected")
        except ValueError as exc:
            check("correct horse" not in str(exc), "wrong passphrase rejected without echoing it")
    try:
        st.load_identity()
        check(False, "locked NIP-49 identity needs a passphrase")
    except ValueError:
        check(True, "locked NIP-49 identity needs a passphrase")
    if not IS_WIN:
        mode = (d / "identity.ncryptsec").stat().st_mode & 0o777
        check(mode == 0o600, "identity file mode 0600")
    check(not list(d.glob("*.tmp")), "no temp files left")
    if IS_WIN:
        st.save_identity_dpapi(SK_B)
        blob = (d / "identity.dpapi").read_bytes()
        check(SK_B not in blob and SK_B.hex().encode() not in blob, "no plaintext secret in the DPAPI file")
        check(st.load_identity_dpapi() == SK_B, "DPAPI round trip")
        st.save_identity(SK_A)
        check(st.identity_format() == "dpapi" and not (d / "identity.ncryptsec").exists(),
              "save_identity uses DPAPI on Windows and removes the other format")
        check(st.load_identity() == SK_A, "load_identity via DPAPI")
        (d / "identity.dpapi").write_bytes(blob[:-4] + b"\0\0\0\0")
        try:
            st.load_identity_dpapi()
            check(False, "tampered DPAPI blob rejected")
        except ValueError:
            check(True, "tampered DPAPI blob rejected")
    else:
        try:
            st.save_identity(SK_A)
            check(False, "a passphrase is required off Windows")
        except ValueError:
            check(True, "a passphrase is required off Windows")
    st.delete_identity()
    check(st.identity_format() is None, "identity deleted")
    st.close()


def test_settings_store():
    d = make_tmp_dir("chat-set-") / "chat"
    st = ChatStore(d)
    s = st.load_settings()
    check("enabled" not in s and s["relays"] == list(K.DEFAULT_RELAYS), "defaults; enabled is never a setting")
    check(set(s) == {"relays", "dm_relays", "pow_min", "rooms", "dms_open", "dms_notify_closed", "dm_strangers",
                     "card_epoch", "sync_devices"} and s["sync_devices"] is True, f"setting keys {sorted(s)}")
    check(s["rooms"] == [{"id": CH, "kind": "global", "name": "Global", "open": True, "notify_closed": "none"}]
          and s["dms_open"] is True and s["dms_notify_closed"] == "none", "fresh install: global room open, DMs open")
    check(not d.exists(), "loading settings creates nothing")
    s["relays"] = ["wss://A.example/", "http://bad", "wss://b.example", "wss://a.example"]
    s["pow_min"] = 8
    s["enabled"] = True
    s["dms_open"] = "yes"
    s["rooms"] = [{"kind": "named", "name": "Macro Desk", "open": False, "notify_closed": "loud"},
                  {"kind": "named", "name": "bad name!"}, {"kind": "private", "id": "zz"}, "junk",
                  {"kind": "global", "open": False, "notify_closed": "all"},
                  {"kind": "private", "id": "ab" * 32, "name": "Desk\u202e\x07 one", "open": True}]
    st.save_settings(s)
    raw = json.loads((d / "settings.json").read_text(encoding="utf-8"))
    check("enabled" not in raw, "D1: enabled is never written")
    s2 = st.load_settings()
    check(s2["relays"] == ["wss://a.example", "wss://b.example"], "relays validated and de-duplicated")
    check(s2["pow_min"] == 8 and s2["dms_open"] is True, "types sanitized")
    macro = room.derive_room(K.ROOM_SEED, "macro-desk")
    check(s2["rooms"] == [{"id": CH, "kind": "global", "name": "Global", "open": False, "notify_closed": "all"},
                          {"id": macro.room_id, "kind": "named", "name": "macro-desk", "open": False,
                           "notify_closed": "none"},
                          {"id": "ab" * 32, "kind": "private", "name": "Desk one", "open": True,
                           "notify_closed": "none"}],
          f"rooms sanitized: global first, slugs normalised, bad entries dropped (got {s2['rooms']})")
    check(sanitize_settings({"rooms": []})["rooms"][0]["kind"] == "global", "the global room can never be removed")
    many = [{"kind": "named", "name": f"r{i}"} for i in range(40)]
    check(len(sanitize_settings({"rooms": many})["rooms"]) == K.MAX_ROOMS, "at most MAX_ROOMS rooms")
    (d / "settings.json").write_text("{broken", encoding="utf-8")
    check(st.load_settings()["rooms"][0]["open"] is True, "corrupt settings -> defaults")
    (d / "settings.json").write_text(json.dumps({"enabled": True, "relays": list(K.LEGACY_DEFAULT_RELAYS)}),
                                     encoding="utf-8")
    check(st.load_settings()["relays"] == list(K.DEFAULT_RELAYS), "legacy default relays migrated on load")
    check(sanitize_settings({"relays": list(K.LEGACY_DEFAULT_RELAYS)})["relays"] == list(K.DEFAULT_RELAYS),
          "legacy default relays migrated in sanitize_settings")
    partial = ["wss://offchain.pub", "wss://relay.snort.social"]
    extended = list(K.LEGACY_DEFAULT_RELAYS) + ["wss://custom.example"]
    check(sanitize_settings({"relays": partial})["relays"] == partial, "partial custom relay list preserved")
    check(sanitize_settings({"relays": extended})["relays"] == extended, "extended custom relay list preserved")
    st.close()


def _ev_row(i, kind=42, created_at=None, pubkey=PK_A, tags=None, content="c"):
    return {"id": hashlib.sha256(f"ev{i}".encode()).hexdigest(), "kind": kind, "pubkey": pubkey,
            "created_at": created_at if created_at is not None else NOW - 10000 + i, "tags": tags or [],
            "content": content, "sig": "00" * 64}


def test_event_store():
    d = make_tmp_dir("chat-db-") / "chat"
    st = ChatStore(d)
    check(st.latest_seq() == 0 and not d.exists(), "empty store, nothing created")
    s1 = st.insert_event(_ev_row(1), scope="room", peer=CH)
    s2 = st.insert_event(_ev_row(2), scope="room", peer=CH, reply_to=_ev_row(1)["id"])
    check(isinstance(s1, int) and s2 > s1, "insert returns increasing seq")
    check(st.insert_event(_ev_row(1), scope="room", peer=CH) is None, "duplicate id ignored")
    s3 = st.insert_event(_ev_row(3, pubkey=PK_B), scope="dm", peer=PK_B)
    check(st.latest_seq() == s3, "latest_seq")
    rows = st.query_events(0, "all", "", 10)
    check([r["seq"] for r in rows] == [s1, s2, s3], "query all ordered by seq")
    check([r["seq"] for r in st.query_events(s1, "room", "", 10)] == [s2], "cursor + scope")
    check(st.query_events(0, "room", "", 10)[1]["reply_to"] == _ev_row(1)["id"], "reply_to stored")
    check([r["seq"] for r in st.query_events(0, "dm", PK_B, 10)] == [s3], "peer filter")
    check(len(st.query_events(0, "all", "", 1)) == 1, "limit")
    check(not st.mark_deleted(_ev_row(1)["id"], PK_B), "delete by another author refused")
    check(st.mark_deleted(_ev_row(1)["id"], PK_A), "delete by the author")
    r1 = st.query_events(0, "room", "", 10)[0]
    check(r1["deleted"] and r1["content"] == "", "deleted row hides content")
    # a deletion stored first marks a late-arriving target
    target = _ev_row(9)
    dele = _ev_row(10, kind=5, tags=[["e", target["id"]], ["k", "42"]], content="")
    st.insert_event(dele, scope="deletion")
    st.insert_event(target, scope="room", peer=CH)
    check([r for r in st.query_events(0, "room", "", 50) if r["id"] == target["id"]][0]["deleted"],
          "late target of an earlier deletion is marked deleted")
    # profiles
    check(st.upsert_profile(PK_A, "alice", "a", 100), "profile inserted")
    check(not st.upsert_profile(PK_A, "old", "o", 50), "older profile ignored")
    check(st.upsert_profile(PK_A, "alice2", "a2", 200), "newer profile replaces")
    check(st.get_profiles([PK_A])[PK_A]["name"] == "alice2", "get_profiles")
    # cursors
    st.update_cursor("wss://r.example", "room", 500, now=1000)
    st.update_cursor("wss://r.example", "room", 400, now=1000)
    check(st.get_cursor("wss://r.example", "room") == 500, "cursor is monotonic")
    st.update_cursor("wss://r.example", "room", 5000, now=1000)
    check(st.get_cursor("wss://r.example", "room") == 1000, "cursor capped at now")
    check(st.get_cursor("wss://r.example", "other") is None, "unknown cursor")
    # acks, mutes, meta
    st.record_ack("ab" * 32, "wss://r.example", True, "")
    st.record_ack("ab" * 32, "wss://s.example", False, "blocked: no")
    acks = st.get_acks("ab" * 32)
    check(acks["wss://r.example"]["ok"] is True and acks["wss://s.example"]["message"] == "blocked: no", "acks")
    st.set_mute("self", "pubkey", PK_B, "spam")
    check(st.list_mutes("self") == [{"source": "self", "target_type": "pubkey", "target": PK_B, "reason": "spam",
                                     "updated_at": st.list_mutes("self")[0]["updated_at"]}], "mutes")
    st.remove_mute("self", "pubkey", PK_B)
    check(st.list_mutes() == [], "mute removed")
    st.set_meta("k", "v")
    check(st.get_meta("k") == "v" and st.get_meta("missing", "d") == "d", "meta")
    st.close()
    st2 = ChatStore(d)
    check(st2.latest_seq() == s3 + 2 and st2.get_cursor("wss://r.example", "room") == 1000, "store persists")
    st2.close()


def test_retention():
    d = make_tmp_dir("chat-ret-") / "chat"
    st = ChatStore(d, retention={"room": 10, "dm_per_thread": 3, "dm_threads": 2, "profiles": 4, "every": 1000})
    for i in range(30):
        st.insert_event(_ev_row(i), scope="room", peer=CH)
    peers = [hashlib.sha256(f"peer{p}".encode()).hexdigest() for p in range(4)]
    n = 100
    for p, peer in enumerate(peers):
        for j in range(5):
            st.insert_event(_ev_row(n, created_at=NOW - 5000 + p * 100 + j, pubkey=peer), scope="dm", peer=peer)
            n += 1
    for i in range(8):
        st.upsert_profile(hashlib.sha256(f"prof{i}".encode()).hexdigest(), f"n{i}", "", 1000 + i)
    out = st.enforce_retention()
    room = st.query_events(0, "room", "", 1000)
    check(len(room) == 10, "room capped at 10")
    check(sorted(r["created_at"] for r in room) == sorted(NOW - 10000 + i for i in range(20, 30)), "newest kept")
    dm = st.query_events(0, "dm", "", 1000)
    check(sorted({r["peer"] for r in dm}) == sorted(peers[2:]), "only the 2 most recent DM threads kept")
    check(all(len([r for r in dm if r["peer"] == p]) == 3 for p in peers[2:]), "3 messages per DM thread")
    check(len(st.get_profiles()) == 4, "profiles capped")
    check(isinstance(out, dict) and out.get("room") == 20, "retention reports deletions")
    # automatic retention every N inserts
    st2 = ChatStore(make_tmp_dir("chat-ret2-") / "chat", retention={"room": 5, "every": 10})
    for i in range(40):
        st2.insert_event(_ev_row(1000 + i), scope="room", peer=CH)
    check(len(st2.query_events(0, "room", "", 1000)) <= 14, "retention runs automatically every 10 inserts")
    st2.close()
    # retention runs when a store is opened
    st3 = ChatStore(d, retention={"room": 3})
    check(len(st3.query_events(0, "room", "", 1000)) == 3, "retention runs on open")
    # soft size cap: tiny cap deletes oldest events and terminates
    for i in range(200):
        st3.insert_event(_ev_row(5000 + i, content="p" * 1500), scope="room", peer=CH)
    before = len(st3.query_events(0, "all", "", 10000))
    st3.enforce_retention(room=100000, soft_cap_bytes=64 * 1024)
    after = st3.query_events(0, "all", "", 10000)
    check(len(after) < before, "soft cap deletes events")
    check(st3.db_used_bytes() <= 64 * 1024 or not after, "soft cap reached or store emptied")
    st.close()
    st3.close()


# ---------------------------------------------------------------------------------------------------------------
# service + fake relay
# ---------------------------------------------------------------------------------------------------------------
def test_subscribe_and_dedupe():
    r1, r2 = FakeRelay().start(), FakeRelay().start()
    shared = [msg(SK_A, f"hello {i}", created_at=NOW - 100 + i) for i in range(3)]
    only1, only2 = msg(SK_B, "one", created_at=NOW - 50), msg(SK_B, "two", created_at=NOW - 49)
    for e in shared:
        r1.add_event(w(e))
        r2.add_event(w(e))
    r1.add_event(w(only1))
    r2.add_event(w(only2))
    svc, _ = make_service([r1, r2])
    try:
        svc.enable()
        rows = collect(svc, 5)
        check(eose(svc, r1.url) and eose(svc, r2.url), "EOSE received from both relays")
        time.sleep(0.2)
        rows = room_rows(svc)
        ids = [r["id"] for r in rows]
        check(len(ids) == 5 and set(ids) == {e["id"] for e in shared + [only1, only2]}, "union, no duplicates")
        req = r1.reqs[0]
        check(req[0] == "room" and req[1] == [{"kinds": [42], "#e": [CH], "limit": 500}],
              "room REQ filter: wraps of this room only (no global deletion filter)")
        check(not any("since" in f for f in req[1]), "first REQ has no since")
        check(all(r["scope"] == "room" and r["peer"] == CH for r in rows), "rows scoped to the room")
        check(svc.status()["enabled"] is True, "status enabled")
    finally:
        svc.shutdown()
        r1.stop()
        r2.stop()


def test_forged_and_invalid():
    r = FakeRelay().start()
    svc, _ = make_service([r])
    try:
        svc.enable()
        check(eose(svc, r.url), "EOSE")
        genuine_inner = msg(SK_A, "genuine")
        genuine = w(genuine_inner)
        r.inject(dict(genuine, content="forged"))           # real id, content changed -> id mismatch
        r.inject(dict(genuine, sig="11" * 64))              # real id, bad signature
        r.inject(raw_wrap(dict(genuine_inner, content="forged inner")))   # real inner id, forged inner
        r.inject(genuine)
        rows = collect(svc, 1)
        got = [x for x in rows if x["id"] == genuine_inner["id"]]
        check(len(got) == 1 and got[0]["content"] == "genuine", "forged copies did not poison the dedupe cache")
        bad = [
            dict(msg(SK_A, "badsig"), sig="22" * 64),
            dict(msg(SK_A, "badid"), id="33" * 32),
            resign(SK_A, dict(msg(SK_A, "x"), content="o" * 2001)),
            msg(SK_A, "future", created_at=int(time.time()) + 3600),
            msg(SK_A, "old", created_at=K.MIN_CREATED_AT - 10),
            resign(SK_A, dict(msg(SK_A, "tags"), tags=[["e", CH, "", "root"]] + [["t", str(i)] for i in range(40)])),
            resign(SK_A, dict(msg(SK_A, "longtag"), tags=[["e", CH, "", "root"], ["t", "q" * 600]])),
            msg(SK_A, "other channel", channel="cd" * 32),
            resign(SK_A, dict(msg(SK_A, "kind1"), kind=1)),
        ]
        for b in bad:
            r.inject(raw_wrap(b))
        r.inject(msg(SK_A, "cleartext kind 42"))
        r.push_raw("not json")
        r.push_raw('["EVENT"]')
        r.push_raw('["EVENT","room",{"id":"\\ud800"}]')
        r.push_raw('["EVENT","room",5]')
        r.push_raw('["OK"]')
        r.push_raw('["NOTICE",{"x":1}]')
        r.push_raw("[]")
        r.push_raw("{}")
        sentinel = msg(SK_B, "sentinel")
        r.inject(w(sentinel))
        rows = collect(svc, 2)
        ids = {x["id"] for x in rows}
        check(sentinel["id"] in ids, "sentinel after junk arrives (connection survives)")
        check(not ids & {b["id"] for b in bad}, "invalid, out-of-channel and non-room events dropped")
        check(len(rows) == 2, "exactly genuine + sentinel stored")
        r.inject(genuine)
        r.inject(w(genuine_inner))                          # the same inner, wrapped again
        sentinel2 = msg(SK_B, "sentinel 2")
        r.inject(w(sentinel2))
        rows = collect(svc, 3)
        check(len([x for x in rows if x["id"] == genuine_inner["id"]]) == 1 and len(rows) == 3,
              "re-sent and re-wrapped event deduped")
        check(svc.status()["dropped"] >= len(bad) + 2, "drops counted")
        check(health(svc, r.url)["connected"], "still connected")
    finally:
        svc.shutdown()
        r.stop()


def test_publish_acks():
    refuse = []                                            # the content is encrypted: refuse by switch
    r1 = FakeRelay(ok_policy=lambda ev: (False, "blocked: spam") if refuse else (True, "")).start()
    r2 = FakeRelay(ok_policy=lambda ev: None).start()      # never answers
    secrets = []
    svc, _ = make_service([r1], on_secret=secrets.append)
    try:
        try:
            svc.send_room_message("no identity yet")
            check(False, "sending needs an identity")
        except ValueError:
            check(True, "sending needs an identity")
        info = svc.generate_identity(passphrase=PASS)
        check(len(info["pubkey"]) == 64 and info["npub"].startswith("npub1"), "identity generated")
        check(len(secrets) == 2 and any(s.startswith("nsec1") for s in secrets), "on_secret got hex and nsec")
        svc.enable()
        check(eose(svc, r1.url), "EOSE")
        res = svc.send_room_message("hello world")
        ev = res["event"]
        check(res["relays"][r1.url]["status"] == "ok", "OK true -> ok")
        check(E.validate_event(ev)[0] and ev["pubkey"] == info["pubkey"], "inner event valid")
        outer = res["outer"]
        check(outer["kind"] == 42 and outer["pubkey"] != info["pubkey"] and "hello world" not in json.dumps(outer),
              "the relay gets an opaque wrap")
        check(r1.published_ids().count(outer["id"]) == 1 and ev["id"] not in r1.published_ids(),
              "relay received the wrap once, never the inner event")
        check(svc.store.get_acks(outer["id"])[r1.url]["ok"] is True, "wrap ack stored")
        check(svc.store.get_acks(ev["id"])[r1.url]["ok"] is True, "ack stored")
        check(ev["id"] in {x["id"] for x in room_rows(svc)}, "own message stored locally")
        refuse.append(1)
        res2 = svc.send_room_message("spam here")
        refuse.clear()
        st2 = res2["relays"][r1.url]
        check(st2["status"] == "rejected" and st2["message"] == "blocked: spam", "OK false -> rejected + message")
        check(svc.store.get_acks(res2["event"]["id"])[r1.url]["ok"] is False, "rejection stored")
        for bad in ("", "   ", "x" * 2001):
            try:
                svc.send_room_message(bad)
                check(False, "invalid content rejected")
            except ValueError:
                check(True, "invalid content rejected")
        try:
            svc.send_room_message("hi", extra_tags=[["client", "x"]])
            check(False, "client tag refused")
        except ValueError:
            check(True, "client tag refused")
        rep = svc.send_room_message("reply", reply_to=ev["id"])
        check(["p", info["pubkey"], ""] in rep["event"]["tags"] and E.extract_channel_refs(rep["event"])[1] == ev["id"],
              "reply carries e reply + p tags")
        # one OK true is enough; a silent relay stays pending
        svc.update_settings(relays=[r1.url, r2.url])
        check(eose(svc, r2.url), "second relay subscribed")
        saved_wait = K.PUBLISH_WAIT_SEC
        K.PUBLISH_WAIT_SEC = 10.0          # a silent relay would hold the send this long: returning well before proves the early exit
        try:
            t0 = time.monotonic()
            res3 = svc.send_room_message("fast")
            dt = time.monotonic() - t0
        finally:
            K.PUBLISH_WAIT_SEC = saved_wait
        check(res3["relays"][r1.url]["status"] == "ok" and res3["relays"][r2.url]["status"] == "pending",
              "ok + pending")
        check(dt < 5.0, f"returns on the first OK true, not after the 10 s wait ({dt:.2f} s)")
        # delete
        dres = svc.delete_message(ev["id"], "typo")
        check(dres["event"]["kind"] == 5 and dres["relays"][r1.url]["status"] == "ok", "deletion published")
        row = [x for x in svc.store.query_events(0, "room", "", 100) if x["id"] == ev["id"]][0]
        check(row["deleted"], "deleted locally")
        n_sent = len(r1.received_events)
        pres = svc.update_profile("  alice\x07 ")
        check(pres == {"pubkey": info["pubkey"], "name": "alice"}
              and svc.store.get_profiles([info["pubkey"]])[info["pubkey"]]["name"] == "alice",
              "D5: the profile name is stored locally")
        time.sleep(0.2)
        check(len(r1.received_events) == n_sent and not [e for e in r1.received_events if e.get("kind") == 0],
              "D5: no kind 0 published")
        named = svc.send_room_message("with my name")
        check(["name", "alice"] in named["event"]["tags"], "the name rides inside the inner message")
    finally:
        svc.shutdown()
        r1.stop()
        r2.stop()


def test_reconnect_and_resume():
    r = FakeRelay().start()
    base = [msg(SK_A, f"m{i}", created_at=NOW - 60 + i) for i in range(3)]
    for e in base:
        r.add_event(w(e))
    svc, d = make_service([r])
    try:
        svc.enable()
        check(len(collect(svc, 3)) == 3 and eose(svc, r.url), "initial backfill")
        check(wait_until(lambda: svc.store.get_cursor(r.url, "room") == NOW - 58), "cursor = newest after EOSE")
        conns = r.connection_count()
        r.drop_clients()
        check(wait_until(lambda: r.client_count() == 0 or r.connection_count() > conns), "relay dropped the client")   # it may be back already
        while_down = msg(SK_B, "while down", created_at=NOW - 30)
        r.add_event(w(while_down))
        check(wait_until(lambda: r.connection_count() > conns and len(r.reqs) >= 2), "client reconnected")
        live = msg(SK_B, "live after reconnect", created_at=NOW - 20)
        check(eose(svc, r.url), "EOSE after reconnect")
        check(wait_until(lambda: svc.store.get_cursor(r.url, "room") == NOW - 30),
              "the second connection's backfill reached EOSE (cursor = the event sent while down)")
        r.add_event(w(live))
        rows = collect(svc, 5)
        check({x["id"] for x in rows} == {e["id"] for e in base + [while_down, live]} and len(rows) == 5,
              "no loss and no duplicates across the reconnect")
        check(wait_until(lambda: svc.store.get_cursor(r.url, "room") == NOW - 20), "cursor = the live event before shutdown")
        since = [f for sid, f in r.reqs if sid == "room"][-1][0].get("since")      # its pages ask on subscriptions of their own
        check(since == NOW - 58 - K.RESUME_OVERLAP_SEC, "reconnect REQ resumes at cursor - 600")
        check(health(svc, r.url)["reconnects"] >= 1, "reconnect counted")
    finally:
        svc.shutdown()
    # restart from the same folder: persisted cursors, late older event inside the overlap window
    late = msg(SK_A, "late but older", created_at=NOW - 55)
    newer = msg(SK_A, "newer", created_at=NOW - 5)
    r.add_event(w(late))
    r.add_event(w(newer))
    svc2 = ChatService(d, backoff_base=0.05, backoff_max=0.2)
    try:
        svc2.enable()
        rows = collect(svc2, 7)
        check(eose(svc2, r.url), "EOSE after restart")
        time.sleep(0.2)
        rows = room_rows(svc2)
        check(len(rows) == 7 and len({x["id"] for x in rows}) == 7, "restart: all events exactly once")
        since = [f for sid, f in r.reqs if sid == "room"][-1][0].get("since")
        check(since == NOW - 20 - K.RESUME_OVERLAP_SEC, "restart REQ resumes from the persisted cursor")
    finally:
        svc2.shutdown()
        r.stop()


def test_nip42_auth():
    plain = FakeRelay(send_challenge=True).start()
    read_auth = FakeRelay(auth_required="read").start()
    read_auth.add_event(w(msg(SK_B, "members only", created_at=NOW - 5)))
    svc, _ = make_service([plain])
    try:
        info = svc.generate_identity(passphrase=PASS)
        svc.enable()
        check(eose(svc, plain.url), "EOSE")
        res = svc.send_room_message("hi")
        check(res["relays"][plain.url]["status"] == "ok", "published")
        time.sleep(0.2)
        check(plain.challenges_sent() >= 1 and plain.auth_events == [], "challenge alone never triggers AUTH")
        svc.update_settings(relays=[plain.url, read_auth.url])
        rows = collect(svc, 2)
        check(any(x["content"] == "members only" for x in rows), "auth-required REQ retried after AUTH")
        check(len(read_auth.auth_events) == 1, "exactly one AUTH")
        a = read_auth.auth_events[0]
        check(E.validate_event(a)[0] and a["kind"] == 22242 and a["pubkey"] == info["pubkey"], "AUTH event valid")
        tags = {t[0]: t[1] for t in a["tags"]}
        check(tags.get("relay") == read_auth.url and tags.get("challenge") in read_auth.challenge_values(),
              "AUTH tags: relay + challenge")
        order = read_auth.log_kinds()
        check(order.index(("out", "CLOSED")) < order.index(("in", "AUTH")), "AUTH only after CLOSED auth-required")
        check(plain.auth_events == [], "the plain relay still saw no AUTH")
    finally:
        svc.shutdown()
        plain.stop()
        read_auth.stop()
    write_auth = FakeRelay(auth_required="write").start()
    stubborn = FakeRelay(auth_required="always-write").start()
    svc, _ = make_service([write_auth])
    try:
        svc.generate_identity(passphrase=PASS)
        svc.enable()
        check(eose(svc, write_auth.url), "EOSE without auth on a write-auth relay")
        check(write_auth.auth_events == [], "no AUTH before an auth-required answer")
        res = svc.send_room_message("needs auth")
        check(res["relays"][write_auth.url]["status"] == "ok", "OK false auth-required -> AUTH -> retry -> ok")
        check(len(write_auth.auth_events) == 1, "one AUTH for the publish")
        check(write_auth.published_ids().count(res["outer"]["id"]) == 2, "event sent twice (original + retry)")
        svc.update_settings(relays=[stubborn.url])
        check(eose(svc, stubborn.url), "EOSE on the stubborn relay")
        res = svc.send_room_message("still refused")
        st = res["relays"][stubborn.url]
        check(st["status"] == "rejected" and st["message"].startswith("auth-required:"), "retry once, then rejected")
        check(len(stubborn.auth_events) == 1, "AUTH sent once only")
        check(stubborn.published_ids().count(res["outer"]["id"]) == 2, "no retry loop")
    finally:
        svc.shutdown()
        write_auth.stop()
        stubborn.stop()

    for good in ("auth-required: login", "ERROR: auth-required: requested filter requires authentication",
                 "  error:  auth-required: x"):
        check(is_auth_required(good) is True, f"is_auth_required accepts {good!r}")
    for bad in ("", "restricted: pay", "blocked: auth-required: spoof", "ERROR: blocked: auth-required: spoof"):
        check(is_auth_required(bad) is False, f"is_auth_required rejects {bad!r}")

    err_read = FakeRelay(auth_required="read",
                         auth_msg="ERROR: auth-required: requested filter requires authentication").start()
    err_read.add_event(w(msg(SK_B, "strfry dm/read", created_at=NOW - 5)))
    err_write = FakeRelay(auth_required="write", auth_msg="ERROR: auth-required: write auth needed").start()
    spoof = FakeRelay(auth_required="write", auth_msg="blocked: auth-required: spoof").start()
    svc, _ = make_service([err_read])
    try:
        svc.generate_identity(passphrase=PASS)
        svc.enable()
        rows = collect(svc, 1)
        check(any(x["content"] == "strfry dm/read" for x in rows), "ERROR: auth-required REQ retried after AUTH")
        check(len(err_read.auth_events) == 1, "exactly one AUTH for ERROR: CLOSED")
        svc.update_settings(relays=[err_write.url, spoof.url])
        check(eose(svc, err_write.url) and eose(svc, spoof.url), "EOSE on write relays")
        res = svc.send_room_message("strfry write")
        check(res["relays"][err_write.url]["status"] == "ok", "ERROR: auth-required OK -> AUTH -> ok")
        check(len(err_write.auth_events) == 1, "one AUTH for ERROR: OK")
        # publish() returns on the first OK true (err_write), possibly before spoof's rejection arrives: wait for its ack
        check(res["relays"][spoof.url]["status"] in ("rejected", "pending"), f"spoof answered or pending ({res['relays'][spoof.url]})")
        oid = res["outer"]["id"]
        check(wait_until(lambda: (svc.store.get_acks(oid).get(spoof.url) or {}).get("ok") is False), "spoof's rejection stored")
        ack = svc.store.get_acks(oid).get(spoof.url) or {}
        check(ack.get("ok") is False and "spoof" in (ack.get("message") or ""), f"spoofed prefix stays rejected ({ack})")
        check(spoof.auth_events == [], "spoofed auth-required substring never triggers AUTH")
    finally:
        svc.shutdown()
        err_read.stop()
        err_write.stop()
        spoof.stop()


def test_identity_service():
    d = make_tmp_dir("chat-ids-")
    seen = []
    svc = ChatService(d, on_secret=seen.append)
    try:
        nsec = crypto.nip19_encode("nsec", SK_A)
        for bad in ("", "nsec1qqqq", "zz" * 32, "00" * 32):
            try:
                svc.import_identity(bad, passphrase=PASS)
                check(False, "bad secret rejected")
            except ValueError as exc:
                check(bad not in str(exc) or not bad, "error does not echo the secret")
        info = svc.import_identity(nsec, passphrase=PASS)
        check(info["pubkey"] == PK_A and SK_A.hex() in seen and nsec in seen, "import nsec + on_secret")
        try:
            svc.import_identity(SK_B.hex(), passphrase=PASS)
            check(False, "existing identity is not replaced silently")
        except ValueError:
            check(True, "existing identity is not replaced silently")
        info = svc.import_identity(SK_B.hex(), passphrase=PASS, replace=True)
        check(info["pubkey"] == PK_B, "replace=True imports hex")
        exp = svc.export_identity("export pw")
        check(exp["ncryptsec"].startswith("ncryptsec1"), "export gives ncryptsec")
        check(crypto.nip49_decrypt(exp["ncryptsec"], "export pw")[0] == SK_B, "export decrypts")
        try:
            svc.export_identity("")
            check(False, "export needs a passphrase")
        except ValueError:
            check(True, "export needs a passphrase")
        ncs = crypto.nip49_encrypt(SK_A, "pw2", log_n=4)
        info = svc.import_identity(ncs, passphrase="pw2", replace=True)
        check(info["pubkey"] == PK_A, "import ncryptsec")
        svc.shutdown()
        seen.clear()
        svc = ChatService(d, on_secret=seen.append)
        check(svc.status()["identity"]["exists"], "identity persisted")
        if IS_WIN:
            check(svc.status()["identity"]["unlocked"] is False, "not unlocked until asked")
            svc.unlock_identity(None)
        else:
            try:
                svc.unlock_identity("wrong")
                check(False, "wrong passphrase rejected")
            except ValueError:
                check(True, "wrong passphrase rejected")
            svc.unlock_identity("pw2")       # an imported ncryptsec is stored under its own passphrase
        check(svc.status()["identity"]["pubkey"] == PK_A and SK_A.hex() in seen, "unlocked + on_secret")
    finally:
        svc.shutdown()
    # nothing on disk until something is saved
    svc = ChatService()
    try:
        st = svc.status()
        check(st["enabled"] is False and st["identity"]["exists"] is False, "default status")
        check(not local_paths.CHAT_DIR.exists(), "status() does not create local/chat")
    finally:
        svc.shutdown()


def test_long_poll():
    r = FakeRelay().start()
    svc, _ = make_service([r])
    try:
        svc.enable()
        check(eose(svc, r.url), "EOSE")
        cur = svc.wait_for_events(cursor=0)["cursor"]
        out = {}

        def poll(key, wait):
            t0 = time.monotonic()
            out[key] = svc.wait_for_events(cursor=cur, wait_sec=wait, scope="room")
            out[key + "_dt"] = time.monotonic() - t0

        t = threading.Thread(target=poll, args=("a", 15.0))
        t.start()
        time.sleep(0.2)
        e = msg(SK_A, "wake up")
        r.inject(w(e))
        t.join(10)
        check(not t.is_alive() and [x["id"] for x in out["a"]["events"]] == [e["id"]], "new event wakes the poll")
        check(out["a_dt"] < 8.0 and out["a"]["cursor"] == out["a"]["events"][-1]["seq"], "cursor advances")
        check(isinstance(out["a"]["profiles"], dict), "profiles map present")
        t0 = time.monotonic()
        res = svc.wait_for_events(cursor=out["a"]["cursor"], wait_sec=0.3)
        check(res["events"] == [] and 0.25 <= time.monotonic() - t0 < 5.0, "timeout returns empty")
        cur = out["a"]["cursor"]
        t = threading.Thread(target=poll, args=("b", 30.0))
        t.start()
        time.sleep(0.3)
        t0 = time.monotonic()
        svc.shutdown()
        t.join(10)
        dt = time.monotonic() - t0
        check(not t.is_alive() and out["b"]["events"] == [], "shutdown frees the blocked poll")
        check(dt < 5.0, f"shutdown wakes the 30 s poll in {dt:.2f} s")
        check(svc.wait_for_events(cursor=0, wait_sec=5)["events"] == [], "poll after shutdown returns at once")
    finally:
        svc.shutdown()
        r.stop()


def test_no_leaked_threads():
    left = wait_until(lambda: not (set(threading.enumerate()) - BASELINE_THREADS), 10.0)
    extra = set(threading.enumerate()) - BASELINE_THREADS
    check(left or not extra, f"no leaked threads: {[t.name for t in extra]}")


if __name__ == "__main__":
    test_constants_and_paths()
    test_builders()
    test_validate()
    test_relay_url_guard()
    test_identity_store()
    test_settings_store()
    test_event_store()
    test_retention()
    test_subscribe_and_dedupe()
    test_forged_and_invalid()
    test_publish_acks()
    test_reconnect_and_resume()
    test_nip42_auth()
    test_identity_service()
    test_long_poll()
    test_no_leaked_threads()
    done("test_chat_service")
