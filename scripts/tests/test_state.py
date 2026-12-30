"""Saved state under write faults: a failed save answers 503, leaves state.json byte-identical and no temp file."""

import errno
import http.client
import json
import os
import re
import threading
import time

from _common import ROOT, check, done

import mcp_server
import server

server.log = lambda _msg: None
srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)      # port 0: the OS picks a free one, no race
srv.daemon_threads = True
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{port}"
SD = server.STATE_DIR


def request(method, path, obj=None, **headers):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
    c.request(method, path, body=json.dumps(obj).encode() if obj is not None else None,
              headers={"Host": HOST, "Content-Type": "application/json", **headers})
    r = c.getresponse()
    body = json.loads(r.read() or b"{}")
    c.close()
    return r.status, body


def put(obj):
    return request("PUT", "/api/state", obj, **{"X-Dashboards": "built"})


def temps():
    return sorted(p.name for p in SD.glob("*.tmp*")) if SD.exists() else []


def snapshot():
    return server.STATE_FILE.read_bytes() if server.STATE_FILE.exists() else None


# a first good save, and today's backup already taken (so only state.json is written below)
st, body = put({"v": 2, "dashboards": {}, "watchlists": [{"name": "keep", "symbols": ["AAPL"]}]})
check(st == 200 and body["rev"] == 1, f"first save works ({st})")
st, body = put({"v": 2, "dashboards": {}, "_rev": 1, "watchlists": [{"name": "keep", "symbols": ["AAPL", "SAP.DE"]}]})
check(st == 200 and body["rev"] == 2 and any(SD.glob("state.*.bak.json")), "second save works and takes the daily backup")
before = snapshot()
check(before is not None and temps() == [], "no temporary file after successful saves")

# ---- 1. a full disk while writing state.json
real_fsync, real_replace, real_sleep = os.fsync, os.replace, time.sleep


def enospc(_fd):
    raise OSError(errno.ENOSPC, "No space left on device")


try:
    os.fsync = enospc
    st, body = put({"v": 2, "dashboards": {}, "_rev": 2, "watchlists": [{"name": "lost", "symbols": []}]})
finally:
    os.fsync = real_fsync
check(st == 503 and body["error"]["kind"] == "unavailable" and "No space left" in body["detail"], f"ENOSPC while writing -> 503 ({st}, {body.get('detail')})")
check(snapshot() == before, "state.json is byte-identical after the failed write")
check(temps() == [], f"no temporary file left after the failed write ({temps()})")

# ---- 2. the old file held on all 5 replace attempts (Windows scanner / indexer)
calls = []


def held(src, dst):
    calls.append(dst)
    raise PermissionError(errno.EACCES, "The process cannot access the file because it is being used by another process")


try:
    os.replace = held
    time.sleep = lambda _s: None
    st, body = put({"v": 2, "dashboards": {}, "_rev": 2, "watchlists": [{"name": "lost2", "symbols": []}]})
finally:
    os.replace, time.sleep = real_replace, real_sleep
check(st == 503 and len(calls) == 5, f"replace refused 5 times -> 503 after 5 attempts ({st}, {len(calls)})")
check(snapshot() == before and temps() == [], "state.json byte-identical, no temporary file")

# ---- 3. a transient hold: replace refused twice, then the save goes through
calls.clear()


def held_twice(src, dst):
    calls.append(dst)
    if len(calls) <= 2:
        raise PermissionError(errno.EACCES, "busy")
    return real_replace(src, dst)


try:
    os.replace = held_twice
    time.sleep = lambda _s: None
    st, body = put({"v": 2, "dashboards": {}, "_rev": 2, "watchlists": [{"name": "kept", "symbols": ["MSFT"]}]})
finally:
    os.replace, time.sleep = real_replace, real_sleep
check(st == 200 and body["rev"] == 3 and len(calls) == 3 and temps() == [], "a short hold is retried and the save lands")
before = snapshot()

# ---- 4. the daily backup write fails (new day, full disk): 503, state.json unchanged
for b in SD.glob("state.*.bak.json"):
    b.unlink()
try:
    os.fsync = enospc
    st, body = put({"v": 2, "dashboards": {}, "_rev": 3, "watchlists": []})
