"""Libre Chat joining in two steps, against the in-process fake relay (made-up keys).

Covers: the preflight tells what a join would do and leaves no trace on disk, in memory or on the network, for each state of
the folder; a cancel wins before, during and after its join, also the one that arrives first; a key made on the way is kept and
named; a join that failed leaves the chat off; a damaged key file is called damaged, never a wrong passphrase, on both systems;
rooms that came without a click carry their reason; server.py answers the preflight without starting the chat.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import test_chat_keys as base
from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

from nostr_fake_relay import FakeRelay  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import http_api, join, room  # noqa: E402
from chat import store as ST  # noqa: E402
from chat.service import ChatService  # noqa: E402

PASS, SK_A, PK_A = base.PASS, base.SK_A, base.PK_A
_ids = [0]


def new_id():
    _ids[0] += 1
    return f"join-test-{_ids[0]:04d}"


def tree(path):
    """Every file of a folder with its content and times."""
    return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in Path(path).iterdir()} if Path(path).exists() else None


def api(svc, method, path, body=None, query=""):
    keep, http_api._svc = http_api._svc, svc
    try:
        return http_api.handle(method, path, query, None if body is None else json.dumps(body).encode())[:2]
    finally:
        http_api._svc = keep


def do_join(svc, join_id=None, **body):
    return api(svc, "POST", "/api/chat/join", {"join_id": join_id or new_id(), **body})


def cancel(svc, join_id):
    return api(svc, "POST", "/api/chat/join", {"join_id": join_id, "action": "cancel"})


def folder(relay, platform="linux", identity=True):
    """A chat folder used before. -> path"""
    base.on(platform)
    path = make_tmp_dir("chat-join-")
    svc = ChatService(path)
    if identity:
        svc.import_identity(SK_A.hex(), PASS)
    svc.update_settings(relays=[relay.url], dm_relays=[relay.url])
    svc.shutdown()
    return path


def service(path):
    return ChatService(path, backoff_base=0.05, backoff_max=0.1)


def is_off(svc, relay):
    return svc._pool is None and relay.client_count() == 0


def wait_until(fn, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not fn():
        time.sleep(0.02)
    return fn()


# ---------------------------------------------------------------------------------------------------------------
# the first step
# ---------------------------------------------------------------------------------------------------------------
def test_preflight_leaves_no_trace():
    relay = FakeRelay().start()
    try:
        base.on("linux")
        nowhere = make_tmp_dir("chat-join-") / "chat"
        p = join.preflight(nowhere)
        check(not nowhere.exists(), "a new user: not even the chat folder is made")
        check(p["identity"] == {"state": "none", "format": ""} and p["room_relays"] == list(K.DEFAULT_RELAYS) and p["dm_relays"] == []
              and [r["kind"] for r in p["rooms"]] == ["global"] and p["dms_open"] is True, f"what a first join would do (got {p})")
        for platform, state in (("linux", "passphrase"), ("win32", "ready")):
            path = folder(relay, platform)
            svc = service(path)
            svc.set_room_open(K.GLOBAL_CHANNEL_ID, False)
            svc.update_settings(dms_open=False)
            svc.shutdown()
            raw = json.loads((path / ST.SETTINGS_FILE).read_text("utf-8"))
            (path / ST.SETTINGS_FILE).write_text(json.dumps({**raw, "enabled": True, "use_moderator": True}), "utf-8")    # as 1.4 wrote it
            before = tree(path)
            p = join.preflight(path)
            check(p["identity"]["state"] == state and p["room_relays"] == [] and p["dm_relays"] == [],
                  f"{platform}: every chat closed, so a join contacts nobody (got {p})")
            check(tree(path) == before, f"{platform}: no file is written, changed or added")
            svc = service(path)
            svc.update_settings(dms_open=True)
            p = join.preflight(path)
            check(p["room_relays"] == [relay.url] and p["dm_relays"] == [relay.url] and set(svc._pool_relays()) == {relay.url},
                  f"{platform}: with private messages open the relays are named")
            svc.shutdown()
        path = folder(relay, "win32")
        base.on("linux")
        check(join.preflight(path)["identity"]["state"] == "foreign", "a key made on Windows, seen on a Mac")
        check(relay.connection_count() == 0, "no relay was contacted")
    finally:
        relay.stop()


def test_server_answers_without_the_chat():
    """In a process of its own: the server before anything of the chat was used."""
    code = """
