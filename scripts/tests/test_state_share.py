"""Two windows at work on one saved file: no edit is lost, the other window stays as it is, a deletion can be undone."""
import json
import re
import subprocess
import threading

from _common import TMP_LOCAL, browser_server, check, done
from _browser import find_browser
import server

PAGE = r"""<!doctype html><title>starting</title><body><script>
(async () => {
  const failed = [], passed = [];
  function assert(value, label) { if (!value) throw Error(label); }
  const wait = ms => new Promise(r => setTimeout(r, ms));
  async function until(what, label) {
    for (let i = 0; i < 400; i++) { const v = await what(); if (v) return v; await wait(10); }
    throw Error("never: " + label);
  }
  const read = async () => (await fetch("/api/state")).json();
  const copies = async () => (await fetch("/api/state/snapshots")).json();
  async function page(desk, tab) {
    const f = document.createElement("iframe");
    f.style.cssText = "width:1300px;height:800px";
    await new Promise(resolve => { f.onload = resolve; f.src = "/"; document.body.append(f); });
    const t = f.contentWindow.T, doc = f.contentDocument;
    await t.bootReady;
    assert(t.S.booted && !t.S.stateBroken, "boot");
    Object.assign(t, {doc, frame: f, said: []});
    t.$ = (q, at) => (at || doc).querySelector(q);
    t.all = (q, at) => Array.from((at || doc).querySelectorAll(q));
    const toast = t.toast;
    t.toast = (m, x) => { t.said.push(m); return toast(m, x); };
    t.press = (label, at) => {
      const b = t.all("button, .opt, .menu-item, .item", at).find(x => x.textContent.trim() === label || x.textContent.trim().startsWith(label));
      assert(b, "button " + label + " in " + (at || doc.body).textContent.slice(-300));
      b.click();
    };
    t.dialog = () => t.all(".modal").at(-1);
    t.more = label => { const menu = t.menu; let items; t.menu = (a, x) => { items = x; }; t.$("#btn-more").click(); t.menu = menu;
      const item = items.find(x => x.label && x.label.startsWith(label)); assert(item, "menu " + label); return item.onClick(); };
    t.cardMenu = uid => {
      const menu = t.menu; let items; t.menu = (a, x) => { items = x; };
      t.all("button", t.$('.w[data-uid="' + uid + '"]')).find(b => b.textContent === "⋯").click(); t.menu = menu;
      return label => items.find(x => x.label === label).onClick();
    };
    t.uids = () => t.all(".w").map(w => w.dataset.uid);
    t.openDashboard(desk || "user:fresh", tab);
    await until(() => t.all(".w table").length === t.all(".w").length, "cards loaded");
    return t;
  }
  async function save(t) {
    for (let i = 0; i < 6 && t.writer.pending(); ++i) await t.writer.flush();
    assert(!t.writer.pending(), "save");
  }
  const cardsIn = async () => (await read()).dashboards["user:fresh"].tabs[0].items.map(i => i.widgetId + (i.params && i.params.period || ""));
  function add(t, name) {
    if (!t.$(".lib-list")) t.$("#btn-add").click();
    t.all(".lib-item").find(r => r.textContent.includes(name)).click();
  }
  let pages = [];
  async function scenario(name, run) {
    try {
      await fetch("/reset", {method: "POST"});
      await Promise.race([run(), wait(8000).then(() => { throw Error("did not end"); })]);
      passed.push(name);
    } catch (e) { failed.push(name + ": " + e.message); }
    pages.forEach(t => { t.writer.close(); t.frame.remove(); });
    pages = [];
  }
  async function two(...where) { for (let i = 0; i < 2; i++) pages.push(await page(...(where[i] || []))); return pages; }

  await scenario("a card added while the picker is open", async () => {
    const [a, b] = await two();
    a.$("#btn-add").click();
    add(b, "Director trades"); await save(b);
    add(a, "Bond prices");
    assert(!a.said.some(m => /Added/.test(m)), "says Added before the file has it");
    await until(() => a.said.some(m => /Added/.test(m)), "says Added");
    assert((await cardsIn()).length === 4 && !a.dialog(), "file has " + await cardsIn());
    assert(a.uids().length === 4, "screen has " + a.uids());
    await b.writer.refresh();
    assert(b.uids().length === 4, "other window has " + b.uids());
  });
  await scenario("a symbol added while the Watchlists window is open", async () => {
    const [a, b] = await two();
    const closing = a.lists.editWatchlist("alpha");
    b.research.shortlist("TSLA", "alpha"); await save(b);
    const input = a.$(".le-add"); input.value = "KO,";
    input.dispatchEvent(new a.frame.contentWindow.KeyboardEvent("keydown", {key: "Enter", bubbles: true}));
    await until(() => !a.writer.pending(), "saved");
    a.press("Done", a.dialog());
    await until(() => !a.dialog(), "closed");
    const symbols = (await read()).private.watchlists.find(l => l.id === "alpha").symbols.join();
    assert(symbols === "ONE,TSLA,KO", "file has " + symbols);
  });
  await scenario("the open Watchlists window shows what the other window saved", async () => {
    const [a, b] = await two();
    a.lists.editWatchlist("alpha");
    b.research.shortlist("TSLA", "alpha"); await save(b);
    await until(() => a.$('.le-row[data-symbol="TSLA"]'), "TSLA listed");
    b.S.state.private.watchlists.push({id: "gamma", name: "Gamma", symbols: []}); b.saveState(); await save(b);
    a.press("✕", a.$('.le-row[data-symbol="ONE"]')); await save(a);
    const lists = (await read()).private.watchlists;
    assert(lists.length === 3 && lists.find(l => l.id === "alpha").symbols.join() === "TSLA", "lists " + JSON.stringify(lists));
  });
  await scenario("a dialog opened before the other window saved still edits the right thing", async () => {
    const [a, b] = await two();
    a.$("#tabs .tab.active").dispatchEvent(new a.frame.contentWindow.MouseEvent("dblclick", {bubbles: true}));
    b.S.cur.name = "Fresh board"; b.touch(); add(b, "Director trades"); await save(b);
    a.dialog().querySelector("input").value = "Desk one"; a.press("Rename", a.dialog()); await wait(20);
    await save(a);
    const board = (await read()).dashboards["user:fresh"];
    assert(board.tabs[0].name === "Desk one" && board.name === "Fresh board" && board.tabs[0].items.length === 3, JSON.stringify([board.name, board.tabs[0].name, board.tabs[0].items.length]));
  });
  await scenario("card menus and settings opened before the other window saved", async () => {
    const [a, b] = await two();
    const menu = a.cardMenu("w1"), item = a.S.cards.find(c => c.item.uid === "w2").item;
    b.cardMenu("w1")("Hide settings"); add(b, "Director trades"); await save(b);
    await a.writer.refresh();
    menu("Remove from dashboard");
    item.params.period = "quarter"; a.touch();
    await save(a);
    const kept = (await cardsIn()).join();
    assert(kept === "x_twoquarter,x_two", "file has " + kept + JSON.stringify((await read()).dashboards["user:fresh"].tabs[0]));
  });
  await scenario("a change on another board leaves this window alone", async () => {
    const [a, b] = await two(["d:company"], ["d:semis"]);
    const card = b.$('.w[data-uid="s1"]'), filter = b.$(".w-filter", card), wrap = b.$("#canvas-wrap");
    filter.focus(); filter.value = "dire"; filter.dispatchEvent(new b.frame.contentWindow.Event("input", {bubbles: true}));
    filter.setSelectionRange(2, 2);
    await until(() => b.all("tbody tr", card).length === 1, "filtered");
    wrap.scrollTop = 200;
    const asked = +await (await fetch("/asked")).text();
    a.S.cur.groups[0].value = "ORCL"; a.S.state.groups = {"d:company": {Symbol: "ORCL"}}; a.saveState(); await save(a);
    await b.writer.refresh(); await wait(300);
    assert(b.S.state.groups["d:company"].Symbol === "ORCL", "took it in");
    assert(b.$('.w[data-uid="s1"]') === card && card.isConnected && b.$(".w-filter", card) === filter, "card was drawn again");
    assert(b.doc.activeElement === filter && filter.selectionStart === 2 && filter.value === "dire" && b.all("tbody tr", card).length === 1, "filter or cursor lost");
    assert(wrap.scrollTop === 200 && +await (await fetch("/asked")).text() === asked, "scrolled or loaded again");
  });
  await scenario("a change on the same board redraws only that card", async () => {
    const [a, b] = await two();
    const one = b.$('.w[data-uid="w1"]'), two_ = b.$('.w[data-uid="w2"]'), filter = b.$(".w-filter", one);
    filter.focus(); filter.value = "dire"; filter.dispatchEvent(new b.frame.contentWindow.Event("input", {bubbles: true}));
    a.S.cards.find(c => c.item.uid === "w2").item.params.period = "quarter"; a.touch(); await save(a);
    await b.writer.refresh();
    assert(b.$('.w[data-uid="w1"]') === one && b.doc.activeElement === filter && filter.value === "dire", "the other card was touched");
    assert(b.$('.w[data-uid="w2"]') !== two_ && b.S.cards.find(c => c.item.uid === "w2").item.params.period === "quarter", "the changed card stayed old");
    a.S.cards.find(c => c.item.uid === "w2").item.h = 9; a.touch(); await save(a);
    const now = b.$('.w[data-uid="w2"]');
    await b.writer.refresh();
    assert(b.$('.w[data-uid="w2"]') === now && b.S.cards.find(c => c.item.uid === "w2").item.h === 9, "a moved card was drawn again");
  });
  await scenario("the board on screen is deleted in the other window", async () => {
    const [a, b] = await two(["d:company"]);
    b.S.state.cardview = {"user:fresh": {w1: {compact: true}}}; b.saveState(); await save(b);
    await a.writer.refresh();
    assert(await a.deleteOwned("user:fresh"), "deleted");
    b.writer.refresh();
    const box = await until(() => b.dialog(), "says so");
    assert(/“Fresh” was deleted in the other window/.test(box.textContent) && b.S.cur.id === "user:fresh", "before moving on: " + box.textContent);
    b.press("Undo", box); await wait(50); await save(b);
    const saved = await read();
    assert(saved.dashboards["user:fresh"].tabs[0].items.length === 2 && saved.cardview["user:fresh"].w1.compact && b.S.cur.id === "user:fresh", "back with its settings");
    await a.writer.refresh();
    assert(await a.deleteOwned("user:fresh"), "deleted again");
    b.writer.refresh();
    b.press("Close it here too", await until(() => b.dialog(), "says so again"));
    await until(() => b.S.cur && b.S.cur.id !== "user:fresh", "moves on");
    assert(!(await read()).dashboards["user:fresh"], "stays deleted");
  });
  await scenario("undo a card, also when another window saved in between", async () => {
    const [a, b] = await two(null, ["d:company"]);
    a.S.cards[0].item.params.period = "quarter"; a.touch(); await save(a); await b.writer.refresh();
    const before = JSON.stringify((await read()).dashboards["user:fresh"]), had = (await copies()).length;
    a.cardMenu("w1")("Remove from dashboard"); await save(a);
    assert((await cardsIn()).length === 1, "gone");
    assert((await copies()).length === had + 1, "a copy of a card with settings");
    b.S.state.groups = {"d:company": {Symbol: "ORCL"}}; b.research.shortlist("TSLA", "alpha"); await save(b);
    await a.writer.refresh();
    const bar = a.$(".toast.offer");
    assert(/Deleted the card “Insider buys” · Undo/.test(bar.textContent), "offer: " + bar.textContent);
    a.press("Undo", bar); await save(a);
    const now = await read();
    assert(JSON.stringify(now.dashboards["user:fresh"]) === before, "exactly as before: " + JSON.stringify(now.dashboards["user:fresh"]) + before);
    assert(now.groups["d:company"].Symbol === "ORCL" && now.private.watchlists[0].symbols.includes("TSLA"), "the other window's work stays");
    assert(a.uids().sort().join() === "w1,w2", "on screen");
  });
  await scenario("undo a tab with the keyboard", async () => {
    const [a] = pages = [await page("user:fresh")];
    a.setPngAttribution(false); await save(a);
    const before = JSON.stringify((await read()).dashboards["user:fresh"].tabs), had = (await copies()).length;
    a.$("#tabs .tab.active .x").click();
    a.press("Delete", await until(() => a.dialog(), "asks")); await wait(50); await save(a);
    assert((await read()).dashboards["user:fresh"].tabs.length === 1 && (await copies()).length === had + 1, "deleted with a copy ");
    assert(/the tab “Ideas”/.test(a.$(".toast.offer").textContent), "offer");
    a.doc.body.dispatchEvent(new a.frame.contentWindow.KeyboardEvent("keydown", {key: "z", ctrlKey: true, bubbles: true}));
    await save(a);
    assert(JSON.stringify((await read()).dashboards["user:fresh"].tabs) === before && a.S.tabId === "ideas", "back in its place and open");
  });
  await scenario("undo a shipped card and a shipped tab", async () => {
    const [a] = pages = [await page("d:semis")];
    a.cardMenu("s1")("Remove from dashboard"); await save(a);
    assert((await read()).dashboards["d:semis"], "saved");
    a.press("Undo", a.$(".toast.offer")); await save(a);
    assert(!(await read()).dashboards["d:semis"] && a.uids().includes("s1"), "as shipped again " + JSON.stringify((await read()).dashboards["d:semis"]));
    a.all("#tabs .tab .x")[1].click();
    a.press("Delete", await until(() => a.dialog(), "asks")); await wait(50); await save(a);
    a.press("Undo", a.$(".toast.offer")); await save(a);
    assert(!(await read()).dashboards["d:semis"] && a.S.cur.tabs.map(t => t.id).join() === "main,other", "tab back");
  });
  await scenario("undo a list and a dashboard", async () => {
    const [a, b] = await two();
    const before = await read();
    a.lists.editWatchlist("alpha");
    a.press("Delete", a.dialog()); a.press("Delete", await until(() => a.all(".modal").length === 2 && a.dialog(), "asks"));
    await until(async () => (await read()).private.watchlists.length === 1, "list deleted");
    await wait(50);
    assert(a.all(".modal").length === 1 && a.$(".le-dd").textContent.includes("Beta"), "the window stays, on the next list");
    assert(/Deleted the list “Alpha”/.test(a.$(".toast.offer").textContent), "offer");
    b.S.state.private.notes = {ONE: "kept"}; b.saveState(); await save(b);
    a.press("Undo", a.$(".toast.offer")); await save(a);
    let now = await read();
    assert(JSON.stringify(now.private.watchlists) === JSON.stringify(before.private.watchlists) && now.private.notes.ONE === "kept" &&
      now.private.watchlist === "alpha", "list back " + JSON.stringify(now.private));
    a.press("Done", a.dialog()); await until(() => !a.dialog(), "closed");
    a.more("Delete dashboard"); a.press("Delete", await until(() => a.dialog(), "asks"));
    await until(async () => !(await read()).dashboards["user:fresh"], "dashboard deleted");
    await until(() => /the dashboard “Fresh”/.test((a.$(".toast.offer") || a.doc.body).textContent), "offer");
    a.press("Undo", a.$(".toast.offer")); await save(a);
    assert(JSON.stringify((await read()).dashboards["user:fresh"]) === JSON.stringify(before.dashboards["user:fresh"]) && a.S.cur.id === "user:fresh", "dashboard back and open");
  });
  await scenario("many quick card deletions make one copy", async () => {
    const [a] = pages = [await page("user:fresh")];
    for (let i = 0; i < 5; i++) add(a, "Bond prices");
    a.S.cards.forEach(c => { c.item.params.period = "quarter"; }); a.touch(); await save(a);
    const full = JSON.stringify((await read()).dashboards["user:fresh"]), had = (await copies()).length;
    await until(() => a.all(".w table").length === 7, "cards loaded");
    for (const uid of a.uids()) { a.cardMenu(uid)("Remove from dashboard"); await save(a); }
    const made = await copies();
    assert((await cardsIn()).length === 0 && made.length === had + 1, "copies made: " + (made.length - had));
    const work = await (await fetch("/api/state/snapshots/" + made[0].id + "/work")).json();
    assert(JSON.stringify(work.dashboards["user:fresh"]) === full, "the state before the first of them");
    for (let i = 0; i < 7; i++) a.press("Undo", a.$(".toast.offer"));
    await save(a);
    assert((await cardsIn()).length === 7, "all back, one by one");
  });
  await scenario("one question with both names", async () => {
    const [a, b] = await two();
    a.S.cur.name = "Rates 2027"; a.touch();
    b.S.cur.name = "Rates desk"; b.touch(); await save(b);
    const saving = a.writer.flush(), box = await until(() => a.dialog(), "asks");
    assert(box.textContent.includes("Both windows renamed this dashboard: “Rates 2027” here, “Rates desk” in the other window") && !/user:|\.name/.test(box.textContent), box.textContent);
    a.press("Keep “Rates desk”", box); await saving; await save(a);
    assert((await read()).dashboards["user:fresh"].name === "Rates desk" && a.$("#dash-title").textContent === "Rates desk" && !a.dialog(), "kept what was named");
  });
  document.title = failed.length ? "FAILED " + failed.join(" || ") + " PASSED " + passed.length : "passed " + passed.length;
})().catch(e => { document.title = "failure " + e.message + " " + e.stack; });
</script>"""


