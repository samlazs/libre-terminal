"""Start and Stop as the processes they are: the launcher, its supervisors, a page server and a data service of a scratch folder (stand-ins that answer after a
moment, on 127.0.0.1), and a browser that is only written down. What a window says and what it opens has to be true: nothing is opened after Stop, two starts
open one window, and a port another program has is said with what to do about it."""

import concurrent.futures
import http.server
import json
import os
import socket
import subprocess
import sys
import textwrap
import threading
import time

import _common
from _common import ROOT, done, make_tmp_dir

import launcher

counting = threading.Lock()


def check(cond, what):
    with counting:                      # the scenarios run side by side
        _common.check(cond, what)


TMP = make_tmp_dir("start-stop-")
SERVICE = TMP / "service.py"
SERVICE.write_text(textwrap.dedent('''\
    import http.server, json, sys, time
    name, port, after = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
    SAYS = {"/api/config": {"backends": []}, "/_terminal/service": {"service": name}, "/api/warm": {"landing_ready": True}}
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            return None
        def do_GET(self):
            body = json.dumps(SAYS.get(self.path, {})).encode()
            self.send_response(200 if self.path in SAYS else 404)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
    time.sleep(after)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
    '''), encoding="utf-8")
# the real launcher with other services, a build that takes as long as it is told, and a browser that is a line in a file
WRAPPED = TMP / "launcher.py"
WRAPPED.write_text(textwrap.dedent(f'''\
    import os, sys, time
    from pathlib import Path
    sys.path[:0] = [{str(ROOT / "scripts")!r}, {str(ROOT / "terminal")!r}]
    import launcher
    here = Path(__file__).resolve()
    launcher.THIS = here
    launcher.PAGE_BACK_S, launcher.OPENED_S, launcher.START_WAIT_S = 1.0, 2.0, 45.0     # a loaded machine needs more than 10 s for a first page
    launcher.venv_python = lambda _env: Path(sys.executable)
    launcher.prune_local = lambda: None
    launcher.ours = lambda cmdline, root=None: here.parent.name in cmdline
    launcher.child_cmd = lambda name, p: [sys.executable, str(here.parent / "service.py"), name, str(p[name]), os.environ["T_" + name.upper()]]
    launcher.start_state.Dashboards.fits = lambda _self: os.environ["T_FITS"] == "1"
    def build(_p, with_v4=None):
        time.sleep(float(os.environ["T_BUILD"]))
        return ["36 dashboards, 200 tabs"], ""
    launcher._build_dashboards = build
    def opened(url):
        with open(os.environ["T_OPENED"], "a", encoding="utf-8") as f:
            f.write(url + "\\n")
    launcher.webbrowser.open = opened
    sys.exit(launcher.main())
    '''), encoding="utf-8")


