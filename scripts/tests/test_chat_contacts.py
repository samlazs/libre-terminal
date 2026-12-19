"""Contacts-first chat (terminal/chat/card.py, qr.py and the request / control parts of service.py, store.py and
http_api.py), offline, against the in-process fake relay of scripts/tests/nostr_fake_relay.py.

Covers: the QR encoder against the specification's worked example (HELLO WORLD 1-M codewords and error correction),
the data capacities of versions 1-10, and a full read-back of a card's QR code (function patterns, format bits,
zig-zag placement, Reed-Solomon syndromes, alphanumeric data); contact cards (round trip, any case, intro code
derived from the key and the epoch, nothing secret inside, bad cards refused without echo); message requests (a
stranger lands in Requests with no unread count, contacts / earlier threads / own writes go to the inbox, accept,
ignore with replays kept out and newer messages starting a new request, block, drop and allow modes, muted strangers
dropped, request caps); the hello DM of a card (inbox + contact with a collision-safe nickname, a reset card's hello
lands in Requests); DM edits and unsends (applied on the peer and on the author's other device, out-of-order arrival,
only the author's own DMs in the same thread, never a room message, over HTTP); the global room's proof of work (sent,
required, other rooms unchanged); the HTTP routes (card, requests, feed scope dmreq); no secret in any answer.
"""

import hashlib
import json
import os
import threading
import time

from _common import check, done, make_tmp_dir

os.environ["TERMINAL_CHAT_ALLOW_LOCAL_WS"] = "1"   # the fake relay listens on ws://127.0.0.1

import local_paths  # noqa: E402,F401  (temporary local/ folder for the HTTP service)

from chat import card  # noqa: E402
from chat import constants as K  # noqa: E402
from chat import crypto, dm, moderation, qr  # noqa: E402
from chat import events as E  # noqa: E402
from chat import http_api  # noqa: E402
from chat import room as R  # noqa: E402
from chat.service import ChatService  # noqa: E402
from chat.store import ChatStore  # noqa: E402

from nostr_fake_relay import FakeRelay  # noqa: E402

BASELINE_THREADS = set(threading.enumerate())
SK_A = hashlib.sha256(b"contacts test alice").digest()
SK_B = hashlib.sha256(b"contacts test bob").digest()
SK_C = hashlib.sha256(b"contacts test carol").digest()
PK_A = crypto.get_public_key(SK_A).hex()
PK_B = crypto.get_public_key(SK_B).hex()
PK_C = crypto.get_public_key(SK_C).hex()
SECRETS = [SK_A.hex(), SK_B.hex(), SK_C.hex()]
PASS = None if os.name == "nt" else "test passphrase"


def wait_until(fn, timeout=15.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(step)
    return fn()


def make_service(relays, sk, **settings):
    svc = ChatService(make_tmp_dir("chat-contacts-"), backoff_base=0.05, backoff_max=0.2)
    svc.update_settings(relays=[r.url for r in relays], **settings)
    svc.import_identity(sk.hex(), PASS)
    return svc


def connected(svc, urls, timeout=15.0):
    def ok():
        h = {x["url"]: x for x in svc.relay_health()}
        return all(h.get(u, {}).get("connected") and h.get(u, {}).get("eose") for u in urls)
    return wait_until(ok, timeout)


def room_sub_open(r, rid, clients=2):
    """The room's own subscription ("room-" + 16 hex of its id) is open on the relay for `clients` connections."""
    sid = f"room-{rid[:16]}"
    with r.lock:
        n = sum(1 for c in r._clients.values() if sid in c.subs)
    return sid in r.live_subs() and n >= clients


def rows(svc, scope, peer=""):
    return svc.wait_for_events(0, scope=scope, peer=peer, limit=1000)["events"]


def by_text(svc, scope, text):
    return next((x for x in rows(svc, scope) if x["content"] == text), None)


def raises(fn, exc=ValueError):
    try:
        fn()
    except exc as e:
        return e
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------------------------------------------
# QR encoder
# ---------------------------------------------------------------------------------------------------------------
_ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34], 7: [6, 22, 38], 8: [6, 24, 42],
          9: [6, 26, 46], 10: [6, 28, 50], 11: [6, 30, 54], 12: [6, 32, 58], 13: [6, 34, 62]}
_ALNUM = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ $%*+-./:"


def _function_map(ver):
    """Function modules of a version (spec layout, independent of qr.py)."""
    n = ver * 4 + 17
    f = [[False] * n for _ in range(n)]

    def box(x0, y0, w, h):
        for y in range(max(0, y0), min(n, y0 + h)):
            for x in range(max(0, x0), min(n, x0 + w)):
                f[y][x] = True
    box(0, 0, 9, 9)
    box(n - 8, 0, 8, 9)
    box(0, n - 8, 9, 8)
    box(6, 0, 1, n)
    box(0, 6, n, 1)
    pos = _ALIGN[ver]
    for i, ax in enumerate(pos):
        for j, ay in enumerate(pos):
            if (i, j) in ((0, 0), (0, len(pos) - 1), (len(pos) - 1, 0)):
                continue
            box(ax - 2, ay - 2, 5, 5)
    if ver >= 7:
        box(n - 11, 0, 3, 6)
        box(0, n - 11, 6, 3)
    return f


