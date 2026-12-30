"""Two independent page contexts share a real state service and disposable storage."""
import json
import re
import subprocess
import threading

from _common import TMP_LOCAL, browser_server, check, done
from _browser import find_browser
import server

PAGE = b"""<!doctype html><title>starting</title><body><script>
(async () => {
  function assert(value, label) { if (!value) throw Error(label); }
  async function page() {
    const f = document.createElement("iframe");
    await new Promise(resolve => { f.onload = resolve; f.src = "/"; document.body.append(f); });
    const t = f.contentWindow.T;
    await t.bootReady;
    assert(t.S.booted && !t.S.stateBroken, "boot");
    return t;
  }
  async function save(t) {
    for (let i = 0; i < 4 && t.writer.pending(); ++i) await t.writer.flush();
    assert(!t.writer.pending(), "save");
  }
  const read = async () => (await fetch("/api/state")).json();
  const early = await page();
  early.setPngAttribution(false);
  assert(early.S.dashboardsShown === "earlier" && !await early.writer.flush() && (await read())._rev === 2,
         "earlier page saved after service reported built");
  early.writer.close();
  document.querySelector("iframe").remove();
  const a = await page();
  assert(a.addressHistory() && a.S.state.ui.addr === true, "history defaults on");
  a.setAddressHistory(false);
  await save(a);
  const b = await page();
  assert(!b.addressHistory() && a.S.stateScope === b.S.stateScope && /^[a-f0-9]{24}$/.test(b.S.stateScope),
         "saved consent or opaque root/profile");
  a.openDashboard("d:markets", "overview", false, {Symbol:"AAA", Country:"CA"});
  await save(a);
  await b.writer.refresh();
  b.openDashboard("d:markets", "other", false, {Symbol:"BBB", Country:"US"});
  await save(b);
  await a.writer.refresh();
  function places() {
    assert(a.S.cur.groups[0].value === "AAA" && a.S.tabId === "overview", "lost first company or tab");
    assert(b.S.cur.groups[0].value === "BBB" && b.S.tabId === "other", "lost second company or tab");
    assert(a.S.cur.groups[1].value === "CA" && b.S.cur.groups[1].value === "US", "lost country");
  }
  places();
  const wrap = document.querySelector("iframe").contentDocument.getElementById("canvas-wrap");
  wrap.style.cssText = "display:block;height:60px;overflow:auto;flex:none";
  wrap.appendChild(document.createElement("div")).style.height = "900px";
  wrap.scrollTop = 140;
  assert(wrap.scrollTop === 140, "scroll fixture");
  a.setPngAttribution(false);
  b.S.cur.tabs[1].name = "Second tab";
  b.touch();
  b.research.shortlist("XYZ", "watch");
  await Promise.all([save(a), save(b)]);
  await Promise.all([a.writer.refresh(), b.writer.refresh()]);
  places();
  assert(a.S.cur.tabs[1].name === "Second tab", "missing layout change");
  assert(wrap.scrollTop === 140, "lost scroll");
  function verify(t) {
    const l = t.portableLayouts(), p = t.privateBackup().private;
    assert(l.ui.pngAttribution === false && l.groups["d:markets"].Symbol === "BBB", "exports");
    assert(p.watchlists[0].id === "watch" && p.watchlists[0].symbols.includes("XYZ"), "list");
    assert(!("addr" in l.ui) && t.S.state.ui.addr === false, "privacy");
  }
  verify(a); verify(b);
  const doc = a.writer.accepted();
  doc.ui.collapsed.rejected = true;
  assert(!await a.writer.commit(doc, a.writer.version(), "import"), "failed import accepted");
  a.S.state.ui.collapsed.sources = true;
  a.saveState();
  await save(a);
  assert(await a.deleteOwned("user:one", false), "delete");
  const saved = await read();
  assert(!saved.dashboards["user:one"] && saved.ui.collapsed.sources && !saved.ui.collapsed.rejected, "saved copy");
  Array.from(document.querySelectorAll("iframe")).forEach(f => f.remove());
  for (let i = 0; i < 2; i++) {
    const t = await page();
    verify(t);
    const l = t.portableLayouts();
    assert(!l.dashboards["user:one"] && !l.ui.collapsed.rejected && l.ui.collapsed.sources, "reopen " + i);
    assert(t.writer.accepted()._rev === saved._rev, "unexpected write");
  }
  const t = await page(), frame = Array.from(document.querySelectorAll("iframe")).at(-1);
  const draft = JSON.parse(t.serializeState());
  draft.ui.addr = true;
  draft.dashboards["user:in19"] = {id:"user:in19", source:"user", name:"In 1.9", groups:[], tabs:[]};
  draft.private.notes = {C:"from 1.9"};
  const parsed = t.validateLayoutImport(JSON.stringify(draft));
  assert(parsed.ok && t.validateLayoutImport(JSON.stringify(draft), true).ok && !("addr" in parsed.data.ui),
         "draft import and consent");
  async function preview(data, layouts, personal, replace=false) {
    const applied = t.previewWork(data);
    const doc = frame.contentDocument;
    for (let i=0; i<500 && !doc.querySelector(".modal select"); i++) await new Promise(r => setTimeout(r, 10));
    const box = doc.querySelector(".modal");
    const ticks = box.querySelectorAll("input[type=checkbox]");
    assert(ticks.length >= 2 && box.querySelector("select").value === "add", "one preview, add by default");
    if (ticks[0].checked !== layouts) ticks[0].click();
    if (ticks[1].checked !== personal) ticks[1].click();
    if (replace) {
      box.querySelector("select").value = "replace";
      box.querySelector("select").dispatchEvent(new Event("change"));
    }
    box.querySelector(".danger").click();
    assert(await applied, "preview commit");
  }
  await preview(parsed.data, true, true);
  const newer = structuredClone(parsed.data);
  newer.dashboards["user:in19"].name = "Earlier version";
  newer.private.notes = {B:"from 2.0"};
  await preview(newer, true, false);
  let state = await read();
  assert(state.dashboards["user:in19"].name === "In 1.9" && Object.values(state.dashboards).some(d =>
    d.name && d.name.includes("Earlier version") && d.name.includes("copy")) && !state.private.notes.B, "keep both layouts");
  await preview(newer, false, true);
  state = await read();
  assert(state.private.notes.B && state.private.notes.C && !state.ui.addr, "private only preserves newer notes and consent");
  await preview(newer, true, false, true);
  state = await read();
  assert(state.dashboards["user:in19"].name === "Earlier version" && state.private.notes.C, "explicit replace layouts only");
  t.S.state.groups = {"d:markets": {Symbol:"AAA", Country:"CA"}};
  t.S.state.private.watchlists.push({id:"w2", name:"Second list", symbols:[]});
  t.saveState(); await save(t);
  const stale = await page(), prompts = [];
  const staleDoc = Array.from(document.querySelectorAll("iframe")).at(-1).contentDocument;
  const held = staleDoc.body.appendChild(staleDoc.createElement("div"));
  held.className = "modal";
  stale.confirm = async msg => { prompts.push(msg); return false; };
  const restore = t.writer.accepted();
  t.S.state.groups["d:markets"].Symbol = "CCC";
  t.saveState(); await save(t);
  restore._rev = t.S.state._rev;
  assert(await t.writer.commit(restore, t.writer.version(), "layout"), "restore AAA");
  stale.S.state.groups["d:markets"] = {Symbol:"BBB", Country:"US"};
  stale.saveState(); await save(stale);
  state = await read();
  assert(prompts.length === 1 && prompts[0].includes("Symbol") && !prompts[0].includes("Country") &&
         state.groups["d:markets"].Symbol === "AAA" && state.groups["d:markets"].Country === "US", "restore barrier " + prompts);
  await t.writer.refresh();
  assert(await t.deleteOwned("w2", true) && await t.deleteOwned("user:in19"), "delete list and layout");
  stale.S.state.private.watchlist = "w2";
  stale.S.state.private.wlsel = {"d:markets:c1":"w2"};
  stale.S.state.groups["user:in19"] = {Symbol:"TSLA"};
  stale.saveState(); await save(stale);
  state = await read();
  assert(!state.groups["user:in19"] && state.private.watchlist !== "w2" &&
    !Object.values(state.private.wlsel || {}).includes("w2"), "deleted references");
  await t.writer.refresh();
  t.S.state.private.watchlists.push({id:"w3",name:"Third",symbols:["ABC"]});
  t.saveState(); await save(t);
  const modal = await page(), modalDoc = Array.from(document.querySelectorAll("iframe")).at(-1).contentDocument;
  modalDoc.body.appendChild(modalDoc.createElement("div")).className = "modal";
  modal.confirm = async msg => { prompts.push(msg); return true; };
  t.S.state.private.watchlists.find(x => x.id === "w3").name = "Renamed list";
  t.saveState(); await save(t);
  assert(await modal.deleteOwned("w3", true) && prompts.at(-1).includes("Renamed list") &&
    !(await read()).private.watchlists.some(l => l.id === "w3"), "stale modal fresh preview and retry");
  await t.writer.refresh();
  t.S.state.private.watchlists.push({id:"w4",name:"Fourth",symbols:[]});
  t.saveState(); await save(t);
  const request = t.request;
  t.request = async (url, opts) => {
    const r = await request(url, opts);
    if (opts && opts.headers && opts.headers["X-State-Action"] === "delete" && r.ok) {
      t.request = request;
      const after = await fetch("/api/state"), latest = await after.json();
      for (const k of Object.keys(latest)) if (k.startsWith("_") && k !== "_rev") delete latest[k];
      latest.private.notes.intervening = "kept";
      const again = await fetch("/api/state", {method:"PUT", headers:{"Content-Type":"application/json",
        "X-State-Op":"intervening", "X-State-Base":after.headers.get("X-State-Base")}, body:JSON.stringify(latest)});
      if (!again.ok) throw Error("second writer");
      throw Error("lost answer");
    }
    return r;
  };
  assert(await t.deleteOwned("w4", true) && t.S.state.private.notes.intervening &&
    !t.S.state.private.watchlists.some(l => l.id === "w4"), "lost delete receipt after another save");
  async function undo() {
    const menu = t.menu;
    let item;
    t.menu = (anchor, items) => { item = items.find(x => x.label === t.stateWords.undo); };
    frame.contentDocument.getElementById("btn-more").click();
    t.menu = menu;
    assert(item, "undo offered");
    await item.onClick();
  }
  await undo();
  state = await read();
  assert(state.private.notes.intervening && state.private.watchlists.some(l => l.id === "w4"),
    "undo after lost receipt preserves intervening writer");
  t.S.state.private.wlsel = {"d:markets:c1":"w4"};
  t.S.state.dashboards["d:markets"] = {id:"d:markets",mode:"overrides",overrides:{overview:{name:"Edited"}}};
  t.saveState(); await save(t);
  assert(await t.deleteOwned("d:markets") && (await read()).private.wlsel["d:markets:c1"] === "w4",
    "reset keeps list pins");
  await undo();
  assert((await read()).dashboards["d:markets"].overrides.overview.name === "Edited", "undo reset");
  const savedPrompts = prompts.length;
  held.remove(); await stale.writer.refresh(); staleDoc.body.appendChild(held);
  t.sec.remember("ALPHA"); await save(t);
  stale.sec.remember("BETA"); await save(stale);
  assert((await read()).private.recent.slice(0,2).map(x => x.s).join() === "BETA,ALPHA" &&
    prompts.length === savedPrompts, "recent companies merge without asking");
  await t.writer.refresh();
  const status = frame.contentDocument.getElementById("save-status");
  const banner = frame.contentDocument.getElementById("banner");
  let fault, puts = 0, lastPut;
  t.request = (url, opts) => {
    if (opts && opts.method === "PUT") {
      puts++; lastPut = opts;
      if (fault) { opts = {...opts, headers:{...opts.headers, "X-Test-Fault":fault}}; fault = ""; }
    }
    return request(url, opts);
  };
  t.S.state.private.watchlists.push({id:"busy",name:"Busy",symbols:[]});
  t.saveState(); await save(t);
  puts = 0; fault = "busy";
  assert(await t.deleteOwned("busy", true) && puts === 2 && !(await read()).private.watchlists.some(l => l.id === "busy"),
    "busy special action waits and retries");
  puts = 0; fault = "busy"; await undo();
  assert(puts === 2 && (await read()).private.watchlists.some(l => l.id === "busy"), "busy undo retries");
  for (const [cause, phrase] of [["denied",/read.only/i],["full",/space/i],["large",/5 MB/i]]) {
    fault = cause;
    t.S.state.private.notes.problem = cause; t.saveState();
    assert(!await t.writer.flush() && phrase.test(status.textContent + banner.textContent) &&
      /Retry/.test(status.textContent) && !status.textContent.includes(".."), "reason and retry " + cause);
    await save(t);
  }
  t.S.state.private.notes.big = "x".repeat(90000); t.saveState(); await save(t);
  t.S.state.private.notes.small = "last edit"; t.saveState();
  frame.contentWindow.dispatchEvent(new Event("pagehide"));
  await t.writer.flush();
  state = await read();
  assert(lastPut.keepalive && lastPut.body.length < 60000 && state.private.notes.small === "last edit" &&
    state.private.notes.big.length === 90000, "large workspace close saves changed part");
  const damaged = await page();
  const damagedDoc = Array.from(document.querySelectorAll("iframe")).at(-1).contentDocument;
  const realRequest = damaged.request;
  damaged.request = (url, opts) => {
    if (opts && opts.method === "PUT") opts.headers["X-Test-Fault"] = "damaged";
    return realRequest(url, opts);
  };
  damaged.S.state.private.notes.problem = "damaged"; damaged.saveState();
  assert(!await damaged.writer.flush() && damaged.S.stateBroken &&
    /damaged/i.test(damagedDoc.getElementById("banner").textContent), "damaged during save explains recovery");
  fault = "missing";
  t.S.state.private.notes.problem = "missing"; t.saveState();
  assert(!await t.writer.flush() && t.S.stateBroken && /missing/i.test(banner.textContent) &&
    /reopen/i.test(banner.textContent) && /Download draft/.test(status.textContent), "missing during save explains recovery");
  document.title = "passed";
})().catch(e => { document.title = "failure " + e.message + " " + e.stack; });
</script>"""

