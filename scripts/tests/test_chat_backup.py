"""Libre Chat backup files, offline (made-up keys, no relay): moving to a new computer, and every way it can go wrong.

Covers: what a check says about a file (match, different, new, wrong password, damaged, not a backup) for the identity and for the
rooms, on both systems; a check changes nothing; another identity is replaced only by a request that names the present
one, a stale name replaces nothing; a key file that does not open here is named by its fingerprint, of two requests at once one
wins, and a full disk changes nothing; a password check that takes much memory needs a second request, and only one runs at a
time; the size limits of the page and the server agree; a damaged key file and an unreadable room file are set aside as *.kept, byte for byte,
and the chat goes on; restored rooms are closed, complete and usable after a restart; a full room list; nothing connects; no secret
in any answer but the encrypted file.
"""

import json
import os
import re
import threading
import time
from pathlib import Path

import test_chat_keys as base
from _common import check, done, make_tmp_dir

from chat import backup, crypto, http_api, room  # noqa: E402
from chat import constants as K  # noqa: E402
from chat import store as ST  # noqa: E402
from chat.service import ChatService  # noqa: E402

PASS, FILEPASS = base.PASS, "another password"
SK_A, PK_A, SK_B, PK_B = base.SK_A, base.PK_A, base.SK_B, base.PK_B
ANSWERS: list = []


def api(svc, body, path="/api/chat/backup"):
    keep, http_api._svc = http_api._svc, svc
    try:
        if path != "/api/chat/backup":          # the route itself: the chat is off here
            return base.post(path, body)[:2]
        st, j, hs = http_api.handle("POST", path, "", json.dumps(body).encode())
        ANSWERS.append(json.dumps(j))
        check(st != 200 or hs.get("Cache-Control") == "no-store", "never cached")
        return st, j
    finally:
        http_api._svc = keep


def ask(svc, action, text, password=FILEPASS, **more):
    return api(svc, {"action": action, "text": text, "password": password, **more})


def service(platform, sk=None, path=None):
    base.on(platform)
    svc = ChatService(path or make_tmp_dir("chat-backup-"))
    if sk is not None:
        svc.import_identity(sk.hex(), PASS)
    return svc


def files(svc):
    return {p.name: p.read_bytes() for p in svc.store.dir.iterdir() if not p.name.startswith((".lock", ST.DB_FILE))} if svc.store.dir.exists() else {}


def kept(svc):
    return {n: b for n, b in files(svc).items() if ".kept" in n}


KEY_A = crypto.nip49_encrypt(SK_A, FILEPASS)
KEY_B = crypto.nip49_encrypt(SK_B, FILEPASS)


def broken(text, at=60):
    return text[:at] + ("q" if text[at] != "q" else "p") + text[at + 1:]


# ---------------------------------------------------------------------------------------------------------------
# the identity
# ---------------------------------------------------------------------------------------------------------------
def test_check_identity():
    for platform in ("linux", "win32"):
        svc = service(platform, SK_A)
        before = files(svc)
        for what, text, pw, result in (("the same key", KEY_A, FILEPASS, "match"), ("wrapped over two lines", KEY_A[:50] + "\r\n  " + KEY_A[50:] + "\n", FILEPASS, "match"),
                                       ("another key", KEY_B, FILEPASS, "different"), ("a wrong password", KEY_A, "no", "wrong_password"),
                                       ("one letter changed", broken(KEY_A), FILEPASS, "damaged"), ("cut off", KEY_A[:100], FILEPASS, "damaged"),
                                       ("some text", "my shopping list", FILEPASS, "not_a_backup"), ("other JSON", '{"a": 1}', FILEPASS, "not_a_backup"),
                                       ("a list", "[1, 2]", FILEPASS, "not_a_backup"), ("a public key", crypto.nip19_encode("npub", PK_A), FILEPASS, "not_a_backup")):
            st, j = ask(svc, "check", text, pw)
            check(st == 200 and j["result"] == result, f"{platform}: {what} -> {result} (got {st} {j})")
        st, j = ask(svc, "check", KEY_B)
        check(j["current"]["pubkey"] == PK_A and j["backup"] == {"pubkey": PK_B, "npub": crypto.nip19_encode("npub", PK_B)} and j["here"] == "open",
              f"{platform}: both are named (got {j})")
        check(files(svc) == before and svc._pubkey == PK_A, f"{platform}: a check changes nothing")
        check(svc._pool is None, "and connects to nothing: the chat is off")
        svc.shutdown()
        svc = service(platform)
        st, j = ask(svc, "check", KEY_A)
        check(st == 200 and j["result"] == "new" and j["here"] == "none" and j["current"] is None and files(svc) == {}, f"{platform}: a new computer (got {j})")
        svc.shutdown()
    svc = service("linux", SK_A)
    svc.shutdown()
    svc = service("linux", path=svc.store.dir)
    st, j = ask(svc, "check", KEY_A)
    check(st == 409 and j["code"] == "identity_locked", f"a locked identity cannot be compared (got {st} {j})")
    svc.shutdown()
    svc = service("win32", SK_A)
    svc.shutdown()
    svc = service("win32", path=svc.store.dir)
    check(ask(svc, "check", KEY_A)[1]["result"] == "match" and svc._unlocked_sk() is None, "on Windows it is compared without a question, and stays as it was")
    svc.shutdown()


