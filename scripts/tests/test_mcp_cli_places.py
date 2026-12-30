"""Another AI app only ever takes the places kept for such apps, from the page server to the data service: real processes against a slow
source, then the rules one by one (who asks travels along, no lock, queue or failure of theirs reaches the page, a client that has gone)."""

import concurrent.futures
import contextlib
import http.client
import itertools
import json
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from _common import ROOT, TMP_LOCAL, check, done
from _mcp import Client, until

SLOW_S = 4.0                 # long enough that a wait for one of these is told from a slow computer
HELD_UP = 1.5
OPEN = urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def free_ports(n):
    socks = [socket.socket() for _ in range(n)]
    for s in socks:
        s.bind(("127.0.0.1", 0))
    ports = [s.getsockname()[1] for s in socks]
    [s.close() for s in socks]
    return ports


def get(url, timeout=60, **headers):
    with OPEN(urllib.request.Request(url, headers=headers), timeout=timeout) as r:
        return json.loads(r.read())


def up(url):
    def ready():
        with contextlib.suppress(OSError):
            get(url, 2)
            return True
    return until(ready, 60)


# ================================================================ 1. real processes: page server, data service, three apps
ui, v5 = free_ports(2)
ENV = {**__import__("os").environ, "TERMINAL_V5_PORT": str(v5), "TERMINAL_LOCAL_DIR": str(TMP_LOCAL)}
PAGE = ("import sys; sys.path.insert(0, 'terminal'); import composite; composite.warm = lambda *a, **k: None; import server; "
        f"sys.argv = ['server.py', '--port', '{ui}']; server.main()")
