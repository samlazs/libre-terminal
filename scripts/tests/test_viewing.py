"""P3-06: viewing never changes the saved layout, across every tab of every built-in dashboard, in headless Edge.

Each build starts with a disposable local folder and a fresh browser profile. Data requests
answer 503 immediately, so the check exercises layout and preferences offline.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from _common import REAL_LOCAL, ROOT, browser_server, check, done
from _browser import CAPTURE, REPORT, find_browser

cat = {b: REAL_LOCAL / "cache" / f"catalog-{b}.json" for b in ("v5", "v4")}
browser = find_browser()
if not browser or not cat["v5"].exists():
    print("test_viewing: skipped: " + ("no Chromium browser" if not browser else "missing V5 catalog"))
    print("test_viewing: 0 checks passed")
    sys.exit(0)

import contextlib  # noqa: E402
import io  # noqa: E402

import build_dashboards as bd  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402
import xwidgets  # noqa: E402

local_paths.ensure()
defs = {"x": xwidgets.widgets()}
backends = [{"id": "x", "name": "Terminal views", "url": ""}]

STATIC = ROOT / "terminal" / "static"
CHECKS = (ROOT / "scripts" / "tests" / "viewing_checks.js").read_text(encoding="utf-8")
page = (STATIC / "index.html").read_text(encoding="utf-8").replace(
    "</body>", '<script src="/__capture.js"></script><script src="/__checks.js"></script><script src="/__report.js"></script>\n</body>')
# Switching 120 tabs back to back lays the grid out many times in one frame; the browser then reports "ResizeObserver
# loop completed with undelivered notifications", a notice (the observers run next frame), not a page error.
BENIGN = """window.addEventListener("error", function (e) { if (/^ResizeObserver loop/.test(String(e.message))) e.stopImmediatePropagation(); }, true);
"""
SCRIPTS = {"/__capture.js": BENIGN + CAPTURE, "/__report.js": REPORT,
           "/__checks.js": "try {\n" + CHECKS + "\n} catch (e) { window.__fcError = String(e && e.message || e); }\n"}
NO_DATA = {"error": {"kind": "unavailable", "message": "No data in this check.", "retryable": False}, "detail": "No data in this check.", "sources": []}


class Handler(server.Handler):
    def _list_view(self, name):
        self._body(65536)
        return self._json(503, NO_DATA)  # list cards also stay offline when viewing a copy of local state

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__checks.html":
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if path in SCRIPTS:
            return self._send(200, SCRIPTS[path].encode("utf-8"), "application/javascript; charset=utf-8")
        if path == "/api/config":
            return self._json(200, {"product": "Test", "budgets": server.contract.client_budgets(), "backends": backends})
        m = re.match(r"^/__(v5|v4)/(widgets|apps)\.json$", path)
        if m:
            return self._json(200, defs[m.group(1)] if m.group(2) == "widgets" else [])
        if path.startswith(("/x/", "/__v5/", "/__v4/")):
            return self._json(503, NO_DATA)                 # no data: the check is about the layout, not the numbers
        return super().do_GET()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


def view(case):
    httpd = browser_server(Srv, Handler)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    profile = tempfile.mkdtemp(prefix="terminal-edge-")
    cmd = [browser, "--headless=new", "--disable-gpu", "--disable-renderer-backgrounding", "--disable-background-timer-throttling", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
           f"--user-data-dir={profile}", "--virtual-time-budget=240000", "--dump-dom", f"http://127.0.0.1:{port}/__checks.html"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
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
    import _common  # noqa: E402
    _common._count[0] += int(mm.group(1)) - 1
    check(int(mm.group(1)) > 0, "viewing checks executed")
    print("CASE " + case)


for backend, case in (("v5", "first-launch"), ("v4", "legacy")):
    if not cat[backend].exists():
        print(f"test_viewing: {case} skipped (missing {backend.upper()} catalog)")
        continue
    defs[backend] = json.loads(cat[backend].read_text(encoding="utf-8"))
    check(defs[backend], f"{case}: nonempty {backend} catalog")
    backends.append({"id": backend, "name": backend.upper(), "url": "/__" + backend})
    bd.load = lambda: dict(defs, v4=defs.get("v4", {}))
    with contextlib.redirect_stdout(io.StringIO()):
        built = bd.build()
    check(bool(built["layoutRev"]) == (backend == "v5"), f"{case}: expected migration policy")
    view(case)
done("test_viewing")
