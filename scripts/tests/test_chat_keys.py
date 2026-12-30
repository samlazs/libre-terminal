"""Libre Chat identity and private room secrets survive a stop at any moment, offline (made-up keys, no relay).

Covers: two windows creating an identity at once keep exactly one, also across two services on one folder; an identity
change copied after every executed line of store.py and service.py (what a killed program leaves on disk): each copy
opens with the old or the new identity and still reads every private room, on the passphrase path (Mac, Linux), the DPAPI
path (Windows) and Windows with a room file sealed by a passphrase identity; the same with programs really killed; a room
file from another computer is reported unreadable, kept, and never taken for "no rooms".
"""

import hashlib
import os
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "--child":
    CHILD = sys.argv[2:]
else:
    CHILD = None

from _common import check, done, make_tmp_dir

from chat import crypto, http_api  # noqa: E402
from chat import service as SV  # noqa: E402
from chat import store as ST  # noqa: E402
from chat.service import ChatService  # noqa: E402

PASS = "test passphrase"
_real_encrypt = crypto.nip49_encrypt
crypto.nip49_encrypt = lambda sk, pw, log_n=4, **kw: _real_encrypt(sk, pw, 4, **kw)      # a cheap scrypt: many unlocks
_real_nip49_save = ST.ChatStore.save_identity_nip49
_MASK = b"fake-dpapi:"


def _fake_dpapi(data, protect, entropy=b""):
    """Stands in for Windows DPAPI on every system: opens without any key, refuses what it did not seal."""
    tag = _MASK + hashlib.sha256(entropy).digest()
    if protect:
        return tag + bytes(b ^ 0x5A for b in data)
    if not data.startswith(tag):
        raise ValueError("DPAPI could not open the data")
    return bytes(b ^ 0x5A for b in data[len(tag):])


ST._dpapi = _fake_dpapi


def on(platform):
    ST.sys = SimpleNamespace(platform=platform)


def key(name):
    sk = hashlib.sha256(f"keys test {name}".encode()).digest()
    return sk, crypto.get_public_key(sk).hex()


SK_A, PK_A = key("alice")
SK_B, PK_B = key("bob")
NAMES = ["Desk", "Rates", "Metals"]


def prepare(path, platform, sealed_on_windows=False):
    """A folder with identity A and three private rooms. -> {room id: secret}."""
    on(platform)
    svc = ChatService(path)
    svc.import_identity(SK_A.hex(), PASS)
    if sealed_on_windows:
        svc.store.seal_with_dpapi = False
    for n in NAMES:
        svc.create_private_room(n)
    rooms = dict(svc._room_secrets)
    svc.shutdown()
    return rooms


def reopened(path):
    """(public key, {room id: secret}, rooms listed and usable) after a fresh start on this folder."""
    svc = ChatService(path)
    try:
        pub = svc.unlock_identity(PASS)["pubkey"]
        usable = [r["name"] for r in svc.list_rooms() if r["kind"] == "private" and not r["locked"]]
        return pub, dict(svc._room_secrets), usable
    finally:
        svc.shutdown()


def snapshots(svc, path, action):
    """Run action, copying the folder after every executed line of the chat store and service. -> distinct copies."""
    files = {ST.__file__, SV.__file__}
    out, seen, busy = [], set(), [False]

    def state():
        h = hashlib.sha256()
        for p in sorted(path.iterdir()):
            if not p.name.startswith(ST.DB_FILE):
                h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\1")
        return h.hexdigest()

    def trace(frame, event, arg):
        if frame.f_code.co_filename not in files:
            return None
        if event == "line" and not busy[0]:
            busy[0] = True
            try:
                lines[0] += 1
                sig = state()
                if sig not in seen:
                    seen.add(sig)
                    copy = make_tmp_dir("chat-keys-snap-")
                    for p in path.iterdir():
                        shutil.copyfile(p, copy / p.name)
                    out.append((f"{frame.f_code.co_name}:{frame.f_lineno}", copy))
            finally:
                busy[0] = False
        return trace

    lines = [0]
    sys.settrace(trace)
    try:
        action(svc)
    finally:
        sys.settrace(None)
    return out, lines[0]


def test_killed_change(platform, sealed_on_windows=False):
    label = platform + (" with sealed rooms" if sealed_on_windows else "")
    d = make_tmp_dir("chat-keys-")
    rooms = prepare(d, platform, sealed_on_windows)
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    snaps, lines = snapshots(svc, d, lambda s: s.import_identity(SK_B.hex(), PASS, replace=True))
    svc.shutdown()
    owners, bad = [], []
    for where, copy in snaps:
        pub, got, usable = reopened(copy)
        owners.append(pub)
        if pub not in (PK_A, PK_B) or got != rooms or usable != NAMES:
            bad.append((where, pub[:8], len(got), usable))
        again = reopened(copy)                          # and after a second start (what the first one tidied up)
        if again != (pub, got, usable):
            bad.append((where, "second start", again[0][:8], len(again[1])))
    check(lines > 60 and len(snaps) >= 4, f"{label}: the change was watched ({lines} lines, {len(snaps)} disk states)")
    check(not bad, f"{label}: every private room is readable wherever the program stops (got {bad[:4]})")
    check(owners[0] == PK_A and owners[-1] == PK_B and owners == sorted(owners, key=[PK_A, PK_B].index),
          f"{label}: the old identity until the new one is saved, then the new one")
    check(reopened(d) == (PK_B, rooms, NAMES), f"{label}: the finished change")
    left = sorted(p.name for p in d.iterdir() if p.name.endswith((".next", ".tmp")))
    check(not left, f"{label}: nothing half-made is left (got {left})")


