"""What each AI command-line tool on this computer can do now: one honest state, its version and its own list of models.

States: ready, signed_out, too_old, app_only (only the desktop app is installed), not_found, and two for a tool that was
found but cannot be used: blocked (it lies where other people or a downloaded project could change it) and failed (it
does not start or does not answer). Each state carries the one next step.

A probe runs the tool itself with a fixed argument list in the empty working folder, with a short time limit, without a
shell or a window, and never sends a question to a model. "Too old" is not a version table: the tool is started with the
very arguments a turn uses, and a tool that does not know them is too old. Nothing a tool prints is passed on: only the
state, a version number, model names and thinking levels are kept (sign-in answers hold e-mail addresses).

How each tool is asked (checked 2026-12-23 on the real tools unless noted):
  claude    `claude auth status` (exit 0 signed in, 1 not); models from the `initialize` request of the stream-json
            protocol, the documented source of the Agent SDK's supportedModels(); no session is saved
  codex     app-server: `account/read` (account null and requiresOpenaiAuth: signed out) and `model/list`
  agy       `agy login --status` (exit 0 / 1) and `agy models`. Not ACP session/new: it saves an empty conversation
  gemini    ACP session/new, which answers its models or an authentication error (from the docs, not run here)
  opencode  `opencode models` (provider/model per line), else ACP session/new (from the docs, not run here)
"""

from __future__ import annotations

import json
import os
import platform
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from pathlib import Path

import local_paths

from . import acp_client, discover, providers

TIMEOUT = 20.0               # for one tool with all its copies
GRACE = 3.0                  # a copy that answered waits this long for a better placed one that is still starting
NEXT_COPY = 5.0              # a copy that has not answered by then does not hold up the next one
ANSWER = 8.0                 # the page is answered after this; a slower tool follows on the next look
TTL_READY = 60.0             # a sign-out or a new model shows the next time the page is opened
TTL_OTHER = 8.0              # anything else is asked again on every look: the person is fixing it now
TTL_FAILED = 60.0            # a tool that hangs is not started over and over
TTL_SESSION = 6 * 3600.0     # gemini: its list needs a session, which the tool may keep in its history
MAX_MODELS = 400
RANK = {"ready": 0, "signed_out": 1, "too_old": 2, "failed": 3}

_WIN = sys.platform == "win32"
_PS = "powershell -ExecutionPolicy Bypass -Command \"irm {} | iex\""
# The vendors' own commands. `install` runs in a window only when the person presses Install (Windows), else it is shown.
HELP = {
    "claude": {"install": {"win32": _PS.format("https://claude.ai/install.ps1"), "": "curl -fsSL https://claude.ai/install.sh | bash"},
               "signin": ["auth", "login"], "update": "claude update", "url": "https://code.claude.com/docs/en/setup"},
    "codex": {"install": {"win32": _PS.format("https://chatgpt.com/codex/install.ps1"), "": "curl -fsSL https://chatgpt.com/codex/install.sh | sh"},
              "signin": ["login"], "update": "codex update", "url": "https://developers.openai.com/codex/cli"},
    "agy": {"install": {"win32": _PS.format("https://antigravity.google/cli/install.ps1"), "": "curl -fsSL https://antigravity.google/cli/install.sh | bash"},
            "signin": ["login"], "update": "agy update", "url": "https://antigravity.google/docs/cli/install"},
    "gemini": {"install": {"": "npm install -g @google/gemini-cli"}, "signin": [], "update": "npm install -g @google/gemini-cli",
               "url": "https://geminicli.com/docs/get-started/installation"},
    "opencode": {"install": {"win32": "npm install -g @opencode/cli", "": "curl -fsSL https://opencode.ai/install | bash"},
                 "signin": ["auth", "login"], "update": "opencode upgrade", "url": "https://opencode.ai/docs"},
}
WINDOW_INSTALL = ("claude", "codex", "agy")       # self-contained installers; the others need Node.js first
APP_NAME = {"claude": "Claude", "codex": "Codex", "agy": "Antigravity", "opencode": "OpenCode", "gemini": "Gemini"}
HOW = {"manual": "the program you pointed to", "PATH": "on the PATH", "new PATH": "on the PATH of a new window", "installer": "the tool's own installer",
       "app": "the copy inside the desktop app", "extension": "the copy inside the editor extension", "system": "a system folder",
       "folder": "your own bin folder", "npm prefix": "the folder npm reports"}

_OLD = re.compile(r"unknown (option|command|argument|flag|subcommand)|unexpected argument|unrecognized (option|argument|subcommand)"
                  r"|invalid (option|subcommand|choice)|flag provided but not defined|no such (command|option)", re.I)
