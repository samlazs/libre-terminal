"""Live windows on one saved file: the page helpers, the test boards and the service behind them (test_state_share, test_state_restore)."""
import html
import json
import re
import subprocess
import threading
import time

from _common import TMP_LOCAL, browser_server
from _browser import find_browser
import server

HEAD = r"""<!doctype html><title>starting</title><body><script>
(async () => {
  const failed = [], passed = [];
  function assert(value, label) { if (!value) throw Error(label); }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  async function until(what, label) {
    for (let i = 0; i < 400; i++) { const v = await what(); if (v) return v; await wait(10); }
    throw Error("never: " + label);
  }
  const read = async () => (await fetch("/api/state")).json();
  const copies = async () => (await fetch("/api/state/snapshots")).json();
  async function page(desk, tab) {
    const f = document.createElement("iframe");
    f.style.cssText = "width:1300px;height:800px";
    await new Promise(resolve => { f.onload = resolve; f.src = "/"; document.body.append(f); });
    const t = f.contentWindow.T, doc = f.contentDocument;
    await t.bootReady;
    assert(t.S.booted && !t.S.stateBroken, "boot");
    Object.assign(t, {doc, frame: f, said: []});
    t.$ = (q, at) => (at || doc).querySelector(q);
    t.all = (q, at) => Array.from((at || doc).querySelectorAll(q));
    const toast = t.toast;
    t.toast = (m, x) => { t.said.push(m); return toast(m, x); };
    t.press = (label, at) => {
      const b = t.all("button, .opt, .menu-item, .item", at).find(x => x.textContent.trim() === label || x.textContent.trim().startsWith(label));
      assert(b, "button " + label + " in " + (at || doc.body).textContent.slice(-300));
      b.click();
    };
    t.dialog = () => t.all(".modal").at(-1);
    t.more = label => { const menu = t.menu; let items; t.menu = (a, x) => { items = x; }; t.$("#btn-more").click(); t.menu = menu;
      const item = items.find(x => x.label && x.label.startsWith(label)); assert(item, "menu " + label); return item.onClick(); };
    t.cardMenu = uid => {
      const menu = t.menu; let items; t.menu = (a, x) => { items = x; };
      t.all("button", t.$('.w[data-uid="' + uid + '"]')).find(b => b.textContent === "⋯").click(); t.menu = menu;
      return label => items.find(x => x.label === label).onClick();
    };
    t.uids = () => t.all(".w").map(w => w.dataset.uid);
    t.openDashboard(desk || "user:fresh", tab);
    await until(() => t.all(".w table").length === t.all(".w").length, "cards loaded");
    return t;
  }
  async function save(t) {
    await wait(0);                                                   // an Undo begins its save right after the click
    for (let i = 0; i < 6 && t.writer.pending(); ++i) await t.writer.flush();
    assert(!t.writer.pending(), "save");
  }
  const cardsIn = async () => (await read()).dashboards["user:fresh"].tabs[0].items.map(i => i.widgetId + (i.params && i.params.period || ""));
  function add(t, name) {
    if (!t.$(".lib-list")) t.$("#btn-add").click();
    t.all(".lib-item").find(r => r.textContent.includes(name)).click();
  }
  let pages = [];
  async function scenario(name, run, limit) {
    try {
      await fetch("/reset", {method: "POST"});
      await Promise.race([run(), wait(limit || 8000).then(() => { throw Error("did not end"); })]);
      passed.push(name);
    } catch (e) { failed.push(name + ": " + e.message); }
    pages.forEach(t => { t.writer.close(); t.frame.remove(); });
    pages = [];
  }
  async function two(...where) { for (let i = 0; i < 2; i++) pages.push(await page(...(where[i] || []))); return pages; }

"""
TAIL = r"""  document.title = failed.length ? "FAILED " + failed.join(" || ") + " PASSED " + passed.length : "passed " + passed.length;
  await fetch("/report", {method: "POST", body: document.title});
})().catch(e => { document.title = "failure " + e.message + " " + e.stack; });
</script>"""



def card(uid, widget, y, x=0):
    return {"uid": uid, "widgetId": widget, "backend": "x", "x": x, "y": y, "w": 20, "h": 14, "params": {}, "groups": []}


GROUPS = [{"name": "Symbol", "paramName": "symbol", "value": "AAPL"}]
BOARDS = [
    {"id": "d:semis", "name": "Semis", "groups": GROUPS, "tabs": [
        {"id": "main", "name": "Main", "items": [card("s1", "x_one", 0), card("s2", "x_two", 14), card("s3", "x_three", 28), card("s4", "x_two", 42)]},
        {"id": "other", "name": "Other", "items": [card("s5", "x_one", 0)]}]},
    {"id": "d:company", "name": "Company", "groups": GROUPS, "tabs": [{"id": "main", "name": "Main", "items": [card("c1", "x_one", 0)]}]},
]
WIDGETS = {key: {"widgetId": key, "name": name, "description": "", "category": "Test", "endpoint": key.replace("_", "/", 1), "type": "table",
                 "gridData": {"w": 20, "h": 14}, "source": "Test",
                 "params": [{"paramName": "period", "label": "Period", "type": "text", "value": "annual"}],
                 "data": {"table": {"columnsDefs": [{"field": "who", "headerName": "Who"}, {"field": "role", "headerName": "Role"}]}}}
           for key, name in (("x_one", "Insider buys"), ("x_two", "Director trades"), ("x_three", "Bond prices"))}
