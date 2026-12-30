"""Merge keys from local/api_keys.env into ~/.openbb_platform/user_settings.json.

Only non-empty values are written. Existing keys not mentioned in the env file
are kept. To remove a key that was applied before (revoked, or no longer wanted),
set it to the word REMOVE (FMP_API_KEY=REMOVE) and run this again; settings that
only belong with that key (TRADIER_ACCOUNT_TYPE with TRADIER_API_KEY) go with it.
When a key that was there before is replaced or removed, a backup of
user_settings.json is made first, without the removed keys. Only these backups
(user_settings.json.bak-<time>-auto) are rotated, the three newest are kept: any
other backup in that folder is yours and is never deleted.
The file is written through a temporary file, and a user_settings.json that is not
valid JSON is never overwritten (fix or delete it, then run this again).
Note: ~/.openbb_platform/user_settings.json is OpenBB's global settings file, shared
with any other OpenBB installation of this user.
Both the V5 and V4 environments read this same file.
`launcher.py start` runs this by itself when api_keys.env changed since the last run.

terminal/keys_api.py (the Keys page) uses the same writer, the same lock and the same
list of changes a running data service does not use yet (local/run/keys.pending:
key names, services and times, never a value).
"""

import contextlib
import functools
import json
import os
import re
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "terminal"))
import local_paths  # noqa: E402

ENV_FILE = local_paths.KEYS_FILE
SETTINGS = Path.home() / ".openbb_platform" / "user_settings.json"
STAMP = local_paths.RUN_DIR / "keys-applied.json"      # which version of api_keys.env was applied last
PENDING = local_paths.RUN_DIR / "keys.pending"         # changes a running service does not use yet, as JSON (names only).
                                                       # Not *.json: `launcher.py stop` deletes those here, and a service
                                                       # that could not be stopped still runs with the old keys
LOCK = local_paths.RUN_DIR / "keys.lock"
# settings that only mean something next to a key: written with it, removed with it
COMPANIONS = {"tradier_api_key": ["tradier_account_type"]}
# what only the optional legacy service reads; every other key is read by the main one (and by the legacy one if it runs)
V4_ONLY = ("fmp_api_key", "polygon_api_key", "tiingo_token", "alpha_vantage_api_key", "nasdaq_api_key", "tradier_api_key",
           "tradier_account_type", "biztoc_api_key", "econdb_api_key", "intrinio_api_key", "benzinga_api_key",
           "tradingeconomics_api_key")
AUTO = "-auto"                                         # ends the names of the backups made (and rotated) here
STALE_TEMP_S = 60.0


class KeysBusy(RuntimeError):
    """Another process is saving keys right now."""


def read_env(path: Path) -> dict:
    out = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():      # -sig: tolerate a BOM added by some editors
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        if v:
            out[k.strip().lower()] = None if v.upper() == "REMOVE" else v
    return out


# ---------------------------------------------------------------------------------------------------------------
# one writer at a time, whole files only
# ---------------------------------------------------------------------------------------------------------------
_held = threading.RLock()
_depth, _lock_fh = [0], [None]


def _os_lock(fh, on: bool) -> None:
    if os.name == "nt":
        import msvcrt
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK if on else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(fh, (fcntl.LOCK_EX | fcntl.LOCK_NB) if on else fcntl.LOCK_UN)


@contextlib.contextmanager
def exclusive(timeout: float = 10.0):
    """One save at a time, across threads and processes (the system drops the lock of a process that died). KeysBusy
    after `timeout` seconds."""
    with _held:
        if _depth[0] == 0:
            LOCK.parent.mkdir(parents=True, exist_ok=True)
            fh = open(LOCK, "a+b")  # noqa: SIM115  (held for the whole save)
            deadline = time.monotonic() + timeout
            while True:
                try:
                    _os_lock(fh, True)
                    break
                except OSError:
                    if time.monotonic() >= deadline:
                        fh.close()
                        raise KeysBusy("another window or program is saving keys right now; try again in a moment") from None
                    time.sleep(0.05)
            _lock_fh[0] = fh
        _depth[0] += 1
        try:
            yield
        finally:
            _depth[0] -= 1
            if _depth[0] == 0:
                fh, _lock_fh[0] = _lock_fh[0], None
                with contextlib.suppress(OSError):
                    _os_lock(fh, False)
                fh.close()