def test_restore_identity():
    for platform in ("linux", "win32"):
        svc = service(platform)
        for text, pw, result in ((KEY_A, "no", "wrong_password"), (broken(KEY_A), FILEPASS, "damaged"), ("text", FILEPASS, "not_a_backup")):
            st, j = ask(svc, "restore", text, pw)
            check(st == 200 and j["result"] == result and j["restored"] is False and files(svc) == {}, f"{platform}: {result}: nothing is taken in (got {j})")
        st, j = ask(svc, "restore", KEY_A)
        check(st == 200 and j["restored"] is True and j["result"] == "new" and svc._pubkey == PK_A and svc._pool is None, f"{platform}: a new computer takes the identity, still off (got {st} {j})")
        check(svc.store.load_identity(FILEPASS) == SK_A, f"{platform}: saved, under the password of the file unless another one is given")
        st, j = ask(svc, "restore", KEY_A)
        check(j["result"] == "match" and j["restored"] is False, f"{platform}: the same again: nothing to do")
        svc.create_private_room("Desk")
        before = files(svc)
        for name in ("", PK_B, "damaged", "yes", PK_A.upper()):
            st, j = ask(svc, "restore", KEY_B, replace=name)
            check(st == 200 and j["result"] == "different" and j["restored"] is False and j["current"]["pubkey"] == PK_A and files(svc) == before,
                  f"{platform}: replace={name[:8]!r} replaces nothing (got {j['result']}, {j['restored']})")
        st, j = ask(svc, "restore", KEY_B, replace=PK_A, passphrase="a third one")
        check(st == 200 and j["restored"] is True and svc._pubkey == PK_B and svc.store.load_identity("a third one") == SK_B, f"{platform}: the second request names it: replaced (got {st} {j})")
        check([r["name"] for r in svc.list_rooms() if not r["locked"]][1:] == ["Desk"], f"{platform}: its rooms stay readable")
        svc.shutdown()


def test_stale_page():
    """Between the check and the second request another window changes the identity."""
    svc = service("win32", SK_A)
    real = svc._compare_identity

    def late(sk):
        out = real(sk)
        svc._store_new_identity(base.SK_C, PASS, True)
        return out
    svc._compare_identity = late
    st, j = ask(svc, "restore", KEY_B, replace=PK_A)
    check(st == 409 and j["code"] == "identity_changed" and svc._pubkey == base.PK_C and svc.store.load_identity() == base.SK_C, f"the newer identity stays (got {st} {j})")
    svc.shutdown()


