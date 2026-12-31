"""Streaming model adapters over httpx: OpenAI-compatible Chat Completions (OpenRouter, Gemini's compatible endpoint,
Groq, DeepSeek, a custom https endpoint, and local Ollama / LM Studio), OpenAI's own Responses API, and the Anthropic
Messages API.

run_chat() is the tool loop: stream a reply, run the tool calls it asks for through `execute` (answers come back
fenced as untrusted data), and repeat until the model answers without tools or a step, time or cancel limit is hit.
Cloud endpoints must be https; a local endpoint must be loopback while Local-Only Private Mode is on. Keys are read
from the sealed store (keys_api.get_ai_key) on use, registered with redact and never logged or returned. A cloud
turn needs the owner to have accepted the cloud privacy notice first.
"""

from __future__ import annotations

import concurrent.futures
import json
import re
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
# Output cap per model call. Current Claude models think before answering (on by default and not switchable on the newest)
# and the thinking counts against this cap, so 4096 cut answers short. 32000 is the largest every current model accepts;
# a model with a smaller output limit answers 400 naming max_tokens: the call is repeated with each FALLBACK_MAX_TOKENS
# in turn, and the cap that worked is kept for the rest of the turn.
MAX_TOKENS = 32000
FALLBACK_MAX_TOKENS = (8192, 4096)          # tried in turn when the model's output limit is smaller
# a reply cut short: OpenAI-style length, Anthropic max_tokens, or Anthropic's context window filled mid-reply
TRUNCATED = ("max_tokens", "length", "model_context_window_exceeded", "incomplete")
REFUSED = ("refusal", "content_filter")       # the model declined, or the provider's filter stopped the reply
MAX_STEPS = 10
TURN_TIMEOUT = 180.0
MAX_CALLS_PER_STEP = 8
CLEAR_ABOVE = 200_000                       # fenced characters in the history above which old results are cleared
CLEAR_KEEP_STEPS = 4                        # ... except those of the last steps
_FENCE_HDR_RE = re.compile(r"^<<<UNTRUSTED_DATA tool=([^\s>]+) tool_call_id=([^\s>]+)>>>\n")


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
    out = [{"name": s["name"], "description": s["description"], "input_schema": s["parameters"]} for s in specs]
    if out:
        out[-1]["cache_control"] = {"type": "ephemeral"}
    return out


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
    if target.get("provider") in ("openrouter", "groq", "deepseek", "gemini"):     # local servers: left out on purpose
        body["stream_options"] = {"include_usage": True}
    if tools:
        body["tools"] = tools
    text, calls, finish, active = [], {}, None, {}
    reasoning: list[str] = []           # DeepSeek thinking mode: reasoning_content, echoed back on the tool-call message
    details: list[dict] = []            # OpenRouter: reasoning_details (signed / encrypted reasoning), echoed back unchanged
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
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
            xg = j.get("x_groq")
            if isinstance(xg, dict) and xg.get("error"):          # Groq: a stream stopped early says why here
                raise AIError("upstream", "The model provider reported: " + str(xg["error"])[:300])
            if isinstance(j.get("error"), dict):
                raise AIError("upstream", "The model provider reported: " + str(j["error"].get("message") or "an error")[:300])
            if isinstance(j.get("usage"), dict):
                u = j["usage"]
                if isinstance(u.get("prompt_tokens"), int):
                    usage["input_tokens"] = u["prompt_tokens"]
                if isinstance(u.get("completion_tokens"), int):
                    usage["output_tokens"] = u["completion_tokens"]
                det = u.get("prompt_tokens_details")
                if isinstance(det, dict) and isinstance(det.get("cached_tokens"), int):
                    usage["cache_read_input_tokens"] = det["cached_tokens"]
            for ch in j.get("choices") or []:
                delta = ch.get("delta") or {}
                if isinstance(delta.get("content"), str) and delta["content"]:
                    text.append(delta["content"])
                    emit("text", {"delta": delta["content"]})
                if isinstance(delta.get("reasoning_content"), str) and delta["reasoning_content"]:
                    reasoning.append(delta["reasoning_content"])
                if isinstance(delta.get("reasoning_details"), list):
                    _merge_reasoning_details(details, delta["reasoning_details"])
                for tc in delta.get("tool_calls") or []:
                    i = _call_slot(calls, active, tc)
                    slot = calls.setdefault(i, {"id": None, "name": "", "arguments": ""})
                    if tc.get("id"):
                        slot["id"] = tc["id"]
                    fn = tc.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"]
                    if isinstance(tc.get("extra_content"), dict):  # Gemini thought_signature: must be echoed back verbatim
                        slot["extra"] = {**(slot.get("extra") or {}), **tc["extra_content"]}
                finish = ch.get("finish_reason") or finish
    out_calls = []
    for i in sorted(calls):
        c = calls[i]
        out = {"id": c["id"] or f"call_{i}", "name": c["name"], "arguments": c["arguments"]}
        if c.get("extra"):
            out["extra_content"] = c["extra"]
        out_calls.append(out)
    res = {"text": "".join(text), "tool_calls": out_calls, "finish": finish, "usage": usage}
    if reasoning:
        res["reasoning_content"] = "".join(reasoning)
    if details:
        res["reasoning_details"] = details
    return res


