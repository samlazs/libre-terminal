"""The last good answer stays on screen through a refresh that fails, with its own time and one line on what failed; an answer to an earlier
question never lands. Real pages in a headless browser, scripted answers: headers held, 503, 429, empty, two answers in the wrong order."""
import _page

CASES = r"""
  const FAULTS = {
    "a 503": () => refusal(503, "unavailable", "The terminal is busy with other cards; this one retries shortly."),
    "a 429": () => refusal(429, "rate_limited", "Too many requests"),
    "a source that is down": () => refusal(502, "upstream", "Test source answered with HTTP 500"),
    "an empty body": () => ({status: 200, text: ""}),
    "no rows and no reason": () => people(0, {results: []}),
    "half an answer": () => ({status: 200, text: '{"results": [{"who"'}),
    "a fault of ours": () => refusal(500, "internal", "KeyError: 'x'"),
    "no connection": () => ({fail: true}),
  };
  // One page and one card: every fault once by hand and once by the clock.
  await scenario("kept through every fault", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const card = t.card("s1"), wrong = [], ok = (v, what) => { if (!v) wrong.push(what); };
    for (const [name, fault] of Object.entries(FAULTS)) for (const by of ["hand", "itself"]) {
      const first = card.q("tbody tr"), was = card.rows().join(), at = card.q(".as-of") && card.q(".as-of").textContent, n = t.asked.length, here = name + ", asked by " + by + ": ";
      t.answer["/x/one"] = fault;
      if (by === "hand") card.reload(); else t.ticks[0]();
      for (let i = 0; i < 40 && t.asked.length === n; i++) await wait(10);
      ok(card.rows().join() === was, here + "the answer stays while it is asked again");
      for (let i = 0; i < 90 && !/refresh failed/i.test(card.foot()); i++) await wait(100);
      ok(card.rows().join() === was && card.q("tbody tr") === first, here + "the same rows, not drawn again: " + card.body().slice(0, 90));
      ok(at && card.q(".as-of") && card.q(".as-of").textContent === at, here + "with their own time");
      ok((by === "hand" ? /^⚠ Refresh failed: .+\. / : /^⚠ Auto-refresh failed: .+\. /).test(card.foot()) && /Next try \d\d:\d\d|Asked again when it is back|Press ↻/.test(card.foot()), here + "what failed and what happens next: " + card.foot());
      t.answer["/x/one"] = () => people(41);
      card.reload();
      for (let i = 0; i < 90 && (card.rows().length !== 41 || /failed/i.test(card.foot())); i++) await wait(50);
      ok(card.rows().length === 41 && !/failed/i.test(card.foot()), here + "a later answer takes over");
    }
    assert(!wrong.length, wrong.length + ": " + wrong.slice(0, 6).join(" / "));
  }, 120000);
  await scenario("another choice empties the card, and a failure of it shows no old answer", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const card = t.card("s1");
    t.answer["/x/one"] = url => /period=quarter/.test(url) ? refusal(502, "upstream", "Test source answered with HTTP 500") : people();
    card.c.setParamValue("period", "quarter");
    assert(!card.rows().length, "the answer of the other choice is gone at once");
    await until(() => /not answering/.test(card.body()), "the failure is said in the card");
    assert(!card.rows().length, "nothing of the old choice");
    t.answer["/x/one"] = () => people(7);
    card.reload(); await until(() => card.rows().length === 7, "then its own answer");
  });
  await scenario("two answers in the wrong order", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const card = t.card("s1"); let late;
    t.answer["/x/one"] = (url, n) => /period=slow/.test(url) ? new Promise(r => { late = () => r(people(33)); }) : people(9);
    card.c.setParamValue("period", "slow"); await until(() => late, "asked");
    card.c.setParamValue("period", "fast"); await until(() => card.rows().length === 9, "the present choice");
    late(); await wait(300);
    assert(card.rows().length === 9 && /fast/.test(card.c.effParams().period), "the late answer of the earlier choice is dropped");
  });
  await scenario("a filter typed during a reload that fails, and during one that works", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const card = t.card("s1");
    for (const end of [() => refusal(503, "unavailable", "busy"), () => people(44)]) {
      let answer; t.answer["/x/one"] = () => new Promise(r => { answer = () => r(end()); });
      card.reload(); await until(() => answer, "asked");
      const f = card.q(".w-filter"); f.focus(); f.value = "director"; f.dispatchEvent(new t.win.Event("input"));
      answer(); await wait(600);
      assert(card.q(".w-filter").value === "director" && card.rows().length >= 20 && card.rows().length <= 22, "the filter holds: " + card.rows().length + " " + card.q(".w-filter").value);
    }
  });
"""

_page.run("test_page_stays", CASES)