def test_damaged_identity():
    for platform, name in (("win32", ST.IDENTITY_DPAPI), ("linux", ST.IDENTITY_NIP49)):
        for same in (True, False):
            svc = service(platform, SK_A)
            svc.create_private_room("Desk")
            svc.shutdown()
            path = svc.store.dir
            bad = b"XX" + (path / name).read_bytes()[2:40]
            (path / name).write_bytes(bad)
            sealed = (path / ST.ROOMS_SEALED).read_bytes() if platform == "linux" else None
            svc = service(platform, path=path)
            text = KEY_A if same else KEY_B
            before = files(svc)
            st, j = ask(svc, "check", text)
            check(st == 200 and j["result"] == "new" and j["here"] == "damaged", f"{platform}: the check says that the key here is damaged (got {j})")
            st, j = ask(svc, "restore", text)
            check(j["restored"] is False and files(svc) == before, f"{platform}: not replaced without asking")
            named = j.get("replace", j["here"])
            check(re.fullmatch("file:[0-9a-f]{64}", named) and bad.hex() not in named, f"{platform}: the file is named by a fingerprint (got {named})")
            st, j = ask(svc, "restore", text, replace="damaged")
            check(j["restored"] is False and files(svc) == before, f"{platform}: the word damaged names nothing")
            st, j = ask(svc, "restore", text, replace=named)
            check(st == 200 and j["restored"] is True and kept(svc)[f"{name}.kept"] == bad, f"{platform}: restored; the damaged file is set aside (got {st} {j})")
            rooms = [r["name"] for r in svc.list_rooms() if not r["locked"]][1:]
            if same or platform == "win32":
                check(rooms == ["Desk"], f"{platform}: the rooms open again (got {rooms})")
            else:
                check(rooms == [] and kept(svc)[f"{ST.ROOMS_SEALED}.kept"] == sealed, f"{platform}: rooms sealed under the lost key are set aside")
            svc.create_private_room("Next")
            svc.shutdown()
            svc = service(platform, path=path)
            svc.unlock_identity(FILEPASS)
            check("Next" in [r["name"] for r in svc.list_rooms() if not r["locked"]], f"{platform}: the chat goes on after a restart")
            svc.shutdown()


def closed_file(kind):
    """A folder with an identity file that does not open here. -> (path, file name, its bytes)"""
    svc = service("win32" if kind == "foreign" else "linux", SK_A)
    svc.shutdown()
    name = ST.IDENTITY_DPAPI if kind == "foreign" else ST.IDENTITY_NIP49
    path = svc.store.dir / name
    if kind == "damaged":
        path.write_bytes(b"XX" + path.read_bytes()[2:40])
    return svc.store.dir, name, path.read_bytes()


def test_closed_file_is_named():
    for kind in ("foreign", "damaged"):
        folder, name, old = closed_file(kind)
        svc, other = service("linux", path=folder), service("linux", path=folder)
        names = {p.name for p in folder.iterdir()}
        st, j = ask(svc, "check", KEY_B)
        named = j.get("replace", j["here"])
        check(st == 200 and j["here"] == kind and named.startswith("file:") and {p.name for p in folder.iterdir()} == names, f"{kind}: a check names the file and leaves the folder alone (got {j})")
        for word in (kind, "", "yes"):
            st, j = ask(svc, "restore", KEY_B, replace=word)
            check(j["restored"] is False and files(svc) == {name: old} | {k: v for k, v in files(svc).items() if k != name}, f"{kind}: {word!r} replaces nothing")
        before = files(svc)
        st, j = ask(svc, "restore", KEY_B, replace="file:" + "0" * 64)
        check(st == 409 and j["code"] == "identity_changed" and files(svc) == before, f"{kind}: another file than the one that was seen (got {st} {j})")
        # both pages saw the same file; both are past the password when the first saves
        real, meet = ChatService._compare_identity, threading.Barrier(2)
        local = threading.local()

        def together(self, sk, real=real, meet=meet, local=local):
            out = real(self, sk)
            if not getattr(local, "met", False):
                local.met = True
                meet.wait(20)
            return out
        got = {}
        ChatService._compare_identity = together
        try:
            def go(s, sk, label, named=named, got=got):
                try:
                    got[label] = s.restore_backup(crypto.nip49_encrypt(sk, FILEPASS), FILEPASS, replace=named)["restored"]
                except ValueError as e:
                    got[label] = e.code
            runs = [threading.Thread(target=go, args=a) for a in ((svc, SK_B, "one"), (other, base.SK_C, "two"))]
            for t in runs:
                t.start()
            for t in runs:
                t.join(60)
        finally:
            ChatService._compare_identity = real
        check(sorted(map(str, got.values())) == ["True", "identity_changed"], f"{kind}: one wins, the other is told (got {got})")
        winner = SK_B if got["one"] is True else base.SK_C
        check(svc.store.load_identity(FILEPASS) == winner, f"{kind}: the first one that was saved stays")
        check(kept(svc) == {f"{name}.kept": old}, f"{kind}: the old file is kept, byte for byte (got {list(kept(svc))})")
        svc.shutdown()
        other.shutdown()