def _responses_input(messages: list) -> tuple[str, list]:
    """Chat-format messages as Responses API (instructions, input items). An assistant step that came from the Responses
    API carries its own output items (reasoning with encrypted_content, function calls) under _responses_items: they are
    echoed back verbatim so the model keeps its reasoning across tool steps; tool answers become function_call_output."""
    instructions, items = [], []
    for m in messages:
        role = m.get("role")
        if role == "system":
            if m.get("content"):
                instructions.append(m["content"])
        elif role == "tool":
            items.append({"type": "function_call_output", "call_id": m["tool_call_id"], "output": m.get("content") or ""})
        elif role == "assistant" and m.get("tool_calls"):
            if m.get("_responses_items"):
                items.extend(m["_responses_items"])
                continue
            if m.get("content"):
                items.append({"role": "assistant", "content": m["content"]})
            for c in m["tool_calls"]:
                fn = c.get("function") or {}
                items.append({"type": "function_call", "call_id": c["id"], "name": fn.get("name") or "",
                              "arguments": fn.get("arguments") or "{}"})
        elif role in ("user", "assistant"):
            items.append({"role": role, "content": m.get("content") or ""})
    return "\n\n".join(instructions), items


def _responses_echo(items: list, kept: set) -> list:
    """Output items as input for the next step, verbatim (ids and assistant phase included, as OpenAI's reasoning guide
    asks), except: function calls that will not run (a call without an output is refused), reasoning that leads into a
    dropped item (or into nothing), and reasoning without encrypted_content (with store: false nothing can resolve it)."""
    keep = [i.get("type") != "function_call" or (i.get("call_id") or i.get("id")) in kept for i in items]
    nxt = False                                     # whether the next non-reasoning item is kept
    for n in range(len(items) - 1, -1, -1):
        if items[n].get("type") == "reasoning":
            keep[n] = nxt and bool(items[n].get("encrypted_content"))
        else:
            nxt = keep[n]
    return [i for i, k in zip(items, keep) if k]


def _stream_openai_responses(client, target, messages, tools, emit, cancel, deadline, closers) -> dict:
    """OpenAI's own API through /v1/responses. Its reasoning models refuse function tools on /chat/completions unless
    reasoning is switched off; here reasoning stays on. Stateless (store: false): the encrypted reasoning items are
    returned and echoed back on the next step instead of being kept on OpenAI's side. A model without reasoning may
    refuse the encrypted-reasoning include (400): the call is repeated without it and that is kept for the turn."""
    if not target.get("no_encrypted_reasoning"):
        try:
            return _stream_openai_responses_once(client, target, messages, tools, emit, cancel, deadline, closers, True)
        except AIError as e:
            if e.kind != "input" or "HTTP 400" not in e.message or not re.search(r"encrypted|include", e.message, re.I):
                raise
            target["no_encrypted_reasoning"] = True
    return _stream_openai_responses_once(client, target, messages, tools, emit, cancel, deadline, closers, False)


