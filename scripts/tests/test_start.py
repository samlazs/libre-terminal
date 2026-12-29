"""The start: the page opens on the last good dashboards while the data service comes up (launcher.cmd_start, terminal/start_state.py, composite.warm(when_up)),
what is not ready is said, a damaged or missing file and a data service that never answers leave a usable page, and `stop ui` ends a supervisor started with
a relative path. Offline: fake services, no browser, a scratch local/ folder."""

import contextlib
import gzip
import http.client
import io
import json
import os
import re
import socket
import sys
import threading
import time
import types
import urllib.error
from pathlib import Path
from unittest.mock import patch

from _common import ROOT, check, done, make_tmp_dir

sys.path[:0] = [str(ROOT / "scripts")]
import launcher  # noqa: E402

import composite  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402
import start_state  # noqa: E402
from composite.core import http as http_core  # noqa: E402
from version import VERSION  # noqa: E402

TMP = make_tmp_dir("start-")
local_paths.ensure()
RUN = local_paths.RUN_DIR
check(str(RUN) == str(launcher.RUN), "one run folder")


# Nothing here may listen on anything but this computer's own address: Windows would ask its user to let Python on the network.
# Refused before the real listen() is reached.
_bind, _listen = socket.socket.bind, socket.socket.listen
opened = []                                 # every bind and listen of this suite, by name


def local_only(self, *a):
    if self.getsockname()[0] not in ("127.0.0.1", "::1"):
        raise AssertionError(f"FAILED: listening on {self.getsockname()[0]}")
    opened.append("listen")
    return _listen(self, *a)


def counted_bind(self, address):
    opened.append("bind")
    return _bind(self, address)


socket.socket.listen, socket.socket.bind = local_only, counted_bind


def one(name, app=None):
    return json.dumps({"dashboards": [{"id": name}], "sections": []} | ({"app": app} if app else {}))


def raised(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
    return None


# ---------------------------------------------------------------- which dashboards the page gets
seed, own = TMP / "seed.json.gz", TMP / "dashboards.json"
said = []
with patch.object(start_state, "SEED", seed):
    d = start_state.Dashboards(own, "2.0.0", said.append)
    name = lambda: json.loads(d.get()[0])["dashboards"][0]["id"]  # noqa: E731
    check(raised(d.get) == "FileNotFoundError" and start_state.dashboards_status(d, TMP)["shown"] == "missing", "no copy at all: said as missing")
    own.write_text("{broken", encoding="utf-8")
    check(raised(d.get) == "Damaged" and len(said) == 1, "a damaged file and no bundled copy: said as damaged")
    seed.write_bytes(gzip.compress(one("bundled", "2.0.0").encode()))
    check(name() == "bundled" and d.source == "bundled", "a damaged file: the copy that came with the program")
    d.get()
    check(len(said) == 1, "the damage is logged once, not at every request")
    for text in ("", "[]", '{"sections": []}', '{"dashboards": 5}', "\x00\x00"):
        own.write_text(text, encoding="utf-8")
        check(name() == "bundled", f"{text!r} is no set of dashboards")
    own.unlink()
    check(name() == "bundled", "a first start: the bundled copy")
    own.write_text(one("mine", "2.0.0"), encoding="utf-8")
    first = d.get()[1]
    check(name() == "mine" and d.source == "built", "one built here by this version comes first")
    own.write_text(one("mine again", "2.0.0"), encoding="utf-8")
    check(name() == "mine again" and d.get()[1] != first, "a new build is served at once, under another ETag")
    own.write_text(one("before the update", "1.9.0"), encoding="utf-8")
    check(name() == "bundled", "after an update: the copy of this version, not that of the version before")
    own.write_text(one("no version named"), encoding="utf-8")
    check(name() == "bundled", "nor one that names no version")
    seed.write_bytes(gzip.compress(one("bundled", "1.8.0").encode()))
    check(name() == "no version named" and d.source == "earlier", "a bundled copy of another version does not replace it")
    seed.write_bytes(b"not a gzip file")
    check(name() == "no version named", "nor a damaged one")
    seed.write_bytes(gzip.compress(one("bundled", "2.0.0").encode())[:-9])
    check(name() == "no version named", "nor one cut short")

got = json.loads(gzip.decompress(start_state.SEED.read_bytes()))
check(got["app"] == VERSION, f"the bundled dashboards are those of version {VERSION} (they say {got['app']}): with the data service running, run python scripts/build_dashboards.py --seed")
check(len(got["dashboards"]) > 20 and got["sections"] and got["layoutRev"] and got["cardReads"], "the bundled copy is a full set")
check(not any(k["set"] for k in got["status"]["keys"]) and str(Path.home()).lower().replace("\\", "/") not in json.dumps(got).lower().replace("\\\\", "/"), "and says nothing about the computer it was built on")

# ---------------------------------------------------------------- what the server answers
srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
srv.daemon_threads = True
threading.Thread(target=srv.serve_forever, daemon=True).start()


def ask(path):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=20)
    c.request("GET", path)
    r = c.getresponse()
    out = r.status, json.loads(r.read())
    c.close()
    return out