quiet = dict(cwd=ROOT, env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
service = subprocess.Popen([sys.executable, str(ROOT / "scripts/tests/_slow_service.py"), str(v5), str(SLOW_S)], **quiet)
page = subprocess.Popen([sys.executable, "-c", PAGE], **quiet)
apps = []


def owner(symbol):
    """A card of the owner's page: seconds until its price is there."""
    t = time.monotonic()
    out = get(f"http://127.0.0.1:{ui}/x/board?symbols={symbol}")
    check(any(r.get("price") == 123.0 for r in out["results"]), f"the owner's card has its price ({symbol})")
    return time.monotonic() - t


def stats():
    return get(f"http://127.0.0.1:{v5}/stats")


def places():
    s = get(f"http://127.0.0.1:{ui}/api/services")
    return s["x_slots"]["free"], s["outside_slots"]["free"]


try:
    check(up(f"http://127.0.0.1:{v5}/stats") and up(f"http://127.0.0.1:{ui}/api/config"), "both services run")
    owner("WARMUP")
    alone = max(owner(f"ALONE{i}") for i in range(3))
    apps = [Client(ui, env=ENV) for _ in range(3)]
    for n in range(24):
        apps[n % 3].ask("tools/call", {"name": "query_view", "arguments": {"view": "board", "params": {"symbols": f"SLOW{n}"}}})
    check(until(lambda: any(sym.startswith("SLOW") for _, sym in stats()["asked"]), 30), "the apps' questions are at the slow source")
    time.sleep(0.3)
    with concurrent.futures.ThreadPoolExecutor(4) as ex:                    # as many at once as the page has places there
        busy = list(ex.map(owner, [f"QUICK{i}" for i in range(12)]))
    s = stats()
    check(max(busy) < alone + HELD_UP, f"24 slow questions of other apps cost the owner nothing ({max(busy):.2f} s, alone {alone:.2f} s)")
    check(s["here"].get("outside") and s["peak"]["outside"] <= 2, f"they were waiting all the time, on their own places ({s['here']}, {s['peak']})")
    check(all(who == "outside" for who, sym in s["asked"] if sym.startswith("SLOW")) and all(who == "x" for who, sym in s["asked"] if not sym.startswith("SLOW")),
          "the data service was told who asks, for every request")
    check(places()[0] == 24 and places()[1] == 0, f"and in the page server they fill their four places only ({places()})")
    began = len(s["asked"])
    [a.p.kill() for a in apps]                                              # all three apps are gone at once
    t = time.monotonic()
    check(until(lambda: places()[1] == 4, 10) and time.monotonic() - t < 2, f"their places are free at once ({time.monotonic() - t:.1f} s)")
    time.sleep(SLOW_S + 0.5)
    s = stats()
    check(not s["here"].get("outside") and len(s["asked"]) <= began + 2, f"and nobody asks the source for them any more ({len(s['asked']) - began}, {s['here']})")
    check(owner("AFTER") < alone + HELD_UP, "the page goes on")

    # the same series at the same time: the owner's card asks for itself and does not stand in the other apps' queue
    url = f"http://127.0.0.1:{v5}/api/v1/economy/fred_series?symbol="
    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        for i in range(5):
            ex.submit(get, url + f"SLOW_A{i}", 60, **{"X-Terminal-Pool": "outside"})
        until(lambda: any(sym == "SLOW_A0" for _, sym in stats()["asked"]))
        queued = ex.submit(get, url + "SHARED", 60, **{"X-Terminal-Pool": "outside"})
        time.sleep(0.4)
        t = time.monotonic()
        check(get(url + "SHARED", 60, **{"X-Terminal-Pool": "x"})["results"] and time.monotonic() - t < 1, "a series an app is still queueing for comes at once")
        check(queued.result(60)["results"], "the app gets it in its turn")
    # a client that hangs up at the data service: what waited for a place is dropped
    before = len(stats()["asked"])
    conns = [http.client.HTTPConnection("127.0.0.1", v5) for _ in range(8)]
    for i, c in enumerate(conns):
        c.request("GET", f"/api/v1/economy/fred_series?symbol=SLOW_B{i}", headers={"X-Terminal-Pool": "outside"})
    until(lambda: len(stats()["asked"]) > before)
    [c.close() for c in conns]
    t = time.monotonic()
    get(url + "NEXT", 60, **{"X-Terminal-Pool": "outside"})
    check(time.monotonic() - t < SLOW_S + 1.5 and len(stats()["asked"]) <= before + 3, f"eight abandoned questions do not hold up the next ({time.monotonic() - t:.1f} s)")
finally:
    for a in apps:
        with contextlib.suppress(Exception):
            a.p.kill()
    for p in (page, service):
        p.kill()
        p.wait(10)

# ================================================================ 2. who asks travels along, into every thread
import composite as C  # noqa: E402
from composite.core import cache as K, http as H  # noqa: E402
from composite.equity import lookup  # noqa: E402
import news  # noqa: E402

seen = []


class Reply:
    status, headers = 200, {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, *_):
        return b'{"results": [{"date": "2026-01-02", "close": 1.0}]}'


real_transport, C._transport = C._transport, lambda req, timeout, ctx=None: seen.append(req.get_header("X-terminal-pool")) or Reply()


@contextlib.contextmanager
def outside():
    caller = C.OutsideCaller()
    token = C.OUTSIDE.set(caller)
    try:
        yield caller
    finally:
        C.OUTSIDE.reset(token)


def pools(fn):
    seen.clear()
    fn()
    until(lambda: seen, 5)
    return set(seen)


def one(n=0):
    return C.api_full(C.V5, "equity/price/quote", symbol=f"A{n}")


def in_threads():
    with C.cf.ThreadPoolExecutor(3) as ex:
        list(ex.map(one, range(3)))


ids = itertools.count()
SHARED = {"news": news._pool, "ticker news": news._yahoo_pool}
for what, fn in {"a request": one, "worker threads": in_threads, "a shared pool": lambda: news._submit(one).result(5), "work beside the request": lambda: C.background(one),
                 "a price refresh in the background": lambda: C._bg_refresh_history([f"Z{next(ids)}"], "2026-01-01", "1d")}.items():
    check(pools(fn) == {"x"}, f"{what} of the page says so ({seen})")
    with outside():
        check(pools(fn) == {"outside"}, f"{what} of another app says so ({seen})")
lookup._EST_STARTED.clear()
hold = threading.Event()
with outside():
    jobs = [p.submit(hold.wait, 20) for p in SHARED.values() for _ in range(20)]
check(all(p.submit(lambda: 7).result(2) == 7 for p in SHARED.values()), "their work fills threads of their own in the shared pools")
hold.set()
concurrent.futures.wait(jobs, 20)

# ================================================================ 3. nothing of theirs reaches the page: locks, failures, incomplete answers
gate, inside = threading.Event(), threading.Event()


def held_up():
    inside.set()
    gate.wait(20)
    return "theirs"


def as_outside(fn):
    def run():
        with outside():
            return fn()
    return run


ex = concurrent.futures.ThreadPoolExecutor(6)
for name, kw in (("memory", {}), ("disk", {"disk": "places_test"})):
    gate.clear(), inside.clear()
    late = ex.submit(as_outside(lambda: C.cache(("same", name), 600, held_up, **kw)))
    inside.wait(5)
    t = time.monotonic()
    check(C.cache(("same", name), 600, lambda: "mine", **kw) == "mine" and time.monotonic() - t < 1, f"the page does not wait for an answer another app is fetching ({name})")
    gate.set()
    late.result(10)

    def broken():
        raise C.CompositeError("their queue was full", kind="timeout")
    for bad in (broken, lambda: C.Partial("half", missing=["a part"]), lambda: C.Partial("second best", fallbacks=["another source"])):
        key = ("bad", name, id(bad))
        kw2 = {"disk": f"places_{id(bad)}"} if kw else {}
        with outside(), contextlib.suppress(C.CompositeError):
            C.cache(key, 600, bad, **kw2)
        check(C.cache(key, 600, lambda: "whole", **kw2) == "whole", f"what failed or stayed incomplete there is not the page's answer ({name})")
        with outside():
            check(C.cache(key, 600, broken, **kw2) == "whole", f"a whole answer serves everyone ({name})")
check(all(C.lane(k) == k for k in ("a", ("b", 1))) and C.OUTSIDE.get() is None, "the page's own keys stay as they are")

# a source that takes one request at a time: the page waits for one of theirs at the most
policy = dict(H.PROVIDERS["default"], max_concurrency=1, min_interval=0.0, attempts=1, timeout=20)
H.PROVIDERS["one_at_a_time"] = policy
H.PROVIDERS["eight"] = dict(policy, max_concurrency=8)
now, most, turns, lk = [0], [0], [], threading.Lock()


def slowly(req, timeout, ctx=None):
    with lk:
        now[0] += 1
        most[0] = max(most[0], now[0])
        turns.append(C.OUTSIDE.get())
    time.sleep(0.4)
    with lk:
        now[0] -= 1
    return Reply()


C._transport = slowly
many = concurrent.futures.ThreadPoolExecutor(12)
jobs = [many.submit(as_outside(lambda: C.fetch("https://one.example/", provider="one_at_a_time"))) for _ in range(5)]
while not turns:
    time.sleep(0.01)
before = len(turns)
C.fetch("https://one.example/", provider="one_at_a_time")
# counted in turns, not in seconds: a busy test machine stretches every wait
check(None in turns and turns.index(None) <= before + 1 and most[0] == 1, f"at a source with one place the page comes next (turn {turns.index(None) + 1} of {len(turns)}, asked after {before})")
concurrent.futures.wait(jobs, 20)
most[0] = 0
jobs = [many.submit(as_outside(lambda: C.fetch("https://eight.example/", provider="eight"))) for _ in range(8)]
concurrent.futures.wait(jobs, 20)
check(most[0] == 2, f"of eight places other apps take two ({most[0]})")

# ================================================================ 4. a client that has gone
listener = socket.create_server(("127.0.0.1", 0))                          # takes the question and never answers
real, C._transport = C._transport, real_transport
V5, H_V5 = C.V5, H.V5
C.V5 = f"http://127.0.0.1:{listener.getsockname()[1]}/api/v1"
caller = C.OutsideCaller()


def ask_and_wait():
    C.OUTSIDE.set(caller)
    try:
        C.cache(("gone",), 600, lambda: C._safe(C.api, C.V5, "equity/price/quote"))
    except C.CallerGone:
        return time.monotonic()


job = ex.submit(ask_and_wait)
conn, _ = listener.accept()
time.sleep(0.2)
t = time.monotonic()
caller.hang_up()
check((job.result(10) or 1e9) - t < 1, "a question whose app has gone stops while it waits for the answer")
with outside():
    check(("gone",) not in C._cache and C.lane(("gone",)) not in C._cache and ("gone",) not in C._neg and C.lane(("gone",)) not in C._neg, "and leaves no failure behind")
check(not issubclass(C.CallerGone, Exception), "no view can take it for a source that failed")
C.V5 = V5
conn.close(), listener.close()
[p.shutdown(wait=False) for p in (ex, many)]
del H.PROVIDERS["one_at_a_time"], H.PROVIDERS["eight"]

# ================================================================ 5. the same watch as the page's places, over real sockets
import server  # noqa: E402

server.log = lambda _msg: None
httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
httpd.daemon_threads = True
threading.Thread(target=httpd.serve_forever, daemon=True).start()
here, go, ran, over = f"127.0.0.1:{httpd.server_address[1]}", threading.Event(), [], []


def working(symbols="", **_):
    """Busy with something no hang-up can break off, then with the next fetch."""
    ran.append(symbols)
    go.wait(20)
    try:
        return {"results": C.cached(("next", symbols), 600, lambda: [{"date": "2026-01-02", "v": 1}])}
    except BaseException as e:
        over.append((symbols, type(e)))
        raise


def question(symbol):
    s = socket.create_connection(("127.0.0.1", httpd.server_address[1]))
    s.sendall(f"GET /x/board?symbols={symbol} HTTP/1.1\r\nHost: {here}\r\nX-LT-Caller: outside\r\n\r\n".encode())
    return s


def outside_places():
    return server.service_status()["outside_slots"]


kept, C.ROUTES["board"] = C.ROUTES["board"], working
try:
    first = [question(f"A{i}") for i in range(4)]
    check(until(lambda: len(ran) == 4, 5), "four questions at work")
    waiting = question("NEVER")
    time.sleep(0.3)
    waiting.close()
    [s.close() for s in first]
    t = time.monotonic()
    check(until(lambda: outside_places() == {"max": 4, "free": 4, "left": 4}, 3) and time.monotonic() - t < 1.5, f"their apps leave: the places are free at once, before the work is over ({outside_places()})")
    check("NEVER" not in ran, "a question left while it waited for a place never starts")
    second = [question(f"B{i}") for i in range(4)]
    check(until(lambda: len(ran) == 8, 5), "the next four have them")
    [s.close() for s in second]
    time.sleep(0.8)
    check(outside_places() == {"max": 4, "free": 0, "left": 4}, f"more than four do not pile up: the others keep their places until there is room ({outside_places()})")
    check(server.service_status()["x_slots"] == {"max": 24, "free": 24, "left": 0}, "none of it touches the page's places")
    go.set()
    check(until(lambda: outside_places() == {"max": 4, "free": 4, "left": 0}, 5), "at the end everything is given back")
    check(len(over) == 8 and {e for _, e in over} == {C.CallerGone}, f"and none of them starts another fetch ({over})")
    with outside():
        check(not [s for s in ran if ("next", s) in C._neg or C.lane(("next", s)) in C._neg], "nor is that remembered as a failure")
finally:
    go.set()
    C.ROUTES["board"] = kept
    httpd.shutdown()

# ---- pages of filings (composite/equity/filing_pages.py): the page server keeps them for everybody
from composite.equity import filing_pages as P  # noqa: E402

gate.clear(), inside.clear()
ex = concurrent.futures.ThreadPoolExecutor(8)
theirs = ex.submit(as_outside(lambda: P.once("page", held_up)))
inside.wait(5)
more = [ex.submit(as_outside(lambda i=i: P.once(f"other{i}", held_up))) for i in range(4)]
time.sleep(0.2)
t = time.monotonic()
check(P.once("page", lambda: "mine") == "mine" and time.monotonic() - t < 0.5 and P._slots._value == 3, f"a card waits for no page of theirs, and they take one place ({P._slots._value})")
gate.set()
check(theirs.result(5) == "theirs" and [m.result(5) for m in more] == ["theirs"] * 4, "they get theirs")
check(P.once("other0", lambda: "again") == "theirs", "and a whole page serves everyone")
with outside():
    check(P.once("page", lambda: "again") == "mine", "both ways")


def in_vain():
    time.sleep(0.03)
    raise C.CompositeError("no turn", kind="timeout")


P.WAITED_S, waited = 0.02, P.WAITED_S
for i in range(4):
    with outside(), contextlib.suppress(C.CompositeError):
        P.once(f"vain{i}", in_vain)
P.WAITED_S = waited
check(P.once("vain0", lambda: "here") == "here", "what they waited for in vain does not make the SEC silent for the page")
ex.shutdown(wait=False)

# ================================================================ 6. limits that all callers share in the data service
import asyncio  # noqa: E402

import run_backend as rb  # noqa: E402


async def shared_limit():
    turn, sem, at = rb.OutsideTurn(), asyncio.Semaphore(2), {"outside": 0, "x": 0, "most": 0}

    async def go(pool, seconds):
        rb.CALLER_POOL.set(pool)
        async with turn.aheld(), sem:
            at[pool] += 1
            at["most"] = max(at["most"], at["outside"])
            await asyncio.sleep(seconds)
            at[pool] -= 1
    jobs = [asyncio.create_task(go("outside", 0.3)) for _ in range(4)]
    await asyncio.sleep(0.05)
    t = time.monotonic()
    await asyncio.create_task(go("x", 0))
    took = time.monotonic() - t
    await asyncio.gather(*jobs)
    return took, at["most"]

took, most_there = asyncio.run(shared_limit())
check(took < 0.15 and most_there == 1, f"of a limit that all share the page always has the rest ({took:.2f} s, {most_there})")
check(K.SharedPool is C.SharedPool, "one kind of shared pool")
done("test_mcp_cli_places")
