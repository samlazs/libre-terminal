"""Offline boundary tests. Capture the actual HTTP body and the prompt at the CLI adapter."""
import json
from unittest.mock import patch

from _common import check, done
import httpx
from ai import http_api, providers, service, tools, workspaces

cfg = dict(providers.DEFAULTS, mode="byok", byok_provider="custom", byok_model="small", cloud_notice_accepted=True,
           byok_base_url="https://old.invalid/v1", allowed_providers=["byok:custom"])
for change in ({"byok_base_url": "https://new.invalid/v1"}, {"byok_model": "different"}):
    check(not providers.is_allowed(providers.validate({**cfg, **change}, cfg)), "full Save cannot keep changed grant")
check(providers.is_allowed(providers.validate(cfg, cfg)), "unchanged permission")
ctx = {"mode": "cards", "params": {"symbol": "GROUP_PRIVATE"}, "cards": [
    {"title": "Selected", "widgetId": "x_financials", "params": {"symbol": "INTC", "qty": "Q_PRIVATE",
     "avg_cost": "C_PRIVATE", "new_private_field": "F_PRIVATE", "symbols": "LIST_PRIVATE"}},
    {"title": "W_PRIVATE", "widgetId": "x_watchlist", "params": {"symbol": "WATCH_PRIVATE"}}]}
ws = workspaces.create("PRIVATE desk")

def post(route, body):
    return http_api.handle("POST", "/api/ai/" + route, "", json.dumps(body).encode(), {"Content-Type": "application/json"})

def local_model(req):
    bodies.append(req.content.decode())
    return httpx.Response(200, content=b'data: {"choices":[{"delta":{"content":"Answer"}}]}\n\ndata: [DONE]\n\n')

for kind in ("acp", "byok"):
    active = cfg if kind == "byok" else dict(providers.DEFAULTS, allowed_providers=["acp:claude"])
    with patch.object(providers, "load_config", return_value=active):
        body = dict(workspace_id=ws["id"], context=ctx)
        preview = post("context-preview", body)[1]
        check(preview["destination"]["provider"] == providers.provider_key(active), "preview identifies the actual recipient")
        check("PRIVATE" not in preview["evidence"] and "INTC" in preview["evidence"], "projected preview")
        for change in (dict(workspace_id="other"), dict(context={**ctx, "cards": [{"widgetId": "x_financials", "params": {"symbol": "AMD"}}]})):
            check(post("chat", {**body, **change, "message": "x", "preview_id": preview["preview_id"]})[0] == 409, "stale preview")
        with patch.object(service, "RUNNER", return_value={"text": "KEEP_ANSWER" + "!" * 3000}):
            service.run_turn(service.new_turn(ws["id"]), "KEEP_QUESTION", lambda *_: None, context=ctx)
            check(post("chat", {**body, "message": "x", "preview_id": preview["preview_id"]})[0] == 409,
                  "a completed answer since preview changes what will be sent")
        with patch.object(service, "RUNNER", return_value={"text": "BAD_PRIVATE", "stopped": "cancelled"}):
            service.run_turn(service.new_turn(ws["id"]), "STOP_PRIVATE", lambda *_: None, context=ctx)
        workspaces.add_chat(ws["id"], "user", "UNMATCHED_PRIVATE")
        bodies = []
        with patch.object(service, "HTTP_TRANSPORT", httpx.MockTransport(local_model)), patch.object(service.http_client, "_default_get_key", return_value="offline"), \
                patch.object(service, "CLI_WHICH", lambda x: x), patch.object(service.acp_client, "run_cli", side_effect=lambda _, prompt, **kw: bodies.append(prompt) or {"text": "Answer"}):
            result = service.run_turn(service.new_turn(ws["id"]), "CURRENT", lambda *_: None, context=ctx)
        check("final" in result and len(bodies) == 1, str(result.get("error")))
        check(any("shortened" in n for n in result["final"].get("notices", [])), "history reduction visible on both routes")
        check("PRIVATE" not in bodies[0] and all(bodies[0].count(k) == 1 for k in ("CURRENT", "KEEP_ANSWER", "KEEP_QUESTION", "INTC")), kind)
        check("PRIVATE" not in json.dumps(tools.workspace_get(ws["id"])), "workspace not a back door")


