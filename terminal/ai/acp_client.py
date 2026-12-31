"""Workspace turns through an unmodified local CLI: Agent Client Protocol over stdio (agy acp, gemini --acp,
opencode acp), Codex app-server over stdio or Claude Code's stream-json print mode.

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
import mcp_server
import redact

from . import discover, providers

MCP_NAME = "libre-terminal"
TOOL_PREFIX = f"mcp__{MCP_NAME}__"
CLIENT_CAPABILITIES: dict = {}            # no fs, no terminal: the agent gets nothing of this computer through the client
ACP_PROTOCOL = 1
TURN_TIMEOUT = 180.0
MAX_DENY_RETRIES = 2
_DENY_RECOVERY_PROMPT = (
    "Your previous tool call was refused because this client only permits libre-terminal MCP tools "
    "(shell/terminal commands, directory listing, filesystem access, and external tools are always refused). "
    "Do not call any shell, filesystem, or non-libre-terminal tool again. "
    "Answer the user's request directly using only libre-terminal MCP tools "
    "(via call_mcp_tool with ServerName \"libre-terminal\" and the tool signatures already provided)."
)
MCP_SERVER = Path(__file__).resolve().parent.parent / "mcp_server.py"
_DENY_KINDS = frozenset({"edit", "delete", "move", "execute", "switch_mode"})
_CALL_MCP_DENY_KINDS = frozenset({"edit", "delete", "move", "switch_mode"})
_CALL_MCP_KEYS = frozenset({"ServerName", "ToolName", "Arguments"})
_KNOWN_LT_TOOLS = frozenset(mcp_server.TOOLS) | frozenset(mcp_server.WORKSPACE_TOOLS)
_LT_PREFIXES = (
    "mcp__libre-terminal__", "mcp_libre-terminal_",
    "mcp__libre_terminal__", "mcp_libre_terminal_",
    "libre-terminal/", "libre-terminal:", "libre-terminal__", "libre-terminal.",
)
_LT_SERVERS = frozenset({"libre-terminal", "libre_terminal"})
_FORBIDDEN_INPUT_KEYS = frozenset({"command", "CommandLine", "cmd", "script", "argv", "file_path", "filepath"})
_VERB_RE = re.compile(r"^(?:run|call|use)\s+", re.I)
_MCP_TITLE_RE = re.compile(r"^MCP\s+Tool\s+", re.I)
_MCP_SCHEMA_PATH_RE = re.compile(r"/mcp/(?:libre-terminal|libre_terminal)/(?:[A-Za-z0-9_.-]+\.json|instructions\.md)$", re.I)
_TRAIL_ARGS_RE = re.compile(r"\s*\([^)]*\)$")
_ACP_STATUS = {"pending": "pending", "in_progress": "running", "completed": "done", "failed": "error", "cancelled": "error"}
_STRIP_ENV_PREFIXES = ("T3_ACP_MCP_", "T3CODE_", "ANTIGRAVITY_LS_", "CODEX_SANDBOX")
_STRIP_ENV_EXACT = frozenset({
    "LT_TURN_TOKEN", "TERMINAL_UI_PORT", "CODEX_THREAD_ID",
    "ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_CONVERSATION_ID", "ANTIGRAVITY_TRAJECTORY_ID",
    "ANTIGRAVITY_SOURCE_METADATA", "ANTIGRAVITY_AGENT", "ANTIGRAVITY_AGENTAPI_EXE",
})
_WIN = sys.platform == "win32"


# ------------------------------------------------------------------ the empty working folder
def workdir() -> Path:
    """An empty folder under the system temp directory, outside the project and install tree.

    Keyed by the project and, when it is not the default, the local folder: an isolated test run or worktree
    never shares (or wipes) the owner's active working folder. The real path, as the program started in it sees it: the
    temporary folder is a link on macOS (/var) and a short name on some Windows accounts (RUNNER~1)."""
    key = str(local_paths.PROJECT)
    if local_paths.LOCAL != local_paths.DEFAULT_LOCAL:
        key = f"{local_paths.PROJECT}\0{local_paths.LOCAL}"
    h = hashlib.sha256(key.encode("utf-8")).hexdigest()[:10]
    return Path(tempfile.gettempdir()).resolve() / f"libre-terminal-ai-workdir-{h}"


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
    for left in (2, 1, 0):                               # a program that ends just now may remove the shared folder above
        try:
            d.mkdir(parents=True, exist_ok=True)
            break
        except OSError:
            if not left:
                raise
            time.sleep(0.05)
    return d


def cleanup_workdir(folder: Path | None = None) -> None:
    """Remove a finished turn folder and prune the empty root workdir."""
    base = workdir()
    if folder is not None:
        try:
            if folder.resolve() != base.resolve() and _inside(folder, base):
                for _ in range(20):                      # Windows holds the folder for a moment after its program ended
                    shutil.rmtree(folder, ignore_errors=True)
                    if not folder.exists():
                        break
                    time.sleep(0.1)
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


def acp_tool_catalog() -> str:
    """Compact signature list of every libre-terminal MCP tool so lazy-MCP CLIs never need to browse schema files."""
    lines = ["Available libre-terminal MCP tools (* = required):"]
    for name in sorted(_KNOWN_LT_TOOLS):
        spec = mcp_server._spec(name)
        props, req = (spec[2] or {}), set(spec[3] or ())
        parts = []
        for k, v in props.items():
            t = v.get("type", "")
            if isinstance(t, list):
                t = "|".join(str(x) for x in t)
            enum = v.get("enum")
            extra = f"({'|'.join(map(str, enum))})" if enum and len(enum) <= 6 else ""
            parts.append(f"{k}{'*' if k in req else ''}:{t}{extra}")
        lines.append(f"- {name}({', '.join(parts)})")
    return "\n".join(lines)


def write_mcp_config(folder: Path) -> Path:
    """The --mcp-config file for Claude Code: only the Libre Terminal server, without env (the token is inherited)."""
    p = Path(folder) / "lt-mcp.json"
    p.write_text(json.dumps({"mcpServers": {MCP_NAME: dict(mcp_server_entry(), type="stdio")}}, indent=2), encoding="utf-8")
    return p


CLAUDE_FLAGS = ["--output-format", "stream-json", "--verbose", "--include-partial-messages", "--strict-mcp-config"]
CLAUDE_LIMITS = ["--no-session-persistence", "--setting-sources", "project", "--disable-slash-commands"]


def program(cli_id: str, which=None) -> tuple[list, object]:
    """([program, ...], the Found it came from) that starts the CLI. Raises RuntimeError with the way to fix it."""
    spec = providers.CLIS.get(cli_id)
    if spec is None:
        raise RuntimeError(f"Unknown CLI {cli_id!r}.")
    if which is not None:
        exe = which(spec["exe"])
        found = None
    else:
        found = discover.launch(cli_id)
        exe = found and found.argv
    if not exe:
        raise RuntimeError(f"{spec['label']} was not found on this computer, or may not be started. "
                           "Settings → AI Connection shows why and how to fix it.")
    return (list(exe) if isinstance(exe, list) else [str(exe)]), found


def build_command(cli_id: str, mcp_config: Path | None = None, which=None, *, model: str = "", effort: str = "",
                  system_prompt_file: Path | None = None, start: list | None = None) -> list:
    """The argv of one CLI (`start`: what program() answered). Raises RuntimeError when it is not installed."""
    start = start or program(cli_id, which)[0]
    spec = providers.CLIS[cli_id]
    model = (model or "").strip()
    effort = (effort or "").strip()
    if spec["kind"] == "stream-json":
        if mcp_config is None:
            raise RuntimeError("Claude Code needs the MCP config file.")
        argv = [*start, "-p", *CLAUDE_FLAGS, "--mcp-config", str(mcp_config), "--tools", "",
                "--allowedTools", f"{TOOL_PREFIX}*", *CLAUDE_LIMITS]
        if system_prompt_file is not None:
            argv += ["--system-prompt-file", str(system_prompt_file)]
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        return discover.check_args(argv)
    argv = [*start, *spec.get("args", [])]
    if cli_id == "gemini" and model:
        argv += ["--model", model]
    return discover.check_args(argv)


def clean_env(base: dict | None = None) -> dict:
    """The owner's environment without the marks of a surrounding agent session or an earlier turn."""
    env = dict(os.environ if base is None else base)
    for k in list(env):
        ku = k.upper()
        if ku in _STRIP_ENV_EXACT or ku.startswith(_STRIP_ENV_PREFIXES):
            env.pop(k)
    return env


