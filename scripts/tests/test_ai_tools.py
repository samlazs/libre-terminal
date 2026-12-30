"""Finding the AI command-line tools and asking them what they can do (terminal/ai/discover.py, probe.py, model_lists.py),
offline: fake homes, registries and PATHs for the mainstream ways to install on Windows, macOS and Linux; fake tools that
answer like the real ones; the refusal to run what somebody else could have put there; and the report without a path."""

import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from _common import ROOT, TMP_LOCAL, check, done

import httpx
from ai import acp_client, discover, http_api, http_client, model_lists, probe, providers, service

WIN = sys.platform == "win32"
# not inside local/: a program there is refused as part of the project. The real path: the finder follows links, and the
# temporary folder is one on macOS (/var) and a short name on some Windows accounts (RUNNER~1)
BASE = Path(tempfile.mkdtemp(prefix="terminal-tools-")).resolve()
atexit.register(shutil.rmtree, BASE, ignore_errors=True)


def make_tmp_dir(prefix: str) -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix, dir=BASE))


SAFE = lambda p: False                                  # noqa: E731  (the access check has its own part below)


def put(p: Path, text: str = "") -> Path:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text or "x", encoding="utf-8")
    if not WIN:
        p.chmod(0o755)
    return p


def windows(name: str, *, path=(), user_path=(), env=None, packages=None, npm=None, cwd=None, trust=SAFE):
    """A fake Windows account: its home, the PATH of the running server and the PATH in the registry."""
    home = make_tmp_dir(f"win-{name}-")
    e = {"USERPROFILE": str(home), "LOCALAPPDATA": str(home / "AppData/Local"), "APPDATA": str(home / "AppData/Roaming"),
         "ProgramFiles": str(home / "PF"), "ProgramData": str(home / "PD"), "Path": ";".join(str(home / p) for p in path)}
    return discover.Host(platform="win32", home=home, env={**e, **(env(home) if env else {})}, trust=trust, npm=npm, packages=packages or {},
                         system={"PATH": ";".join(p if "%" in p else str(home / p) for p in user_path)}, cwd=cwd or home / "elsewhere")


def unix(name: str, plat: str, *, env=None, npm=None, trust=SAFE):
    base = make_tmp_dir(f"{plat}-{name}-")
    home = base / "home"
    home.mkdir()
    return discover.Host(platform=plat, home=home, env=dict(env(home) if env else {}, PATH=""), root=base / "root", trust=trust, npm=npm,
                         cwd=base / "elsewhere")


NPM_JS = '@ECHO off\r\nGOTO start\r\n:find_dp0\r\nSET dp0=%~dp0\r\nEXIT /b\r\n:start\r\nSETLOCAL\r\nCALL :find_dp0\r\n\r\n' \
         'IF EXIST "%dp0%\\node.exe" (\r\n  SET "_prog=%dp0%\\node.exe"\r\n) ELSE (\r\n  SET "_prog=node"\r\n)\r\n\r\n' \
         'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\{}" %*\r\n'
NPM_EXE = '@ECHO off\r\nSET dp0=%~dp0\r\n"%dp0%\\{}"   %*\r\n'
PNPM_JS = '@SETLOCAL\r\n@IF EXIST "%~dp0\\node.exe" (\r\n  "%~dp0\\node.exe"  "%~dp0\\{0}" %*\r\n) ELSE (\r\n  node  "%~dp0\\{0}" %*\r\n)\r\n'


def npm_tool(folder: Path, cli: str, wrapper: str = NPM_JS) -> Path:
    pkg = {"codex": "@openai\\codex\\bin\\codex.js", "gemini": "@google\\gemini-cli\\bundle\\gemini.js",
           "claude": "@anthropic-ai\\claude-code\\bin\\claude.exe", "opencode": "@opencode\\cli\\bin\\opencode.exe"}[cli]
    rel = "node_modules\\" + pkg
    target = put(folder / rel.replace("\\", "/"))
    put(folder / f"{cli}.cmd", (NPM_EXE if rel.endswith(".exe") else wrapper).format(rel))
    put(folder / cli, "#!/bin/sh\n")
    return target


def only(cli: str, host) -> object:
    f = [x for x in discover.find(cli, host) if x.argv]
    return f[0] if f else None


# ---- Windows: every mainstream way, with a server whose own PATH knows none of it
h = windows("registry", user_path=["tools"])
exe = put(h.home / "tools/claude.exe")
f = only("claude", h)
check(f and Path(f.argv[0]) == exe and f.how == "new PATH", "a folder added to PATH after the server started is read from the registry")
h = windows("expand", user_path=["%USERPROFILE%" + os.sep + "mine"])
put(h.home / "mine/codex.exe")
check(only("codex", h) is not None, "%VARIABLES% in the registry's PATH are expanded")
h = windows("quoted", env=lambda home: {"Path": f'"{home / "quoted dir"}";;.;relative\\bin'})
put(h.home / "quoted dir/codex.exe")
check(only("codex", h) and [p.dir for p in discover.places("codex", h) if p.how == "PATH"] == [h.home / "quoted dir"],
      "a quoted PATH entry counts; empty and relative entries (the current folder) never do")

WAYS = [("claude", ".local/bin/claude.exe", "installer"), ("codex", "AppData/Local/Programs/OpenAI/Codex/bin/codex.exe", "installer"),
        ("agy", "AppData/Local/agy/bin/agy.exe", "installer"), ("opencode", ".opencode/bin/opencode.exe", "installer"),
        ("claude", "AppData/Local/Microsoft/WinGet/Links/claude.exe", "winget"), ("claude", "PF/WinGet/Links/claude.exe", "winget"),
        ("claude", "AppData/Local/Microsoft/WinGet/Packages/Anthropic.ClaudeCode_Microsoft.Winget.Source_8wekyb3d8bbwe/claude.exe", "winget"),
        ("agy", "AppData/Local/Microsoft/WinGet/Packages/Google.AntigravityCLI_Microsoft.Winget.Source_8wekyb3d8bbwe/agy.exe", "winget"),
        ("opencode", "scoop/shims/opencode.exe", "scoop"), ("agy", "PD/chocolatey/bin/agy.exe", "chocolatey"),
        ("codex", ".bun/bin/codex.exe", "bun"), ("codex", ".cargo/bin/codex.exe", "cargo"), ("claude", "AppData/Local/Volta/bin/claude.exe", "volta"),
        ("codex", "AppData/Local/OpenAI/Codex/bin/c1c73029cb354520/codex.exe", "app"),
        ("claude", "AppData/Roaming/Claude/claude-code/2.1.260/claude.exe", "app"),
        ("claude", "AppData/Local/Packages/Claude_pzs8sxrjxfjjc/LocalCache/Roaming/Claude/claude-code/2.1.300/claude.exe", "app"),
        ("claude", ".vscode/extensions/anthropic.claude-code-2.1.300-win32-x64/resources/native-binary/claude.exe", "extension"),
        ("codex", ".vscode/extensions/openai.chatgpt-26.1.0-win32-x64/bin/windows-x86_64/codex.exe", "extension")]
for cli, rel, how in WAYS:
    h = windows("way")
    exe = put(h.home / rel)
    f = only(cli, h)
    check(f and Path(f.argv[0]) == exe and f.how == how, f"Windows: {cli} found in {rel} ({f and f.how})")

for content in ("@echo off\nstart relative.exe %*", "x" * 20000):
    h = windows("unresolved")
    put(h.home / "bin/claude.cmd", content)
    check(not only("claude", h), "unresolved or oversized wrapper cannot receive a prompt")

h = windows("newest")
for v in ("2.1.99", "2.1.260", "2.1.100"):
    put(h.home / f"AppData/Roaming/Claude/claude-code/{v}/claude.exe")
