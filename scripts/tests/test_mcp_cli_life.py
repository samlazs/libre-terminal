"""The MCP server over time: cancel, a client that leaves in the middle of a call, a terminal that restarts on another port, a
second copy of the program, a folder that moves, and the self-test. Real child processes and pipes, the terminal is a stand-in."""

import io
import json
import os
import shutil
import subprocess
import sys
import threading
import time

from _common import ROOT, TMP_LOCAL, check, done, make_tmp_dir
from _mcp import HELLO, SERVER, Client, Terminal, snapshot, until

import mcp_outside as O
import mcp_server as M

ui = Terminal({"snapshot": snapshot, "news": None, "board": None, "financials": None, "consensus": None, "comps": None})

# ---- cancel stops the work within half a second
c = Client(ui.port)
c.rpc("initialize", dict(HELLO, protocolVersion="2025-11-25"))
c.tool("company_snapshot", {"symbol": "AAPL"})                 # everything imported
for name, args, asked, views in (("market_news", {}, 1, 1), ("company_brief", {"symbol": "SLOW"}, M.PLACES + 1, M.PLACES)):      # one of its six views answers
    ui.seen.clear(), ui.hung_up.clear()
    mid = c.ask("tools/call", {"name": name, "arguments": args}, mid=f"slow-{name}")
    check(until(lambda n=asked: len(ui.seen) >= n), f"{name}: the views were asked ({len(ui.seen)})")
    t = time.monotonic()
    check(c.rpc("ping")["result"] == {} and time.monotonic() - t < 0.5, f"{name}: a ping is answered meanwhile")
    t = time.monotonic()
    c.notify("notifications/cancelled", {"requestId": mid, "reason": "user pressed stop"})
    check(until(lambda n=views: len(ui.hung_up) >= n, 3) and max(ui.hung_up) - t < 0.5,
          f"{name}: every request dropped within 0.5 s ({[round(x - t, 3) for x in ui.hung_up]})")
    check(c.answer(mid, 0.7) is None, f"{name}: a cancelled call gets no answer")
ui.seen.clear()
ids = [c.ask("tools/call", {"name": "market_news", "arguments": {}}, mid=f"q{i}") for i in range(8)]
check(until(lambda: len(ui.seen) == M.MAX_RUNNING), "calls beyond the limit wait")
for i in reversed(ids):                                        # the waiting ones first: a place set free may go to one not cancelled yet
    c.notify("notifications/cancelled", {"requestId": i})
t = time.monotonic()
err, snap = c.tool("company_snapshot", {"symbol": "NEXT"})
check(not err and time.monotonic() - t < 5 and len(ui.seen) == M.MAX_RUNNING + 1, f"after eight cancels the next call runs at once (error {err}, {time.monotonic() - t:.1f} s, {len(ui.seen)} asked)")  # lt-allow: five seconds still tell it from a wait of 30; a hosted machine took more than one
r = [c.ask("tools/call", {"name": "market_news", "arguments": {}}, mid="twin") for _ in range(2)]
r = c.wait(lambda m: isinstance(m, dict) and "error" in m, 5)
check(r["error"]["code"] == -32600 and r["id"] is None, "an id still in use is refused")
c.notify("notifications/cancelled", {"requestId": "twin"})
c.close()

# ---- a client that goes away in the middle of a call
ui.seen.clear(), ui.hung_up.clear()
env = {k: v for k, v in os.environ.items() if k not in ("LT_TURN_TOKEN", "TERMINAL_UI_PORT")}
app = subprocess.Popen([sys.executable, str(SERVER), "--ui-port", str(ui.port)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL, env=env)
app.stdin.write(b'{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"market_news","arguments":{}}}\n')
app.stdin.flush()
check(until(lambda: len(ui.seen) == 1), "a call is running")
t = time.monotonic()
app.stdin.close(), app.stdout.close()                          # both ends at once, as when an app dies
code = app.wait(M.EOF_GRACE_S - 2)
check(code == 0 and time.monotonic() - t < 4, f"the server follows its client out ({code}, {time.monotonic() - t:.1f} s)")
check(until(lambda: len(ui.hung_up) == 1, 3), "and drops the request it was waiting for")

# a script that pipes its questions and closes stdin still reads its answers; a call that hangs is ended with a reason
old, M.EOF_GRACE_S = M.EOF_GRACE_S, 0.6
try:
    out = io.StringIO()
    M.serve_stdio(ui.port, stdin=io.StringIO("".join(json.dumps(m) + "\n" for m in (
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "company_snapshot", "arguments": {"symbol": "A"}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "market_news", "arguments": {}}}))), stdout=out)
finally:
    M.EOF_GRACE_S = old
got = {m["id"]: m for m in map(json.loads, out.getvalue().splitlines())}
check(not got[1]["result"]["isError"] and "input closed" in got[2]["error"]["message"], f"piped questions: {list(got)}")

