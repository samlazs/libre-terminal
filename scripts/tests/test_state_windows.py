"""Two independent page contexts share a real state service and disposable storage."""
import json
import re
import shutil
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
  assert(early.S.dashboardsShown === "earlier", "the first page got the set before");
  early.S.cur.tabs[0].name = "Early name";
  early.touch();
  for (let i = 0; i < 300 && (early.S.dashboardsShown !== "built" || early.writer.pending()); ++i) await new Promise(r => setTimeout(r, 10));
  assert(early.S.dashboardsShown === "built" && early.S.cur.tabs[0].name === "Early name" && (await read())._rev === 3 &&
         JSON.stringify((await read()).dashboards["d:markets"]).includes("Early name"), "the built set is taken, then the change is saved");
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
  // A window that does not hear about the other one until it saves.
  function deaf(t) {
    const ask = t.request;
    t.request = (url, o) => url === "/api/state" && !(o && o.method) ? Promise.reject(Error("not heard")) : ask(url, o);
    return () => { t.request = ask; };
  }
  let hear = deaf(stale);
  stale.choose = async msg => { prompts.push(msg); return "other"; };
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
  const modal = await page(), listens = deaf(modal);
  modal.confirm = async msg => { prompts.push(msg); return true; };
  t.S.state.private.watchlists.find(x => x.id === "w3").name = "Renamed list";
  t.saveState(); await save(t);
  listens();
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
    t.menu = (anchor, items) => { item = items.find(x => (x.label || "").startsWith(t.stateWords.undo)); };
    frame.contentDocument.getElementById("btn-more").click();
    t.menu = menu;
    assert(item, "undo offered");
    await item.onClick();
    await save(t);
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
  hear(); await stale.writer.refresh(); hear = deaf(stale);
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
  // Restoring the same copy again changes nothing, in either mode, also after a reload.
  const list = (id, name, ...symbols) => ({id, name, symbols});
  const own = (id, name, tab) => ({id, source:"user", name, groups:[], tabs:[{id:"t", name:tab, items:[]}]});
  t.S.state.dashboards["user:d1"] = own("user:d1", "My Desk", "now");
  t.S.state.dashboards["d:markets"] = {id:"d:markets", mode:"overrides", overrides:{overview:{name:"Now"}}};
  t.S.state.private.watchlists.push(list("w1", "Core List", "AAPL"));
  t.S.state.groups["user:d1"] = {Symbol:"NOW"};
  t.saveState(); await save(t);
  const snap = {uidrev:"1.9.2", groups:{"user:d1":{Symbol:"OLD"}}, order:["d:markets", "user:d1"],
    dashboards:{"user:d1":own("user:d1", "My Desk", "then"),
      "d:markets":{id:"d:markets", mode:"overrides", overrides:{overview:{name:"Then"}}}},
    private:{v:1, watchlist:"w1", watchlists:[list("w1", "Core List", "MSFT"), list("w9", "Other", "IBM")],
      wlsel:{"user:d1:c1":"w1", "d:markets:c2":"w9"}, notes:{AAPL:"then"}}};
  const copies = async () => (await fetch("/api/state/snapshots")).text();
  for (const replace of [false, true]) {
    await preview(snap, true, true, replace);
    const once = await read(), kept = await copies(), text = JSON.stringify(once);
    const lists = once.private.watchlists.filter(l => l.name.startsWith("Core List"));
    assert(lists.length === 2 && lists[1].name === "Core List (restored copy)" && lists[1].symbols[0] === "MSFT", "both lists named");
    const desks = Object.values(once.dashboards).filter(d => (d.name || "").startsWith("My Desk"));
    assert(desks.length === (replace ? 1 : 2), "both desks kept once");
    const desk = replace ? "user:d1" : desks.find(d => d.id !== "user:d1").id;
    assert(once.private.wlsel[desk + ":c1"] === lists[1].id && once.groups[desk].Symbol === "OLD" &&
      (replace || once.groups["user:d1"].Symbol === "NOW"), "choices follow the copy");
    await preview(snap, true, true, replace);
    await preview(structuredClone(snap), true, true, replace);
    assert(JSON.stringify(await read()) === text && await copies() === kept, "restoring again changes nothing " + replace);
  }
  const again = t.importPlan(t.writer.accepted(), {private:structuredClone(snap.private)}, true);
  assert(t.changesOf(t.writer.accepted(), again.state).stays.filter(x => /^List .(Core List|Other)/.test(x)).length === 3 &&
    !t.changesOf(t.writer.accepted(), again.state).added.length, "says what is already there");
  t.S.state.dashboards["user:d1"].tabs[0].name = "now";
  t.saveState(); await save(t);
  const mine = () => Object.values(t.S.state.dashboards).filter(d => (d.name || "").startsWith("My Desk"));
  await preview(snap, true, true);
  assert(mine().length === 2, "a new clash is kept");
  mine().find(d => d.id !== "user:d1").tabs[0].name = "edited copy"; t.saveState(); await save(t);
  await preview(snap, true, true);
  assert(mine().length === 3, "an edited copy stays and the original comes back");
  const grown = JSON.stringify(await read());
  await preview(snap, true, true);
  assert(JSON.stringify(await read()) === grown, "an edited copy does not multiply either");
  // Refused actions: the shown reason, the fresh preview and the status row.
  const plain = {"Content-Type":"application/json"};
  async function other(change, op) {   // another window saves
    const r = await fetch("/api/state"), doc = await r.json();
    for (const k of Object.keys(doc)) if (k.startsWith("_") && k !== "_rev") delete doc[k];
    change(doc);
    const w = await fetch("/api/state", {method:"PUT", body:JSON.stringify(doc),
      headers:{...plain, "X-State-Op":op, "X-State-Base":r.headers.get("X-State-Base")}});
    assert(w.ok, "other window " + op);
  }
  const said = [], asked = [];
  let agree = false;
  t.toast = m => said.push(m);
  t.confirm = async m => { asked.push(m); return agree; };
  await other(d => { d.private.watchlists.find(l => l.id === "w9").name = "Other 2"; }, "rename");
  assert(!await t.deleteOwned("w9", true) && asked.length === 1 && asked[0].includes("Other 2") && /changed/.test(asked[0]),
    "refusal shows the fresh row");
  assert(status.textContent === "Saved", "cancel clears the status: " + status.textContent);
  const button = () => status.querySelector("button");
  async function click() { const n = asked.length; button().click(); for (let i = 0; i < 500 && asked.length === n; i++) await new Promise(r => setTimeout(r, 5)); }
  fault = "denied";
  assert(!await t.deleteOwned("w9", true) && button(), "read-only refusal offers Retry");
  await click();
  assert(!/changed/.test(asked.at(-1)) && asked.at(-1).includes("Other 2"), "nothing changed, so it does not say so: " + asked.at(-1));
  fault = "denied";
  await t.deleteOwned("w9", true);
  await other(d => { d.private.watchlists.find(l => l.id === "w9").name = "Other 3"; }, "rename3");
  agree = true;
  let before = asked.length;
  await click();
  for (let i = 0; i < 500 && (await read()).private.watchlists.some(l => l.id === "w9"); i++) await new Promise(r => setTimeout(r, 5));
  assert(asked.length === before + 1 && asked.at(-1).includes("Other 3") &&
    !(await read()).private.watchlists.some(l => l.id === "w9"), "Retry looks first, then asks once: " + asked.slice(before));
  const kept = structuredClone(t.writer.accepted().private.watchlists);
  await other(d => { d.private.watchlists = d.private.watchlists.slice(0, 1); }, "single");
  before = asked.length;
  assert(!await t.deleteOwned(kept[0].id, true) && asked.length === before && said.at(-1).includes("only list") &&
    status.textContent === "Saved" && (await read()).private.watchlists.length === 1, "the last list is not offered for removal");
  const online = t.request;
  t.request = async url => url.startsWith("/api/state") ?
    new Response('{"detail":"Another window is saving. Wait a moment and try again.","busy":true}', {status:503}) : online(url);
  said.length = 0;
  await t.previewWork(snap);
  assert(said.length && said.every(m => /saving/.test(m) && !/changed/.test(m)), "busy never says changed: " + said);
  t.request = online;
  // A copy leaves while the list of copies is open.
  let entry;
  const menu = t.menu;
  t.menu = (anchor, items) => { entry = items.find(x => x.label === t.stateWords.snapshots); };
  frame.contentDocument.getElementById("btn-more").click();
  t.menu = menu;
  const opening = entry.onClick(), modalBox = async () => {
    for (let i = 0; i < 500 && !frame.contentDocument.querySelector(".modal input[type=radio]"); i++) await new Promise(r => setTimeout(r, 5));
    return frame.contentDocument.querySelector(".modal");
  };
  const picker = await modalBox(), leaving = picker.querySelector("input[type=radio]:checked").value;
  await fetch("/drop", {method:"POST", body:leaving});
  said.length = 0;
  picker.querySelector(".primary").click();
  for (let i = 0; i < 500 && !said.length; i++) await new Promise(r => setTimeout(r, 5));
  assert(/cleaned away/.test(said[0]) && !/amaged/.test(said[0]), "names a copy that has left: " + said);
  const reopened = await modalBox();
  assert(!Array.from(reopened.querySelectorAll("input[type=radio]")).some(o => o.value === leaving), "offers the copies that are left");
  Array.from(reopened.querySelectorAll("button")).find(b => b.textContent === "Cancel").click();
  await opening;
  // The answer to a deletion is lost, then more saves than the history holds.
  t.S.state.private.watchlists.push(list("w5", "Fifth"));
  t.saveState(); await save(t);
  t.request = async (url, opts) => {
    const r = await online(url, opts);
    if (opts && opts.headers && opts.headers["X-State-Action"] === "delete" && r.ok) {
      t.request = online;
      for (let i = 0; i < 65; i++) await other(d => { d.private.notes.count = String(i); }, "count" + i);
      throw Error("lost answer");
    }
    return r;
  };
  before = asked.length;
  await t.deleteOwned("w5", true);
  assert(t.S.state.private.notes.count === "64" && !t.S.state.private.watchlists.some(l => l.id === "w5") &&
    asked.length === before && status.textContent === "Saved" && !t.writer.pending(), "an old lost answer reloads by itself");
  // One large edit leaves in the same turn, without waiting for more edits.
  puts = 0;
  t.S.state.private.notes.big = "x".repeat(200000); t.saveState();
  for (let i = 0; i < 20; i++) await Promise.resolve();
  assert(puts === 1, "a large edit is sent at once");
  await save(t);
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

    def do_POST(self):
        if self.path == "/drop":
            name = self.rfile.read(int(self.headers["Content-Length"])).decode()
            shutil.rmtree(server.state_store.recovery(server.STATE_DIR) / name)
            return self._json(200, {})
        return super().do_POST()

    def do_PUT(self):
        self.server.sets.add(self.headers.get("X-Dashboards"))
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
        raise OSError(30, "Read-only file system")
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
assert server.STATE_FILE.resolve().is_relative_to(TMP_LOCAL.resolve())
server.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
server.STATE_FILE.write_text(json.dumps({
    "v": 4, "uidrev": "1.9.2", "_rev": 2,
    "dashboards": {"user:one": {**desk, "id": "user:one", "name": "Mine", "source": "user"}},
    "private": {"v": 1, "watchlists": [{"id": "watch", "name": "Mine", "symbols": ["ABC"]}], "watchlist": "watch"}
}), encoding="utf-8")
srv = browser_server(server.ThreadingHTTPServer, Handler)
srv.phase = "earlier"
srv.rejected = 0
srv.sets = set()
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
check("built" in srv.sets and "earlier" not in srv.sets, f"every save came from the built set ({srv.sets})")
check(srv.rejected == 1, "one rejected import, never retried")
print("CASE windows")
done("test_state_windows")
