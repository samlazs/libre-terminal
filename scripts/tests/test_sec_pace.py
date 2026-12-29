"""What the page server and the data service together ask of the SEC in any second (terminal/sec_pace.py): both run here for real, as
two processes, against a server on this computer that stands for www.sec.gov, data.sec.gov and efts.sec.gov and notes when each
request arrives. Every way out is used at once: the providers' policies of the page server, the assistant's client, and the HTTP
libraries of the data service."""

import asyncio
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
RUN_S = 3.2


def to_here():
    """Every *.sec.gov name leads to this computer."""
    real = socket.getaddrinfo
    socket.getaddrinfo = lambda host, *a, **kw: real("127.0.0.1" if str(host).endswith("sec.gov") else host, *a, **kw)


def go_on(asks, workers):
    end = time.monotonic() + RUN_S

    def work(i):
        while time.monotonic() < end:
            try:
                asks[i % len(asks)]()
            except Exception:  # noqa: BLE001, S110  (only the times of the requests matter here)
                pass
    ts = [threading.Thread(target=work, args=(i,)) for i in range(workers)]
    [t.start() for t in ts]
    [t.join() for t in ts]


def page_server(port):
    sys.path.insert(0, str(ROOT / "terminal"))
    import composite as C
    import server
    from composite.equity import sec_events
    C._ssl_context = lambda: None
    server._load_ai_api()
    import httpx
    at = f"sec.gov:{port}"
    go_on([lambda: C.fetch(f"http://data.{at}/a", provider=sec_events.PROVIDER),
           lambda: C.fetch(f"http://efts.{at}/b", provider="sec_efts"),
           lambda: C.fetch(f"http://www.{at}/c", provider="sec_13f"),
           lambda: C.fetch(f"http://www.{at}/d"),
           lambda: httpx.get(f"http://www.{at}/e")], 10)


def data_service(port):
    spec = importlib.util.spec_from_file_location("rb", ROOT / "scripts" / "run_backend.py")
    rb = importlib.util.module_from_spec(spec)
    sys.argv = ["run_backend.py", "v5"]
    spec.loader.exec_module(rb)
    getattr(rb, "install_sec_pace", lambda _a: None)([])
    import urllib.request

    from openbb_core.provider.utils.helpers import amake_request
    from openbb_sec.utils import ratelimit
    at = f"sec.gov:{port}"
    go_on([lambda: ratelimit.sec_make_request(f"http://www.{at}/f"),
           lambda: asyncio.run(ratelimit.sec_amake_request(f"http://data.{at}/g")),
           lambda: asyncio.run(amake_request(f"http://efts.{at}/h")),
           lambda: urllib.request.urlopen(f"http://www.{at}/i", timeout=5).read()], 8)


if len(sys.argv) > 2:
    to_here()
    {"page": page_server, "v5": data_service}[sys.argv[1]](int(sys.argv[2]))
    sys.exit(0)  # lt-allow: this is one of the two processes the test starts; the checks run in the one that started it

from _common import TMP_LOCAL, check, done  # noqa: E402

import sec_pace  # noqa: E402

came = []


class Sec(BaseHTTPRequestHandler):
    def log_message(self, *a):
        return None

    def do_GET(self):
        came.append((time.monotonic(), self.path[1:2]))
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Srv(ThreadingHTTPServer):
    daemon_threads, request_queue_size = True, 64


def most(times, within=0.97):               # a little under a second: the trip to the server is not equally long every time
    times = sorted(times)
    return max((sum(1 for t in times if a <= t < a + within) for a in times), default=0)


def run(*parts):
    came.clear()
    srv = Srv(("127.0.0.1", 0), Sec)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    env = {k: v for k, v in os.environ.items() if k not in ("TERMINAL_WITH_V4", "OPENBB_SEC_REQUESTS_PER_SECOND")}
    ps = [subprocess.Popen([sys.executable, str(HERE), part, str(srv.server_address[1])], env=dict(env, TERMINAL_LOCAL_DIR=str(TMP_LOCAL)),
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for part in parts]
    out = [p.communicate(timeout=120)[0] for p in ps]
    check(all(p.returncode == 0 for p in ps), "both processes ran: " + "\n".join(o[-600:] for o in out))
    srv.shutdown()
    return list(came)


# both at once: they start at different speeds, so each half is also measured by itself, from the same run
got = run("page", "v5")
page = [t for t, what in got if what in "abcde"]
v5 = [t for t, what in got if what in "fghi"]
check({w for _t, w in got} == set("abcdefghi"), f"every way out was used ({sorted({w for _t, w in got})})")
check(most(page) <= sec_pace.share("page"), f"the page server keeps to its share in any second, over all policies and clients ({most(page)})")
check(most(v5) <= sec_pace.share("v5"), f"the data service keeps to its share, over all its libraries ({most(v5)})")
check(most(page) + most(v5) <= sec_pace.TOTAL and most([t for t, _w in got]) <= sec_pace.TOTAL, f"together never above {sec_pace.TOTAL} ({most([t for t, _w in got])})")
check(len(page) >= sec_pace.share("page") * RUN_S * 0.7, f"and the share is really used ({len(page)} in {RUN_S} s)")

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
p = sec_pace.Pace(lambda: 10)
check(p.wait() and not p.wait(until=time.monotonic()), "the second has to wait: refused when it may not")
began = time.monotonic()
check(p.wait() and time.monotonic() - began < 0.2, "and the refused one took no turn")
p.also(3)
began = time.monotonic()
p.wait()
check(time.monotonic() - began > 0.25, "requests a library sent by itself are counted")
done("test_sec_pace")
