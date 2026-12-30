"""Chat HTTP API (/api/chat/*, terminal/chat/http_api.py), offline, against the in-process fake relay.

Covers: the disabled state answers without importing the chat package, even with a stale `enabled: true` saved by an
earlier version; Host / same-origin guards (extra origins included), HEAD and OPTIONS refusals and the 16 KiB body cap;
chat requests never use a view (/x/*) slot; at most 4 long-polls, all woken at once by shutdown_chat(), after which a
fresh service starts off; the full flow (enable, settings, identity, local profile name, send, feed, export, local
mutes, delete, private room invite code, disable, no_identity, all_relays_down, rate limit); no secret key and no room
invite code in any answer (but the invite_code one) or log file; no kind 0 / 43 / 44 / 10000 ever published;
redact.register_secret and the nsec / ncryptsec / ltroom patterns; project_check's Nostr secret scan.
"""

import contextlib
import hashlib
import http.client
import io
import json
import os
import sys
import threading
import time

from _common import TMP_LOCAL, check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402
import redact  # noqa: E402
import server  # noqa: E402

check(local_paths.CHAT_DIR.resolve().is_relative_to(TMP_LOCAL.resolve()), "the chat folder is the temporary local/ folder")
check("chat" not in sys.modules, "importing the UI server does not import the chat package")


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), server.Handler)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{port}"
ORIGIN = f"http://{HOST}"
BODIES: list = []          # every answer body, checked for secrets at the end


def full(method, path, body=None, headers=None, timeout=20):
    """-> (status, headers with lower-case names, raw body)."""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    h = {"Host": HOST}
    h.update(headers or {})
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    try:
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        hs = {k.lower(): v for k, v in r.getheaders()}
        BODIES.append(raw)
        return r.status, hs, raw
    finally:
        c.close()


def api(method, path, body=None, headers=None, timeout=20):
    """-> (status, headers, parsed JSON or None)."""
    st, hs, raw = full(method, path, body, {"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin", **(headers or {})}, timeout)
    try:
        j = json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        j = None
    return st, hs, j


def code_of(j):
    return j.get("code") if isinstance(j, dict) else None