def child_env(token: str, port: int, base: dict | None = None) -> dict:
    """The CLI's environment: the owner's (for its own sign-in), plus the turn token and the UI port."""
    env = clean_env(base)
    env["LT_TURN_TOKEN"] = token
    env["TERMINAL_UI_PORT"] = str(int(port))
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def _join_job(proc):
    """Attach before the CLI can start any helpers. Closing the last handle ends the group even after CLI exit."""
    import ctypes as ct
    from ctypes import wintypes as wt

    class Limits(ct.Structure):
        _fields_ = [("times", ct.c_int64 * 2), ("flags", wt.DWORD), ("working_set", ct.c_size_t * 2),
                    ("processes", wt.DWORD), ("affinity", ct.c_size_t), ("priority", wt.DWORD), ("scheduling", wt.DWORD),
                    ("io", ct.c_uint64 * 6), ("memory", ct.c_size_t * 4)]

    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wt.HANDLE
    job = wt.HANDLE(kernel.CreateJobObjectW(None, None))
    limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    child = wt.HANDLE(int(proc._handle))
    try:
        if (not job or not kernel.SetInformationJobObject(job, 9, ct.byref(limits), ct.sizeof(limits))
                or not kernel.AssignProcessToJobObject(job, child)):
            raise ct.WinError(ct.get_last_error())
        if ct.WinDLL("ntdll").NtResumeProcess(child) != 0:
            raise OSError("The command could not start.")
    except BaseException:
        if job:
            kernel.CloseHandle(job)
        raise
    proc.close_job = lambda: kernel.CloseHandle(job)


