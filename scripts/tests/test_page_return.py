"""The start and the way back: one calm line while the data service starts and no source blamed for it; what waited loads at once when a service is
there; after sleep, a hidden window or a lost network what is due is asked once; a newer set of dashboards is read without a reload."""
import json
import threading

import _page
import _windows

now = {}
lock = threading.Lock()


class Handler(_page.Handler):
    """The usual service with a data service beside it (/v5) that starts when told to, and a set of dashboards that can change."""
    def do_GET(self):
        path = self.path.split("?", 1)[0]
        port = self.server.server_address[1]
        if path == "/api/config" and now.get("v5"):
            return self._json(200, {"backends": [{"id": "x", "name": "Terminal", "url": ""}, {"id": "v5", "name": "OpenBB V5", "url": f"http://127.0.0.1:{port}/v5"}],
                                    "budgets": _windows.server.contract.client_budgets()})
        if path == "/api/services":
            v5 = {"state": now.get("state", "running"), "reachable": now.get("v5") == "up", "starting": now.get("v5") == "starting", "port": port}
            return self._json(200, {"v5": v5, "dashboards": {"shown": "built", "state": "ready", "rev": f'"{now.get("rev", "one")}"'}})
        if path == "/api/warm":
            return self._json(200, {"phase": "landing", "done": 1, "total": 4} if now.get("v5") == "starting" else {"phase": "ready"})
        if path.startswith("/v5/"):
            if now.get("v5") != "up":
                self.close_connection = True                          # nothing answers there yet
                return self.connection.close()
            return self._json(200, {} if path.endswith("widgets.json") else [])
        if path == "/api/dashboards":
            boards = json.loads(json.dumps(_windows.BOARDS))
            if now.get("rev") == "two":
                boards[0]["tabs"][0]["items"][1].update(widgetId="x_one", title="Another card")
            return self._json(200, {"dashboards": boards, "layoutRev": "1.9.2"}, {"X-Dashboards": "built", "ETag": f'"{now.get("rev", "one")}"'})
        return super().do_GET()

    def do_POST(self):
        if self.path == "/now":
            now.clear()
            now.update(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            return self._json(200, {})
        if self.path == "/reset":
            now.clear()
        return super().do_POST()


CASES = r"""
  const set = body => fetch("/now", {method: "POST", body: JSON.stringify(body)});
  const count = (t, path) => t.asked.filter(a => a.path === path).length;
  /** The page is hidden or in front, and this much time has passed. */
  const later = (t, ms) => { const real = t.win.Date.now; t.win.Date.now = () => real() + ms; };
  const hide = (t, on) => { Object.defineProperty(t.doc, "hidden", {configurable: true, get: () => on}); t.doc.dispatchEvent(new t.win.Event("visibilitychange")); };
  const shown = (t, id) => { const n = t.$("#" + id); return n && !n.classList.contains("hidden") ? n.textContent : ""; };

  await scenario("back in front: what is due and seen is asked once, the tick after it asks nothing", async () => {
    const t = await scripted(); usual(t); t.frame.style.height = "600px"; t.go(); await drawn(t, "s1"); await until(() => count(t, "/x/three"), "loaded ahead"); await wait(300);
    const one = count(t, "/x/one"), three = count(t, "/x/three"), top = t.card("s3").node.getBoundingClientRect().top;
    assert(top > 600, "below the window: " + top);
    hide(t, true); t.ticks.forEach(f => f());
    await wait(200); assert(count(t, "/x/one") === one, "nothing is asked while hidden");
    later(t, 3600000); hide(t, false);
    await until(() => count(t, "/x/one") === one + 1, "the card that is due is asked");
    t.ticks.forEach(f => f()); hide(t, false); t.win.dispatchEvent(new t.win.Event("scroll")); await wait(700);
    assert(count(t, "/x/one") === one + 1, "once, not " + (count(t, "/x/one") - one));
    assert(count(t, "/x/three") === three, "a card further down waits until it is seen");
    assert(t.card("s1").rows().length > 5, "its answer stayed on screen");
    hide(t, true); hide(t, false); await wait(500);
    assert(count(t, "/x/one") === one + 1, "nothing is due: nothing is asked");
  });
  await scenario("the network is back: what failed is asked again, without a word before", async () => {
    const t = await scripted(); usual(t); t.answer["/x/two"] = () => refusal(502, "upstream", "Test source did not answer"); t.go(); await drawn(t, "s1");
    await until(() => /not answering/.test(t.card("s2").body()), "the second card failed");
    t.answer["/x/one"] = () => refusal(502, "upstream", "Test source did not answer"); t.ticks[0]();
    await until(() => /Auto-refresh failed/.test(t.card("s1").foot()), "the first one keeps its answer");
    usual(t); t.answer["/x/one"] = () => people(17);
    t.win.dispatchEvent(new t.win.Event("online"));
    await until(() => t.card("s1").rows().length === 17 && t.card("s2").rows().length > 5, "both have an answer: " + t.card("s1").rows().length + t.card("s2").body().slice(0, 80));
    assert(!/failed/.test(t.card("s1").foot()), "and nothing more is said of the failure");
  });
  await scenario("the start: one calm line, no source blamed, and all waiting cards at once when the data service is there", async () => {
    await set({v5: "starting"});
    const t = await scripted(); usual(t);
    const starting = {status: 504, json: {error: {kind: "timeout", message: "The data service is starting; this card keeps loading in the background.", retryable: true, retry_after: 20}, detail: "", sources: [{name: "Yahoo Finance"}], user_message: true, waits_for: "v5"}};
    t.answer["/x/one"] = t.answer["/x/two"] = () => starting; let answer; t.answer["/x/three"] = () => new Promise(r => { answer = r; }); t.go();
    await until(() => /data service is starting/.test(shown(t, "warm-banner")), "the line: " + shown(t, "warm-banner") + "/" + shown(t, "banner"));
    await until(() => /data service is starting/.test(t.card("s1").body()), "the card: " + t.card("s1").body());
    assert(!shown(t, "banner") && !shown(t, "warm-status"), "one message, not " + [shown(t, "banner"), shown(t, "warm-status")]);
    assert(/starting/.test(t.$("#backend-status").textContent) && !/offline/.test(t.$("#backend-status").textContent), "the sidebar: " + t.$("#backend-status").textContent);
    assert(!/Yahoo|throttl|not answering/i.test(t.card("s1").body() + t.card("s2").body()), "no source is blamed: " + t.card("s1").body());
    await wait(5200); const words = "The data service is starting. This card fills by itself as soon as it is ready.";
    assert(["s1", "s2", "s3"].every(id => t.card(id).body().replace(/\.(?=\S)/, ". ").includes(words)), "failed or without an answer yet, each says the same: " + ["s1", "s2", "s3"].map(id => t.card(id).body()).join(" / "));
    assert(t.$("#backend-status .be.wait") && !t.$("#backend-status .be.down"), "no red mark for a start");
    usual(t); await set({v5: "up"});
    await until(async () => { await wait(20); return t.card("s1").rows().length > 5 && t.card("s2").rows().length > 5; }, "both load as soon as it is there: " + t.card("s1").body());
    await wait(5200); assert(/^Still waiting for|^Waiting for/.test(t.card("s3").body()), "one that waits longer names its source again: " + t.card("s3").body());
    answer(figure(300)); await until(() => t.card("s3").node.querySelector(".js-plotly-plot"), "and is drawn");
    assert(count(t, "/x/three") === 1, "a card whose answer is on its way is not asked again");
    assert(!shown(t, "warm-banner") && !shown(t, "banner"), "and the line is gone: " + shown(t, "warm-banner") + shown(t, "banner"));
  }, 25000);
  await scenario("an answer of the terminal says that the data service went away: the page looks, and goes on when it is back", async () => {
    await set({v5: "up"});
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    await set({v5: "starting"});
    t.answer["/x/one"] = () => ({status: 503, json: {error: {kind: "unavailable", message: "The data services are starting; this card retries shortly.", retryable: true, retry_after: 400}, user_message: true, waits_for: "v5"}});
    t.ticks[0]();
    await until(() => /data service is starting/.test(shown(t, "warm-banner")), "the page saw it: " + shown(t, "warm-banner") + shown(t, "banner"));
    assert(t.card("s1").rows().length === 40, "the old answer stays");
    t.answer["/x/one"] = () => people(19); await set({v5: "up"});
    await until(async () => { await wait(20); return t.card("s1").rows().length === 19; }, "asked at once, not after 400 s");
  }, 25000);
  await scenario("the terminal itself is away: said once, the page stays, and goes on when it is back", async () => {
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    t.answer["/"] = t.answer["/x/one"] = t.answer["/api/services"] = () => ({fail: true});
    t.ticks[0]();
    await until(async () => { await wait(20); return /terminal itself is not answering/.test(shown(t, "banner")); }, "the banner: " + shown(t, "banner"));
    assert(t.card("s1").rows().length === 40 && /terminal is not answering/.test(t.card("s1").foot()), "the card: " + t.card("s1").foot());
    delete t.answer["/"]; delete t.answer["/api/services"]; t.answer["/x/one"] = () => people(23);
    await until(async () => { await wait(40); return t.card("s1").rows().length === 23; }, "goes on by itself");
    assert(!shown(t, "banner"), "and the banner is gone");
  }, 30000);
  await scenario("a newer set of dashboards: read without a reload, an edit just made and the place are kept", async () => {
    await set({rev: "one"});
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    const box = t.$("#canvas-wrap"); box.scrollTop = 60;
    t.S.cur.tabs[0].items[0].w = 33; t.S.grid.layout(true); t.touch(); await wait(100); const top = () => Math.round(t.card("s2").node.getBoundingClientRect().top), at = top();
    await set({rev: "two"}); await t.newerDashboards();
    await until(() => /Another card/.test(t.card("s2").node.textContent), "the newer set is on screen");
    assert(t.S.cur.tabs[0].items[0].w === 33 && box.scrollTop >= 60 && Math.abs(top() - at) <= 3, "the edit and the place: " + t.S.cur.tabs[0].items[0].w + " " + at + " " + top());
    await save(t); assert((await read()).dashboards["d:semis"].overrides.main.cards.s1.w === 33, "and in the file");
    const first = t.card("s1").node; await t.newerDashboards(); assert(t.card("s1").node === first, "the same set again draws nothing");
  });
  await scenario("a newer set waits while a menu is open", async () => {
    await set({rev: "one"});
    const t = await scripted(); usual(t); t.go(); await drawn(t, "s1");
    t.$("#btn-more").click(); await set({rev: "two"}); await t.newerDashboards();
    assert(!/Another card/.test(t.card("s2").node.textContent) && t.$(".menu"), "nothing moves under an open menu");
    t.doc.body.dispatchEvent(new t.win.MouseEvent("mousedown", {bubbles: true})); t.all(".menu").forEach(m => m.remove());
    await t.newerDashboards(); assert(/Another card/.test(t.card("s2").node.textContent), "then it comes");
  });
"""

_page.run("test_page_return", CASES, Handler)