def test_full_disk():
    folder, name, old = closed_file("damaged")
    svc = service("linux", path=folder)
    named = ask(svc, "check", KEY_B)[1].get("replace", "damaged")
    (folder / ST.ROOMS_SEALED).write_bytes(b"sealed under the lost key")
    before = files(svc)
    for step in ("write", "swap"):
        real = ST.local_paths.replace_file, ST.os.fsync

        def full(*_a):
            raise OSError(28, "no space left on device")
        if step == "write":
            ST.os.fsync = full
        else:
            ST.local_paths.replace_file = full
        try:
            st, j = ask(svc, "restore", KEY_B, replace=named)
        finally:
            ST.local_paths.replace_file, ST.os.fsync = real
        check(st == 500 and j["code"] == "save_failed" and files(svc) == before, f"{step}: a full disk changes nothing (got {st} {j} {sorted(files(svc))})")
    st, j = ask(svc, "restore", KEY_B, replace=named)
    check(st == 200 and j["restored"] and set(kept(svc)) == {f"{name}.kept", f"{ST.ROOMS_SEALED}.kept"}, f"and later it works, both old files kept (got {st} {j} {sorted(files(svc))})")
    svc.shutdown()


def test_route_names_it():
    svc = service("linux", SK_A)
    route = "/api/chat/identity"
    st, j = api(svc, {"action": "generate", "passphrase": PASS, "replace": True, "current": PK_B}, route)
    check(st == 409 and j["code"] == "identity_changed" and svc._pubkey == PK_A, f"a new key for an identity that is not here: refused (got {st} {j})")
    st, j = api(svc, {"action": "import", "secret": SK_B.hex(), "passphrase": PASS, "replace": True, "current": PK_A}, route)
    check(st == 200 and svc._pubkey == PK_B, f"the right name replaces it (got {st} {j})")
    svc.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# the password check
# ---------------------------------------------------------------------------------------------------------------
def with_log_n(text, log_n):
    """The same encrypted key, saying that its password check takes 2^log_n rounds."""
    _, data = crypto._bech32_decode_bytes(text)
    return crypto._bech32_encode("ncryptsec", data[:1] + bytes([log_n]) + data[2:])


class CountScrypt:
    """Every password check: its rounds, and how many ran at once. Quick ones, whatever they ask for."""

    def __enter__(self):
        self.real, self.asked, self.now, self.most, lock = crypto.hashlib, [], 0, 0, threading.Lock()

        def scrypt(pw, *, n, **kw):
            with lock:
                self.asked.append(n)
                self.now += 1
                self.most = max(self.most, self.now)
            time.sleep(0.03)
            with lock:
                self.now -= 1
            return self.real.scrypt(pw, n=2, **kw)
        crypto.hashlib = type("H", (), {"scrypt": staticmethod(scrypt), "sha256": self.real.sha256, "sha512": self.real.sha512})
        return self

    def __exit__(self, *_a):
        crypto.hashlib = self.real