def wait_until(fn, timeout=8.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


DISABLED = {"enabled": False, "identity": None, "rooms": [], "dms_open": False, "dms_notify_closed": "none", "relays": [], "relay_urls": [],
            "unread": {"room": 0, "dm": 0}, "unread_mentions": 0, "cursor": 0, "pow_min": 0, "dm_relays": [],
            "dm_decrypt_failed": 0, "dm_strangers": "requests", "requests": 0, "foreign_identity": ""}
OTHER_ROUTES = [("GET", "/api/chat/feed?cursor=0&wait=0", None), ("GET", "/api/chat/dms", None),
                ("POST", "/api/chat/send", {"scope": "room", "content": "hi"}),
                ("POST", "/api/chat/identity", {"action": "generate"}), ("POST", "/api/chat/delete", {"id": "0" * 64}),
                ("POST", "/api/chat/mute", {"action": "mute", "word": "spam"}),
                ("POST", "/api/chat/settings", {"pow_min": 1}), ("GET", "/api/chat/contacts", None),
                ("GET", "/api/chat/mutes", None), ("GET", "/api/chat/search?q=x", None), ("GET", "/api/chat/export?format=csv", None),
                ("POST", "/api/chat/contacts", {"action": "set", "pubkey": "0" * 64, "nickname": "x"}),
                ("POST", "/api/chat/rooms", {"action": "join_name", "name": "macro"})]

# ---- a. disabled: answered by server.py alone, the chat package is never imported
st, hs, j = api("GET", "/api/chat/status")
check(st == 200 and j == DISABLED, f"disabled status (got {st} {j})")
check("no-store" in hs.get("cache-control", ""), "chat answers are never cached")
st, _, j = api("POST", "/api/chat/enable", {"enabled": False})
check(st == 200 and j == DISABLED, "enable false while disabled answers the disabled status")
for method, path, body in OTHER_ROUTES:
    st, _, j = api(method, path, body)
    check(st == 409 and code_of(j) == "disabled" and j.get("detail") == "Chat is disabled.", f"{method} {path} -> 409 disabled (got {st} {j})")
for bad in (b"not json", b"[1]", b'{"enabled": "yes"}', b"{}"):
    st, _, j = api("POST", "/api/chat/enable", bad)
    check(st == 400 and code_of(j) == "bad_request", f"enable with a bad body {bad!r} -> 400 bad_request (got {st} {j})")
check(server._chat_api is None, "no chat API loaded while disabled")
check("chat" not in sys.modules and "chat.http_api" not in sys.modules, "disabled requests never import the chat package")
check(not local_paths.CHAT_DIR.exists(), "nothing is written to local/chat/ while disabled")
check(not hasattr(server, "_chat_enabled_on_disk"), "server.py never reads an enabled flag from disk")

# ---- b. guards: Host, cross-site, foreign origin, extra origins, HEAD, OPTIONS, body cap
for path in ("/api/chat/status", "/api/chat/feed"):
    st, _, j = api("GET", path, headers={"Host": f"evil.example:{port}"})
    check(st == 403, f"GET {path} under a foreign Host -> 403 (got {st})")
st, _, _ = api("POST", "/api/chat/enable", {"enabled": True}, headers={"Host": f"evil.example:{port}"})
check(st == 403, "POST enable under a foreign Host -> 403")
for method, path, body in [("GET", "/api/chat/status", None), ("POST", "/api/chat/enable", {"enabled": True})] + OTHER_ROUTES:
    st, hs, _ = api(method, path, body, headers={"Sec-Fetch-Site": "cross-site"})
    check(st == 403 and "access-control-allow-origin" not in hs, f"{method} {path} cross-site -> 403 (got {st})")
    st, hs, _ = api(method, path, body, headers={"Origin": "https://evil.example", "Sec-Fetch-Site": ""})
    check(st == 403 and "access-control-allow-origin" not in hs, f"{method} {path} from a foreign Origin -> 403 (got {st})")
import extra_origins  # noqa: E402

server.EXTRA_ORIGINS = extra_origins.parse("tauri://localhost")[0]
try:
    TAURI = {"Origin": "tauri://localhost", "Sec-Fetch-Site": "cross-site"}
    for hdrs in (TAURI, {"Origin": "tauri://localhost"}):
        for method, path, body in [("GET", "/api/chat/status", None), ("POST", "/api/chat/enable", {"enabled": True})] + OTHER_ROUTES:
            st, hs, _ = full(method, path, json.dumps(body).encode() if body else None, hdrs)
            check(st == 403 and "access-control-allow-origin" not in hs, f"listed extra origin {hdrs} refused on {method} {path} (got {st})")
    for m in ("GET", "POST"):
        st, hs, _ = full("OPTIONS", "/api/chat/status", None, {**TAURI, "Access-Control-Request-Method": m})
        check(st == 405 and "access-control-allow-origin" not in hs, f"no preflight for {m} /api/chat/* from a listed origin")
finally:
    server.EXTRA_ORIGINS = frozenset()
for path in ("/api/chat/status", "/api/chat/feed?wait=5"):
    st, hs, raw = full("HEAD", path, None, {"Origin": ORIGIN})
    check(st == 405 and hs.get("allow") == "GET", f"HEAD {path} -> 405 with Allow: GET (got {st} {hs.get('allow')})")
check(full("HEAD", "/api/chat/status", None, {"Host": f"evil.example:{port}"})[0] == 403, "HEAD under a foreign Host -> 403")
c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
c.request("HEAD", "/api/chat/status", headers={"Host": HOST})
r = c.getresponse()
head_body = r.read()
c.close()
check(r.status == 405 and head_body == b"", "HEAD answers no body")
big = json.dumps({"enabled": True, "pad": "x" * (16 * 1024)}).encode()
st, _, j = api("POST", "/api/chat/enable", big)
check(st == 413 and code_of(j) == "too_large" and j.get("detail") == "Request body too large.", f"body over 16 KiB -> 413 (got {st} {j})")
st, _, j = api("POST", "/api/chat/send", big)
check(st == 413 and code_of(j) == "too_large", "the cap applies to every chat POST")
check("chat" not in sys.modules, "guards refuse before the chat package is imported")
check(not local_paths.CHAT_DIR.exists(), "a refused enable writes nothing")

# ---- the fake relay; the relay list is seeded before the first enable so the test never reaches a public relay
from chat import crypto  # noqa: E402
from chat import http_api  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"
from nostr_fake_relay import FakeRelay  # noqa: E402

relay = FakeRelay().start()
local_paths.CHAT_DIR.mkdir(parents=True, exist_ok=True)
# D1: settings of an earlier version that saved "enabled": true (and a moderator) never turn the chat on at launch
STALE = {"enabled": True, "use_moderator": True, "moderator_pubkey": "ab" * 32, "channel_id": "9bd1" + "0" * 60,
         "relays": [relay.url]}
(local_paths.CHAT_DIR / "settings.json").write_text(json.dumps(STALE), encoding="utf-8")
st, _, j = api("GET", "/api/chat/status")
check(st == 200 and j == DISABLED, f"a stale enabled: true is ignored: status disabled (got {st} {j})")
st, _, j = api("GET", "/api/chat/feed?cursor=0&wait=0")
check(st == 409 and code_of(j) == "disabled", "and every other route stays 409 disabled")
check(server._chat_api is None and http_api._svc is None, "server.py has not loaded the chat API; no service exists")
check(relay.connection_count() == 0, "no relay connection at launch")

IS_WIN = os.name == "nt"
PASS = None if IS_WIN else "test passphrase"
SK = hashlib.sha256(b"chat http test key").digest()
SK_HEX = SK.hex()
NSEC = crypto.nip19_encode("nsec", SK)
PK = crypto.get_public_key(SK).hex()
PK_B = crypto.get_public_key(hashlib.sha256(b"chat http other key").digest()).hex()

LOG_FILE = local_paths.LOGS_DIR / "chat-http-test.log"
local_paths.LOGS_DIR.mkdir(parents=True, exist_ok=True)


class _LogFile(io.TextIOBase):
    """stdout appended to a file in local/logs/, as the launcher captures the UI server's output."""

    def write(self, text):
        with open(LOG_FILE, "a", encoding="utf-8") as f:
            f.write(text)
        return len(text)


redirect = contextlib.redirect_stdout(_LogFile())
redirect.__enter__()
try:
    # ---- e. full flow
    st, _, j = api("POST", "/api/chat/enable", {"enabled": True})
    check(st == 200 and j["enabled"] is True and j["identity"] is None, f"enable -> enabled, no identity yet (got {st} {j})")
    check(server._chat_api is http_api, "the chat API is loaded")
    saved = json.loads((local_paths.CHAT_DIR / "settings.json").read_text(encoding="utf-8"))
    check(not {"enabled", "use_moderator", "moderator_pubkey", "channel_id"} & set(saved),
          f"the stale keys are dropped and enabled is never saved (got {sorted(saved)})")
    check(set(j) == set(DISABLED) and isinstance(j["relays"], list) and j["relays"][0]["url"] == relay.url, "status shape and the seeded relay")
    check(not any("moderator" in k for k in j), "no moderator field in the status")
    check([(r["kind"], r["open"], r["removable"], r["notify_closed"]) for r in j["rooms"]] == [("global", True, False, "none")]
          and j["dms_open"] is True and j["dms_notify_closed"] == "none", f"migrated: global room open, DMs open (got {j['rooms']})")
    check(set(j["rooms"][0]) == {"id", "kind", "name", "open", "notify_closed", "removable", "locked", "unread", "mentions",
                                 "owner", "is_owner", "read_only", "moved_to"}, "room entry fields")
    check(set(j["relays"][0]) >= {"url", "state", "connected", "last_error", "last_notice", "eose"}, "relay health fields")
    st, _, j = api("POST", "/api/chat/settings", {"relays": [relay.url], "pow_min": 0, "dms_open": True,
                                                  "dms_notify_closed": "none"})
    check(st == 200 and j["dms_open"] is True and [r["url"] for r in j["relays"]] == [relay.url], f"settings saved (got {st} {j})")
    for bad in ({"relays": ["http://evil.example"]}, {"relays": "x"}, {"pow_min": 99}, {"bogus": 1}, {"channel_id": "XYZ"},
                {"use_moderator": False}, {"moderator_pubkey": "ab" * 32}, {"dms_open": "yes"},
                {"dms_notify_closed": "loud"}, {"enabled": True}):
        st, _, j = api("POST", "/api/chat/settings", bad)
        check(st == 400 and code_of(j) == "invalid_settings", f"bad settings {bad} -> 400 invalid_settings (got {st} {j})")
    check(wait_until(lambda: api("GET", "/api/chat/status")[2]["relays"][0]["connected"]), "connected to the fake relay")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "before identity"})
    check(st == 503 and code_of(j) == "no_identity", f"send without an identity -> 503 no_identity (got {st} {j})")
    st, _, j = api("POST", "/api/chat/identity", {"action": "export", "passphrase": "long enough pass"})
    check(st == 503 and code_of(j) == "no_identity", f"export without an identity -> 503 no_identity (got {st} {j})")

    st, _, j = api("POST", "/api/chat/identity", {"action": "generate", "passphrase": PASS})
    check(st == 200 and set(j) == {"pubkey", "npub", "name"} and len(j["pubkey"]) == 64 and j["npub"].startswith("npub1"),
          f"generate -> {{pubkey, npub, name}} only (got {st} {j})")
    st, _, j = api("POST", "/api/chat/identity", {"action": "generate", "passphrase": PASS})
    check(st == 409 and code_of(j) == "identity_exists", f"generate again without replace -> 409 (got {st} {j})")
    redact._key_values()                                     # warm the 300 s cache: registration must not wait for it
    check(time.time() - redact._known_at[0] < 300, "the key cache is warm (inside its 300 s window)")
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_HEX, "passphrase": PASS, "replace": True})
    check(st == 200 and j["pubkey"] == PK and set(j) == {"pubkey", "npub", "name"}, f"import 64-hex (got {st} {j})")
    check(SK_HEX not in redact.redact(f"key {SK_HEX} here") and redact.MASK in redact.redact(SK_HEX),
          "an imported secret is masked at once, even with a warm cache")
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": NSEC, "passphrase": PASS, "replace": True})
    check(st == 200 and j["pubkey"] == PK, "import nsec")
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": "nsec1notakey", "replace": True})
    check(st == 400 and code_of(j) == "invalid_secret", f"bad secret -> 400 invalid_secret (got {st} {j})")
    enc = crypto.nip49_encrypt(SK, "right horse battery", log_n=4)
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": enc, "passphrase": "wrong passphrase", "replace": True})
    check(st == 401 and code_of(j) == "bad_passphrase", f"ncryptsec with a wrong passphrase -> 401 bad_passphrase (got {st} {j})")
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": enc, "passphrase": "right horse battery",
                                                   "replace": True})
    check(st == 200 and j["pubkey"] == PK, f"import ncryptsec with its passphrase (got {st} {j})")
    if not IS_WIN:
        st, _, j = api("POST", "/api/chat/identity", {"action": "unlock", "passphrase": "wrong passphrase"})
        check(st == 401 and code_of(j) == "bad_passphrase", "unlock with a wrong passphrase -> 401")
    st, _, j = api("POST", "/api/chat/identity", {"action": "unlock", "passphrase": "right horse battery"})
    check(st == 200 and j["pubkey"] == PK, f"unlock (got {st} {j})")
    st, _, j = api("POST", "/api/chat/identity", {"action": "nope"})
    check(st == 400 and code_of(j) == "bad_request", "unknown identity action -> 400")

    st, _, j = api("POST", "/api/chat/identity", {"action": "profile", "name": "tester", "about": "offline test"})
    check(st == 200 and j == {"pubkey": PK, "npub": j["npub"], "name": "tester"}, f"profile name saved locally (got {st} {j})")
    time.sleep(0.3)
    check(not [e for e in relay.received_events if e.get("kind") == 0], "D5: no kind 0 published")
    st, _, j = api("POST", "/api/chat/identity", {"action": "profile", "name": "x" * 65})
    check(st == 400 and code_of(j) == "invalid_profile", "an over-long name -> 400")
    st, _, j = api("GET", "/api/chat/status")
    ident = j["identity"]
    check(ident["pubkey"] == PK and ident["name"] == "tester" and ident["locked"] is False and ident["exists"] is True
          and ident["format"] in ("dpapi", "ncryptsec") and ident["sync_devices"] is True
          and set(ident) == {"pubkey", "npub", "name", "locked", "exists", "format", "sync_devices"},
          f"status identity (got {ident})")

    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "hello $AAPL"})
    check(st == 200 and len(j["id"]) == 64 and isinstance(j["seq"], int) and j["relays"] == {relay.url: "ok"}
          and j["relay_details"][relay.url]["status"] == "ok", f"send -> id, seq, relays (got {st} {j})")
    first_id = j["id"]
    first_row = http_api.service().store.get_event(first_id)
    check(["name", "tester"] in first_row["tags"], "D5: the display name rides inside the signed inner message")
    first_outer = http_api.service().store.get_outer_ref(first_id)[0]
    check(wait_until(lambda: first_outer and first_outer in relay.published_ids()), "the message reached the relay")
    check(first_id not in relay.published_ids() and not [e for e in relay.received_events if "hello $AAPL" in json.dumps(e)],
          "only an opaque room wrap left the computer")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "a reply", "reply_to": first_id,
                                              "card": {"dashboard_id": "d:markets", "card_id": "t1-0", "ticker": "AAPL"}})
    check(st == 200, f"reply with a card (got {st} {j})")
    reply_id = j["id"]
    for bad in ({"scope": "room", "content": ""}, {"scope": "room", "content": "x" * 2001}, {"scope": "room", "content": 5},
                {"scope": "room", "content": "hi", "reply_to": "zz"}, {"scope": "room", "content": "hi", "card": {"dashboard_id": "<b>"}},
                {"scope": "everyone", "content": "hi"}):
        st, _, j = api("POST", "/api/chat/send", bad)
        check(st == 400 and code_of(j) == "invalid_message", f"bad message {str(bad)[:60]} -> 400 invalid_message (got {st} {j})")
    st, _, j = api("POST", "/api/chat/send", {"scope": "dm", "content": "hi", "peer": PK_B})
    check(st in (200, 400, 503), "a DM is handed to the service")

    st, hs, j = api("GET", "/api/chat/feed?cursor=0&wait=0&scope=room")
    ids = [e["id"] for e in j["events"]]
    check(st == 200 and first_id in ids and reply_id in ids and "no-store" in hs.get("cache-control", ""), f"feed (got {st} {ids})")
    check(set(j) == {"cursor", "events", "profiles", "relays", "errors"} and j["errors"] == [] and PK in j["profiles"], "feed shape")
    rep = next(e for e in j["events"] if e["id"] == reply_id)
    check(["lt-card", "d:markets", "t1-0", "AAPL"] in rep["tags"] and rep["reply_to"] == first_id, "card tag and reply link stored")
    cursor = j["cursor"]
    t0 = time.monotonic()
    st, _, j = api("GET", f"/api/chat/feed?cursor={cursor}&wait=0.3&scope=room")
    check(st == 200 and j["events"] == [] and j["cursor"] == cursor and 0.25 <= time.monotonic() - t0 < 5, "an empty poll waits, then answers")
    st, _, j = api("GET", "/api/chat/feed?cursor=0&wait=0&limit=0")
    check(st == 200 and len(j["events"]) == 1, "limit is clamped to at least 1")
    st, _, j = api("GET", "/api/chat/feed?cursor=0&wait=-5&limit=99999")
    check(st == 200 and len(j["events"]) >= 2, "negative wait and a huge limit are clamped")
    for q in ("wait=abc", "cursor=x", "limit=1e999x", "scope=evil", "peer=zz"):
        st, _, j = api("GET", f"/api/chat/feed?{q}")
        check(st == 400 and code_of(j) == "bad_request", f"feed {q} -> 400 (got {st} {j})")
    st, _, j = api("GET", "/api/chat/dms")
    check(st == 200 and len(j["threads"]) == 1 and j["threads"][0]["peer"] == PK_B, f"DM thread listed (got {j})")
    check(set(j) == {"threads", "requests", "decrypt_failed"} and j["decrypt_failed"] == 0, "dms carries the decrypt-failure count")
    st, _, j = api("GET", "/api/chat/status")
    check(st == 200 and j["dm_decrypt_failed"] == 0, "status carries the decrypt-failure count")
    check(isinstance(j.get("unread_mentions"), int) and set(j["unread"]) == {"room", "dm"}, "status carries unread_mentions beside unread")
    st, hs, raw = full("GET", "/api/chat/export?format=csv", headers={"Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"})
    check(st == 200 and hs.get("content-type") == "text/csv; charset=utf-8" and hs.get("cache-control") == "no-store"
          and hs.get("content-disposition") == 'attachment; filename="libre-terminal-chat-all.csv"'
          and raw.startswith(b"timestamp,scope,peer,id,pubkey,"), f"CSV export download (got {st} {hs})")
    st, _, j = api("GET", "/api/chat/nope")
    check(st == 404 and code_of(j) == "not_found", "unknown chat route -> 404")
    st, hs, j = api("POST", "/api/chat/status", {})
    check(st == 405 and code_of(j) == "method_not_allowed", "POST on a GET route -> 405")

    st, hs, j = api("POST", "/api/chat/identity", {"action": "export", "passphrase": "short"})
    check(st == 400 and code_of(j) == "weak_passphrase", f"export with a short passphrase -> 400 (got {st} {j})")
    st, hs, j = api("POST", "/api/chat/identity", {"action": "export", "passphrase": "long enough pass"})
    check(st == 200 and j["ncryptsec"].startswith("ncryptsec1") and j["pubkey"] == PK and j["npub"].startswith("npub1")
          and "no-store" in hs.get("cache-control", ""), f"export -> ncryptsec, no-store (got {st})")
    check(crypto.nip49_decrypt(j["ncryptsec"], "long enough pass")[0] == SK, "the export decrypts to the key")

    st, _, j = api("POST", "/api/chat/mute", {"action": "mute", "pubkey": PK_B, "reason": "spam"})
    check(st == 200 and j["ok"] is True and any(m["target"] == PK_B for m in j["mutes"]), f"mute a user (got {st} {j})")
    st, _, j = api("POST", "/api/chat/mute", {"action": "hide", "event_id": first_id})
    check(st == 200 and any(m["target"] == first_id for m in j["mutes"]), "hide a message")
    st, _, j = api("POST", "/api/chat/mute", {"action": "mute", "word": "Scam"})
    check(st == 200 and any(m["target"] == "scam" for m in j["mutes"]), "mute a word (stored lower case)")
    st, hs, j = api("GET", "/api/chat/mutes")
    by = {m["type"]: m for m in (j or {}).get("mutes", [])}
    first_ev = http_api.service().store.get_event(first_id)
    want_prev = " ".join(first_ev["content"].split())[:80]
    check(st == 200 and "no-store" in hs.get("cache-control", "") and set(by) == {"pubkey", "event", "word"}
          and by["pubkey"]["target"] == PK_B and by["pubkey"]["pubkey"] == PK_B and by["pubkey"]["reason"] == "spam"
          and by["event"]["target"] == first_id and by["event"]["pubkey"] == first_ev["pubkey"]
          and by["event"]["preview"].startswith(want_prev) and by["word"]["target"] == "scam" and "preview" not in by["word"],
          f"GET mutes lists the user, the hidden message (author + preview) and the word, no-store (got {st} {j})")
    st, _, j = api("POST", "/api/chat/mutes", {})
    check(st == 405, f"POST /api/chat/mutes -> 405 (got {st})")
    time.sleep(0.3)
    check(not {0, 43, 44, 10000} & {e.get("kind") for e in relay.received_events}, "D6: mutes are local: no kind 10000 / 43 / 44")
    st, _, j = api("POST", "/api/chat/mute", {"action": "unmute", "pubkey": PK_B})
    check(st == 200 and not any(m["target"] == PK_B for m in j["mutes"]), "unmute")
    for body in ({"action": "unmute", "event_id": first_id}, {"action": "unmute", "word": "SCAM"}):
        st, _, j = api("POST", "/api/chat/mute", body)
        check(st == 200, f"unmute {body} (got {st} {j})")
    st, _, j = api("GET", "/api/chat/mutes")
    check(st == 200 and j["mutes"] == [], f"unhide and unmute word leave no mutes (got {j})")
    for bad in ({"action": "mute"}, {"action": "hide", "event_id": "zz"}, {"action": "boom", "pubkey": PK_B}, {"action": "mute", "pubkey": "x"}):
        st, _, j = api("POST", "/api/chat/mute", bad)
        check(st == 400 and code_of(j) == "bad_request", f"bad mute {bad} -> 400 (got {st} {j})")

    reply_outer = http_api.service().store.get_outer_ref(reply_id)[0]
    st, _, j = api("POST", "/api/chat/delete", {"id": reply_id, "reason": "typo"})
    check(st == 200 and j["id"] == reply_id and j["relays"] == {relay.url: "ok"}, f"delete (got {st} {j})")
    check(wait_until(lambda: [e for e in relay.received_events if e.get("kind") == 5 and e.get("content") == ""
                              and ["e", reply_outer] in e.get("tags", [])]), "the room wrap is deleted in clear too")
    st, _, j = api("GET", "/api/chat/feed?cursor=0&wait=0&scope=room")
    rep = [e for e in j["events"] if e["id"] == reply_id]
    check(rep and rep[0]["deleted"] is True and rep[0]["content"] == "", "the deleted message is blanked in the feed")
    st, _, j = api("POST", "/api/chat/delete", {"id": "nothex"})
    check(st == 400 and code_of(j) == "bad_request", "delete with a bad id -> 400")

    # rate limit: room sends 1 per 2 s, burst 5
    http_api._room_bucket._clock = lambda: 0.0          # frozen: no token refills between the drain and the send, however slow
    try:
        http_api._room_bucket.drain()
        st, hs, j = api("POST", "/api/chat/send", {"scope": "room", "content": "too fast"})
        check(st == 429 and code_of(j) == "rate_limited" and int(hs.get("retry-after", "0")) >= 1, f"send over the rate -> 429 + Retry-After (got {st} {j})")
    finally:
        http_api._room_bucket._clock = time.monotonic
        http_api._room_bucket.reset()

    # ---- c. chat never uses a view slot
    taken = 0
    saved_x_wait, server.X_WAIT = server.X_WAIT, 10.0        # a chat route that waited for a view slot would take this long
    try:
        while server._x_slots.acquire(blocking=False):
            taken += 1
        check(taken == server.X_SLOTS, f"all {server.X_SLOTS} view slots held by the test")
        t0 = time.monotonic()
        st1 = api("GET", "/api/chat/status")[0]
        st2 = api("GET", "/api/chat/feed?cursor=0&wait=0")[0]
        st3, _, j3 = api("POST", "/api/chat/send", {"scope": "room", "content": "while the views are busy"})
        check((st1, st2, st3) == (200, 200, 200) and time.monotonic() - t0 < server.X_WAIT,
              f"status, feed and send answer while every view slot is taken (got {st1} {st2} {st3} {j3})")
    finally:
        server.X_WAIT = saved_x_wait
        for _ in range(taken):
            server._x_slots.release()

    # ---- d. at most 4 long-polls; shutdown_chat wakes them at once
    latest = api("GET", "/api/chat/feed?cursor=0&wait=0&limit=200")[2]["cursor"]
    results: list = []
    finished: list = []

    def poll():
        res = api("GET", f"/api/chat/feed?cursor={latest}&wait=15", timeout=30)
        finished.append(time.monotonic())
        results.append(res)

    pollers = [threading.Thread(target=poll, daemon=True) for _ in range(http_api.MAX_POLLERS)]
    for t in pollers:
        t.start()
    check(http_api.MAX_POLLERS == 4, "four pollers at most")
    check(wait_until(lambda: http_api._pollers._value == 0, timeout=10), "four long-polls are held")
    t0 = time.monotonic()
    st, hs, j = api("GET", f"/api/chat/feed?cursor={latest}&wait=15")
    check(st == 429 and code_of(j) == "poll_limit" and time.monotonic() - t0 < 5.0, f"a fifth poll -> 429 poll_limit, not after its 15 s wait (got {st} {j})")
    check(not finished, "the four polls are still waiting")
    t0 = time.monotonic()
    server.shutdown_chat()
    for t in pollers:
        t.join(10)
    check(len(finished) == 4 and max(finished) - t0 < 5.0, f"shutdown_chat wakes all four 15 s polls at once ({[round(f - t0, 2) for f in finished]})")
    check(all(r[0] == 200 and r[2]["events"] == [] for r in results), "the woken polls answer empty")
    check(wait_until(lambda: http_api._pollers._value == 4, timeout=5), "poll permits returned")
    st, _, j = api("GET", "/api/chat/status")
    check(st == 200 and j["enabled"] is False and j["identity"]["exists"] is True,
          f"D1: a fresh service after shutdown_chat starts off (enabled is never saved) (got {j})")
    st, _, j = api("POST", "/api/chat/enable", {"enabled": True})
    check(st == 200 and j["enabled"] is True and j["identity"]["pubkey"] == (PK if IS_WIN else ""),
          f"enable again: the identity and chat list come from disk (got {j})")
    if not IS_WIN:
        api("POST", "/api/chat/identity", {"action": "unlock", "passphrase": "right horse battery"})
    check(wait_until(lambda: api("GET", "/api/chat/status")[2]["relays"][0]["connected"]), "reconnected after the restart")

    # ---- a private room: its invite code only in the invite_code answer
    st, _, j = api("POST", "/api/chat/rooms", {"action": "create_private", "name": "Desk"})
    check(st == 200 and j["room"]["kind"] == "private" and j["room"]["name"] == "Desk", f"private room created (got {st} {j})")
    PRIV = j["room"]["id"]
    n_bodies = len(BODIES)
    st, hs, j = api("POST", "/api/chat/rooms", {"action": "invite_code", "room_id": PRIV})
    INVITE = j.get("code", "") if isinstance(j, dict) else ""
    check(st == 200 and set(j) == {"code"} and INVITE.startswith("ltroom1") and "no-store" in hs.get("cache-control", ""),
          f"invite_code -> {{code}}, no-store (got {st} {set(j or {})})")
    INVITE_BODY = len(BODIES) - 1
    check(INVITE_BODY == n_bodies, "one answer carries the code")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "room_id": PRIV, "content": "desk only"})
    check(st == 200, f"send in the private room (got {st} {j})")
    st, _, j = api("GET", f"/api/chat/feed?cursor=0&wait=0&scope=room&room_id={PRIV}")
    check(st == 200 and [e["content"] for e in j["events"]] == ["desk only"], "the private room feed")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "which room?"})
    check(st == 400 and code_of(j) == "room_required", f"two rooms: room_id required (got {st} {j})")
    st, _, j = api("POST", "/api/chat/rooms", {"action": "join_invite", "code": INVITE[:-1] + ("q" if INVITE[-1] != "q" else "p")})
    check(st == 400 and code_of(j) == "invalid_invite" and "ltroom1" not in json.dumps(j), "a broken code is refused, not echoed")
    st, _, _ = api("POST", "/api/chat/identity", {"action": "nope", "secret": INVITE})
    server.log(f"chat failure near {INVITE}")
    http_api.handle("POST", "/api/chat/rooms", "", b"{}", log=server.log)

    # ---- all relays down -> 503
    relay.drop_clients()
    relay.stop()
    check(wait_until(lambda: not api("GET", "/api/chat/status")[2]["relays"][0]["connected"]), "the relay is down")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "room_id": http_api.constants.GLOBAL_CHANNEL_ID,
                                              "content": "nobody listening"})
    check(st == 503 and code_of(j) == "all_relays_down", f"send with every relay down -> 503 all_relays_down (got {st} {j})")

    # ---- f. errors that mention the secret are logged redacted
    st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_HEX + "00", "replace": True})
    check(st == 400 and SK_HEX not in json.dumps(j), "a near-miss secret is not echoed")
    st, _, _ = api("POST", "/api/clientlog", {"ref": "t", "where": "chat", "detail": f"leak {SK_HEX} {NSEC} {NSEC.upper()}"})
    check(st == 200, "client log accepted")
    server.log(f"chat failure with {SK_HEX} and {NSEC}")

    # disable: chat stops, other routes answer 409 again
    st, _, j = api("POST", "/api/chat/enable", {"enabled": False})
    saved = json.loads((local_paths.CHAT_DIR / "settings.json").read_text(encoding="utf-8"))
    check(st == 200 and j["enabled"] is False and "enabled" not in saved, f"disable (got {st} {j})")
    st, _, j = api("GET", "/api/chat/feed?cursor=0&wait=0")
    check(st == 409 and code_of(j) == "disabled", "feed after disable -> 409 disabled")
    st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "x"})
    check(st == 409 and code_of(j) == "disabled", "send after disable -> 409 disabled")