def card(uid, widget, y, x=0):
    return {"uid": uid, "widgetId": widget, "backend": "x", "x": x, "y": y, "w": 20, "h": 14, "params": {}, "groups": []}


GROUPS = [{"name": "Symbol", "paramName": "symbol", "value": "AAPL"}]
BOARDS = [
    {"id": "d:semis", "name": "Semis", "groups": GROUPS, "tabs": [
        {"id": "main", "name": "Main", "items": [card("s1", "x_one", 0), card("s2", "x_two", 14), card("s3", "x_three", 28), card("s4", "x_two", 42)]},
        {"id": "other", "name": "Other", "items": [card("s5", "x_one", 0)]}]},
    {"id": "d:company", "name": "Company", "groups": GROUPS, "tabs": [{"id": "main", "name": "Main", "items": [card("c1", "x_one", 0)]}]},
]
WIDGETS = {key: {"widgetId": key, "name": name, "description": "", "category": "Test", "endpoint": key.replace("_", "/", 1), "type": "table",
                 "gridData": {"w": 20, "h": 14}, "source": "Test",
                 "params": [{"paramName": "period", "label": "Period", "type": "text", "value": "annual"}],
                 "data": {"table": {"columnsDefs": [{"field": "who", "headerName": "Who"}, {"field": "role", "headerName": "Role"}]}}}
           for key, name in (("x_one", "Insider buys"), ("x_two", "Director trades"), ("x_three", "Bond prices"))}
