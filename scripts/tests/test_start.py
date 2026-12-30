"""The start: the page opens on the last good dashboards while the data service comes up (launcher.cmd_start, terminal/start_state.py, composite.warm(when_up)),
what is not ready is said, a damaged or missing file and a data service that never answers leave a usable page, and `stop ui` ends a supervisor started with
a relative path. Offline: fake services, no browser, a scratch local/ folder."""

import contextlib
import gzip
import http.client
import http.server
import io
import json
import os
import re
import socket
import subprocess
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


def raised(fn):
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        return type(e).__name__
    return None


# ---------------------------------------------------------------- which dashboards the page gets: only a set made for exactly what is here now counts
seed, own, job = TMP / "seed.json.gz", TMP / "dashboards.json", TMP / "run" / "dashboards.json"
job.parent.mkdir()
said = []
HERE = {"app": "2.0.0", "v4": False, "keys": [], "packages": "p1"}
now = [HERE]


def dash(name, made=None, rev="1.9.2"):
    return json.dumps({"dashboards": [{"id": name}], "sections": [], "layoutRev": rev} | ({"app": made["app"], "madeFor": made} if made else {}))


def got_set(for_page=False):
    """(name, source, layoutRev the page gets) or the error."""
    try:
        out = json.loads(d.get(for_page)[0])
    except (OSError, ValueError) as e:
        return type(e).__name__, start_state.dashboards_status(d)["shown"], None
    return out["dashboards"][0]["id"], start_state.dashboards_status(d)["shown"], out["layoutRev"]