def _stream_openai_responses_once(client, target, messages, tools, emit, cancel, deadline, closers, encrypted) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "Authorization": f"Bearer {target['key']}"}
    instructions, items = _responses_input(messages)
    body = {"model": target["model"], "input": items, "stream": True, "store": False}
    if encrypted:
        body["include"] = ["reasoning.encrypted_content"]
    if instructions:
        body["instructions"] = instructions
    if tools:
        body["tools"] = [{"type": "function", "name": t["function"]["name"], "description": t["function"]["description"],
                          "parameters": t["function"]["parameters"], "strict": False} for t in tools]
    text, out_items, finish = [], [], None
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    with client.stream("POST", target["base_url"] + "/responses", json=body, headers=headers) as r:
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
            t = j.get("type") or _ev or ""
            if t == "response.output_text.delta" and isinstance(j.get("delta"), str) and j["delta"]:
                text.append(j["delta"])
                emit("text", {"delta": j["delta"]})
            elif t == "response.refusal.delta" and isinstance(j.get("delta"), str) and j["delta"]:
                text.append(j["delta"])
                emit("text", {"delta": j["delta"]})
                finish = "refusal"
            elif t == "response.output_item.done" and isinstance(j.get("item"), dict):
                out_items.append(j["item"])
            elif t in ("response.completed", "response.incomplete"):
                resp = j.get("response") or {}
                u = resp.get("usage") or {}
                if isinstance(u.get("input_tokens"), int):
                    usage["input_tokens"] = u["input_tokens"]
                if isinstance(u.get("output_tokens"), int):
                    usage["output_tokens"] = u["output_tokens"]
                det = u.get("input_tokens_details")
                if isinstance(det, dict) and isinstance(det.get("cached_tokens"), int):
                    usage["cache_read_input_tokens"] = det["cached_tokens"]
                if t == "response.incomplete" and finish != "refusal":
                    reason = (resp.get("incomplete_details") or {}).get("reason")
                    finish = {"max_output_tokens": "length", "content_filter": "content_filter"}.get(reason, "incomplete")
                if not out_items and isinstance(resp.get("output"), list):
                    out_items = [i for i in resp["output"] if isinstance(i, dict)]
            elif t in ("response.failed", "error"):
                err = (j.get("response") or {}).get("error") or j.get("error") or j
                msg = err.get("message") if isinstance(err, dict) else None
                raise AIError("upstream", "The model provider reported: " + str(msg or "an error")[:300])
    calls = [{"id": i.get("call_id") or i.get("id") or f"call_{n}", "name": i.get("name") or "",
              "arguments": i.get("arguments") or ""}
             for n, i in enumerate(out_items) if i.get("type") == "function_call"]
    if finish is None:
        finish = "tool_calls" if calls else "stop"
    return {"text": "".join(text), "tool_calls": calls, "finish": finish, "usage": usage, "responses_items": out_items}


def _call_slot(calls: dict, active: dict, tc: dict) -> int:
    """The slot a streamed tool-call fragment belongs to. A fragment normally carries its call's index, and only the first
    carries the id. Some OpenAI-compatible servers leave the index out, or send 0 for every parallel call: a new id then
    opens a new slot and later fragments of that index follow it (active: incoming index -> slot); a fragment with
    neither index nor id continues the latest call."""
    tid = tc.get("id")
    i = tc.get("index")
    key = i if isinstance(i, int) else None
    if tid:
        for k, c in calls.items():
            if c.get("id") == tid:
                active[key] = k
                return k
        if key is not None and key not in calls:
            slot = key
        elif key is not None and key in calls and not calls[key].get("id") and active.get(key, key) == key:
            slot = key                      # the id came after the first fragment of this call
        else:
            slot = (max(calls) + 1) if calls else 0
        active[key] = slot
        return slot
    if key in active:
        return active[key]
    if key is not None:
        active[key] = key
        return key
    return max(calls) if calls else 0


def _merge_reasoning_details(acc: list, chunk: list) -> None:
    """OpenRouter streams reasoning_details as fragments. Consecutive fragments of one block (same type, same explicit
    index, no conflicting id) are joined: text/summary/data/signature appended, other fields kept. Blocks without an
    index, or with another id, stay separate, so opaque encrypted blocks are never glued together."""
    for d in chunk:
        if not isinstance(d, dict):
            continue
        last = acc[-1] if acc else None
        same = (last is not None and d.get("index") is not None and last.get("type") == d.get("type")
                and last.get("index") == d.get("index")
                and (not d.get("id") or not last.get("id") or d.get("id") == last.get("id")))
        if same:
            for k, v in d.items():
                if k in ("text", "summary", "data", "signature") and isinstance(v, str) and isinstance(last.get(k), str):
                    last[k] += v
                elif v is not None and k not in ("type", "index"):
                    last[k] = v
        else:
            acc.append(dict(d))


