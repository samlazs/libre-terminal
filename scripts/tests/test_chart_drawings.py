"""TradingView drawings saved per ticker (terminal/chart_drawings.py + .js, run_backend install_chart_drawings):
the store's revisions, limits and corrupt-file handling; the endpoint inside the backend's request guard; and the
page script in a headless browser against the real store (restore on open, save on change, interval rebuild,
ticker switch, a second chart of the same ticker merged by drawing id, delete)."""

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import types
from http import server

from _browser import browser_error, find_browser
from _common import ROOT, check, done, make_tmp_dir

import chart_drawings as cd

# ---- store: revisions, conflicts, validation
tmp = make_tmp_dir("drawings-")
st = cd.Store(tmp / "chart-drawings.json")
check(st.get("AAPL") == {"symbol": "AAPL", "rev": 0, "drawings": []}, "a ticker never drawn on: revision 0, no drawings")
check(st.put("AAPL", [], 0) == 0 and not st.path.exists(), "saving nothing for a new ticker writes no file")
line = {"type": "trendline", "t1": 1795388400, "p1": 120.5, "t2": 1795561200, "p2": 126.0, "_lt": "a1"}
check(st.put("AAPL", [line], 0) == 1, "first save: revision 1")
check(st.get("AAPL")["drawings"] == [line] and st.get("AAPL")["rev"] == 1, "read back as saved")
try:
    st.put("AAPL", [line, {"type": "hline", "price": 150.0, "_lt": "h1"}], 0)
    check(False, "a save from revision 0 over revision 1 is refused")
except cd.Conflict as c:
    check(c.current == {"symbol": "AAPL", "rev": 1, "drawings": [line]}, "a stale save gets the stored drawings and revision")
check(st.put("AAPL", [], 1) == 2 and st.get("AAPL") == {"symbol": "AAPL", "rev": 2, "drawings": []},
      "clearing a ticker keeps its revision going (2), so a chart still at 1 cannot bring old drawings back")
st.put("MSFT", [line], 0)
check(cd.Store(st.path).get("MSFT")["drawings"] == [line] and cd.Store(st.path).get("AAPL")["rev"] == 2,
      "a second store (another process) reads the file")
other = cd.Store(st.path)
other.put("MSFT", [], 1)
check(st.get("MSFT") == {"symbol": "MSFT", "rev": 2, "drawings": []}, "a write by another process is picked up")
for bad, why in (("x", "not a list"), ([{"p": 1}], "no type"), ([{"type": ""}], "empty type"),
                 ([{"type": "hline", "price": float("nan")}], "NaN"), ([{"type": "t"}] * 1001, "1001 drawings"),
                 ([{"type": "text", "text": "x" * (300 * 1024)}], "300 KB")):
    try:
        st.put("SPY", bad, 0)
        check(False, f"refused: {why}")
    except cd.Invalid:
        check(st.get("SPY")["rev"] == 0, f"refused and nothing stored: {why}")
for bad_rev in (None, -1, True, "0", 0.0):
    try:
        st.put("SPY", [line], bad_rev)
        check(False, f"rev {bad_rev!r} refused")
    except cd.Invalid:
        check(True, f"rev {bad_rev!r} refused")
check([cd.norm_symbol(s) for s in (" aapl", "^gspc", "EURUSD=X", "BRK-B", "0700.HK", "ES=F")] ==
      ["AAPL", "^GSPC", "EURUSD=X", "BRK-B", "0700.HK", "ES=F"], "tickers normalised to upper case, Yahoo forms kept")
check([cd.norm_symbol(s) for s in ("", "../x", "A/B", "A:B", "A B", "^^^", "<s>", None, "A" * 41)] == [None] * 9,
      "anything that is not a ticker is refused (paths, spaces, markup, 41 characters)")

# a file that cannot be parsed is moved aside, never overwritten
bad_path = tmp / "corrupt" / "chart-drawings.json"
bad_path.parent.mkdir()
bad_path.write_text("{not json", encoding="utf-8")
st2 = cd.Store(bad_path)
check(st2.get("AAPL")["rev"] == 0, "an unreadable file reads as empty")
aside = list(bad_path.parent.glob("chart-drawings.corrupt-*.json"))
check(len(aside) == 1 and aside[0].read_text(encoding="utf-8") == "{not json", "and is kept aside byte for byte")
check(st2.put("AAPL", [line], 0) == 1 and json.loads(bad_path.read_text(encoding="utf-8"))["symbols"]["AAPL"]["rev"] == 1,
      "the next save starts a new file")