server.log = lambda _m: None
local_paths.DASHBOARDS_FILE.write_text('{"dashboards": [{"id": "x', encoding="utf-8")
st, body = ask("/api/dashboards")
check(st == 200 and body["app"] == VERSION, "a damaged dashboards.json: the page still gets a full set")
(RUN / "dashboards.json").write_text(json.dumps({"state": "waiting", "supervisor": 1}), encoding="utf-8")
(RUN / "v5.json").write_text("{}", encoding="utf-8")
with patch.object(server, "_port_open", lambda _p, timeout=0.15: False):
    st, svc = ask("/api/services")
check(svc["v5"] == {"state": "running", "reachable": False, "starting": True}, f"a data service that was just started is starting ({svc['v5']})")
check(svc["dashboards"]["state"] == "waiting" and svc["dashboards"]["shown"] == "bundled" and svc["dashboards"]["rev"], f"which dashboards are shown and that new ones are on their way ({svc['dashboards']})")
local_paths.DASHBOARDS_FILE.write_text(one("new", VERSION), encoding="utf-8")
(RUN / "dashboards.json").write_text(json.dumps({"state": "ready"}), encoding="utf-8")
now = ask("/api/services")[1]["dashboards"]
check(now["state"] == "ready" and now["shown"] == "built" and now["rev"] != svc["dashboards"]["rev"], "another rev: there is a newer set to load")
old = time.time() - 1000
os.utime(RUN / "v5.json", (old, old))
with patch.object(server, "_port_open", lambda _p, timeout=0.15: False):
    check(ask("/api/services")[1]["v5"]["starting"] is False, "one that has not answered for that long is not starting any more")

# ---------------------------------------------------------------- a card asked while the data service starts
asked = []


def nobody(req, timeout, context=None):
    asked.append(req.full_url)
    raise urllib.error.URLError(ConnectionRefusedError(10061, "refused"))


def swallows(_name, _params):               # what the price views do: the refusal becomes words about Yahoo
    try:
        composite.api(composite.V5, "equity/price/historical", symbol="AAPL")
    except composite.CompositeError:
        pass
    raise composite.CompositeError("Yahoo Finance returned no prices just now.")


def card(pid=True, fn=None, transport=nobody):
    composite.reset_outbound()
    (RUN / "v5.json").unlink(missing_ok=True)
    if pid:
        (RUN / "v5.json").write_text("{}", encoding="utf-8")
    with patch.object(composite, "_transport", transport), patch.object(http_core, "_RETRY_DELAYS", ()), \
            patch.object(server.composite, "dispatch", fn) if fn else contextlib.nullcontext():
        st, body = ask("/x/board?preset=fx")
    (RUN / "v5.json").unlink(missing_ok=True)
    return st, body["error"]


