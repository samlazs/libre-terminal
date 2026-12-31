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

# Large tables, mocked transport, real tool budgeting and ledger.
from unittest.mock import patch  # noqa: E402

for window in (4096, 8192):
    for tool, args in [("company_financials", {"symbol": "AAPL"}), ("company_snapshot", {"symbol": "AAPL"}),
                       ("market_board", {"preset": "us_sectors"}), ("query_view", {"view": "yield_curve_table"}),
                       ("company_financials", {"symbol": "AAPL", "limit": 2, "fields": ["revenue", "net_income"]})]:
        calls = []
        context = tools.TurnContext("size", None)
        def server(req):
            if req.url.path == "/api/show":
                return httpx.Response(200, json={"model_info": {"test.context_length": window}})
            b = json.loads(req.content)
            calls.append(b)
            check(len(req.content) + b["options"]["num_predict"] < window, "request fits")
            if len(calls) == 1:
                check(tool in [x["function"]["name"] for x in b["tools"]], tool + " available")
                msg = {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": tool, "arguments": args}}]}
            else:
                sent = json.loads(b["messages"][-1]["content"].splitlines()[1])
                check(sent["shown_rows"] == len(sent["results"]) and 0 < sent["shown_rows"] < sent["total_rows"], "visible subset")
                check(sent == context.payloads()[-1], "ledger restricted to delivered rows")
                msg = {"role": "assistant", "content": "Done"}
            return httpx.Response(200, json={"message": msg, "done": True, "prompt_eval_count": 900, "eval_count": 5})

        def execute(name, arguments):
            tid, answer, err = tools.execute(name, arguments, context)
            return tid, tools.fence(name, tid, answer), err

        rows = [dict(symbol="AAPL", period=f"FY{year}", revenue=1e9, notes="wide" * 100) for year in range(2000, 2025)]
        with patch.object(tools.M, "run_tool_local", return_value={"view": "financials", "results": rows, "currency": "USD"}):
            result = http_client.run_chat(dict(target, tool_budget=context), service.SYSTEM,
                                          [{"role": "user", "content": question}], tools.tool_specs(), execute,
                                          lambda *_: None, threading.Event(), transport=httpx.MockTransport(server))
        check(result["text"] == "Done" and len(calls) == 2, "fits " + tool)
done("AI context")
