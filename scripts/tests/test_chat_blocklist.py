"""Built-in slur filter (terminal/chat/blocklist.py and its hooks in service.py / store.py), offline, against the
in-process fake relay of scripts/tests/nostr_fake_relay.py (ws://127.0.0.1 only; nothing reaches a real relay).

Covers: the matcher (disguised spellings caught; market chat, numbers, amounts and innocent words left alone; linear
time on crafted input); a blocked room message, DM or card label from another user is never stored, counted, searched
or exported, leaves no trace in the drop counter, and is not taken in again; a blocked display name is ignored; the
owner's own messages are never filtered on their own computer; the one-time purge of stored history keeps the owner's
rows and never creates chat.db. Slur inputs are kept base64-encoded, as in blocklist.py.
"""

import base64
import hashlib
import os
import threading
import time
from pathlib import Path

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401

from chat import blocklist, crypto, dm  # noqa: E402
from chat import constants as K  # noqa: E402
from chat import events as E  # noqa: E402
from chat import room as R  # noqa: E402
from chat.service import ChatService  # noqa: E402
from chat.store import ChatStore  # noqa: E402

# Transport tests: strangers' DMs go straight to the inbox and the global room asks no proof of work here; message
# requests and the global room's proof of work are covered in test_chat_contacts.py.
import chat.constants as _K  # noqa: E402
import chat.store as _S  # noqa: E402

_K.GLOBAL_POW_BITS = 0
_S.DEFAULT_SETTINGS["dm_strangers"] = "allow"

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())


def d(b64: str) -> str:
    return base64.b64decode(b64).decode("ascii")


N = d("bmlnZ2Vy")
NA = d("bmlnZ2E=")
F = d("ZmFnZ290")
WHOLE = d("bmlnIGZhZyBmYWdneSBraWtlIHNwaWMgZ29vayBiZWFuZXIgY2hpbmsgY29vbiBqYXAgcGFraSBkeWtlIHRyYW5ueSB0cmFubmllIHJl"
          "dGFyZCByZXRhcmRlZA==").split()
STRONG = d("bmlnZ2VyIG5pZ2dhIG5pZ2dhaCBuaWdndWggbmlnbGV0IGZhZ2dvdCBmYWdnaXQgd2V0YmFjayBqaWdhYm9vIHJhZ2hlYWQgdG93ZWxo"
           "ZWFk").split()


def key(name):
    sk = hashlib.sha256(f"blocklist test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")          # the owner of the service under test
SK_B, PK_B = key("bob")
SK_C, PK_C = key("carol")
SK_D, PK_D = key("dave")
CH = K.GLOBAL_CHANNEL_ID
NOW = int(time.time())
PASS = None if os.name == "nt" else "test passphrase"
_SK = {PK_A: SK_A, PK_B: SK_B, PK_C: SK_C, PK_D: SK_D}
ROOM = R.derive_room()


