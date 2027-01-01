"""A desk's changes (terminal/ai/desk.py, workspaces.py): one step per answer, what the person did meanwhile, places that
do not move, data that is replaced in place, what a text was written from, desks of 1.9. Offline: answers are made up."""
import json
import re
import threading

from _common import check, done

import mcp_server as M  # noqa: E402
from ai import desk, http_api, service, tools, workspaces  # noqa: E402

SRC = [{"name": "SEC"}]
now = {"rows": [{"year": f"{y}-12-31", "revenue": 100.0 + y, "cost": 50.0} for y in range(2021, 2026)], "as_of": "2025-12-31"}
M.query = lambda view, params=None, *, port=None, timeout=None: {"results": [dict(r) for r in now["rows"]], "as_of": now["as_of"], "currency": "USD", "sources": SRC}


def refused(fn, kind, what):
    try:
        fn()
    except workspaces.WorkspaceError as e:
        return check(e.kind == kind, f"{what} ({e.kind}: {e})")
    check(False, what)


def item(ws, i):
    return next((x for x in ws["items"] if x["id"] == i), None)


def bare(ws):
    return json.dumps(desk.state(ws), sort_keys=True)


def turn(wid, name, only=None):
    ctx = tools.TurnContext(name, wid)
    ctx.id_base = {"one": 0, "two": 100, "three": 200}.get(name, 300)
    workspaces.begin_turn(wid, name, only)

    def do(tool, **args):
        _tid, answer, bad = tools.execute(tool, args, ctx)
        return answer, bad
    return do


# ---- one answer is one step, and undo brings back exactly what was
wid = workspaces.create("Intel")["id"]
empty = bare(workspaces.get(wid))
do = turn(wid, "one")
data = do("company_financials", symbol="INTC")[0]["tool_call_id"]
do("workspace_set_brief", markdown="Revenue is up.")
chart = do("workspace_add_chart", tool_call_id=data, x_field="year", y_fields=["revenue"], title="Revenue")[0]["item_id"]
card = do("workspace_add_card", widgetId="x_snapshot", backend="x", params={"symbol": "INTC"})[0]["item_id"]
did = workspaces.finish_turn(wid, "one")
first = workspaces.get(wid)
check((chart, card) == ("g1", "c1") and len(first["undo"]) == 1 and did["added"] == ["b1", "g1", "c1"] and did["by"] == "answer", f"three blocks of one answer are one step ({did})")
check(not workspaces.overlaps(first["items"]) and item(first, "g1")["read_at"] and item(first, "b1")["written_at"] and item(first, "b1")["title"] == "Summary", "each block says when it was read or written")
check(bare(workspaces.undo(wid)) == empty, "undo brings back the empty desk")
check(bare(workspaces.redo(wid)) == bare(first), "redo brings back every block, its place and its data")

# ---- a follow-up changes the chart where it stands; everything else stays exactly as it was
do = turn(wid, "two")
data = do("company_financials", symbol="INTC", period="quarter")[0]["tool_call_id"]
answer, bad = do("workspace_add_chart", tool_call_id=data, x_field="year", y_fields=["revenue", "cost"], chart_type="bar", title="Revenue and cost", replace_item_id="g1")
did = workspaces.finish_turn(wid, "two")
second = workspaces.get(wid)
check(not bad and answer["item_id"] == "g1" and did["changed"] == ["g1"] and not did["added"] and not did["moved"], f"the chart is changed in place ({did})")
check(all(item(second, "g1")[k] == item(first, "g1")[k] for k in desk.PLACE) and item(second, "g1")["chart_type"] == "bar", "it keeps its place and size")
check(item(second, "c1") == item(first, "c1") and item(second, "b1") == item(first, "b1"), "the card and the text beside it are untouched")
text = item(second, "b1")
check(text["basis"]["g1"]["sig"] != desk.data_sig(item(second, "g1")) and text["basis"]["c1"]["params"] == {"symbol": "INTC"}, "the text still knows what it was written from")
check(bare(workspaces.undo(wid)) == bare(first), "undo takes back the follow-up only")
workspaces.redo(wid)
_, bad = tools.execute("workspace_add_chart", {"tool_call_id": data, "x_field": "year", "y_fields": ["cost"], "replace_item_id": "b1"}, tools.TurnContext("x", wid))[1:]
check(bad, "a text is not replaced by a chart")

