"""Remove API keys, tokens and passwords from text before it is shown or logged.

Used by the UI server (terminal/server.py), the backend wrapper (scripts/run_backend.py,
for error responses and log output of both OpenBB backends) and the offline tests.
Standard library only.

Two layers:
  * a pattern for "name=value" / "name": "value" pairs whose name looks like a secret
    (api_key, apikey, key, token, access_token, secret, password, ...);
  * the literal values of the keys this computer actually has (local/api_keys.env and
    ~/.openbb_platform/user_settings.json), wherever they appear;
  * Nostr secret keys (nsec1..., ncryptsec1...) and chat room invite codes (ltroom1...) anywhere, and secrets
    registered at run time with register_secret() (e.g. the chat identity and room secrets), masked from the
    moment they are registered. invalidate_key_cache() makes the next call re-read the configured keys at once; a key
    that was configured stays masked after it is replaced or cleared.
"""

from __future__ import annotations

import functools
import html
import json
import os
import re
import threading
import time
from pathlib import Path

MASK = "REDACTED"

# name=value in URLs and messages, "name": "value" in JSON. The name must not be glued to a longer word
# ("monkey=1" stays), the value runs to the next separator.
_PAIR = re.compile(
    r"""(?ix)
    (?<![a-z0-9])
    (                                                   # 1: the name and its separator
      ["']?
      (?:[a-z0-9]+[_-]){0,8}                            # bounded: "a-a-a-..." would take the square of its length
      (?:api[_-]?key|apikey|api[_-]?token|access[_-]?token|auth[_-]?token|app[_-]?token|app[_-]?key|registration[_-]?key|subscription[_-]?key|token|key|secret|client[_-]?secret|password|passwd|pwd)
      ["']?
      \s*(?:=|:)\s*
      ["']?
    )
    (?!REDACTED(?:[\s&"',;}\]<>)]|$))                    # masked already (not: a longer value that starts so)
    ([^\s&"',;}\]<>)]{3,})                               # 2: the value
    """
)
# Authorization headers that end up in a message
_BEARER = re.compile(r"(?i)\b(bearer|token)\s+[A-Za-z0-9._\-]{12,}")

# Nostr secret keys in bech32 (NIP-19 nsec, NIP-49 ncryptsec) and Libre Chat private room invite codes (ltroom1...,
# they carry the room secret), whatever the case
_NOSTR = re.compile(r"(?i)ncryptsec1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{100,}|nsec1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{58}"
                    r"|ltroom1[qpzry9x8gf2tvdw0s3jn54khce6mua7l]{58,}")

_known: list = []
_short: list = []                   # configured values of 4 to 7 characters: too short to mask in any text (short_values())
_known_at = [0.0]
_seen_files = [None]                # what the two key files looked like (time, size, file number) when they were read
_lock = threading.Lock()
_registered: set = set()            # register_secret(): checked on every call, outside the 5-minute cache
_registered_snap = [()]             # the same, longest first (a tuple replaced whole: read without the lock)


def _forms(value: str) -> set:
    """The value as it can reach a message: as is, URL-encoded, and inside JSON, HTML or a Python repr."""
    from urllib.parse import quote, quote_plus  # noqa: PLC0415
    return {value, quote(value, safe=""), quote_plus(value), json.dumps(value)[1:-1], repr(value)[1:-1],
            html.escape(value), html.escape(value, quote=False)}


def register_secret(value: str) -> None:
    """Mask this literal value (and its encoded forms) from now on. Values under 8 characters are ignored."""
    if not isinstance(value, str) or len(value) < 8:
        return
    with _lock:
        _registered.update(_forms(value))
        _registered_snap[0] = tuple(sorted(_registered, key=len, reverse=True))


def invalidate_key_cache() -> None:
    """Forget the cached key values: the next redact() re-reads api_keys.env and user_settings.json (call it right
    after a key is saved or removed, instead of waiting up to 5 minutes)."""
    with _lock:
        _known_at[0] = 0.0


def _files_sig() -> tuple:
    out = []
    for find in (lambda: __import__("local_paths").KEYS_FILE, lambda: Path.home() / ".openbb_platform" / "user_settings.json"):
        try:
            st = os.stat(find())
            out.append((st.st_mtime_ns, st.st_size, st.st_ino))
        except Exception:  # noqa: BLE001  (no such file, no home folder)
            out.append(None)
    return tuple(out)


