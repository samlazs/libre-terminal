"""Two windows at work on one saved file: no edit is lost, the other window stays as it is, a deletion can be undone."""
from _common import check, done
from _windows import SEEN, run

CASES = r"""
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
    const input = a.$(".le-add"); input.value = "KO,"; input.focus();
    await a.sec.ready(); input.dispatchEvent(new a.frame.contentWindow.Event("input"));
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
    a.press("Remove ONE", a.$('.le-row[data-symbol="ONE"]')); await save(a);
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
  await scenario("both windows bring a deleted board back", async () => {
    const [a, b] = await two(["d:company"]);
    b.S.state.cardview = {"user:fresh": {w1: {compact: true}}}; b.saveState(); await save(b);
    await a.writer.refresh();
    assert(await a.deleteOwned("user:fresh"), "deleted");
    b.writer.refresh();
    const box = await until(() => b.dialog(), "says so");
    a.press("Undo", a.$(".toast.offer")); await save(a);
    a.S.state.cardview["user:fresh"].w1.compact = false; a.saveState(); await save(a);
    await b.writer.refresh();
    b.press("Undo", box); await wait(50); await save(b);
    assert((await read()).cardview["user:fresh"].w1.compact === false && b.S.cur.id === "user:fresh" && b.uids().length === 2, "the other window's change stays");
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
    a.all("#tabs .tab")[1].click(); await wait(50);
    a.$("#tabs .tab.active .x").click();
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
    assert(!a.said.some(m => /another window/.test(m)) && !/another window/.test(a.doc.body.textContent), "blames another window: " + a.said);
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
    for (const uid of a.uids()) {
      const card = a.S.cards.find(c => c.item.uid === uid), title = card.node.querySelector(".w-title");
      if (uid === "w1") title.textContent = "Name on the page";
      const named = title.textContent;
      a.cardMenu(uid)("Remove from dashboard"); await save(a);
      assert(a.$(".toast.offer").textContent.includes("Deleted the card “" + named + "”"), "named as on the page: " + a.$(".toast.offer").textContent);
    }
    const made = await copies();
    assert((await cardsIn()).length === 0 && made.length === had + 1, "copies made: " + (made.length - had));
    const work = await (await fetch("/api/state/snapshots/" + made[0].id + "/work")).json();
    assert(JSON.stringify(work.dashboards["user:fresh"]) === full, "the state before the first of them");
    a.press("Undo", a.$(".toast.offer"));
    const next = await until(() => a.$(".toast.offer"), "offers the one before");
    assert(/^Brought back the card “.+”\. Before that you deleted the card “/.test(next.textContent), "says which one Undo brings back next: " + next.textContent);
    for (let i = 0; i < 6; i++) a.press("Undo", await until(() => a.$(".toast.offer"), "offer " + i));
    await until(async () => (await cardsIn()).length === 7, "saved");
    await save(a);
    assert((await cardsIn()).length === 7, "all back, one by one");
  });
  for (const [keep, title] of [["Keep “My Insiders”", "My Insiders"], ["Keep “W2 Kept Title”", "W2 Kept Title"], [null, "W2 Kept Title"]])
    await scenario("undo asks about a card the other window kept: " + keep, async () => {
      const [a, b] = await two(), named = async () => (await read()).dashboards["user:fresh"].tabs[0].items.find(i => i.uid === "w1").title;
      const item = t => t.S.cards.find(c => c.item.uid === "w1").item;
      item(a).title = "My Insiders"; a.touch(); await save(a); await b.writer.refresh();
      item(b).title = "W2 Kept Title"; b.touch();
      a.cardMenu("w1")("Remove from dashboard"); await save(a);
      const keeping = b.writer.flush();
      b.press("Keep “W2 Kept Title”", await until(() => b.dialog(), "asks in the other window")); await keeping; await save(b);
      await a.writer.refresh();
      assert(await named() === "W2 Kept Title" && item(a).title === "W2 Kept Title", "kept");
      a.said.length = 0;
      a.press("Undo", a.$(".toast.offer"));
      const box = await until(() => a.dialog(), "Undo asks");
      assert(box.textContent.includes("“My Insiders” here, “W2 Kept Title” in the other window") && await named() === "W2 Kept Title" && !a.writer.pending(), "nothing before the answer: " + box.textContent);
      if (keep) a.press(keep, box); else a.doc.dispatchEvent(new a.frame.contentWindow.KeyboardEvent("keydown", {key: "Escape", bubbles: true}));
      await until(() => !a.dialog(), "closed"); await wait(50); await save(a);
      assert(await named() === title && item(a).title === title, "file has " + await named());
      const text = a.said.join() + (a.$(".toast.offer") || {textContent: ""}).textContent;
      assert(/Brought back/.test(text) === (title === "My Insiders") && /^Deleted the card/.test(text) === !keep, "says: " + text);
    });
  await scenario("undo says so once the file has it, and asks nothing without a clash", async () => {
    const [a] = pages = [await page("user:fresh")];
    a.cardMenu("w1")("Remove from dashboard"); await save(a);
    const request = a.request; let go, puts = 0;
    const gate = new Promise(r => { go = r; });
    a.request = async (u, o) => { if (o && o.method === "PUT") { puts++; await gate; } return request(u, o); };
    a.press("Undo", a.$(".toast.offer"));
    await until(() => puts, "saves");
    await wait(100);
    assert(a.uids().includes("w1") && !a.dialog() && !/Brought back/.test(a.said + a.doc.body.textContent), "too early: " + a.said);
    go();
    await until(() => a.said.some(m => /^Brought back the card “Insider buys”/.test(m)), "says so");
    assert((await cardsIn()).length === 2, "file has it");
  });
  await scenario("the question about a deleted board goes when the other window takes it back", async () => {
    const [a, b] = await two();
    assert(await a.deleteOwned("user:fresh"), "deleted"); await save(a);
    await b.writer.refresh();
    await until(() => b.dialog() && /was deleted in the other window/.test(b.dialog().textContent), "asks");
    a.press("Undo", a.$(".toast.offer")); await until(async () => (await read()).dashboards["user:fresh"], "back in the file");
    await b.writer.refresh();
    await until(() => !b.dialog(), "the question goes");
    assert(b.said.includes("The other window brought “Fresh” back.") && b.S.cur.id === "user:fresh" && b.uids().length === 2, "stays on it: " + b.said);
  });
  await scenario("the same setting changed in both windows is said, not asked", async () => {
    const [a, b] = await two(), item = t => t.S.cards.find(c => c.item.uid === "w1").item;
    a.setPref(item(a), "view", "chart"); b.setPref(item(b), "view", "table"); await save(b); await save(a);
    assert(a.said.includes("Both windows changed the settings of the card “Insider buys”: “chart” here, “table” in the other window. The choice from this window stays."), "says: " + a.said);
    assert(!a.dialog() && (await read()).cardview["user:fresh"].w1.view === "chart", "keeps the last one saved");
    a.said.length = 0; a.setPref(item(a), "view", "raw"); await save(a);
    assert(!a.said.length, "once: " + a.said);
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
"""
check((got := run(CASES)) == "passed 21", f"two windows share the saved work (got {got})")
check(SEEN == {"built"}, f"every save names the card set of its page ({SEEN})")
print("CASE share")
done("test_state_share")