# ---- the terminal's port is looked up for every call
other = Terminal({"snapshot": lambda p: dict(snapshot(p), as_of="2026-12-01")})
ports = TMP_LOCAL / "run" / "ports.json"
ports.parent.mkdir(parents=True, exist_ok=True)
ports.write_text(json.dumps({"ui": ui.port}), encoding="utf-8")
c = Client()
first = c.tool("company_snapshot", {"symbol": "A"})[1]["as_of"]
ports.write_text(json.dumps({"ui": other.port}), encoding="utf-8")
check((first, c.tool("company_snapshot", {"symbol": "A"})[1]["as_of"]) == ("2026-11-27", "2026-12-01"), "a restart on another port is followed")

# ---- two copies of the program, one of them moved while its server runs
copy = make_tmp_dir("copy-") / "Desk Space ü"
shutil.copytree(ROOT / "terminal", copy / "terminal", ignore=shutil.ignore_patterns("static", "__pycache__", "chat"))
c2 = Client(argv=[sys.executable, str(copy / "terminal" / "mcp_server.py")])
err, ans = c2.tool("company_snapshot", {"symbol": "A"})
check(err and ans["error"]["kind"] == "wrong_terminal" and "Two copies" in ans["error"]["message"] and "Desk" not in json.dumps(ans),
      f"another copy's terminal is not read, and it says why ({ans})")
check(not c2.tool("calc", {"expression": "1+1"})[0], "what needs no terminal still works")
c3 = Client(other.port, argv=[sys.executable, str(copy / "terminal" / "mcp_server.py")])
err, ans = c3.tool("company_snapshot", {"symbol": "A"})
check(not err and any("Two copies" in n for n in ans["notes"]), "a port the user chose is read, with a note")
c3.close()
check(not c.tool("company_snapshot", {"symbol": "A"})[0], "the first copy's own server goes on")
(copy / "terminal").rename(copy / "moved")
for name, args in (("company_snapshot", {"symbol": "A"}), ("company_brief", {"symbol": "A"}), ("calc", {"expression": "1+1"})):
    err, ans = c2.tool(name, args)
    check(err and ans["error"]["kind"] == "moved" and "was moved" in ans["error"]["message"] and "paths" in ans["error"]["message"],
          f"{name} after the move: explained ({ans})")
c2.close(), c.close()
ln = O.link(other.port)
check(ln["state"] == "ok" and not ln["message"], "the right terminal: nothing to say")
old_ui = Terminal(version="0.9.0")
check("version 0.9.0" in O.link(old_ui.port)["message"], "a terminal of another version is named")
disk, O._disk_version = O._disk_version, lambda: "9.9.9"
check("updated to 9.9.9" in O.link(other.port)["message"], "an update under a running connection asks for a restart of it")
O._disk_version = disk
stranger = Terminal()
stranger.config = {"hello": 1}
check(O.link(stranger.port)["state"] == "other_program", "another program on the port is not taken for the terminal")

# ---- the self-test: installed and answering on this PC, no provider asked, no claim about other apps
LAUNCHER = str(ROOT / "scripts" / "launcher.py")


def self_test(port, *extra, cmd=(LAUNCHER, "mcp")):
    r = subprocess.run([sys.executable, *cmd, "--self-test", "--ui-port", str(port), *extra], capture_output=True, env=env, timeout=90)
    return r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")


ui.seen.clear()
closed = Terminal()
closed.close()
runs = {}
jobs = {"ok": (ui.port,), "json": (ui.port, "--json"), "down": (closed.port,), "stranger": (stranger.port,)}
threads = [threading.Thread(target=lambda k=k, a=a: runs.__setitem__(k, self_test(*a))) for k, a in jobs.items()]
[t.start() for t in threads], [t.join() for t in threads]
code, text, err = runs["ok"]
check(code == 0 and text.count("[ok]") == 2 and "Not checked: whether another AI app is connected" in text and "no provider was asked" in text,
      f"self-test passes ({code}, {text}, {err[-300:]})")
check("connected" not in text.replace("Not checked: whether another AI app is connected", ""), "it never says an app is connected")
check(not ui.seen, f"no view was asked ({ui.seen})")
r = json.loads(runs["json"][1])
check(r["ok"] and r["mcp_server"]["tools"] == len(O.OUTSIDE) and r["terminal"]["port"] == ui.port, "self-test as JSON")
check(runs["down"][0] == 1 and "[FAIL] Terminal" in runs["down"][1] and "Start.cmd" in runs["down"][1] and "[ok]   MCP server" in runs["down"][1],
      f"a terminal that is not running: failed, with the way out ({runs['down'][1]})")
check(runs["stranger"][0] == 1 and "Another program" in runs["stranger"][1], "another program on the port: failed")

for x in (ui, other, old_ui, stranger):
    x.close()
done("test_mcp_cli_life")