_AUTH = re.compile(r"auth(entication)? required|not (logged|signed) in|please (log|sign) in|log ?in required|unauthori[sz]ed|no credentials", re.I)
_HALF = re.compile(r"native binary not installed|cannot find module|could not find .{0,40}(binary|package)", re.I)
_VERSION = re.compile(r"(?<![\w.])v?(\d{1,6}(?:\.\d{1,8}){1,3}(?:-[a-z]{1,8}(?:\.\d{1,8})?)?)(?![\w])")
_LEVEL_TAIL = re.compile(r"^(?P<id>.+)-(?P<level>none|minimal|low|medium|high|xhigh|max)$")
_NOT_OFFERED = ("ultra", "persistent")            # Codex levels that start helper agents or endless work, switched off in a turn


class ProbeError(Exception):
    """A state other than ready: (state, detail)."""

    def __init__(self, state: str, detail: str = ""):
        super().__init__(state)
        self.state, self.detail = state, detail


# ------------------------------------------------------------------ running a tool
_procs: set = set()
_stopping = threading.Event()


def _opened_proc(p):
    """Remember a running program, so that stop() can end it."""
    _procs.add(p)
    if _stopping.is_set():                               # stop() may have looked just before
        acp_client.kill_tree(p)
    return p


def stop() -> None:
    """The server ends: end every program that is being asked, and start no other."""
    _stopping.set()
    for p in list(_procs):
        acp_client.kill_tree(p)


def _workdir() -> Path:
    return acp_client.prepare_workdir("probe-" + os.urandom(4).hex())


_NO_NODE = re.compile(r"env: .{0,3}node|node: (command )?not found|exec: node", re.I)


def _late() -> ProbeError:
    return ProbeError("failed", "It did not answer in time. Start it once in a terminal window to see why.")


def _why(text: str, code) -> ProbeError:
    """The state that an unexpected end means. The tool's words are read here and never passed on."""
    if _OLD.search(text):
        return ProbeError("too_old")
    if _AUTH.search(text):
        return ProbeError("signed_out")
    if _NO_NODE.search(text):
        return ProbeError("failed", discover.REFUSED["no node"])
    if _HALF.search(text):
        return ProbeError("failed", "Its installation is incomplete (a package manager may have skipped a step). Install it again.")
    return ProbeError("failed", f"It stopped at once (code {code}). Start it once in a terminal window to see why.")


