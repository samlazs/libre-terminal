"""Manual /x/ refresh traverses the cache stack but retains failure protection."""

import datetime as dt
import http.client
import json
import threading
import time
import urllib.error
from unittest.mock import patch

from _common import check, done
from _fixtures import FakeResponse

import composite as C
from composite.core import http as http_core
from composite.core.cache import REFRESH_SINCE
import server

calls = []


def upstream(req, *_):
    calls.append((req.full_url, req.get_header("X-terminal-refresh")))
    return FakeResponse(json.dumps({"results": [len(calls)]}).encode())


def view():
    def dataset():
        return C.cached_disk("refresh_test", lambda v: 300, lambda: C.api(C.V5, "test")[0])

    def run():
        with C.cf.ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(lambda _: dataset(), range(2)))

    return {"results": [{"n": n} for n in C.cached("outer", 300, run)],
            "as_of": "2026-12-14", "sources": [C.src("Fixture")]}


def request(force="0"):
    conn = http.client.HTTPConnection(*httpd.server_address, timeout=30)
    try:
        conn.request("GET", "/x/test_refresh", headers={"X-Terminal-Refresh": force})
        response = conn.getresponse()
        body = json.loads(response.read())
        check(response.status == 200 and body["as_of"] == "2026-12-14" and body["sources"], f"valid envelope: {body}")
        return [r["n"] for r in body["results"]]
    finally:
        conn.close()


with patch.dict(C.ROUTES, test_refresh=view), patch.object(C, "_transport", upstream), \
        server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        check(request() == request("true") == [1, 1], "only explicit 1 forces the view")
        check(request("1") == request() == [2, 2], "forced answer replaces warm memory and disk values, one fetch per key")
        C._cache.clear()
        check(request() == [2, 2] and request("1") == [3, 3], "persisted refresh, then another click")
        check([h for _, h in calls] == [None, "1", "1"], "V5 receives refresh through worker pool")
    finally:
        httpd.shutdown()
        thread.join()
    token = REFRESH_SINCE.set(time.monotonic_ns())
    try:
        C.http_json("http://example.invalid/fixture")
        check(calls[-1][1] is None, "no refresh header on external requests")
    finally:
        REFRESH_SINCE.reset(token)


def stale_response(*args):
    return FakeResponse(b'{"results": [1]}', headers={"X-Terminal-Stale": "Fixture copy saved 2026-12-11"})


with patch.object(C, "_transport", stale_response), patch.dict(C.ROUTES, test_refresh=view):
    C.reset_runtime_caches()
    token = REFRESH_SINCE.set(time.monotonic_ns())
    try:
        stale = C.dispatch("test_refresh", {})
    finally:
        REFRESH_SINCE.reset(token)
    check(stale["status"] == "partial" and "Fixture copy saved" in str(stale["notes"]), "V5 stale warning reaches card")
    C.reset_runtime_caches()
    check(view()["results"] == [{"n": 3}, {"n": 3}], "stale answer did not overwrite good disk copy")


def limited():
    errors.append(1)
    raise C.CompositeError("slow down", kind="rate_limited", retry_after=60)


errors = []
C.cached_disk("limited", 3600, lambda: 7)
C.cached("negative", 3600, lambda: 9)
for i in range(2):
    token = REFRESH_SINCE.set(time.monotonic_ns())
    notes = []
    stale_token = C._STALE_NOTES.set(notes)
    try:
        check(C.cached_disk("limited", 3600, limited) == 7 and notes, "saved copy visibly stale after failed refresh")
        try:
            C.cached("negative", 3600, limited)
            check(False, "expected negative cache")
        except C.CompositeError as e:
            check(e.kind == "rate_limited", "failure retains kind")
    finally:
        C._STALE_NOTES.reset(stale_token)
        REFRESH_SINCE.reset(token)
check(len(errors) == 2, "repeat refresh respects both backoff and negative cache")
check(C.cached("negative", 3600, limited) == 9, "ordinary readers keep last good answer")

# ---- what the terminal remembers of a failure holds for cards that load by themselves, never for someone who presses refresh
def click(fn):
    time.sleep(0.03)                             # past the last tick of the clock
    token = REFRESH_SINCE.set(time.monotonic_ns())
    time.sleep(0.03)
    try:
        return fn()
    finally:
        REFRESH_SINCE.reset(token)


def tries(fn, n=1):
    for _ in range(n):
        try:
            return fn()
        except C.CompositeError as e:
            last = e
    return last


for reader in (lambda fn: C.cached("down", 3600, fn), lambda fn: C.cached_disk("down", 3600, fn)):
    C.reset_runtime_caches()
    asked = []

    def broken():
        asked.append(1)
        raise C.CompositeError("HTTP 503", kind="upstream")
    tries(lambda: reader(broken))
    tries(lambda: reader(broken))
    check(len(asked) == 1, "a card that loads by itself does not ask again at once")
    click(lambda: (tries(lambda: reader(broken)), tries(lambda: reader(broken))))
    check(len(asked) == 2, f"a click really asks, once for all that it needs ({len(asked)})")
    check(click(lambda: tries(lambda: reader(lambda: 5))) == 5, "and gets the answer when the source is back")

up = [False]
reached = []


def local(req, *_):
    reached.append(1)
    if not up[0]:
        raise urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
    return FakeResponse(b'{"results": [7]}')


for reader in (lambda fn: C.cached("v5", 3600, fn), lambda fn: C.cached_disk("v5", 3600, fn)):
    def ask():
        return tries(lambda: reader(lambda: C.api(C.V5, "test")[0]))

    def reworded():
        try:
            return C.api(C.V5, "test")[0]
        except C.CompositeError:
            raise C.CompositeError("Yahoo Finance returned no prices.") from None
    with patch.object(C, "_transport", local), patch.object(http_core, "_RETRY_DELAYS", ()):
        C.reset_runtime_caches()
        up[0] = False
        ask()
        up[0], n = True, len(reached)
        check(isinstance(ask(), C.CompositeError) and len(reached) == n, "a closed port: other cards fail at once for a moment")
        check(click(ask) == 7, "a click asks the data service that has just come up")
        for fn in (lambda: ask(), lambda: tries(lambda: reader(reworded))):
            C.reset_runtime_caches()
            [f.unlink() for f in C.CACHE_DIR.glob("v5*.json")]
            up[0] = False
            fn()
            up[0] = True
            began = time.monotonic()
            while isinstance(fn(), C.CompositeError) and time.monotonic() - began < 12:
                time.sleep(0.1)
            check(time.monotonic() - began < 2.5, f"a card that loads by itself is not held back once the service is up ({time.monotonic() - began:.1f} s)")
C.reset_runtime_caches()

start = dt.date(2026, 12, 10)
old = [("2026-12-11", 11.0)]
new = old + [("2026-12-14", 12.0)]
C._sym_hist_save("TEST", "1d", start.isoformat(), old, {})
with patch.object(C, "_fetch_history", return_value={"TEST": new}) as fetch:
    check(C.history(["TEST"], start)["TEST"] == old and not fetch.called, "ordinary history hit")
    token = REFRESH_SINCE.set(time.monotonic_ns())
    try:
        check(C.history(["TEST"], start)["TEST"] == new and fetch.call_count == 1, "refresh bypasses per-symbol cache")
    finally:
        REFRESH_SINCE.reset(token)

done("test_manual_refresh")
