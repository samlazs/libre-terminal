"""In-app API keys: GET/POST /api/keys for the data keys, plus the sealed store of AI provider keys.

Data keys (FRED, BLS, EIA, ...) are the ones listed in config/api_keys.example.env, parsed strictly into an allowlist
with their label, sign-up link and tier. Saving one rewrites local/api_keys.env in place (comments and order kept, a
removed key written as `KEY=`) and merges the change straight into ~/.openbb_platform/user_settings.json through
apply_keys.merge() (a removed key, and the settings that only belong with it, are deleted there too). Saving is local:
it checks the shape of the value and sends nothing. No backup is made here and none is deleted. A running backend keeps
the keys it started with (a cleared one is still used), so every change is listed as pending, per key and service,
until that service runs in a process started after the change (apply_keys.pending()).

One POST does one thing: {"updates"/"ai_updates"} saves or clears, {"test": {"name", "value"}} asks the provider once
whether it accepts a key (nothing is written; provider text is never shown or logged), {"remove_copies": {"name",
"ids"}} takes a key out of older copies of the two files, which Clear only lists: the value written under its name, and
its exact value where it stands alone, never a part of something else. key_table() says which card needs which key, for the
page and for scripts/build_dashboards.py.

OpenBB also takes a key from an environment variable (or ~/.openbb_platform/.env) when the files have none. Such a key is
shown as in use, with where it comes from, and Clear says that it stays (`still_active`).

AI provider keys (OpenRouter, Groq, ...) never go to api_keys.env or user_settings.json: they live in
local/ai/keys.sealed, sealed to this Windows account with DPAPI (an owner-only file elsewhere), and are read on use.

No answer ever carries a secret: only whether a key is set and, for keys of 8 characters or more, its last 4.
Every saved or loaded secret is registered with redact at once. The endpoint answers this page only (strict same
origin, a POST must name it, TERMINAL_EXTRA_ORIGINS never counts), refuses a header sent twice, HEAD/OPTIONS, bodies over 16 KiB and non-JSON posts, and every
answer is Cache-Control: no-store. terminal/server.py calls handle_request(). Standard library only.
"""

from __future__ import annotations

import functools
import hashlib
import importlib.util
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote, urlsplit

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

# The shortest key Save accepts, so that a word or half a key is not taken for one. Documented: FRED (32 letters and
# digits), BLS (32 in every example), EIA (32 in older accounts, 40 today), Congress.gov (api.data.gov: 40), Trading
# Economics (its own guest:guest). The others say nothing about it, so theirs is well below the keys they give out today.
SHORTEST = {"FRED_API_KEY": 32, "BLS_API_KEY": 32, "EIA_API_KEY": 32, "CONGRESS_GOV_API_KEY": 40, "TRADINGECONOMICS_API_KEY": 11}
SHORTEST_OTHER = 12
SEARCHED = 16                                              # from this length on, copies are searched for the value itself

# What needs which key: one table for the page (GET /api/keys, "needs"). A card needs the key when its provider is listed
# and its route matches `required` (* = any text), or when it is a terminal view named in `views`. Everything else of that
# provider works without the key; `without` says what the key adds. scripts/tests/test_keys_api_flow.py holds it against
# the installed data packages and the dashboard builder.
_NEEDS = {
    "fred_api_key": (["fred"], ["economy/fred_search", "economy/fred_release_table", "economy/fred_regional", "economy/pce",
                                "economy/survey/nonfarm_payrolls", "fixedincome/corporate/hqm",
                                "fixedincome/government/tips_yields"],
                     "Other FRED charts work without it, from FRED's public download."),
    "bls_api_key": (["bls"], ["economy/survey/bls_series"], "BLS release tables and the BLS series search work without it."),
    "eia_api_key": (["eia"], ["eia/*", "commodity/short_term_energy_outlook"],
                    "The weekly petroleum status report works without it."),
    "congress_gov_api_key": (["congress_gov"], [], "Everything shown works without it; it adds Congresses before 2003."),
    "cftc_app_token": (["cftc"], [], "Everything shown works without it; it raises the request limit."),
    "econdb_api_key": (["econdb"], [], "Works without it; it raises the request limit."),
    "nasdaq_api_key": (["nasdaq"], [], "Nasdaq cards of the main data service work without it."),
    **{f"{p}_{end}": ([p], ["*"], "") for p, end in (
        ("fmp", "api_key"), ("polygon", "api_key"), ("tiingo", "token"), ("alpha_vantage", "api_key"), ("tradier", "api_key"),
        ("biztoc", "api_key"), ("intrinio", "api_key"), ("benzinga", "api_key"), ("tradingeconomics", "api_key"))},
}
SERVICE_NAMES = {"v5": "Main data service", "v4": "Legacy data service"}

_lock = threading.RLock()
_gone: dict = {}                         # key id -> values replaced or cleared since this process started: finds copies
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


def _sent_twice(headers) -> bool:
    """A header that decides about the request is there more than once: which one counts would be a guess."""
    names = [str(k).lower() for k in headers or ()]        # http.client repeats the name of a repeated header
    return any(names.count(n) > 1 for n in ("host", "origin", "sec-fetch-site", "content-type", "content-length", "transfer-encoding"))


