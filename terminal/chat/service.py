"""The opt-in Libre Chat (Nostr), tying the store (local/chat/) to the relay pool.

The chat is off at every launch: `enabled` is session state (never saved) and only `enable()` connects. Every chat in
the list has a saved open / closed state: the global room (always listed, never removable), named and private rooms
the owner added, and direct messages (`dms_open`). Each also saves `notify_closed` ("none" | "mentions" | "all";
`dms_notify_closed` for DMs). A closed chat with "none" has no relay subscription at all (no REQ, no payload, no
unread count; closed DMs publish no kind 10050); with "mentions" or "all" it stays subscribed in the background,
stores what arrives and counts unread messages (every one, or only those tagging the owner; for DMs both count every
message). Reopening resubscribes from the stored cursor. With no chat subscribed the pool holds no relay connection.

One dispatcher thread reads the pool's inbox, lets in only genuine events that were asked for (door.py), drops
duplicates with an LRU of recent ids, stores what belongs to an open chat and wakes long-polls through a Condition.
Security invariant: an id enters the LRU only after its event validated, so a forged copy carrying a real id cannot
shadow the genuine event. The store lock is never held across network I/O or a Condition wait. Locks are taken in one
order: _write_lock, then the folder (store.lock()), then _state_lock, then the store's own lock.

Rooms (room.py): only outer kind-42 wraps tagged with an open room's id are read, one subscription per room (`room` for
the global room, `room-<id prefix>` for the others). Each wrap is size-checked, rate-capped before decryption while
live, opened with the room key, and its inner event (message or deletion) is de-duplicated by inner id before the
per-author flood limiter is charged. Wraps that do not open are dropped silently. Cleartext kind 5 / 42 events are
never honoured. Private room secrets are sealed at rest (store.py) and registered with the log redactor.

Private messages (dm.py, NIP-17 shaped, Libre Terminal key): gift wraps addressed to the unlocked key are opened by
the dispatcher; a wrap that does not decrypt (a standard NIP-17 wrap included) only increments an in-memory counter
(no row, no log), a malformed or spoofed one is dropped. The flood limiter is keyed on the unwrapped seal author, after
de-duplication. Outgoing messages go to the recipient's kind-10050 inbox relays (discovered on the connected relays,
else the pool relays) and a self-copy goes to the owner's own inbox relays. Inbox relays outside the pool get one
short-lived connection per send.

Message requests: a DM from someone who is not a contact and has no inbox thread yet is kept apart (scope "dmreq":
no unread count, no notification, capped at MAX_REQUEST_THREADS x MAX_REQUEST_MESSAGES), dropped, or let in, as the
owner's `dm_strangers` setting says. Accepting, saving the sender as a contact or writing to them moves the request
into the inbox. A hello DM carrying the intro code of the owner's current contact card (card.py) goes straight in.
Edits and unsends travel inside ordinary DM rumors (["lt-edit" | "lt-unsend", id]); they are kept as scope "dmctl"
rows and change only a DM of the same author in the same thread. Global room wraps carry NIP-13 proof of work
(constants.GLOBAL_POW_BITS), sent and required. Nothing new is visible to relays: all of it rides inside the wraps.

Multi-device sync (sync.py): contacts, mutes, rooms (private room secrets included), dm_strangers and card_epoch
travel to the owner's other devices as gift wraps addressed to the owner's own key (they look like DM self-copies);
a received bundle is applied only when its seal was signed by the owner's key. A ledger in chat.db keeps one stamp per
entry (never a value, so no room secret is written there); changes go out debounced and the whole bundle once a day,
from a "chat-sync" thread that runs with the relay pool. Setting `sync_devices` (on by default) turns both sides off.

Private room owner and rotation: the creator of a private room is its owner (recorded in the room entry, carried by
its invite codes and posted inside the room as a signed lt-room-meta event). The owner's "remove member" creates a
new room, marks the old one read-only (kept, unsubscribed) and DMs the new invite, sealed under the old room secret,
to every other member seen posting; a member's client follows such a DM only when its sender owns the old room.

No profile (kind 0), mute list (10000) or moderation kind (43 / 44) is ever published or read: the display name rides
inside each signed inner room event and DM rumor as ["name", ...], and mutes stay in chat.db.
"""

import json
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit

from websockets.sync.client import connect

from . import blocklist, card, cards, constants, crypto, dm, events, lookalikes, moderation, qr, room, sync
from .backfill import BackfillMixin
from .backup import BackupMixin
from .door import Admitted, DoorMixin
from .drafts import DraftMixin
from .events import is_hex64
from .join import JoinMixin
from .outbox import NotTakenBack, SendMixin, digest, fresh
from .people import PeopleMixin
from .relay import RelayPool, is_auth_required
from .store import CLOSED_FILE, PRIVATE_ROOM_DEFAULT_NAME, ChatStore
from .unread import UnreadMixin, read_key

ROOM_SUB = "room"                      # the global room's subscription (and cursor) id
ROOM_SUB_PREFIX = "room-"              # other rooms: "room-" + the first 16 hex characters of the room id
DM_SUB = "dm"
DM_RELAYS_SUB = "dm_relays"
DISCOVERY_PREFIX = "dmr-"
DISCOVERY_MISS_TTL = 60.0              # seconds a failed inbox lookup is not repeated
EXTERNAL_OPEN_TIMEOUT = 5
EXTERNAL_CLOSE_TIMEOUT = 2
EXTERNAL_MAX_FRAME = 65536
MAX_NAME_CHARS = constants.MAX_PROFILE_NAME_CHARS
MAX_WAIT_SEC = 60.0
_HEX64_ANYCASE = re.compile(r"[0-9a-fA-F]{64}")
_NAME_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\ufff9-\ufffb]")
MAX_MENTIONS = 16
MAX_QUERY_CHARS = 200
_SETTING_KEYS = ("relays", "dm_relays", "pow_min", "dms_open", "dms_notify_closed", "dm_strangers", "sync_devices")
HELLO_TEXT = "Hi! I added you as a contact from your contact card."
UNSEND_TEXT = "Unsent a message."               # what a Libre Terminal before 1.5 shows for an unsend
REQUEST_IGNORED_KEY = "dmreq_ignored:"           # meta: newest created_at of an ignored request, per sender
SYNC_LEDGER_KEY = "sync_ledger"                  # meta: {entry key: [updated_at, deleted]} (stamps only, no values)
SYNC_STATE_KEY = "sync_state"                    # meta: {last_full, last_sent} of this device's sync publishes
ROOM_META_PENDING = "room_meta_pending:"          # meta: a private room whose owner meta event is still to be posted
ROTATE_TEXT = 'I moved the room "{name}" to a new one; Libre Terminal moves you there automatically.'
SILENT_MEMBERS_NOTE = ("Members who never posted in this room were not told: send them a fresh invite to the new "
                       "room.")


def room_sub_id(room_id: str) -> str:
    return ROOM_SUB if room_id == constants.GLOBAL_CHANNEL_ID else ROOM_SUB_PREFIX + room_id[:16]


def room_read_key(room_id: str) -> str:
    return read_key("room", room_id)


def clean_profile_name(value) -> str:
    """A display name from a ["name", ...] tag or the owner: control characters and those that show nothing removed, trimmed,
    at most MAX_NAME_CHARS characters ("" for anything else)."""
    if not isinstance(value, str):
        return ""
    return re.sub(r"\s+", " ", _NAME_CONTROL.sub("", lookalikes.shown(value))).strip()[:MAX_NAME_CHARS].strip()


class RoomSecretsUnreadable(ValueError):
    """The sealed private room secrets exist but cannot be opened: they are kept as they are, never overwritten."""

    def __init__(self):
        super().__init__("room secrets unreadable")


class IdentityExists(ValueError):
    """An identity is saved here already; nothing was changed."""

    code = "identity_exists"

    def __init__(self, text: str = "an identity already exists"):
        super().__init__(text)


class ForeignIdentity(IdentityExists):
    """The folder holds an identity only a Windows account opens; nothing was changed."""

    code = "identity_foreign"

    def __init__(self):
        super().__init__("This folder holds an identity made on Windows; it opens only there. Export it there (Chat "
                         "settings), then move identity.dpapi out of local/chat here and import the exported key.")


class IdentityChanged(ValueError):
    """Another program saved another identity in this folder; this one changes nothing."""

    code = "identity_changed"

    def __init__(self):
        super().__init__("Another Libre Terminal window changed the identity in this folder. Nothing was changed here; "
                         "restart Libre Terminal to use the saved identity.")


class RoomFileBusy(ValueError):
    """The private room file is in use by another program; nothing was changed."""

    code = "busy"

    def __init__(self):
        super().__init__("Another program is using the file of your private rooms. Nothing was changed; try again in a "
                         "moment.")


