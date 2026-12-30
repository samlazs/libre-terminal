"""Coordination for the local saved work file. Callers hold this lock through readback."""
import errno
import hashlib
import json
import re
import os
import secrets
import stat
import threading
import time
from contextlib import contextmanager, suppress

WAIT = 1.5
RETRY = 0.025
REFUSED = (5, 32, 33, 1224)  # Windows: denied, shared, locked, mapped. Python drops the number when open() is refused.
LOCK_AT = 1 << 20  # Windows locks are mandatory. Lock past the identity so that it always stays readable.


def refused(exc):
    return isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in REFUSED


def in_use(path, window=False):
    """Temporary by definition: ask again. `window`: one of our own windows is saving, else some other program."""
    return TimeoutError(errno.EAGAIN if window else errno.EBUSY, "in use", str(path))


def read_only(path):
    """The one test that tells a refused file from a busy one. Shown, never guessed: the file carries a read-only mark,
    or its folder takes no new file. A program that holds the file, such as a virus scanner, causes neither."""
    if path.exists() and not os.access(path, os.W_OK):
        return True
    probe = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        os.close(os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_TEMPORARY", 0)))
    except OSError as exc:
        return exc.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
    with suppress(FileNotFoundError):  # Windows has removed it on closing
        probe.unlink()
    return False


def read(path, wait=0.0):
    """The bytes of a saved file. One that is there and cannot be opened is in use, not damaged and not gone."""
    end = time.monotonic() + wait
    while True:
        try:
            return path.read_bytes()
        except OSError as exc:
            if not refused(exc):
                raise
            if time.monotonic() >= end:
                raise in_use(path) from None
            time.sleep(RETRY)


def profile(identity):
    """Owner of the recovery copies. It follows the secret, so copies survive a move."""
    if len(identity) != 16:
        raise OSError("invalid saved work identity")
    return hashlib.sha256(identity + b"/default").hexdigest()[:24]


def identity(directory):
    """The copies' owner, read without the lock. None on a fresh or not yet identified root."""
    with suppress(FileNotFoundError):
        return profile(raw) if (raw := read(directory.parent / ".state-lock")) else None


def live(scope, path):
    """Link between an open page and its file. Also names the folder, so a copied install is another one."""
    place = os.path.normcase(os.path.realpath(path.parent.parent))
    return hashlib.sha256(f"{scope}/{place}".encode("utf-8", "surrogatepass")).hexdigest()[:24]


def _open_lock(path, end):
    checked = False
    while True:
        try:
            return path.open("a+b", buffering=0)
        except OSError as exc:
            if not refused(exc) or (not checked and read_only(path)):
                raise
            checked = True
            if time.monotonic() >= end:
                raise in_use(path) from None
            time.sleep(RETRY)


@contextmanager
def locked(directory, mutex):
    # The lock survives replacement of state.json and is shared by different UI ports.
    end = time.monotonic() + WAIT
    path = directory.parent / ".state-lock"
    if not mutex.acquire(timeout=WAIT):
        raise in_use(path, window=True)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with _open_lock(path, end) as handle:
            while True:
                try:
                    handle.seek(LOCK_AT)
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise in_use(path, window=True) from None
                    time.sleep(RETRY)
            handle.seek(0)
            if not handle.read(1):
                handle.write(secrets.token_bytes(16))
                os.fsync(handle.fileno())
            handle.seek(0)
            yield profile(handle.read(16))
    finally:
        mutex.release()


def token(scope, path):
    if not path.exists():
        return empty(scope, path)
    raw = read(path)
    return revision(scope, path, raw, json.loads(raw))


def empty(scope, path):
    return live(scope, path) + ".empty"


def revision(scope, path, raw, obj):
    scope = live(scope, path)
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
            code = ctypes.get_last_error()
            raise OSError(None, ctypes.FormatError(code).strip(), str(path), code)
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


def keep_damaged(directory, data):
    """The damaged file under a name of its own. The same damage, met again because the repair had to wait, is kept once."""
    for path in directory.glob("state.corrupt-*.json"):
        with suppress(OSError):
            if path.stat().st_size == len(data) and path.read_bytes() == data:
                return path
    path = directory / f"state.corrupt-{time.time_ns()}.json"
    preserve(path, data)
    if path.read_bytes() != data:
        raise OSError("damaged copy mismatch")
    return path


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
            files[path.name] = hashlib.sha256(read(path)).hexdigest()
    return files


def recovery(directory):
    return _direct(_direct(directory.parent / "recovery") / "saved-work")


KEY = re.compile(r"[0-9]+-[0-9a-f]{16}")
FULL = {"update", "newer"}
KINDS = FULL | {"layout", "import", "private", "delete", "undo", "restore"}
COPY_BYTES = 100 * 1024 * 1024
KEEP_FULL, KEEP_OTHER = 3, 25
BAD_COPY = (OSError, KeyError, TypeError, ValueError, RecursionError)


def _manifest(folder):
    key = folder.name
    if not KEY.fullmatch(key):
        raise ValueError("invalid snapshot")
    data = json.loads(read(_direct(_direct(folder) / "manifest.json")))
    if (data["id"] != key or data["kind"] not in KINDS or type(data["rev"]) is not int
            or not re.fullmatch("[0-9a-f]{24}", data["scope"])
            or type(data.get("seq", 0)) is not int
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


def _manifests(directory, wait=False):
    """(folder, manifest), newest first by running number. The manifest is None when it is damaged.

    A manifest is published last and removed first, so a folder without one is no copy. Folder names and
    clocks never decide the order. With `wait`, a file held by another program raises: that is no damage."""
    root, rows = recovery(directory), []
    for folder in root.iterdir() if root.exists() else ():
        if KEY.fullmatch(folder.name):
            try:
                rows.append((folder, _manifest(folder)))
            except FileNotFoundError:
                continue  # lt-allow: being written or just removed, never a finished copy
            except BAD_COPY as exc:
                if wait and isinstance(exc, TimeoutError):
                    raise
                rows.append((folder, None))
    return sorted(rows, key=lambda row: ((row[1] or {}).get("seq", 0), row[0].name), reverse=True)


def present(directory, key):
    return bool(KEY.fullmatch(key)) and (recovery(directory) / key / "manifest.json").exists()


def snapshots(directory, scope):
    for folder, data in _manifests(directory, wait=True):
        if data is None:
            yield {"id": folder.name, "damaged": True}
        elif "state.json" in data["files"]:
            yield {**data, "earlier": data["scope"] != scope}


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
    manifest.unlink(missing_ok=True)  # First, so that a reader never meets half a copy.
    for path in files:
        path.unlink()
    if state.exists():
        state.rmdir()
    folder.rmdir()


def drop(directory, keys):
    """Take back copies made for a save that did not happen. A save that is tried again makes its own."""
    for key in keys:
        with suppress(*BAD_COPY):
            _discard(recovery(directory) / key)


def prune(directory, protect):
    """Keep the newest 3 `update`, the newest 3 `newer`, and 25 others within COPY_BYTES. The newest copy of every
    kind and of every saved version always stays, and so does each copy whose place in the order is unclear. So does the
    oldest `update` copy without a version: the work as the program before 2.0 left it."""
    with suppress(*BAD_COPY):
        root = recovery(directory)
        for folder in root.iterdir():
            with suppress(*BAD_COPY):
                if (KEY.fullmatch(folder.name) and folder.name not in protect and _direct(folder).is_dir()
                        and not _direct(folder / "manifest.json").exists()
                        and abs(time.time() - folder.stat().st_mtime) > 3600):
                    _discard(folder)
        rows = [(folder, doc) for folder, doc in _manifests(directory) if doc]
        numbers = [doc.get("seq", 0) for _, doc in rows]
        groups, reserved = {}, set()
        first = next((folder for folder, doc in reversed(rows) if doc["kind"] == "update" and doc.get("seq", 0) > 0
                      and doc.get("app") is None), None)
        for folder, doc in rows:
            if doc.get("seq", 0) < 1 or numbers.count(doc["seq"]) > 1:
                continue
            group = doc["kind"] if doc["kind"] in FULL else ""
            firsts = {(doc["kind"],), (group, str(doc.get("uidrev")), str(doc.get("app")))}
            with suppress(*BAD_COPY):
                size = sum(_direct(folder / "state" / name).stat().st_size for name in doc["files"])
                groups.setdefault(group, []).append((folder, doc, size, folder == first or folder.name in protect or not firsts <= reserved))
                reserved |= firsts
        for group, found in groups.items():
            count = 0 if group else sum(keep for *_, keep in found)
            total = sum(size for *_, size, keep in found if keep)
            for folder, doc, size, keep in found:
                if group:
                    count += 1
                    keep = keep or count <= KEEP_FULL
                elif not keep and count < KEEP_OTHER and total + size <= COPY_BYTES:
                    keep, count, total = True, count + 1, total + size
                if not keep:
                    with suppress(*BAD_COPY):
                        _discard(folder, doc["files"])


def holds(doc):
    """What is inside, for the list of copies: dashboards with their tabs, and lists. Cards count by the start of their id."""
    def tabs(board):
        extra = [{"id": key, "items": tab.get("added")} for key, tab in (board.get("overrides") or {}).items()
                 if isinstance(tab, dict) and tab.get("added")]
        for tab in [*(board.get("tabs") or []), *extra]:
            yield [str(tab.get("id"))[:80], str(tab.get("name") or "")[:80],
                   " ".join(str(card.get("uid"))[:9] for card in tab.get("items") or [])]
    with suppress(*BAD_COPY, AttributeError):  # an unusual old document still gets its copy, without this summary
        private = doc.get("private") or doc
        return {"dashboards": [[key, str(board.get("name") or "")[:80], list(tabs(board))]
                               for key, board in (doc.get("dashboards") or {}).items()],
                "lists": [[str(row["id"])[:80], str(row["name"])[:80], len(row["symbols"])] for row in private.get("watchlists") or []],
                "notes": len(private.get("notes") or {})}
    return None


def snapshot_before_update(directory, scope, old, write, *, kind="update", what="", session=""):
    """One new directory per operation. Only a verified manifest makes it selectable."""
    key = f"{time.time_ns()}-{secrets.token_hex(8)}"
    folder = recovery(directory) / key
    folder.mkdir(mode=0o700, parents=True)
    try:
        return _copy(directory, scope, old, write, kind, folder, what, session)
    except BaseException:
        with suppress(*BAD_COPY):
            _discard(folder)
        raise


_numbers = {}  # folder of the copies -> the highest running number this program has seen or given there


def _next_number(directory):
    """Higher than that of every copy, also of one whose manifest another program holds just now."""
    rows, root = _manifests(directory), str(recovery(directory))
    known = max((doc.get("seq", 0) for _, doc in rows if doc), default=0)
    _numbers[root] = 1 + max(known + sum(doc is None for _, doc in rows), _numbers.get(root, 0))
    return _numbers[root]


def _copy(directory, scope, old, write, kind, folder, what, session):
    key, target = folder.name, folder / "state"
    seq = _next_number(directory)
    target.mkdir(mode=0o700)
    complete = kind in FULL
    files = _inventory(directory, complete)
    for name in files:
        preserve(target / name, read(directory / name))
    if files != _inventory(directory, complete) or files != _inventory(target, True):
        raise OSError("saved work changed during snapshot")
    data = {"id": key, "scope": scope, "kind": kind, "files": files, "rev": old.get("_rev", 0),
            "uidrev": old.get("uidrev"), "app": old.get("_app") if old.get("_savedRev") == old.get("_rev", 0) else None,
            "what": what, "session": session, "holds": holds(old),
            "seq": seq, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    write(folder / "manifest.json", json.dumps(data), durable=True)
    if verified(directory, scope, key) != data:
        raise OSError("snapshot verification failed")
    return key
