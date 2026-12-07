"""Where a workspace turn runs: an unmodified local CLI over ACP, a local model server, or the owner's own cloud key.

The choice lives in local/ai/config.json (never in state.json). detect_clis() looks for the supported CLIs on PATH and
answers only their ids, labels and bare command names (no machine path ever leaves this module).
detect_local_models() asks the loopback Ollama and LM Studio servers which models they serve, with short timeouts.
Local-Only Private Mode (private_only, on by default) refuses any local endpoint that is not 127.0.0.1 / localhost
before a single request is made.
"""

from __future__ import annotations

import ipaddress
import json
import os
import shutil
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import local_paths

MODES = ("acp", "local", "byok")
CLIS = {
    "claude": {"label": "Claude Code", "exe": "claude", "kind": "stream-json",
               "note": "Uses your own Claude Code sign-in; Libre Terminal never reads or copies it."},
    "agy": {"label": "Antigravity CLI", "exe": "agy", "kind": "acp", "args": ["acp"],
            "note": "Agent Client Protocol over stdio; your own sign-in."},
    "gemini": {"label": "Gemini CLI", "exe": "gemini", "kind": "acp", "args": ["--acp"],
               "note": "Agent Client Protocol over stdio; your own sign-in."},
    "opencode": {"label": "OpenCode", "exe": "opencode", "kind": "acp", "args": ["acp"],
                 "note": "Agent Client Protocol over stdio; your own provider settings."},
    "codex-acp": {"label": "Codex (ACP adapter)", "exe": "codex-acp", "kind": "acp", "args": [],
                  "note": "Agent Client Protocol adapter for Codex; your own sign-in."},
}
LOCAL_PROVIDERS = {"ollama": ("Ollama", "http://127.0.0.1:11434", "/api/tags"),
                   "lmstudio": ("LM Studio", "http://127.0.0.1:1234", "/v1/models")}
BYOK_PROVIDERS = ("openrouter", "openai", "anthropic", "gemini", "groq", "deepseek", "custom")
LOCAL_NOTE = ("Small local models (under about 14B parameters) often call tools poorly and miscount figures: every "
              "number they write is still checked against the tool answers and flagged when it cannot be traced. "
              "Prefer a model with native tool calling (e.g. Qwen 2.5 / 3, Llama 3.1+, Mistral Small).")
CLOUD_NOTICE = ("A cloud provider receives your question, the tool answers of this turn (market data, filings) and the "
                "workspace summary, under that provider's own terms. Your API key stays sealed on this computer.")
PROBE_TIMEOUT = 1.5

DEFAULTS = {
    "mode": "acp", "cli": "claude", "local_provider": "ollama", "local_endpoint": "http://127.0.0.1:11434",
    "local_model": "", "private_only": True, "byok_provider": "openrouter", "byok_model": "", "byok_base_url": "",
    "cloud_notice_accepted": False,
}
_ENUMS = {"mode": MODES, "cli": tuple(CLIS), "local_provider": tuple(LOCAL_PROVIDERS), "byok_provider": BYOK_PROVIDERS}
_BOOLS = ("private_only", "cloud_notice_accepted")
_TEXT = {"local_endpoint": 200, "local_model": 120, "byok_model": 120, "byok_base_url": 200}
_lock = threading.Lock()


def config_path() -> Path:
    return local_paths.AI_DIR / "config.json"


def _clean_text(v: str, n: int) -> str:
    v = v.strip()
    if len(v) > n or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("too long or contains control characters")
    return v


def validate(update: dict, base: dict | None = None) -> dict:
    """A full config: `base` (default: DEFAULTS) with `update` applied; raises ValueError on any bad field."""
    if not isinstance(update, dict):
        raise ValueError("The AI settings must be an object.")
    cfg = dict(DEFAULTS)
    cfg.update({k: v for k, v in (base or {}).items() if k in DEFAULTS})
    for k, v in update.items():
        if k not in DEFAULTS:
            raise ValueError(f"Unknown AI setting {str(k)[:40]!r}.")
        if k in _ENUMS:
            if v not in _ENUMS[k]:
                raise ValueError(f"{k} must be one of: {', '.join(_ENUMS[k])}.")
        elif k in _BOOLS:
            if not isinstance(v, bool):
                raise ValueError(f"{k} must be true or false.")
        else:
            if not isinstance(v, str):
                raise ValueError(f"{k} must be text.")
            try:
                v = _clean_text(v, _TEXT[k])
            except ValueError as e:
                raise ValueError(f"{k}: {e}.") from None
        cfg[k] = v
    if cfg["local_endpoint"]:
        check_local_endpoint(cfg["local_endpoint"], cfg["private_only"])
    if cfg["byok_base_url"]:
        p = urlsplit(cfg["byok_base_url"])
        if p.scheme != "https" or not p.hostname or p.username or p.password:
            raise ValueError("byok_base_url must be an https:// address without a user name or password.")
    return cfg