# ---- the person works on the desk while an answer is written
do = turn(wid, "three")
data = do("company_financials", symbol="INTC")[0]["tool_call_id"]
do("workspace_add_table", tool_call_id=data, columns=["year", "revenue"])
workspaces.update(wid, {"move": {"id": "g1", "x": 0, "y": 0, "w": 30, "h": 12}})
workspaces.update(wid, {"card": {"id": "c1", "params": {"symbol": "AMD"}}})
here = {k: item(workspaces.get(wid), "g1")[k] for k in desk.PLACE}
_, bad = do("workspace_add_chart", tool_call_id=data, x_field="year", y_fields=["revenue"], replace_item_id="g1")
check(bad and "changed g1" in _["error"]["message"], "the answer may not replace the block the person moved")
check(do("workspace_update_card", card_id="c1", params={"symbol": "NVDA"})[1] and do("workspace_remove_card", card_id="g1")[1], "nor change the card they set, nor remove a block of theirs")
refused(lambda: workspaces.undo(wid), "conflict", "no undo while the answer is written")
do("workspace_add_kpi_strip", tiles=[{"label": "Revenue", "tool_call_id": data, "field": "revenue"}], x=0, y=0)
workspaces.finish_turn(wid, "three")
third = workspaces.get(wid)
check({k: item(third, "g1")[k] for k in desk.PLACE} == here and not workspaces.overlaps(third["items"]), "their block stays exactly where they put it")
after = workspaces.undo(wid)
check(not item(after, "t1") and not item(after, "k1") and item(after, "g1")["w"] == 30 and item(after, "c1")["params"]["symbol"] == "AMD", "undoing the answer keeps what the person did meanwhile")
workspaces.undo(wid)
check(bare(workspaces.undo(wid)) == bare(second), "their own steps are undone after it, one by one")
workspaces.redo(wid), workspaces.redo(wid)
check(bare(workspaces.redo(wid)) == bare(third), "and all of it comes back")

# ---- a block the answer made and the person moved at once goes with the answer
wid2 = workspaces.create("Moved")["id"]
do = turn(wid2, "one")
data = do("company_financials", symbol="INTC")[0]["tool_call_id"]
do("workspace_add_chart", tool_call_id=data, x_field="year", y_fields=["revenue"])
workspaces.update(wid2, {"move": {"id": "g1", "x": 5, "y": 0, "w": 20, "h": 10}})
workspaces.finish_turn(wid2, "one")
check(len(workspaces.get(wid2)["undo"]) == 1 and not workspaces.undo(wid2)["items"], "no step of its own is left for a block that did not exist before")

# ---- a question about one block
workspaces.redo(wid2)
do = turn(wid2, "two", "g1")
data = do("company_financials", symbol="INTC")[0]["tool_call_id"]
check(do("workspace_set_brief", markdown="Text")[1] and do("workspace_add_card", widgetId="x_snapshot", params={"symbol": "INTC"})[1], "nothing else is added or changed")
check(not do("workspace_add_chart", tool_call_id=data, x_field="year", y_fields=["cost"], replace_item_id="g1")[1], "the block itself is")
workspaces.finish_turn(wid2, "two")

# ---- a text edited by hand
wid3 = workspaces.create("Text")["id"]
old = "Revenue was $5B.\nCost was $3B 😀 and $4B.\n"
fig = [{"raw": "$5B", "start": 12, "end": 15}, {"raw": "$3B", "start": 26, "end": 29}, {"raw": "$4B", "start": 37, "end": 40}]
workspaces.set_brief(wid3, old, verification={"figures": fig, "checked": 3, "verified": [], "unverified": []})
new = "A first line 😀.\n" + old.replace("$5B", "$6B")
refused(lambda: workspaces.update(wid3, {"text": {"id": "b1", "markdown": new, "was": "other"}}), "conflict", "an edit of a text that changed meanwhile is not saved over it")
ws = workspaces.update(wid3, {"text": {"id": "b1", "markdown": new, "was": old}})
kept = item(ws, "b1")["verification"]["figures"]
units = new.encode("utf-16-le")
check([f["raw"] for f in kept] == ["$3B", "$4B"] and all(units[2 * f["start"]:2 * f["end"]].decode("utf-16-le") == f["raw"] for f in kept), "marks stay on the lines that were not edited, at their new place")
check(item(ws, "b1")["edited_at"], "the text says that it was edited")
refused(lambda: workspaces.update(wid3, {"text": {"id": "b1", "markdown": "<b>x</b>"}}), "input", "no HTML in a text")
do = turn(wid3, "one")
do("workspace_set_brief", markdown="The answer's own words.")
workspaces.finish_turn(wid3, "one")
ws = workspaces.get(wid3)
check(item(ws, "b1")["markdown"] == new and item(ws, "b2")["markdown"] == "The answer's own words.", "an answer writes beside the person's text, never over it")
do = turn(wid3, "two", "b1")
do("workspace_set_brief", markdown="Shorter.")
workspaces.finish_turn(wid3, "two")
check(item(workspaces.get(wid3), "b1")["markdown"] == "Shorter." and not item(workspaces.get(wid3), "b1").get("edited_at"), "unless the question is about that text")

