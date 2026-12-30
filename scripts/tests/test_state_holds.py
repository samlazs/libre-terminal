"""Another program holds the saved work for some seconds: real Windows file holds, against the service and in live windows."""
import contextlib
import ctypes
import http.client
import json
import subprocess
import sys
import threading
import time

from _common import TMP_LOCAL, browser_server, check, done
import _windows
from _browser import find_browser
import server
import state_store

NONE, READ = 0, 1
if sys.platform != "win32":
    print("test_state_holds: file holds exist on Windows only")
    done("test_state_holds")
    sys.exit(0)     # lt-allow: Windows only, run_all requires the suite there and knows it is absent elsewhere

kernel = ctypes.WinDLL("kernel32", use_last_error=True)
kernel.CreateFileW.argtypes = [ctypes.c_wchar_p] + [ctypes.c_uint32] * 2 + [ctypes.c_void_p] + [ctypes.c_uint32] * 2 + [ctypes.c_void_p]
kernel.CreateFileW.restype = ctypes.c_void_p
kernel.CloseHandle.argtypes = [ctypes.c_void_p]


def grab(path, share):
    handle = kernel.CreateFileW(str(path), 0x80000000, share, None, 3, 0, None)  # read, open existing
    assert handle != ctypes.c_void_p(-1).value, f"no hold on {path.name}: {ctypes.get_last_error()}"
    return handle


@contextlib.contextmanager
def hold(path, share):
    handle = grab(path, share)
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


@contextlib.contextmanager
def denied(path, rights):
    """Rights that really refuse, for everyone."""
    def icacls(*args):
        subprocess.run(["icacls", str(path), *args], check=True, capture_output=True)
    icacls("/deny", f"*S-1-1-0:({rights})")
    try:
        yield
    finally:
        icacls("/remove:d", "*S-1-1-0")


# ---------------------------------------------------------------- the service
def request(srv, data=None, base="", op="a", action="save", path="/api/state", **more):
    c = http.client.HTTPConnection("127.0.0.1", srv.server_port, timeout=20)
    c.request("PUT" if data is not None else "GET", path, json.dumps(data) if data is not None else None,
              {"Content-Type": "application/json", "X-State-Base": base, "X-State-Op": op, "X-State-Action": action, **more})
    r = c.getresponse()
    body = json.loads(r.read())
    c.close()
    return r.status, body, r.headers