def spawn(argv: list, env: dict, cwd: Path):
    kw = {}
    if _WIN:
        kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW | 4  # CREATE_SUSPENDED
    else:
        kw["start_new_session"] = True
    proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd),
                            env=env, **kw)
    if _WIN:
        try:
            _join_job(proc)
        except BaseException:
            proc.kill()
            proc.wait()
            raise
    return proc


def kill_tree(proc) -> None:
    """End the process and all its children (no orphaned node or MCP server). The pipes are left to the threads that read
    them: closing one waits for its thread, which a helper that outlived the tool can hold up without end."""
    if proc is None or proc.__dict__.setdefault("_lt_ended", threading.Event()).is_set():
        return
    proc._lt_ended.set()
    try:
        if _WIN:
            close = proc.__dict__.pop("close_job", None)
            if close:
                close()
        else:
            os.killpg(proc.pid, signal.SIGKILL)  # start_new_session, even if the leader already exited
    except Exception:  # noqa: BLE001
        pass
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ permissions
def extract_lt_tool(name, *, allow_verb: bool = False) -> str | None:
    """Extract a known Libre Terminal MCP tool name from `name`, or None."""
    s = str(name or "").strip()
    if not s:
        return None
    if allow_verb:
        s = _VERB_RE.sub("", s)
        s = _TRAIL_ARGS_RE.sub("", s).strip()
    for pfx in _LT_PREFIXES:
        if s.startswith(pfx):
            core = s[len(pfx):]
            return core if core in _KNOWN_LT_TOOLS else None
    return None


def is_lt_tool(name) -> bool:
    return extract_lt_tool(name, allow_verb=False) is not None


def clean_tool_name(name) -> str:
    """Normalize a CLI tool label to the bare Libre Terminal tool name for SSE chips."""
    extracted = extract_lt_tool(name, allow_verb=True)
    if extracted:
        return extracted
    s = _MCP_TITLE_RE.sub("", _VERB_RE.sub("", str(name or "").strip()))
    for pfx in _LT_PREFIXES:
        if s.startswith(pfx):
            s = s[len(pfx):]
            break
    return redact.redact(s)[:120]


def _extract_call_mcp_tool(tc: dict) -> tuple[str | None, dict | None]:
    """Validate Antigravity's lazy-MCP wrapper (`call_mcp_tool`) strictly against Libre Terminal's server and tools."""
    if not isinstance(tc, dict) or tc.get("name") != "call_mcp_tool":
        return None, None
    if tc.get("kind") in _CALL_MCP_DENY_KINDS or tc.get("locations"):
        return None, None
    meta = tc.get("_meta") if isinstance(tc.get("_meta"), dict) else {}
    servers = [meta.get(k) for k in ("mcpServer", "serverName", "server") if meta.get(k) not in (None, "")]
    if servers and not all(str(s) in _LT_SERVERS for s in servers):
        return None, None
    raw_input = tc.get("rawInput") if isinstance(tc.get("rawInput"), dict) else None
    if not raw_input or not set(raw_input).issubset(_CALL_MCP_KEYS):
        return None, None
    server = raw_input.get("ServerName")
    tool = raw_input.get("ToolName")
    tool_args = raw_input.get("Arguments")
    if not isinstance(server, str) or server not in _LT_SERVERS:
        return None, None
    if not isinstance(tool, str) or tool not in _KNOWN_LT_TOOLS:
        return None, None
    if tool_args is not None and not isinstance(tool_args, dict):
        return None, None
    args_obj = tc.get("args")
    if isinstance(args_obj, dict):
        if not set(args_obj).issubset(_CALL_MCP_KEYS):
            return None, None
        if "ServerName" in args_obj and args_obj.get("ServerName") != server:
            return None, None
        if "ToolName" in args_obj and args_obj.get("ToolName") != tool:
            return None, None
    return tool, (tool_args or {})


def _is_internal_mcp_schema_read(upd: dict) -> bool:
    """True when an ACP agent reads its own cached Libre Terminal MCP schema JSON (internal lazy-tool loading)."""
    if not isinstance(upd, dict):
        return False
    if upd.get("kind") != "read" and upd.get("name") != "read_file":
        return False
    candidates = []
    raw_input = upd.get("rawInput") if isinstance(upd.get("rawInput"), dict) else {}
    for k in ("Path", "path", "file_path"):
        if isinstance(raw_input.get(k), str):
            candidates.append(raw_input[k])
    for loc in upd.get("locations") or []:
        if isinstance(loc, dict) and isinstance(loc.get("path"), str):
            candidates.append(loc["path"])
    if isinstance(upd.get("title"), str):
        candidates.append(upd["title"])
    return any(_MCP_SCHEMA_PATH_RE.search(c.replace("\\", "/")) for c in candidates)


