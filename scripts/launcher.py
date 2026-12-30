"""Install, start, stop and check the terminal on Windows 10/11 (official) and macOS/Linux (experimental, untested).

The double-click files and shell scripts in the project root (Install.cmd, Start.cmd,
Stop.cmd, Setup-Keys.cmd, install.sh, start.sh, stop.sh, setup-keys.sh) are thin
wrappers around this file, so every platform runs the same logic.
Standard library only; works with any Python 3.9 or newer.

  python scripts/launcher.py install [--upgrade] [--with-v4]    create/refresh .venv-v5 (and optional .venv-v4) from lock files
  python scripts/launcher.py start   [--no-browser] [--no-update] [--with-v4] start what is not running, rebuild dashboards, open the browser
  python scripts/launcher.py update  [--check] [--yes] [--enable]  check GitHub for a newer release and update in place
  python scripts/launcher.py stop    [all|ui|v5|v4|backends]     stop all or selected service(s)
  python scripts/launcher.py restart [all|ui|v5|v4|backends]     restart all or selected service(s) (e.g. `restart ui` ~2s)
  python scripts/launcher.py status                              what is running, and where
  python scripts/launcher.py logs    [all|ui|v5|v4] [--errors]   tail service logs, freeze dumps, and patch status
  python scripts/launcher.py keys    [--no-edit]                 edit local/api_keys.env and apply it (optional)
  python scripts/launcher.py smoke   [v5|v4|all]                 live data checks against the running backend(s)
  python scripts/launcher.py health  [--dry-run] [--with-v4]     paced card health run -> local/notes/health-YYYY-MM-DD.csv
  python scripts/launcher.py dashboards                         rebuild local/dashboards.json
  python scripts/launcher.py test    [pattern...] [--fast]      offline checks (scripts/tests/run_all.py)
  python scripts/launcher.py check   [--live-sources]           encoding/EOL, syntax, ruff, hygiene, source & note checks
  python scripts/launcher.py gate    [--only G1,G4] [--offline]  release gate G1-G5 -> local/notes/gates-YYYY-MM-DD.json
  python scripts/launcher.py snapshot [--label NAME] [--force]  create a snapshot zip in local/snapshots/
  python scripts/launcher.py diff    [SNAPSHOT] [--stat]        diff working tree against the latest (or given) snapshot
  python scripts/launcher.py run {v5,v4,ui}                     one service in the foreground (restarts after any abnormal exit)
  python scripts/launcher.py query VIEW [key=value ...] [--json|--csv|--text]  one audited /x/ view from the running UI (--list: views)
  python scripts/launcher.py mcp                                 local MCP server (stdio) over the audited views, for MCP clients
                                                                 (--self-test: is it installed and answering on this PC?)
  python scripts/launcher.py shortcut [--desktop] [--remove]     Windows: Start Menu (and Desktop) shortcuts to Start.cmd

Ports: --ui-port / --v5-port / --v4-port, or the environment variables TERMINAL_UI_PORT /
TERMINAL_V5_PORT / TERMINAL_V4_PORT. Defaults 6950 / 6900 / 6901. `start` remembers the
ports in local/run/ports.json, so later stop/status/smoke/start use the same ones.
Everything binds to 127.0.0.1 only. Everything written at run time goes to local/
(see terminal/local_paths.py; TERMINAL_LOCAL_DIR moves it).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import contextlib
import io
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "terminal"))
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
import local_paths  # noqa: E402  (where keys, state, logs and caches live: local/)
import start_state  # noqa: E402  (which dashboards the page can open on)
from version import VERSION  # noqa: E402
import updater  # noqa: E402

THIS = Path(__file__).resolve()
WIN = os.name == "nt"
HOST = "127.0.0.1"
LOGS = local_paths.LOGS_DIR
RUN = local_paths.RUN_DIR
PORTS_FILE = local_paths.PORTS_FILE
RESTART_CODE = 75                       # scripts/run_backend.py exits with this when its watchdog sees a freeze
PY_VERSION = "3.12"
# install.ps1 asks for the x64 Python on Windows on ARM (no ARM64 builds of several data packages); default: any 3.12
PY_REQUEST = os.environ.get("LT_PYTHON", "").strip() or PY_VERSION
DEFAULT_PORTS = {"v5": 6900, "v4": 6901, "ui": 6950}
ENV_PORT = {"v5": "TERMINAL_V5_PORT", "v4": "TERMINAL_V4_PORT", "ui": "TERMINAL_UI_PORT"}
ENVS = {"v5": ".venv-v5", "v4": ".venv-v4"}
NAMES = {"v5": "Data service (OpenBB Platform 5)", "v4": "Legacy data service (OpenBB 4.7)", "ui": "Terminal page"}
PAGE_PROBE = "/api/config"
START_TIMEOUT = 300                     # seconds; the very first start builds OpenBB's command index
START_WAIT_S = 10.0                     # how long a start waits for another start or a stop of this folder
PAGE_BACK_S = 10.0                      # a page that stops answering just before it is opened: how long it may take to be back
OPENED_S = 5.0                          # a start this soon after the browser was opened belongs to the same wish for a window
STOPPED_CODE = 3                        # `start` was ended by a Stop (Start.cmd: neither a fault nor a terminal that runs)
WARM_WAIT_TIMEOUT = 90                  # seconds to wait for initial landing data and charts before opening the browser

FREE_KEYS = [
    ("FRED", "800k+ U.S. and international macro series, credit spreads, commodity spot, SLOOS", "https://fredaccount.stlouisfed.org/apikeys"),
    ("BLS", "U.S. inflation (CPI/PPI), jobs, wages and productivity detail", "https://data.bls.gov/registrationEngine/"),
    ("EIA", "the Energy dashboard: petroleum, gas, power, STEO outlooks", "https://www.eia.gov/opendata/register.php"),
    ("Congress.gov", "bills, votes, members, committee reports", "https://api.congress.gov/sign-up/"),
    ("FMP", "global fundamentals, estimates, ETF data (free tier: 250 calls/day)", "https://site.financialmodelingprep.com/developer/docs"),
]


# ------------------------------------------------------------------ output
def say(msg=""):
    print(msg, flush=True)


def ok(msg):
    say(f"  [ok] {msg}")


def warn(msg):
    say(f"  [!]  {msg}")


def fail(msg, hint=None, code=1):
    say(f"\nERROR: {msg}")
    if hint:
        say(hint)
    sys.exit(code)


# ------------------------------------------------------------------ paths and settings
def venv_python(env: str) -> Path:
    return ROOT / ENVS[env] / ("Scripts/python.exe" if WIN else "bin/python")


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
        f.flush()
    try:
        local_paths.replace_file(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def resolve_ports(a) -> dict:
    """Command-line flag > environment variable > ports remembered by the last start > default."""
    saved = local_paths.saved_ports()
    out = {}
    for k, default in DEFAULT_PORTS.items():
        v = getattr(a, f"{k}_port", None) or os.environ.get(ENV_PORT[k]) or saved.get(k) or default
        try:
            port = int(v)
        except (ValueError, TypeError):
            fail(f"{ENV_PORT[k]}={v!r} is not a port number.")
        if not 1 <= port <= 65535:
            fail(f"{ENV_PORT[k]}={port} must be between 1 and 65535.")
        out[k] = port
    return out


def want_v4(a) -> bool:
    """True when --with-v4 was requested and not overridden by --skip-v4 (V5-only is the default)."""
    return bool(getattr(a, "with_v4", False)) and not bool(getattr(a, "skip_v4", False))


_SERVER_AUTH = "1.3.6.1.5.5.7.3.1"
_ca_env: dict | None = None


def ca_bundle_env(store_certs=None) -> dict:
    """Windows: {SSL_CERT_FILE, CURL_CA_BUNDLE} -> local/run/ca-bundle.pem, the Mozilla roots Python ships (certifi)
    plus the server-auth roots of the Windows certificate store. requests and httpx trust certifi only, so antivirus
    HTTPS scanning (Avast, AVG, Kaspersky, ESET...) and company proxies, whose re-signing root is only in the Windows store,
    failed every request with CERTIFICATE_VERIFY_FAILED (aiohttp and urllib already read the store). Nothing is trusted
    that Windows does not already trust. requests reads CURL_CA_BUNDLE (REQUESTS_CA_BUNDLE would make OpenBB copy the file
    beside itself on every request, and fail on a path with a dot such as C:\\Users\\john.doe); httpx, aiohttp and
    urllib read SSL_CERT_FILE. A bundle the person set is left alone; any failure keeps the defaults ({})."""
    global _ca_env
    given = store_certs is not None          # tests pass the store; the real one is read once per process
    if _ca_env is not None and not given:
        return _ca_env
    out: dict = {}
    if WIN and not any(os.environ.get(k) for k in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "LT_NO_SYSTEM_CERTS")):
        try:
            import ssl  # noqa: PLC0415

            import certifi  # noqa: PLC0415  (absent in the bare Python that runs the install: then nothing changes)
            base = Path(certifi.where()).read_text(encoding="ascii").rstrip() + "\n"
            if not given:
                store_certs = ssl.enum_certificates("ROOT")
            extra, seen = [], set()
            for der, enc, trust in store_certs:
                if enc != "x509_asn" or der in seen or not (trust is True or _SERVER_AUTH in (trust or ())):
                    continue
                seen.add(der)
                try:        # one malformed store entry would make OpenSSL refuse the whole file: test each alone
                    ssl.create_default_context(cadata=der)
                except (ssl.SSLError, ValueError):
                    continue
                extra.append(ssl.DER_cert_to_PEM_cert(der))
            if extra:
                text = base + "\n# Windows certificate store (server authentication roots)\n" + "".join(extra)
                path = RUN / "ca-bundle.pem"
                try:
                    current = path.read_text(encoding="ascii")
                except (OSError, UnicodeDecodeError):
                    current = None
                if current != text:
                    RUN.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_name(f"ca-bundle.{os.getpid()}.tmp")
                    tmp.write_text(text, encoding="ascii", newline="\n")
                    local_paths.replace_file(tmp, path)
                ssl.create_default_context(cafile=str(path))     # the bundle as a whole must load, or it is not used
                out = {"SSL_CERT_FILE": str(path), "CURL_CA_BUNDLE": str(path)}
        except Exception:  # noqa: BLE001  (never stop a start over this)
            out = {}
    if not given:
        _ca_env = out
    return out


def child_env(ports: dict | None = None, with_v4: bool | None = None) -> dict:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"             # logs and piped output are UTF-8 even on a Windows code page
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONUNBUFFERED"] = "1"
    env.update(ca_bundle_env())
    if ports:
        for k, v in ports.items():
            env[ENV_PORT[k]] = str(v)
    if with_v4 is not None:
        env["TERMINAL_WITH_V4"] = "1" if with_v4 else "0"
    return env


def find_uv() -> str | None:
    found = shutil.which("uv")
    if found:
        return found
    exe = "uv.exe" if WIN else "uv"
    cands = [Path.home() / ".local" / "bin", Path.home() / ".cargo" / "bin"]
    if WIN:
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app:
            cands.append(Path(local_app) / "Programs" / "uv")
    for d in cands:
        if (d / exe).exists():
            return str(d / exe)
    return None


_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_ORIG_URLOPEN = urllib.request.urlopen


# ------------------------------------------------------------------ probing
def probe(name: str, port: int, connect: float = 2) -> str:
    """'up' (says that it is this service), 'busy' (something else holds the port) or 'down'. connect: seconds to wait for a connection.
    Windows takes two seconds to say that nobody listens on a port, and a few milliseconds to connect where somebody does.
    Only ever connects: a port is never taken or listened on to find out, so no firewall has anything to ask the user."""
    try:
        with socket.create_connection((HOST, port), timeout=connect):
            pass
    except OSError:
        return "down"
    if name != "ui":
        return "up" if start_state.who_answers(name, port, timeout=5) else "busy"
    try:
        with _LOCAL_OPENER.open(f"http://{HOST}:{port}{PAGE_PROBE}", timeout=5) as r:
            return "up" if b"backends" in r.read(4096) else "busy"
    except Exception:  # noqa: BLE001  (port open but not answering HTTP yet: still starting, or another program)
        return "busy"


# ------------------------------------------------------------------ install
def run_step(cmd, what, hint=None, env=None, note=""):
    say(f"  {what}{note}...")
    try:
        r = subprocess.run([str(c) for c in cmd], cwd=ROOT, env=env)
    except OSError as e:
        fail(f"{what} failed: {e}", hint)
    if r.returncode != 0:
        fail(f"{what} failed (exit code {r.returncode}).", hint)


def env_works(py: Path) -> bool:
    try:
        return subprocess.run([str(py), "-c", "import sys"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def write_lock(uv, env):
    src = ROOT / "config" / f"requirements-{env}.in"
    lock = ROOT / "config" / f"requirements-{env}.lock.txt"
    tmp = lock.with_name(f"{lock.name}.{os.getpid()}.tmp")
    run_step([uv, "pip", "compile", src, "--universal", "--python-version", PY_VERSION, "--upgrade", "--no-header", "--no-annotate", "--quiet", "-o", tmp],
             f"Resolving the latest versions for {env}", "Check your internet connection and try again.")
    header = (f"# Exact, tested versions for the {env} environment ({ENVS[env]}), all platforms (Windows, macOS, Linux).\n"
              f"# Regenerate with: python scripts/launcher.py install --upgrade   (resolves config/requirements-{env}.in)\n"
              "# Install uses this file as-is (uv pip sync), so every machine gets the same versions.\n")
    _write_atomic(lock, header + tmp.read_text(encoding="utf-8").replace("\r\n", "\n"))
    tmp.unlink(missing_ok=True)


def cmd_install(a):
    uv = find_uv()
    if not uv:
        fail("uv was not found.", "uv installs Python and the packages for this project. Install.cmd / install.sh\n"
             "install it automatically; to do it by hand see https://docs.astral.sh/uv/getting-started/installation/")
    use_v4 = want_v4(a)
    targets = ["v5", "v4"] if use_v4 else ["v5"]
    if any(supervisor_alive(s) for s in DEFAULT_PORTS):
        say("Stopping the running terminal first (its files are in use while it runs).")
        cmd_stop(a)
    say("Installing Python and the data packages into this folder (about " + ("1.5 GB" if use_v4 else "1 GB") + " of disk).")
    say("You will see a lot of download lines; that is normal. Running the install again later is safe and quick.\n")
    net_hint = ("This is usually the network (a company proxy or firewall, a VPN) or antivirus blocking files.\n"
                "Try another network or pause the antivirus, then run the install again: it carries on where it stopped.")
    for i, env in enumerate(targets, 1):
        venv, py = ROOT / ENVS[env], venv_python(env)
        say(f"[{i}/{len(targets)}] {NAMES[env]}  ->  {ENVS[env]}")
        if venv.exists() and not (py.exists() and env_works(py)):
            warn(f"{ENVS[env]} exists but is broken or incomplete; recreating it")
            shutil.rmtree(venv, ignore_errors=True)
        if not py.exists():
            run_step([uv, "venv", venv, "--python", PY_REQUEST, "--seed"], f"Setting up Python {PY_VERSION} in {ENVS[env]}", net_hint, note=" (downloaded if needed)")
        if a.upgrade:
            write_lock(uv, env)
        lock = ROOT / "config" / f"requirements-{env}.lock.txt"
        if not lock.exists():
            fail(f"{lock.relative_to(ROOT)} is missing.", "Restore it from the repository (git checkout -- config) or run with --upgrade.")
        run_step([uv, "pip", "sync", "--compile-bytecode", "--python", py, lock], "Downloading and installing the data packages", net_hint, note=" (the longest step, 1 to 4 minutes)")
        run_step([py, "-c", "from openbb import obb; print('  providers:', len(obb.coverage.providers), ' commands:', len(obb.coverage.commands))"],
                 f"Preparing OpenBB in {ENVS[env]}", "Run the install again; if it keeps failing, delete the " + ENVS[env] + " folder and retry.",
                 env=child_env(), note=" (up to a minute)")
        ok(f"{ENVS[env]} ready")
    updater.clear_sync_pending(ROOT)
    say("\nInstall finished.")
    starter = "double-click Start.cmd" if WIN else "run sh start.sh"
    keys = "Setup-Keys.cmd" if WIN else "sh setup-keys.sh"
    say(f"Next: {starter} to open the terminal.")
    say(f"Optional, any time later: free API keys add more U.S. data ({keys}). The terminal works without any.")


# ------------------------------------------------------------------ run one service (supervisor)
def child_cmd(name: str, p: dict) -> list:
    if name in ("v5", "v4"):
        return [str(venv_python(name)), str(ROOT / "scripts" / "run_backend.py"), name, "--host", HOST, "--port", str(p[name]),
                "--apps-json", str(local_paths.backend_dir(name) / "apps.json"), "--no-filter"]
    # the UI server reads the backend ports from TERMINAL_V5_PORT / TERMINAL_V4_PORT (set by child_env)
    return [str(venv_python("v5")), str(ROOT / "terminal" / "server.py"), "--host", HOST, "--port", str(p["ui"])]


def hold(name: str, wait: float = 0.0):
    """The lock `name` of this folder, or None when another process still has it after `wait` seconds. close() gives it back, and it goes
    with the process that holds it however that ends, so nothing is ever locked by one that is gone."""
    try:
        RUN.mkdir(parents=True, exist_ok=True)
        f = open(RUN / f"{name}.lock", "a+b")  # noqa: SIM115  (it is the lock: open for as long as it is held)
    except OSError:
        return io.BytesIO()                     # a folder that takes no file: nothing to agree on there
    end = time.monotonic() + wait
    while True:
        try:
            if WIN:
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return f
        except OSError:
            if time.monotonic() >= end:
                f.close()
                return None
        time.sleep(0.05)


STOP_FILE = "stop.txt"                   # local/run: the last Stop, "<its own number> asked|stopping|stopped"


def last_stop() -> str:
    """What the last Stop of this folder wrote, "" without one."""
    for _ in range(20):
        try:
            return (RUN / STOP_FILE).read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""
        except OSError:
            time.sleep(0.02)                    # being replaced this moment
    return ""


class Stopped(Exception):
    """This start was ended by a Stop."""


class Going:
    """One run of `start`, for as long as no Stop has ended it. A Stop asked for since it began ends it; one that was at work already does not: this start
    waits for the lock until that is done. After that every further word of a Stop is one that takes away what this start has started."""

    def __init__(self):
        self.seen, self.lock, self.begun = last_stop(), None, []

    def take(self, lock):
        self.lock, now = lock, last_stop()
        if now.split()[:1] != self.seen.split()[:1]:
            raise Stopped
        self.seen = now

    def check(self):
        if last_stop() != self.seen:
            raise Stopped

    def let_go(self):
        """The lock is free again once everything begun has its pid file, by which a Stop finds it."""
        end = time.monotonic() + 5
        while not self.lock.closed and time.monotonic() < end and not all(pidfile(s).exists() for s in self.begun):
            time.sleep(0.05)
        self.lock.close()


OPENING = "opening"                      # local/run: the start that opens the browser holds opening.lock; opening.json says where


def claim_opening(url: str, going: Going) -> tuple:
    """(the lock that makes this start the one that opens the browser, "") or (None, the address that another start is about to open). One that a Stop
    has ended does not count: it gives the lock back in a moment."""
    file, number = RUN / f"{OPENING}.json", going.seen.split()[:1]
    end = time.monotonic() + START_WAIT_S
    while True:
        lock = hold(OPENING)
        if lock:
            with contextlib.suppress(OSError):
                _write_atomic(file, json.dumps({"url": url, "stop": number}))
            return lock, ""
        try:
            said = json.loads(file.read_text(encoding="utf-8"))
            if said["stop"] == number:
                return None, said["url"]
        except (OSError, ValueError, KeyError, TypeError):
            said = {}                   # it took the lock this moment and has not written yet
        if time.monotonic() > end:
            return None, said.get("url") or url
        time.sleep(0.05)


def pidfile(name: str) -> Path:
    return RUN / f"{name}.json"


RESTART_DELAYS = (2, 5, 15, 30, 60)      # seconds before restart number 1, 2, 3...
CRASH_LIMIT, CRASH_WINDOW = 5, 600       # give up after 5 abnormal exits within 10 minutes


def restart_decision(code: int, crashes: list, now: float) -> tuple:
    """(restart?, seconds to wait, reason) after the service exited with `code`. `crashes` holds the times of earlier
    abnormal exits and is updated in place. Exit code 0 is a normal stop; anything else is restarted, with growing
    pauses, until CRASH_LIMIT abnormal exits fall inside CRASH_WINDOW seconds."""
    if code == 0:
        return False, 0, "stopped normally"
    crashes[:] = [t for t in crashes if now - t < CRASH_WINDOW] + [now]
    if len(crashes) >= CRASH_LIMIT:
        return False, 0, f"{len(crashes)} crashes within {CRASH_WINDOW // 60} minutes; not restarting again"
    why = "stopped answering (watchdog)" if code == RESTART_CODE else f"exited with code {code}"
    return True, RESTART_DELAYS[min(len(crashes) - 1, len(RESTART_DELAYS) - 1)], why


# ------------------------------------------------------------------ service logs
LOG_LIMIT = 5 * 1024 * 1024         # rotate <name>.log beyond this size
LOG_KEEP = 2                        # generations kept: <name>.log.1 and <name>.log.2


class RotatingLog:
    """local/logs/<name>.log, owned by a background supervisor (`run --log`).

    The supervisor's own lines and its child's output (read from a pipe) are written here, and the file is rotated
    by size at every child (re)start and while the child runs, so a long session cannot grow it without bound. Only
    the supervisor holds the file open, so the rename also works on Windows; when a reader holds it there, writing
    continues and the rename is tried again after retry_s seconds. The children redact their own output before it
    gets here, so this copies bytes unchanged."""

    def __init__(self, path: Path, limit: int | None = None, keep: int = LOG_KEEP, retry_s: float = 60.0):
        self.path, self.limit, self.keep, self.retry_s = Path(path), limit or LOG_LIMIT, keep, retry_s
        self.lock = threading.Lock()
        self.next_try = 0.0
        self._open()

    def _open(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fh = open(self.path, "ab")  # noqa: SIM115  (held open for the life of the log; closed by _rotate/close)
        self.size = self.fh.tell()

    def generation(self, i: int) -> Path:
        return self.path.with_name(f"{self.path.name}.{i}")

    def _rotate(self):                      # caller holds self.lock
        if time.monotonic() < self.next_try:
            return
        self.fh.close()
        try:
            for i in range(self.keep, 1, -1):
                if self.generation(i - 1).exists():
                    self.generation(i - 1).replace(self.generation(i))
            self.path.replace(self.generation(1))
        except OSError:
            self.next_try = time.monotonic() + self.retry_s
        self._open()

    def rotate_if_large(self):
        with self.lock:
            if self.size > self.limit:
                self._rotate()

    def write(self, data: bytes):
        if not data:
            return
        with self.lock:
            try:
                self.fh.write(data)
                self.fh.flush()
            except (OSError, ValueError):
                return
            self.size += len(data)
            if self.size > self.limit:
                self._rotate()

    def close(self):
        with self.lock:
            self.fh.close()


class _LogText:
    """sys.stdout/sys.stderr of a logging supervisor: text into its RotatingLog."""
    encoding = "utf-8"

    def __init__(self, log: RotatingLog):
        self.log = log

    def write(self, s: str) -> int:
        self.log.write(s.encode("utf-8", "replace"))
        return len(s)

    def flush(self):
        pass

    def isatty(self) -> bool:
        return False


def pump_output(stream, log: RotatingLog):
    """Copy a child's piped output into the log until the child closes it."""
    fd = stream.fileno()
    while True:
        try:
            chunk = os.read(fd, 65536)
        except OSError:
            break
        if not chunk:
            break
        log.write(chunk)