finally:
    redirect.__exit__(None, None, None)
    server.shutdown_chat()
    relay.stop()

# ---- f. no secret key in any answer or log
needles = [SK_HEX.encode(), SK_HEX.upper().encode(), NSEC.encode(), NSEC.upper().encode()]
leaks = [i for i, b in enumerate(BODIES) if any(n in b for n in needles)]
check(len(BODIES) > 100 and not leaks, f"no answer body carries the secret key ({len(BODIES)} bodies, leaks at {leaks[:5]})")
inv = [i for i, b in enumerate(BODIES) if INVITE.encode() in b or INVITE.upper().encode() in b]
check(INVITE and inv == [INVITE_BODY], f"the invite code is only in the invite_code answer (found in bodies {inv[:5]})")
check(not [e for e in relay.received_events if e.get("kind") in (0, 43, 44, 10000)], "no kind 0 / 43 / 44 / 10000 ever published")
log_text = "".join(p.read_text(encoding="utf-8", errors="replace") for p in local_paths.LOGS_DIR.rglob("*") if p.is_file())
check("chat failure with" in log_text and "card error ref" in log_text, "the error lines were logged")
check(not any(n.decode() in log_text for n in needles), "no secret key in local/logs/")
check("chat failure near" in log_text and INVITE not in log_text and INVITE.upper() not in log_text,
      "no room invite code in local/logs/")

