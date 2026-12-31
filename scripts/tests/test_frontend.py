"""Browser-side checks (frontend_checks.js) in headless Microsoft Edge, against a UI server on a free port with a
temporary local/ folder and no data backends. Skipped with a notice when Edge (or Chrome / Chromium) is not installed.

The page is the real index.html with every script, plus frontend_checks.js at the end; its result is read from the DOM.
"""

import contextlib
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from _browser import CAPTURE, REPORT, browser_error, find_browser, headless
from _catalogs import catalog
from _common import ROOT, browser_server, check, done


browser = find_browser()
if not browser:
    print("test_frontend: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to a Chromium browser to run the browser checks)")
    print("test_frontend: 0 checks passed")
    sys.exit(0)

import server  # noqa: E402
import local_paths  # noqa: E402

server.start_state.SEED = local_paths.LOCAL / "no-bundled-set"        # the checks bring their own dashboards: the page starts without any

local_paths.ensure()
STATIC = ROOT / "terminal" / "static"
CHECKS = (ROOT / "scripts" / "tests" / "frontend_checks.js").read_text(encoding="utf-8")
page = (STATIC / "index.html").read_text(encoding="utf-8").replace(
    "<head>", '<head><script src="/__order.js"></script>').replace(
    "</body>", '<script src="/__capture.js"></script><script src="/__checks.js"></script><script src="/__report.js"></script>\n</body>')


base = json.loads((ROOT / "scripts" / "dashboards" / "uid_baseline.json").read_text(encoding="utf-8"))
layouts = {**base.get("earlier", {}), base["rev"]: base["dashboards"]}


def uid_moves():
    """The built-in layouts of today and of every state still in use, for the real run of the page's card moves (null before the first start).
    A card's place today is looked up by what it shows, not by the table of moves."""
    cat = catalog("v5")
    if not cat.exists():
        raise AssertionError("missing V5 layout fixture")
    import build_dashboards as bd
    import xwidgets
    from dashboards import moved as mv
    bd.load = lambda: {"x": xwidgets.widgets(), "v5": json.loads(cat.read_text(encoding="utf-8")), "v4": {}}
    bd.credentials = lambda: set(bd.KEYS.values())
    with contextlib.redirect_stdout(io.StringIO()):
        out = bd.build()
    local_paths.DASHBOARDS_FILE.unlink(missing_ok=True)       # the page of this test starts without built dashboards
    now = mv.layout_sigs(out["dashboards"])
    revs, states = list(mv.MOVED_UIDS), []
    for first, layout in layouts.items():
        cards = {}
        for did, old in layout.items():
            for u, s in old.items():
                at = [t for t, x in now.get(did, {}).items() if x == s and old.get(t) != s]
                if now.get(did, {}).get(u) == s:
                    at = [u]
                if len(at) < 2 and list(old.values()).count(s) == 1:             # one of a kind: its place today is certain
                    cards.setdefault(did, {})[u] = at[0] if at else None
        states.append({"rev": revs[revs.index(first) - 1] if first in revs else revs[-1],
                       "unchanged": first not in revs, "cards": cards})
    dash = [{"id": d["id"], "tabs": [{"id": t["id"], "items": [{"uid": i["uid"]} for i in t["items"]]} for t in d["tabs"]], "moved": d.get("moved", [])}
            for d in out["dashboards"] if d["id"].startswith("d:")]
    return {"rev": out["layoutRev"], "dashboards": dash, "states": states}


moves = uid_moves()
moves["golden"] = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (ROOT / "scripts/tests/fixtures").glob("*.json")
                   if p.stem.startswith(("state_", "export_"))}
