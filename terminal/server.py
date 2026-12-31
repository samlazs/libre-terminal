"""Terminal UI server.

Standard library only. Serves the single-page terminal in ./static, the
plotly.js bundle that ships inside the installed `plotly` Python package, and a
tiny JSON store for saved dashboards (local/state/state.json; see local_paths.py).

The browser talks to the OpenBB backends directly (ports from TERMINAL_V5_PORT /
TERMINAL_V4_PORT, default 6900 / 6901); this server never proxies market data.

Usage: python terminal/server.py [--port 6950] [--host 127.0.0.1]
"""

from __future__ import annotations

import argparse
import datetime as dt
import errno
import gzip
import hashlib
import importlib.util
import json
import mimetypes
import os
import re
import socket
import socketserver
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer as _ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import composite  # noqa: E402
from composite.core import contract  # noqa: E402
from composite.core.cache import REFRESH_SINCE  # noqa: E402
from composite.core.http import FAILURES, cause_of  # noqa: E402
import extra_origins  # noqa: E402
import local_paths  # noqa: E402
import admission  # noqa: E402
import sec_pace  # noqa: E402
import start_state  # noqa: E402
import state_store  # noqa: E402
import xwidgets  # noqa: E402
from redact import redact  # noqa: E402
from version import VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent
STATIC = ROOT / "static"
STATE_DIR = local_paths.STATE_DIR
STATE_FILE = local_paths.STATE_FILE
DASHBOARDS_FILE = local_paths.DASHBOARDS_FILE
MAX_STATE_BYTES = 5 * 1024 * 1024
# Admission control: at most X_SLOTS views run at once; a request that waits longer than X_WAIT seconds for a slot
# answers 503 (kind unavailable, retry_after). The page, state, config and service status never wait for a slot.
X_SLOTS = int(os.environ.get("TERMINAL_X_SLOTS", "24") or 24)
X_WAIT = 5.0
X_RETRY_AFTER = 5
_x_slots = threading.BoundedSemaphore(X_SLOTS)
_x_watch = admission.Watch(_x_slots)     # gives the place of a view back when its browser leaves
# Another AI app (terminal/mcp_outside.py says so in a header) has places of its own, for all such apps together: it never holds
# one of the page's, and a card of the page never waits behind it. The same watch gives them back; a question nobody waits for ends.
OUTSIDE_SLOTS = 4
OUTSIDE_WAIT = 20.0
_outside_slots = threading.BoundedSemaphore(OUTSIDE_SLOTS)
_outside_watch = admission.Watch(_outside_slots, left_max=OUTSIDE_SLOTS)
_nonfinite_logged: set = set()      # views whose answer had a NaN/Inf scrubbed at serialization (logged once each)

# The product name shown in the browser title and the sidebar. Renaming the product is this one line
# (static/app.js has the same name only as a fallback for the moment before /api/config answers).
PRODUCT_NAME = "Libre Terminal"

V5_PORT = os.environ.get("TERMINAL_V5_PORT") or "6900"
V4_PORT = os.environ.get("TERMINAL_V4_PORT") or "6901"
CONFIG = {
    "product": PRODUCT_NAME,
    "version": VERSION,
    "folder": local_paths.folder_id(),      # which copy of the program answers (a hash, never the path): terminal/mcp_outside.py
    "backends": [
        {"id": "v5", "name": "Main data service", "url": f"http://127.0.0.1:{V5_PORT}"},
        {"id": "v4", "name": "Legacy data service", "url": f"http://127.0.0.1:{V4_PORT}"},
        {"id": "x", "name": "Terminal views", "url": ""},
    ]
}


def v4_active() -> bool:
    """True when the optional legacy V4 backend was requested or has run/stopped state in local/run."""
    env = os.environ.get("TERMINAL_WITH_V4", "").strip().lower()
    if env in ("1", "true", "yes"):
        return True
    if env in ("0", "false", "no"):
        return False
    return (local_paths.RUN_DIR / "v4.json").exists() or (local_paths.RUN_DIR / "v4.stopped.json").exists()


def config_for(host_header: str) -> dict:
    """CONFIG with backend URLs on the host name the page itself uses: a page opened as http://localhost:6950 calls
    http://localhost:6900, so its requests (and the backend iframes) stay same-site for the backends' request guard."""
    name = (host_header or "").strip().lower().rsplit(":", 1)[0] if not (host_header or "").strip().startswith("[") else ""
    name = name if name == "localhost" else "127.0.0.1"
    include_v4 = v4_active()
    out = dict(CONFIG, backends=[dict(b) for b in CONFIG["backends"] if include_v4 or b["id"] != "v4"],
               budgets=contract.client_budgets())         # per-route browser timeouts: the server's budget + a margin
    for b in out["backends"]:
        if b["url"]:
            b["url"] = b["url"].replace("127.0.0.1", name, 1)
            if taken := start_state.port_taken(local_paths.RUN_DIR, b["id"]):          # known from the first look on: that port is not asked at all
                b.update(service="blocked", serviceWhy=taken["why"], blocked=taken)
    return out


def content_security_policy() -> str:
    """What the page may load: its own scripts and styles (Plotly from /vendor), data from the two backends, and
    frames from the backends (TradingView / pywry tools), https pages (provider widgets, SEC documents) and blob: PDFs."""
    bk = " ".join(f"http://{h}:{p}" for p in (V5_PORT, V4_PORT) for h in ("127.0.0.1", "localhost"))
    return ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; "
            f"font-src 'self' data:; connect-src 'self' {bk}; frame-src 'self' blob: https: {bk}; worker-src 'self' blob:; "
            "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")


_state_lock = threading.Lock()


# ---------------------------------------------------------------- saved state on disk
class StateUnreadable(Exception):
    """state.json exists but cannot be used, and no daily backup could replace it (the file is left untouched)."""


def _storage_error(exc):
    """What to tell the page. Busy is temporary and the page asks again by itself; read-only only when that is shown."""
    path = Path(getattr(exc, "filename2", None) or exc.filename or STATE_FILE)
    held = state_store.refused(exc)
    if isinstance(exc, TimeoutError) or (held and not state_store.read_only(path)):
        home = STATE_DIR.parent
        window = isinstance(exc, TimeoutError) and exc.errno != errno.EBUSY
        return {"detail": "Another window is saving. Wait a moment and try again." if window else
                "Another program is using your saved work. Trying again.", "busy": True,
                "file": "local/" + path.relative_to(home).as_posix() if path.is_relative_to(home) else path.name}
    if held or exc.errno == errno.EROFS:
        return {"detail": "Saved work is read-only. Allow writing to the local folder and try again."}
    if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112):
        return {"detail": "No space left on disk. Free some space and try again."}
    reason = str(exc.strerror or exc).rstrip(". ")
    return {"detail": f"Not saved. {reason}. Check the local folder and try again.", "temporary": True}