def cmd_run(a):
    """Run one service in the foreground; restart it after any abnormal exit (capped, see restart_decision).

    With --log (how `start` runs it in the background), output goes to local/logs/<service>.log with size rotation.
    One supervisor per service: the pid file names one, so `stop` could never end a second. The wait is for one just stopped."""
    lock = hold(a.service, wait=3.0)
    if lock is None:
        say(f"{NAMES[a.service]} is already being run by another process of this folder.")
        return 0
    with contextlib.closing(lock):
        return _supervise(a)


def _supervise(a):
    name, p = a.service, resolve_ports(a)
    log = None
    if getattr(a, "log", False):
        try:
            log = RotatingLog(LOGS / f"{name}.log")
            sys.stdout = sys.stderr = _LogText(log)
        except OSError:
            log = None
    py = venv_python("v5" if name == "ui" else name)
    if not py.exists():
        fail(f"{ENVS['v5' if name == 'ui' else name]} is missing.", "Run the install first (Install.cmd / install.sh).")
    cmd = child_cmd(name, p)
    code, crashes = 0, []
    stopped_file = RUN / f"{name}.stopped.json"            # written when this supervisor gives up (the page stops waiting)
    try:
        stopped_file.unlink()
    except OSError:
        pass
    while True:
        if log:
            log.rotate_if_large()
        say(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] {NAMES[name]} -> http://{HOST}:{p[name]}")
        pipe = {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT} if log else {}
        proc = subprocess.Popen(cmd, cwd=ROOT, env=child_env(p), **pipe)
        pump = threading.Thread(target=pump_output, args=(proc.stdout, log), daemon=True, name=f"{name}-log") if log else None
        if pump:
            pump.start()
        try:
            _write_atomic(pidfile(name), json.dumps({"supervisor": os.getpid(), "child": proc.pid, "port": p[name], "root": str(ROOT),
                                                         "backends": [p["v5"], p["v4"]], "start": os.urandom(8).hex()}))
        except OSError as e:            # the service runs on; `stop` still finds this supervisor in the previous pid file
            say(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] could not record the new process in {pidfile(name).name}: {e}")
        try:
            code = proc.wait()
        except KeyboardInterrupt:
            proc.terminate()
            code = proc.wait()
            break
        finally:
            if pump:
                pump.join(5)            # the child's last lines land before the supervisor's own
        if code > 2 ** 31:
            code -= 2 ** 32                 # Windows reports a killed process as 4294967295: show it as -1
        again, delay, why = restart_decision(code, crashes, time.monotonic())
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        if not again:
            if code:
                say(f"[{stamp}] {NAMES[name]} {why}. Last log lines are above; freeze dumps (if any) are in {LOGS}. Start it again with Start.cmd / start.sh.")
                try:
                    stopped_file.write_text(json.dumps({"time": stamp, "code": code, "why": why}), encoding="utf-8")
                except OSError:
                    pass
            break
        extra = f" (details in {LOGS / f'{name}-freeze-*.txt'})" if code == RESTART_CODE else ""
        say(f"[{stamp}] {NAMES[name]} {why}{extra}; restart {len(crashes)} of at most {CRASH_LIMIT - 1} in {CRASH_WINDOW // 60} minutes, in {delay} s...")
        try:
            time.sleep(delay)
        except KeyboardInterrupt:
            break
    try:
        if json.loads(pidfile(name).read_text(encoding="utf-8")).get("supervisor") == os.getpid():
            pidfile(name).unlink()
    except (OSError, ValueError):
        pass
    say(f"{NAMES[name]} exited (code {code}).")
    return code