def permission_decision(params) -> tuple:
    """(allowed, ACP result) for a session/request_permission: only Libre Terminal MCP tools are allowed."""
    params = params if isinstance(params, dict) else {}
    tc = params.get("toolCall") if isinstance(params.get("toolCall"), dict) else {}
    meta = tc.get("_meta") if isinstance(tc.get("_meta"), dict) else {}
    raw_input = tc.get("rawInput") if isinstance(tc.get("rawInput"), dict) else None
    allowed = False
    mcp_tool, mcp_args = _extract_call_mcp_tool(tc)
    if mcp_tool:
        spec = mcp_server._spec(mcp_tool)
        props = spec[2] if spec else {}
        bad_keys = [k for k in (mcp_args or {}) if k in _FORBIDDEN_INPUT_KEYS and k not in props]
        if not bad_keys:
            allowed = True
    elif tc.get("kind") not in _DENY_KINDS and not tc.get("locations"):
        servers = [meta.get(k) for k in ("mcpServer", "serverName", "server") if meta.get(k) not in (None, "")]
        if not servers or all(str(s) in _LT_SERVERS for s in servers):
            structured = [tc.get("name"), meta.get("toolName"), meta.get("tool_name"),
                          raw_input.get("tool") if raw_input else None]
            present = [n for n in structured if n not in (None, "")]
            matched = None
            if present:
                extracted = [extract_lt_tool(n, allow_verb=False) for n in present]
                if all(extracted):
                    matched = extracted[0]
            else:
                matched = extract_lt_tool(tc.get("title"), allow_verb=True)
            if matched:
                spec = mcp_server._spec(matched)
                props = spec[2] if spec else {}
                bad_keys = [k for k in (raw_input or {}) if k in _FORBIDDEN_INPUT_KEYS and k not in props]
                if not bad_keys:
                    allowed = True
    opts = [o for o in params.get("options") or [] if isinstance(o, dict)]
    want = ("allow_once",) if allowed else ("reject_once", "reject_always")
    choice = next((o.get("optionId") for o in opts if o.get("kind") in want), None)
    if choice is None:
        return allowed, {"outcome": {"outcome": "cancelled"}}
    return allowed, {"outcome": {"outcome": "selected", "optionId": choice}}


def _codex_lt_tool(server, tool) -> bool:
    return isinstance(server, str) and server in _LT_SERVERS and isinstance(tool, str) and tool in _KNOWN_LT_TOOLS


def codex_approval_decision(method, params) -> tuple[bool, dict | None]:
    """Only approve a structured MCP tool approval. Unknown requests get JSON-RPC method not found."""
    if method == "mcpServer/elicitation/request":
        params = params if isinstance(params, dict) else {}
        meta = params.get("_meta") if isinstance(params.get("_meta"), dict) else {}
        allowed = (meta.get("codex_approval_kind") == "mcp_tool_call"
                   and _codex_lt_tool(params.get("serverName"), meta.get("tool_name")))
        return allowed, {"action": "accept" if allowed else "decline"}
    if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        return False, {"decision": "decline"}
    if method in ("execCommandApproval", "applyPatchApproval"):
        return False, {"decision": {"denied": {"rejection": "Only libre-terminal MCP tools are permitted."}}}
    if method == "item/permissions/requestApproval":
        return False, {"permissions": {}}
    return False, None


# ------------------------------------------------------------------ the process plumbing
class _Proc:
    def __init__(self, argv, env, cwd):
        self.proc = spawn(argv, env, cwd)
        self.lines: queue.Queue = queue.Queue(maxsize=512)
        self.overflow = False
        self.stderr: list = []
        self._wlock = threading.Lock()
        threading.Thread(target=self._read, daemon=True, name="ai-cli-out").start()
        threading.Thread(target=self._err, daemon=True, name="ai-cli-err").start()

    def ended_message(self):
        # Tool diagnostics can include prompt text, paths and account details.
        if any("not signed in" in line.lower() for line in self.stderr):
            return "The command is not signed in."
        return "The command ended before answering."

    def _read(self):
        total = 0
        try:
            for raw in iter(lambda: self.proc.stdout.readline(1_000_001), b""):
                total += len(raw)
                if len(raw) > 1_000_000 or total > 8_000_000:
                    raise queue.Full
                self.lines.put_nowait(raw.decode("utf-8", "replace").strip())
        except queue.Full:
            self.overflow = True
            kill_tree(self.proc)
        except (OSError, ValueError):
            pass
        try:
            self.lines.put_nowait(None)
        except queue.Full:
            self.overflow = True

    def _err(self):
        try:
            for raw in iter(lambda: self.proc.stderr.readline(4096), b""):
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
            if self.overflow:
                raise RuntimeError("The command returned too much text. Try a shorter request.")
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


_EFFORT_IDS = ("thought_level", "effort", "reasoning_effort")
_EFFORT_ALIASES = {"xhigh": ("xhigh", "x-high", "extra", "extra high"), "max": ("max", "maximum")}


