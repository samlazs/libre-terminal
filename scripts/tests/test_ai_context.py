"""Native local tool round trip and prompt sizing with no real model."""
import json
import threading
from _common import check, done
import httpx
from ai import http_client, service, tools

requests, events = [], []
target = http_client.resolve_target({"mode": "local", "local_provider": "ollama", "local_model": "fixture"})
question = "What was annual revenue?"
history = [{"role": "user", "content": "old" * 900}, {"role": "assistant", "content": "old answer"}, {"role": "user", "content": question}]


def reply(req):
    body = json.loads(req.content)
    if req.url.path == "/api/show":
        return httpx.Response(200, json={"model_info": {"test.context_length": 4096}})
    check(req.url.path == "/api/chat", "uses native context option")
    requests.append(body)
    check(body["options"]["num_ctx"] == 4096 and len(req.content) + body["options"]["num_predict"] < 4096, "fits")
    check(question in req.content.decode() and "old answer" not in req.content.decode(), "question intact")
    if len(requests) == 1:
        check(any(t["function"]["name"] == "company_financials" for t in body["tools"]), "data tools retained")
        msg = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "company_financials", "arguments": {"symbol": "TEST"}}}]}
    else:
        check(body["messages"][-1]["role"] == "tool" and "DATA" in body["messages"][-1]["content"], "returned tool result")
        msg = {"role": "assistant", "content": "Answer."}
    return httpx.Response(200, json={"message": msg, "done": True, "prompt_eval_count": 111, "eval_count": 3})


def run():
    return http_client.run_chat(target, service.SYSTEM, history, tools.tool_specs(), lambda *_: ("t1", "DATA", False),
                                lambda e, d: events.append((e, d)), threading.Event(), transport=httpx.MockTransport(reply))


result = run()
check(result["text"] == "Answer." and len(requests) == 2 and result["usage"]["input_tokens"] == 222, "two-step local turn")
check(result["notices"] and any(e == "notice" for e, _ in events), "shortening visible")
history[-1]["content"] = "漢" * 5000
try:
    run()
    check(False, "oversized question refused")
except http_client.AIError as error:
    check(error.kind == "input" and len(requests) == 2, "no silent truncation or oversized dispatch")
done("AI context")
