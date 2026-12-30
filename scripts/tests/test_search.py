"""Search: the 150 queries of fixtures/search/queries.json, the groups of more.json (a wrong opening fails; `ok` null means that
nothing should open, `ok` [] that the right card does not exist or is not found) and the rules of the choice (search_checks.js), in headless
Microsoft Edge / Chrome on the real page, with the built-in dashboards of this checkout and no data backend.

fixtures/search/cards.json is what search reads of the V5 widget list (names, descriptions, sources, parameter names; one code is written without its at sign), so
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
from collections import Counter

from _browser import CAPTURE, find_browser
from _common import ROOT, browser_server, check, done

sys.stdout.reconfigure(encoding="utf-8")
browser = find_browser()
if not browser:
    print("test_search: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to a Chromium browser to run the browser checks)")
    print("test_search: 0 checks passed")
    sys.exit(0)     # lt-allow: as in every browser suite, only outside strict runs; --strict fails when the browser is missing

import build_dashboards as bd  # noqa: E402
import build_symbols  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402
import xwidgets  # noqa: E402

local_paths.ensure()
HERE = ROOT / "scripts" / "tests"
STATIC = ROOT / "terminal" / "static"
QUERIES = json.loads((HERE / "fixtures" / "search" / "queries.json").read_text(encoding="utf-8"))

MORE = json.loads((HERE / "fixtures" / "search" / "more.json").read_text(encoding="utf-8"))
# fewer right answers than this in a group is a loss
RIGHT = {"review": 76, "fresh": 32, "second": 36}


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

DATA = {**layouts(), "queries": QUERIES, "more": MORE, "tries": tries}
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
    sys.exit(0)     # lt-allow: the --try mode only prints answers for a person; no run of the suites uses it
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
for name, g in answer["groups"].items():
    print(f"  {name}: {sum(g.values())} queries, {g['right']} right, {g['waits']} wait for a choice, {g['miss']} miss, {g['wrong']} open something wrong")
    check(g["right"] >= RIGHT[name], f"{name}: {g['right']} right, at least {RIGHT[name]}")
check(s["median"] < 5, f"a keystroke takes under 5 ms ({s['median']})")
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
lines = [ln.split("\t") for ln in text.splitlines()[1:]]
issuers = Counter((r[1], r[2]) for r in lines if r[2])
check(max(issuers.values()) <= 3, f"no name stands for a row of securities: {issuers.most_common(3)}")
notes = [r[0] for r in lines if build_symbols.PREFERRED.search(r[0]) and r[2]]
check(not notes, f"no preferred, warrant or unit goes by its company's name: {notes[:8]}")
check(not {"SOJC", "DTB", "STRK", "FNGA"} & {r[0] for r in lines}, "notes and baby bonds without a name of their own are left out")

# how the list is made, on a small example
SEC = [("BIG", 1, "BIG BANK CORP"), ("SPY", 2, "SPDR TRUST"), ("BIG-PC", 1, "BIG BANK CORP"), ("BIGN", 1, "BIG BANK CORP"), ("VOLX", 1, "BIG BANK CORP"), ("BIGB", 1, "BIG BANK CORP"), ("FARX", 3, "FAR AWAY CO"),
       ("SMAL", 4, "SMALL CO"), ("SCEP", 5, "POWER EDISON CO"), ("AAA", 6, "PRO TRUST II"), ("BBB", 6, "PRO TRUST II"), ("ABCDY", 7, "FOREIGN AG"), ("ABCDF", 7, "FOREIGN AG")]
LISTED = """ACT Symbol|Security Name|Exchange|CQS Symbol|ETF|Round Lot Size|Test Issue|NASDAQ Symbol
BIG|Big Bank Corporation Class A Common Stock|N|BIG|N|100|N|BIG
BIG$C|Big Bank Corporation Depositary Shares, each representing 1/1000 of a share|N|BIGpC|N|100|N|BIG-C
BIGN|Big Bank Corporation 5.25% Junior Subordinated Notes due 2077|N|BIGN|N|100|N|BIGN
VOLX|Series B Volatility ETN|N|VOLX|N|100|N|VOLX
BIGB|Big Bank Corporation Class B Common Stock|N|BIGB|N|100|N|BIGB
SPY|SPDR Trust|P|SPY|Y|100|N|SPY
FARX|Far Away Company American Depositary Shares each representing four Preferred Shares|N|FARX|N|100|N|FARX
SMAL|Small Company Common Stock|N|SMAL|N|100|N|SMAL
SCEP|Power Edison Company 6.5% Cumulative Preferred Stock|N|SCEP|N|100|N|SCEP
AAA|Pro Ultra Oil|P|AAA|Y|100|N|AAA
BBB|Pro Ultra Gas|P|BBB|Y|100|N|BBB
File Creation Time: 1229202622:00|||||||"""
rows, unsized = build_symbols.merge([{"ticker": t, "cik_str": c, "title": n} for t, c, n in SEC],
                                    build_symbols.read_extra("VOLX|e|Volatility ETN|\nFARX|q|||BIG\nBBB|e|Pro Ultra Gas|"), build_symbols.read_listed([LISTED]), lambda n: n.title())
check([(r[0], r[1]) for r in rows] == [("BIG", "Big Bank Corp Class A"), ("BIGB", "Big Bank Corp Class B"), ("FARX", "Far Away Co"), ("SPY", "Spdr Trust"), ("SMAL", "Small Co"), ("BBB", "Pro Ultra Gas"),
      ("ABCDY", "Foreign Ag"), ("VOLX", "Volatility ETN")], f"shares stay, notes and preferreds go or keep their own name, a large company takes its place: {[(r[0], r[1]) for r in rows]}")
check(unsized == ["SMAL"], f"a listed company of unknown size is named to the maintainer: {unsized}")
check(any("first line" in p for p in build_symbols.problems(text.split("\n", 1)[1])), "a list without its date is refused")
extra = build_symbols.read_extra(build_symbols.EXTRA.read_text(encoding="utf-8"))
missing = [r[0] for r in extra if f"\n{r[0]}\t" not in "\n" + text]
check(not missing, f"every hand-kept security is in the list: {missing}")
done("test_search")