def _gf_mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a <<= 1
        if a & 0x100:
            a ^= 0x11D
        b >>= 1
    return r


def _syndromes_zero(block, nsym):
    """A Reed-Solomon codeword (data + nsym check bytes) evaluates to 0 at alpha^0 .. alpha^(nsym-1)."""
    x = 1
    for _ in range(nsym):
        acc = 0
        for c in block:
            acc = _gf_mul(acc, x) ^ c
        if acc:
            return False
        x = _gf_mul(x, 2)
    return True


def _read_back(rows_, block_table):
    """Read a QR matrix back: format bits, unmask, zig-zag, de-interleave, check RS, decode the alphanumeric text."""
    n = len(rows_)
    ver = (n - 17) // 4
    m = [[c == "1" for c in r] for r in rows_]
    fmt_a = [m[i][8] for i in (0, 1, 2, 3, 4, 5, 7)] + [m[8][8], m[8][7]] + [m[8][14 - i] for i in range(9, 15)]
    fmt_b = [m[8][n - 1 - i] for i in range(8)] + [m[n - 15 + i][8] for i in range(8, 15)]
    bits = sum(1 << i for i, b in enumerate(fmt_a) if b)
    bits_b = sum(1 << i for i, b in enumerate(fmt_b) if b)
    data = (bits ^ 0x5412) >> 10
    ecl, mask = data >> 3, data & 7
    if (ecl, ver) not in block_table:
        return {"ver": ver, "ecl": ecl}
    ecc_blocks = block_table[(ecl, ver)]
    fn = _function_map(ver)
    masks = [lambda x, y: (x + y) % 2 == 0, lambda x, y: y % 2 == 0, lambda x, y: x % 3 == 0,
             lambda x, y: (x + y) % 3 == 0, lambda x, y: (x // 3 + y // 2) % 2 == 0,
             lambda x, y: x * y % 2 + x * y % 3 == 0, lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
             lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0]
    out_bits = []
    right = n - 1
    while right >= 1:
        if right == 6:
            right = 5
        for vert in range(n):
            for j in range(2):
                x = right - j
                y = n - 1 - vert if ((right + 1) & 2) == 0 else vert
                if not fn[y][x]:
                    out_bits.append(m[y][x] ^ masks[mask](x, y))
        right -= 2
    cw = [int("".join("1" if b else "0" for b in out_bits[i:i + 8]), 2) for i in range(0, len(out_bits) - 7, 8)]
    nblocks, eccper = ecc_blocks
    total = len(cw)
    short = nblocks - total % nblocks
    shortlen = total // nblocks
    lens = [shortlen if i < short else shortlen + 1 for i in range(nblocks)]
    blocks = [[] for _ in range(nblocks)]
    k = 0
    for i in range(max(lens) - eccper):
        for b in range(nblocks):
            if i < lens[b] - eccper:
                blocks[b].append(cw[k])
                k += 1
    for i in range(eccper):
        for b in range(nblocks):
            blocks[b].append(cw[k])
            k += 1
    ok_rs = all(_syndromes_zero(b, eccper) for b in blocks)
    stream = "".join(format(c, "08b") for b in blocks for c in b[:len(b) - eccper])
    mode = stream[:4]
    cbits = 9 if ver <= 9 else 11
    count = int(stream[4:4 + cbits], 2)
    pos, text = 4 + cbits, ""
    while len(text) + 2 <= count:
        v = int(stream[pos:pos + 11], 2)
        text += _ALNUM[v // 45] + _ALNUM[v % 45]
        pos += 11
    if len(text) < count:
        text += _ALNUM[int(stream[pos:pos + 6], 2)]
    return {"ver": ver, "ecl": ecl, "mask": mask, "fmt_equal": bits == bits_b, "rs": ok_rs, "mode": mode, "text": text,
            "dark": m[n - 8][8]}


def test_qr():
    d = qr.data_codewords("HELLO WORLD", 1, "M")
    check(d == [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17], "HELLO WORLD 1-M data codewords")
    check(qr.rs_remainder(d, qr.rs_divisor(10)) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23],
          "HELLO WORLD 1-M error correction codewords (specification example)")
    check([qr.num_data_codewords(v, "M") for v in range(1, 11)] == [16, 28, 44, 64, 86, 108, 124, 154, 182, 216],
          "version 1-10 data capacity at M")
    check([qr.num_data_codewords(v, "L") for v in range(1, 11)] == [19, 34, 55, 80, 108, 136, 156, 194, 232, 274],
          "version 1-10 data capacity at L")
    check(all(qr.alignment_positions(v) == _ALIGN[v] for v in _ALIGN), "alignment pattern centres")
    code = card.encode_card(PK_A, "Alice Analyst", ["wss://inbox.example.com", "wss://relay.example.org"],
                            card.intro_code(SK_A, 0)).upper()
    m = qr.encode_text(code)
    n = len(m)
    check(all(len(r) == n for r in m) and (n - 17) % 4 == 0, f"square matrix of a QR size (got {n})")
    # the specification's block table (blocks, check bytes per block); format bits M = 0, Q = 3, H = 2
    blocks = {(0, 7): (4, 18), (0, 8): (4, 22), (0, 9): (5, 22), (0, 10): (5, 26),
              (3, 7): (6, 18), (3, 8): (6, 22), (3, 9): (8, 20), (3, 10): (8, 24),
              (2, 7): (5, 26), (2, 8): (6, 26), (2, 9): (8, 24), (2, 10): (8, 28)}
    got = _read_back(m, blocks)
    check("text" in got, f"a card fits version 7-10 at M, Q or H (got {got})")
    check(got["fmt_equal"] and got["dark"], "both format copies agree; the dark module is set")
    check(got["rs"], "every Reed-Solomon block checks out")
    check(got["mode"] == "0010" and got["text"] == code, "the alphanumeric data reads back as the card")
    finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
    check([m[y][:7] for y in range(7)] == finder and [m[y][n - 7:] for y in range(7)] == finder
          and [m[n - 7 + y][:7] for y in range(7)] == finder, "three finder patterns")
    check(all(m[6][x] == ("1" if x % 2 == 0 else "0") for x in range(8, n - 8)), "timing pattern")
    check(raises(lambda: qr.encode_text("x" * 3000, "H"), qr.QRTooLong) is not None, "too long -> QRTooLong")


# ---------------------------------------------------------------------------------------------------------------
# contact cards
# ---------------------------------------------------------------------------------------------------------------
def test_cards():
    intro = card.intro_code(SK_A, 0)
    check(len(intro) == 8 and intro == card.intro_code(SK_A, 0), "intro code: 8 bytes, deterministic")
    check(intro != card.intro_code(SK_A, 1) and intro != card.intro_code(SK_B, 0), "depends on the key and the epoch")
    check(card.intro_matches(SK_A, 0, intro.hex()) and not card.intro_matches(SK_A, 1, intro.hex())
          and not card.intro_matches(SK_A, 0, "00" * 8) and not card.intro_matches(SK_A, 0, "zz"),
          "intro_matches: only the current epoch's code")
    code = card.encode_card(PK_A, "  Alice  ", ["wss://a.example.com", "ftp://bad", "wss://a.example.com",
                                                "wss://b.example.com", "wss://c.example.com", "wss://d.example.com"],
                            intro)
    check(code.startswith("ltcontact1"), "ltcontact1 prefix")
    got = card.decode_card("  " + code.upper() + "\n")
    check(got == {"pubkey": PK_A, "name": "Alice", "relays": ["wss://a.example.com", "wss://b.example.com",
                                                              "wss://c.example.com"], "intro": intro.hex()},
          f"round trip, any case, name trimmed, relays cleaned and capped (got {got})")
    check(not any(s in code.lower() for s in SECRETS) and SK_A.hex() not in json.dumps(got), "no secret in a card")
    check(card.decode_card(card.encode_card(PK_B))["intro"] == "", "a card without name, relays or intro")
    for bad, what in ((R.encode_invite(b"\x01" * 32, "x"), "a room invite"), ("npub1xyz", "an npub"),
                      (code[:-1] + ("q" if code[-1] != "q" else "p"), "a bad checksum"), (None, "not text"),
                      (crypto._bech32_encode("ltcontact", crypto._tlv(0, b"\x01" * 31)), "a 31-byte key"),
                      (crypto._bech32_encode("ltcontact", crypto._tlv(0, b"\x01" * 32) + crypto._tlv(0, b"\x02" * 32)),
                       "two keys"),
                      (crypto._bech32_encode("ltcontact", crypto._tlv(0, b"\x01" * 32) + crypto._tlv(3, b"\x01" * 4)),
                       "a short intro code")):
        e = raises(lambda b=bad: card.decode_card(b))
        check(e is not None and str(e) == "not a valid contact card", f"{what} refused without echo")
    check(raises(lambda: card.encode_card("ab")) is not None, "encode refuses a bad key")


# ---------------------------------------------------------------------------------------------------------------
# message requests
# ---------------------------------------------------------------------------------------------------------------
def test_requests():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    carol = make_service([r], SK_C)
    try:
        for s in (alice, bob, carol):
            s.enable()
        check(all(connected(s, [r.url]) for s in (alice, bob, carol)), "all connected")
        check(bob.status()["settings"]["dm_strangers"] == "requests", "requests is the default for strangers")

        a1 = alice.send_dm(PK_B, "hello stranger")
        got = wait_until(lambda: by_text(bob, "dmreq", "hello stranger"))
        check(got and got["peer"] == PK_A and got["scope"] == "dmreq", "a stranger's DM is a message request")
        check(not by_text(bob, "dm", "hello stranger") and bob.unread_counts()["dm"] == 0, "no inbox row, no unread")
        check(bob.list_dm_threads() == [] and bob.status()["requests"] == 1, "no thread; one request waiting")
        req = bob.list_requests()
        check(len(req) == 1 and req[0]["peer"] == PK_A and req[0]["count"] == 1 and req[0]["preview"] == "hello stranger"
              and req[0]["npub"].startswith("npub1"), f"request listed with a preview (got {req})")
        check(any(x["id"] == a1["id"] for x in rows(bob, "all")), "the all-scope feed carries the request row")
        check(by_text(alice, "dm", "hello stranger"), "the sender's own copy is in her inbox")

        # writing back accepts implicitly
        bob.send_dm(PK_A, "who is this?")
        check(by_text(bob, "dm", "hello stranger") and not rows(bob, "dmreq"), "writing to a sender moves the request in")
        alice.send_dm(PK_B, "your colleague")
        check(wait_until(lambda: by_text(bob, "dm", "your colleague")), "after that, the thread stays in the inbox")
        check(bob.unread_counts()["dm"] >= 1, "inbox messages count as unread")

        # carol: accept
        carol.send_dm(PK_B, "carol here")
        check(wait_until(lambda: by_text(bob, "dmreq", "carol here")), "carol lands in Requests")
        res = bob.accept_request(PK_C)
        check(res["moved"] == 1 and res["contact"]["origin"] == "accepted", "accept: contact (accepted) + row moved")
        check(by_text(bob, "dm", "carol here") and bob.status()["requests"] == 0, "accepted request is in the inbox")
        check(any(t["peer"] == PK_C and t["contact"] for t in bob.list_dm_threads()), "carol's thread is a contact's")
        carol.send_dm(PK_B, "carol again")
        check(wait_until(lambda: by_text(bob, "dm", "carol again")), "a contact's next DM goes to the inbox")
    finally:
        for s in (alice, bob, carol):
            s.shutdown()
        r.stop()


def test_ignore_block_modes():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    bob2 = None
    try:
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "connected")
        alice.send_dm(PK_B, "spam one")
        check(wait_until(lambda: by_text(bob, "dmreq", "spam one")), "request arrives")
        check(bob.ignore_request(PK_A)["deleted"] == 1 and not rows(bob, "dmreq"), "ignore forgets the request")
        # a fresh device of bob (same key, same store) replays the old wrap: it stays out
        bob_dir = bob.store.dir
        bob.shutdown()
        bob2 = ChatService(bob_dir, backoff_base=0.05, backoff_max=0.2)
        bob2.unlock_identity(PASS)
        bob2.enable()
        check(connected(bob2, [r.url]), "bob reconnects (old wraps replayed)")
        time.sleep(0.4)
        check(not rows(bob2, "dmreq") and not rows(bob2, "dm"), "the ignored message does not come back")
        time.sleep(1.1)                                   # created_at has whole-second resolution
        alice.send_dm(PK_B, "spam two")
        check(wait_until(lambda: by_text(bob2, "dmreq", "spam two")), "a newer message starts a new request")
        bob2.block_request(PK_A)
        check(not rows(bob2, "dmreq") and any(m["target"] == PK_A for m in bob2.store.list_mutes()),
              "block: request forgotten, sender muted (locally)")
        alice.send_dm(PK_B, "spam three")
        time.sleep(0.5)
        check(not by_text(bob2, "dmreq", "spam three") and not by_text(bob2, "dm", "spam three"),
              "a blocked stranger's DMs are dropped")
        check(raises(lambda: bob2.block_request("zz")) is not None, "bad peer refused")

        # modes
        bob2.remove_mute("pubkey", PK_A)
        bob2.update_settings(dm_strangers="drop")
        alice.send_dm(PK_B, "dropped hello")
        time.sleep(0.5)
        check(not by_text(bob2, "dmreq", "dropped hello") and not by_text(bob2, "dm", "dropped hello"),
              "drop: a stranger's DM is not kept")
        bob2.update_settings(dm_strangers="allow")
        alice.send_dm(PK_B, "allowed hello")
        check(wait_until(lambda: by_text(bob2, "dm", "allowed hello")), "allow: straight to the inbox")
        check(raises(lambda: bob2.update_settings(dm_strangers="maybe")) is not None, "unknown mode refused")
    finally:
        for s in (alice, bob, bob2):
            if s is not None:
                s.shutdown()
        r.stop()


