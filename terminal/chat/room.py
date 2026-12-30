"""Closed rooms over NIP-28 kind 42: every room event is a signed inner event (kind 42 message or kind 5 deletion)
encrypted with NIP-44 v2 to the room key and carried by an outer kind 42 signed by a one-time key.

Three kinds of room, all wrapped the same way:
  global   the key derived from the public seed (constants.ROOM_SEED) and the slug "global";
  named    the key derived from the seed and a normalised slug: anyone running Libre Terminal who knows the name enters;
  private  the key derived from the seed and 32 random bytes (the room secret), shared as an invite code
           (`ltroom1...`, bech32 TLV: 0 = secret, 1 = display name); only holders of the code can read or post.
Other Nostr apps and indexers only see an opaque kind 42 tagged with the room id (the room key's public key). The outer
key is derived from the author's key and the inner id, so the author (on any of their devices) can later sign a plain
kind-5 deletion of the outer wrap without keeping any state. Removing a member from a private room means creating a new
room: a room secret cannot be revoked.

Owner and rotation: the creator of a private room is its owner. Invite codes carry the owner's public key (TLV 2;
earlier versions skip it) and the owner posts a signed inner `lt-room-meta` event (kind KIND_ROOM_META, which earlier
versions drop) naming itself. When the owner removes a member, the remaining members get the new room's invite
sealed under the old room secret (seal_rotation), so the new secret is never written in plain anywhere, not even in
the DM rows that carry it.

A pure library: no networking, no storage. `unwrap_room_event` checks every layer in a fixed order and raises
`RoomDecryptError` (the payload does not decrypt with this room key) or `RoomInvalidError` (anything else). Neither
error message ever carries key material or plaintext.
"""

import json
import re
import secrets
from typing import NamedTuple

from . import constants, crypto, events, moderation
from .events import is_hex64

__all__ = ["RoomDecryptError", "RoomInvalidError", "RoomKey", "INNER_KINDS", "derive_room", "derive_private_room",
           "new_room_secret", "normalize_slug", "clean_room_name", "encode_invite", "decode_invite",
           "derive_ephemeral_key", "wrap_room_event", "unwrap_room_event", "decode_invite_info", "seal_rotation",
           "open_rotation", "build_room_meta", "meta_owner"]

INNER_KINDS = frozenset({constants.KIND_CHANNEL_MESSAGE, constants.KIND_DELETE, constants.KIND_ROOM_META})
_SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_SPACES = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")


class RoomDecryptError(ValueError):
    """The room wrap does not decrypt with this room key."""


class RoomInvalidError(ValueError):
    """The event is not a well-formed room wrap for this room."""


class RoomKey(NamedTuple):
    slug: str                           # "" for a private room
    sk: bytes
    pk: bytes
    room_id: str
    kind: str = "global"                # global | named | private
    name: str = constants.GLOBAL_ROOM_NAME

    def __repr__(self) -> str:          # never print the room key
        return f"RoomKey(kind={self.kind!r}, room_id={self.room_id!r})"

    __str__ = __repr__


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def derive_room(seed_hex: str = constants.ROOM_SEED, slug: str = constants.GLOBAL_ROOM_SLUG) -> RoomKey:
    """The room key pair of a slug: sk = HKDF(seed, "libre-terminal/room/<slug>/v1"), room_id = hex public key."""
    if not isinstance(seed_hex, str) or not _HEX64.fullmatch(seed_hex):
        raise ValueError("room seed must be 64 lowercase hex characters")
    if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
        raise ValueError("room slug must be 1 to 64 characters of a-z, 0-9, _ and -")
    sk = crypto.derive_secp256k1_key(bytes.fromhex(seed_hex), f"libre-terminal/room/{slug}/v1".encode())
    pk = crypto.get_public_key(sk)
    if slug == constants.GLOBAL_ROOM_SLUG:
        return RoomKey(slug, sk, pk, pk.hex(), "global", constants.GLOBAL_ROOM_NAME)
    return RoomKey(slug, sk, pk, pk.hex(), "named", slug)


