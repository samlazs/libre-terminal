"""Streaming model adapters over httpx: OpenAI-compatible Chat Completions (OpenRouter, OpenAI, Gemini's compatible
endpoint, Groq, DeepSeek, a custom https endpoint, and local Ollama / LM Studio) and the Anthropic Messages API.

run_chat() is the tool loop: stream a reply, run the tool calls it asks for through `execute` (answers come back
fenced as untrusted data), and repeat until the model answers without tools or a step, time or cancel limit is hit.
Cloud endpoints must be https; a local endpoint must be loopback while Local-Only Private Mode is on. Keys are read
from the sealed store (keys_api.get_ai_key) on use, registered with redact and never logged or returned. A cloud
turn needs the owner to have accepted the cloud privacy notice first.
"""

from __future__ import annotations

import json
import threading
import time
from urllib.parse import urlsplit

import redact

from . import providers

BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "groq": "https://api.groq.com/openai/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
}
ANTHROPIC_VERSION = "2023-06-01"
MAX_TOKENS = 4096
MAX_STEPS = 10
TURN_TIMEOUT = 180.0
MAX_CALLS_PER_STEP = 8


class AIError(Exception):
    """A turn that cannot run or failed: kind is one of contract's error kinds (input, unavailable, upstream, ...)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = redact.redact(message)


def validate_url(url: str, *, local: bool, private_only: bool = True) -> str:
    """The base URL without a trailing slash, or AIError(input): https for cloud, loopback for local in Private Mode."""
    try:
        p = urlsplit(url or "")
        _ = p.port
    except ValueError:
        raise AIError("input", "The model endpoint is not a valid address.") from None
    if not p.hostname or p.username or p.password or p.query or p.fragment:
        raise AIError("input", "The model endpoint must be a plain address without credentials or a query.")
    if local:
        if p.scheme not in ("http", "https"):
            raise AIError("input", "A local model endpoint must be http:// or https://.")
        if private_only and not providers.is_loopback_host(p.hostname):
            raise AIError("input", "Local-Only Private Mode: the local model endpoint must be 127.0.0.1 or localhost.")
    elif p.scheme != "https":
        raise AIError("input", "A cloud model endpoint must use https://.")
    return url.rstrip("/")


def _default_get_key(provider: str):
    import keys_api  # noqa: PLC0415
    return keys_api.get_ai_key(provider)


def resolve_target(cfg: dict, *, get_key=None) -> dict:
    """{api: openai|anthropic, base_url, model, key, provider, cloud} for the configured local or cloud model."""
    mode = cfg.get("mode")
    if mode == "local":
        prov = cfg.get("local_provider") or "ollama"
        endpoint = cfg.get("local_endpoint") or providers.LOCAL_PROVIDERS.get(prov, ("", "http://127.0.0.1:11434", ""))[1]
        base = validate_url(endpoint, local=True, private_only=bool(cfg.get("private_only", True)))
        model = (cfg.get("local_model") or "").strip()
        if not model:
            raise AIError("input", "Choose a local model in the AI settings (none is selected).")
        return {"api": "openai", "base_url": base if base.endswith("/v1") else base + "/v1", "model": model, "key": None,
                "provider": prov, "cloud": False}
    if mode != "byok":
        raise AIError("input", "This turn does not use a direct model connection.")
    prov = cfg.get("byok_provider") or ""
    if prov not in providers.BYOK_PROVIDERS:
        raise AIError("input", "Choose a cloud provider in the AI settings.")
    if not cfg.get("cloud_notice_accepted"):
        raise AIError("input", "cloud_notice_required: read and accept the Cloud Privacy Notice in the AI settings before "
                               "a cloud provider is used.")
    base = cfg.get("byok_base_url") if prov == "custom" else BASE_URLS.get(prov)
    if not base:
        raise AIError("input", "Give the custom provider's https:// base URL in the AI settings.")
    base = validate_url(base, local=False)
    model = (cfg.get("byok_model") or "").strip()
    if not model:
        raise AIError("input", "Give a model name in the AI settings.")
    key = (get_key or _default_get_key)(prov)
    if not key:
        raise AIError("input", f"No API key is saved for {prov}; add it under Settings > API keys.")
    redact.register_secret(key)
    return {"api": "anthropic" if prov == "anthropic" else "openai", "base_url": base, "model": model, "key": key,
            "provider": prov, "cloud": True}


def openai_tools(specs: list) -> list:
    return [{"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["parameters"]}}
            for s in specs]


def anthropic_tools(specs: list) -> list:
    return [{"name": s["name"], "description": s["description"], "input_schema": s["parameters"]} for s in specs]


def sse_events(lines):
    """(event, data) pairs from SSE lines (data lines joined; comments and blank keep-alives skipped)."""
    event, data = None, []
    for line in lines:
        if line is None:
            continue
        if line == "":
            if data:
                yield event, "\n".join(data)
            event, data = None, []
            continue
        if line.startswith(":"):
            continue
        field, _, value = line.partition(":")
        value = value[1:] if value.startswith(" ") else value
        if field == "event":
            event = value
        elif field == "data":
            data.append(value)
    if data:
        yield event, "\n".join(data)


class _Stop(Exception):
    pass


def _check(cancel: threading.Event, deadline: float) -> None:
    if cancel is not None and cancel.is_set():
        raise _Stop("cancelled")
    if time.monotonic() > deadline:
        raise AIError("timeout", "The model did not finish within the turn's time limit.")


def _raise_for(r) -> None:
    if r.status_code < 400:
        return
    try:
        body = r.read().decode("utf-8", "replace")[:400]
    except Exception:  # noqa: BLE001
        body = ""
    kind = {400: "input", 401: "input", 403: "input", 404: "input", 429: "rate_limited"}.get(r.status_code, "upstream")
    hint = {401: " (the API key was refused)", 403: " (access refused)", 404: " (unknown model or endpoint)"}.get(r.status_code, "")
    raise AIError(kind, f"The model provider answered HTTP {r.status_code}{hint}: {redact.redact(body)}")


def _stream_openai(client, target, messages, tools, emit, cancel, deadline, closers) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream"}
    if target.get("key"):
        headers["Authorization"] = f"Bearer {target['key']}"
    body = {"model": target["model"], "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
    text, calls, finish = [], {}, None
    with client.stream("POST", target["base_url"] + "/chat/completions", json=body, headers=headers) as r:
        closers.append(r.close)
        _raise_for(r)
        for _ev, data in sse_events(r.iter_lines()):
            _check(cancel, deadline)
            if data.strip() == "[DONE]":
                break
            try:
                j = json.loads(data)
            except ValueError:
                continue
            if isinstance(j.get("error"), dict):
                raise AIError("upstream", "The model provider reported: " + str(j["error"].get("message") or "an error")[:300])
            for ch in j.get("choices") or []:
                delta = ch.get("delta") or {}
                if isinstance(delta.get("content"), str) and delta["content"]:
                    text.append(delta["content"])
                    emit("text", {"delta": delta["content"]})
                for tc in delta.get("tool_calls") or []:
                    i = tc.get("index", len(calls))
                    slot = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"]
                finish = ch.get("finish_reason") or finish
    out_calls = []
    for i in sorted(calls):
        c = calls[i]
        out_calls.append({"id": c["id"] or f"call_{i}", "name": c["name"], "arguments": c["arguments"]})
    return {"text": "".join(text), "tool_calls": out_calls, "finish": finish}


def _stream_anthropic(client, target, system, messages, tools, emit, cancel, deadline, closers) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "x-api-key": target["key"] or "",
               "anthropic-version": ANTHROPIC_VERSION}
    body = {"model": target["model"], "max_tokens": MAX_TOKENS, "system": system, "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
    text, blocks, finish = [], {}, None
    with client.stream("POST", target["base_url"] + "/messages", json=body, headers=headers) as r:
        closers.append(r.close)
        _raise_for(r)
        for ev, data in sse_events(r.iter_lines()):
            _check(cancel, deadline)
            try:
                j = json.loads(data)
            except ValueError:
                continue
            kind = j.get("type") or ev
            if kind == "error":
                raise AIError("upstream", "The model provider reported: " + str((j.get("error") or {}).get("message") or "an error")[:300])
            if kind == "content_block_start":
                cb = j.get("content_block") or {}
                blocks[j.get("index", 0)] = {"type": cb.get("type"), "id": cb.get("id"), "name": cb.get("name"), "json": ""}
            elif kind == "content_block_delta":
                d = j.get("delta") or {}
                if d.get("type") == "text_delta" and d.get("text"):
                    text.append(d["text"])
                    emit("text", {"delta": d["text"]})
                elif d.get("type") == "input_json_delta":
                    blocks.setdefault(j.get("index", 0), {"type": "tool_use", "id": None, "name": "", "json": ""})["json"] += d.get("partial_json") or ""
            elif kind == "message_delta":
                finish = (j.get("delta") or {}).get("stop_reason") or finish
            elif kind == "message_stop":
                break
    calls = [{"id": b["id"] or f"toolu_{i}", "name": b["name"] or "", "arguments": b["json"] or "{}"}
             for i, b in sorted(blocks.items()) if b.get("type") == "tool_use"]
    return {"text": "".join(text), "tool_calls": calls, "finish": finish}


def _parse_args(raw: str):
    try:
        v = json.loads(raw or "{}")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def run_chat(target: dict, system: str, history: list, tool_specs: list, execute, emit, cancel: threading.Event, *,
             max_steps: int = MAX_STEPS, timeout: float = TURN_TIMEOUT, transport=None, closers: list | None = None) -> dict:
    """The tool loop. history: [{role: user|assistant, content: text}]; execute(name, args) -> (tool_call_id, fenced
    text, is_error); emit(event, data). Returns {text, steps, stopped: None|cancelled|step_limit}."""
    import httpx  # noqa: PLC0415
    deadline = time.monotonic() + timeout
    closers = closers if closers is not None else []
    local = not target.get("cloud")
    client = httpx.Client(timeout=httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0), transport=transport,
                          follow_redirects=False, trust_env=not local)
    closers.append(client.close)
    anthropic = target["api"] == "anthropic"
    if anthropic:
        messages = [{"role": m["role"], "content": m["content"]} for m in history]
        tools = anthropic_tools(tool_specs)
    else:
        messages = [{"role": "system", "content": system}] + [{"role": m["role"], "content": m["content"]} for m in history]
        tools = openai_tools(tool_specs)
    texts, steps, stopped = [], 0, None
    try:
        while True:
            _check(cancel, deadline)
            if anthropic:
                res = _stream_anthropic(client, target, system, messages, tools, emit, cancel, deadline, closers)
            else:
                res = _stream_openai(client, target, messages, tools, emit, cancel, deadline, closers)
            if res["text"]:
                texts.append(res["text"])
            calls = res["tool_calls"][:MAX_CALLS_PER_STEP]
            if not calls:
                break
            steps += 1
            if steps > max_steps:
                stopped = "step_limit"
                break
            results = []
            for c in calls:
                _check(cancel, deadline)
                args = _parse_args(c["arguments"])
                if args is None:
                    results.append((c, "The tool arguments were not a JSON object; call the tool again with valid JSON.", True))
                    continue
                _tid, fenced, is_error = execute(c["name"], args)
                results.append((c, fenced, is_error))
            if anthropic:
                content = ([{"type": "text", "text": res["text"]}] if res["text"] else []) + [
                    {"type": "tool_use", "id": c["id"], "name": c["name"], "input": _parse_args(c["arguments"]) or {}} for c in calls]
                messages.append({"role": "assistant", "content": content})
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": c["id"], "content": fenced, "is_error": bool(err)} for c, fenced, err in results]})
            else:
                messages.append({"role": "assistant", "content": res["text"] or None, "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                    for c in calls]})
                for c, fenced, _err in results:
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": fenced})
    except _Stop:
        stopped = "cancelled"
    except httpx.TimeoutException:
        if cancel is not None and cancel.is_set():
            stopped = "cancelled"
        else:
            raise AIError("timeout", "The model provider did not answer in time.") from None
    except httpx.HTTPError as e:
        if cancel is not None and cancel.is_set():
            stopped = "cancelled"
        else:
            raise AIError("unavailable", f"The model endpoint could not be reached ({type(e).__name__}).") from None
    finally:
        try:
            client.close()
        except Exception:  # noqa: BLE001
            pass
    return {"text": texts[-1] if texts else "", "all_text": "\n\n".join(texts), "steps": steps, "stopped": stopped}