def write_atomic(path: Path, text: str, private: bool = True, tries: int = 10) -> None:
    """The whole new file or the whole old one, whenever the process ends. A private file is only readable by its owner
    from its first byte (on Windows it takes the rights of its folder), and a failed write leaves no temporary file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600 if private else 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        local_paths.replace_file(tmp, path, tries)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def temp_files(path: Path) -> list:
    """Temporary files of write_atomic (and of its older form) next to `path`."""
    name = re.escape(path.name)
    rx = re.compile(rf"(?:\.{name}\.\d+\.[0-9a-f]{{8}}|{name}\.\d+)\.tmp")
    try:
        return sorted(p for p in path.parent.iterdir() if rx.fullmatch(p.name))
    except OSError:
        return []


def sweep_temp(path: Path) -> None:
    """Delete what a save that was killed halfway left behind (it can hold every key). Call it inside exclusive()."""
    for p in temp_files(path):
        with contextlib.suppress(OSError):
            if time.time() - p.stat().st_mtime > STALE_TEMP_S:
                p.unlink()


def prune_backups(settings: Path, keep: int = 3) -> None:
    """Keep the newest few of the backups made here. Every other backup belongs to the person and stays."""
    for old in sorted(settings.parent.glob(settings.name + ".bak-*" + AUTO))[:-keep]:
        with contextlib.suppress(OSError):
            old.unlink()


def _backup(settings_path: Path, before: dict, removed: list) -> None:
    """The settings as they were, without the keys being removed: a removed key gets no new copy."""
    creds = {k: v for k, v in before["credentials"].items() if k not in removed}
    now = time.time_ns()                               # to the microsecond, so names sort by age within a second too
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime(now // 10**9)) + f"-{now // 1000 % 10**6:06d}"
    write_atomic(settings_path.with_name(f"{settings_path.name}.bak-{stamp}{AUTO}"), json.dumps({**before, "credentials": creds}, indent=4))
    prune_backups(settings_path)


def merge(settings: dict, keys: dict) -> tuple:
    """(settings, written names, removed names): REMOVE drops a key and its companions; a companion is only written
    together with its key."""
    if settings.get("credentials") is None:
        settings["credentials"] = {}
    creds = settings["credentials"]
    if not isinstance(creds, dict):
        raise ValueError("'credentials' in user_settings.json is not an object")
    for key, deps in COMPANIONS.items():
        if keys.get(key, "") is None:                      # the key is being removed
            for d in deps:
                keys[d] = None
        elif key not in keys and not creds.get(key):        # no key at all: its companions are not written either
            for d in deps:
                keys.pop(d, None)
    removed = sorted(k for k, v in keys.items() if v is None and k in creds)
    for k in [k for k, v in keys.items() if v is None]:
        creds.pop(k, None)
    written = {k: v for k, v in keys.items() if v is not None}
    creds.update(written)
    return settings, sorted(written), removed


# ---------------------------------------------------------------------------------------------------------------
# which running service does not use a change yet
# ---------------------------------------------------------------------------------------------------------------
_pending_mem: list = [None]            # only used while the file cannot be written


def v4_active() -> bool:
    """The optional legacy service was asked for, or has run here (terminal/server.py decides it the same way)."""
    env = os.environ.get("TERMINAL_WITH_V4", "").strip().lower()
    if env in ("1", "true", "yes", "0", "false", "no"):
        return env in ("1", "true", "yes")
    return (local_paths.RUN_DIR / "v4.json").exists() or (local_paths.RUN_DIR / "v4.stopped.json").exists()


def services_for(key_id: str) -> list:
    """The data services in use here that read this key when they start."""
    return ([] if key_id in V4_ONLY else ["v5"]) + (["v4"] if v4_active() else [])


def _started(service: str) -> tuple:
    """(when its process was last started, in ns; its port) from the pid file the supervisor writes at every start, right
    after it created the process; (0, None) when it does not run."""
    path = local_paths.RUN_DIR / f"{service}.json"
    try:
        port = json.loads(path.read_text(encoding="utf-8")).get("port")
        return path.stat().st_mtime_ns, port if isinstance(port, int) and not isinstance(port, bool) else None
    except (OSError, ValueError, AttributeError):
        return 0, None


def _answers(port) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except (OSError, OverflowError, TypeError):
        return False


def _uses_change(entry: dict, started: int, answers) -> bool:
    """True once the service runs in a process created after the change was on disk (it reads the keys when it starts, so
    it has the new value) and answers. A request to restart, or a restart that failed, proves nothing."""
    return bool(started and started != entry.get("was") and started > float(entry.get("at") or 0) * 1e9 and answers())


def read_pending() -> dict:
    """{key id: {service: {at, was, what}}} as saved."""
    if _pending_mem[0] is not None:
        return json.loads(json.dumps(_pending_mem[0]))
    try:
        keys = json.loads(PENDING.read_text(encoding="utf-8")).get("keys")
        return {k: {s: dict(e) for s, e in v.items() if s in ("v5", "v4") and isinstance(e, dict)}
                for k, v in keys.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def write_pending(keys: dict) -> None:
    try:
        write_atomic(PENDING, json.dumps({"v": 1, "keys": keys}), private=False)
        _pending_mem[0] = None
    except OSError:
        _pending_mem[0] = keys


def pending() -> dict:
    """{key id: {service: 'saved' or 'cleared'}} for every change a service does not use yet. A change a service was seen
    to use is forgotten for good."""
    saved = read_pending()
    left = {}
    now = {s: _started(s) for s in ("v5", "v4")} if saved else {}
    up = functools.cache(lambda s: _answers(now[s][1]))    # each service is asked at most once
    for key, services in saved.items():
        rest = {s: e for s, e in services.items()
                if not (s == "v4" and not v4_active()) and not _uses_change(e, now[s][0], functools.partial(up, s))}
        if rest:
            left[key] = rest
    if left != saved:
        with contextlib.suppress(KeysBusy, OSError), exclusive(timeout=0.2):
            if read_pending() == saved:                    # nobody saved a key meanwhile
                write_pending(left)
    return {k: {s: str(e.get("what") or "saved") for s, e in v.items()} for k, v in left.items()}


def mark_pending(changes: dict) -> None:
    """changes: {key id: 'saved' or 'cleared'}. Called inside exclusive(), before the write (a kill cannot lose it) and
    again after it (only a service started after that has read the new file)."""
    keys = read_pending()
    now = time.time()
    for key, what in changes.items():
        services = {s: {"at": now, "was": _started(s)[0], "what": what} for s in services_for(key)}
        if services:
            keys[key] = services
    write_pending(keys)


def changes_between(before: dict, after: dict) -> dict:
    """{key id: 'saved' or 'cleared'} between two credentials objects."""
    return {k: "saved" if after.get(k) else "cleared" for k in sorted(set(before) | set(after))
            if (before.get(k) or None) != (after.get(k) or None)}


# ---------------------------------------------------------------------------------------------------------------
def _apply(env_file: Path, settings_path: Path, quiet: bool) -> int:
    try:
        env_mtime = env_file.stat().st_mtime if env_file.exists() else 0
        keys = read_env(env_file)
    except (OSError, UnicodeDecodeError) as e:
        print(f"Keys NOT applied: {env_file.name} cannot be read as text ({type(e).__name__}).")
        return 2
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    sweep_temp(settings_path)
    settings = {"credentials": {}, "preferences": {}, "defaults": {"commands": {}}}
    snapshot = None
    if settings_path.exists():
        try:
            loaded = json.loads(settings_path.read_text(encoding="utf-8-sig") or "{}")
            if not isinstance(loaded, dict):
                raise ValueError("not a JSON object")
        except (OSError, ValueError) as e:
            print(f"Keys NOT applied: {settings_path} cannot be read ({type(e).__name__}: {str(e)[:120]}).")
            print("  It is OpenBB's own settings file and is left as it is. Fix it or move it away, then run this again.")
            return 2
        snapshot = json.dumps(loaded, sort_keys=True)
        settings = loaded
    try:
        settings, names, removed = merge(settings, keys)
    except ValueError as e:
        print(f"Keys NOT applied: {e}.")
        return 2
    if snapshot is None or json.dumps(settings, sort_keys=True) != snapshot:
        before = json.loads(snapshot) if snapshot else {}
        before["credentials"] = before.get("credentials") or {}
        changes = changes_between(before["credentials"], settings["credentials"])
        earlier = read_pending()
        mark_pending(changes)
        try:
            if any(before["credentials"].get(k) for k in changes):       # adding a key loses nothing: no backup
                _backup(settings_path, before, removed)
            write_atomic(settings_path, json.dumps(settings, indent=4))
        except OSError as e:
            write_pending(earlier)
            print(f"Keys NOT applied: {settings_path.name} cannot be written ({type(e).__name__}). It is left as it was.")
            return 2
        mark_pending(changes)
    try:                                                    # remember which version of the env file this was
        write_atomic(STAMP, json.dumps({"env_mtime": env_mtime, "time": time.time()}), private=False)
    except OSError:
        pass
    for n in removed:
        print(f"  removed {n}")
    if quiet:
        print(f"API keys applied from {env_file.name}: {len(names)} set" + (f", {len(removed)} removed" if removed else ""))
        return 0
    print(f"Wrote {len(names)} credential(s) to {settings_path}")
    for n in names:
        print(f"  - {n}")          # names only, never the values
    if not names:
        print(f"  (none filled in yet - edit {env_file} first; the terminal works without keys)")
    return 0


def apply(env_file: Path = None, settings_path: Path = None, quiet: bool = False) -> int:
    try:
        with exclusive():
            return _apply(env_file or ENV_FILE, settings_path or SETTINGS, quiet)
    except KeysBusy as e:
        print(f"Keys NOT applied: {e}.")
        return 2


def main() -> int:
    local_paths.ensure()
    return apply(quiet="--quiet" in sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())