def _config_option(opts, ids: tuple):
    """The first select config option whose category or id is one of ids (ACP session config options)."""
    for o in opts or []:
        if (isinstance(o, dict) and (o.get("category") in ids or o.get("id") in ids) and o.get("id")
                and o.get("type") in (None, "select") and isinstance(o.get("options"), list)):
            return o
    return None


def _option_value(opt: dict, want: str, aliases: tuple = ()) -> str | None:
    """The option's own value matching want (or an alias) by value or display name, ignoring case; options may be
    grouped. ACP requires a select option to be set to one of its listed values."""
    names = {want.strip().lower(), *(a.lower() for a in aliases)}
    stack = list(opt.get("options") or [])
    while stack:
        o = stack.pop(0)
        if not isinstance(o, dict):
            continue
        if isinstance(o.get("options"), list):
            stack[:0] = o["options"]
            continue
        v = o.get("value")
        if isinstance(v, str) and (v.lower() in names or str(o.get("name") or "").strip().lower() in names):
            return v
    return None


def acp_model_request(session: str, opts, model: str):
    """(method, params) that selects model: the session's model config option when it lists the model (the stable
    ACP way), otherwise session/set_model (Gemini CLI's unstable method; a refusal is logged, never fatal)."""
    opt = _config_option(opts, ("model",))
    v = _option_value(opt, model) if opt else None
    if v:
        return "session/set_config_option", {"sessionId": session, "configId": opt["id"], "value": v}
    return "session/set_model", {"sessionId": session, "modelId": model}


def acp_effort_request(session: str, opts, effort: str):
    """(method, params) for the effort, or (None, reason) when the agent offers no effort option or not this level:
    a value the agent does not list is never sent (and never swapped for another level)."""
    opt = _config_option(opts, _EFFORT_IDS)
    if not opt:
        return None, "the agent offers no thinking-level option"
    v = _option_value(opt, effort, _EFFORT_ALIASES.get(effort.strip().lower(), ()))
    if not v:
        return None, f"the agent does not offer thinking level {effort.strip()!r}"
    return "session/set_config_option", {"sessionId": session, "configId": opt["id"], "value": v}


def _current_name(opts) -> str:
    """The display name of the model the agent uses now, or ""."""
    opt = _config_option(opts, ("model",)) or {}
    cur = opt.get("currentValue")
    stack = list(opt.get("options") or [])
    while stack:
        o = stack.pop(0)
        if isinstance(o, dict) and isinstance(o.get("options"), list):
            stack[:0] = o["options"]
        elif isinstance(o, dict) and cur is not None and o.get("value") == cur:
            return str(o.get("name") or cur)[:80]
    return str(cur or "")[:80]


def model_notice(model: str, used: str = "") -> str:
    """Shown with the answer when the saved model could not be used."""
    return (f"The saved model “{model}” is not available any more, so this answer comes from "
            + (used if used else "the tool's default model") + ". Choose a model in Settings → AI Connection.")


def effort_notice(effort: str) -> str:
    return f"This model does not offer the saved thinking level “{effort}”; its own default was used."


_MODEL_REFUSED = re.compile(
    r"issue with the selected model|model_not_found|(unknown|invalid|unsupported|unrecognized) model"
    r"|model\b.{0,120}?(not found|not supported|not available|not exist|n't exist|is unknown|is invalid|no longer|deprecated|retired|decommissioned)", re.I | re.S)
_BUSY = re.compile(r"overload|capacity|demand|rate.?limit|quota|too many|try again", re.I)


def model_refused(error: str | None) -> bool:
    """True when an error says that the model itself is gone or not allowed (not that it is busy)."""
    return bool(error and _MODEL_REFUSED.search(error) and not _BUSY.search(error))