import http.client, json, sys, threading
from _common import TMP_LOCAL
import local_paths, server
class S(server.ThreadingHTTPServer): daemon_threads = True
h = S(("127.0.0.1", 0), server.Handler); port = h.server_address[1]
threading.Thread(target=h.serve_forever, daemon=True).start()
def ask(method, path, body=None, site="same-origin"):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, json.dumps(body) if body is not None else None, {"Origin": f"http://127.0.0.1:{port}", "Sec-Fetch-Site": site})
    r = c.getresponse(); return r.status, json.loads(r.read() or b"null")
out = [ask("GET", "/api/chat/preflight", site="cross-site")[0], ask("GET", "/api/chat/preflight"), server._chat_api is None,
       "websockets" in sys.modules or "chat.http_api" in sys.modules, local_paths.CHAT_DIR.exists(),
       ask("POST", "/api/chat/preflight", {})[0], ask("POST", "/api/chat/join", {"join_id": "x"})[0],
       ask("POST", "/api/chat/join", {"join_id": "early-cancel", "action": "cancel"}), ask("GET", "/api/chat/status")[1]["enabled"],
       ask("POST", "/api/chat/join", {"join_id": "early-cancel", "create": True})[1]["code"], ask("GET", "/api/chat/feed")[0]]
print(json.dumps(out))
"""
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=Path(__file__).parent, capture_output=True, text=True, timeout=60)
    check(r.returncode == 0, f"the server ran (got {r.stderr[-300:]})")
    foreign, (st, p), unloaded, loaded, made, post, bad, (cst, c), enabled, code, feed = json.loads(r.stdout.strip().splitlines()[-1])
    check(foreign == 403, "another site is refused")
    check(st == 200 and p["enabled"] is False and p["identity"]["state"] == "none" and len(p["room_relays"]) >= 1, f"the preflight (got {st} {p})")
    check(unloaded and not loaded and not made, "answered without the chat service, without the relay code and without a folder")
    check(post == 409 and bad == 400, f"only GET asks; a join needs its name (got {post} {bad})")
    check(cst == 200 and c["cancelled"] and enabled is False and code == "join_cancelled" and feed == 409, "a cancel may come before its join")


# ---------------------------------------------------------------------------------------------------------------
# the second step
# ---------------------------------------------------------------------------------------------------------------
def test_join():
    relay = FakeRelay().start()
    try:
        svc = service(folder(relay))
        for body, st, code in (({}, 409, "passphrase_needed"), ({"passphrase": "wrong one"}, 401, "bad_passphrase"),
                               ({"passphrase": PASS, "name": "x" * 65}, 400, "invalid_profile"), ({"passphrase": PASS, "create": 1}, 400, "bad_request")):
            got = do_join(svc, **body)
            check(got[0] == st and got[1]["code"] == code and is_off(svc, relay) and svc._sk is None, f"{code}: the chat is as before (got {got})")
        a = new_id()
        st, j = do_join(svc, a, passphrase=PASS, name="Alice")
        check(st == 200 and j["enabled"] and j["identity"]["pubkey"] == PK_A and j["identity"]["name"] == "Alice" and j["join"] == {"join_id": a, "created": False, "turned_on": True},
              f"joined (got {st} {j.get('join')})")
        check(wait_until(lambda: relay.client_count() == 1), "and connected")
        st, j = do_join(svc, a, passphrase=PASS)
        check(st == 200 and j["join"]["turned_on"] is False, "the same request twice is one join")
        svc.disable()
        st, j = do_join(svc, a, passphrase=PASS)
        check(st == 409 and j["code"] == "join_cancelled" and svc._pool is None, "a request that comes again after the chat was turned off does nothing")
        svc.shutdown()

        svc = service(folder(relay, identity=False))
        st, j = do_join(svc)
        check(st == 409 and j["code"] == "no_identity" and svc.store.identity_format() is None, "no key is made unless it is asked for")
        st, j = do_join(svc, create=True)
        check(st == 409 and j["code"] == "passphrase_needed" and svc.store.identity_format() is None, "a new key needs a passphrase here")
        st, j = do_join(svc, create=True, passphrase=PASS)
        check(st == 200 and j["join"]["created"] and j["identity"]["exists"], "a new key, and joined")
        svc.shutdown()
        svc = service(folder(relay, "win32", identity=False))
        check(do_join(svc, create=True)[0] == 200, "on Windows without a passphrase")
        svc.shutdown()
        for bad in (None, 5, "short", "a b c d e f g h", "x" * 65):
            check(api(svc, "POST", "/api/chat/join", {"join_id": bad})[0] == 400, f"join_id {str(bad)[:10]} -> 400")
    finally:
        relay.stop()


def test_cancel_wins():
    relay = FakeRelay().start()
    try:
        # before
        svc = service(folder(relay))
        a = new_id()
        check(cancel(svc, a) == (200, {"join_id": a, "cancelled": True, "turned_off": False, "enabled": False}), "cancelled before it came")
        st, j = do_join(svc, a, passphrase=PASS)
        check(st == 409 and j["code"] == "join_cancelled" and is_off(svc, relay) and svc._sk is None, "it never starts")
        # while the passphrase is being checked
        a, at, go = new_id(), threading.Event(), threading.Event()
        svc._race_hook = lambda stage, key: stage == "join" and (at.set(), go.wait(8))
        out = []
        t = threading.Thread(target=lambda: out.append(svc_join(svc, a)))
        t.start()
        check(at.wait(8), "the join has opened the key and is about to connect")
        t0 = time.monotonic()
        res = svc.cancel_join(a)
        check(time.monotonic() - t0 < 1 and not res["turned_off"], "the cancel is answered at once")
        go.set()
        t.join(8)
        check(out == ["join_cancelled"] and svc._sk is None and is_off(svc, relay), f"the late success counts for nothing (got {out})")
        svc._race_hook = None
        # after
        a = new_id()
        check(do_join(svc, a, passphrase=PASS)[0] == 200 and wait_until(lambda: relay.client_count() == 1), "joined")
        st, j = cancel(svc, a)
        check(st == 200 and j["turned_off"] is True and j["enabled"] is False and wait_until(lambda: is_off(svc, relay)), f"a cancel that comes too late turns it off (got {j})")
        check(cancel(svc, a)[1]["turned_off"] is False, "again: nothing more")
        # after, but someone else wants it on
        for other in (lambda: svc.enable(), lambda: do_join(svc)):
            a = new_id()
            do_join(svc, a)
            other()
            check(cancel(svc, a)[1] == {"join_id": a, "cancelled": True, "turned_off": False, "enabled": True}, "another window joined too: the chat stays on")
            svc.disable()
        svc.shutdown()
        # with a key made on the way
        svc = service(folder(relay, identity=False))
        a = new_id()
        svc._race_hook = lambda stage, key: stage == "join" and svc.cancel_join(key)
        st, j = do_join(svc, a, passphrase=PASS, create=True)
        check(st == 409 and j["code"] == "join_cancelled" and j["created"] is True and is_off(svc, relay), f"cancelled after the key was saved: said so (got {st} {j})")
        check(svc.store.load_identity(PASS) == svc._sk, "the key is kept")
        for i in range(600):
            svc.cancel_join(f"flood-{i:06d}")
        check(len(svc._join_no) <= join.CANCELLED_KEPT, "remembered cancels stay few")
        svc.shutdown()
    finally:
        relay.stop()


def svc_join(svc, join_id):
    try:
        return svc.join(join_id, PASS)
    except ValueError as e:
        return e.code


def test_many_races():
    """Join and cancel at once, thirty times: whatever comes first, a cancelled join never leaves the chat on."""
    relay = FakeRelay().start()
    svc = service(folder(relay, "win32"))
    try:
        for i in range(30):
            a = new_id()
            ts = [threading.Thread(target=svc_join, args=(svc, a)), threading.Thread(target=svc.cancel_join, args=(a,))]
            for t in ts if i % 2 else ts[::-1]:
                t.start()
            for t in ts:
                t.join(10)
            assert svc._pool is None, f"round {i}: the chat is on after its join was cancelled"
        check(wait_until(lambda: is_off(svc, relay)), "off after each of 30 rounds")
    finally:
        svc.shutdown()
        relay.stop()


# ---------------------------------------------------------------------------------------------------------------
# a damaged key file
# ---------------------------------------------------------------------------------------------------------------
def test_damaged_key():
    relay = FakeRelay().start()
    try:
        for platform, name in (("win32", ST.IDENTITY_DPAPI), ("linux", ST.IDENTITY_NIP49)):
            path = folder(relay, platform)
            good = (path / name).read_bytes()
            for what, data in (("one byte changed", good[:70] + bytes([good[70] ^ 1]) + good[71:]), ("cut off", good[:50]), ("empty", b"")):
                if platform == "win32" and what == "one byte changed":
                    data = b"X" + good[1:]                      # the real DPAPI refuses any change; the stand-in checks its tag
                (path / name).write_bytes(data)
                svc = service(path)
                check(join.preflight(path)["identity"]["state"] == "damaged", f"{platform}, {what}: the preflight says so")
                for method, route, body in (("POST", "/api/chat/enable", {"enabled": True, "passphrase": PASS}),
                                            ("POST", "/api/chat/join", {"join_id": new_id(), "passphrase": PASS}),
                                            ("POST", "/api/chat/join", {"join_id": new_id(), "passphrase": PASS, "create": True})):
                    st, j = api(svc, method, route, body)
                    check(st == 409 and j["code"] == "identity_damaged" and "passphrase" not in j["detail"].lower(), f"{platform}, {what}: {route} (got {st} {j})")
                check((path / name).read_bytes() == data and is_off(svc, relay), f"{platform}, {what}: the file is kept, the chat stays off")
                svc.shutdown()
            (path / name).write_bytes(good)
            svc = service(path)
            check(do_join(svc, passphrase=PASS)[0] == 200, f"{platform}: the file put back opens")
            svc.shutdown()
        svc = service(folder(relay))
        check(api(svc, "POST", "/api/chat/enable", {"enabled": True, "passphrase": "nope"})[1]["code"] == "bad_passphrase", "a wrong passphrase is still called that")
        svc.shutdown()
    finally:
        relay.stop()


# ---------------------------------------------------------------------------------------------------------------
# rooms that came without a click
# ---------------------------------------------------------------------------------------------------------------
def test_reason_on_the_room():
    base.on("linux")
    path = make_tmp_dir("chat-join-")
    svc = ChatService(path)
    svc.import_identity(SK_A.hex(), PASS)
    old = room.new_room_secret()
    code = room.encode_invite(old, "Desk", owner=base.PK_B)
    rid = svc.join_invite(code)["id"]
    check("joined_by" not in svc._public_room(rid), "a room joined here has no reason to give")
    new = room.new_room_secret()
    check(svc._on_room_rotate(base.PK_B, rid, room.seal_rotation(old, room.encode_invite(new, "Desk", owner=base.PK_B))), "its owner moves it")
    moved = next(r for r in svc.list_rooms() if r.get("joined_by"))
    check(moved["joined_by"] == "moved" and svc._public_room(rid)["moved_to"] == moved["id"] and "joined_by" not in svc._public_room(rid),
          f"the new room says why it is here (got {moved})")
    named = room.derive_room(K.ROOM_SEED, "macro")
    other = room.new_room_secret()
    priv = room.derive_private_room(other, "Rates")
    svc._sync_apply_one("room:" + named.room_id, {"value": {"kind": "named", "name": "macro"}, "deleted": False, "updated_at": 5})
    svc._sync_apply_one("room:" + priv.room_id, {"value": {"kind": "private", "name": "Rates", "secret": other.hex(), "owner": None, "moved_to": None},
                                                 "deleted": False, "updated_at": 5})
    check([svc._public_room(i)["joined_by"] for i in (named.room_id, priv.room_id)] == ["synced", "synced"], "rooms of the user's other device say so")
    svc.shutdown()
    svc = ChatService(path)
    svc.unlock_identity(PASS)
    check({r["name"]: r.get("joined_by") for r in svc.list_rooms()}.items() >= {"macro": "synced", "Rates": "synced"}.items(), "also after a restart")
    svc.join_named_room("macro")
    svc.join_invite(room.encode_invite(other, "Rates"))
    check(all("joined_by" not in svc._public_room(i) for i in (named.room_id, priv.room_id)), "until the user joins them here")
    raw = json.loads((path / ST.SETTINGS_FILE).read_text("utf-8"))
    raw["rooms"][1]["joined_by"] = "<b>anything</b>"
    check("joined_by" not in ST.sanitize_settings(raw)["rooms"][1], "only known reasons are read")
    svc.shutdown()


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        t0 = time.monotonic()
        t()
        if os.environ.get("CHAT_TEST_TIMES"):
            print(f"{t.__name__} {time.monotonic() - t0:.1f} s")
    done("test_chat_join")