desk = {"id": "d:markets", "name": "Markets",
        "groups": [{"name": "Symbol", "paramName": "symbol", "value": "AAA"},
                   {"name": "Country", "paramName": "country", "value": "CA"}],
        "tabs": [{"id": name, "name": name, "items": []} for name in ("overview", "other")]}


class Handler(server.Handler):
    def do_GET(self):
        if self.path == "/probe":
            return self._send(200, PAGE, "text/html; charset=utf-8")
        if self.path == "/api/config":
            return self._json(200, {"backends": [], "budgets": server.contract.client_budgets()})
        if self.path == "/api/services":
            return self._json(200, {"dashboards": {"shown": "built"}})
        if self.path == "/api/dashboards":
            phase = self.server.phase
            self.server.phase = "built"
            return self._json(200, {"dashboards": [desk], "layoutRev": "1.9.2"}, {"X-Dashboards": phase})
        return super().do_GET()

    def do_PUT(self):
        if self.headers.get("X-State-Action") == "import":
            self.rfile.read(int(self.headers["Content-Length"]))
            self.server.rejected += 1
            return self._json(503, {"detail": "Test rejection"})
        return super().do_PUT()


save_state = server._save_state


def faulted_save(obj, headers):
    fault = headers.get("X-Test-Fault")
    if fault == "busy":
        raise TimeoutError("another window is saving")
    if fault == "denied":
        raise PermissionError(13, "Access is denied.")
    if fault == "full":
        raise OSError(28, "full")
    if fault == "large":
        return 413, {"detail": "state too large"}, None
    if fault == "missing":
        server.STATE_FILE.unlink()
    if fault == "damaged":
        server.STATE_FILE.write_bytes(b"{")
    return save_state(obj, headers)