with patch.object(start_state, "SEED", seed):
    d = start_state.Dashboards(own, lambda: now[0], job.parent, said.append)
    check(got_set() == ("FileNotFoundError", "missing", None) and not d.fits(), "no copy at all: said as missing")
    own.write_text("{broken", encoding="utf-8")
    check(got_set() == ("Damaged", "missing", None) and len(said) == 1, "a damaged file and no bundled copy: said as damaged")
    seed.write_bytes(gzip.compress(dash("bundled", HERE).encode()))
    check(got_set() == ("bundled", "bundled", "") and d.fits(), "a damaged file: the copy that came with the program, without a layoutRev")
    d.get()
    check(len(said) == 1, "the damage is logged once, not at every request")
    for text in ("", "[]", '{"sections": []}', '{"dashboards": 5}', "\x00\x00"):
        own.write_text(text, encoding="utf-8")
        check(got_set()[0] == "bundled", f"{text!r} is no set of dashboards")
    own.unlink()
    check(got_set()[0] == "bundled", "a first start: the bundled copy")
    own.write_text(dash("mine", HERE), encoding="utf-8")
    first = d.get()[1]
    check(got_set() == ("mine", "built", "1.9.2"), "one built here for this comes first, and is the only one with its layoutRev")
    own.write_text(dash("mine again", HERE), encoding="utf-8")
    check(got_set()[0] == "mine again" and d.get()[1] != first, "a new build is served at once, under another ETag")
    for what, made in (("the version before", HERE | {"app": "1.9.0"}), ("the legacy service", HERE | {"v4": True}), ("another key", HERE | {"keys": ["fred_api_key"]}), ("other packages", HERE | {"packages": "p0"}), ("a release that did not say", None)):
        own.write_text(dash("other", made), encoding="utf-8")
        seed.write_bytes(gzip.compress(dash("bundled", HERE).encode()))
        check(got_set()[:2] == ("bundled", "bundled"), f"own set made for {what}: the copy that fits")
        seed.write_bytes(gzip.compress(dash("bundled", HERE | {"app": "1.8.0"}).encode()))
        check(got_set() == ("other", "earlier", "") and not d.fits(), f"and without one it is an earlier set, not one to move saved cards by ({what})")
    own.unlink()
    check(got_set() == ("FileNotFoundError", "missing", None), "a bundled copy of another version is never shown")
    seed.write_bytes(gzip.compress(dash("bundled", HERE).encode()))
    for what, made in (("the legacy service", HERE | {"v4": True}), ("a key", HERE | {"keys": ["fred_api_key"]}), ("other packages", HERE | {"packages": "p0"}), ("another version", HERE | {"app": "2.0.1"})):
        now[0] = made
        check(got_set()[:2] == ("FileNotFoundError", "missing"), f"nor is the one of this version where there is {what}")
    now[0] = HERE | {"v4": True}
    own.write_text(dash("mine", HERE | {"v4": True}, rev=""), encoding="utf-8")
    check(got_set() == ("mine", "built", ""), "with the legacy service: its own set, which has no layoutRev")
    own.write_text(dash("without", HERE), encoding="utf-8")
    check(got_set() == ("without", "earlier", ""), "one without its cards is none of this setup")
    # a finished build relaxes nothing: it says how the last build went, not what this file was made for
    job.write_text(json.dumps({"state": "ready"}), encoding="utf-8")
    check(got_set() == ("without", "earlier", ""), "also when the build of this start made it so, because that service did not come up")
    now[0] = HERE
    for what, made in (("another version", HERE | {"app": "1.9.9"}), ("the legacy service", HERE | {"v4": True}), ("other keys", HERE | {"keys": ["fmp_api_key", "polygon_api_key"]}),
                       ("other packages", HERE | {"packages": "deadbeef1234"}), ("nothing it says", None)):
        text = json.loads(dash("foreign", made)) | {"app": HERE["app"]}
        own.write_text(json.dumps(text), encoding="utf-8")
        seed.write_bytes(gzip.compress(dash("bundled", HERE | {"app": "1.8.0"}).encode()))
        check(got_set() == ("foreign", "earlier", "") and not d.fits(), f"a set made for {what}, though a finished build is noted: an earlier one, without its layoutRev")
    own.write_text(dash("without", HERE), encoding="utf-8")
    for bad in (b"not a gzip file", gzip.compress(dash("bundled", HERE).encode())[:-9]):
        now[0] = HERE | {"packages": "p2"}
        seed.write_bytes(bad)
        check(got_set()[0] == "without", "a damaged or cut-off bundled copy is not used")
    job.unlink()

    check(d.on_page is None and d.unsaved(TMP / "none.json", {"v": 4, "uidrev": "1.8"}) is None, "no page has asked this server for dashboards: one from before its start saves its own ids and uidrev together")

    # what may be saved meanwhile (the page itself is asked in test_saved_layout.py)
    state = TMP / "state-now.json"
    base = {"v": 4, "uidrev": "1.9.2", "cardview": {"d:m": {"a-1": {"flip": True}}}, "private": {"v": 1, "notes": {}}}
    state.write_text(json.dumps(base), encoding="utf-8")
    moved, notes, empty = base | {"cardview": {"d:m": {"a-2": {"flip": True}}}}, base | {"private": {"v": 1, "notes": {"AAPL": "x"}}}, base | {"dashboards": {}, "colsel": {"d:m": {}}}
    for source, on, off in (("built", (moved, notes, base | {"uidrev": "2.0"}), ()), ("earlier", (notes, empty, base), (moved, base | {"uidrev": "2.0"}, base | {"private": {"v": 1, "wlsel": {"d:m": "a"}}})),
                            ("bundled", (moved, notes, empty), (base | {"uidrev": "2.0"}, moved | {"v": 5})), ("missing", (notes,), (moved,))):
        now[0] = HERE | ({"app": "1.0"} if source == "missing" else {})
        own.unlink(missing_ok=True)
        if source in ("built", "earlier"):
            own.write_text(dash("x", HERE | ({"packages": "p9"} if source == "earlier" else {})), encoding="utf-8")
        seed.write_bytes(b"" if source == "earlier" else gzip.compress(dash("bundled", HERE).encode()))
        check(got_set(for_page=True)[1] == source, source)
        check([bool(d.unsaved(state, s)) for s in (*on, *off)] == [False] * len(on) + [True] * len(off), f"{source} on screen: what is saved and what is refused ({[d.unsaved(state, s) for s in (*on, *off)]})")
        state.write_text(json.dumps({k: v for k, v in base.items() if k != "uidrev"}), encoding="utf-8")
        check(bool(d.unsaved(state, {k: v for k, v in moved.items() if k != "uidrev"})) == (source != "built"), f"{source}: a layout that was never stamped waits for the set built here")
        state.write_text(json.dumps(base), encoding="utf-8")
    own.write_text(dash("x", HERE | {"packages": "p9"}), encoding="utf-8")
    seed.write_bytes(b"")
    now[0] = HERE
    d.get(for_page=True)
    own.write_text(dash("another", HERE), encoding="utf-8")
    check(start_state.dashboards_status(d)["shown"] == "built" and d.unsaved(state, moved), "the new set is there, but the page still shows the earlier one: not until it is loaded again")
    d.get(for_page=True)
    check(d.unsaved(state, moved) is None, "loaded again: saved")
    check(len(max((d.unsaved(state, moved) or "" for d.on_page in ("earlier", "bundled", "missing")), key=len)) <= 100, "the page shows 120 characters of it")