START = {
    "v": 4, "uidrev": "1.9.2", "_rev": 2,
    "dashboards": {"user:fresh": {"id": "user:fresh", "name": "Fresh", "source": "user", "groups": GROUPS, "tabs": [
        {"id": "ideas", "name": "Ideas", "items": [card("w1", "x_one", 0), card("w2", "x_two", 14)]}, {"id": "more", "name": "More", "items": []}]}},
    "private": {"v": 1, "watchlists": [{"id": "alpha", "name": "Alpha", "symbols": ["ONE"]}, {"id": "beta", "name": "Beta", "symbols": ["TWO"]}],
                "watchlist": "alpha"},
}


class Handler(server.Handler):
    asked = 0

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/probe":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/asked":
            return self._send(200, str(Handler.asked).encode(), "text/plain")
        if path == "/api/config":
            return self._json(200, {"backends": [{"id": "x", "name": "Terminal", "url": ""}], "budgets": server.contract.client_budgets()})
        if path == "/api/services":
            return self._json(200, {"dashboards": {"shown": "built"}})
        if path == "/widgets.json":
            return self._json(200, WIDGETS)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": BOARDS, "layoutRev": "1.9.2"}, {"X-Dashboards": "built"})
        if path in ("/x/one", "/x/two", "/x/three"):
            Handler.asked += 1
            return self._json(200, {"results": [{"who": f"Person {i}", "role": "director" if i == 3 else "officer"} for i in range(12)],
                                    "sources": [{"name": "Test", "url": "https://example.com"}], "as_of": "2026-12-30"})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/report":
            REPORT.append(self.rfile.read(int(self.headers["Content-Length"])).decode())
            return self._json(200, {})
        if self.path == "/reset":
            begin()
            return self._json(200, {})
        if self.path == "/lose":
            server.STATE_FILE.unlink()
            return self._json(200, {})
        if self.path == "/damage":
            server.STATE_FILE.write_bytes(b"{")
            return self._json(200, {})
        return super().do_POST()

    def do_PUT(self):
        SEEN.add(self.headers.get("X-Dashboards"))
        return super().do_PUT()


SEEN = set()
REPORT = []
turn = [0]


def begin():
    """The same saved work for every scenario, in a folder of its own."""
    turn[0] += 1
    server.STATE_DIR = TMP_LOCAL / f"turn{turn[0]}" / "state"
    server.STATE_FILE = server.STATE_DIR / "state.json"
    server.STATE_DIR.mkdir(parents=True)
    server.STATE_FILE.write_text(json.dumps(START), encoding="utf-8")


def run(cases):
    """Every scenario in one browser, each on fresh saved work. Returns the report: "passed N" or what failed."""
    global PAGE
    PAGE = (HEAD + cases + TAIL).encode()
    server.log = lambda *_: None
    begin()
    srv = browser_server(server.ThreadingHTTPServer, Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    REPORT.clear()
    dump = TMP_LOCAL / "dump.html"
    try:
        with open(dump, "wb") as out:
            browser = subprocess.Popen([find_browser(), "--headless=new", "--disable-gpu", "--disable-extensions", "--no-first-run",
                                        "--disable-background-networking", "--disable-background-timer-throttling", "--window-size=1400,900",
                                        "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                                        f"--user-data-dir={TMP_LOCAL / 'profile'}", "--virtual-time-budget=150000", "--dump-dom",
                                        f"http://127.0.0.1:{srv.server_port}/probe"], stdout=out, stderr=subprocess.DEVNULL)
            end = time.monotonic() + 150
            while not REPORT and browser.poll() is None and time.monotonic() < end:
                time.sleep(0.1)
            if browser.poll() is None:                                 # the report is in: the rest of the virtual time is of no use
                browser.kill()
            try:
                browser.wait(20)
            except subprocess.TimeoutExpired:                          # a busy disk holds its end up; what it said is here
                if not REPORT:
                    raise
    finally:
        srv.shutdown()
        srv.server_close()
    title = re.search(r"<title>(.*?)</title>", dump.read_text(encoding="utf-8", errors="replace"), re.S)
    report = REPORT[0] if REPORT else html.unescape(title[1]) if title else "missing browser report"
    for part in report.split(" || "):
        print("  " + part)
    return report
