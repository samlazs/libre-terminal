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
import platform
import re
import shutil
import sys
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

import local_paths

MODES = ("acp", "local", "byok")
CLIS = {
    "claude": {"label": "Claude Code", "exe": "claude", "kind": "stream-json",
               "note": "Uses your own Claude Code sign-in; Libre Terminal never reads or copies it."},
    "agy": {"label": "Antigravity CLI", "exe": "agy", "kind": "acp",
            "args": ["acp", "--include-default-customizations=false", "--disable-telemetry"],
            "note": "Agent Client Protocol over stdio; your own sign-in."},
    "gemini": {"label": "Gemini CLI", "exe": "gemini", "kind": "acp", "args": ["--acp"],
               "note": "Agent Client Protocol over stdio; your own sign-in."},
    "opencode": {"label": "OpenCode", "exe": "opencode", "kind": "acp", "args": ["acp"],
                 "note": "Agent Client Protocol over stdio; your own provider settings."},
    "codex": {"label": "Codex CLI", "exe": "codex", "kind": "codex",
              "args": ["app-server", "--stdio",
                       "-c", "features.shell_tool=false", "-c", "features.unified_exec=false",
                       "-c", "features.apps=false", "-c", "features.plugins=false",
                       "-c", "features.browser_use=false", "-c", "features.computer_use=false",
                       "-c", "features.multi_agent=false", "-c", "features.multi_agent_v2=false",
                       "-c", "features.view_image=false", "-c", "features.sleep_tool=false",
                       "-c", 'web_search="disabled"', "-c", 'approval_policy="on-request"',
                       "-c", 'sandbox_mode="read-only"'],
              "note": "Native Codex app-server over stdio using your own sign-in."},
}
LOCAL_PROVIDERS = {"ollama": ("Ollama", "http://127.0.0.1:11434", "/api/tags"),
                   "lmstudio": ("LM Studio", "http://127.0.0.1:1234", "/v1/models")}
BYOK_PROVIDERS = ("openrouter", "openai", "anthropic", "gemini", "groq", "deepseek", "custom")
CLI_EFFORTS = ("", "low", "medium", "high", "xhigh", "max")
_CLI_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/@-]{1,120}$")
LOCAL_NOTE = ("Small local models (under about 14B parameters) often call tools poorly and miscount figures: every "
              "number they write is still checked against the tool answers and flagged when it cannot be traced. "
              "Prefer a model with native tool calling (e.g. Qwen 2.5 / 3, Llama 3.1+, Mistral Small).")
CLOUD_NOTICE = ("A cloud provider receives your question, the tool answers of this turn (market data, filings) and the "
                "workspace summary, under that provider's own terms. Your API key stays sealed on this computer.")
PROBE_TIMEOUT = 1.5

DEFAULTS = {
    "mode": "acp", "cli": "claude", "cli_model": "", "cli_effort": "",
    "local_provider": "ollama", "local_endpoint": "http://127.0.0.1:11434",
    "local_model": "", "private_only": True, "byok_provider": "openrouter", "byok_model": "", "byok_base_url": "",
    "cloud_notice_accepted": False, "allowed_providers": [],
}
_ENUMS = {"mode": MODES, "cli": tuple(CLIS), "cli_effort": CLI_EFFORTS,
          "local_provider": tuple(LOCAL_PROVIDERS), "byok_provider": BYOK_PROVIDERS}
_BOOLS = ("private_only", "cloud_notice_accepted")
_TEXT = {"cli_model": 120, "local_endpoint": 200, "local_model": 120, "byok_model": 120, "byok_base_url": 200}
_lock = threading.Lock()


def provider_key(cfg: dict | None) -> str:
    """Canonical key for the active provider: 'acp:<cli>', 'local:<provider>' or 'byok:<provider>'."""
    c = cfg or DEFAULTS
    mode = c.get("mode") or "acp"
    if mode == "acp":
        return f"acp:{c.get('cli') or 'claude'}"
    if mode == "local":
        return f"local:{c.get('local_provider') or 'ollama'}"
    return f"byok:{c.get('byok_provider') or 'openrouter'}"


