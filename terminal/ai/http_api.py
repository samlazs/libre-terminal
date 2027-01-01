"""/api/ai/*: the AI settings, workspaces, streamed turns and the MCP turn bridge (called by terminal/server.py).

handle() answers (status, body, headers). POST /api/ai/chat answers a ChatStream instead: the server writes its
iter_bytes() straight to the socket as Server-Sent Events (": ping" comments keep it alive) and detaches from a reviewed
background turn when the page goes away. POST /api/ai/turn/tool is the only route a CLI's MCP server uses; its sole credential is the turn
token in X-LT-Turn-Token. Every JSON answer is Cache-Control: no-store and redacted.
"""

from __future__ import annotations

import json
import queue
import re
import threading

import redact
from composite.core.num import finite

from . import model_lists, probe, providers, service, workspaces

PING_S = 4.0
NO_STORE = {"Cache-Control": "no-store"}
TOKEN_HEADER = "X-LT-Turn-Token"
_WS_ROUTE = re.compile(r"^/api/ai/workspaces/([a-z0-9_-]{4,40})(?:/(update|undo|redo|delete|to_dashboard|refresh|mark))?$")


def _hget(headers, name: str):
    if headers is None:
        return None
    if isinstance(headers, dict):
        low = name.lower()
        return next((v for k, v in headers.items() if str(k).lower() == low), None)
    return headers.get(name)


