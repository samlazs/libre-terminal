"""Views whose browser has gone (terminal/admission.py): the user place is free at once, the answer still fills the cache and
reaches whoever shares it, views past the small pool wind down, the wait for a place is part of the time budget, and many
abandoned requests leave no thread, socket or place behind. Real sockets, synthetic views, no network."""

import http.client
import json
import socket
import threading
import time

from _common import check, done

import admission
import composite as C
import server
from composite.core import contract

server.log = lambda _msg: None
opened = set()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def process_request(self, request, client_address):
        opened.add(request)
        super().process_request(request, client_address)


srv = Srv(("127.0.0.1", 0), server.Handler)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{port}"
free = lambda: server._x_slots._value  # noqa: E731


def ask(path):
    """A browser's request that can be left: close() it."""
    s = socket.create_connection(("127.0.0.1", port), timeout=30)
    s.sendall(f"GET {path} HTTP/1.1\r\nHost: {HOST}\r\n\r\n".encode())
    return s


def get(path, timeout=30):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("GET", path, headers={"Host": HOST})
        r = c.getresponse()
        return r.status, json.loads(r.read())
    finally:
        c.close()


def until(cond, wait=5.0):
    end = time.monotonic() + wait
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


saved, saved_wait = dict(C.ROUTES), server.X_WAIT
lock = threading.Lock()
log: list = []                       # (view key, what)


def note(*x):
    with lock:
        log.append(x)


def seen(*x):
    with lock:
        return log.count(x)


gate = threading.Event()
ROW = {"date": "2026-01-02", "v": 1}


def shared(symbols="", **_):
    """One slow cached fetch, as most views are."""
    def fetch():
        note("fetch", symbols)
        gate.wait(20)
        return [dict(ROW, key=symbols)]
    rows = C.cached(("left", symbols), 600, fetch)
    note("end", symbols)
    return {"results": rows}


def slots_full():
    held = [server._x_slots.acquire(timeout=1) for _ in range(server.X_SLOTS)]
    check(all(held), "the test takes every user place")


def give_back():
    for _ in range(server.X_SLOTS):
        server._x_slots.release()


