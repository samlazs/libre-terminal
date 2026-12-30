"""Coordination for the local saved work file. Callers hold this lock through readback."""
import hashlib
import json
import re
import os
import secrets
import stat
import time
from contextlib import contextmanager, suppress

WAIT = 1.5


def profile(identity):
    if len(identity) != 16:
        raise OSError("invalid saved work identity")
    return hashlib.sha256(identity + b"/default").hexdigest()[:24]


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
            yield profile(handle.read(16))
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
    copy = path.open("xb")
    try:
        with copy:
            copy.write(data)
            copy.flush()
            os.fsync(copy.fileno())
    except BaseException:
        with suppress(OSError):
            path.unlink()
        raise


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


def _direct(path):
    with suppress(FileNotFoundError):
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("linked snapshot path")
    return path


def _inventory(directory, complete):
    files = {}
    for path in _direct(directory).iterdir():
        if path.name in LIVE_FILES or (complete and _owned(path.name)):
            if not _direct(path).is_file():
                raise OSError("unexpected saved work file")
            files[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return files


def recovery(directory):
    return _direct(_direct(directory.parent / "recovery") / "saved-work")


KEY = re.compile(r"[0-9]+-[0-9a-f]{16}")
FULL = {"update", "newer"}
KINDS = FULL | {"layout", "import", "private", "delete", "undo", "restore"}
COPY_BYTES = 100 * 1024 * 1024
BAD_COPY = (OSError, KeyError, TypeError, ValueError, RecursionError)


def _manifest(folder):
    key = folder.name
    if not KEY.fullmatch(key):
        raise ValueError("invalid snapshot")
    data = json.loads(_direct(_direct(folder) / "manifest.json").read_bytes())
    if (data["id"] != key or data["kind"] not in KINDS or type(data["rev"]) is not int
            or not re.fullmatch("[0-9a-f]{24}", data["scope"])
            or not re.fullmatch(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", data["created"])
            or not isinstance(data["files"], dict)
            or any(not _owned(k) or not re.fullmatch("[0-9a-f]{64}", v) for k, v in data["files"].items())):
        raise ValueError("invalid manifest")
    return data


def verified(directory, scope, key):
    if not KEY.fullmatch(key):
        raise ValueError("invalid snapshot")
    folder = recovery(directory) / key
    data = _manifest(folder)
    if _inventory(folder / "state", True) != data["files"]:
        raise ValueError("snapshot mismatch")
    return data


def _folders(directory):
    root = recovery(directory)
    if root.exists():
        yield from sorted((p for p in root.iterdir() if KEY.fullmatch(p.name)), reverse=True)


def snapshots(directory, scope):
    for folder in _folders(directory):
        try:
            data = _manifest(folder)
            if "state.json" in data["files"]:
                yield {**data, "earlier": data["scope"] != scope}
        except BAD_COPY:
            yield {"id": folder.name, "damaged": True}


def _discard(folder, names=None):
    # Never recursively delete. Inspect the entire two-level tree before unlinking any file.
    state = _direct(_direct(folder) / "state")
    manifest = _direct(folder / "manifest.json")
    if set(folder.iterdir()) - {state, manifest}:
        return
    files = list(state.iterdir()) if state.exists() else []
    if any(not _owned(p.name) or not _direct(p).is_file() for p in files):
        return
    if names is not None and {p.name for p in files} != set(names):
        return
    for path in files:
        path.unlink()
    if state.exists():
        state.rmdir()
    manifest.unlink(missing_ok=True)
    folder.rmdir()


def prune(directory, protect):
    with suppress(*BAD_COPY):
        groups = {True: [], False: []}
        for folder in _folders(directory):
            with suppress(*BAD_COPY):
                if not _direct(folder).is_dir():
                    continue
                if not _direct(folder / "manifest.json").exists():
                    if folder.name not in protect and time.time() - folder.stat().st_mtime > 3600:
                        _discard(folder)
                    continue
                doc = _manifest(folder)
                state = _direct(folder / "state")
                size = sum(_direct(state / name).stat().st_size for name in doc["files"])
                groups[doc["kind"] in FULL].append((folder, doc, size))
        for full, rows in groups.items():
            kinds, keep, total = set(), set(protect), 0
            for folder, doc, size in rows:
                if not full and doc["kind"] not in kinds:
                    keep.add(folder.name)
                    kinds.add(doc["kind"])
                if folder.name in keep:
                    total += size
            count = sum(folder.name in keep for folder, _, _ in rows)
            for folder, doc, size in rows:
                if folder.name in keep:
                    continue
                if count < (3 if full else 25) and (full or total + size <= COPY_BYTES):
                    total += size
                    count += 1
                else:
                    with suppress(*BAD_COPY):
                        _discard(folder, doc["files"])


def snapshot_before_update(directory, scope, old, write, *, kind="update"):
    """One new directory per operation. Only a verified manifest makes it selectable."""
    key = f"{time.time_ns()}-{secrets.token_hex(8)}"
    folder = recovery(directory) / key
    folder.mkdir(mode=0o700, parents=True)
    try:
        return _copy(directory, scope, old, write, kind, folder)
    except BaseException:
        with suppress(*BAD_COPY):
            _discard(folder)
        raise


def _copy(directory, scope, old, write, kind, folder):
    key, target = folder.name, folder / "state"
    target.mkdir(mode=0o700)
    complete = kind in FULL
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