# ---- data read again, without an AI
before = workspaces.get(wid)
sig = desk.data_sig(item(before, "g1"))
check(workspaces.store_refresh(wid, ["g1"], None)[1] == {}, "a block is read again")
check(desk.data_sig(item(workspaces.get(wid), "g1")) == sig, "the same data keeps its word: a text beside it is not out of date")
now.update(rows=now["rows"] + [{"year": "2026-12-31", "revenue": 999.0, "cost": 1.0}], as_of="2026-12-31")
ws, _ = workspaces.store_refresh(wid, ["g1"], None)
check(item(ws, "g1")["as_of"] == "2026-12-31" and any(r["revenue"] == 999.0 for r in item(ws, "g1")["rows"]) and desk.data_sig(item(ws, "g1")) != sig, "new data is kept on the desk, with its date")
check(next(i for i in workspaces.public(ws)["items"] if i["id"] == "g1")["sig"] != item(ws, "b1")["basis"]["g1"]["sig"], "and the text beside it was written from other data")
check(bare(workspaces.undo(wid)).count("999.0") == 0, "undo brings back the data as it was saved")
good, M.query = M.query, lambda *a, **k: (_ for _ in ()).throw(M.QueryError(503, "unavailable", "no"))
still = bare(workspaces.get(wid))
check("unavailable" in workspaces.store_refresh(wid, ["g1"], None)[1]["g1"], "a source that does not answer is said")
check(bare(workspaces.get(wid)) == still, "and the block keeps what it had")
M.query = good

# ---- two windows
step = workspaces.public(workspaces.get(wid))["undo_step"]
rev = workspaces.get(wid)["rev"]
workspaces.update(wid, {"title": "Other"})
check(workspaces.get(wid)["rev"] > rev, "every change has a higher number")
refused(lambda: workspaces.undo(wid, step["id"]), "conflict", "undo in one window does not take back what the other one did")
workspaces.add_chat(wid, "user", "Hello")
check(workspaces.get(wid)["rev"] == rev + 2, "a message counts too")

# ---- a stop of the terminal in the middle of an answer
workspaces.begin_turn(wid, "lost")
workspaces._live.clear()
check(workspaces.undo(wid)["title"] == "Intel" and "_open" not in workspaces.get(wid), "after a restart no desk waits for an answer that will not come")

# ---- a desk of 1.9
wid4 = "ws-old"
cards = [{"id": f"c{n}", "kind": "card", "widgetId": "x_snapshot", "backend": "x", "params": {}, "title": f"Card {n}", "x": 14 * (n - 1), "y": 4, "w": 14 if n < 3 else 12, "h": 16, "placed": True} for n in (1, 2, 3)]
kpi = {"id": "k1", "kind": "kpi", "title": "K", "tiles": [], "x": 0, "y": 0, "w": 40, "h": 4}
old = {"id": wid4, "v": 1, "title": "Old", "created": "2026-08-01T00:00:00Z", "updated": "2026-08-01T00:00:00Z", "items": [kpi, *cards], "chat": [{"role": "user", "text": "Hi"}],
       "undo": [{"title": "Untitled workspace", "items": []}, {"title": "Old", "items": [kpi]}], "redo": [{"title": "Old", "items": [kpi, cards[0]]}]}
