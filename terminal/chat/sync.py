"""Multi-device sync of Libre Chat: one key on several devices keeps the same contacts, mutes, rooms (private room
secrets included), `dm_strangers` and `card_epoch`.

Nothing new is visible to relays: the bundle travels as an ordinary gift wrap addressed to the owner's own key (what a
DM self-copy looks like), whose sealed rumor has kind KIND_SYNC instead of 14. Its content is the bundle encrypted with
NIP-44 under the self conversation key (dm.dm_conversation_key(sk, own pubkey)), so a room secret in it sits inside
three encryption layers. Every reader before this version refuses a KIND_SYNC rumor. A receiving device applies a
bundle only when the seal was signed by its own key.

A bundle maps entry keys to {value, updated_at, deleted}:
    contact:<pubkey>             {nickname, note, origin}
    mute:<pubkey|event|word>:<target>   {reason}
    room:<room id>               {kind: "named", name} | {kind: "private", name, secret (hex), owner, moved_to}
    setting:dm_strangers | setting:card_epoch   the value itself
Merging is newest-wins per entry (`merge`): a tombstone (deleted) wins a tie, other ties go to the larger canonical
value, so every device settles on the same entry. Unknown sections, unknown settings, malformed entries, values that
fail their checks and stamps far in the future are ignored.

A pure library: no networking, no storage. Neither SyncError nor anything else here ever carries key material or
plaintext.
"""

import json
import time

from . import constants, crypto, dm, moderation, room
from .events import is_hex64

__all__ = ["SyncError", "SyncSchedule", "SECTIONS", "SYNCED_SETTINGS", "ledger_entry", "wire_entry", "valid_key",
           "clean_entry", "merge", "self_conversation_key", "encode_chunks", "decode_payload", "wrap_sync"]

BUNDLE_VERSION = 1
SECTIONS = ("contact", "mute", "room", "setting")
SYNCED_SETTINGS = ("dm_strangers", "card_epoch")
MUTE_TYPES = ("pubkey", "event", "word")
CONTACT_ORIGINS = ("", "card", "hello", "accepted")
MAX_NICKNAME = 64
MAX_NOTE = 256
MAX_REASON = 256


class SyncError(ValueError):
    """A bundle that does not open with this key or is not a well-formed bundle."""


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True)


def ledger_entry(value, updated_at: int, *, deleted: bool = False) -> dict:
    """One entry as a device holds it: {value, updated_at, deleted} (a tombstone has no value)."""
    return {"value": None if deleted else value, "updated_at": int(updated_at), "deleted": bool(deleted)}


wire_entry = ledger_entry                  # the same shape travels in a bundle


# ------------------------------------------------------------------------------------------------ entry checks
def valid_key(key) -> bool:
    """A key of a known section with a well-formed target."""
    if not isinstance(key, str) or len(key) > 200:
        return False
    section, _, rest = key.partition(":")
    if section == "contact":
        return is_hex64(rest)
    if section == "room":
        return is_hex64(rest) and rest != constants.GLOBAL_CHANNEL_ID
    if section == "setting":
        return rest in SYNCED_SETTINGS
    if section == "mute":
        kind, _, target = rest.partition(":")
        if kind in ("pubkey", "event"):
            return is_hex64(target)
        return kind == "word" and moderation.clean_word(target) == target
    return False


def _text(v, cap: int, *, empty: bool = True) -> bool:
    return isinstance(v, str) and len(v) <= cap and (empty or bool(v.strip())) and not any(
        ord(c) < 32 or ord(c) == 127 for c in v)