finally:
    os.fsync = real_fsync
check(st == 503 and snapshot() == before and temps() == [] and not any(SD.glob("state.*.bak.json")),
      f"backup write fails -> 503, state.json unchanged, no temp or half backup ({st})")
st, body = put({"v": 2, "dashboards": {}, "_rev": 3, "watchlists": []})
check(st == 200 and body["rev"] == 4 and any(SD.glob("state.*.bak.json")), "once the disk has room the next save works and backs up")

# ---- atomic_write on its own: an interrupt mid-write also cleans up
target = SD / "probe.json"
target.write_text("old", encoding="utf-8")


def interrupted(_fd):
    raise KeyboardInterrupt


try:
    os.fsync = interrupted
    try:
        server.atomic_write(target, "new")
    except KeyboardInterrupt:
        pass
finally:
    os.fsync = real_fsync
check(target.read_text(encoding="utf-8") == "old" and temps() == [], "an interrupted write leaves the old file and no temp")
target.unlink()

# ---- old layouts and private state have independent versions and a single optimistic revision
private = {"v": 1, "watchlist": "CANARY", "watchlists": [{"id": "CANARY", "name": "SECRET", "symbols": ["XLIST"]}],
           "peers": {"IBM": ["XPEER"]}, "wlsel": {"d:x:w": "CANARY"}, "recent": [{"s": "XRECENT"}],
           "notes": {"IBM": "XNOTE"}, "checkpoint": {"reviewed_at_utc": "2031-09-17T11:22:33.123Z", "reviewed_symbols": ["ANCHOR"]}}
legacy = {"v": 3, "_rev": 4, "dashboards": {}, **{k: v for k, v in private.items() if k != "v"}}
migrated = server.migrate_state(legacy)
check(server.migrate_state(migrated) == migrated == {"v": 3, "_rev": 4, "dashboards": {}, "private": private}
      and "watchlists" in legacy, "private migration is idempotent, leaves its source and layout version unchanged")
check(put(legacy)[0] == 200 and json.loads(snapshot())["private"] == private, "legacy save normalizes all private sections on disk")
check(put({"v": 4, "_rev": 5, "dashboards": {}, "private": {"v": 1, "wlsel": {}}})[0] == 200,
      "partial private save clears explicit empty sections")
private = {**private, "wlsel": {}}
st, body = request("GET", "/api/state")
check(st == 200 and body["private"] == private and not (body.keys() & server.PRIVATE_SHAPE.keys()),
      "same-origin read preserves omitted sections without duplicate legacy fields")
st, conflict = put(legacy)
check(st == 409 and conflict["state"] == body, "stale revision returns current private state without overwriting")
before = snapshot()
logs = []
server.log = logs.append
for bad in ({"CANARY": "SECRET"}, {"__proto__": {"notes": {"IBM": "SECRET"}}}, {"private": {"v": 2}}, {"private": {"v": True}},
            {"private": {"v": 1, "unexpected": "SECRET"}}, {"private": {"v": 1, "notes": {"A": ["SECRET"]}}},
            {"private": {"v": 1, "checkpoint": {"reviewed_at_utc": "2031-02-31T00:00:00Z", "reviewed_symbols": ["ANCHOR"]}}},
            {"private": {"v": 1, "checkpoint": {**private["checkpoint"], "reviewed_symbols": [1]}}},
            {"private": {"v": 1, "watchlists": [{"id": "x", "name": "x", "symbols": [1]}]}},
            {"dashboards": {"CANARY": {"tabs": "SECRET"}}}, {"ui": {"checkpoint": private["checkpoint"]}},
            {"cardview": {"x": {"y": {"reviewed_symbols": ["ANCHOR"]}}}}, {"groups": {"__proto__": {}}}):
    check(put({"_rev": 6, **bad})[0] == 400 and snapshot() == before, "invalid or misplaced state never reaches disk")
check(request("GET", "/api/state", Origin="http://example.invalid")[0] == 403, "private state is same-origin only")

# No public /x/ view (including the MCP transport) can resolve a private list or checkpoint.
dispatch = server.composite.dispatch
seen = []
private_views = []


