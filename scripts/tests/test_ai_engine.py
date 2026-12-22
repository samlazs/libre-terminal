"""AI workspace engine (terminal/ai/*), offline: providers (config, CLI detection, Private Mode), the streaming HTTP
adapters (OpenAI-compatible and Anthropic SSE, mocked) and the Cloud Privacy Notice gate, the CLI/ACP client against
fake agents (empty external working folder, no fs/terminal capability, turn token only in the environment, permission
auto-deny, whole-tree teardown), workspaces (CRUD, packing, 12-card cap, undo/redo, export without state.json), the
SSE route with pings, cancel and disconnect, HEAD refusals, lazy import, and the MCP turn-token bridge.
"""

import hashlib
import http.client
import json
import os
import platform
import shutil
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from _common import ROOT, TMP_LOCAL, check, done, make_tmp_dir

# platform.uname() (behind platform.machine(), which providers._platform_tag() calls) asks WMI on Windows through CPython's
# _wmi module; on a heavily loaded machine that native query times out and its worker thread crashes the interpreter
# (access violation in _wmi.pyd). platform reads the same CPU architecture from the environment when WMI is unavailable:
# the tests never start a WMI query.


def _no_wmi(*_a, **_k):
    raise OSError("WMI is not queried in the tests")


platform._wmi_query = _no_wmi

SCRATCH_HOME = make_tmp_dir("home-")
os.environ["USERPROFILE"] = str(SCRATCH_HOME)           # Path.home() -> scratch (keys_api's default settings path)
os.environ["HOME"] = str(SCRATCH_HOME)
os.environ.pop("LT_TURN_TOKEN", None)

import composite  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402

check("ai" not in sys.modules and "ai.http_api" not in sys.modules, "importing the UI server does not import terminal/ai")
check("chat" not in sys.modules, "importing the UI server does not import the chat package")
check(local_paths.AI_DIR.resolve().is_relative_to(TMP_LOCAL.resolve()), "the AI folder is the temporary local/ folder")

import httpx  # noqa: E402
import mcp_server as M  # noqa: E402

check("ai" not in sys.modules, "importing mcp_server does not import terminal/ai either")

# ---- fixtures: dashboards.json and fake views (strict contract mode is on)
DASH = {"generated": "2026-12-01", "dashboards": [
    {"id": "d:equity", "name": "Equity Research", "groups": [{"name": "Symbol", "paramName": "symbol", "value": "AAPL"}], "tabs": [
        {"id": "overview", "name": "Overview", "items": [
            {"uid": "o-1", "widgetId": "x_snapshot", "backend": "x", "w": 12, "h": 14, "params": {}, "groups": ["Symbol"], "name": "Snapshot"},
            {"uid": "o-2", "widgetId": "equity_price_historical_yfinance_obb", "backend": "v5", "w": 20, "h": 12,
             "params": {"symbol": "AAPL", "interval": "1d"}, "groups": ["Symbol"], "name": "Price history"}]}]}],
    "titles": {"equity_price_historical_yfinance_obb": "Price history"}}
local_paths.DASHBOARDS_FILE.parent.mkdir(parents=True, exist_ok=True)
local_paths.DASHBOARDS_FILE.write_text(json.dumps(DASH), encoding="utf-8")

SEC_SRC = [{"name": "SEC", "detail": "EDGAR XBRL financial statements", "url": "https://www.sec.gov/edgar/search/"}]
seen = {}


def fake_financials(symbol="AAPL", statement="income", period="annual", source="auto", limit=10, **_):
    seen["financials"] = dict(symbol=symbol, statement=statement, period=period, source=source, limit=limit)
    rows = [{"period": "FY2024", "date": "2024-09-28", "revenue": 391035.0, "net_income": 93736.0},
            {"period": "FY2023", "date": "2023-09-30", "revenue": 383285.0, "net_income": 96995.0},
            {"period": "FY2022", "date": "2022-09-24", "revenue": 394328.0, "net_income": 99803.0}]
    return {"results": rows, "as_of": "2024-09-28", "currency": "USD", "convention": "USD millions", "sources": SEC_SRC}


composite.ROUTES.update({"financials": fake_financials})


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), server.Handler)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{port}"
ORIGIN = f"http://{HOST}"


def full(method, path, body=None, headers=None, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    h = {"Host": HOST}
    h.update(headers or {})
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode("utf-8")
        h.setdefault("Content-Type", "application/json")
    try:
        c.request(method, path, body=body, headers=h)
        r = c.getresponse()
        raw = r.read()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, raw
    finally:
        c.close()


def jcall(method, path, body=None, headers=None):
    code, hs, raw = full(method, path, body, headers)
    return code, hs, (json.loads(raw) if raw else None)


# ---- HEAD and lazy import over HTTP
for p in ("/api/ai/status", "/api/keys", "/api/ai/workspaces"):
    code, hs, _ = full("HEAD", p)
    check(code == 405 and hs.get("allow") == "GET, POST", f"HEAD {p}: 405 with Allow: GET, POST ({code}, {hs.get('allow')})")
check("ai" not in sys.modules, "HEAD refusals do not load terminal/ai")
code, hs, st = jcall("GET", "/api/ai/status", headers={"Origin": ORIGIN})
check(code == 200 and hs.get("cache-control") == "no-store", f"/api/ai/status answers no-store ({code}, {hs.get('cache-control')})")
check("ai" in sys.modules and "chat" not in sys.modules, "terminal/ai loaded on the first /api/ai/* request, chat still not")

from ai import acp_client, http_api, http_client, providers, service, skills, tools, verify, workspaces  # noqa: E402

check(st["config"]["mode"] == "acp" and st["config"]["private_only"] is True and st["config"]["cloud_notice_accepted"] is False
      and st["config"]["allowed_providers"] == [] and st["connected"] is False,
      "default config: CLI mode, Private Mode on, cloud notice not accepted, no provider auto-connected")
check({c["id"] for c in st["clis"]} == {"claude", "agy", "gemini", "opencode", "codex"}, "status lists the five CLIs")
check(st["limits"]["cards"] == 12 and st["limits"]["items"] == 24, "status names the 12-card and 24-item limits")

# ---- providers
cfg = providers.load_config()
check(cfg == providers.DEFAULTS, "load_config: defaults when no file")
legacy = make_tmp_dir("legacy-") / "config.json"
legacy.write_text(json.dumps({"cli": "codex-acp", "cli_model": "saved-model",
                              "allowed_providers": ["acp:codex-acp", "acp:agy", "acp:codex"]}), encoding="utf-8")
migrated = providers.load_config(legacy)
check(migrated["cli"] == "codex" and migrated["cli_model"] == "saved-model" and providers.is_allowed(migrated)
      and migrated["allowed_providers"] == ["acp:codex", "acp:agy"], "saved Codex selection and consent migrate once")
providers.save_config({}, legacy)
check("codex-acp" not in legacy.read_text(encoding="utf-8"), "next save persists the canonical CLI id")
legacy.write_text('{"cli":"codex-acp"}', encoding="utf-8")
check(not providers.is_allowed(providers.load_config(legacy)), "migration never adds missing consent")
cfg = providers.save_config({"mode": "local", "local_provider": "lmstudio", "local_endpoint": "http://localhost:1234", "local_model": "qwen2.5-14b"})
check(cfg["mode"] == "local" and json.loads(providers.config_path().read_text(encoding="utf-8"))["local_model"] == "qwen2.5-14b",
      "save_config writes local/ai/config.json")
check(providers.config_path().resolve().is_relative_to(local_paths.AI_DIR.resolve()), "config lives under local/ai")
for bad in ({"mode": "cloud"}, {"cli": "bash"}, {"cli_effort": "turbo"}, {"cli_model": "sonnet & calc"},
            {"cli": "codex-acp"}, {"allowed_providers": ["acp:codex-acp"]},
            {"private_only": "no"}, {"nope": 1}, {"local_model": "x\ny"},
            {"local_endpoint": "http://192.168.1.20:11434"}, {"local_endpoint": "file:///etc/passwd"},
            {"allowed_providers": "acp:claude"}, {"allowed_providers": ["acp:bash"]}, {"allowed_providers": ["bogus:x"]},
            {"byok_base_url": "http://api.example.com/v1"}, {"byok_base_url": "https://user:pw@api.example.com/v1"}):
    try:
        providers.save_config(bad)
        check(False, f"save_config refuses {bad}")
    except ValueError:
        check(True, f"save_config refuses {bad}")
check(providers.load_config()["local_model"] == "qwen2.5-14b", "a refused save leaves the config unchanged")
cfg = providers.save_config({"private_only": False, "local_endpoint": "http://192.168.1.20:11434"})
check(cfg["local_endpoint"] == "http://192.168.1.20:11434", "a LAN endpoint is allowed only with Private Mode off")
try:
    providers.save_config({"private_only": True})
    check(False, "turning Private Mode on with a LAN endpoint is refused")
except ValueError:
    check(True, "turning Private Mode on with a LAN endpoint is refused")
providers.save_config({"local_endpoint": "http://127.0.0.1:11434", "private_only": True, "local_provider": "ollama"})
check(providers.is_loopback_url("http://127.0.0.1:1") and providers.is_loopback_url("http://localhost:2")
      and providers.is_loopback_url("http://[::1]:3") and not providers.is_loopback_url("http://10.0.0.2:4")
      and not providers.is_loopback_url("http://127.0.0.1.evil.example/"), "loopback detection")

USERS_DIR = "C:" + "\\" + "Us" + "ers" + "\\someone\\AppData\\Roaming\\npm\\"
fake_paths = {"claude": USERS_DIR + "claude.cmd", "gemini": "/home/someone/.local/bin/gemini"}
clis = providers.detect_clis(which=lambda exe: fake_paths.get(exe))
text = json.dumps(clis)
check([c["id"] for c in clis if c["available"]] == ["claude", "gemini"], "detect_clis: available where found on PATH")
check("Us" + "ers" not in text and "someone" not in text and "home" not in text, "detect_clis never returns a machine path")
check(all(set(c) == {"id", "label", "available", "command", "note"} and "/" not in c["command"] and "\\" not in c["command"]
          for c in clis), "detect_clis rows: id, label, available, bare command, note")
check("someone" not in json.dumps(st), "the status answer carries no machine path")

codex_home = make_tmp_dir("codex-home-")
app_dir = codex_home / "Local" / "Programs" / "OpenAI" / "Codex"
app_env = {"LOCALAPPDATA": str(codex_home / "Local"), "APPDATA": str(codex_home / "Roaming")}
with patch.object(sys, "platform", "win32"):
    check(providers._known_cli_paths("codex", codex_home, app_env) == [
        app_dir / "bin" / "codex.exe", app_dir / "codex.exe", codex_home / "Roaming/npm/codex.cmd",
        codex_home / ".cargo/bin/codex.exe", codex_home / ".local/bin/codex.exe"], "Windows native Codex install paths")
with patch.object(sys, "platform", "darwin"):
    check(providers._known_cli_paths("codex", codex_home, {}) == [
        Path("/Applications/Codex.app/Contents/Resources/codex"), codex_home / ".cargo/bin/codex",
        codex_home / ".local/bin/codex", Path("/opt/homebrew/bin/codex"), Path("/usr/local/bin/codex")],
        "Unix native Codex install paths")
codex_row = next(c for c in providers.detect_clis(which={"codex": str(app_dir / "codex.exe")}.get) if c["id"] == "codex")
check(codex_row["available"] and codex_row["command"] == "codex" and codex_home.name not in json.dumps(codex_row),
      "Codex status reveals only the bare command")

# Antigravity known-path discovery (official installer + T3 managed antigravity-acp) without leaking paths
fake_home = make_tmp_dir("agy-home-")
plat = providers._platform_tag()
exe_name = "agy.exe" if sys.platform == "win32" else "agy"
t3_ver = fake_home / ".t3" / "tools" / "antigravity-acp" / plat / "versions" / "rel123"
t3_ver.mkdir(parents=True, exist_ok=True)
(t3_ver / exe_name).write_bytes(b"")
(fake_home / ".t3" / "tools" / "antigravity-acp" / plat / "active.json").write_text(json.dumps({"releaseId": "rel123"}), encoding="utf-8")
found_t3 = providers.resolve_cli("agy", which=lambda _: None, search_known=True, home=fake_home, env={"LOCALAPPDATA": str(fake_home / "Local"), "APPDATA": str(fake_home / "Roaming")})
check(found_t3 and Path(found_t3) == t3_ver / exe_name, f"resolve_cli finds T3-managed agy via active.json ({found_t3})")
if sys.platform == "win32":
    off_agy = fake_home / "Local" / "agy" / "bin" / "agy.exe"
    off_agy.parent.mkdir(parents=True, exist_ok=True)
    off_agy.write_bytes(b"")
    found_off = providers.resolve_cli("agy", which=lambda _: None, search_known=True, home=fake_home, env={"LOCALAPPDATA": str(fake_home / "Local"), "APPDATA": str(fake_home / "Roaming")})
    check(found_off and Path(found_off) == off_agy, f"resolve_cli prefers official %LOCALAPPDATA%\\agy\\bin\\agy.exe ({found_off})")
cfg_allow = providers.save_config({"allowed_providers": ["acp:agy", "acp:agy", "local:ollama"], "cli_model": "gemini-4-neon", "cli_effort": "high"})
check(cfg_allow["allowed_providers"] == ["acp:agy", "local:ollama"] and cfg_allow["cli_model"] == "gemini-4-neon" and cfg_allow["cli_effort"] == "high",
      "allowed_providers deduplicated, cli_model and cli_effort saved")
argv_cc = acp_client.build_command("claude", Path("lt-mcp.json"), which=lambda _: "claude", model="opus", effort="high")
check("--model" in argv_cc and "opus" in argv_cc and "--effort" in argv_cc and "high" in argv_cc, "Claude Code argv includes --model and --effort")
providers.save_config({"allowed_providers": [], "cli_model": "", "cli_effort": ""})

asked = []


def fake_get(url, timeout):
    asked.append((url, timeout))
    if ":11434" in url:
        return {"models": [{"name": "llama3.1:8b"}, {"name": "qwen2.5:14b"}]}
    raise OSError("refused")


lm = providers.detect_local_models({"local_provider": "ollama", "local_endpoint": "http://127.0.0.1:11434", "private_only": True}, get=fake_get)
by = {p["id"]: p for p in lm["providers"]}
check(by["ollama"]["available"] and by["ollama"]["models"] == ["llama3.1:8b", "qwen2.5:14b"], "Ollama models listed")
check(not by["lmstudio"]["available"] and by["lmstudio"]["models"] == [], "LM Studio not running: not available")
check({u for u, _ in asked} == {"http://127.0.0.1:11434/api/tags", "http://127.0.0.1:1234/v1/models"}, f"probes: loopback tags/models ({asked})")
check(all(t <= 2.0 for _, t in asked), "short probe timeouts")
check("tool" in lm["note"].lower() and "small" in lm["note"].lower(), "honest capability note for small local models")
asked.clear()
lm = providers.detect_local_models({"local_provider": "ollama", "local_endpoint": "http://192.168.1.20:11434", "private_only": True}, get=fake_get)
check(not any("192.168" in u for u, _ in asked), "Private Mode: a LAN endpoint is never contacted")
check("Private Mode" in {p["id"]: p for p in lm["providers"]}["ollama"].get("error", ""), "the refused endpoint says why")
asked.clear()
providers.detect_local_models({"local_provider": "lmstudio", "local_endpoint": "http://127.0.0.1:1234/v1", "private_only": True}, get=fake_get)
check("http://127.0.0.1:1234/v1/models" in {u for u, _ in asked}, "LM Studio /v1 endpoint does not double /v1")

# ---- http_client: OpenAI-compatible SSE with a tool call, mocked

def sse(*chunks) -> bytes:
    return "".join(f"data: {json.dumps(c) if not isinstance(c, str) else c}\n\n" for c in chunks).encode("utf-8")


reqs = []


def openai_handler(request):
    body = json.loads(request.content)
    reqs.append((request, body))
    if len(reqs) == 1:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"choices": [{"delta": {"content": "Let me compute. "}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "calc", "arguments": "{\"expr"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "ession\": \"391035 / 383285 - 1\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}, "[DONE]"))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"choices": [{"delta": {"content": "Revenue grew "}}]}, {"choices": [{"delta": {"content": "2.02%."}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}]}, "[DONE]"))


events = []
executed = []


def execute(name, args):
    executed.append((name, args))
    payload = tools.calc(args["expression"])
    return "t1", tools.fence(name, "t1", payload), False


target = {"api": "openai", "base_url": "https://openrouter.ai/api/v1", "model": "m", "key": "sk-or-v1-TESTKEY-0123456789abcdef",
          "provider": "openrouter", "cloud": True}
res = http_client.run_chat(
    target, "SYS", [{"role": "user", "content": "growth?"}], tools.tool_specs(True), execute, lambda e, d: events.append((e, d)),
    threading.Event(), transport=httpx.MockTransport(openai_handler))
check(res["text"] == "Revenue grew 2.02%." and res["steps"] == 1 and res["stopped"] is None, f"OpenAI-compatible loop ({res})")
check(executed == [("calc", {"expression": "391035 / 383285 - 1"})], "streamed tool-call arguments reassembled")
check([d["delta"] for e, d in events if e == "text"] == ["Let me compute. ", "Revenue grew ", "2.02%."], "text deltas streamed")
r0, b0 = reqs[0]
check(str(r0.url) == "https://openrouter.ai/api/v1/chat/completions" and r0.headers["authorization"] == "Bearer " + target["key"],
      "POST /chat/completions with the bearer key")
check(b0["stream"] is True and b0.get("stream_options") == {"include_usage": True} and b0["messages"][0] == {"role": "system", "content": "SYS"} and len(b0["tools"]) == 26
      and b0["tools"][0]["type"] == "function", "system prompt, stream_options usage, and 26 function tools sent")
tool_msg = reqs[1][1]["messages"][-1]
check(tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "call_a" and "<<<UNTRUSTED_DATA tool=calc" in tool_msg["content"],
      "tool answer sent back fenced as untrusted data")
check(reqs[1][1]["messages"][-2]["tool_calls"][0]["function"]["name"] == "calc", "assistant tool call echoed")
check("extra_content" not in reqs[1][1]["messages"][-2]["tool_calls"][0], "no extra_content echoed when none was sent")

# ---- Gemini OpenAI-compat: thought_signature in extra_content must round-trip
greqs = []
SIG = {"google": {"thought_signature": "c2lnLWFiYw=="}}


def gemini_handler(request):
    greqs.append(json.loads(request.content))
    if len(greqs) == 1:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "g1", "extra_content": SIG,
                                                    "function": {"name": "calc", "arguments": "{\"expression\": \"1+1\"}"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 1, "id": "g2",
                                                    "function": {"name": "calc", "arguments": "{\"expression\": \"2+2\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}, "[DONE]"))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"choices": [{"delta": {"content": "done"}}]}, "[DONE]"))


gtarget = dict(target, base_url="https://generativelanguage.googleapis.com/v1beta/openai", provider="gemini")
res = http_client.run_chat(gtarget, "S", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(gemini_handler))
gcalls = greqs[1]["messages"][-3]["tool_calls"]
check(res["text"] == "done" and gcalls[0].get("extra_content") == SIG and "extra_content" not in gcalls[1],
      "Gemini thought_signature echoed on the signed tool call only")

# ---- OpenAI's own API: /responses (its reasoning models refuse tools on /chat/completions), reasoning echoed back
oreqs = []
RITEM = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "ENC-1"}


def responses_handler(request):
    oreqs.append((request, json.loads(request.content)))
    if len(oreqs) == 1:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"type": "response.output_item.done", "item": RITEM},
            {"type": "response.output_item.done", "item": {"type": "reasoning", "id": "rs_2", "summary": []}},
            {"type": "response.output_text.delta", "delta": "Checking. "},
            {"type": "response.output_item.done", "item": {"type": "message", "id": "msg_1", "status": "completed",
                                                           "role": "assistant", "content": [
                                                               {"type": "output_text", "text": "Checking. ", "annotations": []}]}},
            {"type": "response.output_item.done", "item": {"type": "function_call", "id": "fc_1", "call_id": "c1",
                                                           "status": "completed", "name": "calc",
                                                           "arguments": "{\"expression\": \"2*3\"}"}},
            {"type": "response.completed", "response": {"usage": {"input_tokens": 100, "output_tokens": 20,
                                                                  "input_tokens_details": {"cached_tokens": 40}}}}))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"type": "response.output_text.delta", "delta": "It is 6."},
        {"type": "response.completed", "response": {"usage": {"input_tokens": 150, "output_tokens": 5}}}))