def _valid_room(room_id: str, v) -> bool:
    if not isinstance(v, dict):
        return False
    try:
        if v.get("kind") == "named":
            if set(v) != {"kind", "name"}:
                return False
            rk = room.derive_room(constants.ROOM_SEED, room.normalize_slug(v["name"]))
            return rk.kind == "named" and rk.slug == v["name"] and rk.room_id == room_id
        if v.get("kind") == "private":
            if set(v) != {"kind", "name", "secret", "owner", "moved_to"}:
                return False
            secret, name = v["secret"], v["name"]
            if not is_hex64(secret) or not isinstance(name, str) or room.clean_room_name(name) != name or not name:
                return False
            for opt in (v["owner"], v["moved_to"]):
                if opt is not None and not is_hex64(opt):
                    return False
            if v["moved_to"] == room_id:
                return False
            return room.derive_private_room(bytes.fromhex(secret), name).room_id == room_id
    except (ValueError, TypeError):
        return False
    return False


def _valid_value(key: str, v) -> bool:
    section, _, rest = key.partition(":")
    if section == "contact":
        return (isinstance(v, dict) and set(v) == {"nickname", "note", "origin"}
                and _text(v["nickname"], MAX_NICKNAME, empty=False) and v["nickname"] == v["nickname"].strip()
                and _text(v["note"], MAX_NOTE) and v["origin"] in CONTACT_ORIGINS)
    if section == "mute":
        return isinstance(v, dict) and set(v) == {"reason"} and _text(v["reason"], MAX_REASON)
    if section == "room":
        return _valid_room(rest, v)
    if rest == "dm_strangers":
        return v in constants.DM_STRANGERS
    if rest == "card_epoch":
        return isinstance(v, int) and not isinstance(v, bool) and 0 <= v < 2 ** 32
    return False


def clean_entry(key, e, now: int):
    """A received entry checked against its key: {value, updated_at, deleted}, or None when it is ignored."""
    if not valid_key(key) or not isinstance(e, dict) or set(e) != {"value", "updated_at", "deleted"}:
        return None
    ts, deleted = e["updated_at"], e["deleted"]
    if not isinstance(ts, int) or isinstance(ts, bool) or not isinstance(deleted, bool):
        return None
    if not 0 <= ts <= now + constants.MAX_FUTURE_SKEW_SEC:
        return None
    if deleted:
        return ledger_entry(None, ts, deleted=True)
    if not _valid_value(key, e["value"]):
        return None
    return ledger_entry(e["value"], ts)


def _rank(e: dict) -> tuple:
    """Order of two versions of one entry: newer first, then a tombstone, then the larger canonical value."""
    return e["updated_at"], e["deleted"], _json(e["value"])


def merge(local: dict, incoming: dict, now: int) -> dict:
    """The incoming entries that win over the local ones (newest-wins per entry). -> {key: clean entry}; apply them
    and record their stamps. A tombstone for a key unknown here is kept too, so an older value cannot come back."""
    out = {}
    if not isinstance(incoming, dict):
        return out
    for key, e in incoming.items():
        e = clean_entry(key, e, int(now))
        if e is None:
            continue
        cur = local.get(key)
        if cur is not None and _rank(e) <= _rank(cur):
            continue
        out[key] = e
    return out


# ------------------------------------------------------------------------------------------------ codec
def self_conversation_key(sk: bytes) -> bytes:
    """The key the bundle is encrypted under: derived (HKDF, own label) from the owner's conversation key with
    themselves, so a sync bundle and a self-addressed DM never share a key."""
    base = dm.dm_conversation_key(sk, crypto.get_public_key(sk).hex())
    return crypto.hkdf_expand(crypto.hkdf_extract(b"libre-terminal/sync/v1", base), b"sync-bundle", 32)


def encode_chunks(entries: dict, conv_key: bytes) -> list[str]:
    """The bundle as NIP-44 payloads of at most SYNC_CHUNK_BYTES of JSON each (one entry larger than that goes
    alone), so every wrap stays the size of an ordinary DM self-copy."""
    chunks, cur, size = [], {}, 0
    overhead = len(_json({"v": BUNDLE_VERSION, "e": {}}).encode("utf-8"))
    for key in sorted(entries):
        piece = len(_json({key: entries[key]}).encode("utf-8"))
        if cur and size + piece > constants.SYNC_CHUNK_BYTES - overhead:
            chunks.append(cur)
            cur, size = {}, 0
        cur[key] = entries[key]
        size += piece
    if cur or not chunks:
        chunks.append(cur)
    return [crypto.nip44_encrypt(_json({"v": BUNDLE_VERSION, "e": c}), conv_key) for c in chunks]


