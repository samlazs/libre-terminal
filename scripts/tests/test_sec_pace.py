"""What the page server, the data service and the legacy service together ask of the SEC in any second (terminal/sec_pace.py): all three
run here for real, as processes of their own, against a server on this computer that stands for www.sec.gov, data.sec.gov and
efts.sec.gov and notes when each request arrives. Every way out is used at once (the providers' policies of the page server, the
assistant's client, the HTTP libraries of the data services), first for pages that answer at once, then for pages that send on to
another address once, then twice."""

import asyncio
import contextlib
import importlib.util
import io
import json
import os
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve()
ROOT = HERE.parents[2]
RUN_S = 4.0                                             # for each number of redirects
PAGE, V5, V4 = "abcdek", "fghij", "lm"                  # the ways out of each process, by the first letter of the address


def to_here():
    """Every name leads to this computer: nothing here reaches the real SEC."""
    real = socket.getaddrinfo
    socket.getaddrinfo = lambda _host, *a, **kw: real("127.0.0.1", *a, **kw)


def go_on(asks, workers):
    """asks: address -> request. All of them side by side, for each number of redirects in turn, once every process is ready."""
    def work(i, hops, end):
        at, ask = asks[i % len(asks)]
        while time.monotonic() < end:
            with contextlib.suppress(Exception):        # only the times of the requests matter here
                ask(f"http://{at[0]}.sec.gov:{sys.argv[2]}/{at[1]}{hops}")
    print("ready", flush=True)
    sys.stdin.readline()
    for hops in (0, 1, 2):
        end = time.monotonic() + RUN_S
        ts = [threading.Thread(target=work, args=(i, hops, end)) for i in range(workers)]
        [t.start() for t in ts]
        [t.join() for t in ts]


def page_server():
    sys.path.insert(0, str(ROOT / "terminal"))
    import composite as C
    import server
    from composite.equity import sec_events
    C._ssl_context = lambda: None
    server._load_ai_api()
    import httpx
    client = httpx.Client(follow_redirects=True)

    async def alone(url):
        async with httpx.AsyncClient(follow_redirects=True) as c:
            await c.get(url)
    go_on([(("data", "a"), lambda u: C.fetch(u, provider=sec_events.PROVIDER)),
           (("efts", "b"), lambda u: C.fetch(u, provider="sec_efts")),
           (("www", "c"), lambda u: C.fetch(u, provider="sec_13f")),
           (("www", "d"), C.fetch),
           (("www", "e"), client.get),
           (("www", "k"), lambda u: asyncio.run(alone(u)))], 12)


def data_service(name):
    spec = importlib.util.spec_from_file_location("rb", ROOT / "scripts" / "run_backend.py")
    rb = importlib.util.module_from_spec(spec)
    sys.argv = ["run_backend.py", name, *sys.argv[2:]]
    spec.loader.exec_module(rb)
    if name == "v4":
        sys.modules["httpx"] = None                     # config/requirements-v4.lock.txt has none
    try:
        rb.install_sec_pace([])
    except Exception as e:  # noqa: BLE001  (as at a start: noted, and the service goes on)
        print(f"NO PACE: {type(e).__name__}: {e}", flush=True)
    if name == "v4":
        del sys.modules["httpx"]                        # what openbb needs it for here is not the question
    import urllib.request

    import requests
    from openbb_core.provider.utils.helpers import amake_request
    from openbb_sec.utils import ratelimit
    if name == "v4":
        return go_on([(("www", "l"), lambda u: requests.get(u, timeout=5)), (("data", "m"), lambda u: asyncio.run(amake_request(u)))], 4)
    go_on([(("www", "f"), ratelimit.sec_make_request),
           (("data", "g"), lambda u: asyncio.run(ratelimit.sec_amake_request(u))),
           (("efts", "h"), lambda u: asyncio.run(amake_request(u))),
           (("www", "i"), lambda u: urllib.request.urlopen(u, timeout=5).read()),
           (("www", "j"), lambda u: requests.get(u, timeout=5))], 10)