got = json.loads(gzip.decompress(start_state.SEED.read_bytes()))
check(got["madeFor"] == start_state.made_for(VERSION, False, []), "the bundled dashboards are made for the packages installed here, no keys and no legacy service: a first start opens on them")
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
os.environ["TERMINAL_WITH_V4"] = "0"
start_state.keys_set = lambda: set()            # whatever keys this computer has
local_paths.DASHBOARDS_FILE.write_text('{"dashboards": [{"id": "x', encoding="utf-8")
st, body = ask("/api/dashboards")
check(st == 200 and body["app"] == VERSION, "a damaged dashboards.json: the page still gets a full set")
(RUN / "dashboards.json").write_text(json.dumps({"state": "waiting", "supervisor": 1}), encoding="utf-8")
(RUN / "v5.json").write_text("{}", encoding="utf-8")
with patch.object(server, "_port_open", lambda _p, timeout=0.15: False):
    st, svc = ask("/api/services")
check(svc["v5"] == {"state": "running", "reachable": False, "starting": True, "port": int(server.V5_PORT)}, f"a data service that was just started is starting ({svc['v5']})")
check(svc["dashboards"]["state"] == "waiting" and svc["dashboards"]["shown"] == "bundled" and svc["dashboards"]["rev"], f"which dashboards are shown and that new ones are on their way ({svc['dashboards']})")
local_paths.DASHBOARDS_FILE.write_text(dash("new", start_state.made_for(VERSION, False, [])), encoding="utf-8")
(RUN / "dashboards.json").write_text(json.dumps({"state": "ready"}), encoding="utf-8")
now = ask("/api/services")[1]["dashboards"]
check(now["state"] == "ready" and now["shown"] == "built" and now["rev"] != svc["dashboards"]["rev"], "another rev: there is a newer set to load")
with patch.object(server, "_port_open", lambda _p, timeout=0.15: False), patch.object(server.time, "time", lambda real=time.time: real() + 3600):
    check(ask("/api/services")[1]["v5"]["starting"] is True, "nor does it stop starting because the clock of the computer was set forward")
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
        pass  # lt-allow: the view under test hides the refusal on purpose; the checks below read what the card then says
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
        pass  # lt-allow: the view under test hides the refusal on purpose; the checks below read what the card then says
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