def atomic_write(path: Path, text: str, *, durable=False):
    """Write through a temporary file and replace: a crash or a full disk never leaves half a file behind."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        for attempt in range(5):
            try:
                state_store.replace(tmp, path, durable)
                return
            except OSError as e:  # Windows scanners may hold a mapping as well as an open handle.
                if attempt == 4 or not state_store.refused(e) or (not attempt and state_store.read_only(path)):
                    raise
                time.sleep(0.1 * (attempt + 1))
    except BaseException:
        # any failure (a full disk while writing, the file still held after 5 tries, an interrupt): the target is
        # untouched and no half-written temporary file stays behind
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _state_json(raw):
    return json.loads(raw, parse_constant=lambda _: None, parse_float=lambda v: composite.finite(float(v)))


def _parse_state(path: Path, raw=None):
    """(state, None) or (None, reason)."""
    try:
        obj = _state_json(state_store.read(path) if raw is None else raw)
    except OSError as e:
        if path == STATE_FILE and not isinstance(e, FileNotFoundError):
            raise state_store.in_use(path) from None  # a cloud folder has errors of its own for a file it holds
        if isinstance(e, TimeoutError):
            raise  # the newest copy is in use: never settle for an older one
        return None, f"cannot be read ({e.strerror or e})"
    except (ValueError, RecursionError):
        return None, "is not valid JSON"
    problem = validate_state(obj, stored=True)
    # An unsupported schema is not evidence of corruption. Never roll back a newer
    # state or an unrecognized legacy private section to yesterday's backup.
    if path == STATE_FILE and problem in UNSUPPORTED_STATE:
        raise StateUnreadable("The saved state uses unsupported fields. The original file is untouched.")
    return (None, problem) if problem else (obj, None)


def _backups() -> list:
    """Daily copies, newest first (state.YYYYMMDD.bak.json)."""
    def dated(p):
        try:
            dt.datetime.strptime(p.name, "state.%Y%m%d.bak.json")
            return not p.is_symlink() and p.is_file()
        except ValueError:
            return False
    return sorted((p for p in STATE_DIR.glob("state.????????.bak.json") if dated(p)), reverse=True)


KEEP_BACKUPS = 30


def prune_backups(keep: int = KEEP_BACKUPS) -> list:
    """Delete daily copies beyond the newest `keep` (one was added per day of use, never removed; audit C7).
    Only files named state.YYYYMMDD.bak.json are touched. Returns the names removed."""
    gone = []
    for p in _backups()[keep:]:
        try:
            p.unlink()
            gone.append(p.name)
        except OSError:
            pass
    return gone


def _carry(doc, rev):
    """A new revision for work that is only put back. The stamp of the version that saved it moves along when it was
    valid; work of an older program stays without one, so that its copy is recognised (state_store.prune)."""
    if doc.get("_savedRev") == doc.get("_rev", 0):
        doc["_savedRev"] = rev
    doc["_rev"] = rev


def load_state():
    """(state, notice). Called with _state_lock held. A state.json that cannot be used is moved aside as
    state.corrupt-<time>.json and the newest valid daily copy takes its place (notice says so); with no valid copy,
    StateUnreadable is raised and nothing on disk changes, so a save can never overwrite the damaged file."""
    if state_store.missing(STATE_FILE):
        raise StateUnreadable("Your saved file is missing. Choose a recovery option.")
    if not STATE_FILE.exists():
        return {}, None
    obj, problem = _parse_state(STATE_FILE)
    if obj is not None:
        return obj, None
    for bak in _backups():
        good, _ = _parse_state(bak)
        if good is None:
            continue
        if any(doc.get("rev", -1) > good.get("_rev", 0) for doc in state_store.snapshots(STATE_DIR, "")):
            raise StateUnreadable(f"Your saved layout {problem}. A newer copy than the daily one exists. Choose a recovery option.")
        aside = state_store.keep_damaged(STATE_DIR, state_store.read(STATE_FILE))
        good["_generation"] = str(time.time_ns())
        if "_op" in good:
            _carry(good, max(good.get("_rev", 0) + 1, time.time_ns() // 1_000_000))
        atomic_write(STATE_FILE, json.dumps(good, allow_nan=False), durable=True)
        log(f"invalid state.json kept aside as {aside.name}, restored from {bak.name}")
        return good, (f"Your saved layout file {problem}. It was kept as local/state/{aside.name} and the copy from "
                      f"{bak.name[6:14]} (local/state/{bak.name}) was restored; changes made after that copy are not in it.")
    raise StateUnreadable(f"Your saved layout (local/state/state.json) {problem}, and no daily copy (state.YYYYMMDD.bak.json) "
                          "could replace it. The file is left untouched and nothing is saved until it is repaired or removed.")


_dashboards = start_state.Dashboards(DASHBOARDS_FILE, lambda: start_state.made_for(VERSION, v4_active(), start_state.keys_set()), local_paths.RUN_DIR, lambda text: log(text))


RESTART_SETTLE_S = 10.0          # after a restart, failures remembered for a few seconds still read as "restarting"


def backends_restarting() -> bool:
    """True while a restart from the page runs, and for RESTART_SETTLE_S seconds after it finished."""
    with _restart_lock:
        st = dict(_restart_state)
    return bool(st.get("restarting")) or (time.time() - float(st.get("finished_at") or 0.0) < RESTART_SETTLE_S)


V5_START_WINDOW_S = 300.0        # launcher.START_TIMEOUT: past it, a closed V5 port is a failure, not a start
V5_LABEL = "OpenBB V5 backend"   # how composite names the backend in its errors (core/http.py _which)


def v5_starting(err: str) -> bool:
    """True when `err` names the V5 backend, its supervisor (re)started it less than V5_START_WINDOW_S ago (the pid file
    is written at every start) and its port does not answer yet. A card failing then says "starting" instead of the
    connection error. Cheap on purpose: one file stat and one local connect, only for a V5 error; a crash loop or a hung
    start shows its real cause once the window is over."""
    return V5_LABEL in err and _started_lately("v5") and not _service_there("v5")


def _service_there(name: str) -> bool:
    """Does the port of this data service answer, and not for another program? One that is only busy is there."""
    port = int(V5_PORT if name == "v5" else V4_PORT)
    return _port_open(port) and start_state.who_answers(name, port, timeout=0.5) is not False


_starts: dict = {}               # name -> (the time of its pid file, how old that was when first seen here, when that was)


def _started_lately(name: str) -> bool:
    """Its supervisor (re)started it less than V5_START_WINDOW_S ago. The clock of the computer is asked once for each start, so one that is set
    meanwhile (after sleep, by the network) ends no start early."""
    try:
        at = (local_paths.RUN_DIR / f"{name}.json").stat().st_mtime
    except OSError:
        return False
    now, seen = time.monotonic(), _starts.get(name)
    if seen is None or seen[0] != at:
        seen = _starts[name] = (at, max(0.0, time.time() - at), now)
    return seen[1] + now - seen[2] < V5_START_WINDOW_S


_restart_lock = threading.Lock()
_restart_thread: threading.Thread | None = None
_restart_state = {
    "restarting": False,
    "seq": 0,
    "target": "",
    "last_ok": None,
    "started_at": 0.0,
    "finished_at": 0.0,
    "error": "",
}


def _port_open(port: int, timeout: float = 0.15) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except (OSError, ValueError):
        return False


def _run_restart_command(target: str, ui_port: int) -> tuple[int, str]:
    cmd = [
        sys.executable,
        str(ROOT.parent / "scripts" / "launcher.py"),
        "restart",
        target,
        "--ui-port",
        str(ui_port),
        "--v5-port",
        str(V5_PORT),
        "--v4-port",
        str(V4_PORT),
    ]
    if v4_active():
        cmd.append("--with-v4")
    kwargs: dict = {"capture_output": True, "text": True, "timeout": 120}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    try:
        r = subprocess.run(cmd, **kwargs)
        tail = (r.stderr or r.stdout or "").strip()[-500:]
        return r.returncode, tail
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _spawn_stop(ui_port: int) -> None:
    """Stop the whole terminal (backends and this page's server) with `launcher.py stop --detach`, which hands the work
    to a process outside this server's tree and returns at once (see launcher.stop_detached)."""
    cmd = [sys.executable, str(ROOT.parent / "scripts" / "launcher.py"), "stop", "all", "--detach",
           "--ui-port", str(ui_port), "--v5-port", str(V5_PORT), "--v4-port", str(V4_PORT)]
    kwargs: dict = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "close_fds": True,
                    "cwd": str(ROOT.parent)}
    if os.name == "nt":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["start_new_session"] = True
    subprocess.Popen(cmd, **kwargs)


def service_status() -> dict:
    """Per backend: running (its supervisor's pid file is there), blocked (another program has its port: why, port, command), stopped (the supervisor gave up:
    why), or not started; and the port this server looks for it on."""
    with _restart_lock:
        restart_snap = dict(_restart_state)
    out: dict = {}
    v4_on = v4_active()
    for name in ("v5", "v4"):
        if restart_snap["restarting"] and (
            restart_snap["target"] == name
            or (restart_snap["target"] in ("backends", "all") and (name == "v5" or v4_on))
        ):
            out[name] = {"state": "restarting"}
            continue
        stopped = local_paths.RUN_DIR / f"{name}.stopped.json"
        if (local_paths.RUN_DIR / f"{name}.json").exists():
            up = _service_there(name)
            out[name] = {"state": "running", "reachable": up, "starting": not up and _started_lately(name)}
        elif taken := start_state.port_taken(local_paths.RUN_DIR, name):
            out[name] = {"state": "blocked", **taken}
        elif stopped.exists():
            try:
                out[name] = {"state": "stopped", "why": str(json.loads(stopped.read_text(encoding="utf-8")).get("why", ""))[:300]}
            except (OSError, ValueError, AttributeError):
                out[name] = {"state": "stopped", "why": ""}
        else:
            out[name] = {"state": "not started"}
    for name, port in (("v5", V5_PORT), ("v4", V4_PORT)):
        out[name]["port"] = int(port)
    out["restart"] = restart_snap
    out["dashboards"] = start_state.dashboards_status(_dashboards)
    out["ui_threads"] = threading.active_count()
    out["x_slots"] = {"max": X_SLOTS, "free": getattr(_x_slots, "_value", None), "left": _x_watch.left()}
    out["outside_slots"] = {"max": OUTSIDE_SLOTS, "free": getattr(_outside_slots, "_value", None), "left": _outside_watch.left()}
    return out


def _plotly_js() -> Path | None:
    spec = importlib.util.find_spec("plotly")
    if spec and spec.origin:
        p = Path(spec.origin).parent / "package_data" / "plotly.min.js"
        if p.exists():
            return p
    return None


PLOTLY_JS = _plotly_js()


ABORTS = (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)

def snapshot_before_update():
    """S13 calls with all writers stopped, before replacing any program files."""
    with state_store.locked(STATE_DIR, _state_lock) as scope:
        obj = _read_current()
        key = state_store.snapshot_before_update(STATE_DIR, scope, obj, atomic_write)
        state_store.prune(STATE_DIR, {key})
        return key


def _read_current():
    if state_store.missing(STATE_FILE):
        raise StateUnreadable("Saved work is missing.")
    if not STATE_FILE.exists():
        return {}
    old, problem = _parse_state(STATE_FILE)
    if old is None:
        raise StateUnreadable("Saved work could not be verified.")
    return old


def rollback_19(key, expected):
    """Verify both data trees. S13 copies the first into a separate stopped root."""
    with state_store.locked(STATE_DIR, _state_lock) as scope:
        doc = state_store.verified(STATE_DIR, scope, key)
        if doc["kind"] != "update" or expected != state_store.token(scope, STATE_FILE):
            raise ValueError("Wrong update or saved revision")
        old_root = state_store.recovery(STATE_DIR) / key
        if "state.json" in doc["files"]:
            prior, problem = _parse_state(old_root / "state" / "state.json")
            if problem or tuple(map(int, prior.get("uidrev", "0").split("."))) > (1, 9, 2):
                raise ValueError("Incompatible saved version")
        current = state_store.snapshot_before_update(STATE_DIR, scope, _read_current(), atomic_write, kind="newer")
        state_store.verified(STATE_DIR, scope, key)
        state_store.prune(STATE_DIR, {key, current})
        return old_root, state_store.recovery(STATE_DIR) / current


def _best_copy(scope):
    """(work, when it was copied) of the newest readable copy, or (None, None)."""
    candidates = ((_parse_state(path)[0], path) for path in _backups())
    best, path = max((row for row in candidates if row[0] is not None), key=lambda row: row[0].get("_rev", 0), default=(None, None))
    created = path and time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_mtime))
    for doc in sorted(state_store.snapshots(STATE_DIR, scope), key=lambda d: d.get("rev", -1), reverse=True):
        if doc.get("damaged") or (best and doc["rev"] < best.get("_rev", 0)):
            continue
        try:
            obj = _open_copy(scope, doc["id"])
            if obj.get("_rev", 0) == doc["rev"]:
                return obj, doc["created"]
        except TimeoutError:
            raise  # a newer copy is in use: never settle for an older one
        except state_store.BAD_COPY:
            continue  # lt-allow: damaged copies remain listed, try the next candidate
    return best, created


