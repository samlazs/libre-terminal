"""On-disk state of the opt-in Libre Chat (Nostr), in local/chat/ (created on first write):

  identity.dpapi      secret key sealed with Windows DPAPI (current user), Windows only
  identity.ncryptsec  secret key encrypted with a passphrase (NIP-49), elsewhere or on request; mode 0600 on POSIX
  settings.json       relays, DM relays, proof-of-work minimum, the chat list (rooms with their open / closed state)
                      and whether direct messages are open; never whether the chat is on (it starts off every launch)
  rooms.dpapi         private room secrets sealed with Windows DPAPI (current user), Windows only
  rooms.sealed        the same, NIP-44 encrypted with a key derived from the identity secret, elsewhere (opens only
                      while the identity is unlocked)
  rooms.sealed.<tag>.next
                      only while the identity changes: the same secrets sealed under the new identity. The tag is
                      derived from that identity's secret, so the file says whose it is to its owner alone. rooms.sealed
                      is replaced only once the new identity is saved; until then each identity has its own file
                      (rooms.sealed.next, without a tag, is read as well)
  *.kept              an identity file of the other system (Windows, or Mac and Linux), set aside when the owner replaced
                      the identity here; never deleted. Rename it back to use it again
  .lock               empty; held while the identity or the room secrets change (folder_lock.py)
  chat.db             SQLite (WAL): received events, profiles, mutes, relay cursors, publish acknowledgements, what
                      became of each sent message (outbox.py) and local contacts (nicknames and notes, never published)

Neither the secret key nor a room secret is ever written in plain text. Every file is written atomically (temp file +
replace); identity and room files are also read back and opened before they take the place of an older one. Settings written by earlier versions (enabled, use_moderator, moderator_pubkey, channel_id) migrate on load:
the chat list starts with the global room open and direct messages open.
"""

import hashlib
import json
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import local_paths

from . import constants, crypto, outbox, room
from .events import is_hex64, validate_relay_url
from .folder_lock import WAIT_SEC, FolderLock

IDENTITY_DPAPI = "identity.dpapi"
IDENTITY_NIP49 = "identity.ncryptsec"
SETTINGS_FILE = "settings.json"
DB_FILE = "chat.db"
ROOMS_DPAPI = "rooms.dpapi"
ROOMS_SEALED = "rooms.sealed"
ROOMS_NEXT = "rooms.sealed.next"
ROOMS_STAGED = "rooms.sealed*.next"
NOT_HIDDEN = "id NOT IN (SELECT target FROM mutes WHERE source='self' AND target_type='event')"
STALE_TMP_SEC = 3600                  # a temporary file a stopped program left behind is removed after this long
PRIVATE_ROOM_DEFAULT_NAME = "Private room"
JOINED_BY = ("moved", "synced")         # why a room is in the list without a click of the user
CONTACT_ORIGINS = ("", "card", "hello", "accepted")
NOTIFY_CLOSED = ("none", "mentions", "all")   # what a closed chat still receives: nothing, or kept subscribed


def _notify_value(value) -> str:
    return value if value in NOTIFY_CLOSED else "none"


def global_room_entry(is_open: bool = True, notify_closed: str = "none") -> dict:
    return {"id": constants.GLOBAL_CHANNEL_ID, "kind": "global", "name": constants.GLOBAL_ROOM_NAME,
            "open": bool(is_open), "notify_closed": _notify_value(notify_closed)}


DEFAULT_SETTINGS = {
    "relays": list(constants.DEFAULT_RELAYS),
    "dm_relays": [],
    "pow_min": 0,
    "rooms": [global_room_entry()],
    "dms_open": True,
    "dms_notify_closed": "none",
    "dm_strangers": "requests",
    "card_epoch": 0,
    "sync_devices": True,
}
MAX_POW = 32
MAX_NICKNAME = 64
MAX_NOTE = 256
CLOSED_FILE = "file:"                  # closed_file_name()
_GAP = "history_gap:"                   # meta: history_gap:<subscription>:<relay> (add_gap)
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")

_DPAPI_ENTROPY = b"libre-terminal/chat-identity/v1"
_DPAPI_ROOMS_ENTROPY = b"libre-terminal/chat-rooms/v1"
_ROOMS_SEAL_SALT = b"libre-terminal/room-secrets/v1"
CRYPTPROTECT_UI_FORBIDDEN = 0x01

_SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    kind INTEGER NOT NULL,
    pubkey TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    received_at INTEGER NOT NULL,
    scope TEXT NOT NULL,
    peer TEXT NOT NULL DEFAULT '',
    reply_to TEXT,
    content TEXT NOT NULL,
    tags_json TEXT NOT NULL,
    raw_json TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0,
    outer_id TEXT NOT NULL DEFAULT '',
    outer_pubkey TEXT NOT NULL DEFAULT '',
    edited_at INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS events_scope_seq ON events (scope, seq);