def _stream_anthropic(client, target, system, messages, tools, emit, cancel, deadline, closers) -> dict:
    caps = [MAX_TOKENS, *FALLBACK_MAX_TOKENS]
    caps = caps[caps.index(target["max_tokens"]):] if target.get("max_tokens") in caps else caps
    for n, cap in enumerate(caps):
        try:
            res = _stream_anthropic_once(client, target, system, messages, tools, emit, cancel, deadline, closers, cap)
            target["max_tokens"] = cap         # run_chat's own copy of the target: later steps start here
            return res
        except AIError as e:
            if not (e.kind == "input" and "max_tokens" in e.message and n + 1 < len(caps)):    # a smaller output limit
                raise
    raise AIError("input", "The model refused every output limit.")


def _stream_anthropic_once(client, target, system, messages, tools, emit, cancel, deadline, closers, max_tokens) -> dict:
    headers = {"Content-Type": "application/json", "Accept": "text/event-stream", "x-api-key": target["key"] or "",
               "anthropic-version": ANTHROPIC_VERSION}
    body = {"model": target["model"], "max_tokens": max_tokens, "system": system, "messages": messages, "stream": True}
    if tools:
        body["tools"] = tools
    text, blocks, finish = [], {}, None
    usage = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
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
            if kind == "message_start":
                u = (j.get("message") or {}).get("usage")
                if isinstance(u, dict):
                    if isinstance(u.get("input_tokens"), int):
                        usage["input_tokens"] = u["input_tokens"]
                    if isinstance(u.get("cache_read_input_tokens"), int):
                        usage["cache_read_input_tokens"] = u["cache_read_input_tokens"]
            elif kind == "content_block_start":
                cb = j.get("content_block") or {}
                blocks[j.get("index", 0)] = {"type": cb.get("type"), "id": cb.get("id"), "name": cb.get("name"), "json": "",
                                             "text": "", "thinking": cb.get("thinking") or "",
                                             "signature": cb.get("signature") or "", "data": cb.get("data")}
            elif kind == "content_block_delta":
                d = j.get("delta") or {}
                idx = j.get("index", 0)
                if d.get("type") == "text_delta" and d.get("text"):
                    text.append(d["text"])
                    blocks.setdefault(idx, {"type": "text", "text": ""})["text"] += d["text"]
                    emit("text", {"delta": d["text"]})
                elif d.get("type") == "input_json_delta":
                    blocks.setdefault(idx, {"type": "tool_use", "id": None, "name": "", "json": ""})["json"] += d.get("partial_json") or ""
                elif d.get("type") == "thinking_delta":
                    b = blocks.setdefault(idx, {"type": "thinking", "thinking": "", "signature": ""})
                    b["thinking"] = (b.get("thinking") or "") + (d.get("thinking") or "")
                elif d.get("type") == "signature_delta":
                    b = blocks.setdefault(idx, {"type": "thinking", "thinking": "", "signature": ""})
                    b["signature"] = (b.get("signature") or "") + (d.get("signature") or "")
            elif kind == "message_delta":
                finish = (j.get("delta") or {}).get("stop_reason") or finish
                u = j.get("usage")
                if isinstance(u, dict) and isinstance(u.get("output_tokens"), int):
                    usage["output_tokens"] = u["output_tokens"]
            elif kind == "message_stop":
                break
    calls = [{"id": b["id"] or f"toolu_{i}", "name": b["name"] or "", "arguments": b["json"] or "{}"}
             for i, b in sorted(blocks.items()) if b.get("type") == "tool_use"]
    # The assistant content in the order the model wrote it. Current Claude models think before every tool call (on by
    # default, not switchable on the newest); the thinking blocks must go back unchanged ahead of the tool_use blocks or
    # the next request is refused (400), the same rule as Gemini's thought signatures.
    content = []
    for i, b in sorted(blocks.items()):
        t = b.get("type")
        if t == "thinking":
            content.append({"type": "thinking", "thinking": b.get("thinking") or "", "signature": b.get("signature") or ""})
        elif t == "redacted_thinking":
            content.append({"type": "redacted_thinking", "data": b.get("data") or ""})
        elif t == "text" and (b.get("text") or "").strip():      # a whitespace-only text block is refused (400)
            content.append({"type": "text", "text": b["text"]})
        elif t == "tool_use":
            c = next(c for c in calls if c["id"] == (b["id"] or f"toolu_{i}"))
            content.append({"type": "tool_use", "id": c["id"], "name": c["name"], "input": _parse_args(c["arguments"]) or {}})
    return {"text": "".join(text), "tool_calls": calls, "finish": finish, "usage": usage, "content": content}