def test_request_caps():
    st = ChatStore(make_tmp_dir("chat-reqcap-"))
    try:
        for i in range(K.MAX_REQUEST_THREADS + 5):
            sk = hashlib.sha256(b"cap %d" % i).digest()
            pk = crypto.get_public_key(sk).hex()
            for j in range(3 if i else K.MAX_REQUEST_MESSAGES + 4):
                rumor = dm.build_rumor(pk, PK_B, f"m{i}-{j}", created_at=1700000000 + i * 100 + j)
                st.insert_event(rumor, scope="dmreq", peer=pk)
        st.trim_requests(K.MAX_REQUEST_THREADS, K.MAX_REQUEST_MESSAGES)
        req = st.list_requests()
        check(len(req) == K.MAX_REQUEST_THREADS, f"at most {K.MAX_REQUEST_THREADS} requests kept (got {len(req)})")
        check(req[0]["last_content"] == f"m{K.MAX_REQUEST_THREADS + 4}-2", "the newest requests are kept")
        check(max(x["count"] for x in req) <= K.MAX_REQUEST_MESSAGES, "messages per request capped")
    finally:
        st.close()


# ---------------------------------------------------------------------------------------------------------------
# cards and hellos over the relay
# ---------------------------------------------------------------------------------------------------------------
def test_card_hello():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    carol = make_service([r], SK_C)
    try:
        for s in (alice, bob, carol):
            s.enable()
        check(all(connected(s, [r.url]) for s in (alice, bob, carol)), "connected")
        bob.update_profile("Bob")
        bob.update_settings(dm_relays=[r.url])
        bob.set_contact(PK_C, "Alice")                       # bob already calls someone "Alice"
        mine = bob.my_card()
        check(mine["code"].startswith("ltcontact1") and mine["name"] == "Bob" and mine["relays"] == [r.url],
              "my card: name and inbox relays")
        check(all(set(row) <= {"0", "1"} for row in mine["qr"]) and len(mine["qr"]) >= 21, "my card: QR rows")
        check(not any(s in json.dumps(mine) for s in SECRETS), "no secret key in the card answer")
        info = alice.read_card(mine["code"])
        check(info["pubkey"] == PK_B and info["has_intro"] and not info["is_contact"] and not info["is_me"],
              "read_card: who it is, without adding")
        check(raises(lambda: bob.add_contact_card(mine["code"])) is not None, "adding your own card is refused")

        alice.update_profile("Alice")
        res = alice.add_contact_card(mine["code"])
        check(res["contact"]["origin"] == "card" and res["contact"]["nickname"] == "Bob" and res["hello"]["sent"],
              f"card added as a contact, hello sent (got {res})")
        check(alice.get_peer_dm_relays(PK_B) == [r.url], "the card's inbox relay kept as a hint")
        hello = wait_until(lambda: by_text(bob, "dm", "Hi! I added you as a contact from your contact card."))
        check(hello and hello["peer"] == PK_A, "bob: the hello is in the inbox, not in Requests")
        c = bob.store.get_contacts([PK_A]).get(PK_A)
        check(c and c["origin"] == "hello" and c["nickname"] == f"Alice · {PK_A[:4]}",
              f"bob: alice became a contact; her self-chosen name cannot shadow the existing 'Alice' (got {c})")

        # a reset card retires the old intro code
        old = mine["code"]
        new = bob.reset_card()
        check(new["code"] != old and bob.status()["settings"]["card_epoch"] == 1, "reset: a new card epoch")
        bob.remove_contact(PK_C)
        carol.add_contact_card(old, "Bobby")
        got = wait_until(lambda: [x for x in rows(bob, "dmreq") if x["peer"] == PK_C])
        check(got and not bob.store.get_contacts([PK_C]), "an old card's hello lands in Requests")
        check(carol.store.get_contacts([PK_B])[PK_B]["nickname"] == "Bobby", "the adder's chosen nickname wins")
        res = carol.add_contact_card(card.encode_card(PK_A), hello=False)
        check(res["hello"] == {"sent": False}, "hello can be turned off")
        check(raises(lambda: carol.add_contact_card("ltroom1abc")) is not None, "a non-card refused")
    finally:
        for s in (alice, bob, carol):
            s.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# DM edits and unsends