def _build_dashboards(p: dict, with_v4: bool | None = None) -> tuple[list[str], str]:
    """(what the build said, "") or ([], why it failed). A failed build leaves the previous set as it is."""
    # build_dashboards.py reads the backend ports from TERMINAL_V5_PORT / TERMINAL_V4_PORT (set by child_env)
    cmd = [str(venv_python("v5")), str(ROOT / "scripts" / "build_dashboards.py")]
    try:
        r = subprocess.run(cmd, cwd=ROOT, env=child_env(p, with_v4=with_v4), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        return [], str(e)
    if r.returncode != 0:
        return [], ((r.stderr or r.stdout).strip().splitlines()[-1:] or ["unknown error"])[0][:200]
    return r.stdout.strip().splitlines(), ""


def rebuild_dashboards(p: dict, quiet=False, with_v4: bool | None = None, going=None) -> bool:
    lines, why = _build_dashboards(p, with_v4)
    if going:
        going.check()                       # a Stop during the build: that is why it failed
    if why:
        warn(f"dashboards: could not rebuild ({why}); using the previous set")
        return False
    if quiet:      # start: one plain line; `launcher.py dashboards` prints the full coverage report
        if lines:
            ok(f"Dashboards ready ({lines[0].split(',')[0]})")
        return True
    for line in lines:
        say(f"  dashboards: {line}")
    return True


DASHBOARDS_JOB = "dashboards"            # local/run/dashboards.json: the background build and how far it is (terminal/start_state.py reads it)


def dashboards_when_ready(p: dict, with_v4: bool) -> int:
    """Build the dashboards as soon as the data service answers: `start` runs this in the background, so that the page opens at once on the last good
    set. Says how it went in local/run/dashboards.json. Without the legacy service (down this time) the previous set stays, if there is one."""
    lock = hold(DASHBOARDS_JOB)
    if lock is None:
        return 0                            # a build of this folder is under way already
    with contextlib.closing(lock):
        return _dashboards_when_ready(p, with_v4)


def _dashboards_when_ready(p: dict, with_v4: bool) -> int:
    def tell(state, why="", lines=()):
        own = {"supervisor": os.getpid(), "root": str(ROOT)} if state in ("waiting", "building") else {}       # `stop` ends a build that still runs
        with contextlib.suppress(OSError):
            _write_atomic(pidfile(DASHBOARDS_JOB), json.dumps({**own, "state": state, "why": why, "lines": list(lines)[:1], "at": time.time()}))
        return 0 if state == "ready" else 1

    tell("waiting")
    up, deadline = {}, time.monotonic() + START_TIMEOUT
    for s in ["v5", "v4"] if with_v4 else ["v5"]:
        up[s] = _until_up(s, p, deadline, poll=0.5)
    if not up["v5"]:
        return tell("failed", "the data service did not start")
    if with_v4 and not up["v4"] and local_paths.DASHBOARDS_FILE.exists():
        return tell("failed", "the legacy data service did not start; the previous dashboards stay")
    tell("building")
    lines, why = _build_dashboards(p, with_v4=bool(up.get("v4")))
    return tell("failed" if why else "ready", why, lines)


# ------------------------------------------------------------------ start / stop / status
def resolve_service_targets(target: str = "all") -> list[str]:
    if target == "all":
        return ["ui", "v5", "v4"]
    if target == "backends":
        return ["v5", "v4"]
    if target in ("ui", "v5", "v4"):
        return [target]
    raise ValueError(f"Unknown service target: {target!r}")


def _other_port(name: str, p: dict) -> int:
    """A port near the taken one that nobody has."""
    port = p[name]
    for _ in range(20):
        port = port + 100 if port + 100 <= 65535 else 20000
        if port not in p.values() and probe(name, port, connect=0.1) == "down":
            break
    return port


def port_taken(names: list, p: dict, with_v4: bool = False, page: bool = True) -> None:
    """Say that other programs have the ports of these services, and what to do. page: also where the terminal page reads it (server.service_status),
    until the service is started or stopped."""
    command = f"{'Start.cmd' if WIN else 'sh start.sh'}{' --with-v4' if with_v4 else ''}" + "".join(f" --{s}-port {_other_port(s, p)}" for s in names)
    for s in names:
        warn(f"Port {p[s]} is used by another program, so the {NAMES[s]} cannot start there.")
        if page:
            with contextlib.suppress(OSError):
                pidfile(s).unlink(missing_ok=True)          # of a supervisor that is gone
                _write_atomic(RUN / f"{s}.stopped.json", json.dumps({"why": f"port {p[s]} is used by another program", "port": p[s], "command": command}))
    say(f"     Close {'that program' if len(names) == 1 else 'those programs'} and start again, or use another port: open a command prompt in this folder and run")
    say(f"     {command}")


def leave_old_ports(names: list, p: dict, with_v4: bool) -> list:
    """End what runs here on other ports than the ones asked for now, and a page server that looks for its data services on others. Gives their names."""
    ended = []
    for s in names:
        try:
            now = json.loads(pidfile(s).read_text(encoding="utf-8"))
            old, asks = int(now["port"]), now.get("backends")
        except (OSError, ValueError, KeyError, TypeError):
            continue  # lt-allow: no pid file, or a damaged one: nothing of ours is known to run there
        moved = old != p[s] or (s == "ui" and bool(asks) and (asks[0] != p["v5"] or (with_v4 and asks[1] != p["v4"])))
        if not moved or not supervisor_alive(s):
            continue
        kill_tree(int(now["supervisor"]))
        pidfile(s).unlink(missing_ok=True)
        end = time.monotonic() + 5
        while time.monotonic() < end and probe(s, old, connect=0.1) != "down":
            time.sleep(0.1)
        ended.append(s)
    if ended and supervisor_alive(DASHBOARDS_JOB):          # it waits for the data service on the old port
        kill_tree(int(json.loads(pidfile(DASHBOARDS_JOB).read_text(encoding="utf-8"))["supervisor"]))
    return ended


def spawn(name: str, p: dict):
    """Start `launcher.py run <name> --log` in the background, detached from this console. The supervisor writes
    local/logs/<name>.log itself (RotatingLog), so nothing else holds that file open."""
    _detached(["run", name, "--log"], p)


def _detached(args: list, p: dict):
    cmd = [str(venv_python("v5")), str(THIS), *args, "--ui-port", str(p["ui"]), "--v5-port", str(p["v5"]), "--v4-port", str(p["v4"])]
    kw = dict(cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=child_env(p), close_fds=True)
    if WIN:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw)       # CREATE_BREAKAWAY_FROM_JOB: survive the console closing
        except OSError:
            subprocess.Popen(cmd, creationflags=flags, **kw)
    else:
        subprocess.Popen(cmd, start_new_session=True, **kw)


def supervisor_alive(name: str) -> bool:
    try:
        pid = int(json.loads(pidfile(name).read_text(encoding="utf-8"))["supervisor"])
    except (OSError, ValueError, KeyError):
        return False
    return pid_alive(pid) and "launcher.py" in command_line(pid)     # a stale file whose PID was reused does not count


