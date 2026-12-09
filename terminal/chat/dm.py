"""Libre Terminal private direct messages, shaped like NIP-17: an unsigned kind-14 rumor, sealed (kind 13, NIP-44 v2,
signed by the sender) and gift-wrapped (kind 1059, NIP-44 v2, signed by a one-time key, p-tagged to the recipient so
AUTH-gated inbox relays serve it to that key only) as NIP-59 describes. NIP-04 is not supported.

Both NIP-44 layers use a Libre Terminal conversation key instead of the plain NIP-44 one:
    conv' = HKDF-Expand(HKDF-Extract(salt = ROOM_SEED bytes, ikm = NIP-44 conversation key), "libre-terminal/dm/v1", 32)
so other Nostr apps can neither read these messages nor send ones that open here (a standard NIP-17 wrap fails to
decrypt and is only counted).

A pure library: no networking, no storage. `unwrap_dm` checks every layer in a fixed order and raises
`DMDecryptError` (the payload does not decrypt with this key: wrong recipient, bad MAC, corrupt NIP-44 data) or
`DMInvalidError` (a structural or protocol violation, such as a rumor claiming another author than its seal). Neither
error message ever carries key material or plaintext.
"""

import json
import secrets
import time

from . import constants, crypto, events
from .events import is_hex64

__all__ = ["DMDecryptError", "DMInvalidError", "dm_conversation_key", "randomized_timestamp", "build_rumor", "wrap_dm",
           "wrap_dm_pair", "unwrap_dm"]

MAX_TIMESTAMP_JITTER_SEC = 172800          # NIP-59: created_at up to two days in the past
_RUMOR_FIELDS = ("id", "pubkey", "created_at", "kind", "tags", "content")


class DMDecryptError(ValueError):
    """The gift wrap or the seal does not decrypt with this key."""


class DMInvalidError(ValueError):
    """The event is not a well-formed NIP-17 / NIP-59 direct message."""


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def randomized_timestamp(now: int | None = None) -> int:
    """now minus 0..48 h (uniform, CSPRNG), so a wrap or seal does not reveal when the message was written."""
    if now is None:
        now = int(time.time())
    return int(now) - secrets.randbelow(MAX_TIMESTAMP_JITTER_SEC + 1)


def _clean_tags(extra_tags) -> list:
    if extra_tags is None:
        return []
    if not isinstance(extra_tags, (list, tuple)) or not all(
            isinstance(t, (list, tuple)) and t and all(isinstance(x, str) for x in t) for t in extra_tags):
        raise ValueError("extra tags must be lists of strings")
    if any(t[0] == "client" for t in extra_tags):
        raise ValueError("client tags are not allowed")
    return [list(t) for t in extra_tags]


def build_rumor(sender_pubkey: str, recipient_pubkey: str, content: str, *, relay: str = "",
                reply_to: str | None = None, extra_tags=None, created_at: int | None = None) -> dict:
    """The unsigned kind-14 chat message (no `sig` key, never published as is)."""
    if not is_hex64(sender_pubkey):
        raise ValueError("sender pubkey must be 64 lowercase hex characters")
    if not is_hex64(recipient_pubkey):
        raise ValueError("recipient pubkey must be 64 lowercase hex characters")
    if not isinstance(content, str):
        raise ValueError("message must be text")
    try:
        size = len(content.encode("utf-8"))
    except UnicodeEncodeError:
        raise ValueError("message is not valid text") from None
    if size > constants.MAX_CONTENT_BYTES:
        raise ValueError(f"message longer than {constants.MAX_CONTENT_BYTES} bytes")
    if not isinstance(relay, str):
        raise ValueError("relay must be text")
    tags = [["p", recipient_pubkey, relay]]
    if reply_to is not None:
        if not is_hex64(reply_to):
            raise ValueError("invalid reply id")
        tags.append(["e", reply_to, relay, "reply"])
    tags += _clean_tags(extra_tags)
    if created_at is None:
        created_at = int(time.time())
    eid = crypto.compute_event_id(sender_pubkey, created_at, constants.KIND_DM, tags, content)
    return {"id": eid, "pubkey": sender_pubkey, "created_at": created_at, "kind": constants.KIND_DM, "tags": tags,
            "content": content}


def dm_conversation_key(sk: bytes, pubkey_hex: str, seed_hex: str = constants.ROOM_SEED) -> bytes:
    """The Libre Terminal conversation key of (sk, pubkey): the NIP-44 key mixed with the public room seed."""
    conv = crypto.nip44_conversation_key(sk, bytes.fromhex(pubkey_hex))
    return crypto.hkdf_expand(crypto.hkdf_extract(bytes.fromhex(seed_hex), conv), constants.DM_KEY_INFO, 32)


def _conv(sk: bytes, pubkey_hex: str) -> bytes:
    return dm_conversation_key(sk, pubkey_hex)