def _parse_args(raw: str):
    try:
        v = json.loads(raw or "{}")
    except ValueError:
        return None
    return v if isinstance(v, dict) else None


def _clear_fenced(content: str) -> str:
    """An old fenced result as a restorable stub: {"dataset", "label", "cleared": true, "more": "data_read <id>"} for a
    data answer (its rows stay in the turn's store), {"tool_call_id", "cleared": true, "more": ...} otherwise."""
    m = _FENCE_HDR_RE.match(content) if isinstance(content, str) else None
    if not m:
        return content
    tool_name, tid = m.group(1), m.group(2)
    body = content[m.end():].split(f"\n<<<END_UNTRUSTED_DATA tool_call_id={tid}>>>", 1)[0]
    try:
        parsed = json.loads(body)
    except ValueError:
        parsed = None
    parsed = parsed if isinstance(parsed, dict) else {}
    if parsed.get("cleared"):
        return content
    did = parsed.get("dataset") or (tid if isinstance(parsed.get("results"), list) else None)
    if did:
        stub = {"dataset": did, "label": parsed.get("label") or parsed.get("view") or tool_name, "cleared": True,
                "more": f"data_read {did}"}
    else:
        stub = {"tool_call_id": tid, "cleared": True, "more": f"call {tool_name} again if needed"}
    stub_body = json.dumps(stub, ensure_ascii=False, separators=(",", ":"), default=str)
    return f"<<<UNTRUSTED_DATA tool={tool_name} tool_call_id={tid}>>>\n{stub_body}\n<<<END_UNTRUSTED_DATA tool_call_id={tid}>>>"


def _fenced_blocks(messages: list, anthropic: bool):
    """(holder, key) of every fenced tool result in the history (a block dict or a tool message)."""
    for msg in messages:
        if anthropic and isinstance(msg.get("content"), list):
            for blk in msg["content"]:
                if isinstance(blk, dict) and blk.get("type") == "tool_result" and isinstance(blk.get("content"), str):
                    yield blk, msg
        elif not anthropic and msg.get("role") == "tool" and isinstance(msg.get("content"), str):
            yield msg, msg


def _clear_old_results(messages: list, tool_steps: list, current_step: int, anthropic: bool) -> int:
    """Above CLEAR_ABOVE fenced characters, replace the results of steps older than the last CLEAR_KEEP_STEPS with
    restorable stubs; below it the history stays append-only (the cached prefix holds). Returns the characters cleared."""
    total = sum(len(h["content"]) for h, _m in _fenced_blocks(messages, anthropic))
    if total <= CLEAR_ABOVE:
        return 0
    cutoff = current_step - CLEAR_KEEP_STEPS
    old = {id(messages[idx]) for idx, step in tool_steps if step < cutoff and idx < len(messages)}
    freed = 0
    for holder, msg in list(_fenced_blocks(messages, anthropic)):
        if id(msg) in old:
            new = _clear_fenced(holder["content"])
            freed += len(holder["content"]) - len(new)
            holder["content"] = new
    return freed


def _anthropic_cached_messages(messages: list) -> list:
    """Return a shallow copy with an ephemeral cache breakpoint on the latest user message's final block."""
    out = [dict(m) for m in messages]
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") != "user":
            continue
        c = out[i].get("content")
        if isinstance(c, list) and c:
            blocks = [dict(b) if isinstance(b, dict) else b for b in c]
            if isinstance(blocks[-1], dict):
                blocks[-1]["cache_control"] = {"type": "ephemeral"}
            out[i]["content"] = blocks
        elif isinstance(c, str) and c:
            out[i]["content"] = [{"type": "text", "text": c, "cache_control": {"type": "ephemeral"}}]
        break
    return out


def _fold_history(hist: list) -> list:
    """Earlier turns as one user message. DeepSeek's thinking mode refuses (400) any earlier assistant message that lacks
    its reasoning_content once tools are offered; the workspace keeps only the answers, so they are quoted instead."""
    earlier = "\n".join(f"{m['role']}: {m['content']}" for m in hist[:-1])
    return [{"role": "user", "content": f"Earlier in this workspace:\n{earlier}\n\n{hist[-1]['content']}"}]