def test_memory():
    svc, empty = service("linux", SK_A), service("linux")
    rooms = json.loads(backup.pack_rooms([{"kind": "named", "name": "x"}], FILEPASS))
    for log_n, size, megabytes in ((20, "1 GB", 1024), (19, "512 MB", 512)):
        heavy = with_log_n(KEY_B, log_n)
        list_of_rooms = json.dumps({**rooms, "key": with_log_n(rooms["key"], log_n)})
        calls = (("check", svc, {"action": "check", "text": heavy, "password": FILEPASS}, "/api/chat/backup"),
                 ("restore", empty, {"action": "restore", "text": heavy, "password": FILEPASS}, "/api/chat/backup"),
                 ("rooms", svc, {"action": "check", "text": list_of_rooms, "password": FILEPASS}, "/api/chat/backup"),
                 ("import", empty, {"action": "import", "secret": heavy, "passphrase": FILEPASS}, "/api/chat/identity"))
        for what, s, body, route in calls:
            with CountScrypt() as c:
                st, j = api(s, body, route)
                check(st == 409 and j["code"] == "needs_memory" and size in j["detail"] and j["megabytes"] == megabytes and c.asked == [],
                      f"{what}: log_n {log_n} is not tried unasked (got {st} {j} {c.asked})")
                st, j = api(s, {**body, "allow_memory": 1}, route)
                check(st == 400 and c.asked == [], f"{what}: only true allows it (got {st} {j})")
                st, j = api(s, {**body, "allow_memory": True}, route)
                check(c.asked == [1 << log_n] and (st == 401 or j.get("result") == "wrong_password"), f"{what}: allowed, it is tried (got {st} {j} {c.asked})")
    for log_n in (0, 21, 40, 255):
        with CountScrypt() as c:
            st, j = api(svc, {"action": "check", "text": with_log_n(KEY_B, log_n), "password": FILEPASS, "allow_memory": True})
            check(c.asked == [] and st == 200 and j["result"] in ("damaged", "wrong_password"), f"log_n {log_n}: beyond the limits it is never tried (got {st} {j} {c.asked})")
    with CountScrypt() as c:
        check(api(svc, {"action": "check", "text": with_log_n(KEY_B, 18), "password": FILEPASS})[0] == 200 and c.asked == [1 << 18], "log_n 18 needs no question")
        runs = [threading.Thread(target=svc.check_backup, args=(KEY_B, "no")) for _ in range(5)]
        for t in runs:
            t.start()
        for t in runs:
            t.join(30)
        check(len(c.asked) == 6 and c.most == 1, f"one password check at a time (got {c.most} of {len(c.asked)})")
    svc.shutdown()
    empty.shutdown()


# ---------------------------------------------------------------------------------------------------------------
# the rooms
# ---------------------------------------------------------------------------------------------------------------
def old_computer(platform="linux"):
    """-> (service with five rooms, the text of its room file)"""
    svc = service(platform, SK_A)
    svc.join_named_room("macro")
    svc.create_private_room("Desk")
    secret = room.new_room_secret()
    svc.join_invite(room.encode_invite(secret, "Rates", owner=PK_B))
    svc.join_invite(room.encode_invite(room.new_room_secret(), "Ünïcode ✓"))
    st, j = api(svc, {"action": "export_rooms", "password": FILEPASS})
    check(st == 200 and j["rooms"] == 4 and j["left_out"] == [] and j["filename"].endswith(".json"), f"exported (got {st})")
    return svc, j["text"]


def view(svc):
    return {r["id"]: (r["kind"], r["name"], r["owner"], r["locked"]) for r in svc.list_rooms() if r["kind"] != "global"}


