"""Chat basics on top of the room and DMs: local contacts, @mentions, local history search and CSV / JSON export
(terminal/chat/store.py, service.py, http_api.py and server.py's download path), offline, against the in-process fake
relay.

Covers: the disabled state answers 409 on the new routes without importing the chat package; contacts in the store,
the service and over HTTP (hex and npub keys, set / update / delete, bad keys and names refused, nothing published to
a relay, DM threads carry the local nickname); mentions as NIP-01 ["p", key, ""] tags inside the room wrap and the DM
rumor (deduplicated, at most 16, bad keys refused) and the unread mention count (others only, deleted and muted ones
excluded, cleared by the room read mark, the unread dict unchanged); local search (text, local nickname and profile
name, %, _ and backslash matched literally, deleted and muted rows excluded, scope and peer filters); export (no-store,
attachment file names, exact CSV header, spreadsheet formula cells neutralised, no deleted or muted rows, no secret);
no leaked threads.
"""

import csv
import hashlib
import http.client
import io
import json
import os
import re
import sys
import threading
import time
import urllib.parse

from _common import TMP_LOCAL, check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402
import server  # noqa: E402

check(local_paths.CHAT_DIR.resolve().is_relative_to(TMP_LOCAL.resolve()), "the chat folder is the temporary local/ folder")
BASELINE_THREADS = set(threading.enumerate())


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), server.Handler)
port = httpd.server_address[1]
srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
srv_thread.start()
HOST = f"127.0.0.1:{port}"
ORIGIN = f"http://{HOST}"
BODIES: list = []


