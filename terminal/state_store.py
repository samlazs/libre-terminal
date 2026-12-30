"""Coordination for the local saved work file. Callers hold this lock through readback."""
import hashlib
import json
import re
import os
import secrets
import time
from contextlib import contextmanager

WAIT = 1.5


@contextmanager
def locked(directory, mutex):
    # The lock survives replacement of state.json and is shared by different UI ports.
    end = time.monotonic() + WAIT
    if not mutex.acquire(timeout=WAIT):
        raise TimeoutError("another window is saving")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with (directory.parent / ".state-lock").open("a+b") as handle:
            while True:
                try:
                    handle.seek(0)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise TimeoutError("another window is saving") from None
                    time.sleep(0.025)
            handle.seek(0)
            if not handle.read(1):
                handle.write(secrets.token_bytes(16))
                handle.flush()
                os.fsync(handle.fileno())
            handle.seek(0)
            identity = handle.read(16)
            if len(identity) != 16:
                raise OSError("invalid saved work identity")
            yield hashlib.sha256(identity + os.fsencode(directory.resolve()) + b"/default").hexdigest()[:24]
    finally:
        mutex.release()


def token(scope, path):
    if not path.exists():
        return scope + ".empty"
    raw = path.read_bytes()
    return revision(scope, raw, json.loads(raw))


def revision(scope, raw, obj):
    epoch = obj.get("_generation")
    if epoch:
        scope += "-" + hashlib.sha256(str(epoch).encode()).hexdigest()[:16]
    return scope + "." + hashlib.sha256(raw).hexdigest()


def replace(tmp, path, durable):
    if durable and os.name == "nt":
        import ctypes
        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32]
        if not move(str(tmp), str(path), 0x1 | 0x8):  # replace existing, write through
            raise ctypes.WinError(ctypes.get_last_error())
    else:
        os.replace(tmp, path)
        if os.name != "nt":
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)


def preserve(path, data):
    with path.open("xb") as copy:
        copy.write(data)
        copy.flush()
        os.fsync(copy.fileno())


def remember(path, write):
    marker = path.parent.parent / ".state-initialized"
    if not marker.exists():
        write(marker, "1", durable=True)


def missing(path):
    return not path.exists() and ((path.parent.parent / ".state-initialized").exists()
                                  or any(path.parent.glob("state.????????.bak.json")))


# Recovery never copies credentials, unrecognized files, or application caches.
LIVE_FILES = ("state.json", "chart-drawings.json", "update-prefs.json")


def _owned(name):
    return name in LIVE_FILES or re.fullmatch(
        r"state\.\d{8}\.bak\.json|state\.corrupt-[\d-]+\.json|chart-drawings\.corrupt-[\d-]+\.json", name)


def _inventory(directory, complete):
    files = {}
    for path in directory.iterdir():
        if path.name in LIVE_FILES or (complete and _owned(path.name)):
            if path.is_symlink() or not path.is_file():
                raise OSError("unexpected saved work file")
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def recovery(directory):
    return directory.parent / "recovery" / "saved-work"


def verified(directory, scope, key):
    if not re.fullmatch(r"\d+-[0-9a-f]{16}", key):
        raise ValueError("invalid snapshot")
    folder = recovery(directory) / key
    data = json.loads((folder / "manifest.json").read_bytes())
    if (data["scope"] != scope or data["id"] != key or folder.is_symlink()
            or _inventory(folder / "state", True) != data["files"]):
        raise ValueError("snapshot mismatch")
    return data


def snapshots(directory, scope):
    for folder in sorted(recovery(directory).glob("*-*"), reverse=True):
        try:
            yield verified(directory, scope, folder.name)
        except (OSError, KeyError, TypeError, ValueError):
            continue  # lt-allow: keep damaged copies on disk and try the next verified recovery source


def snapshot_before_update(directory, scope, old, write, *, kind="update"):
    """One new directory per operation. Only a verified manifest makes it selectable."""
    key = f"{time.time_ns()}-{secrets.token_hex(8)}"
    folder = recovery(directory) / key
    target = folder / "state"
    folder.mkdir(mode=0o700, parents=True)
    target.mkdir(mode=0o700)
    complete = kind in ("update", "newer")
    files = _inventory(directory, complete)
    for name in files:
        preserve(target / name, (directory / name).read_bytes())
    if files != _inventory(directory, complete) or files != _inventory(target, True):
        raise OSError("saved work changed during snapshot")
    data = {"id": key, "scope": scope, "kind": kind, "files": files, "rev": old.get("_rev", 0),
            "uidrev": old.get("uidrev"), "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    write(folder / "manifest.json", json.dumps(data), durable=True)
    if verified(directory, scope, key) != data:
        raise OSError("snapshot verification failed")
    return key
