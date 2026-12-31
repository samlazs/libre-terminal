"""The search box, Symbol and Add widget of the whole app on the real dashboards, with real keys: what is lit is what Enter opens, and typing sends nothing.
The 150 queries of fixtures/search/queries.json and ten words with Enter after every letter; a slow answer, an input method, a cleared text, a resize.
`--walk` prints what every start of a word opens."""
import json
import sys
import threading
import time

from _browser import find_browser
from _common import browser_server, check, done

if not find_browser():
    print("test_box: skipped: Microsoft Edge / Chrome not found")
    print("test_box: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import server  # noqa: E402
import xwidgets  # noqa: E402
from _cdp import CTRL, Page  # noqa: E402
from _search import HERE, cards, layouts  # noqa: E402

QUERIES = json.loads((HERE / "fixtures" / "search" / "queries.json").read_text(encoding="utf-8"))
WALK = json.loads((HERE / "fixtures" / "search" / "walk.json").read_text(encoding="utf-8"))
BUILT = layouts()
V5 = {k: {**d, "type": "table", "endpoint": "none", "gridData": {"w": 20, "h": 12}} for k, d in cards().items()}
OWN = {k: {**d, "type": "table", "endpoint": "none"} for k, d in xwidgets.widgets().items()}
asked, posted, answer = [], [], {"hold": threading.Event(), "rows": []}
answer["hold"].set()


class Handler(server.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        asked.append(self.path)
        if path == "/api/config":
            return self._json(200, {"product": "Test", "backends": [{"id": "v5", "name": "Main data service", "url": f"http://127.0.0.1:{self.server.server_port}/v5"}, {"id": "x", "name": "Terminal views", "url": ""}],
                                    "budgets": server.contract.client_budgets()})
        if path == "/api/services":
            return self._json(200, {"v5": {"state": "running", "reachable": True, "starting": False}, "dashboards": {"shown": "built"}})
        if path in ("/widgets.json", "/v5/widgets.json"):
            return self._json(200, V5 if path.startswith("/v5") else OWN)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": BUILT["dashboards"], "sections": BUILT["sections"], "layoutRev": "test"}, {"X-Dashboards": "built"})
        if path == "/x/search":
            answer["hold"].wait(20)
            return self._json(200, {"results": answer["rows"]})
        if path.startswith("/x/") or path.endswith("/none") or path == "/none":
            return self._json(200, {"results": []})
        return super().do_GET()

    def do_POST(self):
        posted.append(self.path)
        return super().do_POST()


HELP = r"""
window.L = {
  last: null, box: document.getElementById("goto"),
  lit() { const n = document.querySelector(".picks .hl[role=option]"); return n ? n.dataset.key : null; },
  rows() { return [...document.querySelectorAll(".goto-list [role=option]")].map(n => n.dataset.key); },
  foot() { const n = document.querySelector(".goto-list .pop-foot"); return n ? n.textContent : ""; },
  stands() { const S = T.S, top = [...document.querySelectorAll(".modal")].at(-1); return JSON.stringify([S.cur.id, S.tabId, S.cur.groups.map(g => String(g.value)), top ? top.textContent.slice(0, 60) : ""]); },
  /** Where a row says it leads: [dashboard, tab, value]; a part that is null is not known beforehand. */
  goal(key) {
    const r = L.last.rows.find(x => x.key === key), e = T.search.entry(r), j = e.jump;
    if (e.action || e.list || e.lookup) return null;
    if (e.sec) return [null, null, e.entity ? e.entity.id : e.sec.symbol];
    return j ? [j.dash, j.tab, j.value] : [e.dash, e.tab || null, null];
  },
  there(goal) {
    const S = T.S, v = goal[2] && String(goal[2]).toUpperCase();
    return (!goal[0] || S.cur.id === goal[0]) && (!goal[1] || S.tabId === goal[1]) && (!v || S.cur.groups.some(g => String(g.value).toUpperCase() === v || T.sec.isin && 0));
  },
  shut() { document.querySelectorAll(".modal-bg").forEach(x => x.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}))); T.closePop(); }
};
{ const find = T.search.find; T.search.find = function () { return L.last = find.apply(this, arguments); }; }
1"""

srv = browser_server(server.ThreadingHTTPServer, Handler)
server.log = lambda *_: None
threading.Thread(target=srv.serve_forever, daemon=True).start()
page = Page(f"http://127.0.0.1:{srv.server_port}/")
state = {}


def fresh():
    page.js("L.shut(); document.activeElement.blur(); T.privateState().recent = []; T.openDashboard('d:news'); 1")
    page.press("/")


def searches():
    return [a for a in asked if a.startswith("/x/search")]


try:
    page.until("!!(window.T && T.S && T.S.booted)", "the page started")
    page.js("T.bootReady.then(() => 1)")
    page.js(HELP)
    page.js("T.sec.ready().then(() => 1)")
    page.press("/")
    check(page.js("document.activeElement === L.box && L.rows().length > 0 && L.lit() === null"), "/ goes to the box; before a word is typed it shows what it takes, with nothing chosen")
    page.press("Enter")
    check(page.js("L.rows().length > 0 && T.S.booted"), "Enter in the empty box opens nothing")

    # ---- the 150 queries, letter by letter, and what Enter then does
    bad, sent = [], len(asked)
    for q in QUERIES:
        fresh()
        if q.get("now"):
            page.js(f"window.__now = Date.now; Date.now = () => {json.dumps(q['now'])} ? Date.parse({json.dumps(q['now'])}) : 0; 1")
        if "\n" in q["q"] or "\t" in q["q"]:
            continue
        page.type(q["q"])
        lit = page.js("L.lit()")
        if lit != q["first"]:
            bad.append(f"{q['q']!r} lights {lit}, not {q['first']}")
        else:
            before = page.js("L.stands()")
            goal = page.js(f"L.goal({json.dumps(lit)})") if lit else None
            page.press("Enter")
            if lit in ("act:keys", "act:new-dashboard", "act:add-widget"):
                page.until("!!document.querySelector('.modal')", f"the window of {lit}")
            if lit is None:
                if page.js("L.stands()") != before:
                    bad.append(f"{q['q']!r} opened something with nothing lit")
            elif goal:
                state[q["q"]] = goal
                if not page.js(f"L.there({json.dumps(goal)}) && !L.box.value && !document.querySelector('.goto-list')"):
                    bad.append(f"{q['q']!r} said {goal} and stands at {page.js('L.stands()')}")
        if q.get("now"):
            page.js("Date.now = window.__now; 1")
    check(not bad, f"{len(bad)} of the queries in the box: " + " | ".join(bad))
    check([s.split("=")[1] for s in searches()] == ["US0378331005", "037833100"], f"150 queries typed and opened: only Enter on an ID that says so asks ({searches()[:5]})")

    # ---- Enter after every letter: what is lit opens, else nothing does
    bad, seen = [], {}
    for word, right in WALK.items():
        opened = seen[word] = {}
        for n in range(1, len(word) + 1):
            fresh()
            page.type(word[:n])
            lit = page.js("L.lit()")
            before = page.js("L.stands()")
            goal = page.js(f"L.goal({json.dumps(lit)})") if lit else None
            page.press("Enter")
            if lit:
                opened[word[:n]] = lit
                if goal and not page.js(f"L.there({json.dumps(goal)})"):
                    bad.append(f"{word[:n]!r} lit {lit} and stands at {page.js('L.stands()')}")
            elif page.js("L.stands()") != before:
                bad.append(f"{word[:n]!r} opened something with nothing lit")
        if "--walk" not in sys.argv and opened != right:
            bad.append(f"{word!r} opens {opened}, not {right}")
    if "--walk" in sys.argv:
        print(json.dumps(seen, indent=1, ensure_ascii=False))
    check(not bad, "Enter after every letter: " + " | ".join(bad))
    check(len(searches()) == 2, "nor was anybody asked")

    # ---- a worldwide answer that comes late
    answer["hold"].clear()
    fresh()
    page.type("toyota")
    was = page.js("[L.lit(), L.rows()]")
    page.press("ArrowDown", times=20)
    check(page.js("L.lit()") == "ask:wide" and "Yahoo Finance" in page.js("L.foot()"), "the last row asks worldwide, and the line says who gets the words")
    page.press("Enter")
    page.until("/Asking/.test(document.querySelector('.goto-list').textContent)", "it says that it asks")
    page.press("ArrowUp", times=20)
    check(page.js("L.lit()") == was[1][0], "meanwhile the other rows can be chosen")
    answer["rows"] = [{"symbol": "TOYO.X", "name": "Toyo", "type": "equity"}]
    answer["hold"].set()
    page.until("L.rows().includes('sym:TOYO.X')", "the answer")
    check(page.js("L.rows()")[:len(was[1])] == was[1] and page.js("L.lit()") == was[1][0], "a late answer goes under the rows that were there and moves nothing")
    page.press("Enter")
    check(page.js("T.S.cur.id") == "d:eq-company" and len(searches()) == 3, "and Enter opens the row that was lit")

    # ---- an answer to words that are gone
    answer["hold"].clear()
    fresh()
    page.type("siemens")
    page.press("ArrowDown", times=20)
    page.press("Enter")
    page.until("/Asking/.test(document.querySelector('.goto-list').textContent)", "it asks")
    page.clear()
    page.type("AAPL")
    answer["hold"].set()
    time.sleep(0.4)
    check(page.js("L.lit()") == "sym:AAPL" and "sym:TOYO.X" not in page.js("L.rows()"), "an answer to words that are gone is dropped")
    page.clear()
    before = page.js("L.stands()")
    page.press("Enter")
    check(page.js("L.stands()") == before and page.js("L.lit()") is None, "cleared: Enter opens nothing")

    # ---- an input method
    page.call("Input.imeSetComposition", text="とよ", selectionStart=2, selectionEnd=2)
    check(page.js("L.lit()") is None, "while an input method composes nothing is chosen")
    page.calls(("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Process", "windowsVirtualKeyCode": 229}), ("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "windowsVirtualKeyCode": 13}))
    check(page.js("L.stands()") == before and page.js("L.box.value") == "とよ", "its Enter belongs to it")
    page.call("Input.insertText", text="toyota")
    page.until("L.rows().includes('sym:TM')", "after it the text is found")

    # ---- the pointer rests where the list opens; a resize; leaving the box
    x, y = page.at(".goto-list [role=option]:nth-child(3)")
    page.press("Escape")
    check(page.js("document.activeElement !== L.box && !L.box.value && !document.querySelector('.goto-list')"), "Escape empties and leaves the box")
    page.move(x, y)
    page.press("/")
    page.type("oil")
    check(page.js("L.lit() === L.rows()[0]"), "a list that opens under a resting pointer does not follow it")
    page.move(x + 3, y + 1)
    check(page.js("L.lit() === L.rows()[2]"), "a pointer that moves chooses")
    page.press("ArrowDown")
    want = page.js("L.lit()")
    for width, height in ((1024, 768), (640, 420), (2560, 1440)):
        page.size(width, height)
        time.sleep(0.15)
        got = page.js("(() => { const n = document.querySelector('.goto-list'), r = n && n.getBoundingClientRect(), b = L.box.getBoundingClientRect(); return n && [r.left >= 0 && r.right <= innerWidth && r.bottom <= innerHeight && (r.top >= b.bottom || r.bottom <= b.top), L.lit()]; })()")
        check(got == [True, want], f"{width}x{height}: the list stands whole beside its box, with the same row chosen ({got}, {want})")
    page.size(1440, 900)
    page.js("document.getElementById('btn-refresh').focus(); 1")
    check(page.js("!document.querySelector('.goto-list') && L.box.getAttribute('aria-expanded') === 'false'"), "leaving the box closes the list")
    check(page.js("['role','aria-autocomplete','aria-controls','aria-label'].every(a => L.box.getAttribute(a))"), "the box says what it is to a screen reader")

    # ---- a column copied from a sheet
    page.js("L.box.value = ''; L.box.focus(); (() => { const d = new DataTransfer(); d.setData('text', 'Ticker\\tShares\\nKO\\t10\\nPEP\\t5\\nZZQQX\\t1'); L.box.dispatchEvent(new ClipboardEvent('paste', {clipboardData: d, bubbles: true, cancelable: true})); })(); 1")
    check(page.js("(document.querySelector('.modal') || {}).textContent || ''").startswith("2 tickers"), "a pasted column is looked through in a window of its own")
    check(page.js("document.querySelectorAll('.modal .le-row').length") == 3 and page.js("document.activeElement.textContent.startsWith('Add 2')"), "with its tickers, the unknown one without a tick")
    page.press("Enter")
    page.until("!document.querySelector('.modal')", "added")
    check(page.js("T.lists.all().some(l => l.symbols.includes('KO') && l.symbols.includes('PEP') && !l.symbols.includes('ZZQQX'))"), "Enter adds what is ticked")
    sent = len(searches())

    # ---- Symbol
    page.js("T.openDashboard('d:eq-company'); 1")
    page.press("s")
    page.press("a", CTRL)
    page.clear()
    page.type("shake shack")
    check(page.js("L.lit()") == "sym:SHAK", "Symbol finds a company by its name")
    page.press("Enter")
    check(page.js("T.S.cur.groups.find(g => g.paramName === 'symbol').value") == "SHAK", "and Enter takes it")
    page.press("s")
    page.clear()
    page.type("some words")
    page.press("Tab")
    check(page.js("T.S.cur.groups.find(g => g.paramName === 'symbol').value") == "SHAK" and page.js("document.querySelector('#groups input[data-group-param=symbol]').value") == "SHAK", "words left behind change nothing")

    # ---- Add widget
    page.js("T.S.state.dashboards['user:t'] = {id: 'user:t', name: 'Mine', source: 'user', groups: [], tabs: [{id: 'a', name: 'Desk', items: []}]}; T.openDashboard('user:t'); 1")
    page.press("k", CTRL)
    page.until("!!document.querySelector('.lib-item')", "Add widget")
    page.press("Enter")
    check(page.js("!!document.querySelector('.modal.lib') && !T.S.cards.length"), "Add widget: Enter in the empty box adds nothing")
    page.type("inflation")
    lit = page.js("document.querySelector('.lib-item.hl .nm').textContent")
    check(page.js("document.querySelector('.modal.lib .modal-foot').textContent").find(f"Enter adds “{lit}” to Mine › Desk") > 0, "the line below says what Enter adds, and where")
    page.press("ArrowDown", times=2)
    lit = page.js("document.querySelector('.lib-item.hl').dataset.key")
    kind = page.js("document.querySelector('.lib-item.hl .tag').textContent")
    page.js("[...document.querySelectorAll('.modal.lib .seg button')].find(b => b.textContent === %s).click(); 1" % json.dumps({"table": "Tables", "chart": "Charts"}[kind]))
    check(page.js("document.querySelector('.lib-item.hl').dataset.key") == lit, "a filter keeps the widget chosen by hand while it is on show")
    page.js("[...document.querySelectorAll('.modal.lib .seg button')].find(b => b.textContent === 'News').click(); 1")
    check(page.js("!document.querySelector('.lib-item.hl')"), "and chooses no other in its place")
    page.js("[...document.querySelectorAll('.modal.lib .seg button')].find(b => b.textContent === 'Any type').click(); document.querySelector('.modal.lib input').focus(); 1")
    page.clear()
    page.type("yield curve")
    lit = page.js("document.querySelector('.lib-item.hl').dataset.key")
    check(page.js("document.querySelector('.lib-item').classList.contains('hl')"), "the best match is the first row")
    wrong = page.js("""(() => {
      const on = {}, bare = (b, w) => b + ":" + w.replace(/_chart$/, "");
      T.S.generated.forEach(d => d.tabs.forEach(t => t.items.forEach(it => [[it.backend, it.widgetId]].concat((it.choices || []).map(c => [c.b, c.w])).forEach(([b, w]) =>
        (on[bare(b, w)] = on[bare(b, w)] || []).push(d.name + " › " + t.name)))));
      const rows = [...document.querySelectorAll(".lib-item")].filter(r => on[r.dataset.key.replace(/_chart$/, "")]);
      return rows.length ? rows.filter(r => !on[r.dataset.key.replace(/_chart$/, "")].some(p => r.querySelector(".area").textContent.includes(p))).map(r => r.innerText) : ["no rows"];
    })()""")
    check(not wrong, f"a widget is filed under a page that has it ({wrong})")
    tags = page.js("[...document.querySelectorAll('.lib-item .tag[title]')].map(t => [t.title.split(' · ').length, t.textContent])")
    check(any(n > 3 for n, _ in tags) and all(("+" in t) == (n > 3) for n, t in tags), f"many sources are written as on a card ({tags[:4]})")
    page.press("Enter")
    page.until("T.S.cards.length === 1", "a card was added")
    check(page.js("T.S.cards[0].item.backend + ':' + T.S.cards[0].item.widgetId") == lit, "Enter adds what is lit")

    out = [e["params"]["request"]["url"] for e in page.events if e["method"] == "Network.requestWillBeSent"]
    away = [u for u in out if not u.startswith((f"http://127.0.0.1:{srv.server_port}/", "data:", "blob:", "about:"))]
    check(not away, f"nothing went to another address ({away[:3]})")
    check(len(searches()) == sent == 4, f"four lookups were asked for, four were made ({searches()})")
    wrong = [e["params"]["exceptionDetails"].get("exception", {}).get("description", "")[:300] for e in page.events if e["method"] == "Runtime.exceptionThrown"]
    check(not wrong, f"no error in the page ({wrong[:2]})")
finally:
    page.close()
    srv.shutdown()
done("test_box")