# redact: register_secret masks at once (warm cache), encoded forms, short values ignored; nsec / ncryptsec patterns
redact._key_values()
check(time.time() - redact._known_at[0] < 300, "cache warm before registering")
secret = "Zq+9/registered=value-1234"
check(secret in redact.redact(f"v {secret}"), "an unregistered value is untouched")
redact.register_secret(secret)
from urllib.parse import quote, quote_plus  # noqa: E402

check(secret not in redact.redact(f"v {secret}"), "a registered value is masked immediately")
check(quote(secret, safe="") not in redact.redact(f"u?x={quote(secret, safe='')}") and quote_plus(secret) not in redact.redact(f"u {quote_plus(secret)}"),
      "its URL-encoded forms are masked too")
redact.register_secret("short")
check(redact.redact("a short word") == "a short word", "values under 8 characters are ignored")
redact.register_secret(None)
redact.register_secret("")
other_nsec = crypto.nip19_encode("nsec", hashlib.sha256(b"never registered").digest())
other_enc = crypto.nip49_encrypt(hashlib.sha256(b"never registered").digest(), "pw", log_n=4)
for s in (other_nsec, other_nsec.upper(), other_enc, other_enc.upper()):
    out = redact.redact(f"key: {s}.")
    check(s not in out and redact.MASK in out, f"pattern masks {s[:12]}...")
