"""Libre Chat names that read the same, drafts, hidden private messages and the log, against the fake relay (made-up keys).

Covers: which names read the same; the first private message to a look-alike is asked about, once per person and name, and nothing
leaves before the answer; a stranger who copies a contact's name gets in nobody's way; a saved nickname never reads like
another one; drafts per identity and chat, in memory only, gone once sent; one private message hidden everywhere (feed,
thread list, requests, count, search), with its edits, and shown again; an internal error logs its type and place, never a text.
"""

import hashlib
import json
import os
import sqlite3
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

from nostr_fake_relay import FakeRelay  # noqa: E402

from chat import constants as K  # noqa: E402
from chat import crypto, dm, drafts, http_api, people  # noqa: E402
from chat.service import ChatService  # noqa: E402

K.GLOBAL_POW_BITS = 0                                  # the proof of work is not what is tested here
K.PUBLISH_WAIT_SEC = 1.0
PASS = "test passphrase"
_real_encrypt = crypto.nip49_encrypt
crypto.nip49_encrypt = lambda sk, pw, log_n=4, **kw: _real_encrypt(sk, pw, 4, **kw)      # a cheap scrypt
GLOBAL = K.GLOBAL_CHANNEL_ID
LOG: list = []


def key(name):
    sk = hashlib.sha256(f"people test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_ME, ME = key("me")
SK_A, PK_A = key("alice")
SK_X, PK_X = key("the other alice")
SK_Y, PK_Y = key("a third one")
SK_B, PK_B = key("bob")


def api(svc, method, path, body=None, query=""):
    keep, http_api._svc = http_api._svc, svc
    try:
        for b in (http_api._dm_bucket, http_api._room_bucket):
            b.reset()
        return http_api.handle(method, path, query, None if body is None else json.dumps(body).encode(), log=LOG.append)[:2]
    finally:
        http_api._svc = keep


def wait_until(fn, timeout=8.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end and not fn():
        time.sleep(0.02)
    return fn()


def service(relay=None, sk=SK_ME):
    svc = ChatService(make_tmp_dir("chat-people-"), backoff_base=0.05, backoff_max=0.1)
    svc.import_identity(sk.hex(), PASS)
    if relay is not None:
        svc.update_settings(relays=[relay.url], dm_relays=[relay.url], dms_open=True)
        svc.enable(PASS)
        check(wait_until(lambda: svc.relay_health()[0]["eose"]), "connected")
    return svc


# ---------------------------------------------------------------------------------------------------------------
# equal names
# ---------------------------------------------------------------------------------------------------------------
def test_name_key():
    for a, b in (("Alice", "alice"), ("Alice", "ALICE "), ("Alice", "Аlісе"), ("Alice", "A l i c e"), ("Alice", "Al1ce"), ("Alice", "AIice"),
                 ("Alice", "Álice"), ("Alice", "Ａｌｉｃｅ"), ("Alice", "Ali\u200bce"), ("Alice", "Alice."), ("Bob", "B0b"), ("Marcom", "Marcorn"), ("🚀🚀", "🚀🚀")):
        check(people.name_key(a) == people.name_key(b) != "", f"{a!r} reads like {b!r}")
    for a, b in (("Alice", "Alicia"), ("Bob", "Rob"), ("Trader 7", "Trader 8"), ("Анна", "Ольга"), ("田中", "山田"), ("🚀", "🌙"), ("", "Alice")):
        check(people.name_key(a) != people.name_key(b), f"{a!r} does not read like {b!r}")
    check(people.name_key("") == people.name_key("  ") == "", "no name reads like nothing")


def who(svc, peer):
    return [(e["pubkey"], e["contact"], e["me"]) for e in svc.look_alikes(peer)[1]]


def test_who_counts():
    svc = service()
    svc.store.upsert_profile(PK_X, "Alice", "", 1)
    check(who(svc, PK_X) == [], "one Alice: nothing to ask")
    svc.set_contact(PK_A, "Alice")
    check(who(svc, PK_X) == [(PK_A, True, False)], "a stranger who is called like a contact")
    check(who(svc, PK_A) == [], "writing to the contact itself is not made harder by that stranger")
    svc.set_contact(PK_Y, "aIice")
    check(who(svc, PK_A) == [(PK_Y, True, False)] and who(svc, PK_Y) == [(PK_A, True, False)], "two contacts with one name")
    svc.store.upsert_profile(PK_B, "Samuel", "", 1)
    svc.update_profile("Sаmuel")
    check(who(svc, PK_B) == [(ME, False, True)], "a stranger who is called like the user")
    svc.store.upsert_profile(PK_B, "", "", 2)
    check(who(svc, PK_B) == [] and who(svc, ME) == [] and who(svc, "ab" * 32) == [], "without a name, or to oneself: nothing to ask")
    check(svc._free_nickname(PK_X, "Al1ce") == f"Al1ce · {PK_X[:4]}" and svc._free_nickname(PK_X, "SAMUEL").endswith(PK_X[:4])
          and svc._free_nickname(PK_X, "Carol") == "Carol", "a name taken from a card or a hello is marked when it reads like a known one")
    svc.shutdown()


def test_confirm_once():
    relay = FakeRelay().start()
    svc = service(relay)
    try:
        svc.set_contact(PK_A, "Alice")
        svc.store.upsert_profile(PK_X, "Alіce", "", 1)
        body = {"scope": "dm", "peer": PK_X, "content": "the plan", "client_id": "people-test-1"}
        n = len(relay.published_ids())
        st, j = api(svc, "POST", "/api/chat/send", body)
        check(st == 409 and j["code"] == "confirm_person" and j["person"]["pubkey"] == PK_X and [e["pubkey"] for e in j["look_alikes"]] == [PK_A]
              and set(j["look_alikes"][0]) == {"pubkey", "npub", "name", "contact", "me"}, f"asked first (got {st} {j})")
        time.sleep(0.2)
        check(len(relay.published_ids()) == n and not svc.store.has_dm_thread(PK_X) and svc.unsettled_sends() == [], "nothing was sent or kept")
        check(api(svc, "POST", "/api/chat/send", body)[0] == 409, "asking again without an answer: still not sent")
        check(api(svc, "POST", "/api/chat/send", {**body, "confirm_person": "yes"})[0] == 400, "the answer is true or false")
        st, j = api(svc, "POST", "/api/chat/send", {**body, "confirm_person": True})
        check(st == 200 and j["state"] == "accepted", f"confirmed: sent (got {st} {j})")
        mid = j["id"]
        st, j = api(svc, "POST", "/api/chat/send", {**body, "content": "more", "client_id": "people-test-2"})
        check(st == 200, "not asked again")
        check(api(svc, "POST", "/api/chat/send", {"scope": "dm", "peer": PK_X, "content": "the new plan", "edit": mid})[0] == 200, "an edit is not asked about")
        check(api(svc, "POST", "/api/chat/send", {"scope": "dm", "peer": PK_A, "content": "hello"})[0] == 200, "the contact is written to as ever")
        svc.set_contact(PK_B, "Bob")
        svc.store.upsert_profile(PK_X, "B0b", "", 2)
        st, j = api(svc, "POST", "/api/chat/send", {**body, "client_id": "people-test-3"})
        check(st == 409 and [e["pubkey"] for e in j["look_alikes"]] == [PK_B], "the same person under a new borrowed name: asked again")
        svc.set_contact(PK_X, "The other Alice")
        check(api(svc, "POST", "/api/chat/send", {**body, "client_id": "people-test-4"})[0] == 200, "with a nickname of its own there is nothing to ask")
    finally:
        svc.shutdown()
        relay.stop()


# ---------------------------------------------------------------------------------------------------------------
# drafts
# ---------------------------------------------------------------------------------------------------------------
def test_drafts():
    relay = FakeRelay().start()
    svc = service(relay)
    try:
        secret = "a draft nobody may find"
        dm_, rm = {"scope": "dm", "peer": PK_B}, {"scope": "room"}
        for where in (dm_, rm):
            check(api(svc, "POST", "/api/chat/draft", {**where, "text": secret, "identity": ME}) == (200, {"ok": True}), "kept")
        st, j = api(svc, "GET", "/api/chat/draft", query=f"identity={ME}")
        check(st == 200 and [(d["scope"], d["peer"], d["text"]) for d in j["drafts"]] == [("room", GLOBAL, secret), ("dm", PK_B, secret)]
              and set(j["drafts"][0]) == {"scope", "peer", "text", "reply_to", "updated_at"}, f"both come back, newest first (got {j})")
        api(svc, "POST", "/api/chat/draft", {**dm_, "text": secret + "!", "reply_to": "ab" * 32})
        check([(d["text"], d["reply_to"]) for d in svc.list_drafts()] == [(secret + "!", "ab" * 32), (secret, "")], "one per chat, the last one counts")
        check(api(svc, "POST", "/api/chat/send", {**dm_, "content": secret})[0] == 200 and len(svc.list_drafts()) == 2, "sending something else leaves it")
        check(api(svc, "POST", "/api/chat/send", {**dm_, "content": secret + "!"})[0] == 200 and [d["scope"] for d in svc.list_drafts()] == ["room"], "sending it removes it")
        api(svc, "POST", "/api/chat/draft", {**rm, "text": "  "})
        check(svc.list_drafts() == [], "an empty text removes it")
        hidden = "never sent, never saved"
        api(svc, "POST", "/api/chat/draft", {**dm_, "text": hidden})
        on_disk = b"".join(p.read_bytes() for p in svc.store.dir.iterdir() if p.is_file() and not p.name.startswith(".lock"))
        check(hidden.encode() not in on_disk and hidden not in json.dumps(relay.received_events), "not on disk, not on the network")
        svc.import_identity(SK_A.hex(), PASS, replace=True)
        check(svc.list_drafts() == [], "another identity does not see it")
        for method, body, query in (("GET", None, f"identity={ME}"), ("POST", {**dm_, "text": "x", "identity": ME}, "")):
            st, j = api(svc, method, "/api/chat/draft", body, query)
            check(st == 409 and j["code"] == "other_identity", f"{method} for the earlier identity -> 409 (got {st} {j})")
        svc.import_identity(SK_ME.hex(), PASS, replace=True)
        check([d["text"] for d in svc.list_drafts()] == [hidden], "back under the first one it is there")
        for body in ({**dm_}, {**dm_, "text": 5}, {**dm_, "text": "x", "reply_to": "zz"}, {"scope": "dm", "peer": "zz", "text": "x"}, {"scope": "all", "text": "x"},
                     {**dm_, "text": "x" * (drafts.MAX_DRAFT_CHARS + 1)}):
            check(api(svc, "POST", "/api/chat/draft", body)[0] == 400, f"{str(body)[:50]} -> 400")
        for i in range(drafts.MAX_DRAFTS + 20):
            svc.set_draft("dm", f"{i:064x}", "x")
        check(len(svc._drafts) == drafts.MAX_DRAFTS, "never more than a few hundred")
        path = svc.store.dir
        svc.shutdown()
        svc = ChatService(path)
        svc.unlock_identity(PASS)
        check(svc.list_drafts() == [], "gone when the program ends")
    finally:
        svc.shutdown()
        relay.stop()


# ---------------------------------------------------------------------------------------------------------------
# one private message hidden
# ---------------------------------------------------------------------------------------------------------------
def incoming(svc, sk, pk, text, at, tags=None):
    """A private message as it arrives. -> its id"""
    rumor = dm.build_rumor(pk, ME, text, created_at=at, extra_tags=tags)
    check(svc._on_gift_wrap(dm.wrap_dm(sk, ME, rumor)) is True, "received")
    return rumor["id"]


def test_hide_private_message():
    svc = service()
    now = int(time.time()) - 100
    svc.set_contact(PK_B, "Bob")
    incoming(svc, SK_B, PK_B, "good morning", now)
    bad = incoming(svc, SK_B, PK_B, "an ugly thing", now + 1)
    incoming(svc, SK_A, PK_A, "hello, stranger here", now + 2)
    req = incoming(svc, SK_A, PK_A, "an ugly request", now + 3)
    old_http = http_api._svc

    def seen():
        feed = json.dumps(svc.wait_for_events(0)["events"])
        return ("ugly" in feed, "ugly" in json.dumps(svc.list_dm_threads()), "ugly" in json.dumps(svc.list_requests()), "ugly" in json.dumps(svc.search_events("ugly")["events"]))
    check(seen() == (True,) * 4 and svc.unread_counts()["dm"] == 2, f"both are shown at first (got {seen()})")
    http_api._svc = svc
    try:
        for eid in (bad, req):
            st, j = http_api._mute({"action": "hide", "event_id": eid})[:2]
            check(st == 200 and j["ok"], "hidden")
    finally:
        http_api._svc = old_http
    check(seen() == (False,) * 4, f"in no list any more (got {seen()})")
    check(svc.unread_counts()["dm"] == 1 and svc.list_dm_threads()[0]["preview"] == "good morning" and svc.list_requests()[0]["preview"] == "hello, stranger here",
          "the one before it is the preview, and only that one is unread")
    incoming(svc, SK_B, PK_B, "an ugly thing, edited", now + 4, [["lt-edit", bad]])
    incoming(svc, SK_B, PK_B, "good evening", now + 5)
    check(seen() == (False,) * 4 and svc.list_dm_threads()[0]["preview"] == "good evening", "an edit does not bring it back; other messages come in")
    svc.remove_mute("event", bad)
    check("an ugly thing, edited" in json.dumps(svc.wait_for_events(0)["events"]) and svc.unread_counts()["dm"] == 3, "shown again on request, as it was edited")
    svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# the log
# ---------------------------------------------------------------------------------------------------------------
def test_log_holds_no_text():
    svc = service()
    secret = "my private words " + SK_ME.hex()

    def fail(*a, **kw):
        raise sqlite3.DatabaseError(f"cannot store {secret} from {PK_B}")
    svc.store.list_mutes = fail
    LOG.clear()
    st, j = api(svc, "POST", "/api/chat/mute", {"action": "mute", "word": "x"})
    check(st == 500 and j["code"] in ("internal", "save_failed") and "private words" not in json.dumps(j), f"the answer says nothing of it (got {st} {j})")
    check(len(LOG) == 1 and "DatabaseError" in LOG[0] and "service.py:" in LOG[0], f"the log has the type and the place (got {LOG})")
    check(not any(w in LOG[0] for w in ("private words", "cannot store", PK_B, SK_ME.hex())), "and not a word of the error")
    svc.shutdown()


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        t()
    done("test_chat_people")