# ---------------------------------------------------------------- another program has the port of the data service (launcher.port_taken wrote it down)
(RUN / "v5.json").unlink(missing_ok=True)
taken = {"why": "port 6900 is used by another program", "port": 6900, "command": "Start.cmd --v5-port 7000"}
(RUN / "v5.stopped.json").write_text(json.dumps(taken), encoding="utf-8")
try:
    svc = server.service_status()["v5"]
    check(svc == {"state": "blocked", **taken, "port": int(server.V5_PORT)}, f"/api/services names the cause and the remedy ({svc})")
    b = next(b for b in server.config_for("127.0.0.1:6950")["backends"] if b["id"] == "v5")
    check(b["service"] == "blocked" and b["blocked"]["command"] == taken["command"], f"and the page has it from its first look on ({b})")
    asked.clear()
    code, err = card(pid=False, fn=swallows)
    check(code == 502 and err["message"] == "The data service is not running, and this card needs it." and not asked, f"a card says that the data service is not running, and the other program is asked nothing ({code}, {err})")
    (RUN / "v5.stopped.json").write_text(json.dumps({"why": "5 crashes", "code": 1}), encoding="utf-8")
    check(server.service_status()["v5"]["state"] == "stopped" and "service" not in next(b for b in server.config_for("127.0.0.1:6950")["backends"] if b["id"] == "v5"), "one that gave up is stopped, not blocked")
finally:
    (RUN / "v5.stopped.json").unlink()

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


# "the data service is up" is its own answer (scripts/run_backend.py install_guard; test_backend_wrapper asks the real one), not that of whatever has the port
class Other(http.server.BaseHTTPRequestHandler):
    says = (404, b"{}")

    def log_message(self, *a):
        return None

    def do_GET(self):
        self.send_response(self.says[0])
        self.send_header("Content-Length", str(len(self.says[1])))
        self.end_headers()
        self.wfile.write(self.says[1])


other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)
other.daemon_threads = True
threading.Thread(target=other.serve_forever, daemon=True).start()
port = other.server_address[1]
(RUN / "v5.json").write_text("{}", encoding="utf-8")
with patch.object(server, "V5_PORT", port), patch.object(composite, "V5", f"http://127.0.0.1:{port}/api/v1"):
    for says, there in (((404, b"{}"), False), ((200, b"<html>hello</html>"), False), ((200, b"[]"), False), ((200, b'{"service": "v4"}'), False), ((200, b'{"service": "v5"}'), True)):
        Other.says = says
        seen = launcher.probe("v5", port), sys.modules["composite.warm"]._v5_up(), server.service_status()["v5"]["reachable"]
        check(seen == ("up" if there else "busy", there, there), f"a program that answers {says}: {'the data service' if there else 'not the data service'} ({seen})")
other.shutdown()
other.server_close()

# the waiting loops of the launcher go by a clock that nobody sets: an hour's jump ends none of them, forward or back
steps = [0]


def jumping():
    steps[0] += 1
    return 1e9 + (steps[0] % 2) * 3600


with patch.object(launcher.time, "time", jumping):
    after = time.monotonic() + 0.6
    with patch.object(launcher, "probe", lambda *_a, **_k: "up" if time.monotonic() > after else "down"), patch.object(launcher, "supervisor_alive", lambda _s: True):
        check(launcher._until_up("v5", {"v5": 1}, launcher.time.monotonic() + 20, poll=0.1), "a service that comes up is waited for")
    (RUN / "dashboards.json").write_text(json.dumps({"state": "building"}), encoding="utf-8")
    threading.Timer(0.6, lambda: launcher._write_atomic(RUN / "dashboards.json", json.dumps({"state": "ready", "lines": ["36 dashboards"]}))).start()
    with contextlib.redirect_stdout(io.StringIO()) as heard:
        launcher._report_dashboards(20)
    check("Dashboards ready (36 dashboards)" in heard.getvalue(), f"and so is the build ({heard.getvalue().strip()})")
loops = [n for n, line in enumerate((ROOT / "scripts" / "launcher.py").read_text(encoding="utf-8").splitlines(), 1) if "time.time()" in line and '"at": time.time()' not in line]
check(not loops, f"no other loop of the launcher waits by the clock of the computer (lines {loops})")

P7 = {"ui": 7950, "v5": 7951, "v4": 7952}


