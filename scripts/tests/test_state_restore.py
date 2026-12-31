"""Going back to saved work in plain words: questions, the preview, the list of copies, a lost or damaged file."""
from _common import check, done
from _windows import run

CASES = r"""
  await scenario("every question names things, and what has no words is not asked", async () => {
    const [a] = pages = [await page()];
    const base = JSON.parse(a.serializeState());
    base.private.notes = {"BRK.B": "old"};
    base.dashboards["user:fresh"].tabs[0].items[0].params = {period: "annual"};
    const copy = () => structuredClone(base), board = d => d.dashboards["user:fresh"], w1 = d => board(d).tabs[0].items[0];
    function ask(mine, other) {
      const m = copy(), s = copy(); mine(m); other(s); s._rev++;
      const got = a.mergeEdits(base, m, s).conflicts;
      got.forEach(c => assert(c.text && !/user:|undefined|\bw1\b|dashboards|private|\bcardview|\bideas\b/.test(c.text + c.mine + c.other), "raw words: " + JSON.stringify(c)));
      return got.map(c => c.text + " | " + c.mine + " | " + c.other).join("\n");
    }
    function is(got, ...want) { want.forEach(x => assert(got.includes(x), "missing " + x + " in: " + got)); }
    is(ask(d => { board(d).name = "Rates 2027"; }, d => { board(d).name = "Rates desk"; }), "this dashboard: “Rates 2027” here, “Rates desk” in the other window. | Keep “Rates 2027” | Keep “Rates desk”");
    is(ask(d => { board(d).tabs[0].name = "One"; }, d => { board(d).tabs[0].name = "Two"; }), "this tab on “Fresh”: “One” here, “Two” in");
    is(ask(d => { d.private.watchlists[0].name = "A1"; }, d => { d.private.watchlists[0].name = "A2"; }), "this list: “A1” here, “A2” in");
    is(ask(d => { d.private.notes["BRK.B"] = "mine"; }, d => { d.private.notes["BRK.B"] = "theirs"; }), "the note on BRK.B", "Here: mine", "In the other window: theirs", "Keep the note from here");
    is(ask(d => { w1(d).params.period = "quarter"; }, d => { w1(d).params.period = "ttm"; }), "“Period” of the card “Insider buys” on “Fresh”: “quarter” here, “ttm” in");
    is(ask(d => { w1(d).title = "X"; }, d => { w1(d).title = "Y"; }), "this card on “Fresh”: “X” here, “Y” in");
    is(ask(d => { board(d).tabs[0].items.shift(); }, d => { w1(d).params.period = "ttm"; }), "The card “Insider buys” on “Fresh” was deleted here and changed in the other window. | Delete “Insider buys” | Keep “Insider buys”");
    is(ask(d => { board(d).tabs[0].name = "One"; }, d => { board(d).tabs.shift(); }), "The tab “One” on “Fresh” was changed here and deleted in the other window. | Keep “One” | Delete “One”");
    is(ask(d => { delete d.dashboards["user:fresh"]; }, d => { board(d).name = "New"; }), "The dashboard “New” was deleted here and changed");
    is(ask(d => { d.private.watchlists[0].symbols.push("X"); }, d => { d.private.watchlists.shift(); }), "The list “Alpha” was changed here and deleted");
    const quiet = ask(d => {
      w1(d).x = 4; w1(d).h = 20; d.ui.collapsed = {a: true}; d.groups = {"user:fresh": {Symbol: "A"}}; d.cardview = {"user:fresh": {w1: {view: "chart"}}};
      d.colsel = {"user:fresh": {w1: ["who"]}}; d.private.watchlist = "beta"; d.private.peers = {A: ["B"]}; d.private.wlsel = {"user:fresh:w1": "beta"}; d.order = ["user:fresh"];
      d.private.watchlists[0].symbols.push("X"); d.private.checkpoints = {alpha: {reviewed_at_utc: "2026-01-01T00:00:00Z", reviewed_symbols: []}};
    }, d => {
      w1(d).x = 6; w1(d).h = 9; d.ui.collapsed = {a: false}; d.groups = {"user:fresh": {Symbol: "B"}}; d.cardview = {"user:fresh": {w1: {view: "table"}}};
      d.colsel = {"user:fresh": {w1: ["role"]}}; d.private.watchlist = "alpha"; d.private.peers = {A: ["C"]}; d.private.wlsel = {"user:fresh:w1": "alpha"}; d.order = [];
      d.private.watchlists[0].symbols.push("Y"); d.private.checkpoints = {alpha: {reviewed_at_utc: "2026-02-01T00:00:00Z", reviewed_symbols: []}};
    });
    assert(quiet === "", "asked about: " + quiet);
  });
  await scenario("the preview tells what Apply does", async () => {
    const [a] = pages = [await page()];
    const st = a.S.state, own = (id, name) => ({id, name, source: "user", groups: [], tabs: [{id: "t", name: "T", items: []}]});
    st.dashboards["user:r"] = own("user:r", "Rates desk"); st.private.notes = {NVDA: "old text"}; a.saveState(); await save(a);
    st.dashboards["user:gone"] = own("user:gone", "Morning"); a.saveState(); await save(a);
    a.openDashboard("user:gone"); assert(await a.deleteOwned("user:gone"), "a copy is made");
    a.S.state.dashboards["user:r"].name = "Rates 2027"; a.S.state.dashboards["user:later"] = own("user:later", "Later");
    a.S.state.private.notes = {NVDA: "new text"}; a.S.state.private.watchlists[0].symbols.push("NEW"); a.saveState(); await save(a);
    a.settings.open("data"); a.press("Restore saved work", a.dialog()); const list = await until(() => a.$(".rs-list"), "copies");
    const newest = a.$(".rs-copy", list).textContent;
    assert(/^Today \d\d:\d\d, before you deleted the dashboard “Morning” · 3 dashboards, 2 lists, 1 note/.test(newest), "name: " + newest);
    assert(/Holds what is missing today: the dashboard “Morning”/.test(newest) && a.$(".rs-copy", list).classList.contains("rs-lost"), "marked: " + newest);
    a.press("Preview", a.dialog());
    const box = await until(() => a.$(".rs-preview"), "preview"), group = kind => (a.$(".rs-" + kind, box) || {}).textContent || "";
    assert(/1 list, 1 note in this copy differ from today: “Alpha”, note on NVDA\. Tick “Lists, notes, pins and reviews”/.test(box.textContent), "what is left out: " + box.textContent);
    assert(group("added").includes("Dashboard “Morning”") && group("stays").includes("“Later”") && !group("removed"), "add: " + box.textContent);
    const mode = a.$("select", box), ticks = a.all("input[type=checkbox]", box);
    mode.value = "replace"; mode.dispatchEvent(new a.frame.contentWindow.Event("change"));
    ticks[1].click();
    ticks.at(-1).click();      // replace instead of keeping both
    assert(group("replaced").includes("Dashboard “Rates 2027”, which is called “Rates desk” in the copy"), "renamed: " + box.textContent);
    assert(group("replaced").includes("Note on NVDA, your text is overwritten") && group("replaced").includes("List “Alpha”, loses NEW"), "note and list: " + box.textContent);
    assert(group("removed").includes("Dashboard “Later”") && group("added").includes("Dashboard “Morning”") && group("stays").includes("Dashboard “Fresh”"), "groups: " + box.textContent);
    assert(!/cardview|srcsel|colsel|wlsel|\bui\b|user:/.test(box.textContent), "code words: " + box.textContent);
    a.press("Apply", a.dialog());
    await until(() => a.said.some(m => /^Done: 1 added, .*replaced, 1 removed\. The work before this is in “Restore saved work”/.test(m)), "says so: " + a.said);
    const now = await read();
    assert(Object.values(now.dashboards).map(d => d.name).sort().join() === "Fresh,Morning,Rates desk" && now.private.notes.NVDA === "old text", "and does it");
    const made = await copies();
    assert(/^the copy of today/.test(made[0].what), "the next copy is named too: " + made[0].what);
  });
  await scenario("copies of one session fold together, what is missing stays in sight", async () => {
    const [a] = pages = [await page()];
    for (const id of ["a1", "a2", "a3", "a4", "a5"]) {
      a.S.state.private.watchlists.push({id, name: "L" + id, symbols: []}); a.saveState(); await save(a);
      assert(await a.deleteOwned(id, true), "deleted");
      if (id !== "a3") a.press("Undo", a.$(".toast.offer")); await save(a);
    }
    a.settings.open("data"); a.press("Restore saved work", a.dialog()); const list = await until(() => a.$(".rs-list"), "copies");
    const open = a.all(":scope > .rs-copy", list), folded = a.all("details .rs-copy", list);
    assert(open.length === 2 && open[1].textContent.includes("the list “La3”") && folded.length >= 3, "open " + open.map(x => x.textContent) + " folded " + folded.length);
    assert(/more from the same session, today \d\d:\d\d( to \d\d:\d\d)?/.test(a.$("summary", list).textContent), a.$("summary", list).textContent);
  });
  await scenario("Replace names the tabs and cards that go, and adding settings replaces nothing", async () => {
    const [a] = pages = [await page()];
    const board = id => a.S.state.dashboards[id], base = JSON.parse(a.serializeState()), copy = () => structuredClone(base);
    const row = (uid, w) => ({uid, widgetId: w, backend: "x", x: 0, y: 0, w: 20, h: 14, params: {}});
    const now = copy(), then = copy(), mine = now.dashboards["user:fresh"];
    mine.tabs.push({id: "plan", name: "Plan", items: [row("p1", "x_one"), row("p2", "x_two")]});
    mine.tabs[0].items.push(row("w3", "x_three"));
    then.dashboards["user:fresh"].tabs[0].items.push(row("w4", "x_one"));
    now.dashboards["d:semis"] = {id: "d:semis", mode: "override", tabs: [{id: "own", name: "Own", items: [row("o1", "x_one")]}], overrides: {main: {added: [row("a1", "x_three")]}}};
    let said = a.changesOf(now, then);
    assert(said.replaced.join() === "Dashboard “Fresh”, loses the tab “Plan” with 2 cards, the card “Bond prices”, gets the card “Insider buys”", "replaced: " + said.replaced);
    assert(said.removed.join() === "Your changes to “Semis”, loses the tab “Own” with 1 card, the card “Bond prices”", "removed: " + said.removed);
    now.cardview = {"d:company": {c1: {view: "chart"}}}; then.cardview = {"d:company": {c1: {view: "table"}, c2: {view: "chart"}}};
    said = a.changesOf(now, a.importPlan(now, a.migrateCandidate(then), true, true).state);
    assert(!said.replaced.length && said.added.some(x => x === "Card settings and picks on “Company”"), "adding: " + JSON.stringify(said));
    assert(a.changesOf(now, then).replaced.includes("Card settings and picks on “Company”"), "another value is a replacement");
  });
  await scenario("a restore ends the offer to undo what came before it", async () => {
    const [a] = pages = [await page()];
    assert(await a.deleteOwned("beta", true), "deleted"); await save(a);
    const offers = () => { let labels; const menu = a.menu; a.menu = (x, items) => { labels = items.map(i => i.label || ""); }; a.$("#btn-more").click(); a.menu = menu; return labels.filter(l => l.startsWith("Undo")).join(); };
    assert(offers() === "Undo: deleted the list “Beta”", "on offer: " + offers());
    a.settings.open("data"); a.press("Restore saved work", a.dialog()); await until(() => a.$(".rs-list"), "copies");
    a.press("Preview", a.dialog());
    const box = await until(() => a.$(".rs-preview"), "preview");
    a.all("input[type=checkbox]", box)[1].click();
    a.press("Apply", a.dialog());
    await until(() => a.said.some(m => /^Done: /.test(m)), "restored"); await save(a);
    assert((await read()).private.watchlists.some(l => l.id === "beta"), "the list is back");
    assert(!offers() && !a.$(".toast.offer"), "still offers " + offers());
  });
  async function broken() {
    const f = document.createElement("iframe");
    f.style.cssText = "width:1300px;height:800px";
    await new Promise(r => { f.onload = r; f.src = "/"; document.body.append(f); });
    await f.contentWindow.T.bootReady;
    pages.push({writer: f.contentWindow.T.writer, frame: f});
    return f.contentDocument;
  }
  for (const [how, word] of [["/lose", "missing"], ["/damage", "damaged"]]) await scenario("the saved file is " + word, async () => {
    const [a] = pages = [await page()];
    a.S.state.dashboards["user:race"] = {id: "user:race", name: "Race", source: "user", groups: [], tabs: [{id: "t", name: "T", items: []}]};
    a.saveState(); await save(a);
    a.cardMenu("w1")("Remove from dashboard"); await save(a); a.press("Undo", a.$(".toast.offer")); await save(a);
    assert(await a.deleteOwned("user:race"), "deleted, with a copy before it");
    add(a, "Bond prices"); await save(a);
    await fetch(how, {method: "POST"});
    const doc = await broken(), banner = doc.getElementById("banner"), text = banner.textContent;
    assert(text.startsWith("Your saved work file is " + word + ". Nothing is saved until you choose.") && doc.getElementById("save-status").textContent === "Not saved", "one wording: " + text);
    assert(/latest good copy is from today \d\d:\d\d, (less than a minute|\d+ minutes?) old: 2 dashboards, 2 lists\./.test(text), "date, age and content: " + text);
    assert(/This browser saved 2 times after it, last today \d\d:\d\d\. Not in the copy: 1 card on “Fresh”\. Back with the copy, though deleted since: the dashboard “Race”\./.test(text), "what is newer: " + text);
    const buttons = Array.from(banner.querySelectorAll("button"));
    assert(buttons.map(b => b.textContent).join() === "Restore this copy,Start fresh", "choices beside the message");
    buttons[0].click();
    const frame = pages.at(-1).frame, loaded = new Promise(r => { frame.onload = r; });
    Array.from((await until(() => doc.querySelector(".modal"), "asks")).querySelectorAll("button")).at(-1).click();
    await loaded;
    const now = await read();
    assert(now.dashboards["user:race"] && now.dashboards["user:fresh"].tabs[0].items.length === 2, "restored");
  });
  await scenario("the save line stays in its place, and a wrong file names the menu line", async () => {
    const [a] = pages = [await page()];
    const tabs = a.$("#tabs"), top = () => tabs.getBoundingClientRect().top + "," + a.$("#canvas-wrap").getBoundingClientRect().top, line = a.$("#save-status");
    const at = top(), look = () => a.frame.contentWindow.getComputedStyle(line).color;
    a.setPngAttribution(false); await save(a);
    assert(line.textContent === "Saved" && top() === at, "moved by Saved");
    const saved = look(), request = a.request;
    a.request = (u, o) => o && o.method === "PUT" ? Promise.reject(Error("down")) : request(u, o);
    a.setPngAttribution(true); await a.writer.flush();
    assert(/^Not saved, retrying/.test(line.textContent) && top() === at && look() !== saved, "moved or looks the same");
    a.request = request; await a.writer.flush();
    const backup = JSON.stringify(a.privateBackup()), layouts = JSON.stringify(a.portableLayouts());
    assert(a.validateLayoutImport(backup, false).error.includes("“Restore…” next to Private backup in Settings › Data") &&
      a.validateLayoutImport(layouts, true).error.includes("“Import…” next to Layouts in Settings › Data"), "names the button");
    const strange = JSON.stringify({name: "left-pad", version: "1.0.0", private: true, dependencies: {}});
    for (const kind of [true, false]) assert(/^This file was not made by Libre Terminal/.test(a.validateLayoutImport(strange, kind).error), "a stranger's file: " + a.validateLayoutImport(strange, kind).error);
  });
"""
check((got := run(CASES)) == "passed 8", f"going back to saved work (got {got})")
print("CASE restore")
done("test_state_restore")