def load_config(path: Path | None = None) -> dict:
    """The saved AI settings (DEFAULTS where the file is missing or a field is invalid)."""
    p = Path(path or config_path())
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return dict(DEFAULTS)
    if not isinstance(raw, dict):
        return dict(DEFAULTS)
    known = {k: v for k, v in raw.items() if k in DEFAULTS}
    try:
        return validate(known)
    except ValueError:
        pass
    cfg = dict(DEFAULTS)
    for k in sorted(known, key=lambda k: (k not in _BOOLS and k not in _ENUMS, k)):     # flags first, then text
        try:
            cfg = validate({k: known[k]}, cfg)
        except ValueError:
            continue
    return cfg


def save_config(update: dict, path: Path | None = None) -> dict:
    """Apply `update` to the saved settings and write them atomically; raises ValueError on a bad field."""
    p = Path(path or config_path())
    with _lock:
        cfg = validate(update, load_config(p))
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(cfg, f, indent=2, sort_keys=True)
                f.write("\n")
            local_paths.replace_file(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
    return cfg


# ------------------------------------------------------------------ CLIs
def detect_clis(which=shutil.which) -> list:
    """[{id, label, available, command, note}] for each supported CLI; `command` is the bare name, never a path."""
    out = []
    for cid, spec in CLIS.items():
        try:
            found = bool(which(spec["exe"]))
        except Exception:  # noqa: BLE001
            found = False
        out.append({"id": cid, "label": spec["label"], "available": found, "command": spec["exe"], "note": spec["note"]})
    return out


# ------------------------------------------------------------------ local endpoints
def is_loopback_host(host: str | None) -> bool:
    h = (host or "").strip().lower().strip("[]")
    if h == "localhost":
        return True
    try:
        return ipaddress.ip_address(h).is_loopback
    except ValueError:
        return False


def is_loopback_url(url: str) -> bool:
    try:
        p = urlsplit(url or "")
        return p.scheme in ("http", "https") and is_loopback_host(p.hostname) and not p.username and not p.password
    except ValueError:
        return False


def check_local_endpoint(url: str, private_only: bool = True) -> str:
    """The endpoint without a trailing slash; ValueError unless it is http(s), and loopback when private_only."""
    try:
        p = urlsplit((url or "").strip())
        port = p.port
    except ValueError:
        raise ValueError("The local model endpoint is not a valid address.") from None
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or (port is not None and not 0 < port < 65536):
        raise ValueError("The local model endpoint must look like http://127.0.0.1:11434.")
    if private_only and not is_loopback_host(p.hostname):
        raise ValueError("Local-Only Private Mode: the local model endpoint must be 127.0.0.1 or localhost.")
    return (url or "").strip().rstrip("/")


def _get_json(url: str, timeout: float):
    import httpx  # noqa: PLC0415
    with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False) as c:
        r = c.get(url, headers={"Accept": "application/json"})
        r.raise_for_status()
        return r.json()


def _model_names(provider: str, j) -> list:
    rows = (j or {}).get("models" if provider == "ollama" else "data") if isinstance(j, dict) else None
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            name = r.get("name") or r.get("model") or r.get("id")
            if isinstance(name, str) and name and len(name) <= 120:
                out.append(name)
    return out[:50]


def detect_local_models(cfg: dict | None = None, *, get=None) -> dict:
    """{providers: [{id, label, endpoint, available, models}], note}: what the loopback model servers answer.
    The configured endpoint is used for the configured provider; Private Mode is enforced before any request."""
    cfg = cfg or load_config()
    get = get or _get_json
    out = []
    for pid, (label, default, path) in LOCAL_PROVIDERS.items():
        endpoint = cfg.get("local_endpoint") if cfg.get("local_provider") == pid and cfg.get("local_endpoint") else default
        row = {"id": pid, "label": label, "endpoint": endpoint, "available": False, "models": []}
        try:
            endpoint = check_local_endpoint(endpoint, bool(cfg.get("private_only", True)))
        except ValueError as e:
            row["error"] = str(e)
            out.append(row)
            continue
        try:
            root = endpoint[:-3] if endpoint.endswith("/v1") else endpoint
            row["models"] = _model_names(pid, get(root + path, PROBE_TIMEOUT))
            row["available"] = True
        except Exception:  # noqa: BLE001  (not running, refused, timed out: simply not available)
            pass
        out.append(row)
    return {"providers": out, "note": LOCAL_NOTE}
