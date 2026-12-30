"""Backup files of the chat (a part of ChatService): what a file is, how it compares with this computer, taking it in.

Two kinds. The identity: the ncryptsec text (NIP-49) that "export" gives. The rooms: a JSON file whose list of rooms, with
the secrets of the private ones, is encrypted (NIP-44) under a random key, and that key with the password (NIP-49). The
password never leaves this computer and is not saved.

A check changes nothing. Taking in another identity needs a second request that names what is replaced, as the check gave it
(`replace`: the present public key, or a fingerprint of the file for one that does not open here), so neither a stale page nor
a second request at the same moment replaces a newer identity. The comparison and the change happen under one lock. Restored
rooms come back closed: nothing connects because of them. Files that do not open are set aside as *.kept, never deleted, and
only once the new identity is saved.

The password check of a file made elsewhere may ask for much memory: above crypto.NIP49_ASK_LOG_N it runs only when the
request allows it (crypto.NeedsMemory).
"""

import json

from . import constants, crypto, room
from .events import is_hex64
from .store import CLOSED_FILE, key_text_state

ROOMS_FORMAT = "libre-terminal-rooms-backup"
MIN_PASSWORD = 8
MAX_FILE_CHARS = 7 * 1024               # a full list of rooms is about 5,300; twice this (\" in JSON) fits a request (server.CHAT_MAX_BODY)
_SALT = b"libre-terminal-rooms-backup-v1"


class BackupRefused(ValueError):
    """Nothing was changed: code identity_locked | no_rooms | room_file_opens."""

    def __init__(self, code: str, text: str):
        super().__init__(text)
        self.code = code


def _rooms_key(key: bytes) -> bytes:
    return crypto.hkdf_expand(crypto.hkdf_extract(_SALT, key), b"rooms", 32)


def pack_rooms(rooms: list[dict], password: str) -> str:
    key = crypto.generate_secret_key()
    body = json.dumps(rooms, separators=(",", ":"), ensure_ascii=False)
    return json.dumps({"format": ROOMS_FORMAT, "version": 1, "key": crypto.nip49_encrypt(key, password),
                       "rooms": crypto.nip44_encrypt(body, _rooms_key(key))}, indent=1) + "\n"


def _clean_room(r) -> dict | None:
    """One room of an opened file as {id, kind, name, secret?, owner?, moved_to?}, its id computed anew."""
    if not isinstance(r, dict):
        return None
    try:
        if r.get("kind") == "named":
            rk = room.derive_room(constants.ROOM_SEED, room.normalize_slug(r.get("name")))
            return {"id": rk.room_id, "kind": "named", "name": rk.slug} if rk.kind == "named" else None
        secret = bytes.fromhex(r["secret"])
        rk = room.derive_private_room(secret, room.clean_room_name(r.get("name")))
    except (KeyError, TypeError, ValueError):
        return None  # lt-allow: a row that is no room; the others are still taken
    out = {"id": rk.room_id, "kind": "private", "name": rk.name, "secret": secret}
    out.update({k: r[k] for k in ("owner", "moved_to") if is_hex64(r.get(k)) and r[k] != rk.room_id})
    return out


class IdentityMoved(ValueError):
    """What a restore was to replace is not there any more; nothing was changed."""

    code = "identity_changed"

    def __init__(self):
        super().__init__("The identity on this computer changed in the meantime. Nothing was changed here; check the backup again.")


def read_backup(text, password: str, *, much_memory: bool = False) -> dict:
    """{kind: "identity" | "rooms" | "", result: "opened" | "wrong_password" | "damaged" | "not_a_backup", sk?,
    security?, rooms?}. The checksum of an ncryptsec tells a damaged text from a wrong password. crypto.NeedsMemory: see there."""
    text = text if isinstance(text, str) and len(text) <= MAX_FILE_CHARS else ""
    plain = "".join(text.split())                       # a copied key may be wrapped over several lines
    state = key_text_state(plain)
    if state != "not_a_key":
        if state == "damaged":
            return {"kind": "identity", "result": "damaged"}
        try:
            sk, security = crypto.nip49_decrypt(plain, password, much_memory=much_memory)
        except crypto.NeedsMemory:
            raise
        except ValueError:
            return {"kind": "identity", "result": "wrong_password"}  # lt-allow: a documented answer
        return {"kind": "identity", "result": "opened", "sk": sk, "security": security}
    try:
        raw = json.loads(text)
    except ValueError:
        damaged = ROOMS_FORMAT in text                  # cut off or changed: still recognised as one of ours
        return {"kind": "rooms" if damaged else "", "result": "damaged" if damaged else "not_a_backup"}
    if not isinstance(raw, dict) or raw.get("format") != ROOMS_FORMAT:
        return {"kind": "", "result": "not_a_backup"}
    bad = {"kind": "rooms", "result": "damaged"}
    if raw.get("version") != 1 or key_text_state(raw.get("key")) != "ok" or not isinstance(raw.get("rooms"), str):
        return bad
    try:
        key, _ = crypto.nip49_decrypt(raw["key"], password, much_memory=much_memory)
    except crypto.NeedsMemory:
        raise
    except ValueError:
        return {"kind": "rooms", "result": "wrong_password"}
    try:
        rows = json.loads(crypto.nip44_decrypt(raw["rooms"], _rooms_key(key)))
    except ValueError:
        return bad  # lt-allow: a documented answer
    if not isinstance(rows, list):
        return bad
    rooms = {r["id"]: r for r in (_clean_room(x) for x in rows) if r is not None}
    return {"kind": "rooms", "result": "opened", "rooms": list(rooms.values())}