def closed_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class App:
    """One folder of the terminal. fits: is there a set of dashboards to open on; ui, v5, build: seconds until each is there."""

    def __init__(self, name, fits=True, ui=0.2, v5=1.5, build=0.2, ports=None):
        self.local = TMP / name
        (self.local / "run").mkdir(parents=True)
        self.p = dict(zip(("ui", "v5", "v4"), ports or (closed_port(), closed_port(), closed_port())))
        self.file, self.procs = self.local / "opened.txt", []
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("TERMINAL_")}
        self.env.update(TERMINAL_LOCAL_DIR=str(self.local), PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1", T_OPENED=str(self.file),
                        T_FITS="1" if fits else "0", T_UI=str(ui), T_V5=str(v5), T_V4="0", T_BUILD=str(build))

    def run(self, *args, **ports):
        p = {**self.p, **ports}
        self.procs.append(subprocess.Popen([sys.executable, str(WRAPPED), *args, *(x for k in p for x in (f"--{k}-port", str(p[k])))], env=self.env, cwd=ROOT,
                                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8"))
        return self.procs[-1]

    def start(self, *args, **ports):
        return self.run("start", "--no-update", *args, **ports)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.p['ui']}"

    def opened(self):
        return self.file.read_text(encoding="utf-8").splitlines() if self.file.exists() else []

    def job(self):
        try:
            return json.loads((self.local / "run" / "dashboards.json").read_text(encoding="utf-8")).get("state")
        except (OSError, ValueError):
            return None  # lt-allow: not written yet, or this moment: until() looks again

    def stop_says(self):
        try:
            return (self.local / "run" / "stop.txt").read_text(encoding="utf-8")
        except OSError:
            return ""

    def up(self, name="ui"):
        return launcher.probe(name, self.p[name], connect=0.3) == "up"

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        out(self.run("stop"))
        for p in self.procs:
            if p.poll() is None:
                launcher.kill_tree(p.pid)


def out(p, timeout=60):
    """(exit code, what its window says) once it has ended."""
    text = p.communicate(timeout=timeout)[0]
    return p.returncode, text


def until(fn, what, seconds=75):
    end = time.monotonic() + seconds
    while not (there := fn()) and time.monotonic() < end:
        time.sleep(0.02)
    check(there, f"in time: {what}")


# ---------------------------------------------------------------- Stop ends a start that is still waiting
def stopped_while_waiting(name, how, ready):
    with App(name, fits=False, **how) as a:                     # a new key: the browser waits for the build
        first = a.start()
        until(lambda: ready(a), name)
        rc, said = out(a.run("stop"))
        stopped = time.monotonic()
        code, text = out(first)
        took = time.monotonic() - stopped
        check(rc == 0 and "is stopped" in said and not a.up() and not a.up("v5"), f"{name}: Stop stops it")
        check(a.opened() == [] and "is open" not in text, f"{name}: nothing is opened, and nothing is said to be open ({a.opened()}, {text})")
        check(text.count("Stopped") == 1 and "did not start" not in text and "dashboards:" not in text and text.strip().splitlines()[-1].startswith("Stopped"), f"{name}: it says so once, and nothing else ({text})")
        check(took < 3 and code == launcher.STOPPED_CODE, f"{name}: the start ends at once ({took:.1f} s, exit code {code})")


def stopped_after_opening():
    with App("stop-open", v5=60) as a:                              # the page is open already, the data service is on its way
        first = a.start()
        until(a.opened, "the page opens")
        out(a.run("stop"))
        code, text = out(first, 10)
        check(a.opened() == [a.url] and text.count("Stopped") == 1 and "did not start" not in text and "Everything is running" not in text, f"stopped after the page opened: said once, no fault made of it ({text})")


def stopped_with_wait():
    with App("stop-wait", fits=False, v5=60) as a:
        first = a.start("--wait")
        until((a.local / "run" / "v5.json").exists, "the data service is started")
        out(a.run("stop"))
        code, text = out(first, 10)
        check(a.opened() == [] and text.count("Stopped") == 1 and "did not start" not in text and code == launcher.STOPPED_CODE, f"--wait: the same ({text})")


def page_gone():
    with App("page-gone", fits=False, v5=0.2, build=4) as a:        # the page server is killed without a Stop
        first = a.start()
        until(lambda: a.job() == "building", "the build runs")
        launcher.kill_tree(json.loads((a.local / "run" / "ui.json").read_text(encoding="utf-8"))["supervisor"])
        code, text = out(first)
        check(a.opened() == [] and "is open" not in text and "does not answer" in text and "Everything is running" not in text and code == 1, f"a page that does not answer is not opened ({code}, {text})")


def start_during_stop():
    with App("during", v5=0.2) as a:
        check(out(a.start("--no-browser"))[0] == 0 and a.up() and a.up("v5"), "it runs")
        ending = a.run("stop")
        until(lambda: "stopping" in a.stop_says(), "Stop is at work", 10)
        code, text = out(a.start())
        check(out(ending)[0] == 0 and code == 0 and a.up() and a.up("v5") and a.opened() == [a.url] and "Everything is running" in text and "Stopped" not in text, f"a start during Stop waits for it and starts anew ({code}, {text})")


def start_stop_start():
    with App("again", fits=False, v5=2.5) as a:                     # start, Stop, start
        first = a.start()
        until(a.up, "the page of the first start")
        ending = a.run("stop")
        until(a.stop_says, "Stop was asked", 10)
        second = a.start()
        code, text = out(first)
        code2, text2 = out(second)
        out(ending)
        check(code == launcher.STOPPED_CODE and text.count("Stopped") == 1 and "is open" not in text, f"the first start is over ({text})")
        check(code2 == 0 and a.up() and a.opened() == [a.url] and "Everything is running" in text2, f"the second one opens the page, once ({a.opened()}, {text2})")


# ---------------------------------------------------------------- two starts, one window
def two_starts(fits):
    with App(f"two-{fits}", fits=fits) as a:
        first = a.start()
        time.sleep(0.2)
        code2, text2 = out(a.start())
        code, text = out(first)
        check(a.opened() == [a.url] and code == 0 and "Everything is running" in text, f"two starts open one window (a set to open on: {fits}, {a.opened()})")
        check(code2 == 0 and "already starting" in text2 and a.url in text2 and "is open" not in text2, f"the second says that it is starting, and where ({text2})")
        code3, text3 = out(a.start())
        check(code3 == 0 and a.opened() == [a.url] * 2 and "is open" in text3, f"a start later on opens a window again ({a.opened()}, {text3})")


def start_beside_a_waiting_one():
    with App("later", v5=12) as a:                               # the page is open, its data service needs a while
        first = a.start()
        until(a.opened, "the page opens")
        time.sleep(2.3)
        second = a.start()
        until(lambda: len(a.opened()) == 2, "a start after that opens a window, though the first still waits")
        check(first.poll() is None, "the first start is still waiting")
        (code, text), (code2, text2) = out(first), out(second)
        check(code == code2 == 0 and "Everything is running" in text and "Everything is running" in text2 and a.opened() == [a.url] * 2, f"both end well ({text2})")


def start_behind_one_without_browser():
    with App("quiet", v5=0.2) as a:
        first = a.start("--no-browser")
        time.sleep(0.2)
        code, text = out(a.start())
        check(out(first)[0] == 0 and code == 0 and a.opened() == [a.url] and "already starting" not in text, f"a start that opens no browser keeps no other from it ({a.opened()}, {text})")


# ---------------------------------------------------------------- another program has a port
class Other(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        return None

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Length", "5")
        self.end_headers()
        self.wfile.write(b"hello")


def other_program():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


COMING = ("is starting", "fill in", "opens then", "Starting the data")


def data_port_taken(fits, *flags):
    srv = other_program()
    port = srv.server_address[1]
    with App(f"v5-taken-{fits}-{len(flags)}", fits=fits, v5=0.2, ports=(closed_port(), port, closed_port())) as a:
        code, text = out(a.start(*flags))
        check(code == 1 and a.up() and a.opened() == [a.url] and text.count(f"Port {port} is used by another program") == 1, f"the page opens, and the port is said once ({text})")
        check(not any(w in text for w in COMING) and "Everything is running" not in text and "Last lines" not in text and "stay empty" in text, f"nothing says that data is coming ({text})")
        said = json.loads((a.local / "run" / "v5.stopped.json").read_text(encoding="utf-8"))
        check(said["port"] == port and str(port) in said["why"] and said["command"] in text and "--v5-port" in said["command"], f"the page gets the same cause and remedy ({said})")
        old = json.loads((a.local / "run" / "ui.json").read_text(encoding="utf-8"))
        new = int(said["command"].split("--v5-port ")[1])
        code, text = out(a.start(v5=new))                       # what it told to do
        now = json.loads((a.local / "run" / "ui.json").read_text(encoding="utf-8"))
        a.p["v5"] = new
        check(code == 0 and a.up() and a.up("v5") and "Everything is running" in text and not (a.local / "run" / "v5.stopped.json").exists(), f"the remedy works, and the note is gone ({text})")
        check(now["backends"][0] == new and now["supervisor"] != old["supervisor"], f"the page server started again: it knows the new port ({old}, {now})")
    srv.shutdown()


def both_ports_taken():
    one, two = other_program(), other_program()
    p = one.server_address[1], two.server_address[1]
    with App("both-taken", ports=(*p, closed_port())) as a:
        code, text = out(a.start())
        command = next(line.strip() for line in text.splitlines() if "--ui-port" in line and "start" in line.lower())
        check(code == 1 and a.opened() == [] and all(text.count(f"Port {n} is used by another program") == 1 for n in p) and not any(w in text for w in COMING) and "is open" not in text, f"both are said once, nothing is opened or promised ({text})")
        check("--v5-port" in command and not any((a.local / "run" / f"{s}.json").exists() for s in ("ui", "v5", "v5.stopped", "dashboards")), f"one command for both, and nothing was started ({command})")
        words = command.split()
        a.p["ui"], a.p["v5"] = (int(words[words.index(f"--{s}-port") + 1]) for s in ("ui", "v5"))
        code, text = out(a.start())
        check(code == 0 and a.opened() == [a.url] and "Everything is running" in text, f"which works ({text})")
    one.shutdown(), two.shutdown()


SCENARIOS = [
    (stopped_while_waiting, "stop-v5", {"v5": 60}, lambda a: a.up()),
    (stopped_while_waiting, "stop-build", {"v5": 0.2, "build": 60}, lambda a: a.job() == "building"),
    (stopped_after_opening,), (stopped_with_wait,), (page_gone,), (start_during_stop,), (start_stop_start,),
    (two_starts, True), (two_starts, False), (start_beside_a_waiting_one,), (start_behind_one_without_browser,),
    (data_port_taken, True), (data_port_taken, False), (data_port_taken, True, "--wait"), (both_ports_taken,),
]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:         # each in a folder and on ports of its own
    for f in [ex.submit(*s) for s in SCENARIOS]:
        f.result()

done("test_start_stop")