CREATE INDEX IF NOT EXISTS events_scope_peer_created ON events (scope, peer, created_at);
CREATE INDEX IF NOT EXISTS events_pubkey_created ON events (pubkey, created_at);
CREATE TABLE IF NOT EXISTS profiles (
    pubkey TEXT PRIMARY KEY,
    name TEXT NOT NULL DEFAULT '',
    about TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS mutes (
    source TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (source, target_type, target)
);
CREATE TABLE IF NOT EXISTS relay_cursors (
    relay_url TEXT NOT NULL,
    sub_name TEXT NOT NULL,
    last_ts INTEGER NOT NULL,
    PRIMARY KEY (relay_url, sub_name)
);
CREATE TABLE IF NOT EXISTS relay_acks (
    event_id TEXT NOT NULL,
    relay_url TEXT NOT NULL,
    ok INTEGER,
    message TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    PRIMARY KEY (event_id, relay_url)
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS contacts (
    pubkey TEXT PRIMARY KEY,
    nickname TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    updated_at INTEGER NOT NULL,
    origin TEXT NOT NULL DEFAULT ''
);
""" + outbox.SCHEMA


# ---------------------------------------------------------------------------------------------------------------
# Windows DPAPI
# ---------------------------------------------------------------------------------------------------------------
def _dpapi(data: bytes, protect: bool, entropy: bytes = _DPAPI_ENTROPY) -> bytes:
    if sys.platform != "win32":
        raise OSError("DPAPI is only available on Windows")
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    fn.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p if not protect else wintypes.LPCWSTR,
                   ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
    fn.restype = wintypes.BOOL

    in_buf = ctypes.create_string_buffer(data, len(data))
    ent_buf = ctypes.create_string_buffer(entropy, len(entropy))
    blob_in = _Blob(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    blob_ent = _Blob(len(entropy), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    try:
        ok = fn(ctypes.byref(blob_in), "chat identity" if protect else None, ctypes.byref(blob_ent), None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        if not ok:
            raise ValueError("DPAPI could not " + ("seal" if protect else "open") + " the data")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            ctypes.memset(blob_out.pbData, 0, blob_out.cbData)
            kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))
    finally:
        ctypes.memset(in_buf, 0, len(data))


# ---------------------------------------------------------------------------------------------------------------
# settings sanitizing
# ---------------------------------------------------------------------------------------------------------------
class IdentityDamaged(ValueError):
    """The saved identity cannot be opened, whatever the passphrase; the file is kept as it is."""

    code = "identity_damaged"

    def __init__(self):
        super().__init__("The saved chat identity does not open: its file is damaged, or it was made under another Windows "
                         "account or on another computer. The file is kept unchanged. Restore the identity from its backup.")


def key_text_state(text) -> str:
    """Of an ncryptsec text, without its password: "ok", "damaged" (the checksum or a field is wrong) or "not_a_key"."""
    if not isinstance(text, str) or not text.lower().startswith("ncryptsec1"):
        return "not_a_key"
    try:
        hrp, data = crypto._bech32_decode_bytes(text)
    except ValueError:
        return "damaged"
    fields = hrp == "ncryptsec" and len(data) == 91 and data[0] == 2 and 1 <= data[1] <= 20 and data[42] <= 2
    return "ok" if fields else "damaged"


def _clean_relays(value, cap: int) -> list[str]:
    out: list[str] = []
    for r in value if isinstance(value, list) else []:
        try:
            u = validate_relay_url(r)
        except ValueError:
            continue
        if u not in out:
            out.append(u)
    return out[:cap]


def _clean_rooms(value) -> list[dict]:
    """The chat list: the global room first (always there, open or closed), then named and private rooms (at most
    MAX_ROOMS in all), each {id, kind, name, open, notify_closed}; a private room may also carry its owner's key
    (`owner`; `owner_at` 0 when it came from the creator or an invite code, else the created_at of the signed
    lt-room-meta it was learned from) and `moved_to` (the owner moved its members to that room: read-only). `joined_by`:
    see JOINED_BY. A named room's id is recomputed from its slug; a private room keeps its id (its secret is sealed apart, in rooms.dpapi /
    rooms.sealed)."""
    glob, out, seen = None, [], {constants.GLOBAL_CHANNEL_ID}
    for r in value if isinstance(value, list) else []:
        if not isinstance(r, dict):
            continue
        is_open = r["open"] if isinstance(r.get("open"), bool) else True
        notify = _notify_value(r.get("notify_closed"))
        kind = r.get("kind")
        if kind == "global":
            if glob is None:
                glob = global_room_entry(is_open, notify)
            continue
        if kind == "named":
            try:
                rk = room.derive_room(constants.ROOM_SEED, room.normalize_slug(r.get("name")))
            except ValueError:
                continue
            if rk.kind != "named":                    # the name "global" is the global room
                continue
            entry = {"id": rk.room_id, "kind": "named", "name": rk.slug, "open": is_open, "notify_closed": notify}
        elif kind == "private" and is_hex64(r.get("id")):
            try:
                name = room.clean_room_name(r.get("name"))
            except ValueError:
                name = ""
            entry = {"id": r["id"], "kind": "private", "name": name or PRIVATE_ROOM_DEFAULT_NAME, "open": is_open,
                     "notify_closed": notify}
            owner_at = r.get("owner_at")
            if is_hex64(r.get("owner")):
                entry["owner"] = r["owner"]
                ok_at = isinstance(owner_at, int) and not isinstance(owner_at, bool) and owner_at >= 0
                entry["owner_at"] = owner_at if ok_at else 1      # unreadable: an unverified claim, never trusted
            if is_hex64(r.get("moved_to")) and r["moved_to"] != r["id"]:
                entry["moved_to"] = r["moved_to"]
        else:
            continue
        if entry["id"] in seen:
            continue
        if r.get("joined_by") in JOINED_BY:
            entry["joined_by"] = r["joined_by"]
        seen.add(entry["id"])
        out.append(entry)
    return [glob or global_room_entry()] + out[:constants.MAX_ROOMS - 1]


_LEGACY_SETTING_KEYS = frozenset({"enabled", "use_moderator", "moderator_pubkey", "channel_id"})


def sanitize_settings(raw) -> dict:
    """Known keys only; anything else (enabled, use_moderator, moderator_pubkey, channel_id of earlier versions) is
    dropped, so the chat is never on at launch."""
    s = dict(DEFAULT_SETTINGS)
    s["relays"] = list(DEFAULT_SETTINGS["relays"])
    s["rooms"] = [global_room_entry()]
    if not isinstance(raw, dict):
        return s
    if "rooms" in raw:
        s["rooms"] = _clean_rooms(raw.get("rooms"))
    if isinstance(raw.get("dms_open"), bool):
        s["dms_open"] = raw["dms_open"]
    s["dms_notify_closed"] = _notify_value(raw.get("dms_notify_closed"))
    if "relays" in raw:
        s["relays"] = _clean_relays(raw.get("relays"), constants.MAX_RELAYS)
        if tuple(s["relays"]) == constants.LEGACY_DEFAULT_RELAYS:
            s["relays"] = list(constants.DEFAULT_RELAYS)
    if "dm_relays" in raw:
        s["dm_relays"] = _clean_relays(raw.get("dm_relays"), constants.MAX_DM_RELAYS)
    if raw.get("dm_strangers") in constants.DM_STRANGERS:
        s["dm_strangers"] = raw["dm_strangers"]
    epoch = raw.get("card_epoch")
    if isinstance(epoch, int) and not isinstance(epoch, bool) and 0 <= epoch < 2 ** 32:
        s["card_epoch"] = epoch
    if isinstance(raw.get("sync_devices"), bool):
        s["sync_devices"] = raw["sync_devices"]
    pow_min = raw.get("pow_min")
    if isinstance(pow_min, int) and not isinstance(pow_min, bool) and 0 <= pow_min <= MAX_POW:
        s["pow_min"] = pow_min
    return s


class ChatStore:
    """Thread-safe store. Nothing is created on disk until the first write."""

    def __init__(self, chat_dir: Path | None = None, *, retention: dict | None = None):
        self.dir = Path(chat_dir) if chat_dir is not None else local_paths.CHAT_DIR
        self.retention = dict(constants.RETENTION_DEFAULTS)
        if retention:
            unknown = set(retention) - set(self.retention)
            if unknown:
                raise ValueError(f"unknown retention keys: {sorted(unknown)}")
            self.retention.update(retention)
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._closed = False
        self._inserts = 0
        self._folder = FolderLock(self.dir)
        self._identity_mark: str | None = None            # the identity file this program last opened or saved
        self.seal_with_dpapi = sys.platform == "win32"    # private room secrets: DPAPI, else NIP-44 under the identity

    # ------------------------------------------------------------------ files
    def _ensure_dir(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)

    def lock(self, wait: float = WAIT_SEC):
        """Hold the folder against every other program (FolderBusy when one holds it)."""
        return self._folder.held(wait)

    def _drop(self, *names: str) -> None:
        for name in names:
            try:
                (self.dir / name).unlink()
            except FileNotFoundError:
                pass  # lt-allow: already gone is what was asked

    def _drop_leftover(self, *names: str) -> None:
        """Remove files whose content is saved elsewhere; one that is in use now goes another time."""
        for name in names:
            try:
                self._drop(name)
            except OSError:
                pass  # lt-allow: a leftover in use goes at the next start

    def _read(self, name: str) -> bytes:
        """The file, asked again for a moment while another program (a virus scanner) keeps it closed to readers."""
        for wait in (0.05, 0.1, 0.2, 0.4, None):
            try:
                return (self.dir / name).read_bytes()
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)

    def _sync_dir(self) -> None:
        if os.name == "nt":
            return
        try:
            fd = os.open(self.dir, os.O_RDONLY)
        except OSError:
            return  # lt-allow: a folder that cannot be synced is as safe as before
        try:
            os.fsync(fd)
        except OSError:
            pass  # lt-allow: a folder that cannot be synced is as safe as before
        finally:
            os.close(fd)

    def _sweep_tmp(self, name: str, age: float = STALE_TMP_SEC) -> None:
        """Remove what a program stopped in the middle of writing this file left behind."""
        for old in self.dir.glob(f".{name}.*.tmp"):
            try:
                if time.time() - old.stat().st_mtime >= age:
                    old.unlink()
            except OSError:
                pass  # lt-allow: a leftover in use goes at the next start

    @staticmethod
    def _create_only(tmp: Path, path: Path) -> None:
        """tmp becomes path unless path exists (FileExistsError), in one step."""
        if os.name == "nt":
            os.rename(tmp, path)            # refuses an existing file on Windows
            return
        try:
            os.link(tmp, path)
        except FileExistsError:
            raise
        except OSError:                     # a disk without hard links
            if path.exists():
                raise FileExistsError(path.name) from None
            os.replace(tmp, path)
            return
        os.unlink(tmp)

    def _free_kept(self, name: str, take) -> str:
        """take(path) for the first free <name>.kept, .kept-2, ... that it can make (FileExistsError: the next one). -> its name"""
        for n in range(1, 100):
            kept = f"{name}.kept" + (f"-{n}" if n > 1 else "")
            try:
                take(self.dir / kept)
                return kept
            except FileExistsError:
                continue  # lt-allow: the name is taken: the next one is tried
        raise OSError(f"{name}: there are too many kept files")

    def _keep(self, name: str) -> str:
        """A second name for the file as it is now, so that it stays when another one takes its place."""
        path = self.dir / name

        def take(kept: Path) -> None:
            try:
                os.link(path, kept)             # needs no room on the disk, and keeps the rights of the file
            except FileExistsError:
                raise
            except OSError:                     # a disk without hard links
                with open(os.open(kept, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), "wb") as f:
                    f.write(self._read(name))
                    f.flush()
                    os.fsync(f.fileno())
        return self._free_kept(name, take)

    def _atomic_write(self, name: str, data: bytes, private: bool = False, *, create_only: bool = False,
                      proof=None, keep: bool = False) -> None:
        """proof(bytes read back from disk) must be true before the new file takes the old one's place; OSError
        otherwise. Nothing fails once it has. keep: the old one stays as *.kept."""
        self._ensure_dir()
        self._sweep_tmp(name)
        path = self.dir / name
        tmp = self.dir / f".{name}.{os.getpid()}.{threading.get_ident()}.tmp"
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
        fd = os.open(tmp, flags, 0o600 if private else 0o644)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if proof is not None:
                back = tmp.read_bytes()
                try:
                    ok = back == data and proof(back)
                except ValueError:
                    ok = False
                if not ok:
                    raise OSError(f"{name} did not read back as written")
            if private and os.name != "nt":
                os.chmod(tmp, 0o600)
            if create_only:
                self._create_only(tmp, path)
            else:
                kept = self._keep(name) if keep and path.exists() else ""
                try:
                    local_paths.replace_file(tmp, path)
                except OSError:
                    if kept:
                        self._drop_leftover(kept)       # the old file is still in its place
                    raise
            if private:
                self._sync_dir()
        except BaseException:
            try:
                tmp.unlink()
            except OSError:
                pass
            raise

    # ------------------------------------------------------------------ identity
    def identity_format(self) -> str | None:
        if sys.platform == "win32" and (self.dir / IDENTITY_DPAPI).exists():
            return "dpapi"
        if (self.dir / IDENTITY_NIP49).exists():
            return "ncryptsec"
        return None

    def foreign_identity(self) -> str:
        """The other system whose identity this folder holds: "windows" (only that account opens it), "mac_linux" (opens
        here with its passphrase), or ""."""
        fmt = self.identity_format()
        if sys.platform == "win32":
            return "mac_linux" if fmt == "ncryptsec" else ""
        return "windows" if fmt is None and (self.dir / IDENTITY_DPAPI).exists() else ""

    @staticmethod
    def _mark(fmt: str, data: bytes) -> str:
        return fmt + ":" + hashlib.sha256(data).hexdigest()

    def identity_mark(self) -> str | None:
        """What identifies the identity file on disk now, also one that only a Windows account opens; None without one."""
        fmt = self.identity_format()
        if fmt is None and not self.foreign_identity():
            return None
        try:
            return self._mark(fmt or "foreign", self._read(IDENTITY_NIP49 if fmt == "ncryptsec" else IDENTITY_DPAPI))
        except FileNotFoundError:
            return None  # lt-allow: no file means no identity, a documented answer

    def closed_file_name(self) -> str:
        """How a request names an identity file that does not open here: a fingerprint of its content ("" without a file)."""
        mark = self.identity_mark()
        return CLOSED_FILE + mark.rpartition(":")[2] if mark else ""

    def peek_identity(self) -> bytes | None:
        """The key of an identity that opens without a passphrase, just to look at: nothing is unlocked or written."""
        return self._dpapi_key(self._read(IDENTITY_DPAPI)) if self.identity_format() == "dpapi" else None

    def identity_state(self) -> str:
        """Read only: "none" | "ready" (opens without a passphrase) | "passphrase" | "damaged" | "foreign" (only a
        Windows account opens it) | "busy" (in use now)."""
        try:
            fmt = self.identity_format()
            if fmt == "dpapi":
                self._dpapi_key(self._read(IDENTITY_DPAPI))
                return "ready"
            if fmt == "ncryptsec":
                text = self._read(IDENTITY_NIP49).decode("ascii", "replace").strip()
                return "passphrase" if key_text_state(text) == "ok" else "damaged"
        except FileNotFoundError:
            return "none"  # lt-allow: removed this moment: no file means no identity
        except IdentityDamaged:
            return "damaged"  # lt-allow: a documented answer
        except OSError:
            return "busy"  # lt-allow: a documented answer
        return "foreign" if self.foreign_identity() else "none"

    @staticmethod
    def needs_passphrase() -> bool:
        """A new identity is saved under a passphrase (everywhere but on Windows)."""
        return sys.platform != "win32"

    @staticmethod
    def _dpapi_key(data: bytes) -> bytes:
        try:
            sk = _dpapi(data, False)
            crypto.get_public_key(sk)
        except ValueError:
            raise IdentityDamaged() from None
        return sk

    def set_rooms_aside(self) -> None:
        """The private room file (with every copy waiting beside it) becomes *.kept; OSError when in use."""
        with self.lock():
            dpapi = (self.dir / ROOMS_DPAPI).exists()
            for name in [ROOMS_DPAPI] if dpapi else [ROOMS_SEALED, *self._staged()]:
                self._set_aside(name)
                if (self.dir / name).exists():
                    raise OSError(f"{name} is in use")

    def identity_changed(self) -> bool:
        """True when another program saved an identity here since this one last opened or saved it."""
        now = self.identity_mark()
        return self._identity_mark is not None and now is not None and now != self._identity_mark

    def save_identity_dpapi(self, sk: bytes, *, create_only: bool = False, keep: bool = False) -> None:
        crypto.get_public_key(sk)  # validates the key
        self._save_identity_file("dpapi", IDENTITY_DPAPI, _dpapi(bytes(sk), True), create_only,
                                 lambda back: _dpapi(back, False) == bytes(sk), keep)

    def _save_identity_file(self, fmt: str, name: str, data: bytes, create_only: bool, proof, keep: bool = False) -> None:
        try:
            self._atomic_write(name, data, private=True, create_only=create_only, proof=proof, keep=keep)
        except Exception:
            if self.identity_mark() == self._mark(fmt, data):      # in place before the error
                self._identity_mark = self._mark(fmt, data)
            raise
        self._identity_mark = self._mark(fmt, data)

    def load_identity_dpapi(self) -> bytes | None:
        if not (self.dir / IDENTITY_DPAPI).exists():
            return None
        data = self._read(IDENTITY_DPAPI)
        sk = self._dpapi_key(data)
        self._identity_mark = self._mark("dpapi", data)
        return sk

    def save_identity_nip49(self, sk: bytes, passphrase: str, *, log_n: int = 16,
                            create_only: bool = False, keep: bool = False) -> None:
        self.check_passphrase(passphrase, always=True)
        data = crypto.nip49_encrypt(bytes(sk), passphrase, log_n=log_n).encode("ascii")
        self._save_identity_file("ncryptsec", IDENTITY_NIP49, data, create_only,
                                 lambda back: crypto.nip49_decrypt(back.decode("ascii"), passphrase)[0] == bytes(sk), keep)

    @staticmethod
    def check_passphrase(passphrase, *, always: bool = False) -> None:
        """ValueError when save_identity could not work for want of a passphrase."""
        if (always or sys.platform != "win32") and (not isinstance(passphrase, str) or not passphrase):
            raise ValueError("a passphrase is required")

    def load_identity_nip49(self, passphrase: str) -> bytes | None:
        if not (self.dir / IDENTITY_NIP49).exists():
            return None
        self.check_passphrase(passphrase, always=True)
        data = self._read(IDENTITY_NIP49)
        text = data.decode("ascii", "replace").strip()
        if key_text_state(text) != "ok":
            raise IdentityDamaged()
        try:
            sk, _ = crypto.nip49_decrypt(text, passphrase, much_memory=True)    # the user's own file, not one handed to them
        except ValueError:
            raise ValueError("wrong passphrase") from None
        self._identity_mark = self._mark("ncryptsec", data)
        return sk

    def save_identity(self, sk: bytes, passphrase: str | None = None, *, create_only: bool = False) -> str:
        """DPAPI on Windows, NIP-49 (passphrase required) elsewhere. create_only: FileExistsError when an identity of
        either format is saved here. A damaged file and one of the other format are set aside, never deleted. -> format."""
        with self.lock():
            if create_only and any((self.dir / n).exists() for n in (IDENTITY_DPAPI, IDENTITY_NIP49)):
                raise FileExistsError("an identity is saved here")
            keep = self.identity_state() == "damaged"
            if sys.platform == "win32":
                self.save_identity_dpapi(sk, create_only=create_only, keep=keep)
                fmt, other = "dpapi", IDENTITY_NIP49
            else:
                self.save_identity_nip49(sk, passphrase or "", create_only=create_only, keep=keep)
                fmt, other = "ncryptsec", IDENTITY_DPAPI
            self._set_aside(other)
        return fmt

    def _set_aside(self, name: str) -> None:
        """Rename a file to the first free <name>.kept, .kept-2, ... One that is in use now stays where it is."""
        if not (self.dir / name).exists():
            return
        try:
            self._free_kept(name, lambda kept: self._create_only(self.dir / name, kept))
        except OSError:
            pass  # lt-allow: in use: the file stays where it is, never lost

    def load_identity(self, passphrase: str | None = None) -> bytes | None:
        """The stored secret key, None when there is none; ValueError when locked or the passphrase is wrong."""
        fmt = self.identity_format()
        if fmt == "dpapi":
            return self.load_identity_dpapi()
        if fmt == "ncryptsec":
            if not passphrase:
                raise ValueError("the identity is locked: a passphrase is required")
            return self.load_identity_nip49(passphrase)
        return None

    def delete_identity(self) -> None:
        self._drop(IDENTITY_DPAPI, IDENTITY_NIP49)

    # ------------------------------------------------------------------ private room secrets
    @staticmethod
    def _rooms_prk(sk: bytes) -> bytes:
        crypto.get_public_key(sk)                     # validates the key (ValueError without key material)
        return crypto.hkdf_extract(_ROOMS_SEAL_SALT, bytes(sk))

    def _rooms_seal_key(self, sk: bytes) -> bytes:
        return crypto.hkdf_expand(self._rooms_prk(sk), b"seal", 32)

    def _staged_name(self, sk: bytes) -> str:
        """The file that waits for the identity sk; the name tells nobody else which identity that is."""
        return f"{ROOMS_SEALED}.{crypto.hkdf_expand(self._rooms_prk(sk), b'staged file name', 8).hex()}.next"

    def _staged(self) -> list[str]:
        return sorted(p.name for p in self.dir.glob(ROOMS_STAGED))

    def has_room_secrets(self) -> bool:
        return (self.dir / ROOMS_DPAPI).exists() or (self.dir / ROOMS_SEALED).exists() or bool(self._staged())

    def room_secrets_sealed_by_identity(self) -> bool:
        """True when the secrets are sealed under the identity key (they must follow a change of identity)."""
        return (((self.dir / ROOMS_SEALED).exists() or bool(self._staged()))
                and not (self.seal_with_dpapi and (self.dir / ROOMS_DPAPI).exists()))

    def room_secrets_locked(self, sk: bytes | None) -> bool:
        """True when load_room_secrets(sk) cannot open the secrets only because no identity is unlocked."""
        return sk is None and self.room_secrets_sealed_by_identity()

    @staticmethod
    def _rooms_json(room_secrets: dict) -> str:
        return json.dumps({rid: bytes(sec).hex() for rid, sec in room_secrets.items()}, separators=(",", ":"))

    @staticmethod
    def _rooms_map(text: str) -> dict:
        raw = json.loads(text)
        if not isinstance(raw, dict):
            raise ValueError("not a map of room secrets")
        return {rid: bytes.fromhex(sec) for rid, sec in raw.items()
                if is_hex64(rid) and isinstance(sec, str) and re.fullmatch(r"[0-9a-fA-F]{64}", sec)}

    def _open_dpapi(self, data: bytes) -> dict:
        return self._rooms_map(_dpapi(data, False, _DPAPI_ROOMS_ENTROPY).decode("ascii"))

    def _open_sealed(self, data: bytes, sk: bytes) -> dict:
        return self._rooms_map(crypto.nip44_decrypt(data.decode("ascii").strip(), self._rooms_seal_key(sk)))

    def _write_dpapi(self, room_secrets: dict) -> None:
        data = _dpapi(self._rooms_json(room_secrets).encode("ascii"), True, _DPAPI_ROOMS_ENTROPY)
        self._atomic_write(ROOMS_DPAPI, data, private=True, proof=lambda back: self._open_dpapi(back) == room_secrets)

    def _write_sealed(self, name: str, room_secrets: dict, sk: bytes) -> None:
        data = crypto.nip44_encrypt(self._rooms_json(room_secrets), self._rooms_seal_key(sk)).encode("ascii")
        self._atomic_write(name, data, private=True, proof=lambda back: self._open_sealed(back, sk) == room_secrets)

    def save_room_secrets(self, room_secrets: dict, sk: bytes | None = None) -> None:
        """{room_id: 32-byte secret} sealed (DPAPI, else NIP-44 under the identity key: sk required). An empty map
        removes the file."""
        with self.lock():
            if not room_secrets:
                self._drop(*self._staged(), ROOMS_DPAPI, ROOMS_SEALED)
                return
            if self.seal_with_dpapi:
                self._write_dpapi(room_secrets)
                other = ROOMS_SEALED
            else:
                if sk is None:
                    raise ValueError("unlock the identity to keep private rooms")
                self._write_sealed(ROOMS_SEALED, room_secrets, sk)
                other = ROOMS_DPAPI
            self._drop_leftover(other, *self._staged())

    def stage_room_secrets(self, room_secrets: dict, new_sk: bytes) -> None:
        """Before the identity changes to new_sk: a second file that opens after the change, beside the present one,
        which stays as it is. DPAPI does not depend on the identity; elsewhere the file is sealed under the new key."""
        if self.seal_with_dpapi:
            self._write_dpapi(room_secrets)
        else:
            self._write_sealed(self._staged_name(new_sk), room_secrets, new_sk)

    def unstage_room_secrets(self, new_sk: bytes) -> None:
        """The change to new_sk did not happen: its waiting file goes."""
        self._drop_leftover(self._staged_name(new_sk))

    def _opens(self, name: str, sk: bytes) -> bool:
        """OSError when the file cannot be read now."""
        try:
            self._open_sealed(self._read(name), sk)
        except FileNotFoundError:
            return False
        except ValueError:
            return False
        return True

    def promote_room_secrets(self, sk: bytes) -> None:
        """With sk the saved identity: rooms.sealed becomes the file sk opens, and the copies left by a stopped or
        refused change go. Nothing is touched unless sk opens the secrets. OSError when a file is in use."""
        with self.lock():
            staged = self._staged()
            if not staged:
                return
            if self.seal_with_dpapi and (self.dir / ROOMS_DPAPI).exists():
                try:
                    self._open_dpapi(self._read(ROOMS_DPAPI))
                except ValueError:
                    return  # lt-allow: nothing opened, so nothing may be removed
            elif not self._opens(ROOMS_SEALED, sk):
                own = next((n for n in (self._staged_name(sk), ROOMS_NEXT) if self._opens(n, sk)), None)
                if own is None:
                    return
                local_paths.replace_file(self.dir / own, self.dir / ROOMS_SEALED)
                self._sync_dir()
            self._drop_leftover(*staged)

    def drop_replaced_rooms(self) -> None:
        """After an identity change that carried the secrets into rooms.dpapi: the file sealed under the old identity."""
        if self.seal_with_dpapi and (self.dir / ROOMS_DPAPI).exists():
            self._drop_leftover(ROOMS_SEALED)

    def sweep_leftovers(self) -> None:
        """Temporary identity and room files of a stopped program. Whoever holds the folder is alone in writing them."""
        with self.lock():
            for name in (IDENTITY_DPAPI, IDENTITY_NIP49, ROOMS_DPAPI, ROOMS_SEALED, ROOMS_STAGED):
                self._sweep_tmp(name, float("-inf"))

    def read_room_secrets(self, sk: bytes | None = None) -> dict:
        """{room_id: secret}; {} when there is none. OSError when the file cannot be read now, ValueError when sk (or
        this computer) does not open it."""
        if self.seal_with_dpapi and (self.dir / ROOMS_DPAPI).exists():
            return self._open_dpapi(self._read(ROOMS_DPAPI))
        if self.room_secrets_sealed_by_identity():
            if sk is None:
                raise ValueError("room secrets are locked")
            files = (ROOMS_SEALED, self._staged_name(sk), ROOMS_NEXT)          # the present file first: it is the newest
            for name in files * 2:              # twice: another program may move one into place between two looks
                try:
                    return self._open_sealed(self._read(name), sk)
                except FileNotFoundError:
                    continue  # lt-allow: the next file is tried, and none opening raises
                except ValueError:
                    continue
            raise ValueError("room secrets do not open")
        if (self.dir / ROOMS_DPAPI).exists():
            raise ValueError("room secrets of a Windows computer")            # not "no rooms"
        return {}

    def load_room_secrets(self, sk: bytes | None = None) -> dict | None:
        """read_room_secrets, or None when they are sealed under a locked (or another) identity, or by another computer,
        or cannot be read now."""
        try:
            return self.read_room_secrets(sk)
        except (OSError, ValueError):
            return None  # lt-allow: None is the documented answer; the service then reports the rooms locked or unreadable

    # ------------------------------------------------------------------ settings
    def load_settings(self) -> dict:
        """The saved settings; a file written by an earlier version (enabled, moderator, channel_id) is rewritten
        without those keys."""
        try:
            raw = json.loads((self.dir / SETTINGS_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        clean = sanitize_settings(raw)
        if isinstance(raw, dict) and set(raw) & _LEGACY_SETTING_KEYS:
            try:
                return self.save_settings(clean)
            except OSError:
                pass
        return clean

    def save_settings(self, settings: dict) -> dict:
        clean = sanitize_settings(settings)
        self._atomic_write(SETTINGS_FILE, (json.dumps(clean, indent=2) + "\n").encode("utf-8"))
        return clean

    # ------------------------------------------------------------------ database
    def _db(self) -> sqlite3.Connection:
        with self._lock:
            if self._closed:
                raise RuntimeError("chat store is closed")
            if self._conn is None:
                self._ensure_dir()
                conn = sqlite3.connect(str(self.dir / DB_FILE), check_same_thread=False, timeout=10)
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                conn.executescript(_SCHEMA)
                cols = {r[1] for r in conn.execute("PRAGMA table_info(events)").fetchall()}
                for col in ("outer_id", "outer_pubkey"):      # databases written before room wraps
                    if col not in cols:
                        conn.execute(f"ALTER TABLE events ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
                if "edited_at" not in cols:                   # databases written before DM edits
                    conn.execute("ALTER TABLE events ADD COLUMN edited_at INTEGER NOT NULL DEFAULT 0")
                ccols = {r[1] for r in conn.execute("PRAGMA table_info(contacts)").fetchall()}
                if "origin" not in ccols:                     # databases written before contact cards
                    conn.execute("ALTER TABLE contacts ADD COLUMN origin TEXT NOT NULL DEFAULT ''")
                conn.commit()
                self._conn = conn
                self._enforce_retention_locked(dict(self.retention))
            return self._conn

    def _db_exists(self) -> bool:
        return self._conn is not None or (self.dir / DB_FILE).exists()

    def insert_event(self, ev: dict, *, scope: str, peer: str = "", reply_to: str | None = None,
                     received_at: int | None = None, raw_json: str | None = None, outer_id: str = "",
                     outer_pubkey: str = "", also=None) -> int | None:
        """Store a (validated) event. -> its seq, or None when the id is already stored. outer_id / outer_pubkey: the
        room wrap that carried it (kept so the author can delete the wrap too). also(db) runs in the same transaction; with it an
        id that is already stored raises sqlite3.IntegrityError, and nothing is stored."""
        raw = raw_json if raw_json is not None else json.dumps(ev, ensure_ascii=False, separators=(",", ":"))
        row = (ev["id"], ev["kind"], ev["pubkey"], ev["created_at"], int(received_at or time.time()), scope,
               peer or "", reply_to, ev["content"], json.dumps(ev["tags"], ensure_ascii=False, separators=(",", ":")),
               raw, outer_id or "", outer_pubkey or "")
        with self._lock:
            db = self._db()
            with db:
                cur = db.execute(
                    "INSERT OR IGNORE INTO events (id, kind, pubkey, created_at, received_at, scope, peer, reply_to,"
                    " content, tags_json, raw_json, outer_id, outer_pubkey) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)", row)
                if cur.rowcount != 1:
                    if also is not None:
                        raise sqlite3.IntegrityError("this event is stored already")
                    return None
                seq = cur.lastrowid
                if also is not None:
                    also(db)
                if ev["kind"] != constants.KIND_DELETE:
                    hit = db.execute("SELECT 1 FROM events WHERE kind=? AND pubkey=? AND tags_json LIKE ? LIMIT 1",
                                     (constants.KIND_DELETE, ev["pubkey"], f'%["e","{ev["id"]}"%')).fetchone()
                    if hit:
                        db.execute("UPDATE events SET deleted=1 WHERE seq=?", (seq,))
            self._inserts += 1
            every = int(self.retention.get("every") or 0)
            if every > 0 and self._inserts % every == 0:
                self._enforce_retention_locked(dict(self.retention))
            return seq

    def mark_deleted(self, event_id: str, author_pubkey: str) -> list[tuple[str, str]]:
        """Mark an event deleted when author_pubkey wrote it. -> [(scope, peer)] of the rows changed."""
        with self._lock:
            db = self._db()
            rows = db.execute("SELECT scope, peer FROM events WHERE id=? AND pubkey=? AND deleted=0",
                              (event_id, author_pubkey)).fetchall()
            if rows:
                with db:
                    db.execute("UPDATE events SET deleted=1 WHERE id=? AND pubkey=?", (event_id, author_pubkey))
            return [(r["scope"], r["peer"]) for r in rows]

    def get_outer_ref(self, event_id: str) -> tuple[str, str]:
        """(outer_id, outer_pubkey) of the room wrap that carried a stored event; ("", "") when unknown."""
        with self._lock:
            if not self._db_exists():
                return "", ""
            r = self._db().execute("SELECT outer_id, outer_pubkey FROM events WHERE id=?", (event_id,)).fetchone()
            return (r["outer_id"] or "", r["outer_pubkey"] or "") if r else ("", "")

    def get_event(self, event_id: str) -> dict | None:
        with self._lock:
            if not self._db_exists():
                return None
            r = self._db().execute("SELECT * FROM events WHERE id=?", (event_id,)).fetchone()
            return self._row(r) if r else None

    @staticmethod
    def _row(r) -> dict:
        deleted = bool(r["deleted"])
        return {"seq": r["seq"], "id": r["id"], "kind": r["kind"], "pubkey": r["pubkey"],
                "created_at": r["created_at"], "received_at": r["received_at"], "scope": r["scope"],
                "peer": r["peer"], "reply_to": r["reply_to"], "content": "" if deleted else r["content"],
                "tags": [] if deleted else json.loads(r["tags_json"]), "deleted": deleted,
                "edited_at": 0 if deleted else int(r["edited_at"] or 0)}

    def query_events(self, cursor: int = 0, scope: str = "all", peer: str = "", limit: int = 200) -> list[dict]:
        """Rows with seq > cursor, oldest first. scope "all" = rooms, DMs, DM controls (edits and unsends) and message
        requests; "dm" = DMs and their controls; "dmreq" = message requests only."""
        limit = max(1, min(int(limit), 5000))
        sql, args = "SELECT * FROM events WHERE seq > ?", [int(cursor)]
        if scope == "dm":
            sql += " AND scope IN ('dm', 'dmctl')"
        elif scope and scope != "all":
            sql += " AND scope = ?"
            args.append(scope)
        else:
            sql += " AND scope IN ('room', 'dm', 'dmctl', 'dmreq')"
        if peer:
            sql += " AND peer = ?"
            args.append(peer)
        sql += " ORDER BY seq LIMIT ?"
        args.append(limit)
        with self._lock:
            if not self._db_exists():
                return []
            return [self._row(r) for r in self._db().execute(sql, args).fetchall()]

    def latest_seq(self) -> int:
        with self._lock:
            if not self._db_exists():
                return 0
            r = self._db().execute("SELECT MAX(seq) FROM events").fetchone()
            return int(r[0] or 0)

    # ------------------------------------------------------------------ profiles
    def upsert_profile(self, pubkey: str, name: str, about: str, updated_at: int) -> bool:
        """Insert or replace when updated_at is newer. -> True when stored."""
        with self._lock:
            db = self._db()
            with db:
                cur = db.execute(
                    "INSERT INTO profiles (pubkey, name, about, updated_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(pubkey) DO UPDATE SET name=excluded.name, about=excluded.about, "
                    "updated_at=excluded.updated_at WHERE excluded.updated_at > profiles.updated_at",
                    (pubkey, name or "", about or "", int(updated_at)))
            return cur.rowcount == 1

    def get_profiles(self, pubkeys=None) -> dict:
        with self._lock:
            if not self._db_exists():
                return {}
            db = self._db()
            if pubkeys is None:
                rows = db.execute("SELECT * FROM profiles").fetchall()
            else:
                keys = list(dict.fromkeys(pubkeys))
                rows = []
                for i in range(0, len(keys), 500):
                    chunk = keys[i:i + 500]
                    rows += db.execute(f"SELECT * FROM profiles WHERE pubkey IN ({','.join('?' * len(chunk))})",
                                       chunk).fetchall()
            return {r["pubkey"]: {"name": r["name"], "about": r["about"], "updated_at": r["updated_at"]} for r in rows}

    # ------------------------------------------------------------------ local contacts (never published)
    def upsert_contact(self, pubkey: str, nickname: str, note: str = "", updated_at: int | None = None,
                       origin: str | None = None) -> dict:
        """Save a local nickname (1..64 characters, no control characters) and note (up to 256) for a public key.
        origin ("" manual, "card", "hello", "accepted"): how the contact was made; None keeps the saved one."""
        if not is_hex64(pubkey):
            raise ValueError("pubkey must be 64 lowercase hex characters")
        if not isinstance(nickname, str) or not isinstance(note, str):
            raise ValueError("nickname and note must be text")
        nickname = nickname.strip()
        if not 1 <= len(nickname) <= MAX_NICKNAME or _CONTROL.search(nickname):
            raise ValueError(f"nickname must be 1 to {MAX_NICKNAME} characters without control characters")
        note = _CONTROL.sub("", note).strip()
        if len(note) > MAX_NOTE:
            raise ValueError(f"note up to {MAX_NOTE} characters")
        if origin is not None and origin not in CONTACT_ORIGINS:
            raise ValueError("unknown contact origin")
        ts = int(time.time()) if updated_at is None else int(updated_at)
        keep = "" if origin is None else ", origin=excluded.origin"
        with self._lock:
            db = self._db()
            with db:
                db.execute("INSERT INTO contacts (pubkey, nickname, note, updated_at, origin) VALUES (?,?,?,?,?) "
                           "ON CONFLICT(pubkey) DO UPDATE SET nickname=excluded.nickname, note=excluded.note, "
                           "updated_at=excluded.updated_at" + keep, (pubkey, nickname, note, ts, origin or ""))
                row = db.execute("SELECT origin FROM contacts WHERE pubkey=?", (pubkey,)).fetchone()
        return {"pubkey": pubkey, "nickname": nickname, "note": note, "updated_at": ts, "origin": row["origin"]}

    def delete_contact(self, pubkey: str) -> bool:
        with self._lock:
            if not self._db_exists():
                return False
            db = self._db()
            with db:
                cur = db.execute("DELETE FROM contacts WHERE pubkey=?", (pubkey,))
            return cur.rowcount > 0

    def list_contacts(self) -> list[dict]:
        with self._lock:
            if not self._db_exists():
                return []
            rows = self._db().execute("SELECT * FROM contacts ORDER BY LOWER(nickname), pubkey").fetchall()
            return [{"pubkey": r["pubkey"], "nickname": r["nickname"], "note": r["note"], "updated_at": r["updated_at"],
                     "origin": r["origin"]} for r in rows]

    def get_contacts(self, pubkeys=None) -> dict:
        """pubkey -> {nickname, note, updated_at} (every contact, or those of the given keys)."""
        with self._lock:
            if not self._db_exists():
                return {}
            db = self._db()
            if pubkeys is None:
                rows = db.execute("SELECT * FROM contacts").fetchall()
            else:
                keys = list(dict.fromkeys(pubkeys))
                rows = []
                for i in range(0, len(keys), 500):
                    chunk = keys[i:i + 500]
                    rows += db.execute(f"SELECT * FROM contacts WHERE pubkey IN ({','.join('?' * len(chunk))})",
                                       chunk).fetchall()
            return {r["pubkey"]: {"nickname": r["nickname"], "note": r["note"], "updated_at": r["updated_at"],
                                  "origin": r["origin"]} for r in rows}

    # ------------------------------------------------------------------ local search and export
    @staticmethod
    def _scope_sql(scope: str, peer: str) -> tuple[str, list]:
        if scope in ("room", "dm"):
            sql, args = " AND scope = ?", [scope]
        else:
            sql, args = " AND scope IN ('room', 'dm')", []
        if peer:
            sql += " AND peer = ?"
            args.append(peer)
        return sql, args

    def search_events(self, query: str, *, scope: str = "all", peer: str = "", limit: int = 100) -> list[dict]:
        """Messages (kinds 42 and 14, not deleted) whose text, local nickname or profile name contains query
        (case-insensitive; percent, underscore and backslash match literally), newest first."""
        limit = max(1, min(int(limit), 500))
        pat = "%" + str(query).lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        sql = ("SELECT * FROM events WHERE deleted = 0 AND kind IN (?, ?) AND (LOWER(content) LIKE ? ESCAPE '\\' "
               "OR pubkey IN (SELECT pubkey FROM contacts WHERE LOWER(nickname) LIKE ? ESCAPE '\\' "
               "UNION SELECT pubkey FROM profiles WHERE LOWER(name) LIKE ? ESCAPE '\\'))")
        extra, more = self._scope_sql(scope, peer)
        sql += extra + " ORDER BY created_at DESC, seq DESC LIMIT ?"
        args = [constants.KIND_CHANNEL_MESSAGE, constants.KIND_DM, pat, pat, pat] + more + [limit]
        with self._lock:
            if not self._db_exists():
                return []
            return [self._row(r) for r in self._db().execute(sql, args).fetchall()]

    def export_events(self, *, scope: str = "all", peer: str = "", limit: int = 10000) -> list[dict]:
        """Messages (kinds 42 and 14, not deleted), oldest first."""
        limit = max(1, min(int(limit), 10000))
        extra, more = self._scope_sql(scope, peer)
        sql = "SELECT * FROM events WHERE deleted = 0 AND kind IN (?, ?)" + extra + " ORDER BY created_at ASC, seq ASC LIMIT ?"
        args = [constants.KIND_CHANNEL_MESSAGE, constants.KIND_DM] + more + [limit]
        with self._lock:
            if not self._db_exists():
                return []
            return [self._row(r) for r in self._db().execute(sql, args).fetchall()]

    # ------------------------------------------------------------------ message requests and DM controls
    def has_dm_thread(self, peer: str) -> bool:
        """True when the inbox holds any message of the thread with peer (either direction)."""
        with self._lock:
            if not self._db_exists():
                return False
            return self._db().execute("SELECT 1 FROM events WHERE scope='dm' AND peer=? LIMIT 1",
                                      (peer,)).fetchone() is not None

    def promote_request(self, peer: str) -> int:
        """Move a message request into the inbox. -> rows moved."""
        with self._lock:
            if not self._db_exists():
                return 0
            db = self._db()
            with db:
                return db.execute("UPDATE events SET scope='dm' WHERE scope='dmreq' AND peer=?", (peer,)).rowcount

    def delete_request(self, peer: str) -> tuple[int, int]:
        """Forget a message request (and the sender's edits in it). -> (rows deleted, newest created_at among them)."""
        with self._lock:
            if not self._db_exists():
                return 0, 0
            db = self._db()
            newest = db.execute("SELECT MAX(created_at) FROM events WHERE scope='dmreq' AND peer=?", (peer,)).fetchone()[0]
            with db:
                n = db.execute("DELETE FROM events WHERE scope='dmreq' AND peer=?", (peer,)).rowcount
                db.execute("DELETE FROM events WHERE scope='dmctl' AND peer=? AND pubkey=?", (peer, peer))
            return n, int(newest or 0)

    def list_requests(self) -> list[dict]:
        """[{peer, count, last_ts, last_content}] of the message requests, newest first."""
        with self._lock:
            if not self._db_exists():
                return []
            db = self._db()
            rows = db.execute(
                "SELECT peer, COUNT(*) AS n, MAX(created_at) AS last_ts FROM events WHERE scope='dmreq' AND deleted=0 "
                "GROUP BY peer ORDER BY last_ts DESC, peer LIMIT ?", (constants.MAX_REQUEST_THREADS,)).fetchall()
            out = []
            for r in rows:
                last = db.execute("SELECT content FROM events WHERE scope='dmreq' AND peer=? AND deleted=0 "
                                  f"AND {NOT_HIDDEN} ORDER BY created_at DESC, seq DESC LIMIT 1", (r["peer"],)).fetchone()
                out.append({"peer": r["peer"], "count": int(r["n"]), "last_ts": int(r["last_ts"] or 0),
                            "last_content": last["content"] if last else ""})
            return out

    def trim_requests(self, max_threads: int, per_thread: int) -> int:
        """Keep the newest max_threads requests and the newest per_thread messages of each. -> rows deleted."""
        with self._lock:
            if not self._db_exists():
                return 0
            db = self._db()
            with db:
                n = db.execute(
                    "DELETE FROM events WHERE scope='dmreq' AND peer NOT IN (SELECT peer FROM events WHERE "
                    "scope='dmreq' GROUP BY peer ORDER BY MAX(created_at) DESC LIMIT ?)", (max(0, max_threads),)).rowcount
                for (peer,) in db.execute("SELECT peer FROM events WHERE scope='dmreq' GROUP BY peer HAVING COUNT(*) > ?",
                                          (max(0, per_thread),)).fetchall():
                    n += db.execute(
                        "DELETE FROM events WHERE scope='dmreq' AND peer=? AND seq NOT IN (SELECT seq FROM events "
                        "WHERE scope='dmreq' AND peer=? ORDER BY created_at DESC, seq DESC LIMIT ?)",
                        (peer, peer, max(0, per_thread))).rowcount
            return n

    def apply_dm_control(self, action: str, target_id: str, author: str, peer: str, content: str,
                         created_at: int) -> bool:
        """An edit ("edit": the newest one wins) or unsend ("unsend") of a stored DM, inbox or request, written by author
        in the thread with peer. Any other row (a room message, another author, another thread) is left alone.
        -> True when a row changed."""
        if action not in ("edit", "unsend"):
            raise ValueError("unknown DM control")
        with self._lock:
            if not self._db_exists():
                return False
            db = self._db()
            with db:
                if action == "unsend":
                    cur = db.execute("UPDATE events SET deleted=1 WHERE id=? AND pubkey=? AND peer=? AND kind=? "
                                     "AND scope IN ('dm', 'dmreq') AND deleted=0",
                                     (target_id, author, peer, constants.KIND_DM))
                else:
                    cur = db.execute("UPDATE events SET content=?, edited_at=? WHERE id=? AND pubkey=? AND peer=? "
                                     "AND kind=? AND scope IN ('dm', 'dmreq') AND deleted=0 AND edited_at < ?",
                                     (content, int(created_at), target_id, author, peer, constants.KIND_DM,
                                      int(created_at)))
            return cur.rowcount > 0

    def pending_dm_controls(self, target_id: str, author: str, peer: str) -> list[dict]:
        """Stored controls of author in the thread with peer that may name target_id (the caller checks the tag)."""
        if not is_hex64(target_id):
            return []
        with self._lock:
            if not self._db_exists():
                return []
            rows = self._db().execute(
                "SELECT * FROM events WHERE scope='dmctl' AND pubkey=? AND peer=? AND tags_json LIKE ? "
                "ORDER BY created_at, seq", (author, peer, f'%"{target_id}"%')).fetchall()
            return [self._row(r) for r in rows]

    # ------------------------------------------------------------------ relay cursors and acks
    def get_cursor(self, relay_url: str, sub_name: str) -> int | None:
        with self._lock:
            if not self._db_exists():
                return None
            r = self._db().execute("SELECT last_ts FROM relay_cursors WHERE relay_url=? AND sub_name=?",
                                   (relay_url, sub_name)).fetchone()
            return int(r[0]) if r else None

    def update_cursor(self, relay_url: str, sub_name: str, ts: int, now: int | None = None) -> None:
        """Move the cursor forward only, never past now."""
        ts = min(int(ts), int(now if now is not None else time.time()))
        with self._lock:
            db = self._db()
            with db:
                db.execute("INSERT INTO relay_cursors (relay_url, sub_name, last_ts) VALUES (?,?,?) "
                           "ON CONFLICT(relay_url, sub_name) DO UPDATE SET last_ts=MAX(last_ts, excluded.last_ts)",
                           (relay_url, sub_name, ts))

    def add_gap(self, relay_url: str, sub_name: str) -> None:
        """Something of this chat was given up while reading it from this relay (backfill.py)."""
        self.set_meta(f"{_GAP}{sub_name}:{relay_url}", 1)

    def gaps(self, relay_url: str, sub_names) -> set:
        return {s for s in sub_names if self.get_meta(f"{_GAP}{s}:{relay_url}")}

    def record_ack(self, event_id: str, relay_url: str, ok: bool | None, message: str = "") -> None:
        with self._lock:
            db = self._db()
            with db:
                db.execute("INSERT INTO relay_acks (event_id, relay_url, ok, message, updated_at) VALUES (?,?,?,?,?) "
                           "ON CONFLICT(event_id, relay_url) DO UPDATE SET ok=excluded.ok, message=excluded.message, "
                           "updated_at=excluded.updated_at",
                           (event_id, relay_url, None if ok is None else int(bool(ok)), str(message or "")[:512],
                            int(time.time())))

    def get_acks(self, event_id: str) -> dict:
        with self._lock:
            if not self._db_exists():
                return {}
            rows = self._db().execute("SELECT * FROM relay_acks WHERE event_id=?", (event_id,)).fetchall()
            return {r["relay_url"]: {"ok": None if r["ok"] is None else bool(r["ok"]), "message": r["message"],
                                     "updated_at": r["updated_at"]} for r in rows}

    # ------------------------------------------------------------------ mutes and meta
    def set_mute(self, source: str, target_type: str, target: str, reason: str = "") -> None:
        with self._lock:
            db = self._db()
            with db:
                db.execute("INSERT INTO mutes (source, target_type, target, reason, updated_at) VALUES (?,?,?,?,?) "
                           "ON CONFLICT(source, target_type, target) DO UPDATE SET reason=excluded.reason, "
                           "updated_at=excluded.updated_at", (source, target_type, target, reason or "", int(time.time())))

    def remove_mute(self, source: str, target_type: str, target: str) -> None:
        with self._lock:
            db = self._db()
            with db:
                db.execute("DELETE FROM mutes WHERE source=? AND target_type=? AND target=?",
                           (source, target_type, target))

    def list_mutes(self, source: str | None = None) -> list[dict]:
        with self._lock:
            if not self._db_exists():
                return []
            db = self._db()
            if source is None:
                rows = db.execute("SELECT * FROM mutes ORDER BY source, target_type, target").fetchall()
            else:
                rows = db.execute("SELECT * FROM mutes WHERE source=? ORDER BY target_type, target",
                                  (source,)).fetchall()
            return [dict(r) for r in rows]

    def get_meta(self, key: str, default=None):
        with self._lock:
            if not self._db_exists():
                return default
            r = self._db().execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            return r[0] if r else default

    def set_meta(self, key: str, value) -> None:
        with self._lock:
            db = self._db()
            with db:
                db.execute("INSERT INTO meta (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (key, None if value is None else str(value)))

    def advance_read(self, key: str, scope: str, peer: str, seq: int | None = None) -> int:
        """Move a read mark forward to the newest stored row of the thread (at or before seq), in one step: never back,
        never past what is stored. -> the mark now."""
        with self._lock:
            db = self._db()
            with db:
                top = db.execute("SELECT MAX(seq) FROM events WHERE scope=? AND peer=? AND seq <= ?",
                                 (scope, peer, 2 ** 62 if seq is None else min(int(seq), 2 ** 62))).fetchone()[0]
                db.execute("INSERT INTO meta (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value="
                           "MAX(CAST(COALESCE(meta.value, 0) AS INTEGER), CAST(excluded.value AS INTEGER))", (key, int(top or 0)))
                return int(db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()[0])

    def delete_room_history(self, room_id: str, sub_name: str, read_key: str) -> int:
        """Forget one room: its rows, the relays' answers to them, its relay cursors, its gaps and its read mark. -> rows deleted."""
        with self._lock:
            if not self._db_exists():
                return 0
            db = self._db()
            with db:
                for col in ("id", "outer_id"):
                    db.execute(f"DELETE FROM relay_acks WHERE event_id IN (SELECT {col} FROM events WHERE scope='room' "
                               "AND peer=?)", (room_id,))
                n = db.execute("DELETE FROM events WHERE scope='room' AND peer=?", (room_id,)).rowcount
                db.execute("DELETE FROM relay_cursors WHERE sub_name=?", (sub_name,))
                gap = f"{_GAP}{sub_name}:"
                db.execute("DELETE FROM meta WHERE key=? OR substr(key, 1, ?)=?", (read_key, len(gap), gap))
                for sql in outbox.PURGE:
                    db.execute(sql)
            return n

    def purge_legacy_moderation(self) -> None:
        """Drop what earlier versions kept: a moderator's mutes and list timestamps, and a list of the owner's keys."""
        with self._lock:
            if not self._db_exists():
                return
            db = self._db()
            with db:
                db.execute("DELETE FROM mutes WHERE source != 'self'")
                db.execute("DELETE FROM meta WHERE key LIKE 'mute_list_ts:%' OR key='own_keys'")

    def purge_blocked(self, own_pubkey: str, version: int, event_blocked, name_blocked) -> int:
        """Delete stored room messages and DMs of others that event_blocked(row) refuses, and blank the display names
        name_blocked(name) refuses; once per version (meta blocklist_version). The owner's own rows are kept.
        Nothing happens before chat.db exists. -> rows deleted."""
        if not is_hex64(own_pubkey):
            return 0
        with self._lock:
            if not self._db_exists():
                return 0
            db = self._db()
            r = db.execute("SELECT value FROM meta WHERE key='blocklist_version'").fetchone()
            if r is not None and str(r[0]) == str(int(version)):
                return 0
            gone = []
            for row in db.execute("SELECT seq, pubkey, content, tags_json FROM events WHERE kind IN (?,?) AND pubkey != ?",
                                  (constants.KIND_CHANNEL_MESSAGE, constants.KIND_DM, own_pubkey)).fetchall():
                try:
                    tags = json.loads(row["tags_json"])
                except ValueError:
                    tags = []
                if event_blocked({"pubkey": row["pubkey"], "content": row["content"], "tags": tags}):
                    gone.append((row["seq"],))
            names = [(p["pubkey"],) for p in db.execute("SELECT pubkey, name FROM profiles WHERE pubkey != ?",
                                                        (own_pubkey,)).fetchall() if name_blocked(p["name"])]
            with db:
                db.executemany("DELETE FROM events WHERE seq=?", gone)
                db.executemany("UPDATE profiles SET name='' WHERE pubkey=?", names)
                db.execute("INSERT INTO meta (key, value) VALUES ('blocklist_version', ?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(int(version)),))
            return len(gone)

    def set_own_profile_name(self, pubkey: str, name: str) -> None:
        """The owner's display name (local; it travels inside each message): always newer than the stored one."""
        with self._lock:
            db = self._db()
            r = db.execute("SELECT updated_at FROM profiles WHERE pubkey=?", (pubkey,)).fetchone()
            ts = max(int(time.time()), (int(r[0]) + 1) if r else 0)
            with db:
                db.execute("INSERT INTO profiles (pubkey, name, about, updated_at) VALUES (?,?,'',?) "
                           "ON CONFLICT(pubkey) DO UPDATE SET name=excluded.name, about='', "
                           "updated_at=excluded.updated_at", (pubkey, name or "", ts))

    # ------------------------------------------------------------------ retention
    def db_used_bytes(self) -> int:
        """Bytes of the database in use (pages minus free pages)."""
        with self._lock:
            if not self._db_exists():
                return 0
            db = self._db()
            page_size = db.execute("PRAGMA page_size").fetchone()[0]
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            free = db.execute("PRAGMA freelist_count").fetchone()[0]
            return int((pages - free) * page_size)

    def enforce_retention(self, *, room: int | None = None, dm_per_thread: int | None = None,
                          dm_threads: int | None = None, profiles: int | None = None,
                          soft_cap_bytes: int | None = None) -> dict:
        """Trim the store to the caps (defaults: this store's retention settings). -> rows deleted per cap."""
        caps = dict(self.retention)
        for k, v in (("room", room), ("dm_per_thread", dm_per_thread), ("dm_threads", dm_threads),
                     ("profiles", profiles), ("soft_cap_bytes", soft_cap_bytes)):
            if v is not None:
                caps[k] = v
        with self._lock:
            self._db()
            return self._enforce_retention_locked(caps)

    def _enforce_retention_locked(self, caps: dict) -> dict:
        db = self._conn
        out = {"room": 0, "deletion": 0, "dm_controls": 0, "dm_threads": 0, "dm_per_thread": 0, "profiles": 0, "soft_cap": 0}
        with db:
            keep = max(0, int(caps["room"]))
            for (peer,) in db.execute("SELECT peer FROM events WHERE scope='room' GROUP BY peer HAVING COUNT(*) > ?",
                                      (keep,)).fetchall():       # the cap holds per room
                out["room"] += db.execute(
                    "DELETE FROM events WHERE scope='room' AND peer=? AND seq NOT IN (SELECT seq FROM events "
                    "WHERE scope='room' AND peer=? ORDER BY created_at DESC, seq DESC LIMIT ?)",
                    (peer, peer, keep)).rowcount
            out["deletion"] = db.execute(           # deletions not matching a stored message share one room cap
                "DELETE FROM events WHERE scope='deletion' AND seq NOT IN (SELECT seq FROM events "
                "WHERE scope='deletion' ORDER BY created_at DESC, seq DESC LIMIT ?)", (keep,)).rowcount
            out["dm_controls"] = db.execute(
                "DELETE FROM events WHERE scope='dmctl' AND seq NOT IN (SELECT seq FROM events WHERE scope='dmctl' "
                "ORDER BY created_at DESC, seq DESC LIMIT ?)", (constants.RETENTION_DM_CONTROLS,)).rowcount
            out["dm_threads"] = db.execute(
                "DELETE FROM events WHERE scope='dm' AND peer NOT IN (SELECT peer FROM events WHERE scope='dm' "
                "GROUP BY peer ORDER BY MAX(created_at) DESC LIMIT ?)", (max(0, int(caps["dm_threads"])),)).rowcount
            per = max(0, int(caps["dm_per_thread"]))
            for (peer,) in db.execute("SELECT peer FROM events WHERE scope='dm' GROUP BY peer HAVING COUNT(*) > ?",
                                      (per,)).fetchall():
                out["dm_per_thread"] += db.execute(
                    "DELETE FROM events WHERE scope='dm' AND peer=? AND seq NOT IN (SELECT seq FROM events "
                    "WHERE scope='dm' AND peer=? ORDER BY created_at DESC, seq DESC LIMIT ?)", (peer, peer, per)).rowcount
            out["profiles"] = db.execute(
                "DELETE FROM profiles WHERE pubkey NOT IN (SELECT pubkey FROM profiles ORDER BY updated_at DESC "
                "LIMIT ?)", (max(0, int(caps["profiles"])),)).rowcount
        cap = int(caps.get("soft_cap_bytes") or 0)
        if cap > 0:
            while True:
                page_size = db.execute("PRAGMA page_size").fetchone()[0]
                used = (db.execute("PRAGMA page_count").fetchone()[0]
                        - db.execute("PRAGMA freelist_count").fetchone()[0]) * page_size
                if used <= cap:
                    break
                total = db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
                if total == 0:
                    break
                chunk = max(1, total // 10)
                with db:                          # message requests and edit/unsend rows go first
                    gone = db.execute(
                        "DELETE FROM events WHERE seq IN (SELECT seq FROM events WHERE scope IN ('dmreq', 'dmctl') "
                        "ORDER BY created_at, seq LIMIT ?)", (chunk,)).rowcount
                    if not gone:
                        gone = db.execute(
                            "DELETE FROM events WHERE seq IN (SELECT seq FROM events ORDER BY created_at, seq LIMIT ?)",
                            (chunk,)).rowcount
                    out["soft_cap"] += gone
                    db.execute("DELETE FROM relay_acks WHERE event_id NOT IN (SELECT id FROM events)")
        with db:
            for sql in outbox.PURGE:
                db.execute(sql)
        return out

    def close(self) -> None:
        with self._lock:
            self._closed = True
            if self._conn is not None:
                try:
                    self._conn.close()
                finally:
                    self._conn = None