def start(v5_after=1.2, ui_after=0.2, running=(), build="ready", fits=True, busy=(), **flags):
    """cmd_start with services that answer after so many seconds; (exit code, [what happened, in order], what was printed)."""
    events, begun = [], dict.fromkeys(running, time.monotonic())
    after = {"v5": v5_after, "ui": ui_after}

    def probe(s, _port, connect=2):
        if s in busy:
            return "busy"
        ready = s in begun and after[s] is not None and time.monotonic() - begun[s] >= (0 if s in running else after[s])
        if ready and f"{s} up" not in events:
            events.append(f"{s} up")
        return "up" if ready else "down"

    def detached(args, _p):
        what = args[1] if args[0] == "run" else args[0]
        events.append(f"start {what}")
        begun[what] = time.monotonic()
        if what != "dashboards":
            (RUN / f"{what}.json").write_text("{}", encoding="utf-8")
        else:
            (RUN / "dashboards.json").write_text(json.dumps({"state": build, "why": "no answer", "lines": ["36 dashboards, 200 tabs"]}), encoding="utf-8")
    for f in RUN.glob("*.json"):
        f.unlink()
    out = io.StringIO()
    a = types.SimpleNamespace(**{"no_browser": False, "no_wait": False, "wait": False, "no_update": True, "with_v4": False, "skip_v4": False, "ui_port": 7950, "v5_port": 7951, "v4_port": 7952, **flags})
    with contextlib.redirect_stdout(out), patch.object(launcher, "probe", probe), patch.object(launcher, "_detached", detached), \
            patch.object(launcher, "supervisor_alive", lambda s: s in begun and after.get(s) is not None and s not in running), patch.object(launcher, "apply_keys_if_changed", lambda running: None), \
            patch.object(launcher, "prune_local", lambda: None), patch.object(launcher.webbrowser, "open", lambda _u: events.append("browser")), \
            patch.object(launcher, "rebuild_dashboards", lambda *_a, **_k: events.append("build")), patch.object(launcher, "wait_for_warm", lambda *_a, **_k: events.append("warm")), \
            patch.object(launcher.start_state.Dashboards, "fits", lambda _d: fits), patch.object(launcher, "START_TIMEOUT", 3):
        if v5_after is None:
            real = launcher._until_up
            with patch.object(launcher, "_until_up", lambda s, p, deadline, poll=2.0, going=None: real(s, p, min(deadline, time.monotonic() + (0.8 if s == "v5" else 9)), poll, going)):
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
rc, ev, out = start(fits=False)
check(rc == 0 and ev.index("v5 up") < ev.index("browser") == len(ev) - 1 and "dashboards are built for this version" in out, f"without a set for this version, its keys and services the page opens on the one just built, not on another ({ev})")
rc, ev, out = start(fits=False, build="failed")
check("browser" in ev and "could not rebuild" in out, "and if that fails it opens all the same")
rc, ev, out = start(fits=False, v5_after=None)
check(rc == 1 and "browser" in ev, "also when the data service does not start")
for waits in (False, True):
    rc, ev, out = start(busy=("ui",), wait=waits)
    check(rc == 1 and ev == [] and "used by another program" in out, f"another program on the port of the page: said, and no data service is left running for a page that cannot open (--wait {waits}: {ev})")
rc, ev, out = start(wait=True, v5_after=0.3)
check(rc == 0 and [e for e in ev if e != "start dashboards"] == ["start v5", "v5 up", "start ui", "ui up", "build", "warm", "browser"] and "start dashboards" not in ev, f"--wait: one after the other, and the browser once the first data is there ({ev})")
rc, ev, out = start(wait=True, no_wait=True, v5_after=0.3)
check("warm" not in ev and "build" in ev, "--wait --no-wait: without the first data")
rc, ev, out = start(no_browser=True)
check("browser" not in ev and rc == 0, "--no-browser")
check(launcher._forward_start_args(types.SimpleNamespace(wait=True, no_wait=True)) == ["--no-wait", "--wait"], "an update hands the options on")