class ChatService(UnreadMixin, SendMixin, DoorMixin, BackfillMixin, JoinMixin, BackupMixin, PeopleMixin, DraftMixin):
    def __init__(self, chat_dir: Path | None = None, *, backoff_base: float = 2.0, backoff_max: float = 60.0,
                 on_secret=None):
        self.store = ChatStore(chat_dir)
        self._init_outbox()
        self._on_secret = on_secret
        self._backoff_base = backoff_base
        self._backoff_max = backoff_max
        self._state_lock = threading.RLock()
        self._settings = self.store.load_settings()
        self._room_secrets: dict = {}        # private room id -> 32-byte secret (unsealed in memory only)
        self._room_keys: dict = {}           # room id -> RoomKey, for every listed room whose key is available
        self._secrets_state = "ok"           # sealed room secrets: "ok" (loaded), "locked" or "unreadable"
        self._write_lock = threading.RLock()  # chat list changes vs. writes of relay data (rows, cursors)
        self._race_hook = None               # tests only: called (stage, key) at the race points of ingestion
        self._epoch = 0                      # generation of the running pool; its dispatcher drops older frames
        self._pool_epoch = 0
        self._sk: bytes | None = None
        self._pubkey = ""
        self._own_known: set | None = None   # every key known as the owner's (unread.py); memory only
        self._late_security: int | None = None    # key_security that could not be written yet
        self._pool: RelayPool | None = None
        self._dispatcher: threading.Thread | None = None
        self._dispatch_halt: threading.Event | None = None
        self._stop = threading.Event()
        self._cond = threading.Condition()
        self._gen = 0
        self._dedupe: OrderedDict = OrderedDict()
        self._dedupe_lock = threading.Lock()
        self._init_backfill()
        self._init_unread()
        self._init_people()
        self._init_join()
        self._init_drafts()
        self._discovery: dict = {}           # ad hoc kind-10050 lookups: sub_id -> relay urls still answering
        self._discovery_authors: dict = {}   # ad hoc kind-10050 lookups: sub_id -> the author looked up
        self._dm_relay_misses: dict = {}     # pubkey -> monotonic time of the last lookup that found nothing
        self._flood = moderation.IncomingFloodLimiter()
        self._room_pre_decrypt = moderation.IncomingFloodLimiter(constants.ROOM_PRE_DECRYPT_MAX,
                                                                 constants.ROOM_PRE_DECRYPT_WINDOW_SEC)
        self._dm_pre_decrypt = moderation.IncomingFloodLimiter(constants.DM_PRE_DECRYPT_MAX,
                                                               constants.DM_PRE_DECRYPT_WINDOW_SEC)
        self.dropped = 0
        self.pre_decrypt_dropped = 0         # live wraps refused by the pre-decrypt caps (room and DM)
        self.dm_decrypt_failed = 0           # gift wraps addressed to the key that did not decrypt (memory only)
        self.errors = 0
        self.sync_rejected = 0               # sync bundles refused: sealed by another key, or not a bundle
        self._clock = time.time              # sync stamps and schedule (tests inject a clock)
        self._sync_lock = threading.Lock()   # one sync publish at a time
        self._sync_ledger_cache: dict | None = None
        self._sync_last = {"wraps": 0, "entries": 0}
        self._sync_thread: threading.Thread | None = None
        self._migrate_store()
        self._load_room_secrets()
        self._sync_schedule = self._load_sync_schedule()

    # ------------------------------------------------------------------ helpers
    def _check_open(self) -> None:
        if self._stop.is_set():
            raise RuntimeError("chat service is shut down")

    def _notify(self) -> None:
        with self._cond:
            self._gen += 1
            self._cond.notify_all()

    def _hook(self, stage: str, key=None) -> None:
        hook = self._race_hook
        if hook is not None:
            hook(stage, key)

    def _seen(self, eid: str) -> bool:
        with self._dedupe_lock:
            if eid in self._dedupe:
                self._dedupe.move_to_end(eid)
                return True
            return False

    def _remember(self, eid: str, created_at, sig: str = "") -> None:
        """created_at: None for one that was refused, or that has no cursor of its own. sig: of a wrap, so that a copy of it is
        recognised without checking its signature again (door.py)."""
        with self._dedupe_lock:
            self._dedupe[eid] = (created_at, sig)
            self._dedupe.move_to_end(eid)
            while len(self._dedupe) > constants.DEDUPE_CACHE_SIZE:
                self._dedupe.popitem(last=False)

    def _emit(self, *values: str) -> None:
        if self._on_secret is None:
            return
        for value in values:
            try:
                self._on_secret(value)
            except Exception:
                pass

    def _emit_secret(self, sk: bytes) -> None:
        self._emit(sk.hex(), crypto.nip19_encode("nsec", sk))

    def _emit_room_secret(self, secret: bytes, name: str = "", owner: str | None = None) -> None:
        """Register a private room secret with the redactor: raw hex and the invite codes that carry it."""
        values = [bytes(secret).hex(), room.encode_invite(secret, "")]
        if name:
            values.append(room.encode_invite(secret, name))
        if owner and is_hex64(owner):
            values.append(room.encode_invite(secret, "", owner=owner))
            if name:
                values.append(room.encode_invite(secret, name, owner=owner))
        self._emit(*values)

    def _migrate_store(self) -> None:
        """Earlier versions: drop moderator mutes, and move nothing else (read marks and cursors keep their keys)."""
        try:
            self.store.purge_legacy_moderation()
        except (RuntimeError, OSError, sqlite3.Error):
            pass

    def _load_room_secrets(self) -> None:
        """Unseal private room secrets (DPAPI at once; elsewhere once the identity is unlocked) and rebuild room keys."""
        with self._state_lock:
            sk = self._sk
            want = any(r["kind"] == "private" for r in self._settings["rooms"]) or self.store.has_room_secrets()
        loaded = self.store.load_room_secrets(sk) if want else {}
        with self._state_lock:
            if loaded is not None:
                self._secrets_state = "ok"
                self._room_secrets = dict(loaded)
            else:
                self._secrets_state = "locked" if self.store.room_secrets_locked(sk) else "unreadable"
            for rid, sec in self._room_secrets.items():
                entry = next((r for r in self._settings["rooms"] if r["id"] == rid), {})
                self._emit_room_secret(sec, entry.get("name", ""), entry.get("owner"))
            self._rebuild_room_keys()

    def _rebuild_room_keys(self) -> None:
        """Room keys of every listed room whose key is available (caller holds _state_lock)."""
        keys = {}
        for r in self._settings["rooms"]:
            if r["kind"] == "global":
                keys[r["id"]] = room.derive_room(constants.ROOM_SEED, constants.GLOBAL_ROOM_SLUG)
            elif r["kind"] == "named":
                keys[r["id"]] = room.derive_room(constants.ROOM_SEED, r["name"])
            else:
                sec = self._room_secrets.get(r["id"])
                if sec is None:
                    continue
                rk = room.derive_private_room(sec, r["name"])
                if rk.room_id == r["id"]:
                    keys[r["id"]] = rk
        self._room_keys = keys

    def _set_identity(self, sk: bytes) -> None:
        pub = crypto.get_public_key(sk).hex()
        with self._state_lock:
            before = self._pubkey
            self._sk = bytes(sk)
            self._pubkey = pub
        self._identity_ready(before)

    def _identity_ready(self, before: str) -> None:
        """What follows a new or unlocked identity, `before` being the public key held until now."""
        with self._state_lock:
            pub, pool = self._pubkey, self._pool
            changed = pub != before
            locked_rooms = (self._secrets_state == "locked"
                            or any(r["kind"] == "private" and r["id"] not in self._room_keys
                                   for r in self._settings["rooms"]))
        self._remember_own_key(before, pub)
        self._purge_blocked(pub)
        if locked_rooms or (before and changed):
            self._load_room_secrets()
        self._tidy_identity(0.0)
        if pool is not None and (changed or locked_rooms):  # start (or re-address) the DM and private room subs
            pool.set_relays(self._pool_relays())
            pool.refresh_subscriptions()

    def _tidy_identity(self, wait: float = 1.0) -> None:
        """Finish what an identity change left: the room file moves into place, staged and temporary files go, the
        origin of the key is noted. Only while the saved identity is the one held here; else another time."""
        try:
            with self._state_lock:
                sk, late = self._sk, self._late_security
            if sk is None or self.store.identity_format() is None:
                return
            with self.store.lock(wait):
                if self.store.identity_mark() is None or self.store.identity_changed():
                    return
                self.store.promote_room_secrets(sk)
                self.store.sweep_leftovers()
                if late is not None:
                    self.store.set_meta("key_security", str(late))
                    with self._state_lock:
                        self._late_security = None
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            pass  # lt-allow: tidying is tried again at the next unlock and at the end

    @staticmethod
    def _active(entry: dict) -> bool:
        """A room entry is subscribed while open, or closed with notifications kept; never once it moved (read-only)."""
        if entry.get("moved_to"):
            return False
        return bool(entry["open"]) or entry.get("notify_closed", "none") != "none"

    def _active_rooms(self) -> list[room.RoomKey]:
        """Keys of the subscribed rooms, in list order (a private room whose secret is locked is left out)."""
        with self._state_lock:
            return [self._room_keys[r["id"]] for r in self._settings["rooms"]
                    if self._active(r) and r["id"] in self._room_keys]

    def _dms_open(self) -> bool:
        with self._state_lock:
            return bool(self._settings["dms_open"])

    def _dms_active(self) -> bool:
        with self._state_lock:
            return bool(self._settings["dms_open"]) or self._settings["dms_notify_closed"] != "none"

    def _pool_relays(self) -> list[str]:
        """Room relays while any chat is subscribed, then the owner's DM inbox relays while direct messages are; none
        while every chat is closed without notifications."""
        dms = self._dms_active()
        with self._state_lock:
            relays = list(self._settings["relays"]) if (dms or self._active_rooms()) else []
            inbox = list(self._settings["dm_relays"]) if dms else []
        return list(dict.fromkeys(relays + inbox))

    def _require_sk(self) -> bytes:
        with self._state_lock:
            if self._sk is None:
                raise ValueError("no unlocked identity")
            return self._sk

    def _identity_info(self) -> dict:
        with self._state_lock:
            pub = self._pubkey
        return {"pubkey": pub, "npub": crypto.nip19_encode("npub", pub) if pub else ""}

    def room_key(self, room_id: str) -> room.RoomKey | None:
        with self._state_lock:
            return self._room_keys.get(room_id)

    def _room_entry(self, room_id: str) -> dict | None:
        with self._state_lock:
            return next((dict(r) for r in self._settings["rooms"] if r["id"] == room_id), None)

    def _room_for_sub(self, sub_id: str) -> room.RoomKey | None:
        """The subscribed room a subscription id belongs to (None once the room is closed, left or unknown)."""
        for rk in self._active_rooms():
            if room_sub_id(rk.room_id) == sub_id:
                return rk
        return None

    @property
    def channel_id(self) -> str:
        """The global room id."""
        return constants.GLOBAL_CHANNEL_ID

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        fmt = self.store.identity_format()
        with self._state_lock:
            unlocked = self._sk is not None
            running = self._pool is not None
            settings = json.loads(json.dumps(self._settings))
            decrypt_failed = self.dm_decrypt_failed
        try:
            latest = self.store.latest_seq()
        except RuntimeError:
            latest = 0
        ident = self._identity_info()
        ident.update({"exists": fmt is not None or unlocked, "format": fmt, "unlocked": unlocked,
                      "foreign": self.store.foreign_identity()})
        try:
            requests = len(self.list_requests())
        except RuntimeError:
            requests = 0
        return {"enabled": running, "running": running, "identity": ident, "relays": self.relay_health(),
                "rooms": self.list_rooms(), "dms_open": settings["dms_open"], "requests": requests,
                "dms_notify_closed": settings["dms_notify_closed"], "latest_seq": latest,
                "dropped": self.dropped, "dm_decrypt_failed": decrypt_failed, "settings": settings}

    def list_rooms(self) -> list[dict]:
        """[{id, kind, name, open, notify_closed, removable, locked, unread, mentions, owner, is_owner, read_only,
        moved_to}] in list order; never a room secret. Unread counts follow _room_counts. owner: the private room's
        owner key ("" when unknown); read_only / moved_to: the owner moved the members to that room. joined_by only
        on a room that came without a click here: "moved" (its owner moved an earlier room to it) or "synced" (joined on
        another device of this identity)."""
        with self._state_lock:
            rows = [dict(r) for r in self._settings["rooms"]]
            keys = set(self._room_keys)
            me = self._pubkey
        out = []
        for r in rows:
            unread, mentions = self._room_counts(r, r["id"] in keys)
            owner = r.get("owner") or ""
            out.append({"id": r["id"], "kind": r["kind"], "name": r["name"], "open": bool(r["open"]),
                        "notify_closed": r["notify_closed"], "removable": r["kind"] != "global",
                        "locked": r["id"] not in keys, "unread": unread, "mentions": mentions, "owner": owner,
                        "is_owner": bool(owner) and owner == me, "read_only": bool(r.get("moved_to")),
                        "moved_to": r.get("moved_to") or "", **({"joined_by": r["joined_by"]} if r.get("joined_by") else {})})
        return out

    def relay_health(self) -> list[dict]:
        with self._state_lock:
            pool = self._pool
        urls = self._pool_relays()
        live = pool.status() if pool else {}
        with self._sub_lock:
            subs = {k: dict(v) for k, v in self._sub_state.items()}
        out = []
        for url in urls:
            h = dict(live.get(url) or {"url": url, "state": "down", "connected": False, "since": 0, "reconnects": 0,
                                       "failures": 0, "last_error": "", "last_notice": "", "auth": "none"})
            mine = [v for (u, _), v in subs.items() if u == url and "parent" not in v]
            h["eose"] = bool(h["connected"] and mine and all(v["eose"] for v in mine))
            h["closed"] = next((v["closed"] for v in mine if v["closed"]), "")
            out.append(h)
        return out

    # ------------------------------------------------------------------ lifecycle
    def enable(self, passphrase: str | None = None) -> dict:
        """Turn the chat on for this session (never saved): unlock the identity when possible (read-only without one)
        and connect to the relays of the open chats."""
        self._check_open()
        fmt = self.store.identity_format()
        if self._unlocked_sk() is None and (fmt == "dpapi" or (fmt is not None and passphrase)):
            sk = self.store.load_identity(passphrase)
            if sk is not None:
                self._emit_secret(sk)
                self._set_identity(sk)
        self._join_ended(False)
        with self._state_lock:
            self._start_pool()
        return self.status()

    def disable(self) -> dict:
        self._check_open()
        self._join_ended(True)
        self._stop_pool()
        return self.status()

    def shutdown(self) -> None:
        """Stop everything: wake blocked long-polls at once, close relay connections and the store. Idempotent."""
        if self._stop.is_set():
            return
        self._stop.set()
        with self._cond:
            self._gen += 1
            self._cond.notify_all()
        self._stop_pool()
        self._tidy_identity()
        with self._state_lock:
            self._sk = None
            self._room_secrets = {}
            self._room_keys = {}
        self.store.close()

    def _start_pool(self) -> None:
        if self._pool is not None:
            return
        pool = RelayPool(subscriptions=self._subscriptions_for, signer=self._sign_auth, on_answer=self._on_answer,
                         on_unsent=self._on_unsent, expects=self._expects,
                         backoff_base=self._backoff_base, backoff_max=self._backoff_max)
        halt = threading.Event()
        with self._sub_lock:
            self._epoch += 1
            epoch = self._epoch
            self._clear_subs()
        disp = threading.Thread(target=self._dispatch_loop, args=(pool, halt, epoch), name="chat-dispatch",
                                daemon=True)
        syncer = threading.Thread(target=self._sync_loop, args=(halt,), name="chat-sync", daemon=True)
        self._pool, self._dispatcher, self._dispatch_halt, self._pool_epoch = pool, disp, halt, epoch
        self._sync_thread = syncer
        disp.start()
        syncer.start()
        pool.set_relays(self._pool_relays())

    def _stop_pool(self) -> None:
        with self._state_lock:
            pool, disp, halt, epoch = self._pool, self._dispatcher, self._dispatch_halt, self._pool_epoch
            syncer = self._sync_thread
            self._pool = self._dispatcher = self._dispatch_halt = self._sync_thread = None
        if halt is not None:
            halt.set()
        if pool is not None:
            pool.stop(3.0)
        if disp is not None:
            disp.join(3.0)
        if syncer is not None:
            syncer.join(3.0)
        self._hook("pool-stopped")
        with self._sub_lock:
            if self._epoch == epoch:        # a pool enable() started meanwhile keeps its subscription state
                self._clear_subs()
                self._discovery.clear()
                self._discovery_authors.clear()

    def _resubscribe(self) -> None:
        """After the chat list or the relays changed: connect to (or drop) relays, then CLOSE and re-send every REQ."""
        with self._state_lock:
            pool = self._pool
        if pool is not None:
            pool.set_relays(self._pool_relays())
            pool.refresh_subscriptions()
        self._notify()

    # ------------------------------------------------------------------ relay callbacks
    def _sign_auth(self, relay_url: str, challenge: str):
        with self._state_lock:
            sk = self._sk
        if sk is None:
            return None
        return events.build_auth_event(sk, relay_url, challenge)

    def _subscriptions_for(self, relay_url: str) -> list:
        return self._build_subscriptions(relay_url)

    def _cursor(self, relay_url: str, sub_id: str):
        try:
            return self.store.get_cursor(relay_url, sub_id)
        except RuntimeError:
            return None

    def _build_subscriptions(self, relay_url: str) -> list:
        """[(sub_id, [filters])] sent on every (re)connect, for subscribed chats only. Each subscribed room (outer kind-42 wraps
        tagged with its id only; deletions travel inside them) resumes RESUME_OVERLAP_SEC before the relay's cursor;
        subscribed private messages DM_RESUME_OVERLAP_SEC before it (gift wraps are dated up to two days back). A relay that
        is only a DM inbox carries no room subscription; nothing private is asked for while the key is locked."""
        dms = self._dms_active()
        with self._state_lock:
            pubkey = self._pubkey
            inbox_only = relay_url in self._settings["dm_relays"] and relay_url not in self._settings["relays"]
        subs = []
        if not inbox_only:
            for rk in self._active_rooms():
                sub_id = room_sub_id(rk.room_id)
                last = self._cursor(relay_url, sub_id)
                wraps = {"kinds": [constants.KIND_CHANNEL_MESSAGE], "#e": [rk.room_id], "limit": constants.REQ_LIMIT}
                if last is not None:
                    wraps["since"] = max(0, last - constants.RESUME_OVERLAP_SEC)
                subs.append((sub_id, [wraps]))
        if pubkey and dms:
            last = self._cursor(relay_url, DM_SUB)
            wraps = {"kinds": [constants.KIND_GIFT_WRAP], "#p": [pubkey], "limit": constants.REQ_LIMIT}
            if last is not None:
                wraps["since"] = max(0, last - constants.DM_RESUME_OVERLAP_SEC)
            subs.append((DM_SUB, [wraps]))
            subs.append((DM_RELAYS_SUB, [{"kinds": [constants.KIND_DM_RELAYS], "authors": [pubkey], "limit": 5}]))
        return subs

    # ------------------------------------------------------------------ inbound
    def _dispatch_loop(self, pool: RelayPool, halt: threading.Event, epoch: int = 0) -> None:
        looked = time.monotonic()
        while not (halt.is_set() or self._stop.is_set()):
            item = pool.recv(0.2)
            if item is None or time.monotonic() - looked >= 1.0:
                looked = time.monotonic()
                self._late_pages()
            if item is None:
                continue
            try:
                self._on_message(*item, epoch=epoch)
            except RuntimeError:
                if self._stop.is_set():
                    return
                self.errors += 1
            except Exception as e:
                self.errors += 1
                if isinstance(e, (sqlite3.Error, OSError)) and item[1][0] == "EVENT" and len(item[1]) > 1:
                    self._hold_cursor(item[0], item[1][1])      # not stored (disk full, file in use): read it again

    def _on_message(self, relay_url: str, msg: list, size: int, epoch: int | None = None) -> None:
        if epoch is not None and epoch != self._epoch:
            return                              # a frame of a pool stopped since: its subscriptions are gone
        typ = msg[0]
        if typ == "_CONNECTED":
            sub_ids = msg[1] if len(msg) > 1 and isinstance(msg[1], list) else []
            gaps = self.store.gaps(relay_url, sub_ids)
            with self._sub_lock:
                if epoch is not None and epoch != self._epoch:
                    return
                self._reset_subs(relay_url, sub_ids, msg[2] if len(msg) > 2 and isinstance(msg[2], dict) else {}, gaps)
        elif typ == "_ASKED_AGAIN":
            gaps = self.store.gaps(relay_url, [msg[1]])
            with self._sub_lock:
                if epoch is not None and epoch != self._epoch:
                    return
                self._restart_sub(relay_url, msg[1], gaps)
            self._next_page(relay_url)
        elif typ == "EVENT":
            if len(msg) >= 3 and isinstance(msg[1], str):
                self._ingest(relay_url, msg[1], msg[2], size)
            else:
                self.dropped += 1
        elif typ == "EOSE":
            if len(msg) >= 2 and isinstance(msg[1], str) and not self._answer_ended(relay_url, msg[1]):
                self._discovery_answered(relay_url, msg[1])
        elif typ == "OK":
            if len(msg) >= 3 and is_hex64(msg[1]) and isinstance(msg[2], bool):
                self.store.record_ack(msg[1], relay_url, msg[2], msg[3] if len(msg) > 3 else "")
        elif typ == "CLOSED":
            if not self._answer_ended(relay_url, msg[1], str(msg[2]) if len(msg) > 2 else "closed"):
                self._discovery_answered(relay_url, msg[1])

    def _discovery_answered(self, relay_url: str, sub_id) -> None:
        with self._sub_lock:
            waiting = self._discovery.get(sub_id)
            if waiting is None or relay_url not in waiting:
                return
            waiting.discard(relay_url)
        self._notify()

    def _history_of(self, scope: str, peer: str) -> str:
        return self.history_state(room_sub_id(peer) if scope == "room" else DM_SUB)

    def _room_live(self, room_id: str) -> bool:
        """The room is still listed, subscribed and keyed (checked again right before its data is written)."""
        with self._state_lock:
            entry = next((r for r in self._settings["rooms"] if r["id"] == room_id), None)
            return entry is not None and self._active(entry) and room_id in self._room_keys

    def _sub_live(self, sub_id: str) -> bool:
        if sub_id == ROOM_SUB or sub_id.startswith(ROOM_SUB_PREFIX):
            return self._room_for_sub(sub_id) is not None
        if sub_id in (DM_SUB, DM_RELAYS_SUB):
            return self._dms_active()
        return False

    def _worth_checking(self, sub_id: str, ev: dict, size: int) -> bool:
        """The cheap checks of a live message, before its signature is looked at (door.py): how many a second, and for a room
        size and proof of work. Refused ones are not remembered: the genuine event may come again later."""
        if sub_id == DM_SUB:
            if not self._dm_pre_decrypt.allow("dm", DM_SUB):
                self.pre_decrypt_dropped += 1
                return False
            return True
        rk = self._room_for_sub(sub_id)
        if rk is None:
            return True
        if size > constants.ROOM_MAX_OUTER_BYTES:
            return False
        if not self._room_pre_decrypt.allow("room", rk.room_id):
            self.pre_decrypt_dropped += 1
            return False
        return self._has_pow(rk, ev)

    def _has_pow(self, rk: room.RoomKey, ev: dict) -> bool:
        with self._state_lock:
            pow_min = self._settings["pow_min"]
        if rk.room_id == constants.GLOBAL_CHANNEL_ID:
            pow_min = max(pow_min, constants.GLOBAL_POW_BITS)
        return pow_min <= 0 or moderation.check_pow(ev, pow_min)

    def _ingest(self, relay_url: str, sub_id: str, ev, size: int) -> None:
        adm = self._admit(relay_url, sub_id, ev, size)
        if adm is None:
            return
        sub_id = adm.sub
        if adm.copy:
            self._came_back(relay_url, ev["id"])
            if adm.taken_at is not None:
                self._track(relay_url, sub_id, adm.taken_at)
            return
        if sub_id == ROOM_SUB or sub_id.startswith(ROOM_SUB_PREFIX):
            rk = self._room_for_sub(sub_id)
            if rk is None:              # a room closed or left since the REQ: nothing of it is read
                self.dropped += 1
                return
            self._ingest_room(relay_url, ev, size, rk, adm)
            return
        if sub_id in (DM_SUB, DM_RELAYS_SUB) and not self._dms_active():
            self.dropped += 1           # direct messages closed (without notifications) since the REQ
            return
        ok, _why = events.validate_event(ev, raw_bytes_len=size or None, verify_sig=False)
        if not ok:
            self.dropped += 1
            return
        accepted = self._handle_event(sub_id, ev, adm)
        if accepted is None:            # not final (locked key, chat closed meanwhile, wrong subscription): forgotten
            self.dropped += 1
            return
        self._remember(ev["id"], ev["created_at"] if accepted else None, ev["sig"])
        if accepted:
            self._track(relay_url, sub_id, ev["created_at"])
        else:
            self.dropped += 1

    def _ingest_room(self, relay_url: str, ev: dict, size: int, rk: room.RoomKey, adm: Admitted) -> None:
        """One outer room wrap that came through the door: size, proof of work, unwrap (decrypt, inner validation, same room,
        close in time), inner de-duplication, per-author flood cap, dispatch."""
        sub_id = adm.sub
        if size > constants.ROOM_MAX_OUTER_BYTES or not self._has_pow(rk, ev):
            self.dropped += 1
            return
        try:
            res = room.unwrap_room_event(rk, ev, raw_bytes_len=size or None, genuine=True)
        except room.RoomDecryptError:
            self._remember(ev["id"], None, ev["sig"])   # a replay is skipped cheaply
            self.dropped += 1
            return
        except room.RoomInvalidError:
            self.dropped += 1
            return
        inner = res["inner"]
        if self._seen(inner["id"]) or self.store.get_event(inner["id"]) is not None:
            self._came_back(relay_url, ev["id"], inner["id"])
            self._remember(ev["id"], ev["created_at"], ev["sig"])   # a re-wrapped copy: no flood charge, nothing new
            self._track(relay_url, sub_id, ev["created_at"])
            return
        kind = inner["kind"]
        if adm.live and not self._flood.allow("room", inner["pubkey"]):
            if not self._look_again(adm):
                self._remember(ev["id"], None, ev["sig"])
            self.dropped += 1
            return
        if kind == constants.KIND_CHANNEL_MESSAGE:
            accepted = self._on_room_message(inner, rk, res["outer_id"], res["outer_pubkey"], res["reply_to"])
        elif kind == constants.KIND_ROOM_META:
            accepted = self._on_room_meta(inner, rk)
        else:
            accepted = self._on_deletion(inner, rk, res["outer_id"], res["outer_pubkey"])
        if accepted is None:            # the room was closed or left meanwhile: nothing stored, nothing remembered
            self.dropped += 1
            return
        self._remember(ev["id"], ev["created_at"] if accepted else None, ev["sig"])
        if accepted:
            self._remember(inner["id"], None)
            self._track(relay_url, sub_id, ev["created_at"])
        else:
            self.dropped += 1

    def _handle_event(self, sub_id: str, ev: dict, adm: Admitted) -> bool | None:
        """A validated event not seen before. -> True when it belongs to the subscription (stored or applied), False
        when refused for good, None when not final (not remembered: the genuine copy may come on its subscription)."""
        if ev["kind"] == constants.KIND_DM_RELAYS:
            return self._on_dm_relays(ev) if self._dm_relays_wanted(sub_id, ev["pubkey"]) else None
        if sub_id == DM_SUB and ev["kind"] == constants.KIND_GIFT_WRAP:
            return self._on_gift_wrap(ev, adm.live, adm)
        return None                          # cleartext room and deletion kinds, profiles and lists are never honoured

    def _dm_relays_wanted(self, sub_id: str, author: str) -> bool:
        """kind 10050 only where it was asked for: the owner's own list while direct messages are subscribed, or an
        inbox lookup for that author."""
        if sub_id == DM_RELAYS_SUB:
            with self._state_lock:
                own = self._pubkey
            return bool(own) and author == own and self._dms_active()
        if sub_id.startswith(DISCOVERY_PREFIX):
            with self._sub_lock:
                return sub_id in self._discovery and self._discovery_authors.get(sub_id) == author
        return False

    # ------------------------------------------------------------------ built-in slur filter (blocklist.py)
    def _blocked(self, ev: dict) -> bool:
        """A message of another user carrying a blocked slur: dropped on arrival. The owner's own are never filtered."""
        with self._state_lock:
            me = self._pubkey
        return ev.get("pubkey") != me and blocklist.is_blocked_event(ev)

    def _purge_blocked(self, me: str) -> None:
        """Once per blocklist version, with the owner's key known: forget stored messages of others that the filter
        now drops, and display names it refuses. Never creates chat.db."""
        try:
            self.store.purge_blocked(me, blocklist.VERSION, blocklist.is_blocked_event, blocklist.is_blocked)
        except (RuntimeError, OSError, ValueError, sqlite3.Error):
            pass

    # ------------------------------------------------------------------ local mutes (never published)
    def _mutes(self) -> list:
        try:
            return self.store.list_mutes(moderation.MUTE_SOURCE)
        except RuntimeError:
            return []

    def _visible(self, rows: list) -> list:
        mutes = self._mutes()
        if not mutes:
            return rows
        return [r for r in rows if not moderation.is_event_muted(r, mutes)]

    @staticmethod
    def _clean_mute(target_type: str, target) -> str:
        if target_type in ("pubkey", "event"):
            if not is_hex64(target):
                raise ValueError(f"{target_type} must be 64 lowercase hex characters")
            return target
        if target_type == "word":
            w = moderation.clean_word(target)
            if not w:
                raise ValueError(f"word must be 1 to {moderation.MAX_WORD_CHARS} characters")
            return w
        raise ValueError("target_type must be pubkey, event or word")

    def _unlocked_sk(self):
        with self._state_lock:
            return self._sk

    def add_mute(self, target_type: str, target: str, reason: str = "") -> list[dict]:
        """Add one of the owner's mutes (pubkey, event or word). Local only: nothing is published."""
        self._check_open()
        target = self._clean_mute(target_type, target)
        reason = reason[:256] if isinstance(reason, str) else ""
        self.store.set_mute(moderation.MUTE_SOURCE, target_type, target, reason)
        self._sync_touch(f"mute:{target_type}:{target}")
        self._notify()
        return self.store.list_mutes(moderation.MUTE_SOURCE)

    def remove_mute(self, target_type: str, target: str) -> list[dict]:
        """Remove one of the owner's mutes. Local only: nothing is published."""
        self._check_open()
        target = self._clean_mute(target_type, target)
        self.store.remove_mute(moderation.MUTE_SOURCE, target_type, target)
        self._sync_touch(f"mute:{target_type}:{target}", deleted=True)
        self._notify()
        return self.store.list_mutes(moderation.MUTE_SOURCE)

    def _learn_name(self, pubkey: str, tags, created_at: int) -> None:
        """Keep the newest display name an author signed into a room event or sealed into a DM rumor."""
        name = next((clean_profile_name(t[1]) for t in tags or []
                     if isinstance(t, list) and len(t) >= 2 and t[0] == "name"), "")
        if not name or blocklist.is_blocked(name):
            return
        with self._state_lock:
            if pubkey == self._pubkey:
                return
        if self.store.upsert_profile(pubkey, name, "", created_at):
            self._shows_name(pubkey, name)
            self._notify()

    def _on_gift_wrap(self, ev: dict, live: bool = True, adm: Admitted | None = None) -> bool | None:
        """Open a gift wrap. Undecryptable: counted in memory only (no row, no log); True, so its id is remembered and a
        replay is not counted twice. Invalid or spoofed: dropped. A rumor already seen is not charged to the flood
        limiter, which is keyed on the seal author (the one-time wrap key says nothing about the sender)."""
        with self._state_lock:
            sk = self._sk
        if sk is None:
            return None                         # not final: the same wrap is read once the key is unlocked
        try:
            res = dm.unwrap_dm(sk, ev, kinds=(constants.KIND_DM, constants.KIND_SYNC))
        except dm.DMDecryptError:
            with self._state_lock:
                self.dm_decrypt_failed += 1
            return True
        except dm.DMInvalidError:
            return False
        rumor = res["rumor"]
        if self._seen(rumor["id"]) or self.store.get_event(rumor["id"]) is not None:
            return True
        if rumor["kind"] == constants.KIND_SYNC:
            return self._on_sync_rumor(sk, res)
        if live and not self._flood.allow("dm", res["seal_pubkey"]):
            return None if adm is not None and self._look_again(adm) else False
        self._hook("dm")
        with self._write_lock:
            if not self._dms_active():          # direct messages closed meanwhile
                return None
            self._hook("dm-locked")
            if self._blocked(rumor):            # taken in like any other message, but never stored or shown
                seq = None
            else:
                seq = self._file_dm(rumor, res["peer"], res["reply_to"])
        self._remember(rumor["id"], None)
        rotate = self._rotate_tag(rumor)
        if rotate is not None:
            self._on_room_rotate(rumor["pubkey"], *rotate)
        if seq:
            self._notify()
        return True

    @staticmethod
    def _dm_control(ev: dict):
        """("edit" | "unsend", target id) when a DM rumor edits or unsends another message, else None."""
        for t in ev.get("tags") or []:
            if isinstance(t, list) and len(t) >= 2 and t[0] in constants.DM_CONTROL_TAGS and is_hex64(t[1]):
                return ("edit" if t[0] == "lt-edit" else "unsend"), t[1]
        return None

    def _is_contact(self, pubkey: str) -> bool:
        return bool(self.store.get_contacts([pubkey]))

    def _pubkey_muted(self, pubkey: str) -> bool:
        return any(m.get("target_type") == "pubkey" and m.get("target") == pubkey for m in self._mutes())

    def _dm_scope_for(self, rumor: dict) -> str | None:
        """Where a DM of another user goes: "dm" (inbox), "dmreq" (message request) or None (dropped)."""
        author = rumor["pubkey"]
        if self._is_contact(author) or self.store.has_dm_thread(author):
            return "dm"
        if self._pubkey_muted(author):          # blocked or muted: dropped, even with a valid hello
            return None
        hello = next((t[1] for t in rumor["tags"] if len(t) >= 2 and t[0] == constants.HELLO_TAG), None)
        with self._state_lock:
            sk, epoch, mode = self._sk, self._settings["card_epoch"], self._settings["dm_strangers"]
        if hello and sk is not None and card.intro_matches(sk, epoch, hello):
            self._add_hello_contact(author, rumor)
            return "dm"
        if mode == "drop":
            return None
        if mode == "allow":
            return "dm"
        try:
            ignored = int(self.store.get_meta(REQUEST_IGNORED_KEY + author, 0) or 0)
        except (TypeError, ValueError):
            ignored = 0
        return None if rumor["created_at"] <= ignored else "dmreq"

    def _free_nickname(self, pubkey: str, name: str) -> str:
        """name, or name + " · " + 4 hex characters when it would read like a saved contact's or the owner's name (a
        self-chosen name never impersonates someone already in the contact list)."""
        name = clean_profile_name(name) or ("npub " + pubkey[:8])
        if self._reads_like_known(pubkey, name):
            name = f"{name[:MAX_NAME_CHARS - 7]} · {pubkey[:4]}"
        return name

    def _add_hello_contact(self, pubkey: str, rumor: dict) -> None:
        """A valid hello: the sender becomes a contact (origin "hello") unless already one; a pending request of
        theirs moves to the inbox."""
        self.store.promote_request(pubkey)
        if self._is_contact(pubkey):
            return
        given = next((t[1] for t in rumor["tags"] if len(t) >= 2 and t[0] == "name"), "")
        if blocklist.is_blocked(given):
            given = ""
        self.store.upsert_contact(pubkey, self._free_nickname(pubkey, given), "", origin="hello")
        self._sync_touch("contact:" + pubkey)

    def _file_dm(self, rumor: dict, peer: str, reply_to) -> int | None:
        """Store an unwrapped DM rumor (caller holds the write lock): inbox, request or control row. -> seq or None."""
        with self._state_lock:
            me = self._pubkey
        author = rumor["pubkey"]
        if author == me:                        # the owner's own message (another device): the thread is in the inbox
            self.store.promote_request(peer)
            scope = "dm"
        else:
            scope = self._dm_scope_for(rumor)
            if scope is None:
                return None
        ctl = self._dm_control(rumor)
        if ctl is not None:
            if scope != "dm":                   # a requester's edit or unsend: applied, never stored (cannot fill the store)
                self.store.apply_dm_control(ctl[0], ctl[1], author, peer, rumor["content"], rumor["created_at"])
                return None
            seq = self.store.insert_event(rumor, scope="dmctl", peer=peer)
            if seq:
                self.store.apply_dm_control(ctl[0], ctl[1], author, peer, rumor["content"], rumor["created_at"])
            return seq
        self._learn_name(author, rumor["tags"], rumor["created_at"])
        seq = self.store.insert_event(rumor, scope=scope, peer=peer, reply_to=reply_to)
        if seq:
            for c in self.store.pending_dm_controls(rumor["id"], author, peer):   # an edit that came first
                got = self._dm_control(c)
                if got is not None and got[1] == rumor["id"]:
                    self.store.apply_dm_control(got[0], rumor["id"], author, peer, c["content"], c["created_at"])
            if scope == "dmreq":
                self.store.trim_requests(constants.MAX_REQUEST_THREADS, constants.MAX_REQUEST_MESSAGES)
        return seq

    def _on_dm_relays(self, ev: dict) -> bool:
        """kind 10050: keep the newest inbox relay list per author (meta dm_relays:<pubkey>)."""
        urls = []
        for t in ev["tags"]:
            if len(t) >= 2 and t[0] == "relay":
                try:
                    u = events.validate_relay_url(t[1])
                except ValueError:
                    continue
                if u not in urls:
                    urls.append(u)
            if len(urls) >= constants.MAX_DM_RELAYS:
                break
        key = f"dm_relays:{ev['pubkey']}"
        old = self._load_dm_relays(ev["pubkey"])
        if old is not None and old["updated_at"] >= ev["created_at"]:
            return True
        self.store.set_meta(key, json.dumps({"relays": urls, "updated_at": ev["created_at"]}, separators=(",", ":")))
        with self._state_lock:
            self._dm_relay_misses.pop(ev["pubkey"], None)
        self._notify()
        return True

    def _load_dm_relays(self, pubkey: str):
        try:
            raw = self.store.get_meta(f"dm_relays:{pubkey}")
        except RuntimeError:
            return None
        if not raw:
            return None
        try:
            data = json.loads(raw)
            relays = [u for u in data["relays"] if isinstance(u, str)]
            return {"relays": relays[:constants.MAX_DM_RELAYS], "updated_at": int(data["updated_at"])}
        except (ValueError, TypeError, KeyError):
            return None

    def _on_room_message(self, ev: dict, rk: room.RoomKey, outer_id: str = "", outer_pubkey: str = "",
                         reply_to=None) -> bool:
        """An unwrapped inner kind 42 of a subscribed room (its root was checked by room.unwrap_room_event). None when
        the room was closed or left meanwhile."""
        self._hook("room", rk.room_id)
        with self._write_lock:
            if not self._room_live(rk.room_id):
                return None
            self._hook("room-locked", rk.room_id)
            if self._blocked(ev):               # taken in like any other message, but never stored or shown
                return True
            self._learn_name(ev["pubkey"], ev["tags"], ev["created_at"])
            inserted = self.store.insert_event(ev, scope="room", peer=rk.room_id, reply_to=reply_to,
                                               outer_id=outer_id, outer_pubkey=outer_pubkey)
        if inserted:
            self._notify()
        return True

    def _on_deletion(self, ev: dict, rk: room.RoomKey, outer_id: str = "", outer_pubkey: str = "") -> bool:
        """An unwrapped inner kind 5: marks the author's own targets deleted (the room root e tag is not a target).
        None when the room was closed or left meanwhile."""
        self._hook("room", rk.room_id)
        with self._write_lock:
            if not self._room_live(rk.room_id):
                return None
            affected = []
            for t in ev["tags"]:
                if len(t) >= 2 and t[0] == "e" and is_hex64(t[1]) and not (len(t) >= 4 and t[3] == "root"):
                    affected += self.store.mark_deleted(t[1], ev["pubkey"])
            in_room = any(scope == "room" and peer == rk.room_id for scope, peer in affected)
            self.store.insert_event(ev, scope="room" if in_room else "deletion", peer=rk.room_id if in_room else "",
                                    outer_id=outer_id, outer_pubkey=outer_pubkey)
        if affected:
            self._notify()
        return True

    # ------------------------------------------------------------------ long-poll
    def wait_for_events(self, cursor: int = 0, wait_sec: float = 0.0, scope: str = "all", peer: str = "",
                        limit: int = 200) -> dict:
        """Rows with seq > cursor; when there are none, wait up to wait_sec (max 60) for new ones."""
        try:
            cursor = max(0, int(cursor))
            wait = max(0.0, min(float(wait_sec), MAX_WAIT_SEC))
            limit = max(1, min(int(limit), 1000))
        except (TypeError, ValueError):
            raise ValueError("invalid poll arguments") from None
        deadline = time.monotonic() + wait
        while True:
            with self._cond:
                gen = self._gen
            if self._stop.is_set():
                return self._poll_result([], cursor)
            try:
                top = self.store.latest_seq()
                rows = self.store.query_events(cursor, scope, peer, limit)
            except RuntimeError:            # store closed by shutdown
                return self._poll_result([], cursor)
            last = rows[-1]["seq"] if rows else 0
            visible = self._visible(rows)
            self._note_shown(rows, visible)
            self._note_handed(scope, peer, cursor, last if len(rows) >= limit else max(top, last))
            if rows:
                cursor = last                # past hidden rows too, so a poller never spins on a muted row
                if visible:
                    return self._poll_result(visible, cursor)
                continue
            with self._cond:
                while self._gen == gen and not self._stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return self._poll_result([], cursor)
                    self._cond.wait(remaining)

    def _poll_result(self, rows: list, cursor: int) -> dict:
        profiles = {}
        if rows:
            try:
                profiles = self.store.get_profiles({r["pubkey"] for r in rows})
            except RuntimeError:
                profiles = {}
        return {"events": rows, "cursor": max(cursor, rows[-1]["seq"]) if rows else cursor, "profiles": profiles}

    # ------------------------------------------------------------------ identity
    def _parse_secret(self, secret, passphrase, much_memory: bool = False) -> tuple[bytes, int]:
        if not isinstance(secret, str):
            raise ValueError("invalid secret key")
        s = secret.strip()
        low = s.lower()
        try:
            if low.startswith("nsec1"):
                hrp, sk = crypto.nip19_decode(s)
                if hrp != "nsec":
                    raise ValueError
                sec = 0
            elif low.startswith("ncryptsec1"):
                if not passphrase:
                    raise ValueError
                sk, sec = crypto.nip49_decrypt(s, passphrase, much_memory=much_memory)
            elif _HEX64_ANYCASE.fullmatch(s):
                sk = bytes.fromhex(s)
                sec = 0
            else:
                raise ValueError
            crypto.get_public_key(sk)
        except crypto.NeedsMemory:
            raise
        except (ValueError, TypeError):
            raise ValueError("invalid secret key or passphrase") from None
        return sk, sec

    def _store_new_identity(self, sk: bytes, passphrase, replace: bool, *, key_security: int = 1,
                            expect: str | None = None, rooms_lost: bool = False) -> dict:
        """Save a new or imported identity. The order keeps one rule: until the new identity is saved, everything of the
        present one stays; the file of its rooms goes only once the new identity and its own room file were read back
        from disk. A refusal (ValueError, OSError) means nothing was changed. What is replaced is what was here when this began;
        expect: its public key, or its closed_file_name(). rooms_lost: a room file that the lost key sealed is set aside."""
        self._check_open()
        store = self.store
        crypto.get_public_key(sk)               # validates the key
        seen = store.identity_mark()
        with self._write_lock, store.lock():    # one change at a time, in every window and program on this folder
            if not replace:
                if store.identity_format() is not None:
                    raise IdentityExists()
                if store.foreign_identity():
                    raise ForeignIdentity()
            store.check_passphrase(passphrase)
            with self._state_lock:
                old, before = self._sk, self._pubkey
            if (store.identity_changed() or store.identity_mark() != seen
                    or (expect and expect != (store.closed_file_name() if expect.startswith(CLOSED_FILE) else before))):
                raise IdentityChanged()
            lost = rooms_lost and old is None and store.room_secrets_sealed_by_identity() and not self._rooms_open_with(sk)
            kept = None if lost else self._rooms_to_carry(old, sk)
            self._emit_secret(sk)
            present = store.identity_mark()
            try:
                if kept is not None:            # readable under the new identity before that is saved
                    store.stage_room_secrets(kept, sk)
                store.save_identity(sk, passphrase, create_only=not replace)
            except Exception as e:
                if store.identity_mark() == present:
                    store.unstage_room_secrets(sk)
                    if isinstance(e, FileExistsError):
                        raise IdentityExists() from None
                    raise
                # the new identity took its place before the error: go on with what is on disk
            with self._state_lock:              # saved: memory follows at once, whatever happens to the rest
                self._sk, self._pubkey, self._late_security = bytes(sk), crypto.get_public_key(sk).hex(), key_security
                if kept is not None:
                    self._room_secrets, self._secrets_state = dict(kept), "ok"
                    self._rebuild_room_keys()
            try:
                if kept is not None:
                    store.promote_room_secrets(sk)
                    store.drop_replaced_rooms()
                if lost:
                    store.set_rooms_aside()
            except Exception:  # noqa: BLE001
                self.errors += 1                # the waiting file is read, and moved, the next time (_tidy_identity)
            try:
                self._identity_ready(before)
            except Exception:  # noqa: BLE001
                self.errors += 1                # the identity is saved and in use: no longer a failed change
        return self._identity_info()

    def _rooms_to_carry(self, old: bytes | None, new: bytes) -> dict | None:
        """The private room secrets that must follow the identity, as they are on disk (another window may have added
        some); None when none depend on it, or when they open with neither key and stay as they are. The present
        identity's own file is in place afterwards, so that a new staged one never takes its place."""
        store = self.store
        if not store.room_secrets_sealed_by_identity():
            return None
        if old is None:
            if self._rooms_open_with(new):      # the same key comes back: its rooms are readable as they are
                return None
            raise ValueError("unlock the identity first: private room secrets are sealed under it")
        try:
            kept = store.read_room_secrets(old)
            store.promote_room_secrets(old)
        except OSError:
            raise RoomFileBusy() from None
        except ValueError:
            with self._state_lock:
                if self._secrets_state == "ok" and self._room_secrets:
                    raise RoomSecretsUnreadable() from None      # damaged while in use: memory holds the only good copy
            return None
        return kept

    def generate_identity(self, passphrase: str | None = None, *, replace: bool = False, expect: str | None = None) -> dict:
        return self._store_new_identity(crypto.generate_secret_key(), passphrase, replace, key_security=1, expect=expect)

    def import_identity(self, secret: str, passphrase: str | None = None, *, replace: bool = False, expect: str | None = None,
                        much_memory: bool = False) -> dict:
        """nsec, 64 hex characters, or ncryptsec (decrypted with passphrase; much_memory: crypto.nip49_decrypt). Stored like a
        generated key. expect: see _store_new_identity."""
        sk, sec = self._parse_secret(secret, passphrase, much_memory)
        return self._store_new_identity(sk, passphrase, replace, key_security=sec, expect=expect)

    def unlock_identity(self, passphrase: str | None) -> dict:
        self._check_open()
        sk = self.store.load_identity(passphrase)
        if sk is None:
            raise ForeignIdentity() if self.store.foreign_identity() else ValueError("no identity")
        self._emit_secret(sk)
        self._set_identity(sk)
        return self._identity_info()

    def export_identity(self, passphrase: str) -> dict:
        """The unlocked key as a NIP-49 ncryptsec encrypted with passphrase (never in plain text)."""
        if not isinstance(passphrase, str) or len(passphrase) < 8:
            raise ValueError("passphrase must be at least 8 characters")
        sk = self._require_sk()
        with self._state_lock:
            late = self._late_security
        sec_raw = late if late is not None else self.store.get_meta("key_security", "1")
        sec = int(sec_raw) if str(sec_raw) in ("0", "1", "2") else 1
        return {"ncryptsec": crypto.nip49_encrypt(sk, passphrase, key_security=sec), **self._identity_info()}

    # ------------------------------------------------------------------ outbound
    def _publish(self, ev: dict, before=None) -> dict:
        with self._state_lock:
            pool = self._pool
        if pool is None:
            return {}
        res = pool.publish(ev, timeout=constants.PUBLISH_WAIT_SEC, before=before)
        for url, st in res.items():
            if st["status"] != "pending":
                try:
                    self.store.record_ack(ev["id"], url, st["status"] == "ok", st["message"])
                except RuntimeError:
                    pass
        return res

    @staticmethod
    def check_name(name) -> str:
        """A display name as it is saved; ValueError when it cannot be one."""
        if not isinstance(name, str):
            raise ValueError("name must be text")
        if len(name.strip()) > MAX_NAME_CHARS:
            raise ValueError(f"name up to {MAX_NAME_CHARS} characters")
        return clean_profile_name(name)

    def update_profile(self, name: str) -> dict:
        """Set the owner's display name. Local: nothing is published; the name rides inside each message sent."""
        self._check_open()
        clean = self.check_name(name)
        self._require_sk()
        with self._state_lock:
            me = self._pubkey
        self.store.set_own_profile_name(me, clean)
        self._notify()
        return {"pubkey": me, "name": clean}

    def my_name(self) -> str:
        with self._state_lock:
            me = self._pubkey
        if not me:
            return ""
        try:
            return (self.store.get_profiles([me]).get(me) or {}).get("name", "")
        except RuntimeError:
            return ""

    def _name_tags(self) -> list:
        name = self.my_name()
        return [["name", name]] if name else []

    @staticmethod
    def _mention_tags(mentions, tagged) -> list:
        """["p", pubkey, ""] for each mentioned key (at most MAX_MENTIONS, deduplicated) not already in tagged."""
        if mentions is None:
            return []
        if not isinstance(mentions, (list, tuple)) or len(mentions) > MAX_MENTIONS or not all(
                is_hex64(m) for m in mentions):
            raise ValueError(f"mentions must be up to {MAX_MENTIONS} public keys of 64 lowercase hex characters")
        seen = set(tagged)
        out = []
        for m in mentions:
            if m not in seen:
                seen.add(m)
                out.append(["p", m, ""])
        return out

    def _sendable_room(self, room_id: str | None) -> room.RoomKey:
        """The key of an open room to post in (default: the global room)."""
        rid = constants.GLOBAL_CHANNEL_ID if room_id is None else room_id
        if not is_hex64(rid):
            raise ValueError("room_id must be 64 lowercase hex characters")
        entry = self._room_entry(rid)
        if entry is None:
            raise ValueError("unknown room")
        if entry.get("moved_to"):
            raise ValueError("room is read-only: its owner moved it to a new room")
        if not entry["open"]:
            raise ValueError("room is closed")
        rk = self.room_key(rid)
        if rk is None:
            raise ValueError("room is locked: unlock the identity")
        return rk

    def send_room_message(self, content: str, reply_to: str | None = None, extra_tags=None, pow_bits: int = 0,
                          mentions=None, *, room_id: str | None = None, client_id: str | None = None,
                          identity: str | None = None) -> dict:
        """Sign the inner kind 42 (carrying the owner's name), wrap it for the room (default: the global room) and
        publish the wrap. client_id, identity: see outbox.py; with a client_id a message written while no relay is
        connected is kept as "waiting". -> {event (inner), outer, seq, relays, send: its state}."""
        self._check_open()
        sk, me = self._signer(identity)
        with self._state_lock:
            if self._pool is None:
                raise ValueError("chat is not enabled")
        rk = self._sendable_room(room_id)
        online = self._online()
        if client_id is None and not online:
            raise ConnectionError("Disconnected from all relays")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty message")
        content_digest = digest(content, reply_to, extra_tags, mentions)
        with self._one_send(client_id):
            what = (client_id, me, "room", rk.room_id, content_digest)
            known = self._known_send(*what)
            if known is not None:
                return self._send_again(known)
            if online:
                self._post_pending_meta(rk)
            while True:
                ev, outer = self._build_room_message(sk, rk, content, reply_to, extra_tags, pow_bits, mentions)
                try:
                    seq = self._file_send(client_id, ev, outer, content_digest, [outer], scope="room", peer=rk.room_id,
                                          reply_to=reply_to, outer_id=outer["id"], outer_pubkey=outer["pubkey"])
                    break
                except sqlite3.IntegrityError:      # another program on this folder was first
                    got = self._other_was_first(*what)
                    if got is not None:
                        return got
            self._remember(ev["id"], None)          # only the outer one is sent, so only that moves a relay's place
            self._remember(outer["id"], outer["created_at"], outer["sig"])
            self._notify()
            acks = self._hand_out("room", rk.room_id, [outer]) if online else {}
            self._record_acks(ev["id"], acks)
            return {"event": ev, "outer": outer, "seq": seq, "relays": acks, "send": self.send_state(event_id=ev["id"])}

    def _build_room_message(self, sk: bytes, rk: room.RoomKey, content: str, reply_to, extra_tags, pow_bits: int,
                            mentions) -> tuple[dict, dict]:
        """(signed inner event, its wrap) of a new room message; nothing is stored or sent."""
        try:
            size = len(content.encode("utf-8"))
        except UnicodeEncodeError:
            raise ValueError("message is not valid text") from None
        if size > constants.MAX_CONTENT_BYTES:
            raise ValueError(f"message longer than {constants.MAX_CONTENT_BYTES} bytes")
        tags = []
        if extra_tags is not None:
            if not isinstance(extra_tags, list) or not all(
                    isinstance(t, list) and t and all(isinstance(x, str) for x in t) for t in extra_tags):
                raise ValueError("extra tags must be lists of strings")
            if any(t[0] == "client" for t in extra_tags):
                raise ValueError("client tags are not allowed")
            tags = [list(t) for t in extra_tags if t[0] != "name"]
        reply_pubkey = None
        if reply_to is not None:
            if not is_hex64(reply_to):
                raise ValueError("invalid reply id")
            target = self.store.get_event(reply_to)
            reply_pubkey = target["pubkey"] if target else None
        tagged = [t[1] for t in tags if len(t) >= 2 and t[0] == "p"] + ([reply_pubkey] if reply_pubkey else [])
        tags += self._mention_tags(mentions, tagged) + self._name_tags()
        ev = fresh(lambda at: events.build_channel_message(sk, rk.room_id, content, reply_to=reply_to, reply_pubkey=reply_pubkey,
                                                           extra_tags=tags, created_at=at), self.store.get_event)
        ok, why = events.validate_event(ev)
        if not ok:
            raise ValueError(f"message not sendable: {why}")
        try:
            outer = room.wrap_room_event(rk, sk, ev, pow_bits=max(pow_bits, self._room_pow(rk)))
        except ValueError as e:
            raise ValueError(f"message not sendable: {e}") from None
        return ev, outer

    @staticmethod
    def _room_pow(rk: room.RoomKey) -> int:
        """Proof-of-work bits every wrap posted in this room carries (the global room only)."""
        return constants.GLOBAL_POW_BITS if rk.room_id == constants.GLOBAL_CHANNEL_ID else 0

    def _record_acks(self, event_id: str, acks: dict) -> None:
        """Relay answers to a wrap, recorded under the inner id too (the id the client knows)."""
        for url, st in acks.items():
            if st["status"] != "pending":
                try:
                    self.store.record_ack(event_id, url, st["status"] == "ok", st["message"])
                except RuntimeError:
                    pass

    def delete_message(self, event_id: str, reason: str = "", *, room_id: str | None = None) -> dict:
        """Delete one of the owner's room messages: a wrapped inner kind 5 in its room (the stored row's room, else
        room_id, else the global room) plus a clear kind 5 of the wrap signed by the wrap's one-time key. A message no
        relay has is just forgotten here: nothing is sent, and the answer has no deletion event."""
        self._check_open()
        sk = self._require_sk()
        if not is_hex64(event_id):
            raise ValueError("invalid event id")
        if not isinstance(reason, str) or len(reason.encode("utf-8", "replace")) > constants.MAX_CONTENT_BYTES:
            raise ValueError("invalid reason")
        with self._state_lock:
            me = self._pubkey
        row = self.store.get_event(event_id)
        if row is not None and row["pubkey"] != me:
            raise ValueError("only your own messages can be deleted")
        sent = self.send_state(event_id=event_id)
        if sent is not None and sent["can_take_back"]:
            try:
                self.take_back(sent["client_id"])
                return {"event": {"id": ""}, "outer": None, "outer_delete": None, "relays": {}, "outer_relays": {}}
            except NotTakenBack:
                pass  # lt-allow: a relay got it meanwhile: it is deleted like any other message
        if row is not None and row["scope"] == "dm":
            return self.unsend_dm(event_id)
        if row is not None and row["scope"] == "room" and is_hex64(row["peer"]):
            if room_id is not None and room_id != row["peer"]:
                raise ValueError("the message belongs to another room")
            room_id = row["peer"]
        rk = self._sendable_room(room_id)
        ev = events.build_delete(sk, [event_id], reason, channel_id=rk.room_id)
        outer = room.wrap_room_event(rk, sk, ev, pow_bits=self._room_pow(rk))
        outer_id, outer_pub = self.store.get_outer_ref(event_id)
        outer_del = None
        if is_hex64(outer_id):
            # the wrap itself: a plain kind 5 signed by the wrap's one-time key (derivable from the author key and the
            # message id alone, so any device of the author can send it), with an empty reason
            eph_sk = room.derive_ephemeral_key(sk, event_id)
            if not outer_pub or outer_pub == crypto.get_public_key(eph_sk).hex():
                outer_del = events.build_delete(eph_sk, [outer_id], "")
        affected = self.store.mark_deleted(event_id, me)
        in_room = any(scope == "room" for scope, _ in affected)
        self._remember(ev["id"], None)
        self._remember(outer["id"], None, outer["sig"])
        self.store.insert_event(ev, scope="room" if in_room else "deletion", peer=rk.room_id if in_room else "",
                                outer_id=outer["id"], outer_pubkey=outer["pubkey"])
        self._notify()
        acks = self._publish(outer)
        self._record_acks(ev["id"], acks)
        outer_acks: dict = {}
        if outer_del is not None:
            self._remember(outer_del["id"], None, outer_del["sig"])
            outer_acks = self._publish(outer_del)
        return {"event": ev, "outer": outer, "outer_delete": outer_del, "relays": acks, "outer_relays": outer_acks}

    # ------------------------------------------------------------------ private messages (NIP-17)
    def publish_dm_relays(self, relays=None) -> dict:
        """Publish the owner's kind-10050 inbox list (relays, else settings dm_relays, else the first room relays);
        only while direct messages are open."""
        self._check_open()
        sk = self._require_sk()
        if not self._dms_open():
            raise ValueError("direct messages are closed")
        with self._state_lock:
            if relays is None:
                relays = list(self._settings["dm_relays"]) or list(self._settings["relays"])[:constants.MAX_DM_RELAYS]
        if not isinstance(relays, (list, tuple)):
            raise ValueError("relays must be a list")
        urls = list(dict.fromkeys(events.validate_relay_url(u) for u in relays))
        ev = events.build_dm_relays(sk, urls)
        self._remember(ev["id"], None, ev["sig"])
        self._on_dm_relays(ev)
        return {"event": ev, "relays": self._publish(ev)}

    def get_peer_dm_relays(self, peer_pubkey: str) -> list[str]:
        """The cached kind-10050 inbox relays of a key ([] when none is known)."""
        if not is_hex64(peer_pubkey):
            raise ValueError("invalid pubkey")
        got = self._load_dm_relays(peer_pubkey)
        return list(got["relays"]) if got else []

    def discover_dm_relays(self, peer_pubkey: str, timeout: float = 1.5) -> list[str]:
        """Cached inbox relays, else ask the connected relays for the key's kind 10050 (at most timeout seconds;
        a lookup that found nothing is not repeated for DISCOVERY_MISS_TTL seconds)."""
        cached = self.get_peer_dm_relays(peer_pubkey)
        if cached:
            return cached
        with self._state_lock:
            pool = self._pool
            missed = self._dm_relay_misses.get(peer_pubkey)
        if pool is None or (missed is not None and time.monotonic() - missed < DISCOVERY_MISS_TTL):
            return []
        urls = [u for u, st in pool.status().items() if st.get("connected")]
        if not urls:
            return []
        sub_id = DISCOVERY_PREFIX + secrets.token_hex(6)
        filt = {"kinds": [constants.KIND_DM_RELAYS], "authors": [peer_pubkey], "limit": 1}
        with self._sub_lock:
            self._discovery[sub_id] = set(urls)
            self._discovery_authors[sub_id] = peer_pubkey
        try:
            for u in urls:
                if not pool.send(u, ["REQ", sub_id, filt]):
                    self._discovery_answered(u, sub_id)
            deadline = time.monotonic() + max(0.0, min(float(timeout), 10.0))
            while not self._stop.is_set():
                with self._cond:
                    gen = self._gen
                found = self.get_peer_dm_relays(peer_pubkey)
                with self._sub_lock:
                    pending = bool(self._discovery.get(sub_id))
                if found or not pending:
                    break
                with self._cond:
                    while self._gen == gen and not self._stop.is_set():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            break
                        self._cond.wait(remaining)
                if time.monotonic() >= deadline:
                    break
        finally:
            with self._sub_lock:
                self._discovery.pop(sub_id, None)
                self._discovery_authors.pop(sub_id, None)
            for u in urls:
                pool.send(u, ["CLOSE", sub_id])
        found = self.get_peer_dm_relays(peer_pubkey)
        if not found:
            with self._state_lock:
                self._dm_relay_misses[peer_pubkey] = time.monotonic()
        return found

    def _publish_to(self, ev: dict, urls: list[str], before=None) -> dict:
        """Publish to the given relays: through the pool when connected there, else one short-lived connection each.
        before: as in RelayPool.publish.
        -> {relay_url: {"status": "ok" | "rejected" | "pending", "message": str}}"""
        with self._state_lock:
            pool = self._pool
        in_pool = set(pool.relays()) if pool is not None else set()
        pooled = [u for u in urls if u in in_pool]
        external = [u for u in urls if u not in in_pool]
        out: dict = {}
        if pooled:
            out.update(pool.publish(ev, relay_urls=pooled, timeout=constants.PUBLISH_WAIT_SEC, before=before))
        if external:
            out.update(self._publish_external(ev, external, before))
        for url, st in out.items():
            if st["status"] != "pending":
                try:
                    self.store.record_ack(ev["id"], url, st["status"] == "ok", st["message"])
                except RuntimeError:
                    pass
        return out

    def _publish_external(self, ev: dict, urls: list[str], before=None) -> dict:
        results = {u: {"status": "pending", "message": ""} for u in urls}
        threads = [threading.Thread(target=self._publish_once, args=(u, ev, results, before), name="chat-dm-publish",
                                    daemon=True) for u in urls]
        for t in threads:
            t.start()
        deadline = time.monotonic() + EXTERNAL_OPEN_TIMEOUT + 2 * constants.PUBLISH_WAIT_SEC + EXTERNAL_CLOSE_TIMEOUT + 1
        for t in threads:
            t.join(max(0.0, deadline - time.monotonic()))
        return {u: dict(st) for u, st in results.items()}

    def _publish_once(self, url: str, ev: dict, results: dict, before=None) -> None:
        """EVENT on a fresh connection to a validated relay URL; answers a NIP-42 challenge once if refused."""
        orig_url = url

        def answered(ok: bool, message: str) -> None:
            ok = ok or message.lower().startswith("duplicate:")
            self._on_answer(orig_url, ev["id"], ok, message)
            results[orig_url] = {"status": "ok" if ok else "rejected", "message": message[:200]}
        try:
            url = events.validate_relay_url(url)
            local = (urlsplit(url).hostname or "") in ("127.0.0.1", "localhost")
            with connect(url, open_timeout=EXTERNAL_OPEN_TIMEOUT, close_timeout=EXTERNAL_CLOSE_TIMEOUT,
                         max_size=EXTERNAL_MAX_FRAME, proxy=None if local else True, user_agent_header=None) as ws:
                if before is not None and not before(orig_url, ev["id"]):
                    results[orig_url] = {"status": "pending", "message": "not sent: it could not be noted"}
                    return
                ws.send(json.dumps(["EVENT", ev], ensure_ascii=False, separators=(",", ":")))
                deadline = time.monotonic() + constants.PUBLISH_WAIT_SEC
                challenge, auth_id, retried = None, None, False
                while not self._stop.is_set():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        results[orig_url] = {"status": "pending", "message": "no answer"}
                        return
                    try:
                        msg = json.loads(ws.recv(timeout=min(remaining, 0.25)))
                    except TimeoutError:
                        continue
                    except (ValueError, RecursionError):
                        continue
                    if not isinstance(msg, list) or len(msg) < 2:
                        continue
                    if msg[0] == "AUTH" and isinstance(msg[1], str) and 0 < len(msg[1]) <= 512:
                        challenge = msg[1]
                    elif msg[0] == "OK" and len(msg) >= 3 and isinstance(msg[2], bool):
                        message = msg[3] if len(msg) > 3 and isinstance(msg[3], str) else ""
                        if auth_id is not None and msg[1] == auth_id:
                            auth_id = None
                            if msg[2]:
                                ws.send(json.dumps(["EVENT", ev], ensure_ascii=False, separators=(",", ":")))
                                deadline = time.monotonic() + constants.PUBLISH_WAIT_SEC
                            else:
                                answered(False, message)
                                return
                        elif msg[1] == ev["id"]:
                            if (not msg[2] and is_auth_required(message) and not retried
                                    and challenge is not None):
                                retried = True
                                auth = self._sign_auth(url, challenge)
                                if auth:
                                    auth_id = auth["id"]
                                    ws.send(json.dumps(["AUTH", auth], ensure_ascii=False, separators=(",", ":")))
                                    deadline = time.monotonic() + constants.PUBLISH_WAIT_SEC
                                    continue
                            answered(msg[2], message)
                            return
        except Exception as exc:
            results[orig_url] = {"status": "pending", "message": type(exc).__name__}

    def send_dm(self, peer_pubkey: str, content: str, *, reply_to: str | None = None, extra_tags=None,
                mentions=None, client_id: str | None = None, identity: str | None = None,
                confirmed: bool | None = None, confirm_name: str | None = None) -> dict:
        """A private message (dm.py): the recipient's copy to their inbox relays, a self-copy to the owner's. The rumor
        carries the owner's name. Writing to someone moves their message request into the inbox. An edit or unsend
        (extra tag ["lt-edit" | "lt-unsend", id]) must name one of the owner's messages in this thread. client_id,
        identity: see outbox.py. confirmed: False asks about a name that reads like another's, True answers
        (for confirm_name, or the last question; people.py); None neither asks nor answers."""
        self._check_open()
        if not is_hex64(peer_pubkey):
            raise ValueError("invalid peer pubkey")
        sk, me = self._signer(identity)
        with self._state_lock:
            if self._pool is None:
                raise ValueError("chat is not enabled")
            if not self._settings["dms_open"]:
                raise ValueError("direct messages are closed")
        online = self._online()
        if client_id is None and not online:
            raise ConnectionError("Disconnected from all relays")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("empty message")
        if reply_to is not None and not is_hex64(reply_to):
            raise ValueError("invalid reply id")
        extra = [t for t in dm._clean_tags(extra_tags) if t[0] != "name"]
        content_digest = digest(content, reply_to, extra, mentions)
        if confirmed is not None:
            self.confirm_person(peer_pubkey, confirmed, confirm_name)
        if mentions is not None:
            tagged = [peer_pubkey] + [t[1] for t in extra if len(t) >= 2 and t[0] == "p"]
            extra = extra + self._mention_tags(mentions, tagged)
        ctl = self._dm_control({"tags": extra})
        if ctl is not None:
            target = self.store.get_event(ctl[1])
            if (target is None or target["scope"] != "dm" or target["pubkey"] != me or target["peer"] != peer_pubkey
                    or target["kind"] != constants.KIND_DM or target["deleted"]):
                raise ValueError("only your own messages in this thread can be edited or unsent")
        extra_tags = (extra + self._name_tags()) or None
        with self._one_send(client_id):
            what = (client_id, me, "dm", peer_pubkey, content_digest)
            known = self._known_send(*what)
            if known is not None:
                return self._send_again(known)
            targets, own, has_inbox = self._dm_targets(peer_pubkey)
            while True:
                at = fresh(lambda t: dm.build_rumor(me, peer_pubkey, content, reply_to=reply_to, extra_tags=extra_tags, created_at=t),
                           self.store.get_event)["created_at"]
                rumor, to_peer, to_self = dm.wrap_dm_pair(sk, peer_pubkey, content, reply_to=reply_to, extra_tags=extra_tags, now=at)
                for w in (to_peer, to_self):
                    ok, why = events.validate_event(w)
                    if not ok:
                        raise ValueError(f"message not sendable: {why}")
                try:
                    with self._write_lock:
                        if ctl is None:
                            self.store.promote_request(peer_pubkey)
                        seq = self._file_send(client_id, rumor, to_peer, content_digest, [to_peer, to_self], peer=peer_pubkey,
                                              **({"scope": "dmctl"} if ctl is not None else {"scope": "dm", "reply_to": reply_to}))
                        if ctl is not None:
                            self.store.apply_dm_control(ctl[0], ctl[1], me, peer_pubkey, content, rumor["created_at"])
                    break
                except sqlite3.IntegrityError:      # another program on this folder was first
                    got = self._other_was_first(*what)
                    if got is not None:
                        return got
            self._remember(rumor["id"], None)
            self._remember(to_peer["id"], None, to_peer["sig"])
            self._remember(to_self["id"], None, to_self["sig"])
            self._notify()
            acks = self._publish_to(to_peer, targets, before=self._ask) if online else {}
            self_acks = self._publish_to(to_self, own) if online else {}
            self._record_acks(rumor["id"], acks)
            return {"id": rumor["id"], "event": rumor, "seq": seq, "relays": acks, "self_relays": self_acks,
                    "has_inbox": has_inbox, "send": self.send_state(event_id=rumor["id"])}

    def _dm_targets(self, peer: str) -> tuple[list[str], list[str], bool]:
        """(relays for the recipient's copy, relays for the owner's own copy, the recipient has inbox relays)."""
        with self._state_lock:
            me, own, rooms = self._pubkey, list(self._settings["dm_relays"]), list(self._settings["relays"])
        inbox = self.discover_dm_relays(peer) if peer != me else own
        return inbox or rooms, own or rooms, bool(inbox)

    def _own_dm(self, event_id: str) -> dict:
        if not is_hex64(event_id):
            raise ValueError("invalid event id")
        with self._state_lock:
            me = self._pubkey
        row = self.store.get_event(event_id)
        if (row is None or row["scope"] != "dm" or row["pubkey"] != me or row["kind"] != constants.KIND_DM
                or row["deleted"] or not is_hex64(row["peer"])):
            raise ValueError("only your own messages in a thread can be edited or unsent")
        return row

    def edit_dm(self, event_id: str, content: str) -> dict:
        """Replace the text of one of the owner's DMs: on this computer at once, on the peer's Libre Terminal (and the
        owner's other devices) when the edit arrives. Best effort: the first version may have been read already."""
        row = self._own_dm(event_id)
        return self.send_dm(row["peer"], content, extra_tags=[["lt-edit", event_id]])

    def unsend_dm(self, event_id: str) -> dict:
        """Take back one of the owner's DMs (best effort, like edit_dm)."""
        row = self._own_dm(event_id)
        return self.send_dm(row["peer"], UNSEND_TEXT, extra_tags=[["lt-unsend", event_id]])

    # ------------------------------------------------------------------ message requests
    def list_requests(self) -> list[dict]:
        """[{peer, npub, name, count, last_ts, preview}] newest first; muted senders left out."""
        rows = [r for r in self.store.list_requests() if not self._pubkey_muted(r["peer"])]
        profiles = self.store.get_profiles([r["peer"] for r in rows]) if rows else {}
        return [{"peer": r["peer"], "npub": crypto.nip19_encode("npub", r["peer"]),
                 "name": (profiles.get(r["peer"]) or {}).get("name", ""), "count": r["count"], "last_ts": r["last_ts"],
                 "preview": r["last_content"][:120]} for r in rows]

    def accept_request(self, peer: str, nickname: str = "") -> dict:
        """The sender becomes a contact (origin "accepted") and the request moves into the inbox."""
        self._check_open()
        if not is_hex64(peer):
            raise ValueError("peer must be 64 lowercase hex characters")
        have = self.store.get_contacts([peer]).get(peer)
        if have is not None:
            nick = nickname.strip() if isinstance(nickname, str) and nickname.strip() else have["nickname"]
            c = self.store.upsert_contact(peer, nick, have["note"])
        else:
            prof = (self.store.get_profiles([peer]).get(peer) or {}).get("name", "")
            nick = nickname.strip() if isinstance(nickname, str) and nickname.strip() else self._free_nickname(peer, prof)
            c = self.store.upsert_contact(peer, nick, "", origin="accepted")
        self._sync_touch("contact:" + peer)
        with self._write_lock:
            moved = self.store.promote_request(peer)
        self._notify()
        return {"contact": c, "moved": moved}

    def _forget_request(self, peer: str) -> int:
        with self._write_lock:
            n, newest = self.store.delete_request(peer)
            try:
                old = int(self.store.get_meta(REQUEST_IGNORED_KEY + peer, 0) or 0)
            except (TypeError, ValueError):
                old = 0
            self.store.set_meta(REQUEST_IGNORED_KEY + peer, max(old, newest))
        self._notify()
        return n

    def ignore_request(self, peer: str) -> dict:
        """Forget a request; what it held does not come back, a newer message starts a new request."""
        self._check_open()
        if not is_hex64(peer):
            raise ValueError("peer must be 64 lowercase hex characters")
        return {"deleted": self._forget_request(peer)}

    def block_request(self, peer: str) -> dict:
        """Mute the sender (local, never published) and forget the request; nothing more from them is kept."""
        self._check_open()
        if not is_hex64(peer):
            raise ValueError("peer must be 64 lowercase hex characters")
        if self._is_contact(peer):
            raise ValueError("this sender is a contact; mute them instead")
        self.add_mute("pubkey", peer, "blocked from message requests")
        return {"deleted": self._forget_request(peer)}

    # ------------------------------------------------------------------ contact card
    def my_card(self) -> dict:
        """The owner's contact card: {code, qr (rows of "0"/"1"), npub, name, relays}. It carries the public key, the
        display name, the inbox relays and the intro code of the current card epoch (never a secret key)."""
        self._check_open()
        sk = self._require_sk()
        with self._state_lock:
            me, epoch, inbox = self._pubkey, self._settings["card_epoch"], list(self._settings["dm_relays"])
        name = self.my_name()
        code = card.encode_card(me, name, inbox, card.intro_code(sk, epoch))
        self._emit(code, code.upper())
        return {"code": code, "qr": qr.encode_text(code.upper(), "M"), "npub": crypto.nip19_encode("npub", me),
                "name": name, "relays": inbox}

    def reset_card(self) -> dict:
        """A new card epoch: cards handed out before still add the owner, but their hellos land in Requests."""
        self._check_open()
        self._require_sk()
        with self._state_lock:
            self._save_settings({**self._settings, "card_epoch": (self._settings["card_epoch"] + 1) % 2 ** 32})
        self._sync_touch("setting:card_epoch")
        return self.my_card()

    def read_card(self, code: str) -> dict:
        """What a card says, without adding anyone: {pubkey, npub, name, relays, has_intro, is_contact, is_me}."""
        info = card.decode_card(code)
        with self._state_lock:
            me = self._pubkey
        have = self.store.get_contacts([info["pubkey"]]).get(info["pubkey"])
        name = "" if blocklist.is_blocked(info["name"]) else clean_profile_name(info["name"])
        return {"pubkey": info["pubkey"], "npub": crypto.nip19_encode("npub", info["pubkey"]), "name": name,
                "relays": info["relays"], "has_intro": bool(info["intro"]), "is_me": info["pubkey"] == me,
                "is_contact": have is not None, "nickname": have["nickname"] if have else ""}

    def add_contact_card(self, code: str, nickname: str = "", *, hello: bool = True) -> dict:
        """Add the owner of a card as a contact at once (origin "card"; the card's inbox relays kept as a hint until
        their own kind 10050 is seen). hello: also send a short DM carrying the card's intro code, so the owner of
        the card gets this user straight in their inbox. -> {contact, hello: {sent, error?, relays?}}."""
        self._check_open()
        info = card.decode_card(code)
        pk = info["pubkey"]
        with self._state_lock:
            me = self._pubkey
        if pk == me:
            raise ValueError("this is your own card")
        have = self.store.get_contacts([pk]).get(pk)
        given = nickname.strip() if isinstance(nickname, str) else ""
        if given:
            nick = given
        elif have is not None:
            nick = have["nickname"]
        else:
            nick = self._free_nickname(pk, "" if blocklist.is_blocked(info["name"]) else info["name"])
        c = self.store.upsert_contact(pk, nick, have["note"] if have else "", origin="card")
        self._sync_touch("contact:" + pk)
        if info["relays"] and self._load_dm_relays(pk) is None:
            self.store.set_meta(f"dm_relays:{pk}", json.dumps({"relays": info["relays"], "updated_at": 0},
                                                             separators=(",", ":")))
        with self._write_lock:
            self.store.promote_request(pk)
        self._notify()
        out = {"contact": {**c, "npub": crypto.nip19_encode("npub", pk)}, "hello": {"sent": False}}
        if hello:
            tag = [constants.HELLO_TAG, info["intro"]] if info["intro"] else [constants.HELLO_TAG]
            try:
                res = self.send_dm(pk, HELLO_TEXT, extra_tags=[tag])
                out["hello"] = {"sent": True, "id": res["id"], "relays": res["relays"]}
            except ConnectionError:
                out["hello"] = {"sent": False, "error": "all_relays_down"}
            except ValueError as e:
                out["hello"] = {"sent": False, "error": str(e)}
        return out

    # ------------------------------------------------------------------ threads and read marks
    def _sql(self, sql: str, args=()) -> list:
        st = self.store
        with st._lock:
            if not st._db_exists():
                return []
            return st._db().execute(sql, args).fetchall()

    def unread_counts(self) -> dict:
        """{"room": n, "dm": n}: unread messages of others over every room (as _room_counts counts them) and over every
        DM thread (while direct messages are open or closed with notifications); deleted and muted ones excluded."""
        with self._state_lock:
            entries = [dict(r) for r in self._settings["rooms"]]
            keys = set(self._room_keys)
        total = sum(self._room_counts(r, r["id"] in keys)[0] for r in entries)
        return {"room": total, "dm": self._dm_unread() if self._dms_active() else 0}

    def unread_mentions(self) -> int:
        """Unread room messages of others that tag the owner's key, over every room that counts them."""
        with self._state_lock:
            entries = [dict(r) for r in self._settings["rooms"]]
            keys = set(self._room_keys)
        return sum(self._room_counts(r, r["id"] in keys)[1] for r in entries)

    # ------------------------------------------------------------------ local contacts (never published)
    def list_contacts(self) -> list[dict]:
        """[{pubkey, npub, nickname, note, updated_at, profile_name}] sorted by nickname."""
        rows = self.store.list_contacts()
        profiles = self.store.get_profiles([r["pubkey"] for r in rows]) if rows else {}
        return [{**r, "npub": crypto.nip19_encode("npub", r["pubkey"]),
                 "profile_name": (profiles.get(r["pubkey"]) or {}).get("name", "")} for r in rows]

    def set_contact(self, pubkey: str, nickname: str, note: str = "") -> dict:
        """Save a local nickname and note; stays in chat.db and is never sent to a relay. A message request of this
        key moves into the inbox."""
        self._check_open()
        if not is_hex64(pubkey):
            raise ValueError("pubkey must be 64 lowercase hex characters")
        c = self.store.upsert_contact(pubkey, nickname, note)
        self._sync_touch("contact:" + pubkey)
        with self._write_lock:
            if self.store.promote_request(pubkey):
                self._notify()
        prof = self.store.get_profiles([pubkey]).get(pubkey) or {}
        return {**c, "npub": crypto.nip19_encode("npub", pubkey), "profile_name": prof.get("name", "")}

    def remove_contact(self, pubkey: str) -> bool:
        self._check_open()
        if not is_hex64(pubkey):
            raise ValueError("pubkey must be 64 lowercase hex characters")
        gone = self.store.delete_contact(pubkey)
        if gone:
            self._sync_touch("contact:" + pubkey, deleted=True)
        return gone

    # ------------------------------------------------------------------ local search and export
    @staticmethod
    def _check_scope(scope: str, peer: str) -> None:
        if scope not in ("all", "room", "dm"):
            raise ValueError("scope must be all, room or dm")
        if peer and not is_hex64(peer):
            raise ValueError("peer must be 64 lowercase hex characters")

    def _filter_active(self) -> bool:
        return bool(self._mutes())

    def search_events(self, query: str, *, scope: str = "all", peer: str = "", limit: int = 100) -> dict:
        """Local history matching query (text, local nickname or profile name), newest first; muted rows never leak."""
        if not isinstance(query, str) or not query.strip() or len(query.strip()) > MAX_QUERY_CHARS:
            raise ValueError(f"query must be 1 to {MAX_QUERY_CHARS} characters")
        q = query.strip()
        self._check_scope(scope, peer)
        limit = max(1, min(int(limit), 200))
        fetch = min(500, limit * 3) if self._filter_active() else limit
        rows = self.store.search_events(q, scope=scope, peer=peer, limit=fetch)
        visible = self._visible(rows)[:limit]
        keys = list(dict.fromkeys(r["pubkey"] for r in visible))
        profiles = self.store.get_profiles(keys) if keys else {}
        contacts = self.store.get_contacts(keys) if keys else {}
        return {"query": q, "events": visible, "profiles": profiles, "contacts": contacts}

    def export_history(self, *, scope: str = "all", peer: str = "", limit: int = 10000) -> list[dict]:
        """Local history, oldest first, as plain rows (no keys, no raw storage fields); deleted and muted rows left out."""
        self._check_scope(scope, peer)
        rows = self._visible(self.store.export_events(scope=scope, peer=peer, limit=limit))
        keys = list(dict.fromkeys(r["pubkey"] for r in rows))
        profiles = self.store.get_profiles(keys) if keys else {}
        contacts = self.store.get_contacts(keys) if keys else {}
        out = []
        for r in rows:
            ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(max(0, int(r["created_at"] or 0))))
            tags = r.get("tags") if isinstance(r.get("tags"), list) else []
            labels = [c.get("text") or " / ".join(x for x in (c.get("dashboard_name"), c.get("title"), c.get("ticker")) if x)
                      for c in cards.resolve_event_cards(tags)]
            out.append({"timestamp": ts, "scope": r["scope"], "peer": r["peer"] or "", "id": r["id"],
                        "pubkey": r["pubkey"], "author_nickname": (contacts.get(r["pubkey"]) or {}).get("nickname", ""),
                        "author_name": (profiles.get(r["pubkey"]) or {}).get("name", ""),
                        "reply_to": r["reply_to"] or "", "content": r["content"] or "",
                        "cards": [str(x) for x in labels if x]})
        return out

    # ------------------------------------------------------------------ the chat list
    def _save_settings(self, new: dict) -> dict:
        """Save settings (caller holds _state_lock) and rebuild room keys. -> the saved copy."""
        self._settings = self.store.save_settings(new)
        self._rebuild_room_keys()
        return json.loads(json.dumps(self._settings))

    def room_entries(self) -> list[dict]:
        """The saved chat list entries [{id, kind, name, open, notify_closed}] (copies; never a secret)."""
        with self._state_lock:
            return [dict(r) for r in self._settings["rooms"]]

    def _public_room(self, room_id: str) -> dict:
        return next((r for r in self.list_rooms() if r["id"] == room_id), {})

    def _add_room(self, entry: dict) -> dict:
        """Add (or reopen) a room entry. -> its public view."""
        with self._state_lock:
            rooms = [dict(r) for r in self._settings["rooms"]]
            have = next((r for r in rooms if r["id"] == entry["id"]), None)
            if have is not None:
                have["open"] = True
                have.pop("joined_by", None)     # the user joins it here
            else:
                if len(rooms) >= constants.MAX_ROOMS:
                    raise ValueError(f"at most {constants.MAX_ROOMS} rooms; leave one first")
                rooms.append(entry)
            self._save_settings({**self._settings, "rooms": rooms})
        self._resubscribe()
        return self._public_room(entry["id"])

    def join_named_room(self, name: str) -> dict:
        """Enter (or reopen) the room of a name: any Libre Terminal user who knows the name can enter it. The name
        "global" is the global room."""
        self._check_open()
        slug = room.normalize_slug(name)
        rk = room.derive_room(constants.ROOM_SEED, slug)
        if rk.kind == "global":
            return self.set_room_open(rk.room_id, True)
        out = self._add_room({"id": rk.room_id, "kind": "named", "name": rk.slug, "open": True,
                              "notify_closed": "none"})
        self._sync_touch("room:" + rk.room_id)
        return out

    def _saved_secrets(self) -> dict:
        """The room secrets on disk, to change and save again (caller holds the folder): another window may have saved
        some, or another identity, since they were loaded."""
        try:
            if self.store.identity_changed():
                raise IdentityChanged()
            saved = self.store.read_room_secrets(self._sk)
        except OSError:
            raise RoomFileBusy() from None
        except IdentityChanged:
            raise
        except ValueError:
            raise RoomSecretsUnreadable() from None
        return saved if self.store.has_room_secrets() else dict(self._room_secrets)

    def _keep_secret(self, rk: room.RoomKey, secret: bytes, owner: str | None = None) -> None:
        """Seal a private room secret with the others (DPAPI, else under the unlocked identity). Holds the write lock,
        so an identity change that re-seals the secrets cannot drop this one."""
        with self._write_lock, self.store.lock(), self._state_lock:
            sk = self._sk
            if self._secrets_state == "unreadable":
                raise RoomSecretsUnreadable()
            if self._secrets_state == "locked" or (not self.store.seal_with_dpapi and sk is None):
                raise ValueError("unlock the identity to keep private rooms")
            saved = self._saved_secrets()
            if len(saved) >= constants.MAX_ROOMS and rk.room_id not in saved:
                raise ValueError(f"at most {constants.MAX_ROOMS} rooms; leave one first")
            secrets_now = {**saved, rk.room_id: bytes(secret)}
            self._emit_room_secret(secret, rk.name, owner)
            self.store.save_room_secrets(secrets_now, sk)
            self._room_secrets = secrets_now

    def _retry_secrets(self) -> None:
        """RoomSecretsUnreadable, unless the file opens now (it may only have been in use at the start)."""
        with self._state_lock:
            closed = self._secrets_state == "unreadable"
        if closed:
            self._load_room_secrets()
            with self._state_lock:
                if self._secrets_state == "unreadable":
                    raise RoomSecretsUnreadable()

    def create_private_room(self, name: str = "") -> dict:
        """A new private room (32 random bytes); share it with invite_code(). -> its public view (never the secret)."""
        self._check_open()
        clean = room.clean_room_name(name) or PRIVATE_ROOM_DEFAULT_NAME
        self._retry_secrets()
        with self._state_lock:
            if len(self._settings["rooms"]) >= constants.MAX_ROOMS:
                raise ValueError(f"at most {constants.MAX_ROOMS} rooms; leave one first")
            me = self._pubkey
        secret = room.new_room_secret()
        rk = room.derive_private_room(secret, clean)
        self._keep_secret(rk, secret, me or None)
        entry = {"id": rk.room_id, "kind": "private", "name": clean, "open": True, "notify_closed": "none"}
        if me:
            entry.update(owner=me, owner_at=0)
        out = self._add_room(entry)
        self._sync_touch("room:" + rk.room_id)
        if me:
            self._post_room_meta(rk)
        return out

    def join_invite(self, code: str) -> dict:
        """Enter (or reopen) a private room from its invite code. -> its public view (never the secret). The owner a
        code names is taken unless the room already has one."""
        self._check_open()
        info = room.decode_invite_info(code)
        secret, name = info["secret"], info["name"]
        self._retry_secrets()
        clean = name or PRIVATE_ROOM_DEFAULT_NAME
        rk = room.derive_private_room(secret, clean)
        entry = self._room_entry(rk.room_id)
        if entry is None:
            with self._state_lock:
                if len(self._settings["rooms"]) >= constants.MAX_ROOMS:
                    raise ValueError(f"at most {constants.MAX_ROOMS} rooms; leave one first")
        owner = (entry or {}).get("owner") or info["owner"]
        self._keep_secret(rk, secret, owner)
        new = {"id": rk.room_id, "kind": "private", "name": entry["name"] if entry else clean, "open": True,
               "notify_closed": "none"}
        out = self._add_room(new)
        if owner and not (entry or {}).get("owner"):
            out = self._update_room(rk.room_id, owner=owner, owner_at=0)
        self._sync_touch("room:" + rk.room_id)
        return out

    def invite_code(self, room_id: str) -> str:
        """The invite code of a private room (the only way its secret ever leaves the store)."""
        self._check_open()
        entry = self._room_entry(room_id) if is_hex64(room_id) else None
        if entry is None:
            raise ValueError("unknown room")
        if entry["kind"] != "private":
            raise ValueError("only a private room has an invite code")
        if entry.get("moved_to"):
            raise ValueError("this room moved to a new room; share the new room's invite")
        with self._state_lock:
            secret = self._room_secrets.get(room_id)
        if secret is None:
            raise ValueError("room is locked: unlock the identity")
        return room.encode_invite(secret, entry["name"], owner=entry.get("owner"))

    def _update_room(self, room_id: str, **changes) -> dict:
        if not is_hex64(room_id):
            raise ValueError("room_id must be 64 lowercase hex characters")
        with self._write_lock, self._state_lock:
            rooms = [dict(r) for r in self._settings["rooms"]]
            entry = next((r for r in rooms if r["id"] == room_id), None)
            if entry is None:
                raise ValueError("unknown room")
            before = dict(entry)
            entry.update(changes)
            self._save_settings({**self._settings, "rooms": rooms})
            after = next(r for r in self._settings["rooms"] if r["id"] == room_id)
        if self._active(before) != self._active(after):
            self._resubscribe()
        else:
            self._notify()
        return self._public_room(room_id)

    def set_room_open(self, room_id: str, is_open: bool) -> dict:
        """Open or close a room. A closed room without notifications has no relay subscription."""
        self._check_open()
        if not isinstance(is_open, bool):
            raise ValueError("open must be true or false")
        return self._update_room(room_id, open=is_open)

    def set_room_notify(self, room_id: str, notify_closed: str) -> dict:
        """What a closed room still receives: "none" (unsubscribed), "mentions" or "all" (kept subscribed)."""
        self._check_open()
        if notify_closed not in ("none", "mentions", "all"):
            raise ValueError("notify_closed must be none, mentions or all")
        return self._update_room(room_id, notify_closed=notify_closed)

    def leave_room(self, room_id: str, *, delete_history: bool = False) -> dict:
        """Remove an added room from the list (its subscription stops; a private room's secret is forgotten). Its
        local history stays unless delete_history. The global room cannot be left, only closed."""
        self._check_open()
        if not is_hex64(room_id):
            raise ValueError("room_id must be 64 lowercase hex characters")
        if room_id == constants.GLOBAL_CHANNEL_ID:
            raise ValueError("the global room cannot be left; close it instead")
        out = self._leave_room(room_id, delete_history)
        self._sync_touch("room:" + room_id, deleted=True)
        return out

    def _leave_room(self, room_id: str, delete_history: bool = False) -> dict:
        deleted = 0
        with self._write_lock:                  # no row or cursor of the room is written while it is being left
            with self._state_lock:
                sealed = room_id in self._room_secrets
            with self.store.lock() if sealed else nullcontext(), self._state_lock:
                entry = self._room_entry(room_id)
                if entry is None:
                    raise ValueError("unknown room")
                if entry["kind"] == "private" and room_id not in self._room_secrets and self._secrets_state == "locked":
                    raise ValueError("unlock the identity to change private rooms")
                if room_id in self._room_secrets:
                    rest = {k: v for k, v in self._saved_secrets().items() if k != room_id}
                    if not self.store.seal_with_dpapi and rest and self._sk is None:
                        raise ValueError("unlock the identity to change private rooms")
                    self.store.save_room_secrets(rest, self._sk)
                    self._room_secrets = rest
                rooms = [dict(r) for r in self._settings["rooms"] if r["id"] != room_id]
                self._save_settings({**self._settings, "rooms": rooms})
            if delete_history:
                deleted = self.store.delete_room_history(room_id, room_sub_id(room_id), room_read_key(room_id))
                with self._dedupe_lock:         # rejoining reads the deleted history from the relays again
                    self._dedupe.clear()
        self._resubscribe()
        return {"id": room_id, "left": True, "deleted": deleted}

    # ------------------------------------------------------------------ settings
    def update_settings(self, **changes) -> dict:
        """Change relays, dm_relays, pow_min, dms_open, dms_notify_closed, dm_strangers or sync_devices. ValueError on
        bad input."""
        self._check_open()
        unknown = set(changes) - set(_SETTING_KEYS)
        if unknown:
            raise ValueError(f"unknown settings: {', '.join(sorted(unknown))}")
        clean = {}
        for key, cap in (("relays", constants.MAX_RELAYS), ("dm_relays", constants.MAX_DM_RELAYS)):
            if key in changes:
                value = changes[key]
                if not isinstance(value, (list, tuple)):
                    raise ValueError(f"{key} must be a list")
                urls = list(dict.fromkeys(events.validate_relay_url(u) for u in value))
                if len(urls) > cap:
                    raise ValueError(f"at most {cap} {key.replace('_', ' ')}")
                clean[key] = urls
        if "pow_min" in changes:
            p = changes["pow_min"]
            if not isinstance(p, int) or isinstance(p, bool) or not 0 <= p <= 32:
                raise ValueError("pow_min must be an integer 0..32")
            clean["pow_min"] = p
        if "dms_open" in changes:
            if not isinstance(changes["dms_open"], bool):
                raise ValueError("dms_open must be true or false")
            clean["dms_open"] = changes["dms_open"]
        if "dms_notify_closed" in changes:
            if changes["dms_notify_closed"] not in ("none", "mentions", "all"):
                raise ValueError("dms_notify_closed must be none, mentions or all")
            clean["dms_notify_closed"] = changes["dms_notify_closed"]
        if "dm_strangers" in changes:
            if changes["dm_strangers"] not in constants.DM_STRANGERS:
                raise ValueError("dm_strangers must be requests, drop or allow")
            clean["dm_strangers"] = changes["dm_strangers"]
        if "sync_devices" in changes:
            if not isinstance(changes["sync_devices"], bool):
                raise ValueError("sync_devices must be true or false")
            clean["sync_devices"] = changes["sync_devices"]
        with self._write_lock, self._state_lock:
            old_relays = self._pool_relays()
            old_dms = self._dms_active()
            old = dict(self._settings)
            settings = self._save_settings({**old, **clean})
        if settings["dm_strangers"] != old["dm_strangers"]:
            self._sync_touch("setting:dm_strangers")
        if settings["sync_devices"] and not old["sync_devices"]:
            self._sync_schedule.changed(int(self._clock()))     # what changed while it was off goes out
        relays_changed = (settings["relays"] != old["relays"] or settings["dm_relays"] != old["dm_relays"]
                          or self._pool_relays() != old_relays)
        if relays_changed or self._dms_active() != old_dms:
            self._resubscribe()
        else:
            self._notify()
        return settings

    # ------------------------------------------------------------------ private room owner and rotation
    def _post_room_meta(self, rk: room.RoomKey) -> None:
        """Post the owner's signed lt-room-meta in a private room; while that is not possible (chat off, no relay)
        it waits in meta and goes out before the owner's next message there."""
        try:
            sk = self._require_sk()
            with self._state_lock:
                running = self._pool is not None
            if not running or not any(h["connected"] for h in self.relay_health()):
                raise ConnectionError
            meta = room.build_room_meta(sk, rk.room_id)
            outer = room.wrap_room_event(rk, sk, meta)
            self._remember(meta["id"], None)
            self._remember(outer["id"], outer["created_at"], outer["sig"])
            acks = self._publish(outer)
            if not any(st["status"] == "ok" for st in acks.values()):
                raise ConnectionError
            self.store.set_meta(ROOM_META_PENDING + rk.room_id, None)
        except (ConnectionError, ValueError, RuntimeError):
            try:
                self.store.set_meta(ROOM_META_PENDING + rk.room_id, "1")
            except (RuntimeError, OSError):
                pass

    def _post_pending_meta(self, rk: room.RoomKey) -> None:
        try:
            pending = self.store.get_meta(ROOM_META_PENDING + rk.room_id)
        except RuntimeError:
            return
        if pending == "1":
            self._post_room_meta(rk)

    def _on_room_meta(self, ev: dict, rk: room.RoomKey):
        """An unwrapped lt-room-meta. It names the owner of a private room whose owner is not known yet (joined from
        an invite code of an earlier version); among such claims the earliest one wins. An owner that came from the
        room's creation or an invite code (owner_at 0) never changes. Never stored as a message."""
        claim = room.meta_owner(ev)
        if claim is None:
            return False
        with self._write_lock:
            if not self._room_live(rk.room_id):
                return None
            with self._state_lock:
                rooms = [dict(r) for r in self._settings["rooms"]]
                entry = next((r for r in rooms if r["id"] == rk.room_id), None)
                if entry is None or entry["kind"] != "private":
                    return True
                at = max(1, int(ev["created_at"]))
                if entry.get("owner") and (entry.get("owner_at", 0) == 0 or entry["owner_at"] <= at):
                    return True
                entry.update(owner=claim, owner_at=at)
                self._save_settings({**self._settings, "rooms": rooms})
        self._sync_touch("room:" + rk.room_id)
        self._notify()
        return True

    def room_members(self, room_id: str) -> dict:
        """Who was seen posting in a room (authors of its stored messages, the owner's own key left out), newest
        first: {room_id, owner, is_owner, members: [{pubkey, npub, name, last_ts}]}. Members who never posted are
        not known to anyone."""
        self._check_open()
        entry = self._room_entry(room_id) if is_hex64(room_id) else None
        if entry is None:
            raise ValueError("unknown room")
        with self._state_lock:
            me = self._pubkey
        rows = self._sql("SELECT pubkey, MAX(created_at) AS last_ts FROM events WHERE scope='room' AND peer=? AND "
                         "kind=? GROUP BY pubkey ORDER BY last_ts DESC LIMIT ?",
                         (room_id, constants.KIND_CHANNEL_MESSAGE, constants.RETENTION_ROOM))
        keys = [r["pubkey"] for r in rows if is_hex64(r["pubkey"]) and r["pubkey"] != me]
        contacts = self.store.get_contacts(keys) if keys else {}
        profiles = self.store.get_profiles(keys) if keys else {}
        last = {r["pubkey"]: r["last_ts"] for r in rows}
        members = [{"pubkey": k, "npub": crypto.nip19_encode("npub", k),
                    "name": (contacts.get(k) or {}).get("nickname") or (profiles.get(k) or {}).get("name", ""),
                    "last_ts": last[k]} for k in keys]
        owner = entry.get("owner") or ""
        return {"room_id": room_id, "owner": owner, "is_owner": bool(owner) and owner == me, "members": members}

    def remove_member(self, room_id: str, pubkey: str) -> dict:
        """The owner removes a member from a private room: a new room (new secret, same name and owner) replaces it,
        the old one stays read-only, and every other member seen posting gets a DM carrying the new invite sealed
        under the old room secret. -> {old_room, room, notified, failed, note}; the new secret never leaves the store
        except inside those DMs."""
        self._check_open()
        if not is_hex64(pubkey):
            raise ValueError("pubkey must be 64 lowercase hex characters")
        entry = self._room_entry(room_id) if is_hex64(room_id) else None
        if entry is None:
            raise ValueError("unknown room")
        self._require_sk()
        with self._state_lock:
            me = self._pubkey
            running = self._pool is not None
            old_secret = self._room_secrets.get(room_id)
            full = len(self._settings["rooms"]) >= constants.MAX_ROOMS
        if entry["kind"] != "private" or not entry.get("owner") or entry["owner"] != me:
            raise ValueError("only the room's owner can remove members")
        if pubkey == me:
            raise ValueError("the owner cannot remove themselves; leave the room instead")
        if entry.get("moved_to"):
            raise ValueError("this room already moved to a new room")
        if old_secret is None:
            raise ValueError("room is locked: unlock the identity")
        if not running:
            raise ValueError("chat is not enabled")
        if full:
            raise ValueError(f"at most {constants.MAX_ROOMS} rooms; leave one first")
        members = [m["pubkey"] for m in self.room_members(room_id)["members"] if m["pubkey"] != pubkey]
        name = entry["name"]
        secret = room.new_room_secret()
        rk = room.derive_private_room(secret, name)
        self._keep_secret(rk, secret, me)
        self._add_room({"id": rk.room_id, "kind": "private", "name": name, "open": True, "notify_closed": "none",
                        "owner": me, "owner_at": 0})
        self._update_room(room_id, moved_to=rk.room_id)
        self._sync_touch("room:" + rk.room_id)
        self._sync_touch("room:" + room_id)
        self._post_room_meta(rk)
        sealed = room.seal_rotation(old_secret, room.encode_invite(secret, name, owner=me))
        notified, failed = [], []
        for m in members:
            try:
                res = self.send_dm(m, ROTATE_TEXT.format(name=name),
                                   extra_tags=[[constants.ROOM_ROTATE_TAG, room_id, sealed]])
                ok = any(st["status"] == "ok" for st in res["relays"].values())
            except (ValueError, ConnectionError):
                ok = False
            (notified if ok else failed).append(m)
        return {"old_room": room_id, "room": self._public_room(rk.room_id), "notified": notified, "failed": failed,
                "note": SILENT_MEMBERS_NOTE}

    @staticmethod
    def _rotate_tag(rumor: dict):
        """(old room id, sealed invite) of an lt-room-rotate DM, else None."""
        for t in rumor.get("tags") or []:
            if (isinstance(t, list) and len(t) >= 3 and t[0] == constants.ROOM_ROTATE_TAG and is_hex64(t[1])
                    and isinstance(t[2], str)):
                return t[1], t[2]
        return None

    def _on_room_rotate(self, sender: str, old_id: str, sealed: str) -> bool:
        """A DM moving the members of a private room: followed only when its sender owns the old room (as this
        device knows it) and the sealed invite opens with the old room secret. The old room stays read-only. Only an owner
        known from the room's creation or its invite code (owner_at 0) moves members: an owner learned from an in-room
        claim could be a member who backdated the claim, so its rotate DM stays a plain message."""
        entry = self._room_entry(old_id)
        if entry is None or entry["kind"] != "private" or entry.get("moved_to"):
            return False
        owner = entry.get("owner")
        if not owner or owner != sender or entry.get("owner_at") != 0:
            return False
        with self._state_lock:
            old_secret = self._room_secrets.get(old_id)
            full = len(self._settings["rooms"]) >= constants.MAX_ROOMS
            moved_by_owner = sum(1 for r in self._settings["rooms"] if r.get("moved_to") and r.get("owner") == owner)
        if moved_by_owner >= constants.ROTATE_MAX_PER_OWNER:
            return False            # a chain of moves would fill the room list
        if old_secret is None:
            return False
        try:
            info = room.decode_invite_info(room.open_rotation(old_secret, sealed))
        except ValueError:
            return False
        if info["owner"] not in (None, owner):
            return False
        name = info["name"] or entry["name"]
        rk = room.derive_private_room(info["secret"], name)
        if rk.room_id == old_id:
            return False
        target = self._room_entry(rk.room_id)
        if target is not None and (target.get("moved_to") or target.get("kind") != "private"):
            return False            # a room already moved (A -> B -> A would loop) or not a private room
        try:
            if target is None:
                if full:
                    return False
                self._keep_secret(rk, info["secret"], owner)
                self._add_room({"id": rk.room_id, "kind": "private", "name": name, "open": bool(entry["open"]),
                                "notify_closed": entry["notify_closed"], "owner": owner, "owner_at": 0, "joined_by": "moved"})
            self._update_room(old_id, moved_to=rk.room_id)
        except (ValueError, RuntimeError):
            return False
        self._sync_touch("room:" + rk.room_id)
        self._sync_touch("room:" + old_id)
        return True

    # ------------------------------------------------------------------ multi-device sync (sync.py)
    def _load_sync_schedule(self) -> sync.SyncSchedule:
        try:
            state = json.loads(self.store.get_meta(SYNC_STATE_KEY) or "{}")
            last_full, last_sent = int(state.get("last_full", 0)), int(state.get("last_sent", 0))
        except (ValueError, TypeError, AttributeError, RuntimeError):
            last_full = last_sent = 0
        sched = sync.SyncSchedule(last_full=last_full)
        sched.last_sent = last_sent
        stamps = [v[0] for v in self._sync_ledger().values()]
        if stamps and max(stamps) >= last_sent:            # a change that did not go out before the last exit
            sched.changed(int(self._clock()))
        return sched

    def _sync_ledger(self) -> dict:
        """{entry key: [updated_at, deleted]} (cached; stamps only, never a value)."""
        with self._state_lock:
            if self._sync_ledger_cache is None:
                led = {}
                try:
                    raw = json.loads(self.store.get_meta(SYNC_LEDGER_KEY) or "{}")
                except (ValueError, TypeError, RuntimeError):
                    raw = {}
                for k, v in raw.items() if isinstance(raw, dict) else ():
                    if (sync.valid_key(k) and isinstance(v, list) and len(v) == 2 and isinstance(v[0], int)
                            and v[1] in (0, 1)):
                        led[k] = [v[0], v[1]]
                self._sync_ledger_cache = led
            return self._sync_ledger_cache

    def _sync_record(self, stamps: dict) -> None:
        """Save stamps {key: (updated_at, deleted)}; tombstones older than SYNC_TOMBSTONE_TTL_SEC are forgotten."""
        if not stamps:
            return
        with self._state_lock:
            led = self._sync_ledger()
            for k, (ts, deleted) in stamps.items():
                led[k] = [int(ts), 1 if deleted else 0]
            cutoff = int(self._clock()) - constants.SYNC_TOMBSTONE_TTL_SEC
            for k in [k for k, v in led.items() if v[1] and v[0] < cutoff]:
                del led[k]
            data = json.dumps(led, separators=(",", ":"), sort_keys=True)
        try:
            self.store.set_meta(SYNC_LEDGER_KEY, data)
        except (RuntimeError, OSError):
            pass

    def _sync_touch(self, key: str, *, deleted: bool = False) -> None:
        """A local change of a synced entry: stamp it (always after its previous stamp) and schedule a publish."""
        if not sync.valid_key(key):
            return
        now = int(self._clock())
        with self._state_lock:
            old = self._sync_ledger().get(key)
            ts = max(now, old[0] + 1) if old else now
            self._sync_record({key: (ts, deleted)})
            self._sync_schedule.changed(now)

    def _sync_local(self) -> dict:
        """Every synced entry as this device holds it ({key: {value, updated_at, deleted}}), tombstones included.
        Private room secrets are in it (memory only): it is only ever encrypted or compared."""
        with self._state_lock:
            led = {k: list(v) for k, v in self._sync_ledger().items()}
            settings = json.loads(json.dumps(self._settings))
            room_secrets = dict(self._room_secrets)

        def stamp(key, fallback):
            v = led.get(key)
            return v[0] if v and not v[1] else int(fallback or 0)

        out = {}
        try:
            contacts = self.store.get_contacts()
            mutes = self.store.list_mutes(moderation.MUTE_SOURCE)
        except RuntimeError:
            contacts, mutes = {}, []
        for pk, c in contacts.items():
            key = "contact:" + pk
            if sync.valid_key(key):
                out[key] = sync.ledger_entry({"nickname": c["nickname"], "note": c["note"], "origin": c["origin"]},
                                             stamp(key, c["updated_at"]))
        for m in mutes:
            key = f"mute:{m['target_type']}:{m['target']}"
            if sync.valid_key(key):
                out[key] = sync.ledger_entry({"reason": (m.get("reason") or "")[:sync.MAX_REASON]},
                                             stamp(key, m.get("updated_at")))
        for r in settings["rooms"]:
            key = "room:" + r["id"]
            if r["kind"] == "named":
                value = {"kind": "named", "name": r["name"]}
            elif r["kind"] == "private" and r["id"] in room_secrets:
                value = {"kind": "private", "name": r["name"], "secret": room_secrets[r["id"]].hex(),
                         "owner": r.get("owner"), "moved_to": r.get("moved_to")}
            else:
                continue
            out[key] = sync.ledger_entry(value, stamp(key, 0))
        for name in sync.SYNCED_SETTINGS:
            key = "setting:" + name
            out[key] = sync.ledger_entry(settings[name], stamp(key, 0))
        for key, (ts, deleted) in led.items():
            if deleted and key not in out:
                out[key] = sync.ledger_entry(None, ts, deleted=True)
        return out

    def _sync_entries(self, kind: str, since: int = 0) -> dict:
        """The entries a publish carries: all of them ("full"), or those stamped at or after since ("delta")."""
        entries = self._sync_local()
        if kind == "delta":
            entries = {k: e for k, e in entries.items() if e["updated_at"] >= since}
        return entries

    def _sync_on(self) -> bool:
        with self._state_lock:
            return bool(self._settings["sync_devices"])

    def _sync_ready(self) -> bool:
        with self._state_lock:
            ready = self._pool is not None and self._sk is not None
        return ready and any(h["connected"] for h in self.relay_health())

    def _sync_send(self, kind: str, now: int) -> bool:
        """Publish one bundle as self-addressed gift wraps (to the owner's inbox relays, else the room relays). True
        when every wrap was accepted by at least one relay."""
        entries = self._sync_entries(kind, self._sync_schedule.last_sent)
        self._sync_last = {"wraps": 0, "entries": len(entries)}
        if kind == "delta" and not entries:
            return True
        sk = self._require_sk()
        with self._state_lock:
            targets = list(self._settings["dm_relays"]) or list(self._settings["relays"])
        ok_all = True
        for chunk in sync.encode_chunks(entries, sync.self_conversation_key(sk)):
            rumor, wrap = sync.wrap_sync(sk, chunk, now=now)
            self._remember(rumor["id"], None)
            self._remember(wrap["id"], None, wrap["sig"])
            acks = self._publish_to(wrap, targets)
            self._sync_last["wraps"] += 1
            ok_all = ok_all and any(st["status"] == "ok" for st in acks.values())
        return ok_all

    def _sync_done(self, kind: str, now: int, ok: bool) -> None:
        if not ok:
            self._sync_schedule.failed(now)
            return
        self._sync_schedule.published(kind, now)
        state = {"last_full": int(self._sync_schedule.last_full), "last_sent": int(self._sync_schedule.last_sent)}
        try:
            self.store.set_meta(SYNC_STATE_KEY, json.dumps(state, separators=(",", ":")))
        except (RuntimeError, OSError):
            pass

    def _sync_tick(self):
        """One pass of the sync schedule. -> the kind published ("delta" or "full"), else None."""
        if not self._sync_on():
            return None
        now = int(self._clock())
        with self._sync_lock:
            kind = self._sync_schedule.due(now)
            if kind is None or not self._sync_ready():
                return None
            try:
                ok = bool(self._sync_send(kind, now))
            except (ValueError, RuntimeError, ConnectionError):
                ok = False
            self._sync_done(kind, now, ok)
        return kind if ok else None

    def _sync_loop(self, halt: threading.Event) -> None:
        while not (halt.wait(constants.SYNC_TICK_SEC) or self._stop.is_set()):
            try:
                self._sync_tick()
            except Exception:
                self.errors += 1

    def sync_now(self, full: bool = True) -> dict:
        """Publish the bundle now (the whole one, or what changed since the last publish). -> {kind, ok, wraps,
        entries}. ValueError while sync_devices is off, the chat is off or the key is locked."""
        self._check_open()
        if not self._sync_on():
            raise ValueError("multi-device sync is off")
        self._require_sk()
        with self._state_lock:
            if self._pool is None:
                raise ValueError("chat is not enabled")
        if not any(h["connected"] for h in self.relay_health()):
            raise ConnectionError("Disconnected from all relays")
        kind = "full" if full else "delta"
        now = int(self._clock())
        with self._sync_lock:
            ok = self._sync_send(kind, now)
            self._sync_done(kind, now, ok)
            return {"kind": kind, "ok": ok, **self._sync_last}

    def _on_sync_rumor(self, sk: bytes, res: dict) -> bool:
        """A sync rumor: applied only when sealed by the owner's own key and sync_devices is on."""
        rumor = res["rumor"]
        with self._state_lock:
            me = self._pubkey
        if res["seal_pubkey"] != me or rumor["pubkey"] != me:
            with self._state_lock:
                self.sync_rejected += 1
            return False
        self._remember(rumor["id"], None)
        if not self._sync_on():
            return True
        try:
            entries = sync.decode_payload(rumor["content"], sync.self_conversation_key(sk),
                                          now=int(self._clock()))
        except sync.SyncError:
            with self._state_lock:
                self.sync_rejected += 1
            return False
        self._sync_apply(entries)
        return True

    def _sync_apply(self, entries: dict) -> int:
        """Merge received entries (newest wins per entry) and apply the winners. -> how many were applied. Applying
        does not schedule a publish: the entries already travel."""
        wins = sync.merge(self._sync_local(), entries, int(self._clock()))
        done = {}
        for key, e in sorted(wins.items()):
            try:
                ok = self._sync_apply_one(key, e)
            except (ValueError, RuntimeError, OSError):
                ok = False
            if ok:
                done[key] = (e["updated_at"], e["deleted"])
        self._sync_record(done)
        if done:
            self._notify()
        return len(done)

    def _sync_apply_one(self, key: str, e: dict) -> bool:
        section, _, rest = key.partition(":")
        v, deleted = e["value"], e["deleted"]
        if section == "contact":
            if deleted:
                self.store.delete_contact(rest)
            else:
                self.store.upsert_contact(rest, v["nickname"], v["note"], updated_at=e["updated_at"],
                                          origin=v["origin"])
                with self._write_lock:
                    self.store.promote_request(rest)
            return True
        if section == "mute":
            target_type, _, target = rest.partition(":")
            if deleted:
                self.store.remove_mute(moderation.MUTE_SOURCE, target_type, target)
            else:
                self.store.set_mute(moderation.MUTE_SOURCE, target_type, target, v["reason"])
            return True
        if section == "setting":
            if not deleted:
                with self._state_lock:
                    self._save_settings({**self._settings, rest: v})
            return True
        if section != "room":
            return False
        entry = self._room_entry(rest)
        if deleted:
            if entry is not None:
                self._leave_room(rest)
            return True
        if v["kind"] == "named":
            if entry is None:
                self._add_room({"id": rest, "kind": "named", "name": v["name"], "open": True, "notify_closed": "none",
                                "joined_by": "synced"})
            return True
        owner = (entry or {}).get("owner") or v["owner"]
        moved_to = (entry or {}).get("moved_to") or v["moved_to"]
        if entry is None:
            with self._state_lock:
                if len(self._settings["rooms"]) >= constants.MAX_ROOMS:
                    return False
            secret = bytes.fromhex(v["secret"])
            self._keep_secret(room.derive_private_room(secret, v["name"]), secret, owner)
            new = {"id": rest, "kind": "private", "name": v["name"], "open": True, "notify_closed": "none",
                   "joined_by": "synced"}
            if owner:
                new.update(owner=owner, owner_at=0)
            if moved_to:
                new["moved_to"] = moved_to
            self._add_room(new)
            return True
        changes = {}
        if owner and (entry.get("owner") != owner or entry.get("owner_at", 0)):
            changes.update(owner=owner, owner_at=0)
        if moved_to and entry.get("moved_to") != moved_to:
            changes["moved_to"] = moved_to
        if changes:
            self._update_room(rest, **changes)
        return True