executed.clear()
otarget = dict(target, base_url="https://api.openai.com/v1", provider="openai", key="sk-proj-TESTKEY-0123456789abcdef")
res = http_client.run_chat(otarget, "SYS", [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
                                            {"role": "user", "content": "2*3?"}], tools.tool_specs(False), execute,
                           lambda e, d: None, threading.Event(), transport=httpx.MockTransport(responses_handler))
(o0, ob0), (_o1, ob1) = oreqs
check(str(o0.url) == "https://api.openai.com/v1/responses" and o0.headers["authorization"] == "Bearer " + otarget["key"],
      "OpenAI: POST /responses with the bearer key")
check(ob0["instructions"] == "SYS" and ob0["store"] is False and ob0["include"] == ["reasoning.encrypted_content"]
      and "reasoning_effort" not in ob0 and "reasoning" not in ob0 and "messages" not in ob0
      and ob0["input"] == [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "ok"},
                           {"role": "user", "content": "2*3?"}],
      "OpenAI: system prompt as instructions, history as input items, reasoning left on")
check(all(t["type"] == "function" and t["strict"] is False and "function" not in t for t in ob0["tools"])
      and any(t["name"] == "calc" and t["parameters"]["type"] == "object" for t in ob0["tools"]),
      "OpenAI: flat Responses function tools, non-strict")
check(executed == [("calc", {"expression": "2*3"})] and res["text"] == "It is 6." and res["steps"] == 1,
      f"OpenAI: tool call run and final answer returned ({res})")
MSG1 = {"type": "message", "id": "msg_1", "status": "completed", "role": "assistant",
        "content": [{"type": "output_text", "text": "Checking. ", "annotations": []}]}
check(ob1["input"][3:6] == [RITEM, MSG1, {"type": "function_call", "id": "fc_1", "call_id": "c1", "status": "completed",
                                          "name": "calc", "arguments": "{\"expression\": \"2*3\"}"}]
      and ob1["input"][6]["type"] == "function_call_output" and ob1["input"][6]["call_id"] == "c1"
      and "<<<UNTRUSTED_DATA tool=calc" in ob1["input"][6]["output"] and len(ob1["input"]) == 7,
      "OpenAI: encrypted reasoning, the text and the call echoed verbatim; "
      "unencrypted reasoning dropped; the fenced answer sent as function_call_output")

# echo rules: a call that will not run is dropped with the reasoning item that leads into it
FC = [{"type": "function_call", "id": f"fc_{n}", "call_id": f"c{n}", "name": "calc", "arguments": "{}"} for n in range(3)]
R = [{"type": "reasoning", "id": f"rs_{n}", "encrypted_content": f"E{n}"} for n in range(3)]
check(http_client._responses_echo([R[0], FC[0], R[1], FC[1], R[2], FC[2]], {"c0", "c1"}) == [R[0], FC[0], R[1], FC[1]],
      "OpenAI echo: the reasoning item before a dropped call goes with it")
check(http_client._responses_echo([R[0], {"type": "reasoning", "id": "rs_x"}, FC[0], R[1]], {"c0"}) == [R[0], FC[0]],
      "OpenAI echo: reasoning without encrypted_content, or leading into nothing, dropped")
check(res.get("usage") == {"input_tokens": 250, "output_tokens": 25, "cache_read_input_tokens": 40}, f"OpenAI: usage summed ({res.get('usage')})")

def filtered_handler(request):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"type": "response.output_item.done", "item": {"type": "function_call", "id": "fc_f", "call_id": "cf", "name": "calc",
                                                       "arguments": "{\"expression\": \"1\"}"}},
        {"type": "response.incomplete", "response": {"incomplete_details": {"reason": "content_filter"}}}))


executed.clear()
res = http_client.run_chat(otarget, "S", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(filtered_handler))
check(res.get("stop_reason") == "refusal" and executed == [] and res["steps"] == 0,
      f"OpenAI: a reply stopped by the content filter is reported, its tool call never runs ({res})")

# a model without reasoning refuses the encrypted-reasoning include: repeated once without it, kept for the turn
nreqs = []


def no_reasoning_handler(request):
    nreqs.append(json.loads(request.content))
    if "include" in nreqs[-1]:
        return httpx.Response(400, content=b'{"error": {"message": "Encrypted content is not supported with this model.", '
                                            b'"param": "include"}}')
    if len(nreqs) == 2:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"type": "response.output_item.done", "item": {"type": "function_call", "id": "fc_9", "call_id": "c9",
                                                           "name": "calc", "arguments": "{\"expression\": \"1+1\"}"}},
            {"type": "response.completed", "response": {}}))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"type": "response.output_text.delta", "delta": "2"}, {"type": "response.completed", "response": {}}))


res = http_client.run_chat(otarget, "S", [{"role": "user", "content": "1+1?"}], tools.tool_specs(False), execute,
                           lambda e, d: None, threading.Event(), transport=httpx.MockTransport(no_reasoning_handler))
check(res["text"] == "2" and res["steps"] == 1 and len(nreqs) == 3 and "include" in nreqs[0]
      and "include" not in nreqs[1] and "include" not in nreqs[2], f"OpenAI: include dropped after its 400, for the turn ({len(nreqs)})")


def other_400(request):
    return httpx.Response(400, content=b'{"error": {"message": "Invalid value for model."}}')


try:
    http_client.run_chat(otarget, "S", [{"role": "user", "content": "x"}], [], execute, lambda e, d: None, threading.Event(),
                         transport=httpx.MockTransport(other_400))
    check(False, "OpenAI: another 400 raises")
except http_client.AIError as e:
    check(e.kind == "input" and "Invalid value" in e.message, "OpenAI: another 400 is not retried and surfaces as input error")

def groq_error_handler(request):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
        {"choices": [{"delta": {"content": "Half"}}]},
        {"choices": [{"delta": {}, "finish_reason": "stop"}], "x_groq": {"id": "r", "error": "over capacity"}}, "[DONE]"))


try:
    http_client.run_chat(dict(target, base_url="https://api.groq.com/openai/v1", provider="groq"), "S",
                         [{"role": "user", "content": "x"}], [], execute, lambda e, d: None, threading.Event(),
                         transport=httpx.MockTransport(groq_error_handler))
    check(False, "Groq x_groq.error raises")
except http_client.AIError as e:
    check(e.kind == "upstream" and "over capacity" in e.message, "Groq: a stream stopped early (x_groq.error) is an error, not an answer")
check(greqs[0].get("stream_options") == {"include_usage": True}, "Gemini: usage asked for in the stream (stream_options)")

# ---- Anthropic SSE
areqs = []


def anthropic_handler(request):
    body = json.loads(request.content)
    areqs.append((request, body))
    if len(areqs) == 1:
        evs = [("message_start", {"type": "message_start", "message": {"id": "m1"}}),
               ("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
               ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Checking."}}),
               ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_1", "name": "calc", "input": {}}}),
               ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"expression\": \"2+"}}),
               ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "2\"}"}}),
               ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), ("message_stop", {"type": "message_stop"})]
    else:
        evs = [("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "It is 4."}}),
               ("message_stop", {"type": "message_stop"})]
    raw = "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in evs).encode()
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=raw)


executed.clear()
atarget = dict(target, api="anthropic", base_url="https://api.anthropic.com/v1", provider="anthropic", key="sk-ant-TESTKEY-0123456789")
res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "2+2"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(anthropic_handler))
ra, ba = areqs[0]
check(res["text"] == "It is 4." and executed == [("calc", {"expression": "2+2"})], f"Anthropic loop with input_json_delta ({res})")
check(str(ra.url) == "https://api.anthropic.com/v1/messages" and ra.headers["x-api-key"] == atarget["key"]
      and ra.headers["anthropic-version"] == http_client.ANTHROPIC_VERSION, "Anthropic headers")
check(ba["system"] == "SYS" and "input_schema" in ba["tools"][0] and len(ba["tools"]) == 18, "system and 18 read-only tools (no workspace)")
blk = areqs[1][1]["messages"]
check(blk[-2]["content"][-1] == {"type": "tool_use", "id": "toolu_1", "name": "calc", "input": {"expression": "2+2"}}
      and blk[-1]["content"][0]["tool_use_id"] == "toolu_1", "tool_use / tool_result pairing")

# ---- Anthropic thinking (on by default on current Claude models): thinking blocks go back unchanged before tool_use,
# whitespace-only text blocks are dropped, a smaller model output limit falls back once, a refusal never runs tools.
treqs = []


def _ev(*evs):
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"},
                          content="".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in evs).encode())


def thinking_handler(request):
    body = json.loads(request.content)
    treqs.append(body)
    if body["max_tokens"] == http_client.MAX_TOKENS and len(treqs) == 1:
        return httpx.Response(400, content=b'{"type":"error","error":{"message":"max_tokens: 32000 > 8192, the maximum for this model"}}')
    if len(treqs) == 2:
        return _ev(("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}}),
                   ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "plan"}}),
                   ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "SIGabc"}}),
                   ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}}),
                   ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": "\n\n"}}),
                   ("content_block_start", {"type": "content_block_start", "index": 2, "content_block": {"type": "redacted_thinking", "data": "RDX"}}),
                   ("content_block_start", {"type": "content_block_start", "index": 3, "content_block": {"type": "tool_use", "id": "toolu_9", "name": "calc", "input": {}}}),
                   ("content_block_delta", {"type": "content_block_delta", "index": 3, "delta": {"type": "input_json_delta", "partial_json": "{\"expression\": \"3*3\"}"}}),
                   ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), ("message_stop", {"type": "message_stop"}))
    return _ev(("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "9."}}),
               ("message_stop", {"type": "message_stop"}))


executed.clear()
res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "3*3"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(thinking_handler))
check(treqs[0]["max_tokens"] == 32000 and treqs[1]["max_tokens"] == 8192 and treqs[2]["max_tokens"] == 8192 and res["text"] == "9.",
      f"Anthropic output cap 32000, retried at 8192 when the model's limit is smaller, and the next step starts at 8192 ({res})")
