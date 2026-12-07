"""Workspace turns through an unmodified local CLI: Agent Client Protocol over stdio (agy acp, gemini --acp,
opencode acp, codex-acp) or Claude Code's stream-json print mode.

Containment:
  * the CLI runs in an empty folder outside the project and install tree (so no .git, AGENTS.md or local/ above it
    is discovered) and never gets the owner's files: no fs or terminal client capability is advertised, and every
    fs/*, terminal/* or other client request, and every permission request for anything but a Libre Terminal MCP
    tool, is denied at once and logged;
  * the only MCP server attached is terminal/mcp_server.py; the turn token (LT_TURN_TOKEN) and the UI port reach it
    only through the child process environment, never on a command line or in the MCP config file on disk;
  * the prompt goes through stdin (no Windows 8191-character command-line limit);
  * cancel, timeout, disconnect and shutdown end the whole process tree (taskkill /T /F on Windows, the process
    group elsewhere), so no node or MCP grandchild survives.
The CLI's own sign-in stays where the CLI keeps it; nothing here reads or copies it.
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import local_paths

from . import providers

MCP_NAME = "libre-terminal"
TOOL_PREFIX = f"mcp__{MCP_NAME}__"
CLIENT_CAPABILITIES: dict = {}            # no fs, no terminal: the agent gets nothing of this computer through the client
ACP_PROTOCOL = 1
TURN_TIMEOUT = 180.0
MCP_SERVER = Path(__file__).resolve().parent.parent / "mcp_server.py"
_DENY_KINDS = frozenset({"edit", "delete", "move", "execute", "switch_mode"})
_WIN = sys.platform == "win32"


# ------------------------------------------------------------------ the empty working folder
def workdir() -> Path:
    """An empty folder under the system temp directory, outside the project and install tree."""
    h = hashlib.sha256(str(local_paths.PROJECT).encode("utf-8")).hexdigest()[:10]
    return Path(tempfile.gettempdir()) / f"libre-terminal-ai-workdir-{h}"


def _inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def prepare_workdir(turn_id: str | None = None) -> Path:
    """The working folder, created empty (isolated per turn when turn_id is given)."""
    base = workdir()
    if _inside(base, local_paths.PROJECT) or _inside(base, local_paths.LOCAL):
        raise RuntimeError("The AI working folder must be outside the Libre Terminal folder.")
    base.mkdir(parents=True, exist_ok=True)
    if turn_id is None:
        d = base
    else:
        safe = re.sub(r"[^A-Za-z0-9_-]", "", str(turn_id))[:48] or "turn"
        d = base / safe
    if d.exists():
        for p in d.iterdir():
            try:
                if p.is_dir() and not p.is_symlink():
                    shutil.rmtree(p)
                else:
                    p.unlink()
            except OSError:
                pass
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup_workdir(folder: Path | None = None) -> None:
    """Remove a finished turn folder and prune the empty root workdir."""
    base = workdir()
    if folder is not None:
        try:
            if folder.resolve() != base.resolve() and _inside(folder, base):
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass
    try:
        if base.exists():
            base.rmdir()
    except OSError:
        pass


def mcp_server_entry() -> dict:
    """How a CLI starts Libre Terminal's MCP server: this Python and terminal/mcp_server.py, no secret anywhere."""
    return {"command": sys.executable, "args": [str(MCP_SERVER)]}


def write_mcp_config(folder: Path) -> Path:
    """The --mcp-config file for Claude Code: only the Libre Terminal server, without env (the token is inherited)."""
    p = Path(folder) / "lt-mcp.json"
    p.write_text(json.dumps({"mcpServers": {MCP_NAME: dict(mcp_server_entry(), type="stdio")}}, indent=2), encoding="utf-8")
    return p


def build_command(cli_id: str, mcp_config: Path | None = None, which=shutil.which) -> list:
    """The argv of one CLI (resolved on PATH). Raises RuntimeError when it is not installed."""
    spec = providers.CLIS.get(cli_id)
    if spec is None:
        raise RuntimeError(f"Unknown CLI {cli_id!r}.")
    exe = which(spec["exe"])
    if not exe:
        raise RuntimeError(f"{spec['label']} ({spec['exe']}) is not installed or not on PATH.")
    if spec["kind"] == "stream-json":
        if mcp_config is None:
            raise RuntimeError("Claude Code needs the MCP config file.")
        return [exe, "-p", "--output-format", "stream-json", "--verbose",
                "--include-partial-messages", "--strict-mcp-config", "--mcp-config", str(mcp_config), "--tools", "",
                "--allowedTools", f"{TOOL_PREFIX}*", "--no-session-persistence", "--setting-sources", "project"]
    return [exe, *spec.get("args", [])]


def child_env(token: str, port: int, base: dict | None = None) -> dict:
    """The CLI's environment: the owner's (for its own sign-in), plus the turn token and the UI port."""
    env = dict(os.environ if base is None else base)
    for k in list(env):
        if k.upper() in ("LT_TURN_TOKEN", "TERMINAL_UI_PORT"):
            env.pop(k)
    env["LT_TURN_TOKEN"] = token
    env["TERMINAL_UI_PORT"] = str(int(port))
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def spawn(argv: list, env: dict, cwd: Path):
    kw = {}
    if _WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kw["start_new_session"] = True
    return subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd),
                            env=env, **kw)