# ---------------------------------------------------------------- one start or stop at a time, one supervisor per service
def child(code, *args):
    """A Python process of this folder, up to its first line."""
    p = subprocess.Popen([sys.executable, "-c", code, *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=dict(os.environ, TERMINAL_LOCAL_DIR=str(local_paths.LOCAL), PYTHONPATH=os.pathsep.join([str(ROOT / "scripts"), str(ROOT / "terminal")])))
    return p, p.stdout.readline().strip()


def ended(p):
    """Kill it with what it started: a virtual environment's python.exe is a starter of the real one."""
    launcher.kill_tree(p.pid)
    p.wait(10)


HOLDS = "import launcher, sys, time; f = launcher.hold(sys.argv[1]); print(bool(f), flush=True); time.sleep(60)"
other, first = child(HOLDS, "start")
try:
    check(first == "True" and launcher.hold("start") is None and launcher.hold("something else") is not None, "a lock of another process is seen, and it is that one only")
    for running, want in ((("ui",), (0, ["ui up", "browser"])), ((), (1, []))):
        began = time.monotonic()
        with patch.object(launcher, "START_WAIT_S", 0.4):
            rc, ev, out = start(running=running)
        check((rc, ev) == want and time.monotonic() - began < 3 and "in another window" in out, f"a start while another holds the lock waits briefly, starts nothing, and opens the page if it is there ({rc}, {ev})")
finally:
    ended(other)
lock = launcher.hold("start", wait=5)
check(lock is not None, "the lock went with the process that held it, though it was killed")
lock.close()

with socket.socket() as s:
    s.bind(("127.0.0.1", 0))
    page_port = s.getsockname()[1]
RUNS = [sys.executable, str(ROOT / "scripts" / "launcher.py"), "run", "ui", "--log", "--ui-port", str(page_port), "--v5-port", "7951", "--v4-port", "7952"]
env = dict(os.environ, TERMINAL_LOCAL_DIR=str(local_paths.LOCAL))
[f.unlink() for f in RUN.glob("*.json")]
sups = [subprocess.Popen(RUNS, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env) for _ in range(2)]
answers = lambda: launcher.probe("ui", page_port, connect=0.3) == "up"  # noqa: E731
try:
    end = time.monotonic() + 30
    while time.monotonic() < end and not (answers() and any(p.poll() is not None for p in sups)):
        time.sleep(0.2)
    check(answers() and sorted(p.poll() is None for p in sups) == [False, True], "two supervisors of the page at once: one runs it, the other ends")
    with contextlib.redirect_stdout(io.StringIO()):
        launcher.cmd_stop(types.SimpleNamespace(service="ui", detach=False, delayed=False, ui_port=page_port, v5_port=7951, v4_port=7952))
    end = time.monotonic() + 4                      # a supervisor nobody knows of starts its service again after two seconds
    seen = [answers()]
    while time.monotonic() < end and not seen[-1]:
        time.sleep(0.4)
        seen.append(answers())
    check(not any(seen) and all(p.poll() is not None for p in sups), f"`stop` ends it for good ({seen})")
finally:
    [ended(p) for p in sups if p.poll() is None]

began = time.monotonic()
for wait, name in ((lambda: launcher._until_up("v5", P7, time.monotonic() + 60, poll=0.1), "v5"), (lambda: launcher._report_dashboards(60), "dashboards")):
    pid = RUN / f"{name}.json"
    pid.write_text(json.dumps({"state": "waiting", "supervisor": 0}), encoding="utf-8")
    threading.Timer(0.6, pid.unlink).start()
    with patch.object(launcher, "probe", lambda *_a, **_k: "down"), contextlib.redirect_stdout(io.StringIO()):
        check(not wait(), f"{name}: stopped meanwhile")
check(time.monotonic() - began < 6, f"a start whose services are stopped meanwhile ends at once ({time.monotonic() - began:.1f} s)")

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