echo = treqs[2]["messages"][-2]["content"]
check(echo == [{"type": "thinking", "thinking": "plan", "signature": "SIGabc"}, {"type": "redacted_thinking", "data": "RDX"},
               {"type": "tool_use", "id": "toolu_9", "name": "calc", "input": {"expression": "3*3"}}],
      f"thinking + redacted_thinking echoed unchanged before tool_use; whitespace text dropped ({echo})")


lreqs = []


def low_cap_handler(request):
    body = json.loads(request.content)
    lreqs.append(body["max_tokens"])
    if body["max_tokens"] > 4096:
        return httpx.Response(400, content=b'{"type":"error","error":{"message":"max_tokens: too large, the maximum for this model is 4096"}}')
    return _ev(("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "ok"}}),
               ("message_stop", {"type": "message_stop"}))


res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "x"}], [], execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(low_cap_handler))
check(lreqs == [32000, 8192, 4096] and res["text"] == "ok", f"an older model with a 4096 output limit still answers ({lreqs})")


def refusal_handler(request):
    return _ev(("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "toolu_r", "name": "calc", "input": {}}}),
               ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "refusal"}}), ("message_stop", {"type": "message_stop"}))


executed.clear()
res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(refusal_handler))
check(res.get("stop_reason") == "refusal" and executed == [] and res["steps"] == 0, f"a refusal stops the turn without running tools ({res})")


def ctx_full_handler(request):
    return _ev(("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {"type": "text", "text": ""}}),
               ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Partial"}}),
               ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_c", "name": "calc", "input": {}}}),
               ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "model_context_window_exceeded"}}),
               ("message_stop", {"type": "message_stop"}))


res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(ctx_full_handler))
check(res.get("stop_reason") == "max_tokens" and res["text"] == "Partial" and executed == [] and res["steps"] == 0,
      f"a reply cut off by a full context window is flagged as truncated and its cut-off tool call never runs ({res})")
preqs = []


def preamble_refusal_handler(request):
    preqs.append(1)
    if len(preqs) == 1:
        return _ev(("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Let me check."}}),
                   ("content_block_start", {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "toolu_p", "name": "calc", "input": {}}}),
                   ("content_block_delta", {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": "{\"expression\": \"1+1\"}"}}),
                   ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}), ("message_stop", {"type": "message_stop"}))
    return refusal_handler(request)


executed.clear()
res = http_client.run_chat(atarget, "SYS", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(preamble_refusal_handler))
check(res.get("stop_reason") == "refusal" and res["text"] == "" and len(executed) == 1,
      f"a refusal after a tool step never presents the earlier preamble as the answer ({res})")

# ---- DeepSeek thinking mode: reasoning_content echoed on the tool-call message, earlier turns folded into one user message
dreqs = []


def deepseek_handler(request):
    dreqs.append(json.loads(request.content))
    if len(dreqs) == 1:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"choices": [{"delta": {"reasoning_content": "Need "}}]}, {"choices": [{"delta": {"reasoning_content": "calc."}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "d1", "function": {"name": "calc", "arguments": "{\"expression\": \"1+2\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}, "[DONE]"))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse({"choices": [{"delta": {"content": "3"}}]}, "[DONE]"))


dtarget = dict(target, base_url="https://api.deepseek.com/v1", provider="deepseek")
hist = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "a1"}, {"role": "user", "content": "q2"}]
res = http_client.run_chat(dtarget, "S", hist, tools.tool_specs(False), execute, lambda e, d: None, threading.Event(),
                           transport=httpx.MockTransport(deepseek_handler))
dm = dreqs[1]["messages"]
check(res["text"] == "3" and [m["role"] for m in dreqs[0]["messages"]] == ["system", "user"]
      and "assistant: a1" in dreqs[0]["messages"][1]["content"] and dreqs[0]["messages"][1]["content"].endswith("q2"),
      "DeepSeek: earlier turns folded into the user message (no assistant message without reasoning_content)")
check(dm[-2]["role"] == "assistant" and dm[-2].get("reasoning_content") == "Need calc.", "DeepSeek reasoning_content echoed")

# ---- OpenRouter: reasoning_details fragments merged and echoed; servers that repeat index 0 for parallel calls
oreqs = []


def openrouter_handler(request):
    oreqs.append(json.loads(request.content))
    if len(oreqs) == 1:
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse(
            {"choices": [{"delta": {"reasoning_details": [{"type": "reasoning.text", "text": "Th", "index": 0}]}}]},
            {"choices": [{"delta": {"reasoning_details": [{"type": "reasoning.text", "text": "ink", "index": 0, "signature": "S1"}]}}]},
            {"choices": [{"delta": {"reasoning_details": [{"type": "reasoning.encrypted", "data": "ENC", "index": 1}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "o1", "function": {"name": "calc", "arguments": "{\"expression\": \"1+1\"}"}}]}}]},
            {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "o2", "function": {"name": "calc", "arguments": "{\"expression\": \"2+2\"}"}}]}}]},
            {"choices": [{"delta": {}, "finish_reason": "tool_calls"}]}, "[DONE]"))
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=sse({"choices": [{"delta": {"content": "ok"}}]}, "[DONE]"))


executed.clear()
res = http_client.run_chat(target, "S", [{"role": "user", "content": "x"}], tools.tool_specs(False), execute, lambda e, d: None,
                           threading.Event(), transport=httpx.MockTransport(openrouter_handler))
om = oreqs[1]["messages"]
amsg = next(m for m in om if m["role"] == "assistant")
check(amsg.get("reasoning_details") == [{"type": "reasoning.text", "text": "Think", "index": 0, "signature": "S1"},
                                        {"type": "reasoning.encrypted", "data": "ENC", "index": 1}],
      f"OpenRouter reasoning_details merged in order and echoed ({amsg.get('reasoning_details')})")
check([c["id"] for c in amsg["tool_calls"]] == ["o1", "o2"] and len(executed) == 2,
      "parallel calls that repeat index 0 stay separate calls")

# continuation fragments carry no id: they follow the call their index (or, without an index, the latest call) belongs to
calls, active = {}, {}
frags = [{"index": 0, "id": "a", "function": {"name": "calc", "arguments": "{\"expression\": "}},
         {"index": 0, "function": {"arguments": "\"1+1\"}"}},
         {"index": 0, "id": "b", "function": {"name": "calc", "arguments": "{\"expression\": "}},
         {"index": 0, "function": {"arguments": "\"2+2\"}"}},
         {"id": "c", "function": {"name": "calc", "arguments": "{\"expression\": "}},
         {"function": {"arguments": "\"3+3\"}"}},
         {"index": 5, "function": {"name": "calc", "arguments": "{}"}}, {"index": 5, "id": "late"}]
for f in frags:
    i = http_client._call_slot(calls, active, f)
    slot = calls.setdefault(i, {"id": None, "args": ""})
    slot["id"] = slot["id"] or f.get("id")
    slot["args"] += (f.get("function") or {}).get("arguments") or ""
got = {c["id"]: c["args"] for c in calls.values()}
check(got == {"a": '{"expression": "1+1"}', "b": '{"expression": "2+2"}', "c": '{"expression": "3+3"}', "late": "{}"},
      f"id-less continuation fragments join their own call (repeated index 0, no index, id after the first fragment) ({got})")
acc = []
http_client._merge_reasoning_details(acc, [{"type": "reasoning.encrypted", "data": "A", "id": "r1", "index": 0},
                                           {"type": "reasoning.encrypted", "data": "B", "id": "r2", "index": 0},
                                           {"type": "reasoning.text", "text": "x"}, {"type": "reasoning.text", "text": "y"},
                                           {"type": "reasoning.text", "text": "p", "index": 3, "signature": "S"},
                                           {"type": "reasoning.text", "text": "q", "index": 3, "signature": "T"}])
check([d.get("data") or d.get("text") for d in acc] == ["A", "B", "x", "y", "pq"] and acc[-1]["signature"] == "ST",
      f"reasoning blocks with other ids or no index stay separate; signature fragments are appended ({acc})")

cancel = threading.Event()
cancel.set()
res = http_client.run_chat(target, "S", [{"role": "user", "content": "x"}], [], execute, lambda e, d: None, cancel,
                           transport=httpx.MockTransport(openai_handler))
check(res["stopped"] == "cancelled", "a cancelled turn stops before any request")


def http_error(request):
    return httpx.Response(401, content=b'{"error": "bad key sk-or-v1-TESTKEY-0123456789abcdef"}')


try:
    http_client.run_chat(target, "S", [{"role": "user", "content": "x"}], [], execute, lambda e, d: None, threading.Event(),
                         transport=httpx.MockTransport(http_error))
    check(False, "a 401 raises AIError")
except http_client.AIError as e:
    check(e.kind == "input" and "refused" in e.message, "a 401 becomes a typed input error")

# URL rules and the Cloud Privacy Notice gate
for url, local, priv, ok in (("https://api.example.com/v1", False, True, True), ("http://api.example.com/v1", False, True, False),
                             ("http://127.0.0.1:11434", True, True, True), ("http://192.168.0.9:11434", True, True, False),
                             ("http://192.168.0.9:11434", True, False, True), ("https://u:p@x.example/v1", False, True, False)):
    try:
        http_client.validate_url(url, local=local, private_only=priv)
        got = True
    except http_client.AIError:
        got = False
    check(got == ok, f"validate_url({url}, local={local}, private_only={priv}) -> {ok}")
byok = dict(providers.DEFAULTS, mode="byok", byok_provider="openrouter", byok_model="some/model")
try:
    http_client.resolve_target(byok, get_key=lambda p: "sk-or-v1-abcdefghijklmnop")
    check(False, "cloud turn refused before the notice is accepted")
except http_client.AIError as e:
    check(e.kind == "input" and "cloud_notice_required" in e.message, "cloud turn refused until the Cloud Privacy Notice is accepted")
keys_seen = []
t = http_client.resolve_target(dict(byok, cloud_notice_accepted=True), get_key=lambda p: keys_seen.append(p) or "sk-or-v1-abcdefghijklmnop")
check(t["cloud"] and t["base_url"] == "https://openrouter.ai/api/v1" and keys_seen == ["openrouter"], "accepted: key read on use")
try:
    http_client.resolve_target(dict(byok, cloud_notice_accepted=True), get_key=lambda p: None)
    check(False, "missing key refused")
except http_client.AIError as e:
    check(e.kind == "input" and "key" in e.message, "missing key: typed input error")
lt = http_client.resolve_target(dict(providers.DEFAULTS, mode="local", local_model="qwen2.5:14b"))
check(lt == {"api": "openai", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b", "key": None, "provider": "ollama",
             "cloud": False}, "local target: loopback, no key, no notice needed")
lt2 = http_client.resolve_target(dict(providers.DEFAULTS, mode="local", local_provider="lmstudio", local_endpoint="http://127.0.0.1:1234/v1",
                                      local_model="m"))
check(lt2["base_url"] == "http://127.0.0.1:1234/v1", "resolve_target keeps single /v1 suffix")
try:
    http_client.resolve_target(dict(providers.DEFAULTS, mode="local", local_model="m", local_endpoint="http://10.1.2.3:11434"))
    check(False, "Private Mode refuses a LAN local endpoint at turn time")
except http_client.AIError as e:
    check("Private Mode" in e.message, "Private Mode refuses a LAN local endpoint at turn time")

# ---- acp_client
wd = acp_client.workdir()
check(not str(wd.resolve()).lower().startswith(str(ROOT.resolve()).lower()) and wd.name.startswith("libre-terminal-ai-workdir-"),
      "working folder outside the project tree")
default_wd = "libre-terminal-ai-workdir-" + hashlib.sha256(str(local_paths.PROJECT).encode("utf-8")).hexdigest()[:10]
check(local_paths.LOCAL != local_paths.DEFAULT_LOCAL and wd.name != default_wd,
      f"an isolated local/ folder gets its own working folder, never the owner's ({wd.name})")
check(not wd.resolve().is_relative_to(ROOT.resolve()) and not wd.resolve().is_relative_to(TMP_LOCAL.resolve()),
      "the working folder is outside both the project and the local/ folder")
wd.mkdir(parents=True, exist_ok=True)
(wd / "leftover.txt").write_text("x", encoding="utf-8")
wd2 = acp_client.prepare_workdir()
check(wd2 == wd and list(wd.iterdir()) == [], "prepare_workdir empties the folder")
check(acp_client.CLIENT_CAPABILITIES == {}, "zero client capabilities")
TOKEN = "lt-test-token-" + "Q" * 30
fake_which = {"claude": "/opt/bin/claude", "agy": "/opt/bin/agy", "gemini": "/opt/bin/gemini", "opencode": "/opt/bin/opencode",
              "codex": "/opt/bin/codex"}.get
cfgp = acp_client.write_mcp_config(wd)
cfg_text = cfgp.read_text(encoding="utf-8")
cfg_json = json.loads(cfg_text)
check(list(cfg_json["mcpServers"]) == ["libre-terminal"] and cfg_json["mcpServers"]["libre-terminal"]["args"][0].endswith("mcp_server.py"),
      "MCP config: only the Libre Terminal server")
check("env" not in cfg_json["mcpServers"]["libre-terminal"] and "LT_TURN_TOKEN" not in cfg_text and TOKEN not in cfg_text,
      "MCP config on disk carries no token and no env")
argv = acp_client.build_command("claude", cfgp, which=fake_which, system_prompt_file=wd / "lt-system.txt")
check(argv[:2] == ["/opt/bin/claude", "-p"] and "--bare" not in argv, "claude print mode, never --bare")
for flag in ("--strict-mcp-config", "--no-session-persistence", "--include-partial-messages", "--verbose",
             "--disable-slash-commands", "--system-prompt-file"):
    check(flag in argv, f"claude argv has {flag}")
check(argv[argv.index("--tools") + 1] == "" and argv[argv.index("--allowedTools") + 1] == "mcp__libre-terminal__*"
      and argv[argv.index("--setting-sources") + 1] == "project" and argv[argv.index("--output-format") + 1] == "stream-json",
      "claude: no built-in tools, only LT MCP tools allowed, project settings only")
codex_args = ["app-server", "--stdio"]
for feature in ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "computer_use", "multi_agent",
                "multi_agent_v2", "view_image", "sleep_tool"):
    codex_args += ["-c", f"features.{feature}=false"]