STARTING = "The data service is starting; this card keeps loading in the background."
for fn in (swallows, None):                 # None: the real view of the currencies card
    st, err = card(fn=fn)
    check(st == 504 and err["kind"] == "timeout" and err["message"] == STARTING, f"a card refused by a starting data service says so and is asked again by the page, whatever its view made of it ({st}, {err})")
st, err = card(pid=False, fn=swallows)
check(st == 502 and err["kind"] == "upstream" and err["message"] == "The data service is not running, and this card needs it.", f"one that is not running is named, not Yahoo and not a start ({st}, {err})")


# a source that does not go through the data service keeps its own error, whoever else was refused a moment ago
def direct(url, code):
    def fn(_name, _params):
        composite.fetch(url, parse="json", timeout=5)

    def answers(req, timeout, context=None):
        raise urllib.error.HTTPError(req.full_url, code, "no", {}, io.BytesIO(b""))
    return fn, answers


def also_refused(fn):
    """fn while the data service refuses another card."""
    def run(name, params):
        http_core._refused[composite.V5] = (time.monotonic(), "OpenBB V5 backend is not reachable.", time.monotonic_ns())
        return fn(name, params)
    return run


def sec_unknown(_name, _params):
    raise composite.CompositeError("The SEC knows no company ZZZZ.", kind="not_covered")


def both(_name, _params):                   # a view that uses the data service for one part and FRED for the other
    try:
        composite.api(composite.V5, "equity/price/historical", symbol="AAPL")
    except composite.CompositeError:
        pass
    composite.fetch("https://fred.stlouisfed.org/x", parse="json", timeout=5)


def half(req, timeout, context=None):
    if req.full_url.startswith(composite.V5):
        return nobody(req, timeout)
    raise urllib.error.HTTPError(req.full_url, 503, "no", {}, io.BytesIO(b""))


for pid in (True, False):
    fred, down = direct("https://fred.stlouisfed.org/x", 503)
    for name, fn, transport, want in (("FRED", also_refused(fred), down, "HTTP 503 from https://fred.stlouisfed.org/x"), ("the SEC", also_refused(sec_unknown), down, "The SEC knows no company ZZZZ."),
                                      ("FRED beside a refused part", both, half, "HTTP 503 from https://fred.stlouisfed.org/x")):
        st, err = card(pid=pid, fn=fn, transport=transport)
        check(err["message"] == want, f"{name} keeps its own error ({'starting' if pid else 'not running'}: {st}, {err['message']})")
        with patch.object(server, "backends_restarting", lambda: True):
            st, err = card(pid=pid, fn=fn, transport=transport)
        check(err["message"] == want, f"{name} keeps it during a restart too ({st}, {err['message']})")
with patch.object(server, "backends_restarting", lambda: True):
    check(card(fn=swallows)[1]["message"] == "The data service is restarting; this card retries shortly.", "a card that was refused by it says it is restarting")


def input_error(_name, _params):
    raise composite.CompositeError("No symbols given.", kind="input")


http_core._refused[composite.V5] = (time.monotonic() + 60, "x", time.monotonic_ns())
check(card(fn=input_error)[1]["kind"] == "input", "a wrong parameter stays a wrong parameter")
composite.reset_outbound()
asked.clear()
with patch.object(composite, "_transport", nobody), patch.object(http_core, "_RETRY_DELAYS", ()):
    said = [raised(lambda: composite.api(composite.V5, "a")) for _ in range(20)]
    check(len(asked) == 3 and said == ["CompositeError"] * 20, f"twenty requests to a closed port cost the three tries of one ({len(asked)})")
    http_core._refused[composite.V5] = (time.monotonic() - http_core.REFUSED_FOR_S, "x", 0)
    raised(lambda: composite.api(composite.V5, "a"))
    check(len(asked) == 6, "and it is asked again right after")