def _run(argv: list, env: dict, until: float) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of one short command. The whole process tree ends at `until` (time.monotonic)."""
    cwd = p = None
    try:
        if _stopping.is_set():
            raise _late()
        cwd = _workdir()
        p = _opened_proc(acp_client.spawn(discover.check_args(argv), env, cwd))
        try:
            p.stdin.close()
            p.stdin = None
            streams = {}

            def drain(pipe, limit):
                try:
                    data = pipe.read(limit + 1)
                    if len(data) > limit:
                        acp_client.kill_tree(p)
                    streams[pipe] = data
                except OSError:
                    acp_client.kill_tree(p)  # An incomplete stream cannot answer this probe.

            threads = [threading.Thread(target=drain, args=(pipe, cap), daemon=True)
                       for pipe, cap in ((p.stdout, 400_000), (p.stderr, 20_000))]
            for thread in threads:
                thread.start()
            p.wait(timeout=max(0.1, until - time.monotonic()))
            for thread in threads:
                thread.join(timeout=max(0.1, until - time.monotonic()))
            if len(streams) != 2:
                raise _late()
            out, err = streams[p.stdout], streams[p.stderr]
            if len(out) > 400_000 or len(err) > 20_000:
                raise ProbeError("failed", "The command returned too much text.")
        except subprocess.TimeoutExpired:
            raise _late() from None
        finally:
            acp_client.kill_tree(p)
        return p.returncode, out[:400_000].decode("utf-8", "replace"), err[:20_000].decode("utf-8", "replace")
    except RuntimeError as e:
        raise ProbeError("failed", str(e)) from None
    except OSError:
        raise ProbeError("failed", "The system could not start it. Install it again.") from None
    finally:
        _procs.discard(p)
        if cwd is not None:
            acp_client.cleanup_workdir(cwd)


def _talk(argv: list, env: dict, first: list, step, until: float):
    """A JSON-lines conversation: `first` is sent, then step(message, send) sees every message until it answers a value."""
    cwd = p = None
    try:
        if _stopping.is_set():
            raise _late()
        cwd = _workdir()
        p = acp_client._Proc(discover.check_args(argv), env, cwd)
        _opened_proc(p.proc)
        for m in first:
            p.send(m)
        noise: list = []
        while True:
            what, line = p.next_line(None, until)
            if what == "timeout":
                raise _late()
            if what != "line":
                p.proc.wait(timeout=5)
                time.sleep(0.1)                         # the reader thread of stderr
                raise _why("\n".join([*p.stderr, *noise])[:20_000], p.proc.returncode)
            try:
                msg = json.loads(line)
            except ValueError:
                if len(noise) < 50:
                    noise.append(line[:500])
                continue
            if isinstance(msg, dict):
                res = step(msg, p.send)
                if res is not None:
                    return res
    except RuntimeError as e:
        raise ProbeError("failed", str(e)) from None
    except subprocess.TimeoutExpired:
        raise ProbeError("failed", "It did not end.") from None
    except (OSError, ValueError):
        if p is not None and (p.stderr or p.proc.poll() is not None):       # it ended while it was being written to
            time.sleep(0.2)
            raise _why("\n".join(p.stderr), p.proc.poll()) from None
        raise ProbeError("failed", "The system could not start it. Install it again.") from None
    finally:
        if p is not None:
            acp_client.kill_tree(p.proc)
            _procs.discard(p.proc)
        if cwd is not None:
            acp_client.cleanup_workdir(cwd)


def version_of(text: str) -> str:
    m = _VERSION.search(text or "")
    return m.group(1) if m else ""


# ------------------------------------------------------------------ models
def _model(mid, name="", hint="", efforts=None, default=False) -> dict | None:
    """One row of the list, or None when the name could not be passed back to the tool."""
    if not isinstance(mid, str) or not providers._CLI_MODEL_RE.match(mid):
        return None
    levels = None
    if efforts is not None:
        levels = [e for e in efforts if isinstance(e, str) and providers._EFFORT_RE.match(e) and e not in _NOT_OFFERED][:12]
    return {"id": mid, "name": str(name or mid)[:80], "hint": str(hint or "")[:160], "efforts": levels, "default": bool(default)}


def _rows(models) -> list:
    out, seen = [], set()
    for m in models:
        if m and m["id"] not in seen:
            seen.add(m["id"])
            out.append(m)
    return out[:MAX_MODELS]


def parse_claude(models) -> list:
    out = []
    for m in models if isinstance(models, list) else []:
        if not isinstance(m, dict):
            continue
        mid, resolved = m.get("value"), m.get("resolvedModel")
        efforts = m.get("supportedEffortLevels") if m.get("supportsEffort") else []
        hint = " · ".join(x for x in (str(m.get("description") or ""), resolved if resolved and resolved != mid else "") if x)
        out.append(_model(mid, m.get("displayName"), hint, efforts, mid == "default"))
    return _rows(out)


def parse_codex(rows) -> list:
    out = []
    for m in rows if isinstance(rows, list) else []:
        if isinstance(m, dict) and not m.get("hidden"):
            efforts = [e.get("reasoningEffort") for e in m.get("supportedReasoningEfforts") or [] if isinstance(e, dict)]
            out.append(_model(m.get("model") or m.get("id"), m.get("displayName"), m.get("description"), efforts, m.get("isDefault")))
    return _rows(out)


def parse_agy(text: str) -> list:
    """`agy models` prints "id<TAB>name", one line per model and thinking level ("…-high<TAB>… (High)"); a turn sets the two
    apart, so the levels are gathered under their model."""
    order, names, levels = [], {}, {}
    for line in text.splitlines():
        mid, tab, name = line.partition("\t")
        mid, name = mid.strip(), name.strip()
        if not tab or not providers._CLI_MODEL_RE.match(mid):
            continue
        m = _LEVEL_TAIL.match(mid)
        tail = re.search(r"\s*\(([^()]+)\)$", name)
        level = None
        if m and tail and re.sub(r"[^a-z]", "", tail.group(1).lower()) == m.group("level"):
            mid, level, name = m.group("id"), m.group("level"), name[:tail.start()]
        if mid not in names:
            order.append(mid)
            names[mid], levels[mid] = name, []
        if level:
            levels[mid].append(level)
    scale = ["none", "minimal", "low", "medium", "high", "xhigh", "max"]
    return _rows(_model(i, names[i], "", sorted(levels[i], key=scale.index)) for i in order)


def parse_acp(res: dict) -> list:
    """The models of an ACP session: its model option (the stable way), else the older `models` answer."""
    opts = res.get("configOptions") if isinstance(res.get("configOptions"), list) else []
    opt = acp_client._config_option(opts, ("model",))
    level = acp_client._config_option(opts, acp_client._EFFORT_IDS)
    levels = [o.get("value") for o in (level or {}).get("options") or [] if isinstance(o, dict) and o.get("value") != "default"] or None
    if opt:
        flat, stack = [], list(opt["options"])
        while stack:
            o = stack.pop(0)
            if isinstance(o, dict) and isinstance(o.get("options"), list):
                stack[:0] = o["options"]
            elif isinstance(o, dict):
                flat.append(o)
        cur = opt.get("currentValue")
        # the levels belong to the current model; another model may offer others
        return _rows(_model(o.get("value"), o.get("name"), o.get("description"), levels if o.get("value") == cur else None, o.get("value") == cur) for o in flat)
    old = res.get("models") if isinstance(res.get("models"), dict) else {}
    cur = old.get("currentModelId")
    return _rows(_model(o.get("modelId"), o.get("name"), o.get("description"), None, o.get("modelId") == cur)
                 for o in old.get("availableModels") or [] if isinstance(o, dict))


# ------------------------------------------------------------------ one probe per tool: the models, or ProbeError
_AUTH_SINCE = (2, 1, 41)          # `claude auth` exists since then (the vendor's changelog)


def _claude(start: list, env: dict, until: float) -> tuple[str, list]:
    # The version comes first: an older one has no `auth` command and would take the word for a question to the model
    version = version_of(_run([*start, "--version"], env, until)[1])
    has_auth = tuple(int(n) for n in re.findall(r"\d+", version)[:3]) >= _AUTH_SINCE
    argv = [*start, "-p", "--input-format", "stream-json", *acp_client.CLAUDE_FLAGS, "--tools", "", *acp_client.CLAUDE_LIMITS]
    info: dict = {}

    def step(msg, _send):
        if msg.get("type") == "control_response":
            r = msg.get("response") if isinstance(msg.get("response"), dict) else {}
            info.update(r.get("response") if isinstance(r.get("response"), dict) else {})
            return True
        return None
    with ThreadPoolExecutor(1) as pool:
        auth = pool.submit(_run, [*start, "auth", "status"], env, until) if has_auth else None
        _talk(argv, env, [{"type": "control_request", "request_id": "1", "request": {"subtype": "initialize"}}], step, until)
        try:
            signed = json.loads(auth.result()[1]).get("loggedIn") if auth else None
        except (ProbeError, ValueError, AttributeError):
            signed = None
    if signed is None:                                   # the account of the answer above
        acc = info.get("account") if isinstance(info.get("account"), dict) else {}
        signed = bool(acc) and acc.get("tokenSource") != "none"
    if not signed:
        raise ProbeError("signed_out" if has_auth else "too_old")        # its sign-in command came with the later version
    return version, parse_claude(info.get("models"))


def _codex(start: list, env: dict, until: float) -> tuple[str, list]:
    got: dict = {"models": []}

    def step(msg, send):
        mid, res = msg.get("id"), msg.get("result") if isinstance(msg.get("result"), dict) else {}
        if msg.get("method"):
            return None
        if mid == 1:
            if "error" in msg:
                raise ProbeError("too_old")
            got["version"] = version_of(str(res.get("userAgent") or "").replace("/", " "))
            send({"jsonrpc": "2.0", "method": "initialized"})
            send({"jsonrpc": "2.0", "id": 2, "method": "account/read", "params": {"refreshToken": False}})
            send({"jsonrpc": "2.0", "id": 3, "method": "model/list", "params": {"limit": 100, "includeHidden": False}})
        elif mid == 2:
            got["account"] = res
        elif isinstance(mid, int) and mid >= 3:
            got["models"] += res.get("data") if isinstance(res.get("data"), list) else []
            if isinstance(res.get("nextCursor"), str) and mid < 8:
                send({"jsonrpc": "2.0", "id": mid + 1, "method": "model/list",
                      "params": {"limit": 100, "includeHidden": False, "cursor": res["nextCursor"]}})
            else:
                got["done"] = True
        return True if got.get("done") and "account" in got else None
    _talk([*start, *providers.CLIS["codex"]["args"]], env, [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "clientInfo": {"name": "libre-terminal", "version": "1"}, "capabilities": {"experimentalApi": True}}}], step, until)
    acc = got["account"]
    if acc.get("account") is None and acc.get("requiresOpenaiAuth"):
        raise ProbeError("signed_out")
    return got.get("version") or "", parse_codex(got["models"])


def _agy(start: list, env: dict, until: float) -> tuple[str, list]:
    with ThreadPoolExecutor(2) as pool:
        helps = pool.submit(_run, [*start, "acp", "--help"], env, until)
        code, out, err = _run([*start, "login", "--status"], env, until)
        h_code, h_out, h_err = helps.result()
    if not all(a.split("=")[0].lstrip("-") in h_out + h_err for a in providers.CLIS["agy"]["args"]):
        raise _why(h_out + h_err, h_code) if h_code else ProbeError("too_old")
    if code and not _OLD.search(out + err):
        raise ProbeError("signed_out") if code == 1 else _why(out + err, code)
    code, out, err = _run([*start, "models"], env, until)
    models = parse_agy(out)
    if not models and (code or _AUTH.search(out + err)):
        raise _why(out + err, code)
    return "", models


def _acp(start: list, env: dict, until: float, cli: str) -> tuple[str, list]:
    got: dict = {}

    def step(msg, send):
        mid, err = msg.get("id"), msg.get("error") if isinstance(msg.get("error"), dict) else None
        if msg.get("method"):
            if mid is not None:                          # nothing of this computer is offered to the tool
                send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": "Not available"}})
            return None
        if err is not None:
            text = str(err.get("message") or "")
            raise ProbeError("signed_out") if err.get("code") == -32000 or _AUTH.search(text) else _why(text, err.get("code"))
        res = msg.get("result") if isinstance(msg.get("result"), dict) else {}
        if mid == 1:
            info = res.get("agentInfo") if isinstance(res.get("agentInfo"), dict) else {}
            got["version"] = version_of(str(info.get("version") or ""))
            send({"jsonrpc": "2.0", "id": 2, "method": "session/new", "params": {"cwd": str(acp_client.workdir()), "mcpServers": []}})
            return None
        got["models"] = parse_acp(res)
        return True
    acp_client.workdir().mkdir(parents=True, exist_ok=True)
    _talk([*start, *providers.CLIS[cli]["args"]], env, [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": acp_client.ACP_PROTOCOL, "clientCapabilities": acp_client.CLIENT_CAPABILITIES,
        "clientInfo": {"name": "libre-terminal", "version": "1"}}}], step, until)
    return got.get("version") or "", got["models"]


def _opencode(start: list, env: dict, until: float) -> tuple[str, list]:
    try:
        code, out, _ = _run([*start, "models"], env, until)
    except ProbeError:
        code, out = 1, ""
    models = _rows(_model(x.strip()) for x in out.splitlines() if re.fullmatch(r"\s*[\w.-]+/\S+\s*", x)) if code == 0 else []
    if models:
        return "", models
    ver, models = _acp(start, env, until, "opencode")
    if not models:
        raise ProbeError("signed_out")
    return ver, models


def _ask(cli: str, found, until: float | None = None) -> tuple[str, list]:
    """(version, models) of one copy; ProbeError with .version set when it is not ready."""
    until = until or time.monotonic() + TIMEOUT
    env = discover.child_env(acp_client.clean_env(), found)
    start = list(found.argv)
    with ThreadPoolExecutor(1) as pool:
        ver = pool.submit(_run, [*start, "--version"], env, until)
        try:
            v, models = {"claude": _claude, "codex": _codex, "agy": _agy, "opencode": _opencode}.get(
                cli, lambda s, e, u: _acp(s, e, u, cli))(start, env, until)
            err = None
        except ProbeError as e:
            v, models, err = "", [], e
        try:
            v = v or version_of(ver.result()[1])
        except ProbeError:
            pass
    if err is not None:
        err.version = v
        raise err
    return v, models


# ------------------------------------------------------------------ the row of one tool
def _command(cli: str, words: list, found=None) -> str:
    """The command as the person would type it. On macOS and Linux with its place where that is a known one, written from
    ~ (a copy inside an app, an extension or nvm is not on every PATH); a folder of the person's own is never named."""
    exe = providers.CLIS[cli]["exe"]
    if found is not None and found.name.startswith(("~/", "/")):
        at, home = found.path.as_posix(), Path.home().as_posix()
        at = "~" + at[len(home):] if at.startswith(home + "/") else at
        if at.startswith(found.name + "/"):
            exe = at.replace(" ", "\\ ")
    return " ".join([exe, *words])