def normalize_slug(name) -> str:
    """A room name typed by a person -> its slug (trimmed, lower case, spaces as "-"); ValueError when not a slug."""
    if not isinstance(name, str):
        raise ValueError("room name must be text")
    slug = _SPACES.sub("-", name.strip().lower())
    if not _SLUG.fullmatch(slug):
        raise ValueError("room name must be 1 to 64 characters of a-z, 0-9, _ and - (spaces become -)")
    return slug


def clean_room_name(name) -> str:
    """A private room display name: control and direction characters removed, trimmed, at most 32 UTF-8 bytes."""
    if name is None:
        return ""
    if not isinstance(name, str):
        raise ValueError("room name must be text")
    s = _SPACES.sub(" ", _CONTROL.sub("", name)).strip()
    raw = s.encode("utf-8")
    if len(raw) > constants.MAX_ROOM_NAME_BYTES:
        s = raw[:constants.MAX_ROOM_NAME_BYTES].decode("utf-8", "ignore").strip()
    return s


def new_room_secret() -> bytes:
    """32 random bytes: the secret of a new private room."""
    return secrets.token_bytes(32)


def derive_private_room(secret: bytes, name: str = "", seed_hex: str = constants.ROOM_SEED) -> RoomKey:
    """The room key pair of a private room: sk = HKDF(seed || secret, "libre-terminal/private-room/v1")."""
    if not isinstance(secret, (bytes, bytearray)) or len(secret) != 32:
        raise ValueError("room secret must be 32 bytes")
    if not isinstance(seed_hex, str) or not _HEX64.fullmatch(seed_hex):
        raise ValueError("room seed must be 64 lowercase hex characters")
    sk = crypto.derive_secp256k1_key(bytes.fromhex(seed_hex) + bytes(secret), constants.PRIVATE_ROOM_INFO)
    pk = crypto.get_public_key(sk)
    return RoomKey("", sk, pk, pk.hex(), "private", clean_room_name(name))


def encode_invite(secret: bytes, name: str = "", *, owner: str | None = None) -> str:
    """The invite code of a private room: bech32 "ltroom" with TLV 0 = secret (32 bytes), 1 = display name, 2 = the
    owner's public key (32 bytes; earlier versions skip it)."""
    if not isinstance(secret, (bytes, bytearray)) or len(secret) != 32:
        raise ValueError("room secret must be 32 bytes")
    if owner is not None and not is_hex64(owner):
        raise ValueError("owner must be 64 lowercase hex characters")
    data = crypto._tlv(0, bytes(secret))
    clean = clean_room_name(name)
    if clean:
        data += crypto._tlv(1, clean.encode("utf-8"))
    if owner:
        data += crypto._tlv(2, bytes.fromhex(owner))
    return crypto._bech32_encode(constants.INVITE_HRP, data)


def decode_invite(code) -> tuple[bytes, str]:
    """An invite code -> (secret, display name). ValueError (never echoing the code) when it is not one."""
    info = decode_invite_info(code)
    return info["secret"], info["name"]


def decode_invite_info(code) -> dict:
    """An invite code -> {secret, name, owner (hex or None)}. ValueError (never echoing the code) when it is not one."""
    try:
        if not isinstance(code, str):
            raise ValueError
        hrp, raw = crypto._bech32_decode_bytes(code.strip())
        if hrp != constants.INVITE_HRP:
            raise ValueError
        tlv = crypto._parse_tlv(raw)
        secret = tlv.get(0, [b""])[0]
        if len(secret) != 32:
            raise ValueError
        name_raw = tlv.get(1, [b""])[0]
        if len(name_raw) > constants.MAX_ROOM_NAME_BYTES:
            raise ValueError
        name = clean_room_name(name_raw.decode("utf-8"))
        owner_raw = tlv.get(2, [b""])[0]
        if owner_raw and len(owner_raw) != 32:
            raise ValueError
        owner = owner_raw.hex() if owner_raw else None
        if owner is not None and crypto._lift_x(int.from_bytes(owner_raw, "big")) is None:
            raise ValueError
    except (ValueError, TypeError, UnicodeDecodeError):
        raise ValueError("not a valid room invite code") from None
    return {"secret": secret, "name": name, "owner": owner}