composite.reset_outbound()

srv.shutdown()

# ---------------------------------------------------------------- the warm-up waits for the data service, and counts what failed as failed
W = sys.modules["composite.warm"]
ran = []


def warming(fail=()):
    def step(name):
        def run(*_a):
            ran.append(name)
            if name in fail:
                raise composite.CompositeError("down")
        return run
    return [patch.object(W, f"_warm_{n}", step(n)) for n in ("overview_boards", "tv_chart", "market_news", "global_yields", "global_indices", "rates_extra", "geo_energy")]


def until(fn, seconds=5):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not fn():
        time.sleep(0.02)
    return fn()


@contextlib.contextmanager
def all_of(patches):
    with contextlib.ExitStack() as stack:
        for p in patches:
            stack.enter_context(p)
        yield


up = [False]
(RUN / "v5.json").write_text("{}", encoding="utf-8")
with all_of(warming(fail=("market_news",))), patch.object(W, "_v5_up", lambda: up[0]):
    W._reset_warm_state()
    W.warm(when_up=True)
    time.sleep(0.4)
    s = W.warm_status()
    check(ran == [] and s["phase"] == "landing" and s["waiting"] and s["done"] == 0 and not s["landing_ready"] and s["current"] == W.WAITING,
          f"nothing is asked of a data service that is not there yet, and the page is told what it waits for ({s['current']})")
    up[0] = True
    check(until(lambda: W.warm_status()["phase"] == "ready"), "it goes on when the service answers")
    s = W.warm_status()
    check(s["done"] == 3 and s["total"] == 4 and s["failed"] == 1 and s["landing_ready"] and not s["waiting"], f"a step that failed is not counted as ready ({s['done']} of {s['total']})")
    for what in ("gave up", "never started"):
        up[0] = False
        ran.clear()
        W._reset_warm_state()
        if what == "gave up":
            (RUN / "v5.stopped.json").write_text("{}", encoding="utf-8")
        else:
            (RUN / "v5.stopped.json").unlink()
            (RUN / "v5.json").unlink()
        with patch.object(W, "NOT_STARTED_S", 0.3):
            W.warm(when_up=True)
            check(until(lambda: W.warm_status()["phase"] == "ready", 4) and len(ran) == 8, f"a data service that {what} is not waited for")
    W._reset_warm_state()

# ---------------------------------------------------------------- the launcher: the page first
try:
    local_only(types.SimpleNamespace(getsockname=lambda: ("0.0.0.0", 1)))       # no real socket: it must never get that far
    refused = False
except AssertionError:
    refused = True
check(refused and socket.socket.listen is local_only, "this suite refuses to listen on all addresses")
free = socket.socket()
free.bind(("127.0.0.1", 0))
began = time.monotonic()
check(launcher.probe("v5", free.getsockname()[1], connect=0.3) == "down" and time.monotonic() - began < 1.0, "a closed port is found closed in well under a second")
free.close()