def full(method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    h = {"Host": HOST, "Origin": ORIGIN, "Sec-Fetch-Site": "same-origin"}
    if body is not None:
        body = json.dumps(body).encode("utf-8")
        h["Content-Type"] = "application/json"
    try:
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        BODIES.append(raw)
        return r.status, {k.lower(): v for k, v in r.getheaders()}, raw
    finally:
        c.close()


def api(method, path, body=None):
    st, hs, raw = full(method, path, body)
    try:
        j = json.loads(raw.decode("utf-8")) if raw else None
    except ValueError:
        j = None
    return st, hs, j


def code_of(j):
    return j.get("code") if isinstance(j, dict) else None


def wait_until(fn, timeout=8.0, step=0.03):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def qs(**kw):
    return urllib.parse.urlencode(kw)


# ---- disabled: the new routes answer 409 from server.py alone
for method, path, body in [("GET", "/api/chat/contacts", None), ("GET", "/api/chat/search?q=x", None),
                           ("GET", "/api/chat/export?format=csv", None),
                           ("POST", "/api/chat/contacts", {"action": "set", "pubkey": "0" * 64, "nickname": "x"})]:
    st, _, j = api(method, path, body)
    check(st == 409 and code_of(j) == "disabled", f"{method} {path} while disabled -> 409 disabled (got {st} {j})")
check("chat" not in sys.modules, "the disabled routes never import the chat package")

from chat import crypto, http_api  # noqa: E402
from chat import dm as D  # noqa: E402
from chat import events as E  # noqa: E402
from chat.service import ChatService  # noqa: E402
from chat.store import ChatStore  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

PASS = None if os.name == "nt" else "test passphrase"
SK_O = hashlib.sha256(b"ib test key owner").digest()
SK_B = hashlib.sha256(b"ib test key bob").digest()
SK_M = hashlib.sha256(b"ib test key mallory").digest()
PK_O, PK_B, PK_M = (crypto.get_public_key(k).hex() for k in (SK_O, SK_B, SK_M))
NEEDLES = [k.hex() for k in (SK_O, SK_B, SK_M)] + [crypto.nip19_encode("nsec", k) for k in (SK_O, SK_B, SK_M)]


def no_secret(raw, what):
    text = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else json.dumps(raw)
    check(not any(n in text or n.upper() in text for n in NEEDLES) and "nsec1" not in text, f"{what}: no secret key")


# ---------------------------------------------------------------------------------------------------------------
# store: contacts, literal search, export order
# ---------------------------------------------------------------------------------------------------------------
def test_store():
    st = ChatStore(make_tmp_dir("ib-store-"))
    try:
        for bad in (("zz", "x"), (PK_B.upper(), "x"), (PK_B, ""), (PK_B, "   "), (PK_B, "a\x07b"), (PK_B, "x" * 65),
                    (PK_B, "tab\tname"), (PK_B, "del\x7f")):
            try:
                st.upsert_contact(*bad)
                check(False, f"upsert_contact{bad!r} refused")
            except ValueError:
                check(True, f"upsert_contact refuses {bad[0][:6]}/{bad[1]!r}")
        try:
            st.upsert_contact(PK_B, "Bob", "n" * 257)
            check(False, "an over-long note is refused")
        except ValueError:
            check(True, "an over-long note is refused")
        c = st.upsert_contact(PK_B, "  Bob  ", " line\x01one\x7f ", updated_at=100)
        check(c == {"pubkey": PK_B, "nickname": "Bob", "note": "lineone", "updated_at": 100, "origin": ""},
              f"nickname stripped, note stripped of control characters (got {c})")
        st.upsert_contact(PK_M, "alice", "")
        st.upsert_contact(PK_O, "Carol")
        check([x["nickname"] for x in st.list_contacts()] == ["alice", "Bob", "Carol"], "contacts sorted by nickname, case-insensitively")
        st.upsert_contact(PK_B, "Bobby", "", updated_at=200)
        check(st.get_contacts([PK_B]) == {PK_B: {"nickname": "Bobby", "note": "", "updated_at": 200, "origin": ""}}, "upsert updates in place")
        check(set(st.get_contacts()) == {PK_B, PK_M, PK_O}, "get_contacts() returns every contact")
        check(st.delete_contact(PK_O) is True and st.delete_contact(PK_O) is False, "delete_contact -> True, then False")

        room = "c" * 64
        rows = {}
        for i, (sk, text) in enumerate([(SK_B, "up 100% today"), (SK_B, "up 1000 today"), (SK_B, "a_b here"),
                                        (SK_B, "axb here"), (SK_B, "back\\slash"), (SK_B, "backXslash"),
                                        (SK_M, "MiXeD CaSe word"), (SK_O, "from the owner"), (SK_B, "gone 100%")]):
            ev = E.build_channel_message(sk, room, text, created_at=1000 + i)
            st.insert_event(ev, scope="room", peer=room)
            rows[text] = ev
        rumor = D.build_rumor(PK_B, PK_O, "dm says 100%", created_at=2000)
        st.insert_event(rumor, scope="dm", peer=PK_B)
        st.mark_deleted(rows["gone 100%"]["id"], PK_B)
        st.upsert_profile(PK_M, "Mallory_X", "", 10)

        def texts(q, **kw):
            return [r["content"] for r in st.search_events(q, **kw)]

        check(texts("100%") == ["dm says 100%", "up 100% today"], f"'100%' matches the literal percent only, newest first (got {texts('100%')})")
        check(texts("a_b") == ["a_b here"], f"'_' matches literally (got {texts('a_b')})")
        got = texts("k\\s")
        check(got == ["back\\slash"], f"a backslash matches literally (got {got})")
        check(texts("mixed case") == ["MiXeD CaSe word"], "search is case-insensitive")
        got = texts("bobby")
        check("dm says 100%" in got and "gone 100%" not in got and "from the owner" not in got and len(got) == 7,
              f"a local nickname matches every non-deleted message of that key (got {got})")
        check(texts("mallory_x") == ["MiXeD CaSe word"], "a profile name matches that key's messages")
        check(texts("100%", scope="room") == ["up 100% today"] and texts("100%", scope="dm") == ["dm says 100%"],
              "scope filters room and dm")
        check(texts("100%", scope="dm", peer=PK_M) == [] and texts("100%", peer=PK_B) == ["dm says 100%"], "peer filters a thread")
        check(len(st.search_events("e", limit=0)) == 1 and len(st.search_events("e", limit=10 ** 9)) <= 500, "limit clamped to 1..500")
        check(all(r["deleted"] is False for r in st.search_events("o")), "deleted rows never match")
        exp = st.export_events()
        check([r["created_at"] for r in exp] == sorted(r["created_at"] for r in exp) and len(exp) == 9
              and rows["gone 100%"]["id"] not in {r["id"] for r in exp}, "export: oldest first, deleted rows left out")
        check([r["scope"] for r in st.export_events(scope="dm")] == ["dm"] and len(st.export_events(limit=0)) == 1,
              "export scope filter and limit clamp")
        check(st.search_events("x' OR 1=1 --") == [] and st.search_events("%") != [], "queries are parameterized")
    finally:
        st.close()


# ---------------------------------------------------------------------------------------------------------------
# CSV cells
# ---------------------------------------------------------------------------------------------------------------
def test_csv_cell():
    cases = {"=SUM(A1)": "'=SUM(A1)", "+1+1": "'+1+1", "-2+3": "'-2+3", "@SUM(1)": "'@SUM(1)", " =1+1": "' =1+1",
             "\t=1": "'\t=1", "\r=1": "'\r=1", "\n@x": "'\n@x", "2026-12-03T12:00:00Z": "2026-12-03T12:00:00Z",
             "hello $AAPL": "hello $AAPL", "": "", None: "", "a=b": "a=b"}
    for raw, want in cases.items():
        got = http_api._csv_cell(raw)
        check(got == want, f"_csv_cell({raw!r}) == {want!r} (got {got!r})")


# ---------------------------------------------------------------------------------------------------------------
# service + HTTP against the fake relay
# ---------------------------------------------------------------------------------------------------------------
def make_service(relay, sk):
    svc = ChatService(make_tmp_dir("ib-svc-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[relay.url])
    svc.import_identity(sk.hex(), PASS)
    return svc


def p_tags(tags, pk):
    return [t for t in tags if isinstance(t, list) and len(t) >= 2 and t[0] == "p" and t[1] == pk]


def owner_rows(scope="room"):
    return http_api.service().store.query_events(0, scope, "", 1000)


def by_text(text):
    return next((r for r in owner_rows("all") if r["content"] == text), None)


def test_flow():
    relay = FakeRelay().start()
    local_paths.CHAT_DIR.mkdir(parents=True, exist_ok=True)
    (local_paths.CHAT_DIR / "settings.json").write_text(json.dumps({"relays": [relay.url]}), encoding="utf-8")
    bob = make_service(relay, SK_B)
    mal = make_service(relay, SK_M)
    try:
        st, _, j = api("POST", "/api/chat/enable", {"enabled": True})
        check(st == 200 and j["enabled"] is True, f"enable (got {st} {j})")
        st, _, j = api("POST", "/api/chat/identity", {"action": "import", "secret": SK_O.hex(), "passphrase": PASS})
        check(st == 200 and j["pubkey"] == PK_O, f"owner imported (got {st} {j})")
        owner = http_api.service()
        owner.store.upsert_profile(PK_O, "owner", "", int(time.time()))
        bob.enable()
        mal.enable()
        check(wait_until(lambda: all(any(h["connected"] for h in s.relay_health()) for s in (owner, bob, mal))), "all connected")
        st, _, j = api("GET", "/api/chat/status")
        check(st == 200 and j["unread_mentions"] == 0 and set(j["unread"]) == {"room", "dm"}, f"status carries unread_mentions (got {j})")

        # ---- contacts over HTTP: local only
        sent_before = len(relay.received_events)
        st, hs, j = api("GET", "/api/chat/contacts")
        check(st == 200 and j == {"contacts": []} and "no-store" in hs.get("cache-control", ""), f"no contacts yet (got {st} {j})")
        note = 'met at <b>conf</b> "x"'
        st, hs, j = api("POST", "/api/chat/contacts", {"action": "set", "pubkey": PK_B, "nickname": "Bob (work)", "note": note})
        check(st == 200 and j["ok"] is True and j["contact"]["nickname"] == "Bob (work)" and j["contact"]["note"] == note
              and j["contact"]["npub"] == crypto.nip19_encode("npub", PK_B) and "no-store" in hs.get("cache-control", ""),
              f"set a contact by hex (got {st} {j})")
        st, _, j = api("POST", "/api/chat/contacts", {"action": "set", "pubkey": crypto.nip19_encode("npub", PK_M), "nickname": "Mal"})
        check(st == 200 and j["contact"]["pubkey"] == PK_M, f"set a contact by npub (got {st} {j})")
        st, _, j = api("POST", "/api/chat/contacts", {"action": "set", "pubkey": PK_B, "nickname": "Bobby B"})
        check(st == 200 and [c["nickname"] for c in j["contacts"]] == ["Bobby B", "Mal"] and j["contacts"][0]["note"] == "",
              f"update a contact (got {j})")
        check(set(j["contacts"][0]) == {"pubkey", "npub", "nickname", "note", "updated_at", "profile_name", "origin"},
              "contact fields")
        for bad in ({"action": "set", "pubkey": "zz", "nickname": "x"}, {"action": "set", "pubkey": PK_B, "nickname": ""},
                    {"action": "set", "pubkey": PK_B, "nickname": "  "}, {"action": "set", "pubkey": PK_B, "nickname": "a\x07b"},
                    {"action": "set", "pubkey": PK_B, "nickname": "x" * 65}, {"action": "set", "pubkey": PK_B},
                    {"action": "set", "pubkey": PK_B, "nickname": 5}, {"action": "set", "pubkey": PK_B, "nickname": "x", "note": "n" * 257},
                    {"action": "nope", "pubkey": PK_B}, {"action": "delete", "pubkey": "npub1qqqq"}):
            st, _, j = api("POST", "/api/chat/contacts", bad)
            check(st == 400 and code_of(j) == "bad_request", f"bad contact {str(bad)[:60]} -> 400 (got {st} {j})")
        st, _, j = api("POST", "/api/chat/contacts", {"action": "delete", "pubkey": PK_M})
        check(st == 200 and j["removed"] is True and [c["pubkey"] for c in j["contacts"]] == [PK_B], "delete a contact")
        st, _, j = api("POST", "/api/chat/contacts", {"action": "delete", "pubkey": PK_M})
        check(st == 200 and j["removed"] is False, "deleting again is harmless")
        st, j, _ = http_api.handle("PUT", "/api/chat/contacts", "", b"{}")
        check(st == 405 and j["code"] == "method_not_allowed", "PUT on contacts -> 405")
        time.sleep(0.3)
        check(len(relay.received_events) == sent_before and not [e for e in relay.received_events if "Bobby" in json.dumps(e)],
              "contacts never publish anything to a relay")

        # ---- mentions
        o1 = owner.send_room_message("owner first post")
        check(wait_until(lambda: bob.store.get_event(o1["event"]["id"])), "bob sees the owner's post")
        b1 = bob.send_room_message("hey @owner up 100% today", mentions=[PK_O, PK_O])
        check(len(p_tags(b1["event"]["tags"], PK_O)) == 1 and ["p", PK_O, ""] in b1["event"]["tags"],
              f"room mention -> one ['p', key, ''] tag (got {b1['event']['tags']})")
        check(b1["event"]["id"] not in relay.published_ids() and not [e for e in relay.received_events if PK_O in json.dumps(e.get("tags"))],
              "the mention tag travels inside the room wrap only")
        b2 = bob.send_room_message("up 1000 today")
        check(p_tags(b2["event"]["tags"], PK_O) == [], "no mention, no p tag")
        b3 = bob.send_room_message("delete-me 100% @owner", reply_to=o1["event"]["id"], mentions=[PK_O])
        check(len(p_tags(b3["event"]["tags"], PK_O)) == 1, "a reply's p tag is not repeated for a mention")
        mal.send_room_message("mallory 100% @owner =evil", mentions=[PK_O])
        owner.send_room_message("note to self @owner", mentions=[PK_O])
        for bad in ([PK_B] * 17, ["zz"], "notalist", [PK_B.upper()]):
            try:
                bob.send_room_message("x", mentions=bad)
                check(False, f"mentions {str(bad)[:20]} refused")
            except ValueError:
                check(True, f"mentions {str(bad)[:20]} refused")
        check(wait_until(lambda: all(by_text(t) for t in ("hey @owner up 100% today", "up 1000 today", "delete-me 100% @owner",
                                                          "mallory 100% @owner =evil"))), "the owner received every message")
        check(owner.unread_mentions() == 3, f"three unread mentions from others (got {owner.unread_mentions()})")
        bob.delete_message(b3["event"]["id"])
        check(wait_until(lambda: owner.unread_mentions() == 2), "a deleted mention no longer counts")
        st, _, j = api("POST", "/api/chat/mute", {"action": "mute", "pubkey": PK_M})
        check(st == 200, "owner mutes mallory")
        check(owner.unread_mentions() == 1, "a muted author's mention no longer counts")
        st, _, j = api("GET", "/api/chat/status")
        check(j["unread_mentions"] == 1 and set(j["unread"]) == {"room", "dm"} and j["unread"]["room"] >= 1, f"status mentions (got {j})")
        api("GET", "/api/chat/feed?cursor=0&scope=room")                   # a page shows them, then marks them read
        st, _, j = api("POST", "/api/chat/read", {"scope": "room"})
        check(st == 200 and j["unread_mentions"] == 0 and j["unread"] == {"room": 0, "dm": 0} and set(j) == {"ok", "unread", "unread_mentions", "rooms"}
              and j["rooms"][0]["unread"] == 0 and j["rooms"][0]["mentions"] == 0,
              f"the room read mark clears mentions; unread stays {{room, dm}} (got {j})")

        # mentions over HTTP
        http_api._room_bucket.reset()
        st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "hi @bob", "mentions": [PK_B, PK_B]})
        check(st == 200, f"send with mentions (got {st} {j})")
        ev = owner.store.get_event(j["id"])
        check(ev and p_tags(ev["tags"], PK_B) == [["p", PK_B, ""]], f"HTTP mention -> p tag on the inner event (got {ev and ev['tags']})")
        check(wait_until(lambda: bob.unread_mentions() >= 1), "bob counts the owner's mention")
        for bad in ([PK_B] * 17, ["zz"], "x", {"a": 1}, [5]):
            http_api._room_bucket.reset()
            st, _, j = api("POST", "/api/chat/send", {"scope": "room", "content": "hi", "mentions": bad})
            check(st == 400 and code_of(j) == "invalid_message", f"bad mentions {str(bad)[:30]} -> 400 (got {st} {j})")
        http_api._room_bucket.reset()

        # DM with mentions; thread carries the nickname
        d1 = owner.send_dm(PK_B, "dm hi @bob 100% =1+1", mentions=[PK_B, PK_M])
        check(len(p_tags(d1["event"]["tags"], PK_B)) == 1 and p_tags(d1["event"]["tags"], PK_M) == [["p", PK_M, ""]],
              f"DM mentions: recipient tagged once, other key added (got {d1['event']['tags']})")
        st, _, j = api("GET", "/api/chat/dms")
        th = [t for t in j["threads"] if t["peer"] == PK_B]
        check(st == 200 and th and th[0]["nickname"] == "Bobby B" and {"peer", "npub", "name", "last_ts", "unread", "has_inbox"} <= set(th[0]),
              f"DM thread carries the local nickname (got {j})")
        check(wait_until(lambda: next((r for r in bob.store.query_events(0, "dm", "", 100) if r["content"].startswith("dm hi")), None)),
              "bob got the DM")
        bob.send_dm(PK_O, "dm from bob 100%")
        check(wait_until(lambda: by_text("dm from bob 100%")), "owner got bob's DM")

        # ---- search
        def search(**kw):
            st, hs, j = api("GET", "/api/chat/search?" + qs(**kw))
            return st, hs, j

        st, hs, j = search(q="100%")
        texts = [e["content"] for e in j["events"]]
        check(st == 200 and "no-store" in hs.get("cache-control", "") and set(j) == {"query", "events", "profiles", "contacts"}, f"search shape (got {st} {j})")
        check("hey @owner up 100% today" in texts and "up 1000 today" not in texts, f"'100%' matches the percent literally (got {texts})")
        check("delete-me 100% @owner" not in texts and not [t for t in texts if t.startswith("mallory")],
              f"deleted and muted messages never match (got {texts})")
        check(texts == [e["content"] for e in sorted(j["events"], key=lambda e: (-e["created_at"], -e["seq"]))], "newest first")
        st, _, j = search(q="bobby b")
        check(st == 200 and j["events"] and all(e["pubkey"] == PK_B for e in j["events"]) and j["contacts"][PK_B]["nickname"] == "Bobby B",
              f"a local nickname finds that contact's messages (got {j})")
        st, _, j = search(q="100%", scope="dm")
        check(st == 200 and {e["scope"] for e in j["events"]} == {"dm"} and len(j["events"]) == 2, f"scope=dm (got {j['events']})")
        st, _, j = search(q="100%", scope="room", limit=1)
        check(st == 200 and len(j["events"]) == 1 and j["events"][0]["scope"] == "room", "scope=room with limit")
        st, _, j = search(q="100%", scope="dm", peer=PK_M)
        check(st == 200 and j["events"] == [], "peer filter")
        for bad in ({"q": ""}, {"q": "   "}, {"q": "x" * 201}, {"q": "x", "scope": "evil"}, {"q": "x", "peer": "zz"}, {"q": "x", "limit": "z"}, {}):
            st, _, j = search(**bad)
            check(st == 400 and code_of(j) == "bad_request", f"bad search {str(bad)[:40]} -> 400 (got {st} {j})")

        # ---- export
        for text in ("=SUM(A1)", "+1+1", "-2+3", "@SUM(1)", " =1+1", "\t=1", "2026-12-03T12:00:00Z", "hello $AAPL"):
            owner.send_room_message(text)
        st, hs, raw = full("GET", "/api/chat/export?format=csv")
        check(st == 200 and hs.get("content-type") == "text/csv; charset=utf-8" and hs.get("cache-control") == "no-store"
              and hs.get("content-disposition") == 'attachment; filename="libre-terminal-chat-all.csv"', f"CSV headers (got {st} {hs})")
        no_secret(raw, "CSV export")
        text = raw.decode("utf-8")
        check(text.split("\n", 1)[0] == "timestamp,scope,peer,id,pubkey,author_nickname,author_name,reply_to,content,cards", "exact CSV header")
        rows = list(csv.DictReader(io.StringIO(text)))
        cont = [r["content"] for r in rows]
        for want in ("'=SUM(A1)", "'+1+1", "'-2+3", "'@SUM(1)", "' =1+1", "'\t=1", "2026-12-03T12:00:00Z", "hello $AAPL", "dm hi @bob 100% =1+1"):
            check(want in cont, f"CSV content cell {want!r} (got {cont})")
        check("=SUM(A1)" not in cont and "+1+1" not in cont, "no raw formula cell")
        check(all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", r["timestamp"]) for r in rows), "UTC ISO-8601 timestamps, unprefixed")
        check("delete-me 100% @owner" not in text and "mallory" not in text, "no deleted or muted message in the CSV")
        check(any(r["author_nickname"] == "Bobby B" for r in rows if r["pubkey"] == PK_B), "author_nickname from local contacts")
        check(any(r["author_name"] == "owner" for r in rows if r["pubkey"] == PK_O), "author_name from profiles")
        check(not any(k in text for k in ("raw_json", "tags_json", "outer_id", "seq")), "no raw storage fields")

        st, hs, raw = full("GET", "/api/chat/export?" + qs(format="json", scope="dm", peer=PK_B))
        check(st == 200 and hs.get("content-type") == "application/json; charset=utf-8" and hs.get("cache-control") == "no-store"
              and hs.get("content-disposition") == f'attachment; filename="libre-terminal-chat-dm-{PK_B[:12]}.json"', f"JSON headers (got {hs})")
        no_secret(raw, "JSON export")
        doc = json.loads(raw.decode("utf-8"))
        check(set(doc) == {"exported_at", "scope", "peer", "count", "messages"} and doc["scope"] == "dm" and doc["peer"] == PK_B
              and doc["count"] == len(doc["messages"]) == 2, f"JSON structure (got {doc})")
        check(all(set(m) == set(http_api.EXPORT_FIELDS) and m["scope"] == "dm" and m["peer"] == PK_B for m in doc["messages"]), "JSON rows: safe fields only")
        check({m["content"] for m in doc["messages"]} == {"dm hi @bob 100% =1+1", "dm from bob 100%"}, "JSON keeps text as written")
        st, hs, raw = full("GET", "/api/chat/export?format=json&scope=room")
        doc = json.loads(raw.decode("utf-8"))
        check(st == 200 and 'filename="libre-terminal-chat-room.json"' in hs.get("content-disposition", "")
              and {m["scope"] for m in doc["messages"]} == {"room"} and "=SUM(A1)" in {m["content"] for m in doc["messages"]},
              "room export")
        check(not [m for m in doc["messages"] if m["pubkey"] == PK_M or m["id"] == b3["event"]["id"]], "no muted or deleted row in JSON")
        no_secret(raw, "room JSON export")
        for bad in ("format=xml", "format=csv&scope=evil", "format=csv&peer=zz", "format=json&peer=" + PK_B.upper()):
            st, _, j = api("GET", "/api/chat/export?" + bad)
            check(st == 400 and code_of(j) == "bad_request", f"bad export {bad} -> 400 (got {st} {j})")
        st, _, j = api("POST", "/api/chat/export", {})
        check(st == 405, "POST on export -> 405")
    finally:
        http_api.shutdown()
        bob.shutdown()
        mal.shutdown()
        relay.stop()


test_store()
test_csv_cell()
test_flow()
server.shutdown_chat()
leaks = [i for i, b in enumerate(BODIES) if any(n.encode() in b for n in NEEDLES)]
check(not leaks, f"no answer carries a secret key (leaks at {leaks[:5]})")
httpd.shutdown()
httpd.server_close()
srv_thread.join(5)
extra = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()] or None, 10.0)
extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
check(not extra, f"no leaked threads (got {extra})")
done("test_chat_ib")
