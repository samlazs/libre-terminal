"""Slow cards never hold up the page's own requests, and a card that is left, hidden or replaced gives its request up: in the page and in the
server. A real browser and real connections in real time: views that take seconds, an open question of the chat, an answer of the assistant."""
import json
import subprocess
import threading
import time

import _page
from _browser import find_browser
from _common import TMP_LOCAL, browser_server, check, done
import _windows
import admission
import server

N = 24                                            # cards of the tab
DEFS = {f"x_slow{i}": {**_page.WIDGETS["x_two"], "widgetId": f"x_slow{i}", "name": f"Slow {i}", "endpoint": f"x/slow{i}"} for i in range(N)}
BOARDS = [{"id": "d:big", "name": "Big", "groups": [], "tabs": [
    {"id": "main", "name": "Main", "items": [_windows.card(f"b{i}", f"x_slow{i}", (i // 2) * 14, (i % 2) * 20) for i in range(N)]},
    {"id": "other", "name": "Other", "items": []}]}]
now = {"slow": 4.0}
running: dict = {}                                # view -> how many run now
gone: list = []                                   # views whose browser left
answer, got = {}, threading.Event()


class Handler(_page.Handler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/widgets.json":
            return self._json(200, DEFS)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": BOARDS, "layoutRev": "1.9.2"}, {"X-Dashboards": "built"})
        if path.startswith("/x/slow"):
            return self.slow(path)
        if path == "/api/chat/feed":
            time.sleep(6)
            return self._json(200, {"events": [], "cursor": 0})
        if path == "/x/search":
            return self._json(200, {"results": [{"symbol": "AAPL", "name": "Apple"}]})
        if path == "/running":
            return self._json(200, {"now": sum(running.values()), "gone": len(gone)})
        return super().do_GET()

    def slow(self, path):
        running[path] = running.get(path, 0) + 1
        try:
            end = time.monotonic() + now["slow"]
            while time.monotonic() < end:
                if admission.gone(self.connection):
                    gone.append(path)
                    self.close_connection = True
                    return None
                time.sleep(0.05)
        finally:
            running[path] -= 1
        return self._json(200, {"results": [{"who": f"Person {i}", "role": "x"} for i in range(9)], "sources": [{"name": "Test"}], "as_of": "2026-12-30"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        if self.path == "/answer":
            answer.update(json.loads(self.rfile.read(length)))
            got.set()
            return self._json(200, {})
        if self.path == "/slow":
            now["slow"] = float(self.rfile.read(length))
            return self._json(200, {})
        if self.path == "/api/ai/chat":
            self.rfile.read(length)
            time.sleep(6)
            return self._json(200, {})
        return super().do_POST()


JS = r"""<!doctype html><title>x</title><body><script>(async () => {
  const out = {}, wait = ms => new Promise(r => setTimeout(r, ms));
  const until = async (f, ms) => { for (const end = performance.now() + (ms || 8000); performance.now() < end; await wait(20)) if (await f()) return true; return false; };
  try {
    const f = document.createElement("iframe"); f.style.cssText = "width:1300px;height:900px"; document.body.append(f);
    await new Promise(r => { f.onload = r; f.src = "/"; });
    const w = f.contentWindow, T = w.T, state = async () => (await fetch("/running")).json(), slow = s => fetch("/slow", {method: "POST", body: String(s)});
    await T.bootReady;
    const took = async p => { const t = performance.now(); await p; return Math.round(performance.now() - t); };
    const ends = [];                                                    // the chat's question and an answer of the assistant are open
    const stop = new AbortController();
    ends.push(T.requestJSON("/api/chat/feed?cursor=0&wait=25&scope=all", {signal: stop.signal, timeout: 40000}).catch(() => 0));
    ends.push(T.request("/api/ai/chat", {method: "POST", timeout: 0, signal: stop.signal, body: "{}"}).then(r => r.text()).catch(() => 0));
    T.openDashboard("d:big"); await wait(500);
    out.busy = (await state()).now;
    out.times = [];
    for (let i = 0; i < 6; i++) {
      out.times.push(["save", await took(T.request("/api/state").then(r => r.text()))], ["services", await took(T.request("/api/services").then(r => r.text()))],
        ["search", await took(T.request("/x/search?query=aap" + i).then(r => r.text()))]);
      await wait(60);
    }
    // left: another tab
    T.openDashboard("d:big", "other");
    out.left = await until(async () => (await state()).now === 0, 2500); out.leftGone = (await state()).gone;
    // replaced and hidden: maximize one card, the others give up; then a card far down the page
    T.openDashboard("d:big", "main"); await until(async () => (await state()).now > 0, 1500);
    const node = uid => T.S.cards.find(c => c.item.uid === uid).node;
    node("b0").querySelector(".w-head").dispatchEvent(new w.MouseEvent("dblclick", {bubbles: true}));
    out.max = await until(async () => { const s = await state(); return s.now <= 1; }, 2500);
    await wait(300); out.maxNow = (await state()).now;
    await slow(.2);
    node("b0").querySelector(".w-head").dispatchEvent(new w.MouseEvent("dblclick", {bubbles: true}));
    out.back = await until(() => ["b0", "b1", "b2", "b3"].every(u => node(u).querySelector("tbody tr")), 9000);
    await slow(4); const wrap = w.document.querySelector("#canvas-wrap");
    T.openDashboard("d:big", "main"); T._dataCache.clear(); T.openDashboard("d:big", "other"); T.openDashboard("d:big", "main"); await wait(400);
    const gone0 = (await state()).gone; await wait(200);
    wrap.scrollTop = 100000; await wait(700);
    out.scrolledGone = (await state()).gone - gone0;
    out.queued = T.places.slots.self.q.length;
    stop.abort(); await Promise.all(ends);
    T.openDashboard("d:big", "other"); await until(async () => (await state()).now === 0, 3000);
    out.held = [T.places.slots.self.n, T.places.slots.self.streams, T.places.slots.self.low, T.places.slots.self.q.length];
  } catch (e) { out.error = String(e && e.stack || e); }
  await fetch("/answer", {method: "POST", body: JSON.stringify(out)});
})()</script>"""

_windows.PAGE = JS.encode()
server.log = lambda *_: None
_windows.begin()
srv = browser_server(server.ThreadingHTTPServer, Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
proc = subprocess.Popen([find_browser(), "--headless=new", "--disable-gpu", "--no-first-run", "--disable-extensions", "--disable-background-timer-throttling",
                         "--inprivate", "--incognito",      # else Edge signs the new profile in, and its own page about that takes the front
                         "--window-size=1400,1000", "--remote-debugging-port=0", f"--user-data-dir={TMP_LOCAL / 'profile'}",
                         f"http://127.0.0.1:{srv.server_port}/probe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    check(got.wait(90), "the page reported")
finally:
    proc.kill()
    srv.shutdown()
print("  " + json.dumps(answer))
check("error" not in answer, answer.get("error"))
check(1 <= answer["busy"] <= 2, f"two streams and two cards share four connections: {answer['busy']}")
worst = max(answer["times"], key=lambda t: t[1])
check(worst[1] < 300, f"saving, services and search answer beside slow cards: slowest {worst}")
check(answer["left"] and answer["leftGone"] >= 1, "a tab that is left ends its requests, in the server too")
check(answer["max"] and answer["maxNow"] <= 1, "covered by a maximized card: they give up")
check(answer["back"], "and load when they are seen again")
check(answer["scrolledGone"] >= 1, "scrolled far away: given up")
check(answer["held"] == [0, 0, 0, 0], f"no place is kept: {answer['held']}")
done("test_page_turns")