def start(v5_after=1.2, ui_after=0.2, running=(), build="ready", **flags):
    """cmd_start with services that answer after so many seconds; (exit code, [what happened, in order], what was printed)."""
    events, begun = [], dict.fromkeys(running, time.monotonic())
    after = {"v5": v5_after, "ui": ui_after}

    def probe(s, _port, connect=2):
        ready = s in begun and after[s] is not None and time.monotonic() - begun[s] >= (0 if s in running else after[s])
        if ready and f"{s} up" not in events:
            events.append(f"{s} up")
        return "up" if ready else "down"

    def detached(args, _p):
        what = args[1] if args[0] == "run" else args[0]
        events.append(f"start {what}")
        begun[what] = time.monotonic()
        if what == "dashboards":
            (RUN / "dashboards.json").write_text(json.dumps({"state": build, "why": "no answer", "lines": ["36 dashboards, 200 tabs"]}), encoding="utf-8")
    for f in RUN.glob("*.json"):
        f.unlink()
    out = io.StringIO()
    a = types.SimpleNamespace(**{"no_browser": False, "no_wait": False, "wait": False, "no_update": True, "with_v4": False, "skip_v4": False, "ui_port": 7950, "v5_port": 7951, "v4_port": 7952, **flags})
    with contextlib.redirect_stdout(out), patch.object(launcher, "probe", probe), patch.object(launcher, "_detached", detached), \
            patch.object(launcher, "supervisor_alive", lambda s: s in begun and after.get(s) is not None and s not in running), patch.object(launcher, "apply_keys_if_changed", lambda running: None), \
            patch.object(launcher, "prune_local", lambda: None), patch.object(launcher.webbrowser, "open", lambda _u: events.append("browser")), \
            patch.object(launcher, "rebuild_dashboards", lambda *_a, **_k: events.append("build")), patch.object(launcher, "wait_for_warm", lambda *_a, **_k: events.append("warm")), \
            patch.object(launcher, "START_TIMEOUT", 3):
        if v5_after is None:
            real = launcher._until_up
            with patch.object(launcher, "_until_up", lambda s, p, deadline, poll=2.0: real(s, p, min(deadline, time.time() + (0.8 if s == "v5" else 9)), poll)):
                rc = launcher.cmd_start(a)
        else:
            rc = launcher.cmd_start(a)
    return rc, events, out.getvalue()


rc, ev, out = start()
check(rc == 0 and ev[:3] == ["start ui", "start v5", "start dashboards"], f"both services and the build of the dashboards start together ({ev})")
check(ev.index("ui up") < ev.index("browser") < ev.index("v5 up"), "the browser opens when the page answers, before the data service does")
check("warm" not in ev and "build" not in ev and "Dashboards ready (36 dashboards" in out and "Everything is running" in out, "and the window goes on to say how the rest went")
rc, ev, out = start(v5_after=None)
check(rc == 1 and "browser" in ev and "did not start" in out and "Everything is running" not in out, "a data service that does not start: the page is open, the window says what is missing, and the start did not succeed")
rc, ev, out = start(build="failed")
check(rc == 0 and "could not rebuild (no answer); using the previous set" in out, "a build that failed is said")
rc, ev, out = start(running=("ui", "v5"))
check(rc == 0 and ev.count("browser") == 1 and not {"start ui", "start v5"} & set(ev), "what runs already is not started twice")
rc, ev, out = start(wait=True, v5_after=0.3)
check(rc == 0 and [e for e in ev if e != "start dashboards"] == ["start v5", "v5 up", "start ui", "ui up", "build", "warm", "browser"] and "start dashboards" not in ev, f"--wait: one after the other, and the browser once the first data is there ({ev})")
rc, ev, out = start(wait=True, no_wait=True, v5_after=0.3)
check("warm" not in ev and "build" in ev, "--wait --no-wait: without the first data")
rc, ev, out = start(no_browser=True)
check("browser" not in ev and rc == 0, "--no-browser")
check(launcher._forward_start_args(types.SimpleNamespace(wait=True, no_wait=True)) == ["--no-wait", "--wait"], "an update hands the options on")

# ---------------------------------------------------------------- the build in the background
P = {"ui": 7950, "v5": 7951, "v4": 7952}
job = RUN / "dashboards.json"


def build(up, result, with_v4=False):
    seen = []

    def run(_p, with_v4=None):
        seen.append(json.loads(job.read_text(encoding="utf-8")))
        return result
    with patch.object(launcher, "_until_up", lambda s, *_a, **_k: up[s]), patch.object(launcher, "_build_dashboards", run):
        rc = launcher.dashboards_when_ready(P, with_v4)
    return rc, json.loads(job.read_text(encoding="utf-8")), seen