def service():
    server.log = lambda *_: None
    srv = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    def ask(*args, **kw):
        return request(srv, *args, **kw)

    def save(op, **more):
        now = ask()
        return ask({k: v for k, v in now[1].items() if k[0] != "_" or k == "_rev"}, now[2]["X-State-Base"], op, **more)

    def busy(answer, name, what):
        code, body, _ = answer
        check(code == 503 and body.get("busy") and body.get("file") == "local/" + name and "state_unreadable" not in body
              and body["detail"] == "Another program is using your saved work. Trying again.", f"{what}: busy ({code}, {body})")

    _windows.begin()
    check(save("one")[0] == 200, "a save without a hold")
    file, lock = server.STATE_FILE, server.STATE_DIR.parent / ".state-lock"
    now = ask()
    doc, base, before = {**{k: v for k, v in now[1].items() if k[0] != "_"}, "_rev": now[1]["_rev"]}, now[2]["X-State-Base"], file.read_bytes()

    for share, word in ((NONE, "share none"), (READ, "share read")):
        had = len(list(state_store.recovery(server.STATE_DIR).iterdir()))
        with hold(file, share):
            if share == NONE:
                busy(ask(), "state/state.json", f"read, {word}")
            else:
                check(ask()[0] == 200, "a file that others may read is read")
            busy(ask(doc, base, "two", "delete"), "state/state.json", f"save, {word}")
        check(len(list(state_store.recovery(server.STATE_DIR).iterdir())) == had, "a save that did not happen leaves no copy behind")
        with hold(lock, share):
            answer = ask()
            if share == NONE:
                busy(answer, ".state-lock", f"read, lock, {word}")
            else:
                check(answer[0] == 200 and "X-State-Notice" not in answer[2], f"read, lock, {word}: no word about read-only")
            busy(ask(doc, base, "two"), ".state-lock", f"save, lock, {word}")
        check(file.read_bytes() == before and not list(server.STATE_DIR.glob("state.corrupt-*")), f"nothing changed on disk, {word}")
    # A hold that ends within the waiting time is not even seen.
    for path in (file, lock):
        handle = grab(path, READ)
        threading.Timer(0.6, kernel.CloseHandle, (handle,)).start()
        check(save(f"short{path.name[1:5]}")[0] == 200, f"a short hold on {path.name} is waited for")

    # The daily copy is held while the file is damaged: no older one takes its place.
    day = server.STATE_DIR / "state.20990102.bak.json"
    day.write_text(json.dumps({**json.loads(before), "_rev": 10**14, "groups": {"new": {"Symbol": "NEW"}}}), encoding="utf-8")
    (server.STATE_DIR / "state.20990101.bak.json").write_text(json.dumps({**json.loads(before), "_rev": 10**13}), encoding="utf-8")
    good = file.read_bytes()
    file.write_bytes(b"{")
    with hold(day, NONE):
        busy(ask(), "state/" + day.name, "the newest daily copy is held")
        check(file.read_bytes() == b"{", "an older daily copy never replaces the work because of a hold")
    check(ask()[1]["groups"] == {"new": {"Symbol": "NEW"}}, "the newest daily copy is used once it is free")
    # Missing file, held recovery copy: wait, do not offer less.
    file.write_bytes(good)
    save("copy", action="delete")
    for old in server._backups():
        old.unlink()
    file.unlink()
    newest = max(state_store.recovery(server.STATE_DIR).iterdir(), key=lambda p: p.name)
    with hold(newest / "state" / "state.json", NONE):
        answer = ask()
        check(answer[0] == 503 and answer[1].get("busy") and "copy" not in answer[1], f"a held recovery copy is waited for ({answer[1]})")
    lost = ask()
    check(lost[1]["copy"] and lost[1]["missing"], "then it is offered")
    # The answer of a recovery was held up and the page asks once more.
    base = lost[2]["X-State-Base"]
    check(ask({}, base, "back", "recover")[0] == 200 and ask({}, base, "back", "recover")[1]["ok"]
          and ask({}, base, "other", "recover")[0] == 409, "a recovery that was done answers the same again")

    # Really read-only: the mark on the file, and a folder that takes no new file.
    now = ask()
    doc, base, before = {**{k: v for k, v in now[1].items() if k[0] != "_"}, "_rev": now[1]["_rev"]}, now[2]["X-State-Base"], file.read_bytes()

    def refuses(what):
        start = time.monotonic()
        code, body, _ = ask(doc, base, "three")
        check(code == 503 and "read-only" in body["detail"] and not body.get("busy") and time.monotonic() - start < 1,
              f"{what}: read-only, at once ({code}, {body})")
        check(ask()[0] == 200 and file.read_bytes() == before, f"{what}: the work still opens")
    for path in (file, lock):
        path.chmod(0o444)
        refuses(path.name + " marked read-only")
        path.chmod(0o666)
    with denied(server.STATE_DIR, "WD,AD"):
        refuses("folder without the right to write")
    # The file refuses and shows nothing: never "read-only", busy with its name.
    with denied(file, "RD"):
        busy(ask(), "state/state.json", "no right to read")
    check(save("last")[0] == 200 and not list(server.STATE_DIR.glob("*.tmp")), "saving goes on, no test file stays behind")
    srv.shutdown()
    srv.server_close()