check("2.1.260" in only("claude", h).argv[0], "of several versions the highest number is first, not the last by letters")

# the Store's Codex: the package registers no command, so a terminal answers "not recognized"
h = windows("store", packages={})
root = h.home / "PF/WindowsApps/OpenAI.Codex_26.1218.5643.0_x64__2p2nqsd0c76g0"
put(root / "app/Codex.exe")
exe = put(root / "app/resources/codex.exe")
h.packages = {root.name: str(root), "OpenAI.Codex_9.1.0.0_x64__evil0evil0evi": str(h.home / "evil")}
f = only("codex", h)
check(f and Path(f.argv[0]) == exe and f.how == "app", "Codex from the Microsoft Store: the command-line program inside the package is found")

h = windows("t3")
base = h.home / ".t3/tools/antigravity-acp/win32-x64"
put(base / "versions/rel9/agy.exe")
exe = put(base / "versions/rel123/agy.exe")
put(base / "active.json", json.dumps({"releaseId": "rel123"}))
f = only("agy", h)
check(f and Path(f.argv[0]) == exe and f.how == "T3 Code", "the Antigravity CLI another program keeps: its active version")
exe = put(h.home / "AppData/Local/agy/bin/agy.exe")
check(Path(only("agy", h).argv[0]) == exe, "the official installer's copy comes first")

if WIN:                                                 # the wrappers are read with Windows path rules
    for label, folder, wrapper in (("npm", "AppData/Roaming/npm", NPM_JS), ("pnpm", "AppData/Local/pnpm", PNPM_JS), ("yarn", "AppData/Local/Yarn/bin", NPM_JS),
                                   ("nvm", "AppData/Local/nvm/v22.13.1", NPM_JS), ("fnm", "AppData/Roaming/fnm/node-versions/v24.1.0/installation", NPM_JS),
                                   ("scoop", "scoop/persist/nodejs/bin", NPM_JS)):
        h = windows(label)
        node = put(h.home / "PF/nodejs/node.exe")
        target = npm_tool(h.home / folder, "codex", wrapper)
        f = only("codex", h)
        check(f and f.how == label and [Path(a) for a in f.argv] == [node, target], f"{label}: the .cmd wrapper is read, node starts the script itself ({f and f.argv})")
    h = windows("npm-exe")
    target = npm_tool(h.home / "AppData/Roaming/npm", "claude")
    check([Path(a) for a in only("claude", h).argv] == [target], "npm: a wrapper around a native program starts that program, without Node.js")
    h = windows("nonode")
    npm_tool(h.home / "AppData/Roaming/npm", "gemini")
    f = discover.find("gemini", h)
    check(len(f) == 1 and f[0].argv is None and f[0].refused == "no node", "npm: a script without any Node.js is reported, not started")
    h = windows("scoop-shim")
    target = npm_tool(h.home / "scoop/persist/nodejs/bin", "claude")
    put(h.home / "scoop/shims/claude.cmd", f'@"{h.home}\\scoop\\persist\\nodejs\\bin\\claude.cmd" %*\r\n')
    check([Path(a) for a in only("claude", h).argv] == [target], "scoop: a wrapper around a wrapper is followed")
    check(discover.check_manual("claude", str(h.home / "scoop/persist/nodejs/bin/claude"), h).argv == [str(target)], "by hand: npm's file without an extension stands for the .cmd beside it")
    h = windows("plain-cmd")
    put(h.home / "AppData/Local/Volta/bin/codex.cmd", "@echo off\r\nvolta run %~n0 %*\r\n")
    f = only("codex", h)
    check(f and f.argv == [str(h.home / "AppData/Local/Volta/bin/codex.cmd")], "volta: its own wrapper runs as it is")
    argv = acp_client.build_command("codex", start=f.argv)
    check(argv[1] == "app-server" and not any(c in a for a in argv for c in '"&|<>^%!'), "the arguments of a turn hold nothing a command interpreter would read")
    try:
        discover.check_args(["x.cmd", "a&calc"])
        check(False, "special characters never reach a .cmd wrapper")
    except RuntimeError:
        check(True, "special characters never reach a .cmd wrapper")
    # a custom npm prefix on a drive of its own, on no PATH: npm is asked, .npmrc is never read
    asked = []
    h = windows("prefix", npm=lambda node, cli: asked.append((node, cli)) or str(h.home / "D/my npm"))
    put(h.home / "PF/nodejs/node.exe")
    put(h.home / "PF/nodejs/node_modules/npm/bin/npm-cli.js")
    put(h.home / ".npmrc", "//registry.npmjs.org/:_authToken=SECRET\nprefix=D:\\x\n")
    check(only("codex", h) is None and len(asked) == 1, "npm is asked for its folder when nothing else was found")
    npm_tool(h.home / "D/my npm", "codex")
    f = only("codex", h)
    check(f and f.how == "npm prefix", "a tool in a custom npm prefix is found, and found right after it is installed")
    src = (ROOT / "terminal/ai/discover.py").read_text(encoding="utf-8")
    check('".npmrc"' not in src and "credentials" not in src.lower().replace("credentials and", ""), "no credential file is named in the finder")

# ---- a desktop app is not a command-line tool
h = windows("agy-app")
put(h.home / "AppData/Local/Programs/antigravity/Antigravity.exe")
check(discover.find("agy", h) == [] and discover.desktop_app("agy", h), "the Antigravity app alone: seen as an app, no tool")
put(h.home / "AppData/Local/Programs/Antigravity/bin/agy.cmd", '@echo off\r\nset ELECTRON_RUN_AS_NODE=1\r\n"%~dp0..\\Antigravity.exe" %*\r\n')
h.env["Path"] = str(h.home / "AppData/Local/Programs/Antigravity/bin")
f = discover.find("agy", h)
check(len(f) == 1 and f[0].app and f[0].argv is None, "the editor's own agy command opens a window: never started")
h = windows("alias", path=["AppData/Local/Microsoft/WindowsApps"])
put(h.home / "AppData/Local/Microsoft/WindowsApps/claude.exe")
f = discover.find("claude", h)
check(f[0].app and only("claude", h) is None, "the alias an old Claude Desktop registers as claude.exe is never started")
cli_exe = put(h.home / ".local/bin/claude.exe")
check(Path(only("claude", h).argv[0]) == cli_exe, "the alias does not hide the real tool behind it")
h = unix("app", "darwin")
put(h.root / "Applications/Antigravity.app/Contents/Info.plist")
check(discover.desktop_app("agy", h) and not discover.desktop_app("claude", h), "macOS: the app bundle is seen")

# ---- macOS and Linux with the bare PATH of a windowless start
for plat, cli, rel, how in (
        ("darwin", "claude", "~/.local/bin/claude", "installer"), ("darwin", "claude", "/opt/homebrew/bin/claude", "homebrew"),
        ("darwin", "codex", "/usr/local/bin/codex", "system"), ("darwin", "codex", "/Applications/Codex.app/Contents/Resources/codex", "app"),
        ("darwin", "claude", "~/Library/Application Support/Claude/claude-code/2.1.78/claude.app/Contents/MacOS/claude", "app"),
        ("darwin", "gemini", "~/.nvm/versions/node/v22.1.0/bin/gemini", "nvm"), ("darwin", "gemini", "/opt/local/bin/gemini", "macports"),
        ("darwin", "gemini", "~/Library/pnpm/gemini", "pnpm"), ("linux", "agy", "~/.local/bin/agy", "installer"),
        ("linux", "opencode", "~/.opencode/bin/opencode", "installer"), ("linux", "codex", "~/.npm-global/bin/codex", "npm"),
        ("linux", "codex", "~/.volta/bin/codex", "volta"), ("linux", "codex", "~/.asdf/shims/codex", "asdf"),
        ("linux", "codex", "~/.local/share/mise/shims/codex", "mise"), ("linux", "claude", "/usr/bin/claude", "system"),
        ("linux", "claude", "/home/linuxbrew/.linuxbrew/bin/claude", "homebrew"), ("linux", "gemini", "/snap/bin/gemini", "snap"),
        ("linux", "gemini", "~/.local/share/fnm/node-versions/v22.0.0/installation/bin/gemini", "fnm"), ("linux", "codex", "~/.bun/bin/codex", "bun")):
    h = unix("way", plat)
    exe = put(h.home / rel[2:] if rel.startswith("~/") else h.root / rel[1:])
    f = only(cli, h)
    check(f and Path(f.argv[0]) == exe and f.how == how, f"{plat}: {cli} found in {rel} ({f and f.how})")