def pid_alive(pid: int) -> bool:
    if WIN:
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, int(pid))     # PROCESS_QUERY_LIMITED_INFORMATION
            if handle:
                try:
                    code = ctypes.c_ulong()
                    if kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                        return code.value == 259                        # STILL_ACTIVE
                finally:
                    kernel32.CloseHandle(handle)
        except Exception:  # noqa: BLE001
            pass
        r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True)
        return f'"{pid}"' in r.stdout
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def tail(path: Path, n=12) -> str:
    try:
        return "\n".join(path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return "(no log)"


PROTECTED_CACHE = local_paths.PROTECTED_CACHE
_is_protected_cache = local_paths._is_protected_cache
prune_local = local_paths.prune_local


def keys_need_apply(env_file: Path | None = None, stamp: Path | None = None) -> bool:
    """True when local/api_keys.env changed since apply_keys.py last applied it (or was never applied)."""
    env_file = env_file or local_paths.KEYS_FILE
    stamp = stamp or (local_paths.RUN_DIR / "keys-applied.json")
    if not env_file.exists():
        return False
    try:
        done = float(json.loads(stamp.read_text(encoding="utf-8")).get("env_mtime", 0))
    except (OSError, ValueError, TypeError, AttributeError):
        return True
    return env_file.stat().st_mtime > done + 0.001


def apply_keys_if_changed(running: bool) -> None:
    """Edits to api_keys.env take effect on the next start without running Setup-Keys (cheap and idempotent)."""
    if not keys_need_apply():
        return
    r = subprocess.run([str(venv_python("v5")), str(ROOT / "scripts" / "apply_keys.py"), "--quiet"], cwd=ROOT, env=child_env(),
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    for line in (r.stdout or "").strip().splitlines():
        say(f"  {line}")
    if r.returncode:
        warn("API keys were not applied (see above); the terminal starts with the keys applied before.")
    elif running:
        warn("API keys changed while the data backends were running: stop and start the terminal to use them.")


def wait_for_warm(port: int, timeout: float = WARM_WAIT_TIMEOUT, poll: float = 1.0, going=None) -> dict | None:
    """Wait for phase-1 landing caches & charts before opening the browser, printing live progress. going: see _until_up."""
    url = f"http://{HOST}:{port}/api/warm"
    started = time.monotonic()
    deadline = started + timeout
    announced = False
    reported: set[str] = set()
    last_tick = started
    last_data: dict | None = None

    def _report_steps(data: dict) -> bool:
        progressed = False
        for st in data.get("steps") or []:
            if st.get("phase") != "landing":
                continue
            sid = st.get("id")
            state = st.get("state")
            if sid and sid not in reported and state in ("done", "failed"):
                reported.add(sid)
                progressed = True
                label = st.get("label") or sid
                if state == "done":
                    ok(f"{label} ({(st.get('ms') or 0) / 1000:.1f} s)")
                else:
                    warn(f"{label} (will retry in UI)")
        return progressed

    while True:
        if going:
            going.check()
        data = None
        try:
            opener = _LOCAL_OPENER.open if urllib.request.urlopen is _ORIG_URLOPEN else urllib.request.urlopen
            with opener(url, timeout=5) as r:
                data = json.loads(r.read().decode("utf-8"))
        except (OSError, ValueError, urllib.error.URLError):
            data = None
        if isinstance(data, dict):
            last_data = data
            if data.get("landing_ready"):
                if announced:
                    _report_steps(data)
                    elapsed = data.get("elapsed_s") if data.get("elapsed_s") is not None else (time.monotonic() - started)
                    ok(f"First data loaded ({elapsed:.0f} s); the rest keeps loading in the background.")
                return data
            if not announced:
                say("Loading the first market data and charts (up to 90 seconds; faster on later starts)...")
                announced = True
                last_tick = time.monotonic()
            if _report_steps(data):
                last_tick = time.monotonic()
            elif time.monotonic() - last_tick >= 12:
                cur = data.get("current") or "building caches"
                elapsed = data.get("elapsed_s") if data.get("elapsed_s") is not None else (time.monotonic() - started)
                say(f"  ... still loading: {cur} ({elapsed:.0f} s)")
                last_tick = time.monotonic()
        if time.monotonic() >= deadline:
            if announced or last_data is not None:
                warn(f"Still loading after {int(timeout)} s; opening the terminal now. Cards finish loading on their own.")
            return last_data
        time.sleep(poll)


def _start_services(a) -> tuple[list[str], bool]:
    use_v4 = want_v4(a)
    services = ["v5", "ui"]
    if use_v4:
        if venv_python("v4").exists():
            services = ["v5", "v4", "ui"]
        else:
            warn("--with-v4 requested, but .venv-v4 is not installed. Run Install.cmd --with-v4 first; starting V5 only.")
            use_v4 = False
    return services, use_v4


def _forward_start_args(a) -> list[str]:
    out: list[str] = []
    if getattr(a, "no_browser", False):
        out.append("--no-browser")
    if getattr(a, "no_wait", False):
        out.append("--no-wait")
    if getattr(a, "wait", False):
        out.append("--wait")
    if getattr(a, "with_v4", False):
        out.append("--with-v4")
    if getattr(a, "skip_v4", False):
        out.append("--skip-v4")
    for flag, attr in (("--ui-port", "ui_port"), ("--v5-port", "v5_port"), ("--v4-port", "v4_port")):
        val = getattr(a, attr, None)
        if val is not None:
            out += [flag, str(val)]
    return out


def _stop_for_update(a) -> None:
    stop_args = argparse.Namespace(
        service="all",
        ui_port=getattr(a, "ui_port", None),
        v5_port=getattr(a, "v5_port", None),
        v4_port=getattr(a, "v4_port", None),
    )
    cmd_stop(stop_args)
    p = resolve_ports(a)
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        sups = any(supervisor_alive(s) for s in ("ui", "v5", "v4"))
        listeners = listening_pids_map([p[s] for s in ("ui", "v5", "v4")])
        all_lpids = sorted({pid for pids in listeners.values() for pid in pids})
        l_cmds = command_lines(all_lpids) if all_lpids else {}
        ours_listening = any(ours(c) for c in l_cmds.values())
        if not sups and not ours_listening:
            return
        time.sleep(0.3)


UPDATE_SEEN = "update-seen.json"         # local/run: the newer release that the check of an earlier start found


def _update_seen(cur: str) -> dict | None:
    """The newer release found behind an earlier start, forgotten once it is installed."""
    f = RUN / UPDATE_SEEN
    try:
        got = json.loads(f.read_text(encoding="utf-8"))
        if got["for"] == cur and got["release"]["version"] != cur:
            return got["release"]
    except FileNotFoundError:
        return None  # lt-allow: no such note is the usual case, nothing was found yet
    except (OSError, ValueError, KeyError, TypeError) as e:
        warn(f"The note of a newer version could not be read ({type(e).__name__}); looking again.")
    with contextlib.suppress(OSError):
        f.unlink()
    return None


def _look_for_update(cur: str) -> None:
    """Ask GitHub while the terminal starts. A newer release is said now and offered before the next start: this one is not held back by a slow answer."""
    rel = updater.check_for_update(root=ROOT, current=cur, quiet=True)
    if rel is None:
        return
    with contextlib.suppress(OSError):
        _write_atomic(RUN / UPDATE_SEEN, json.dumps({"for": cur, "release": rel}))
    say(f"A newer version of Libre Terminal is available: {rel['version']} (you have {cur}). The next start offers it; to update now, run: launcher.py update")


def _maybe_update_on_start(a) -> int | None:
    if not updater.is_git_checkout(ROOT):
        pending = updater.read_sync_pending(ROOT)
        if pending:
            warn(f"Previous update to {pending.get('version') or 'a newer version'} still needs Python package sync.")
            if WIN and updater.is_interactive():
                say("Finishing package update now (this can take 1 to 4 minutes)...")
                if updater.sync_dependencies(ROOT, with_v4=bool(pending.get("with_v4"))) == 0:
                    updater.clear_sync_pending(ROOT)
                    ok("Package sync finished.")
                else:
                    warn("Package sync did not finish.")
                    say("Double-click Install.cmd to finish updating packages, then Start.cmd.")
                    return 1
            else:
                say("Double-click Install.cmd to finish updating packages, then Start.cmd." if WIN
                    else "Run `sh install.sh` to finish updating packages.")
                return 1
    if not WIN or getattr(a, "no_update", False):
        return None
    if os.environ.get("TERMINAL_NO_UPDATE", "").strip().lower() in ("1", "true", "yes"):
        return None
    if updater.is_git_checkout(ROOT) or updater.is_update_check_disabled(ROOT) or not updater.is_interactive():
        return None
    try:
        cur = updater.installed_version(ROOT)
    except updater.UpdateError:
        return None
    rel = _update_seen(cur)
    if rel is None:                     # nothing known: the page first, and the question to GitHub behind it
        threading.Thread(target=_look_for_update, args=(cur,), daemon=True, name="update-check").start()
        return None
    choice = updater.prompt_user_update(rel, cur, say_fn=say)
    if choice == "no":
        say(f"Skipping update; starting Libre Terminal {cur}...")
        return None
    if choice == "disable":
        try:
            updater.set_update_check_disabled(True, ROOT)
        except OSError as e:
            warn(f"Could not save update preference: {e}")
        say("Startup update checks turned off. You can still update any time with: launcher.py update (or turn checks back on with: launcher.py update --enable).")
        say(f"Starting Libre Terminal {cur}...")
        return None
    if choice == "cancel":
        say("\nCancelled.")
        return 1
    try:
        res = updater.perform_update(
            rel,
            root=ROOT,
            stop_fn=lambda: _stop_for_update(a),
            sync_fn=lambda with_v4=False: updater.sync_dependencies(ROOT, with_v4=with_v4),
            say_fn=say,
        )
    except updater.IncompleteRollbackError as e:
        warn(f"Update did not finish cleanly: {e}")
        say("Do not delete that backup folder until you restore or re-extract Libre Terminal.")
        return 1
    except updater.UpdateError as e:
        warn(f"Could not update: {e}")
        say(f"Starting your current version ({cur})...")
        return None
    if res.get("sync_failed"):
        warn(f"Program files updated to {res['version']}, but package sync did not finish.")
        say("Double-click Install.cmd to finish updating packages, then Start.cmd.")
        return 1
    ok(f"Updated Libre Terminal to {res['version']}. Starting the new version...")
    cmd = [str(venv_python("v5")), str(ROOT / "scripts" / "launcher.py"), "start", "--no-update", *_forward_start_args(a)]
    return subprocess.run(cmd, cwd=ROOT).returncode


def _until_up(s: str, p: dict, deadline: float, poll: float = 2.0, going=None) -> bool:
    """Wait for a service: True once it answers, False past the deadline or when its supervisor is gone. going: the start that waits; raises Stopped when a
    Stop has ended it (which says so before it takes anything away, so what is gone by a Stop is never taken for a fault)."""
    grace = time.monotonic() + 15              # the supervisor needs a moment to write its pid file
    named = False
    while True:
        up = probe(s, p[s], connect=min(2.0, max(0.1, poll))) == "up"
        named, was = pidfile(s).exists(), named
        gone = not up and ((was and not named and not supervisor_alive(s))              # `stop` took it away meanwhile
                           or ((RUN / f"{s}.stopped.json").exists() and not supervisor_alive(s))
                           or time.monotonic() > deadline or (time.monotonic() > grace and not supervisor_alive(s) and probe(s, p[s]) == "down"))
        if going:
            going.check()
        if up or gone:
            return up
        time.sleep(poll)


def _report_dashboards(timeout: float = 120.0, going=None) -> None:
    """Say how the background build of the dashboards went. going: see _until_up."""
    end, seen = time.monotonic() + timeout, False
    grace = time.monotonic() + 15
    while time.monotonic() < end:
        try:
            st = json.loads(pidfile(DASHBOARDS_JOB).read_text(encoding="utf-8"))
            seen = True
        except (OSError, ValueError):
            st = {}
        if going:
            going.check()
        if not st:
            if (seen or time.monotonic() > grace) and not pidfile(DASHBOARDS_JOB).exists():
                warn("dashboards: the build was stopped; the page keeps the previous set")
                return
        if st.get("state") == "ready":
            ok(f"Dashboards ready ({str((st.get('lines') or ['']) [0]).split(',')[0]})")
            return
        if st.get("state") == "failed":
            warn(f"dashboards: could not rebuild ({st.get('why')}); using the previous set")
            return
        time.sleep(0.5)
    warn("dashboards: still being built; the page shows the previous set until then")


def cmd_start(a):
    p = resolve_ports(a)
    prune_local()
    if not venv_python("v5").exists():
        fail("The terminal is not installed yet.", "Run Install.cmd (Windows, double-click) or sh install.sh (experimental on macOS/Linux) first.")
    if (rc_upd := _maybe_update_on_start(a)) is not None:
        return rc_upd
    going, opening, url = Going(), None, f"http://{HOST}:{p['ui']}"
    if not a.no_browser:
        opening, where = claim_opening(url, going)
        if opening is None:
            say(f"Libre Terminal is already starting in another window, at {where}")
            say("That start opens your browser. If nothing opens, copy the address into your browser.")
            return 0
    with opening or contextlib.nullcontext():
        return _start_alone(a, p, going, url, opening)


def _start_alone(a, p: dict, going: Going, url: str, opening) -> int:
    """cmd_start as the one that opens the browser (opening: the lock that says so; None with --no-browser)."""
    # one start or stop at a time, up to the moment the page answers: two at once would each start everything
    lock = hold("start", wait=START_WAIT_S)
    if lock is None:
        say("The terminal is already being started or stopped in another window.")
        if last_stop().endswith(("asked", "stopping")) or probe("ui", p["ui"], connect=0.3) != "up":
            say("Wait for that window to finish. If nothing happens there, close it and start again.")
            return 1
        say(f"Libre Terminal is open at {url}")
        if not a.no_browser:
            webbrowser.open(url)
        return 0
    try:
        going.take(lock)
        return _start(a, p, going, opening)
    except Stopped:
        going.let_go()
        say("\nStopped before the start was finished. Start it again whenever you want to use it.")
        return STOPPED_CODE
    finally:
        lock.close()


def _start(a, p: dict, going: Going, opening=None) -> int:
    """cmd_start while it holds the lock; gives it back once the page answers and everything started has its pid file."""
    services, use_v4 = _start_services(a)
    if use_v4:
        os.environ["TERMINAL_WITH_V4"] = "1"            # the page's server knows from its first answer on, before the service has a pid file
    elif not supervisor_alive("v4"):
        for f in (pidfile("v4"), RUN / "v4.stopped.json"):
            f.unlink(missing_ok=True)                   # of a start with it that crashed: this one runs without
    if again := leave_old_ports(services, p, use_v4):
        say(f"The ports have changed: {' and '.join(NAMES[s] for s in again)} start{'s' if len(again) == 1 else ''} again.")
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
        found = dict(zip(services, ex.map(lambda s: probe(s, p[s], connect=0.1), services)))
    apply_keys_if_changed(running=any(found[s] == "up" for s in services if s != "ui"))
    if len(set(p.values())) < 3:
        fail(f"Ports must differ: {p}")
    blocked = [s for s in services if found[s] == "busy" and not supervisor_alive(s)]
    if "ui" in blocked:
        port_taken(blocked, p, use_v4, page=False)
        return 1                                # nothing else is started for a page that cannot open
    _write_atomic(PORTS_FILE, json.dumps(p))
    port_msg = "" if p == DEFAULT_PORTS else f" on ports UI {p['ui']}, V5 {p['v5']}" + (f", V4 {p['v4']}" if use_v4 else "")
    say(f"Starting the terminal{port_msg} ...")
    if blocked:
        port_taken(blocked, p, use_v4)
    for s in services:
        if s not in blocked and not supervisor_alive(s):
            (RUN / f"{s}.stopped.json").unlink(missing_ok=True)         # why an earlier start failed: the page would say it of this one

    def launch(s, state=None):
        going.check()
        if s in blocked:
            return
        state = state or probe(s, p[s])
        if state == "up":
            say(f"  {NAMES[s]} already running on :{p[s]}")
        elif state == "busy" and not supervisor_alive(s):
            blocked.append(s)                   # taken since the look at the ports above
            port_taken([s], p, use_v4)
        elif state == "down" and not supervisor_alive(s):
            spawn(s, p)
            going.begun.append(s)

    deadline = time.monotonic() + START_TIMEOUT
    up = {}

    def wait_for(s, poll=2.0):
        if s in blocked:
            up[s] = False
            return
        up[s] = _until_up(s, p, deadline, poll, going)
        url = f"http://{HOST}:{p[s]}"
        if up[s]:
            ok(f"{NAMES[s]:<34} {url}")
        else:
            warn(f"{NAMES[s]:<34} {url}  did not start. Last lines of {LOGS / f'{s}.log'}:")
            say("       " + tail(LOGS / f"{s}.log").replace("\n", "\n       "))

    backends = [s for s in services if s != "ui"]
    url = f"http://{HOST}:{p['ui']}"

    def show(word="open"):
        """Open the page, if this start still counts and the page answers this moment: minutes may have passed since it did."""
        if not _until_up("ui", p, time.monotonic() + PAGE_BACK_S, 0.2, going):
            up["ui"] = False
            warn(f"The page at {url} does not answer any more, so it is not opened. Last lines of {LOGS / 'ui.log'}:")
            say("       " + tail(LOGS / "ui.log").replace("\n", "\n       "))
            return
        say(f"\nLibre Terminal is {word} at {url}")
        if not a.no_browser:
            say("Your browser should open it now. If it does not, copy that address into your browser.")
            webbrowser.open(url)
            if opening:                         # this start may go on for a minute; one that comes later opens a window of its own
                later = threading.Timer(OPENED_S, opening.close)
                later.daemon = True
                later.start()

    def without():
        say(f"\nThe page is open at {url}, but {' and '.join(NAMES[s] for s in backends if not up[s])} did not start: cards that need it stay empty.")

    if not getattr(a, "wait", False):
        # the page first: it opens on the dashboards of the last start (terminal/start_state.py) and fills as the data service comes up
        launch("ui", found["ui"])
        for s in backends:
            launch(s, found[s])
        if "v5" not in blocked and not supervisor_alive(DASHBOARDS_JOB):
            pidfile(DASHBOARDS_JOB).unlink(missing_ok=True)
            _detached(["dashboards", "--when-ready", *(["--with-v4"] if use_v4 else [])], p)
            going.begun.append(DASHBOARDS_JOB)
        # only on a set that is what this computer builds: another one would put saved changes on the wrong cards
        ready = start_state.Dashboards(local_paths.DASHBOARDS_FILE, lambda: start_state.made_for(VERSION, use_v4, start_state.keys_set()), RUN).fits()
        wait_for("ui", poll=0.1)
        if up["ui"] and ready:
            show()
        going.let_go()
        if "v5" not in blocked:
            say("The data service is starting: about a minute the first time, longer on a slow computer. Cards fill in by themselves when it answers.")
        if up["ui"] and not ready and "v5" not in blocked:
            say("The dashboards are built for this version, its keys and services first; the page opens then. This happens once after a change.")
        for s in backends:
            wait_for(s, poll=1.0)
        if "v5" not in blocked and (up.get("v5") or not ready):
            _report_dashboards(going=going)
        if up["ui"] and not ready:
            show()
        if all(up.values()):
            say("\nEverything is running.")
        elif up["ui"]:
            without()
        return 0 if all(up.values()) else 1

    # --wait: everything in turn, and the browser once the first data is loaded
    pidfile(DASHBOARDS_JOB).unlink(missing_ok=True)     # of an earlier start
    for s in backends:
        launch(s)
    going.let_go()
    if "v5" not in blocked:
        say("Starting the data service. The first start takes about a minute, longer on a slow computer.")
    for s in backends:
        wait_for(s)
    # The UI pre-loads its boards from the backends as soon as it starts, so it starts once they answer.
    going.lock = hold("start", wait=START_WAIT_S) or going.lock        # again: a Stop waits until this one can be found, too
    launch("ui")
    wait_for("ui")
    going.let_go()
    # Keeps the asset-class dashboards in step with the backends and with keys added since the last start.
    # Without V4 (default, or down this time) build anyway when there is no previous set to fall back on.
    if up.get("v5") and (up.get("v4") or "v4" not in services or not local_paths.DASHBOARDS_FILE.exists()):
        rebuild_dashboards(p, quiet=True, with_v4=bool(up.get("v4")), going=going)
    if up.get("ui") and up.get("v5") and not getattr(a, "no_wait", False):
        wait_for_warm(p["ui"], going=going)
    if up.get("ui"):
        show("running")
        if up["ui"] and not all(up.values()):
            without()
    else:
        say(f"\nTerminal: {url}")
    return 0 if all(up.values()) else 1


def listening_pids_map(ports: list[int]) -> dict[int, set[int]]:
    """Query listening PIDs across *ports* in one shot (avoids per-port subprocess storms on Windows)."""
    want = {int(port) for port in ports}
    out: dict[int, set[int]] = {port: set() for port in want}
    if not want:
        return out
    if WIN:
        port_list = ",".join(str(port) for port in sorted(want))
        cmd = (
            f"Get-NetTCPConnection -LocalPort {port_list} -State Listen -ErrorAction SilentlyContinue "
            "| ForEach-Object { \"$($_.LocalPort) $($_.OwningProcess)\" }"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
        for line in (r.stdout or "").splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                lp, pid = int(parts[0]), int(parts[1])
                if lp in out and pid not in (0, 4, os.getpid()):
                    out[lp].add(pid)
        return out
    for port in want:
        out[port] = listening_pids(port)
    return out


def listening_pids(port: int) -> set:
    pids = set()
    if WIN:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            f"Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess"],
                           capture_output=True, text=True)
        pids = {int(x) for x in r.stdout.split() if x.isdigit()}
    else:
        for cmd in (["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN", "-t"], ["fuser", f"{port}/tcp"]):
            if shutil.which(cmd[0]):
                r = subprocess.run(cmd, capture_output=True, text=True)
                pids |= {int(x) for x in r.stdout.split() if x.isdigit()}
                break
    return {x for x in pids if x not in (0, 4, os.getpid())}


def command_lines(pids: list[int]) -> dict[int, str]:
    """Batch process command-line lookups into one subprocess call."""
    unique = sorted({int(pid) for pid in pids if int(pid) > 0})
    out: dict[int, str] = {}
    if not unique:
        return out
    if WIN:
        id_list = ",".join(str(pid) for pid in unique)
        cmd = (
            f"$ids = @({id_list}); "
            "Get-CimInstance Win32_Process -Filter (\"ProcessId=\" + ($ids -join \" OR ProcessId=\")) -ErrorAction SilentlyContinue "
            "| ForEach-Object { [PSCustomObject]@{p=$_.ProcessId;c=$_.CommandLine} } | ConvertTo-Json -Compress"
        )
        r = subprocess.run(["powershell", "-NoProfile", "-Command", cmd], capture_output=True, text=True)
        raw = (r.stdout or "").strip()
        if raw:
            try:
                parsed = json.loads(raw)
                items = parsed if isinstance(parsed, list) else [parsed]
                for item in items:
                    if isinstance(item, dict) and item.get("p") is not None:
                        out[int(item["p"])] = str(item.get("c") or "").strip()
            except ValueError:
                pass
        return out
    for pid in unique:
        r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True)
        out[pid] = r.stdout.strip()
    return out