check(not list(tmp.rglob("*.tmp")), "no temporary file left behind")

# a file that cannot be read right now (here: a folder in its place) fails the request; it is not taken for corrupt
locked = tmp / "locked" / "chart-drawings.json"
locked.mkdir(parents=True)
check(cd.handle("GET", "symbol=AAPL", b"", "", cd.Store(locked))[0] == 503, "a file that cannot be read: GET 503")
check(cd.handle("PUT", "", json.dumps({"symbol": "AAPL", "rev": 0, "drawings": [line]}).encode(), "application/json",
                cd.Store(locked))[0] == 503, "and PUT 503")
check(locked.is_dir() and not list(locked.parent.glob("chart-drawings.corrupt-*")), "nothing moved aside, nothing written over it")

# ---- handle(): the HTTP contract
h = cd.Store(tmp / "h.json")
J = "application/json"
check(cd.handle("GET", "symbol=aapl", b"", "", h) == (200, {"symbol": "AAPL", "rev": 0, "drawings": []}), "GET by ticker")
check(cd.handle("GET", "symbol=..%2Fx", b"", "", h)[0] == 400 and cd.handle("GET", "", b"", "", h)[0] == 400, "GET without a ticker: 400")
put = json.dumps({"symbol": "aapl", "rev": 0, "drawings": [line]}).encode()
check(cd.handle("PUT", "", put, "text/plain", h)[0] == 415, "PUT must be JSON (a form post from another page cannot write)")
check(cd.handle("PUT", "", put, J, h) == (200, {"symbol": "AAPL", "rev": 1}), "PUT saves and answers the new revision")
check(cd.handle("PUT", "", put, J + "; charset=utf-8", h) == (409, {"symbol": "AAPL", "rev": 1, "drawings": [line]}),
      "a stale PUT: 409 with what is stored")
check(cd.handle("PUT", "", b"[1]", J, h)[0] == 400 and cd.handle("PUT", "", b"\xff", J, h)[0] == 400, "not an object, not UTF-8: 400")
check(cd.handle("PUT", "", b" " * (cd.MAX_BODY + 1), J, h)[0] == 413, "over 512 KB: 413")
check(cd.handle("DELETE", "", b"", "", h)[0] == 405, "other methods: 405")

# ---- the endpoint inside the backend's request guard
sys.path.insert(0, str(ROOT / "scripts"))


class FakeConfig:
    def __init__(self, app):
        self.app = app
        self.loaded_app = None

    def load(self):
        self.loaded_app = self.app


uc = types.ModuleType("uvicorn.config")
uc.Config = FakeConfig
sys.modules.setdefault("uvicorn", types.ModuleType("uvicorn"))
sys.modules["uvicorn.config"] = uc
os.environ["TERMINAL_UI_PORT"] = "6950"
import run_backend as rb  # noqa: E402

rb.UI_PORT = "6950"
reached = []


async def inner(scope, receive, send):
    reached.append(scope["path"])
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"app"})

rb.install_guard("6900")
cfg = FakeConfig(inner)
cfg.load()
guard = cfg.loaded_app
cd._STORE = cd.Store(tmp / "guard.json")


def call(method, query="", body=b"", origin=None, ctype=None, chunks=None):
    sent = []
    headers = [(b"host", b"127.0.0.1:6900")] + ([(b"origin", origin.encode())] if origin else []) + \
        ([(b"content-type", ctype.encode())] if ctype else [])
    msgs = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)] if chunks \
        else [{"type": "http.request", "body": body}]

    async def receive():
        return msgs.pop(0) if msgs else {"type": "http.disconnect"}

    async def send(msg):
        sent.append(msg)
    asyncio.run(guard({"type": "http", "method": method, "path": cd.PATH, "query_string": query.encode(), "headers": headers},
                      receive, send))
    start = next(m for m in sent if m["type"] == "http.response.start")
    hdrs = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    return start["status"], hdrs, b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")