def run_chat(target: dict, system: str | list, history: list, tool_specs: list, execute, emit, cancel: threading.Event, *,
             max_steps: int = MAX_STEPS, timeout: float = TURN_TIMEOUT, transport=None, closers: list | None = None,
             dynamic_system: str = "") -> dict:
    """The tool loop. history: [{role: user|assistant, content: text}]; execute(name, args) -> (tool_call_id, fenced
    text, is_error); emit(event, data). Returns {text, steps, stopped: None|cancelled|step_limit, usage?}."""
    import httpx  # noqa: PLC0415
    target = dict(target)                     # per-turn settings learned on the way (the Anthropic output cap)
    deadline = time.monotonic() + timeout
    closers = closers if closers is not None else []
    local = not target.get("cloud")
    client = httpx.Client(timeout=httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0), transport=transport,
                          follow_redirects=False, trust_env=not local,
                          event_hooks={"request": [target["before_send"]]} if target.get("before_send") else None)
    closers.append(client.close)
    anthropic = target["api"] == "anthropic"
    responses = target["api"] == "openai" and target.get("provider") == "openai"
    if anthropic:
        if isinstance(system, list):
            sys_payload = system
        elif dynamic_system:
            sys_payload = [
                {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}},
                {"type": "text", "text": dynamic_system},
            ]
        else:
            sys_payload = system
        messages = [{"role": m["role"], "content": m["content"]} for m in history]
        tools = anthropic_tools(tool_specs)
    else:
        sys_str = system if isinstance(system, str) else "\n\n".join(b.get("text", "") for b in system if isinstance(b, dict))
        if dynamic_system:
            sys_str = f"{sys_str}\n\n{dynamic_system}" if sys_str else dynamic_system
        hist = [{"role": m["role"], "content": m["content"]} for m in history]
        if target.get("provider") == "deepseek" and len(hist) > 1 and tool_specs:
            hist = _fold_history(hist)
        messages = [{"role": "system", "content": sys_str}] + hist
        tools = openai_tools(tool_specs)
    texts, steps, stopped, stop_reason, final_text = [], 0, None, None, None
    thinking_seen = False
    tool_steps: list[tuple[int, int]] = []
    usage_total = {"input_tokens": 0, "output_tokens": 0, "cache_read_input_tokens": 0}
    notices = []

    def notice(message):
        if message not in notices:
            notices.append(message)
            emit("notice", {"message": message})

    try:
        native = local and target.get("provider") == "ollama"
        if native:
            _check(cancel, deadline)
            target["window"] = _ollama_window(client, target)
            current = len(messages) - 1
            if isinstance(system, str) and "Output & Tool Efficiency:" in system:
                target["compact_system"] = (system.partition("Output & Tool Efficiency:")[0]
                                            + "Cite each amount as $10B[ID:1:revenue] with tool_call_id for ID, shown row from 1, field. "
                                              "One claim per line with company, period, metric and unit. "
                                              "Add signed capex to operating cash flow. Change the asked-about block in place."
                                            + ("\n" + dynamic_system.split("\n\nPlaybook")[0] if dynamic_system else ""))
        while True:
            _check(cancel, deadline)
            if not thinking_seen:       # editing earlier tool results would invalidate the thinking blocks after them
                if _clear_old_results(messages, tool_steps, steps + 1, anthropic):
                    notice("Older tool results were shortened to leave room for this answer.")
            if native:
                body = _local_request(target, messages, tools, current, notice)
                res = _stream_ollama(client, target, body, emit, cancel, deadline, closers)
            elif anthropic:
                res = _stream_anthropic(client, target, sys_payload, _anthropic_cached_messages(messages),
                                        tools, emit, cancel, deadline, closers)
            elif responses:
                res = _stream_openai_responses(client, target, messages, tools, emit, cancel, deadline, closers)
            else:
                res = _stream_openai(client, target, messages, tools, emit, cancel, deadline, closers)
            u = res.get("usage") or {}
            for k in usage_total:
                usage_total[k] += int(u.get(k) or 0)
            if res["text"]:
                texts.append(res["text"])
            if res.get("finish") in REFUSED or res.get("finish") in TRUNCATED:
                stop_reason = "refusal" if res["finish"] in REFUSED else "max_tokens"
                final_text = res["text"]  # never an earlier step's preamble presented as the answer
            calls = res["tool_calls"][:MAX_CALLS_PER_STEP]
            if res.get("finish") in REFUSED or (calls and res.get("finish") in TRUNCATED):
                break           # a refusal, or tool calls cut off mid-arguments: never run them
            if not calls:
                break
            steps += 1
            if steps > max_steps:
                stopped = "step_limit"
                break

            if native and target.get("tool_budget") is not None:
                # Reserve the next assistant/tool envelopes before fetching a row.
                # Schemas can be dropped on the answering step. Use the smaller
                # of the serialized space and the server's remaining token count.
                answer = dict(body, messages=[{"role": "system", "content": target.get("compact_system", system)},
                                              *body["messages"][-(len(messages) - current):]])
                answer.pop("tools", None)
                cap = target["window"]
                used = max(_wire_bytes(answer), int(u.get("input_tokens") or 0))
                room = cap - body["options"]["num_predict"] - 384 - 24 * len(answer["messages"]) - used
                room -= _wire_bytes(res["text"]) + _wire_bytes(calls) + 96
                budget = room // len(calls) - 240
                if budget < 380:
                    raise AIError("input", _WINDOW_HINT)
                target["tool_budget"].answer_bytes = budget

            def _run_one(c):
                _check(cancel, deadline)
                args = _parse_args(c["arguments"])
                if args is None:
                    return (c, "The tool arguments were not a JSON object; call the tool again with valid JSON.", True)
                _tid, fenced, is_error = execute(c["name"], args)
                return (c, fenced, is_error)

            if len(calls) > 1 and all(not c["name"].startswith("workspace_") for c in calls):
                pool = concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(calls)))
                try:
                    futures = [pool.submit(_run_one, c) for c in calls]
                    pending = set(futures)
                    while pending:
                        _check(cancel, deadline)
                        _done, pending = concurrent.futures.wait(pending, timeout=0.2)
                    results = [f.result() for f in futures]
                    pool.shutdown(wait=True)
                except BaseException:
                    pool.shutdown(wait=False, cancel_futures=True)
                    raise
            else:
                results = [_run_one(c) for c in calls]
            if native and any('"short_form":true' in answer for _, answer, _ in results):
                notice("Only part of the table fits the local model. The answer uses the rows shown.")
            if anthropic:
                kept = {c["id"] for c in calls}
                content = [b for b in res.get("content") or [] if b.get("type") != "tool_use" or b.get("id") in kept]
                thinking_seen = thinking_seen or any(b.get("type") in ("thinking", "redacted_thinking") for b in content)
                messages.append({"role": "assistant", "content": content})
                tool_steps.append((len(messages), steps))
                messages.append({"role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": c["id"], "content": fenced, "is_error": bool(err)} for c, fenced, err in results]})
            else:
                amsg = {"role": "assistant", "content": res["text"] or None, "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
                     **({"extra_content": c["extra_content"]} if c.get("extra_content") else {})}
                    for c in calls]}
                if res.get("reasoning_content") and target.get("provider") == "deepseek":
                    amsg["reasoning_content"] = res["reasoning_content"]
                if res.get("reasoning_details") and target.get("provider") == "openrouter":
                    amsg["reasoning_details"] = res["reasoning_details"]
                if res.get("responses_items"):
                    amsg["_responses_items"] = _responses_echo(res["responses_items"], {c["id"] for c in calls})
                    # OpenAI drops the reasoning that follows an edited earlier tool output: stop clearing, as for Anthropic
                    thinking_seen = thinking_seen or any(i.get("type") == "reasoning" for i in amsg["_responses_items"])
                messages.append(amsg)
                for c, fenced, _err in results:
                    tool_steps.append((len(messages), steps))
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
    text = final_text if final_text is not None else (texts[-1] if texts else "")
    out = {"text": text, "all_text": "\n\n".join(texts), "steps": steps, "stopped": stopped}
    if stop_reason == "max_tokens":
        notice("The model ran out of space before finishing its answer.")
    if notices:
        out["notices"] = notices
    if stop_reason and not stopped:
        out["stop_reason"] = stop_reason
    if any(usage_total.values()):
        out["usage"] = usage_total
    return out