START = {
    "v": 4, "uidrev": "1.9.2", "_rev": 2,
    "dashboards": {"user:fresh": {"id": "user:fresh", "name": "Fresh", "source": "user", "groups": GROUPS, "tabs": [
        {"id": "ideas", "name": "Ideas", "items": [card("w1", "x_one", 0), card("w2", "x_two", 14)]}, {"id": "more", "name": "More", "items": []}]}},
    "private": {"v": 1, "watchlists": [{"id": "alpha", "name": "Alpha", "symbols": ["ONE"]}, {"id": "beta", "name": "Beta", "symbols": ["TWO"]}],
                "watchlist": "alpha"},
}


class Handler(server.Handler):
    asked = 0

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/probe":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if path == "/asked":
            return self._send(200, str(Handler.asked).encode(), "text/plain")
        if path == "/api/config":
            return self._json(200, {"backends": [{"id": "x", "name": "Terminal", "url": ""}], "budgets": server.contract.client_budgets()})
        if path == "/api/services":
            return self._json(200, {"dashboards": {"shown": "built"}})
        if path == "/widgets.json":
            return self._json(200, WIDGETS)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": BOARDS, "layoutRev": "1.9.2"}, {"X-Dashboards": "built"})
        if path in ("/x/one", "/x/two", "/x/three"):
            Handler.asked += 1
            return self._json(200, {"results": [{"who": f"Person {i}", "role": "director" if i == 3 else "officer"} for i in range(12)],
                                    "sources": [{"name": "Test", "url": "https://example.com"}], "as_of": "2026-12-30"})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/reset":
            begin()
            return self._json(200, {})
        return super().do_POST()

    def do_PUT(self):
        SEEN.add(self.headers.get("X-Dashboards"))
        return super().do_PUT()