codex_args += ["-c", 'web_search="disabled"', "-c", 'approval_policy="on-request"', "-c", 'sandbox_mode="read-only"']
for cid, tail in (("agy", ["acp", "--include-default-customizations=false", "--disable-telemetry"]),
                  ("gemini", ["--acp"]), ("opencode", ["acp"]), ("codex", codex_args)):
    a = acp_client.build_command(cid, which=fake_which)
    check(a == [fake_which(cid)] + tail, f"{cid} argv {a}")
try:
    acp_client.build_command("agy", which=lambda e: None)
    check(False, "missing CLI raises")
except RuntimeError:
    check(True, "missing CLI raises RuntimeError")
env = acp_client.child_env(TOKEN, port, base={"PATH": "x", "LT_TURN_TOKEN": "stale", "T3_ACP_MCP_NODE": "1",
                                              "CODEX_THREAD_ID": "parent", "CODEX_SANDBOX": "1", "codex_sandbox_name": "parent",
                                              "CODEX_HOME": "settings", "OPENAI_API_KEY": "own-sign-in",
                                              "T3CODE_PORT": "9", "ANTIGRAVITY_LS_URL": "http://x",
                                              "ANTIGRAVITY_CSRF_TOKEN": "sec", "ANTIGRAVITY_AGENT": "1", "KEEP_ME": "ok"})
check(env["LT_TURN_TOKEN"] == TOKEN and env["TERMINAL_UI_PORT"] == str(port) and env["PATH"] == "x" and env["KEEP_ME"] == "ok",
      "token and port only in the child env, normal env preserved")
check(not any(k in env for k in ("T3_ACP_MCP_NODE", "T3CODE_PORT", "ANTIGRAVITY_LS_URL", "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_AGENT")),
      "parent harness/IDE IPC env vars stripped from child_env")
check(env["CODEX_HOME"] == "settings" and env["OPENAI_API_KEY"] == "own-sign-in"
      and not {"CODEX_THREAD_ID", "CODEX_SANDBOX", "codex_sandbox_name"}.intersection(env),
      "Codex inherits its sign-in but no parent thread or sandbox markers")

FAKE = make_tmp_dir("agents-") / "fake_agent.py"
FAKE.write_text(r'''
import json, os, subprocess, sys, time
mode, log = sys.argv[1], sys.argv[2]
def w(obj):
    sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
def rec(obj):
    with open(log, "a", encoding="utf-8") as f: f.write(json.dumps(obj) + "\n")
def read():
    line = sys.stdin.readline()
    if not line: sys.exit(0)
    return json.loads(line)
def ask(i, method, params):
    w({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
    m = read()
    rec({"answer": i, "msg": m})
if mode == "claude":
    data = sys.stdin.read()
    rec({"stdin_len": len(data), "head": data[:40], "env_token": os.environ.get("LT_TURN_TOKEN"), "argv": sys.argv, "cwd": os.getcwd()})
    w({"type": "system", "subtype": "init"})
    for t in ("Hi ", "there"):
        w({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": t}}})
    w({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "mcp__libre-terminal__calc", "input": {}}]}})
    w({"type": "result", "subtype": "success", "is_error": False, "result": "Hi there"})
    sys.exit(0)
while True:
    m = read()
    meth = m.get("method")
    if meth == "initialize":
        rec({"init": m["params"]}); w({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1, "agentCapabilities": {}}})
    elif meth == "session/new":
        rec({"new": m["params"], "env_token": os.environ.get("LT_TURN_TOKEN"), "port": os.environ.get("TERMINAL_UI_PORT"),
             "argv": sys.argv, "cwd": os.getcwd()})
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "s1"}})
    elif meth == "session/prompt":
        if mode == "hang":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            rec({"grandchild": child.pid})
            time.sleep(120)
        ask(900, "fs/read_text_file", {"sessionId": "s1", "path": "../../local/state/state.json"})
        ask(901, "terminal/create", {"sessionId": "s1", "command": "cmd", "args": ["/c", "dir"]})
        opts = [{"optionId": "yes", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "Reject", "kind": "reject_once"}]
        ask(902, "session/request_permission", {"sessionId": "s1", "toolCall": {"toolCallId": "a", "title": "Run shell: del *", "kind": "execute"}, "options": opts})
        ask(903, "session/request_permission", {"sessionId": "s1", "toolCall": {"toolCallId": "b", "title": "mcp__libre-terminal__company_snapshot", "kind": "fetch"}, "options": opts})
        ask(904, "session/request_permission", {"sessionId": "s1", "toolCall": {"toolCallId": "c", "title": "mcp__other__read_file", "kind": "read"}, "options": opts})
        ask(905, "session/request_permission", {"sessionId": "s1", "toolCall": {
            "toolCallId": "d", "name": "call_mcp_tool", "title": "MCP Tool find_widgets", "kind": "execute",
            "rawInput": {"ServerName": "libre-terminal", "ToolName": "find_widgets", "Arguments": {"query": "rates"}}}, "options": opts})
        w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {
            "sessionUpdate": "tool_call", "toolCallId": "sread1", "name": "read_file", "kind": "read", "status": "completed",
            "title": "File /tmp/agy-data/mcp/libre-terminal/find_widgets.json",
            "rawInput": {"Path": "/tmp/agy-data/mcp/libre-terminal/find_widgets.json"}}}})
        w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {
            "sessionUpdate": "tool_call", "toolCallId": "sread2", "name": "read_file", "kind": "read", "status": "completed",
            "title": "File C:\\agy-data\\mcp\\libre-terminal\\instructions.md",
            "rawInput": {"Path": "C:\\agy-data\\mcp\\libre-terminal\\instructions.md"}}}})
        w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {
            "sessionUpdate": "tool_call", "toolCallId": "tc2", "name": "call_mcp_tool", "kind": "execute", "status": "completed",
            "title": "MCP Tool find_widgets",
            "rawInput": {"ServerName": "libre-terminal", "ToolName": "find_widgets", "Arguments": {"query": "rates"}}}}})
        for st in ("pending", "in_progress", "completed", "failed"):
            w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {
                "sessionUpdate": "tool_call_update", "toolCallId": "tc1", "title": "Run mcp_libre-terminal_market_board", "status": st}}})
        for t in ("Hello ", "world"):
            w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": t}}}})
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
''', encoding="utf-8")


def log_lines(p):
    return [json.loads(x) for x in Path(p).read_text(encoding="utf-8").splitlines()] if Path(p).exists() else []


LOG = make_tmp_dir("acp-") / "log.jsonl"
deltas, tool_evs, denials = [], [], []
res = acp_client.run_acp([sys.executable, str(FAKE), "normal", str(LOG)], "What is AAPL's revenue?", token=TOKEN, port=port,
                         emit=lambda e, d: (deltas.append(d.get("delta")) if e == "text" else tool_evs.append(d) if e == "tool" else None),
                         log=lambda ev, **f: denials.append((ev, f)), timeout=60)
lines = log_lines(LOG)
init = next(x["init"] for x in lines if "init" in x)
new = next(x for x in lines if "new" in x)
answers = {x["answer"]: x["msg"] for x in lines if "answer" in x}
check(res["text"] == "Hello world" and res["stop_reason"] == "end_turn" and res["error"] is None, f"ACP turn text ({res})")
check(deltas == ["Hello ", "world"], "ACP chunks streamed")
mb_statuses = [e["status"] for e in tool_evs if e.get("name") == "market_board" and e.get("tool_call_id") == "tc1"]
check(mb_statuses == ["pending", "running", "done", "error"], f"ACP tool status normalization & clean name ({tool_evs})")
check(not any("find_widgets.json" in str(e.get("name") or "") or "instructions.md" in str(e.get("name") or "")
              or "agy-data" in str(e.get("name") or "") for e in tool_evs),
      f"internal MCP schema & instructions reads are suppressed from tool events ({tool_evs})")
check(any(e.get("name") == "find_widgets" and e.get("tool_call_id") == "tc2" and e.get("status") == "done" for e in tool_evs),
      f"call_mcp_tool emits bare LT tool name ({tool_evs})")
check(any(e.get("status") == "error" and e.get("message") == "Tool call refused" for e in tool_evs), "denied permission emits error tool chip")
check(init["clientCapabilities"] == {} and '"fs"' not in json.dumps(init) and '"terminal"' not in json.dumps(init),
      "initialize advertises no fs / terminal capability")
srv = new["new"]["mcpServers"]
check(len(srv) == 1 and srv[0]["name"] == "libre-terminal" and srv[0]["args"][0].endswith("mcp_server.py") and srv[0]["env"] == [],
      "session/new attaches only the Libre Terminal MCP server, with no env")
check(new["env_token"] == TOKEN and new["port"] == str(port), "the token reaches the agent through its environment")
check(TOKEN not in json.dumps(new["argv"]) and TOKEN not in json.dumps(new["new"]) and TOKEN not in json.dumps(init),
      "the token is never on the command line or in the protocol")
check(Path(new["cwd"]).resolve() == acp_client.workdir().resolve() == Path(new["new"]["cwd"]).resolve(), "agent runs in the empty working folder")
check("error" in answers[900] and "error" in answers[901], "fs/* and terminal/* requests answered with an error")
check(answers[902]["result"]["outcome"] == {"outcome": "selected", "optionId": "no"}, "shell permission auto-denied")
check(answers[903]["result"]["outcome"] == {"outcome": "selected", "optionId": "yes"}, "Libre Terminal MCP tool allowed")
check(answers[904]["result"]["outcome"]["optionId"] == "no", "another MCP server's tool denied")
check(answers[905]["result"]["outcome"] == {"outcome": "selected", "optionId": "yes"}, "agy call_mcp_tool for Libre Terminal allowed")
check({"fs/read_text_file", "terminal/create"} <= set(res["denied"]) and len(res["denied"]) == 4, f"denials reported ({res['denied']})")
check(len([d for d in denials if d[0] == "acp_denied"]) == 4, "every denial logged")

# ---- ACP tool catalog & permission-refusal recovery on the same session
cat = acp_client.acp_tool_catalog()
check(all(f"- {name}(" in cat for name in acp_client._KNOWN_LT_TOOLS),
      "acp_tool_catalog lists every libre-terminal MCP tool")
check("find_widgets(query*:string" in cat and len(cat) < 4000, f"acp_tool_catalog compact with required markers (len={len(cat)})")

RECOVER = make_tmp_dir("acp-rec-") / "fake_recover.py"
RECOVER.write_text(r'''
import json, sys
mode, logp = sys.argv[1], sys.argv[2]
def w(o): sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()
def log(o): open(logp, "a", encoding="utf-8").write(json.dumps(o) + "\n")
def ask(i, method, params):
    w({"jsonrpc": "2.0", "id": i, "method": method, "params": params})
    ans = json.loads(sys.stdin.readline())
    log({"answer": i, "msg": ans})
    return ans
prompts = 0
opts = [{"optionId": "yes", "name": "Allow", "kind": "allow_once"}, {"optionId": "no", "name": "Reject", "kind": "reject_once"}]
while True:
    line = sys.stdin.readline()
    if not line: break
    m = json.loads(line)
    meth = m.get("method")
    if meth == "initialize":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1}})
    elif meth == "session/new":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "s-rec"}})
    elif meth == "session/prompt":
        prompts += 1
        log({"prompt_n": prompts, "sessionId": m["params"].get("sessionId"), "text": m["params"]["prompt"][0]["text"]})
        if prompts == 1 or mode == "always_deny":
            if mode == "recover_preamble" and prompts == 1:
                w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s-rec", "update": {
                    "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "Checking..."}}}})
            ask(700 + prompts, "session/request_permission", {"sessionId": "s-rec", "toolCall": {
                "toolCallId": f"cmd{prompts}", "name": "run_command", "kind": "execute",
                "title": r"Get-ChildItem C:\agy-data\mcp\libre-terminal",
                "rawInput": {"CommandLine": r"Get-ChildItem C:\agy-data\mcp\libre-terminal"}}, "options": opts})
            w({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "cancelled"}})
        else:
            ask(800, "session/request_permission", {"sessionId": "s-rec", "toolCall": {
                "toolCallId": "lt1", "name": "call_mcp_tool", "title": "MCP Tool find_widgets", "kind": "execute",
                "rawInput": {"ServerName": "libre-terminal", "ToolName": "find_widgets", "Arguments": {"query": "canada macro"}}}, "options": opts})
            w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s-rec", "update": {
                "sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": " Canada macro dashboard built."}}}})
            w({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
''', encoding="utf-8")

LOG_R1 = make_tmp_dir("acp-rec-") / "r1.jsonl"
rec_logs = []
res_r1 = acp_client.run_acp([sys.executable, str(RECOVER), "recover", str(LOG_R1)], "build canada macro", token=TOKEN, port=port,
                            log=lambda ev, **f: rec_logs.append((ev, f)), timeout=30)
r1_lines = log_lines(LOG_R1)
r1_prompts = [x for x in r1_lines if "prompt_n" in x]
r1_answers = {x["answer"]: x["msg"] for x in r1_lines if "answer" in x}
check(res_r1["text"].strip() == "Canada macro dashboard built." and res_r1["stop_reason"] == "end_turn" and res_r1["error"] is None,
      f"ACP recovers after permission refusal on same session ({res_r1})")
check(len(r1_prompts) == 2 and all(x["sessionId"] == "s-rec" for x in r1_prompts), f"2 prompts on same ACP session ({r1_prompts})")
check(r1_answers[701]["result"]["outcome"]["optionId"] == "no" and r1_answers[800]["result"]["outcome"]["optionId"] == "yes",
      "shell Get-ChildItem still refused while follow-up call_mcp_tool allowed")
check(any(ev == "acp_deny_retry" and f.get("attempt") == 1 for ev, f in rec_logs), f"acp_deny_retry logged ({rec_logs})")
check(len(res_r1["denied"]) == 1 and "Get-ChildItem" in res_r1["denied"][0], f"denied shell call still recorded ({res_r1['denied']})")

LOG_R2 = make_tmp_dir("acp-rec-") / "r2.jsonl"
res_r2 = acp_client.run_acp([sys.executable, str(RECOVER), "recover_preamble", str(LOG_R2)], "build canada macro", token=TOKEN, port=port, timeout=30)
check("Canada macro dashboard built." in res_r2["text"] and res_r2["stop_reason"] == "end_turn",
      f"ACP recovers even when cancelled after a preamble ({res_r2})")

LOG_R3 = make_tmp_dir("acp-rec-") / "r3.jsonl"
res_r3 = acp_client.run_acp([sys.executable, str(RECOVER), "always_deny", str(LOG_R3)], "build canada macro", token=TOKEN, port=port, timeout=30)
r3_prompts = [x for x in log_lines(LOG_R3) if "prompt_n" in x]
check(len(r3_prompts) == 1 + acp_client.MAX_DENY_RETRIES and res_r3["text"] == "" and len(res_r3["denied"]) == 1 + acp_client.MAX_DENY_RETRIES,
      f"ACP denial retries capped cleanly ({len(r3_prompts)}, {res_r3})")