def _clean(v):
    if isinstance(v, float):
        return finite(v)
    if isinstance(v, dict):
        return {str(k): _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


def dumps(obj) -> str:
    return json.dumps(_clean(redact.redact_obj(obj)), ensure_ascii=False, allow_nan=False, default=str)


def _ok(obj, code: int = 200):
    return code, redact.redact_obj(obj), dict(NO_STORE)


def _fail(code: int, kind: str, detail: str):
    return code, {"detail": redact.redact(detail), "code": kind}, dict(NO_STORE)


_KIND_CODE = {"input": 400, "not_found": 404, "not_covered": 400, "limit": 409, "conflict": 409, "internal": 500}


class ChatStream:
    """A running turn's events as SSE bytes."""

    def __init__(self, turn, background=False):
        self.background = background
        self.detached = False
        self.turn = turn
        self.turn_id = turn.id
        self.q: queue.Queue = queue.Queue()
        self.thread = None

    def emit(self, event: str, data) -> None:
        if not self.detached:
            self.q.put((event, data))

    def start(self, message: str, cfg: dict | None = None, context: dict | None = None) -> None:
        def work():
            try:
                service.run_turn(self.turn, message, self.emit, cfg, context=context)
            finally:
                self.q.put(None)
        self.thread = threading.Thread(target=work, daemon=True, name=f"ai-{self.turn.id}")
        self.thread.start()

    def iter_bytes(self, ping_s: float | None = None):
        """SSE frames until the turn ends; a ': ping' comment whenever nothing happened for ping_s seconds."""
        wait = PING_S if ping_s is None else ping_s
        yield b": stream open\n\n"
        while True:
            try:
                item = self.q.get(timeout=wait)
            except queue.Empty:
                yield b": ping\n\n"
                continue
            if item is None:
                return
            event, data = item
            yield f"event: {event}\ndata: {dumps(data)}\n\n".encode("utf-8")

    def cancel(self) -> None:
        self.detached = True
        if not self.background:
            service.cancel_turn(self.turn_id, lost=True)


def _json_body(body: bytes, headers):
    ctype = str(_hget(headers, "Content-Type") or "").split(";", 1)[0].strip().lower()
    if body and ctype != "application/json":
        raise ValueError("send application/json")
    if not body:
        return {}
    try:
        obj = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("the body is not valid JSON") from None
    if not isinstance(obj, dict):
        raise ValueError("the body must be a JSON object")
    return obj


def _preview(req, ws_id, binding):
    ws = workspaces.get(ws_id) if ws_id else {}
    omit = req.get("omit_history") is True
    include = not omit and req.get("include_held") is True
    notices = []
    prior = service._history(ws, "", binding, notices)
    history = [] if omit else (service._history(ws, "", binding, include_held=True) if include else prior)[:-1]
    desk = service.workspace_summary(ws, None if omit else binding) if ws_id else "New, empty desk"
    context = service.normalize_context(req.get("context"))
    about = service.target_block(ws, req.get("target")) if ws_id else ""
    return {"history": history, "preview_id": service.preview_id(binding, history, context, desk, omit, include, about), "about": about,
            "desk": desk, "screen": context, "held": any("private to" in msg for msg in notices)}


def _status() -> dict:
    cfg = providers.load_config()
    out = {"config": cfg, "connected": providers.is_allowed(cfg), "active_provider": providers.provider_key(cfg),
           "modes": list(providers.MODES), "clis": probe.known_rows(), "cli_efforts": list(providers.CLI_EFFORTS),
           "byok_providers": list(providers.BYOK_PROVIDERS), "local_providers": list(providers.LOCAL_PROVIDERS),
           "cloud_notice": providers.CLOUD_NOTICE, "local_note": providers.LOCAL_NOTE, "active_turns": service.active_turns(),
           "limits": {"max_active": service.MAX_ACTIVE, "cards": workspaces.MAX_CARDS, "items": workspaces.MAX_ITEMS, "steps": service.MAX_STEPS,
                      "tool_calls": service.MAX_TOOL_CALLS, "all_calls": service.MAX_ALL_CALLS, "timeout_s": service.TURN_TIMEOUT}}
    try:
        import keys_api  # noqa: PLC0415
        out["keys"] = keys_api.list_ai_keys()
    except Exception:  # noqa: BLE001
        out["keys"] = []
    return out


def handle(method: str, path: str, query: str, body: bytes, headers, *, port: int | None = None):
    """(status, body or ChatStream, headers) for one /api/ai/* request (Host and origin already checked)."""
    method = (method or "").upper()
    try:
        if path == "/api/ai/turn/tool":
            if method != "POST":
                return _fail(405, "method_not_allowed", "use POST")
            token = _hget(headers, TOKEN_HEADER)
            try:
                req = _json_body(body, headers)
                res = service.tool_call(token, req.get("name"), req.get("arguments"), req.get("workspace_id"))
            except service.AuthError as e:
                service.audit("bridge_refused", code=e.code, reason=str(e))
                return _fail(e.code, "unauthorized" if e.code == 401 else "forbidden", str(e))
            return _ok(res)
        req = _json_body(body, headers) if method == "POST" else {}
        if path == "/api/ai/context-preview" and method == "POST":
            ctx = service.normalize_context(req.get("context"))
            cfg = providers.load_config()
            ws_id = req.get("workspace_id")
            binding = service.audience(cfg, ws_id, ctx)
            return _ok({**_preview(req, ws_id, binding), "destination": service.destination(cfg),
                        "evidence": service.context_block(ctx)})
        if path == "/api/ai/status" and method == "GET":
            return _ok(_status())
        if path == "/api/ai/config":
            if method == "GET":
                cfg = providers.load_config()
                return _ok({"config": cfg, "connected": providers.is_allowed(cfg), "active_provider": providers.provider_key(cfg)})
            if method == "POST":
                cfg = providers.save_config(req.get("config", req) if isinstance(req.get("config"), dict) else req)
                service.audit("config", mode=cfg["mode"], cli=cfg["cli"], byok_provider=cfg["byok_provider"],
                              private_only=cfg["private_only"], connected=providers.is_allowed(cfg))
                return _ok({"ok": True, "config": cfg, "connected": providers.is_allowed(cfg),
                            "active_provider": providers.provider_key(cfg)})
        if path == "/api/ai/tools" and method == "POST":           # POST: it starts the tools (version, sign-in, models)
            return _ok({"clis": probe.rows(force=req.get("force") is True)})
        if path == "/api/ai/tools/report" and method == "GET":
            return _ok({"report": probe.report()})
        if path == "/api/ai/tools/path" and method == "POST":
            cli = req.get("cli")
            r = probe.set_program(cli if isinstance(cli, str) else "", req.get("path"))
            service.audit("cli_path", cli=r["id"], state=r["state"], by_hand=r["manual"])
            return _ok({"ok": True, "cli": r})
        if path == "/api/ai/tools/window" and method == "POST":
            cli, action = str(req.get("cli") or ""), str(req.get("action") or "")
            res = probe.open_window(cli, action)
            service.audit("cli_window", cli=cli, action=action)
            return _ok({"ok": True, **res})
        if path == "/api/ai/models" and method == "POST":
            cfg = providers.load_config()
            try:
                want = {k: req[k] for k in ("byok_provider", "local_provider", "local_endpoint") if k in req}
                cfg = providers.validate({**want, "mode": req.get("mode") or cfg["mode"]}, cfg)
            except ValueError as e:
                return _fail(400, "bad_request", str(e))
            if cfg["mode"] == "acp":
                return _fail(400, "bad_request", "mode must be local or byok.")
            return _ok(model_lists.local(cfg) if cfg["mode"] == "local" else model_lists.cloud(cfg, force=req.get("force") is True))
        if path == "/api/ai/workspaces":
            if method == "GET":
                return _ok({"workspaces": workspaces.list_all()})
            if method == "POST":
                ws = workspaces.create(req.get("title") or "")
                return _ok({"ok": True, "workspace": workspaces.public(ws)})
        if path == "/api/ai/block-refresh" and method == "POST":      # a block kept on a dashboard: read again, stored by the page
            block = req.get("block")
            if not isinstance(block, dict):
                return _fail(400, "bad_request", "Send {block}.")
            fresh = workspaces.keep_refresh(dict(block), workspaces.refresh_item(block, port))
            return _ok({"block": {**fresh, "sig": workspaces.desk.data_sig(fresh)}})
        if path == "/api/ai/block-text" and method == "POST":         # a text kept on a dashboard, changed by the person
            block = req.get("block")
            if not isinstance(block, dict):
                return _fail(400, "bad_request", "Send {block, markdown}.")
            return _ok({"block": workspaces.edit_block_text(block, req.get("markdown"))})
        m = _WS_ROUTE.match(path)
        if m:
            ws_id, action = m.group(1), m.group(2)
            if action is None and method == "GET":
                return _ok({"workspace": workspaces.public(workspaces.get(ws_id))})
            if action and method == "POST":
                if action == "refresh":
                    ws, failed = workspaces.store_refresh(ws_id, req.get("items"), port)
                    return _ok({"ok": True, "workspace": workspaces.public(ws), "failed": failed})
                elif action == "mark":
                    ws = workspaces.mark(ws_id, req)
                elif action == "update":
                    ws = workspaces.update(ws_id, req)
                elif action == "undo":
                    ws = workspaces.undo(ws_id, req.get("step"))
                elif action == "redo":
                    ws = workspaces.redo(ws_id, req.get("step"))
                elif action == "delete":
                    workspaces.delete(ws_id)
                    return _ok({"ok": True, "deleted": ws_id})
                else:
                    exp = workspaces.to_user_dashboard(workspaces.get(ws_id))
                    return _ok({"ok": True, **exp})
                return _ok({"ok": True, "workspace": workspaces.public(ws)})
        if path == "/api/ai/chat" and method == "POST":
            ws_id, message = req.get("workspace_id"), req.get("message")
            raw_ctx = req.get("context")
            if raw_ctx is not None and not isinstance(raw_ctx, dict):
                return _fail(400, "bad_request", "context must be an object.")
            if not isinstance(message, str) or not message.strip():
                return _fail(400, "bad_request", "Ask a question (message).")
            if len(message) > service.MAX_MESSAGE:
                return _fail(400, "bad_request", f"The question is longer than {service.MAX_MESSAGE} characters.")
            ctx = service.normalize_context(raw_ctx)
            cfg = providers.load_config()
            if not providers.is_allowed(cfg):
                return _fail(403, "not_connected", "No AI provider is connected yet. Open Settings → AI Connection and allow a provider before chatting.")
            history = None
            if "preview_id" in req:
                binding = service.audience(cfg, ws_id, ctx)
                stale = _fail(409, "context_changed", "The chat, desk, selection or AI connection changed. Review the question before sending.")
                if not str(req["preview_id"]).startswith(binding + "."):
                    return stale
                preview = _preview(req, ws_id, binding)
                history = preview["history"]
                if req["preview_id"] != preview["preview_id"]:
                    return stale
            if not isinstance(ws_id, str) or not ws_id:
                if req.get("target"):
                    return _fail(400, "bad_request", "Choose a block on an existing desk.")
                turn = service.new_turn(None, port, title=message[:60])
                about = ""
            else:
                about = preview["about"] if history is not None else service.target_block(workspaces.get(ws_id), req.get("target"))
                turn = service.new_turn(workspaces.check_id(ws_id), port)
            turn.preview_history = history
            if history is not None:
                turn.preview_desk = preview["desk"] if req.get("workspace_id") else None
                turn.include_held = req.get("include_held") is True
            turn.omit_history = req.get("omit_history") is True
            if about:
                turn.target, turn.about = req["target"], about
            stream = ChatStream(turn, background=history is not None and req.get("background") is True)
            stream.start(message, cfg, context=ctx)
            return 200, stream, {}
        if path == "/api/ai/cancel" and method == "POST":
            tid = req.get("turn_id")
            if not isinstance(tid, str):
                return _fail(400, "bad_request", "Send {turn_id}.")
            return _ok({"ok": True, "cancelled": service.cancel_turn(tid)})
        if path in ("/api/ai/status", "/api/ai/config", "/api/ai/workspaces", "/api/ai/chat", "/api/ai/cancel", "/api/ai/tools",
                    "/api/ai/tools/report", "/api/ai/tools/path", "/api/ai/tools/window", "/api/ai/models") or m:
            return _fail(405, "method_not_allowed", "method not allowed here")
        return _fail(404, "not_found", "not found")
    except ValueError as e:
        if isinstance(e, workspaces.WorkspaceError):
            return _fail(_KIND_CODE.get(e.kind, 400), e.kind, str(e))
        return _fail(400, "bad_request", str(e))
    except service.TurnError as e:
        return _fail(e.code, e.kind, str(e))
    except Exception as e:  # noqa: BLE001
        service.audit("api_error", path=path, error=f"{type(e).__name__}: {e}")
        return _fail(500, "internal", "The AI request failed inside the terminal (details in local/logs/ai.jsonl).")


def shutdown() -> None:
    service.shutdown()