SEEN = set()
turn = [0]


def begin():
    """The same saved work for every scenario, in a folder of its own."""
    turn[0] += 1
    server.STATE_DIR = TMP_LOCAL / f"turn{turn[0]}" / "state"
    server.STATE_FILE = server.STATE_DIR / "state.json"
    server.STATE_DIR.mkdir(parents=True)
    server.STATE_FILE.write_text(json.dumps(START), encoding="utf-8")


PAGE = PAGE.encode()
server.log = lambda *_: None
begin()
srv = browser_server(server.ThreadingHTTPServer, Handler)
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    result = subprocess.run([find_browser(), "--headless=new", "--disable-gpu", "--disable-extensions", "--no-first-run",
                             "--disable-background-networking", "--disable-background-timer-throttling", "--window-size=1400,900",
                             "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                             f"--user-data-dir={TMP_LOCAL / 'profile'}", "--virtual-time-budget=150000", "--dump-dom",
                             f"http://127.0.0.1:{srv.server_port}/probe"], timeout=150, capture_output=True, check=True)
finally:
    srv.shutdown()
    srv.server_close()
title = re.search(r"<title>(.*?)</title>", result.stdout.decode(errors="replace"), re.S)
for part in (title[1] if title else "missing browser report").split(" || "):
    print("  " + part)
check(title and title[1] == "passed 14", "two windows share the saved work")
check(SEEN == {"built"}, f"every save names the card set of its page ({SEEN})")
print("CASE share")
done("test_state_share")
