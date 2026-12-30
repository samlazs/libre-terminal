"""Nostr event builders and strict validation of untrusted events for the opt-in chat.

No builder exists for a profile (kind 0), hide (43), mute (44) or mute list (10000): the chat never publishes one.
Builders sign with a 32-byte secret key and never add a `client` tag. `validate_event` never raises: anything a relay
sends is checked for types, sizes, time bounds, the NIP-01 id and the BIP-340 signature before it is used.
"""

import ipaddress
import json
import os
import re
import time
from urllib.parse import urlsplit

from . import constants, crypto

_HEX64 = re.compile(r"[0-9a-f]{64}")
_HEX128 = re.compile(r"[0-9a-f]{128}")
_HOSTNAME = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*")
_LOCAL_WS_HOSTS = ("127.0.0.1", "localhost")


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def is_hex64(v) -> bool:
    return isinstance(v, str) and _HEX64.fullmatch(v) is not None


def _need_hex64(v, what: str) -> str:
    if not is_hex64(v):
        raise ValueError(f"{what} must be 64 lowercase hex characters")
    return v


def _json(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------------------------------------------
# builders
# ---------------------------------------------------------------------------------------------------------------
def build_event(sk: bytes, kind: int, content: str = "", tags=None, created_at: int | None = None) -> dict:
    """A signed NIP-01 event. Tags are copied; a `client` tag is refused (the terminal never identifies itself)."""
    tags = [list(t) for t in (tags or [])]
    if not all(all(isinstance(x, str) for x in t) for t in tags):
        raise TypeError("tags must be lists of strings")
    if any(t and t[0] == "client" for t in tags):
        raise ValueError("client tags are not allowed")
    if created_at is None:
        created_at = int(time.time())
    pubkey = crypto.get_public_key(sk).hex()
    eid = crypto.compute_event_id(pubkey, created_at, kind, tags, content)
    sig = crypto.schnorr_sign(bytes.fromhex(eid), sk).hex()
    return {"id": eid, "pubkey": pubkey, "created_at": created_at, "kind": kind, "tags": tags, "content": content,
            "sig": sig}




def _root_tag(channel_id: str | None) -> list:
    """[["e", channel_id, "", "root"]] when a channel is given (the room a wrapped action belongs to), else []."""
    return [] if channel_id is None else [["e", _need_hex64(channel_id, "channel id"), "", "root"]]


def build_delete(sk: bytes, event_ids, reason: str = "", *, kinds=(constants.KIND_CHANNEL_MESSAGE,),
                 channel_id: str | None = None, created_at: int | None = None) -> dict:
    ids = [_need_hex64(e, "event id") for e in event_ids]
    if not ids:
        raise ValueError("nothing to delete")
    tags = [["e", e] for e in ids] + [["k", str(int(k))] for k in kinds] + _root_tag(channel_id)
    return build_event(sk, constants.KIND_DELETE, reason, tags, created_at)


def build_channel_create(sk: bytes, name: str, about: str = "", picture: str = "", relays=None, *,
                         created_at: int | None = None) -> dict:
    meta = {"name": name, "about": about, "picture": picture}
    if relays:
        meta["relays"] = list(relays)
    return build_event(sk, constants.KIND_CHANNEL_CREATE, _json(meta), [], created_at)


def build_channel_meta(sk: bytes, channel_id: str, name: str, about: str = "", picture: str = "", relay: str = "",
                       *, created_at: int | None = None) -> dict:
    tags = [["e", _need_hex64(channel_id, "channel id"), relay, "root"]]
    return build_event(sk, constants.KIND_CHANNEL_META, _json({"name": name, "about": about, "picture": picture}),
                       tags, created_at)


def build_channel_message(sk: bytes, channel_id: str, content: str, *, relay: str = "", reply_to: str | None = None,
                          reply_pubkey: str | None = None, extra_tags=None, created_at: int | None = None) -> dict:
    """NIP-28 kind 42 with NIP-10 marked e tags: root = the channel, optional reply = the message answered."""
    tags = [["e", _need_hex64(channel_id, "channel id"), relay, "root"]]
    if reply_to:
        tags.append(["e", _need_hex64(reply_to, "reply id"), relay, "reply"])
    if reply_pubkey:
        tags.append(["p", _need_hex64(reply_pubkey, "reply pubkey"), relay])
    tags += [list(t) for t in (extra_tags or [])]
    return build_event(sk, constants.KIND_CHANNEL_MESSAGE, content, tags, created_at)


def build_dm_relays(sk: bytes, relays, *, created_at: int | None = None) -> dict:
    """NIP-17 kind 10050: the relays this key reads its DMs from (tag name `relay`)."""
    urls = [validate_relay_url(r) for r in relays]
    if not urls or len(urls) > constants.MAX_DM_RELAYS:
        raise ValueError(f"between 1 and {constants.MAX_DM_RELAYS} DM relays")
    return build_event(sk, constants.KIND_DM_RELAYS, "", [["relay", u] for u in urls], created_at)


def build_auth_event(sk: bytes, relay_url: str, challenge: str, *, created_at: int | None = None) -> dict:
    """NIP-42 kind 22242 answering a relay's AUTH challenge."""
    if not isinstance(relay_url, str) or not isinstance(challenge, str):
        raise TypeError("relay_url and challenge must be strings")
    return build_event(sk, constants.KIND_AUTH, "", [["relay", relay_url], ["challenge", challenge]], created_at)


# ---------------------------------------------------------------------------------------------------------------
# validation
# ---------------------------------------------------------------------------------------------------------------
_FIELDS = ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")


def _validate(ev, now, verify_sig, raw_bytes_len, check_content_limit=True, max_event_bytes=None) -> tuple[bool, str]:
    if max_event_bytes is None:
        max_event_bytes = constants.MAX_EVENT_BYTES
    if not isinstance(ev, dict):
        return False, "event is not an object"
    for k in _FIELDS:
        if k not in ev:
            return False, f"missing {k}"
    eid, pubkey, sig = ev["id"], ev["pubkey"], ev["sig"]
    created_at, kind, tags, content = ev["created_at"], ev["kind"], ev["tags"], ev["content"]
    if not is_hex64(eid):
        return False, "bad id"
    if not is_hex64(pubkey):
        return False, "bad pubkey"
    if not (isinstance(sig, str) and _HEX128.fullmatch(sig)):
        return False, "bad sig"
    if not _is_int(created_at):
        return False, "bad created_at"
    if not _is_int(kind) or not 0 <= kind <= 65535:
        return False, "bad kind"
    if not isinstance(content, str):
        return False, "bad content"
    if not isinstance(tags, list):
        return False, "bad tags"
    if len(tags) > constants.MAX_TAGS:
        return False, "too many tags"
    for t in tags:
        if not isinstance(t, list) or not t:
            return False, "bad tag"
        for x in t:
            if not isinstance(x, str):
                return False, "bad tag element"
            if len(x.encode("utf-8")) > constants.MAX_TAG_ELEM_BYTES:
                return False, "tag element too long"
    if (check_content_limit and kind in constants.TEXT_KINDS
            and len(content.encode("utf-8")) > constants.MAX_CONTENT_BYTES):
        return False, "content too long"
    if raw_bytes_len is not None:
        if not _is_int(raw_bytes_len) or raw_bytes_len > max_event_bytes:
            return False, "frame too large"
    if len(_json({k: ev[k] for k in _FIELDS}).encode("utf-8")) > max_event_bytes:
        return False, "event too large"
    if now is None:
        now = int(time.time())
    if created_at < constants.MIN_CREATED_AT:
        return False, "created_at too old"
    if created_at > now + constants.MAX_FUTURE_SKEW_SEC:
        return False, "created_at in the future"
    if crypto.compute_event_id(pubkey, created_at, kind, tags, content) != eid:
        return False, "id mismatch"
    if verify_sig and not crypto.schnorr_verify(bytes.fromhex(eid), bytes.fromhex(pubkey), bytes.fromhex(sig)):
        return False, "bad signature"
    return True, ""


def validate_event(ev, *, now: int | None = None, verify_sig: bool = True, raw_bytes_len: int | None = None,
                   check_content_limit: bool = True, max_event_bytes: int | None = None) -> tuple[bool, str]:
    """(True, "") for a well-formed, correctly identified and signed event within the limits, else (False, reason).
    raw_bytes_len: size of the relay frame that carried it. check_content_limit=False skips the MAX_CONTENT_BYTES
    text cap (an encrypted room wrap, whose inner event is checked on its own); max_event_bytes replaces
    MAX_EVENT_BYTES as the frame and event size cap. Never raises."""
    try:
        return _validate(ev, now, verify_sig, raw_bytes_len, check_content_limit, max_event_bytes)
    except Exception:  # untrusted input (lone surrogates, odd types): reject, never raise
        return False, "malformed event"


def is_genuine(ev, *, verify_sig: bool = True) -> bool:
    """A complete event whose id is that of its contents and whose signature is that of its author (verify_sig=False: only
    the id). Its size, tags and time are not judged: see validate_event. Never raises."""
    try:
        return (isinstance(ev, dict) and all(k in ev for k in _FIELDS) and is_hex64(ev["id"]) and isinstance(ev["sig"], str)
                and _HEX128.fullmatch(ev["sig"]) is not None
                and crypto.compute_event_id(ev["pubkey"], ev["created_at"], ev["kind"], ev["tags"], ev["content"]) == ev["id"]
                and (not verify_sig or crypto.schnorr_verify(*(bytes.fromhex(ev[k]) for k in ("id", "pubkey", "sig")))))
    except (TypeError, ValueError, RecursionError):
        return False  # lt-allow: untrusted input: not an event


def extract_channel_refs(ev) -> tuple[str | None, str | None]:
    """(root_id, reply_to_id) of a kind-42 message: NIP-10 marked e tags, else the deprecated positional form
    (first e = root, last e = reply)."""
    try:
        tags = ev.get("tags") if isinstance(ev, dict) else None
        if not isinstance(tags, list):
            return None, None
        etags = [t for t in tags if isinstance(t, list) and len(t) >= 2 and t[0] == "e" and is_hex64(t[1])]
        root = reply = None
        marked = False
        for t in etags:
            marker = t[3] if len(t) >= 4 and isinstance(t[3], str) else ""
            if marker == "root":
                marked = True
                root = root or t[1]
            elif marker == "reply":
                marked = True
                reply = reply or t[1]
        if not marked and etags:
            root = etags[0][1]
            reply = etags[-1][1] if len(etags) > 1 else None
        return root, reply
    except Exception:
        return None, None


def _local_ws_allowed(allow_local_ws) -> bool:
    if allow_local_ws is not None:
        return bool(allow_local_ws)
    return os.environ.get("TERMINAL_CHAT_ALLOW_LOCAL_WS", "") == "1"


def validate_relay_url(url, *, allow_local_ws: bool | None = None) -> str:
    """Normalized relay URL or ValueError. Only wss:// is accepted; ws://127.0.0.1 and ws://localhost only when
    allow_local_ws is True, or (when it is None) TERMINAL_CHAT_ALLOW_LOCAL_WS is exactly "1"."""
    if not isinstance(url, str):
        raise ValueError("relay URL must be a string")
    u = url.strip()
    if not u or len(u) > 512 or any(c.isspace() or ord(c) < 0x20 or ord(c) == 0x7F for c in u):
        raise ValueError("invalid relay URL")
    try:
        parts = urlsplit(u)
        port = parts.port
    except ValueError:
        raise ValueError("invalid relay URL") from None
    scheme = parts.scheme.lower()
    if "@" in parts.netloc or parts.fragment or "#" in u:
        raise ValueError("invalid relay URL")
    host = parts.hostname or ""
    if not host:
        raise ValueError("relay URL needs a host")
    if parts.netloc.startswith("["):
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise ValueError("invalid relay host") from None
        netloc = f"[{host}]"
    else:
        if not _HOSTNAME.fullmatch(host):
            raise ValueError("invalid relay host")
        netloc = host
    if scheme == "ws":
        if host not in _LOCAL_WS_HOSTS or not _local_ws_allowed(allow_local_ws):
            raise ValueError("only wss:// relays are allowed")
    elif scheme != "wss":
        raise ValueError("only wss:// relays are allowed")
    if port is not None:
        netloc += f":{port}"
    path = "" if parts.path == "/" else parts.path
    query = f"?{parts.query}" if parts.query else ""
    return f"{scheme}://{netloc}{path}{query}"
