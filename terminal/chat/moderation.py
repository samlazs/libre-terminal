"""Chat moderation helpers: NIP-13 proof of work, an incoming flood limiter and the owner's local mutes.

There is no moderator. The owner's mutes stay in chat.db (never published, never read from a relay): they hide room
messages and, for muted users, private messages too.
"""

import threading
import time
from collections import OrderedDict, deque

from . import crypto

MAX_WORD_CHARS = 64
FLOOD_MAX_KEYS = 5000
MUTE_SOURCE = "self"


# ---------------------------------------------------------------------------------------------------------------
# NIP-13 proof of work
# ---------------------------------------------------------------------------------------------------------------
def leading_zero_bits(event_id_hex: str) -> int:
    """Leading zero bits of a 32-byte event id given as hex (0 for anything that is not 64 hex characters)."""
    try:
        raw = bytes.fromhex(event_id_hex)
    except (TypeError, ValueError):
        return 0
    if len(raw) != 32:
        return 0
    bits = 0
    for b in raw:
        if b == 0:
            bits += 8
            continue
        bits += 8 - b.bit_length()
        break
    return bits


def _committed_target(ev: dict):
    for t in ev.get("tags") or []:
        if isinstance(t, list) and len(t) >= 3 and t[0] == "nonce" and isinstance(t[2], str):
            s = t[2].strip()
            if s.isascii() and s.isdigit():
                return int(s)
    return None


def check_pow(ev: dict, min_bits: int) -> bool:
    """True when min_bits <= 0, or the id has at least min_bits leading zero bits AND a nonce tag commits to a target
    of at least min_bits (a lucky id with a lower committed target does not count, per NIP-13)."""
    if min_bits <= 0:
        return True
    if not isinstance(ev, dict) or leading_zero_bits(ev.get("id")) < min_bits:
        return False
    target = _committed_target(ev)
    return target is not None and target >= min_bits


def mine_pow_event(sk: bytes, kind: int, content: str, tags: list, target_bits: int, *,
                   created_at: int | None = None, max_attempts: int = 200000) -> dict:
    """A signed event carrying ["nonce", n, target_bits] whose id has at least target_bits leading zero bits."""
    if not isinstance(target_bits, int) or not 0 <= target_bits <= 256:
        raise ValueError("target_bits must be 0..256")
    base = [list(t) for t in (tags or []) if not (t and t[0] == "nonce")]
    if created_at is None:
        created_at = int(time.time())
    pubkey = crypto.get_public_key(sk).hex()
    for n in range(max(1, int(max_attempts))):
        tg = base + [["nonce", str(n), str(target_bits)]]
        eid = crypto.compute_event_id(pubkey, created_at, kind, tg, content)
        if leading_zero_bits(eid) >= target_bits:
            sig = crypto.schnorr_sign(bytes.fromhex(eid), sk).hex()
            return {"id": eid, "pubkey": pubkey, "created_at": created_at, "kind": kind, "tags": tg,
                    "content": content, "sig": sig}
    raise ValueError("proof of work not found within max_attempts")


# ---------------------------------------------------------------------------------------------------------------
# incoming flood limiter
# ---------------------------------------------------------------------------------------------------------------
class IncomingFloodLimiter:
    """Sliding window: at most max_events per window_sec per (scope, pubkey). LRU-bounded at max_keys keys."""

    def __init__(self, max_events: int = 10, window_sec: float = 10.0, *, max_keys: int = FLOOD_MAX_KEYS,
                 clock=time.monotonic):
        self.max_events = int(max_events)
        self.window_sec = float(window_sec)
        self.max_keys = int(max_keys)
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: OrderedDict = OrderedDict()

    def allow(self, scope: str, pubkey: str) -> bool:
        now = self._clock()
        key = (scope, pubkey)
        with self._lock:
            dq = self._hits.get(key)
            if dq is None:
                dq = deque()
                self._hits[key] = dq
            else:
                self._hits.move_to_end(key)
            edge = now - self.window_sec
            while dq and dq[0] <= edge:
                dq.popleft()
            ok = len(dq) < self.max_events
            if ok:
                dq.append(now)
            while len(self._hits) > self.max_keys:
                self._hits.popitem(last=False)
            return ok

    def __len__(self) -> int:
        with self._lock:
            return len(self._hits)


# ---------------------------------------------------------------------------------------------------------------
# local mutes (kept in chat.db, never published)
# ---------------------------------------------------------------------------------------------------------------
def clean_word(word) -> str:
    if not isinstance(word, str):
        return ""
    w = word.strip().lower()
    return w if 0 < len(w) <= MAX_WORD_CHARS else ""


def _matches(ev: dict, mutes: list[dict], types: tuple) -> bool:
    pub, eid = ev.get("pubkey"), ev.get("id")
    text = None
    for m in mutes:
        tt, target = m.get("target_type"), m.get("target")
        if tt not in types or not target:
            continue
        if tt == "pubkey" and target == pub:
            return True
        if tt == "event" and target == eid:
            return True
        if tt == "word":
            if text is None:
                c = ev.get("content")
                text = c.lower() if isinstance(c, str) else ""
            if target.lower() in text:
                return True
    return False


def is_event_muted(ev: dict, mutes: list[dict]) -> bool:
    """The owner's mutes hide room rows (pubkey, event, word) and private rows (pubkey, event). A word never hides a private
    message. An edit or unsend goes with the message it names: its text would show what was hidden."""
    scope = ev.get("scope")
    if scope == "room":
        return _matches(ev, mutes, ("pubkey", "event", "word"))
    if scope in ("dm", "dmreq"):
        return _matches(ev, mutes, ("pubkey", "event"))
    if scope == "dmctl":
        named = {t[1] for t in ev.get("tags") or [] if isinstance(t, list) and len(t) >= 2 and t[0] in ("lt-edit", "lt-unsend")}
        return any(m.get("target_type") == "event" and m.get("target") in named for m in mutes)
    return False