# ---------------------------------------------------------------------------------------------------------------
def _ctl_wrap(sk, recipient, content, tags, created_at=None):
    rumor = dm.build_rumor(crypto.get_public_key(sk).hex(), recipient, content, extra_tags=tags, created_at=created_at)
    return rumor, dm.wrap_dm(sk, recipient, rumor)


def test_edit_unsend():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    alice2 = None
    try:
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "connected")
        bob.set_contact(PK_A, "Alice")
        m1 = alice.send_dm(PK_B, "price is 101")
        check(wait_until(lambda: by_text(bob, "dm", "price is 101")), "original arrives")
        alice.edit_dm(m1["id"], "price is 102")
        own = alice.store.get_event(m1["id"])
        check(own["content"] == "price is 102" and own["edited_at"] > 0, "the edit applies locally at once")
        got = wait_until(lambda: (bob.store.get_event(m1["id"]) or {}).get("edited_at") and bob.store.get_event(m1["id"]))
        check(got and got["content"] == "price is 102", "the edit reaches the peer")
        ctl = [x for x in rows(bob, "dm") if x["scope"] == "dmctl"]
        check(len(ctl) == 1 and ["lt-edit", m1["id"]] in ctl[0]["tags"], "the control row is in the dm feed")
        check(bob.unread_counts()["dm"] == 1, "an edit is not an unread message")
        check(not bob.search_events("price is")["events"] or all(e["scope"] != "dmctl" for e in
                                                                 bob.search_events("price is")["events"]),
              "controls never show in search")
        alice.unsend_dm(m1["id"])
        check(wait_until(lambda: (bob.store.get_event(m1["id"]) or {}).get("deleted")), "unsend reaches the peer")
        check(alice.store.get_event(m1["id"])["deleted"], "unsend applies locally")
        check(raises(lambda: alice.edit_dm(m1["id"], "again")) is not None, "an unsent message cannot be edited")

        # only the author's own messages in the same thread
        b1 = bob.send_dm(PK_A, "bob's own")
        check(raises(lambda: alice.edit_dm(b1["id"], "forged")) is not None, "editing someone else's message refused")
        check(raises(lambda: alice.send_dm(PK_B, "x", extra_tags=[["lt-edit", b1["id"]]])) is not None,
              "send_dm refuses a control naming another author's message")
        _rumor, w = _ctl_wrap(SK_C, PK_B, "forged", [["lt-edit", b1["id"]]])
        r.add_event(w)
        _rumor, w = _ctl_wrap(SK_A, PK_B, "forged by alice", [["lt-edit", b1["id"]]])
        r.add_event(w)
        time.sleep(0.6)
        check(bob.store.get_event(b1["id"])["content"] == "bob's own", "a control of another author is ignored")

        # a room message is never touched by a DM control
        bob.join_named_room("desk")
        rid = R.derive_room(K.ROOM_SEED, "desk").room_id
        alice.join_named_room("desk")
        check(wait_until(lambda: room_sub_open(r, rid)), "both in the room (its subscription open for each)")
        rm = alice.send_room_message("room text", room_id=rid)
        check(wait_until(lambda: bob.store.get_event(rm["event"]["id"])), "room message arrives")
        _rumor, w = _ctl_wrap(SK_A, PK_B, "edited room", [["lt-edit", rm["event"]["id"]]])
        r.add_event(w)
        time.sleep(0.6)
        check(bob.store.get_event(rm["event"]["id"])["content"] == "room text", "DM controls never edit room messages")

        # out of order: the edit before the original
        orig = dm.build_rumor(PK_A, PK_B, "late original", created_at=int(time.time()) - 20)
        edit_r, edit_w = _ctl_wrap(SK_A, PK_B, "late original, fixed", [["lt-edit", orig["id"]]],
                                   created_at=int(time.time()) - 10)
        r.add_event(edit_w)
        check(wait_until(lambda: [x for x in rows(bob, "dm") if x["id"] == edit_r["id"]]), "the edit is kept first")
        r.add_event(dm.wrap_dm(SK_A, PK_B, orig))
        got = wait_until(lambda: bob.store.get_event(orig["id"]))
        check(got and got["content"] == "late original, fixed", "a pending edit applies when the original arrives")

        # alice's other device follows her edits through the self-copies
        alice2 = ChatService(make_tmp_dir("chat-contacts-"), backoff_base=0.05, backoff_max=0.2)
        alice2.update_settings(relays=[r.url])
        alice2.import_identity(SK_A.hex(), PASS)
        alice2.enable()
        got = wait_until(lambda: (alice2.store.get_event(m1["id"]) or {}).get("deleted"))
        check(got, "the author's other device applies her unsend")

    finally:
        for s in (alice, bob, alice2):
            if s is not None:
                s.shutdown()
        r.stop()


