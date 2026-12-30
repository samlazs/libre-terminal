"""The models an API provider or a local model server offers now, asked from the provider itself (GET .../models).

Nothing but the list is asked for: no question, no data. The request goes only to the provider the person configured, with
that provider's own key, and only when the settings page asks for it. Lists are kept in memory for ten minutes.
Local-Only Private Mode is checked before a local server is contacted (providers.detect_local_models).
"""

from __future__ import annotations

import hashlib
import re
import threading
import time

from . import http_client, providers

TTL = 600.0
TIMEOUT = 15.0
MAX = 1000
# Entries of OpenAI-style lists that cannot hold a tool-using text chat
_NOT_CHAT = re.compile(r"embed|whisper|tts|dall-?e|moderation|transcri|realtime|sora|davinci|babbage|imagen|veo|lyria|-image|image-|guard|aqa|rerank|:batch$", re.I)
_cache: dict = {}
_lock = threading.Lock()


def _get(url: str, headers: dict, params: dict | None = None):
    import httpx  # noqa: PLC0415
    with httpx.Client(timeout=TIMEOUT, follow_redirects=False, transport=_TRANSPORT) as c:
        r = c.get(url, headers={"Accept": "application/json", **headers}, params=params)
        if r.status_code != 200:
            raise http_client.AIError("upstream", {401: "The API key was refused.", 403: "The key may not list models."}.get(
                r.status_code, f"The provider answered HTTP {r.status_code}."))
        return r.json()


_TRANSPORT = None                # tests put an httpx.MockTransport here


def _parse(provider: str, j) -> list:
    out, seen = [], set()
    for m in (j.get("data") if isinstance(j, dict) else None) or []:
        if not isinstance(m, dict) or not isinstance(m.get("id"), str):
            continue
        mid = m["id"].removeprefix("models/") if provider == "gemini" else m["id"]
        if not mid or len(mid) > 120 or mid in seen or _NOT_CHAT.search(mid) or m.get("active") is False:
            continue
        if provider == "openrouter" and isinstance(m.get("supported_parameters"), list) and "tools" not in m["supported_parameters"]:
            continue                                     # the workspace needs tool calls
        seen.add(mid)
        when = m.get("created") if isinstance(m.get("created"), (int, float)) else 0
        out.append((-when, {"id": mid, "name": str(m.get("display_name") or m.get("name") or mid)[:80]}))
    out.sort(key=lambda x: x[0])                         # newest first where the provider dates its models, else its order
    return [m for _, m in out[:MAX]]


def cloud(cfg: dict, *, force: bool = False) -> dict:
    """{provider, models, state, message}: state is "listed", "no_key", "no_url" or "failed"."""
    prov = cfg.get("byok_provider") or "openrouter"
    base = (cfg.get("byok_base_url") or "").rstrip("/") if prov == "custom" else http_client.BASE_URLS[prov]
    key = http_client._default_get_key(prov)
    res = {"provider": f"byok:{prov}", "models": [], "state": "listed", "message": ""}
    if not base:
        return {**res, "state": "no_url", "message": "Enter and save the base URL first."}
    if prov == "custom" and not providers.is_allowed(cfg):
        return {**res, "state": "failed", "message": "Allow this server before using the saved key to list models."}
    if not key and prov != "openrouter":                 # OpenRouter's list is public
        return {**res, "state": "no_key", "message": "Add the key first: the provider lists its models only with it."}
    slot = (prov, base, hashlib.sha256((key or "").encode()).hexdigest())
    with _lock:
        hit = _cache.get(slot)
    if hit and not force and time.monotonic() - hit[0] < TTL:
        return hit[1]
    try:
        base = http_client.validate_url(base, local=False)
        if prov == "anthropic":
            j = _get(base + "/models", {"x-api-key": key, "anthropic-version": "2023-06-01"}, {"limit": 1000})
        else:
            j = _get(base + "/models", {"Authorization": f"Bearer {key}"} if key else {})
        res["models"] = _parse(prov, j)
        if not res["models"]:
            res.update(state="failed", message="The provider listed no chat model. Type the model's name.")
    except http_client.AIError as e:
        res.update(state="failed", message=f"{e.message} Type the model's name, or try again.")
    except Exception:  # noqa: BLE001  (network, TLS, JSON)
        res.update(state="failed", message="The provider's list could not be read. Type the model's name, or try again.")
    if res["state"] == "listed":
        with _lock:
            _cache[slot] = (time.monotonic(), res)
    return res


def local(cfg: dict) -> dict:
    """The same for the configured local server; asked every time (it answers at once, and a model may just have loaded)."""
    pid = cfg.get("local_provider") or "ollama"
    row = next(p for p in providers.detect_local_models(cfg, selected_only=True)["providers"] if p["id"] == pid)
    label = row["label"]
    res = {"provider": f"local:{pid}", "models": [{"id": m, "name": m} for m in row["models"]], "state": "listed", "message": ""}
    if row.get("error"):
        res.update(state="failed", message=row["error"])
    elif not row["available"]:
        res.update(state="failed", message=f"{label} did not answer. Start it" + (
            " and switch on its local server (Developer tab)" if pid == "lmstudio" else "") + ", then look again.")
    elif not res["models"]:
        res.update(state="failed", message=f"{label} runs but has no chat model yet. Download one in {label}.")
    return res


def gone(cfg: dict) -> str:
    """After a refused model: what to say, with names to choose from when the list is at hand. There is no stand-in: another
    model may cost money or be far weaker, so the person chooses it."""
    if cfg.get("mode") == "local":
        lst, model = local(cfg), cfg.get("local_model")
    else:
        lst, model = cloud(cfg), cfg.get("byok_model")
    ids = [m["id"] for m in lst["models"]]
    if lst["state"] != "listed" or model in ids:
        return ""
    return (f"The saved model “{model}” is not offered any more. Choose another in Settings → AI Connection"
            + (f" (for example {', '.join(ids[:3])})." if ids else "."))
