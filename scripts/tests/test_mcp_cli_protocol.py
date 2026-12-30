"""The MCP server as an app meets it: real child processes and pipes, one scripted client for every protocol version, stray
prints and a client that sends rubbish (terminal/mcp_server.py). Offline: the terminal is a stand-in."""

import json
import os
import sys

from _common import check, done, make_tmp_dir
from _mcp import HELLO, META, MODERN, SERVER, Client, Terminal, modern, snapshot

import mcp_outside as O
import mcp_server as M

HANDSHAKE = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
ui = Terminal({"snapshot": snapshot})

# ---- one scripted client for each handshake version
for v in HANDSHAKE:
    c = Client(ui.port)
    r = c.rpc("initialize", dict(HELLO, protocolVersion=v))["result"]
    check(r["protocolVersion"] == v and r["capabilities"] == {"tools": {}} and r["serverInfo"]["name"] == "libre-terminal"
          and "resultType" not in r, f"{v}: initialize agrees on {v}")
    c.notify("notifications/initialized")
    check(c.rpc("ping")["result"] == {}, f"{v}: ping")
    listed = c.rpc("tools/list")["result"]
    check(len(listed["tools"]) == len(O.OUTSIDE) and set(listed) == {"tools"}, f"{v}: tools/list")
    err, snap = c.tool("company_snapshot", {"symbol": "AAPL"})
    check(not err and snap["results"][0]["last"] == 11.0 and snap["as_of"] == "2026-11-27", f"{v}: a tool call answers")
    c.send([{"jsonrpc": "2.0", "id": "b1", "method": "ping"}, {"jsonrpc": "2.0", "method": "notifications/x"},
            {"jsonrpc": "2.0", "id": "b2", "method": "tools/call", "params": {"name": "calc", "arguments": {"expression": "1+1"}}}])
    if v in ("2024-11-05", "2025-03-26"):
        b = c.wait(lambda m: isinstance(m, list))
        check([x["id"] for x in b] == ["b1", "b2"], f"{v}: a batch is answered as one array")
    else:
        b = c.wait(lambda m: isinstance(m, dict) and "error" in m)
        check(b["error"]["code"] == -32600 and b["id"] is None, f"{v}: batches left the protocol, refused")
    check(c.rpc("resources/list")["error"]["code"] == -32601 and c.rpc("prompts/list")["error"]["code"] == -32601,
          f"{v}: nothing but tools is offered")
    check(c.close() == 0, f"{v}: exits cleanly when stdin closes")

# ---- 2026-07-28: no handshake, the version in every request
c = Client(ui.port)
r = c.rpc("server/discover", modern())["result"]
check(r["resultType"] == "complete" and r["supportedVersions"][0] == MODERN and set(HANDSHAKE) < set(r["supportedVersions"])
      and r["capabilities"] == {"tools": {}} and r["ttlMs"] >= 0 and r["cacheScope"] in ("public", "private")
      and r["_meta"]["io.modelcontextprotocol/serverInfo"]["name"] == "libre-terminal", "server/discover as the first message")
r = c.rpc("tools/list", modern())["result"]
check(r["resultType"] == "complete" and r["ttlMs"] >= 0 and r["cacheScope"] == "private" and len(r["tools"]) == len(O.OUTSIDE),
      "tools/list with its cache fields")
r = c.rpc("tools/call", modern(name="company_snapshot", arguments={"symbol": "AAPL"}))["result"]
check(r["resultType"] == "complete" and not r["isError"] and "ttlMs" not in r, "tools/call without any handshake")
check(c.rpc("ping", modern())["error"]["code"] == -32601, "ping left the protocol with 2026-07-28")
bad = c.rpc("tools/list", {"_meta": dict(META, **{"io.modelcontextprotocol/protocolVersion": "2031-01-01"})})["error"]
check(bad["code"] == -32022 and bad["data"]["requested"] == "2031-01-01" and MODERN in bad["data"]["supported"],
      f"an unknown version: -32022 with the supported ones ({bad})")
bad = c.rpc("server/discover", {"_meta": dict(META, **{"io.modelcontextprotocol/protocolVersion": "1900-01-01"})})["error"]
check(bad["code"] == -32022, "discover with an unknown version: the same error")
no_caps = {k: x for k, x in META.items() if not k.endswith("clientCapabilities")}
check(c.rpc("tools/list", {"_meta": no_caps})["error"]["code"] == -32602, "a missing required _meta field: -32602")
check(c.rpc("server/discover")["error"]["code"] == -32602, "discover without _meta: -32602")
r = c.rpc("initialize", dict(HELLO, protocolVersion="2025-06-18"))["result"]
check(r["protocolVersion"] == "2025-06-18" and "resultType" in c.rpc("tools/list", modern())["result"]
      and "resultType" not in c.rpc("tools/list")["result"], "both eras side by side in one process")
check(c.rpc("initialize", dict(HELLO, protocolVersion=MODERN))["result"]["protocolVersion"] == "2025-11-25",
      "initialize asking for the version without a handshake gets the newest one with it")
c.close()

# ---- the protocol's own client library, when this environment has it
try:
    import anyio
    from mcp import Client as SdkClient
    from mcp import StdioServerParameters, stdio_client
except ImportError:
    print("test_mcp_cli_protocol: official client part skipped (the mcp library is not installed)")