def test_review_fixes():
    """A blocked sender's valid hello is dropped; a hello from a requester moves the request to the inbox; a
    requester's edit / unsend applies but is never stored; the soft cap evicts requests and controls first."""
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    try:
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "connected")
        intro = card.intro_code(SK_B, 0).hex()

        a1 = alice.send_dm(PK_B, "first ask")
        check(wait_until(lambda: by_text(bob, "dmreq", "first ask")), "a request arrives")
        _rumor, w = _ctl_wrap(SK_A, PK_B, "first ask, edited", [["lt-edit", a1["id"]]])
        r.add_event(w)
        got = wait_until(lambda: by_text(bob, "dmreq", "first ask, edited"))
        check(got and got["edited_at"] > 0, "a requester's edit applies to the request")
        check(not [x for x in rows(bob, "all") if x["scope"] == "dmctl"], "a requester's control row is not stored")

        rumor = dm.build_rumor(PK_A, PK_B, "hello again", extra_tags=[[K.HELLO_TAG, intro]])
        r.add_event(dm.wrap_dm(SK_A, PK_B, rumor))
        check(wait_until(lambda: by_text(bob, "dm", "hello again")), "a valid hello goes to the inbox")
        check(not rows(bob, "dmreq") and by_text(bob, "dm", "first ask, edited") and bob.list_requests() == [],
              "the hello moves the pending request to the inbox")

        bob.add_mute("pubkey", PK_C)                    # carol: a stranger bob blocked, holding his card
        rumor = dm.build_rumor(PK_C, PK_B, "blocked hello", extra_tags=[[K.HELLO_TAG, intro]])
        r.add_event(dm.wrap_dm(SK_C, PK_B, rumor))
        time.sleep(0.6)
        check(not by_text(bob, "dm", "blocked hello") and not by_text(bob, "dmreq", "blocked hello")
              and not bob.store.get_contacts([PK_C]), "a blocked sender's valid hello is dropped and makes no contact")
    finally:
        alice.shutdown()
        bob.shutdown()
        r.stop()

    st = ChatStore(make_tmp_dir("chat-softcap-"))
    try:
        for i in range(200):
            st.insert_event(dm.build_rumor(PK_A, PK_B, "real " + "x" * 1900, created_at=1700000000 + i),
                            scope="dm", peer=PK_A)
        for i in range(200):
            st.insert_event(dm.build_rumor(PK_C, PK_B, "spam " + "y" * 1900, created_at=1800000000 + i),
                            scope="dmreq", peer=PK_C)
        st.enforce_retention(soft_cap_bytes=st.db_used_bytes() * 3 // 4)
        left = st.query_events(0, scope="all", limit=1000)
        n_dm = sum(1 for x in left if x["scope"] == "dm")
        n_req = sum(1 for x in left if x["scope"] == "dmreq")
        check(n_dm == 200 and n_req < 200, f"the soft cap evicts newer requests before older real DMs ({n_dm}, {n_req})")
    finally:
        st.close()


# ---------------------------------------------------------------------------------------------------------------
# global room proof of work
# ---------------------------------------------------------------------------------------------------------------
def test_global_pow():
    check(K.GLOBAL_POW_BITS == 16, "the global room asks 16 bits of proof of work")
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    bob = make_service([r], SK_B)
    try:
        alice.enable()
        bob.enable()
        check(connected(alice, [r.url]) and connected(bob, [r.url]), "connected")
        res = alice.send_room_message("gm lobby")
        check(moderation.check_pow(res["outer"], 16), "a global post carries 16 bits of proof of work")
        check(wait_until(lambda: by_text(bob, "room", "gm lobby")), "and is read")
        rk = R.derive_room(K.ROOM_SEED, K.GLOBAL_ROOM_SLUG)
        inner = E.build_channel_message(SK_C, rk.room_id, "no work done")
        r.add_event(R.wrap_room_event(rk, SK_C, inner))
        weak = E.build_channel_message(SK_C, rk.room_id, "too little work")
        r.add_event(R.wrap_room_event(rk, SK_C, weak, pow_bits=8))
        time.sleep(0.6)
        check(not by_text(bob, "room", "no work done") and not by_text(bob, "room", "too little work"),
              "global wraps without enough proof of work are dropped")
        d = alice.delete_message(res["event"]["id"])
        check(moderation.check_pow(d["outer"], 16), "a global deletion carries the proof of work too")
        check(wait_until(lambda: (bob.store.get_event(res["event"]["id"]) or {}).get("deleted")), "and is honoured")
        rid = alice.join_named_room("pit")["id"]
        bob.join_named_room("pit")
        check(wait_until(lambda: room_sub_open(r, rid)), "both in a named room (its subscription open for each)")
        nr = alice.send_room_message("named room", room_id=rid)
        check(not any(t[0] == "nonce" for t in nr["outer"]["tags"]), "named rooms carry no nonce")
        check(wait_until(lambda: by_text(bob, "room", "named room")), "named room messages need no work")
    finally:
        alice.shutdown()
        bob.shutdown()
        r.stop()


# ---------------------------------------------------------------------------------------------------------------
# HTTP: card and requests
# ---------------------------------------------------------------------------------------------------------------
def api(method, path, body=None, query=""):
    raw = None if body is None else json.dumps(body).encode("utf-8")
    st, j, hs = http_api.handle(method, path, query, raw)
    for s in SECRETS:
        check(s not in json.dumps(j), "no secret key in an answer")
    return st, j, hs


def test_http():
    r = FakeRelay().start()
    alice = make_service([r], SK_A)
    try:
        http_api.service().update_settings(relays=[r.url], dm_strangers="requests")
        api("POST", "/api/chat/enable", {"enabled": True})
        st, j, _ = api("GET", "/api/chat/card")
        check(st == 503 and j["code"] == "no_identity", "no card without an identity")
        api("POST", "/api/chat/identity", {"action": "import", "secret": SK_B.hex(), "passphrase": PASS})
        bob = http_api.service()
        alice.enable()
        check(connected(bob, [r.url]) and connected(alice, [r.url]), "connected")
        st, j, hs = api("GET", "/api/chat/card")
        check(st == 200 and set(j) == {"code", "qr", "npub", "name", "relays"} and "no-store" in hs.get("Cache-Control", ""),
              f"GET card: shape, no-store (got {st} {set(j)})")
        st, j2, _ = api("POST", "/api/chat/card", {"action": "read", "code": j["code"]})
        check(st == 200 and j2["is_me"] and j2["pubkey"] == PK_B, "read own card")
        st, j3, _ = api("POST", "/api/chat/card", {"action": "reset"})
        check(st == 200 and j3["code"] != j["code"], "reset gives a new card")
        st, e, _ = api("POST", "/api/chat/card", {"action": "add", "code": "ltcontact1nope"})
        check(st == 400 and e["code"] == "invalid_card" and "nope" not in e["detail"], "bad card: 400 without echo")
        st, e, _ = api("POST", "/api/chat/card", {"action": "fly"})
        check(st == 400, "unknown card action refused")
        st, e, _ = api("POST", "/api/chat/card", {"action": "add", "code": card.encode_card(PK_C), "hello": "yes"})
        check(st == 400, "hello must be a boolean")
        st, j4, _ = api("POST", "/api/chat/card", {"action": "add", "code": card.encode_card(PK_C, "Carol"),
                                                   "hello": False})
        check(st == 200 and j4["contact"]["origin"] == "card" and any(c["pubkey"] == PK_C for c in j4["contacts"]),
              "add a card without hello")

        alice.send_dm(PK_B, "request over http")
        check(wait_until(lambda: api("GET", "/api/chat/status")[1]["requests"] == 1), "status counts the request")
        st, d, _ = api("GET", "/api/chat/dms")
        check(st == 200 and d["threads"] == [] and d["requests"][0]["peer"] == PK_A, "dms lists the request apart")
        st, f, _ = api("GET", "/api/chat/feed", query=f"scope=dmreq&peer={PK_A}&wait=0")
        check(st == 200 and [x["content"] for x in f["events"]] == ["request over http"], "feed scope dmreq")
        st, f, _ = api("GET", "/api/chat/search", query="q=request&scope=dmreq")
        check(st == 400, "search does not take scope dmreq")
        st, e, _ = api("POST", "/api/chat/requests", {"action": "maybe", "peer": PK_A})
        check(st == 400, "unknown request action refused")
        st, a, _ = api("POST", "/api/chat/requests", {"action": "accept", "peer": crypto.nip19_encode("npub", PK_A),
                                                      "nickname": "Alice"})
        check(st == 200 and a["requests"] == [] and a["threads"][0]["peer"] == PK_A
              and a["threads"][0]["preview"] == "request over http" and a["threads"][0]["contact"],
              f"accept over HTTP (npub accepted; thread with preview) (got {a.get('threads')})")
        b1 = bob.send_dm(PK_A, "typo heer")
        st, j, _ = api("POST", "/api/chat/send", {"scope": "dm", "peer": PK_A, "content": "typo here", "edit": b1["id"]})
        check(st == 200 and bob.store.get_event(b1["id"])["content"] == "typo here", f"HTTP edit (got {st} {j})")
        st, j, _ = api("POST", "/api/chat/send", {"scope": "dm", "peer": PK_C, "content": "x", "edit": b1["id"]})
        check(st == 400, "HTTP edit naming a message of another thread refused")
        st, j, _ = api("POST", "/api/chat/send", {"scope": "room", "content": "x", "edit": b1["id"]})
        check(st == 400, "edit only goes with scope dm")
        st, j, _ = api("POST", "/api/chat/delete", {"id": b1["id"]})
        check(st == 200 and bob.store.get_event(b1["id"])["deleted"], f"HTTP delete of a DM unsends it (got {st} {j})")
        got = wait_until(lambda: (alice.store.get_event(b1["id"]) or {}).get("deleted"))
        check(got, "the unsend reaches the peer")
        st, s, _ = api("POST", "/api/chat/settings", {"dm_strangers": "drop"})
        check(st == 200 and s["dm_strangers"] == "drop", "dm_strangers over /settings")
        st, s, _ = api("POST", "/api/chat/settings", {"dm_strangers": "sometimes"})
        check(st == 400, "bad dm_strangers refused")
    finally:
        alice.shutdown()
        http_api.shutdown()
        r.stop()


if __name__ == "__main__":
    test_qr()
    test_cards()
    test_request_caps()
    test_requests()
    test_ignore_block_modes()
    test_card_hello()
    test_edit_unsend()
    test_review_fixes()
    test_global_pow()
    test_http()
    leaked = wait_until(lambda: not [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
                        or None, 10)
    extra = [t for t in threading.enumerate() if t not in BASELINE_THREADS and t.is_alive()]
    check(leaked is not False and not extra, f"no leaked threads {[t.name for t in extra]}")
    done("test_chat_contacts")