def valid_provider_key(key) -> bool:
    if not isinstance(key, str) or ":" not in key:
        return False
    mode, _, pid = key.partition(":")
    if mode == "acp":
        return pid in CLIS
    if mode == "local":
        return pid in LOCAL_PROVIDERS
    if mode == "byok":
        return pid in BYOK_PROVIDERS
    return False


def is_allowed(cfg: dict | None) -> bool:
    """True only when the user has explicitly allowed the currently configured provider."""
    c = cfg or DEFAULTS
    allowed = c.get("allowed_providers")
    return isinstance(allowed, list) and provider_key(c) in allowed


def config_path() -> Path:
    return local_paths.AI_DIR / "config.json"


def _clean_text(v: str, n: int) -> str:
    v = v.strip()
    if len(v) > n or any(ord(c) < 32 or ord(c) == 127 for c in v):
        raise ValueError("too long or contains control characters")
    return v


def _defaults() -> dict:
    d = dict(DEFAULTS)
    d["allowed_providers"] = []
    return d


def validate(update: dict, base: dict | None = None) -> dict:
    """A full config: `base` (default: DEFAULTS) with `update` applied; raises ValueError on any bad field."""
    if not isinstance(update, dict):
        raise ValueError("The AI settings must be an object.")
    cfg = _defaults()
    cfg.update({k: (list(v) if k == "allowed_providers" and isinstance(v, list) else v) for k, v in (base or {}).items() if k in DEFAULTS})
    for k, v in update.items():
        if k not in DEFAULTS:
            raise ValueError(f"Unknown AI setting {str(k)[:40]!r}.")
        if k == "allowed_providers":
            if not isinstance(v, list) or len(v) > 32:
                raise ValueError("allowed_providers must be a list of provider ids.")
            seen: list[str] = []
            for item in v:
                if not valid_provider_key(item):
                    raise ValueError(f"Unknown provider {str(item)[:40]!r} in allowed_providers.")
                if item not in seen:
                    seen.append(item)
            v = seen
        elif k in _ENUMS:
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
            if k == "cli_model" and v and not _CLI_MODEL_RE.match(v):
                raise ValueError("cli_model may contain only letters, digits, and . _ : / @ -.")
        cfg[k] = v
    if base is not None and "allowed_providers" not in update:
        if cfg["byok_base_url"] != base.get("byok_base_url"):
            cfg["allowed_providers"] = [p for p in cfg["allowed_providers"] if p != "byok:custom"]
        if cfg["local_endpoint"] != base.get("local_endpoint"):
            lp = f"local:{cfg['local_provider']}"
            cfg["allowed_providers"] = [p for p in cfg["allowed_providers"] if p != lp]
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
        return _defaults()
    if not isinstance(raw, dict):
        return _defaults()
    known = {k: v for k, v in raw.items() if k in DEFAULTS}
    # Only saved settings may use the retired adapter id. Validation also deduplicates the allowlist.
    if known.get("cli") == "codex-acp":
        known["cli"] = "codex"
    if isinstance(known.get("allowed_providers"), list):
        known["allowed_providers"] = ["acp:codex" if k == "acp:codex-acp" else k for k in known["allowed_providers"]]
    try:
        return validate(known)
    except ValueError:
        pass
    cfg = _defaults()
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
def _platform_tag() -> str:
    m = platform.machine().lower()
    arch = "arm64" if ("arm" in m or "aarch64" in m) else "x64"
    if sys.platform == "win32":
        return f"win32-{arch}"
    if sys.platform == "darwin":
        return f"darwin-{arch}"
    return f"linux-{arch}"