def run_acp(argv: list, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
            log=_noop, on_proc=_noop, cwd: Path | None = None, model: str = "", effort: str = "", env: dict | None = None,
            notice=_noop) -> dict:
    """One prompt through an ACP agent. Returns {text, stop_reason, stopped, denied, error}."""
    cwd = cwd or prepare_workdir()
    p = _Proc(argv, child_env(token, port, env), cwd)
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

    state = {"session": None, "pre_prompt": [], "perm_denied_round": 0, "deny_retries": 0, "config": [], "setting": "model"}

    def send_next_or_prompt():
        while state["pre_prompt"]:
            m_name, m_params = state["pre_prompt"].pop(0)
            if callable(m_params):          # the level: built when its turn comes, from the options the agent reports by then
                state["setting"] = "effort"
                m_name, m_params = m_params()
                if m_name is None:
                    log("acp_option_ignored", method="session/set_config_option", message=str(m_params)[:200])
                    notice(effort_notice(effort))
                    continue
            request(m_name, m_params)
            return
        else:
            request("session/prompt", {"sessionId": state["session"], "prompt": [{"type": "text", "text": prompt}]})
    try:
        request("initialize", {"protocolVersion": ACP_PROTOCOL, "clientCapabilities": CLIENT_CAPABILITIES,
                               "clientInfo": {"name": "libre-terminal", "version": "1"}})
        while True:
            what, line = p.next_line(cancel, deadline)
            if what != "line":
                stopped = None if what == "eof" else what
                if what == "eof" and stop_reason is None:
                    error = p.ended_message()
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
                        state["perm_denied_round"] += 1
                        tc = (msg.get("params") or {}).get("toolCall") if isinstance((msg.get("params") or {}).get("toolCall"), dict) else {}
                        meta = tc.get("_meta") if isinstance(tc.get("_meta"), dict) else {}
                        denied.append(str(tc.get("title") or tc.get("kind") or "tool")[:120])
                        log("acp_denied", method=method, tool=denied[-1], kind=tc.get("kind"),
                            tc_keys=sorted(tc.keys()), meta_keys=sorted(meta.keys()))
                        ev = {"name": clean_tool_name(tc.get("title") or tc.get("name") or tc.get("kind") or "tool"),
                              "status": "error", "message": "Tool call refused"}
                        if tc.get("toolCallId"):
                            ev["tool_call_id"] = str(tc["toolCallId"])[:80]
                        emit("tool", ev)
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
                if kind == "config_option_update" and isinstance(upd.get("configOptions"), list):
                    state["config"] = upd["configOptions"]      # e.g. after a model switch that answered without them
                elif kind == "agent_message_chunk" and content.get("type") == "text" and content.get("text"):
                    text.append(content["text"])
                    emit("text", {"delta": content["text"]})
                elif kind in ("tool_call", "tool_call_update"):
                    if _is_internal_mcp_schema_read(upd):
                        continue
                    raw_status = str(upd.get("status") or "pending").lower()
                    mcp_tool, _ = _extract_call_mcp_tool(upd)
                    ev = {"name": mcp_tool or clean_tool_name(upd.get("title") or upd.get("name") or ""),
                          "status": _ACP_STATUS.get(raw_status, "pending")}
                    if upd.get("toolCallId"):
                        ev["tool_call_id"] = str(upd["toolCallId"])[:80]
                    emit("tool", ev)
                continue
            if mid is not None and mid in pending:
                what_req = pending.pop(mid)
                if "error" in msg:
                    err = msg.get("error") or {}
                    if what_req in ("session/set_model", "session/set_config_option"):
                        log("acp_option_ignored", method=what_req, message=str(err.get("message") or err)[:200])
                        notice(model_notice(model, _current_name(state["config"])) if state["setting"] == "model" else effort_notice(effort))
                        send_next_or_prompt()
                        continue
                    error = f"The CLI refused {what_req}: {str(err.get('message') or err)[:300]}"
                    break
                res = msg.get("result") or {}
                if what_req == "initialize":
                    request("session/new", {"cwd": str(cwd), "mcpServers": [
                        {"name": MCP_NAME, **mcp_server_entry(), "env": []}]})
                elif what_req == "session/new":
                    state["session"] = res.get("sessionId")
                    if isinstance(res.get("configOptions"), list):
                        state["config"] = res["configOptions"]
                    if (model or "").strip():
                        state["pre_prompt"].append(acp_model_request(state["session"], state["config"], model.strip()))
                    if (effort or "").strip():      # after the model: a model switch may change the levels on offer
                        state["pre_prompt"].append(("", lambda: acp_effort_request(state["session"], state["config"], effort)))
                    send_next_or_prompt()
                elif what_req in ("session/set_model", "session/set_config_option"):
                    if isinstance(res.get("configOptions"), list):
                        state["config"] = res["configOptions"]
                    send_next_or_prompt()
                elif what_req == "session/prompt":
                    stop_r = res.get("stopReason") or "end_turn"
                    if (state["perm_denied_round"] > 0 and state["session"] and state["deny_retries"] < MAX_DENY_RETRIES
                            and (not "".join(text).strip() or stop_r == "cancelled")
                            and (cancel is None or not cancel.is_set()) and time.monotonic() < deadline):
                        state["deny_retries"] += 1
                        state["perm_denied_round"] = 0
                        log("acp_deny_retry", attempt=state["deny_retries"], stop_reason=stop_r, denied=denied[-5:])
                        request("session/prompt", {"sessionId": state["session"],
                                                   "prompt": [{"type": "text", "text": _DENY_RECOVERY_PROMPT}]})
                        continue
                    stop_reason = stop_r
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


def _codex_thread_params(inherited, cwd, model, system_prompt):
    """Override inherited MCP servers by name without copying their settings or credentials."""
    servers = {name: {"enabled": False} for name in inherited}
    servers[MCP_NAME] = {**mcp_server_entry(), "env_vars": ["LT_TURN_TOKEN", "TERMINAL_UI_PORT"], "enabled": True}
    params = {
        "cwd": str(cwd), "ephemeral": True, "sandbox": "read-only",
        "approvalPolicy": {"granular": {"mcp_elicitations": True, "rules": False, "sandbox_approval": True,
                                       "request_permissions": True, "skill_approval": True}},
        "config": {"mcp_servers": servers, "web_search": "disabled"},
        "developerInstructions": ("Use only the libre-terminal MCP tools. Never run commands, access files, "
                                  "browse the web or use other tools."),
    }
    if system_prompt:
        params["baseInstructions"] = system_prompt
    if model:
        params["model"] = model
    return params