def kill_tree(proc) -> None:
    """End the process and all its children (no orphaned node or MCP server)."""
    if proc is None or (proc.poll() is not None and not _WIN):
        return
    try:
        if _WIN:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, timeout=15,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass
    for f in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if f:
                f.close()
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ permissions
def is_lt_tool(name) -> bool:
    n = str(name or "")
    return n.startswith(TOOL_PREFIX) or n.startswith(f"{MCP_NAME}/") or n.startswith(f"{MCP_NAME}__")


def permission_decision(params) -> tuple:
    """(allowed, ACP result) for a session/request_permission: only Libre Terminal MCP tools are allowed."""
    params = params if isinstance(params, dict) else {}
    tc = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    names = [tc.get("title"), tc.get("name"), (tc.get("rawInput") or {}).get("tool") if isinstance(tc.get("rawInput"), dict) else None]
    meta = tc.get("_meta") if isinstance(tc.get("_meta"), dict) else {}
    names += [meta.get("toolName"), meta.get("tool_name")]
    allowed = tc.get("kind") not in _DENY_KINDS and any(is_lt_tool(n) for n in names if n) and not tc.get("locations")
    opts = [o for o in params.get("options") or [] if isinstance(o, dict)]
    want = ("allow_once",) if allowed else ("reject_once", "reject_always")
    choice = next((o.get("optionId") for o in opts if o.get("kind") in want), None)
    if choice is None:
        return allowed, {"outcome": {"outcome": "cancelled"}}
    return allowed, {"outcome": {"outcome": "selected", "optionId": choice}}


