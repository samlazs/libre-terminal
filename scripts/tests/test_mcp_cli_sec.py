"""One SEC limit for everybody (terminal/sec_pace.py): the page server, the data service and two other AI apps run here for real, as
processes of their own, against a server on this computer that stands for the SEC and notes when each request arrives. The apps have no
share: each request borrows a turn from the page server, after everything the terminal asks for itself. Then the parts one by one."""

import concurrent.futures
import contextlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
DOCS = 5                                                # documents of one search


def to_here():
    """Every name leads to this computer: nothing here reaches the real SEC."""
    real = socket.getaddrinfo
    socket.getaddrinfo = lambda _host, *a, **kw: real("127.0.0.1", *a, **kw)


def obey(ask, moment=lambda: None):
    """Commands of the test, a line each: "busy <seconds>" asks from twelve threads for so long; "ask" once, with 3 s to wait, at the
    moment given. Says what came of it."""
    print("ready", flush=True)
    for line in sys.stdin:
        what, _, seconds = line.strip().partition(" ")
        began = time.monotonic()
        if what == "busy":
            def work(end=began + float(seconds)):
                while time.monotonic() < end:
                    with contextlib.suppress(Exception):        # only the times of the requests matter here
                        ask(20)
            ts = [threading.Thread(target=work) for _ in range(12)]
            [t.start() for t in ts]
            [t.join() for t in ts]
            print("done", flush=True)
        else:
            try:
                moment()
                began = time.monotonic()
                ask(3)
                print(f"{time.monotonic() - began:.3f}", flush=True)
            except Exception as e:  # noqa: BLE001
                print(f"99 {type(e).__name__}: {e}", flush=True)