if len(sys.argv) > 2:
    to_here()
    page_server() if sys.argv[1] == "page" else data_service(sys.argv[1])
    sys.exit(0)  # lt-allow: this is one of the processes the test starts; the checks run in the one that started it

from _common import TMP_LOCAL, check, done  # noqa: E402

import sec_pace  # noqa: E402

came = []                                               # (when, way, how many redirects its page makes, which of its requests)


class Sec(BaseHTTPRequestHandler):
    """/<way><redirects to come>, and /<way><redirects to come>/<redirects made> after one."""
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def log_message(self, *a):
        return None

    def do_GET(self):
        now = time.monotonic()                          # its first line has just arrived
        way, all_hops, made = self.path[1], int(self.path[2]), int(self.path[4:] or 0)
        came.append((now, way, all_hops, made))
        on = made < all_hops
        self.send_response(302 if on else 200)
        if on:
            self.send_header("Location", f"/{way}{all_hops}/{made + 1}")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Srv(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64


def most(times, within=1.0):
    times = sorted(times)
    return max((sum(1 for t in times if a <= t < a + within) for a in times), default=0)


def run(*parts):
    srv = Srv(("127.0.0.1", 0), Sec)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k != "OPENBB_SEC_REQUESTS_PER_SECOND"} | {"TERMINAL_WITH_V4": "1", "TERMINAL_LOCAL_DIR": str(TMP_LOCAL)}
    ps = [subprocess.Popen([sys.executable, str(HERE), part, str(srv.server_address[1])], env=env, stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for part in parts]
    said = [[] for _ in ps]
    for p, lines in zip(ps, said):
        for line in p.stdout:
            lines.append(line)
            if line == "ready\n":
                break
    for p in ps:
        with contextlib.suppress(OSError):
            p.stdin.write("go\n")
            p.stdin.flush()
    for p, lines in zip(ps, said):
        lines.append(p.communicate(timeout=120)[0])
    srv.shutdown()
    check(all(p.returncode == 0 for p in ps), "the three processes ran: " + "\n".join("".join(o)[-600:] for o in said))
    return list(came), "".join(sum(said, []))


got, said = run("page", "v5", "v4")
os.environ["TERMINAL_WITH_V4"] = "1"
check("NO PACE" not in said, f"each data service takes its pace, the legacy one without httpx too ({[x for x in said.splitlines() if 'NO PACE' in x]})")
missing = {(w, h, m) for w in PAGE + V5 + V4 for h in (0, 1, 2) for m in range(h + 1)} - {x[1:] for x in got}
check(not missing, f"every way out was used, with no, one and two redirects (missing: {sorted(missing)})")
every = [t for t, *_ in got]
for name, ways in (("page", PAGE), ("v5", V5), ("v4", V4)):
    mine = {h: most([t for t, w, hops, _m in got if w in ways and hops == h]) for h in (0, 1, 2)}
    whole = [t for t, w, *_ in got if w in ways]
    check(most(whole) <= sec_pace.share(name) + 1, f"{name} keeps to its {sec_pace.share(name)} in any second (one more may arrive late), over all its policies and libraries (with 0, 1, 2 redirects: {mine})")
    check(len(whole) >= sec_pace.share(name) * 3 * RUN_S * 0.7, f"and {name} really uses its share ({len(whole)} in {3 * RUN_S:.0f} s)")
print(f"together at most {most(every)} in any second ({len(every)} requests, {len(every) / (max(every) - min(every)):.1f} a second)")
check(most(every) <= sec_pace.TOTAL + 1 == 10, f"together never above the SEC's 10 in any second, as they arrive ({most(every)})")

# the shares, with and without the legacy service
v4 = sec_pace.local_paths.RUN_DIR / "v4.json"
v4.unlink(missing_ok=True)
os.environ.pop("TERMINAL_WITH_V4", None)
check(sec_pace.share("page") + sec_pace.share("v5") == sec_pace.TOTAL, "two processes: the shares add up to the total")
v4.parent.mkdir(parents=True, exist_ok=True)
v4.write_text(json.dumps({}), encoding="utf-8")
check(sum(map(sec_pace.share, ("page", "v5", "v4"))) == sec_pace.TOTAL, "three with the legacy service: still the same total")
v4.unlink()
check(all(map(sec_pace.is_sec, ("https://www.sec.gov/a", "https://data.sec.gov", "http://EFTS.SEC.GOV:443/x", "https://sec.gov")))
      and not any(map(sec_pace.is_sec, ("https://notsec.gov/", "https://sec.gov.example.com/", "http://127.0.0.1/www.sec.gov", "", None))), "which hosts are the SEC's")

# one pace: a turn that would come too late is not taken and costs nobody theirs
p = sec_pace.Pace(lambda: 2)
check(p.wait() and not p.wait(until=time.monotonic()), "the second has to wait: refused when it may not")
turn = p.next
check(not p.wait(until=time.monotonic()) and p.next == turn and not p.queue and p.wait(), "and the refused one took no turn")

# work in the background never stops asking; somebody who can only wait two seconds is served before it, and it goes on afterwards
p, going, served = sec_pace.Pace(lambda: 6), [True], []


def behind(i):
    while going[0]:
        if p.wait(until=time.monotonic() + 20 if i % 2 else None):
            served.append(time.monotonic())


ts = [threading.Thread(target=behind, args=(i,), daemon=True) for i in range(16)]
[t.start() for t in ts]
time.sleep(0.5)
took = []
for _ in range(3):
    began = time.monotonic()
    check(p.wait(until=began + 2.0), "a click with 2 s left gets its turn while 16 others wait")
    took.append(time.monotonic() - began)
check(max(took) < 1.0, f"and gets it before them ({[round(x, 2) for x in took]} s)")
check(not p.wait(until=time.monotonic() + 0.01), "one that cannot be served in time is told at once")


async def both():
    one = asyncio.create_task(p.wait_async())
    await asyncio.sleep(0.05)
    one.cancel()
    began = time.monotonic()
    return await p.wait_async(until=began + 2.0), time.monotonic() - began


ok, took_s = asyncio.run(both())
check(ok and took_s < 1.0, f"the same without a thread, and one that gave up is not waited for ({took_s:.2f} s)")
before = len(served)
time.sleep(0.8)
going[0] = False
[t.join(10) for t in ts]
check(len(served) - before >= 3 and not any(t.is_alive() for t in ts) and not p.queue, "the others go on after it, and nobody is left behind in the queue")

# the same through the page server's own way out, where a policy also lets only four requests run at a time
import composite as C  # noqa: E402


class Page(io.BytesIO):
    headers, status, url = {}, 200, None


def answer(_req, _timeout, _context=None):
    time.sleep(0.05)
    return Page(b"{}")


going, late = [True], []


def warming():
    while going[0]:
        C.fetch("https://www.sec.gov/Archives/x", provider="sec_edgar")


with patch.object(C, "_transport", answer), patch.object(C, "_ssl_context", lambda: None):
    ts = [threading.Thread(target=warming, daemon=True) for _ in range(16)]
    [t.start() for t in ts]
    time.sleep(0.8)
    for _ in range(3):
        began = time.monotonic()
        try:
            C.fetch("https://www.sec.gov/Archives/clicked", provider="sec_edgar", timeout=2)
        except C.CompositeError as e:
            late.append(str(e))
        late.append(time.monotonic() - began)
    going[0] = False
    [t.join(15) for t in ts]
check(all(isinstance(x, float) and x < 1.0 for x in late), f"a card with 2 s left gets its page while 16 pages are fetched in the background ({late})")
done("test_sec_pace")