def wait_until(fn, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def msg(sk, text, **kw):
    return E.build_channel_message(sk, CH, text, created_at=NOW, **kw)


def w(ev):
    return R.wrap_room_event(ROOM, _SK[ev["pubkey"]], ev)


def room_rows(svc):
    return [e for e in svc.wait_for_events(cursor=0, scope="room", limit=1000)["events"]
            if e["kind"] == K.KIND_CHANNEL_MESSAGE]


def health(svc, url):
    return next((h for h in svc.relay_health() if h["url"] == url), {})


def make_service(relay, chat_dir=None):
    svc = ChatService(chat_dir or make_tmp_dir("chat-block-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[relay.url], dm_relays=[relay.url])
    svc.import_identity(SK_A.hex(), PASS)
    svc.enable(PASS)
    urls = [h["url"] for h in svc.relay_health()]
    check(urls and all(u.startswith("ws://127.0.0.1:") for u in urls), f"only the local fake relay is used ({urls})")
    check(wait_until(lambda: health(svc, relay.url).get("eose")), "connected with EOSE")
    return svc


# ---------------------------------------------------------------------------------------------------------------
# the matcher
# ---------------------------------------------------------------------------------------------------------------
def test_matcher():
    b = blocklist.is_blocked
    fullwidth = "".join(chr(ord(c) + 0xFEE0) for c in N)
    flags = "".join(chr(0x1F1E6 + ord(c) - 97) for c in N)
    squared = "".join(chr(0x1F170 + ord(c) - 97) for c in N.upper().lower())
    caught = {
        "plain": N, "upper": N.upper(), "title": N.title(), "plural": N + "s", "in a sentence": f"you are a {N}!",
        "variant": NA + "s", "leet": N.replace("i", "1").replace("e", "3"), "leet symbol": N.replace("i", "!"),
        "spaced": " ".join(N), "dotted": ".".join(N), "dotted leet": ".".join(N.replace("i", "1")),
        "split in two": N[:3] + " " + N[3:], "split in three": N[:2] + " " + N[2:4] + " " + N[4:],
        "Cyrillic i": N.replace("i", "і"), "Cyrillic e and o": F.replace("o", "о"),
        "Greek capital": "Ν" + N[1:].upper(), "fullwidth": fullwidth, "regional letters": flags,
        "squared letters": squared, "zero-width inside": N[:3] + "​" + N[3:],
        "soft hyphen inside": N[:3] + "­" + N[3:], "combining mark": N[0] + "̈" + N[1:],
        "repeated letters": "".join(c * 3 for c in N), "compound": "sand" + N, "f-word": F,
        "f-word split": F[:3] + " " + F[3:], "f-word leet": F.replace("a", "4").replace("o", "0"),
        "f-word at sign": F[:1] + "@" + F[2:], "cashtag": "$" + WHOLE[8].upper(), "markdown": f"**{F}**",
        "in a URL": f"https://example.com/{N}", "mention prefix": "@" + N,
    }
    for word in STRONG:
        caught[f"strong {word[:2]}*"] = f"lol {word}s"
    for word in WHOLE:
        caught[f"whole {word[:2]}*"] = f"they are {word}"
        caught[f"whole {word[:2]}* title"] = word.title() + "!"
    caught["whole plural"] = WHOLE[3] + "s"
    caught["whole leet"] = WHOLE[8].replace("o", "0")
    caught["f-word spaced"] = " ".join(F)
    caught["hyphen spaced"] = "-".join(N)
    caught["split with hyphen"] = N[:3] + "-" + N[3:]
    caught["code-like but a word"] = N + "2"
    for label, text in caught.items():
        check(b(text), f"caught: {label}")

    kept = [
        "Niger", "Nigeria GDP up 3%", "Nigel bought more", "nigh on 5%", "600k", "600k shares", "900k at 1.99",
        "in 1994", "in 1993 rates were higher", "on 1994 levels", "in IG Germany", "Japan", "Japanese yen",
        "Pakistan bonds", "raccoon", "cocoon", "tycoon", "spooked markets", "retardation", "Apple Co on Monday",
        "the market got its wet back", "spicy", "Scunthorpe", "$NVDA 600k shares", "Q3 revenue 4.5bn",
        "FY24 guidance, 5G, B2B, H1", "a b c d e f", "1 9 9 4", "U.S. S&P 500", "fagot", "beanery",
        "Spick and span", "$SPY puts", "@carol nice call", "jab at the Fed", "pack it in", "dyed in the wool",
        "Gook" + "in", "chinkapin", "faggio", "covid19 vaccine", "s1gnal", "g00d", "x86 chips", "4.2% 10y",
        "s" + N + "ing at the Fed", N[:4] + "ardly bid", N[:4] + "le", "", "     ",
        "CPI could spook markets", "the Fed spooks bonds", "JAP225", "NI26", "NI29", "FA26", "FA29", "NI6", "FA9",
        "NI16 NI65", "bid 6 0 0 k", "9 0 0 k", "buy $F $A $G", "F, A, G are moving", "F / A / G", "F A G are moving",
        "🇵🇦🇰🇮", "🇰🇮🇰🇪",
        "tx fa9907" + "0" * 58, "id " + "fa99" + "07ab" * 15, "npub1fa9907xk4qz8u3h0cl7m9q5r2s6t8v0w4y6a8c0e2g4j6",
        "$N $I $G $G $E $R", "N, I, G, G, E, R", "nice JA P", "F.A. Cup", "e.g. Fed",
    ]
    for text in kept:
        check(not b(text), f"kept: {text!r}")
    check(not b(None) and not b(123) and not b(["x"]), "non-text is never blocked")

    for crafted in ("n" * 8000, "ni" + "g" * 8000, "n i " * 2000, "x " * 4000, ("і" + "g") * 4000,
                    "".join(c * 500 for c in N)):
        t0 = time.perf_counter()
        blocklist.is_blocked(crafted)
        check(time.perf_counter() - t0 < 3.0, f"crafted input checked fast, no catastrophic backtracking ({crafted[:6]!r}...)")

    ev = {"pubkey": PK_B, "content": "look at this", "tags": [["lt-card", "markets", N, "x"]]}
    check(blocklist.is_blocked_event(ev), "a blocked card label")
    check(not blocklist.is_blocked_event(dict(ev, tags=[["lt-card", "markets", "overview", "x"]])), "a clean card")
    check(not blocklist.is_blocked_event(dict(ev, tags=[["t", N]])), "other tags are not text the chat shows")
    check(not blocklist.is_blocked_event(None), "not an event")
    check(blocklist.is_blocked_event(dict(ev, tags=[["lt-card", N[:2], N[2:4], N[4:]]])),
          "a card label spread over its parts")
    check(not blocklist.is_blocked_event(dict(ev, tags=123)) and not blocklist.is_blocked_event(dict(ev, tags=None)),
          "malformed tags never raise")
    check(isinstance(blocklist.VERSION, int) and blocklist.VERSION >= 1, "a list version")
    check(N not in Path(blocklist.__file__).read_text(encoding="utf-8").lower(), "the words are not plain text in source")


# ---------------------------------------------------------------------------------------------------------------
# the service: dropped on arrival without a trace
# ---------------------------------------------------------------------------------------------------------------
def test_room_and_dm():
    with FakeRelay() as r:
        svc = make_service(r)
        try:
            dropped0 = svc.dropped
            clean_b = msg(SK_B, "hello all")
            bad_b = msg(SK_B, f"you {N}")
            bad_card = msg(SK_C, "nice card", extra_tags=[["lt-card", "markets", F, "x"]])
            named = msg(SK_D, "gm", extra_tags=[["name", N.title()]])
            own_bad = msg(SK_A, f"{F} from another device of mine")
            reply = msg(SK_C, "what?", reply_to=bad_b["id"], reply_pubkey=PK_B)
            for ev in (clean_b, bad_b, bad_card, named, own_bad, reply):
                r.add_event(w(ev))
            want = {clean_b["id"], named["id"], own_bad["id"], reply["id"]}
            check(wait_until(lambda: {e["id"] for e in room_rows(svc)} == want), "clean, own and reply rows arrive")
            time.sleep(0.4)
            ids = {e["id"] for e in room_rows(svc)}
            check(ids == want, f"blocked messages of others never appear ({len(ids)} rows)")
            for gone in (bad_b, bad_card):
                check(svc.store.get_event(gone["id"]) is None, "a blocked message is not stored")
            check(svc.unread_counts()["room"] == 3, "unread counts only the visible messages of others")
            check(svc.dropped == dropped0, "the drop counter does not move (no trace)")
            check(not (svc.store.get_profiles([PK_D]).get(PK_D) or {}).get("name"), "a blocked display name is ignored")
            row = next(e for e in room_rows(svc) if e["id"] == reply["id"])
            check(row.get("reply_to") == bad_b["id"], "a reply to a blocked message stays a plain reply")
            check(not [e for e in svc.search_events(N)["events"] if e["pubkey"] != PK_A],
                  "search never finds a blocked message")

            # replayed copies are not taken in again, and the author's deletion of it changes nothing visible
            r.inject(w(bad_b))
            r.add_event(w(E.build_delete(SK_B, [bad_b["id"]], "", channel_id=CH)))
            time.sleep(0.4)
            check({e["id"] for e in room_rows(svc)} == want and svc.store.get_event(bad_b["id"]) is None,
                  "a replay and a deletion of a blocked message leave no row")

            # the owner's own message sent from this computer shows as usual
            mine = svc.send_room_message(f"testing {N}")
            check(svc.store.get_event(mine["event"]["id"]) is not None, "the owner's own message is kept")

            # direct messages
            _r1, good_wrap, _s1 = dm.wrap_dm_pair(SK_B, PK_A, "private hello")
            bad_rumor, bad_wrap, _s2 = dm.wrap_dm_pair(SK_C, PK_A, f"{F} {N}")
            card_rumor, card_wrap, _s3 = dm.wrap_dm_pair(SK_D, PK_A, "see card",
                                                         extra_tags=[["lt-card", "x", N.upper(), "y"]])
            for ev in (bad_wrap, card_wrap, good_wrap):
                r.add_event(ev)
            check(wait_until(lambda: [e for e in svc.wait_for_events(0, scope="dm")["events"] if e["pubkey"] == PK_B]),
                  "the clean DM arrives")
            time.sleep(0.4)
            dms = svc.wait_for_events(0, scope="dm")["events"]
            check({e["pubkey"] for e in dms} == {PK_B}, "blocked DMs never appear")
            check(svc.store.get_event(bad_rumor["id"]) is None and svc.store.get_event(card_rumor["id"]) is None,
                  "blocked DMs are not stored")
            check(svc.unread_counts()["dm"] == 1, "DM unread counts only the clean one")
            check(svc.dropped == dropped0, "still no trace in the drop counter")
            rows = svc.export_history(scope="all")
            others = [x for x in rows if x.get("pubkey") != PK_A]
            check(rows and others and not [x for x in others if blocklist.is_blocked(str(x))],
                  "export carries no blocked message of others")
        finally:
            svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# the one-time purge of stored history
# ---------------------------------------------------------------------------------------------------------------
def test_purge():
    fresh = make_tmp_dir("chat-block-fresh-")
    st = ChatStore(fresh)
    check(st.purge_blocked(PK_A, 1, blocklist.is_blocked_event, blocklist.is_blocked) == 0, "nothing to purge")
    check(not (fresh / "chat.db").exists(), "the purge never creates chat.db")
    st.close()

    chat_dir = make_tmp_dir("chat-block-old-")
    st = ChatStore(chat_dir)
    old_bad, old_ok = msg(SK_B, f"old {N}"), msg(SK_B, "old clean")
    old_mine = msg(SK_A, f"my old {F}")
    old_card = msg(SK_C, "card", extra_tags=[["lt-card", "x", F, "y"]])
    for ev in (old_bad, old_ok, old_mine, old_card):
        st.insert_event(ev, scope="room", peer=CH)
    rumor = dm.build_rumor(PK_C, PK_A, f"psst {N}")
    st.insert_event(rumor, scope="dm", peer=PK_C)
    st.upsert_profile(PK_D, N.title(), "", NOW)
    st.upsert_profile(PK_C, "carol", "", NOW)
    st.close()

    with FakeRelay() as r:
        svc = make_service(r, chat_dir)
        try:
            check(svc.store.get_event(old_bad["id"]) is None, "an old blocked room message is purged")
            check(svc.store.get_event(old_card["id"]) is None, "an old blocked card is purged")
            check(svc.store.get_event(rumor["id"]) is None, "an old blocked DM is purged")
            check(svc.store.get_event(old_ok["id"]) is not None, "an old clean message is kept")
            check(svc.store.get_event(old_mine["id"]) is not None, "the owner's own old message is kept")
            names = svc.store.get_profiles([PK_C, PK_D])
            check(not (names.get(PK_D) or {}).get("name") and names[PK_C]["name"] == "carol", "blocked name blanked")
            check(svc.store.get_meta("blocklist_version") == str(blocklist.VERSION), "purge recorded once")
            check(svc.store.purge_blocked(PK_A, blocklist.VERSION, blocklist.is_blocked_event,
                                          blocklist.is_blocked) == 0, "and not run again for the same version")
            check(r.received_events == [], "the purge publishes nothing")
        finally:
            svc.shutdown()


if __name__ == "__main__":
    test_matcher()
    test_room_and_dm()
    test_purge()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10.0)
    extra = [t.name for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(not extra, f"no leaked threads (got {extra})")
    done("test_chat_blocklist")
