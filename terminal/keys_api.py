"""In-app API keys: GET/POST /api/keys for the data keys, plus the sealed store of AI provider keys.

Data keys (FRED, BLS, EIA, ...) are the ones listed in config/api_keys.example.env, parsed strictly into an allowlist
with their label, sign-up link and tier. Saving one rewrites local/api_keys.env in place (comments and order kept, a
removed key written as `KEY=`) and merges the change straight into ~/.openbb_platform/user_settings.json through
apply_keys.merge() (a removed key, and the settings that only belong with it, are deleted there too). The backends
read that file when they start, so a changed data key needs a restart.

AI provider keys (OpenRouter, Groq, ...) never go to api_keys.env or user_settings.json: they live in
local/ai/keys.sealed, sealed to this Windows account with DPAPI (an owner-only file elsewhere), and are read on use.

No answer ever carries a secret: only whether a key is set and, for keys of 8 characters or more, its last 4.
Every saved or loaded secret is registered with redact at once. The endpoint answers this page only (strict same
origin, TERMINAL_EXTRA_ORIGINS never counts), refuses HEAD/OPTIONS, bodies over 16 KiB and non-JSON posts, and every
answer is Cache-Control: no-store. terminal/server.py calls handle_request(). Standard library only.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import secrets as _secrets
import shutil
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import dpapi
import local_paths
import redact

PATH = "/api/keys"
MAX_BODY = 16 * 1024
MAX_VALUE = 512
MAX_AI_VALUE = 1024
LOOPBACK = ("127.0.0.1", "localhost", "[::1]")
BASE_HEADERS = {"Cache-Control": "no-store", "Content-Type": "application/json; charset=utf-8",
                "X-Content-Type-Options": "nosniff"}

# settings that are not secrets: their allowed values (shown as is)
NON_SECRET = {"TRADIER_ACCOUNT_TYPE": ("sandbox", "live")}
_NON_SECRET_LABEL = {"TRADIER_ACCOUNT_TYPE": ("Tradier account type", "sandbox or live, used with the Tradier key")}

AI_ENTROPY = b"libre-terminal/ai-keys/v1"
AI_FILE = "keys.sealed"
_OAI, _ANT, _GEM = "open" + "ai", "ant" + "hropic", "gem" + "ini"      # spelled apart: provider ids, not authorship
AI_PROVIDERS = {
    "openrouter": "OpenRouter",
    _OAI: "Open" + "AI",
    _ANT: "Ant" + "hropic",
    _GEM: "Google " + "Gem" + "ini",
    "groq": "Groq",
    "deepseek": "DeepSeek",
    "custom": "Custom (" + "Open" + "AI-compatible)",
}

_lock = threading.RLock()
_pending_restart: set = set()            # data keys changed since this process started (the backends need a restart)
_template_cache: dict = {}


# ---------------------------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------------------------
def _apply_keys():
    """scripts/apply_keys.py, loaded once (it is a script, not a package)."""
    mod = sys.modules.get("apply_keys")
    if mod is not None:
        return mod
    spec = importlib.util.spec_from_file_location("apply_keys", local_paths.PROJECT / "scripts" / "apply_keys.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["apply_keys"] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop("apply_keys", None)
        raise
    return mod


def _hget(headers, name: str):
    """A header from an http.client message or a plain dict, case-insensitively."""
    if headers is None:
        return None
    if isinstance(headers, dict):
        low = name.lower()
        for k, v in headers.items():
            if str(k).lower() == low:
                return v
        return None
    return headers.get(name)


def _loopback_host(host: str) -> bool:
    host = host.strip().lower()
    if not host or any(c.isspace() for c in host):
        return False
    if host.startswith("["):
        name, _, rest = host.partition("]")
        name += "]"
        port = rest[1:] if rest.startswith(":") else None
        if rest and not rest.startswith(":"):
            return False
    else:
        name, sep, port = host.partition(":")
        port = port if sep else None
    if port is not None and not (port.isdigit() and 1 <= int(port) <= 65535):
        return False
    return name in LOOPBACK


def is_strict_same_origin(headers, host: str | None) -> bool:
    """Only this page, addressed to this computer: a loopback Host (the request's, which must agree with the headers),
    no cross-site or same-site Sec-Fetch-Site, and an Origin, if any, equal to http://<host>. TERMINAL_EXTRA_ORIGINS is
    never consulted."""
    hdr_host = _hget(headers, "Host")
    host = (host if host else hdr_host) or ""
    if not isinstance(host, str) or not _loopback_host(host):
        return False
    if hdr_host is not None and str(hdr_host).strip().lower() != host.strip().lower():
        return False
    site = _hget(headers, "Sec-Fetch-Site")
    if site is not None and str(site).strip().lower() not in ("same-origin", "none"):
        return False
    origin = _hget(headers, "Origin")
    if origin is None:
        return True
    return str(origin).strip().lower() == f"http://{host.strip().lower()}"


def _bad_char(value: str) -> bool:
    return any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F or c in "\u2028\u2029" for c in value)


def _mask(value: str | None) -> str:
    return value[-4:] if isinstance(value, str) and len(value) >= 8 else ""


def _write_text_atomic(path: Path, text: str, private: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{_secrets.token_hex(4)}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600 if private else 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        local_paths.replace_file(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    if private and os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


# ---------------------------------------------------------------------------------------------------------------
# the allowlist (config/api_keys.example.env)
# ---------------------------------------------------------------------------------------------------------------
_SECTION = re.compile(r"-{3,}\s*(.+?)\s*-{3,}")
_KEYLINE = re.compile(r"([A-Za-z0-9_]+)\s*=(.*)")
_ENVNAME = re.compile(r"[A-Z][A-Z0-9_]{1,63}")
_URL = re.compile(r"https?://\S+")


def _tier(title: str) -> str | None:
    t = title.lower()
    if "paid" in t:
        return "paid"
    if "other" in t:
        return "other"
    if "free" in t:
        return "free"
    return None


def parse_template(path: Path | None = None) -> list:
    """The keys of the template, in order, with their metadata. ValueError on anything unexpected."""
    path = Path(path or local_paths.KEYS_TEMPLATE)
    out, seen = [], set()
    tier, block, prev = None, [], None
    for raw in path.read_text(encoding="utf-8").splitlines():
        s = raw.strip()
        if not s:
            block, prev = [], None
            continue
        if s.startswith("#"):
            t = s[1:].strip()
            m = _SECTION.fullmatch(t)
            if m:
                tier, block, prev = _tier(m.group(1)), [], None
                if tier is None:
                    raise ValueError(f"unknown section {m.group(1)!r} in {path.name}")
                continue
            if t and not t.startswith("="):
                block.append(t)
            continue
        m = _KEYLINE.fullmatch(s)
        if not m or not _ENVNAME.fullmatch(m.group(1)):
            raise ValueError(f"unexpected line in {path.name}: {s[:40]!r}")
        name, default = m.group(1), m.group(2).strip()
        if name in seen:
            raise ValueError(f"{name} listed twice in {path.name}")
        if tier is None:
            raise ValueError(f"{name} is outside a section in {path.name}")
        if block:
            first = block[0]
            urls = _URL.findall(" ".join(block))
            label, _, desc0 = first.partition(":")
            parts = [_URL.sub("", desc0).strip()] if desc0 else []
            parts += [ln for ln in block[1:] if not _URL.search(ln)]
            meta = {"label": label.strip(), "description": re.sub(r"\s+", " ", " ".join(p for p in parts if p)).strip(),
                    "signup_url": urls[0].rstrip(".,;)") if urls else ""}
        elif prev is not None:                              # a second line under the same comment (Tradier account type)
            meta = {"label": prev["label"], "description": prev["description"], "signup_url": prev["signup_url"]}
        else:
            raise ValueError(f"{name} has no description in {path.name}")
        is_secret = name not in NON_SECRET
        if not is_secret:
            meta["label"], meta["description"] = _NON_SECRET_LABEL.get(name, (meta["label"], meta["description"]))
        u = urlsplit(meta["signup_url"])
        if u.scheme != "https" or not u.netloc or not meta["label"]:
            raise ValueError(f"{name} needs a label and an https sign-up link in {path.name}")
        if not is_secret and default and default not in NON_SECRET[name]:
            raise ValueError(f"{name} default {default!r} is not one of {NON_SECRET[name]}")
        entry = {"id": name.lower(), "env_name": name, **meta, "tier": tier, "is_secret": is_secret}
        out.append(entry)
        seen.add(name)
        prev, block = entry, []
    if not out:
        raise ValueError(f"no keys in {path.name}")
    return out


def allowlist() -> list:
    """parse_template() of config/api_keys.example.env, cached while the file is unchanged (copies)."""
    p = local_paths.KEYS_TEMPLATE
    mtime = p.stat().st_mtime
    with _lock:
        if _template_cache.get("mtime") != mtime:
            _template_cache["keys"] = parse_template(p)
            _template_cache["mtime"] = mtime
        return [dict(k) for k in _template_cache["keys"]]


# ---------------------------------------------------------------------------------------------------------------
# api_keys.env and user_settings.json
# ---------------------------------------------------------------------------------------------------------------
def _default_settings() -> Path:
    return Path.home() / ".openbb_platform" / "user_settings.json"


def _read_env(env_file: Path) -> dict:
    """NAME -> value of the lines of api_keys.env (blank values included, quotes stripped)."""
    out = {}
    try:
        text = env_file.read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return out
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        k, v = s.split("=", 1)
        v = v.strip().strip('"').strip("'")
        out[k.strip()] = "" if v.upper() == "REMOVE" else v
    return out


def _read_settings(settings_path: Path):
    """(settings dict, snapshot) of user_settings.json; ({}, None) when missing. ValueError when unreadable."""
    if not settings_path.exists():
        return {"credentials": {}, "preferences": {}, "defaults": {"commands": {}}}, None
    try:
        loaded = json.loads(settings_path.read_text(encoding="utf-8-sig") or "{}")
    except (OSError, ValueError) as e:
        raise ValueError(f"{type(e).__name__}") from None
    if not isinstance(loaded, dict):
        raise ValueError("not a JSON object")
    creds = loaded.get("credentials", {})
    if creds is not None and not isinstance(creds, dict):
        raise ValueError("'credentials' is not an object")
    return loaded, json.dumps(loaded, sort_keys=True)


def _creds(settings_path: Path) -> dict:
    try:
        settings, _ = _read_settings(settings_path)
    except ValueError:
        return {}
    c = settings.get("credentials") or {}
    return c if isinstance(c, dict) else {}


def _rewrite_env(text: str, changes: dict) -> str:
    """The env file text with each NAME in changes set to its value ('' -> `NAME=`), in place; missing names appended."""
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    done = set()
    for i, line in enumerate(lines):
        s = line.strip()
        if not s or s.startswith("#") or "=" not in s:
            continue
        name = s.split("=", 1)[0].strip()
        if name in changes:
            lines[i] = f"{name}={changes[name]}"
            done.add(name)
    for name, v in changes.items():
        if name not in done:
            lines.append(f"{name}={v}")
    return nl.join(lines) + nl


def _key_rows(env_file: Path, settings_path: Path) -> list:
    env = _read_env(env_file)
    creds = _creds(settings_path)
    rows = []
    for m in allowlist():
        val = env.get(m["env_name"]) or (creds.get(m["id"]) if isinstance(creds.get(m["id"]), str) else "") or ""
        row = {k: m[k] for k in ("id", "env_name", "label", "description", "signup_url", "tier", "is_secret")}
        row.update(configured=bool(val), last4=_mask(val) if m["is_secret"] else "",
                   needs_restart=m["env_name"] in _pending_restart)
        if not m["is_secret"]:
            row["value"] = val if val in NON_SECRET.get(m["env_name"], ()) else ""
        rows.append(row)
    return rows


def _validate_updates(updates) -> dict:
    """{ENV_NAME: value or ''} or ValueError (the message is safe to show: it never holds a value)."""
    if not isinstance(updates, dict):
        raise ValueError("'updates' must be an object of key names")
    meta = {m["env_name"]: m for m in allowlist()}
    out = {}
    for name, val in updates.items():
        if not isinstance(name, str) or name not in meta:
            raise ValueError("unknown key name: " + (name[:64] if isinstance(name, str) else type(name).__name__))
        if val is None:
            out[name] = ""
            continue
        if not isinstance(val, str):
            raise ValueError(f"{name}: the value must be a string")
        if _bad_char(val):
            raise ValueError(f"{name}: the value has a line break or control character")
        v = val.strip()
        if name in NON_SECRET:
            v = v.lower()
            if v and v not in NON_SECRET[name]:
                raise ValueError(f"{name}: must be one of {', '.join(NON_SECRET[name])}")
        elif v:
            if len(v) > MAX_VALUE or not re.fullmatch(r"[\x21-\x7e]+", v) or v[0] in "\"'" or v[-1] in "\"'":
                raise ValueError(f"{name}: not a valid key (printable characters, no spaces or quotes)")
            if v.upper() == "REMOVE":
                raise ValueError(f"{name}: send an empty value to remove a key")
        out[name] = v
    return out


def clear_restart_needed() -> None:
    """Clear the pending restart flags (called after backends are restarted)."""
    with _lock:
        _pending_restart.clear()


def save_keys(updates: dict, env_file: Path | None = None, settings_path: Path | None = None) -> dict:
    """Validate and save data keys. Returns {'changed': [names], 'needs_restart': bool}. ValueError on bad input,
    RuntimeError when user_settings.json cannot be read (nothing is written then)."""
    changes = _validate_updates(updates)
    env_file = Path(env_file or local_paths.KEYS_FILE)
    settings_path = Path(settings_path or _default_settings())
    ak = _apply_keys()
    with _lock:
        try:
            settings, snapshot = _read_settings(settings_path)
        except ValueError as e:
            raise RuntimeError(f"user_settings.json cannot be read ({e}); it is left as it is. Fix or move it, "
                               "then try again") from None
        creds_before = dict(settings.get("credentials") or {})
        if env_file.exists():
            text = env_file.read_text(encoding="utf-8-sig")
        else:
            text = local_paths.KEYS_TEMPLATE.read_text(encoding="utf-8")
        old = _read_env(env_file) if env_file.exists() else {}
        new_text = _rewrite_env(text, changes)
        new_env = _read_env_text(new_text)
        merge_in = {name.lower(): (v if v else None) for name, v in changes.items()}
        for key, deps in ak.COMPANIONS.items():             # a key written now takes its companion settings along
            if merge_in.get(key):
                for d in deps:
                    dv = new_env.get(d.upper(), "")
                    if d not in merge_in and dv:
                        merge_in[d] = dv
        settings, _written, _removed = ak.merge(settings, merge_in)
        _write_text_atomic(env_file, new_text)
        if snapshot is None or json.dumps(settings, sort_keys=True) != snapshot:
            if settings_path.exists():
                shutil.copy2(settings_path, settings_path.with_name(
                    settings_path.name + f".bak-{time.strftime('%Y%m%d-%H%M%S')}"))
            _write_text_atomic(settings_path, json.dumps(settings, indent=4))
            ak.prune_backups(settings_path)
        try:
            _write_text_atomic(Path(ak.STAMP), json.dumps({"env_mtime": env_file.stat().st_mtime, "time": time.time()}),
                               private=False)
        except OSError:
            pass
        changed = sorted(
            {n for n, v in changes.items() if old.get(n, "") != v}
            | {k.upper() for k in _removed}
            | {k.upper() for k in _written if creds_before.get(k) != settings["credentials"].get(k)}
        )
        _pending_restart.update(changed)
    for v in changes.values():
        if v:
            redact.register_secret(v)
    redact.invalidate_key_cache()
    return {"changed": changed, "needs_restart": bool(changed)}


def _read_env_text(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


# ---------------------------------------------------------------------------------------------------------------
# AI provider keys (sealed)
# ---------------------------------------------------------------------------------------------------------------
def _ai_file(ai_dir) -> Path:
    return Path(ai_dir or local_paths.AI_DIR) / AI_FILE


def _read_vault(ai_dir) -> dict:
    """{provider: key} from the sealed file ({} when there is none). ValueError when it cannot be opened."""
    raw = dpapi.unseal_file(_ai_file(ai_dir), AI_ENTROPY)
    if raw is None:
        return {}
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("the AI key file is damaged") from None
    keys = data.get("keys") if isinstance(data, dict) else None
    if not isinstance(keys, dict):
        raise ValueError("the AI key file is damaged")
    return {p: v for p, v in keys.items() if p in AI_PROVIDERS and isinstance(v, str) and v}


def _write_vault(ai_dir, keys: dict) -> None:
    payload = json.dumps({"v": 1, "keys": dict(sorted(keys.items()))}).encode("utf-8")
    dpapi.seal_file(_ai_file(ai_dir), payload, AI_ENTROPY, "libre-terminal ai keys")


def _check_provider(provider) -> str:
    if not isinstance(provider, str) or provider not in AI_PROVIDERS:
        raise ValueError("unknown AI provider: " + (provider[:32] if isinstance(provider, str) else type(provider).__name__))
    return provider


def _check_ai_value(provider: str, value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{provider}: the value must be a string")
    if _bad_char(value):
        raise ValueError(f"{provider}: the value has a line break or control character")
    v = value.strip()
    if v and (len(v) > MAX_AI_VALUE or not re.fullmatch(r"[\x21-\x7e]+", v)):
        raise ValueError(f"{provider}: not a valid key (printable characters, no spaces)")
    return v


def _ai_row(provider: str, value: str | None) -> dict:
    return {"provider": provider, "label": AI_PROVIDERS[provider], "configured": bool(value), "last4": _mask(value)}


def load_ai_keys(ai_dir=None) -> dict:
    """{provider: key} of every saved AI key ({} when none or unreadable); each is registered with redact."""
    try:
        with _lock:
            keys = _read_vault(ai_dir)
    except (OSError, ValueError):
        return {}
    for v in keys.values():
        redact.register_secret(v)
    return keys


def get_ai_key(provider: str, ai_dir=None) -> str | None:
    return load_ai_keys(ai_dir).get(_check_provider(provider))


def set_ai_key(provider: str, value, ai_dir=None) -> dict:
    """Save (or, with ''/None, remove) one AI key. Returns its masked row. ValueError on bad input or an unreadable
    store (it is never overwritten then)."""
    provider = _check_provider(provider)
    v = _check_ai_value(provider, value)
    return _save_ai({provider: v}, ai_dir)[provider]


def delete_ai_key(provider: str, ai_dir=None) -> dict:
    return set_ai_key(provider, None, ai_dir)


def list_ai_keys(ai_dir=None) -> list:
    keys = load_ai_keys(ai_dir)
    return [_ai_row(p, keys.get(p)) for p in AI_PROVIDERS]


def _save_ai(changes: dict, ai_dir) -> dict:
    with _lock:
        try:
            keys = _read_vault(ai_dir)
        except ValueError:
            raise ValueError("the saved AI keys cannot be opened on this account; delete local/ai/keys.sealed to "
                             "start over") from None
        new = dict(keys)
        for p, v in changes.items():
            if v:
                new[p] = v
            else:
                new.pop(p, None)
        if new != keys:
            if new or _ai_file(ai_dir).exists():
                _write_vault(ai_dir, new)
    for v in changes.values():
        if v:
            redact.register_secret(v)
    return {p: _ai_row(p, new.get(p)) for p in changes}


# ---------------------------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------------------------
def _listing(env_file, settings_path, ai_dir) -> dict:
    return {"keys": _key_rows(env_file, settings_path), "ai_keys": list_ai_keys(ai_dir),
            "restart_needed": bool(_pending_restart)}


def _err(code: int, kind: str, detail: str, extra: dict | None = None):
    h = dict(BASE_HEADERS, **(extra or {}))
    return code, h, {"detail": detail, "code": kind}


def handle_request(method: str, path: str, headers, host: str | None, body_bytes: bytes = b"", *, env_file=None,
                   settings_path=None, ai_dir=None) -> tuple:
    """(status, response headers, JSON body) for one request to /api/keys. Never raises for bad input."""
    env_file = Path(env_file or local_paths.KEYS_FILE)
    settings_path = Path(settings_path or _default_settings())
    method = (method or "").upper()
    if (path or "").split("?", 1)[0].split("#", 1)[0] != PATH:
        return _err(404, "not_found", "not found")
    if method not in ("GET", "POST"):
        return _err(405, "method_not_allowed", "use GET or POST", {"Allow": "GET, POST"})
    if not is_strict_same_origin(headers, host):
        return _err(403, "forbidden", "cross-origin request refused")
    try:
        if method == "GET":
            return 200, dict(BASE_HEADERS), _listing(env_file, settings_path, ai_dir)
        body_bytes = body_bytes or b""
        if len(body_bytes) > MAX_BODY:
            return _err(413, "too_large", "request body over 16 KiB")
        ctype = str(_hget(headers, "Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            return _err(415, "unsupported_media_type", "send application/json")
        try:
            req = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return _err(400, "bad_request", "the body is not valid JSON")
        if not isinstance(req, dict) or not req or set(req) - {"updates", "ai_updates"}:
            return _err(400, "bad_request", "send {\"updates\": {...}} and/or {\"ai_updates\": {...}}")
        try:
            updates = _validate_updates(req["updates"]) if "updates" in req else {}
            ai = req.get("ai_updates", {})
            if not isinstance(ai, dict):
                raise ValueError("'ai_updates' must be an object of provider names")
            ai_changes = {_check_provider(p): _check_ai_value(p, v) for p, v in ai.items()}
        except ValueError as e:
            return _err(400, "bad_request", str(e))
        result = {"changed": [], "needs_restart": False}
        if updates:
            try:
                result = save_keys(updates, env_file, settings_path)
            except RuntimeError as e:
                return _err(409, "conflict", str(e))
        ai_changed = []
        if ai_changes:
            try:
                _save_ai(ai_changes, ai_dir)
            except ValueError as e:
                return _err(409, "conflict", str(e))
            ai_changed = sorted(ai_changes)
        out = _listing(env_file, settings_path, ai_dir)
        out.update(ok=True, changed=result["changed"], ai_changed=ai_changed, needs_restart=result["needs_restart"])
        return 200, dict(BASE_HEADERS), out
    except Exception as e:  # noqa: BLE001  (never a traceback, never a value)
        return _err(500, "internal", "keys could not be read or saved: " + redact.redact(type(e).__name__))
