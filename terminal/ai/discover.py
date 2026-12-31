"""Where the supported AI command-line tools are on this computer, and whether they may be run.

A tool is looked for in this order: the program the person pointed to, the PATH of this process, the PATH the operating
system would give a new window (the registry on Windows, /etc/paths on macOS: a server started from a shortcut or at login
keeps an older one), the folders the mainstream installers use, the copies desktop apps and editor extensions keep, and
last the prefix npm itself reports. Nothing is remembered as "not found": every call looks again.

Rules for a program that is run (refusal(), _open()):
  * never from the current folder or a project folder (node_modules/.bin, a git checkout), wherever PATH points;
  * never from a place another user of the computer can change (the file, its folder or a folder above it);
  * a Windows .cmd wrapper made by a package manager is read, not run: the program it starts is started directly, so no
    command interpreter sees the arguments. An unreadable wrapper is refused;
  * the Store alias or launcher of a desktop app is evidence of the app, never a command-line tool.
No path leaves this module except towards subprocess; places are named by their template (%APPDATA%\\npm, ~/.local/bin).

Install locations checked against the vendors' pages and install scripts on 2026-12-23:
  Claude Code  code.claude.com/docs/en/setup, /troubleshoot-install (old desktop alias), /vs-code (extension's own copy)
  Codex        chatgpt.com/codex/install.ps1 and install.sh (CODEX_INSTALL_DIR), developers.openai.com/codex/cli
  Antigravity  antigravity.google/cli/install.ps1 and install.sh, antigravity.google/docs/cli/install
  Gemini CLI   geminicli.com/docs/get-started/installation     OpenCode  opencode.ai/install, opencode.ai/docs
Not documented by the vendors: the copies the desktop apps keep. Codex (%LOCALAPPDATA%\\OpenAI\\Codex\\bin\\<id>, and
app\\resources of the Store package) was seen and started on a real computer; Claude Desktop's (claude-code\\<version> in the
app's data folder) is known from reports in the vendor's issue tracker only.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import local_paths

IS_WIN = sys.platform == "win32"
TOOLS = ("claude", "agy", "gemini", "opencode", "codex")
MAX_CANDIDATES = 6
MAX_PATH_DIRS = 400
NPM_TTL = 600.0
_CMD_UNSAFE = re.compile(r'["&|<>^%!\x00-\x1f]')
_SCRIPT = (".js", ".cjs", ".mjs")


@dataclass
class Host:
    """The computer that is searched. Tests give a fake one; the defaults are this computer."""
    platform: str = sys.platform
    home: Path = field(default_factory=Path.home)
    env: dict = field(default_factory=lambda: dict(os.environ))
    system: dict | None = None          # the environment a new window would get (Windows registry); None: read it
    root: Path | None = None            # prefix of absolute system folders, for fake macOS and Linux trees
    trust: object = None                # callable(path) -> True when others can change it; None: the real check
    npm: object = None                  # callable(node, npm_cli) -> prefix or None; None: ask npm
    packages: dict | None = None        # {Store package full name: its folder}; None: read them from the registry
    cwd: Path | None = None

    @property
    def win(self) -> bool:
        return self.platform == "win32"

    def sys_dir(self, p: str) -> Path:
        return Path(p) if self.root is None else self.root / p.lstrip("/")

    def shared(self, p: Path) -> bool:
        return bool((self.trust or writable_by_others)(p))


@dataclass
class Place:
    """One folder to look in. `name` is its template, safe to show; `how` says what kind of place it is."""
    how: str
    name: str
    dir: Path


@dataclass
class Found:
    """A program that was found. `argv` starts it (None when `refused` says why it is not run, or for an app)."""
    how: str
    name: str
    path: Path
    argv: list | None = None
    refused: str | None = None          # a key of REFUSED
    app: bool = False                   # the launcher of a desktop app, not a command-line tool

    @property
    def signature(self) -> tuple:
        """Changes when the program is replaced or updated."""
        out = []
        for p in [str(self.path), *(self.argv or [])]:
            try:
                st = os.stat(p)
                out.append((p, st.st_mtime_ns, st.st_size))
            except OSError:
                out.append((p, 0, 0))
        return tuple(out)


REFUSED = {
    "project": "It is inside a project folder or the current folder, where a downloaded project could have put it. "
               "Install the tool for your account instead.",
    "shared": "Other users of this computer can change that file or a folder above it. Install the tool for your account instead.",
    "sandbox": "Codex's sandbox accounts (CodexSandboxUsers) may change files there, usually because Codex was given that folder to "
               "work in, so a program there could be swapped. Take that right away under the folder's Properties, Security, "
               "or install the tool in another place.",
    "no node": "It needs Node.js, which was not found in a safe place. Install Node.js, or use the tool's own installer.",
    "wrapper": "It is started by a script Libre Terminal cannot read. Use the tool's own installer.",
}


# ------------------------------------------------------------------ the environment of a new window
def _registry_env() -> dict:
    """The environment variables a new window would get: machine, then user (PATH: both, in that order)."""
    if not IS_WIN:
        return {}
    import winreg  # noqa: PLC0415
    out, paths = {}, []
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as k:
                i = 0
                while True:
                    try:
                        name, value, kind = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if not isinstance(value, str) or kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                        continue
                    if name.upper() == "PATH":
                        paths.append(value)
                    else:
                        out[name.upper()] = value
        except OSError:
            continue
    out["PATH"] = ";".join(paths)
    return out


def _expand(value: str, env: dict) -> str:
    """%NAME% replaced from env (twice: a variable may name another)."""
    for _ in range(2):
        value = re.sub(r"%([^%;]+)%", lambda m: env.get(m.group(1).upper(), m.group(0)), value)
    return value


def _env_of(host: Host) -> tuple[dict, dict]:
    """(this process's environment, what a new window would get), names in capitals on Windows."""
    if not host.win:
        return dict(host.env), dict(host.env)
    now = {k.upper(): v for k, v in host.env.items()}
    system = _registry_env() if host.system is None else {k.upper(): v for k, v in host.system.items()}
    merged = {**system, **{k: v for k, v in now.items() if k != "PATH"}}
    return now, {k: _expand(v, merged) for k, v in {**merged, "PATH": system.get("PATH", "")}.items()}


def _split_path(value: str, host: Host) -> list[Path]:
    out = []
    for raw in (value or "").split(";" if host.win else os.pathsep if IS_WIN else ":")[:MAX_PATH_DIRS]:
        s = raw.strip().strip('"')
        if not s or s.startswith(("\\\\", "//")):        # an empty entry is the current folder; a network share is not searched
            continue
        p = Path(s)
        if p.is_absolute():                              # a relative entry depends on the current folder
            out.append(p)
    return out


# ------------------------------------------------------------------ the places
def _newest(base: Path, pattern: str, tail: str = "") -> list[Path]:
    """Folders matching base/pattern, highest version first."""
    try:
        dirs = [d for d in base.glob(pattern) if d.is_dir()]
    except OSError:
        return []
    dirs.sort(key=lambda d: [int(n) for n in re.findall(r"\d+", d.name)[:4]], reverse=True)
    return [d / tail if tail else d for d in dirs[:12]]


def _by_time(base: Path) -> list[Path]:
    """The folders inside base, latest first."""
    try:
        return sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.stat().st_mtime, reverse=True)[:8]
    except OSError:
        return []


