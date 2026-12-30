"""Libre Chat identity and private room secrets survive a stop at any moment, offline (made-up keys, no relay).

Covers: two windows creating an identity at once keep exactly one, also across two services on one folder; an identity
change copied after every executed line of store.py and service.py (what a killed program leaves on disk): each copy
opens with the old or the new identity and still reads every private room, on the passphrase path (Mac, Linux), the DPAPI
path (Windows) and Windows with a room file sealed by a passphrase identity; the same with programs really killed; a room
file from another computer is reported unreadable, kept, and never taken for "no rooms"; two programs on one folder never mix
their files; an identity file of the other system is reported and never deleted; what an interrupted change left behind
goes after a safe start; the files are those that version 1.9 reads.

test_chat_identity_faults.py takes every file step of the change through a full disk, a locked file and a kill.
"""

import hashlib
import json
import os
import shutil
import sqlite3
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
from chat import folder_lock as FL  # noqa: E402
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
SK_C, PK_C = key("carol")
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
            if not p.name.startswith((ST.DB_FILE, FL.LOCK_FILE)):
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
                    pass  # lt-allow: the other window did not come: the test goes on alone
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


def post(path, body):
    """The answer of the HTTP route itself, without the "is the chat on" step."""
    try:
        return http_api._POST[path](body)
    except http_api.ApiError as e:
        return e.status, {"detail": e.detail, "code": e.code, **(e.extra or {})}, {}


def refusal(fn):
    """The code (or text) of the refusal fn ends in; "" when it goes through."""
    try:
        fn()
    except (ValueError, OSError) as e:
        return getattr(e, "code", "") or f"{type(e).__name__}: {e}"
    return ""


def files(path):
    return {p.name: p.read_bytes() for p in path.iterdir() if not p.name.startswith((ST.DB_FILE, FL.LOCK_FILE, ST.SETTINGS_FILE))}


def test_locked_then_refused():
    """The room file stays locked while A becomes B; then B -> C fails. B must still open every room."""
    for why in ("no passphrase", "disk full", "file still locked"):
        on("linux")
        d = make_tmp_dir("chat-keys-locked-")
        rooms = prepare(d, "linux")
        svc = ChatService(d)
        svc.unlock_identity(PASS)
        real, real_save = ST.local_paths.replace_file, ST.ChatStore.save_identity

        def locked(tmp, path, *a, real=real, **kw):
            if str(path).endswith(ST.ROOMS_SEALED):
                raise PermissionError(13, "in use")
            return real(tmp, path, *a, **kw)

        def full(*a, **kw):
            raise OSError(28, "No space left on device")
        ST.local_paths.replace_file = locked
        try:
            svc.import_identity(SK_B.hex(), PASS, replace=True)
            check(svc.status()["identity"]["pubkey"] == PK_B and svc._room_secrets == rooms, f"{why}: the first change is done")
            if why != "file still locked":
                ST.local_paths.replace_file = real
            if why == "disk full":
                ST.ChatStore.save_identity = full
            got = refusal(lambda: svc.import_identity(SK_C.hex(), None if why == "no passphrase" else PASS, replace=True))
        finally:
            ST.local_paths.replace_file, ST.ChatStore.save_identity = real, real_save
        check(got, f"{why}: the second change is refused ({got})")
        svc.shutdown()
        check(reopened(d) == (PK_B, rooms, NAMES), f"{why}: the saved identity still opens every room")


def test_memory_follows_disk():
    """chat.db cannot be written right after the identity was saved: the app must go on with the new identity."""
    on("linux")
    d = make_tmp_dir("chat-keys-memory-")
    prepare(d, "linux")
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    real = svc.store.set_meta

    def full(k, v):
        raise sqlite3.OperationalError("database or disk is full")
    svc.store.set_meta = full
    got = refusal_any(lambda: svc.import_identity(SK_B.hex(), PASS, replace=True))
    check(got == "" and svc.status()["identity"]["pubkey"] == PK_B, f"the change is done and in use ({got})")
    check(crypto.nip49_decrypt(svc.export_identity(PASS)["ncryptsec"], PASS) == (SK_B, 0), "an export carries the new key and its origin")
    del svc.store.set_meta
    check(svc.store.set_meta == real, "chat.db can be written again")
    svc.create_private_room("Later")
    svc.shutdown()
    pub, got, usable = reopened(d)
    check(pub == PK_B and usable == [*NAMES, "Later"], f"a room made afterwards and all others open (got {usable})")
    s = ST.ChatStore(d)
    check(s.get_meta("key_security") == "0", "the origin of the key is noted once chat.db can be written")
    s.close()


