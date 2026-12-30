"""Two installs, two service processes and a browser window that outlives its own install."""
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from _common import ROOT, TMP_LOCAL, browser_server, check, done
from _browser import find_browser
import server

PAGE = r"""<!doctype html><title>installs</title><body><script>
(async () => {
  const words = [];
  function assert(value, label) { if (!value) throw Error(label); }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  const read = async () => (await fetch("/api/state")).json();
  async function page() {
    const f = document.createElement("iframe");
    await new Promise(resolve => { f.onload = resolve; f.src = "/"; document.body.append(f); });
    const t = f.contentWindow.T;
    await t.bootReady;
    assert(t.S.booted && !t.S.stateBroken, "boot");
    t.doc = f.contentDocument;
    t.words = () => t.doc.getElementById("banner").textContent + t.doc.getElementById("save-status").textContent;
    return t;
  }
  async function save(t) {
    for (let i = 0; i < 4 && t.writer.pending(); ++i) await t.writer.flush();
    assert(!t.writer.pending(), "save");
  }
  const first = await page();
  first.setAddressHistory(false);
  await save(first);
  const writes = await page(), looks = await page(), removes = await page();
  assert(!looks.addressHistory(), "choice of the first install");
  await fetch("/swap", {method: "POST"}).catch(() => 0);
  for (let i = 0; ; i++) {
    const name = await fetch("/install").then(r => r.text()).catch(() => "");
    if (name === "B") break;
    assert(i < 300, "second install answers");
    await wait(100);
  }
  const untouched = JSON.stringify(await read());
  writes.S.state.private.notes = {FROM_A: "leak"};
  writes.saveState();
  assert(!await writes.writer.flush(), "a copied install refuses the save");
  assert(JSON.stringify(await read()) === untouched, "nothing is written into the copy");
  assert(writes.words().includes("This is another copy of the app. Reload."), "says which copy: " + writes.words());
  removes.confirm = async m => { words.push(m); return true; };
  removes.toast = m => words.push(m);
  assert(!await removes.deleteOwned("w2", true) && JSON.stringify(await read()) === untouched, "no deletion in the copy");
  const own = await page();
  own.setAddressHistory(true);
  own.S.state.private.notes = {ONLY_B: "b"};
  own.saveState();
  await save(own);
  assert(await looks.writer.refresh(true) === false && !looks.addressHistory() && !(looks.S.state.private.notes || {}).ONLY_B,
         "nothing is adopted from the copy");
  looks.S.state.private.notes = {LATER: "leak"};
  looks.saveState();
  await wait(200);
  const end = await read();
  assert(JSON.stringify(end.private.notes) === '{"ONLY_B":"b"}' && end.ui.addr === true, "still nothing written");
  assert(!/Saving/.test(looks.words()) && /another copy/.test(looks.words()), "a paused window never claims to save");
  assert((await page()).addressHistory(), "reload opens the copy");
  await fetch("/report", {method: "POST", body: "passed"});
})().catch(e => fetch("/report", {method: "POST", body: "failure " + e.message + " " + e.stack}));
</script>"""

CHILD = """
import json, os, sys
sys.path[:0] = ["terminal", "scripts"]
import server
desk = {"id": "d:markets", "name": "Markets", "groups": [], "tabs": [{"id": "overview", "name": "overview", "items": []}]}
server.log = lambda *_: None


class Handler(server.Handler):
    def do_GET(self):
        if self.path == "/probe":
            return self._send(200, open(os.environ["PROBE"], "rb").read(), "text/html; charset=utf-8")
        if self.path == "/install":
            return self._send(200, os.environ["INSTALL"].encode(), "text/plain")
        if self.path == "/api/config":
            return self._json(200, {"backends": [], "budgets": server.contract.client_budgets()})
        if self.path == "/api/services":
            return self._json(200, {"dashboards": {"shown": "built"}})
        if self.path == "/api/dashboards":
            return self._json(200, {"dashboards": [desk], "layoutRev": "1.9.2"}, {"X-Dashboards": "built"})
        return super().do_GET()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        print(self.path, json.dumps(body), flush=True)
        self._send(200, b"ok", "text/plain")


srv = server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler)
print("ready", flush=True)
srv.serve_forever()
"""

probe = TMP_LOCAL / "probe.html"
probe.write_text(PAGE, encoding="utf-8")
running = []


def port():
    srv = browser_server(server.ThreadingHTTPServer, server.Handler)
    srv.server_close()
    return srv.server_port