def test_foreign_room_file():
    d = make_tmp_dir("chat-keys-foreign-")
    rooms = prepare(d, "win32")                         # a Windows folder moved to a Mac or Linux computer
    blob = (d / ST.ROOMS_DPAPI).read_bytes()
    (d / ST.IDENTITY_DPAPI).unlink()
    on("linux")
    svc = ChatService(d)
    try:
        svc.import_identity(SK_A.hex(), PASS)
        check(svc._secrets_state == "unreadable" and not svc._room_secrets,
              f"a room file of another computer is unreadable, not empty (got {svc._secrets_state})")
        check([r["locked"] for r in svc.list_rooms() if r["kind"] == "private"] == [True] * 3, "its rooms stay listed, locked")
        try:
            svc.create_private_room("New")
            made = True
        except SV.RoomSecretsUnreadable:
            made = False
        check(not made and (d / ST.ROOMS_DPAPI).read_bytes() == blob, "and the file is kept, never replaced")
    finally:
        svc.shutdown()
    on("win32")
    s = ST.ChatStore(d)
    check(s.load_room_secrets() == rooms, "back on its own computer it opens")
    s.close()


def test_really_killed():
    for platform in ("linux", "win32"):
        for op in range(1, 9):
            d = make_tmp_dir("chat-keys-kill-")
            rooms = prepare(d, platform)
            p = subprocess.run([sys.executable, __file__, "--child", platform, str(op), str(d)], capture_output=True, timeout=60)
            pub, got, usable = reopened(d)
            check(p.returncode in (0, 77) and got == rooms and usable == NAMES and pub in (PK_A, PK_B),
                  f"{platform}: killed before file step {op} (exit {p.returncode}): identity and rooms open")
            if op == 1:
                check(p.returncode == 77 and pub == PK_A, f"{platform}: killed before the first file step changes nothing")


def child(platform, op, path):
    """Change the identity, and die without any clean-up right before the op-th file step."""
    from pathlib import Path
    on(platform)
    svc = ChatService(Path(path))
    svc.unlock_identity(PASS)
    left = [int(op)]

    def hook(event, args):
        if event in ("os.rename", "os.remove", "os.link") or (event == "open" and ".tmp" in str(args[0])):
            left[0] -= 1
            if left[0] == 0:
                os._exit(77)
    sys.addaudithook(hook)
    svc.import_identity(SK_B.hex(), PASS, replace=True)
    os._exit(0)


def test_two_windows_create():
    on("linux")
    for shared in (True, False):                        # two windows of one server, then two servers on one folder
        d = make_tmp_dir("chat-keys-two-")
        a = ChatService(d)
        b = a if shared else ChatService(d)
        gate, got = threading.Barrier(2), []
        for s in {id(a): a, id(b): b}.values():
            real = s.store.identity_format

            def slow(real=real):
                v = real()
                try:
                    gate.wait(0.5)
                except threading.BrokenBarrierError:
                    pass
                return v
            s.store.identity_format = slow

        def create(s, got=got):
            try:
                got.append(("ok", s.generate_identity(PASS)["pubkey"]))
            except ValueError as e:
                got.append(("refused", str(e)))
        ts = [threading.Thread(target=create, args=(s,)) for s in (a, b)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        for s in {id(a): a, id(b): b}.values():
            del s.store.identity_format
        made = [v for k, v in got if k == "ok"]
        check(len(made) == 1 and ("refused", "an identity already exists") in got, f"one identity is created, one refused ({got})")
        a.shutdown()
        b.shutdown()
        check(reopened(d)[0] == made[0], "the identity shown is the one saved")

    svc = ChatService(make_tmp_dir("chat-keys-http-"))  # the page of the second window gets a clear answer
    keep, http_api._svc = http_api._svc, svc
    try:
        svc.store.identity_format = lambda: None
        check(http_api._identity_route({"action": "generate", "passphrase": PASS})[0] == 200, "created")
        try:
            http_api._identity_route({"action": "generate", "passphrase": PASS})
            code = "created twice"
        except http_api.ApiError as e:
            code = f"{e.status} {e.code}"
        check(code == "409 identity_exists", f"a lost race answers 409 identity_exists (got {code})")
    finally:
        http_api._svc = keep
        svc.shutdown()


if __name__ == "__main__":
    if CHILD is not None:
        child(*CHILD)
    test_two_windows_create()
    test_killed_change("linux")
    test_killed_change("win32")
    test_killed_change("win32", sealed_on_windows=True)
    test_foreign_room_file()
    test_really_killed()
    done("test_chat_keys")