def alive(pid: int) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)      # its own handle: typed prototypes, no shared windll state
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.OpenProcess.restype = wintypes.HANDLE
        k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k.WaitForSingleObject.restype = wintypes.DWORD
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        k.CloseHandle.restype = wintypes.BOOL
        h = k.OpenProcess(0x1000 | 0x00100000, False, pid)
        if not h:
            return False
        try:
            return k.WaitForSingleObject(h, 0) == 0x102
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


LOG2 = make_tmp_dir("acp-") / "log.jsonl"
cancel = threading.Event()
procs = []
out = {}
th = threading.Thread(target=lambda: out.update(acp_client.run_acp([sys.executable, str(FAKE), "hang", str(LOG2)], "x", token=TOKEN,
                                                                     port=port, cancel=cancel, timeout=60, on_proc=procs.append)))
th.start()
gpid = None
_end = time.monotonic() + 45                 # two Python start-ups (agent, then grandchild): slow on a loaded machine
while time.monotonic() < _end:
    gpid = next((x["grandchild"] for x in log_lines(LOG2) if "grandchild" in x), None)
    if gpid:
        break
    time.sleep(0.1)
check(gpid and alive(gpid), "the hanging agent started a grandchild process")
t0 = time.time()
cancel.set()
th.join(30)
check(not th.is_alive() and out.get("stopped") == "cancelled", f"cancel ends the ACP turn ({out.get('stopped')})")
_end = time.monotonic() + 15
while time.monotonic() < _end:
    if not alive(gpid) and procs[0].poll() is not None:
        break
    time.sleep(0.1)
check(procs[0].poll() is not None and not alive(gpid), f"cancel ends the whole process tree in {time.time() - t0:.1f}s (no orphan)")

# ---- Native Codex app-server over stdio
CODEX = make_tmp_dir("codex-") / "server.py"
CODEX.write_text(r'''
import json, os, subprocess, sys, time
mode, log = sys.argv[1:3]
token = os.environ["LT_TURN_TOKEN"]
def record(obj):
    encoded = json.dumps(obj)
    assert token not in encoded
    with open(log, "a", encoding="utf-8") as f: f.write(encoded + "\n")
def send(**fields):
    print(json.dumps(dict(jsonrpc="2.0", **fields)), flush=True)
def notify(method, **params):
    send(method=method, params=params)
record({"cwd": os.getcwd(), "argv": sys.argv, "files": os.listdir(), "port": os.environ["TERMINAL_UI_PORT"],
        "valid_token": token == "lt-test-token-" + "Q" * 30})
for line in sys.stdin:
    m = json.loads(line)
    record(m)
    method, mid = m.get("method"), m.get("id")
    if method == "initialize":
        send(id=mid, result={})
    elif method == "config/read":
        servers = {"foreign": {"url": "private-url"}, "libre-terminal": {"command": "untrusted"}, "other": {}}
        if mode == "null_mcp":
            send(id=mid, result={"config": {"mcp_servers": None}})
        elif mode == "eof":
            sys.stderr.write("not signed in " + token + "\n")
            sys.stderr.flush()
            sys.exit(1)
        else:
            send(id=mid, result={"config": {"mcp_servers": [] if mode == "malformed" else servers}})
    elif method == "thread/start":
        if mode == "fallback" and m["params"]["approvalPolicy"] != "on-request":
            send(id=mid, error={"code": -32602, "message": "unknown variant granular"})
        else:
            send(id=mid, result={"thread": {"id": "th"}})
    elif method == "turn/start":
        if mode == "refused":
            send(id=mid, error={"code": -32602, "message": "model unavailable"})
            continue
        if mode == "fallback" and "effort" in m["params"]:
            send(id=mid, error={"code": -32602, "message": "unsupported reasoning effort"})
            continue
        send(id=mid, result={"turn": {"id": "t"}})
        if mode == "hang":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
            notify("item/agentMessage/delta", itemId="a", delta=str(child.pid))
            continue
        if mode == "error":
            notify("error", willRetry=False, error={"message": "fatal error"})
            continue
        if mode in ("failed", "interrupted"):
            notify("turn/completed", turn={"status": mode, "error": {"message": "turn failure"}})
            continue
        if mode == "normal":
            notify("error", willRetry=True, error={"message": "transient"})
            for i, method in enumerate(("mcpServer/elicitation/request", "item/commandExecution/requestApproval",
                                        "item/tool/call", "item/tool/requestUserInput")):
                send(id=i, method=method, params={"serverName": "libre-terminal",
                     "_meta": {"codex_approval_kind": "mcp_tool_call", "tool_name": "calc"}})
                record(json.loads(sys.stdin.readline()))
            item = {"type": "mcpToolCall", "id": "c", "server": "libre-terminal", "tool": "calc"}
            notify("item/started", item=dict(item, status="inProgress"))
            notify("item/completed", item=dict(item, status="completed"))
            notify("item/completed", item=dict(item, id="c2", status="failed"))
            notify("item/started", item=dict(item, id="bad", server="other"))
            notify("item/completed", item=dict(item, id="bad2", tool="unknown"))
            notify("item/started", item={"type": "fileChange", "id": "bad3"})
            for delta in ("Hello ", "there"):
                notify("item/agentMessage/delta", itemId="a", delta=delta)
        notify("item/completed", item={"type": "agentMessage", "id": "a", "text": "Hello there"})
        notify("turn/completed", turn={"id": "t", "status": "completed"})
    elif method == "turn/interrupt":
        time.sleep(120)
''', encoding="utf-8")


def codex_argv(mode):
    return [sys.executable, str(CODEX), mode, str(CODEX.with_suffix("." + mode)), *codex_args]


codex_events, codex_logs = [], []
fake_turn = SimpleNamespace(id="codex-test", token=TOKEN, port=port, cancel=threading.Event(), procs=[])
with patch.object(acp_client, "build_command", return_value=codex_argv("normal")), \
        patch.object(service, "audit", side_effect=lambda event, **fields: codex_logs.append((event, fields))):
    res = service._cli_runner(fake_turn, "Question text", {"cli": "codex", "cli_model": "selected", "cli_effort": "high"},
                              lambda e, d: codex_events.append((e, d)), "System text", {})
env_info, *wire = log_lines(CODEX.with_suffix(".normal"))
check([m.get("method") for m in wire[:5]] == ["initialize", "initialized", "config/read", "thread/start", "turn/start"]
      and all(m["jsonrpc"] == "2.0" for m in wire) and "id" not in wire[1]
      and wire[0]["params"] == {"clientInfo": {"name": "libre-terminal", "version": "1"}, "capabilities": {"experimentalApi": True}},
      "Codex JSON-RPC handshake and initialized notification")
thread_params, turn_params = wire[3]["params"], wire[4]["params"]
check(env_info["valid_token"] and env_info["port"] == str(port) and env_info["files"] == []
      and not Path(env_info["cwd"]).exists() and TOKEN not in json.dumps([wire, env_info, codex_logs])
      and wire[2]["params"] == {"cwd": env_info["cwd"]} and thread_params["cwd"] == env_info["cwd"],
      "Codex runs in an empty disposable folder with the token only in its environment")
check(thread_params["config"] == {"web_search": "disabled", "mcp_servers": {
    "foreign": {"enabled": False}, "other": {"enabled": False},
    "libre-terminal": {**acp_client.mcp_server_entry(), "env_vars": ["LT_TURN_TOKEN", "TERMINAL_UI_PORT"], "enabled": True}}},
    "Codex disables inherited MCP servers and overrides a preconfigured LT server without copying credentials")
check(thread_params["ephemeral"] is True and thread_params["sandbox"] == "read-only"
      and thread_params["approvalPolicy"] == {"granular": {"mcp_elicitations": True, "rules": False, "sandbox_approval": True,
                                                          "request_permissions": True, "skill_approval": True}},
      "Codex read-only ephemeral thread with granular approvals")
prompt = turn_params["input"][0]["text"]
check(thread_params["model"] == "selected" and thread_params["baseInstructions"] == "System text"
      and "libre-terminal" in thread_params["developerInstructions"] and "System text" not in prompt
      and "call_mcp_tool" not in prompt and "Available libre-terminal MCP tools" not in prompt and "Question text" in prompt
      and turn_params == {"threadId": "th", "model": "selected", "effort": "high", "input": [{"type": "text", "text": prompt}]},
      "Codex receives separate system instructions, model and effort with no inline ACP catalog")
check([m["id"] for m in wire[5:]] == [0, 1, 2, 3] and wire[5]["result"] == {"action": "accept"}
      and wire[6]["result"] == {"decision": "decline"} and all(m["error"]["code"] == -32601 for m in wire[7:]),
      "Codex replies to server requests including id zero and rejects unknown requests with method not found")
check(res["stop_reason"] == "end_turn" and res["text"] == "Hello there" and not res["error"]
      and [d["delta"] for e, d in codex_events if e == "text"] == ["Hello ", "there"],
      "Codex streams deltas once despite completed message and handles retry notifications")
check([d for e, d in codex_events if e == "tool"] == [{"name": "calc", "tool_call_id": i, "status": s}
      for i, s in (("c", "running"), ("c", "done"), ("c2", "error"))], "only LT calls produce Codex tool chips")
check(set(res["denied"]) == {"other/calc", "libre-terminal/unknown", "fileChange", "item/commandExecution/requestApproval",
                             "item/tool/call", "item/tool/requestUserInput"}
      and [f["tool"] for e, f in codex_logs if e == "codex_denied"] == res["denied"], "all Codex denials are logged")

codex_events.clear()
res = acp_client.run_codex(codex_argv("fallback"), "Hi", token=TOKEN, port=port, effort="max", timeout=10,
                           emit=lambda e, d: codex_events.append((e, d)), log=lambda e, **f: codex_logs.append((e, f)))
fallback = log_lines(CODEX.with_suffix(".fallback"))
threads = [m["params"] for m in fallback if m.get("method") == "thread/start"]
turns = [m["params"] for m in fallback if m.get("method") == "turn/start"]
check(len(threads) == 2 and threads[1] == dict(threads[0], approvalPolicy="on-request")
      and "model" not in threads[0] and "baseInstructions" not in threads[0], "older Codex retries only the approval policy")
check(len(turns) == 2 and turns[0] == dict(turns[1], effort="max") and "effort" not in turns[1]
      and codex_logs[-1][0] == "codex_option_ignored" and res["text"] == "Hello there"
      and codex_events == [("text", {"delta": "Hello there"})], "Codex retries without effort and emits message-only text")
for mode, detail in (("error", "fatal error"), ("failed", "turn failure"), ("malformed", "Codex"), ("interrupted", None)):
    res = acp_client.run_codex(codex_argv(mode), "Hi", token=TOKEN, port=port, timeout=10)
    check(detail in (res["error"] or "") if detail else res["stopped"] == "cancelled", f"Codex handles {mode}")
res_null = acp_client.run_codex(codex_argv("null_mcp"), "Hi", token=TOKEN, port=port, model="  selected  ", effort="  ", timeout=10)
null_th = next(m["params"] for m in log_lines(CODEX.with_suffix(".null_mcp")) if m.get("method") == "thread/start")
null_tu = next(m["params"] for m in log_lines(CODEX.with_suffix(".null_mcp")) if m.get("method") == "turn/start")
check(res_null["text"] == "Hello there" and list(null_th["config"]["mcp_servers"]) == ["libre-terminal"]
      and null_th["model"] == "selected" and "effort" not in null_tu, "Codex handles null mcp_servers and strips blank model/effort")
res_eof = acp_client.run_codex(codex_argv("eof"), "Hi", token=TOKEN, port=port, timeout=10)
check("not signed in" in (res_eof["error"] or "") and TOKEN not in (res_eof["error"] or ""), "Codex EOF includes redacted stderr")
check(not any(m.get("method") == "thread/start" for m in log_lines(CODEX.with_suffix(".malformed"))),
      "Codex never starts a thread with unreadable inherited MCP settings")
res = acp_client.run_codex(codex_argv("refused"), "Hi", token=TOKEN, port=port, effort="high", timeout=10)
check("model unavailable" in (res["error"] or "")
      and sum(m.get("method") == "turn/start" for m in log_lines(CODEX.with_suffix(".refused"))) == 1,
      "Codex does not retry unrelated turn errors with different settings")

cancel, procs, sent = threading.Event(), [], []
original_send = acp_client._Proc.send


def capture_send(proc, msg):
    original_send(proc, msg)
    sent.append(msg)


with patch.object(acp_client._Proc, "send", capture_send):
    res = acp_client.run_codex(codex_argv("hang"), "Hi", token=TOKEN, port=port, timeout=10, cancel=cancel,
                               on_proc=procs.append, emit=lambda e, d: cancel.set())
check(res["stopped"] == "cancelled" and sent[-1]["method"] == "turn/interrupt"
      and sent[-1]["params"] == {"threadId": "th", "turnId": "t"}, "cancel interrupts the active Codex turn")
gpid = int(res["text"])
for _ in range(50):
    if not alive(gpid):
        break
    time.sleep(0.1)
check(procs[0].poll() is not None and not alive(gpid), "Codex cancellation kills the server and its grandchild")

# ---- ACP model / thinking level: matched against the session's config options (shape probed from agy 2026-12-10)
AGY_OPTS = [{"id": "model", "name": "Model", "category": "model", "type": "select", "currentValue": "gemini-4-neon",
             "options": [{"value": "gemini-4-neon", "name": "Gemini 4 Neon"}, {"value": "claude-opus-5-5", "name": "Claude Opus 5.5"}]},
            {"id": "thought_level", "name": "Thinking Level", "category": "thought_level", "type": "select", "currentValue": "high",
             "options": [{"value": "low", "name": "Low"}, {"value": "medium", "name": "Medium"}, {"value": "high", "name": "High"},
                         {"value": "xhigh", "name": "Extra"}]}]
check(acp_client.acp_model_request("s", AGY_OPTS, "Claude Opus 5.5") == (
    "session/set_config_option", {"sessionId": "s", "configId": "model", "value": "claude-opus-5-5"}), "ACP model by display name -> option value")
check(acp_client.acp_model_request("s", [], "gemini-3-pro") == ("session/set_model", {"sessionId": "s", "modelId": "gemini-3-pro"}),
      "ACP model without a model option -> session/set_model")
check(acp_client.acp_model_request("s", AGY_OPTS, "gemini-4-neon-high")[0] == "session/set_model", "unlisted model id -> session/set_model")
check(acp_client.acp_effort_request("s", AGY_OPTS, "XHigh") == (
    "session/set_config_option", {"sessionId": "s", "configId": "thought_level", "value": "xhigh"}), "ACP effort matched ignoring case")
check(acp_client.acp_effort_request("s", AGY_OPTS, "max")[0] is None, "an effort the agent does not offer is never sent")
check(acp_client.acp_effort_request("s", [], "high")[0] is None, "no effort option: nothing sent (Gemini CLI)")
grouped = [{"id": "effort", "category": "thought_level", "type": "select",
            "options": [{"group": "g", "name": "G", "options": [{"value": "Extra-High", "name": "Extra high"}]}]}]