def refusal_any(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"
    return ""


def racer(role, path):
    """Two programs replace the identity at once: P1 is halfway when P2 starts."""
    import time
    from pathlib import Path
    on("linux")
    d = Path(path)
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    half, other = d / "_half", d / "_other"
    real_stage, real_save = svc.store.stage_room_secrets, svc.store.save_identity

    def wait(p, sec):
        end = time.monotonic() + sec
        while not p.exists() and time.monotonic() < end:
            time.sleep(0.01)

    def stage(rooms, sk):
        real_stage(rooms, sk)
        half.write_text("1")
        wait(other, 1.0)

    def save(sk, pw=None, create_only=False):
        real_save(sk, pw, create_only=create_only)
        other.write_text("1")
        time.sleep(0.2)
    if role == "P1":
        svc.store.stage_room_secrets = stage
    else:
        (d / "_ready").write_text("1")
        wait(half, 20)
        svc.store.save_identity = save
    if role == "P1":
        wait(d / "_ready", 20)
    got = refusal(lambda: svc.import_identity((SK_B if role == "P1" else SK_C).hex(), PASS, replace=True))
    print(f"{role}={got or 'done'}", flush=True)
    svc.shutdown()
    os._exit(0)


def test_two_programs_replace():
    d = make_tmp_dir("chat-keys-race-")
    rooms = prepare(d, "linux")
    ps = [subprocess.Popen([sys.executable, __file__, "--child", r, "race", str(d)], stdout=subprocess.PIPE, text=True) for r in ("P1", "P2")]
    got = " ".join(p.communicate(timeout=60)[0].strip() for p in ps)
    check(got == "P1=done P2=identity_changed", f"one program wins, the other is told and changes nothing (got {got})")
    check(reopened(d) == (PK_B, rooms, NAMES), "the winner's identity opens every room")


def test_other_program():
    for platform in ("linux", "win32"):
        d = make_tmp_dir("chat-keys-other-")
        rooms = prepare(d, platform)
        old, other = ChatService(d), ChatService(d)
        old.unlock_identity(PASS)
        other.unlock_identity(PASS)
        first = other.create_private_room("Theirs")["id"]
        second = old.create_private_room("Ours")["id"]          # its list of secrets was read before "Theirs"
        s = ST.ChatStore(d)
        check(set(s.load_room_secrets(SK_A)) == {*rooms, first, second}, f"{platform}: rooms made in two programs are both kept")
        other.import_identity(SK_B.hex(), PASS, replace=True)
        before = files(d)
        for what, fn in (("a new room", lambda: old.create_private_room("Late")), ("leaving a room", lambda: old.leave_room(second)),
                         ("a new identity", lambda: old.import_identity(SK_C.hex(), PASS, replace=True))):
            got = refusal(fn)
            check(got == "identity_changed" and files(d) == before, f"{platform}: {what} under the replaced identity is refused ({got})")
        old.shutdown()
        other.shutdown()
        check(files(d) == before and set(s.load_room_secrets(SK_B)) == {*rooms, first, second}, f"{platform}: and nothing changed")
        s.close()


def test_folder_lock():
    d = make_tmp_dir("chat-keys-lock-")
    rooms = prepare(d, "linux")
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    before = files(d)
    real = svc.store.lock
    with FL.FolderLock(d).held():                       # as another program would
        svc.store.lock = lambda wait=0.1: real(min(wait, 0.1))
        for fn in (lambda: svc.import_identity(SK_B.hex(), PASS, replace=True), lambda: svc.create_private_room("Late")):
            got = refusal(fn)
            check(got == "busy" and files(d) == before and svc._room_secrets == rooms, f"a held folder refuses and changes nothing ({got})")
        keep, http_api._svc = http_api._svc, svc
        try:
            st, j, _ = post("/api/chat/identity", {"action": "generate", "passphrase": PASS, "replace": True})
        finally:
            http_api._svc = keep
        check((st, j["code"]) == (409, "busy") and "Nothing was changed" in j["detail"], f"the page is told (got {st} {j})")
    svc.store.lock = real
    p = subprocess.run([sys.executable, __file__, "--child", "hold", "hold", str(d)], timeout=60)
    check(p.returncode == 77, "a program ended while it held the folder")
    svc.import_identity(SK_B.hex(), PASS, replace=True)
    svc.shutdown()
    check(reopened(d) == (PK_B, rooms, NAMES), "its lock ended with it")


def test_foreign_identity():
    d = make_tmp_dir("chat-keys-windows-")
    rooms = prepare(d, "win32")                         # made on Windows, moved to a Mac or Linux computer
    before = files(d)
    on("linux")
    svc = ChatService(d)
    keep, http_api._svc = http_api._svc, svc
    try:
        got = refusal(lambda: svc.generate_identity(PASS))
        check(got == "identity_foreign" and files(d) == before, f"creating an identity leaves the Windows file alone ({got})")
        check(http_api.status()["foreign_identity"] == "windows", "the status names the Windows identity")
        for body in ({"action": "generate", "passphrase": PASS}, {"action": "import", "secret": SK_B.hex(), "passphrase": PASS},
                     {"action": "unlock", "passphrase": PASS}):
            st, j, _ = post("/api/chat/identity", body)
            check((st, j["code"]) == (409, "identity_foreign") and "made on Windows" in j["detail"] and "Export" in j["detail"]
                  and len(j["detail"]) <= 200, f"{body['action']}: refused, with what to do (got {st} {j})")
        got = refusal(lambda: svc.store.save_identity(SK_B, PASS, create_only=True))
        check(got.startswith("FileExistsError") and files(d) == before, f"create_only refuses a file of the other kind ({got})")
        svc.import_identity(SK_B.hex(), PASS, replace=True)
        check((d / "identity.dpapi.kept").read_bytes() == before[ST.IDENTITY_DPAPI], "an explicit replacement sets the file aside")
        check((d / ST.ROOMS_DPAPI).read_bytes() == before[ST.ROOMS_DPAPI], "and leaves its rooms alone")
    finally:
        http_api._svc = keep
        svc.shutdown()
    (d / ST.IDENTITY_NIP49).unlink()
    (d / "identity.dpapi.kept").rename(d / ST.IDENTITY_DPAPI)
    on("win32")
    check(reopened(d) == (PK_A, rooms, NAMES), "back on Windows, renamed back, all of it opens")

    d = make_tmp_dir("chat-keys-mac-")                  # made on a Mac or Linux computer, moved to Windows
    rooms = prepare(d, "linux")
    before = files(d)
    on("win32")
    svc = ChatService(d)
    keep, http_api._svc = http_api._svc, svc
    try:
        check(http_api.status()["foreign_identity"] == "mac_linux", "the status names the Mac or Linux identity")
        st, j, _ = post("/api/chat/identity", {"action": "generate"})
        check((st, j["code"]) == (409, "identity_exists") and "Unlock it with its passphrase" in j["detail"], f"creating says so ({j})")
        got = refusal(lambda: svc.store.save_identity(SK_B, None, create_only=True))
        check(got.startswith("FileExistsError") and files(d) == before, f"create_only refuses it on Windows too ({got})")
        svc.unlock_identity(PASS)
        svc.import_identity(SK_B.hex(), None, replace=True)
        check((d / "identity.ncryptsec.kept").read_bytes() == before[ST.IDENTITY_NIP49], "and a replacement sets it aside")
    finally:
        http_api._svc = keep
        svc.shutdown()
    check(reopened(d) == (PK_B, rooms, NAMES), "its rooms come along")


def test_one_lock_order():
    """The folder is always taken before the state lock, so no two windows wait for each other."""
    for platform in ("linux", "win32"):
        d = make_tmp_dir("chat-keys-order-")
        prepare(d, platform)
        on(platform)
        svc = ChatService(d)
        svc.update_settings(relays=[])
        real, wrong, taken = svc.store.lock, [], [0]

        def lock(wait=5.0, real=real, svc=svc, wrong=wrong, taken=taken):
            taken[0] += 1
            if svc._state_lock._is_owned() and not svc.store._folder._mutex._is_owned():
                wrong.append(sys._getframe(1).f_code.co_name)
            return real(wait)
        svc.store.lock = lock
        svc.enable(PASS)
        rid = svc.create_private_room("One more")["id"]
        svc.leave_room(rid)
        svc._late_security = 1
        svc._tidy_identity()
        svc.import_identity(SK_B.hex(), PASS, replace=True)
        svc.shutdown()
        check(taken[0] > 5 and not wrong, f"{platform}: the folder is never taken while the state lock is held (got {wrong})")


def test_rooms_damaged_in_use():
    on("linux")
    d = make_tmp_dir("chat-keys-damaged-")
    prepare(d, "linux")
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    keep, http_api._svc = http_api._svc, svc
    try:
        (d / ST.ROOMS_SEALED).write_bytes(b"damaged")
        before = files(d)
        for body in ({"action": "import", "secret": SK_B.hex()}, {"action": "generate"}):
            st, j, _ = post("/api/chat/identity", {**body, "passphrase": PASS, "replace": True})
            check((st, j["code"]) == (409, "room_secrets_unreadable") and files(d) == before,
                  f"{body['action']}: an unreadable room file is named as the reason (got {st} {j})")
    finally:
        http_api._svc = keep
        svc.shutdown()


def test_second_program_needs_no_passphrase():
    on("win32")
    d = make_tmp_dir("chat-keys-second-")
    first, second = ChatService(d), ChatService(d)      # both show the start page
    made = first.generate_identity()["pubkey"]
    keep, http_api._svc = http_api._svc, second
    try:
        st, j, _ = post("/api/chat/identity", {"action": "generate"})
        ident = http_api.status()["identity"]
        check((st, j["code"]) == (409, "identity_exists") and ident["pubkey"] == made and not ident["locked"],
              f"the identity of the other window is open at once, no passphrase asked (got {st} {ident})")
    finally:
        http_api._svc = keep
        first.shutdown()
        second.shutdown()


def test_leftovers_go():
    d = make_tmp_dir("chat-keys-left-")
    rooms = prepare(d, "linux")
    s = ST.ChatStore(d)
    s.stage_room_secrets(rooms, SK_B)                   # a change to B stopped before the identity was saved
    waiting = [n for n in files(d) if n.endswith(".next")]
    check(len(waiting) == 1, "a stopped change left its waiting file")
    (d / ST.ROOMS_NEXT).write_bytes((d / waiting[0]).read_bytes())       # as the version before named it
    check(PK_B[:16] not in waiting[0] and SK_B.hex()[:16] not in waiting[0], "its name tells nobody whose it is")
    left = files(d)
    locked = ChatService(d)
    locked.shutdown()
    check(files(d) == left, "nothing goes before the saved identity opened its rooms")
    check(reopened(d) == (PK_A, rooms, NAMES), "the old identity opens every room")
    check(sorted(files(d)) == [ST.IDENTITY_NIP49, ST.ROOMS_SEALED], f"then the leftovers go (got {sorted(files(d))})")
    s.stage_room_secrets(rooms, SK_B)
    (d / ST.ROOMS_SEALED).write_bytes(b"damaged")
    pub, got, usable = reopened(d)
    check(not got and any(n.endswith(".next") for n in files(d)), "while no room file opens, the waiting one stays")
    s.close()


def seal_19(rooms, sk):
    """A room file exactly as version 1.9 wrote it."""
    k = crypto.hkdf_expand(crypto.hkdf_extract(b"libre-terminal/room-secrets/v1", sk), b"seal", 32)
    return crypto.nip44_encrypt(json.dumps({r: v.hex() for r, v in rooms.items()}, separators=(",", ":")), k)


def read_19(path, sk):
    """The rooms version 1.9 sees: rooms.sealed under the identity key, nothing else."""
    k = crypto.hkdf_expand(crypto.hkdf_extract(b"libre-terminal/room-secrets/v1", sk), b"seal", 32)
    raw = json.loads(crypto.nip44_decrypt((path / "rooms.sealed").read_text(encoding="ascii").strip(), k))
    return {r: bytes.fromhex(v) for r, v in raw.items()}


def test_version_19():
    d = make_tmp_dir("chat-keys-19-")
    rooms = prepare(d, "linux")
    (d / "identity.ncryptsec").write_text(crypto.nip49_encrypt(SK_A, PASS), encoding="ascii")
    (d / "rooms.sealed").write_text(seal_19(rooms, SK_A), encoding="ascii")
    check(reopened(d) == (PK_A, rooms, NAMES), "the files of 1.9 open")
    svc = ChatService(d)
    svc.unlock_identity(PASS)
    svc.import_identity(SK_B.hex(), PASS, replace=True)
    svc.shutdown()
    check(read_19(d, SK_B) == rooms and crypto.nip49_decrypt((d / "identity.ncryptsec").read_text(encoding="ascii"), PASS)[0] == SK_B,
          "after a change 1.9 opens the identity and every room")
    (d / "rooms.sealed").write_text(seal_19(rooms, SK_A), encoding="ascii")       # stopped halfway by the version before
    (d / "rooms.sealed.next").write_text(seal_19(rooms, SK_B), encoding="ascii")
    check(reopened(d) == (PK_B, rooms, NAMES) and read_19(d, SK_B) == rooms and not (d / "rooms.sealed.next").exists(),
          "a waiting file of the version before opens and moves into place")


def hold(path):
    from pathlib import Path
    with FL.FolderLock(Path(path)).held():
        os._exit(77)


if __name__ == "__main__":
    if CHILD is not None:
        {"race": lambda: racer(CHILD[0], CHILD[2]), "hold": lambda: hold(CHILD[2])}.get(CHILD[1], lambda: child(*CHILD))()
    test_locked_then_refused()
    test_memory_follows_disk()
    test_two_programs_replace()
    test_other_program()
    test_folder_lock()
    test_foreign_identity()
    test_one_lock_order()
    test_rooms_damaged_in_use()
    test_second_program_needs_no_passphrase()
    test_leftovers_go()
    test_version_19()
    test_two_windows_create()
    test_killed_change("linux")
    test_killed_change("win32")
    test_killed_change("win32", sealed_on_windows=True)
    test_foreign_room_file()
    test_really_killed()
    done("test_chat_keys")
