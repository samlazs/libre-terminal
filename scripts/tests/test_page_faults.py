"""One fault, one message: a source that fails several cards is named once above them, beside a message about saving and never in its place;
the line comes and goes without moving what is being read. Real pages in a headless browser, scripted answers."""
import json

import _page

WIDGETS = json.loads(json.dumps(_page.WIDGETS))
WIDGETS["x_two"]["waits"] = "Several company filings are being read"


class Handler(_page.Handler):
    def do_GET(self):
        if self.path.split("?", 1)[0] == "/widgets.json":
            return self._json(200, WIDGETS)
        return super().do_GET()


CASES = r"""
  const down = () => refusal(502, "upstream", "Test source answered with HTTP 500");
  const banner = t => t.$("#banner").classList.contains("hidden") ? "" : t.$("#banner").textContent;
  const all = (t, plan) => ["/x/one", "/x/two", "/x/three"].forEach(p => { t.answer[p] = plan; });
  const again = t => t.all("button", t.$("#banner")).find(b => b.textContent === "Try again").click();
  const times = (text, word) => text.split(word).length - 1;

  await scenario("four cards of one source: named once, beside a message about saving, and gone when it answers", async () => {
    const t = await scripted(); usual(t); t.answer["/x/two"] = down; t.answer["/x/three"] = down; t.go(); await drawn(t, "s1");
    await until(() => /Test source is not answering: 3 cards wait for it/.test(banner(t)), "the line: " + banner(t));
    t.answer["/api/state"] = () => ({status: 503, json: {busy: true, detail: "Another program is using your saved work. Trying again."}});
    t.S.cur.tabs[0].items[0].w = 33; t.touch(); await until(() => /using your saved work/.test(banner(t)), "a save that waits: " + banner(t));
    const f = t.card("s1").q(".w-filter"); f.focus(); f.value = "Person"; f.dispatchEvent(new t.win.Event("input"));
    t.answer["/x/one"] = down; t.ticks[0]();
    await until(() => /4 cards wait for it. Answers already on screen stay/.test(banner(t)), "the fourth is counted: " + banner(t));
    assert(/using your saved work/.test(banner(t)) && t.$("#banner").children.length === 2, "the message about saving has its own line: " + banner(t));
    assert(times(banner(t), "Test source") === 1, "named once");
    const cards = ["s1", "s2", "s3", "s4"].map(u => t.card(u).body() + t.card(u).foot()).join(" ");
    assert(!/Test source/.test(cards.replace(/Person \d+/g, "")), "and not again on each card: " + cards.slice(0, 900));
    assert(/Auto-refresh failed. Next try \d\d:\d\d/.test(t.card("s1").foot()) && /line above the cards says why/.test(t.card("s2").body()), "what happens next is on the card: " + t.card("s1").foot() + t.card("s2").body());
    assert(!t.all(".msg .hint").some(h => !h.textContent && h.offsetHeight), "no empty box under the words");
    assert(t.doc.activeElement === t.card("s1").q(".w-filter"), "the cursor stays where it is");
    let answer = []; ["one", "two", "three"].forEach(x => { t.answer["/x/" + x] = () => new Promise(r => answer.push(r)); });
    again(t); await until(() => answer.length, "asked again");
    assert(/Trying again…/.test(banner(t)) && t.card("s1").node.classList.contains("asking") && t.card("s1").rows().length > 5, "a press is seen, with the old answer on screen: " + banner(t));
    answer.splice(0).forEach(r => r(down())); await until(() => { answer.splice(0).forEach(r => r(down())); return /4 cards wait for it.* Try again$/.test(banner(t)) && !t.card("s1").node.classList.contains("asking"); }, "still down: it can be pressed again: " + banner(t));
    usual(t); again(t);
    await until(() => !/Test source/.test(banner(t)), "the line goes: " + banner(t));
    assert(!t.doc.querySelector(".w.asking"), "and nothing is being asked any more");
    assert(["s1", "s2", "s4"].every(u => t.card(u).rows().length > 5) && !/failed/i.test(t.card("s1").foot()), "all answered");
    assert(/using your saved work/.test(banner(t)), "the message about saving is still there: " + banner(t));
    delete t.answer["/api/state"]; await save(t);
  });
  await scenario("the source that did not answer is named, not the substitute whose figures are on screen", async () => {
    const t = await scripted(); usual(t); t.answer["/x/one"] = () => people(20, {sources: [{name: "Substitute"}]}); t.go(); await drawn(t, "s1"); await drawn(t, "s2");
    t.answer["/x/one"] = down; t.ticks[0](); await until(() => /failed/.test(t.card("s1").foot()), "the refresh failed");
    assert(/Test source/.test(t.card("s1").foot()) && !/Substitute is/.test(t.card("s1").foot()), "alone, on the card: " + t.card("s1").foot());
    t.answer["/x/two"] = () => refusal(502, "upstream", "Test answered with HTTP 500"); t.card("s2").reload();      // another source that this card needs too
    await until(() => /failed/.test(t.card("s2").foot()), "the second failed");
    assert(/Test is not/.test(t.card("s2").foot()) && !/Test source/.test(t.card("s2").foot()) && !banner(t), "two sources, no line above: " + t.card("s2").foot() + banner(t));
    t.answer["/x/two"] = down; t.card("s2").reload(); await until(() => /Test source is not answering: 2 cards/.test(banner(t)), "one source, one line: " + banner(t));
    assert(!/Upstream|instrument/i.test(t.doc.body.textContent), "in plain words");
  });
  await scenario("one card that fails says it itself", async () => {
    const t = await scripted(); usual(t); t.answer["/x/one"] = down; t.go(); await until(() => /Test source is not answering/.test(t.card("s1").body()), "on the card: " + t.card("s1").body());
    await wait(700); assert(!banner(t), "and nowhere else: " + banner(t));
  });
  await scenario("a line above the cards does not move what is being read", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1"); await wait(300);
    const wrap = t.$("#canvas-wrap"); wrap.scrollTop = 150; await wait(300);
    const at = () => t.card("s2").node.getBoundingClientRect().top, was = at(), seen = wrap.scrollTop;
    all(t, down); t.card("s1").c.refresh(true); t.card("s2").c.refresh(true);
    await until(() => /Test source is not answering/.test(banner(t)), "the line");
    assert(Math.abs(at() - was) <= 1, "it comes: " + was + " " + at());
    usual(t); again(t); await until(() => !banner(t), "gone"); await wait(100);
    assert(Math.abs(at() - was) <= 1 && Math.abs(wrap.scrollTop - seen) <= 1, "it goes: " + was + " " + at());
  });
  await scenario("an edit made while a deletion is refused is saved by itself", async () => {
    const t = await scripted("user:fresh"); usual(t); t.go("user:fresh"); await drawn(t, "w1"); let refuse;
    t.answer["/api/state"] = (url, n, init) => init.method === "PUT" && init.headers["X-State-Action"] === "delete" ? new Promise(r => { refuse = () => r({status: 500, json: {detail: "The disk is full."}}); }) : null;
    const gone = t.deleteOwned("d:semis"); t.S.state.private.notes = {ONE: "before"};
    const doc = t.writer.accepted(); delete doc.dashboards["user:fresh"];
    const done = refuse ? gone : t.writer.commit(doc, t.writer.version(), "delete", null, "Fresh");
    await until(() => refuse, "the deletion is on its way");
    t.S.state.private.notes = {ONE: "kept"}; t.saveState(); refuse();
    assert(await done === false, "it is refused"); assert(/The disk is full/.test(banner(t)), "and said: " + banner(t));
    await until(async () => { await wait(20); return !t.writer.pending(); }, "the edit is saved without a click: " + t.$("#save-status").textContent);
    const s = await read(); assert(s.private.notes.ONE === "kept" && s.dashboards["user:fresh"], "in the file, and nothing was deleted");
  });
  await scenario("another tab starts without the faults of this one", async () => {
    const t = await scripted(); all(t, down); t.go(); await until(() => banner(t), "the line");
    usual(t); t.go("d:semis", "other"); await wait(700); assert(!banner(t), "gone with its cards: " + banner(t));
  });
  await scenario("a company typed while the data service starts, hangs or fails is found on this computer", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const box = t.$("#goto"), service = t.S.backends[0], was = {up: service.up, starting: service.starting, service: service.service};
    const type = q => { box.focus(); box.value = q; box.dispatchEvent(new t.win.Event("input")); };
    const found = () => t.all(".goto-list [role=option] .gl").map(x => x.textContent), list = () => t.all(".goto-list").map(x => x.textContent).join();
    const key = k => box.dispatchEvent(new t.win.KeyboardEvent("keydown", {key: k, bubbles: true, cancelable: true}));
    const last = () => { while (!t.$(".goto-list .part.hl")) key("ArrowDown"); }, chosen = () => t.$(".goto-list .hl .gl").textContent;
    const asked = () => t.asked.filter(a => a.path === "/x/search").length;
    await t.sec.ready();
    t.answer["/x/search"] = () => new Promise(() => {});
    Object.assign(service, {up: false, starting: true, service: "running"});
    type("apple");
    assert(found()[0] === "AAPL" && chosen() === "AAPL" && asked() === 0, "starting: found here at once: " + found() + " " + asked());
    type("qqzzv nothing");
    assert(/Nothing here matches/.test(list()) && asked() === 0, "not in the list: says so and asks nobody: " + list());
    last(); key("Enter");
    assert(/Asking Yahoo Finance/.test(list()) && asked() === 0, "asked for while the service starts: waits for it: " + list());
    t.answer["/x/search"] = () => ({json: {results: [{symbol: "QQZ.DE", name: "Qqzzv", type: "equity", type_label: "Equity"}]}});
    Object.assign(service, was, {up: true, starting: false});
    await until(() => found().includes("QQZ.DE"), "asked worldwide once the service is there");
    assert(asked() === 1, "once: " + asked());
    t.answer["/x/search"] = () => new Promise(() => {});
    type("siemens"); last(); key("Enter"); await until(() => asked() === 2, "the lookup went out");
    assert(/^SIE/.test(found()[0]) && /Asking/.test(list()), "no answer: the rows found here stay: " + found());
    key("ArrowUp"); assert(t.$(".goto-list .hl .gl"), "and can be chosen meanwhile");
    t.answer["/x/search"] = () => refusal(502, "upstream", "Yahoo Finance did not answer");
    type("microsoft"); last(); key("Enter"); await until(() => /did not answer/.test(list()), "a refusal is said");
    assert(found()[0] === "MSFT", "refused: found here: " + found());
    t.answer["/x/search"] = () => ({json: {results: [{symbol: "APC.DE", name: "Apple Inc.", type: "equity", type_label: "Equity"}]}});
    key("Enter"); await until(() => found().includes("APC.DE"), "Enter asks again");
    assert(found()[0] === "MSFT" && t.$(".goto-list .hl").classList.contains("part"), "answered: below what was there, and nothing else is chosen: " + found());
  });
  await scenario("a card that reads many filings says that, not one name", async () => {
    const t = await scripted(); usual(t); t.answer["/x/two"] = () => new Promise(() => {}); t.go();
    await wait(6000); assert(/Several company filings are being read…/.test(t.card("s2").body()), "after five seconds: " + t.card("s2").body());
    await wait(10500); assert(/Several company filings are being read. The card fills by itself/.test(t.card("s2").body()), "later: " + t.card("s2").body());
  }, 30000);
"""

_page.run("test_page_faults", CASES, Handler)