def page_server(sec, ui):
    import composite as C
    C.warm = lambda *a, **k: None
    import server
    C._ssl_context = lambda: None
    httpd = server.ThreadingHTTPServer(("127.0.0.1", ui), server.Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    obey(lambda wait: C.fetch(f"http://www.sec.gov:{sec}/p", timeout=wait))


def data_service(sec):
    """Ten requests of other apps come here at once, again and again; "ask" and "busy" are the page's own."""
    spec = importlib.util.spec_from_file_location("rb", ROOT / "scripts" / "run_backend.py")
    rb = importlib.util.module_from_spec(spec)
    sys.argv = ["run_backend.py", "v5"]
    spec.loader.exec_module(rb)
    rb.install_sec_pace([])
    from openbb_sec.utils import ratelimit

    came = threading.Event()
    together = threading.Barrier(10, action=came.set)

    def others():
        rb.CALLER_POOL.set("outside")
        while True:
            together.wait()
            with contextlib.suppress(Exception):
                ratelimit.sec_make_request(f"http://www.sec.gov:{sec}/o", timeout=20)
    for _ in range(10):
        threading.Thread(target=others, daemon=True).start()

    def right_after_them():
        came.clear()
        came.wait(10)
        time.sleep(0.1)
    obey(lambda wait: ratelimit.sec_make_request(f"http://www.sec.gov:{sec}/v", timeout=wait), right_after_them)


def other_app(sec, ui):
    """terminal/mcp_server.py as an AI app starts it; only the SEC's addresses are ours."""
    import mcp_server as M
    M.claim_stdio()
    sys.modules["__main__"].__dict__.pop("mcp_server", None)
    from ai import tools
    from composite.equity import sec_events
    sec_events.EFTS, sec_events.ARCHIVES, sec_events.cik_for = f"http://efts.sec.gov:{sec}/i", f"http://www.sec.gov:{sec}/d", lambda _s: "0000000001"
    tools._sec_ok = lambda _url: True
    M.serve_stdio(ui)


if len(sys.argv) > 2:
    to_here()
    sys.path[:0] = [str(ROOT / "terminal")]
    role, *ports = sys.argv[1:]
    {"page": page_server, "v5": data_service, "app": other_app}[role](*map(int, ports))
    sys.exit(0)  # lt-allow: this is one of the processes the test starts; the checks run in the one that started it

from _common import TMP_LOCAL, check, done  # noqa: E402
from _mcp import Client, until  # noqa: E402

import sec_pace  # noqa: E402

came = []                                               # (when, first letter of the address): p page, v data service, o other apps there, i and d apps themselves


class Sec(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *a):
        return None

    def do_GET(self):
        came.append((time.monotonic(), self.path[1]))   # its first line has just arrived
        hits = [{"_id": f"0000000001-26-{n:06d}:a.htm", "_source": {"adsh": f"0000000001-26-{n:06d}", "form": "10-K", "file_date": "2026-02-01", "ciks": ["0000000001"]}}
                for n in range(DOCS)]
        body = json.dumps({"hits": {"total": {"value": DOCS}, "hits": hits}}).encode() if self.path[1] == "i" else b"<p>New tariffs.</p>"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Srv(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64

    def handle_error(self, *a):
        return None                                     # a program that is ended in the middle of a request


def most(times, within=1.0):
    times = sorted(times)
    return max((sum(1 for t in times if a <= t < a + within) for a in times), default=0)


def between(a, b, ways="pvoid"):
    return [t for t, way in list(came) if a <= t <= b and way in ways]


srv = Srv(("127.0.0.1", 0), Sec)
threading.Thread(target=srv.serve_forever, daemon=True).start()
sec = srv.server_address[1]
with socket.create_server(("127.0.0.1", 0)) as free:
    ui = free.getsockname()[1]
env = {k: v for k, v in os.environ.items() if k not in ("OPENBB_SEC_REQUESTS_PER_SECOND", "TERMINAL_WITH_V4", "LT_TURN_TOKEN")} | {"TERMINAL_LOCAL_DIR": str(TMP_LOCAL)}


def start(*role):
    return subprocess.Popen([sys.executable, str(HERE), *map(str, role)], env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)


def tell(p, line):
    p.stdin.write(line + "\n")
    p.stdin.flush()


own = page, v5 = start("page", sec, ui), start("v5", sec)
apps, asking = [], [True]


def keep_asking(app):
    """Searches of one app, four at a time, one after the other. (how many were answered, the last trouble)"""
    good, bad, waiting = 0, "", []
    while (asking[0] or waiting) and app.p.poll() is None:
        while asking[0] and len(waiting) < 4:
            waiting.append(app.ask("tools/call", {"name": "sec_search", "arguments": {"symbol": "AAPL", "query": "tariffs", "limit": DOCS}}))
        got = app.answer(waiting.pop(0), 30)
        text = got["result"]["content"][0]["text"] if got else "nothing"
        if got and not got["result"]["isError"] and all(r["snippets"] for r in json.loads(text)["results"]):
            good += 1
        else:
            bad = text[:400]
    return good, bad


try:
    check(page.stdout.readline() == "ready\n" and v5.stdout.readline() == "ready\n", "page server and data service run")
    apps = [Client(argv=[sys.executable, str(HERE), "app", str(sec), str(ui)], env=env) for _ in range(2)]
    pool = concurrent.futures.ThreadPoolExecutor(2)
    # ---- 1. the terminal asks nothing: the apps use what is free
    jobs = [pool.submit(keep_asking, a) for a in apps]
    check(until(lambda: between(0, 1e12, "d"), 30), "the apps read documents")
    quiet = time.monotonic()
    time.sleep(6)
    check(len(between(quiet, quiet + 6, "id")) >= 6 * sec_pace.share("page") * 0.6, f"they need not go slowly while the page is quiet ({len(between(quiet, quiet + 6, 'id'))} in 6 s)")
    # ---- 2. single requests of the owner in between, at the page server and at the data service
    waits = {}
    for p, name in ((page, "page"), (v5, "v5")):
        waits[name] = []
        for _ in range(5):
            tell(p, "ask")
            waits[name].append(float(p.stdout.readline().split()[0]))
            time.sleep(0.1)
    check(max(waits["page"]) < 1.2 and max(waits["v5"]) < 1.2, f"the owner's request comes next, however many of theirs wait ({waits})")   # lt-allow: a slow test machine took 0.84 s of its own; the data service had this limit already
    # ---- 3. the terminal asks as much as it can
    [tell(p, "busy 5") for p in own]
    time.sleep(1)
    busy = time.monotonic()
    time.sleep(3.5)
    full = busy + 3.5
    for name, way in (("page", "p"), ("v5", "v")):
        check(len(between(busy, full, way)) >= sec_pace.share(name) * 3.5 * 0.6, f"{name} has its whole share ({len(between(busy, full, way))} in 3.5 s)")
    check(len(between(busy, full, "oid")) <= 1, f"and the apps wait ({len(between(busy, full, 'oid'))})")
    check([p.stdout.readline() for p in own] == ["done\n"] * 2, "until it is done")
    after = time.monotonic()
    check(until(lambda: len(between(after, 1e12, "id")) > 5, 10), "then they go on")
    asking[0] = False
    answered = [j.result(60) for j in jobs]
    check(all(good >= 1 for good, _ in answered), f"both apps got answers ({answered})")
    check(all("did not answer in time" in bad or not bad for _, bad in answered), f"and where they waited in vain, that is what they are told ({answered})")
    every = [t for t, _ in came]
    print(f"together at most {most(every)} in any second ({len(every)} requests; page and apps {most(between(0, 1e12, 'pid'))}, data service {most(between(0, 1e12, 'vo'))})")
    check(most(every) <= 10, f"everybody together: never more than 10 in any second ({most(every)})")
    check(most(between(0, 1e12, "vo")) <= sec_pace.share("v5"), "what the apps ask through the data service is part of its share")
    # ---- 4. an app that has gone waits no more; without the page server nothing is asked
    n = len(came)
    tell(page, "busy 3")
    time.sleep(0.5)
    lone = apps[0].ask("tools/call", {"name": "sec_search", "arguments": {"symbol": "AAPL", "query": "tariffs"}})
    time.sleep(0.7)
    [a.p.kill() for a in apps]
    check(page.stdout.readline() == "done\n" and not between(came[n][0], 1e12, "id"), f"nothing is asked for an app that has gone ({lone})")
finally:
    asking[0] = False
    for p in (*own, *(a.p for a in apps)):
        p.kill()
        p.wait(10)
    srv.shutdown()

# ================================================================ the parts one by one, in this process
import composite as C  # noqa: E402
import mcp_server as M  # noqa: E402
import server  # noqa: E402
from ai import tools  # noqa: E402

httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
httpd.daemon_threads = True
threading.Thread(target=httpd.serve_forever, daemon=True).start()
at = httpd.server_address[1]
pace, OURS = sec_pace.Pace(lambda: 5), sec_pace.OURS


def post(body, **headers):
    import http.client
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=10)
    c.request("POST", sec_pace.LEND_PATH, body, {"Content-Type": "application/json", **headers})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def outside(fn):
    C.OUTSIDE.set(C.OutsideCaller())
    return fn()


try:
    sec_pace.OURS = pace
    code, got = post('{"seconds": 2}')
    check(code == 200 and got["waited"] < 0.2 and pace.last > 0, f"a turn is lent ({code}, {got})")
    check(post('{"seconds": 2}', Origin="https://evil.example")[0] == 403 and [post(b)[0] for b in ("", "[]", '{"seconds": "x"}')] == [400] * 3, "not to a web page, nor for nonsense")
    pace.next = time.monotonic() + 5
    check(post('{"seconds": 0.5}')[0] == 504, "none in time: said at once")
    gone = [socket.create_connection(("127.0.0.1", at)) for _ in range(3)]
    for s in gone:
        s.sendall(f'POST {sec_pace.LEND_PATH} HTTP/1.1\r\nHost: 127.0.0.1:{at}\r\nContent-Length: 15\r\n\r\n{{"seconds": 20}}'.encode())
    check(until(lambda: len(pace.queue) == 3, 5) and all(w[0] for w in pace.queue), "three wait, behind the others")
    [s.close() for s in gone]
    check(until(lambda: not pace.queue, 3), "whoever hangs up leaves the line")
    # the order of the line, whoever came first and has least time left
    order, pace.next = [], time.monotonic() + 0.8
    theirs = [threading.Thread(target=lambda: outside(lambda: (pace.wait(time.monotonic() + 3), order.append("theirs")))) for _ in range(3)]
    [t.start() for t in theirs]
    time.sleep(0.2)
    mine = [threading.Thread(target=lambda: (pace.wait(), order.append("mine"))) for _ in range(3)]
    [t.start() for t in mine]
    [t.join(10) for t in theirs + mine]
    check(order == ["mine"] * 3 + ["theirs"] * 3, f"the terminal's own requests go first ({order})")
finally:
    sec_pace.OURS = OURS
    httpd.shutdown()


class Late(BaseHTTPRequestHandler):
    """A page server whose word takes too long to arrive."""
    given = 0

    def log_message(self, *a):
        return None

    def do_POST(self):
        Late.given += 1
        self.rfile.read(int(self.headers["Content-Length"]))
        time.sleep(0.25 if Late.given < 3 else 0)
        self.send_response(200)
        self.send_header("Content-Length", "13")
        self.end_headers()
        self.wfile.write(b'{"waited": 0}')


late = ThreadingHTTPServer(("127.0.0.1", 0), Late)
threading.Thread(target=late.serve_forever, daemon=True).start()
lent = sec_pace.Borrowed(lambda: late.server_address[1])
with sec_pace.asking():
    lent.turn(until=time.monotonic() + 5)
    lent.sent()
check(Late.given == 3, f"a turn that is no longer fresh is not used ({Late.given})")
late.shutdown()
late.server_close()
to_here()
sec_pace.OURS, tools._sec_ok, real = lent, lambda _u: True, tools._sec_ok
try:
    tools.sec_fetch(f"http://www.sec.gov:{sec}/none")
    said = None
except M.QueryError as e:
    said = e
finally:
    sec_pace.OURS, tools._sec_ok = OURS, real
check(said is not None and said.kind == "unavailable" and "Libre Terminal did not answer" in said.message, f"no page server, no request: the reason is not the SEC's ({said})")
done("test_mcp_cli_sec")