def command_line(pid: int) -> str:
    return command_lines([pid]).get(int(pid), "")


OUR_SCRIPTS = ("run_backend.py", "server.py", "launcher.py", "openbb-api")


def ours(cmdline: str, root: Path = ROOT) -> bool:
    """True when a process command line is one of this terminal's services, started from this folder."""
    norm = cmdline.replace("\\", "/").lower()
    return any(s in norm for s in OUR_SCRIPTS) and str(root).replace("\\", "/").lower() in norm


def supervises(file: Path, cmdline: str, root: Path = ROOT) -> bool:
    """Is this command line the supervisor (or the dashboards build) that a pid file of this folder names? One started by hand with a relative path
    (`python scripts/launcher.py run ui`) does not show the folder: then the pid file says which it is."""
    if "launcher.py" not in cmdline:
        return False                        # a PID used again by another program
    if ours(cmdline, root):
        return True
    try:
        said = str(json.loads(file.read_text(encoding="utf-8")).get("root") or "")
    except (OSError, ValueError, AttributeError):
        return False
    words = cmdline.replace("\\", "/").replace('"', " ").split()
    script = next((w for w in words if w.endswith("launcher.py")), "")
    return bool(said) and os.path.normcase(said) == os.path.normcase(str(root)) and not os.path.isabs(script) and {"run", "dashboards"} & set(words) != set()