SCRIPTS = {
    # Only synchronous reads during script evaluation constrain the order of the page scripts.
    "/__order.js": """
        window.__earlyReads = [];
        window.T = new Proxy({}, {
          get(target, name) {
            const script = document.currentScript;
            if (script && script.src.includes("/static/") && !(name in target))
              window.__earlyReads.push(script.src.split("/").pop() + " reads T." + String(name));
            return target[name];
          }
        });
    """,
    "/__capture.js": CAPTURE,
    "/__checks.js": "window.__uidMoves = " + json.dumps(moves) + ";\ntry {\n" + CHECKS + "\n} catch (e) { window.__fcError = String(e && e.message || e); }\n",
    "/__report.js": REPORT,
}


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__checks.html":
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if path in SCRIPTS:
            return self._send(200, SCRIPTS[path].encode("utf-8"), "application/javascript; charset=utf-8")
        if path == "/api/services":
            return self._json(200, {"dashboards": {"shown": "built"}})
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": []}, {"X-Dashboards": "built"})
        if path == "/api/config":            # no data backends in this test: only the terminal's own views
            return self._json(200, {"product": "Test", "backends": [{"id": "x", "name": "Terminal views", "url": ""}],
                                    "budgets": server.contract.client_budgets()})       # the route timeouts, as the real server serves them
        return super().do_GET()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = browser_server(Srv, Handler)
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()

profile = tempfile.mkdtemp(prefix="terminal-edge-")
cmd = headless(profile, "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--enable-precise-memory-info", "--js-flags=--expose-gc",      # heap figures for the long-session check
               "--virtual-time-budget=45000", "--dump-dom", f"http://127.0.0.1:{port}/__checks.html")
try:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    dom = r.stdout or ""
finally:
    httpd.shutdown()
    shutil.rmtree(profile, ignore_errors=True)

m = re.search(r'id="frontend-result">([^<]*)<', dom)
result = m.group(1) if m else f"no result in the page ({browser_error(r.stderr)})"
check(m is not None, "the browser ran the page: " + result)
notes = re.search(r'id="frontend-notes">([^<]*)<', dom)
if notes and notes.group(1):
    print("  " + notes.group(1))
mm = re.match(r"frontend checks: (\d+) passed", result)
check(mm is not None, result)
n = int(mm.group(1))
check(n >= 230, f"all browser checks ran ({n})")
print("CASE page")
if moves and moves["states"]:
    from dashboards import moved as mv
    revs = list(mv.MOVED_UIDS)
    expected = "migration ran " + ",".join(revs[revs.index(first) - 1] if first in revs else revs[-1] for first in layouts)
    check(notes and expected in notes.group(1).split(" | "), "all migration inputs executed")
    print("CASE migration")
else:
    print("test_frontend: migration skipped (missing V5 catalog or migration payload)")
wjs = (STATIC / "widgets.js").read_text(encoding="utf-8")
check('caches.delete("obb-slow-v1")' in wjs and 'caches.open("obb-slow-v1")' not in wjs
      and "slowCacheGet" not in wjs and "slowCachePut" not in wjs,
      "W8: widgets.js retires obb-slow-v1 with one-time caches.delete cleanup")
idx_html = (STATIC / "index.html").read_text(encoding="utf-8")
check('<link rel="icon"' in idx_html, "index.html defines inline icon so browsers do not log 404 /favicon.ico")
# P4-06: one request wrapper, no raw error text in user-visible strings
own = sorted(f.name for f in (ROOT / "scripts/tests").glob("*.py") if f.name != "_browser.py" and '"--' + 'headless' in f.read_text(encoding="utf-8"))
check(not own, f"every browser is started by _browser.headless, without anybody's account: {own}")
src_js = {f.name: f.read_text(encoding="utf-8") for f in STATIC.glob("*.js")}
fetch_calls = [(name, i + 1) for name, txt in src_js.items() for i, line in enumerate(txt.splitlines())
               if re.search(r"(?<![\w.])fetch\(", line) and not line.lstrip().startswith(("*", "//", "/*"))]
check(fetch_calls == [("request.js", next(i + 1 for i, ln in enumerate(src_js["request.js"].splitlines()) if "return fetch(url, init)" in ln))],
      f"fetch( is called only inside T.request ({fetch_calls})")
leaks = [(name, i + 1) for name, txt in src_js.items() for i, line in enumerate(txt.splitlines())
         if re.search(r"\+\s*\(?\s*\w+\s*(?:&&\s*\w+\s*)?\.message|\.message\s*\+(?!\+)", line)]
check(not leaks, f"no user-visible string concatenates e.message ({leaks})")
check(idx_html.index("/static/request.js") < idx_html.index("/static/md.js"), "request.js loads before every script that uses T.request")
# count the browser checks as checks of this file
import _common  # noqa: E402
_common._count[0] += n - 1
done("test_frontend")