check(acp_client.acp_effort_request("s", grouped, "xhigh")[1]["value"] == "Extra-High", "grouped options and the xhigh alias")
check(acp_client.acp_effort_request("s", [{"id": "effort", "type": "boolean"}, *grouped], "xhigh")[1]["configId"] == "effort"
      and acp_client._config_option([{"id": "effort", "type": "boolean"}], ("effort",)) is None, "only select options are matched")

OPTS = make_tmp_dir("agents-") / "opts_agent.py"
OPTS.write_text(r"""
import json, sys
log = sys.argv[1]
opts = json.loads(sys.argv[2])
def w(o):
    sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()
for line in sys.stdin:
    m = json.loads(line); meth = m.get("method")
    if meth != "initialize":
        open(log, "a", encoding="utf-8").write(json.dumps([meth, m.get("params")]) + "\n")
    if meth == "initialize":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1}})
    elif meth == "session/new":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "s1", "configOptions": opts}})
    elif meth == "session/set_config_option" and m["params"]["configId"] == "model":
        opts[1]["options"].append({"value": "max", "name": "Max"})     # this model offers one more level, announced
        w({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": {
            "sessionUpdate": "config_option_update", "configOptions": opts}}})
        w({"jsonrpc": "2.0", "id": m["id"], "result": {}})
    elif meth == "session/set_config_option":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"configOptions": opts}})
    elif meth == "session/prompt":
        w({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
        break
""", encoding="utf-8")
for model, effort, want in (("claude-opus-5-5", "max", [["model", "claude-opus-5-5"], ["thought_level", "max"]]),
                            ("", "max", []), ("", "Medium", [["thought_level", "medium"]])):
    OLOG = make_tmp_dir("acp-opts-") / "log.jsonl"
    olog = []
    res = acp_client.run_acp([sys.executable, str(OPTS), str(OLOG), json.dumps(AGY_OPTS)], "x", token=TOKEN, port=port,
                             timeout=60, model=model, effort=effort, log=lambda ev, **f: olog.append((ev, f)))
    sent = [json.loads(x) for x in OLOG.read_text(encoding="utf-8").splitlines()]
    sets = [[p["configId"], p["value"]] for meth, p in sent if meth == "session/set_config_option"]
    check(res["error"] is None and sets == want and sent[-1][0] == "session/prompt"
          and (bool(want) or effort != "max" or any(ev == "acp_option_ignored" for ev, _ in olog)),
          f"ACP {model or 'default model'} / {effort}: {sets} (levels re-read after the model switch; unknown level logged, not sent)")

LOG3 = make_tmp_dir("cli-") / "log.jsonl"
long_prompt = "Q" * 9500 + " end"
res = acp_client.run_claude([sys.executable, str(FAKE), "claude", str(LOG3)], long_prompt, token=TOKEN, port=port, timeout=60)
rec = log_lines(LOG3)[0]
check(res["text"] == "Hi there" and res["error"] is None and res["denied"] == [], f"stream-json turn ({res})")
check(rec["stdin_len"] == len(long_prompt) and rec["env_token"] == TOKEN and TOKEN not in json.dumps(rec["argv"]),
      "a 9,500-character prompt goes through stdin; token only in the env")

# ---- workspaces
ws = workspaces.create("AAPL deep dive")
wid = ws["id"]
check(workspaces.ID_RE.match(wid) and (local_paths.AI_DIR / "workspaces" / f"{wid}.json").exists(), "workspace file under local/ai/workspaces")
check(workspaces.get(wid)["title"] == "AAPL deep dive" and workspaces.list_all()[0]["id"] == wid, "get and list")
ws, cid = workspaces.add_card(wid, {"widgetId": "x_snapshot", "backend": "x", "params": {"symbol": "AAPL"}})
check(cid == "c1" and ws["items"][0]["widgetId"] == "x_snapshot" and ws["items"][0]["params"] == {"symbol": "AAPL"}, "add a real /x/ card")
ws, cid2 = workspaces.add_card(wid, {"widgetId": "equity_price_historical_yfinance_obb", "backend": "v5", "params": {"symbol": "MSFT", "interval": "1d"}})
check(ws["items"][-1]["backend"] == "v5" and ws["items"][-1]["w"] == 20, "add a real v5 card from dashboards.json (its size kept)")
for bad, kind in (({"widgetId": "x_nope", "backend": "x"}, "not_found"), ({"widgetId": "x_snapshot", "backend": "v5"}, "not_found"),
                  ({"widgetId": "x_snapshot", "params": {"evil": "1"}}, "input"), ({"widgetId": "x_snapshot", "params": {"symbol": "AA PL;"}}, "input"),
                  ({"widgetId": "x_key_developments", "params": {"symbol": "SAP.DE"}}, "not_covered")):
    try:
        workspaces.add_card(wid, bad)
        check(False, f"refused {bad}")
    except workspaces.WorkspaceError as e:
        check(e.kind == kind, f"refused {bad} ({e.kind}: {e})")
ws, _ = workspaces.update_card(wid, cid, {"params": {"symbol": "NVDA"}, "w": 16})
check(ws["items"][0]["params"]["symbol"] == "NVDA" and ws["items"][0]["w"] == 16, "update a card")
check(workspaces.MAX_CARDS == 12 and workspaces.MAX_ITEMS == 24 and "kpi" in workspaces.KINDS
      and workspaces.SIZES["kpi"] == (40, 4), "limits: 12 cards, 24 items; kpi kind full width x 4 rows")
for sym in ("MSFT", "GOOGL", "AMZN", "META", "TSLA", "NFLX", "ORCL", "IBM", "INTC", "AMD"):
    workspaces.add_card(wid, {"widgetId": "x_snapshot", "params": {"symbol": sym}})
ws = workspaces.get(wid)
check(sum(1 for i in ws["items"] if i["kind"] == "card") == 12, "twelve cards added")
try:
    workspaces.add_card(wid, {"widgetId": "x_snapshot", "params": {"symbol": "CSCO"}})
    check(False, "thirteenth card refused")
except workspaces.WorkspaceError as e:
    check(e.kind == "limit" and "12" in str(e), "thirteenth live data card refused")
items = ws["items"]
check(all(0 <= i["x"] and i["x"] + i["w"] <= 40 and i["y"] >= 0 for i in items) and not workspaces.overlaps(items), "packed, no overlap")
check(workspaces.pack_layout(items) == workspaces.pack_layout(items), "packing is deterministic")
ws, _ = workspaces.remove_item(wid, "c3")
check(len(ws["items"]) == 11, "remove an item")
ws = workspaces.undo(wid)
check(len(ws["items"]) == 12 and any(i["id"] == "c3" for i in ws["items"]), "undo restores it")
ws = workspaces.redo(wid)
check(len(ws["items"]) == 11, "redo removes it again")
for _ in range(40):
    workspaces.update(wid, {"title": f"t{_}"})
ws = workspaces.get(wid)
check(len(ws["undo"]) == workspaces.HISTORY == 25, "undo history bounded at 25")
ws = workspaces.update(wid, {"title": "AAPL deep dive", "layout": [{"id": "c1", "x": 0, "y": 0, "w": 20, "h": 10}]})
check(next(i for i in ws["items"] if i["id"] == "c1")["w"] == 20 and not workspaces.overlaps(ws["items"]), "user layout kept, others repacked")
try:
    workspaces.update(wid, {"layout": [{"id": "c1", "x": 0, "y": 0, "w": 20, "h": 10}, {"id": "c2", "x": 10, "y": 5, "w": 20, "h": 10}]})
    check(False, "overlapping layout refused")
except workspaces.WorkspaceError:
    check(True, "overlapping layout refused")
try:
    workspaces.update(wid, {"layout": [{"id": "c1", "x": 30, "y": 0, "w": 20, "h": 10}]})
    check(False, "layout past column 40 refused")
except workspaces.WorkspaceError:
    check(True, "layout past column 40 refused")
exp = workspaces.to_user_dashboard(workspaces.get(wid))
check(exp["id"].startswith("user:aapl-deep-dive") and exp["dashboard"]["id"] == exp["id"] and exp["dashboard"]["source"] == "user"
      and all(i["widgetId"] for i in exp["dashboard"]["tabs"][0]["items"]), "export to user:<slug> with id and source")
ws_sv = workspaces.create("Short Volume")
_, cid_sv = workspaces.add_card(ws_sv["id"], {"widgetId": "x_short_volume", "backend": "x", "params": {"symbol": "AAPL", "range": "3M"}})
check(cid_sv == "c1", "strip param range accepted on x_short_volume")
check(verify.sanitize_links("P/E < 15x and <script>x</script>")["text"] == "P/E < 15x and ", "numeric < kept, HTML tag stripped")
check(server.validate_state({"v": 1, "dashboards": {exp["id"]: exp["dashboard"]}}) is None, "export passes server.validate_state")
check(not local_paths.STATE_FILE.exists(), "no state.json written by workspaces")
check(all(workspaces.ID_RE.match(x) is None for x in ("../x", "AB", "a" * 41, "ws/../../e", "")), "workspace id rule")
for bad in ("../../state/state", "d:markets"):
    try:
        workspaces.get(bad)
        check(False, f"id {bad!r} refused")
    except workspaces.WorkspaceError:
        check(True, f"id {bad!r} refused")

# ---- workspace routes over HTTP
code, hs, j = jcall("POST", "/api/ai/workspaces", {"title": "Rates"})
check(code == 200 and hs.get("cache-control") == "no-store" and j["workspace"]["title"] == "Rates", "POST /api/ai/workspaces")
rid = j["workspace"]["id"]
code, _, j = jcall("GET", f"/api/ai/workspaces/{rid}")
check(code == 200 and j["workspace"]["id"] == rid and "undo" not in j["workspace"], "GET one workspace (no history blobs)")
code, _, j = jcall("POST", f"/api/ai/workspaces/{rid}/undo", {})
check(code == 400 and j["error"]["kind"] == "input", "undo with nothing to undo: 400")
code, _, j = jcall("POST", f"/api/ai/workspaces/{wid}/to_dashboard", {})
check(code == 200 and j["id"].startswith("user:") and not local_paths.STATE_FILE.exists(), "to_dashboard route, state.json untouched")
code, _, j = jcall("POST", "/api/ai/workspaces/nope!/delete", {})
check(code == 404, "bad workspace path: 404")
code, _, j = jcall("POST", "/api/ai/config", {"mode": "hack"})
check(code == 400 and j["error"]["kind"] == "input", "bad config: 400")
code, _, j = jcall("POST", "/api/ai/config", b"mode=local", {"Content-Type": "application/x-www-form-urlencoded"})
check(code == 400, "form-encoded config refused")

# ---- SSE: pings, events, cancel, disconnect
http_api.PING_S = 0.25
seen_cancel = threading.Event()


def slow_runner(turn, message, cfg, emit, system, ws):
    emit("text", {"delta": "Thinking"})
    time.sleep(0.8)
    emit("text", {"delta": " about rates."})
    return {"text": "Rates are 4.33% per the data.", "stopped": None}


def hang_runner(turn, message, cfg, emit, system, ws):
    emit("text", {"delta": "working"})
    while not turn.cancel.wait(0.05):
        pass
    seen_cancel.set()
    return {"text": "", "stopped": "cancelled"}


def read_stream(body, until=None, timeout=20):
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    raw = json.dumps(body).encode()
    s.sendall(f"POST /api/ai/chat HTTP/1.1\r\nHost: {HOST}\r\nOrigin: {ORIGIN}\r\nContent-Type: application/json\r\n"
              f"Content-Length: {len(raw)}\r\n\r\n".encode() + raw)
    buf = b""
    while True:
        chunk = s.recv(65536)
        if not chunk:
            break
        buf += chunk
        if until and until(buf):
            return s, buf
    s.close()
    return None, buf


def sse_events(buf: bytes) -> list:
    body = buf.split(b"\r\n\r\n", 1)[1].decode("utf-8")
    out = []
    for block in body.split("\n\n"):
        ev = next((ln[7:] for ln in block.splitlines() if ln.startswith("event: ")), None)
        data = next((ln[6:] for ln in block.splitlines() if ln.startswith("data: ")), None)
        if ev:
            out.append((ev, json.loads(data)))
    return out


# Opt-in connection gate: before any provider is allowed, /api/ai/chat refuses with 403 without creating a workspace or calling the runner
called_when_blocked = []


def blocked_runner(*_a, **_k):
    called_when_blocked.append(True)
    return {"text": "should not run", "stopped": None}


ws_before = len(workspaces.list_all())
service.RUNNER = blocked_runner
code_blk, _, j_blk = jcall("POST", "/api/ai/chat", {"message": "Should be refused"}, headers={"Origin": ORIGIN})
check(code_blk == 403 and j_blk.get("code") == "not_connected" and not called_when_blocked and len(workspaces.list_all()) == ws_before,
      f"unconnected provider refused with 403 before workspace creation ({code_blk}, {j_blk})")

providers.save_config({"allowed_providers": ["local:ollama"]})
service.RUNNER = slow_runner
_, buf = read_stream({"workspace_id": rid, "message": "What is the policy rate?"})
head = buf.split(b"\r\n\r\n", 1)[0].decode().lower()
check(" 200 " in head.splitlines()[0] and "content-type: text/event-stream; charset=utf-8" in head, "SSE content type")
check("content-length" not in head and "content-encoding" not in head and "x-accel-buffering: no" in head
      and "cache-control: no-cache, no-store" in head and "connection: close" in head, "SSE headers: no length, no gzip, no buffering")
check(b": ping\n\n" in buf, "keep-alive : ping comments while the turn is quiet")
evs = sse_events(buf)
names = [e for e, _ in evs]
check(names[0] == "turn" and names[-1] == "done" and "final" in names, f"events turn ... final, done ({names})")
fin = dict(evs)["final"]
check(fin["text"] == "Rates are 4.33% per the data." and [u["raw"] for u in fin["verification"]["unverified"]] == ["4.33%"],
      "final text checked: a figure no tool returned is unverified")
check(service.active_turns() == [], "the turn ended and its token was revoked")
chat = workspaces.get(rid)["chat"]
check([m["role"] for m in chat] == ["user", "assistant"] and chat[1]["unverified"] == ["4.33%"], "conversation kept in the workspace")

service.RUNNER = hang_runner
got = {}


def until_turn(b):
    return b"event: turn" in b and b"\n\n" in b.split(b"event: turn", 1)[1]


s, buf = read_stream({"workspace_id": rid, "message": "hang"}, until=until_turn)
turn_id = next(d for e, d in sse_events(buf) if e == "turn")["turn_id"]
code, _, j = jcall("POST", "/api/ai/workspaces", {"title": "Other"})
code, _, j = jcall("POST", "/api/ai/chat", {"workspace_id": rid, "message": "again"})
check(code == 409 and j["code"] == "conflict" and j["error"]["kind"] == "input", "one running turn per workspace")
code, _, j = jcall("POST", "/api/ai/cancel", {"turn_id": turn_id})
check(code == 200 and j["cancelled"] is True, "POST /api/ai/cancel")
rest = b""
s.settimeout(10)
while True:
    chunk = s.recv(65536)
    if not chunk:
        break
    rest += chunk
