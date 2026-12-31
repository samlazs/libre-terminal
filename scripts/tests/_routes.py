"""The whole app on the real dashboards with made-up answers, for the suites about addresses, Back, windows and the first page.
Every table has 300 rows, the news 40 stories, an earnings call 180 paragraphs, so that there is a place to come back to."""
import threading

from _common import browser_server
import server
import xwidgets
from _search import cards, layouts

BUILT = layouts()
now = {"dashboards": BUILT["dashboards"], "guide": BUILT["guide"], "hold": None, "shown": "built", "v5": True, "answers": {}}      # answers: path -> what to say, or a function of the request that does it
asked = []
SYMBOLS = ["NVDA", "AAPL", "MSFT", "SAP.DE", "7203.T", "JPM", "BRK-B", "XOM", "KO", "ORCL"]


def rows(seed=""):
    return [{"symbol": SYMBOLS[i] if i < 10 else f"T{i:03d}", "name": f"Company {i:03d}", "price": 10 + (i * 37) % 300, "chg": ((i * 53) % 200 - 100) / 1000, "volume": (i * 7919) % 100000, "date": "2026-12-29"} for i in range(300)]


COLS = [{"field": "symbol", "headerName": "Symbol", "cellDataType": "text", "renderFn": "cellOnClick", "renderFnParams": {"actionType": "groupBy", "groupBy": {"paramName": "symbol", "valueField": "symbol"}}},
        {"field": "name", "headerName": "Name", "cellDataType": "text"}, {"field": "price", "headerName": "Price", "cellDataType": "number"}, {"field": "volume", "headerName": "Volume", "cellDataType": "number"}]
V5 = {k: {**d, "type": "table", "endpoint": "/rows", "data": {"table": {"showAll": True, "columnsDefs": COLS}}, "gridData": {"w": 20, "h": 12}} for k, d in cards().items()}


def news():
    return {"results": [{"title": f"Story {i:02d} about results", "date": "2026-12-29", "source": "Reuters", "author": "Reuters", "event_type": "Results", "stage": "reported", "sources_n": 3, "excerpt": f"What happened in story {i:02d}.",
                         "url": f"https://news.example/{i}", "companies": [{"symbol": SYMBOLS[i % 10], "name": f"Company {i:03d}"}]} for i in range(40)],
            "order": "rank", "subject": "the market", "as_of": "2026-12-29", "sources": [{"name": "Test source"}]}


def call(symbol):
    said = [{"turn": i, "section": "Prepared remarks" if i < 90 else "Q&A", "speaker": f"Speaker {i % 7}", "role": "CEO", "company": "Testco", "at": "0:01:01",
             "speech": f"Paragraph {i}. " + ("The margin rose again this quarter. " if i % 20 == 0 else "") + "More words follow here so that the text fills a line or two of the card. " * 3} for i in range(180)]
    return {"symbol": symbol, "company": "Testco", "call": {"key": "2026Q4 2026-11-02", "title": "Q4 FY2026", "date": "2026-11-02", "from": "yahoo"}, "as_of": "2026-11-02", "status": "ok", "sources": [{"name": "Test source"}],
            "notes": [], "quarters": ["2026Q4 2026-11-02"], "quarters_missing": [], "listen": [], "results": said}


class Handler(server.Handler):
    def do_GET(self):
        path, _, query = self.path.partition("?")
        asked.append(self.path)
        base = f"http://127.0.0.1:{self.server.server_port}/v5"
        if path == "/api/config":
            return self._json(200, {"product": "Libre Terminal", "backends": [{"id": "v5", "name": "Main data service", "url": base}, {"id": "x", "name": "Terminal views", "url": ""}],
                                    "budgets": server.contract.client_budgets()})
        if path == "/api/services":
            return self._json(200, {"v5": {"state": "running", "reachable": now["v5"], "starting": not now["v5"]}, "dashboards": {"shown": now["shown"]}})
        if path == "/widgets.json":
            return self._json(200, xwidgets.widgets())
        if path == "/v5/widgets.json":
            return self._json(200, V5) if now["v5"] else self.send_error(503)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": now["dashboards"], "sections": BUILT["sections"], "guide": now["guide"], "layoutRev": "test"}, {"X-Dashboards": now["shown"]})
        if path in now["answers"]:
            answer = now["answers"][path]
            status, body = answer(self.path) if callable(answer) else (200, answer)
            return self._json(status, body)
        if path in ("/x/board", "/v5/rows", "/x/comps"):
            return self._json(200, {"results": rows(), "as_of": "2026-12-29", "sources": [{"name": "Test source"}]})
        if path == "/x/news":
            return self._json(200, news())
        if path == "/x/earnings_transcript":
            return self._json(200, call(dict(p.split("=") for p in query.split("&") if "=" in p).get("symbol", "AAPL")))
        if path == "/x/bank_rssd":
            return self._json(200, {"rssd_id": "1039502" if "JPM" in query else "1073757"})
        if path.startswith("/x/") or path.endswith("/none"):
            return self._json(200, {"results": [], "sources": [{"name": "Test source"}], "as_of_na": "No figures in this test"})
        return super().do_GET()


def serve():
    srv = browser_server(server.ThreadingHTTPServer, Handler)
    server.log = lambda *_: None
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}/"


HELP = r"""
window.R = {
  S: () => T.S, at: () => [T.S.cur && T.S.cur.id, T.S.tabId, T.S.cur ? T.S.cur.groups.map(g => g.value == null ? "" : String(g.value)).join() : ""].join(" "),
  card: uid => T.S.cards.find(c => c.item.uid === uid), node: uid => { const c = R.card(uid); return c && c.node; },
  tv: uid => R.node(uid).querySelector(".tv"),
  /** What the reader sees of a table: how it is sorted, scrolled and filtered, its first rows and the row they left from. */
  table: uid => { const n = R.node(uid), tv = n.querySelector(".tv"), th = [...n.querySelectorAll("th")].find(h => h.getAttribute("aria-sort") && h.getAttribute("aria-sort") !== "none"), came = n.querySelector("tr.came");
    return {sort: th ? th.textContent : "", top: Math.round(tv.scrollTop), filter: (n.querySelector(".w-filter") || {}).value || "", first: n.querySelector("tbody tr").textContent.slice(0, 20), row: came ? came.cells[0].textContent : "",
      focus: came ? came.contains(document.activeElement) : false}; },
  back: () => { const b = document.getElementById("session-back"); return b.classList.contains("hidden") ? "" : b.textContent; }
};
1"""