path = workspaces.ws_dir() / f"{wid4}.json"
path.write_text(json.dumps(old), encoding="utf-8")
ws = workspaces.get(wid4)
check(ws["v"] == 2 and [(i["id"], i["y"], i["h"]) for i in ws["items"]] == [("k1", 0, 5), ("c1", 5, 20), ("c2", 5, 20), ("c3", 5, 20)], "a desk of 1.9 opens with its blocks at the same size on the screen")
check(path.read_text(encoding="utf-8") == json.dumps(old), "looking at it does not rewrite the file")
check([i["id"] for i in workspaces.undo(wid4)["items"]] == ["k1"] and workspaces.undo(wid4)["title"] == "Untitled workspace", "its history can still be undone")
workspaces.redo(wid4)
check(len(workspaces.redo(wid4)["items"]) == 4, "and redone")
path.write_text(json.dumps(old), encoding="utf-8")
check([i["id"] for i in workspaces.redo(wid4)["items"]] == ["k1", "c1"], "a redo saved by 1.9 still works")
check(workspaces.get(wid4)["chat"] == old["chat"], "its conversation is there")

# ---- what an answer did is kept, also when it was cancelled or failed
service.providers.load_config = lambda: {**service.providers.DEFAULTS, "mode": "local", "local_model": "m", "allowed_providers": ["local:ollama"]}


def ask(runner, **kw):
    service.RUNNER = runner
    t = service.new_turn(wid2)
    for k, v in kw.items():
        setattr(t, k, v)
    out = []
    service.run_turn(t, "Question", lambda e, d: out.append((e, d)))
    return out, workspaces.get(wid2)["chat"][-1]


def adds(t, *_a):
    service._run_tool(t, "workspace_add_card", {"widgetId": "x_snapshot", "params": {"symbol": "MSFT"}})
    return {"text": "Added."}


out, said = ask(adds)
check(dict(out)["final"]["changes"]["added"] == ["c1"] and said["changes"]["added"] == ["c1"] and dict(out)["final"]["workspace"]["undo_step"]["id"] == said["changes"]["id"], "the answer says what it added")


def cancelled(t, *_a):
    adds(t)
    t.cancel.set()
    return {"text": "", "stopped": "cancelled"}


out, said = ask(cancelled)
check(said["outcome"] == "cancelled" and said["changes"]["added"] == ["c2"] and not said["text"], "a cancelled answer stays in the conversation, with what it had built")


def broken(t, *_a):
    raise service.http_client.AIError("unavailable", "The model endpoint could not be reached.")


out, said = ask(broken)
check(said["outcome"] == "failed" and "could not be reached" in said["error"] and "changes" not in said and [e for e, _ in out][-2:] == ["error", "done"], "a failed one with its reason")
check(service._history(workspaces.get(wid2), "Next")[-1] == {"role": "user", "content": "Next"} and not any(m["content"] == "" for m in service._history(workspaces.get(wid2), "Next")), "neither goes to the AI as an answer")

heard = []
ask(lambda t, m, cfg, emit, system, ws: heard.append(service._asked_with(t, None)) or {"text": "ok"}, target="c1", about=service.target_block(workspaces.get(wid2), "c1"))
check("about card c1" in heard[0] and "MSFT" in heard[0] and workspaces.get(wid2)["chat"][-2]["about"], "a question about one block carries that block, and the conversation says so")
check(threading.active_count() < 5 and not re.search("[<>]{3}", service.target_block({"items": [{"id": "b1", "kind": "brief", "markdown": "a <<<x>>>"}]}, "b1")), "its text cannot close the fence")
# An answer may have written on an existing block before the person took over.
wid5 = workspaces.create("In two windows")["id"]
workspaces.set_brief(wid5, "Original")
do = turn(wid5, "edit")
do("workspace_set_brief", markdown="Provisional")
workspaces.update(wid5, {"text": {"id": "b1", "was": "Provisional", "markdown": "Mine"}})
do("workspace_add_card", widgetId="x_snapshot", params={"symbol": "INTC"})
workspaces.finish_turn(wid5, "edit")
check(item(workspaces.undo(wid5), "b1")["markdown"] == "Mine", "undoing the answer keeps a later edit to an existing text")
check(item(workspaces.undo(wid5), "b1")["markdown"] == "Original", "the edit remains its own step")

# The target may have changed after sharing review, without a change in the desk summary.
t = service.new_turn(wid5)
t.target = "b1"
t.about = service.target_block(workspaces.get(wid5), t.target)
workspaces.update(wid5, {"text": {"id": "b1", "markdown": "Private change"}})
sent = []
service.RUNNER = lambda *_: sent.append(True) or {"text": "Replaced"}
res = service.run_turn(t, "Change that", lambda *_: None)
check(res.get("error") == "context_changed" and not sent, "a changed target needs fresh permission")