s403, _, _ = call("PUT", body=put, origin="http://evil.example", ctype=J)
check(s403 == 403 and cd._STORE.get("AAPL")["rev"] == 0, "another web page cannot write drawings (403, nothing stored)")
s, hd, b = call("PUT", chunks=[put[:10], put[10:]], origin="http://127.0.0.1:6900", ctype=J)
check(s == 200 and json.loads(b) == {"symbol": "AAPL", "rev": 1} and hd.get("cache-control") == "no-store"
      and hd.get("access-control-allow-origin") == "http://127.0.0.1:6900", "the chart page (backend origin) saves, body in two parts")
s, hd, b = call("GET", "symbol=AAPL")
check(s == 200 and json.loads(b)["drawings"] == [line] and not reached, "GET answers from the store; never reaches OpenBB's app")
s, _, b = call("PUT", chunks=[b"x" * 400_000, b"x" * 200_000], origin="http://127.0.0.1:6900", ctype=J)
check(s == 413, "a body over 512 KB is cut off: 413")

applied = []
fake_tvn = types.SimpleNamespace()


async def _page(symbol="AAPL", interval="1d", theme="dark"):
    return "<html><body><div id=chart></div></body></html>"

fake_tvn.tvchart_widget_html = _page
rb.install_chart_drawings(applied, fake_tvn)
html = asyncio.run(fake_tvn.tvchart_widget_html("SPY"))
check(applied and "__ltChartDrawings" in html and html.endswith("</script></body></html>"), "the chart page carries the script before </body>")

# ---- the page script in a headless browser, against the real store
browser = find_browser()
if not browser:
    print("test_chart_drawings: browser part skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to run it)")
    done("test_chart_drawings")
    sys.exit(0)

store = cd.Store(tmp / "browser.json")
seed = [{"type": "trendline", "t1": 1795388400, "p1": 120.5, "t2": 1795561200, "p2": 126.0, "color": "#2962ff", "_lt": "a1"},
        {"type": "hline", "price": 150.0, "color": "#f23645", "lineWidth": 2, "lineStyle": 0, "_lt": "h1"}]
store.put("AAPL", seed, 0)