def _t3_agy_dirs(host: Host) -> list[Path]:
    """The Antigravity CLI that T3 Code keeps (~/.t3/tools/antigravity-acp/<platform>/versions/<id>), the active one first."""
    out: list[Path] = []
    for base in (host.home / ".t3" / "tools" / "antigravity-acp").glob(f"{host.platform if host.platform in ('win32', 'darwin') else 'linux'}-*"):
        versions = base / "versions"
        try:
            rel = json.loads((base / "active.json").read_text(encoding="utf-8")).get("releaseId")
            if isinstance(rel, str) and rel not in (".", "..") and re.fullmatch(r"[A-Za-z0-9._-]{1,128}", rel):
                out.append(versions / rel)
        except (OSError, ValueError, AttributeError):
            pass
        out += [d for d in _by_time(versions) if d not in out]
    return out


def _store_dirs(host: Host, name: str, publisher: str) -> list[Path]:
    """The folders of an installed Microsoft Store package. The Store registers no command for the program inside, so a new
    terminal does not know it either: this is the usual reason an installed Codex is "not recognized"."""
    found = host.packages
    if found is None:
        found = {}
        if IS_WIN and host.root is None and host.win:
            import winreg  # noqa: PLC0415
            key = r"Software\Classes\Local Settings\Software\Microsoft\Windows\CurrentVersion\AppModel\Repository\Packages"
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        full = winreg.EnumKey(k, i)
                        if full.startswith(name + "_") and full.endswith("_" + publisher):
                            with winreg.OpenKey(k, full) as one:
                                found[full] = winreg.QueryValueEx(one, "PackageRootFolder")[0]
            except OSError:
                pass
    hits = [n for n in found if n.startswith(name + "_") and n.endswith("_" + publisher) and isinstance(found[n], str)]
    hits.sort(key=lambda n: [int(x) for x in re.findall(r"\d+", n[len(name):])[:4]], reverse=True)
    return [Path(found[n]) for n in hits]


def _claude_app_dirs(base: Path, tail: str = "") -> list[Path]:
    """The Claude Code copies the Claude desktop app downloaded, newest first."""
    return _newest(base / "Claude" / "claude-code", "*", tail)


def _extension_places(cli: str, host: Host, prefix: str) -> list[Place]:
    """The program inside the vendor's own editor extension: it shares the sign-in of the command-line tool."""
    glob, tail = {"claude": ("anthropic.claude-code-*", "resources/native-binary"), "codex": ("openai.chatgpt-*", "bin/*")}.get(cli, (None, ""))
    out = []
    for editor in (".vscode", ".vscode-insiders", ".cursor", ".windsurf") if glob else ():
        for ext in _newest(host.home / editor / "extensions", glob)[:3]:
            try:
                out += [Place("extension", prefix + editor, d) for d in ext.glob(tail) if d.is_dir()]
            except OSError:
                pass
    return out


def _var_dir(env: dict, host: Host, name: str, *tail: str, up: bool = False) -> Path | None:
    """The folder an installer's variable names (up: the folder of the file it names), or None when it is no full path or
    lies in a project: a variable is no better a promise than PATH. nvm and asdf are git checkouts themselves, so the parent counts."""
    base = Path(env.get(name) or "")
    if not base.is_absolute():
        return None
    out = Path(base.parent if up else base, *tail)
    installer = name == "ASDF_DATA_DIR" or (name == "NVM_DIR" and (base / "nvm.sh").is_file())
    if _norm(_real(base)) == _norm(_real(host.cwd or Path.cwd())):
        return None
    judged = base.parent if installer else out
    return None if project_folder(judged, host) or project_folder(_real(judged), host) else out