# ------------------------------------------------------------------ the process plumbing
class _Proc:
    def __init__(self, argv, env, cwd):
        self.proc = spawn(argv, env, cwd)
        self.lines: queue.Queue = queue.Queue()
        self.stderr: list = []
        self._wlock = threading.Lock()
        threading.Thread(target=self._read, daemon=True, name="ai-cli-out").start()
        threading.Thread(target=self._err, daemon=True, name="ai-cli-err").start()

    def _read(self):
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                self.lines.put(raw.decode("utf-8", "replace").strip())
        except (OSError, ValueError):
            pass
        self.lines.put(None)

    def _err(self):
        try:
            for raw in iter(self.proc.stderr.readline, b""):
                if len(self.stderr) < 200:
                    self.stderr.append(raw.decode("utf-8", "replace").rstrip()[:500])
        except (OSError, ValueError):
            pass

    def send(self, obj) -> None:
        data = (json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8")
        with self._wlock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()

    def write_all(self, text: str) -> None:
        with self._wlock:
            self.proc.stdin.write(text.encode("utf-8"))
            self.proc.stdin.close()

    def next_line(self, cancel, deadline):
        while True:
            if cancel is not None and cancel.is_set():
                return "cancelled", None
            if time.monotonic() > deadline:
                return "timeout", None
            try:
                line = self.lines.get(timeout=0.2)
            except queue.Empty:
                continue
            return ("eof", None) if line is None else ("line", line)


def _noop(*_a, **_k):
    return None


def run_acp(argv: list, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
            log=_noop, on_proc=_noop, cwd: Path | None = None) -> dict:
    """One prompt through an ACP agent. Returns {text, stop_reason, stopped, denied, error}."""
    cwd = cwd or prepare_workdir()
    p = _Proc(argv, child_env(token, port), cwd)
    on_proc(p.proc)
    deadline = time.monotonic() + timeout
    text, denied, stopped, error, stop_reason = [], [], None, None, None
    next_id = [0]
    pending: dict = {}

    def request(method, params):
        next_id[0] += 1
        pending[next_id[0]] = method
        p.send({"jsonrpc": "2.0", "id": next_id[0], "method": method, "params": params})
        return next_id[0]

    state = {"session": None}
    try:
        request("initialize", {"protocolVersion": ACP_PROTOCOL, "clientCapabilities": CLIENT_CAPABILITIES,
                               "clientInfo": {"name": "libre-terminal", "version": "1"}})
        while True:
            what, line = p.next_line(cancel, deadline)
            if what != "line":
                stopped = None if what == "eof" else what
                if what == "eof" and stop_reason is None:
                    error = "The CLI ended before answering." + (f" {p.stderr[-1]}" if p.stderr else "")
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            method, mid = msg.get("method"), msg.get("id")
            if method and mid is not None:                       # a request from the agent
                if method == "session/request_permission":
                    allowed, result = permission_decision(msg.get("params"))
                    if not allowed:
                        tc = (msg.get("params") or {}).get("toolCall") or {}
                        denied.append(str(tc.get("title") or tc.get("kind") or "tool")[:120])
                        log("acp_denied", method=method, tool=denied[-1])
                    p.send({"jsonrpc": "2.0", "id": mid, "result": result})
                else:
                    denied.append(method[:80])
                    log("acp_denied", method=method)
                    p.send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Not available: this client "
                                                                    "gives no file system or terminal access."}})
                continue
            if method == "session/update":
                upd = (msg.get("params") or {}).get("update") or {}
                kind = upd.get("sessionUpdate")
                content = upd.get("content") if isinstance(upd.get("content"), dict) else {}
                if kind == "agent_message_chunk" and content.get("type") == "text" and content.get("text"):
                    text.append(content["text"])
                    emit("text", {"delta": content["text"]})
                elif kind in ("tool_call", "tool_call_update"):
                    emit("tool", {"name": str(upd.get("title") or "")[:120], "status": upd.get("status") or "pending"})
                continue
            if mid is not None and mid in pending:
                what_req = pending.pop(mid)
                if "error" in msg:
                    err = msg.get("error") or {}
                    error = f"The CLI refused {what_req}: {str(err.get('message') or err)[:300]}"
                    break
                res = msg.get("result") or {}
                if what_req == "initialize":
                    request("session/new", {"cwd": str(cwd), "mcpServers": [
                        {"name": MCP_NAME, **mcp_server_entry(), "env": []}]})
                elif what_req == "session/new":
                    state["session"] = res.get("sessionId")
                    request("session/prompt", {"sessionId": state["session"], "prompt": [{"type": "text", "text": prompt}]})
                elif what_req == "session/prompt":
                    stop_reason = res.get("stopReason") or "end_turn"
                    break
        if stopped == "cancelled" and state["session"]:
            try:
                p.send({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": state["session"]}})
            except (OSError, ValueError):
                pass
    except (OSError, ValueError) as e:
        error = error or f"The CLI could not be driven ({type(e).__name__})."
    finally:
        kill_tree(p.proc)
    return {"text": "".join(text), "stop_reason": stop_reason, "stopped": stopped, "denied": denied, "error": error}


def run_claude(argv: list, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
               log=_noop, on_proc=_noop, cwd: Path | None = None) -> dict:
    """One prompt through Claude Code's print mode (stream-json): the prompt on stdin, text deltas streamed."""
    cwd = cwd or prepare_workdir()
    p = _Proc(argv, child_env(token, port), cwd)
    on_proc(p.proc)
    deadline = time.monotonic() + timeout
    text, final, stopped, error, denied = [], None, None, None, []
    try:
        p.write_all(prompt)
        while True:
            what, line = p.next_line(cancel, deadline)
            if what != "line":
                stopped = None if what == "eof" else what
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            t = msg.get("type") if isinstance(msg, dict) else None
            if t == "stream_event":
                ev = msg.get("event") or {}
                d = ev.get("delta") or {}
                if ev.get("type") == "content_block_delta" and d.get("type") == "text_delta" and d.get("text"):
                    text.append(d["text"])
                    emit("text", {"delta": d["text"]})
            elif t == "assistant":
                for c in (msg.get("message") or {}).get("content") or []:
                    if isinstance(c, dict) and c.get("type") == "tool_use":
                        name = str(c.get("name") or "")
                        if not is_lt_tool(name):
                            denied.append(name[:80])
                            log("cli_tool_outside_lt", tool=name[:80])
                        emit("tool", {"name": name.replace(TOOL_PREFIX, "")[:120], "status": "pending"})
            elif t == "result":
                final = msg.get("result") if isinstance(msg.get("result"), str) else None
                if msg.get("is_error"):
                    error = "The CLI reported an error: " + str(msg.get("result") or msg.get("subtype") or "")[:300]
                break
        if stopped is None and final is None and error is None:
            error = "The CLI ended before answering." + (f" {p.stderr[-1]}" if p.stderr else "")
    except (OSError, ValueError) as e:
        error = error or f"The CLI could not be driven ({type(e).__name__})."
    finally:
        kill_tree(p.proc)
    out_text = final if final is not None else "".join(text)
    return {"text": out_text, "stop_reason": "end_turn" if final is not None else None, "stopped": stopped, "denied": denied,
            "error": error}


def run_cli(cli_id: str, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
            log=_noop, on_proc=_noop, which=shutil.which, turn_id: str | None = None) -> dict:
    """One prompt through the configured CLI, in the empty working folder."""
    cwd = prepare_workdir(turn_id)
    spec = providers.CLIS.get(cli_id) or {}
    mcp_cfg = None
    try:
        if spec.get("kind") == "stream-json":
            mcp_cfg = write_mcp_config(cwd)
            argv = build_command(cli_id, mcp_cfg, which=which)
            return run_claude(argv, prompt, token=token, port=port, emit=emit, cancel=cancel, timeout=timeout, log=log,
                              on_proc=on_proc, cwd=cwd)
        argv = build_command(cli_id, which=which)
        return run_acp(argv, prompt, token=token, port=port, emit=emit, cancel=cancel, timeout=timeout, log=log,
                       on_proc=on_proc, cwd=cwd)
    finally:
        if mcp_cfg is not None and not turn_id:
            try:
                mcp_cfg.unlink()
            except OSError:
                pass
        cleanup_workdir(cwd if turn_id else None)