def test_rooms():
    for old_os, new_os in (("linux", "win32"), ("win32", "linux")):
        old, text = old_computer(old_os)
        secrets = dict(old._room_secrets)
        want = view(old)
        check(all(s.hex() not in text for s in secrets.values()) and "Desk" not in text and "macro" not in text, "the file shows neither secrets nor names")
        check(ask(old, "check", text)[1]["result"] == "match", "every room is here")
        for what, t, pw, result in (("a wrong password", text, "no", "wrong_password"), ("cut off", text[:-40], FILEPASS, "damaged"),
                                    ("changed list", text.replace('"rooms": "A', '"rooms": "B', 1), FILEPASS, "damaged"),
                                    ("changed key", text.replace("ncryptsec1q", "ncryptsec1p", 1), FILEPASS, "damaged"),
                                    ("a later version", text.replace('"version": 1', '"version": 2'), FILEPASS, "damaged")):
            for action in ("check", "restore"):
                st, j = ask(old, action, t, pw)
                check(st == 200 and j["result"] == result and j["kind"] == "rooms", f"{what} -> {result} (got {st} {j})")
        old.shutdown()

        svc = service(new_os)
        if new_os == "linux":
            before = files(svc)
            st, j = ask(svc, "restore", text)
            check(st == 409 and j["code"] == "identity_locked" and files(svc) == before, f"private rooms need the identity first (got {st} {j})")
            ask(svc, "restore", KEY_A)
        st, j = ask(svc, "check", text)
        check(j["result"] == "different" and [r["here"] for r in j["rooms"]] == [False] * 4 and {r["name"] for r in j["rooms"]} == {"macro", "Desk", "Rates", "Ünïcode ✓"}, f"what is missing here (got {j})")
        st, j = ask(svc, "restore", text)
        check(st == 200 and j["restored"] is True and j["skipped"] == [] and all(r["here"] for r in j["rooms"]), f"restored (got {st} {j})")
        check(view(svc) == want and svc._room_secrets == secrets, "the same rooms with the same secrets and owners")
        rows = [r for r in svc.list_rooms() if r["kind"] != "global"]
        check(not any(r["open"] for r in rows) and {r["notify_closed"] for r in rows} == {"none"} and svc._pool is None, "all closed, and nothing connects")
        check(ask(svc, "restore", text)[1]["restored"] is False, "again: nothing to do")
        svc.shutdown()
        svc = service(new_os, path=svc.store.dir)
        if new_os == "linux":
            svc.unlock_identity(FILEPASS)
        check(view(svc) == want, "also after a restart")
        svc.shutdown()


def test_rooms_beside_others():
    old, text = old_computer()
    old.shutdown()
    svc = service("linux", SK_B)
    svc.create_private_room("Mine")
    svc.join_named_room("macro")
    ask(svc, "restore", text)
    rows = {r["name"]: r for r in svc.list_rooms()}
    check(rows["Mine"]["open"] and not rows["Mine"]["locked"] and rows["macro"]["open"] and not rows["Desk"]["open"], "rooms that are here stay as they are")
    svc.shutdown()
    svc = service("linux", SK_B)
    for i in range(K.MAX_ROOMS - 3):
        svc.join_named_room(f"room{i}")
    st, j = ask(svc, "restore", text)
    check(st == 200 and j["restored"] and j["skipped"] == ["Rates", "Ünïcode ✓"] and len(svc.list_rooms()) == K.MAX_ROOMS, f"a full list: what did not fit is named (got {st} {j.get('skipped')})")
    check(len(svc._room_secrets) == 1, "no secret is kept for a room that is not listed")
    svc.shutdown()
    svc = service("linux", SK_B)
    st, j = api(svc, {"action": "export_rooms", "password": FILEPASS})
    check(st == 409 and j["code"] == "no_rooms", "nothing to export")
    svc.shutdown()


def test_unreadable_room_file():
    old, text = old_computer()
    old.shutdown()
    for platform, name in (("win32", ST.ROOMS_DPAPI), ("linux", ST.ROOMS_SEALED)):
        svc = service(platform, SK_A)
        desk = svc.create_private_room("Trading")["id"]
        st, j = api(svc, {"action": "set_aside_rooms"})
        check(st == 409 and j["code"] == "room_file_opens" and kept(svc) == {} and not svc._public_room(desk)["locked"],
              f"{platform}: a file that opens is not touched, and the answer says so (got {st} {j})")
        svc.shutdown()
        path = svc.store.dir
        (path / name).write_bytes(b"not what was saved")
        svc = service(platform, path=path)
        if platform == "linux":
            st, j = api(svc, {"action": "set_aside_rooms"})
            check(st == 409 and j["code"] == "identity_locked" and kept(svc) == {}, "with the identity locked nobody knows whether it opens")
        svc.unlock_identity(PASS)
        st, j = ask(svc, "restore", text)
        check(st == 409 and j["code"] == "room_secrets_unreadable" and files(svc)[name] == b"not what was saved", f"{platform}: refused, the file is kept (got {st} {j})")
        st, j = ask(svc, "restore", text, set_aside=True)
        check(st == 200 and j["restored"] and kept(svc) == {f"{name}.kept": b"not what was saved"}, f"{platform}: on request it is set aside, byte for byte (got {st} {j})")
        check(svc._public_room(desk)["locked"] and len(svc._room_secrets) == 3, "the lost room stays listed as locked, the others open")
        svc.create_private_room("New")
        svc.shutdown()
        (path / name).write_bytes(b"broken again")
        svc = service(platform, path=path)
        svc.unlock_identity(PASS)
        st, j = api(svc, {"action": "set_aside_rooms"})
        check(st == 200 and len(kept(svc)) == 2 and set(kept(svc).values()) == {b"not what was saved", b"broken again"}, f"{platform}: a second one takes the next name")
        svc.create_private_room("Goes on")
        svc.shutdown()