try:
    C.ROUTES["board"] = shared
    # ---- running when the browser leaves: the place is free at once, the view ends, its answer is in the cache
    a = ask("/x/board?symbols=ONE")
    check(until(lambda: seen("fetch", "ONE") == 1) and free() == 23, "a running view holds a user place")
    a.close()
    t0 = time.monotonic()
    check(until(lambda: free() == 24, 3), f"its browser leaves: the place is free ({free()})")
    check(time.monotonic() - t0 < 1.5, f"at once, not when the view ends ({time.monotonic() - t0:.2f} s)")
    check(seen("end", "ONE") == 0 and server.service_status()["x_slots"] == {"max": 24, "free": 24, "left": 1}, "the view itself goes on, counted apart")
    gate.set()
    check(until(lambda: seen("end", "ONE") == 1) and get("/x/board?symbols=ONE")[1]["results"][0]["key"] == "ONE" and seen("fetch", "ONE") == 1,
          "it ran to its end and the next card is served from its answer, without a second fetch")
    check(until(lambda: server._x_watch.left() == 0), "and nothing is left behind")

    # ---- two people share one slow answer; the first leaves, the second has it
    gate.clear()
    a = ask("/x/board?symbols=TWO")
    until(lambda: seen("fetch", "TWO") == 1)
    got = []
    t = threading.Thread(target=lambda: got.append(get("/x/board?symbols=TWO")))
    t.start()
    until(lambda: free() == 22)
    a.close()
    check(until(lambda: free() == 23), "the first person leaves: one place back")
    gate.set()
    t.join(10)
    check(got and got[0][0] == 200 and got[0][1]["results"][0]["key"] == "TWO" and seen("fetch", "TWO") == 1, "the second gets the answer of the one fetch")

    # ---- the browser leaves while it waits for a place: the view never starts, also when a place comes free later
    slots_full()
    a = ask("/x/board?symbols=THREE")
    time.sleep(0.3)
    a.close()
    time.sleep(0.6)
    give_back()
    time.sleep(0.4)
    check(seen("fetch", "THREE") == 0 and free() == 24, "a request left while waiting never runs")

    # ---- past the pool: views finish the fetch they are in and start no other
    gate.clear()

    def steps(symbols="", **_):
        for part in ("a", "b"):
            try:
                C.cached(("steps", symbols, part), 600, lambda p=part: (note("step", symbols, p), gate.wait(20), 1)[2])
            except C.CompositeError as e:
                note("stopped", symbols, part, contract.kind_of(e))
        left = contract.time_left()
        note("time", symbols, left is not None and left <= 0)
        return {"results": [ROW]}
    C.ROUTES["board"] = steps
    n = admission.FINISH + 6
    socks = []
    for i in range(n):
        socks.append(ask(f"/x/board?symbols=S{i}"))
        until(lambda i=i: seen("step", f"S{i}", "a") == 1)
    for s in socks:
        s.close()
    check(until(lambda: free() == 24, 3) and server._x_watch.left() == n, f"{n} left at once: every user place is free")
    gate.set()
    check(until(lambda: server._x_watch.left() == 0), "all of them end")
    whole = [i for i in range(n) if seen("step", f"S{i}", "b")]
    short = [i for i in range(n) if seen("stopped", f"S{i}", "b", "timeout")]
    check(len(whole) == admission.FINISH and len(short) == 6 and not set(whole) & set(short), f"{admission.FINISH} ran whole, the rest wound down ({len(whole)}, {len(short)})")
    check(all(C.cached(("steps", f"S{i}", "a"), 600, lambda: 2) == 1 for i in range(n)), "the fetch each was in is in the cache all the same")
    check(all(seen("time", f"S{i}", True) for i in short) and all(seen("time", f"S{i}", False) for i in whole), "no outbound call has time left in one that winds down")
    check(all(C.cached(("steps", f"S{i}", "b"), 600, lambda: 3) == 3 for i in short), "a fetch not started is no failure to remember: the next card asks")

    # ---- the cap: beyond LEFT_MAX a view keeps its user place until there is room
    gate.clear()
    C.ROUTES["board"] = shared
    keep, admission.LEFT_MAX = admission.LEFT_MAX, 2
    socks = [ask(f"/x/board?symbols=L{i}") for i in range(4)]
    until(lambda: all(seen("fetch", f"L{i}") for i in range(4)))
    for s in socks:
        s.close()
    until(lambda: free() == 22)
    time.sleep(0.6)
    check(free() == 22 and server._x_watch.left() == 2, f"two over the cap keep their places ({free()})")
    with server._x_watch.lock:
        over = [p for p in server._x_watch.places if p.held]
    check(len(over) == 2 and all(p.left and p.stop for p in over), "but start nothing new either")
    gate.set()
    check(until(lambda: free() == 24), "and give them back at their end")
    admission.LEFT_MAX = keep

    # ---- ten switches in three seconds: nobody is refused and the last ticker takes about as long as one switch
    SLOW, CARDS = 1.5, 5

    def nine(symbols="", **_):
        return {"results": C.cached(("switch", symbols), 600, lambda: (time.sleep(SLOW), [ROW])[1])}
    C.ROUTES["board"] = nine

    def switch(tickers, tag):
        for i in range(tickers):
            if i == tickers - 1:
                t0, out = time.monotonic(), []
                ts = [threading.Thread(target=lambda c=c: out.append(get(f"/x/board?symbols={tag}{i}c{c}")[0])) for c in range(CARDS)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join()
                return time.monotonic() - t0, out
            socks = [ask(f"/x/board?symbols={tag}{i}c{c}") for c in range(CARDS)]
            time.sleep(0.3)
            for s in socks:
                s.close()
    one, st1 = switch(1, "A")
    ten, st10 = switch(10, "B")
    check(st1 == st10 == [200] * CARDS, f"no card is refused ({st10})")
    check(ten < one + 1.0, f"the last of ten tickers is complete in {ten:.2f} s, the only one in {one:.2f} s")

    # ---- the wait for a place is part of the budget
    left = []
    C.ROUTES["board"] = lambda **_: (left.append(contract.time_left()), {"results": [ROW]})[1]
    budget = contract.budget_for("board")
    get("/x/board?symbols=quick")
    slots_full()
    t = threading.Thread(target=get, args=("/x/board?symbols=late",))
    t.start()
    time.sleep(1.2)
    give_back()
    t.join(10)
    check(budget - contract.DEADLINE_RESERVE_S - 0.5 < left[0] <= budget and left[1] <= left[0] - 1.0, f"1.2 s in the queue leaves 1.2 s less ({left})")
    check(contract.time_left() is None and contract.PLACE.get() is None, "nothing leaks into this thread")

    # ---- a view that fails, or a slot refused, with the browser there: as before
    C.ROUTES["board"] = lambda **_: 1 / 0
    check(get("/x/board")[0] == 500 and until(lambda: free() == 24), "a defect gives its place back")
    slots_full()
    server.X_WAIT = 0.3
    st, body = get("/x/board")
    give_back()
    server.X_WAIT = saved_wait
    check(st == 503 and body["error"]["kind"] == "unavailable", "a browser that stays is told the terminal is busy")

    # ---- 200 abandoned requests leave nothing behind
    C.ROUTES["board"] = lambda symbols="", **_: {"results": C.cached(("many", symbols), 600, lambda: (time.sleep(0.4), [ROW])[1])}
    get("/x/board?symbols=warmup")
    until(lambda: server._x_watch.left() == 0)
    time.sleep(0.3)
    threads = threading.active_count()
    for r in range(20):
        socks = [ask(f"/x/board?symbols=M{r}x{i}") for i in range(10)]
        time.sleep(0.05)
        for s in socks:
            s.close()
    check(until(lambda: free() == 24 and server._x_watch.left() == 0, 20), "after 200 abandoned requests every place is free")
    check(until(lambda: threading.active_count() <= threads, 10), f"no thread more than before ({threading.active_count()} of {threads})")
    check(until(lambda: not [s for s in opened if s.fileno() != -1], 5), "no socket of theirs is open")
    check(get("/x/board?symbols=after")[0] == 200, "and the next card is served")
finally:
    gate.set()
    server.X_WAIT = saved_wait
    C.ROUTES.clear()
    C.ROUTES.update(saved)
srv.shutdown()
done("test_abandoned")
