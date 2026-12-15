"""Manual /x/ refresh traverses the cache stack but retains failure protection."""

import datetime as dt
import http.client
import json
import threading
import time
from unittest.mock import patch

from _common import check, done
from _fixtures import FakeResponse

import composite as C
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
    conn = http.client.HTTPConnection(*httpd.server_address, timeout=5)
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