# Ollama's OpenAI compatibility endpoint does not set the model context window.
def _ollama_window(client, target):
    import httpx
    root = target["base_url"].removesuffix("/v1")
    try:
        r = client.post(root + "/api/show", json={"model": target["model"]}, timeout=2)
        info = r.json().get("model_info") if r.is_success else {}
        sizes = [v for k, v in (info or {}).items() if k.endswith(".context_length") and type(v) is int and v > 0]
        if sizes:
            return min(16384, *sizes)
    except (httpx.HTTPError, ValueError, AttributeError):
        return 4096  # Older servers may have no model metadata.
    return 4096


_WINDOW_HINT = "The local model's window is too small. Increase the context length in Ollama to at least 8,192 tokens or select a larger model."


def _wire_bytes(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def _local_request(target, messages, tools, current, notice):
    """Budget each step, including schemas, arguments and replies. Reserve space for the template and generation.
    Bytes are a conservative estimate, not a tokenizer. Never split a question or a tool call / answer pair."""
    cap = target["window"]
    predict = min(2048, cap // 8)
    msgs = []
    for m in messages:
        msg = dict(m)
        if msg.get("tool_calls"):
            msg["tool_calls"] = [{"function": {"name": tc["function"]["name"],
                                                "arguments": _parse_args(tc["function"]["arguments"]) or {}}}
                                 for tc in msg["tool_calls"]]
            msg["content"] = msg.get("content") or ""
        if msg.get("role") == "tool":
            msg["tool_name"] = next((c["function"]["name"] for x in messages for c in x.get("tool_calls", [])
                                     if c["id"] == msg.get("tool_call_id")), "")
            msg.pop("tool_call_id", None)
        msgs.append(msg)
    body = dict(model=target["model"], messages=msgs, stream=True, options={"num_ctx": cap, "num_predict": predict})
    if tools:
        body["tools"] = tools

    def fits():
        size = _wire_bytes(body)
        return size + predict + 384 + 24 * len(msgs) <= cap

    if fits():
        return body
    notice("The local model has limited space. The tool list or earlier context was shortened. Your question is unchanged.")
    # Omit whole earlier exchanges first. The system and current user message stay.
    if current > 1:
        del msgs[1:current]
    if fits():
        return body
    if target.get("compact_system"):
        msgs[0] = {"role": "system", "content": target["compact_system"]}
    body.pop("tools", None)
    if not fits():
        raise AIError("input", _WINDOW_HINT)
    by_name = {t["function"]["name"]: t for t in tools}
    keep = []
    for name in dict.fromkeys(["company_financials", "query_view", "company_snapshot", "market_board", "calc", "data_read", "workspace_get", *by_name]):
        if name not in by_name:
            continue
        spec = by_name[name]["function"]
        small = {"type": "function", "function": {**spec, "description": spec["description"][:90]}}
        if cap <= 8192:
            schema = spec["parameters"]
            props = {k: {key: v[key] for key in ("type", "items") if key in v}
                     for k, v in schema.get("properties", {}).items()}
            small["function"]["parameters"] = {**schema, "properties": props}
        body["tools"] = keep + [small]
        if fits():
            keep.append(small)
    if keep:
        body["tools"] = keep
    else:
        body.pop("tools", None)
    return body


def _stream_ollama(client, target, body, emit, cancel, deadline, closers):
    root = target["base_url"].removesuffix("/v1")
    text, calls, usage = [], [], {}
    with client.stream("POST", root + "/api/chat", json=body) as r:
        closers.append(r.close)
        _raise_for(r)
        for line in r.iter_lines():
            _check(cancel, deadline)
            if not line.strip():
                continue
            try:
                chunk = json.loads(line)
            except ValueError:
                raise AIError("upstream", "The local server returned an unreadable answer.") from None
            if chunk.get("error"):
                raise AIError("upstream", "The local server could not finish the request.")
            msg = chunk.get("message") or {}
            if msg.get("content"):
                text.append(msg["content"])
                emit("text", {"delta": text[-1]})
            for call in msg.get("tool_calls") or []:
                f = call.get("function") or {}
                calls.append({"id": f"local_{len(body['messages'])}_{len(calls)}", "name": f.get("name", ""),
                              "arguments": json.dumps(f.get("arguments") or {})})
            if chunk.get("done"):
                usage.update(input_tokens=chunk.get("prompt_eval_count", 0), output_tokens=chunk.get("eval_count", 0))
                if usage["input_tokens"] >= target["window"] - 1:
                    raise AIError("input", "The local model filled its context. Ask a shorter question.")
                return dict(text="".join(text), tool_calls=calls, finish=chunk.get("done_reason"), usage=usage)
    raise AIError("upstream", "The local server stopped before the answer was complete.")
