"""T.request in a real browser against real sockets: cancel and timeout hold until the body has been read (request.js, and
its callers in widgets.js and ai.js). The server sends headers and part of a body, then stalls; it also reports when a
connection was closed. Real time, not virtual time: a headless browser's virtual clock stops while a body is pending.
Skipped with a notice when no Chromium browser is installed."""

import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from _browser import find_browser
from _common import browser_server, check, done

browser = find_browser()
if not browser:
    print("test_request_body: skipped: Microsoft Edge / Chrome not found")
    print("test_request_body: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import local_paths  # noqa: E402
import server  # noqa: E402

local_paths.ensure()
answer, got_answer = {}, threading.Event()
closed: dict = {}                     # stalled path -> when its connection was seen closed
opened: dict = {}

JS = r"""
(async function () {
  var out = {}, T = window.T, now = function () { return performance.now(); };
  function settle(p, cap) {           // {ms, name, timedOut} of a promise, or {pending: true} past cap
    var t0 = now();
    return Promise.race([p.then(function (v) { return { ms: now() - t0, value: v === undefined ? null : v }; },
      function (e) { return { ms: now() - t0, name: e && e.name, timedOut: !!(e && e.timedOut), message: String(e && e.message) }; }),
      new Promise(function (r) { setTimeout(function () { r({ pending: true }); }, cap); })]);
  }
  function abortIn(ms) { var c = new AbortController(); setTimeout(function () { c.abort(); }, ms); return c.signal; }
  function read(how) { return function (r) { return r[how](); }; }
  async function group(jobs) { var ks = Object.keys(jobs), rs = await Promise.all(ks.map(function (k) { return jobs[k](); })); ks.forEach(function (k, i) { out[k] = rs[i]; }); }
  try {
    await group({
      abort_headers: function () { return settle(T.request("/stall/none/a", { timeout: 0, signal: abortIn(300) }), 3000); },
      abort_body: function () { return settle(T.request("/stall/body/b", { timeout: 0, signal: abortIn(400) }).then(read("text")), 3000); },
      timeout_text: function () { return settle(T.request("/stall/body/c", { timeout: 700 }).then(read("text")), 3000); },
      timeout_json: function () { return settle(T.requestJSON("/stall/body/d", { timeout: 700 }), 3000); }
    });
    await group({
      timeout_blob: function () { return settle(T.request("/stall/body/e", { timeout: 700 }).then(read("blob")), 3000); },
      timeout_buffer: function () { return settle(T.request("/stall/body/f", { timeout: 700 }).then(read("arrayBuffer")), 3000); },
      unread: function () { return settle(T.request("/stall/body/g", { timeout: 500 }).then(function (r) { return r.status; }), 3000); },
      stream_abort: function () {
        return settle(T.request("/stall/stream/h", { timeout: 0, signal: abortIn(600) }).then(async function (r) {
          var rd = r.body.getReader(), n = 0;
          for (;;) { var x = await rd.read(); if (x.done) return n; n++; window.__chunks = n; }
        }), 3000);
      }
    });
    out.chunks_at_abort = window.__chunks;
    await group({
      stream_timeout: function () {
        return settle(T.request("/stall/stream/i", { timeout: 600 }).then(async function (r) {
          var rd = r.body.getReader(); for (;;) { if ((await rd.read()).done) return 1; } }), 3000);
      },
      stream_end: function () {        // a stream that ends clears its timer: no error, and nothing fires later
        return settle(T.request("/ok", { timeout: 500 }).then(async function (r) {
          var rd = r.body.getReader(), n = 0; for (;;) { var x = await rd.read(); if (x.done) return n; n += x.value.length; } }), 3000);
      },
      whole: function () { return settle(T.requestJSON("/ok", { timeout: 2000 }), 3000); },
      bad_json: function () { return settle(T.requestJSON("/notjson", { timeout: 2000 }), 3000); },
      nobody: function () { return settle(T.request("/empty", { timeout: 2000 }).then(function (r) { return r.text().then(function (t) { return [r.status, t]; }); }), 3000); }
    });
    // the page's own reader (widgets.js): the slot comes back and the next card of that service is served
    var host = "self", s = T._reqSlots.slots;
    T.setBudgets({ default_ms: 700, files_ms: 700, views: {}, patterns: [] });
    out.five = await Promise.all([1, 2, 3, 4, 5, 6, 7].map(function (i) { return settle(T.getJSON("/stall/body/card" + i, true), 6000); }));
    out.next = await settle(T.getJSON("/ok", true), 2000);
    out.slots_held = s[host] ? s[host].n : 0;
    out.cancel_card = await settle(T.getJSON("/stall/body/cardx", true, abortIn(250)), 3000);
    // the listeners a finished request leaves on its caller's signal
    var ctl = new AbortController(), on = 0, off = 0, add = ctl.signal.addEventListener, rem = ctl.signal.removeEventListener;
    ctl.signal.addEventListener = function () { on++; return add.apply(this, arguments); };
    ctl.signal.removeEventListener = function () { off++; return rem.apply(this, arguments); };
    await T.requestJSON("/ok", { signal: ctl.signal });
    out.listeners = [on, off];
  } catch (e) { out.error = String(e && e.stack || e); }
  await fetch("/__answer", { method: "POST", body: JSON.stringify(out) });
})();
"""
PAGE = ('<!doctype html><meta charset="utf-8"><body><script src="/static/request.js"></script>'
        '<script src="/static/widget_frame.js"></script>'
        '<script src="/static/widgets.js"></script><script src="/__t.js"></script></body>')


class Handler(server.Handler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        answer.update(json.loads(self.rfile.read(n)))
        self._send(200, b"ok", "text/plain")
        got_answer.set()

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__p.html":
            return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        if path == "/__t.js":
            return self._send(200, JS.encode(), "application/javascript")
        if path == "/ok":
            return self._send(200, b'{"ok": true}', "application/json")
        if path == "/notjson":
            return self._send(200, b"{broken", "application/json")
        if path == "/empty":
            return self._send(204, b"", "text/plain")
        if path.startswith("/stall/"):
            return self._stall(path)
        return super().do_GET()

    def _stall(self, path):
        """Headers (or none) and a first part, then nothing, until the page goes away or 12 s pass."""
        self.close_connection = True
        opened[path] = time.monotonic()
        if "/none/" not in path:
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", "100000")
            self.end_headers()
            self.wfile.write(b'{"results": [' + b" " * 2000)
            self.wfile.flush()
        self.connection.settimeout(0.1)
        end = time.monotonic() + 12
        while time.monotonic() < end:
            try:
                if "/stream/" in path:
                    self.wfile.write(b"data: x\n\n")
                    self.wfile.flush()
                if self.connection.recv(1) == b"":
                    break
            except TimeoutError:
                continue  # lt-allow: nothing came within 0.1 s, which is what a page that still waits looks like; the loop ends after 12 s
            except OSError:
                break
        else:
            return
        closed[path] = time.monotonic()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = browser_server(Srv, Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
profile = tempfile.mkdtemp(prefix="terminal-edge-")
proc = subprocess.Popen([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                         "--disable-background-timer-throttling", "--remote-debugging-port=0", f"--user-data-dir={profile}",
                         f"http://127.0.0.1:{httpd.server_address[1]}/__p.html"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    came = got_answer.wait(60)
    time.sleep(0.5)
finally:
    proc.terminate()
    try:
        proc.wait(10)
    except subprocess.TimeoutExpired:
        proc.kill()
    httpd.shutdown()
    shutil.rmtree(profile, ignore_errors=True)

check(came and "error" not in answer, f"the browser ran the page: {answer.get('error') or came}")
a = answer


def ended(key, name, low, high):
    r = a[key]
    check(not r.get("pending"), f"{key}: ends (still pending after 3 s)")
    check(r.get("name") == name and low <= r["ms"] <= high, f"{key}: {name} after {low}-{high} ms ({r})")


ended("abort_headers", "AbortError", 250, 1500)
ended("abort_body", "AbortError", 350, 1500)
for k in ("timeout_text", "timeout_json", "timeout_blob", "timeout_buffer"):
    ended(k, "TimeoutError", 600, 2000)
    check(a[k]["timedOut"] and a[k]["message"].startswith("No answer after 1 seconds"), f"{k}: the same typed timeout as before the headers")
check(a["unread"].get("value") == 200, "a caller that reads only the status gets it")
ended("stream_abort", "AbortError", 500, 2000)
check(a["chunks_at_abort"] >= 1, "the event stream was being read when it was cancelled")
ended("stream_timeout", "TimeoutError", 500, 2000)
check(a["stream_end"].get("value") == 12 and a["whole"].get("value") == {"ok": True}, f"whole bodies read as before ({a['stream_end']}, {a['whole']})")
check(a["bad_json"].get("name") == "SyntaxError", "a damaged body is a parse error, not a timeout")
check(a["nobody"].get("value") == [204, ""], "an answer without a body reads as empty")
for path in ("/stall/none/a", "/stall/body/b", "/stall/body/c", "/stall/body/g", "/stall/stream/h", "/stall/stream/i"):
    check(path in closed and closed[path] - opened[path] < 3, f"{path}: the connection was closed at the cancel or timeout")
check(all(not r.get("pending") and "No answer after" in r.get("message", "") for r in a["five"]), f"seven stalled cards all end in the timeout ({a['five']})")
check(a["next"].get("value") == {"ok": True} and a["slots_held"] == 0, f"then the next card is served and no slot stays taken ({a['next']}, {a['slots_held']})")
ended("cancel_card", "AbortError", 200, 1500)
check(a["listeners"][0] == a["listeners"][1] == 1, f"a read request leaves nothing on its caller's signal ({a['listeners']})")
done("test_request_body")