rc, st, seen = build({"v5": True}, (["36 dashboards, 200 tabs", "x"], ""))
check(rc == 0 and st["state"] == "ready" and "supervisor" not in st and seen[0]["state"] == "building" and seen[0]["supervisor"] == os.getpid(), "waiting, building, ready; its PID is there only while it runs")
rc, st, _ = build({"v5": True}, ([], "HTTP 500"))
check(rc == 1 and st["state"] == "failed" and st["why"] == "HTTP 500", "a build that failed says why")
rc, st, seen = build({"v5": False}, ([], ""))
check(rc == 1 and st["state"] == "failed" and "did not start" in st["why"] and not seen, "no data service: no build")
rc, st, seen = build({"v5": True, "v4": False}, (["x"], ""), with_v4=True)
check(rc == 1 and not seen and "legacy" in st["why"], "the legacy service is down: a set that has its cards is not replaced by one without")

# ---------------------------------------------------------------- stop
root = str(ROOT)
f = RUN / "ui.json"
f.write_text(json.dumps({"supervisor": 111, "root": root}), encoding="utf-8")
py = '"C:\\Python\\python.exe"' if os.name == "nt" else "python3"
absolute = f'{py} "{ROOT / "scripts" / "launcher.py"}" run ui --log'
check(launcher.supervises(f, absolute) and launcher.supervises(f, f"{py} scripts\\launcher.py run ui" if os.name == "nt" else "python3 scripts/launcher.py run ui"), "a supervisor of this folder, also one started with a relative path")
check(not launcher.supervises(f, f"{py} -c pass") and not launcher.supervises(f, f"{py} {'C:/Other' if os.name == 'nt' else '/other'}/scripts/launcher.py run ui") and not launcher.supervises(f, f"{py} scripts/launcher.py status"),
      "not another program with that PID, the launcher of another folder, or one that supervises nothing")
f.write_text(json.dumps({"supervisor": 111, "root": "C:/Other"}), encoding="utf-8")
check(not launcher.supervises(f, f"{py} scripts/launcher.py run ui"), "nor a relative one of which the file names another folder")


def stop(cmdline, service="ui", said=root):
    f.write_text(json.dumps({"supervisor": 111, "root": said}), encoding="utf-8")
    killed, out = [], io.StringIO()
    with contextlib.redirect_stdout(out), patch.object(launcher, "pid_alive", lambda _p: True), patch.object(launcher, "command_lines", lambda pids: dict.fromkeys(pids, cmdline)), \
            patch.object(launcher, "kill_tree", killed.append), patch.object(launcher, "listening_pids_map", lambda _p: {}):
        launcher.cmd_stop(types.SimpleNamespace(service=service, detach=False, delayed=False, ui_port=7950, v5_port=7951, v4_port=7952))
    return killed, f.exists(), out.getvalue()


check(stop(f"{py} scripts/launcher.py run ui")[:2] == ([111], False), "stop ui ends the supervisor that would start the page again")
killed, there, out = stop(f"{py} scripts/launcher.py run ui", said="C:/Other")
check(killed == [] and there and "not stopped" in out, "one that is left running keeps its file, and it is said")
check(stop(f"{py} -c pass")[:2] == ([], False), "a PID used again by another program is left alone and its file removed")
(RUN / "keys-applied.json").write_text("{}", encoding="utf-8")
stop(absolute, "all")
check((RUN / "keys-applied.json").exists(), "stop removes its own pid files and nothing else")

# the launcher finds out about ports by connecting only: it has no bind, listen or server of its own
source = (ROOT / "scripts" / "launcher.py").read_text(encoding="utf-8")
check(not re.search(r"\.bind\(|\.listen\(|create_server|HTTPServer|socketserver", source), "the launcher never takes a port or listens on one")
before = list(opened)
for s, port in (("ui", 7950), ("v5", 7951), ("v4", 7952)):
    launcher.probe(s, port, connect=0.1)
check(opened == before, "looking at its three ports binds and listens on nothing")

done("test_start")
