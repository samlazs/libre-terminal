"""What someone changes on cards while the dashboards of this computer are still being built: seen as not saved at the tab bar and in the banner, kept on the page,
also through a reload, and saved by itself once the built set is there. Real pages in a headless browser on the real service (terminal/static/dashboards.js)."""
import copy
import json
import sys

from _browser import find_browser
from _common import check, done

if not find_browser():
    print("test_waiting_cards: skipped: Microsoft Edge / Chrome not found")
    print("test_waiting_cards: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import _windows  # noqa: E402
import server  # noqa: E402

BUILT = {"dashboards": _windows.BOARDS, "layoutRev": "1.9.2"}
OTHER = copy.deepcopy(BUILT)                                          # another card has the id s2, and the rest is the same
OTHER["dashboards"][0]["tabs"][0]["items"][1]["widgetId"] = "x_three"
SAME = copy.deepcopy(BUILT)                                           # the same cards, one of them with new words on its dashboard
SAME["dashboards"][0]["description"] = "Built here"
MOVED = copy.deepcopy(BUILT)                                          # since 1.9.1 the card s1 is called s2
MOVED["dashboards"][0]["moved"] = [["1.9.2", {"s1": "s2"}]]
SETS = {"built": BUILT, "other": OTHER, "same": SAME, "moved": MOVED}
now = {}


class Handler(_windows.Handler):
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/api/services":
            return self._json(200, {"dashboards": {"shown": now["shown"], "state": now["state"], "why": now.get("why", "")}})
        if path == "/api/dashboards":
            got = SETS[now.get("set", "built")]
            if now["shown"] == "missing":
                return self._json(503, {"detail": "The dashboards are not built yet.", "sections": [], "dashboards": []})
            if now["shown"] != "built":
                got = {**got, "layoutRev": "", "cardRev": now.get("rev", "1.9.2")}
            return self._json(200, got, {"X-Dashboards": now["shown"]})
        if path == "/puts":
            return self._json(200, PUTS)
        return super().do_GET()

    def do_POST(self):
        if self.path == "/reset":
            now.clear()
            now.update(shown="bundled", state="building")
            PUTS.clear()
            return super().do_POST()
        if self.path in ("/now", "/file"):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/file":
                server.STATE_FILE.write_text(json.dumps(body), encoding="utf-8")
            else:
                now.update(body)
            return self._json(200, {})
        return super().do_POST()

    def do_PUT(self):
        self.sent = self.headers.get("X-Dashboards")
        if now.get("busy"):
            self.rfile.read(int(self.headers["Content-Length"]))
            return self._json(503, {"detail": "Another program is using your saved work. Trying again.", "busy": True})
        return super().do_PUT()

    def _json(self, code, obj, *more, **kw):
        if self.command == "PUT":
            PUTS.append([self.sent, code])
        return super()._json(code, obj, *more, **kw)


PUTS = []
CASES = r"""
  const post = (path, body) => fetch(path, {method: "POST", body: JSON.stringify(body)});
  const set = body => post("/now", body);
  const built = more => set({shown: "built", state: "ready", ...more});
  const puts = async () => (await fetch("/puts")).json();
  const line = t => t.$("#save-status"), banner = t => t.$("#banner");
  const buttons = t => t.all("button", line(t)).map(b => b.textContent).join();
  const open = async (desk, tab) => { const t = await page(desk || "d:semis", tab); pages.push(t); return t; };
  /** The line is on screen, at the tab bar, and the banner says why. */
  function seen(t, why, word) {
    const r = line(t).getBoundingClientRect(), b = banner(t).getBoundingClientRect(), at = t.doc.elementFromPoint(r.left + 12, r.top + r.height / 2);
    assert(r.width > 60 && r.right <= 1300 && r.top >= 0 && r.bottom < 200 && line(t).contains(at), "the line is seen: " + JSON.stringify(r) + (at && at.outerHTML.slice(0, 80)));
    assert(line(t).textContent.startsWith(word || "Not saved yet") && line(t).className === "unsaved" && buttons(t) === (word ? "Retry,Download draft" : "Download draft"), "the line says " + line(t).textContent);
    assert(b.height > 10 && b.width > 600 && why.test(banner(t).textContent), "the banner says " + banner(t).textContent);
  }
  const PREPARING = /still being prepared.*kept on this page and saved as soon as/;
  const waiting = t => until(() => /^Not saved/.test(line(t).textContent), "says that it is not saved");
  const saved = async t => { await until(() => t.S.dashboardsShown === "built" && !t.writer.pending(), "saves by itself"); assert(line(t).textContent === "Saved" && !/dashboards/.test(banner(t).textContent), "then says so: " + line(t).textContent + banner(t).textContent); };
  const untouched = async () => { const s = await read(); assert(s._rev === 2 && !s.dashboards["d:semis"], "nothing of it is in the file yet"); };
  const over = async tab => ((await read()).dashboards["d:semis"].overrides || {})[tab || "main"];
  const again = async t => {                                             // a reload of this tab
    await new Promise(r => { t.frame.onload = r; t.frame.contentWindow.location.reload(); });
    const n = t.frame.contentWindow.T; await n.bootReady;
    Object.assign(n, {doc: t.frame.contentDocument, frame: t.frame, said: []});
    n.$ = (q, at) => (at || n.doc).querySelector(q); n.all = (q, at) => Array.from((at || n.doc).querySelectorAll(q));
    n.uids = () => n.all(".w").map(w => w.dataset.uid);
    pages[pages.indexOf(t)] = n;
    return n;
  };
  const rename = (t, name) => {
    t.$("#tabs .tab.on, #tabs .tab.active, #tabs .tab").dispatchEvent(new MouseEvent("dblclick", {bubbles: true}));
    const box = t.$(".modal input"); box.value = name;
    box.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true}));
  };
  const tabs = t => t.$("#tabs").textContent;

  for (const closed of [false, true]) await scenario("a renamed tab, sidebar " + (closed ? "closed" : "open"), async () => {
    const t = await open();
    if (closed) t.$("#btn-collapse").click();
    assert(!line(t).textContent && !/dashboards/.test(banner(t).textContent), "nothing is said before a change");
    rename(t, "Mine now"); await waiting(t);
    assert(/Mine now/.test(tabs(t)), "the name is on screen");
    seen(t, PREPARING); await untouched();
    const card = t.$('.w[data-uid="s1"]'); card.mark = 1;
    await built();
    await saved(t);
    assert((await over()).name === "Mine now" && /Mine now/.test(tabs(t)) && t.$('.w[data-uid="s1"]').mark === 1, "in the file, no card was drawn again");
    const fresh = await open(); assert(/Mine now/.test(tabs(fresh)), "a new page has it");
    assert((await puts()).every(p => p[0] === "built" && p[1] === 200), "nothing was refused: " + JSON.stringify(await puts()));
  });
  const CHANGES = {
    "a moved card": [t => { const e = t.S.cur.tabs[0].items; e[0].y = 14; e[1].y = 0; t.S.grid.layout(true); t.touch(); }, async () => (await over()).cards.s1.y === 14 && (await over()).cards.s2.y === 0],
    "a resized card": [t => { t.S.cur.tabs[0].items[0].w = 33; t.S.grid.layout(true); t.touch(); }, async () => (await over()).cards.s1.w === 33],
    "a deleted card": [t => { t.cardMenu("s3")("Remove from dashboard"); }, async t => (await over()).cards.s3.hidden === true && !t.uids().includes("s3")],
    "an added card": [t => { add(t, "Bond prices"); }, async t => (await over()).added[0].widgetId === "x_three" && t.uids().length === 5],
    "a flipped card": [t => { t.S.state.cardview = {"d:semis": {s1: {flip: true}}}; t.saveState(); }, async () => (await read()).cardview["d:semis"].s1.flip === true],
    "a deleted tab": [t => { t.$("#tabs .x").click(); t.press("Delete", t.dialog()); }, async t => (await read()).dashboards["d:semis"].hiddenTabs[0] === "main"],
    "a new dashboard": [t => { t.more("New dashboard…"); t.$(".modal input").value = "Fresh start"; t.press("Create", t.dialog()); },
      async t => Object.values((await read()).dashboards).some(d => d.name === "Fresh start") && t.S.cur.name === "Fresh start"]};
  for (const [name, [change, kept]] of Object.entries(CHANGES)) await scenario(name, async () => {
    const t = await open();
    await change(t); await waiting(t);
    seen(t, PREPARING); await untouched();
    const n = await again(t); await waiting(n);
    seen(n, PREPARING); await untouched();
    await built(); await saved(n);
    assert(await kept(n), "kept through a reload and in the file: " + JSON.stringify(await read()).slice(0, 700));
  });
  await scenario("a reload after the build is done", async () => {
    const t = await open(); rename(t, "Mine now"); await waiting(t);
    await built();
    const n = await again(t); await saved(n);
    assert(/Mine now/.test(tabs(n)) && (await over()).name === "Mine now", "saved");
    const m = await again(n); await wait(100);
    assert(/Mine now/.test(tabs(m)) && !line(m).textContent && (await read())._rev === 3, "once");
  });
  await scenario("a change on the page and one in another window", async () => {
    const t = await open(); rename(t, "Mine now"); await waiting(t);
    await set({shown: "built"}); const b = await page("d:semis"); await set({shown: "bundled"}); pages.push(b);
    b.S.state.private.notes = {ONE: "from b"}; b.S.cur.tabs[1].name = "Theirs"; b.touch(); await save(b);
    const n = await again(t); await waiting(n);
    await built(); await saved(n);
    const s = await read();
    assert(s.private.notes.ONE === "from b" && (await over()).name === "Mine now" && (await over("other")).name === "Theirs", "both stay: " + JSON.stringify(s.dashboards["d:semis"]));
  });
  await scenario("what says nothing about cards is saved at once", async () => {
    const t = await open(); await set({shown: "earlier", state: "failed", why: "the legacy data service did not start"});
    const e = await open();
    e.S.state.private.notes = {ONE: "kept"}; e.saveState();
    await until(() => !e.writer.pending(), "saved");
    assert(line(e).textContent === "Saved" && (await read()).private.notes.ONE === "kept", "a note alone");
    rename(e, "Mine now"); e.S.state.private.notes = {ONE: "second"}; e.saveState();
    await until(async () => (await read()).private.notes.ONE === "second", "the note goes, the tab waits");
    await until(() => /^Not saved/.test(line(e).textContent), "and the page says so");
    seen(e, /could not be prepared \(the legacy data service did not start\).*not saved\. Press Restart/, "Not saved ");
    assert(!(await read()).dashboards["d:semis"], "not in the file");
    e.$("#btn-more"); await built(); t.press("Retry", line(e)); await saved(e);
    assert((await over()).name === "Mine now" && (await puts()).every(p => p[1] === 200), "Retry takes the built set at once");
  });
  await scenario("the build fails while a change waits, a later one works", async () => {
    const t = await open(); rename(t, "Mine now"); await waiting(t); seen(t, PREPARING);
    await set({state: "failed", why: "no answer"});
    await until(() => /could not be prepared \(no answer\)/.test(banner(t).textContent), "says so");
    seen(t, /could not be prepared/, "Not saved ");
    await built(); t.press("Retry", line(t)); await saved(t);
    assert((await over()).name === "Mine now", "saved");
  });
  await scenario("the built set has other cards", async () => {
    const t = await open(); t.S.state.cardview = {"d:semis": {s2: {flip: true}}}; t.saveState(); await waiting(t);
    await built({set: "other"});
    await until(() => /turned out different.*“Semis” cannot be saved/.test(banner(t).textContent), "says which dashboard");
    seen(t, /Download your draft, then reload/, "Not saved ");
    await untouched(); assert(!(await puts()).length, "and sends nothing");
    const n = await again(t);
    assert(/could not be kept/.test(banner(n).textContent) && !(n.S.state.cardview || {})["d:semis"] && !n.writer.pending(), "after a reload the page shows the file and says that the change is gone");
  });
  await scenario("other words on the same cards", async () => {
    const t = await open(); await built({set: "same"});
    await until(() => t.S.dashboardsShown === "built", "takes the built set without a change");
    assert(t.S.cur.description === "Built here" && t.uids().length === 4 && !(await puts()).length && !line(t).textContent, "shows it and saves nothing");
  });
  await scenario("a layout of an earlier version", async () => {
    const old = {...await read(), uidrev: "1.9.1", cardview: {"d:semis": {s1: {flip: true}}}}; await post("/file", old);
    await set({set: "moved"});
    const t = await open();
    assert(t.S.state.cardview["d:semis"].s2.flip && !line(t).textContent, "shown on its card, nothing is asked for");
    t.S.state.private.notes = {ONE: "kept"}; t.saveState(); await until(() => !t.writer.pending(), "a note");
    let s = await read(); assert(s.uidrev === "1.9.1" && s.cardview["d:semis"].s1.flip && line(t).textContent === "Saved", "the file keeps its old ids");
    rename(t, "Mine now"); await waiting(t);
    await built(); await saved(t); s = await read();
    assert(s.uidrev === "1.9.2" && s.cardview["d:semis"].s2.flip && !s.cardview["d:semis"].s1 && (await over()).name === "Mine now", "moved once, with the change: " + JSON.stringify(s.cardview));
  });
  await scenario("no dashboards at all, then the built ones", async () => {
    await set({shown: "missing"});
    const f = document.createElement("iframe"); f.style.cssText = "width:1300px;height:800px";
    await new Promise(r => { f.onload = r; f.src = "/"; document.body.append(f); });
    const t = f.contentWindow.T; await t.bootReady; t.frame = f; pages.push(t); t.$ = q => f.contentDocument.querySelector(q);
    assert(/not built yet/.test(banner(t).textContent), "says so");
    await built(); await until(() => t.S.generated.length === 2 && !/not built/.test(banner(t).textContent), "takes them by itself");
  });
  await scenario("a file that another program holds looks the same", async () => {
    const t = await open(), look = () => { const l = line(t), c = t.frame.contentWindow.getComputedStyle(l), r = l.getBoundingClientRect(), b = banner(t).getBoundingClientRect();
      return [/^Not saved/.test(l.textContent), l.className, c.color, c.borderColor, r.top, r.right, b.left, b.width, banner(t).className].join(); };
    rename(t, "Mine now"); await waiting(t); const one = look();
    await built({busy: true}); await until(() => /Another program/.test(banner(t).textContent), "the file is held"); await until(() => /^Not saved/.test(line(t).textContent), "waits on");
    assert(look() === one, "same place and look: " + one + " / " + look());
    const n = await again(t); await until(() => /Another program/.test(banner(n).textContent), "still held");
    assert(/Mine now/.test(tabs(n)), "kept through a reload here too");
    await set({busy: false}); assert(buttons(n) === "Retry,Download draft", "with a way to ask at once: " + line(n).textContent); line(n).querySelector("button").click(); await saved(n);
    assert((await over()).name === "Mine now", "saved");
  });
  await scenario("Stop while a change waits", async () => {
    const t = await open(); rename(t, "Mine now"); await waiting(t);
    let stops = 0; const ask = t.request; t.request = (url, ...x) => /services\/stop/.test(url) ? (stops++, Promise.resolve(new Response("{}"))) : ask(url, ...x);
    for (const go of ["Cancel", "Stop anyway"]) {
      t.stopTerminal(); t.press("Stop", t.dialog());
      await until(() => t.dialog() && /not saved yet/.test(t.dialog().textContent), "asks");
      t.press(go, t.dialog()); await wait(50);
      assert(stops === (go === "Cancel" ? 0 : 1), go + ": " + stops);
    }
    assert(/has stopped/.test(t.doc.body.textContent), "stopped");
  });
  await scenario("a slow answer names the sources of the card", async () => {
    await built(); const t = await open(), w = t.frame.contentWindow, timer = w.setTimeout, ask = t.request, card = t.S.cards[0], words = () => t.$('.w[data-uid="s1"] .msg').textContent;
    w.setTimeout = (f, ms, ...x) => timer.call(w, f, ms / 10, ...x);               // half a second for five
    t.request = (url, ...x) => /x\/one/.test(url) ? new Promise(() => {}) : ask(url, ...x);
    for (const [src, says] of [[null, "Test"], [["SEC", "Yahoo Finance"], "SEC · Yahoo Finance"]]) {
      if (src) card.item.src = src;
      card.setParamValue("period", says); assert(words() === "Loading…", "at first: " + words());
      await wait(700); assert(words() === "Waiting for " + says + "…", "after five seconds: " + words());
      await wait(1100); assert(words() === "Still waiting for " + says + ". The card fills by itself when the answer is there.", "after fifteen: " + words());
    }
  });
  await scenario("a deletion that needs an answer is refused with the reason", async () => {
    const t = await open("user:fresh");
    assert(!await t.deleteOwned("user:fresh"), "refused");
    assert(/still being prepared\. Nothing was changed\. Try again/.test(t.said.at(-1)) && t.S.cur.id === "user:fresh" && !line(t).textContent, "said: " + t.said + line(t).textContent);
    await set({state: "failed"}); await until(async () => { t.deleteOwned("user:fresh"); await wait(200); return /could not be prepared.*Press Restart/.test(t.said.at(-1)); }, "another reason after a failed build");
    await set({shown: "built", state: "ready"}); rename(t, "Later"); await waiting(t); t.press("Retry", line(t)); await saved(t);
    assert(await t.deleteOwned("user:fresh") && !(await read()).dashboards["user:fresh"], "then it works");
  });
"""
_windows.Handler = Handler
report = _windows.run(CASES)
check(report == "passed 21", report)
print("CASE waiting")
done("test_waiting_cards")