with patch.object(providers, "load_config", return_value=cfg):
    def capture(turn, *_):
        turn.ctx.record("t1", "query_view", {}, {"results": [{"symbol": "PRIVATE"}]}, False)
        return {"text": "answer", "stopped": "step_limit"}

    with patch.object(service, "RUNNER", capture):
        service.run_turn(service.new_turn(ws["id"]), "STEP_PRIVATE", lambda *_: None, context=ctx)
    before = post("context-preview", {"workspace_id": ws["id"], "context": ctx})[1]
    check("STEP_PRIVATE" not in str(before) and "CURRENT" in str(before), "stopped answer excluded")
    without = post("context-preview", dict(workspace_id=ws["id"], context=ctx, omit_history=True))[1]
    check(without["history"] == [] and without["preview_id"] != before["preview_id"], "omit earlier messages")
    check(post("chat", dict(workspace_id=ws["id"], context=ctx, message="test", preview_id=without["preview_id"]))[0] == 409,
          "history cannot be added after review")
    with patch.object(providers, "load_config", return_value={**cfg, "byok_model": "new"}):
        check(post("chat", dict(workspace_id=ws["id"], context=ctx, message="test", preview_id=before["preview_id"]))[0] == 409,
              "another model requires a new choice")
        check(not post("context-preview", {"workspace_id": ws["id"], "context": ctx})[1]["history"], "another model has no history")

from ai import datasets  # noqa: E402
conv = datasets.Conversation()
for group, keep in (("A", True), ("A", False)):
    store, base = conv.begin()
    store.restrict(group)
    store.put(datasets.build(f"t{base+1}", [{"value": 42}], {}, {"args": {"symbol": "PRIVATE"}}))
    conv.end(store, 1, keep=keep)
store, base = conv.begin()
store.restrict("A")
check(base == 2 and store.get("t1") and not store.get("t2"), "stopped handle inaccessible, number retired")
store.restrict("B")
check(not store.get("t1") and "PRIVATE" not in store.missing("t1"), "other recipient sees neither row nor query")
check(providers._load({**cfg, "allowed_providers": ["byok:custom", "unknown"]})["allowed_providers"] == ["byok:custom"],
      "unknown saved provider cannot discard the good one")

desk = workspaces.create("Private title")["id"]
with patch.object(providers, "load_config", return_value=cfg):
    def run_turn(symbol, fn, omit=False):
        turn = service.new_turn(desk)
        turn.omit_history = omit
        cards = dict(mode="cards", cards=[dict(widgetId="x_financials", params={"symbol": symbol})])
        with patch.object(service, "RUNNER", fn):
            return service.run_turn(turn, symbol, lambda *_: None, context=cards)

    def first(turn, *_):
        tid = turn.ctx.next_id("query_view")
        turn.ctx.store.put(datasets.build(tid, [{"amount": 17}], {}, {"args": {"symbol": "AAPL"}}))
        tools._workspace_tool("workspace_add_card", dict(backend="x", widgetId="x_financials",
                              params={"symbol": "NVDA"}, title="NVDA financials"), turn.ctx)
        return {"text": "Initial answer"}

    def following(turn, *_):
        prior = not turn.omit_history
        check(bool(turn.history[:-1]) == prior, "selection independent of recipient")
        check(bool(turn.ctx.store.get("t1")) == prior, "dataset follows history scope")
        check(("t1" in turn.ctx.store.missing("unknown")) == prior, "same for discovered handles")
        detail = tools._workspace_tool("workspace_get", {}, turn.ctx)["items"][0]
        check(("NVDA" in str(detail)) == prior, "card title follows scope")
        if prior:
            check(detail["params"] == {"symbol": "NVDA"} and detail["widgetId"] == "x_financials", "AI card identity")
        return {"text": "Follow up"}

    run_turn("AAPL", first)
    run_turn("MSFT", following)
    check("NVDA financials" in post("context-preview", dict(workspace_id=desk))[1]["desk"], "same in preview")
    run_turn("GOOG", following, True)
    workspaces.update_card(desk, "c1", {"title": "Private rename"})
    workspaces.add_chat(desk, "user", "Older question")
    workspaces.add_chat(desk, "assistant", "Older answer")
    hidden = post("context-preview", dict(workspace_id=desk))[1]
    visible = post("context-preview", dict(workspace_id=desk, include_held=True))[1]
    check("Private rename" not in str(hidden) and hidden["held"] and "Older answer" not in str(hidden), "held back")
    check("Older answer" in str(visible) and visible["preview_id"] != hidden["preview_id"], "review old pairs explicitly")
done("AI dispatch")