def next_step(cli: str, state: str, found=None, detail: str = "") -> dict:
    """{text, command?, url?, action?}: the one thing to do now."""
    h, label, app = HELP[cli], providers.CLIS[cli]["label"], APP_NAME[cli]
    install = h["install"].get(sys.platform) or h["install"][""]
    can_install = _WIN and cli in WINDOW_INSTALL
    if state == "ready":
        return {}
    if state == "signed_out":
        words = _command(cli, h["signin"], found)
        text = "Sign in with your own account"
        if cli == "gemini":
            text = "Start gemini once and choose how to sign in"
        out = {"text": text + (". A window opens for it." if _WIN else ", in a terminal window."), "command": words}
        return {**out, "action": "signin"} if _WIN else out
    if state == "too_old":
        if found is not None and found.how in ("app", "extension"):
            return {"text": f"Update the {app} {'app' if found.how == 'app' else 'extension'}, or install the command-line tool."}
        first, *words = h["update"].split()
        return {"text": "Update it", "command": _command(cli, words, found) if first == providers.CLIS[cli]["exe"] else h["update"], "url": h["url"]}
    if state == "blocked":
        return {"text": discover.REFUSED[detail or "shared"], "command": install, "url": h["url"], **({"action": "install"} if can_install else {})}
    if state == "failed":
        return {"text": detail or "Install it again.", "command": install, "url": h["url"]}
    out = {"text": f"Install {label}", "command": install, "url": h["url"], **({"action": "install"} if can_install else {})}
    if state == "app_only":
        out["text"] = f"The {app} app cannot answer other programs. Install {label} beside it" + (
            "; your sign-in is shared." if cli == "agy" else ".")
    if cli == "gemini":
        out["text"] += ". Google moved personal accounts to Antigravity CLI on June 18, 2026; Gemini CLI still serves API keys and company accounts."
    if _WIN and discover.wsl_present():
        out["text"] += " A copy installed inside WSL (Linux) cannot be used from Windows."
    return out