def _repairable():
    """The file is gone or holds no usable work. A file of a newer version is neither (StateUnreadable)."""
    return state_store.missing(STATE_FILE) or (STATE_FILE.exists() and _parse_state(STATE_FILE)[0] is None)


def _offer_copy():
    """What the page needs to let a person choose: is there a choice, and which copy would be used."""
    try:
        if not _repairable():
            return {}
        best, created = _best_copy(state_store.identity(STATE_DIR))
    except TimeoutError:
        raise  # a copy is in use. The choice comes when it can be read.
    except (StateUnreadable, OSError):
        return {}  # lt-allow: unsupported, the answer already says so and offers no choice
    copy = best and {"created": created, "rev": best.get("_rev", 0), "holds": state_store.holds(best)}
    return {"repair": True, "copy": copy}


def repair_state(scope, action, expected, op, best):
    if not _repairable() or expected != state_store.empty(scope, STATE_FILE):
        now = _parse_state(STATE_FILE)[0] if STATE_FILE.exists() else None
        if now and now.get("_op") == op:  # done before, only the answer was held up
            return 200, {"ok": True, "op": op, "rev": now["_rev"]}, state_store.token(scope, STATE_FILE)
        return 409, {"detail": "Reload before recovery."}, None
    if action == "recover" and best is None:
        return 404, {"detail": "No readable copy was found."}, None
    restored = dict(best) if action == "recover" else {"v": 4, "dashboards": {}, "_rev": 0, "_savedRev": 0, "_app": VERSION}
    _carry(restored, max(time.time_ns() // 1_000_000, (best or {}).get("_rev", 0) + 1))
    restored.update(_op=op, _generation=op)
    raw = json.dumps(restored, ensure_ascii=False, allow_nan=False)
    if STATE_FILE.exists():
        state_store.keep_damaged(STATE_DIR, state_store.read(STATE_FILE))
    atomic_write(STATE_FILE, raw, durable=True)
    if state_store.read(STATE_FILE, state_store.WAIT) != raw.encode():
        raise OSError("Recovery could not be verified")
    state_store.remember(STATE_FILE, atomic_write)
    return 200, {"ok": True, "op": op, "rev": restored["_rev"]}, state_store.token(scope, STATE_FILE)


def _open_copy(scope, key):
    doc = state_store.verified(STATE_DIR, scope, key)
    path = state_store.recovery(STATE_DIR) / key / "state" / "state.json"
    raw = state_store.read(path)
    if hashlib.sha256(raw).hexdigest() != doc["files"]["state.json"]:
        raise ValueError("Snapshot changed")
    obj = _state_json(raw)
    if validate_state(obj, stored=True):
        raise ValueError("Invalid layout")
    return obj


def _snapshot_list(key):
    # Manifests are published last and immutable. Listing must also work on read-only media.
    identity = state_store.identity(STATE_DIR)
    if not key:
        return [{k: doc[k] for k in ("id", "created", "rev", "kind", "earlier", "damaged", "what", "session", "holds", "app") if k in doc}
                for doc in state_store.snapshots(STATE_DIR, identity)]
    combined = key.endswith("/work")
    obj = _open_copy(identity, key.removesuffix("/work"))
    layout = {k: obj[k] for k in (*LAYOUT_SHAPE, "uidrev") if k in obj}
    if combined:
        layout.update(v=4, private=migrate_state(obj)["private"])
        layout.setdefault("dashboards", {})
    if "ui" in layout:
        layout["ui"] = {k: v for k, v in layout["ui"].items() if k in ("collapsed", "pngAttribution")}
    return layout


def _drop_deleted_refs(doc):
    """Personal dashboards and lists have complete local inventories. Built-ins do not."""
    dashboards, private = doc.get("dashboards", {}), doc["private"]
    lists = {w["id"] for w in private.get("watchlists", [])} or {"main"}
    changed = False

    def gone(key):
        return isinstance(key, str) and key.startswith("user:") and key not in dashboards

    for name in ("groups", "srcsel", "viewsel", "colsel", "cardview", "libsel"):
        for key in list(doc.get(name, {})):
            if gone(key):
                del doc[name][key]
                changed = True
    if any(map(gone, doc.get("order", []))):
        doc["order"] = [k for k in doc["order"] if not gone(k)]
        changed = True
    if gone((doc.get("last") or {}).get("id")):
        doc["last"] = None
        changed = True
    if private.get("watchlist") and private["watchlist"] not in lists:
        del private["watchlist"]
        changed = True
    for name in ("wlsel", "checkpoints"):
        kept = {}
        for key, value in private.get(name, {}).items():
            if name == "checkpoints":
                valid = key in lists
            else:
                valid = not gone(key.rpartition(":")[0]) and (not value or value in lists)
            if valid:
                kept[key] = value
        if len(kept) != len(private.get(name, {})):
            private[name] = kept
            changed = True
    return changed


def _changed_paths(a, b, path=""):
    """Use the same conflict units as mergeEdits, even when a restore returns to an older value."""
    if a == b or path in ("last", "private.recent", "ui.history"):
        return
    if path == "private.watchlists" or re.fullmatch(r"dashboards\.[^.]+\.tabs", path):
        left, right = ({row.get("id"): row for row in rows or []} for rows in (a, b))
        if list(left) != list(right):
            yield path + ".order"
        for key in left.keys() | right.keys():
            if left.get(key) != right.get(key):
                yield f"{path}.{key}"
    elif ((isinstance(a, dict) and isinstance(b, dict) or
           (a is None or b is None) and path in ("groups", "ui", "private.notes", "private.wlsel",
                                                 "srcsel", "viewsel", "colsel", "cardview", "libsel")) and
          not re.fullmatch(r"private\.(checkpoints|peers)\.[^.]+|dashboards\.[^.]+\.overrides\.[^.]+", path)):
        a, b = a or {}, b or {}
        for k in a.keys() | b.keys():
            if path or (k in STATE_SHAPE and not k.startswith("_")):
                yield from _changed_paths(a.get(k), b.get(k), f"{path}.{k}" if path else k)
    else:
        yield path


def _apply_changes(previous, changes):
    """Expand a close-time delta only after matching both revision and base token."""
    doc = {k: v for k, v in previous.items() if k in STATE_SHAPE}
    if not isinstance(changes, list):
        raise ValueError("invalid changes")
    for item in changes:
        if not isinstance(item, list) or len(item) not in (1, 2):
            raise ValueError("invalid edit")
        keys = item[0]
        if (not isinstance(keys, list) or not 1 <= len(keys) <= 64 or
                not all(isinstance(k, str) and k not in FORBIDDEN_KEYS for k in keys) or
                keys[0] not in STATE_SHAPE or keys[0] == "_rev"):
            raise ValueError("invalid path")
        target = doc
        for k in keys[:-1]:
            child = target.setdefault(k, {})
            if not isinstance(child, dict):
                raise ValueError("invalid target")
            target[k] = dict(child)
            target = target[k]
        if len(item) == 1:
            target.pop(keys[-1], None)
        else:
            target[keys[-1]] = item[1]
    if validate_state(doc):
        raise ValueError("invalid changes")
    return doc


def _heading(headers):
    """What the person did, in the page's words, for the name of the recovery copy."""
    return " ".join(urllib.parse.unquote(headers.get("X-State-What", ""))[:200].split())


def _session(headers):
    value = headers.get("X-State-Session", "")
    return value if re.fullmatch("[0-9a-f]{32}", value) else ""


def _save_state(obj, headers):
    action = headers.get("X-State-Action", "save")
    if action in ("recover", "fresh"):
        op = headers.get("X-State-Op", "")
        expected = headers.get("X-State-Base")
        if not re.fullmatch("[a-zA-Z0-9-]{1,64}", op):
            raise ValueError("Invalid recovery operation")
        best = _best_copy(expected.split(".")[0])[0] if action == "recover" and expected else None
        with state_store.locked(STATE_DIR, _state_lock) as scope:
            return repair_state(scope, action, expected, op, best)
    with state_store.locked(STATE_DIR, _state_lock) as scope:
        old = {}
        if state_store.missing(STATE_FILE):
            raise StateUnreadable("Your saved file is missing. Choose a recovery option.")
        base = state_store.empty(scope, STATE_FILE)
        if STATE_FILE.exists():
            raw = state_store.read(STATE_FILE)
            old, problem = _parse_state(STATE_FILE, raw)
            if old is None:
                raise StateUnreadable("The saved file is unreadable. Reload to recover it.")
            base = state_store.revision(scope, STATE_FILE, raw, old)
        rev = old.get("_rev", 0)
        expected = headers.get("X-State-Base")
        op = headers.get("X-State-Op", "")
        if (obj.get("_rev", 0) != rev or (expected and expected != base)
                or (not expected and ("_op" in old or headers.get("Origin")))):
            return 409, {"detail": "The saved layout changed in another window.", "state": old}, base
        if expected and not re.fullmatch("[a-zA-Z0-9-]{1,64}", op):
            return 400, {"detail": "Invalid save identifier."}, base
        previous = migrate_state(old)
        if headers.get("X-State-Delta"):
            if not expected or action != "save" or set(obj) - {"_rev", "changes"}:
                raise ValueError("invalid delta")
            obj = _apply_changes(previous, obj.get("changes"))
        incoming = migrate_state(obj)
        # Bound pages send a complete document. Legacy unbound clients sent partial updates.
        if expected:
            result = {k: v for k, v in previous.items() if k not in STATE_SHAPE}
            result.update(incoming)
        else:
            result = {**previous, **incoming, "private": {**previous["private"], **incoming["private"]}}
        result["_rev"] = rev + 1
        if action not in ("save", "import", "private", "layout", "delete", "undo", "restore"):
            return 400, {"detail": "Unknown save action."}, base
        if action in ("import", "layout", "restore"):
            prior_ui = old.get("ui", {})
            supplied = incoming.get("ui", {})
            if ((action != "restore" and incoming["private"] != previous["private"]) or
                    any(k in supplied and supplied[k] != prior_ui.get(k, default)
                        for k, default in (("addr", True), ("history", None)))):
                return 400, {"detail": "Layout contains private changes."}, base
            if action != "restore":
                result["private"] = dict(previous["private"])
            portable = ("collapsed", "pngAttribution")
            result["ui"] = {**{k: v for k, v in prior_ui.items() if k not in portable or action == "import"},
                            **{k: v for k, v in supplied.items() if k in portable}}
            result["last"] = old.get("last")
        elif action == "private":
            result = {**previous, "private": incoming["private"], "_rev": rev + 1}
        if "addr" in old.get("ui", {}) and "addr" not in result.get("ui", {}):
            result.setdefault("ui", {})["addr"] = old["ui"]["addr"]
        if expected:
            result["_op"] = op
            result["_savedRev"], result["_app"] = rev + 1, VERSION  # an older program keeps both and only moves _rev
            history = old.get("_ops")
            result["_ops"] = (history[-63:] if isinstance(history, list) else []) + [[op, rev + 1]]
        if headers.get_all("X-Dashboards") != ["built"] and start_state.cards_changed(previous, result):
            return 400, {"detail": "Changes to cards wait until the dashboards of this version are ready."}, base
        cleaned = bool(expected) and _drop_deleted_refs(result)
        if expected and action != "save":
            touched = old.get("_touched")
            touched = dict(touched) if isinstance(touched, dict) else {}
            touched.update(dict.fromkeys(_changed_paths(previous, result), rev + 1))
            result["_touched"] = touched
        if validate_state(result, stored=True):
            return 400, {"detail": "Invalid combined state."}, base
        text = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        encoded = text.encode()
        if len(encoded) > MAX_STATE_BYTES:
            return 413, {"detail": "Combined saved work exceeds 5 MB."}, base
        created = set()
        if expected and old and (old.get("_savedRev") != rev or old.get("uidrev") != result.get("uidrev")):
            created.add(state_store.snapshot_before_update(STATE_DIR, scope, old, atomic_write, session=_session(headers)))
        kept = action if action != "save" else "delete" if headers.get("X-State-Keep") else None  # a tab or a card
        if kept:
            created.add(state_store.snapshot_before_update(STATE_DIR, scope, old, atomic_write, kind=kept,
                                                           what=_heading(headers), session=_session(headers)))
        try:
            if STATE_FILE.exists():
                bak = STATE_DIR / f"state.{time.strftime('%Y%m%d')}.bak.json"
                if not bak.exists():
                    atomic_write(bak, json.dumps(_state_json(raw), ensure_ascii=False, allow_nan=False), durable=bool(expected))
            atomic_write(STATE_FILE, text, durable=bool(expected))
        except BaseException:
            state_store.drop(STATE_DIR, created)
            raise
        if state_store.read(STATE_FILE, state_store.WAIT) != encoded:
            raise OSError("saved work could not be verified")
        state_store.remember(STATE_FILE, atomic_write)
        prune_backups()
        if created:
            state_store.prune(STATE_DIR, created)
        receipt = {"ok": True, "rev": rev + 1, "op": op}
        if cleaned:
            receipt["state"] = result
        return 200, receipt, state_store.revision(scope, STATE_FILE, encoded, result)


# Layout versions describe dashboard edits only. Private data evolves independently.
LAYOUT_SHAPE = {"dashboards": dict, "ui": dict, "groups": dict, "libsel": dict, "srcsel": dict,
                "viewsel": dict, "colsel": dict, "cardview": dict, "collapsed": dict, "order": list}
PRIVATE_SHAPE = {"watchlists": list, "watchlist": str, "wlsel": dict, "recent": list, "peers": dict,
                 "notes": dict, "checkpoint": (dict, type(None)), "checkpoints": dict}
STATE_SHAPE = {**LAYOUT_SHAPE, **PRIVATE_SHAPE, "private": dict, "v": int, "uidrev": str,
               "_rev": int, "last": (dict, type(None))}
REVIEW_KEYS = {"reviewed_at_utc", "reviewed_symbols"}
LOCAL_KEYS = set(PRIVATE_SHAPE) | REVIEW_KEYS | {"private", "checkpoints", "research", "activeListId"}
UNSUPPORTED_STATE = {"forbidden or misplaced state field", "invalid legacy state", "invalid private state",
                     "'private' has the wrong type", "invalid address history setting"}
FORBIDDEN_KEYS = {"__proto__", "constructor", "prototype"}


def migrate_state(obj):
    """Normalize validated state without touching the source or advancing the layout migration."""
    out = dict(obj)
    private = {"v": 1, **out.pop("private", {})}
    for key in PRIVATE_SHAPE:
        if key in out:
            private.setdefault(key, out.pop(key))
    if "watchlists" in private:
        private["watchlists"] = [{"id": f"legacy-{i}", **w} for i, w in enumerate(private["watchlists"])]
    out["private"] = private
    return out


def _safe_tree(value, layout=False, depth=0):
    if depth > 64:
        return False
    if isinstance(value, list):
        return all(_safe_tree(x, layout, depth + 1) for x in value)
    if isinstance(value, dict):
        for k, v in value.items():
            if k in FORBIDDEN_KEYS:
                return False
            if layout and k in LOCAL_KEYS and not (k == "research" and isinstance(v, bool)):  # collapsed sidebar section
                return False
            if not _safe_tree(v, layout, depth + 1):
                return False
    return True


def _valid_private(p):
    def strings(v):
        return isinstance(v, list) and all(isinstance(s, str) for s in v)

    if type(p.get("v")) is not int or p["v"] != 1:
        return False
    if any(k != "v" and (k not in PRIVATE_SHAPE or not isinstance(v, PRIVATE_SHAPE[k])) for k, v in p.items()):
        return False
    ids = set()
    for w in p.get("watchlists", []):
        if (not isinstance(w, dict) or set(w) != {"id", "name", "symbols"} or not isinstance(w["id"], str)
                or not w["id"] or w["id"] in FORBIDDEN_KEYS or w["id"] in ids
                or not isinstance(w["name"], str) or not strings(w["symbols"])):
            return False
        ids.add(w["id"])
    for r in p.get("recent", []):
        if (not isinstance(r, dict) or "s" not in r or set(r) - {"s", "n", "t"}
                or not all(isinstance(v, str) for v in r.values())):
            return False
    if not all(strings(v) for v in p.get("peers", {}).values()):
        return False
    if not all(isinstance(v, str) for k in ("wlsel", "notes") for v in p.get(k, {}).values()):
        return False
    checks = list(p.get("checkpoints", {}).values())
    if p.get("checkpoint") is not None:
        checks.append(p["checkpoint"])
    for c in checks:
        if not isinstance(c, dict) or set(c) != REVIEW_KEYS or not strings(c["reviewed_symbols"]):
            return False
        stamp = c["reviewed_at_utc"]
        if not isinstance(stamp, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", stamp):
            return False
        try:
            dt.datetime.fromisoformat(stamp[:-1])
        except ValueError:
            return False
    return True


def _valid_setup(s):
    """Which pages a person sees (static/pages.js): only words of the program and names of pages, nothing a person wrote."""
    if s is None:
        return True
    lists, ticks = ("who", "follow", "where", "known"), ("own", "before")
    return (isinstance(s, dict) and not set(s) - {"v", "all", "much", *lists, *ticks} and isinstance(s.get("all", True), bool)
            and s.get("much", 1) in (1, 2, 3) and all(isinstance(s.get(k, []), list) and len(s.get(k, [])) <= 2000 for k in lists)
            and all(isinstance(s.get(k, {}), dict) and all(v in (0, 1) for v in s.get(k, {}).values()) for k in ticks)
            and all(isinstance(x, str) and re.fullmatch(r"[a-z0-9:/()._-]{1,120}", x) for k in (*lists, *ticks) for x in s.get(k, [])))


def validate_state(obj, *, stored=False) -> str | None:
    """Refuse unknown writes. Keep opaque sections already on disk across a downgrade."""
    if not isinstance(obj, dict):
        return "state must be an object"
    for k, v in obj.items():
        if k in FORBIDDEN_KEYS:
            return "forbidden or misplaced state field"
        want = STATE_SHAPE.get(k)
        if want is None:
            if stored and len(k) <= 40:
                continue
            return "unexpected state section"
        if not isinstance(v, want) or (want is int and isinstance(v, bool)):
            return f"'{k}' has the wrong type"
        if not _safe_tree(v, k in LAYOUT_SHAPE):
            return "forbidden or misplaced state field"
    if not isinstance(obj.get("ui", {}).get("addr", True), bool):
        return "invalid address history setting"
    if not stored and not _valid_setup(obj.get("ui", {}).get("setup")):         # one already on disk is left out by the page
        return "invalid choice of pages"
    if "private" in obj and not _valid_private(obj["private"]):
        return "invalid private state"
    if any(k in obj for k in PRIVATE_SHAPE):
        legacy = {k: obj[k] for k in PRIVATE_SHAPE if k in obj}
        if any(not isinstance(w, dict) for w in legacy.get("watchlists", [])) or not _valid_private(migrate_state(legacy)["private"]):
            return "invalid legacy state"
    for did, d in (obj.get("dashboards") or {}).items():
        if not isinstance(d, dict) or not isinstance(d.get("tabs", []), list) or not isinstance(d.get("groups", []), list):
            return f"dashboard {str(did)[:60]!r} is malformed"
        if "mode" in d and d["mode"] != "overrides":
            return f"dashboard {str(did)[:60]!r} has an unknown mode"
        if "hiddenTabs" in d and (not isinstance(d["hiddenTabs"], list) or any(not isinstance(x, str) for x in d["hiddenTabs"])):
            return f"dashboard {str(did)[:60]!r} hiddenTabs is malformed"
        if "overrides" in d:
            ovs = d["overrides"]
            if not isinstance(ovs, dict):
                return f"dashboard {str(did)[:60]!r} overrides must be an object"
            for tid, tov in ovs.items():
                if not isinstance(tid, str) or not isinstance(tov, dict):
                    return f"override tab in dashboard {str(did)[:60]!r} is malformed"
                if "name" in tov and not isinstance(tov["name"], str):
                    return f"override tab name in dashboard {str(did)[:60]!r} must be a string"
                if "cards" in tov:
                    cards = tov["cards"]
                    if not isinstance(cards, dict) or any(not isinstance(k, str) or not isinstance(v, dict) for k, v in cards.items()):
                        return f"override cards in dashboard {str(did)[:60]!r} are malformed"
                if "hidden" in tov and (not isinstance(tov["hidden"], list) or any(not isinstance(x, str) for x in tov["hidden"])):
                    return f"override hidden list in dashboard {str(did)[:60]!r} is malformed"
                if "added" in tov and (not isinstance(tov["added"], list) or any(not isinstance(x, dict) for x in tov["added"])):
                    return f"override added cards in dashboard {str(did)[:60]!r} are malformed"
        for t in d.get("tabs") or []:
            if not isinstance(t, dict) or not isinstance(t.get("items", []), list) or not isinstance(t.get("id", ""), str):
                return f"a tab of dashboard {str(did)[:60]!r} is malformed"
            if any(not isinstance(it, dict) for it in t.get("items") or []):
                return f"a card of dashboard {str(did)[:60]!r} is malformed"
    return None


def _safe_sources(name, params):
    """What a failing view would have been built from, so its card still names its source."""
    try:
        return composite.static_sources(name, params)
    except Exception:  # noqa: BLE001
        return []


def allowed_hosts(port: int) -> set:
    return {f"{h}:{port}" for h in ("127.0.0.1", "localhost", "[::1]")}


def log(msg: str):
    try:
        print(time.strftime("[%Y-%m-%d %H:%M:%S] ") + redact(msg), flush=True)
    except Exception:  # noqa: BLE001
        pass


# Origins the owner trusts besides this page (TERMINAL_EXTRA_ORIGINS, e.g. a Tauri desktop client). They may read
# /widgets.json and run views (/x/*), with CORS headers naming them; they may not read or write the saved layout,
# restart services or write the client log. Empty by default: nothing changes.
EXTRA_ORIGINS = extra_origins.from_env(log)
EXTRA_READ_METHODS = ("GET",)         # HEAD on /x/* answers 405, so it is not offered

# Opt-in Libre Chat over Nostr (/api/chat/*): this page only, never a view slot. The chat is off at every launch:
# terminal/chat is imported only after POST /api/chat/enable {"enabled": true} in this server process.
CHAT_MAX_BODY = 16 * 1024
_chat_api = None
_chat_lock = threading.Lock()


def _chat_disabled_status() -> dict:
    return {"enabled": False, "identity": None, "rooms": [], "dms_open": False, "dms_notify_closed": "none",
            "relays": [], "relay_urls": [], "unread": {"room": 0, "dm": 0}, "unread_mentions": 0, "cursor": 0, "pow_min": 0,
            "dm_relays": [], "dm_decrypt_failed": 0, "dm_strangers": "requests", "requests": 0, "foreign_identity": ""}


def _load_chat_api():
    global _chat_api
    with _chat_lock:
        if _chat_api is None:
            from chat import http_api  # noqa: PLC0415
            _chat_api = http_api
        return _chat_api


def shutdown_chat() -> None:
    """Wake every chat long-poll and close relay connections (no-op when the chat was never loaded)."""
    if _chat_api is not None:
        _chat_api.shutdown()


# In-app API keys (/api/keys, terminal/keys_api.py): this page only (strict same origin, never an extra origin), never
# a view slot, 16 KiB bodies, no-store answers. Loaded on the first request.
KEYS_MAX_BODY = 16 * 1024

# Grounded analyst workspaces (/api/ai/*): this page only, never a view slot, 64 KiB bodies, no-store answers.
# terminal/ai is imported on the first /api/ai/* request, never before. /api/ai/turn/* is the loopback bridge of a
# running turn's MCP server: Host and origin checks as for the page, and its turn token is the credential.
AI_MAX_BODY = 64 * 1024
AI_CHAT_MAX_BODY = 256 * 1024  # long UTF-8 questions plus bounded card context
_ai_api = None
_ai_lock = threading.Lock()


def _load_keys_api():
    import keys_api  # noqa: PLC0415
    return keys_api


def _load_ai_api():
    global _ai_api
    with _ai_lock:
        if _ai_api is None:
            from ai import http_api  # noqa: PLC0415
            sec_pace.cover("httpx")                         # a client of its own, for the providers of the assistant
            _ai_api = http_api
        return _ai_api


def shutdown_ai() -> None:
    """Cancel running AI turns and end their subprocesses (no-op when terminal/ai was never loaded)."""
    if _ai_api is not None:
        sys.modules["ai"].shutdown_ai()


class Handler(BaseHTTPRequestHandler):
    server_version = f"TerminalUI/{VERSION}"
    protocol_version = "HTTP/1.1"
    timeout = 120                   # a half-sent request must not hold a thread forever
    _cors_origin = None             # an extra origin this response names in its CORS headers (reset per request)

    def log_message(self, fmt, *args):  # quieter console
        if os.environ.get("TERMINAL_DEBUG"):        # the request line holds whatever was put into the address
            super().log_message("%s", redact(re.sub(r"(/api/keys)\?\S*", r"\1?...", fmt % args)))

    def log_error(self, fmt, *args):    # e.g. request timeouts; never a traceback for a client that went away
        if os.environ.get("TERMINAL_DEBUG"):
            super().log_error(fmt, *args)

    def handle_one_request(self):
        try:
            super().handle_one_request()
        except ABORTS:
            self.close_connection = True

    # ---- helpers -------------------------------------------------------
    _COMPRESS_TYPES = ("text/", "application/json", "application/javascript", "image/svg+xml")

    def _wants_gzip(self, ctype: str, size: int) -> bool:
        return (size >= 1024 and any(ctype.startswith(p) for p in self._COMPRESS_TYPES)
                and "gzip" in (self.headers.get("Accept-Encoding") or "").lower())

    @staticmethod
    def _etag_gz(etag: str) -> str:
        return etag[:-1] + '-gz"' if etag.endswith('"') else etag + "-gz"

    def _send(self, code: int, body: bytes, ctype: str, cache: str = "no-cache", headers: dict | None = None):
        try:
            h = dict(headers or {})
            compressible = any(ctype.startswith(p) for p in self._COMPRESS_TYPES)
            if compressible and "Vary" not in h:
                h["Vary"] = "Accept-Encoding"
            if self._cors_origin:
                h["Access-Control-Allow-Origin"] = self._cors_origin
                h["Vary"] = f"{h['Vary']}, Origin" if h.get("Vary") else "Origin"
            if code == 200 and self._wants_gzip(ctype, len(body)) and "Content-Encoding" not in h:
                body = gzip.compress(body, compresslevel=5)
                h["Content-Encoding"] = "gzip"
                if "ETag" in h and not h["ETag"].endswith('-gz"'):
                    h["ETag"] = self._etag_gz(h["ETag"])
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Referrer-Policy", "no-referrer")
            for k, v in h.items():
                self.send_header(k, v)
            self.end_headers()
            if self.command != "HEAD" and code != 304:
                self.wfile.write(body)
        except ABORTS:                  # the browser closed the connection (tab switch, reload): nothing to report
            self.close_connection = True

    @staticmethod
    def _clean_json(v):
        if isinstance(v, float):
            return composite.finite(v)
        if isinstance(v, dict):
            return {k: Handler._clean_json(val) for k, val in v.items()}
        if isinstance(v, (list, tuple)):
            return [Handler._clean_json(val) for val in v]
        return v

    @classmethod
    def _dumps_strict(cls, obj, view: str | None = None) -> bytes:
        try:
            return json.dumps(obj, allow_nan=False).encode("utf-8")
        except (TypeError, ValueError):
            if view and view not in _nonfinite_logged:  # scrubbed to null, but the producing view is named (once)
                _nonfinite_logged.add(view)
                log(f"non-finite in {view}: {composite.nonfinite_path(obj) or 'a value json cannot encode'} (sent as null)")
            return json.dumps(cls._clean_json(obj), allow_nan=False).encode("utf-8")

    def _json(self, code: int, obj, headers: dict | None = None, view: str | None = None):
        if code >= 400:
            obj = contract.with_error(code, obj)        # every error answer carries the same {error: {kind, ...}} object
        self._send(code, self._dumps_strict(obj, view), "application/json; charset=utf-8", headers=headers)

    def _frame_answer(self, result: dict):
        """A frame card's answer from a view (earnings release), as JSON: {"frame": the main backend's SEC filing viewer URL,
        the only frame target ever answered} or {"message": text}. The card loads that URL into its frame itself. Not a
        302: Firefox labels a frame navigation that was redirected from this port to the backend's port
        Sec-Fetch-Site: cross-site (a direct load of the same URL is same-site), so the backend's request guard refused
        it (403, owner 2026-11-18)."""
        out = {"sources": result.get("sources") or [], "as_of_na": result.get("as_of_na") or contract.NO_DATE}
        path = str(result.get("_frame") or "")
        if path.startswith("/sec/filing_viewer_app?"):
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0].lower()
            host = host if host in ("127.0.0.1", "localhost") else "127.0.0.1"      # the page's own host: same-site for the guard
            out["frame"] = f"http://{host}:{V5_PORT}/api/v1{path}"
        else:
            out["message"] = str(result.get("_message") or "Nothing to show for this choice.")
        return self._json(200, out)

    def _cached_json(self, raw: bytes, etag: str, headers: dict | None = None):
        """200 with an ETag, or 304 when the page already has this version (no-cache: the browser always asks)."""
        ctype = "application/json; charset=utf-8"
        eff_etag = self._etag_gz(etag) if self._wants_gzip(ctype, len(raw)) else etag
        h = dict(headers or {}, ETag=eff_etag)
        if eff_etag in [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]:
            return self._send(304, b"", ctype, headers=h)
        return self._send(200, raw, ctype, headers=h)

    def _file(self, path: Path, cache: str = "no-cache", headers: dict | None = None):
        try:
            st = path.stat()
            etag = f'"{st.st_mtime_ns:x}-{st.st_size:x}"'
            ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                ctype += "; charset=utf-8"
            eff_etag = self._etag_gz(etag) if self._wants_gzip(ctype, st.st_size) else etag
            h = dict(headers or {}, ETag=eff_etag)
            if eff_etag in [t.strip() for t in (self.headers.get("If-None-Match") or "").split(",")]:
                return self._send(304, b"", ctype, cache, h)
            data = path.read_bytes()
        except OSError:
            return self._json(404, {"detail": "not found"})
        self._send(200, data, ctype, cache, h)

    def _admit_view(self, name, params, *, private=False):
        """Run a view in a user place, or for another AI app in one of the places such apps have. The wait for one is part of the
        view's time budget (contract.set_deadline keeps the earlier deadline), and a client that leaves gives the place back
        (admission.py)."""
        outside = self.headers.get("X-LT-Caller", "").strip().lower() == "outside"
        caller = composite.OutsideCaller() if outside else None
        own_time = private and name in ("filings", "exhibit")          # these bound their own calls and have no budget
        budget = None if own_time else contract.set_deadline(contract.budget_for(name))
        token = composite.OUTSIDE.set(caller)
        try:
            return self._run_admitted(name, params, private, caller)
        except composite.CallerGone:                                    # nobody is left to answer
            self.close_connection = True
        finally:
            composite.OUTSIDE.reset(token)
            if budget is not None:
                contract._DEADLINE.reset(budget)

    def _run_admitted(self, name, params, private, caller):
        outside = caller is not None
        watch, wait = (_outside_watch, OUTSIDE_WAIT) if outside else (_x_watch, X_WAIT)
        got = watch.wait(self.connection, wait)
        if got is None:                                                 # nobody is there to read an answer
            self.close_connection = True
            return None
        if not got:
            return self._json(503, contract.error_body(
                "unavailable", "The terminal is busy with other questions from AI apps. Ask again shortly." if outside
                else "The terminal is busy with other cards; this one retries shortly.", retry_after=X_RETRY_AFTER,
                sources=_safe_sources(name, params), user_message=True), headers={"Retry-After": str(X_RETRY_AFTER)})
        place = watch.enter(self.connection, caller)
        token = contract.PLACE.set(place)
        try:
            return self._run_view(name, params, private=private)
        finally:
            contract.PLACE.reset(token)
            watch.leave(place)

    def _sec_turn(self):
        """One turn at the SEC for the program of another AI app (sec_pace.Borrowed), after everything the terminal asks for itself."""
        if not self._same_origin():
            return self._json(403, {"detail": "cross-origin request refused"})
        try:
            seconds = float(json.loads((self._body(1000) or b"").decode("utf-8"))["seconds"])
        except (ValueError, KeyError, TypeError):
            return self._json(400, {"detail": "expected the seconds it may take"})
        token = composite.OUTSIDE.set(composite.OutsideCaller(self.connection))
        try:
            return self._json(200, sec_pace.lend(seconds))
        except sec_pace.TooLate:
            return self._json(504, {"detail": "no turn came free in that time"})
        except composite.CallerGone:
            self.close_connection = True
        finally:
            composite.OUTSIDE.reset(token)

    def _list_view(self, name):
        """Only the symbols needed for quotes or comparisons, never list metadata or saved state."""
        if not self._same_origin():
            return self._json(403, {"detail": "cross-origin request refused"})
        fields = {"watchlist": {"symbols"}, "comps": {"symbol", "peers"}, "filings": {"symbol", "since"}, "exhibit": {"url"},
                  "market_scatter": {"symbols", "x", "y"}, "news": {"symbols", "mode", "feeds", "hours"}, "moves": {"symbols"},
                  "risk_stats": {"symbol", "peers", "range", "benchmark"}}
        if name not in fields:
            return self._json(404, {"detail": "not found"})
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"detail": "expected JSON"})
        raw = self._body(65536)
        if raw is None:
            return self._json(413, {"detail": "too large"})
        try:
            params = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            params = None
        required = "peers" if name in ("comps", "risk_stats") else "symbol" if name == "filings" else "symbols"
        if name == "exhibit":
            required = "url"
        if (not isinstance(params, dict) or required not in params or set(params) - fields[name]
                or not all(isinstance(v, str) for v in params.values())
                or (name in ("market_scatter", "news", "moves") and not params["symbols"].strip())):
            return self._json(400, {"detail": "invalid list parameters"})
        return self._admit_view(name, params, private=True)

    def _run_view(self, name: str, params: dict, *, private=False):
        """Run one view (inside an admission slot) and answer: the envelope on success, the error object otherwise."""
        review = private and name == "filings"
        forced = review or self.headers.get("X-Terminal-Refresh", "").strip() == "1"
        token = REFRESH_SINCE.set(time.monotonic_ns() if forced else None)
        failures = FAILURES.set(set())
        try:
            if private and name == "exhibit":
                from keydev import exhibit
                result = exhibit(params["url"])
            elif review:
                from keydev import review_filings
                result = review_filings(params["symbol"], since=params.get("since"))
            elif private and name == "news":
                from news_lists import list_news
                result = composite.dispatch(name, params, fn=list_news)
            elif private and name == "moves":
                from news_themes import moves
                result = composite.dispatch(name, params, fn=moves)
            else:
                result = composite.dispatch(name, params)
        except composite.CompositeError as e:
            # written for the user (or carrying a source's own error). Classified once here (contract.kind_of); the
            # status follows the kind (400 input, 404 not covered, 429, 502 upstream, 504 timeout). The page renders by kind.
            kind = contract.kind_of(e)
            # a source of its own (FRED, the SEC) keeps its error, whatever the data service does meanwhile
            cause = cause_of(e) or ("local" if re.search(r"OpenBB V\d backend", str(e)) else None)
            restarting = kind in ("upstream", "timeout") and cause in ("refused", "local") and backends_restarting()
            refused = not restarting and kind in ("upstream", "timeout", "not_covered") and cause == "refused"
            if refused and not _started_lately("v5"):
                return self._json(502, contract.error_body("upstream", "The data service is not running, and this card needs it.",
                                                           sources=_safe_sources(name, params), user_message=True, waits_for="v5"))
            if refused and _started_lately("v5"):
                # the data service was not there yet, whatever the view made of it ("Yahoo returned no prices"). The page asks
                # again by itself for this kind and wording only, and shows these words (widgets.js T.classifyKind "slow")
                return self._json(504, contract.error_body(
                    "timeout", "The data service is starting; this card keeps loading in the background.", retry_after=X_RETRY_AFTER,
                    sources=_safe_sources(name, params), user_message=True, waits_for="v5"), headers={"Retry-After": str(X_RETRY_AFTER)})
            if restarting or (kind in ("upstream", "timeout") and (cause == "local" and _started_lately("v5") and not _service_there("v5") or v5_starting(str(e)))):
                # the data service is being restarted on purpose, or is still starting: say so, and let the card retry,
                # instead of a source or connection error
                msg = ("The data service is restarting; this card retries shortly." if restarting
                       else "The data services are starting; this card retries shortly.")
                return self._json(503, contract.error_body(
                    "unavailable", msg, retry_after=X_RETRY_AFTER,
                    sources=_safe_sources(name, params), user_message=True, waits_for="v5"), headers={"Retry-After": str(X_RETRY_AFTER)})
            code = e.status or contract.STATUS_BY_KIND[kind]
            return self._json(code, contract.error_body(kind, redact(str(e)), retry_after=e.retry_after,
                                                        sources=_safe_sources(name, params), user_message=True))
        except Exception as e:  # noqa: BLE001
            # A TypeError/ValueError raised inside a view is a defect: logged with a ref.
            ref = hashlib.sha1(f"{name}{time.time()}".encode()).hexdigest()[:6]
            detail = "" if private else f": {e}\n" + redact(traceback.format_exc())
            log(f"view {name} failed (ref {ref}): {type(e).__name__}{detail}")
            return self._json(500, contract.error_body("internal", f"Internal error in the terminal (ref {ref}; details in local/logs/ui.log).",
                                                       sources=_safe_sources(name, params), ref=ref))
        finally:
            REFRESH_SINCE.reset(token)
            FAILURES.reset(failures)
        if isinstance(result, dict) and ("_frame" in result or "_message" in result):
            return self._frame_answer(result)
        return self._json(200, result, view=None if private else name)

    def _host_ok(self) -> bool:
        """Only requests addressed to this computer by name are answered (blocks DNS-rebinding pages)."""
        return self.headers.get("Host", "").strip().lower() in allowed_hosts(self.server.server_address[1])

    def _same_origin(self) -> bool:
        """Only this page may read or write state and run views (blocks cross-site requests from other tabs)."""
        host = self.headers.get("Host", "")
        origin = self.headers.get("Origin")
        site = self.headers.get("Sec-Fetch-Site")
        if site and site not in ("same-origin", "none"):
            return False
        if origin is None:
            return True
        return origin.strip().lower() == f"http://{host.strip().lower()}"

    def _extra_origin(self) -> str | None:
        """The request's Origin when the owner listed it in TERMINAL_EXTRA_ORIGINS, else None."""
        origin = self.headers.get("Origin")
        return origin.strip() if extra_origins.allowed(origin, EXTRA_ORIGINS) else None

    def _may_read(self) -> bool:
        """Views: this page, or (read only) an extra origin the owner listed, whatever Sec-Fetch-Site says; the
        answer then names that origin in its CORS headers."""
        if self._same_origin():
            return True
        self._cors_origin = self._extra_origin()
        return self._cors_origin is not None

    def _guard(self) -> bool:
        self._cors_origin = None
        if not self._host_ok():
            self._json(403, {"detail": "Refused: the terminal only answers http://127.0.0.1 or http://localhost."})
            return False
        return True

    def _chat_reply(self, code: int, obj: dict, headers: dict | None = None):
        if code < 400 and isinstance(obj, (bytes, bytearray)):     # a download (chat history export)
            h = dict(headers or {})
            ctype = h.pop("Content-Type", "application/octet-stream")
            h.pop("Cache-Control", None)
            return self._send(code, bytes(obj), ctype, cache="no-store", headers=h)
        obj = contract.with_error(code, obj) if code >= 400 else obj
        self._send(code, self._dumps_strict(obj), "application/json; charset=utf-8", cache="no-store", headers=headers)

    def _chat(self, path: str):
        """/api/chat/*: this page only (never an extra origin, never a view slot). Called after _guard()."""
        if not self._same_origin():
            return self._chat_reply(403, {"detail": "cross-origin request refused", "code": "forbidden"})
        body = None
        if self.command == "POST":
            body = self._body(CHAT_MAX_BODY)
            if body is None:
                self.close_connection = True
                return self._chat_reply(413, {"detail": "Request body too large.", "code": "too_large"})
        if _chat_api is None:
            if (self.command, path) == ("GET", "/api/chat/status"):
                return self._chat_reply(200, _chat_disabled_status())
            if (self.command, path) == ("GET", "/api/chat/preflight"):      # reads the chat's files; the chat stays off
                from chat.join import preflight  # noqa: PLC0415
                return self._chat_reply(200, {"enabled": False, **preflight()})
            if (self.command, path) not in (("POST", "/api/chat/enable"), ("POST", "/api/chat/join"), ("POST", "/api/chat/backup")):
                return self._chat_reply(409, {"detail": "Chat is disabled.", "code": "disabled"})
        if _chat_api is None and path == "/api/chat/enable":
            try:
                wanted = json.loads(body.decode("utf-8")).get("enabled")
            except (ValueError, UnicodeDecodeError, AttributeError):
                wanted = None
            if not isinstance(wanted, bool):
                return self._chat_reply(400, {"detail": "enabled must be true or false.", "code": "bad_request"})
            if not wanted:
                return self._chat_reply(200, _chat_disabled_status())
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        code, obj, headers = _load_chat_api().handle(self.command, path, query, body, log=log)
        return self._chat_reply(code, obj, headers)

    def _keys(self):
        """/api/keys: this page only (strict same origin; TERMINAL_EXTRA_ORIGINS never counts). Called after _guard()."""
        body = b""
        if self.command == "POST":
            body = self._body(KEYS_MAX_BODY)
            if body is None:
                self.close_connection = True
                return self._chat_reply(413, {"detail": "Request body too large.", "code": "too_large"})
        if not self._same_origin():
            return self._chat_reply(403, {"detail": "cross-origin request refused", "code": "forbidden"})
        code, headers, obj = _load_keys_api().handle_request(self.command, self.path, self.headers, self.headers.get("Host"), body)
        extra = {k: v for k, v in (headers or {}).items() if k not in ("Content-Type", "Cache-Control", "X-Content-Type-Options")}
        return self._chat_reply(code, obj, extra)

    def _ai(self, path: str):
        """/api/ai/*: this page (or a turn's loopback MCP bridge), never an extra origin, never a view slot."""
        if not self._same_origin():
            return self._chat_reply(403, {"detail": "cross-origin request refused", "code": "forbidden"})
        body = b""
        if self.command == "POST":
            body = self._body(AI_CHAT_MAX_BODY if path == "/api/ai/chat" else AI_MAX_BODY)
            if body is None:
                self.close_connection = True
                return self._chat_reply(413, {"detail": "Request body too large.", "code": "too_large"})
        query = self.path.split("?", 1)[1] if "?" in self.path else ""
        port = int(self.server.server_address[1])
        code, obj, headers = _load_ai_api().handle(self.command, path, query, body, self.headers, port=port)
        if hasattr(obj, "iter_bytes"):
            return self._event_stream(obj)
        return self._chat_reply(code, obj, {k: v for k, v in (headers or {}).items() if k != "Cache-Control"})

    def _event_stream(self, stream):
        """Server-Sent Events straight to the socket (no Content-Length, no gzip); the turn is cancelled as soon as the
        page goes away (a write fails) and the connection closes when the turn ends."""
        self.close_connection = True
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("X-Accel-Buffering", "no")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.flush()
            for chunk in stream.iter_bytes():
                self.wfile.write(chunk)
                self.wfile.flush()
        except ABORTS + (TimeoutError, OSError):
            stream.cancel()
        finally:
            if stream.thread is not None and stream.thread.is_alive():
                stream.cancel()

    # ---- routes --------------------------------------------------------
    def do_OPTIONS(self):
        """Only a preflight from an extra origin for a read (/widgets.json, /x/*) is answered; writes stay refused."""
        self._cors_origin = None
        path = self.path.split("?", 1)[0]
        origin = self._extra_origin()
        method = (self.headers.get("Access-Control-Request-Method") or "GET").strip().upper()
        if origin and self._host_ok() and (path == "/widgets.json" or path.startswith("/x/")) and method in EXTRA_READ_METHODS:
            self._cors_origin = origin
            h = {"Access-Control-Allow-Methods": ", ".join(EXTRA_READ_METHODS), "Access-Control-Max-Age": "600"}
            # rebuilt from checked tokens, never echoed raw (a folded or control-character request header stays out)
            asked = [x.strip() for x in (self.headers.get("Access-Control-Request-Headers") or "").split(",") if x.strip()]
            if asked and all(re.fullmatch(r"[A-Za-z0-9-]+", x) for x in asked):
                h["Access-Control-Allow-Headers"] = ", ".join(asked)
            return self._send(204, b"", "text/plain; charset=utf-8", headers=h)
        self._json(405, {"detail": "not allowed"})

    def do_GET(self):
        if not self._guard():
            return None
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/chat/"):
            return self._chat(path)
        if path == "/api/keys":
            return self._keys()
        if path.startswith("/api/ai/"):
            return self._ai(path)
        if path in ("/", "/index.html"):
            return self._file(STATIC / "index.html", headers={"Content-Security-Policy": content_security_policy()})
        if path == "/api/config":
            return self._json(200, config_for(self.headers.get("Host", "")))
        if path == "/api/services":
            return self._json(200, service_status())
        if path == "/api/warm":
            return self._json(200, composite.warm_status())
        if path == "/widgets.json":
            self._cors_origin = self._extra_origin()
            return self._json(200, xwidgets.widgets())
        if path == "/api/dashboards":
            try:
                raw, etag, source = _dashboards.get()
            except FileNotFoundError:
                return self._json(503, {"detail": "The dashboards are not built yet (local/dashboards.json is missing). Start the terminal "
                                        "with Start.cmd (or start.sh), which builds them once the data backends answer.", "sections": [], "dashboards": []})
            except (OSError, ValueError):
                return self._json(503, {"detail": "The built-in dashboards (local/dashboards.json) could not be read. Restart the terminal "
                                        "to rebuild them (Start.cmd or start.sh).", "sections": [], "dashboards": []})
            return self._cached_json(raw, etag, {"X-Dashboards": source})         # built, bundled or earlier: which set this is
        if path.startswith("/x/"):
            if not self._may_read():
                return self._json(403, {"detail": "cross-origin request refused"})
            query = urllib.parse.parse_qs(self.path.split("?", 1)[1] if "?" in self.path else "", keep_blank_values=False)
            params = {k: v[-1] for k, v in query.items()}
            name = path[3:].strip("/")
            return self._admit_view(name, params)
        if path == "/api/state/snapshots" or path.startswith("/api/state/snapshots/"):
            if not self._same_origin():
                return self._json(403, {"detail": "cross-origin request refused"})
            key = path.partition("/snapshots/")[2]
            try:
                return self._json(200, _snapshot_list(key))
            except (PermissionError, TimeoutError) as e:
                return self._json(503, {**_storage_error(e), "detail": "Saved copies are in use. Wait a moment and try again.", "busy": True})
            except state_store.BAD_COPY:
                gone = not state_store.present(STATE_DIR, key.removesuffix("/work"))
                return self._json(404, {"detail": "This copy is no longer kept." if gone else "This copy is damaged.",
                                        "gone": gone})
        if path == "/api/state":
            if not self._same_origin():
                return self._json(403, {"detail": "cross-origin request refused"})
            try:
                with state_store.locked(STATE_DIR, _state_lock) as scope:
                    obj, notice = load_state()
                    if STATE_FILE.exists():
                        state_store.remember(STATE_FILE, atomic_write)
                    base = state_store.token(scope, STATE_FILE)
            except StateUnreadable as e:
                try:
                    offer = _offer_copy()
                except TimeoutError as wait:
                    return self._json(503, _storage_error(wait))
                return self._json(503, {"detail": str(e), "state_unreadable": True,
                                        "missing": state_store.missing(STATE_FILE), **offer},
                                  headers={"X-State-Base": state_store.empty(scope, STATE_FILE)})
            except OSError as e:
                problem = _storage_error(e)
                # Read a single atomic image without attempting a repair when the lock is held or read-only.
                if isinstance(e, (PermissionError, TimeoutError)):
                    try:
                        scope = state_store.identity(STATE_DIR)
                        data = state_store.read(STATE_FILE)
                        obj, _ = _parse_state(STATE_FILE, data)
                        if obj is not None and scope:
                            told = {} if problem.get("busy") else {"X-State-Notice": urllib.parse.quote(problem["detail"])}
                            return self._json(200, obj, headers={
                                "X-State-Base": state_store.revision(scope, STATE_FILE, data, obj), **told})
                    except (OSError, StateUnreadable) as unread:
                        log(f"saved work not readable without the lock: {type(unread).__name__}")
                        if isinstance(unread, TimeoutError):
                            problem = _storage_error(unread)
                return self._json(503, problem if problem.get("busy") else {**problem, "state_unreadable": True})
            raw = self._dumps_strict(obj)
            headers = {"X-State-Base": base}
            if notice:
                headers["X-State-Notice"] = urllib.parse.quote(notice)
                return self._send(200, raw, "application/json; charset=utf-8", headers=headers)
            return self._cached_json(raw, '"' + base + '"', headers=headers)
        if path == "/vendor/plotly.min.js":
            if PLOTLY_JS is None:
                return self._json(404, {"detail": "plotly not installed in this environment"})
            return self._file(PLOTLY_JS, cache="public, max-age=86400")
        if path.startswith("/static/"):
            rel = path[len("/static/"):]
            target = (STATIC / rel).resolve()
            if STATIC.resolve() in target.parents and target.is_file():
                return self._file(target)
        return self._json(404, {"detail": "not found"})

    def do_HEAD(self):
        """HEAD never runs a view (it would compute a whole answer to throw it away); other paths answer as GET."""
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/chat/"):
            if not self._guard():
                return None
            return self._chat_reply(405, {"detail": "HEAD is not supported for chat; use GET.", "code": "method_not_allowed"},
                                    headers={"Allow": "GET"})
        if path.startswith("/x/"):
            if not self._guard():
                return None
            return self._json(405, {"detail": "HEAD is not supported for views; use GET."}, headers={"Allow": "GET"})
        if path == "/api/keys" or path.startswith("/api/ai/"):
            if not self._guard():
                return None
            return self._chat_reply(405, {"detail": "HEAD is not supported here; use GET or POST.", "code": "method_not_allowed"},
                                    headers={"Allow": "GET, POST"})
        return self.do_GET()

    def _body(self, limit: int):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if length < 0 or length > limit:
            return None
        return self.rfile.read(length)

    def do_POST(self):
        if not self._guard():
            return None
        path = self.path.split("?", 1)[0]
        if path.startswith("/api/list-view/"):
            return self._list_view(path.removeprefix("/api/list-view/"))
        if path == sec_pace.LEND_PATH:
            return self._sec_turn()
        if path.startswith("/api/chat/"):
            return self._chat(path)
        if path == "/api/keys":
            return self._keys()
        if path.startswith("/api/ai/"):
            return self._ai(path)
        if path == "/api/services/stop":
            if not self._same_origin():
                return self._json(403, {"detail": "cross-origin request refused"})
            if self._body(4096) is None:
                return self._json(413, {"detail": "too large"})
            ui_port = int(getattr(self.server, "server_port", 6950) or 6950)
            log("stop requested from the terminal page")
            try:
                _spawn_stop(ui_port)        # the stop waits 1.5 s (--delayed), so this answer still goes out
            except OSError as e:
                log(f"stop could not be started: {redact(str(e))}")
                return self._json(500, {"detail": "The stop could not be started; use Stop.cmd."})
            return self._json(202, {"ok": True, "stopping": True})
        if path == "/api/services/restart":
            if not self._same_origin():
                return self._json(403, {"detail": "cross-origin request refused"})
            raw = self._body(4096)
            if raw is None:
                return self._json(413, {"detail": "too large"})
            target = "backends"
            if raw.strip():
                try:
                    j = json.loads(raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    return self._json(400, {"detail": "Invalid JSON body."})
                if not isinstance(j, dict):
                    return self._json(400, {"detail": "Request body must be a JSON object."})
                target = j.get("target", "backends")
            if target not in {"backends", "v5", "v4"}:
                return self._json(400, {"detail": "Invalid restart target."})
            if target == "v4" and not v4_active():
                return self._json(400, {"detail": "Legacy V4 backend is not active."})
            global _restart_thread
            with _restart_lock:
                worker_alive = _restart_thread is not None and _restart_thread.is_alive()
                if _restart_state["restarting"] and (worker_alive or (time.time() - _restart_state["started_at"] < 120)):
                    return self._json(202, {
                        "ok": True,
                        "already_running": True,
                        "target": _restart_state["target"],
                        "restart_seq": _restart_state["seq"],
                    })
                _restart_state["seq"] += 1
                seq = _restart_state["seq"]
                _restart_state["restarting"] = True
                _restart_state["target"] = target
                _restart_state["last_ok"] = None
                _restart_state["started_at"] = time.time()
                _restart_state["finished_at"] = 0.0
                _restart_state["error"] = ""
            reset_fn = getattr(composite, "reset_runtime_caches", None)
            if callable(reset_fn):
                reset_fn()
            ui_port = int(getattr(self.server, "server_port", 6950) or 6950)

            def _worker():
                rc = 1
                err = ""
                is_current = False
                try:
                    log(f"restarting data services (target={target})")
                    rc, err = _run_restart_command(target, ui_port)
                    if rc == 0 and callable(reset_fn):
                        reset_fn()
                except Exception as exc:  # noqa: BLE001
                    rc = 1
                    err = str(exc) or type(exc).__name__
                finally:
                    with _restart_lock:
                        if _restart_state["seq"] == seq:
                            is_current = True
                            _restart_state["restarting"] = False
                            _restart_state["last_ok"] = (rc == 0)
                            _restart_state["finished_at"] = time.time()
                            _restart_state["error"] = "" if rc == 0 else redact(err)[:240]
                if is_current:
                    if rc == 0:
                        log(f"data services restart completed (target={target})")
                        keys_mod = sys.modules.get("keys_api")
                        if keys_mod is not None:
                            keys_mod.clear_restart_needed()
                        try:
                            composite.warm(force=True)
                        except Exception:  # noqa: BLE001
                            pass
                    else:
                        log(f"data services restart failed (target={target}, rc={rc}): {redact(err)[:240]}")

            t = threading.Thread(target=_worker, daemon=True, name="service-restart")
            with _restart_lock:
                if _restart_state["seq"] == seq:
                    _restart_thread = t
            t.start()
            return self._json(202, {"ok": True, "target": target, "restart_seq": seq})
        if path != "/api/clientlog":
            return self._json(404, {"detail": "not found"})
        if not self._same_origin():
            return self._json(403, {"detail": "cross-origin request refused"})
        raw = self._body(16 * 1024)
        if raw is None:
            return self._json(413, {"detail": "too large"})
        try:
            j = json.loads(raw.decode("utf-8"))
            log(f"card error ref {str(j.get('ref'))[:12]} on {str(j.get('where'))[:200]}: {str(j.get('detail'))[:2000]}")
        except (ValueError, UnicodeDecodeError, AttributeError):
            pass
        return self._json(200, {"ok": True})

    def do_PUT(self):
        if not self._guard():
            return None
        path = self.path.split("?", 1)[0]
        if path != "/api/state":
            return self._json(404, {"detail": "not found"})
        if not self._same_origin():
            return self._json(403, {"detail": "cross-origin write refused"})
        if "json" not in (self.headers.get("Content-Type") or ""):
            return self._json(415, {"detail": "state must be sent as JSON"})
        raw = self._body(MAX_STATE_BYTES)
        if raw is None:
            return self._json(413, {"detail": "state too large"})
        def _reject_const(c: str):
            raise ValueError(f"Non-standard JSON constant {c!r}")

        try:
            obj = json.loads(raw.decode("utf-8"), parse_constant=_reject_const,
                             parse_float=lambda v: composite.finite(float(v)))
        except (ValueError, RecursionError):
            return self._json(400, {"detail": "invalid state JSON"})
        if self.headers.get("X-State-Delta") and isinstance(obj, dict):
            problem = validate_state({"_rev": obj.get("_rev", 0)})
        else:
            problem = validate_state(obj)
        if problem:
            log("refused a malformed state save")
            return self._json(400, {"detail": f"Layout not saved: {problem}."})
        try:
            code, answer, base = _save_state(obj, self.headers)
        except StateUnreadable as e:
            return self._json(503, {"detail": str(e), "state_unreadable": True})
        except (UnicodeError, ValueError):
            return self._json(400, {"detail": "Invalid saved data."})
        except OSError as e:
            return self._json(503, _storage_error(e))
        return self._json(code, answer, headers={"X-State-Base": base} if base else None)


PRUNE_INTERVAL_S = 24 * 3600


def start_prune_timer(
    interval_s: float = PRUNE_INTERVAL_S,
    stop_event: threading.Event | None = None,
    prune_fn=None,
) -> tuple[threading.Thread, threading.Event]:
    """Run local_paths.prune_local() daily in a daemon thread so long sessions keep local/cache/ bounded (audit B9)."""
    stop = stop_event or threading.Event()
    fn = prune_fn or local_paths.prune_local

    def _loop():
        while not stop.wait(interval_s):
            try:
                gone = fn()
                if gone:
                    log(f"pruned {gone} stale cache file(s)")
            except Exception:  # noqa: BLE001
                log("cache prune failed: " + redact(traceback.format_exc()))

    t = threading.Thread(target=_loop, daemon=True, name="local-cache-prune")
    t.start()
    return t, stop


class ThreadingHTTPServer(_ThreadingHTTPServer):
    def server_bind(self):
        """Without the name lookup of the standard server: nobody reads that name, and on a Mac it can take half a minute."""
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=6950)
    a = ap.parse_args()
    local_paths.ensure()
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64

        def handle_error(self, request, client_address):
            exc = sys.exc_info()[1]
            if isinstance(exc, ABORTS + (TimeoutError,)):
                return                                  # a browser that went away is not an error
            log("request failed: " + redact(traceback.format_exc()))

    httpd = Server((a.host, a.port), Handler)
    bk_desc = f"V5 :{V5_PORT}, V4 :{V4_PORT}" if v4_active() else f"V5 :{V5_PORT}"
    print(f"{PRODUCT_NAME} UI -> http://{a.host}:{a.port}  (backends: {bk_desc})")
    print(f"  dashboards saved in {STATE_FILE}")
    if PLOTLY_JS is None:
        print("  WARNING: plotly.min.js not found; charts will not render", file=sys.stderr)
    composite.warm(when_up=True)
    _, prune_stop = start_prune_timer()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        prune_stop.set()
        shutdown_chat()
        shutdown_ai()
        httpd.server_close()


if __name__ == "__main__":
    main()