def run_codex(argv: list, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
              log=_noop, on_proc=_noop, cwd: Path | None = None, model: str = "", effort: str = "",
              system_prompt: str = "", env: dict | None = None, notice=_noop) -> dict:
    """One ephemeral app-server turn. Service server requests even while waiting for handshake replies."""
    cwd = cwd or prepare_workdir()
    model, effort = (model or "").strip(), (effort or "").strip()
    p = _Proc(argv, child_env(token, port, env), cwd)
    deadline = time.monotonic() + timeout
    text, denied, streamed = [], [], set()
    stopped = error = stop_reason = thread_id = turn_id = None
    request_id = 0
    pending = None
    sent = {}

    def request(method, params):
        # One outstanding client request at a time. Server request ids are independent.
        nonlocal request_id, pending, sent
        request_id += 1
        pending, sent = method, params
        p.send({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})

    def message(err):
        detail = err.get("message") if isinstance(err, dict) else err
        s = str(detail or "Unknown error")
        return redact.redact(s.replace(token, "[redacted]") if token else s)[:300]

    def report_denial(method, name):
        denied.append(message(name)[:120])
        log("codex_denied", method=message(method), tool=denied[-1])

    def stream(delta):
        if isinstance(delta, str) and delta:
            text.append(delta)
            emit("text", {"delta": delta})

    try:
        on_proc(p.proc)
        request("initialize", {"clientInfo": {"name": "libre-terminal", "version": "1"},
                               "capabilities": {"experimentalApi": True}})
        while True:
            what, line = p.next_line(cancel, deadline)
            if what != "line":
                if what == "eof":
                    error = p.ended_message()
                else:
                    stopped = what
                break
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            if not isinstance(msg, dict):
                continue
            method, mid = msg.get("method"), msg.get("id")
            params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
            if method and mid is not None:
                allowed, result = codex_approval_decision(method, params)
                if not allowed:
                    report_denial(method, method)
                reply = {"jsonrpc": "2.0", "id": mid}
                if result is None:
                    reply["error"] = {"code": -32601, "message": "Method not available."}
                else:
                    reply["result"] = result
                p.send(reply)
                continue
            if not method and mid == request_id and pending:
                if "error" in msg:
                    detail = message(msg["error"])
                    if (pending == "thread/start" and isinstance(sent["approvalPolicy"], dict)
                            and any(k in detail.lower() for k in ("granular", "approvalpolicy", "approval policy"))):
                        request(pending, dict(sent, approvalPolicy="on-request"))
                        continue
                    if pending == "turn/start" and "effort" in sent and re.search("effort|reasoning", detail, re.I):
                        log("codex_option_ignored", method=pending, option="effort", message=detail)
                        notice(effort_notice(effort))
                        request(pending, {k: v for k, v in sent.items() if k != "effort"})
                        continue
                    error = f"Codex refused {pending}: {detail}"
                    break
                res = msg.get("result") or {}
                if pending == "initialize":
                    p.send({"jsonrpc": "2.0", "method": "initialized"})
                    request("config/read", {"cwd": str(cwd)})
                elif pending == "config/read":
                    config = res.get("config")
                    inherited = config.get("mcp_servers") if isinstance(config, dict) else False
                    if inherited is None:
                        inherited = {}
                    if not isinstance(inherited, dict):
                        error = "Codex returned unreadable MCP settings. No thread was started."
                        break
                    request("thread/start", _codex_thread_params(inherited, cwd, model, system_prompt))
                elif pending == "thread/start":
                    thread_id = res["thread"]["id"]
                    turn = {"threadId": thread_id, "input": [{"type": "text", "text": prompt}]}
                    if model:
                        turn["model"] = model
                    if effort:
                        turn["effort"] = effort
                    request("turn/start", turn)
                elif pending == "turn/start":
                    turn_id = res["turn"]["id"]
                    pending = None
                continue
            if method == "turn/started":
                turn_id = params["turn"]["id"]
            elif method == "item/agentMessage/delta" and params.get("delta"):
                streamed.add(params.get("itemId"))
                stream(params["delta"])
            elif method in ("item/started", "item/completed"):
                item = params.get("item") or {}
                kind, iid = item.get("type"), item.get("id")
                if kind == "mcpToolCall":
                    server, tool = item.get("server"), item.get("tool")
                    if not _codex_lt_tool(server, tool):
                        report_denial(method, f"{server}/{tool}")
                        continue
                    status = {"inProgress": "running", "completed": "done", "failed": "error"}.get(item.get("status"))
                    ev = {"name": tool, "status": status or ("running" if method == "item/started" else "done")}
                    if iid:
                        ev["tool_call_id"] = str(iid)[:80]
                    emit("tool", ev)
                elif kind == "agentMessage" and method == "item/completed":
                    if not streamed or (iid and iid not in streamed and None not in streamed):
                        stream(item.get("text"))
                elif kind in ("commandExecution", "fileChange", "webSearch", "dynamicToolCall", "collabAgentToolCall",
                              "imageView", "imageGeneration"):
                    report_denial(method, kind)
            elif method == "error" and not params.get("willRetry"):
                error = "Codex reported an error: " + message(params.get("error"))
                break
            elif method == "turn/completed":
                turn = params.get("turn") or {}
                if turn.get("status") == "completed":
                    stop_reason = "end_turn"
                elif turn.get("status") == "interrupted":
                    stop_reason = stopped = "cancelled"
                else:
                    error = "Codex turn failed: " + message(turn.get("error"))
                break
        if stopped == "cancelled" and not stop_reason and thread_id and turn_id:
            try:
                request("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
            except (OSError, ValueError):
                pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        error = f"Codex could not be driven ({type(e).__name__})."
    finally:
        kill_tree(p.proc)
    return {"text": "".join(text), "stop_reason": stop_reason, "stopped": stopped, "denied": denied, "error": error}


def _model_base(name: str) -> str:
    return re.sub(r"(-\d{8})?(\[\w+\])?$", "", name)


def run_claude(argv: list, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
               log=_noop, on_proc=_noop, cwd: Path | None = None, model: str = "", env: dict | None = None, notice=_noop) -> dict:
    """One prompt through Claude Code's print mode (stream-json): the prompt on stdin, text deltas streamed."""
    cwd = cwd or prepare_workdir()
    p = _Proc(argv, child_env(token, port, env), cwd)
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
            if t == "system" and msg.get("subtype") == "init":
                used = str(msg.get("model") or "")
                if model.startswith("claude-") and used.startswith("claude-") and _model_base(used) != _model_base(model):
                    notice(model_notice(model, used[:80]))       # an old name that the CLI itself maps to a newer model
            elif t == "stream_event":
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
                        emit("tool", {"name": clean_tool_name(name), "status": "pending"})
            elif t == "result":
                final = msg.get("result") if isinstance(msg.get("result"), str) else None
                if msg.get("is_error"):
                    error = "The CLI reported an error: " + str(msg.get("result") or msg.get("subtype") or "")[:300]
                break
        if stopped is None and final is None and error is None:
            error = p.ended_message()
    except (OSError, ValueError) as e:
        error = error or f"The CLI could not be driven ({type(e).__name__})."
    finally:
        kill_tree(p.proc)
    # the result text of a failed run is the error itself, never an answer
    out_text = final if final is not None and not error else "".join(text)
    return {"text": out_text, "stop_reason": "end_turn" if final is not None else None, "stopped": stopped, "denied": denied,
            "error": error}


def run_cli(cli_id: str, prompt: str, *, token: str, port: int, emit=_noop, cancel=None, timeout: float = TURN_TIMEOUT,
            log=_noop, on_proc=_noop, which=None, turn_id: str | None = None, model: str = "", effort: str = "",
            system_prompt: str = "", notice=_noop) -> dict:
    """One prompt through the configured CLI, in the empty working folder. A saved model that the CLI refuses is asked
    once more without it, and `notice` says so: never a silent switch."""
    cwd = prepare_workdir(turn_id)
    spec = providers.CLIS.get(cli_id) or {}
    kind = spec.get("kind")
    model, effort = (model or "").strip(), (effort or "").strip()
    deadline = time.monotonic() + timeout
    mcp_cfg = None
    sys_file = None

    def once(use_model: str) -> dict:
        kw = dict(token=token, port=port, emit=emit, cancel=cancel, timeout=max(1.0, deadline - time.monotonic()), log=log,
                  on_proc=on_proc, cwd=cwd, env=env, notice=notice)
        argv = build_command(cli_id, mcp_cfg, which=which, model=use_model, effort=effort, system_prompt_file=sys_file, **opts)
        if kind == "stream-json":
            return run_claude(argv, prompt, **kw, model=use_model)
        if kind == "codex":
            return run_codex(argv, prompt, **kw, model=use_model, effort=effort, system_prompt=system_prompt)
        return run_acp(argv, prompt, **kw, model=use_model, effort=effort)
    try:
        opts, env = {}, None
        if which is None and cli_id in providers.CLIS:
            start, found = program(cli_id)
            opts, env = {"start": start}, discover.child_env(found=found)
        if kind == "stream-json":
            mcp_cfg = write_mcp_config(cwd)
            if system_prompt:
                sys_file = cwd / "lt-system.txt"
                sys_file.write_text(system_prompt, encoding="utf-8")
        res = once(model)
        if model and res.get("error") and not res.get("text") and not res.get("stopped") and model_refused(res["error"]):
            log("cli_model_refused", cli=cli_id, model=model, message=str(res["error"])[:200])
            notice(model_notice(model))
            res = once("")
        return res
    finally:
        if not turn_id:
            for p in (mcp_cfg, sys_file):
                if p is not None:
                    try:
                        p.unlink()
                    except OSError:
                        pass
        cleanup_workdir(cwd if turn_id else None)