h = unix("etc", "darwin")
put(h.root / "etc/paths.d/60-tools", "/opt/tools/bin\n")
exe = put(h.root / "opt/tools/bin/codex")
check(only("codex", h) and Path(only("codex", h).argv[0]) == exe, "macOS: the folders of /etc/paths.d count, though an app started from the Dock lacks them")

# by hand: folders that are git checkouts themselves (Homebrew, nvm)
h = unix("brew", "darwin")
for rel in ("root/opt/homebrew/bin/claude", "home/.nvm/versions/node/v22.1.0/bin/claude"):
    exe = put(h.home.parent / rel)
for d in (h.root / "opt/homebrew", h.home / ".nvm"):
    (d / ".git").mkdir()
    exe = next(d.rglob("claude"))
    check(discover.check_manual("claude", str(exe), h).argv == [str(exe)], f"by hand: a program in {d.name} is no project file")
mine = put(h.home / "code/x/claude")
(h.home / "code/.git").mkdir()
try:
    discover.check_manual("claude", str(mine), h)
    check(False, "by hand: a program inside a project is refused")
except ValueError as e:
    check("project" in str(e), "by hand: a program inside a project is refused")
ext = discover.Found("nvm", "~/.nvm", Path.home() / ".nvm/versions/node/v22.1.0/bin/codex")
check(probe._command("codex", ["login"], ext) == "~/.nvm/versions/node/v22.1.0/bin/codex login"
      and probe._command("codex", ["login"], discover.Found("nvm", "NVM_DIR", Path.home() / "Clients/codex")) == "codex login",
      "a copy that is on no PATH is named with its place, a folder of the person's own never is")
check(probe.next_step("codex", "too_old", ext)["command"] == "~/.nvm/versions/node/v22.1.0/bin/codex update"
      and probe.next_step("gemini", "too_old", ext)["command"].startswith("npm install"), "the update command names the same place; npm's own command stays")
check(probe._why("env: node: No such file or directory", 127).detail == discover.REFUSED["no node"], "a script without Node.js says that Node.js is missing")

# ---- never from a project, the current folder, or a place others can change
h = windows("project", path=["code/site/node_modules/.bin", "repo/tools", "here"], cwd=None)
h.cwd = h.home / "here"
for d in ("code/site/node_modules/.bin", "repo/tools", "here"):
    put(h.home / d / "claude.exe")
(h.home / "repo/.git").mkdir()
f = discover.find("claude", h)
check([x.refused for x in f] == ["project"] * 3 and all(x.argv is None for x in f), f"PATH entries inside projects and the current folder are not used ({[x.refused for x in f]})")
# a home folder that is kept in git and reached through a link (or a Windows short name) is still the home folder, not a project
h = windows("linked", path=["tools"])
put(h.home / "tools/claude.exe")
(h.home / ".git").mkdir()
link = h.home.with_name(h.home.name + "-link")
if WIN:
    import _winapi
    _winapi.CreateJunction(str(h.home), str(link))
else:
    link.symlink_to(h.home, target_is_directory=True)
h.home, h.env["Path"] = link, str(link / "tools")
check(only("claude", h) is not None, f"a program in a linked home folder kept in git: used ({[x.refused for x in discover.find('claude', h)]})")
(link.rmdir if WIN else link.unlink)()
for name, rel in (("NPM_CONFIG_PREFIX", ""), ("PNPM_HOME", ""), ("PNPM_HOME", "bin"), ("NVM_SYMLINK", ""), ("BUN_INSTALL", "bin"), ("VOLTA_HOME", "bin")):
    h = windows("variable", env=lambda home: {name: str(home / "repo/tools")})
    exe = put(h.home / "repo/tools" / rel / "claude.exe")
    check(only("claude", h) is not None, f"{name} names a folder of its own: used")
    (h.home / "repo/.git").mkdir()
    check(only("claude", h) is None, f"{name} names a folder in a project: not used")
h = windows("cli-path", env=lambda home: {"CODEX_CLI_PATH": str(home / "repo/codex.exe")})
put(h.home / "repo/codex.exe")
(h.home / "repo/.git").mkdir()
check(only("codex", h) is None, "CODEX_CLI_PATH names a program in a project: not used")
h = windows("dot", env=lambda home: {"NPM_CONFIG_PREFIX": ".", "PNPM_HOME": "tools"})
check(not [p for p in discover.places("claude", h) if not p.dir.is_absolute()], "a variable that is no full path (the current folder) is not used")
h = unix("nvm-dir", "linux", env=lambda home: {"NVM_DIR": str(home / "tools/nvm")})
exe = put(h.home / "tools/nvm/versions/node/v22.1.0/bin/claude")
(h.home / "tools/nvm/.git").mkdir()
check(only("claude", h) is None, "an arbitrary checkout named directly by NVM_DIR is refused")
put(h.home / "tools/nvm/nvm.sh")
check(only("claude", h) is not None, "NVM_DIR is a git checkout itself: used")
(h.home / "tools/.git").mkdir()
check(only("claude", h) is None, "NVM_DIR inside a project: not used")
h = unix("asdf-dir", "linux", env=lambda home: {"ASDF_DATA_DIR": str(home / "tools/asdf")})
put(h.home / "tools/asdf/shims/claude")
(h.home / "tools/asdf/.git").mkdir()
check(only("claude", h) is not None, "ASDF_DATA_DIR is a git checkout itself: used")
(h.home / "tools/.git").mkdir()
check(only("claude", h) is None, "ASDF_DATA_DIR inside a project: not used")
h = windows("below", path=["bin"])
put(h.home / "bin/repo/claude.exe")
put(h.home / "bin/claude.cmd", '@"%~dp0\\repo\\claude.exe" %*\r\n')
check(only("claude", h) is not None, "a wrapper that starts a program in a folder below it: used")
(h.home / "bin/repo/.git").mkdir()
check([x.refused for x in discover.find("claude", h)] == ["project"], "a wrapper that starts a program in a project below it: refused")
# such a wrapper names its program with a drive letter, which a path made on another system does not have
for where, ok in (("AppData/Local/Yarn/Data/global/node_modules/.bin", True), ("repo/tools", False)) if WIN else ():
    h = windows("wrapper")
    put(h.home / where / "claude.exe")
    put(h.home / "AppData/Local/Yarn/bin/claude.cmd", f'@"{h.home / where / "claude.exe"}" %*\r\n')
    (h.home / "repo/.git").mkdir(parents=True, exist_ok=True)
    f = discover.find("claude", h)
    check(bool(f[0].argv) == ok and f[0].refused == (None if ok else "project"), f"a wrapper in a good place that starts a program in {where.split('/')[0]}: {'used' if ok else 'refused'}")
