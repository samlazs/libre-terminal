"""A saved layout while the page shows dashboards that are not the ones this computer builds: the real page in a headless browser on the real server, with a
layout of someone who also runs the legacy data service and with an edited one. Card ids are places in a set of dashboards, so nothing may move, stamp or
save them from another set (terminal/start_state.py). Skipped with a notice when no Chromium browser is installed."""

import gzip
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
from unittest.mock import patch

from _browser import find_browser
from _common import browser_server, check, done

browser = find_browser()
if not browser:
    print("test_saved_layout: skipped: Microsoft Edge / Chrome not found")
    print("test_saved_layout: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import local_paths  # noqa: E402
import server  # noqa: E402
import start_state  # noqa: E402
from version import VERSION  # noqa: E402

local_paths.ensure()
SEED = json.loads(gzip.decompress(start_state.SEED.read_bytes()))
REV = SEED["layoutRev"]
puts = []
EDIT = """<script>(async function () {
  var T = window.T, end = Date.now() + 20000;
  while (!(T && T.S && T.S.booted) && Date.now() < end) await new Promise(function (r) { setTimeout(r, 50); });
  /*DO*/
})();</script></body>"""
script = [""]


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            page = (server.STATIC / "index.html").read_text(encoding="utf-8")
            return self._send(200, page.replace("</body>", EDIT.replace("/*DO*/", script[0])).encode("utf-8"), "text/html; charset=utf-8")
        if path == "/api/config":            # no data service here: only the terminal's own views
            return self._json(200, {"product": "Test", "backends": [{"id": "x", "name": "Terminal views", "url": ""}], "budgets": server.contract.client_budgets()})
        if path.startswith("/x/") and path != "/x/widgets.json":
            return self._json(502, {"error": {"kind": "upstream", "message": "not in this test"}})
        return super().do_GET()

    def _json(self, code, obj, **kw):
        if self.command == "PUT":
            puts.append((code, obj.get("detail", "")))
        return super()._json(code, obj, **kw)


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = browser_server(Srv, Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
server.log = lambda _m: None


def opened(state, own=None, job="failed", v4=False, keys=(), do=""):
    """Open the page once on this state; (the state on disk before, after, the answers to its saves, which set it was shown)."""
    puts.clear()
    script[0] = do
    for f, content in ((local_paths.DASHBOARDS_FILE, own), (local_paths.RUN_DIR / "dashboards.json", {"state": job}), (server.STATE_FILE, state)):
        f.unlink(missing_ok=True)
        if content is not None:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(content), encoding="utf-8")
    before = server.STATE_FILE.read_bytes()
    profile = tempfile.mkdtemp(prefix="terminal-edge-")
    try:
        with patch.object(start_state, "keys_set", lambda: set(keys), create=True), patch.dict(os.environ, {"TERMINAL_WITH_V4": "1" if v4 else "0"}):
            server._dashboards.__init__(*args)               # as after a new start
            r = subprocess.run([browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", f"--user-data-dir={profile}",
                                "--virtual-time-budget=9000", "--dump-dom", f"http://127.0.0.1:{httpd.server_address[1]}/"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
            shown = start_state.dashboards_status(server._dashboards, *([local_paths.RUN_DIR] if OLD else []))["shown"]
    finally:
        shutil.rmtree(profile, ignore_errors=True)
    check('id="save-status"' in r.stdout and "saved layout unreadable" not in r.stdout, "the page was opened on this layout")
    return json.loads(before), json.loads(server.STATE_FILE.read_bytes()), before == server.STATE_FILE.read_bytes(), list(puts), shown, r.stdout


OLD = not hasattr(start_state, "made_for")               # the code before this rule: these checks fail there, and say what it did
d = server._dashboards
args = (d.path, VERSION, d.log) if OLD else (d.path, d.now, d.run_dir, d.log)
earlier = {**SEED, "app": "1.8.0", "madeFor": {**SEED.get("madeFor", {}), "app": "1.8.0"}}

# ---- someone who also runs the legacy data service: its sets carry no layoutRev, so this state never had a uidrev
V4_STATE = {"v": 4, "_rev": 5, "dashboards": {}, "last": None, "cardview": {"d:markets": {"overview-7": {"sort": "desc"}}}}
for name, own in (("no dashboards built here yet", None), ("those of the version before", {**earlier, "madeFor": {**earlier["madeFor"], "v4": True}}),
                  ("those of this version without the legacy service", SEED)):
    before, after, same, saves, shown, _ = opened(V4_STATE, own=own, v4=True)
    check(same and not saves, f"legacy service, {name}: opening the page saves nothing ({shown}; {saves}; {after.get('uidrev')}, {after.get('cardview')})")
    check(shown == ("missing" if own is None else "earlier"), f"legacy service, {name}: said as {shown}, never the bundled set")
before, after, same, saves, shown, _ = opened(V4_STATE, own=SEED, job="ready", v4=True)
check(shown == "earlier" and same and not saves, f"legacy service that did not come up: the set built without it is none of this setup, though its build ended, and the ids stay as they are ({shown}, {saves})")

# ---- an edited layout without the legacy service: a hidden and a moved card, on the ids of the release before
EDITED = {"v": 4, "_rev": 9, "uidrev": "1.8", "last": None, "private": {"v": 1, "watchlists": [{"id": "a", "name": "A", "symbols": ["AAPL"]}]},
          "dashboards": {"d:markets": {"id": "d:markets", "mode": "overrides", "overrides": {"overview": {"hidden": ["overview-3"], "cards": {"overview-7": {"w": 20}}}}}},
          "cardview": {"d:markets": {"overview-7": {"sort": "desc"}}}}
for name, how, says in (("the bundled set", {}, "bundled"), ("a set of the version before", {"own": earlier, "keys": ["fred_api_key"]}, "earlier"),
                        ("a set built before a key was added", {"own": SEED, "keys": ["fred_api_key"]}, "earlier")):
    before, after, same, saves, shown, dom = opened(EDITED, **how)
    check(shown == says and same and not saves and "Not saved" not in dom, f"edited layout, {name}: opening the page saves nothing and asks for nothing ({shown}; {saves}; {after.get('uidrev')})")
foreign = {**SEED, "madeFor": {**SEED["madeFor"], "keys": ["fmp_api_key", "polygon_api_key"], "packages": "deadbeef1234"}}
for name, own in (("other keys and packages", foreign), ("no note of what it was made for", {k: v for k, v in SEED.items() if k != "madeFor"})):
    before, after, same, saves, shown, _ = opened(EDITED, own=own, job="ready", keys=["fred_api_key"])
    check(shown == "earlier" and same and not saves, f"edited layout, a set with {name} and a finished build: nothing is moved or saved ({shown}; {saves}; {after.get('uidrev')})")
HIDE = "T.S.state.cardview['d:markets']['overview-1'] = { flip: true }; T.saveState();"
before, after, same, saves, shown, dom = opened(EDITED, own=earlier, keys=["fred_api_key"], do=HIDE)
check(same and not saves and "The dashboards could not be prepared" in dom and ">Not saved <" in dom, f"a card changed there: not saved, and the page says why ({saves})")
before, after, same, saves, shown, dom = opened(EDITED, own=earlier, keys=["fred_api_key"], do="T.S.state.ui.pngAttribution = false; T.saveState();")
check(saves and saves[-1][0] == 200 and after["ui"]["pngAttribution"] is False, f"what says nothing about cards is saved ({saves})")
check([after.get(k) for k in ("dashboards", "cardview", "uidrev", "v")] == [EDITED[k] for k in ("dashboards", "cardview", "uidrev", "v")], "and leaves the layout as it was")
CURRENT = {**EDITED, "uidrev": REV}
before, after, same, saves, shown, dom = opened(CURRENT, do=HIDE, job="building")
check(shown == "bundled" and same and not saves and "The dashboards are still being prepared" in dom and "Not saved, retrying" in dom, f"on the bundled set a changed card waits, and the page says so ({shown}, {saves})")


def put(state, name):
    """One save as an open page sends it, whatever this server remembers."""
    req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_address[1]}/api/state", json.dumps(state).encode(), {"Content-Type": "application/json", **({"X-Dashboards": name} if name else {})}, method="PUT")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


# ---- two tabs: A got the earlier set, then the build ends and B loads the built one. What A may save depends on what A got.
ROWS = {"cardview": {"d:markets": {"overview-1": {"flip": True}}}}
for again in (False, True):
    opened(CURRENT, own=SEED, job="ready")                      # tab B
    if again:
        server._dashboards.__init__(*args)                      # the page server was started anew and has served nothing yet
    before = server.STATE_FILE.read_bytes()
    now = json.loads(before)
    check([put({**now, **ROWS}, name) for name in ("earlier", "bundled", "missing", None)] == [400] * 4 and server.STATE_FILE.read_bytes() == before,
          f"two tabs{', new page server' if again else ''}: a card changed on another set than the built one is refused, the file is untouched")
    check(put({**now, "private": {**now["private"], "notes": {"AAPL": "x"}}}, "earlier") == 200, "a note from there is saved")
    check(put({**json.loads(server.STATE_FILE.read_bytes()), **ROWS}, "built") == 200, "and so is the card from the built set")

# ---- a layout from before version 4, a full copy of its dashboards: moved to today's form only against the set built here
tab = next(t for x in SEED["dashboards"] if x["id"] == "d:markets" for t in x["tabs"])
COPY = {"v": 2, "_rev": 3, "last": None, "dashboards": {"d:markets": {"id": "d:markets", "name": "Markets", "edited": True, "tabs": [{**tab, "edited": True, "items": [{**tab["items"][0], "h": tab["items"][0]["h"] + 3}, *tab["items"][1:]]}]}}}
before, after, same, saves, shown, _ = opened(COPY)
check(shown == "bundled" and same and not saves, f"an old full copy is not converted from the bundled set ({shown}, {saves})")

# ---- and on the set built here everything is as before: the ids are moved once, stamped and saved
before, after, same, saves, shown, _ = opened(EDITED, own=SEED, job="ready")
check(shown == "built" and saves and saves[-1][0] == 200 and after["uidrev"] == REV, f"built: the saved ids are moved and stamped ({shown}, {saves}, {after.get('uidrev')})")
before, after, same, saves, shown, _ = opened(COPY, own=SEED, job="ready")
check(saves and saves[-1][0] == 200 and after["v"] == 4 and after["dashboards"]["d:markets"]["mode"] == "overrides", f"built: an old full copy is converted ({saves})")
httpd.shutdown()
done("test_saved_layout")