def wrap_dm(sender_sk: bytes, recipient_pubkey: str, rumor: dict, *, now: int | None = None) -> dict:
    """rumor -> kind-13 seal (signed by the sender) -> kind-1059 gift wrap (signed by a fresh one-time key)."""
    if not is_hex64(recipient_pubkey):
        raise ValueError("recipient pubkey must be 64 lowercase hex characters")
    sender_pub = crypto.get_public_key(sender_sk).hex()
    if not isinstance(rumor, dict) or rumor.get("pubkey") != sender_pub or "sig" in rumor:
        raise ValueError("the rumor must be unsigned and written by the sender")
    seal_content = crypto.nip44_encrypt(_json(rumor), _conv(sender_sk, recipient_pubkey))
    seal = events.build_event(sender_sk, constants.KIND_SEAL, seal_content, [], randomized_timestamp(now))
    eph_sk = crypto.generate_secret_key()
    wrap_content = crypto.nip44_encrypt(_json(seal), _conv(eph_sk, recipient_pubkey))
    return events.build_event(eph_sk, constants.KIND_GIFT_WRAP, wrap_content, [["p", recipient_pubkey]],
                              randomized_timestamp(now))


def wrap_dm_pair(sender_sk: bytes, recipient_pubkey: str, content: str, *, relay: str = "",
                 reply_to: str | None = None, extra_tags=None, now: int | None = None) -> tuple[dict, dict, dict]:
    """One rumor, wrapped twice: (rumor, wrap for the recipient, wrap for the sender's own other devices)."""
    sender_pub = crypto.get_public_key(sender_sk).hex()
    rumor = build_rumor(sender_pub, recipient_pubkey, content, relay=relay, reply_to=reply_to, extra_tags=extra_tags,
                        created_at=now)
    return (rumor, wrap_dm(sender_sk, recipient_pubkey, rumor, now=now),
            wrap_dm(sender_sk, sender_pub, rumor, now=now))


def _decrypt(sk: bytes, pubkey_hex: str, payload: str, what: str) -> str:
    try:
        return crypto.nip44_decrypt(payload, _conv(sk, pubkey_hex))
    except Exception:
        raise DMDecryptError(f"the {what} does not decrypt with this key") from None


def _parse(text: str, what: str) -> dict:
    try:
        obj = json.loads(text)
    except (ValueError, RecursionError):
        raise DMInvalidError(f"the {what} is not JSON") from None
    if not isinstance(obj, dict):
        raise DMInvalidError(f"the {what} is not an object")
    return obj


def unwrap_dm(recipient_sk: bytes, wrap_event: dict, *, now: int | None = None,
              kinds=(constants.KIND_DM,)) -> dict:
    """Open a kind-1059 gift wrap addressed to recipient_sk. kinds: the rumor kinds accepted (a sync rumor, kind
    KIND_SYNC, only when the caller asks for it). -> {"rumor", "peer", "reply_to", "seal_pubkey", "wrap_id"}; peer is
    the other side of the conversation."""
    my_pub = crypto.get_public_key(recipient_sk).hex()
    # 1. the wrap: kind, id, signature, addressed to me
    if not isinstance(wrap_event, dict) or wrap_event.get("kind") != constants.KIND_GIFT_WRAP:
        raise DMInvalidError("not a gift wrap")
    ok, _why = events.validate_event(wrap_event, now=now)
    if not ok:
        raise DMInvalidError("invalid gift wrap")
    if not any(len(t) >= 2 and t[0] == "p" and t[1] == my_pub for t in wrap_event["tags"]):
        raise DMInvalidError("gift wrap not addressed to this key")
    # 2. decrypt the wrap
    seal = _parse(_decrypt(recipient_sk, wrap_event["pubkey"], wrap_event["content"], "gift wrap"), "seal")
    # 3. the seal: kind 13, no tags, id, signature
    if seal.get("kind") != constants.KIND_SEAL or seal.get("tags") != []:
        raise DMInvalidError("invalid seal")
    ok, _why = events.validate_event(seal, now=now)
    if not ok:
        raise DMInvalidError("invalid seal")
    # 4. decrypt the seal
    rumor = _parse(_decrypt(recipient_sk, seal["pubkey"], seal["content"], "seal"), "rumor")
    # 5. the rumor: kind 14, unsigned, written by the seal's signer, id, limits
    if rumor.get("kind") not in kinds or "sig" in rumor:
        raise DMInvalidError("invalid rumor")
    if rumor.get("pubkey") != seal["pubkey"]:
        raise DMInvalidError("rumor author differs from the seal signer")
    ok, _why = events.validate_event({**{k: rumor.get(k) for k in _RUMOR_FIELDS}, "sig": "0" * 128}, now=now,
                                     verify_sig=False)
    if not ok or any(k not in rumor for k in _RUMOR_FIELDS):
        raise DMInvalidError("invalid rumor")
    clean = {k: rumor[k] for k in _RUMOR_FIELDS}
    # 6. the conversation partner and the message answered
    if clean["pubkey"] == my_pub:          # a copy of my own message: the thread is its recipient
        peer = next((t[1] for t in clean["tags"] if len(t) >= 2 and t[0] == "p" and is_hex64(t[1])), my_pub)
    else:
        peer = clean["pubkey"]
    reply_to = next((t[1] for t in clean["tags"] if len(t) >= 4 and t[0] == "e" and t[3] == "reply"
                     and is_hex64(t[1])), None)
    if reply_to is None:
        reply_to = next((t[1] for t in clean["tags"] if len(t) >= 2 and t[0] == "e" and is_hex64(t[1])), None)
    return {"rumor": clean, "peer": peer, "reply_to": reply_to, "seal_pubkey": seal["pubkey"],
            "wrap_id": wrap_event["id"]}