h = windows("dotfiles", path=["bin"])
(h.home / ".git").mkdir()
put(h.home / "bin/claude.exe")
check(only("claude", h) is not None, "a home folder kept in git is not a project")
check(discover.project_folder(ROOT / "terminal", h), "the Libre Terminal folder itself is never used")
h = windows("shared", trust=lambda p: "npm" in str(p))
put(h.home / "AppData/Roaming/npm/claude.exe")
f = discover.find("claude", h)
check(f[0].refused == "shared" and f[0].argv is None, "a program others can change is found, named and not started")

box = make_tmp_dir("acl-")
mine = put(box / "mine/claude.exe" if WIN else box / "mine/claude")
real_check = discover._win_writable_by_others if WIN else None
if WIN:                                                  # judged from this folder down: the temporary folder above it is not ours to vouch for
    subprocess.run(["icacls", str(box), "/inheritance:r", "/grant:r", f"*{discover._win()[4]}:(OI)(CI)F"], capture_output=True, check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    discover._win_writable_by_others = lambda p, mask, besides=frozenset(): (
        real_check(p, mask, besides) if discover._under(Path(p), box) or not discover._under(box, Path(p)) else False)
    check(not discover.writable_by_others(mine), "real access check: a file in the person's own temporary folder is theirs alone")
    everyone = "*S-1-1-0"
    for what, target, right in (("the file", mine, "(M)"), ("its folder", mine.parent, "(M)"), ("a folder above it", box, "(F)")):
        subprocess.run(["icacls", str(target), "/grant", f"{everyone}:{right}"], capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
        check(discover.writable_by_others(mine), f"real access check: Everyone may change {what}")
        subprocess.run(["icacls", str(target), "/remove:g", everyone], capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    check(not discover.writable_by_others(mine), "real access check: safe again after the right is taken away")
    subprocess.run(["icacls", str(mine), "/grant", f"{everyone}:(RX)"], capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    check(not discover.writable_by_others(mine), "real access check: reading and running is not changing")
    check(not discover.writable_by_others(Path(os.environ["SYSTEMROOT"]) / "System32" / "cmd.exe"), "real access check: Windows' own programs are safe")
    subprocess.run(["icacls", str(mine), "/grant", f"{everyone}:(M)"], capture_output=True, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    here = discover.Host()
    with patch.object(discover, "_codex_sids", return_value=frozenset({"S-1-1-0"})):
        check(discover.refusal("installer", mine, here) == "sandbox", "only Codex's sandbox accounts can change it: not run, and that reason is given")
    with patch.object(discover, "_codex_sids", return_value=frozenset({"S-1-5-32-545"})):
        check(discover.refusal("installer", mine, here) == "shared", "any other account: the general reason")
    masks: list = []
    with patch.object(discover, "_win_writable_by_others", side_effect=lambda p, mask, besides: masks.append((p, mask)) and False):
        discover.writable_by_others(mine)
    check(all(bool(m & 0x10000) == (Path(p) != Path(p).parent) and m & 0xC0000 == 0xC0000 for p, m in masks) and len(masks) > 3,
          "only the right to delete is left out, and only at the top of a drive")
    check(discover.writable_by_others(box / "missing.exe"), "what cannot be checked counts as unsafe")
    discover._win_writable_by_others = real_check
else:
    for d in (mine, mine.parent, box):
        old = d.stat().st_mode
        d.chmod(0o777)
        check(discover.writable_by_others(mine), "real access check: writable by all")
        d.chmod(old & 0o777)
with patch.object(discover.os, "getuid", return_value=1000, create=True), patch.dict(sys.modules, {
        "grp": SimpleNamespace(getgrgid=lambda g: SimpleNamespace(gr_name="nixbld", gr_mem=["nixbld1"])), "pwd": SimpleNamespace(getpwuid=lambda u: SimpleNamespace(pw_name="me"))}):
    unsafe = [discover._unix_writable_by_others(Path("/nix/store"), SimpleNamespace(st_mode=m, st_uid=u, st_gid=30000))
              for m, u in ((0o1775, 0), (0o775, 0), (0o1777, 0), (0o777, 0), (0o755, 1001), (0o755, 1000))]
check(unsafe == [False, True, False, True, True, False], f"modes: a sticky folder, one others may write to, another owner ({unsafe})")
me = "S-1-5-21-1-2-3-1001"
check([discover._other_user(s, me) for s in (me, "S-1-5-18", "S-1-5-32-544", "S-1-5-21-1-2-3-500", "S-1-5-32-545", "S-1-5-11", "S-1-5-21-1-2-3-1002", "S-1-5-21-1-2-3-513")]
      == [False, False, False, False, True, True, True, True], "accounts: the person, the system and administrators against everybody else")

# ---- fake tools that speak the real protocols
FAKE = make_tmp_dir("fake-tools-") / "tool.py"
FAKE.write_text(r'''
import json, os, sys, time
cli, mode, args = sys.argv[1], sys.argv[2], sys.argv[3:]
def w(o): sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()
def die(text, code): sys.stderr.write(text + "\n"); sys.exit(code)
gate = os.environ["FAKE_LOG"] + ".lock"                 # two of these start at once, and Windows can mix their lines
for _ in range(500):
    try: os.mkdir(gate); break
    except OSError: time.sleep(0.01)
with open(os.environ["FAKE_LOG"], "a", encoding="utf-8") as f:
    f.write(json.dumps({"cli": cli, "args": args, "cwd": os.getcwd(), "files": os.listdir("."), "token": os.environ.get("LT_TURN_TOKEN")}) + "\n")
os.rmdir(gate)
if mode == "hang": time.sleep(60)
if mode == "helper":
    import subprocess
    subprocess.Popen([sys.executable, "-c", "import time; time.sleep(25)"])
    print("2.1.357", flush=True)
    os._exit(0)
if mode == "half": die("Error: claude native binary not installed.", 1)
if mode == "crash": die("boom at C:\\Users\\someone\\secret", 3)
if args == ["--version"] and mode == "ancient": print("2.0.76 (Claude Code)"); sys.exit(0)
if args == ["--version"]: print("2.1.357 (Claude Code)" if cli == "claude" else cli + "-cli 0.180.0"); sys.exit(0)
MAIL = "person@example.com"
if cli == "claude":
    if args[:2] == ["auth", "status"]:
        print(json.dumps({"loggedIn": mode != "out", "email": MAIL})); sys.exit(1 if mode == "out" else 0)
    if mode == "old": die("error: unknown option '--strict-mcp-config'", 1)
    m = json.loads(sys.stdin.readline())
    w({"type": "system", "subtype": "hello"})
    names = [("default", "Default (recommended)", "claude-opus-9"), ("opus", "Opus 9", "claude-opus-9"), ("bad name;", "x", "x")]
    if os.path.exists(os.environ["FAKE_LOG"] + ".new"): names.append(("claude-brandnew-1", "Brandnew 1", None))
    w({"type": "control_response", "response": {"subtype": "success", "request_id": "1", "response": {"account": {"tokenSource": "none"} if mode == "ancient" else {"email": MAIL}, "models": [
        {"value": v, "displayName": n, "resolvedModel": r, "description": "d", "supportsEffort": True, "supportedEffortLevels": ["low", "high"]} for v, n, r in names]}}})
    time.sleep(30)
if cli == "codex":
    if mode == "old": die("error: unexpected argument '--stdio' found", 2)
    while True:
        m = json.loads(sys.stdin.readline())
        i, meth = m.get("id"), m.get("method")
        if meth == "initialize": w({"id": i, "result": {"userAgent": "libre-terminal/0.180.0 (Windows)", "codexHome": "C:\\Users\\someone"}}); w({"method": "remoteControl/status/changed", "params": {}})
        elif meth == "account/read": w({"id": i, "result": {"account": None if mode == "out" else {"type": "chatgpt", "email": MAIL}, "requiresOpenaiAuth": mode != "gateway"}})
        elif meth == "model/list" and not m["params"].get("cursor"):
            w({"id": i, "result": {"nextCursor": "2", "data": [{"model": "gpt-9", "displayName": "GPT-9", "isDefault": True, "hidden": False,
              "supportedReasoningEfforts": [{"reasoningEffort": e} for e in ("low", "brandnewlevel", "ultra", "persistent")]}, {"model": "gpt-hidden", "hidden": True}]}})
        elif meth == "model/list": w({"id": i, "result": {"nextCursor": None, "data": [{"model": "gpt-9-mini", "displayName": "GPT-9 mini", "supportedReasoningEfforts": []}]}})
if cli == "agy":
    if args == ["acp", "--help"]: die("Usage: agy acp\n" + ("" if mode == "old" else "  --include-default-customizations\n  --disable-telemetry"), 0)
    if args == ["login", "--status"]:
        print("Not signed in" if mode == "out" else "Signed in as " + MAIL); sys.exit(1 if mode == "out" else 0)
    if args == ["models"]:
        print("Fetching available models...\ngem-4-high\tGem 4 (High)\ngem-4-low\tGem 4 (Low)\norchestrator\tOrchestrator\ngem-flow\tGem flow"); sys.exit(0)
if cli in ("gemini", "opencode"):
    if args == ["models"]:
        print("anthropic/claude-x\nollama/qwen:14b\nnot a model line") if mode != "out" else None; sys.exit(0)
    if mode == "old": die("Unknown argument: acp", 1)
    while True:
        m = json.loads(sys.stdin.readline())
        if m["method"] == "initialize": w({"id": m["id"], "result": {"agentInfo": {"version": "0.9.1"}}})
        elif mode == "out": w({"id": m["id"], "error": {"code": -32000, "message": "Authentication required"}} if cli == "gemini" else {"id": m["id"], "result": {"sessionId": "s"}})
        else: w({"id": m["id"], "result": {"sessionId": "s", "models": {"currentModelId": "g-pro", "availableModels": [{"modelId": "g-pro", "name": "G Pro"}, {"modelId": "g-flash", "name": "G Flash"}]}}})
''', encoding="utf-8")
LOG = FAKE.with_suffix(".log")
os.environ["FAKE_LOG"] = str(LOG)


def fake(cli, mode="ok", how="PATH"):
    return discover.Found(how, how, Path(sys.executable), [sys.executable, str(FAKE), cli, mode])


def look(cli, *founds, app=False, force=True):
    with patch.object(discover, "find", return_value=list(founds)), patch.object(discover, "desktop_app", return_value=app):
        return probe.row(cli, force=force)


for cli in providers.CLIS:
    r = look(cli, fake(cli))
    check(r["state"] == "ready" and r["available"] and r["models"] and r["next"] == {} and r["version"], f"{cli}: ready, with its own models and version ({r['state']}, {r['version']})")
    r = look(cli, fake(cli, "out"))
    check(r["state"] == "signed_out" and not r["available"] and r["next"]["command"].startswith(cli), f"{cli}: installed but not signed in, with the command to sign in ({r['state']})")
    if cli != "opencode":
        r = look(cli, fake(cli, "old"))
        check(r["state"] == "too_old" and r["next"]["command"], f"{cli}: installed but too old, with the command to update ({r['state']})")
    r = look(cli, fake(cli, "crash"))
    check(r["state"] == "failed" and "someone" not in json.dumps(r), f"{cli}: a tool that fails says so, without the tool's own words ({r['state']})")
lines = [json.loads(x) for x in LOG.read_text(encoding="utf-8").splitlines()]
check(all(x["files"] == [] and x["token"] is None and not Path(x["cwd"]).is_relative_to(ROOT) and not Path(x["cwd"]).exists() for x in lines),
      "every probe ran in an empty disposable folder outside the project, without a turn token")
held = acp_client.prepare_workdir("held")
holder = subprocess.Popen([sys.executable, "-c", "import sys, time; print(1, flush=True); time.sleep(0.6)"], cwd=held, stdout=subprocess.PIPE)
holder.stdout.readline()
acp_client.cleanup_workdir(held)
check(not held.exists(), "a folder its program still holds for a moment is removed all the same")
holder.communicate(timeout=10)
check("incomplete" in look("claude", fake("claude", "half"))["next"]["text"], "an npm install that skipped its last step is named")
r = look("claude", fake("claude"))
check([(m["id"], m["efforts"], m["default"]) for m in r["models"]] == [("default", ["low", "high"], True), ("opus", ["low", "high"], False)],
      "claude: aliases, levels and default from the tool; a name that could not be an argument is left out")
LOG.write_text("", encoding="utf-8")
r = look("claude", fake("claude", "ancient"))
check(r["state"] == "too_old" and not any("auth" in json.loads(x)["args"] for x in LOG.read_text(encoding="utf-8").splitlines()),
      "claude: a version without `auth` never gets that word, which it would take for a question to the model")
r = look("codex", fake("codex"))
check([(m["id"], m["efforts"]) for m in r["models"]] == [("gpt-9", ["low", "brandnewlevel"]), ("gpt-9-mini", [])],
      "codex: all pages of model/list, no hidden model, a new level appears by itself, helper-agent levels are left out")
check(look("codex", fake("codex", "gateway"))["state"] == "ready", "codex: a provider without an OpenAI account is ready")
r = look("agy", fake("agy"))
check([(m["id"], m["name"], m["efforts"]) for m in r["models"]] == [("gem-4", "Gem 4", ["low", "high"]), ("orchestrator", "Orchestrator", []), ("gem-flow", "Gem flow", [])],
      "agy: levels gathered under their model, a name that only ends alike stays whole")
check([m["id"] for m in look("opencode", fake("opencode"))["models"]] == ["anthropic/claude-x", "ollama/qwen:14b"], "opencode: provider/model names only")
check("person@example.com" not in json.dumps(probe.rows.__doc__) + json.dumps([v["row"] for v in probe._cache.values()]), "no account name is kept")

try:
    probe._run([sys.executable, "-c", "print('x'*410000)"], dict(os.environ), time.monotonic()+5)
    check(False, "oversized diagnostic refused")
except probe.ProbeError as e:
    check(e.state == "failed", "oversized diagnostic refused")
with patch.object(probe, "TIMEOUT", 1.0):
    t = time.monotonic()
    try:
        probe._run([sys.executable, str(FAKE), "claude", "hang"], dict(os.environ), t + 1.0)
        check(False, "a tool that hangs is ended")
    except probe.ProbeError as e:
        check(e.state == "failed" and time.monotonic() - t < 15, "a tool that hangs is ended")
    for what, ask in (("one command", lambda until: probe._run([sys.executable, str(FAKE), "claude", "helper"], dict(os.environ), until)),
                      ("a conversation", lambda until: probe._talk([sys.executable, str(FAKE), "claude", "helper"], dict(os.environ), [], lambda m, send: None, until))):
        t = time.monotonic()
        try:
            ask(t + 2.0)
            check(False, f"{what}: a tool that ended and left a helper on its pipes is given up in time")
        except probe.ProbeError as e:
            check(e.state == "failed" and time.monotonic() - t < 12, f"{what}: a tool that ended and left a helper on its pipes is given up in time ({time.monotonic() - t:.1f} s)")

with patch.object(probe, "TIMEOUT", 8.0), patch.object(probe, "NEXT_COPY", 0.3), patch.object(probe, "GRACE", 0.3):
    t = time.monotonic()
    r = look("claude", fake("claude", "hang"), fake("claude", "ok", "installer"))
    check(r["state"] == "ready" and time.monotonic() - t < 7, "a copy that hangs does not hold up the good one behind it")
    t = time.monotonic()
    r = look("opencode", fake("opencode", "hang"), fake("opencode", "hang", "installer"))
    check(r["state"] == "failed", "two hanging copies: said once")
limits: list = []
with patch.object(probe, "_ask", side_effect=lambda cli, f, until: limits.append(until) or time.sleep(0.05) or (_ for _ in ()).throw(probe.ProbeError("failed", "x"))):
    look("codex", fake("codex"), fake("codex", "ok", "installer"))
check(len(limits) == 2 and limits[0] == limits[1], "all copies of a tool share one time limit")


def slow(cli, f, until):
    time.sleep(0.6 if f.how == "PATH" else 0.05)
    return f.how, []


with patch.object(probe, "NEXT_COPY", 0.1), patch.object(probe, "_ask", side_effect=slow):
    r = look("codex", fake("codex"), fake("codex", "ok", "extension"))
    check(r["version"] == "PATH", "a better placed copy that starts slowly still comes first")
    with patch.object(probe, "GRACE", 0.1):
        check(look("codex", fake("codex"), fake("codex", "ok", "extension"))["version"] == "extension", "but it is not waited for without end")
with patch.object(discover, "find", side_effect=lambda cli, *a, **k: [fake(cli)]), patch.object(probe, "_workdir", side_effect=FileExistsError):
    check({r["state"] for r in probe.rows(force=True)} == {"failed"}, "a working folder that cannot be made is a state, not an error")
probe.forget()
with patch.object(probe, "row", side_effect=lambda c, **k: (_ for _ in ()).throw(ValueError("x")) if c == "agy" else {"id": c, "state": "ready"}):
    got = {r["id"]: r["state"] for r in probe.rows()}
gate, seen = threading.Event(), []
with patch.object(probe, "row", side_effect=lambda c, **k: seen.append(k["force"]) or gate.wait(10) and {}):
    a, b, c = probe.start("agy", any_age=True), probe.start("agy", force=True), probe.start("agy", force=True)
    gate.set()
    for x in (a, b, c):
        x.result(timeout=10)
check(a is not b and b is c and sorted(seen) == [False, True], "Check again never gets the remembered answer of a look that is under way")
real_mkdir, fails = Path.mkdir, [1]
with patch.object(Path, "mkdir", lambda self, *a, **k: real_mkdir(self, *a, **k) if not fails or fails.pop() is None else (_ for _ in ()).throw(FileExistsError())):
    d = acp_client.prepare_workdir("probe-again")
check(d.is_dir() and not fails, "a working folder that another check just removed is made again")
acp_client.cleanup_workdir(d)
check(got == {**dict.fromkeys(providers.CLIS, "ready"), "agy": "failed"}, "an unexpected error of one tool leaves the others their answer")
probe.forget()
with patch.object(discover, "find", side_effect=lambda cli, *a, **k: [fake(cli, "hang" if cli == "agy" else "ok")]), \
        patch.object(probe, "ANSWER", 3.0), patch.object(probe, "TIMEOUT", 5.5):
    t = time.monotonic()
    got = {r["id"]: r for r in probe.rows()}
    check(time.monotonic() - t < 5.5 and got["agy"].get("pending") and got["agy"]["state"] == "checking" and got["claude"]["state"] == "ready",
          "one tool that hangs does not hold up the answer about the others")
    first = probe._asking["agy"]
    check(not first.done() and probe.start("agy") is first, "and it is not asked a second time meanwhile")
    first.result(timeout=20)
    got = {r["id"]: r for r in probe.rows()}
    check(got["agy"]["state"] == "failed" and "pending" not in got["agy"], "its own state follows on the next look")
probe.forget()

# ---- states without a usable program
check(look("agy", app=True)["state"] == "app_only" and "app cannot answer" in probe._cache["agy"]["row"]["next"]["text"], "only the desktop app: said so, with what to install")
check(look("agy")["state"] == "not_found" and probe._cache["agy"]["row"]["next"]["url"].startswith("https://antigravity.google/"), "not found: the vendor's own install page")
r = look("claude", discover.Found("PATH", "PATH", Path("x"), refused="shared"))
check(r["state"] == "blocked" and "Other users" in r["next"]["text"], "found but not used: the reason")
r = look("claude", fake("claude", "old"), fake("claude", "ok", "installer"))
check(r["state"] == "ready" and r["where"] == "the tool's own installer", "an old copy on the PATH does not hide a good one elsewhere")

# ---- what is remembered, and for how long
LOG.write_text("", encoding="utf-8")
look("claude", fake("claude"))
n = len(LOG.read_text(encoding="utf-8").splitlines())
look("claude", fake("claude"), force=False)
check(len(LOG.read_text(encoding="utf-8").splitlines()) == n, "a ready tool is not asked again at once")
Path(str(LOG) + ".new").write_text("1", encoding="utf-8")
with patch.object(probe, "TTL_READY", 0.0):
    r = look("claude", fake("claude"), force=False)
check("claude-brandnew-1" in [m["id"] for m in r["models"]], "a new model of the tool appears by itself, without an update of Libre Terminal")
look("codex")
check(look("codex", fake("codex"), force=False)["state"] == "ready", "a tool installed a moment after 'not found' is ready on the next look")
newer = fake("codex")
newer.argv = [*newer.argv, "x"]
LOG.write_text("", encoding="utf-8")
look("codex", newer, force=False)
check(LOG.read_text(encoding="utf-8").strip(), "another or updated program is asked at once")

# ---- the program chosen by hand
probe.forget()
for bad, word in (("", "full path"), ("claude.exe", "full path"), ("\\\\server\\x\\claude.exe", "network"), (str(box / "none.exe"), "no file"),
                  (str(FAKE), "must be named"), (str(box), "no claude")):
    try:
        probe.set_program("claude", bad)
        check(False, f"refused: {word}")
    except ValueError as e:
        check(word in str(e).lower() and str(box) not in str(e), f"by hand: {word}, and the message repeats no path")
good = put(box / "good/claude.exe" if WIN else box / "good/claude")
discover.writable_by_others, real_writable = SAFE, discover.writable_by_others
with patch.object(probe, "_ask", side_effect=probe.ProbeError("failed", "x")):
    try:
        probe.set_program("claude", f'"{good}"')
        check(False, "a program that does not answer is not saved")
    except ValueError as e:
        check("Nothing was saved" in str(e) and not discover.manual_file().exists(), "a program that does not answer is not saved")
with patch.object(probe, "_ask", return_value=("9.9", [probe._model("opus")])):
    r = probe.set_program("claude", str(good.parent))
    check(r["state"] == "ready" and r["manual"] and r["where"] == "the program you pointed to" and discover.manual_paths() == {"claude": str(good)},
          "by hand: a folder is enough, checked, then saved")
    check(str(good) not in json.dumps(r) and "manual" not in providers.load_config() and str(box) not in json.dumps(http_api._status()), "the saved path never reaches the page")
    # the choice counts everywhere: a good copy elsewhere is neither shown nor started in its place
    other = put(box / "other/claude.exe" if WIN else box / "other/claude")
    with patch.object(discover, "places", return_value=[discover.Place("PATH", "PATH", other.parent)]):
        with patch.object(probe, "_ask", side_effect=lambda cli, f, until=None: ("1", []) if f.how != "manual" else (_ for _ in ()).throw(probe.ProbeError("signed_out"))):
            r = probe.row("claude", force=True)
        check(r["state"] == "signed_out" and Path(discover.launch("claude").argv[0]) == good, "a chosen program that is signed out is shown so, and is the one a turn starts")
        # without a choice: the copy that answered is the one a turn starts, also after a restart
        discover.set_manual_path("claude", None)
        with patch.object(discover, "places", return_value=[discover.Place("PATH", "PATH", other.parent), discover.Place("installer", "x", good.parent)]), \
                patch.object(probe, "_ask", side_effect=lambda cli, f, until=None: ("9", [probe._model("opus", efforts=["low"])]) if f.how == "installer" else (_ for _ in ()).throw(probe.ProbeError("too_old"))):
            probe.forget()
            discover._chosen.clear()
            used = []
            turn0 = SimpleNamespace(id="t0", token="tok-" + "a" * 40, port=1, cancel=threading.Event(), procs=[])
            with patch.object(acp_client, "run_cli", side_effect=lambda *a, **k: used.append(discover.launch("claude").argv[0]) or {"text": "A", "error": None}):
                res = service._cli_runner(turn0, "Q", {"cli": "claude", "cli_model": "opus", "cli_effort": "max"}, lambda e, d: None, "SYS", {})
            check(Path(used[0]) == good and len(res["notices"]) == 1, "right after a restart a turn starts the copy that works, and says a level that is not offered")
        discover.set_manual_path("claude", str(good))
    # Cancel works while the tool is still being checked, and the program is then not started
    turn0 = SimpleNamespace(id="t0", token="tok-" + "a" * 40, port=1, cancel=threading.Event(), procs=[])
    threading.Timer(0.3, turn0.cancel.set).start()
    t = time.monotonic()
    with patch.object(probe, "row", side_effect=lambda *a, **k: time.sleep(3) or {}), patch.object(acp_client, "run_cli") as started:
        res = service._cli_runner(turn0, "Q", {"cli": "opencode"}, lambda e, d: None, "SYS", {})
    check(res["stopped"] == "cancelled" and time.monotonic() - t < 2 and not started.called, "a turn can be cancelled while its tool is being checked")
    good.unlink()
    r = probe.row("claude", force=True)
    check(r.get("manual_gone") is True, "a chosen program that has gone is said")
    probe.set_program("claude", None)
check(discover.manual_paths() == {}, "by hand: taken back")
discover.writable_by_others = real_writable

# ---- the report
name = Path.home().name
probe.forget()
h = windows("report", path=["Clients/Secret Corp/bin"], user_path=["Clients/Secret Corp/bin", "other"])
put(h.home / "Clients/Secret Corp/bin/claude.exe")
text = probe.report(h)
check("Secret" not in text and str(h.home) not in text and name.lower() not in text.lower().replace("claude", "") and ":\\" not in text and "/home/" not in text.replace("/home/linuxbrew", ""),
      "the report holds no path, folder name or user name")
check("Claude Code: " in text and "a folder on the PATH" in text and "1 of them new since it started" in text and r"%APPDATA%\npm" in text, "the report says where was looked and what a new window would add")

# ---- the window that signs in or installs
opened = []
with patch.object(probe, "_WIN", True), patch.object(probe.subprocess, "Popen", side_effect=lambda argv, **k: opened.append((argv, k))), \
        patch.object(probe.subprocess, "CREATE_NEW_CONSOLE", 16, create=True), patch.object(discover, "launch", return_value=fake("claude")), \
        patch.object(probe, "row", return_value={"state": "signed_out"}):
    probe.open_window("claude", "signin")
    check(opened[0][0][-2:] == ["auth", "login"] and "shell" not in opened[0][1], "Sign in runs the found tool's own sign-in")
    probe.open_window("codex", "install")
    check("https://chatgpt.com/codex/install.ps1" in opened[1][0][-1] and Path(opened[1][0][0]).name == "powershell.exe", "Install runs the vendor's own installer")
    for bad in (("claude", "signin"), ("gemini", "install"), ("bash", "install"), ("claude", "rm")):
        try:
            probe.open_window(*bad)
            check(False, f"window refused: {bad}")
        except ValueError:
            check(len(opened) == 2, f"window refused: {bad}")

# ---- a saved model that has gone away: the answer comes, and says so
port = 49999
turn = SimpleNamespace(id="t1", token="tok-" + "a" * 40, port=port, cancel=threading.Event(), procs=[])
events: list = []


def runner(cfg, *answers):
    probe_row = patch.object(probe, "row", return_value={})
    calls = []

    def one(argv, prompt, **k):
        calls.append((argv, k.get("model")))
        return dict({"text": "", "stop_reason": None, "stopped": None, "denied": [], "error": None}, **answers[len(calls) - 1])
    events.clear()
    with probe_row, patch.object(acp_client, "program", return_value=(["tool"], None)), patch.object(acp_client, "run_claude", side_effect=one), \
            patch.object(acp_client, "run_codex", side_effect=one), patch.object(acp_client, "run_acp", side_effect=one):
        return service._cli_runner(turn, "Q", cfg, lambda e, d: events.append((e, d)), "SYS", {}), calls


CLAUDE_GONE = "The CLI reported an error: There's an issue with the selected model (old). It may not exist or you may not have access to it."
for cli, text in (("claude", CLAUDE_GONE), ("codex", "Codex turn failed: The 'old' model is not supported when using Codex with a ChatGPT account.")):
    res, calls = runner({"cli": cli, "cli_model": "old"}, {"error": text}, {"text": "Answer"})
    check(res["text"] == "Answer" and [c[1] for c in calls] == ["old", ""] and "--model" not in calls[1][0], f"{cli}: asked again without the refused model")
    check(len(res["notices"]) == 1 and "“old” is not available any more" in res["notices"][0] and events == [("notice", {"message": res["notices"][0]})], f"{cli}: the switch is said with the answer")
for text in ("Selected model is at capacity. Please try again.", "The model is currently not available due to high demand", "Codex turn failed: usage limit"):
    try:
        runner({"cli": "codex", "cli_model": "old"}, {"error": text})
        check(False, "a busy model is not a gone model")
    except http_client.AIError as e:
        check(e.message == text, f"a busy model is not a gone model: {text[:30]}")

LOG.write_text("", encoding="utf-8")
AG = FAKE.with_name("claude_turn.py")
AG.write_text('import json,sys\nsys.stdin.read()\nprint(json.dumps({"type":"system","subtype":"init","model":sys.argv[1]}))\n'
              'print(json.dumps({"type":"result","is_error":sys.argv[2]=="1","result":"words"}))\n', encoding="utf-8")
said: list = []
res = acp_client.run_claude([sys.executable, str(AG), "claude-new-2", "0"], "x", token="t" * 20, port=port, model="claude-old-1", notice=said.append)
check(res["text"] == "words" and len(said) == 1 and "claude-new-2" in said[0], "a name the tool itself maps to a newer model is said")
said.clear()
for asked_for, used in (("claude-a-1", "claude-a-1-20260101"), ("opus", "claude-opus-9"), ("claude-a-1[1m]", "claude-a-1[1m]")):
    acp_client.run_claude([sys.executable, str(AG), used, "0"], "x", token="t" * 20, port=port, model=asked_for, notice=said.append)
check(said == [], "an alias, a dated name and a long-context name are the same model")
res = acp_client.run_claude([sys.executable, str(AG), "m", "1"], "x", token="t" * 20, port=port)
check(res["text"] == "" and "words" in res["error"], "the error text of a failed run is never shown as an answer")

look("claude", fake("claude"))
res, _ = runner({"cli": "claude", "cli_model": "opus", "cli_effort": "max"}, {"text": "A"})
check(len(res["notices"]) == 1 and "“max”" in res["notices"][0], "a thinking level the model does not list is said")
res, _ = runner({"cli": "claude", "cli_model": "opus", "cli_effort": "high"}, {"text": "A"})
check(res["notices"] == [], "a listed level needs no word")

# ---- settings: each tool keeps its own model
p = make_tmp_dir("cfg-") / "config.json"
p.write_text(json.dumps({"cli": "claude", "cli_model": "opus", "cli_effort": "high", "allowed_providers": ["acp:claude"]}), encoding="utf-8")
cfg = providers.save_config({"cli": "codex"}, p)
check(cfg["cli_model"] == "" and cfg["cli_effort"] == "", "another tool never inherits the last tool's model or level")
cfg = providers.save_config({"cli_model": "gpt-9", "cli_effort": "brandnewlevel"}, p)
cfg = providers.save_config({"cli": "claude"}, p)
check((cfg["cli_model"], cfg["cli_effort"]) == ("opus", "high") and cfg["saved_models"]["acp:codex"] == {"cli_model": "gpt-9", "cli_effort": "brandnewlevel"}
      and cfg["allowed_providers"] == ["acp:claude"], "going back brings the tool's own model back, also from settings saved by an older version")
old = make_tmp_dir("cfg-") / "config.json"
old.write_text(json.dumps({"mode": "acp", "cli": "claude", "cli_model": "opus", "local_model": "qwen3:14b", "byok_provider": "openai", "byok_model": "gpt-9"}), encoding="utf-8")
check(providers.save_config({"mode": "local"}, old)["local_model"] == "qwen3:14b" and providers.save_config({"mode": "byok"}, old)["byok_model"] == "gpt-9"
      and providers.save_config({"mode": "acp"}, old)["cli_model"] == "opus", "settings of an older version keep the local, API and tool model through a change of mode")
cfg = providers.save_config({"mode": "byok", "byok_provider": "openai", "byok_model": "gpt-9"}, p)
cfg = providers.save_config({"byok_provider": "anthropic"}, p)
check(cfg["byok_model"] == "" and providers.save_config({"byok_provider": "openai"}, p)["byok_model"] == "gpt-9", "the same for the API providers")
check(providers.load_config(p)["byok_model"] == "gpt-9", "saved settings load as they were saved")
for bad in ({"cli_model": "--dangerously-skip-permissions"}, {"cli_effort": "--x"}, {"cli_effort": "High & calc"}, {"saved_models": {"acp:bash": {}}},
            {"saved_models": {"acp:claude": {"cli_model": "a b"}}}, {"saved_models": []}):
    try:
        providers.save_config(bad, p)
        check(False, f"refused: {bad}")
    except ValueError:
        check(True, f"refused: {bad}")
check(providers.save_config({"cli": "claude", "mode": "acp", "cli_model": "opus[1m]"}, p)["cli_model"] == "opus[1m]", "a long-context name is a model name")

# ---- the lists of API providers and local servers
calls: list = []


def provider(request):
    calls.append(request)
    if request.url.host == "api.groq.com":
        return httpx.Response(401, json={"error": "bad key sk-secret"})
    if request.url.host == "openrouter.ai":
        return httpx.Response(200, json={"data": [{"id": "a/tools", "name": "A", "created": 1, "supported_parameters": ["tools"]},
                                                  {"id": "b/new", "name": "B", "created": 9, "supported_parameters": ["tools"]}, {"id": "c/none", "supported_parameters": []}]})
    return httpx.Response(200, json={"data": [{"id": "gpt-9", "created": 5}, {"id": "text-embedding-3", "created": 9}, {"id": "gpt-10", "created": 7}, {"id": "whisper-1"}]})


keys = {"openai": "sk-secret", "groq": "sk-secret", "anthropic": "sk-secret"}
with patch.object(model_lists, "_TRANSPORT", httpx.MockTransport(provider)), patch.object(http_client, "_default_get_key", keys.get):
    r = model_lists.cloud({"byok_provider": "openai"})
    check([m["id"] for m in r["models"]] == ["gpt-10", "gpt-9"] and calls[-1].headers["authorization"] == "Bearer sk-secret" and str(calls[-1].url) == "https://api.openai.com/v1/models",
          "OpenAI: chat models, newest first, from the provider's own list")
    n = len(calls)
    model_lists.cloud({"byok_provider": "openai"})
    check(len(calls) == n and model_lists.cloud({"byok_provider": "openai"}, force=True) and len(calls) == n + 1, "the list is remembered, and asked again on demand")
    r = model_lists.cloud({"byok_provider": "openrouter"})
    check([m["id"] for m in r["models"]] == ["b/new", "a/tools"] and "authorization" not in calls[-1].headers, "OpenRouter: its public list, only models with tool calls")
    model_lists.cloud({"byok_provider": "anthropic"})
    check(calls[-1].headers["x-api-key"] == "sk-secret" and "authorization" not in calls[-1].headers, "Anthropic: its own header")
    r = model_lists.cloud({"byok_provider": "groq"})
    check(r["state"] == "failed" and "refused" in r["message"] and "secret" not in json.dumps(r), "a refused key is said without the key or the provider's words")
    n = len(calls)
    check(model_lists.cloud({"byok_provider": "deepseek"})["state"] == "no_key" and model_lists.cloud({"byok_provider": "custom"})["state"] == "no_url" and len(calls) == n,
          "without a key or an address nothing is contacted")
    check("“gone” is not offered any more" in model_lists.gone({"mode": "byok", "byok_provider": "openai", "byok_model": "gone"})
          and model_lists.gone({"mode": "byok", "byok_provider": "openai", "byok_model": "gpt-9"}) == "", "a model that has gone from the list is named, with others to choose from")
with patch.object(providers, "_get_json", side_effect=lambda url, t: {"models": [{"name": "qwen:14b"}, {"name": "nomic-embed-text"}]} if ":11434" in url else {"data": []} if ":1234" in url else None):
    r = model_lists.local({"local_provider": "ollama", "private_only": True})
    check([m["id"] for m in r["models"]] == ["qwen:14b"], "Ollama: chat models, no embedding model")
    check("no chat model yet" in model_lists.local({"local_provider": "lmstudio", "private_only": True})["message"], "LM Studio without a model says so")

# ---- the routes
code, body, _ = http_api.handle("POST", "/api/ai/tools/path", "", json.dumps({"cli": "claude", "path": str(FAKE)}).encode(), {"Content-Type": "application/json"})
check(code == 400 and str(FAKE.parent) not in json.dumps(body), "POST /api/ai/tools/path: a wrong program is refused without its path")
check(http_api.handle("GET", "/api/ai/tools", "", b"", {})[0] == 405, "starting the tools needs a POST")
code, body, _ = http_api.handle("GET", "/api/ai/tools/report", "", b"", {})
check(code == 200 and body["report"].startswith("Libre Terminal "), "GET /api/ai/tools/report")
check(http_api.handle("POST", "/api/ai/tools", "", b"{}", {"Content-Type": "text/plain"})[0] == 400, "a plain form post is refused")
check(http_api.handle("POST", "/api/ai/models", "", b'{"mode":"acp"}', {"Content-Type": "application/json"})[0] == 400, "POST /api/ai/models: not for a command-line tool")
check(not (TMP_LOCAL / "state" / "state.json").exists(), "nothing touched the saved layouts")

# ---- the server ends while a tool is being asked (last: nothing is started afterwards)
with patch.object(discover, "find", return_value=[fake("claude", "hang")]):
    f = probe.start("claude", force=True)
    for _ in range(100):
        if probe._procs:
            break
        time.sleep(0.05)
    t = time.monotonic()
    probe.stop()
    f.result(timeout=15)
    check(time.monotonic() - t < 5 and not probe._procs, f"a tool that hangs does not hold up the end of the server ({time.monotonic() - t:.1f} s)")

done("ai tools")