# ---------------------------------------------------------------- live windows
COMMON = r"""
  const post = (path, body) => fetch(path, {method: "POST", body: body && JSON.stringify(body)});
  const frameAt = async src => {
    const f = document.createElement("iframe");
    f.style.cssText = "width:1300px;height:800px";
    await new Promise(r => { f.onload = r; f.src = src || "/"; document.body.append(f); });
    const t = f.contentWindow.T, doc = f.contentDocument;
    pages.push({writer: t.writer, frame: f});
    return {t, doc, text: id => doc.getElementById(id).textContent};
  };
  async function real(name, ms, run) {
    try {
      await fetch("/reset", {method: "POST"});
      await Promise.race([run(), wait(ms).then(() => { throw Error("did not end"); })]);
      passed.push(name);
    } catch (e) { failed.push(name + ": " + e.message); }
    pages.forEach(t => { t.writer.close(); t.frame.remove(); });
    pages = [];
  }
  const long = async (what, label, ms) => { for (const end = Date.now() + ms; Date.now() < end; await wait(50)) if (await what()) return; throw Error("never: " + label); };
  const held = async () => (await fetch("/held")).json();
"""
START = r"""  const HOLDS = [["state/state.json", 0, 6], ["state/state.json", 1, 3], [".state-lock", 0, 6], [".state-lock", 1, 3], ["state/state.json", 0, 10], [".state-lock", 0, 10]].filter((x, i) => i % 2 === HALF);
  for (const [file, share, seconds] of HOLDS) await real("start " + [file, share, seconds], 25000, async () => {
    const [seed] = pages = [await page()];
    seed.setPngAttribution(false); await save(seed);
    await post("/hold", {file, share, seconds});
    const p = await frameAt();
    if (!share) {
      await long(() => /Another program is using your saved work\. Trying again\./.test(p.text("banner")), "says so", seconds * 900);          // a slow computer opens the page in three seconds
      await wait(seconds > 6 ? 3000 : 0);           // long after the first four tries
      assert(await held(), "still held");
      assert(!p.t.S.stateBroken && !p.t.S.cur && !p.doc.querySelector(".w") && !p.t.writer.pending(), "waits, draws no default layout");
      assert(!/default layout|read-only|damaged/.test(p.text("banner")), "banner: " + p.text("banner"));
    }
    await p.t.bootReady;
    assert(!p.t.S.stateBroken && p.t.S.state.dashboards["user:fresh"].tabs[0].items.length === 2, "own dashboards");
    assert(!/Another program|read-only/.test(p.text("banner")), "message goes: " + p.text("banner"));
    p.t.setPngAttribution(true);
    await long(async () => !p.t.writer.pending(), "saves again", 15000);
    assert((await read()).ui.pngAttribution === true, "in the file");
  });
"""
SAVE = r"""  for (const [file, share, seconds] of [["state/state.json", 1, 3], ["state/state.json", 0, 3], [".state-lock", 0, 3], [".state-lock", 1, 3], ["state/state.json", 1, 10], [".state-lock", 0, 10]].filter((x, i) => i % 2 === HALF)) await real("save " + [file, share, seconds], 30000, async () => {
    const [a] = pages = [await page()];
    a.setPngAttribution(false); await save(a);
    const had = (await copies()).length;
    await post("/hold", {file, share, seconds});
    a.S.state.private.notes = {ONE: "kept"}; a.saveState();
    const words = () => a.$("#banner").textContent + a.$("#save-status").textContent;
    await long(() => /Another program is using your saved work\. Trying again\..*Not saved, retrying/.test(words()), "says so", 4000);
    assert(!/read-only/.test(words()), words());
    await long(() => !a.writer.pending(), "goes on by itself", 25000);
    assert((await read()).private.notes.ONE === "kept" && a.$("#save-status").textContent === "Saved" && !/Another program/.test(words()), "saved: " + words());
    assert((await copies()).length === had, "no copies of the tries");
  });
"""
REST = r"""  await real("a deletion waits for the file too", 25000, async () => {
    const [a] = pages = [await page()];
    a.setPngAttribution(false); await save(a);
    await post("/hold", {file: "state/state.json", share: 1, seconds: 10});
    assert(await a.deleteOwned("user:fresh"), "deleted: " + a.$("#banner").textContent + a.said);
    assert(!(await read()).dashboards["user:fresh"] && (await copies()).filter(c => c.kind === "delete").length === 1, "with one copy");
  });
  await real("a window that was told of a save while the file was held", 20000, async () => {
    const [a, b] = await two();
    a.setPngAttribution(false); await save(a); await b.writer.refresh();
    a.S.state.private.notes = {ONE: "new"}; a.saveState(); await a.writer.flush();
    await post("/hold", {file: "state/state.json", share: 0, seconds: 3});
    b.frame.contentWindow.dispatchEvent(new Event("focus"));
    await long(() => b.S.state.private.notes && b.S.state.private.notes.ONE === "new", "takes it in by itself", 12000);
    await long(() => !/Another program/.test(b.$("#banner").textContent), "message goes", 3000);
  });
  await real("rights that refuse are named after half a minute", 30000, async () => {
    const [seed] = pages = [await page()];
    seed.setPngAttribution(false); await save(seed);
    await post("/deny");
    const p = await frameAt("/?fast");
    await long(() => /Another program is using/.test(p.text("banner")), "busy first", 4000);
    await long(() => /The file local\/state\/state\.json cannot be used: another program or its rights block it\./.test(p.text("banner")), "names the file", 12000);
    assert(!p.t.S.stateBroken && !p.doc.querySelector(".w"), "still no default layout");
    await post("/allow");
    Array.from(p.doc.querySelectorAll("#banner button")).find(b => b.textContent === "Retry").click();
    await p.t.bootReady;
    assert(p.t.S.state.dashboards["user:fresh"] && !p.t.S.stateBroken, "Retry opens the work");
  });
"""
# Side by side, each part in a process with its own folder and browser. The number is how many scenarios it has.
PARTS = {"start0": (START.replace("HALF", "0"), 3), "start1": (START.replace("HALF", "1"), 3),
         "save0": (SAVE.replace("HALF", "0"), 3), "save1": (SAVE.replace("HALF", "1"), 3), "rest": (REST, 3)}