def _t3_agy_candidates(home: Path) -> list[Path]:
    """Official Antigravity ACP binary managed by T3 Code (~/.t3/tools/antigravity-acp/<plat>/versions/<id>/agy)."""
    exe = "agy.exe" if sys.platform == "win32" else "agy"
    base = home / ".t3" / "tools" / "antigravity-acp" / _platform_tag()
    versions = base / "versions"
    out: list[Path] = []
    active = base / "active.json"
    try:
        rel = json.loads(active.read_text(encoding="utf-8")).get("releaseId")
        if isinstance(rel, str) and rel not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", rel):
            cand = versions / rel / exe
            if cand.resolve().is_relative_to(versions.resolve()):
                out.append(cand)
    except (OSError, ValueError, AttributeError):
        pass
    try:
        if versions.is_dir():
            dirs = sorted((d for d in versions.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)
            for d in dirs[:5]:
                cand = d / exe
                if cand not in out:
                    out.append(cand)
    except OSError:
        pass
    return out


def _known_cli_paths(cli_id: str, home: Path | None = None, env: dict | None = None) -> list[Path]:
    """Standard user-local install paths checked when a CLI is not on PATH (never exposed outside this module)."""
    home = home or Path.home()
    env = os.environ if env is None else env
    if sys.platform == "win32":
        local_app = Path(env.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        roaming_app = Path(env.get("APPDATA") or (home / "AppData" / "Roaming"))
        npm_bin = roaming_app / "npm"
        local_bin = home / ".local" / "bin"
        if cli_id == "agy":
            return [
                local_app / "agy" / "bin" / "agy.exe",
                local_app / "agy" / "bin" / "agy.cmd",
                local_app / "Programs" / "antigravity" / "bin" / "agy.exe",
                local_app / "Programs" / "antigravity" / "bin" / "agy.cmd",
                *_t3_agy_candidates(home),
                local_bin / "agy.exe",
            ]
        if cli_id == "claude":
            return [local_bin / "claude.exe", local_app / "Programs" / "claude" / "claude.exe",
                    npm_bin / "claude.cmd", home / ".claude" / "local" / "claude.exe"]
        if cli_id == "gemini":
            return [npm_bin / "gemini.cmd", local_bin / "gemini.exe"]
        if cli_id == "opencode":
            return [home / ".opencode" / "bin" / "opencode.exe", local_bin / "opencode.exe", npm_bin / "opencode.cmd"]
        if cli_id == "codex":
            app = local_app / "Programs" / "OpenAI" / "Codex"
            return [app / "bin" / "codex.exe", app / "codex.exe", npm_bin / "codex.cmd",
                    home / ".cargo" / "bin" / "codex.exe", local_bin / "codex.exe"]
        return []
    exe = CLIS[cli_id]["exe"]
    common = [home / ".local" / "bin" / exe, Path("/opt/homebrew/bin") / exe, Path("/usr/local/bin") / exe]
    if cli_id == "agy":
        return [home / ".local" / "bin" / "agy", home / ".antigravity" / "bin" / "agy",
                *_t3_agy_candidates(home), Path("/opt/homebrew/bin/agy"), Path("/usr/local/bin/agy")]
    if cli_id == "claude":
        return [home / ".local" / "bin" / "claude", home / ".claude" / "local" / "claude", *common[1:]]
    if cli_id == "opencode":
        return [home / ".opencode" / "bin" / "opencode", *common]
    if cli_id == "codex":
        return [Path("/Applications/Codex.app/Contents/Resources/codex"), home / ".cargo" / "bin" / exe, *common]
    return common


def resolve_cli(cli_id: str, which=None, *, search_known: bool | None = None, home: Path | None = None,
                env: dict | None = None) -> str | None:
    """Absolute executable path for `cli_id` (internal only; never returned by API routes), or None."""
    spec = CLIS.get(cli_id)
    if spec is None:
        return None
    use_which = shutil.which if which is None else which
    if search_known is None:
        search_known = which is None or which is shutil.which
    try:
        found = use_which(spec["exe"])
    except Exception:  # noqa: BLE001
        found = None
    if found:
        return str(found)
    if not search_known:
        return None
    for cand in _known_cli_paths(cli_id, home=home, env=env):
        try:
            if cand.is_file():
                return str(cand)
        except OSError:
            continue
    return None


def detect_clis(which=None, *, search_known: bool | None = None) -> list:
    """[{id, label, available, command, note}] for each supported CLI; `command` is the bare name, never a path."""
    out = []
    for cid, spec in CLIS.items():
        found = bool(resolve_cli(cid, which=which, search_known=search_known))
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