def _probe(cli: str, founds: list) -> tuple[dict, object]:
    """(row, the Found it describes). The best copy wins: an old one on the PATH does not hide a good one elsewhere. Of
    several good ones the best placed wins, also when it starts slowly."""
    until, best, grace = time.monotonic() + TIMEOUT, None, None
    todo, running = list(enumerate([f for f in founds if f.argv][:4])), {}
    pool = ThreadPoolExecutor(4)
    try:
        while todo or running:
            if todo:
                i, f = todo.pop(0)
                running[pool.submit(_ask, cli, f, until)] = (i, f)
            left = NEXT_COPY if todo else None if grace is None else max(0.0, grace - time.monotonic())
            ended, _ = wait(running, timeout=left, return_when=FIRST_COMPLETED)
            for t in ended:
                i, f = running.pop(t)
                try:
                    cand = ((0, i), "ready", "", *t.result(), f)
                except ProbeError as e:
                    cand = ((RANK.get(e.state, 3), i), e.state, e.detail, getattr(e, "version", ""), [], f)
                except Exception:  # noqa: BLE001  (one tool's surprise is that tool's state)
                    cand = ((3, i), "failed", "It could not be checked. Check again.", "", [], f)
                if best is None or cand[0] < best[0]:
                    best = cand
            if best and best[0][0] == 0:
                todo = []
                grace = grace or time.monotonic() + GRACE
                if time.monotonic() >= grace or all(i > best[0][1] for i, _ in running.values()):
                    break
    finally:
        pool.shutdown(wait=False)                        # a copy that hangs is ended by its own time limit
    if best:
        _, state, detail, version, models, f = best
    else:
        f = next((f for f in founds if f.refused), None)
        version, models = "", []
        state = "blocked" if f else "app_only" if any(x.app for x in founds) or discover.desktop_app(cli) else "not_found"
        detail = f.refused if f else ""
    return {"state": state, "version": version, "models": models, "next": next_step(cli, state, f, detail)}, f