def _key_values() -> tuple:
    """Literal key values configured on this computer (never returned to callers). Read again every 5 minutes, and at once
    when a key file changed: a running service uses a replaced key on its next request."""
    now, sig = time.time(), _files_sig()
    if now - _known_at[0] < 300 and sig == _seen_files[0]:
        return tuple(_known)                # a copy: another thread may refresh the list meanwhile
    vals, short = set(), set()

    def take(v):
        if len(v) >= 8:
            vals.add(v)
        elif len(v) >= 4 and re.search(r"\d", v) and re.search(r"[A-Za-z]", v):
            short.add(v)
    try:
        import local_paths  # noqa: PLC0415  (terminal/ is on sys.path for every caller)
        env_file = local_paths.KEYS_FILE
    except Exception:  # noqa: BLE001
        env_file = None
    try:
        if env_file and Path(env_file).exists():
            for line in Path(env_file).read_text(encoding="utf-8-sig", errors="replace").split("\n"):
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    take(line.split("=", 1)[1].strip().strip('"').strip("'"))
    except OSError:
        sig = None                          # being replaced right now: look again next time
    try:
        p = Path.home() / ".openbb_platform" / "user_settings.json"
        creds = json.loads(p.read_text(encoding="utf-8-sig")).get("credentials", {}) or {} if p.exists() else {}
        for v in creds.values():
            if isinstance(v, str):
                take(v)
    except OSError:
        sig = None
    except (ValueError, AttributeError):
        pass
    for k, v in os.environ.items():
        if v and len(v) >= 12 and re.search(r"(?i)(api_?key|token|secret|password)", k):
            vals.add(v)
    # the encoded forms too (a key with + / = reaches a logged URL as %2B %2F %3D; audit C8)
    vals = set().union(*(_forms(v) for v in vals))
    with _lock:
        # a key that was replaced or cleared still works at its provider, and a running service keeps using it until it
        # restarts: it stays masked for the life of this process
        gone = set(_known) - vals
        if gone:
            _registered.update(gone)
            _registered_snap[0] = tuple(sorted(_registered, key=len, reverse=True))
        _known[:] = sorted(vals, key=len, reverse=True)
        _short[:] = sorted(set(_short) | short, key=len, reverse=True)
        _known_at[0], _seen_files[0] = now, sig
        return tuple(_known)


def short_values() -> tuple:
    """Configured values of 4 to 7 characters with a letter and a digit. redact() leaves them alone (they can be part of a
    word); a caller that sends text to another program masks them as whole words (terminal/mcp_outside.py)."""
    _key_values()
    return tuple(_short)


_PERCENT = re.compile(r"%[0-9A-Fa-f]{2}")


@functools.lru_cache(maxsize=4096)
def _encoded(value: str):
    """Finds the value with any of its characters written as %XX, in either case, once or twice encoded."""
    return re.compile("".join(f"(?:{re.escape(c)}|(?i:{''.join(f'%(?:25)?{b:02x}' for b in c.encode('utf-8', 'surrogatepass'))}))" for c in value))


def redact(text) -> str:
    """The text with every secret replaced by REDACTED. Accepts any object (str() is applied)."""
    return _redact(text, _key_values() + _registered_snap[0]) if text is not None else None


def _redact(text, secrets: tuple) -> str:
    s = text if isinstance(text, str) else str(text)
    if not s:
        return s
    # whole values first: the pair pattern stops at the first , ; or } and would leave the rest of a key that has one
    for v in secrets:
        if v in s:
            s = s.replace(v, MASK)
    if _PERCENT.search(s):
        def decoded(m):
            word = m.group()
            for v in secrets if _PERCENT.search(word) else ():
                word = _encoded(v).sub(MASK, word)
            return word
        s = re.sub(r"\S+", decoded, s)
    s = _PAIR.sub(lambda m: m.group(1) + MASK, s)
    s = _BEARER.sub(lambda m: m.group(1) + " " + MASK, s)
    return _NOSTR.sub(MASK, s)


def redact_obj(obj):
    """Redact every string inside a JSON-like structure (dicts, lists, tuples)."""
    secrets = _key_values() + _registered_snap[0]          # the key files are looked at once, not for every string

    def walk(o):
        if isinstance(o, str):
            return _redact(o, secrets)
        if isinstance(o, dict):
            return {k: walk(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [walk(v) for v in o]
        return o
    return walk(obj)


def contains_secret(text) -> bool:
    return text is not None and redact(text) != str(text)