def start(root, at):
    child = subprocess.Popen([sys.executable, "-c", CHILD, str(at)], cwd=ROOT, stdout=subprocess.PIPE, text=True,
                             env=dict(os.environ, TERMINAL_LOCAL_DIR=str(root), INSTALL=root.name, PROBE=str(probe)))
    running.append(child)
    assert child.stdout.readline().strip() == "ready"
    return child


def stop(child):
    child.kill()
    child.wait(10)
    child.stdout.close()


def call(at, path="/api/state", doc=None, base="", op="x", action="save"):
    c = http.client.HTTPConnection("127.0.0.1", at, timeout=20)
    c.request("GET" if doc is None else "PUT", path, None if doc is None else json.dumps(doc),
              {"Content-Type": "application/json", "X-State-Base": base, "X-State-Op": op, "X-State-Action": action})
    r = c.getresponse()
    out = r.status, json.loads(r.read()), r.getheader("X-State-Base")
    c.close()
    return out


def install(name):
    root = TMP_LOCAL / name
    (root / "state").mkdir(parents=True)
    (root / "state/state.json").write_text(json.dumps({
        "v": 4, "uidrev": "1.9.2", "_rev": 2, "dashboards": {},
        "private": {"v": 1, "watchlists": [{"id": f"w{i}", "name": f"List {i}", "symbols": ["ABC"]} for i in (1, 2)]}}),
        encoding="utf-8")
    return root


try:
    # Two services share one root. One saves and cleans up while the other lists and opens copies.
    shared = install("shared")
    ports = port(), port()
    for p in ports:
        start(shared, p)
    stopping, done_saves = threading.Event(), []

    def writer(at):
        n = 0
        while not stopping.is_set():
            n += 1
            _, doc, tag = call(at)
            doc = {k: v for k, v in doc.items() if not k.startswith("_") or k == "_rev"}
            doc["ui"] = {"collapsed": {f"p{at}": bool(n % 2)}}
            if call(at, doc=doc, base=tag, op=f"{at}-{n}", action="delete")[0] == 200:
                done_saves.append(at)

    def reader(at):
        bad, opened, rounds, end = [], 0, 0, time.monotonic() + 40
        while rounds < 40 or (len(done_saves) <= 5 and time.monotonic() < end):      # a slow computer gets the time it needs, still with both at work
            rounds += 1
            code, rows, _ = call(at, "/api/state/snapshots")
            if code == 503 and rows["error"]["retryable"]:
                continue                                 # "in use, try again" is a true answer when the computer is that busy
            if code != 200 or any(row.get("damaged") for row in rows):
                bad.append((code, rows if code != 200 else [r for r in rows if r.get("damaged")]))
                continue
            for row in rows[:2] + rows[-1:]:
                code, answer, _ = call(at, f"/api/state/snapshots/{row['id']}/work")
                opened += code == 200
                # The oldest copy may leave between the two questions. Then the answer says so.
                if code != 200 and not (answer.get("gone") or answer.get("busy")):
                    bad.append((code, answer))
        return bad, opened

    with ThreadPoolExecutor(4) as pool:
        saving = [pool.submit(writer, p) for p in ports]
        time.sleep(0.5)
        reading = [pool.submit(reader, p).result() for p in ports]
        stopping.set()
        for job in saving:
            job.result()
        saves = len(done_saves)
    check(not any(bad for bad, _ in reading), f"listing and opening while two services save: {reading}")
    check(saves > 5 and sum(n for _, n in reading) > 100, f"both sides made progress ({saves}, {reading})")
    for child in running:
        stop(child)
    running.clear()

    first, at = install("A"), port()
    child = start(first, at)
    browser = subprocess.Popen([find_browser(), "--headless=new", "--disable-gpu", "--disable-extensions", "--no-first-run",
                                "--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                                f"--user-data-dir={TMP_LOCAL / 'installs-profile'}", "--remote-debugging-port=0",
                                f"http://127.0.0.1:{at}/probe"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    running.append(browser)
    guard = threading.Timer(45, lambda: [c.kill() for c in running])
    guard.start()
    try:
        line = child.stdout.readline()
        if line.startswith("/swap"):
            stop(child)
            shutil.copytree(first, TMP_LOCAL / "B")
            child = start(TMP_LOCAL / "B", at)
            line = child.stdout.readline()
        check(line.strip() == '/report "passed"', line.strip() or "no browser report")
    finally:
        guard.cancel()
    copies = call(at, "/api/state/snapshots")[1]
    check(copies and not any(row.get("damaged") or row["earlier"] for row in copies), "the copied install owns its copies")
finally:
    for child in running:
        child.kill()
        child.wait(10)
print("CASE installs")
done("test_state_installs")