def _rotation_key(old_secret: bytes) -> bytes:
    if not isinstance(old_secret, (bytes, bytearray)) or len(old_secret) != 32:
        raise ValueError("room secret must be 32 bytes")
    return crypto.hkdf_expand(crypto.hkdf_extract(bytes.fromhex(constants.ROOM_SEED), bytes(old_secret)),
                              constants.ROOM_ROTATE_INFO, 32)


def seal_rotation(old_secret: bytes, invite: str) -> str:
    """The new room's invite code, NIP-44 encrypted under a key derived from the old room secret (what the rotate DM
    carries: only members of the old room can open it, and it is never stored in plain)."""
    decode_invite_info(invite)
    return crypto.nip44_encrypt(invite, _rotation_key(old_secret))


def open_rotation(old_secret: bytes, sealed) -> str:
    """seal_rotation reversed. ValueError (without key material or plaintext) when it does not open or is no invite."""
    try:
        if not isinstance(sealed, str) or len(sealed) > constants.MAX_TAG_ELEM_BYTES:
            raise ValueError
        code = crypto.nip44_decrypt(sealed, _rotation_key(old_secret))
        decode_invite_info(code)
    except Exception:
        raise ValueError("not a valid room rotation") from None
    return code


def build_room_meta(owner_sk: bytes, room_id: str, *, created_at: int | None = None) -> dict:
    """The owner's signed inner meta event of a private room: ["lt-room-meta", owner pubkey] (no text)."""
    if not is_hex64(room_id):
        raise ValueError("room id must be 64 lowercase hex characters")
    pub = crypto.get_public_key(owner_sk).hex()
    return events.build_event(owner_sk, constants.KIND_ROOM_META, "",
                              [["e", room_id, "", "root"], [constants.ROOM_META_TAG, pub]], created_at)


def meta_owner(inner: dict) -> str | None:
    """The owner a meta event claims, when the claim is its signer's own (a member cannot name someone else)."""
    if not isinstance(inner, dict) or inner.get("kind") != constants.KIND_ROOM_META:
        return None
    claims = {t[1] for t in inner.get("tags") or []
              if isinstance(t, list) and len(t) >= 2 and t[0] == constants.ROOM_META_TAG}
    return inner["pubkey"] if claims == {inner.get("pubkey")} else None


def derive_ephemeral_key(author_sk: bytes, inner_id: str) -> bytes:
    """The outer signing key of one inner event: HKDF(author_sk, "lt/room-eph/v1/<inner id>")."""
    crypto.get_public_key(author_sk)            # validates the key (ValueError without key material)
    if not is_hex64(inner_id):
        raise ValueError("inner id must be 64 lowercase hex characters")
    return crypto.derive_secp256k1_key(bytes(author_sk), f"lt/room-eph/v1/{inner_id}".encode())


def _explicit_root(ev: dict) -> str | None:
    """The single NIP-10 marked root e tag; None when there is none or two disagree."""
    roots = {t[1] for t in ev.get("tags") or []
             if isinstance(t, list) and len(t) >= 4 and t[0] == "e" and t[3] == "root"}
    return next(iter(roots)) if len(roots) == 1 else None