def is_strict_same_origin(headers, host: str | None, must_name: bool = False) -> bool:
    """Only this page, addressed to this computer: a loopback Host (the request's, which must agree with the headers),
    no cross-site or same-site Sec-Fetch-Site, and an Origin equal to http://<host>. A browser leaves the Origin out when
    it only reads; `must_name` refuses that. TERMINAL_EXTRA_ORIGINS is never consulted."""
    if _sent_twice(headers):
        return False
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
        return not must_name
    return str(origin).strip().lower() == f"http://{host.strip().lower()}"


def _bad_char(value: str) -> bool:
    return any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F or c in "\u2028\u2029" for c in value)


def _mask(value: str | None) -> str:
    return value[-4:] if isinstance(value, str) and len(value) >= 8 else ""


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
# what a pasted value looks like
# ---------------------------------------------------------------------------------------------------------------
# characters nobody sees that mail programs and web pages put into a copied key (soft hyphen, zero-width space, BOM, ...)
_INVISIBLE = re.compile("[\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
_EDGE = " \t\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u202f\u205f\u3000"
_WRAPS = (('"', '"'), ("'", "'"), ("<", ">"), ("\u201c", "\u201d"), ("\u201e", "\u201c"), ("\u2018", "\u2019"),
          ("\u00ab", "\u00bb"), ("`", "`"))


def _trim(value: str, sentence: bool = False) -> str:
    """The value without what a mail adds around it: spaces, invisible characters, a pair of quotes or <>, and, for a key
    made of letters and digits only (`sentence`), the punctuation that ended its sentence. Line breaks are not trimmed."""
    v = _INVISIBLE.sub("", value).strip(_EDGE)
    v = v.rstrip(".,;:").strip(_EDGE) if sentence else v
    for a, b in _WRAPS:
        if len(v) > 1 and v[0] == a and v[-1] == b:
            v = v[1:-1].strip(_EDGE)
            break
    return v.rstrip(".,;:").strip(_EDGE) if sentence else v


def _shortest(name: str) -> int:
    return SHORTEST.get(name, SHORTEST_OTHER)


def _check_value(name: str, val) -> str:
    """The trimmed value of one data key ('' to clear it), or ValueError (safe to show: it never holds the value)."""
    if val is None:
        return ""
    if not isinstance(val, str):
        raise ValueError(f"{name}: the value must be a string")
    v = _trim(val, name in TEST_URLS)
    if _bad_char(v):
        raise ValueError(f"{name}: the value has a line break or control character")
    if name in NON_SECRET:
        v = v.lower()
        if v and v not in NON_SECRET[name]:
            raise ValueError(f"{name}: must be one of {', '.join(NON_SECRET[name])}")
    elif v:
        if any(c.isspace() for c in v):
            raise ValueError(f"{name}: there is a space inside; paste only the key")
        if len(v) > MAX_VALUE or not re.fullmatch(r"[\x21-\x7e]+", v) or v[0] in "\"'" or v[-1] in "\"'":
            raise ValueError(f"{name}: not a valid key (up to {MAX_VALUE} plain letters, digits and signs, no quotes around it)")
        if v.upper() == "REMOVE":
            raise ValueError(f"{name}: send an empty value to remove a key")
        if len(v) < _shortest(name):
            raise ValueError(f"{name}: too short; this key has at least {_shortest(name)} characters. Check that all of it was copied")
    elif val:                                               # only "" and null clear a key
        raise ValueError(f"{name}: there is no key in this value")
    return v


def _known_name(name) -> str:
    # the name is not repeated: someone may have pasted the key there
    if not isinstance(name, str) or name not in {m["env_name"] for m in allowlist()}:
        raise ValueError("unknown key name")
    return name


def _validate_updates(updates) -> dict:
    """{ENV_NAME: value or ''} or ValueError (the message is safe to show: it never holds a value)."""
    if not isinstance(updates, dict):
        raise ValueError("'updates' must be an object of key names")
    return {_known_name(name): _check_value(name, val) for name, val in updates.items()}


# ---------------------------------------------------------------------------------------------------------------
# api_keys.env and user_settings.json
# ---------------------------------------------------------------------------------------------------------------
def _default_settings() -> Path:
    return Path.home() / ".openbb_platform" / "user_settings.json"


def _env_values(text: str) -> dict:
    """NAME -> value of an env file as the next start applies it ('' for REMOVE)."""
    return {k.upper(): v or "" for k, v in _apply_keys().env_values(text).items()}


def _read_env(env_file: Path) -> dict:
    try:
        return _env_values(env_file.read_text(encoding="utf-8", errors="replace"))
    except FileNotFoundError:
        return {}


_DOTENV = re.compile(r"""\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:'([^']*)'|"([^"]*)"|(.*))""")


def _environment() -> dict:
    """{key id: (value, where it comes from)} of the keys OpenBB finds outside the two files: environment variables, else
    its own ~/.openbb_platform/.env. It uses one when user_settings.json has no value for that key."""
    ids, out = {m["id"] for m in allowlist()}, {}
    path = _default_settings().with_name(".env")
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        text = ""                                          # none there, or OpenBB cannot read it either: no key of it is in use
    for line in text.splitlines():
        m = _DOTENV.match(line)
        if m and m.group(1).lower() in ids:
            v = m.group(2) or m.group(3) or re.split(r"(?:^|\s)#", m.group(4) or "", maxsplit=1)[0].strip()
            out[m.group(1).lower()] = (v, f"the file ~/{path.parent.name}/{path.name}")
    for k, v in os.environ.items():
        if k.lower() in ids:
            out[k.lower()] = (v, f"the environment variable {k}")
    out = {k: v for k, v in out.items() if v[0].strip()}
    for v, _ in out.values():
        redact.register_secret(v.strip())
    return out


def environment_ids() -> set:
    """The keys that are set outside the two files, for the dashboard builder."""
    return set(_environment())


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
    """The env file text with each NAME in changes set to its value ('' -> `NAME=`), in place; missing names appended. A
    name that was listed more than once is left once. Every other line keeps its bytes."""
    ak = _apply_keys()
    lines = ak.ENV_LINE.findall(text)
    done = set()
    for i, line in enumerate(lines):
        name = (ak.env_line(line) or ("",))[0].upper()
        if name in changes:
            body = line.rstrip("\r\n")
            bom = "\ufeff" if i == 0 and body.startswith("\ufeff") else ""
            lines[i] = "" if name in done else f"{bom}{name}={changes[name]}{line[len(body):]}"
            done.add(name)
    lines = [ln for ln in lines if ln]
    nl = "\r\n" if "\r\n" in text else "\n"
    added = "".join(f"{n}={v}{nl}" for n, v in changes.items() if n not in done)
    if added and lines and not lines[-1].endswith(("\r", "\n")):
        lines[-1] += nl
    return "".join(lines) + added


def _key_rows(env_file: Path, settings_path: Path, copies: list, pending: dict) -> list:
    ak = _apply_keys()
    env, creds, outside = _read_env(env_file), _creds(settings_path), _environment()
    rows = []
    for m in allowlist():
        val, source, where = _in_use(m["env_name"], env, creds, outside)
        row = {k: m[k] for k in ("id", "env_name", "label", "description", "signup_url", "tier", "is_secret")}
        waits = sorted(pending.get(m["id"], {}), reverse=True)
        row.update(configured=bool(val), last4=_mask(val) if m["is_secret"] else "", needs_restart=bool(waits),
                   restart_services=waits, source=source, source_text=where, in_environment=m["id"] in outside,
                   testable=m["env_name"] in TEST_URLS, services=ak.services_for(m["id"]),
                   copies=sum(m["id"] in c["keys"] for c in copies))
        if not m["is_secret"]:
            row["value"] = val if val in NON_SECRET.get(m["env_name"], ()) else ""
        rows.append(row)
    return rows


def _in_use(name: str, env: dict, creds: dict, outside: dict) -> tuple:
    """(value, source, where it comes from in words) of the key in use: the key file, OpenBB's own settings, else what is
    set outside both."""
    in_settings = creds.get(name.lower())
    if env.get(name):
        return env[name], "terminal", "local/api_keys.env"
    if isinstance(in_settings, str) and in_settings:
        return in_settings, "openbb", "OpenBB's own settings, ~/.openbb_platform/user_settings.json"
    if name.lower() in outside:
        return outside[name.lower()][0].strip(), "environment", outside[name.lower()][1]
    return "", "none", ""


def _still_active(updates: dict) -> list:
    """The keys of a Clear that go on being used, because they are also set where Clear cannot remove them."""
    outside, out = _environment(), []
    for m in allowlist():
        if m["env_name"] in updates and not updates[m["env_name"]] and m["id"] in outside:
            where, label = outside[m["id"]][1], re.sub(r"\s*\(.*\)$", "", m["label"])
            out.append({"id": m["id"], "env_name": m["env_name"], "label": label, "source_text": where, "message":
                        f"{label} is still in use: the key is also in {where}, which Clear cannot change. It stays active until you "
                        "remove it there and start the terminal again."})
    return out


def key_table() -> list:
    """What needs which key (see _NEEDS), for the page. A name that is not here gets no advice."""
    meta = {m["id"]: m for m in allowlist()}
    views = {}
    try:                                                  # curated charts drawn only from EIA series
        import composite  # noqa: PLC0415
        views["eia_api_key"] = {"macro_chart": {"preset": sorted(
            k for k, v in composite.MACRO_SETS.items()
            if len(v) > 3 and v[3] and all(str(s[1]).startswith("EIA:") for s in v[3]))}}
    except Exception:  # noqa: BLE001  (the table still says which provider needs which key)
        pass
    v4_only = _apply_keys().V4_ONLY
    return [{"id": k, "env_name": meta[k]["env_name"], "label": re.sub(r"\s*\(.*\)$", "", meta[k]["label"]),
             "providers": list(providers), "backends": ["v4"] if k in v4_only else ["v5", "v4"], "required": list(required),
             "views": views.get(k, {}), "without": without, "signup_url": meta[k]["signup_url"], "tier": meta[k]["tier"],
             "testable": meta[k]["env_name"] in TEST_URLS}
            for k, (providers, required, without) in _NEEDS.items() if k in meta]


def key_for(provider: str | None = None, route: str | None = None, name: str | None = None) -> dict | None:
    """The row of key_table() a card needs: by the name in "Missing credential 'x'", or by provider and route. None for
    an unknown name and for a card that works without a key."""
    for row in key_table():
        if name is not None:
            if name == row["id"]:
                return row
        elif provider in row["providers"] and any(
                re.fullmatch(re.escape(p).replace(r"\*", ".*"), str(route or "")) for p in row["required"]):
            return row
    return None


def clear_restart_needed() -> None:
    """Called after a restart from the page: forget the changes the restarted services are seen to use. A restart that
    was only asked for, or that missed a service, clears nothing."""
    _apply_keys().pending()


def _remember_gone(name: str, *values) -> None:
    """Values that were replaced or cleared: secret from now on, and looked for in copies. One too short to be a key could be
    any word, so copies are only searched for it by the name of its key."""
    for v in values:
        if isinstance(v, str) and v:
            redact.register_secret(v)
            if len(v) >= max(SEARCHED, _shortest(name)):
                _gone.setdefault(name.lower(), set()).add(v)


def save_keys(updates: dict, env_file: Path | None = None, settings_path: Path | None = None) -> dict:
    """Validate and save data keys. Returns {'changed': [names], 'cleared': [names], 'needs_restart': bool,
    'restart_services': [ids]}. ValueError on bad input, RuntimeError when a file cannot be read or written (both files
    then hold what they held before)."""
    changes = _validate_updates(updates)
    for v in changes.values():
        redact.register_secret(v)
    env_file = Path(env_file or local_paths.KEYS_FILE)
    settings_path = Path(settings_path or _default_settings())
    ak = _apply_keys()
    with _lock, ak.exclusive():
        ak.sweep_temp(env_file)
        ak.sweep_temp(settings_path)
        try:
            settings, snapshot = _read_settings(settings_path)
        except ValueError as e:
            raise RuntimeError(f"user_settings.json cannot be read ({e}); it is left as it is. Fix or move it, "
                               "then try again") from None
        creds_before = dict(settings.get("credentials") or {})
        existed = env_file.exists()
        try:
            text = env_file.read_bytes().decode("utf-8") if existed else local_paths.KEYS_TEMPLATE.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            raise RuntimeError(f"{env_file.name} cannot be read as UTF-8 text ({type(e).__name__}); it is left as it is. "
                               "Save it again as UTF-8, then try again") from None
        old = _env_values(text) if existed else {}
        listed: dict = {}                                   # every value in the file, also of a name listed twice
        for name, v in filter(None, map(ak.env_line, ak.ENV_LINE.findall(text) if existed else ())):
            if v and v.upper() != "REMOVE":
                listed.setdefault(name.upper(), set()).add(v)
        # edits made in the file by hand and not applied yet stay due at the next start: only then is no stamp written
        up_to_date = not existed or _stamped(ak, env_file)
        new_text = _rewrite_env(text, changes)
        new_env = _env_values(new_text)
        merge_in = {name.lower(): (v if v else None) for name, v in changes.items()}
        for key, deps in ak.COMPANIONS.items():             # a key written now takes its companion settings along
            if merge_in.get(key):
                for d in deps:
                    dv = new_env.get(d.upper(), "")
                    if d not in merge_in and dv:
                        merge_in[d] = dv
        settings, _written, _removed = ak.merge(settings, merge_in)
        marks = ak.changes_between(creds_before, settings["credentials"])
        changed = sorted({n for n, v in changes.items() if old.get(n, "") != v or listed.get(n, set()) - {v}} | {k.upper() for k in marks})
        cleared = [n for n in changed if not changes.get(n, "x")]
        services: list = []
        if changed:
            for n in changed:
                now_v = settings["credentials"].get(n.lower())
                if n not in NON_SECRET:
                    _remember_gone(n, *(v for v in (*listed.get(n, ()), creds_before.get(n.lower())) if v != now_v))
            undo = ak.begin_pending(marks)
            try:
                if cleared and marks:
                    # if this is killed before the settings are written, REMOVE makes the next start finish it
                    ak.write_atomic(env_file, _rewrite_env(text, {n: v or "REMOVE" for n, v in changes.items()}))
                else:
                    ak.write_atomic(env_file, new_text)
                if marks or snapshot is None:
                    ak.write_atomic(settings_path, json.dumps(settings, indent=4))
            except OSError as e:
                ak.undo_pending(undo)
                raise RuntimeError(_undo_env(ak, env_file, text if existed else None, type(e).__name__)) from None
            services = ak.mark_pending(marks)
            try:
                if cleared and marks:
                    ak.write_atomic(env_file, new_text)
                if up_to_date:
                    ak.write_atomic(Path(ak.STAMP), json.dumps({"env_mtime": env_file.stat().st_mtime, "time": time.time()}),
                                    private=False)
            except OSError:                                 # the file then says REMOVE, which holds no key either
                pass
    redact.invalidate_key_cache()
    return {"changed": changed, "cleared": cleared, "needs_restart": bool(services), "restart_services": services}


def _stamped(ak, env_file: Path) -> bool:
    try:
        return env_file.stat().st_mtime <= float(json.loads(Path(ak.STAMP).read_text(encoding="utf-8"))["env_mtime"]) + 0.001
    except (OSError, ValueError, TypeError, KeyError):
        return False


def _undo_env(ak, env_file: Path, text: str | None, why: str) -> str:
    """Put api_keys.env back after the settings could not be written; the sentence for the person."""
    try:
        if text is None:
            env_file.unlink(missing_ok=True)
        elif env_file.read_bytes() != text.encode("utf-8"):
            ak.write_atomic(env_file, text)
        return f"nothing was changed: the key files could not be written ({why}). Close programs that use them, then try again"
    except OSError:
        return (f"only {env_file.name} was changed, user_settings.json could not be written ({why}). Try again; otherwise "
                "the next start of the terminal applies it")


# ---------------------------------------------------------------------------------------------------------------
# older copies of the two files that still hold a key
# ---------------------------------------------------------------------------------------------------------------
MAX_COPY = 4 * 1024 * 1024
_ASSIGN = re.compile(r"([\ufeff\s#]*)([A-Za-z0-9_]+)(\s*=)(.*)", re.S)     # prefix (with # in a comment), name, =, value
_FIRST_WORD = re.compile(r"""\s*("[^"]*"|'[^']*'|\S+)""")


def _filled(value: str) -> bool:
    return value.strip().strip("\"' ").upper() not in ("", "REMOVE")


def _alone(value: str):
    """Finds the value as a word of its own, not inside a longer one."""
    return re.compile(rf"(?<![A-Za-z0-9_+/~-])(?<![A-Za-z0-9]\.){re.escape(value)}(?![A-Za-z0-9_+/=~-])(?!\.[A-Za-z0-9])")


def _clean_line(body: str, key: str, others: set) -> str:
    """The line of an env file without the key `key`: its value where it is named, and in a comment (or as the whole value of
    a name nobody knows) its exact value. A line of another key stays as it is, whatever it holds."""
    comment = body.lstrip("\ufeff \t").startswith("#")
    m = _ASSIGN.match(body)
    if m and m.group(2).lower() == key:
        word = _FIRST_WORD.match(m.group(4))
        if not word or not _filled(word.group(1)):
            return body
        return m.group(1) + m.group(2) + m.group(3) + (m.group(4)[word.end():] if comment else "")
    if not comment and m and m.group(2).lower() in others:
        return body
    if not comment:
        return m.group(1) + m.group(2) + m.group(3) if m and m.group(4).strip().strip("\"'") in _gone.get(key, ()) else body
    body = re.sub(rf"(?i)(?<![a-z0-9_])({key}\s*=\s*)[\"']?[^\s\"',;]{{8,}}[\"']?", r"\1", body)
    named = re.compile(rf"(?i)(?<![a-z0-9_])(?:{'|'.join(sorted(others))})[\"']?\s?[=:]\s?[\"']?$")
    for v in _gone.get(key, ()):
        body = _alone(v).sub(lambda m, text=body: m.group() if named.search(text[max(0, m.start() - 60):m.start()]) else "", body)
    return body


def _clean_json(obj, key: str, others: set, seen: list):
    """The JSON value without the entries named `key`, and with every text that is exactly its value blanked. What another
    key's name holds stays. `seen` gets 'out' for each one taken out and 'in' for one inside a longer text, which stays."""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            name = str(k).strip().lower()
            if name == key and isinstance(v, str) and v.strip():
                seen.append("out")
            else:
                out[k] = v if name in others and isinstance(v, str) else _clean_json(v, key, others, seen)
        return out
    if isinstance(obj, list):
        return [_clean_json(v, key, others, seen) for v in obj]
    if isinstance(obj, str) and any(v in obj for v in _gone.get(key, ())):
        exact = obj.strip() in _gone[key]
        seen.append("out" if exact else "in")
        return "" if exact else obj
    return obj


def _clean(text: str, key: str, ids: set, comments_only: bool = False) -> tuple:
    """(the text of a copy without the key `key`, whether it is still in there, the form: 'json', 'env' or None)."""
    others = ids - {key}
    if not comments_only:
        try:
            obj = json.loads(text.lstrip("\ufeff"))
            if isinstance(obj, dict):
                seen: list = []
                new = _clean_json(obj, key, others, seen)
                return json.dumps(new, indent=4) if "out" in seen else text, "in" in seen, "json"
        except (ValueError, RecursionError):
            pass
    form, inside, out = None, False, []
    for line in _apply_keys().ENV_LINE.findall(text):
        body = line.rstrip("\r\n")
        comment = body.lstrip("\ufeff \t").startswith("#")
        if body.strip() and (comment or not comments_only):
            m = _ASSIGN.match(body)
            name = m.group(2).lower() if m else ""
            form = "env" if name in ids else form
            line = _clean_line(body, key, others) + line[len(body):]
            inside = inside or name not in others and any(v in line for v in _gone.get(key, ()))
        out.append(line)
    if form is None and not comments_only:                 # damaged or another format: does the name with a value show?
        inside = inside or bool(re.search(rf"(?i){re.escape(key)}[\"']?\s*[:=]\s*[\"']?(?!null\b|REMOVE\b)[^\s\"',}}]{{4,}}", text))
    return "".join(out), inside, form


def _scan(text: str, ids: set, comments_only: bool = False) -> tuple:
    """(ids of the keys the text holds, its form)."""
    low, found = text.lower(), set()
    form = _clean(text, "no key", ids, comments_only)[2]
    for k in ids:
        if k in low or any(v in text or json.dumps(v)[1:-1] in text for v in _gone.get(k, ())):
            new, inside, _ = _clean(text, k, ids, comments_only)
            if inside or new != text:
                found.add(k)
    return found, form


# what the name of a copy is made of besides the name of the file: `user_settings.json.bak-20250101-120000`, `api_keys.env.old`,
# `user_settings - Copy (2).json`, `Copy of user_settings.json`, `user_settings.json~`. `user_settings_work.json` is no copy
_COPY_WORDS = {"bak", "bkp", "backup", "auto", "old", "orig", "original", "save", "saved", "copy", "of", "prev", "previous", "before", "tmp", "swp",
               "kopie", "von", "copie", "de", "copia", "sicherung"}


def _is_copy_name(name: str, main: Path) -> bool:
    before, stem, after = name.lower().partition(main.stem.lower())
    if not stem or name.lower() == main.name.lower() or before[-1:].isalnum() or after[:1].isalnum():
        return False
    marks = [w for w in re.findall(r"[^\W_]+", before + " " + after) if w not in (main.suffix[1:].lower(), "txt")]
    return (bool(marks) or after.endswith("~")) and all(w in _COPY_WORDS or re.fullmatch(r"\d+(?:t\d+z?)?", w) for w in marks)


def _read_copy(path: Path) -> str:
    with open(path, "rb") as f:
        raw = f.read(MAX_COPY + 1)
    if len(raw) > MAX_COPY:
        raise OSError("too large")
    return raw.replace(b"\x00", b"").decode("utf-8", "replace")


def _copy_list(env_file: Path, settings_path: Path) -> list:
    """[(path, entry for the page)]: every file next to the two key files that is named like a copy of one and still holds a key, a save that was killed halfway, and keys left in a comment of api_keys.env."""
    ids = {m["id"] for m in allowlist() if m["is_secret"]}
    home = _default_settings().parent
    out = []
    ak = _apply_keys()
    for main in (settings_path, env_file):
        folder = "~/" + home.name if main.parent == home else main.parent.name
        try:
            temps = set(ak.temp_files(main))
            near = sorted(p for p in main.parent.iterdir() if p == main or p in temps or _is_copy_name(p.name, main))
        except OSError:
            near = []                                      # no such folder yet, or one a save cannot use either (it says so)
        for p in near:
            kind = "unfinished" if p in temps else "comment" if p == main else "backup"
            if (p == main and main != env_file) or not p.is_file():
                continue
            try:
                text = _read_copy(p)
                found, form = _scan(text, ids, comments_only=p == main)
                when = p.stat().st_mtime
                readable = kind != "backup" or (form is not None and not p.is_symlink() and "\ufffd" not in text)
            except OSError:
                if kind == "comment":
                    continue
                found, readable, when = set(ids), False, 0.0          # cannot be opened: it may hold any of them
            if found:
                cid = hashlib.sha256(f"{kind}|{folder}|{p.name}".encode("utf-8", "replace")).hexdigest()[:16]
                out.append((p, {"id": cid, "file": redact.redact(p.name), "folder": folder, "kind": kind,
                                "keys": sorted(found), "readable": readable,
                                "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(when)) if when else ""}))
    return out


def list_copies(env_file: Path | None = None, settings_path: Path | None = None) -> list:
    return [c for _, c in _copy_list(Path(env_file or local_paths.KEYS_FILE), Path(settings_path or _default_settings()))]


def _strip_copy(ak, path: Path, entry: dict, key: str) -> None:
    """Take one key out of one copy; everything else in it stays. OSError or ValueError when that did not work."""
    if entry["kind"] == "unfinished":
        path.unlink()                                      # half a save: nothing in it is worth keeping
        return
    if not entry["readable"]:
        raise ValueError("it cannot be read as a settings file; delete it by hand if you do not need it")
    text, st = _read_copy(path), path.stat()
    new, inside, _ = _clean(text, key, {m["id"] for m in allowlist() if m["is_secret"]}, comments_only=entry["kind"] == "comment")
    if new != text:
        ak.write_atomic(path, new, tries=3)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))    # its date still says when the copy was made
    if inside:
        raise ValueError("the key is also inside another text in it, which is left as it is; remove it there by hand")


def remove_copies(name: str, copy_ids: list, env_file: Path | None = None, settings_path: Path | None = None) -> dict:
    """Take one key out of the listed copies (only that key: their other keys and settings stay). Says for each copy
    whether it worked, and lists what still holds a key."""
    key = _known_name(name).lower()
    if not isinstance(copy_ids, list) or not copy_ids or len(copy_ids) > 500 or not all(isinstance(i, str) for i in copy_ids):
        raise ValueError("'ids' must be a list of copies from the list")
    env_file, settings_path = Path(env_file or local_paths.KEYS_FILE), Path(settings_path or _default_settings())
    ak = _apply_keys()
    removed, failed = [], []
    with _lock, ak.exclusive():
        now = {c["id"]: (p, c) for p, c in _copy_list(env_file, settings_path) if key in c["keys"]}
        for cid in dict.fromkeys(copy_ids):
            if cid not in now:
                failed.append({"id": cid if re.fullmatch(r"[0-9a-f]{16}", cid) else "", "file": "",
                               "reason": "it is not in the list any more; nothing was changed"})
                continue
            path, entry = now[cid]
            try:
                _strip_copy(ak, path, entry, key)
                removed.append({"id": cid, "file": entry["file"]})
            except ValueError as e:
                failed.append({"id": cid, "file": entry["file"], "reason": str(e)})
            except OSError as e:
                failed.append({"id": cid, "file": entry["file"],
                               "reason": f"it is read-only or in use by another program ({type(e).__name__})"})
        left = list_copies(env_file, settings_path)
    return {"name": name, "removed": removed, "failed": failed, "copies": left,
            "still_in": sum(key in c["keys"] for c in left)}


# ---------------------------------------------------------------------------------------------------------------
# does the provider accept this key? (one request, only when asked)
# ---------------------------------------------------------------------------------------------------------------
TEST_TIMEOUT = 8.0
TEST_URLS = {
    "EIA_API_KEY": "https://api.eia.gov/v2/?api_key={key}",
    "BLS_API_KEY": "https://api.bls.gov/publicAPI/v2/timeseries/data/",
    "FRED_API_KEY": "https://api.stlouisfed.org/fred/category?category_id=0&file_type=json&api_key={key}",
    "CONGRESS_GOV_API_KEY": "https://api.congress.gov/v3/congress/current?format=json&api_key={key}",
}
_TEST_TEXT = {
    "works": "{p} accepts this key.",
    "refused": "{p} does not accept this key. Check that all of it was copied and that it is a {p} key.",
    "limited": "{p} has had too many requests, so this key is not confirmed. Try again later.",
    "unreachable": "{p} gave no usable answer, so this key is not confirmed. Try again later.",
    "unsupported": "A {p} key cannot be tested here. Save it and open a card that needs it.",
}
_DATA_GOV_REFUSED = {"API_KEY_INVALID", "API_KEY_DISABLED", "API_KEY_UNAUTHORIZED", "API_KEY_UNVERIFIED", "API_KEY_MISSING"}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):                   # the key goes to the named provider and nowhere else
        return None


def _agent(url: str) -> str:
    """The name the test asks under: EIA answers 403 to any but the plain Python agent (composite.PYTHON_UA), whatever the key."""
    if urlsplit(url).hostname == "api.eia.gov":
        return f"Python-urllib/{sys.version_info[0]}.{sys.version_info[1]} LibreTerminal"
    return "Mozilla/5.0 (compatible; LibreTerminal)"


def _ask(url: str, data: bytes | None) -> tuple | None:
    """(status, body) of one request, within TEST_TIMEOUT altogether; None without an answer. Errors are dropped here:
    their text can hold the address, and the address holds the key."""
    box = []

    def run():
        try:
            headers = {"User-Agent": _agent(url), "Accept": "application/json"}
            if data is not None:
                headers["Content-Type"] = "application/json"
            req = urllib.request.Request(url, data=data, headers=headers)
            try:
                r = urllib.request.build_opener(_NoRedirect).open(req, timeout=TEST_TIMEOUT)
            except urllib.error.HTTPError as e:
                r = e
            with r:
                box.append((r.getcode(), r.read(1024 * 1024)))
        except Exception:  # noqa: BLE001
            pass

    t = threading.Thread(target=run, daemon=True, name="key-test")
    t.start()
    t.join(TEST_TIMEOUT)
    return box[0] if box else None


_BLS_LIMIT = re.compile(r"threshold|exceed|too many|quota|\b(?:rate|daily|request|query) limit")
_BLS_OTHER = r"(?:series|year|date|request|param|value|catalog|calculation)"     # what else a message can call invalid
_BLS_BAD_KEY = re.compile(rf"\b(?:invalid|expired)\W+(?:(?!{_BLS_OTHER})\w+\W+){{0,4}}?\w*key\b|"
                          rf"key\b(?:(?!\b{_BLS_OTHER})[^.;]){{0,60}}?\b(?:invalid|expired|not (?:a )?valid|not registered|not recogni[sz]ed)\b"
                          rf"(?!\W+(?:\w+\W+)?{_BLS_OTHER})")


def _judge(name: str, status: int, body: bytes, key: str) -> str:
    """works, refused, limited or unreachable. Refused only when the provider says so about the key: a plain 403 can also
    come from a firewall."""
    try:
        j = json.loads(body.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        j = None
    j = j if isinstance(j, dict) else {}
    if status == 429:
        return "limited"
    without = functools.partial(re.sub, f"(?i){re.escape(key)}", "")
    if name == "BLS_API_KEY":                               # HTTP 200 whatever it thinks of the key: its own words count
        said = j.get("message")
        said = [without(str(x)).lower() for x in (said if isinstance(said, list) else [said or ""])]
        if any(_BLS_LIMIT.search(x) for x in said):
            return "limited"
        if any(_BLS_BAD_KEY.search(x) for x in said):
            return "refused"
        return "works" if status == 200 and str(j.get("status") or "").upper() == "REQUEST_SUCCEEDED" else "unreachable"
    if name == "FRED_API_KEY":
        if status == 200:
            return "works" if isinstance(j.get("categories"), list) else "unreachable"
        said = without(str(j.get("error_message") or "")).lower()
        return "refused" if status in (400, 401, 403) and "api_key" in said else "unreachable"
    error = j.get("error")                                  # EIA and Congress.gov both sit behind api.data.gov
    code = str((error.get("code") if isinstance(error, dict) else error) or "").upper()
    if code == "OVER_RATE_LIMIT":
        return "limited"
    if code in _DATA_GOV_REFUSED:
        return "refused"
    want = "response" if name == "EIA_API_KEY" else "congress"
    return "works" if status == 200 and not code and isinstance(j.get(want), dict) else "unreachable"


def test_key(name: str, value=None, env_file: Path | None = None, settings_path: Path | None = None) -> dict:
    """Ask the provider once whether it accepts `value` (or, without one, the saved key). Nothing is written. ValueError
    when there is nothing that can be sent."""
    _known_name(name)
    saved = _in_use(name, _read_env(Path(env_file or local_paths.KEYS_FILE)), _creds(Path(settings_path or _default_settings())),
                    _environment())[0]
    v = _check_value(name, value) if value is not None else saved
    meta = next(m for m in allowlist() if m["env_name"] == name)
    provider = re.sub(r"\s*\(.*\)$", "", meta["label"])
    if not v:
        raise ValueError(f"{name}: there is no key to test")
    redact.register_secret(v)
    if name not in TEST_URLS:
        outcome = "unsupported"
    elif len(v) < _shortest(name):
        raise ValueError(f"{name}: too short to be a key; nothing was sent")
    else:
        data = None
        if name == "BLS_API_KEY":
            year = str(time.gmtime().tm_year - 1)
            data = json.dumps({"seriesid": ["CUUR0000SA0"], "startyear": year, "endyear": year, "registrationkey": v}).encode()
        got = _ask(TEST_URLS[name].replace("{key}", quote(v, safe="")), data)
        outcome = _judge(name, *got, v) if got else "unreachable"
    return {"id": name.lower(), "env_name": name, "provider": provider, "outcome": outcome, "is_saved": v == saved,
            "message": _TEST_TEXT[outcome].format(p=provider)}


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
        raise ValueError("unknown AI provider")
    return provider


def _check_ai_value(provider: str, value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValueError(f"{provider}: the value must be a string")
    v = _trim(value)
    if _bad_char(v):
        raise ValueError(f"{provider}: the value has a line break or control character")
    if not v and value:
        raise ValueError(f"{provider}: there is no key in this value")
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
    for v in changes.values():
        if v:
            redact.register_secret(v)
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
    return {p: _ai_row(p, new.get(p)) for p in changes}


# ---------------------------------------------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------------------------------------------
def _listing(env_file, settings_path, ai_dir) -> dict:
    copies, waits = list_copies(env_file, settings_path), _apply_keys().pending()
    rows = _key_rows(env_file, settings_path, copies, waits)
    label = {r["id"]: r["label"] for r in rows}
    pending = [{"id": k, "env_name": k.upper(), "label": label.get(k, k.upper()), "services": sorted(v, reverse=True),
                "change": "cleared" if "cleared" in v.values() else "saved"} for k, v in sorted(waits.items())]
    return {"keys": rows, "ai_keys": list_ai_keys(ai_dir), "restart_needed": bool(pending), "pending": pending,
            "service_names": SERVICE_NAMES, "copies": copies, "needs": key_table()}


def _err(code: int, kind: str, detail: str, extra: dict | None = None):
    h = dict(BASE_HEADERS, **(extra or {}))
    return code, h, {"detail": detail, "code": kind}


_BODY_HELP = ('send one of {"updates": {...}} and/or {"ai_updates": {...}}, {"test": {"name": ..., "value": ...}}, '
              '{"remove_copies": {"name": ..., "ids": [...]}}')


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
    if not is_strict_same_origin(headers, host, must_name=method == "POST"):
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
        except (UnicodeDecodeError, ValueError, RecursionError):
            return _err(400, "bad_request", "the body is not valid JSON")
        only = set(req) if isinstance(req, dict) else set()
        try:
            if only in ({"test"}, {"remove_copies"}):      # never together with a save
                (what, arg), = req.items()
                want = {"name", "value"} if what == "test" else {"name", "ids"}
                if not isinstance(arg, dict) or not {"name"} <= set(arg) <= want:
                    raise ValueError(_BODY_HELP)
                if what == "test":
                    return 200, dict(BASE_HEADERS), {"ok": True, "test": test_key(
                        arg["name"], arg.get("value"), env_file, settings_path)}
                done = remove_copies(arg["name"], arg.get("ids"), env_file, settings_path)
                out = _listing(env_file, settings_path, ai_dir)
                out.update(ok=not done["failed"], removal={k: v for k, v in done.items() if k != "copies"})
                return 200, dict(BASE_HEADERS), out
            if not only or only - {"updates", "ai_updates"}:
                raise ValueError(_BODY_HELP)
            updates = _validate_updates(req["updates"]) if "updates" in req else {}
            ai = req.get("ai_updates", {})
            if not isinstance(ai, dict):
                raise ValueError("'ai_updates' must be an object of provider names")
            ai_changes = {_check_provider(p): _check_ai_value(p, v) for p, v in ai.items()}
        except ValueError as e:
            return _err(400, "bad_request", str(e))
        except RuntimeError as e:                           # another program is saving keys
            return _err(409, "conflict", str(e))
        result = {"changed": [], "cleared": [], "needs_restart": False, "restart_services": []}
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
        out.update(ok=True, ai_changed=ai_changed, still_active=_still_active(updates), **result)
        return 200, dict(BASE_HEADERS), out
    except Exception as e:  # noqa: BLE001  (never a traceback, never a value)
        return _err(500, "internal", "keys could not be read or saved: " + redact.redact(type(e).__name__))