class BackupMixin:
    """Needs of the service: store, _write_lock, _state_lock, _settings, _room_secrets, _secrets_state, the identity
    (_sk, _pubkey, _store_new_identity, _load_room_secrets) and _saved_secrets, _save_settings, _emit_room_secret."""

    def _here(self) -> str:
        """The public key of the open identity, else "none" | "locked" | "damaged" | "foreign" | "busy"."""
        with self._state_lock:
            if self._sk is not None:
                return self._pubkey
        state = self.store.identity_state()
        sk = self.store.peek_identity() if state == "ready" else None
        if sk is not None:                      # Windows opens it for this account; it is only looked at
            return crypto.get_public_key(sk).hex()
        return "locked" if state == "passphrase" else state

    def _compare_identity(self, sk: bytes) -> dict:
        pub, here = crypto.get_public_key(sk).hex(), self._here()
        if here == "locked":
            raise BackupRefused("identity_locked", "Unlock the identity on this computer first, so that the two can be compared.")
        if here == "busy":
            raise OSError("the identity file is in use")
        result = "match" if here == pub else "different" if is_hex64(here) else "new"
        return {"result": result, "backup": _names(pub), "here": here if not is_hex64(here) else "open",
                "current": _names(here) if is_hex64(here) else None,
                "replace": here if is_hex64(here) else "" if here == "none" else self.store.closed_file_name()}

    def _compare_named(self, sk: bytes, replace: str) -> dict:
        """For a request that saw a file that does not open: one that would open by now is another one."""
        try:
            return self._compare_identity(sk)
        except BackupRefused:
            if replace.startswith(CLOSED_FILE):
                raise IdentityMoved() from None
            raise

    def _compare_rooms(self, rooms: list[dict]) -> dict:
        with self._state_lock:
            here = {r["id"] for r in self._settings["rooms"] if r["kind"] != "private" or r["id"] in self._room_secrets}
        rows = [{"id": r["id"], "kind": r["kind"], "name": r["name"], "here": r["id"] in here} for r in rooms]
        return {"result": "match" if all(r["here"] for r in rows) else "different", "rooms": rows}

    def check_backup(self, text, password: str, *, much_memory: bool = False) -> dict:
        """{kind, result: match | different | new (nothing here to compare with) | wrong_password | damaged | not_a_backup}; for
        an identity also backup and current ({pubkey, npub}), here ("open" | "none" | "damaged" | "foreign") and replace (what
        restore_backup must be given to replace what is here, "" when there is nothing); for rooms their names and which are here. Changes nothing."""
        self._check_open()
        got = read_backup(text, password, much_memory=much_memory)
        if got["result"] != "opened":
            return {"kind": got["kind"], "result": got["result"]}
        more = self._compare_identity(got["sk"]) if got["kind"] == "identity" else self._compare_rooms(got["rooms"])
        return {"kind": got["kind"], **more}

    def restore_backup(self, text, password: str, *, replace: str = "", passphrase: str | None = None,
                       set_aside: bool = False, much_memory: bool = False) -> dict:
        """check_backup's answer and restored: true when something was taken in. replace: what is replaced, as the check
        named it; without the right one an existing identity stays (IdentityMoved when a named file is gone). passphrase:
        protects the identity on this computer (default: the password). set_aside: rooms only, see set_rooms_aside."""
        self._check_open()
        got = read_backup(text, password, much_memory=much_memory)
        if got["result"] != "opened":
            return {"kind": got["kind"], "result": got["result"], "restored": False}
        if got["kind"] == "rooms":
            return {"kind": "rooms", **self._restore_rooms(got["rooms"], set_aside)}
        cmp = self._compare_named(got["sk"], replace)
        if cmp["result"] == "match":
            return {"kind": "identity", **cmp, "restored": False}
        if cmp["replace"] != replace and (cmp["replace"] or replace.startswith(CLOSED_FILE)):
            if replace.startswith(CLOSED_FILE):
                raise IdentityMoved()
            return {"kind": "identity", **cmp, "restored": False}
        with self._write_lock, self.store.lock():
            if self._compare_named(got["sk"], CLOSED_FILE) != cmp:
                raise IdentityMoved()
            if cmp["current"] and self._unlocked_sk() is None:
                self.unlock_identity(None)              # its rooms go over to the new identity
            self._store_new_identity(got["sk"], passphrase or password, replace=bool(cmp["replace"]), key_security=got["security"],
                                     expect=cmp["replace"], rooms_lost=cmp["here"] in ("damaged", "foreign"))
        return {"kind": "identity", **cmp, "restored": True}

    def _rooms_open_with(self, sk: bytes) -> bool:
        try:
            self.store.read_room_secrets(sk)
        except ValueError:
            return False
        return True

    # ------------------------------------------------------------------ rooms
    def export_rooms(self, password: str) -> dict:
        """{filename, text, rooms: n, left_out: [names of private rooms whose secret does not open]}."""
        self._check_open()
        if not isinstance(password, str) or len(password) < MIN_PASSWORD:
            raise ValueError(f"password must be at least {MIN_PASSWORD} characters")
        with self._state_lock:
            entries, keys = [dict(r) for r in self._settings["rooms"] if r["kind"] != "global"], dict(self._room_secrets)
        rows, left_out = [], []
        for r in entries:
            row = {"kind": r["kind"], "name": r["name"]}
            if r["kind"] == "private":
                if r["id"] not in keys:
                    left_out.append(r["name"])
                    continue
                row["secret"] = keys[r["id"]].hex()
                if r.get("owner") and r.get("owner_at") == 0:       # as sure as in an invite code
                    row["owner"] = r["owner"]
            if r.get("moved_to"):
                row["moved_to"] = r["moved_to"]
            rows.append(row)
        if not rows:
            raise BackupRefused("no_rooms", "There is no room to back up." if not left_out else
                                "The secrets of your private rooms do not open here, so they cannot be backed up.")
        return {"filename": "libre-terminal-rooms.json", "text": pack_rooms(rows, password), "rooms": len(rows),
                "left_out": left_out}

    def set_rooms_aside(self) -> dict:
        """The private room file does not open (the rooms are listed as locked): rename it to *.kept, so that private
        rooms work again. Refused while it opens, or could with the passphrase."""
        self._check_open()
        self._load_room_secrets()               # it may only have been in use
        done = False
        with self._write_lock, self.store.lock():
            for _ in range(3):                  # an older file may show up behind the first
                with self._state_lock:
                    state = self._secrets_state
                if state != "unreadable":
                    break
                self.store.set_rooms_aside()
                done = True
                self._load_room_secrets()
            else:
                raise OSError("the room file does not go aside")
            if state == "locked":
                raise BackupRefused("identity_locked", "Unlock the identity first: it may open the file of your private rooms.")
            if not done:
                raise BackupRefused("room_file_opens", "The file of your private rooms opens; it stays where it is.")
        self._notify()
        return {"ok": True}

    def _restore_rooms(self, rooms: list[dict], set_aside: bool) -> dict:
        if set_aside:
            with self._state_lock:
                closed = self._secrets_state == "unreadable"
            if closed:
                self.set_rooms_aside()
        self._retry_secrets()
        skipped = []
        with self._write_lock, self.store.lock(), self._state_lock:
            before = self._compare_rooms(rooms)
            new = [r for r, row in zip(rooms, before["rooms"], strict=True) if not row["here"]]
            listed = {r["id"]: dict(r) for r in self._settings["rooms"]}
            free = constants.MAX_ROOMS - len(listed)
            take = []
            for r in new:
                if r["id"] not in listed:
                    if free <= 0:
                        skipped.append(r["name"])
                        continue
                    free -= 1
                take.append(r)
            private = {r["id"]: r["secret"] for r in take if r["kind"] == "private"}
            if private:
                if self._secrets_state == "locked" or (not self.store.seal_with_dpapi and self._sk is None):
                    raise BackupRefused("identity_locked", "Unlock the identity first: private rooms are kept under it.")
                saved = {**self._saved_secrets(), **private}
                for r in take:
                    if r["kind"] == "private":
                        self._emit_room_secret(r["secret"], r["name"], r.get("owner"))
                self.store.save_room_secrets(saved, self._sk)
                self._room_secrets = saved
            for r in take:
                entry = listed.setdefault(r["id"], {"id": r["id"], "kind": r["kind"], "name": r["name"]})
                entry.update(open=False, notify_closed="none")
                if r.get("owner") and not entry.get("owner"):
                    entry.update(owner=r["owner"], owner_at=0)
                if r.get("moved_to"):
                    entry["moved_to"] = r["moved_to"]
            if take:
                self._save_settings({**self._settings, "rooms": list(listed.values())})
            after = self._compare_rooms(rooms)
        self._notify()
        return {"result": before["result"], "rooms": after["rooms"], "restored": bool(take), "skipped": skipped}


def _names(pubkey: str) -> dict:
    return {"pubkey": pubkey, "npub": crypto.nip19_encode("npub", pubkey)}