def fixture(name, params, fn=None):
    seen.append((name, params))
    private_views.append(getattr(fn, "__name__", None))
    if params.get("symbols") == "FAIL":
        raise ValueError("CANARY private exception")
    return {"results": [], "sources": []}


try:
    server.composite.dispatch = fixture
    answer = mcp_server.query("watchlist", port=port)
    check(seen == [("watchlist", {})] and answer == {"results": [], "sources": []},
          "MCP reads the public view with no implicit private state")
    path = "/api/list-view/watchlist"
    check(request("POST", path, {"symbols": "XLIST"}, Origin="http://example.invalid")[0] == 403
          and request("POST", path, {"symbols": "XLIST", "list": "CANARY"})[0] == 400
          and request("POST", path, {"symbols": "XLIST", **private["checkpoint"]})[0] == 400
          and request("POST", "/api/list-view/snapshot", {})[0] == 404 and len(seen) == 1,
          "list requests reject cross-origin, unlisted views, identifiers and review anchors before dispatch")
    for name, args in (("watchlist", {"symbols": "XLIST"}), ("watchlist", {"symbols": ""}),
                       ("comps", {"symbol": "IBM", "peers": "XPEER"}),
                       ("risk_stats", {"symbol": "IBM", "peers": "XPEER", "benchmark": "SPY", "range": "1Y"})):
        check(request("POST", "/api/list-view/" + name, args)[0] == 200 and seen[-1] == (name, args),
              "local list card passes only explicit data inputs, including empty lists")
    # News for a list: the private view, and no way to it but this page's POST
    path = "/api/list-view/news"
    args = {"symbols": "XLIST,XPEER", "mode": "monitor", "feeds": "all", "hours": "24"}
    check(request("POST", path, args)[0] == 200 and seen[-1] == ("news", args) and private_views[-1] == "list_news"
          and private_views[:-1] == [None] * (len(private_views) - 1), "list news runs the private view on the symbols alone")
    count = len(seen)
    check(request("POST", path, args, Origin="http://example.invalid")[0] == 403
          and all(request("POST", path, bad)[0] == 400 for bad in (
              {"symbols": " "}, {"mode": "top"}, {**args, "list": "CANARY"}, {**args, "name": "CANARY"}, {**args, "notes": "XNOTE"},
              {**args, "symbol": "IBM"}, {"symbols": ["XLIST"]}))
          and request("GET", path + "?symbols=XLIST")[0] in (404, 405) and request("PUT", path, args)[0] in (404, 405) and len(seen) == count,
          "list news refuses other sites, list names, notes, unknown fields and any address that would carry the list")
    request("GET", "/x/news?symbols=XLIST")
    check(private_views[-1] is None, "the public news view never becomes the private one")
    check(request("POST", path, {"symbols": "FAIL"})[0] == 500, "a failing list answers an error")
    path = "/api/list-view/watchlist"
    check(request("POST", path, {"symbols": "FAIL"})[0] == 500 and logs and
          not re.search("CANARY|SECRET|ANCHOR|2031-09|XNOTE|XLIST|XPEER|XRECENT", str(logs)),
          "neither malformed state nor private view exceptions leak into logs")
finally:
    server.composite.dispatch = dispatch

check(server.validate_state({"ui": {"collapsed": {"research": True}}}) is None,
      "research sidebar section can still be collapsed")
future = {**body, "private": {"v": 2, "new": "CANARY"}}
server.atomic_write(server.STATE_FILE, json.dumps(future))
check(request("GET", "/api/state")[0] == 503 and put(body)[0] == 503 and json.loads(snapshot()) == future,
      "unsupported private version cannot be overwritten or silently rolled back to an older daily copy")

# ---- no other writer of files under local/state in server.py
src = (ROOT / "terminal" / "server.py").read_text(encoding="utf-8")
writers = [n + 1 for n, ln in enumerate(src.splitlines()) if re.search(r"write_text|write_bytes|open\(.*['\"][wa]b?['\"]", ln)]
aw = src.index("def atomic_write")
aw_lines = range(src[:aw].count("\n") + 1, src[:aw].count("\n") + 30)
check(writers and all(n in aw_lines for n in writers), f"atomic_write is the only file writer in server.py ({writers})")
srv.shutdown()

done("test_state")