class Handler(_windows.Handler):
    until = 0.0
    denial = None

    def do_GET(self):
        if self.path == "/held":
            return self._json(200, time.monotonic() < Handler.until)
        if self.path == "/?fast":  # half a minute in three seconds
            page = (server.STATIC / "index.html").read_text(encoding="utf-8").replace("<head>", '<head><script src="/fast.js"></script>', 1)
            return self._send(200, page.encode(), "text/html; charset=utf-8")
        if self.path == "/fast.js":
            return self._send(200, b"(function(){var n=Date.now.bind(Date),s=n();Date.now=function(){return s+(n()-s)*10;};})();", "text/javascript")
        return super().do_GET()

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if self.path in ("/hold", "/deny", "/allow", "/report") else b""
        if self.path == "/hold":
            want = json.loads(body)
            handle = grab(server.STATE_DIR.parent / want["file"], want["share"])
            Handler.until = time.monotonic() + want["seconds"]
            threading.Timer(want["seconds"], kernel.CloseHandle, (handle,)).start()
        elif self.path == "/deny":
            Handler.denial = denied(server.STATE_FILE, "RD")
            Handler.denial.__enter__()
        elif self.path == "/allow":
            Handler.denial.__exit__(None, None, None)
        elif self.path == "/report":
            Handler.report = body.decode()
            ended.set()
        else:
            return super().do_POST()
        return self._json(200, {})


ended = threading.Event()


def windows(cases):
    """In real time, so without the virtual clock of the other suites: the page sends its report."""
    tail = _windows.TAIL.replace("})().catch(", 'await fetch("/report", {method: "POST", body: document.title});\n})().catch(')
    tail = tail.replace('+ e.stack; });', '+ e.stack; return fetch("/report", {method: "POST", body: document.title}); });')
    _windows.PAGE = (_windows.HEAD + COMMON + cases + tail).encode()
    _windows.begin()
    server.log = lambda *_: None
    srv = browser_server(server.ThreadingHTTPServer, Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    browser = subprocess.Popen([find_browser(), "--headless=new", "--disable-gpu", "--disable-extensions", "--no-first-run",
                                "--disable-background-networking", "--disable-background-timer-throttling", "--remote-debugging-port=0",
                                "--window-size=1400,900", "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                                f"--user-data-dir={TMP_LOCAL / 'profile'}", f"http://127.0.0.1:{srv.server_port}/probe"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        check(ended.wait(100), "the browser reports")
    finally:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(browser.pid)], capture_output=True)
        srv.shutdown()
        srv.server_close()
    for part in Handler.report.split(" || "):
        print("  " + part)
    return Handler.report


if len(sys.argv) > 1:
    cases, count = PARTS[sys.argv[1]]
    sys.exit(0 if windows(cases) == f"passed {count}" else 1)
running = {name: subprocess.Popen([sys.executable, __file__, name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8")
           for name in PARTS}
service()
for name, part in running.items():
    out = part.communicate(timeout=120)[0]
    check(part.returncode == 0, f"live windows wait for the file, {name}: {out[-1500:]}")
print("CASE holds")
done("test_state_holds")