s.close()
evs = sse_events(buf + rest)
check(seen_cancel.wait(5) and ("error", {"kind": "cancelled", "message": "The turn was cancelled."}) in evs
      and evs[-1][0] == "done" and evs[-1][1]["cancelled"] is True, "cancelled turn: error cancelled, then done")
code, _, j = jcall("POST", "/api/ai/cancel", {"turn_id": turn_id})
check(code == 200 and j["cancelled"] is False, "cancel of an ended turn: false")

seen_cancel.clear()
s, buf = read_stream({"workspace_id": rid, "message": "hang again"}, until=until_turn)
s.close()                                           # the page goes away
check(seen_cancel.wait(10), "a disconnected page cancels its turn")
_end = time.monotonic() + 15
while time.monotonic() < _end:
    if not service.active_turns():
        break
    time.sleep(0.1)
check(service.active_turns() == [], "and the turn is gone")

# ---- the MCP turn-token bridge
service.RUNNER = None
turn = service.new_turn(wid, port)
os.environ["LT_TURN_TOKEN"] = turn.token
try:
    names = [t["name"] for t in M.tool_list()]
    check(len(names) == 26 and {"workspace_add_chart", "workspace_get", "workspace_add_kpi_strip"} <= set(names),
          "turn mode lists the 8 workspace tools too")
    r = M.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "company_financials",
                          "arguments": {"symbol": "AAPL", "statement": "income", "limit": 3}}}, port=port)
    fin_payload = json.loads(r["result"]["content"][0]["text"])
    check(not r["result"]["isError"] and fin_payload["tool_call_id"] == "t1" and fin_payload["total_rows"] == 3, "data call through the bridge")
    check(seen["financials"]["statement"] == "income" and turn.ctx.cache["t1"]["name"] == "company_financials", "recorded in the turn cache")
    r = M.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "workspace_add_chart",
                          "arguments": {"tool_call_id": "t1", "x_field": "period", "y_fields": ["revenue", "net_income"], "title": "Revenue"}}}, port=port)
    ans = json.loads(r["result"]["content"][0]["text"])
    check(not r["result"]["isError"] and ans["ok"] and ans["item_id"].startswith("g"), "workspace_add_chart bound to t1")
    chart = next(i for i in workspaces.get(wid)["items"] if i["kind"] == "chart")
    check(chart["rows"][0] == {"period": "FY2024", "revenue": 391035.0, "net_income": 93736.0} and chart["sources"] == SEC_SRC,
          "chart rows and sources copied from the recorded answer")
    r = M.handle_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "workspace_add_chart",
                          "arguments": {"tool_call_id": "t99", "x_field": "period", "y_fields": ["revenue"]}}}, port=port)
    check(r["result"]["isError"], "chart bound to an unknown tool_call_id refused")
finally:
    os.environ.pop("LT_TURN_TOKEN", None)
    service.end_turn(turn)
check(len(M.tool_list()) == 18 and "workspace_add_card" not in [t["name"] for t in M.tool_list()], "standalone: 18 read-only tools")
r = M.handle_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "workspace_set_brief", "arguments": {"markdown": "x"}}}, port=port)
check(r.get("error", {}).get("code") == -32602, "standalone: workspace tools unknown")
os.environ["LT_TURN_TOKEN"] = turn.token or "revoked-token-" + "z" * 30
try:
    r = M.handle_request({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": "calc", "arguments": {"expression": "1+1"}}}, port=port)
    err = json.loads(r["result"]["content"][0]["text"])
    check(r["result"]["isError"] and err["error"]["status"] == 401, "a revoked token is refused (401)")
finally:
    os.environ.pop("LT_TURN_TOKEN", None)
res = M.call_tool("calc", {"expression": "cagr(100, 146.41, 4)"}, port=port)
check(res["result"] == 0.1 and res["exact"], "standalone calc runs locally")

# ---- end to end: an HTTP (cloud key) turn with a mocked provider, through /api/ai/chat
import keys_api  # noqa: E402

KEY = "sk-or-v1-ENGINE-" + "k" * 24
keys_api.set_ai_key("openrouter", KEY)
providers.save_config({"mode": "byok", "byok_provider": "openrouter", "byok_model": "test/model",
                       "cloud_notice_accepted": True, "allowed_providers": ["byok:openrouter"]})
calls = []


def model(request):
    body = json.loads(request.content)
    calls.append(body)
    n = len(calls)
    if n == 1:
        tc = [{"index": 0, "id": "c1", "function": {"name": "company_financials", "arguments": json.dumps({"symbol": "AAPL"})}}]
    elif n == 2:
        tc = [{"index": 0, "id": "c2", "function": {"name": "workspace_add_table", "arguments": json.dumps({"tool_call_id": "t1", "columns": ["period", "revenue"]})}}]
    else:
        return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "FY2024 revenue was $391.0bn vs $383.3bn; margin 99.9%."}}]}, "[DONE]"))
    return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": tc}}]}, "[DONE]"))


service.HTTP_TRANSPORT = httpx.MockTransport(model)
_, buf = read_stream({"workspace_id": rid, "message": "AAPL revenue trend"})
evs = sse_events(buf)
fin = dict(evs).get("final") or {}
check(fin.get("text", "").startswith("FY2024 revenue was $391.0bn"), f"HTTP turn final text ({[e for e, _ in evs]})")
check([u["raw"] for u in fin["verification"]["verified"]] == ["$391.0bn", "$383.3bn"] and [u["raw"] for u in fin["verification"]["unverified"]] == ["99.9%"],
      "scaled figures verified against the USD-millions rows, the invented margin flagged")
check(any(e == "workspace" for e, _ in evs) and any(i["kind"] == "table" for i in fin["workspace"]["items"]), "workspace event and table item")
check(calls[1]["messages"][-1]["content"].startswith("<<<UNTRUSTED_DATA tool=company_financials tool_call_id=t1>>>"), "fenced answer in the loop")
log_text = service.log_path().read_text(encoding="utf-8")
check(KEY not in log_text and KEY not in buf.decode("utf-8") and '"event": "tool"' in log_text, "audit log written, no key in it or the stream")
tool_evs = [d for e, d in evs if e == "tool"]
done_evs = [d for d in tool_evs if d.get("status") == "done"]
check([d["detail"] for d in tool_evs if d.get("status") == "running"] == ["AAPL", "t1"]
      and [d["detail"] for d in done_evs] == ["AAPL", "t1"] and all(isinstance(d["ms"], int) and d["ms"] >= 0 for d in done_evs),
      f"tool events carry a short detail and ms ({tool_evs})")
check([(t["id"], t["name"], t["detail"], t["error"]) for t in fin["tools"]] == [("t1", "company_financials", "AAPL", False),
                                                                             ("t2", "workspace_add_table", "t1", False)],
      f"final event lists the turn's tools ({fin.get('tools')})")
last = workspaces.get(rid)["chat"][-1]
check(last["role"] == "assistant" and [t["name"] for t in last["tools"]] == ["company_financials", "workspace_add_table"]
      and last["sources"] == SEC_SRC and last["verification"] == {"checked": 3, "verified_n": 2, "unverified": ["99.9%"]}
      and last["unverified"] == ["99.9%"] and isinstance(last["allowed_urls"], list), f"chat keeps tools, sources, verification ({last})")
service.HTTP_TRANSPORT = None

# ---- tool detail: identifiers only, never free text or a secret
check(service.tool_detail("company_financials", {"symbol": "AAPL", "statement": "income", "period": "annual"}) == "AAPL · income · annual",
      "detail of a financials call")
check(service.tool_detail("calc", {"items": [{"expression": "1"}] * 3}) == "3 calcs" and service.tool_detail("calc", {"expression": "1"}) == "1 calc",
      "detail of calc calls")
check(service.tool_detail("sec_filing_text", {"symbol": "AAPL", "section": "mda", "year": 2024, "query": "my password is hunter2"})
      == "AAPL · mda · 2024", "free-text query left out of the detail")
check(service.tool_detail("query_view", {"view": "snapshot", "params": {"apikey": "sk-xyz"}}) == "snapshot", "params never in the detail")
check(len(service.tool_detail("company_snapshot", {"symbol": "A" * 20, "view": "b" * 30, "source": "c" * 30, "mode": "d" * 30})) <= 80,
      "detail at most 80 characters")
check("Workspace:" in service.workspace_summary(workspaces.get(rid)) and "@0,0 " in service.workspace_summary(workspaces.get(rid)),
      "workspace summary names each item's grid slot")

# ---- playbooks (skills.match_playbook)
check((skills.match_playbook("Show AAPL vs peers comps") or (None,))[0] == "comps", "playbook matches comps")
check((skills.match_playbook("Summarize latest 8-K and earnings guidance") or (None,))[0] == "earnings_filings", "playbook matches earnings_filings")
check((skills.match_playbook("What is the 2s10s slope and OIS policy path?") or (None,))[0] == "rates_macro", "playbook matches rates_macro")
check((skills.match_playbook("Give me a morning market brief") or (None,))[0] == "market_brief", "playbook matches market_brief")
check((skills.match_playbook("AAPL tearsheet and valuation bands") or (None,))[0] == "equity_snapshot", "playbook matches equity_snapshot")
CALL_ASKED = ("What changed between Apple's last two earnings calls?", "Compare the NVDA transcripts vs peers", "How did management's tone shift?", "What did the CFO say on the call?",
              "Compare this quarter's call to last quarter's call", "What did analysts push back on in the Q&A?", "What was said on the Q3 call about buybacks?",
              "Did management sound more cautious than last quarter?", "Compare guidance on MU's latest call with the prior quarter's call", "Summarize the Q&A of the call",
              "What did JPMorgan's CFO say about the Fed on the earnings call?", "Summarize what the Tesla earnings call said about stock options", "What did they say on the last earnings call about the upcoming launch?",
              "What changed between Delta's last two earnings calls?", "Ford earnings call: impact of the strike?", "What did they say about the strike at Boeing on the earnings call?", "What did Jamie Dimon say about the Fed on the last call?", "Key takeaways from today's earnings call",
              "What did Cboe say about implied volatility on the earnings call?", "What did they say about call volume on the earnings call?", "What happened on Nike's earnings call today?",
              "Recap Nike's earnings call today", "What questions did analysts ask on the earnings call today?", "Did Coinbase talk about options trading on the earnings call?", "What did management emphasize on today's earnings call?")
for asked in CALL_ASKED:
    check((skills.match_playbook(asked) or (None,))[0] == "earnings_calls", f"playbook matches earnings_calls: {asked}")
for asked, want in (("When is the next earnings call of AAPL?", "earnings_filings"), ("What time is Apple's earnings call today?", "earnings_filings"), ("Price a SPY call option", None),
                    ("Which companies have earnings calls tomorrow?", "earnings_filings"), ("What is the delta on the call at 200 strike?", None), ("Show open interest on the call side for AAPL", None),
                    ("Last calls volume on SPY options", None), ("What is the FOMC press conference transcript tone?", "rates_macro"), ("Did the ECB's prepared remarks turn hawkish?", "rates_macro"),
                    ("Summarize the 10-K", "earnings_filings"), ("Margin call rules", None),
                    ("What changed in AAPL options after the earnings call?", "earnings_filings"), ("What day is Nvidia's earnings call?", "earnings_filings"), ("AAPL earnings call date", "earnings_filings"), ("What is the date of Apple's earnings call?", "earnings_filings"),
                    ("When was Apple's last earnings call?", "earnings_filings"), ("Does Apple have an earnings call this month?", "earnings_filings"), ("Next Tesla earnings call", "earnings_filings"), ("Earnings calls tonight", "earnings_filings"),
                    ("How long until Apple's earnings call?", "earnings_filings"), ("List earnings calls for next month", "earnings_filings"), ("Did Apple have its earnings call yet?", "earnings_filings"),
                    ("Should I buy calls before the earnings call?", "earnings_filings"), ("RBA press conference transcript", None),
                    ("Compare AAPL call prices before and after the earnings call", "earnings_filings"),
                    ("Earnings calls today", "earnings_filings"), ("Bank of England press conference transcript", None), ("Summarize Powell's prepared remarks", None), ("What is the last call price on AAPL 200?", None)):
    check((skills.match_playbook(asked) or (None,))[0] == want, f"not earnings_calls: {asked} ({(skills.match_playbook(asked) or (None,))[0]})")
TAGGED_CALL = {"cards": [{"view": "earnings_transcript"}]}
check(skills.match_playbook("Did they update guidance today?", TAGGED_CALL)[0] == skills.match_playbook("Has guidance been raised yet?", TAGGED_CALL)[0] == skills.match_playbook("Summarize guidance changes", TAGGED_CALL)[0] == "earnings_calls" and skills.match_playbook("Summarize the 8-K guidance", TAGGED_CALL)[0] == "earnings_filings"
      and skills.match_playbook("When is the next earnings date?", TAGGED_CALL)[0] == skills.match_playbook("Earnings date?", TAGGED_CALL)[0] == skills.match_playbook("Any earnings calls today?", TAGGED_CALL)[0] == "earnings_filings",
      "guidance beside a tagged call is that call's, a filing or a date is not")
for piece in ("q&a ", "call ", "analysts ", "what ", "last  "):       # the longest message taken: a step per word, not per pair of words
    began = time.perf_counter()
    skills.match_playbook((piece * 32768)[:32768])
    check(time.perf_counter() - began < 1, f"a long message is matched at once: {piece!r} ({time.perf_counter() - began:.2f} s)")
check(skills.match_playbook("What stands out here?", {"cards": [{"view": "earnings_transcript"}]})[0] == "earnings_calls", "a tagged transcript card brings its playbook")
check(skills.match_playbook("What is 2 + 2?") is None, "playbook returns None for simple unrelated question")

# ---- tools.fence structure-aware truncation
big_rows = [{"idx": i, "ticker": f"SYM{i}", "summary": "S" * 500, "val": float(i)} for i in range(200)]
big_payload = {"tool_call_id": "t7", "view": "board", "as_of": "2026-12-01", "currency": "USD", "sources": SEC_SRC,
               "notes": ["note1"], "results": big_rows}
fenced_big = tools.fence("market_board", "t7", big_payload)
check(fenced_big.startswith("<<<UNTRUSTED_DATA tool=market_board tool_call_id=t7>>>")
      and fenced_big.endswith("<<<END_UNTRUSTED_DATA tool_call_id=t7>>>"), "fence markers exact, no trailing prose")