HARNESS = r"""
var _drawIdCounter = 0, renders = 0, log = [];
function _tvRenderDrawings() { renders++; }
function _tvDeselectAll() {}
window.__PYWRY_TVCHARTS__ = {}; window.__PYWRY_DRAWINGS__ = {};
function mkChart(sym) {
  var lines = [];
  var series = { lines: lines,
    createPriceLine: function (o) { var pl = { o: o }; lines.push(pl); return pl; },
    removePriceLine: function (pl) { var i = lines.indexOf(pl); if (i >= 0) lines.splice(i, 1); } };
  var entry = { chart: {}, payload: { series: [{ symbol: sym }], interval: "1d" }, seriesMap: { main: series },
                _seriesRawData: { main: [{ time: 1, close: 1 }] } };
  window.__PYWRY_TVCHARTS__.c1 = entry;
  var ds = { drawings: [], priceLines: [], chartId: "c1" };
  window.__PYWRY_DRAWINGS__.c1 = ds;
  return { entry: entry, ds: ds, series: series };
}
function wait(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }
function stored(sym) { return fetch("/_terminal/chart_drawings?symbol=" + sym, { cache: "no-store" }).then(function (r) { return r.json(); }); }
function types(list) { return list.map(function (d) { return d.type; }).join(","); }
(async function () {
  var out = {};
  try {
    // 1. AAPL opens: its two saved drawings come back, the horizontal line with its own price line at index 1
    var c = mkChart("AAPL");
    await wait(2000);
    out.restored = types(c.ds.drawings);
    out.restoredChart = c.ds.drawings.every(function (d) { return d.chartId === "c1" && typeof d._id === "number"; });
    out.priceLine = c.ds.priceLines[1] && c.ds.priceLines[1].priceLine.o.price === 150 && c.ds.priceLines[0].priceLine === null && c.series.lines.length === 1;
    // pywry's eraser reads every entry of priceLines (08-mouse-tools.js _tvClearDrawings): no entry may be missing
    out.eraserSafe = (function () { try { for (var i = 0; i < c.ds.priceLines.length; i++) { var pl = c.ds.priceLines[i];
      var ser = c.entry.seriesMap[pl.seriesId]; } return true; } catch (e) { return String(e); } })();
    var hlineId = c.ds.drawings[1]._id;
    out.noSaveOnLoad = window.__ltChartDrawings.saves;
    // 2. a new drawing is saved
    c.ds.drawings.push({ type: "ray", t1: 1795474800, p1: 121, t2: 1795561200, p2: 125, chartId: "c1", _id: ++_drawIdCounter });
    await wait(2500);
    var s = await stored("AAPL");
    out.afterAdd = [s.rev, types(s.drawings), s.drawings.every(function (d) { return !("chartId" in d) && !("_id" in d) && d._lt; })];
    // 2b. pywry's Clone copies every field, _lt included: the copy gets its own id, both are saved
    var copy = Object.assign({}, c.ds.drawings[0]); copy._id = ++_drawIdCounter; c.ds.drawings.push(copy);
    await wait(2500);
    s = await stored("AAPL");
    out.afterClone = [s.rev, types(s.drawings), new Set(s.drawings.map(function (d) { return d._lt; })).size];
    c.ds.drawings.pop();
    await wait(2500);
    // 2c. back to this tab after another chart saved: the drawings reload and keep pywry's _id (its undo looks them up)
    s = await stored("AAPL");
    await fetch("/_terminal/chart_drawings", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: "AAPL", rev: s.rev, drawings: s.drawings }) });
    document.dispatchEvent(new Event("visibilitychange"));
    await wait(2000);
    out.idKept = [c.ds.drawings[1]._id === hlineId, window.__ltChartDrawings.loads];
    // 2d. an edit right before a rebuild is saved first, then loaded back (not the drawings from before it)
    c.ds.drawings[0].p2 = 127;
    delete window.__PYWRY_DRAWINGS__.c1;
    c = mkChart("AAPL");
    await wait(2000);
    out.editBeforeRebuild = c.ds.drawings[0].p2;
    c.ds.drawings[0].p2 = 126;
    await wait(2500);
    // 3. interval change: the chart is rebuilt with an empty drawing layer; the three drawings come back
    delete window.__PYWRY_DRAWINGS__.c1;
    c = mkChart("AAPL");
    c.entry.payload.interval = "1h";
    await wait(2000);
    out.afterRebuild = types(c.ds.drawings);
    // 4. move the line, then switch to MSFT before the next look: AAPL keeps the move, MSFT opens empty
    c.ds.drawings[1].price = 151;
    var old = c.ds;
    delete window.__PYWRY_DRAWINGS__.c1;
    c = mkChart("MSFT");
    await wait(2500);
    s = await stored("AAPL");
    out.afterSwitch = [s.rev, s.drawings[1].price, c.ds.drawings.length, old.drawings.length];
    // 5. MSFT: draw a line; another chart of MSFT saves a drawing meanwhile; this chart then adds one more
    c.ds.drawings.push({ type: "hline", price: 400, chartId: "c1", _id: ++_drawIdCounter });
    await wait(2500);
    s = await stored("MSFT");
    var otherDrawing = { type: "text", t1: 1795474800, p1: 410, text: "other chart", _lt: "x9" };
    var r = await fetch("/_terminal/chart_drawings", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ symbol: "MSFT", rev: s.rev, drawings: s.drawings.concat([otherDrawing]) }) });
    out.otherSave = r.status;
    c.ds.drawings.push({ type: "vline", t1: 1795561200, chartId: "c1", _id: ++_drawIdCounter });
    await wait(4000);
    s = await stored("MSFT");
    out.merged = [s.rev, types(s.drawings)];
    out.mergedShown = types(c.ds.drawings);
    // 6. delete the first drawing here: saved
    c.ds.drawings.splice(0, 1);
    await wait(2500);
    s = await stored("MSFT");
    out.afterDelete = [s.rev, types(s.drawings)];
    // 7. Symbol Search changes the ticker on the same chart and layer: MSFT's drawings stay MSFT's, NVDA opens empty
    var msftBefore = (await stored("MSFT")).rev;
    c.entry.payload.series[0].symbol = "NVDA";
    await wait(2500);
    out.searchSwitch = [types(c.ds.drawings), (await stored("MSFT")).rev === msftBefore, (await stored("NVDA")).rev];
    c.ds.drawings.push({ type: "hline", price: 90, chartId: "c1", _id: ++_drawIdCounter });
    await wait(2500);
    s = await stored("NVDA");
    out.nvda = [s.rev, types(s.drawings), types((await stored("MSFT")).drawings)];
  } catch (e) { out.error = String(e && e.stack || e); }
  document.getElementById("out").textContent = JSON.stringify(out);
})();
"""
PAGE = ("<!doctype html><html><head><meta charset='utf-8'></head><body><pre id='out'>none</pre>"
        "<script>" + HARNESS + "</script>" + cd.client_script() + "</body></html>")


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _answer(self, status, body, ctype="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _api(self, method):
        path, _, query = self.path.partition("?")
        if path != cd.PATH:
            return self._answer(404, b"{}")
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)) if method == "PUT" else b""
        status, res = cd.handle(method, query, body, self.headers.get("Content-Type") or "", store)
        self._answer(status, json.dumps(res).encode())

    def do_GET(self):
        if self.path == "/page.html":
            return self._answer(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
        self._api("GET")

    def do_PUT(self):
        self._api("PUT")


class Srv(server.ThreadingHTTPServer):
    daemon_threads = True


httpd = Srv(("127.0.0.1", 0), Handler)          # port 0: the OS picks a free one, no race
port = httpd.server_address[1]
threading.Thread(target=httpd.serve_forever, daemon=True).start()
profile = tempfile.mkdtemp(prefix="terminal-edge-")
cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions",
       f"--user-data-dir={profile}", "--virtual-time-budget=60000", "--dump-dom", f"http://127.0.0.1:{port}/page.html"]
try:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
finally:
    httpd.shutdown()
    shutil.rmtree(profile, ignore_errors=True)
m = re.search(r"<pre id=\"out\">([^<]*)</pre>", r.stdout or "")
check(m is not None and m.group(1) != "none", "the browser ran the page: " + (m.group(1)[:300] if m else browser_error(r.stderr)))
got = json.loads(m.group(1).replace("&quot;", '"').replace("&amp;", "&"))
check("error" not in got, f"no script error ({got.get('error')})")
check(got["restored"] == "trendline,hline" and got["restoredChart"], f"AAPL opens with its two saved drawings ({got['restored']})")
check(got["priceLine"] is True, "the restored horizontal line gets its axis price line (150) at its own index")
check(got["noSaveOnLoad"] == 0, "loading saves nothing")
check(got["eraserSafe"] is True, f"pywry's eraser can walk the restored price lines ({got['eraserSafe']})")
check(got["afterClone"] == [3, "trendline,hline,ray,trendline", 4], f"a cloned drawing gets its own id and is saved ({got['afterClone']})")
check(got["idKept"] == [True, 2], f"a reload on return to the tab keeps pywry's drawing ids ({got['idKept']})")
check(got["editBeforeRebuild"] == 127, f"an edit just before a rebuild is saved first and comes back ({got['editBeforeRebuild']})")
check(got["afterAdd"] == [2, "trendline,hline,ray", True], f"a new drawing is saved as revision 2, without page bookkeeping ({got['afterAdd']})")
check(got["afterRebuild"] == "trendline,hline,ray", f"an interval change (chart rebuilt) brings the drawings back ({got['afterRebuild']})")
check(got["afterSwitch"] == [8, 151, 0, 3], f"switching ticker saves the old one's last change (151, rev 8); MSFT opens empty ({got['afterSwitch']})")
check(got["otherSave"] == 200, "another chart of MSFT saved meanwhile")
check(got["merged"] == [3, "hline,text,vline"] and got["mergedShown"] == "hline,text,vline",
      f"its drawing and this chart's new one are both kept, saved and shown ({got['merged']}, {got['mergedShown']})")
check(got["afterDelete"] == [4, "text,vline"], f"a deleted drawing is saved as deleted ({got['afterDelete']})")
final = json.loads(store.path.read_text(encoding="utf-8"))["symbols"]
check(got["searchSwitch"] == ["", True, 0], f"Symbol Search to NVDA: MSFT's drawings leave the chart, unsaved over ({got['searchSwitch']})")
check(got["nvda"] == [1, "hline", "text,vline"], f"NVDA's own line is saved under NVDA only ({got['nvda']})")
check(sorted(final) == ["AAPL", "MSFT", "NVDA"] and final["AAPL"]["rev"] == 8, "the file holds AAPL, MSFT and NVDA only")
print("CASE browser")
done("test_chart_drawings")
