"""Browser-side checks (frontend_checks.js) in headless Microsoft Edge, against a UI server on a free port with a
temporary local/ folder and no data backends. Skipped with a notice when Edge (or Chrome / Chromium) is not installed.

The page is the real index.html with every script, plus frontend_checks.js at the end; its result is read from the DOM.
"""

import re
import shutil
import subprocess
import sys
import tempfile
import threading

from _browser import CAPTURE, REPORT, find_browser
from _common import ROOT, browser_server, check, done


browser = find_browser()
if not browser:
    print("test_frontend: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to a Chromium browser to run the browser checks)")
    print("test_frontend: 0 checks passed")
    sys.exit(0)

import server  # noqa: E402
import local_paths  # noqa: E402

local_paths.ensure()
STATIC = ROOT / "terminal" / "static"
CHECKS = (ROOT / "scripts" / "tests" / "frontend_checks.js").read_text(encoding="utf-8")
page = (STATIC / "index.html").read_text(encoding="utf-8").replace(
    "</body>", '<script src="/__capture.js"></script><script src="/__checks.js"></script><script src="/__report.js"></script>\n</body>')
SCRIPTS = {
    "/__capture.js": CAPTURE,
    "/__checks.js": "try {\n" + CHECKS + "\n} catch (e) { window.__fcError = String(e && e.message || e); }\n",
    "/__report.js": REPORT,
}


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__checks.html":
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if path in SCRIPTS:
            return self._send(200, SCRIPTS[path].encode("utf-8"), "application/javascript; charset=utf-8")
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
cmd = [browser, "--headless=new", "--disable-gpu", "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
       "--enable-precise-memory-info", "--js-flags=--expose-gc",      # heap figures for the long-session check
       f"--user-data-dir={profile}", "--virtual-time-budget=30000", "--dump-dom", f"http://127.0.0.1:{port}/__checks.html"]
try:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    dom = r.stdout or ""
finally:
    httpd.shutdown()
    shutil.rmtree(profile, ignore_errors=True)

m = re.search(r'id="frontend-result">([^<]*)<', dom)
tail = (r.stderr or "").strip().splitlines()
result = m.group(1) if m else "no result in the page" + (f" ({tail[-1][:200]})" if tail else "")
check(m is not None, "the browser ran the page: " + result)
notes = re.search(r'id="frontend-notes">([^<]*)<', dom)
if notes and notes.group(1):
    print("  " + notes.group(1))
mm = re.match(r"frontend checks: (\d+) passed", result)
check(mm is not None, result)
n = int(mm.group(1))
check(n >= 230, f"all browser checks ran ({n})")
wjs = (STATIC / "widgets.js").read_text(encoding="utf-8")
check('caches.delete("obb-slow-v1")' in wjs and 'caches.open("obb-slow-v1")' not in wjs
      and "slowCacheGet" not in wjs and "slowCachePut" not in wjs,
      "W8: widgets.js retires obb-slow-v1 with one-time caches.delete cleanup")
idx_html = (STATIC / "index.html").read_text(encoding="utf-8")
check('<link rel="icon"' in idx_html, "index.html defines inline icon so browsers do not log 404 /favicon.ico")
# P4-06: one request wrapper, no raw error text in user-visible strings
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