check(redact.redact("nsec1short and ncryptsec1short") == "nsec1short and ncryptsec1short", "short look-alikes stay")
from chat import room as chat_room  # noqa: E402

other_invite = chat_room.encode_invite(hashlib.sha256(b"never registered room").digest(), "")
for s in (other_invite, other_invite.upper(), chat_room.encode_invite(hashlib.sha256(b"x").digest(), "A long room name")):
    out = redact.redact(f"code: {s}.")
    check(s not in out and redact.MASK in out, f"pattern masks the invite code {s[:10]}...")
check(redact.redact("ltroom1short") == "ltroom1short", "a short ltroom look-alike stays")
check(redact.contains_secret(f"x {other_nsec}"), "contains_secret sees an nsec")

# threads registering while others redact
errs: list = []


def hammer(n):
    try:
        for i in range(200):
            redact.register_secret(f"thread-{n}-secret-{i:04d}")
            redact.redact(f"thread-{n}-secret-{i:04d}")
    except Exception as e:  # noqa: BLE001
        errs.append(e)


ths = [threading.Thread(target=hammer, args=(n,)) for n in range(4)]
for t in ths:
    t.start()
for t in ths:
    t.join()
check(not errs and "thread-3-secret-0199" not in redact.redact("x thread-3-secret-0199"), "register_secret is thread-safe")

