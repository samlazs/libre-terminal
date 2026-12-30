"""Search: the 150 queries of fixtures/search/queries.json and the rules of the choice (search_checks.js), in headless
Microsoft Edge / Chrome on the real page, with the built-in dashboards of this checkout and no data backend.

fixtures/search/cards.json is what search reads of the V5 widget list (names, descriptions, sources, parameter names), so
the real layouts can be built on any computer. `--table` prints the first result of every query, `--try FILE` looks up
one query per line and prints what comes back.
"""

import contextlib
import gzip
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading

from _browser import CAPTURE, find_browser
from _common import ROOT, browser_server, check, done

sys.stdout.reconfigure(encoding="utf-8")
browser = find_browser()
if not browser:
    print("test_search: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to a Chromium browser to run the browser checks)")
    print("test_search: 0 checks passed")
    sys.exit(0)

import build_dashboards as bd  # noqa: E402
import build_symbols  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402
import xwidgets  # noqa: E402

local_paths.ensure()
HERE = ROOT / "scripts" / "tests"
STATIC = ROOT / "terminal" / "static"
QUERIES = json.loads((HERE / "fixtures" / "search" / "queries.json").read_text(encoding="utf-8"))


def cards():
    """The V5 widget list, as far as search and the layout build read it."""
    raw = json.loads((HERE / "fixtures" / "search" / "cards.json").read_text(encoding="utf-8"))
    return {wid: {**d, "widgetId": wid, "params": [{"paramName": p[0], "value": p[1] if len(p) > 1 else None, **({"options": [{"label": o, "value": o} for o in p[2]]} if len(p) > 2 else {})} for p in d["params"]]} for wid, d in raw.items()}


def layouts():
    """The built-in dashboards as the page gets them, and the few fields of each card definition that search reads."""
    v5, own = cards(), xwidgets.widgets()
    bd.load = lambda: {"x": xwidgets.widgets(), "v5": cards(), "v4": {}}
    bd.credentials = lambda: set(bd.KEYS.values())
    with contextlib.redirect_stdout(io.StringIO()):
        out = bd.build()
    keep = ("name", "description", "source", "category", "subCategory", "titleParam", "titlePrefix", "titleParam2")

    def small(d):
        titled = {d.get("titleParam"), d.get("titleParam2"), "country"} - {None}
        return {**{k: d[k] for k in keep if d.get(k)}, "params": [{"paramName": p["paramName"], "options": p.get("options")} for p in d.get("params", []) if p["paramName"] in titled]}
    return {"dashboards": out["dashboards"], "sections": out["sections"], "defs": {"x": {k: small(d) for k, d in own.items()}, "v5": {k: small(d) for k, d in v5.items()}}}


tries = None
if "--try" in sys.argv:
    with open(sys.argv[sys.argv.index("--try") + 1], encoding="utf-8") as f:
        tries = [ln.rstrip("\r\n") for ln in f if ln.strip()]

DATA = {**layouts(), "queries": QUERIES, "tries": tries}
CHECKS = (HERE / "search_checks.js").read_text(encoding="utf-8")
page = (STATIC / "index.html").read_text(encoding="utf-8").replace(
    "</body>", '<script src="/__capture.js"></script><script src="/__data.js"></script><script src="/__checks.js"></script>\n</body>')
SCRIPTS = {"/__capture.js": CAPTURE, "/__data.js": "window.__search = " + json.dumps(DATA) + ";", "/__checks.js": CHECKS}
answer, arrived = {}, threading.Event()


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/__checks.html":
            return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")
        if path in SCRIPTS:
            return self._send(200, SCRIPTS[path].encode("utf-8"), "application/javascript; charset=utf-8")
        if path == "/api/config":            # no data backends in this test
            return self._json(200, {"product": "Test", "backends": [{"id": "x", "name": "Terminal views", "url": ""}], "budgets": server.contract.client_budgets()})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/__result":
            answer.update(json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")))
            self._send(200, b"ok", "text/plain")
            arrived.set()
            return None
        return super().do_POST()


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = browser_server(Srv, Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()
profile = tempfile.mkdtemp(prefix="terminal-edge-")
# no virtual clock here: the time a keystroke takes is one of the checks
proc = subprocess.Popen([browser, "--headless=new", "--disable-gpu", "--disable-renderer-backgrounding", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
                         "--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1", f"--user-data-dir={profile}", f"http://127.0.0.1:{httpd.server_address[1]}/__checks.html"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    arrived.wait(120)
finally:
    proc.terminate()
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(20)
    httpd.shutdown()
    shutil.rmtree(profile, ignore_errors=True)

check(answer, "the browser ran the page and answered")
check(not answer.get("error"), "the checks ran to the end: " + str(answer.get("error")))
if tries is not None:
    for r in answer["tries"]:
        print(f"\n{r['q']!r}" + ("" if r["first"] else "   (nothing preselected)") + (f"   [{r['hint']}]" if r["hint"] else ""))
        for row in r["rows"]:
            print("   " + ("> " if row["key"] == r["first"] else "  ") + f"{row['score']:<6.4g} {row['key']}  |  {row['text']}")
    sys.exit(0)
if "--table" in sys.argv:
    for r in answer["table"]:
        print(f"{r['id']} {'ok ' if r['ok'] else 'NO '} {r['q'][:32]!r:<34} {r['key'] or '(nothing)':<52} {r['text']}" + ("" if r["ok"] else f"\n        expected {r['want']}   {r['bad']}"))

failed = [r["id"] for r in answer["table"] if not r["ok"]]
for r in answer["table"]:
    if not r["ok"]:
        print(f"  {r['id']} {r['q']!r}: {r['bad']}")
s = answer["stats"]
print(f"  search: {len(QUERIES) - len(failed)} of {len(QUERIES)} queries lead where they should; {s['places']} pages and cards, {s['companies']} securities; list read in {s['load']} ms, index built in "
      f"{s['places_ms']} + {s['companies_ms']} ms; keystroke median {s['median']} ms, 95% {s['p95']} ms, slowest {s['max']} ms ({s['slowest']}) over {s['keystrokes']}")
check(len(answer["table"]) == 150, "all 150 queries were looked up")
check(not failed, "every query leads where it should: " + ", ".join(failed))
for what, ok in answer["checks"]:
    if not ok:
        print("  not so: " + what)
for what, ok in answer["checks"]:
    check(ok, what)
check(len(answer["checks"]) >= 100, f"all browser checks ran ({len(answer['checks'])})")

# the company list
text = (STATIC / "symbols.tsv").read_text(encoding="utf-8")
check(build_symbols.problems(text) == [], "the company list is sound: " + str(build_symbols.problems(text))[:300])
print(f"  company list: {len(text.encode('utf-8')):,} bytes, {len(gzip.compress(text.encode('utf-8'), 9)):,} compressed")
extra = build_symbols.read_extra(build_symbols.EXTRA.read_text(encoding="utf-8"))
missing = [r[0] for r in extra if f"\n{r[0]}\t" not in "\n" + text]
check(not missing, f"every hand-kept security is in the list: {missing}")
done("test_search")
