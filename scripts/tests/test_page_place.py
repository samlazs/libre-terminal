"""A scheduled refresh does not take the page out of the reader's hands: scroll, zoom, hidden lines, sort, filter, selected text, an open menu and
the focus stay; an answer that says nothing new draws nothing. Real pages in a headless browser with scripted answers (_page.py)."""
import _page

CASES = r"""
  const tick = async (t, i) => { const n = t.asked.length; t.ticks[i](); await until(() => t.asked.length > n, "the clock asks"); await wait(400); };
  /** Everything drawn anew in a card, but for its footer. */
  const changes = (t, card) => { let n = 0; const o = new t.win.MutationObserver(l => l.forEach(m => { if (!card.q(".w-foot").contains(m.target)) n++; }));
    o.observe(card.node, {childList: true, subtree: true, characterData: true}); return () => n; };
  await scenario("the same figures: nothing is drawn, only the time moves", async () => {
    const t = await scripted(); usual(t); t.answer["/x/one"] = () => people(200, {as_of: "2026-12-29"}); t.go(); await drawn(t, "s1");
    const card = t.card("s1"); await until(() => card.q(".w-head > .w-strip"), "the choices beside the name");       // they find their place a frame after the first figures
    const drawnAnew = changes(t, card);
    t.answer["/x/one"] = () => people(200, {as_of: "2026-12-30", cached: "saved 2 min ago"});
    assert(/2026-12-29/.test(card.foot()), "dated: " + card.foot());
    await tick(t, 0);
    assert(drawnAnew() === 0, "nothing is drawn: " + drawnAnew()); assert(/2026-12-30/.test(card.foot()), "the new date: " + card.foot());
  });
  await scenario("newer figures: scroll, sort, filter and focus stay", async () => {
    const t = await scripted(); usual(t); t.answer["/x/one"] = () => people(400); t.go(); await drawn(t, "s1");
    const card = t.card("s1"), f = card.q(".w-filter");
    t.all("th", card.node)[0].click(); t.all("th", card.node)[0].click();               // Z to A
    assert(card.rows()[0] === "Person 399", "sorted: " + card.rows()[0]);
    f.focus(); f.value = "director"; f.dispatchEvent(new t.win.Event("input")); await wait(250);
    f.setSelectionRange(2, 5);
    card.tv().scrollTop = 2300; await wait(50); card.tv().scrollTop = 4100; await wait(50);
    const top = card.tv().scrollTop, count = card.rows().length;
    assert(top > 2000, "scrolled " + top);
    t.answer["/x/one"] = () => people(402);
    await tick(t, 0);
    const now = card.q(".w-filter");
    assert(card.rows()[0] === "Person 401", "newer, still sorted: " + card.rows()[0]);
    assert(Math.abs(card.tv().scrollTop - top) < 2 && card.rows().length >= count, "at the same place: " + card.tv().scrollTop + " for " + top);
    assert(now.value === "director" && t.doc.activeElement === now && now.selectionStart === 2 && now.selectionEnd === 5, "the filter and the caret");
  });
  await scenario("a filter typed just before new figures arrive", async () => {
    const t = await scripted(); usual(t); t.answer["/x/one"] = () => people(40); t.go(); await drawn(t, "s1");
    const card = t.card("s1"); let give;
    t.answer["/x/one"] = () => new Promise(r => { give = () => r(people(42)); });
    t.ticks[0](); await until(() => give, "asked");
    const f = card.q(".w-filter"); f.focus(); f.value = "director"; f.dispatchEvent(new t.win.Event("input"));
    give(); await wait(40);
    assert(card.q(".w-filter").value === "director" && card.rows().length === 21, "one filter for the field and the rows: " + card.q(".w-filter").value + " " + card.rows().length);
  });
  await scenario("an open menu, selected text and a held pointer make it wait", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const card = t.card("s1"); let n = 41;
    const HOLDS = {
      menu: [() => t.all("button", card.node).find(b => b.title.startsWith("More")).click(), () => t.closePop(), () => t.$("#pop-root").children.length === 1],
      selection: [() => t.win.getSelection().selectAllChildren(card.q("tbody td")), () => t.win.getSelection().removeAllRanges(), () => t.win.getSelection().toString().includes("Person")],
      pointer: [() => card.q("tbody td").dispatchEvent(new t.win.PointerEvent("pointerdown", {bubbles: true})), () => t.doc.dispatchEvent(new t.win.PointerEvent("pointerup", {bubbles: true})), () => true],
    };
    for (const [name, [hold, free, holds]] of Object.entries(HOLDS)) {
      const before = card.rows().length, now = n++;
      t.answer["/x/one"] = () => people(now);
      hold(); await tick(t, 0); await wait(600);
      assert(card.rows().length === before && holds(), name + ": waits");
      free(); await wait(700);
      assert(card.rows().length === now, name + ": then shows it: " + card.rows().length);
    }
  });
  await scenario("a chart with a colour bar is drawn, whatever its lines are called, and again for newer figures", async () => {
    const t = await scripted(), map = n => ({json: {figure: {data: ["heatmap", "contour"].map(type => ({type, name: "Puts/Calls (5 d) | ^GSPC é #1.", x: [1, 2, 3], y: [1, 2], z: [[1, 2, n], [3, 4, 5]], showscale: true})), layout: {}}}});
    usual(t); t.answer["/x/three"] = () => map(3); t.go(); await until(() => t.card("s3").q(".plot .cbaxis, .plot [class*=cb]"), "the colour bar: " + t.card("s3").body());
    t.answer["/x/three"] = () => map(9); await tick(t, 1); await until(() => t.card("s3").q(".plot").data[0].z[0][2] === 9, "newer figures: " + t.card("s3").body());
    assert(!/failed/.test(t.card("s3").body() + t.card("s3").foot()), "no failure: " + t.card("s3").body() + t.card("s3").foot());
  });
  await scenario("a chart keeps its zoom and its hidden line", async () => {
    const t = await scripted(); usual(t); t.go(); await until(() => t.card("s3").q(".plot") && t.card("s3").q(".plot").data, "the chart");
    const card = t.card("s3"), gd = card.q(".plot"), P = t.win.Plotly;
    const mouse = (what, at, x, y) => at.dispatchEvent(new t.win.MouseEvent(what, {bubbles: true, cancelable: true, view: t.win, clientX: x, clientY: y, buttons: what === "mouseup" ? 0 : 1}));
    const area = gd.querySelector(".nsewdrag"), r = area.getBoundingClientRect(), y = r.top + r.height / 2;
    mouse("mousedown", area, r.left + r.width * .25, y); await wait(60);                 // a zoom by hand
    mouse("mousemove", t.doc, r.left + r.width * .4, y); await wait(60); mouse("mousemove", t.doc, r.left + r.width * .5, y); await wait(60);
    mouse("mouseup", t.doc, r.left + r.width * .5, y); await wait(400);
    const zoom = String(gd._fullLayout.xaxis.range);
    assert(gd._fullLayout.xaxis.autorange === false && /2026-01-1/.test(zoom), "zoomed: " + zoom);
    const line = gd.querySelectorAll(".legendtoggle")[1]; mouse("mousedown", line, 0, 0); mouse("mouseup", line, 0, 0); await wait(700);
    assert(gd._fullData[1].visible === "legendonly", "a line hidden: " + gd._fullData[1].visible);
    let draws = 0; const react = P.react; P.react = function () { draws++; return react.apply(P, arguments); };
    await tick(t, 1);
    assert(!draws, "the same figures are not drawn again");
    t.answer["/x/three"] = () => figure(61);
    await tick(t, 1); await wait(200);
    assert(card.q(".plot") === gd && gd.data[0].x.length === 61 && draws === 1, "the same chart with one day more: " + gd.data[0].x.length + " " + draws);
    assert(String(gd._fullLayout.xaxis.range) === zoom && gd._fullData[1].visible === "legendonly" && gd._fullData[0].visible === true, "zoom and lines: " + gd._fullLayout.xaxis.range);
  });
"""

_page.run("test_page_place", CASES)