server._save_state = faulted_save
server.log = lambda *_: None
assert server.STATE_FILE.is_relative_to(TMP_LOCAL)
server.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
server.STATE_FILE.write_text(json.dumps({
    "v": 4, "uidrev": "1.9.2", "_rev": 2,
    "dashboards": {"user:one": {**desk, "id": "user:one", "name": "Mine", "source": "user"}},
    "private": {"v": 1, "watchlists": [{"id": "watch", "name": "Mine", "symbols": ["ABC"]}], "watchlist": "watch"}
}), encoding="utf-8")
srv = browser_server(server.ThreadingHTTPServer, Handler)
srv.phase = "earlier"
srv.rejected = 0
threading.Thread(target=srv.serve_forever, daemon=True).start()
try:
    result = subprocess.run([find_browser(), "--headless=new", "--disable-gpu", "--disable-extensions",
                             "--no-first-run", "--disable-background-networking", "--disable-background-timer-throttling",
                             "--host-resolver-rules=MAP * ~NOTFOUND,EXCLUDE 127.0.0.1",
                             f"--user-data-dir={TMP_LOCAL / 'profile'}", "--virtual-time-budget=30000", "--dump-dom",
                             f"http://127.0.0.1:{srv.server_port}/probe"], timeout=90, capture_output=True, check=True)
finally:
    srv.shutdown()
    srv.server_close()
title = re.search(r"<title>(.*?)</title>", result.stdout.decode(errors="replace"), re.S)
check(title and title[1] == "passed", title[1] if title else "missing browser report")
check(srv.rejected == 1, "one rejected import, never retried")
print("CASE windows")
done("test_state_windows")