# ---- g. project_check flags Nostr secrets in publishable files, not in scripts/tests/ fixtures
import project_check  # noqa: E402

root = make_tmp_dir("hygiene-")
for d in ("terminal", "docs", "scripts/tests"):
    (root / d).mkdir(parents=True, exist_ok=True)
(root / "terminal" / "leak.py").write_text(f'X = 1\nKEY = "{other_nsec}"\n', encoding="utf-8")
(root / "terminal" / "invite.py").write_text(f'X = 1\nY = 2\nCODE = "{other_invite}"\n', encoding="utf-8")
(root / "docs" / "leak.md").write_text(f"# notes\n\nbackup: {other_enc.upper()}\n", encoding="utf-8")
(root / "terminal" / "fine.py").write_text("X = 'nsec1 is the prefix of a Nostr secret key'\n", encoding="utf-8")
(root / "scripts" / "tests" / "fixture_case.py").write_text(f'K = "{other_nsec}"\nE = "{other_enc}"\n', encoding="utf-8")
issues = project_check.check_hygiene(root, username="", secret_values=[])
nostr = sorted(i for i in issues if "Nostr" in i)
check(nostr == ["docs/leak.md:3: contains Nostr secret key", "terminal/invite.py:3: contains Nostr secret key",
               "terminal/leak.py:2: contains Nostr secret key"],
      f"hygiene flags nsec, ncryptsec and ltroom invite codes outside scripts/tests/ (got {nostr})")

httpd.shutdown()
done("test_chat_http")