else:
    async def sdk(mode):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER), "--ui-port", str(ui.port)], env=dict(os.environ))
        with anyio.fail_after(60):
            async with SdkClient(stdio_client(params), mode=mode) as cl:
                tools = (await cl.list_tools()).tools
                res = await cl.call_tool("company_snapshot", {"symbol": "AAPL"})
                return cl.protocol_version, len(tools), res.is_error, json.loads(res.content[0].text)["results"][0]["last"]
    for mode, want in (("auto", MODERN), ("legacy", "2025-11-25")):
        got = anyio.run(sdk, mode)
        check(got == (want, len(O.OUTSIDE), False, 11.0), f"the official client library, {mode}: {got}")

# ---- stdout carries protocol messages only, whatever views, imports, C code and child processes print
noisy = make_tmp_dir() / "noisy.py"
noisy.write_text('''
import builtins, os, runpy, subprocess, sys
server = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(server))
real = builtins.__import__
seen = set()
def loud(name, *a, **k):
    if name in ("xwidgets", "composite.core", "local_paths", "expr") and name not in seen:
        seen.add(name)
        print("NOISE print during import of", name, "\\u2603")
        sys.stdout.flush()
        os.write(1, b"NOISE descriptor 1\\n")
        subprocess.run([sys.executable, "-c", "print('NOISE from a child')"])
    return real(name, *a, **k)
builtins.__import__ = loud
runpy.run_path(server, run_name="__main__")
''', encoding="utf-8")
c = Client(argv=[sys.executable, str(noisy), str(SERVER), "--ui-port", str(ui.port)])
c.rpc("initialize", dict(HELLO, protocolVersion="2025-11-25"))
c.tool("discover_data", {"query": "treasury"})
c.tool("calc", {"expression": "2*3"})
err, snap = c.tool("company_snapshot", {"symbol": "AAPL"})
c.close()
check(all(ln.startswith(b"{") and ln.endswith(b"}\n") and b"\r" not in ln and "jsonrpc" in json.loads(ln) for ln in c.raw) and len(c.raw) == 4,
      f"one JSON message a line, no BOM, nothing else on stdout ({[x[:60] for x in c.raw]})")
noise = c.stderr()
check(all(x in noise for x in ("during import of local_paths", "during import of xwidgets", "descriptor 1", "from a child")),
      "the noise went to stderr")
check("ünïcode" in snap["content"], "text beyond ASCII arrives intact")
line = M._dump({"a": float("nan"), "b": "\ud800", "c": "x\ny\u2028"})
check(len(line.splitlines()) == 1 and json.loads(line)["a"] is None and line.encode("utf-8"), "NaN becomes null, a lone surrogate and line breaks are escaped")

# ---- a client that sends rubbish still gets answers afterwards
c = Client(ui.port)
c.write(b"\xef\xbb\xbf" + json.dumps({"jsonrpc": "2.0", "id": "bom", "method": "ping"}).encode() + b"\r\n")
check(c.answer("bom")["result"] == {}, "a byte order mark before the first message is forgiven")
rubbish = ((b"not json\n", -32700), (b"\xff\xfe\x00\n", -32700), (b"[" * 100_000 + b"\n", -32700), (b"[]\n", -32600), (b"42\n", -32600),
           (b'"x"\n', -32600), (b"null\n", -32600), (b'{"id":5}\n', -32600), (b'{"jsonrpc":"1.0","id":5,"method":"ping"}\n', -32600),
           (b'{"jsonrpc":"2.0","id":null,"method":"ping"}\n', -32600), (b'{"jsonrpc":"2.0","id":true,"method":"ping"}\n', -32600),
           (b'{"jsonrpc":"2.0","id":{"a":1},"method":"tools/call"}\n', -32600), (b'{"jsonrpc":"2.0","id":9,"method":7}\n', -32600),
           (b'{"jsonrpc":"2.0","id":9,"method":"ping","params":[1]}\n', -32602), (b"9" * 6000 + b"\n", -32700),
           (b'{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":{"a":1}}}\n', -32602),
           (b'{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":"calc","arguments":[1]}}\n', -32602),
           (b'{"jsonrpc":"2.0","id":9,"method":"x' + b"y" * (M.MAX_LINE + 10) + b'"}\n', -32600))
for data, code in rubbish:
    c.write(data)
    r = c.wait(lambda m: isinstance(m, dict) and "error" in m, 10)
    check(r is not None and r["error"]["code"] == code, f"{data[:50]!r} -> {code} ({r})")
for quiet in (b"\n", b"   \n", b'{"jsonrpc":"2.0","id":3,"result":{}}\n', b'{"jsonrpc":"2.0","method":"nope"}\n',
              b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":{"requestId":[1]}}\n',
              b'{"jsonrpc":"2.0","method":"notifications/cancelled","params":7}\n',
              b'{"jsonrpc":"2.0","method":"tools/call","params":{"name":"company_snapshot","arguments":{"symbol":"NOTE"}}}\n'):
    c.write(quiet)
check(c.rpc("ping")["result"] == {} and not c.got, "blank lines, stray answers and notifications get no answer, and it still works")
check(not any(p.get("symbol") == "NOTE" for _v, p in ui.seen), "a tools/call without an id is not run")
check(c.close() == 0, "and exits cleanly")
ui.close()
done("test_mcp_cli_protocol")