def test_sizes():
    """The largest file the program makes fits in one request, and whatever the text limit lets through does too."""
    src = (Path(ST.__file__).parent.parent / "server.py").read_text(encoding="utf-8")
    a, b = re.search(r"^CHAT_MAX_BODY = (\d+) \* (\d+)$", src, re.M).groups()
    limit = int(a) * int(b)
    rows = [{"kind": "private", "secret": f"{n:02x}" * 32, "name": "\u4e2d" * (K.MAX_ROOM_NAME_BYTES // 3), "owner": f"{n:02x}" * 32, "moved_to": "ab" * 32}
            for n in range(1, K.MAX_ROOMS + 1)]
    text = backup.pack_rooms(rows, FILEPASS)
    check(len(text) <= backup.MAX_FILE_CHARS, f"a full list of rooms is within the limit ({len(text)} of {backup.MAX_FILE_CHARS})")
    body = {"action": "restore", "password": "p" * 200, "passphrase": "p" * 200, "replace": "file:" + "0" * 64, "set_aside": True, "allow_memory": True}
    for what, t in (("the largest file", text), ("any text of that length", '"' * backup.MAX_FILE_CHARS)):
        size = len(json.dumps({**body, "text": t}).encode())
        check(size <= limit, f"{what} fits in one request ({size} of {limit})")


def test_bad_requests():
    svc = service("linux", SK_A)
    for body, code in (({"action": "open"}, "bad_request"), ({"action": "check", "text": KEY_A}, "bad_request"), ({"action": "check", "password": "x"}, "bad_request"),
                       ({"action": "check", "text": 5, "password": "x"}, "bad_request"), ({"action": "export_rooms", "password": "short"}, "weak_passphrase"),
                       ({"action": "restore", "text": "x", "password": "x", "set_aside": 1}, "bad_request"), ({"action": "check", "text": "x" * 70000, "password": "x"}, "bad_request")):
        st, j = api(svc, body)
        check(st == 400 and j["code"] == code, f"{str(body)[:50]} -> 400 {code} (got {st} {j})")
    rows = [{"kind": "private", "secret": "zz"}, {"kind": "private", "name": "x"}, 5, None, {"kind": "named", "name": "global"}, {"kind": "named", "name": 7},
            {"kind": "private", "secret": "11" * 32, "name": "ok", "owner": "zz", "moved_to": 5, "id": "00" * 32}]
    got = backup.read_backup(backup.pack_rooms(rows, "pw"), "pw")["rooms"]
    check(len(got) == 1 and set(got[0]) == {"id", "kind", "name", "secret"} and got[0]["id"] == room.derive_private_room(b"\x11" * 32, "ok").room_id,
          f"unusable rows are left out, the id is computed anew (got {got})")
    svc.shutdown()


if __name__ == "__main__":
    for t in [v for k, v in list(globals().items()) if k.startswith("test_") and callable(v)]:
        t0 = time.monotonic()
        t()
        if os.environ.get("CHAT_TEST_TIMES"):
            print(f"{t.__name__} {time.monotonic() - t0:.1f} s")
    text = "\n".join(ANSWERS)
    check(SK_A.hex() not in text and SK_B.hex() not in text and "nsec1" not in text and '"secret"' not in text and "ltroom" not in text, "no secret in any answer")
    done("test_chat_backup")