def _windows_places(cli: str, host: Host, env: dict) -> list[Place]:
    home = host.home
    local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roam = Path(env.get("APPDATA") or home / "AppData" / "Roaming")
    prog = Path(env.get("PROGRAMFILES") or r"C:\Program Files")
    data = Path(env.get("PROGRAMDATA") or r"C:\ProgramData")
    out: list[Place] = []

    def add(how, name, *dirs):
        out.extend(Place(how, name, Path(d)) for d in dirs if d)

    def var(name, *tail):
        return _var_dir(env, host, name, *tail)

    add("installer", r"%USERPROFILE%\.local\bin", home / ".local" / "bin")
    if cli == "claude":
        add("installer", r"%USERPROFILE%\.claude\local", home / ".claude" / "local")
        add("installer", r"%LOCALAPPDATA%\Programs\claude", local / "Programs" / "claude")
    if cli == "codex":
        add("installer", "CODEX_INSTALL_DIR", var("CODEX_INSTALL_DIR"))
        add("installer", r"%LOCALAPPDATA%\Programs\OpenAI\Codex", local / "Programs" / "OpenAI" / "Codex" / "bin",
            local / "Programs" / "OpenAI" / "Codex")
    if cli == "agy":
        add("installer", r"%LOCALAPPDATA%\agy\bin", local / "agy" / "bin")
    if cli == "opencode":
        add("installer", r"%USERPROFILE%\.opencode\bin", home / ".opencode" / "bin")
    winget = local / "Microsoft" / "WinGet"
    add("winget", r"%LOCALAPPDATA%\Microsoft\WinGet\Links", winget / "Links")
    add("winget", r"%PROGRAMFILES%\WinGet\Links", prog / "WinGet" / "Links")
    pkg = {"claude": "Anthropic.ClaudeCode_*", "codex": "OpenAI.Codex_*", "agy": "Google.AntigravityCLI_*",
           "opencode": "SST.opencode_*"}.get(cli)
    if pkg:
        add("winget", r"%LOCALAPPDATA%\Microsoft\WinGet\Packages", *_newest(winget / "Packages", pkg))
    add("npm", "NPM_CONFIG_PREFIX", var("NPM_CONFIG_PREFIX"))
    add("npm", r"%APPDATA%\npm", roam / "npm")
    add("npm", r"%PROGRAMFILES%\nodejs", prog / "nodejs")
    add("pnpm", "PNPM_HOME", var("PNPM_HOME"), var("PNPM_HOME", "bin"))
    add("pnpm", r"%LOCALAPPDATA%\pnpm", local / "pnpm", local / "pnpm" / "bin")
    add("yarn", r"%LOCALAPPDATA%\Yarn\bin", local / "Yarn" / "bin")
    add("bun", r"%USERPROFILE%\.bun\bin", var("BUN_INSTALL", "bin"), home / ".bun" / "bin")
    add("volta", r"%LOCALAPPDATA%\Volta\bin", var("VOLTA_HOME", "bin"), local / "Volta" / "bin")
    add("nvm", "NVM_SYMLINK", var("NVM_SYMLINK"))
    for base, name in ((var("NVM_HOME"), "NVM_HOME"), (local / "nvm", r"%LOCALAPPDATA%\nvm"), (roam / "nvm", r"%APPDATA%\nvm")):
        if base:
            add("nvm", name, *_newest(base, "v*"))
    for base, name in ((var("FNM_DIR"), "FNM_DIR"), (roam / "fnm", r"%APPDATA%\fnm"), (local / "fnm", r"%LOCALAPPDATA%\fnm")):
        if base:
            add("fnm", name, base / "aliases" / "default", *_newest(base / "node-versions", "v*", "installation"))
    for base, name in ((var("SCOOP"), "SCOOP"), (home / "scoop", r"%USERPROFILE%\scoop"),
                       (var("SCOOP_GLOBAL") or data / "scoop", r"%PROGRAMDATA%\scoop")):
        if base:
            add("scoop", name, base / "shims", base / "persist" / "nodejs" / "bin", base / "persist" / "nodejs-lts" / "bin")
    add("chocolatey", r"%PROGRAMDATA%\chocolatey\bin", data / "chocolatey" / "bin")
    add("mise", r"%LOCALAPPDATA%\mise\shims", local / "mise" / "shims")
    add("proto", r"%USERPROFILE%\.proto", home / ".proto" / "shims", home / ".proto" / "bin")
    add("cargo", r"%USERPROFILE%\.cargo\bin", home / ".cargo" / "bin")
    # copies that a desktop app or an editor extension keeps for itself
    if cli == "codex":
        add("installer", "CODEX_CLI_PATH", _var_dir(env, host, "CODEX_CLI_PATH", up=True))      # the Codex app itself reads it
        add("app", r"%LOCALAPPDATA%\OpenAI\Codex\bin", *_by_time(local / "OpenAI" / "Codex" / "bin"))
        add("app", "Microsoft Store app", *(d / "app" / "resources" for d in _store_dirs(host, "OpenAI.Codex", "2p2nqsd0c76g0")))
    if cli == "claude":
        add("app", r"%APPDATA%\Claude\claude-code", *_claude_app_dirs(roam))
        add("app", "Microsoft Store app", *_claude_app_dirs(local / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache" / "Roaming"))
    out += _extension_places(cli, host, "%USERPROFILE%\\")
    if cli == "agy":
        add("T3 Code", r"%USERPROFILE%\.t3\tools", *_t3_agy_dirs(host))
    return out


def _unix_places(cli: str, host: Host, env: dict) -> list[Place]:
    home, mac = host.home, host.platform == "darwin"
    out: list[Place] = []

    def add(how, name, *dirs):
        out.extend(Place(how, name, Path(d)) for d in dirs if d)

    def var(name, *tail):
        return _var_dir(env, host, name, *tail)

    add("installer", "~/.local/bin", home / ".local" / "bin")
    if cli == "claude":
        add("installer", "~/.claude/local", home / ".claude" / "local", home / ".claude" / "local" / "node_modules" / ".bin")
    if cli == "codex":
        add("installer", "CODEX_INSTALL_DIR", var("CODEX_INSTALL_DIR"))
    if cli == "opencode":
        add("installer", "~/.opencode/bin", home / ".opencode" / "bin")
    if cli == "agy":
        add("installer", "~/.antigravity/bin", home / ".antigravity" / "bin")
    if mac:
        add("homebrew", "/opt/homebrew/bin", host.sys_dir("/opt/homebrew/bin"))
    add("system", "/usr/local/bin", host.sys_dir("/usr/local/bin"))
    if mac:
        add("macports", "/opt/local/bin", host.sys_dir("/opt/local/bin"))
    else:
        add("homebrew", "/home/linuxbrew/.linuxbrew/bin", host.sys_dir("/home/linuxbrew/.linuxbrew/bin"), home / ".linuxbrew" / "bin")
        add("snap", "/snap/bin", host.sys_dir("/snap/bin"))
    add("system", "/usr/bin", host.sys_dir("/usr/bin"))
    add("npm", "NPM_CONFIG_PREFIX", var("NPM_CONFIG_PREFIX", "bin"))
    for d in (".npm-global", ".npm-packages", ".npm-prefix"):
        add("npm", f"~/{d}/bin", home / d / "bin")
    pnpm = home / "Library" / "pnpm" if mac else home / ".local" / "share" / "pnpm"
    add("pnpm", "PNPM_HOME", var("PNPM_HOME"), var("PNPM_HOME", "bin"))
    add("pnpm", "~/Library/pnpm" if mac else "~/.local/share/pnpm", pnpm, pnpm / "bin")
    add("yarn", "~/.yarn/bin", home / ".yarn" / "bin", home / ".config" / "yarn" / "global" / "node_modules" / ".bin")
    add("bun", "~/.bun/bin", var("BUN_INSTALL", "bin"), home / ".bun" / "bin")
    add("volta", "~/.volta/bin", var("VOLTA_HOME", "bin"), home / ".volta" / "bin")
    for base, name in ((var("NVM_DIR"), "NVM_DIR"), (home / ".nvm", "~/.nvm"), (home / ".config" / "nvm", "~/.config/nvm")):
        if base:
            add("nvm", name, *_newest(base / "versions" / "node", "v*", "bin"))
    for base, name in ((var("FNM_DIR"), "FNM_DIR"), (home / ".local" / "share" / "fnm", "~/.local/share/fnm"), (home / ".fnm", "~/.fnm"),
                       (home / "Library" / "Application Support" / "fnm" if mac else None, "~/Library/Application Support/fnm")):
        if base:
            add("fnm", name, base / "aliases" / "default" / "bin", *_newest(base / "node-versions", "v*", "installation/bin"))
    add("n", "~/n/bin", var("N_PREFIX", "bin"), home / "n" / "bin")
    add("asdf", "~/.asdf/shims", var("ASDF_DATA_DIR", "shims"), home / ".asdf" / "shims")
    add("mise", "~/.local/share/mise/shims", home / ".local" / "share" / "mise" / "shims")
    add("nodenv", "~/.nodenv/shims", home / ".nodenv" / "shims")
    add("proto", "~/.proto", home / ".proto" / "shims", home / ".proto" / "bin")
    add("cargo", "~/.cargo/bin", home / ".cargo" / "bin")
    add("nix", "~/.nix-profile/bin", home / ".nix-profile" / "bin", host.sys_dir("/run/current-system/sw/bin"))
    add("folder", "~/bin", home / "bin")
    if cli == "codex" and mac:
        tail = Path("Codex.app", "Contents", "Resources")
        add("app", "/Applications/Codex.app/Contents/Resources", host.sys_dir("/Applications") / tail, home / "Applications" / tail)
    if cli == "claude":
        base = home / "Library" / "Application Support" if mac else home / ".config"
        add("app", "~/Library/Application Support/Claude/claude-code" if mac else "~/.config/Claude/claude-code", *_claude_app_dirs(base, "claude.app/Contents/MacOS" if mac else ""))
    out += _extension_places(cli, host, "~/")
    if cli == "agy":
        add("T3 Code", "~/.t3/tools", *_t3_agy_dirs(host))
    return out


def _etc_paths(host: Host) -> list[Path]:
    """The folders macOS gives every new terminal (/etc/paths and /etc/paths.d): an app started from the Dock lacks them."""
    if host.platform != "darwin":
        return []
    files = [host.sys_dir("/etc/paths")]
    try:
        files += sorted(host.sys_dir("/etc/paths.d").iterdir())
    except OSError:
        pass
    out = []
    for f in files[:40]:
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()[:50]
        except OSError:
            continue
        out += [host.sys_dir(x.strip()) for x in lines if x.strip().startswith("/")]
    return out


def places(cli: str, host: Host | None = None) -> list[Place]:
    """Every folder to look in for cli, in order and without repeats (npm itself is asked only in find())."""
    host = host or Host()
    now, new = _env_of(host)
    out = [Place("PATH", "PATH", d) for d in _split_path(now.get("PATH", ""), host)]
    out += [Place("new PATH", "PATH of a new window", d) for d in (_split_path(new.get("PATH", ""), host) if host.win else _etc_paths(host))]
    known = _windows_places(cli, host, new) if host.win else _unix_places(cli, host, new)
    names: dict = {}
    for p in known:
        names.setdefault(_norm(p.dir), p)
    seen, res = set(), []
    for p in out + known:
        k = _norm(p.dir)
        if k not in seen:
            seen.add(k)
            hit = names.get(k, p)            # a folder on PATH that an installer is known for keeps that name
            res.append(Place(hit.how, hit.name, p.dir))
    return res


def _norm(p) -> str:
    return os.path.normcase(os.path.normpath(str(p)))


def _real(p: Path) -> Path:
    try:
        return Path(os.path.realpath(p))
    except (OSError, ValueError):
        return Path(p)


def _under(child: Path, parent: Path) -> bool:
    c, p = _norm(child), _norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


# ------------------------------------------------------------------ may it be run?
def project_folder(folder: Path, host: Host) -> bool:
    """True for the current folder, the Libre Terminal folder and any folder of somebody's project."""
    parts = [x.lower() for x in folder.parts]
    return ("node_modules" in parts and parts[-1] == ".bin") or _in_checkout(folder, host)


def _in_checkout(folder: Path, host: Host) -> bool:
    """project_folder() without node_modules/.bin, which Yarn's own global wrappers point into."""
    cwd = host.cwd or Path.cwd()
    if _norm(folder) == _norm(cwd) or _under(folder, local_paths.PROJECT) or _under(folder, local_paths.LOCAL):
        return True
    top = {_norm(host.home), _norm(_real(host.home))}    # a program's folder arrives with links and short names followed
    for d in (folder, *folder.parents):
        if _norm(d) in top or d == d.parent:             # a home folder kept in git is not a project
            break
        try:
            if (d / ".git").exists():
                return True
        except OSError:
            break
    return False


_BROAD_SIDS = {"S-1-1-0", "S-1-2-0", "S-1-5-2", "S-1-5-4", "S-1-5-7", "S-1-5-11", "S-1-5-32-545", "S-1-5-32-546", "S-1-5-32-547"}
_GENERIC = 0x10000 | 0x40000 | 0x80000 | 0x10000000 | 0x40000000      # delete, change the list, take it over, generic all / write
_FILE_WRITE = _GENERIC | 0x2 | 0x4                                     # write or append data
_DIR_WRITE = _GENERIC | 0x2 | 0x40                                     # add a file (a DLL beside the program), delete a child
_ABOVE_WRITE = _GENERIC | 0x40                                         # replace the folder below


def _other_user(sid: str, me: str) -> bool:
    """A group everybody is in, or another person's account."""
    if sid == me:
        return False
    if sid in _BROAD_SIDS or sid.startswith("S-1-12-1-"):
        return True
    m = re.fullmatch(r"S-1-5-21-\d+-\d+-\d+-(\d+)", sid)
    return bool(m) and (int(m.group(1)) in (513, 514) or int(m.group(1)) >= 1000)


_win_api: list = []


def _win():
    """ctypes handles for the Windows access lists and this account's id, set up once."""
    if _win_api:
        return _win_api[0]
    import ctypes  # noqa: PLC0415
    from ctypes import wintypes as w  # noqa: PLC0415
    adv, k32 = ctypes.WinDLL("advapi32", use_last_error=True), ctypes.WinDLL("kernel32", use_last_error=True)
    vp = ctypes.c_void_p
    pvp = ctypes.POINTER(vp)
    adv.GetNamedSecurityInfoW.argtypes = [w.LPCWSTR, ctypes.c_int, w.DWORD, pvp, pvp, pvp, pvp, pvp]
    adv.GetNamedSecurityInfoW.restype = w.DWORD
    adv.ConvertSidToStringSidW.argtypes = [vp, pvp]
    adv.ConvertSidToStringSidW.restype = w.BOOL
    adv.GetAce.argtypes = [vp, w.DWORD, pvp]
    adv.GetAce.restype = w.BOOL
    adv.OpenProcessToken.argtypes = [w.HANDLE, w.DWORD, ctypes.POINTER(w.HANDLE)]
    adv.OpenProcessToken.restype = w.BOOL
    adv.GetTokenInformation.argtypes = [w.HANDLE, ctypes.c_int, vp, w.DWORD, ctypes.POINTER(w.DWORD)]
    adv.GetTokenInformation.restype = w.BOOL
    k32.GetCurrentProcess.restype = w.HANDLE
    k32.LocalFree.argtypes = [vp]
    k32.CloseHandle.argtypes = [w.HANDLE]

    def sid_text(psid) -> str:
        s = vp()
        if not adv.ConvertSidToStringSidW(psid, ctypes.byref(s)):
            return ""
        try:
            return ctypes.wstring_at(s.value)
        finally:
            k32.LocalFree(s)

    tok, size, me = w.HANDLE(), w.DWORD(), ""
    if adv.OpenProcessToken(k32.GetCurrentProcess(), 0x8, ctypes.byref(tok)):
        adv.GetTokenInformation(tok, 1, None, 0, ctypes.byref(size))
        buf = ctypes.create_string_buffer(max(size.value, 16))
        if adv.GetTokenInformation(tok, 1, buf, size, ctypes.byref(size)):
            me = sid_text(vp(ctypes.cast(buf, pvp)[0]))
        k32.CloseHandle(tok)
    _win_api.append((ctypes, adv, k32, sid_text, me))
    return _win_api[0]


_codex: list = []


def _codex_sids() -> frozenset:
    """The ids of the local accounts Codex makes for its Windows sandbox (seen on a real computer: a group and two users)."""
    if not _codex:
        ctypes, adv, _, sid_text, _ = _win()
        w, out = ctypes.wintypes, set()
        for name in ("CodexSandboxUsers", "CodexSandboxOffline", "CodexSandboxOnline"):
            sid, dom = ctypes.create_string_buffer(256), ctypes.create_unicode_buffer(256)
            n, d, use = w.DWORD(256), w.DWORD(256), w.DWORD()
            if adv.LookupAccountNameW(None, ctypes.c_wchar_p(name), sid, ctypes.byref(n), dom, ctypes.byref(d), ctypes.byref(use)):
                out.add(sid_text(ctypes.cast(sid, ctypes.c_void_p)))
        _codex.append(frozenset(out))
    return _codex[0]


def _win_writable_by_others(p: str, mask: int, besides=frozenset()) -> bool:
    """True when the owner or an entry of the access list lets somebody else change p (or the list cannot be read)."""
    ctypes, adv, k32, sid_text, me = _win()
    vp = ctypes.c_void_p
    owner, dacl, sd = vp(), vp(), vp()
    if adv.GetNamedSecurityInfoW(p, 1, 0x1 | 0x4, ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(sd)):
        return True
    try:
        if not owner.value or sid_text(owner) not in besides and _other_user(sid_text(owner), me):
            return True
        if not dacl.value:                               # no access list (also FAT and exFAT drives): everybody may write
            return True
        count = ctypes.cast(dacl.value + 4, ctypes.POINTER(ctypes.c_uint16))[0]
        for i in range(count):
            ace = vp()
            if not adv.GetAce(dacl, i, ctypes.byref(ace)):
                return True
            head = ctypes.cast(ace.value, ctypes.POINTER(ctypes.c_ubyte))
            if head[0] not in (0, 9) or head[1] & 0x8:   # only "allow" entries that apply to p itself
                continue
            access = ctypes.cast(ace.value + 4, ctypes.POINTER(ctypes.c_uint32))[0]
            who = sid_text(vp(ace.value + 8)) if access & mask else me
            if who not in besides and _other_user(who, me):
                return True
        return False
    finally:
        k32.LocalFree(sd)


# Package-manager roots kept by an administrator of the computer, who may have another account than the person
_MANAGED = ("/opt/homebrew", "/usr/local", "/home/linuxbrew", "/opt/local")


def _unix_writable_by_others(p: Path, st) -> bool:
    mode, me = st.st_mode, os.getuid()
    managed = any(str(p) == m or str(p).startswith(m + "/") for m in _MANAGED)
    if st.st_uid not in (0, me) and not managed:
        return True
    if mode & 0o002 and not mode & 0o1000:
        return True
    if mode & 0o020 and not mode & 0o1000 and st.st_gid != 0 and not managed:       # sticky (/nix/store): nobody replaces another's file
        try:
            import grp  # noqa: PLC0415
            import pwd  # noqa: PLC0415
            g, mine = grp.getgrgid(st.st_gid), pwd.getpwuid(me).pw_name
        except KeyError:
            return True
        private = g.gr_name == mine and not [m for m in g.gr_mem if m != mine]     # the person's own one-member group
        return not (private or g.gr_name in ("wheel", "admin", "root"))
    return False


def writable_by_others(path: Path, besides=frozenset()) -> bool:
    """True when another user of this computer could replace the program: the file, its folder or a folder above it,
    both as written and after following links. What cannot be checked counts as unsafe. `besides`: accounts left out."""
    if IS_WIN and _under(Path(path), Path(os.environ.get("PROGRAMFILES") or r"C:\Program Files") / "WindowsApps"):
        return False                                     # Store packages: only Windows itself writes there, and it hides the lists
    for p in {str(path): Path(path), str(_real(path)): _real(path)}.values():
        for i, d in enumerate((p, *p.parents)):
            try:
                if IS_WIN:
                    mask = _FILE_WRITE if i == 0 else _DIR_WRITE if i == 1 else _ABOVE_WRITE
                    if d == d.parent:
                        mask &= ~0x10000                 # the top of a drive cannot be deleted or renamed
                    if _win_writable_by_others(str(d), mask, besides):
                        return True
                elif _unix_writable_by_others(d, os.stat(d)):
                    return True
            except OSError:
                return True
    return False


# ------------------------------------------------------------------ wrappers and desktop apps
def _read_small(p: Path, limit: int = 16384) -> str | None:
    try:
        return p.read_text(encoding="utf-8", errors="replace") if p.stat().st_size <= limit else None
    except OSError:
        return None


_CMD_TARGET = re.compile(r'"(?:%~dp0|%dp0%)\\?([^"%]+\.(?:exe|cmd|c?js|mjs))"|"([A-Za-z]:\\[^"%]+\.(?:exe|cmd|c?js|mjs))"', re.I)


def _cmd_target(cmd: Path) -> Path | None:
    """The program a package manager's .cmd wrapper starts (npm, pnpm, yarn and scoop write the same few forms), or None."""
    last = None
    for m in _CMD_TARGET.finditer(_read_small(cmd) or ""):
        p = cmd.parent / m.group(1).replace("\\", os.sep) if m.group(1) else Path(m.group(2))
        if p.name.lower() != "node.exe":
            last = p
    if last is None:
        return None
    last = Path(os.path.normpath(last))
    return last if last.is_file() else None


def _desktop_launcher(cli: str, p: Path, host: Host) -> bool:
    """True when the program belongs to a desktop app and opens a window: a Store alias (an old Claude Desktop registers
    Claude.exe there, ahead of the command-line tool), or the `agy` command of the Antigravity editor."""
    for q in (p, _real(p)):
        low = "/" + "/".join(x.lower() for x in q.parts[1:]) + "/"
        if (cli == "codex" and low.endswith("/app/resources/codex.exe/")) or (cli == "claude" and "/claude/claude-code/" in low):
            return False                                 # the command-line tool inside the app, not its window
        if host.win and "/windowsapps/" in low:
            return True
        marks = {"agy": ("/antigravity.app/", "/programs/antigravity/", "/.antigravity/antigravity/"), "opencode": ("/opencode.app/",),
                 "claude": ("/claude.app/", "/anthropicclaude/")}.get(cli, ())
        if any(m in low for m in marks):
            return True
    return p.suffix.lower() in ("", ".cmd", ".sh") and "ELECTRON_RUN_AS_NODE" in (_read_small(p) or "")


def file_names(cli: str, host: Host) -> list[str]:
    return [cli + ".exe", cli + ".cmd"] if host.win else [cli]


def _is_program(p: Path, host: Host) -> bool:
    try:
        return p.is_file() and (IS_WIN or host.win or os.access(p, os.X_OK))
    except OSError:
        return False


def refusal(how: str, path: Path, host: Host) -> str | None:
    """Why the program must not be run (a key of REFUSED), or None."""
    if how in ("PATH", "new PATH", "manual", "npm prefix") and (project_folder(path.parent, host) or project_folder(_real(path).parent, host)):
        return "project"
    return _shared_why(path, host) if host.shared(path) else None


def _shared_why(path: Path, host: Host) -> str:
    """"sandbox" when only Codex's own sandbox accounts can change it (still not run), else "shared"."""
    if IS_WIN and host.trust is None and _codex_sids() and not writable_by_others(path, _codex_sids()):
        return "sandbox"
    return "shared"


def _node(host: Host, how: str, near: Path) -> Path | None:
    """A Node.js that may be run: the one beside the tool first."""
    name = "node.exe" if host.win else "node"
    for h, d in [(how, near), *((p.how, p.dir) for p in places("gemini", host))]:
        p = d / name
        if _is_program(p, host) and not refusal(h, p, host):
            return p
    return None


def _open(cli: str, place: Place, path: Path, host: Host) -> Found:
    """The Found for one existing file: unwrapped, checked, with the command that starts it."""
    f = Found(place.how, place.name, path)
    how = place.how
    if how == "manual":                                  # Homebrew's and nvm's own folders are git checkouts, not projects
        known = (p.how for p in places(cli, host) if p.how not in ("PATH", "new PATH") and _norm(p.dir) == _norm(path.parent))
        how = next(known, how)
    if _desktop_launcher(cli, path, host):
        f.app = True
        return f
    # A linked folder (nvm-windows, the Codex installer) is followed first: what runs is the real file, and that is checked
    target = _real(path.parent) / path.name if host.win else path
    f.refused = refusal(how, target, host) or ("project" if how in ("PATH", "new PATH", "manual") and project_folder(path.parent, host) else None)
    if f.refused:
        return f
    if host.win:
        for _ in range(3):
            nxt = _cmd_target(target) if target.suffix.lower() == ".cmd" else None
            if nxt is None:
                break
            if _desktop_launcher(cli, nxt, host):
                f.app = True
                return f
            real, own = _real(nxt).parent, _real(path.parent)
            if _in_checkout(real, host) and not (_under(real, own) and _in_checkout(own, host)):
                f.refused = "project"                    # the wrapper is in a good place, the program it starts is not
                return f
            if host.shared(nxt):
                f.refused = _shared_why(nxt, host)
                return f
            target = nxt
        if target.suffix.lower() == ".cmd":
            # Only this fixed Volta dispatch has no executable path to resolve.
            wrapper = " ".join((_read_small(target) or "").lower().split())
            if wrapper != "@echo off volta run %~n0 %*" or target.parent.name.lower() != "bin" or target.parent.parent.name.lower() != "volta":
                f.refused = "wrapper"
                return f
        if target.suffix.lower() in _SCRIPT:
            node = _node(host, how, path.parent)
            if node is None:
                f.refused = "no node"
            else:
                f.argv = [str(node), str(target)]
            return f
    f.argv = [str(target)]
    return f


# ------------------------------------------------------------------ npm's own answer
_npm_lock = threading.Lock()
_npm_cache: dict = {}


def _npm_prefix(host: Host) -> Path | None:
    """The global folder npm reports (a custom prefix lives in .npmrc, which can hold tokens and is never read here)."""
    tail = Path("node_modules") / "npm" / "bin" / "npm-cli.js"
    for p in places("gemini", host):
        node = p.dir / ("node.exe" if host.win else "node")
        if not _is_program(node, host):
            continue
        cli = _real(p.dir) / tail if host.win else _real(node).parent.parent / "lib" / tail
        if not cli.is_file() or refusal(p.how, node, host) or host.shared(cli):
            continue
        with _npm_lock:
            hit = _npm_cache.get(str(node))
            if host.npm is None and hit and time.monotonic() - hit[0] < NPM_TTL:
                return hit[1]
            try:
                out = (host.npm or _ask_npm)(node, cli)
            except (OSError, subprocess.SubprocessError):
                out = None
            pre = Path(out) if out and Path(out).is_absolute() else None
            if host.npm is None:
                _npm_cache[str(node)] = (time.monotonic(), pre)
            return pre
    return None


def _ask_npm(node: Path, npm_cli: Path) -> str | None:
    kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if IS_WIN else {}
    r = subprocess.run([str(node), str(npm_cli), "config", "get", "prefix"], capture_output=True, timeout=8,
                       stdin=subprocess.DEVNULL, cwd=str(Path.home()), env=child_env(), check=False, **kw)
    lines = r.stdout.decode("utf-8", "replace").strip().splitlines()
    return lines[-1].strip() if r.returncode == 0 and lines else None


# ------------------------------------------------------------------ finding a tool
def find(cli: str, host: Host | None = None, *, manual: str | None = None, ask_npm: bool = True) -> list[Found]:
    """Every copy of the tool, best place first, each once. `manual`, the path the person gave, is the only one while the
    program is there: what the page describes and what a turn starts is the person's choice, never another copy."""
    if cli not in TOOLS:
        return []
    host = host or Host()
    out: list[Found] = []
    seen = set()

    def keep(place: Place, p: Path) -> None:
        f = _open(cli, place, p, host)
        k = _norm(_real(Path(f.argv[-1] if f.argv else p)))
        if k not in seen:
            seen.add(k)
            out.append(f)

    def look(place: Place) -> None:
        p = next((place.dir / n for n in file_names(cli, host) if _is_program(place.dir / n, host)), None)
        if p is not None and len(out) < MAX_CANDIDATES:
            keep(place, p)

    if manual and _is_program(Path(manual), host):
        keep(Place("manual", "your choice", Path(manual).parent), Path(manual))
        return out
    for place in places(cli, host):
        look(place)
    if ask_npm and not any(f.argv for f in out):
        pre = _npm_prefix(host)
        if pre:
            look(Place("npm prefix", "the folder npm reports", pre if host.win else pre / "bin"))
    return out


def desktop_app(cli: str, host: Host | None = None) -> bool:
    """True when the vendor's desktop app is installed (which alone cannot answer Libre Terminal)."""
    host = host or Host()
    home, env = host.home, _env_of(host)[1]
    spots: list[Path] = []
    if host.win:
        local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
        prog = Path(env.get("PROGRAMFILES") or r"C:\Program Files")
        spots = {"claude": [local / "Packages" / "Claude_pzs8sxrjxfjjc", local / "AnthropicClaude" / "claude.exe"],
                 "codex": [local / "Packages" / "OpenAI.Codex_2p2nqsd0c76g0"],
                 "agy": [local / "Programs" / "antigravity" / "Antigravity.exe", prog / "Antigravity" / "Antigravity.exe"],
                 "opencode": [local / "Programs" / "OpenCode" / "OpenCode.exe", local / "OpenCode" / "OpenCode.exe"]}.get(cli, [])
    elif host.platform == "darwin":
        app = {"claude": "Claude.app", "codex": "Codex.app", "agy": "Antigravity.app", "opencode": "OpenCode.app"}.get(cli)
        spots = [host.sys_dir("/Applications") / app, home / "Applications" / app] if app else []
    elif cli == "agy":
        spots = [host.sys_dir(p) for p in ("/usr/share/antigravity", "/opt/Antigravity", "/usr/bin/antigravity")]
    for p in spots:
        try:
            if p.exists():
                return True
        except OSError:
            continue
    return False


def wsl_present() -> bool:
    """True when a Linux system is set up in Windows (a tool installed only there cannot be used from Windows).
    Only the registry is read: asking WSL would start the Linux system."""
    if not IS_WIN:
        return False
    import winreg  # noqa: PLC0415
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Lxss") as k:
            return winreg.QueryInfoKey(k)[0] > 0
    except OSError:
        return False


# ------------------------------------------------------------------ the path the person gave
_manual_lock = threading.Lock()


def manual_file() -> Path:
    return local_paths.AI_DIR / "cli-paths.json"


def manual_paths() -> dict:
    """{cli: path} chosen by hand. Kept apart from config.json, which the page receives."""
    try:
        raw = json.loads(manual_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in raw.items() if k in TOOLS and isinstance(v, str) and v} if isinstance(raw, dict) else {}


def set_manual_path(cli: str, path: str | None) -> None:
    with _manual_lock:
        cur = manual_paths()
        cur.pop(cli, None)
        if path:
            cur[cli] = path
        p = manual_file()
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".cli-paths-", suffix=".tmp", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                json.dump(cur, f, indent=2, sort_keys=True)
                f.write("\n")
            local_paths.replace_file(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def check_manual(cli: str, text: str, host: Host | None = None) -> Found:
    """The program at the path the person typed, or ValueError with what is wrong (the message never repeats the path)."""
    host = host or Host()
    s = str(text or "").strip().strip('"').strip("'")
    if not s or len(s) > 1024 or any(ord(c) < 32 for c in s):
        raise ValueError("Paste the full path of the program.")
    if s.startswith("~"):
        s = str(host.home) + s[1:]
    if host.win:
        s = _expand(s, _env_of(host)[1])                 # %LOCALAPPDATA%\... as the vendors' pages write it
    if s.startswith(("\\\\", "//")):
        raise ValueError("The program must be on this computer, not on a network share.")
    p = Path(os.path.normpath(s))
    if not p.is_absolute():
        raise ValueError("Paste the full path, from the drive or / to the program's name.")
    names = file_names(cli, host)
    wanted = " or ".join(names)
    if p.is_dir():
        inside = next((p / n for n in names if (p / n).is_file()), None)
        if inside is None:
            raise ValueError(f"There is no {wanted} in that folder.")
        p = inside
    elif host.win and p.name.lower() == cli:             # `where` also lists npm's script for other shells: its .cmd is beside it
        p = next((p.parent / n for n in names if (p.parent / n).is_file()), p)
    if not p.is_file():
        raise ValueError("There is no file at that path.")
    if (p.name.lower() if host.win else p.name) not in names:
        raise ValueError(f"That is not the command-line tool: the file must be named {wanted}.")
    if not _is_program(p, host):
        raise ValueError("That file is not marked as a program.")
    f = _open(cli, Place("manual", "your choice", p.parent), p, host)
    if f.app:
        raise ValueError("That opens the desktop app. Libre Terminal needs the command-line tool.")
    if not f.argv:
        raise ValueError(REFUSED[f.refused or "wrapper"])
    return f


# ------------------------------------------------------------------ starting it
_chosen: dict = {}


def choose(cli: str, found: Found | None) -> None:
    """Remember which copy answered, so that a turn runs the copy the settings page described."""
    if found is None or not found.argv:
        _chosen.pop(cli, None)
    else:
        _chosen[cli] = (found.signature, found)


def launch(cli: str, host: Host | None = None) -> Found | None:
    """The copy to start now: the one that last answered if it is unchanged and still allowed, else the first usable."""
    host = host or Host()
    manual = manual_paths().get(cli)
    sig, hit = _chosen.get(cli) or (None, None)
    if hit is not None and hit.signature == sig and (hit.how == "manual") == bool(manual and _is_program(Path(manual), host)):
        again = _open(cli, Place(hit.how, hit.name, hit.path.parent), hit.path, host) if hit.path.is_file() else None
        if again is not None and again.argv == hit.argv:
            return again
    return next((f for f in find(cli, host, manual=manual) if f.argv), None)


def check_args(argv: list) -> list:
    """argv, refused when a .cmd wrapper would hand special characters to the command interpreter."""
    if str(argv[0]).lower().endswith(".cmd") and any(_CMD_UNSAFE.search(str(a)) for a in argv):
        raise RuntimeError(REFUSED["wrapper"])
    return argv


def child_env(base: dict | None = None, found: Found | None = None) -> dict:
    """base (default: this process's environment) with a PATH that also holds the tool's own folder and the folders a new
    window would have: a script tool needs its Node.js, which the PATH of an old or windowless start may lack."""
    env = dict(os.environ if base is None else base)
    key = next((k for k in env if k.upper() == "PATH"), "PATH") if IS_WIN else "PATH"
    host = Host()
    front = [str(found.path.parent), *(str(Path(a).parent) for a in found.argv or [])] if found else []
    have = [x for x in env.get(key, "").split(os.pathsep) if x]
    if IS_WIN:
        extra = _split_path(_env_of(host)[1].get("PATH", ""), host)
    else:
        extra = [*_etc_paths(host), *(p.dir for p in _unix_places("gemini", host, dict(os.environ)))]
    seen, out = set(), []
    for d in [*front, *have, *(str(x) for x in extra)]:
        k = _norm(d)
        if k in seen or not os.path.isabs(d) or (d not in have and not os.path.isdir(d)):
            continue
        seen.add(k)
        out.append(d)
    env[key] = os.pathsep.join(out)
    return env