def _where(found) -> str:
    if found is None:
        return ""
    return HOW.get(found.how) or (f"kept by {found.how}" if found.how == "T3 Code" else f"installed with {found.how}")


_cache: dict = {}
_locks = {c: threading.Lock() for c in providers.CLIS}


def _base(cli: str) -> dict:
    spec = providers.CLIS[cli]
    return {"id": cli, "label": spec["label"], "command": spec["exe"], "note": spec["note"]}


def row(cli: str, *, force: bool = False, any_age: bool = False) -> dict:
    """The state of one tool. Looking for the program is always done anew; asking it is remembered for a short time, and
    asked again as soon as the program found is another one or was updated. any_age: a ready answer keeps while the
    programs stay the same (before a turn)."""
    with _locks[cli]:
        manual = discover.manual_paths().get(cli)
        founds = discover.find(cli, manual=manual)
        sig = (manual, tuple((f.signature, f.refused, f.app) for f in founds))
        hit = _cache.get(cli)
        if hit and not force and hit["sig"] == sig:
            state = hit["row"]["state"]
            ttl = (TTL_SESSION if cli == "gemini" else TTL_READY) if state == "ready" else TTL_FAILED if state == "failed" else TTL_OTHER
            if state == "ready" and any_age or time.monotonic() - hit["at"] < ttl:
                return hit["row"]
        got, found = _probe(cli, founds)
        discover.choose(cli, found)
        r = {**_base(cli), **got, "available": got["state"] == "ready", "where": _where(found),
             "manual": bool(manual), "checked": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        if manual and not Path(manual).is_file():
            r["manual_gone"] = True
        _cache[cli] = {"sig": sig, "at": time.monotonic(), "row": r}
        return r


_asking: dict = {}
_asking_lock = threading.Lock()


def start(cli: str, *, force: bool = False, any_age: bool = False) -> Future:
    """The running question to this tool, or a new one: a slow tool is never asked twice at once.
    Only a forced one never joins a look that may answer from memory: it follows it (row() holds the tool's lock)."""
    with _asking_lock:
        f = _asking.get(cli)
        if f is None or f.done() or (force and not f.forced):
            f = _asking[cli] = Future()
            f.forced = force

            def work(f=f):
                try:
                    f.set_result(row(cli, force=force, any_age=any_age))
                except BaseException as e:  # noqa: BLE001  (handed to the caller)
                    f.set_exception(e)
            threading.Thread(target=work, daemon=True, name=f"ai-probe-{cli}").start()
        return f


def rows(*, force: bool = False) -> list:
    """Every tool, asked side by side. One that needs longer than ANSWER is given as it was known, marked `pending`."""
    asked = {c: start(c, force=force) for c in providers.CLIS}
    wait(asked.values(), timeout=ANSWER)
    out = []
    for c, f in asked.items():
        if not f.done():
            out.append({**_known(c), "pending": True})
        elif f.exception() is not None:                  # one tool never costs the answer about the others
            out.append({**_base(c), "state": "failed", "available": False, "version": "", "models": [], "where": "", "manual": False,
                        "next": next_step(c, "failed", None, "It could not be checked. Check again.")})
        else:
            out.append(f.result())
    return out


def _known(cli: str) -> dict:
    hit = _cache.get(cli)
    if hit:
        return hit["row"]
    found = next((f for f in discover.find(cli, manual=discover.manual_paths().get(cli), ask_npm=False) if f.argv), None)
    return {**_base(cli), "state": "checking", "available": found is not None, "version": "", "models": [], "next": {}, "where": _where(found)}


def known_rows() -> list:
    """What is known without starting any program: the last states, else whether a program was found ("checking")."""
    return [_known(c) for c in providers.CLIS]


def forget(cli: str | None = None) -> None:
    """Ask again next time (after a turn that failed, or a new choice of program)."""
    for c in [cli] if cli else list(_cache):
        _cache.pop(c, None)


def models_of(cli: str) -> list:
    """The last list of models the tool gave, without asking it."""
    hit = _cache.get(cli)
    return hit["row"]["models"] if hit else []


def effort_gap(cli: str, model: str, effort: str) -> bool:
    """True when the tool itself lists the levels of this model and the saved one is not among them."""
    m = next((m for m in models_of(cli) if m["id"] == model or (not model and m["default"])), None)
    return bool(effort and m and m["efforts"] is not None and effort not in m["efforts"])


# ------------------------------------------------------------------ the program the person points to
def set_program(cli: str, path) -> dict:
    """Check the program at `path`, save it only when it answers as this tool, and return the new row. None: forget it."""
    if cli not in providers.CLIS:
        raise ValueError("Unknown tool.")
    if path is None:
        discover.set_manual_path(cli, None)
    else:
        found = discover.check_manual(cli, path)
        label = providers.CLIS[cli]["label"]
        try:
            _ask(cli, found)
        except ProbeError as e:
            if e.state == "too_old":
                raise ValueError(f"That program is not {label}, or too old for Libre Terminal. Nothing was saved.") from None
            if e.state != "signed_out":
                raise ValueError(f"That program did not answer as {label}. {e.detail} Nothing was saved.".replace("  ", " ")) from None
        discover.set_manual_path(cli, str(found.path))
    discover.choose(cli, None)
    return row(cli, force=True)


# ------------------------------------------------------------------ Sign in / Install, in a window the person sees
_opened: dict = {}


def open_window(cli: str, action: str) -> dict:
    """Windows only: open a console window that runs the tool's own sign-in, or the vendor's own installer. Everything that
    runs is fixed in this file; the request names only the tool and the action."""
    if cli not in providers.CLIS or action not in ("signin", "install"):
        raise ValueError("Unknown action.")
    if not _WIN:
        raise ValueError("Copy the command into a terminal window.")
    if time.monotonic() - _opened.get(cli, -60.0) < 5:
        raise ValueError("A window was opened a moment ago.")
    env = discover.child_env(acp_client.clean_env())
    if action == "signin":
        state = row(cli)["state"]                        # an older program could take the words for a question
        if state != "signed_out":
            raise ValueError("It is signed in already." if state == "ready" else "It cannot be signed in now. Check again.")
        found = discover.launch(cli)
        if found is None:
            raise ValueError("The program is not there any more. Check again.")
        env = discover.child_env(acp_client.clean_env(), found)
        argv = discover.check_args([*found.argv, *HELP[cli]["signin"]])
    else:
        if cli not in WINDOW_INSTALL:
            raise ValueError("Copy the command into a terminal window.")
        url = re.search(r"https://\S+", HELP[cli]["install"]["win32"]).group(0)
        shell = Path(os.environ.get("SYSTEMROOT") or r"C:\Windows") / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        argv = [str(shell), "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                f"Write-Host 'Installing {providers.CLIS[cli]['label']} from {url}'; "
                f"& '{shell}' -NoProfile -ExecutionPolicy Bypass -Command 'irm {url} | iex'; Read-Host 'Finished. Press Enter to close'"]
    _opened[cli] = time.monotonic()
    folder = acp_client.workdir()
    folder.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.Popen(argv, env=env, cwd=str(folder), creationflags=subprocess.CREATE_NEW_CONSOLE, close_fds=True)
    except OSError:
        raise ValueError("The window could not be opened. Copy the command into a terminal window.") from None
    forget(cli)
    return {"opened": True}


# ------------------------------------------------------------------ the report a person can copy
STATE_WORD = {"ready": "ready", "signed_out": "installed, not signed in", "too_old": "installed, too old", "app_only": "only the desktop app is installed",
              "not_found": "not found", "blocked": "found, but not used", "failed": "found, but it does not answer", "checking": "not checked yet"}


def _app_version() -> str:
    try:
        return re.search(r'"(\d[\w.-]*)"', (local_paths.PROJECT / "terminal" / "version.py").read_text(encoding="utf-8")).group(1)
    except (OSError, AttributeError):
        return "?"


def _system_version() -> str:
    if _WIN:                                             # not platform.release(): it asks WMI, which can hang
        return ".".join(str(n) for n in sys.getwindowsversion()[:3])
    m = re.match(r"[\d.]+", platform.release())
    return m.group(0) if m else "?"


def report(host=None) -> str:
    """Why each tool was found or not, in plain lines. Only fixed words, folder templates, counts and version numbers are
    written: no path, user name, account or key can get in. Folders on the PATH that no installer is known for are counted."""
    host = host or discover.Host()
    now, new = discover._env_of(host)
    here = {discover._norm(p) for p in discover._split_path(now.get("PATH", ""), host)}
    there = [discover._norm(p) for p in (discover._split_path(new.get("PATH", ""), host) if host.win else discover._etc_paths(host))]
    system = {"win32": "Windows", "darwin": "macOS"}.get(host.platform, "Linux")
    out = [f"Libre Terminal {_app_version()} · AI tools report · {time.strftime('%Y-%m-%d %H:%M', time.gmtime())} UTC",
           f"System: {system} {_system_version()} · Python {platform.python_version()} · {64 if sys.maxsize > 2**32 else 32}-bit",
           f"PATH: {len(here)} folders in Libre Terminal, {len(set(there))} from the system settings, {len(set(there) - here)} of them new since it started",
           f"Linux inside Windows (WSL): {'set up' if discover.wsl_present() else 'no'}", ""]
    manual = discover.manual_paths()
    for cli, spec in providers.CLIS.items():
        r = (_cache.get(cli) or {}).get("row") or {"state": "checking", "version": "", "models": []}
        founds = discover.find(cli, host, manual=manual.get(cli))
        if any(f.how == "manual" for f in founds):
            founds += discover.find(cli, host)           # the other copies, which are not used while one is chosen
        n = len(r["models"])
        out.append(f"{spec['label']}: {STATE_WORD[r['state']]}" + (f", version {r['version']}" if r["version"] else "") + (f", lists {n} models" if n else ""))
        for f in founds:
            word = "a desktop app's launcher, not the command-line tool" if f.app else {
                "project": "not used: inside a project folder", "shared": "not used: other users can change it",
                "sandbox": "not used: Codex's sandbox accounts can change it",
                "no node": "not used: Node.js is missing", "wrapper": "not used: unreadable script"}.get(f.refused or "", "found")
            place = f.name if f.how != "PATH" else "a folder on the PATH"
            out.append(f"  {word} · {place}" + (f" · .{f.path.suffix.lstrip('.')}" if f.path.suffix.lower() in ('.exe', '.cmd') else ""))
        if manual.get(cli):
            out.append("  a program was chosen by hand" + ("" if Path(manual[cli]).is_file() else ", but it is not there any more"))
        out.append(f"  desktop app: {'installed' if discover.desktop_app(cli, host) else 'not seen'}")
        spots = discover.places(cli, host)
        used = {f.name for f in founds}
        named: dict = {}
        for p in spots:
            if p.how not in ("PATH", "new PATH"):
                named[p.name] = named.get(p.name, False) or p.dir.is_dir()
        nothing = [k for k, there_is in named.items() if there_is and k not in used]
        missing = [k for k, there_is in named.items() if not there_is]
        out.append(f"  looked in {len(spots)} folders. There, but without the tool: {', '.join(nothing) or 'none'}")
        if not founds:
            out.append(f"  not on this computer: {', '.join(missing) or 'none'}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"