def wrap_room_event(room: RoomKey, author_sk: bytes, inner: dict, *, created_at: int | None = None,
                    pow_bits: int = 0) -> dict:
    """Signed inner event -> outer kind 42 (signed by derive_ephemeral_key(author_sk, inner id)) carrying the inner
    event NIP-44 encrypted to the room key, tagged only with the room id (plus a NIP-13 nonce when pow_bits > 0)."""
    author_pub = crypto.get_public_key(author_sk).hex()
    if not isinstance(inner, dict) or inner.get("kind") not in INNER_KINDS:
        raise ValueError("inner event must be a room message or deletion")
    ok, why = events.validate_event(inner)
    if not ok:
        raise ValueError(f"invalid inner event: {why}")
    if inner["pubkey"] != author_pub:
        raise ValueError("the inner event must be signed by the author")
    if _explicit_root(inner) != room.room_id:
        raise ValueError("the inner event must name this room as its root")
    if not isinstance(pow_bits, int) or isinstance(pow_bits, bool) or not 0 <= pow_bits <= 32:
        raise ValueError("pow_bits must be 0..32")
    eph_sk = derive_ephemeral_key(author_sk, inner["id"])
    clean = {k: inner[k] for k in ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")}
    content = crypto.nip44_encrypt(_json(clean), crypto.nip44_conversation_key(eph_sk, room.pk))
    ts = inner["created_at"] if created_at is None else int(created_at)
    tags = [["e", room.room_id, "", "root"]]
    if pow_bits > 0:
        outer = moderation.mine_pow_event(eph_sk, constants.KIND_CHANNEL_MESSAGE, content, tags, pow_bits,
                                          created_at=ts, max_attempts=max(200000, 64 << pow_bits))
    else:
        outer = events.build_event(eph_sk, constants.KIND_CHANNEL_MESSAGE, content, tags, ts)
    if len(_json(outer).encode("utf-8")) > constants.ROOM_MAX_OUTER_BYTES:
        raise ValueError(f"wrapped event larger than {constants.ROOM_MAX_OUTER_BYTES} bytes")
    return outer


def unwrap_room_event(room: RoomKey, outer: dict, *, now: int | None = None, raw_bytes_len: int | None = None,
                      genuine: bool = False) -> dict:
    """Open an outer kind 42 of this room. -> {"inner", "room_id", "outer_id", "outer_pubkey", "reply_to"}. genuine: its
    signature was checked already (door.py)."""
    # 1. the outer event: kind, size, id, signature, room root
    if not isinstance(outer, dict) or outer.get("kind") != constants.KIND_CHANNEL_MESSAGE:
        raise RoomInvalidError("not a room wrap")
    ok, _why = events.validate_event(outer, now=now, raw_bytes_len=raw_bytes_len, check_content_limit=False,
                                     max_event_bytes=constants.ROOM_MAX_OUTER_BYTES, verify_sig=not genuine)
    if not ok:
        raise RoomInvalidError("invalid room wrap")
    if _explicit_root(outer) != room.room_id:
        raise RoomInvalidError("room wrap for another room")
    # 2. decrypt with the room key
    try:
        text = crypto.nip44_decrypt(outer["content"], crypto.nip44_conversation_key(room.sk,
                                                                                    bytes.fromhex(outer["pubkey"])))
    except Exception:
        raise RoomDecryptError("the room wrap does not decrypt with this room key") from None
    try:
        inner = json.loads(text)
    except (ValueError, RecursionError):
        raise RoomInvalidError("the inner event is not JSON") from None
    if not isinstance(inner, dict):
        raise RoomInvalidError("the inner event is not an object")
    # 3. the inner event: kind, full validation (2,000-byte text cap included), same room, close in time
    if inner.get("kind") not in INNER_KINDS:
        raise RoomInvalidError("inner kind not allowed")
    ok, _why = events.validate_event(inner, now=now)
    if not ok:
        raise RoomInvalidError("invalid inner event")
    if _explicit_root(inner) != room.room_id:
        raise RoomInvalidError("inner event for another room")
    if abs(outer["created_at"] - inner["created_at"]) > constants.ROOM_MAX_TS_SKEW_SEC:
        raise RoomInvalidError("inner and outer times disagree")
    clean = {k: inner[k] for k in ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")}
    reply_to = events.extract_channel_refs(clean)[1] if clean["kind"] == constants.KIND_CHANNEL_MESSAGE else None
    return {"inner": clean, "room_id": room.room_id, "outer_id": outer["id"], "outer_pubkey": outer["pubkey"],
            "reply_to": reply_to}