_, said = ask(lambda *_: {})
check(said.get("outcome") == "failed", "no text and no block is a failed answer, never a dangling question")
# S11a records migrate on read, with no old notifications. New replies are acknowledged by turn.
legacy = workspaces.get(wid5)
for k in ("archived", "unread"):
    legacy.pop(k)
workspaces._write(legacy)
check(not any(workspaces.get(wid5)[k] for k in ("archived", "unread")), "old desks remain open and read")
_, reply = ask(lambda *_: {"text": "Reply needed: Which exchange?"})


def row():
    return next(x for x in workspaces.list_all() if x["id"] == wid2)


check(row()["state"] == "waiting" and row()["unread"], "a required clarification is explicit")
workspaces.mark(wid2, {"turn_id": reply["turn_id"], "read": True})
check(row()["state"] == "waiting" and not row()["unread"], "reading a question does not answer it")
_, second_reply = ask(lambda *_: {"text": "A rhetorical question?"})
refused(lambda: workspaces.mark(wid2, {"turn_id": reply["turn_id"], "read": True}), "conflict", "a late read cannot clear a new answer")
check(row()["state"] == "complete" and row()["unread"], "punctuation is not a request for a reply")
workspaces.mark(wid2, {"turn_id": second_reply["turn_id"], "archived": True})
check(row()["archived"], "archive is saved")
workspaces.begin_turn(wid2, "gone", question={"role": "user", "turn_id": "gone", "text": "Lost"})
refused(lambda: workspaces.delete(wid2), "conflict", "a running question stays visible")
workspaces._live.clear()
check(not row()["archived"] and row()["state"] == "lost" and row()["unread"], "a restart interrupts, never resumes")
ask(lambda *_: {"text": "Another answer"})
check(workspaces.get(wid2)["chat"][-3]["outcome"] == "lost", "the interruption stays in the conversation")


# Only reviewed background requests outlive the browser. The same server limit covers all windows.
started, release = threading.Event(), threading.Event()


def hold(t, *_):
    started.set()
    release.wait(5)
    return {"text": "Finished away from the page"}


def post(action, **body):
    return http_api.handle("POST", "/api/ai/" + action, "", json.dumps(body).encode(), {"Content-Type": "application/json"})[:2]


service.RUNNER = hold
preview = post("context-preview", workspace_id=wid2)[1]
code, stream = post("chat", workspace_id=wid2, message="Continue", background=True, preview_id=preview["preview_id"])
check(code == 200 and started.wait(3) and row()["writing"], "the reviewed question is visible from another window")
stream.cancel()
check(not stream.turn.cancel.is_set() and row()["turn_id"] == stream.turn_id, "leaving the page detaches only its listener")
release.set()
stream.thread.join(5)
check(row()["state"] == "complete" and workspaces.get(wid2)["chat"][-1]["text"].startswith("Finished away"),
      "the detached answer is saved")
check(post("chat", workspace_id=wid2, message="Again", background=True, preview_id=preview["preview_id"])[0] == 409,
      "a changed conversation cannot slip through a background request")


# The same kind of card can arrive from the answer and the library in quick succession.
wid6 = workspaces.create()["id"]
do = turn(wid6, "library")
do("workspace_add_card", widgetId="x_snapshot", params={"symbol": "INTC"})
mine = workspaces.update(wid6, {"add": {"widgetId": "x_snapshot", "params": {"symbol": "MSFT"}}})["items"][-1]["id"]
workspaces.update(wid6, {"card": {"id": mine, "params": {"symbol": "AMD"}}})
workspaces.finish_turn(wid6, "library")
remaining = workspaces.undo(wid6)["items"]
check(len(remaining) == 1 and remaining[0]["id"] == mine and remaining[0]["params"]["symbol"] == "AMD",
      "undoing the answer keeps the identity and later edits of a card added by hand")
busy = [service.new_turn(wid) for wid in (wid2, wid3, wid5, wid6)]
before_count = len(workspaces.list_all())
check(post("chat", message="Fifth question")[0] == 429 and len(workspaces.list_all()) == before_count,
      "a full server refuses another question before creating a desk")
for owner in busy:
    service.end_turn(owner)
done("test_ai_desk")