def kill_tree(pid: int):
    if WIN:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
        return
    try:
        target = os.getpgid(pid) == pid
        sig = os.killpg if target else os.kill
        sig(pid, signal.SIGTERM)
        for _ in range(25):
            time.sleep(0.2)
            try:
                reaped, _ = os.waitpid(pid, os.WNOHANG)
                if reaped == pid and not target:
                    break
            except ChildProcessError:
                pass
            sig(pid, 0)
        else:
            sig(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def stop_detached(a) -> int:
    """`stop --detach`: run the stop in a new background process and return at once. The terminal page's Stop button
    uses it: the page's own server is among the processes stopped, and `taskkill /T` on its tree would end a stop
    started as its child halfway. This process exits right away, so the real stop is no longer in that tree."""
    p = resolve_ports(a)
    cmd = [str(Path(sys.executable)), str(THIS), "stop", getattr(a, "service", "all") or "all", "--delayed",
           "--ui-port", str(p["ui"]), "--v5-port", str(p["v5"]), "--v4-port", str(p["v4"])]
    kw = dict(cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
    if WIN:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        try:
            subprocess.Popen(cmd, creationflags=flags | 0x01000000, **kw)       # CREATE_BREAKAWAY_FROM_JOB
        except OSError:
            subprocess.Popen(cmd, creationflags=flags, **kw)
    else:
        subprocess.Popen(cmd, start_new_session=True, **kw)
    return 0


def cmd_stop(a):
    if getattr(a, "detach", False):
        return stop_detached(a)
    ends = getattr(a, "service", "all") in (None, "", "all", "ui") and not getattr(a, "again", False)       # without its page, a start has nothing to open
    number = os.urandom(8).hex()

    def tell(how):
        with contextlib.suppress(OSError):
            if ends:
                _write_atomic(RUN / STOP_FILE, f"{number} {how}")
    tell("asked")                       # a start that is waiting ends now
    lock = hold("start", wait=8.0)      # a start under way has then named what it started; after that, `stop` goes on whatever the other does
    try:
        tell("stopping")
        if getattr(a, "delayed", False):
            time.sleep(1.5)             # the page's request has its answer and the detaching parent has exited
        return _stop(a)
    finally:
        tell("stopped")
        if lock:
            lock.close()


def _stop(a):
    p = resolve_ports(a)
    target = getattr(a, "service", "all") or "all"
    targets = resolve_service_targets(target)
    stopped = 0
    # 1. supervisors this launcher started (checked against their command line, so a reused PID is never touched)
    if target == "all":
        run_files = [f for f in map(pidfile, (DASHBOARDS_JOB, "v4", "v5", "ui")) if f.exists()]      # the page last; the other files there are no pid files
    else:
        run_files = [pidfile(t) for t in targets if pidfile(t).exists()]
    sups: list[tuple[Path, int]] = []
    for f in run_files:
        try:
            sup = int(json.loads(f.read_text(encoding="utf-8"))["supervisor"])
        except (OSError, ValueError, KeyError):
            sup = None
        if sup and pid_alive(sup):
            sups.append((f, sup))
        else:
            f.unlink(missing_ok=True)
    sup_cmds = command_lines([sup for _, sup in sups])
    for f, sup in sups:
        cmd = sup_cmds.get(sup, "")
        if supervises(f, cmd):
            kill_tree(sup)
            say(f"  stopped {NAMES.get(f.stem, f.stem)} (PID {sup})")
            stopped += 1
        elif "launcher.py" in cmd:          # it would start its service again: say so, and leave the file that names it
            warn(f"PID {sup} runs the {NAMES.get(f.stem, f.stem)} from another folder; not stopped.")
            continue
        f.unlink(missing_ok=True)
    for t in targets:
        (RUN / f"{t}.stopped.json").unlink(missing_ok=True)
    # 2. a service of this terminal still listening on its port (e.g. started by an older version of the scripts or by
    #    `run` in a console). Anything else on these ports belongs to another program and is left alone.
    listeners = listening_pids_map([p[name] for name in targets])
    all_lpids = sorted({pid for pids in listeners.values() for pid in pids})
    l_cmds = command_lines(all_lpids)
    for name in targets:
        for pid in listeners.get(p[name], ()):
            cmdline = l_cmds.get(pid, "")
            if ours(cmdline):
                kill_tree(pid)
                say(f"  stopped PID {pid} on :{p[name]} ({NAMES[name]})")
                stopped += 1
            else:
                prog = (cmdline.split()[0] if cmdline else "unknown program").strip('"')
                warn(f"port {p[name]} is used by PID {pid} ({Path(prog).name or prog}), which this terminal did not start; not stopped.")
    say("Libre Terminal is stopped." if stopped else "Libre Terminal was not running.")
    return 0


def _wait_for_service(s: str, p: dict, deadline: float, poll: float = 2.0) -> bool:
    grace = time.monotonic() + 15
    ready = False
    while True:
        if probe(s, p[s]) == "up":
            ready = True
            break
        if time.monotonic() > deadline or (time.monotonic() > grace and not supervisor_alive(s) and probe(s, p[s]) == "down"):
            break
        time.sleep(poll)
    url = f"http://{HOST}:{p[s]}"
    if ready:
        ok(f"{NAMES[s]:<34} {url}")
    else:
        warn(f"{NAMES[s]:<34} {url}  NOT responding. Last lines of {LOGS / f'{s}.log'}:")
        say("       " + tail(LOGS / f"{s}.log").replace("\n", "\n       "))
    return ready


def cmd_restart(a):
    target = getattr(a, "service", "all") or "all"
    if target == "all":
        cmd_stop(a)
        return cmd_start(a)
    p = resolve_ports(a)
    if not venv_python("v5").exists():
        fail("The terminal is not installed yet.", "Run Install.cmd (Windows, double-click) or sh install.sh (experimental on macOS/Linux) first.")
    targets = resolve_service_targets(target)
    use_v4 = want_v4(a)
    if target == "v4" and not venv_python("v4").exists():
        warn("Legacy V4 backend (.venv-v4) is not installed. Run Install.cmd --with-v4 first.")
        return 1
    if target == "backends" and "v4" in targets:
        if not use_v4:
            targets.remove("v4")
        elif not venv_python("v4").exists():
            warn("--with-v4 requested, but .venv-v4 is not installed. Run Install.cmd --with-v4 first; restarting V5 only.")
            targets.remove("v4")
    if not targets:
        warn("Nothing to restart.")
        return 0
    if len(set(p.values())) < 3:
        fail(f"Ports must differ: {p}")
    cmd_stop(argparse.Namespace(service=target, again=True, ui_port=a.ui_port, v5_port=a.v5_port, v4_port=a.v4_port))
    wait_deadline = time.monotonic() + 10.0
    while time.monotonic() < wait_deadline:
        all_clear = True
        for s in targets:
            st = probe(s, p[s])
            if st == "down":
                continue
            if st == "busy":
                pids = list(listening_pids_map([p[s]]).get(p[s], ()))
                if not any(ours(c) for c in command_lines(pids).values()):
                    continue
            all_clear = False
            break
        if all_clear:
            break
        time.sleep(0.25)
    _write_atomic(PORTS_FILE, json.dumps(p))
    if any(s in ("v5", "v4") for s in targets):
        other_up = any(probe(s, p[s]) == "up" for s in ("v5", "v4") if s not in targets)
        apply_keys_if_changed(running=other_up)
    v4_up_now = probe("v4", p["v4"]) == "up"
    if target == "ui" and getattr(a, "dashboards", False):
        rebuild_dashboards(p, quiet=True, with_v4=v4_up_now)
    up = {}
    for s in targets:
        state = probe(s, p[s])
        if state == "busy" and not supervisor_alive(s):
            port_taken([s], p, use_v4)
            up[s] = False
        elif state == "down":
            spawn(s, p)
    timeout = 30 if targets == ["ui"] else START_TIMEOUT
    poll = 0.5 if targets == ["ui"] else 2.0
    deadline = time.monotonic() + timeout
    for s in targets:
        if s not in up:
            up[s] = _wait_for_service(s, p, deadline, poll=poll)
    if any(s in ("v5", "v4") for s in targets) and (getattr(a, "dashboards", False) or up.get("v5")):
        rebuild_dashboards(p, quiet=True, with_v4=bool(up.get("v4") or (v4_up_now and "v4" not in targets)))
    return 0 if all(up.values()) else 1


def cmd_status(a):
    p = resolve_ports(a)
    worst = 0
    for s in ("v5", "v4", "ui"):
        state = probe(s, p[s])
        if s == "v4" and state == "down" and not supervisor_alive("v4") and not (RUN / "v4.stopped.json").exists():
            say(f"  {NAMES[s]:<34} http://{HOST}:{p[s]:<6} not started (optional; --with-v4)")
            continue
        say(f"  {NAMES[s]:<34} http://{HOST}:{p[s]:<6} {state}")
        worst = worst or (state != "up")
    say(f"Logs: {LOGS}")
    return 1 if worst else 0


def cmd_keys(a):
    env_file = local_paths.KEYS_FILE
    if not env_file.exists():
        shutil.copyfile(local_paths.KEYS_TEMPLATE, env_file)
        say(f"Created {env_file} from the template. It stays on this computer (the local folder is never shared).")
    say("\nAPI keys are optional. The terminal works without any; these free keys unlock more:\n")
    for name, what, url in FREE_KEYS:
        say(f"  {name:<13} {what}\n  {'':<13} sign up: {url}")
    say("\nOther (paid or niche) providers are listed in the file with their sign-up links.")
    if not a.no_edit:
        say(f"\nOpening {env_file}. Paste the keys you have after the '=' signs, save, close the editor.")
        if WIN:
            subprocess.run(["notepad.exe", str(env_file)])
        else:
            editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or next((e for e in ("nano", "vi") if shutil.which(e)), None)
            if editor and sys.stdin.isatty():
                subprocess.run([*editor.split(), str(env_file)])
            else:
                # no terminal or editor here: apply what the file holds now; edits made later apply at the next start
                say(f"No editor available here. Edit {env_file} with any text editor; the next start applies it "
                    "(or run: python3 scripts/launcher.py keys --no-edit). Applying the file as it is now:")
    py = venv_python("v5")
    if not py.exists():
        fail("The terminal is not installed yet.", "Run the install first, then this again.")
    r = subprocess.run([str(py), str(ROOT / "scripts" / "apply_keys.py")], cwd=ROOT, env=child_env())
    if r.returncode == 0:
        say("To use the keys, double-click Stop.cmd and then Start.cmd." if WIN else "To use the keys, stop the terminal and start it again.")
    return r.returncode


def cmd_smoke(a):
    p = resolve_ports(a)
    py = venv_python("v5")
    if not py.exists():
        fail("The terminal is not installed yet.")
    return subprocess.run([str(py), str(ROOT / "scripts" / "smoke_test.py"), a.which], cwd=ROOT, env=child_env(p)).returncode


def cmd_health(a):
    p = resolve_ports(a)
    py = venv_python("v5")
    exe = str(py) if py.exists() else sys.executable
    cmd = [exe, str(ROOT / "scripts" / "health_check.py"), "--phase", a.phase, "--limit", str(a.limit),
           "--gap", str(a.gap), "--oecd-gap", str(a.oecd_gap), "--timeout", str(a.timeout)]
    if a.filt:
        cmd += ["--filter", a.filt]
    for flag, attr in (("--dry-run", "dry_run"), ("--resume", "resume"), ("--include-broken", "include_broken"),
                       ("--include-manual", "include_manual")):
        if getattr(a, attr):
            cmd.append(flag)
    cmd.append("--with-v4" if want_v4(a) else "--skip-v4")
    if a.out_dir:
        cmd += ["--out-dir", a.out_dir]
    if a.cache_dir:
        cmd += ["--cache-dir", a.cache_dir]
    if a.run_date:
        cmd += ["--date", a.run_date]
    return subprocess.run(cmd, cwd=ROOT, env=child_env(p)).returncode


def cmd_dashboards(a):
    if getattr(a, "when_ready", False):
        return dashboards_when_ready(resolve_ports(a), getattr(a, "with_v4", False))
    return 0 if rebuild_dashboards(resolve_ports(a)) else 1


def _write_out(text: str) -> None:
    """Write to stdout as UTF-8 bytes, exactly as given (CSV keeps its CRLF line ends on every platform)."""
    sys.stdout.flush()
    buf = getattr(sys.stdout, "buffer", None)
    if buf is None:
        sys.stdout.write(text)
    else:
        buf.write(text.encode("utf-8"))
        buf.flush()


def cmd_query(a):
    """One audited /x/ view from the running UI server, as text, JSON or CSV (errors on stderr, exit 1)."""
    import mcp_server  # noqa: PLC0415  (terminal/mcp_server.py)
    from redact import redact  # noqa: PLC0415
    fmt = "json" if a.json else "csv" if a.csv else "text"
    if a.list:
        views = mcp_server.catalog(a.category)
        if fmt == "json":
            _write_out(json.dumps(views, ensure_ascii=False, indent=2) + "\n")
        else:
            width = max([len(v["view"]) for v in views] or [4])
            lines = [f"{v['view'].ljust(width)}  {v['coverage']:<8}  {v['category']}: {v['name']}  "
                     f"({', '.join(p['name'] for p in v['params']) or 'no parameters'})" for v in views]
            _write_out("\n".join(lines) + "\n")
        return 0
    if not a.view:
        print("Give a view name (see: launcher.py query --list).", file=sys.stderr)
        return 2
    params = {}
    for item in a.params:
        key, sep, val = item.partition("=")
        if not sep or not key.strip():
            print(f"Parameter {item!r} is not key=value (e.g. symbol=AAPL).", file=sys.stderr)
            return 2
        params[key.strip()] = val
    port = resolve_ports(a)["ui"]
    try:
        data = mcp_server.query(a.view, params, port=port)
        if fmt == "json":
            out = mcp_server.compact_payload(a.view, data, limit=a.limit or 100, include_figure=a.include_figure)
            text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
        elif fmt == "csv":
            text = mcp_server.format_csv(data, limit=a.limit)
        else:
            text = mcp_server.format_text(a.view, data, limit=a.limit or 50)
    except mcp_server.QueryError as e:
        print(redact(e.message), file=sys.stderr)
        return 1
    except ValueError as e:
        print(redact(str(e)), file=sys.stderr)
        return 1
    _write_out(text)
    return 0


def cmd_mcp(a):
    """Serve MCP over stdin/stdout for MCP clients (nothing else is written to stdout), or test that it would work."""
    with contextlib.redirect_stdout(sys.stderr):
        import mcp_server  # noqa: PLC0415  (terminal/mcp_server.py)
        resolve_ports(a)                                 # a bad port ends here, with its message
    if a.self_test:
        return mcp_server.run_self_test(a.ui_port, a.json)
    return mcp_server.serve_stdio(port=a.ui_port)        # no port given: looked up for every call, so a restart is followed


def cmd_test(a):
    """Offline checks (no network, no running services needed)."""
    py = venv_python("v5")
    cmd = [str(py) if py.exists() else sys.executable, str(ROOT / "scripts" / "tests" / "run_all.py")]
    if getattr(a, "fast", False):
        cmd.append("--fast")
    if getattr(a, "fail_fast", False):
        cmd.append("--fail-fast")
    if getattr(a, "live", False):
        cmd.append("--live")
    if getattr(a, "jobs", None):
        cmd += ["-j", str(a.jobs)]
    cmd += list(getattr(a, "patterns", None) or [])
    return subprocess.run(cmd, cwd=ROOT).returncode


def cmd_gate(a):
    """Release gate G1-G5 (scripts/gate.py) -> local/notes/gates-YYYY-MM-DD.json."""
    p = resolve_ports(a)
    py = venv_python("v5")
    cmd = [str(py) if py.exists() else sys.executable, str(ROOT / "scripts" / "gate.py"),
           "--ui-port", str(p["ui"]), "--v5-port", str(p["v5"])]
    if a.only:
        cmd += ["--only", a.only]
    if a.offline:
        cmd.append("--offline")
    if a.health_limit:
        cmd += ["--health-limit", str(a.health_limit)]
    if a.soak_minutes is not None:
        cmd += ["--soak-minutes", str(a.soak_minutes)]
    return subprocess.run(cmd, cwd=ROOT, env=child_env(p)).returncode


def _run_project_check(args: list[str]) -> int:
    py = venv_python("v5")
    exe = str(py) if py.exists() else sys.executable
    return subprocess.run([exe, str(ROOT / "scripts" / "project_check.py"), *args], cwd=ROOT, env=child_env()).returncode


def cmd_check(a):
    args = ["check"]
    if getattr(a, "live_sources", False):
        args.append("--live-sources")
    return _run_project_check(args)


def cmd_snapshot(a):
    args = ["snapshot"]
    if getattr(a, "label", ""):
        args += ["--label", a.label]
    if getattr(a, "force", False):
        args.append("--force")
    return _run_project_check(args)


def cmd_diff(a):
    args = ["diff"]
    if getattr(a, "snapshot", None):
        args.append(a.snapshot)
    if getattr(a, "stat", False):
        args.append("--stat")
    args += list(getattr(a, "paths", None) or [])
    return _run_project_check(args)


def cmd_logs(a):
    target = getattr(a, "service", "all") or "all"
    targets = ["ui", "v5", "v4"] if target == "all" else [target]
    n = max(1, int(getattr(a, "lines", 40) or 40))
    err_rx = re.compile(r"ERROR|WARNING|Traceback|Refused|not applied|\[fixes\]", re.I)
    for s in targets:
        log_path = LOGS / f"{s}.log"
        say(f"=== {s}.log ({log_path}) ===")
        if not log_path.exists():
            say("  (no log)")
            continue
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        if getattr(a, "errors", False):
            lines = [ln for ln in lines if err_rx.search(ln)]
        shown = lines[-n:]
        if not shown:
            say("  (no matching lines)")
        else:
            for ln in shown:
                say("  " + ln)
    freezes = sorted(LOGS.glob("*-freeze-*.txt")) if LOGS.exists() else []
    if freezes:
        say(f"\nFreeze dumps ({len(freezes)}): " + ", ".join(p.name for p in freezes[-5:]))
    if RUN.exists():
        for pf in sorted(RUN.glob("patches-*.json")):
            try:
                data = json.loads(pf.read_text(encoding="utf-8"))
                say(f"{pf.name}: {len(data.get('applied') or [])} applied, {len(data.get('failed') or [])} failed ({data.get('time', '?')})")
            except (OSError, ValueError):
                pass
    return 0


def cmd_update(a):
    if getattr(a, "enable", False):
        try:
            updater.set_update_check_disabled(False, ROOT)
        except OSError as e:
            warn(f"Could not update preference: {e}")
            return 1
        ok("Startup update checks are turned back on.")
        return 0
    check_only = getattr(a, "check", False)
    is_git = updater.is_git_checkout(ROOT)
    if is_git and not check_only:
        say("This folder is a git checkout. To update, stop the terminal, run `git pull`, and re-run Install.cmd." if WIN
            else "This folder is a git checkout. To update, stop the terminal, run `git pull`, and re-run `sh install.sh`.")
        return 1
    try:
        cur = updater.installed_version(ROOT)
    except updater.UpdateError as e:
        warn(f"Could not read installed version: {e}")
        return 1
    say(f"Checking for Libre Terminal updates (installed: {cur})...")
    try:
        rel = updater.check_for_update(root=ROOT, current=cur, timeout=updater.EXPLICIT_CHECK_TIMEOUT, quiet=False)
    except updater.UpdateError as e:
        warn(f"Could not check for updates: {e}")
        return 1
    if rel is None:
        ok(f"Libre Terminal {cur} is up to date.")
        if is_git:
            say("  (This folder is a git checkout; update with `git pull` instead of zip replacement.)")
        elif updater.is_update_check_disabled(ROOT):
            say("  (Startup update checks are currently turned off; run `launcher.py update --enable` to turn them back on.)")
        return 0
    if check_only:
        say(f"A newer version is available: {rel['version']} (installed: {cur}).")
        for line in updater.format_release_summary(rel.get("body") or ""):
            say(f"  {line}" if line else "")
        if rel.get("url"):
            say(f"Release notes: {rel['url']}")
        if is_git:
            say("  (This folder is a git checkout; update with `git pull` instead of zip replacement.)")
        elif updater.is_update_check_disabled(ROOT):
            say("  (Startup update checks are currently turned off; run `launcher.py update --enable` to turn them back on.)")
        return 0
    if not getattr(a, "yes", False):
        choice = updater.prompt_user_update(rel, cur, say_fn=say)
        if choice == "no":
            say("Update skipped.")
            return 0
        if choice == "disable":
            try:
                updater.set_update_check_disabled(True, ROOT)
            except OSError as e:
                warn(f"Could not save update preference: {e}")
                return 1
            say("Startup update checks turned off. Run `launcher.py update --enable` to turn them back on.")
            return 0
        if choice == "cancel":
            say("\nCancelled.")
            return 1
    try:
        res = updater.perform_update(
            rel,
            root=ROOT,
            stop_fn=lambda: _stop_for_update(a),
            sync_fn=lambda with_v4=False: updater.sync_dependencies(ROOT, with_v4=with_v4),
            say_fn=say,
        )
    except updater.IncompleteRollbackError as e:
        warn(f"Update did not finish cleanly: {e}")
        say("Do not delete that backup folder until you restore or re-extract Libre Terminal.")
        return 1
    except updater.UpdateError as e:
        fail(f"Update failed: {e}")
    if res.get("sync_failed"):
        warn(f"Program files updated to {res['version']}, but package sync did not finish.")
        say("Double-click Install.cmd to finish updating packages, then Start.cmd." if WIN
            else "Run `sh install.sh` to finish updating packages.")
        return 1
    ok(f"Updated Libre Terminal to {res['version']}.")
    return 0


# ------------------------------------------------------------------ Start Menu / Desktop shortcuts (Windows)
SHORTCUT_GROUP = "Libre Terminal"
APP_ICON_REL = "terminal/static/libre-terminal.ico"
_SHORTCUT_PS = r"""$ErrorActionPreference = 'Stop'
$sh = New-Object -ComObject WScript.Shell
foreach ($i in (ConvertFrom-Json $env:LT_SHORTCUTS)) {
  $l = $sh.CreateShortcut($i.path)
  $l.TargetPath = $i.target
  $l.WorkingDirectory = $i.cwd
  $l.Description = $i.desc
  if ($i.icon) { $l.IconLocation = $i.icon + ',0' }
  $l.Save()
}
"""


def _start_menu_dir():
    """Per-user Start Menu folder for the shortcuts (the same folder Libre-Terminal-Setup.exe uses)."""
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / SHORTCUT_GROUP


def _desktop_dir():
    """The user's Desktop, including a Desktop moved into OneDrive."""
    try:
        import ctypes  # noqa: PLC0415

        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:   # CSIDL_DESKTOPDIRECTORY
            return Path(buf.value)
    except (OSError, AttributeError, ValueError):
        pass
    return Path(os.environ.get("USERPROFILE") or str(Path.home())) / "Desktop"


def shortcut_plan(root, start_dir, desktop_dir=None):
    """The shortcuts `shortcut` writes: Start Menu Libre Terminal + Stop Libre Terminal, and the Desktop one if asked."""
    icon = str(root / Path(APP_ICON_REL))
    start = {"target": str(root / "Start.cmd"), "cwd": str(root), "icon": icon,
             "desc": "Start Libre Terminal and open it in your browser"}
    items = [{"path": str(start_dir / "Libre Terminal.lnk"), **start},
             {"path": str(start_dir / "Stop Libre Terminal.lnk"), "target": str(root / "Stop.cmd"), "cwd": str(root), "icon": "",
              "desc": "Stop the data backends and the terminal"}]
    if desktop_dir is not None:
        items.append({"path": str(desktop_dir / "Libre Terminal.lnk"), **start})
    return items


def cmd_shortcut(a):
    if not WIN:
        say("Start Menu and Desktop shortcuts are Windows only. Start the terminal with `sh start.sh`.")
        return 1
    start_dir, desktop_dir = _start_menu_dir(), _desktop_dir()
    if getattr(a, "remove", False):
        removed = []
        for item in shortcut_plan(ROOT, start_dir, desktop_dir):
            p = Path(item["path"])
            try:
                p.unlink()
                removed.append(p)
            except FileNotFoundError:
                pass
            except OSError as e:
                warn(f"Could not remove {p}: {e}")
        with contextlib.suppress(OSError):
            start_dir.rmdir()      # only when nothing else is left in it
        for p in removed:
            ok(f"Removed {p}")
        if not removed:
            say("No Libre Terminal shortcuts to remove.")
        return 0
    for need in ("Start.cmd", "Stop.cmd", APP_ICON_REL):
        if not (ROOT / need).is_file():
            warn(f"{need} is missing from {ROOT}; re-extract Libre Terminal first.")
            return 1
    items = shortcut_plan(ROOT, start_dir, desktop_dir if getattr(a, "desktop", False) else None)
    try:
        start_dir.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        warn(f"Could not create {start_dir}: {e}")
        return 1
    env = {**os.environ, "LT_SHORTCUTS": json.dumps(items)}
    try:
        r = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SHORTCUT_PS],
                           env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        warn(f"Could not run PowerShell to create the shortcuts: {e}")
        return 1
    missing = [i["path"] for i in items if not Path(i["path"]).is_file()]
    if r.returncode != 0 or missing:
        warn("The shortcuts could not all be created." + (f" {(r.stderr or r.stdout).strip()[-400:]}" if (r.stderr or r.stdout) else ""))
        return 1
    for i in items:
        ok(f"Created {i['path']}")
    say("Open Libre Terminal from the Start Menu" + (" or the Desktop." if len(items) > 2 else ". Add --desktop for a Desktop shortcut too."))
    return 0


# ------------------------------------------------------------------ CLI
def main():
    ap = argparse.ArgumentParser(description="Install, start and stop the terminal.", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n")[2])
    ports = argparse.ArgumentParser(add_help=False)
    ports.add_argument("--ui-port", type=int)
    ports.add_argument("--v5-port", type=int)
    ports.add_argument("--v4-port", type=int)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("install", help="create or refresh the Python environments (V5 default; --with-v4 adds legacy V4)")
    s.add_argument("--upgrade", action="store_true", help="move to the latest compatible releases and rewrite the lock files")
    s.add_argument("--with-v4", action="store_true", help="also install the optional legacy V4 backend (FMP, Finviz, EconDB, Intrinio)")
    s.add_argument("--skip-v4", action="store_true", help="backward-compatible alias (V5-only is now the default)")
    s = sub.add_parser("start", parents=[ports], help="start everything that is not running (V5 + UI default; --with-v4 adds legacy V4)")
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--wait", action="store_true", help="start one after the other and open the browser only once the first data is loaded")
    s.add_argument("--no-wait", action="store_true", help="with --wait: do not wait for the first data (kept for scripts; the browser opens at once by default)")
    s.add_argument("--no-update", action="store_true", help="skip the startup GitHub release update check")
    s.add_argument("--with-v4", action="store_true", help="also start the optional legacy V4 backend")
    s.add_argument("--skip-v4", action="store_true", help="backward-compatible alias (V5-only is now the default)")
    s = sub.add_parser("update", parents=[ports], help="check GitHub for a newer release and update in place")
    s.add_argument("--check", action="store_true", help="only check whether a newer release is available")
    s.add_argument("--yes", action="store_true", help="apply an available update without prompting")
    s.add_argument("--enable", action="store_true", help="re-enable startup update checks after choosing 'don't ask again'")
    s = sub.add_parser("stop", parents=[ports], help="stop all or selected service(s)")
    s.add_argument("service", nargs="?", default="all", choices=["all", "ui", "v5", "v4", "backends"])
    s.add_argument("--detach", action="store_true", help="stop from a separate background process and return at once (the page's Stop button)")
    s.add_argument("--delayed", action="store_true", help=argparse.SUPPRESS)
    s = sub.add_parser("restart", parents=[ports], help="restart all or selected service(s) (e.g. restart ui)")
    s.add_argument("service", nargs="?", default="all", choices=["all", "ui", "v5", "v4", "backends"])
    s.add_argument("--no-browser", action="store_true")
    s.add_argument("--wait", action="store_true", help="as with start --wait (restart all)")
    s.add_argument("--no-wait", action="store_true", help="skip waiting for initial data/chart warming after restart")
    s.add_argument("--with-v4", action="store_true", help="also start/restart the optional legacy V4 backend")
    s.add_argument("--skip-v4", action="store_true", help="backward-compatible alias (V5-only is now the default)")
    s.add_argument("--dashboards", action="store_true", help="rebuild local/dashboards.json during restart")
    sub.add_parser("status", parents=[ports], help="show what is running")
    s = sub.add_parser("logs", help="inspect service logs, freeze dumps, and backend patch status")
    s.add_argument("service", nargs="?", default="all", choices=["all", "ui", "v5", "v4"])
    s.add_argument("-n", "--lines", type=int, default=40, help="number of trailing lines to show")
    s.add_argument("--errors", action="store_true", help="filter to warnings, errors, tracebacks, and patch status")
    s = sub.add_parser("keys", help="edit and apply optional API keys")
    s.add_argument("--no-edit", action="store_true", help="only apply local/api_keys.env")
    s = sub.add_parser("smoke", parents=[ports], help="live data checks (defaults to v5)")
    s.add_argument("which", nargs="?", default="v5", choices=["v5", "v4", "all"], help="which backend(s) to check (defaults to v5)")
    s = sub.add_parser("health", parents=[ports], help="paced card health run -> local/notes/health-YYYY-MM-DD.csv")
    s.add_argument("--phase", default="all", choices=["all", "normal", "oecd"], help="normal, oecd, or all (default)")
    s.add_argument("--filter", dest="filt", default=None, help="case-insensitive substring filter")
    s.add_argument("--limit", type=int, default=0, help="cap unique URLs fetched (0 = no limit)")
    s.add_argument("--dry-run", action="store_true", help="resolve URLs without sending card requests")
    s.add_argument("--resume", action="store_true", help="resume today's run from local/cache/")
    s.add_argument("--include-broken", action="store_true", help="also test Data status cards (terminal/health.json)")
    s.add_argument("--include-manual", action="store_true", help="also test click-to-load manual cards")
    s.add_argument("--with-v4", action="store_true", help="also check the optional legacy V4 backend")
    s.add_argument("--skip-v4", action="store_true", help="backward-compatible alias (V5-only is now the default)")
    s.add_argument("--gap", type=float, default=0.7, help="seconds between normal requests")
    s.add_argument("--oecd-gap", type=float, default=3.0, help="seconds between OECD/EconDB requests")
    s.add_argument("--timeout", type=float, default=90.0, help="HTTP timeout per request (s)")
    s.add_argument("--out-dir", default=None, help="output directory for CSV & candidates JSON")
    s.add_argument("--cache-dir", default=None, help="cache directory for resume JSONL & history")
    s.add_argument("--date", dest="run_date", default=None, help="override YYYY-MM-DD run date")
    s = sub.add_parser("dashboards", parents=[ports], help="rebuild local/dashboards.json")
    s.add_argument("--when-ready", action="store_true", help=argparse.SUPPRESS)
    s.add_argument("--with-v4", action="store_true", help=argparse.SUPPRESS)
    s = sub.add_parser("test", help="offline checks (no network needed)")
    s.add_argument("patterns", nargs="*", help="optional substring filters on test filenames")
    s.add_argument("--fast", action="store_true", help="skip headless browser checks (test_frontend, test_viewing)")
    s.add_argument("-j", "--jobs", type=int, default=None, help="parallel worker count")
    s.add_argument("--fail-fast", action="store_true", help="stop after first failure")
    s.add_argument("--live", action="store_true", help="also run live suites on an isolated instance (e.g. test lifecycle --live)")
    s = sub.add_parser("gate", parents=[ports], help="release gate G1-G5 -> local/notes/gates-YYYY-MM-DD.json (exit 0 = no gate failed)")
    s.add_argument("--only", default=None, help="comma-separated gates, e.g. G1,G4")
    s.add_argument("--offline", action="store_true", help="only checks that need no running terminal; live parts are marked manual")
    s.add_argument("--health-limit", type=int, default=0, help="cap the G2 health run to N unique URLs (0 = all)")
    s.add_argument("--soak-minutes", type=float, default=None, help="G2 UI memory soak length in minutes (default 30; 0 skips)")
    s = sub.add_parser("check", help="run encoding, syntax, ruff, hygiene, source, state, and note checks")
    s.add_argument("--live-sources", action="store_true", help="check sources against live backends")
    s = sub.add_parser("snapshot", help="create a snapshot zip in local/snapshots/")
    s.add_argument("--label", default="", help="optional suffix label")
    s.add_argument("--force", action="store_true", help="write snapshot even if unchanged")
    s = sub.add_parser("diff", help="diff working tree against the latest (or given) snapshot")
    s.add_argument("snapshot", nargs="?", help="optional snapshot zip path")
    s.add_argument("--stat", action="store_true", help="show summary counts only")
    s.add_argument("paths", nargs="*", help="optional path filters")
    s = sub.add_parser("run", parents=[ports], help="run one service in the foreground")
    s.add_argument("service", choices=["v5", "v4", "ui"])
    s.add_argument("--log", action="store_true", help="write to local/logs/<service>.log with size rotation (how start runs it)")
    s = sub.add_parser("query", parents=[ports], help="one audited /x/ view from the running UI as text, JSON or CSV (--list: views)")
    s.add_argument("view", nargs="?", help="view name, e.g. snapshot (see --list)")
    s.add_argument("params", nargs="*", help="view parameters as key=value, e.g. symbol=AAPL")
    s.add_argument("--list", action="store_true", help="list the /x/ views (offline) instead of running one")
    s.add_argument("--category", default=None, help="with --list: case-insensitive category filter")
    fmt = s.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="compact JSON with sources, as_of, status and notes")
    fmt.add_argument("--csv", action="store_true", help="the table as plain CSV (header row, no comments)")
    fmt.add_argument("--text", action="store_true", help="aligned text with an audit footer (default)")
    s.add_argument("--limit", type=int, default=None, help="most rows (default 50 text, 100 JSON, all CSV)")
    s.add_argument("--include-figure", action="store_true", help="with --json: include the full chart figure")
    s = sub.add_parser("mcp", parents=[ports], help="local MCP server (stdio) over the audited views, for MCP clients")
    s.add_argument("--self-test", action="store_true", help="check that it is installed and answers on this PC (no data provider is asked)")
    s.add_argument("--json", action="store_true", help="with --self-test: the result as JSON")
    s = sub.add_parser("shortcut", help="Windows: add (or --remove) Start Menu shortcuts for this folder; --desktop adds one on the Desktop")
    s.add_argument("--desktop", action="store_true", help="also put a Libre Terminal shortcut on the Desktop")
    s.add_argument("--remove", action="store_true", help="remove the Start Menu and Desktop shortcuts instead")
    a = ap.parse_args()
    # create local/ (or move an old layout into it) before anything reads or writes there; mcp keeps stdout for JSON-RPC
    with contextlib.redirect_stdout(sys.stderr) if a.cmd == "mcp" else contextlib.nullcontext():
        local_paths.ensure()
    handler = {"install": cmd_install, "start": cmd_start, "stop": cmd_stop, "restart": cmd_restart, "status": cmd_status,
               "logs": cmd_logs, "keys": cmd_keys, "smoke": cmd_smoke, "health": cmd_health, "dashboards": cmd_dashboards,
               "test": cmd_test, "gate": cmd_gate, "check": cmd_check, "snapshot": cmd_snapshot, "diff": cmd_diff, "run": cmd_run,
               "update": cmd_update, "query": cmd_query, "mcp": cmd_mcp, "shortcut": cmd_shortcut}[a.cmd]
    return handler(a) or 0


if __name__ == "__main__":
    sys.exit(main())