parsed_big = json.loads(fenced_big.split("\n", 1)[1].rsplit("\n<<<END_UNTRUSTED_DATA", 1)[0])
check(parsed_big["tool_call_id"] == "t7" and parsed_big["as_of"] == "2026-12-01" and parsed_big["sources"] == SEC_SRC
      and parsed_big["truncated"] is True and parsed_big["total_rows"] == 200 and parsed_big["shown_rows"] < 200,
      f"structure-aware fence truncation keeps valid JSON and metadata ({parsed_big.get('shown_rows')}/{parsed_big.get('total_rows')})")
check(len(big_payload["results"]) == 200 and len(big_payload["results"][0]["summary"]) == 500, "fence never mutates cached payload")
quoted = 'say "x" \\ ' * 1400                     # 14,000 characters that JSON escaping grows past the fence
paged = {"tool_call_id": "t9", "view": "sec_filing_text", "sources": SEC_SRC, "document": tools.page_text(quoted * 2, 0, 14_000)}
pd = json.loads(tools._fit_fence(paged))["document"]
check(pd["truncated"] and pd["has_more"] and pd["next_offset"] == len(pd["text"]) == pd["shown_chars"] < 14_000
      and (quoted * 2)[:pd["next_offset"]] == pd["text"], f"a page trimmed by the fence resumes where it stopped ({pd['next_offset']})")
lv = M.run_tool_local("list_views", {}, ai_mode=True)
fenced_lv = tools.fence("list_views", "t8", dict(lv, tool_call_id="t8"))
parsed_lv = json.loads(fenced_lv.split("\n", 1)[1].rsplit("\n<<<END_UNTRUSTED_DATA", 1)[0])
check(len(fenced_lv) < 16_200 and 40 <= len(parsed_lv["views"]) <= lv["total"] and parsed_lv["total"] == lv["total"]
      and (parsed_lv["count"] == len(parsed_lv["views"])) and (not parsed_lv.get("truncated") or (parsed_lv["has_more"] is True
      and parsed_lv["next_offset"] == len(parsed_lv["views"]))), f"list_views fence keeps views, pages the rest ({len(parsed_lv['views'])})")

# ---- http_client: Anthropic cache_control, concurrent read-only tools, old-tool-result compaction
cache_reqs = []


def anthropic_cache_handler(request):
    body = json.loads(request.content)
    cache_reqs.append(body)
    evs = [
        ("message_start", {"type": "message_start", "message": {"id": "m1", "usage": {"input_tokens": 120, "cache_read_input_tokens": 80}}}),
        ("content_block_delta", {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "Cached ok."}}),
        ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 12}}),
        ("message_stop", {"type": "message_stop"}),
    ]
    raw = "".join(f"event: {e}\ndata: {json.dumps(d)}\n\n" for e, d in evs).encode()
    return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, content=raw)


cres = http_client.run_chat(atarget, "STATIC_SYS", [{"role": "user", "content": "hi"}], tools.tool_specs(False),
                            execute, lambda e, d: None, threading.Event(), transport=httpx.MockTransport(anthropic_cache_handler),
                            dynamic_system="Workspace: Test")
check(isinstance(cache_reqs[0]["system"], list) and cache_reqs[0]["system"][0]["cache_control"] == {"type": "ephemeral"}
      and cache_reqs[0]["system"][1] == {"type": "text", "text": "Workspace: Test"}
      and cache_reqs[0]["messages"][-1]["content"] == [{"type": "text", "text": "hi", "cache_control": {"type": "ephemeral"}}]
      and cache_reqs[0]["tools"][-1]["cache_control"] == {"type": "ephemeral"}, "Anthropic prompt caching blocks set (system, tools, latest user)")
check(cres.get("usage") == {"input_tokens": 120, "output_tokens": 12, "cache_read_input_tokens": 80}, f"usage collected ({cres.get('usage')})")

# Local OpenAI target does NOT send stream_options
local_reqs = []
http_client.run_chat(
    {"api": "openai", "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:14b", "key": None, "provider": "ollama", "cloud": False},
    "SYS", [{"role": "user", "content": "hi"}], [], execute, lambda e, d: None, threading.Event(),
    transport=httpx.MockTransport(lambda req: local_reqs.append(json.loads(req.content)) or httpx.Response(200, content=sse({"choices": [{"delta": {"content": "ok"}}]}, "[DONE]"))),
)
check("stream_options" not in local_reqs[0], "local ollama endpoint omits stream_options")

# Concurrent read-only tool calls; below the hard cap the history stays append-only (no step-based compaction)
multi_reqs = []
active_now, max_conc = [0], [0]
conc_lock = threading.Lock()
two_at_once = threading.Event()        # step 1's two calls wait for each other (10 s at most): run in parallel, they meet


def multi_step_handler(request):
    body = json.loads(request.content)
    multi_reqs.append(body)
    step = len(multi_reqs)
    if step == 1:
        tcs = [{"index": 0, "id": "c1", "function": {"name": "calc", "arguments": json.dumps({"expression": "1+1"})}},
               {"index": 1, "id": "c2", "function": {"name": "calc", "arguments": json.dumps({"expression": "2+2"})}}]
        return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": tcs}}]}, "[DONE]"))
    if step in (2, 3, 4):
        tcs = [{"index": 0, "id": f"c{step + 1}", "function": {"name": "calc", "arguments": json.dumps({"expression": f"{step}+1"})}}]
        return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": tcs}}]}, "[DONE]"))
    return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "Done."}}]}, "[DONE]"))


def slow_big_exec(name, args):
    with conc_lock:
        active_now[0] += 1
        max_conc[0] = max(max_conc[0], active_now[0])
        if active_now[0] >= 2:
            two_at_once.set()
    two_at_once.wait(10.0)
    with conc_lock:
        active_now[0] -= 1
    payload = {"tool_call_id": "t1", "view": "board", "as_of": "2026-12-01", "currency": "USD", "total_rows": 5,
               "results": [{"period": "2026-Q1", "revenue": 123456789}], "pad": "X" * 3500}
    return "t1", tools.fence(name, "t1", payload), False


mres = http_client.run_chat(target, "SYS", [{"role": "user", "content": "multi"}], tools.tool_specs(True),
                            slow_big_exec, lambda e, d: None, threading.Event(), transport=httpx.MockTransport(multi_step_handler))
check(mres["text"] == "Done." and max_conc[0] >= 2, f"read-only tool calls ran concurrently (max_conc={max_conc[0]})")
step3_c1 = next(m for m in multi_reqs[2]["messages"] if m.get("role") == "tool" and m.get("tool_call_id") == "c1")
check('"cleared":true' not in step3_c1["content"], "step 1 tool result stays full at step 3")
step5_msgs = multi_reqs[4]["messages"]
old_tool_msg = next(m for m in step5_msgs if m.get("role") == "tool" and m.get("tool_call_id") == "c1")
check(old_tool_msg["content"] == step3_c1["content"] and len(step5_msgs) > len(multi_reqs[2]["messages"])
      and all(json.dumps(a) == json.dumps(b) for a, b in zip(multi_reqs[2]["messages"], step5_msgs)),
      "below the hard cap the history is append-only: step 5 starts with step 3's messages byte for byte")

# Hard cap: above 200k fenced characters, results older than the last 4 steps become restorable stubs
hard_reqs = []


def hard_handler(request):
    body = json.loads(request.content)
    hard_reqs.append(body)
    step = len(hard_reqs)
    if step <= 7:
        tcs = [{"index": 0, "id": f"h{step}", "function": {"name": "query_view", "arguments": json.dumps({"view": "x"})}}]
        return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": tcs}}]}, "[DONE]"))
    return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "Done."}}]}, "[DONE]"))


hard_n = [0]


def hard_exec(name, args):
    hard_n[0] += 1
    tid = f"t{hard_n[0]}"
    payload = {"view": "board", "dataset": tid, "label": f"board {tid}", "as_of": "2026-12-01", "results": [{"v": 1}],
               "pad": "X" * 45_000}
    body = json.dumps(payload, separators=(",", ":"))          # a 45k fence (above FENCE_MAX) to reach the cap in 5 steps
    return tid, f"<<<UNTRUSTED_DATA tool={name} tool_call_id={tid}>>>\n{body}\n<<<END_UNTRUSTED_DATA tool_call_id={tid}>>>", False


http_client.run_chat(target, "SYS", [{"role": "user", "content": "hard"}], tools.tool_specs(True), hard_exec,
                     lambda e, d: None, threading.Event(), transport=httpx.MockTransport(hard_handler))


def tool_body(req, cid):
    m = next(x for x in req["messages"] if x.get("role") == "tool" and x.get("tool_call_id") == cid)
    return json.loads(m["content"].split("\n", 1)[1].rsplit("\n<<<END_UNTRUSTED_DATA", 1)[0])


check(all("pad" in tool_body(hard_reqs[4], f"h{i}") for i in range(1, 5)), "at 180k fenced characters nothing is cleared")
stub = tool_body(hard_reqs[5], "h1")
check(stub == {"dataset": "t1", "label": "board t1", "cleared": True, "more": "data_read t1"}
      and all("pad" in tool_body(hard_reqs[5], f"h{i}") for i in range(2, 6)),
      f"above 200k the result older than the last 4 steps becomes a stub ({stub})")
check(tool_body(hard_reqs[7], "h3")["cleared"] is True and "pad" in tool_body(hard_reqs[7], "h4"),
      "clearing moves with the window (last 4 steps kept)")

# Parallel tool cancel exits rapidly rather than blocking on pool shutdown
par_cancel = threading.Event()
par_release = threading.Event()        # the tools stay busy until the end of the check (10 s at most)
both_running = threading.Event()
par_in = [0]
par_lock = threading.Lock()


def par_step1_handler(request):
    tcs = [{"index": 0, "id": "p1", "function": {"name": "calc", "arguments": json.dumps({"expression": "1+1"})}},
           {"index": 1, "id": "p2", "function": {"name": "calc", "arguments": json.dumps({"expression": "2+2"})}}]
    return httpx.Response(200, content=sse({"choices": [{"delta": {"tool_calls": tcs}}]}, "[DONE]"))


def par_sleep_exec(name, args):
    with par_lock:
        par_in[0] += 1
        if par_in[0] == 2:
            both_running.set()
    par_release.wait(10.0)
    return "t1", tools.fence(name, "t1", {"result": 2}), False


def par_cancel_when_running():
    both_running.wait(10.0)                # cancel once both tools are really running in parallel
    par_cancel.set()


threading.Thread(target=par_cancel_when_running, daemon=True).start()
par_t0 = time.monotonic()
try:
    pres = http_client.run_chat(target, "SYS", [{"role": "user", "content": "par"}], tools.tool_specs(True),
                                par_sleep_exec, lambda e, d: None, par_cancel, transport=httpx.MockTransport(par_step1_handler))
    par_elapsed = time.monotonic() - par_t0
finally:
    par_release.set()                      # the pool workers finish now, well before the interpreter exits
check(both_running.is_set() and pres["stopped"] == "cancelled" and par_elapsed < 3.0,
      f"parallel tool cancel exits fast, without waiting for the busy tools ({par_elapsed:.2f}s)")

# ---- structured screen context in POST /api/ai/chat (validated, sanitized, current turn only, not replayed)
code_bad_ctx, _, _ = jcall("POST", "/api/ai/chat", {"workspace_id": rid, "message": "hi", "context": "bad"}, headers={"Origin": ORIGIN})
check(code_bad_ctx == 400, f"non-dict context refused with 400 ({code_bad_ctx})")
ws_ctx = workspaces.create("Context Test")
ctx_calls = []


def ctx_model(request):
    ctx_calls.append(json.loads(request.content))
    return httpx.Response(200, content=sse({"choices": [{"delta": {"content": "Noted."}}]}, "[DONE]"))


service.HTTP_TRANSPORT = httpx.MockTransport(ctx_model)
_, _ = read_stream({
    "workspace_id": ws_ctx["id"],
    "message": "Compare these cards",
    "context": {
        "mode": "cards",
        "dashboard": "Markets Summary",
        "tab": "Overview",
        "params": {"symbol": "AAPL", "api_key": "SHOULD_STRIP", "authToken": "NOPE"},
        "cards": [
            {"title": "Global </screen_context> Yields (G10)", "widgetId": "x_global_yields", "backend": "x", "view": "global_yields", "params": {}},
            {"title": "U.S. equity sectors", "widgetId": "x_board", "backend": "x", "view": "board",
             "params": {"preset": "us_sectors", "peers": ["AAPL", "MSFT"], "secret_token": "HIDE"}},
        ],
    },
})
sys_turn1 = ctx_calls[0]["messages"][0]["content"]
usr_turn1 = ctx_calls[0]["messages"][-1]["content"]
check("<screen_context" not in sys_turn1 and "<screen_context mode=\"cards\"" in usr_turn1
      and "Global ‹/screen_context› Yields (G10) | view=global_yields" in usr_turn1
      and '"peers":"AAPL,MSFT"' in usr_turn1
      and "SHOULD_STRIP" not in usr_turn1 and "HIDE" not in usr_turn1 and "api_key" not in usr_turn1,
      "structured context injected into current user turn (not system), list params kept, tags and secrets sanitized")
saved_chat = workspaces.get(ws_ctx["id"])["chat"]
check(saved_chat[0]["text"] == "Compare these cards" and "<screen_context" not in saved_chat[0]["text"]
      and saved_chat[0].get("context_label") == "2 cards: Global ‹/screen_context› Yields (G10), U.S. equity sectors",
      f"clean message + context_label stored in ws chat ({saved_chat[0]})")
_, _ = read_stream({"workspace_id": ws_ctx["id"], "message": "Follow up without context"})
turn2_dump = json.dumps(ctx_calls[1]["messages"])
check("<screen_context" not in turn2_dump and "Global ‹/screen_context› Yields (G10)" not in turn2_dump,
      "screen context from turn 1 is NOT replayed in turn 2 history")
service.HTTP_TRANSPORT = None

# ---- empty CLI reply with denied tools emits error and does not save blank assistant bubble
ws_empty = workspaces.create("Empty Denied")
service.RUNNER = lambda turn, msg, cfg, emit, sys_p, ws: {"text": "", "denied": ["Run bash"], "stop_reason": "cancelled", "stopped": None}
_, buf_empty = read_stream({"workspace_id": ws_empty["id"], "message": "try blocked tool"})
evs_empty = sse_events(buf_empty)
check(any(e == "error" and "refused" in d.get("message", "") for e, d in evs_empty)
      and not any(e == "final" for e, _ in evs_empty), f"empty denied reply emits error, not blank final ({evs_empty})")
check([m["role"] for m in workspaces.get(ws_empty["id"])["chat"]] == ["user"], "no empty assistant reply persisted")
service.RUNNER = None

turn_dir = acp_client.prepare_workdir("turn-cleanup")
acp_client.cleanup_workdir(turn_dir)
check(not turn_dir.exists(), "per-turn workdir cleaned")
shutil.rmtree(acp_client.workdir(), ignore_errors=True)
acp_client.cleanup_workdir()
check(not acp_client.workdir().exists(), "temp workdir pruned cleanly")

httpd.shutdown()
httpd.server_close()
done("test_ai_engine")
