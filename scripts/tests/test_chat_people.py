"""Libre Chat names that read the same, drafts, hidden private messages and the log, against the fake relay (made-up keys).

Covers: which names read the same, by Unicode's own data, and that real names of many alphabets do not; an answer counts for the name
that was asked about; the first private message to a look-alike is asked about, once per person and name, and nothing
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
from chat import crypto, dm, drafts, http_api, lookalikes, people  # noqa: E402
from chat.service import ChatService, clean_profile_name  # noqa: E402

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


INVISIBLE = ("\u115f\u1160\u3164\uffa0\u00ad\u2060\u061c\u034f\u2800\u180e\u200b\u200c\u200d\u200e\u202e\u2061\u2066\u206f\ufeff\ufe00\ufe0e\ufe0f"
             "\u17b4\u180b\U000e0001\U000e0041\U000e0100\U0001d159\U0001d173\U00013441")
# what is seen -> letters of other alphabets that draw it
TWINS = {"l": "\u04cf\u0406\u0399\u05d5\u0627\u13de\u01c0", "G": "\u050c\u13c0", "V": "\u0474\u13d9", "C": "\u03f9\u0421\u13df", "j": "\u03f3\u0458\u0237", "o": "\u0585\u03bf\u043e\u1d0f",
         "h": "\u0570\u04bb", "S": "\u054f\u0405\u13da", "A": "\u13aa\u0391\u0410", "B": "\u13f4\u0392\u0412", "H": "\u13bb\u041d", "P": "\u13e2\u03a1\u0420", "T": "\u13a2\u03a4",
         "a": "\u0251\u0430\u1d00", "E": "\u13ac\u0395", "n": "\u0578\u057c", "u": "\u057d\u03c5", "M": "\u13b7\u039c", "K": "\u13e6\u212a", "d": "\u0501\u13e7", "w": "\u0561\u051d"}
REAL = """Анна Мария Иван Дмитрий Ольга Сергей Наталья Юлия Пётр Михаил Елена Андрей Екатерина Алексей Татьяна Олександр Тарас Оксана Богдан Ніна
Γιώργος Μαρία Ελένη Νίκος Κώστας Αννα Δημήτρης Σοφία Παναγιώτης Χρήστος Βασίλης Ιωάννα
Արամ Անի Հայկ Տիգրան Նարե Սոնա Դավիթ Մարիամ Գոռ Օհան
김민준 이서연 박지훈 최수빈 정하은 강도윤 조은우 윤서준 장지우 임하준 한지민 오세훈
محمد أحمد فاطمة علي حسين خديجة يوسف مريم عمر زينب سارة خالد ليلى هدى
राम रीमा राजू रोमा सीता सुनीता 田中 山田 鈴木 小林 王伟 李娜 สมชาย สมหญิง דוד משה שרה""".split()
LATIN = "Alice Bob Carol Dave Emma Oliver Samuel Peter Maria Anna Ivan Tom Kate Chris Nina Alex Sam Max Leo Eva Ian Lea Hugo Igor Olga Sofia Nikos Aram Ani Lena".split()


def test_unicode_twins():
    for ch in INVISIBLE:
        for shape in (f"Alice{ch}", f"{ch}Alice", f"Al{ch}ice"):
            check(clean_profile_name(shape) == "Alice", f"U+{ord(ch):04X} shows nothing and goes from a name (got {clean_profile_name(shape)!r})")
            check(people.name_key(shape) == people.name_key("Alice"), f"U+{ord(ch):04X}: a saved name with it still reads the same")
        check(clean_profile_name(ch * 3) == "" and people.name_key("***" + ch) == people.name_key("***"), f"U+{ord(ch):04X}: nothing stays nothing, signs too")
    for plain, twins in TWINS.items():
        for ch in twins:
            check(people.alike(f"Xa{ch}er", f"Xa{plain}er"), f"U+{ord(ch):04X} reads like {plain}")
    for a, b in (("Alice", "A\u2223ice"), ("Alice", "A\u2758ice"), ("Max", "Ma\u00d7"), ("Eve", "E\u2228e"), ("Umar", "\u222amar"), ("Oslo", "\u25cbslo"),
                 ("Alice", "A\u2223ice \u25cb"), ("Alice", "A\u2758ice\u00d7"), ("Max", "Ma\u00d7 \u2223"),
                 ("Alice", "A\u2502ice"), ("Alice", "A\u23d0ice"), ("Max", "Ma\u2716"), ("Bob", "B\u25efb"), ("Bob", "B\u2218b"), ("Bob", "B\U0001f534b"), ("Samuel", "Sa\u2605uel"),
                 ("Alice", "A\u0964ice"), ("Alice", "Al\u00a1ce"), ("Bob", "B\uff61b"), ("Pete", "Pe\u2021e"), ("Alice", "Ali\u2768e"), ("Ivan", "\u0964van"), ("Olivia", "\u3002livia"),
                 ("Bob", "B()b"), ("Pete", "Pe+e"), ("Alice", "Alice!"), ("Alice", "A|ice |"),
                 ("O'Brien", "O\u02bcBrien"), ("O'Brien", "O\u02b9Brien"), ("Nosa", "\u039do\u017fa"), ("Anna", "Anna \u25cb"), ("Anna", "\u00d7 Anna \u00d7")):
        check(people.alike(a, b) and people.alike(b, a), f"{a!r} reads like {b!r}: signs that draw letters, and signs beside a name")
    for a, b in (("Alice", "Bob \u00d7"), ("\u00d7", "\u25cb"), ("\u30b5\u30fc", "\u30b5"), ("\u4f50\u3005\u6728", "\u4f50\u6728"), ("Tom", "T\u2605"), ("Tomi", "Tom\u2605"),
                 ("Anna", "An\u2013a"), ("\u2605", "\u2606"), ("*****", "Alice \u2713"), ("*", "A \u25cb"), ("JP Morgan", "J.D. Morgan"), ("Oscar", "O'car"),
                 ("\ufdfa" * 63 + "\u25cb", "\ufdfa" * 62 + "\u00d7a")):
        check(not people.alike(a, b), f"{a!r} does not read like {b!r}")
    for a, b in (("Bob", "B\u0585b"), ("Paypal", "\u0420\u0430ypa\u04cf"), ("ΑΝΝΑ", "αννα"), ("Anna", "ΑΝΝΑ"), ("\u2764\ufe0f", "\u2764")):
        check(people.alike(a, b) and people.alike(b, a), f"{a!r} reads like {b!r}")


def test_real_names():
    names = REAL + LATIN
    allowed = {frozenset(p) for p in (("Анна", "Anna"), ("Αννα", "Anna"), ("Анна", "Αννα"))}         # these do look the same
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:] if people.alike(a, b) and frozenset((a, b)) not in allowed]
    check(pairs == [], f"different names stay different (got {pairs})")
    check(all(clean_profile_name(n) == n for n in names), "and are shown as they were written")


def test_data_file():
    text = lookalikes.DATA.read_text(encoding="ascii")
    check(len(text) < 60_000 and "UNICODE LICENSE V3" in text and "Copyright (c) 1991" in text, "a small file with its licence")


def test_twins_are_asked_about():
    """What a stranger may do with such a name: neither get the first message unasked nor a nickname that reads the same."""
    svc = service()
    svc.set_contact(PK_A, "Alice")
    svc.set_contact(PK_B, "Bob")
    for i, name in enumerate(("Alice\u3164", "Alice\u2060", "B\u0585b", "\u13aalice", "A\u04cf\u0456ce", "\u13f4ob", "A\u2223ice", "Al\u2758ce"), 1):
        svc._learn_name(PK_X, [["name", name]], i)
        shown = svc.store.get_profiles([PK_X])[PK_X]["name"]
        try:
            svc.confirm_person(PK_X, False)
            asked = []
        except people.ConfirmPerson as e:
            asked = [x["pubkey"] for x in e.look_alikes]
        check(asked == [PK_B if "b" in name else PK_A], f"{ascii(name)}: asked about (got {len(asked)})")
        check(svc._free_nickname(PK_X, name).endswith(f"\u00b7 {PK_X[:4]}"), f"{ascii(shown)}: marked as a nickname")
    svc.shutdown()


def test_answer_belongs_to_a_name():
    """The name changes between the question and the answer, or goes away and comes back."""
    relay = FakeRelay().start()
    svc = service(relay)
    n = [0]

    def send(**more):
        n[0] += 1
        return api(svc, "POST", "/api/chat/send", {"scope": "dm", "peer": PK_X, "content": "the plan", "client_id": f"people-name-{n[0]}", **more})

    def name(text, at):
        svc._learn_name(PK_X, [["name", text]], at)
    try:
        svc.set_contact(PK_A, "Alice")
        svc.set_contact(PK_B, "Bob")
        name("Alice", 1)
        check(send()[0] == 409, "asked about Alice")
        name("Bob", 2)
        st, j = send(confirm_person=True)
        check(st == 409 and j["person"]["name"] == "Bob" and [e["pubkey"] for e in j["look_alikes"]] == [PK_B], f"yes to Alice is no yes to Bob (got {st} {j})")
        check(send(confirm_person=True, confirm_name="Alice")[0] == 409, "nor when the page says which name it showed")
        check(send(confirm_person=True, confirm_name="Bob")[0] == 200 and send()[0] == 200, "the right name: sent, and not asked again")
        name("Zelda", 3)
        check(send()[0] == 200, "a name of its own: nothing to ask")
        name("Bob", 4)
        check(send()[0] == 409, "the borrowed name again: asked again")
        check(send(confirm_person=True)[0] == 200, "answered")
        name("Bob", 5)
        check(send()[0] == 200, "the same name in a newer message changes nothing")
        svc.set_contact(PK_X, "alice")
        check(send()[0] == 409 and send(confirm_person=True)[0] == 200, "a nickname that reads like another contact's")
        name("Robert", 6)
        check(send()[0] == 200, "with a nickname the name they give themselves does not matter")
        svc.set_contact(PK_X, "Bob")
        check(send(content="an edit", edit=api(svc, "GET", "/api/chat/feed", query=f"scope=dm&peer={PK_X}")[1]["events"][0]["id"], client_id=None)[0] == 200
              and send()[0] == 409, "an edit neither asks nor answers")
    finally:
        svc.shutdown()
        relay.stop()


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