def decode_payload(payload, conv_key: bytes, *, now: int | None = None) -> dict:
    """One received chunk -> its raw entries (checked one by one by merge). SyncError when it does not open or is not
    a bundle; entries stamped beyond now + the allowed clock skew are left out."""
    if not isinstance(payload, str) or not payload or len(payload) > constants.SYNC_MAX_PAYLOAD_CHARS:
        raise SyncError("not a sync bundle")
    try:
        obj = json.loads(crypto.nip44_decrypt(payload, conv_key))
    except Exception:
        raise SyncError("the sync bundle does not open with this key") from None
    if (not isinstance(obj, dict) or obj.get("v") != BUNDLE_VERSION or not isinstance(obj.get("e"), dict)
            or len(obj["e"]) > constants.SYNC_MAX_ENTRIES):
        raise SyncError("not a sync bundle")
    limit = (int(time.time()) if now is None else int(now)) + constants.MAX_FUTURE_SKEW_SEC
    return {k: v for k, v in obj["e"].items()
            if not (isinstance(v, dict) and isinstance(v.get("updated_at"), int) and v["updated_at"] > limit)}


def wrap_sync(sk: bytes, payload: str, *, now: int | None = None) -> tuple[dict, dict]:
    """One chunk -> (rumor, gift wrap addressed to the owner's own key). The rumor (kind KIND_SYNC) is dated like a
    DM rumor; the seal and the wrap carry the usual randomized timestamps."""
    me = crypto.get_public_key(sk).hex()
    created = int(time.time()) if now is None else int(now)
    tags = [[constants.SYNC_TAG, str(BUNDLE_VERSION)]]
    rumor = {"pubkey": me, "created_at": created, "kind": constants.KIND_SYNC, "tags": tags, "content": payload}
    rumor = {"id": crypto.compute_event_id(me, created, constants.KIND_SYNC, tags, payload), **rumor}
    return rumor, dm.wrap_dm(sk, me, rumor, now=now)


# ------------------------------------------------------------------------------------------------ schedule
class SyncSchedule:
    """When to publish: a delta once changes have been quiet for `debounce` seconds (or `max_delay` after the first
    of a stream of changes), the whole bundle every `full_every` seconds (at once when it never went out), and after a
    publish no relay accepted, nothing for `retry` seconds. Times are plain seconds from an injectable clock."""

    def __init__(self, *, debounce: float = constants.SYNC_DEBOUNCE_SEC, max_delay: float = constants.SYNC_MAX_DELAY_SEC,
                 full_every: float = constants.SYNC_FULL_EVERY_SEC, retry: float = constants.SYNC_RETRY_SEC,
                 last_full: float = 0):
        self.debounce, self.max_delay, self.full_every, self.retry = debounce, max_delay, full_every, retry
        self.last_full = last_full
        self.last_sent = last_full          # deltas carry entries stamped at or after this
        self.first_change = None
        self.last_change = None
        self.retry_at = 0

    def changed(self, now: float) -> None:
        if self.first_change is None:
            self.first_change = now
        self.last_change = now

    def due(self, now: float):
        """"full", "delta" or None."""
        if now < self.retry_at:
            return None
        if not self.last_full or now - self.last_full >= self.full_every:
            return "full"
        if self.first_change is not None and (now - self.last_change >= self.debounce
                                              or now - self.first_change >= self.max_delay):
            return "delta"
        return None

    def published(self, kind: str, now: float) -> None:
        if kind == "full":
            self.last_full = now
        self.last_sent = now
        self.first_change = self.last_change = None
        self.retry_at = 0

    def failed(self, now: float) -> None:
        self.retry_at = now + self.retry

