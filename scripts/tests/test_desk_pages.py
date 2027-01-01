"""A desk from the question to a saved dashboard, with real clicks and keys: what an answer changes and what it leaves alone, undo, texts
whose figures changed, stopping, a lost connection, two windows, a restart, a dashboard of 1.9. A made-up model and made-up figures."""
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from _browser import find_browser
from _common import check, done, make_tmp_dir

if not find_browser():
    print("test_desk_pages: skipped: Microsoft Edge / Chrome not found")
    print("test_desk_pages: 0 checks passed")
    sys.exit(0)  # lt-allow: browser is optional outside the strict suite

from _cdp import CTRL, Page  # noqa: E402
from _routes import Handler, asked, serve, server as web  # noqa: E402
import mcp_server as M  # noqa: E402
from ai import desk, http_api, providers, service, tools, workspaces  # noqa: E402

pictures = Path(sys.argv[sys.argv.index("--pictures") + 1]) if "--pictures" in sys.argv else None
config = dict(providers.DEFAULTS, mode="local", local_model="Offline", allowed_providers=["local:ollama"])
providers.load_config = lambda: config
now = {"k": 1.0}
sample = [(2021, 79, 34, 19, 20), (2022, 63, 36, 2, 8), (2023, 54, 32, 1, 2),
          (2024, 53.1, 35, -11, -19), (2025, 56, 34, 2, -8)]


def query(view, params=None, *, port=None, timeout=None):
    rows = [dict(period=f"FY{y}", symbol="INTC", period_ending=f"{y}-12-31",
                 revenue=r * 1e9 * now["k"], cost=c * 1e9, cost_of_revenue=c * 1e9, operating_income=o * 1e9, net_income=n * 1e9)
            for y, r, c, o, n in sample]
    return dict(view=view, results=rows, as_of="2025-12-31", currency="USD", sources=[{"name": "SEC"}])


M.query = query
http_api.PING_S = 0.25                                            # a page that is gone is noticed at the next ping
replies = {}
gate = threading.Event()
gate.set()


def answer(turn, message, _cfg, emit, *_):
    """What the made-up model does with each question."""
    def do(tool, **args):
        _tid, said, bad = tools.execute(tool, args, turn.ctx)
        assert not bad, f"{tool}: {said}"
        return said
    def data():
        return do("company_financials", symbol="INTC", statement="income", period="annual")["tool_call_id"]
    if "turnaround" in message:
        ref = data()
        lines = ["**Intel returned to an operating profit. It still reported a net loss.**", "",
                 "Here is how the last five fiscal years compare.", ""]
        for i, (year, sales, cost, operating, net) in enumerate(sample, 1):
            def amount(value, field):
                return f"{'-' if value < 0 else ''}${abs(value)}B[{ref}:{i}:{field}]"
            lines.append(f"- Intel FY{year} revenue was {amount(sales, 'revenue')}. Cost of revenue was {amount(cost, 'cost_of_revenue')}. "
                         f"Operating income was {amount(operating, 'operating_income')} and net income was {amount(net, 'net_income')}.")
        brief = "\n".join(lines)
        do("workspace_set_brief", markdown=brief)
        do("workspace_add_card", widgetId="x_board", backend="x", params={}, title="Live board", w=20, h=12)
        gate.wait(20)
        do("workspace_add_chart", tool_call_id=ref, x_field="period_ending", y_fields=["revenue"], chart_type="bar", title="Revenue", w=20, h=12)
        return {"text": brief}
    if "Add the costs" in message:
        do("workspace_add_chart", tool_call_id=data(), x_field="period_ending", y_fields=["revenue", "cost"], chart_type="bar", title="Revenue and cost", replace_item_id="g1")
        return {"text": "The chart now has the costs."}
    if message in replies:
        release, reply = replies[message]
        do("workspace_add_chart", tool_call_id=data(), x_field="period_ending", y_fields=["revenue", "cost"], title="Intel · revenue and cost")
        while not release.wait(.05) and not turn.cancel.is_set():
            pass
        return {"text": reply}
    if "slow" in message:
        do("workspace_add_chart", tool_call_id=data(), x_field="period_ending", y_fields=["cost"], title="Half done")
        while not turn.cancel.wait(0.05) and not gate.is_set():
            pass
        return {"text": "" if turn.cancel.is_set() else "Done after all.", "stopped": "cancelled" if turn.cancel.is_set() else None}
    return {"text": "Nothing to add."}


service.RUNNER = answer
if "--crash-fixture" in sys.argv:
    # Two independent server processes share only their disposable desk folder.
    folder = Path(sys.argv[-1])
    workspaces.ws_dir = lambda: folder
    gate.clear()
    with web.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[-2])), Handler) as fixture:
        print(fixture.server_port, flush=True)
        fixture.serve_forever()
    sys.exit(0)  # lt-allow: this child runs only the crash fixture, the parent owns the browser assertions

server, url = serve()
page = Page(url + "#/markets/overview", 2560, 1440)
js = page.js
HELP = r"""window.D = {
  q: (s, r) => (r || document).querySelector(s), text: s => { const n = document.querySelector(s); return n ? n.innerText.replace(/\s+/g, " ").trim() : ""; },
  node: uid => (T.S.cards.find(c => c.item.uid === uid) || {}).node, item: uid => T.S.cur.tabs[0].items.find(i => i.uid === uid),
  uids: () => T.S.cur ? T.S.cur.tabs[0].items.map(i => i.uid).sort().join() : "", place: uid => { const i = D.item(uid); return [i.x, i.y, i.w, i.h].join(); },
  head: words => [...document.querySelectorAll("#topbar button")].find(b => b.textContent.trim() === words || b.getAttribute("aria-label") === words),
  drawn: uid => D.node(uid)?.querySelectorAll(".legendtext").length,
  menu: words => [...document.querySelectorAll(".menu button, .menu [role=menuitem]")].find(b => b.textContent.trim().startsWith(words))
}; window.faults = []; addEventListener("error", e => /^ResizeObserver loop/.test(e.message) || faults.push(e.message)); addEventListener("unhandledrejection", e => faults.push(String(e.reason && e.reason.stack || e.reason))); 1"""


def picture(name):
    if pictures:
        pictures.mkdir(exist_ok=True)
        time.sleep(.6)
        page.picture(pictures / (name + ".png"))


def looks(name):
    if pictures:
        for look in ("pro", "glass"):
            js(f"T.appearance.choose('{look}',false); 1")
            picture(look + "-" + name)
        js("T.appearance.choose('',false); 1")


def press(words):
    page.until(f"(b => b && !b.disabled)(D.head({json.dumps(words)}))", f"the button {words}")
    page.click(f'#groups button[aria-label="{words}"]' if words == "Undo" else "#groups button:last-child")


def pick(words):
    page.until(f"!!D.menu({json.dumps(words)})", f"the entry {words}")
    js(f"D.menu({json.dumps(words)}).click(); 1")


def ask(words, where=".ai-drawer"):
    page.until(f"!!document.querySelector('{where} .ai-input')", "the question box")
    js("window.said = D.text('.ai-log').split('The chart now has the costs').length; 1")
    page.click(where + " .ai-input")
    page.type(words)
    page.press("Enter")


def quiet():
    page.until("!Object.keys(T.ai._test.state().turns).length && !document.querySelector('.desk-writing')", "the answer ends")


try:
    # ---- from nothing to a page
    page.until("!!window.T?.S?.booted", "the application is ready")
    js(HELP)
    check(js("!D.q('.desk-item,.desk-first') && D.q('#space-human').getAttribute('aria-pressed') === 'true'"), "dashboards have their own list")
    page.click("#space-agent")
    page.until("!!D.q('.desk-first')", "Agent has its own list")
    check(js("!!D.q('.desk-first') && D.text('.desk-first') === 'Ask a question, get a page'"), "an empty list says what a desk is for")
    page.until("location.hash === '#/desk/new' && document.activeElement?.classList.contains('ai-input')", "a new desk asks for a question")
    check(js("D.text('#main').includes('What do you want to know?') && !D.head('Save as dashboard')"), "an empty desk has nothing to save")
    looks("empty")
    page.click(".landing .ai-starter-btn")
    check(js("D.q('.ai-input').value.length > 5 && !Object.keys(T.ai._test.state().turns).length"), "an example fills the box and sends nothing")
    page.click(".landing .ai-input")
    page.clear()
    gate.clear()
    ask("Is the turnaround real?", ".landing")
    page.until("D.uids() === 'ai-b1,ai-c1' && location.hash.startsWith('#/desk/ws-')", "blocks arrive one by one on a page with its own address")
    wid = js("T.desks.key()")
    check(js("!!D.q('.desk-writing') && D.head('Undo').disabled && !!D.q('.ai-drawer .ai-input') && D.text('.ai-drawer').includes('Is the turnaround real?')"),
          "while it is written the page says so and the conversation goes on beside it")
    picture("building")
    gate.set()
    quiet()
    page.until("D.uids() === 'ai-b1,ai-c1,ai-g1' && D.drawn('ai-g1') === 0", "the chart is drawn")
    check(js("document.title.startsWith('Is the turnaround real?') && D.text('.ai-drawer').includes('On the desk: 3 added')"), "the page has the question's name and the answer says what it did")
    check(js("D.text('#page-line').includes('1 saved block, read') && D.text('#page-line').includes('1 live card')"), "the line above the cards says what is saved and what is live")
    check(js("D.node('ai-g1').querySelector('.w-foot').innerText.includes('SEC') && D.node('ai-g1').querySelector('.w-foot').innerText.includes('data as of 2025-12-31') && D.node('ai-g1').querySelector('.w-foot').innerText.includes('Saved ')"),
          "a chart says its source, the date of its figures and when it was read")
    for style in ("pro", "glass"):
        js(f"T.appearance.choose('{style}',false); 1")
        check(js("D.q('.style-switch button[aria-pressed=true]').dataset.look") == style, "selected style " + style)
        for scope in ("[data-uid='ai-b1']", ".ai-drawer"):
            check(js(f"""D.q("{scope}").querySelectorAll('.ai-figure.named').length === 20"""),
                  f"20 cells in {scope} " + js(f"""D.q("{scope}").innerText""")[:850])
        picture(style + "-long")
    js("T.appearance.choose('',false); 1")
    picture("finished")

    # ---- a follow-up changes one chart where it stands; the live card beside it does not load again
    page.until("!!D.node('ai-c1').querySelector('tbody tr')", "the live card is filled")
    js("D.node('ai-c1').mark = 1; window.place = D.place('ai-g1'); 1")
    loads = sum(a.startswith("/x/board") for a in asked)
    js("D.node('ai-g1').querySelector('.w-ai-change').id = 'aim'; 1")
    page.click("#aim")
    page.until("D.text('.ai-aim').includes('Revenue') && document.activeElement?.classList.contains('ai-input')", "the box says which block the question is about")
    page.type("Add the costs")
    page.press("Enter")
    page.until("D.item('ai-g1').title === 'Revenue and cost' && D.drawn('ai-g1') === 2", "the same chart has a second series")
    quiet()
    check(js("D.uids() === 'ai-b1,ai-c1,ai-g1' && D.place('ai-g1') === place && D.node('ai-c1').mark === 1") and sum(a.startswith("/x/board") for a in asked) == loads,
          "the chart changed in its place and the live card did not load again")
    check(js("D.node('ai-b1').querySelector('.ai-stale').innerText.includes('“Revenue” (now “Revenue and cost”) changed after this was written') && D.text('#page-line').includes('1 text older than the figures beside it')"),
          "the text of the first answer says that a chart it was written with changed")
    picture("out-of-date")

    # ---- what a person does: move with the keyboard, a text of their own, take off, undo, redo
    before = desk.state(workspaces.get(wid))
    js("D.node('ai-g1').querySelector('.w-foot').scrollIntoView(); 1")
    x, y = page.at("[data-uid='ai-g1'] .w-resize")
    page.calls(("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "y": y, "button": "left", "clickCount": 1}),
               *[("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y + 28 * n / 2, "button": "left", "buttons": 1}) for n in range(1, 7)],
               ("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x, "y": y + 84, "button": "left", "clickCount": 1}))
    page.until("T.desks.get(T.desks.key()).undo_step.by !== 'answer'", "the server keeps the new size")
    kept = next(i for i in workspaces.get(wid)["items"] if i["id"] == "g1")
    check(kept["h"] > 13 and js("D.place('ai-g1')") == ",".join(str(kept[k]) for k in "xywh"), f"a block is as large as it was pulled ({kept['h']})")
    page.press("z", CTRL)
    page.until("D.place('ai-g1') === place", "Ctrl+Z puts it back")
    check(desk.state(workspaces.get(wid)) == before, "undo brings back exactly what was")
    page.press("y", CTRL)
    page.until("D.place('ai-g1') !== place", "Ctrl+Y does it again")
    page.click("[data-uid='ai-b1'] .w-tools button[title='Edit the text']")
    page.until("document.activeElement?.classList.contains('ai-edit')", "the text opens in its place")
    js("(b => b.setSelectionRange(b.value.length, b.value.length))(document.activeElement); 1")
    page.type(" My own note.")
    page.press("Enter", CTRL)
    page.until("D.node('ai-b1').innerText.includes('My own note.') && D.node('ai-b1').innerText.includes('Edited by you')", "the text is kept and marked as edited")
    ask("Add the costs")
    page.until("D.text('.ai-log').split('The chart now has the costs').length > said", "a second answer")
    quiet()
    check(js("D.node('ai-b1').innerText.includes('My own note.')"), "an answer leaves a text of theirs alone")
    js("D.node('ai-b1').querySelector('[aria-haspopup=menu]').click(); 1")
    pick("Remove")
    page.until("!D.item('ai-b1')", "the text is taken off")
    press("Undo")
    page.until("!!D.item('ai-b1') && D.node('ai-b1').innerText.includes('My own note.')", "and comes back as it was")

    # ---- read again: new figures in the same chart; one that fails keeps the old ones and says why
    now["k"] = 2.0
    js("window.old = D.item('ai-g1').block.rows[0].revenue; 1")
    page.click("[data-uid='ai-g1'] .w-tools button[title='Read the data again']")
    page.until("D.item('ai-g1').block.rows[0].revenue === old * 2", "the chart is read again without an AI")
    fine, M.query = M.query, lambda *a, **k: {"error": "The source did not answer.", "results": []}
    page.click("[data-uid='ai-g1'] .w-tools button[title='Read the data again']")
    page.until("D.node('ai-g1').querySelector('.w-foot').innerText.includes('Not read again')", "a source that is silent is said")
    check(js("D.item('ai-g1').block.rows[0].revenue === old * 2"), "and the figures of before stay")
    M.query = fine

    # ---- stop: what was finished stays, the page and the answer say that it was stopped
    gate.clear()
    ask("a slow one")
    page.until("D.uids().includes('ai-g2') && !!D.q('.desk-writing')", "half of an answer")
    js("[...document.querySelectorAll('.ai-drawer .ai-compose button')].find(b => b.textContent === 'Stop').click(); 1")
    quiet()
    page.until("/stopped/i.test(D.text('.ai-log'))", "the conversation says that it was stopped")
    check(js("!!D.item('ai-g2')") and not workspaces.public(workspaces.get(wid))["writing"], "what was on the page stays there")
    press("Undo")
    page.until("!D.item('ai-g2')", "and is one step to undo")

    # ---- a reload leaves the answer running, and the reloaded page can still stop it
    page.click(".ai-drawer .ai-input")
    page.type("half a thought")
    ask(" a slow one")
    page.until("D.uids().includes('ai-g2') || D.uids().includes('ai-g3')", "another answer begins")
    page.call("Page.reload")
    page.until("!window.D && !!window.T?.S?.booted && !!window.T.desks?.key() && T.S.cards.length > 2", "the desk opens again at its address")
    js(HELP)
    page.until("D.text('.ai-log').includes('still being written') && D.text('.ai-compose').includes('Stop')", "the reloaded page knows it is running")
    js("[...document.querySelectorAll('.ai-compose button')].find(b => b.textContent === 'Stop').click(); 1")
    page.until("D.text('.ai-log').includes('You stopped this answer.')", "the reloaded page can stop it")
    check(js("T.desks.key()") == wid, "reload stays on the desk")
    press("Undo")
    page.until("D.uids() === 'ai-b1,ai-c1,ai-g1'", "undo after a reload")

    # ---- two windows on one desk
    known = page.windows()
    js(f"window.open({json.dumps(url + '#/desk/' + wid)}, '_blank', 'width=1200,height=900'); 1")
    other = page.second(known)
    other.until("!!window.T?.S?.booted && T.S.cards.length === 3", "the desk in a second window")
    other.js(HELP)
    other.js("T.desks.send(T.desks.key(), 'update', {title: 'Intel, both windows'}); 1")
    page.until("document.title.startsWith('Intel, both windows')", "a change there is seen here", 10)
    page.click("[data-uid='ai-b1'] .w-tools button[title='Edit the text']")
    page.until("document.activeElement?.classList.contains('ai-edit')", "editing while a second window writes")
    page.type("Keep these words")
    other.js("T.desks.send(T.desks.key(), 'update', {text:{id:'b1', markdown:'Other window'}}); 1")
    page.until("D.item('ai-b1').block.markdown === 'Other window'", "the other edit arrives")
    page.press("Enter", CTRL)
    page.until("D.text('[data-uid=ai-b1] .w-foot').includes('changed meanwhile')", "a stale edit explains how to keep the draft")
    check("Keep these words" in js("D.q('.ai-edit').value") and workspaces.get(wid)["items"][0]["markdown"] == "Other window",
          "a second window cannot overwrite a changed text, and keeps the draft")
    js("D.q('.ai-edit').dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'})); D.node('ai-b1').querySelector('.w-foot button').click(); 1")
    press("Undo")
    page.until("D.item('ai-b1').block.markdown.includes('My own note.')", "the previous text returns")
    js("T.desks.remove(D.item('ai-g1')); 1")
    other.until("!D.item('ai-g1')", "and the other way round", 10)
    press("Undo")
    other.until("!!D.item('ai-g1')", "undone in both", 10)
    other.sock.close()

    # ---- a dashboard of its own
    press("Save as dashboard")
    page.until("Object.values(T.S.state.dashboards).some(d => d.aiWorkspace)", "saved")
    page.until("!!D.head('Saved')", "the desk says that it is saved")
    page.until("[...document.querySelectorAll('.toast button')].some(b => b.textContent === 'Open dashboard')", "it can be opened")
    check(js("D.text('.ai-drawer .ai-head').startsWith('Ask')"), "beside a desk the panel asks about the desk")
    want = js("JSON.stringify(T.desks.get(T.desks.key()).items.map(i => [i.id, i.x, i.y, i.w, i.h]).sort())")
    js("[...document.querySelectorAll('.toast button')].find(b => b.textContent === 'Open dashboard').click(); 1")
    page.until("T.S.cur?.source === 'user' && T.S.cards.length === 3 && D.drawn('ai-g1') === 2", "the dashboard is drawn")
    check(js("JSON.stringify(T.S.cur.tabs[0].items.map(i => [i.uid.slice(3), i.x, i.y, i.w, i.h]).sort())") == want, "every block has the place it has on the desk")
    check(js("D.text('#page-line').includes('Saved from a desk on') && !D.head('Save as dashboard')"), "the dashboard says where it is from")
    page.until("D.text('.ai-drawer').includes('Open the desk')", "beside a dashboard the panel says which conversation it shows")
    picture("dashboard")
    js("window.mine = T.S.cur.id; D.item('ai-g1').block.title = D.item('ai-g1').title = 'My name for it'; T.touch(); 1")
    page.until("T.writer.settled()", "kept")
    js("T.desks.open(%s); 1" % json.dumps(wid))
    page.until("T.desks.key() && T.S.cards.length === 3", "back on the desk")
    page.until("D.text('.ai-drawer .ai-head').startsWith('Ask') && !D.text('.ai-drawer').includes('Open the desk')", "and the panel belongs to the desk again")
    ask("Add the costs")
    page.until("!!D.head('Update dashboard')", "the desk has something new")
    quiet()
    press("Update dashboard")
    pick("Update “")
    page.until("/Yours stayed as you changed it there/.test(document.body.innerText)", "what was changed there is named")
    check(js("Object.values(T.S.state.dashboards)[0].tabs[0].items.find(i => i.uid === 'ai-g1').title === 'My name for it'"), "and stays")

    # ---- after a restart: nothing in memory, all from the files
    page.until("T.writer.settled()", "kept again")
    page.call("Page.navigate", url=url + "?again#/markets/overview")
    page.until("!!window.T?.S?.booted && Object.keys(T.S.state.dashboards).length === 1", "a fresh start")
    js(HELP)
    js("[...document.querySelectorAll('.dash-item')].find(b => b.textContent.includes('Intel, both windows') && !b.dataset.desk).click(); 1")
    page.until("T.S.cur?.source === 'user' && T.S.cards.length === 3 && D.drawn('ai-g1') === 2", "the saved dashboard after a restart")
    page.click("[data-uid='ai-g1'] .w-tools button[title='Read the data again']")
    page.until("!D.node('ai-g1').querySelector('.w-foot').innerText.includes('Not read again') && Date.now() - Date.parse(D.item('ai-g1').block.read_at) < 20000", "its chart can be read again without an AI")
    js("window.was = T.S.cur.id; 1")
    js("T.desks.open(%s); 1" % json.dumps(wid))
    page.until("T.desks.key()", "to the desk")
    js("history.back(); 1")
    page.until("T.S.cur?.id === was", "Back leads to the dashboard")

    # ---- a desk that is gone, a dashboard of 1.9
    js("location.hash = '#/desk/ws-000000000000'; 1")
    page.until("!T.desks.key() || /deleted|no longer|not found|gone/i.test(D.text('#main'))", "a deleted desk is said, not a blank page")
    check(js("D.text('#main').length > 20"), "and there is a way on")
    old = json.dumps([{"id": "g1", "kind": "chart", "title": "Old chart", "chart_type": "bar", "x_field": "y", "y_fields": ["v"], "rows": [{"y": "2020", "v": 1}, {"y": "2021", "v": 2}], "x": 0, "y": 0, "w": 20, "h": 10}])
    js("T.S.state.dashboards['user:old19'] = {id: 'user:old19', name: 'From 1.9', source: 'user', groups: [], tabs: [{id: 't1', name: 'Main', items: []}], aiBlocks: %s}; T.saveState(); T.openDashboard ? T.openDashboard('user:old19') : (location.hash = '#/my/old19'); 1" % old)
    page.until("D.text('#main').includes('Old chart')", "a dashboard of 1.9 still shows its blocks")

    # ---- packing here and on the server give the same places
    boards = [[dict(uid=f"ai-n{i}", id=f"n{i}", x=(i * 7) % 21, y=(i * 5) % 13, w=8 + (i * 3) % 13, h=4 + i % 6) for i in range(n)] for n in (3, 7, 12)]
    for b in boards:
        there = js("(l => { T.grid.compact(l, null); return l.map(i => [i.uid, i.x, i.y]); })(%s)" % json.dumps(b))
        desk.compact(b)
        check(there == [[i["uid"], i["x"], i["y"]] for i in b], f"{len(b)} blocks are packed alike in the page and on the server")

    # ---- small window, and each look
    js("T.desks.open(%s); 1" % json.dumps(wid))
    page.until("T.desks.key() && T.S.cards.length === 3", "the desk once more")
    page.size(1024, 768)
    time.sleep(.5)
    check(js("document.documentElement.scrollWidth <= 1024 && !!D.head('Undo')"), "nothing runs out of a small window")
    picture("small")

    # ---- a person starts several desks and leaves. Only the terminal owns the work.
    page.size(2560, 1440)
    questions = ["Intel sales since 2021", "Compare Intel with its peers", "Chart the cost of revenue"]
    ids = []
    for words, reply in zip(questions, ["Revenue and cost are on the page.", "Reply needed: Which peers should I include?", "Cost chart ready."], strict=True):
        replies[words] = threading.Event(), reply
        page.click(".desk-new")
        page.until("location.hash === '#/desk/new' && document.activeElement?.classList.contains('ai-input')", "a new question on its own desk")
        ask(words, ".landing")
        page.until("D.uids() === 'ai-g1' && !!D.q('.desk-writing')", "a question with work under way")
        ids.append(js("T.desks.key()"))
    check(len(service.active_turns()) == 3 and len(set(ids)) == 3, "three separate answers are being written")
    js("[...document.querySelectorAll('.ai-compose button')].find(b => b.textContent === 'Stop').click(); 1")
    page.until("D.text('.ai-log').includes('You stopped') && D.text('#dash-list').includes('Stopped')", "stop only the open one")
    page.click(f'[data-desk="{wid}"]')
    page.until("T.S.cards.length === 3 && D.drawn('ai-g1') === 2 && D.text('.ai-log').includes('The chart now')", "the original desk with two others working")
    looks("working")
    page.click("#space-human")
    page.until("!T.desks.on()", "back in Human")
    js("location.hash = '#/markets/overview'; 1")
    page.until("!T.desks.on() && !!T.S.cur && !D.q('.ai-drawer')", "back with dashboards")
    page.call("Page.reload")
    page.until("!window.D && !!window.T?.S?.booted && !T.desks.on() && T.desks.list().filter(w => w.writing).length === 2", "the dashboard sees both after a reload")
    js(HELP)
    check(len(service.active_turns()) == 2, "two answers survive leaving the workspace and reloading")
    for release, _ in replies.values():
        release.set()
    page.until("D.text('.agent-badge') === '2' && D.q('#space-agent').title.includes('reply')", "the switch shows both new results")
    check(js("!D.q('.desk-item') && !D.q('.ai-drawer') && D.q('#goto').clientWidth > 100"), "search and dashboards stay in place")
    looks("signal")
    page.click("#space-agent")
    page.until("/unread/i.test(D.text('#dash-list')) && D.text('#dash-list').includes('Needs a reply') && D.text('#dash-list').includes('Stopped')", "three different states")
    page.click(f'[data-desk="{wid}"]')
    page.until("T.S.cards.length === 3 && D.drawn('ai-g1') === 2 && D.text('.ai-log').includes('The chart now')", "the page and conversation are together")
    looks("open")
    page.click(f'[data-desk="{ids[0]}"]')
    page.until("D.text('.agent-badge') === '1' && D.text('.ai-log').includes('Revenue and cost are')", "reading one clears only that one")
    page.click(f'[data-desk="{ids[1]}"]')
    page.until("D.text('.ai-log').includes('Which peers')", "read a question")
    check(js("D.text('.agent-badge') === '1'"), "reading a question leaves the mark until answered or archived")
    page.click("#btn-more")
    pick("Archive desk")
    page.until("/archive .1./i.test(D.text('#dash-list')) && !D.text('.agent-badge')", "put it away")
    page.click("#dash-list .dash-sec.click")
    page.click(f'[data-desk="{ids[1]}"]')
    page.until("D.text('.ai-log').includes('Which peers')", "still there in the archive")
    page.click("#btn-more")
    pick("Restore desk")
    page.until("D.text('.agent-badge') === '1'", "restored with its question")
    ask("Use the American peers")
    page.until("D.text('.ai-log').includes('Nothing to add.') && !D.text('.agent-badge')", "the reply resolves the question")
    check(len(workspaces.get(ids[1])["chat"]) == 4, "no automatic resubmission on reload, archive or restore")
    check(js("faults.join(' | ')") == "", "no fault in the page: " + js("faults.join(' | ')")[:400])
finally:
    page.close()
    server.shutdown()


def process(port):
    child = subprocess.Popen([sys.executable, __file__, "--crash-fixture", str(port), str(folder)], stdout=subprocess.PIPE, text=True)
    return child, int(child.stdout.readline())


folder = make_tmp_dir("crash-")
child, port = process(0)
page = Page(f"http://127.0.0.1:{port}/#/desk/new")
js = page.js
try:
    page.until("!!window.T?.S?.booted && !!document.querySelector('.landing .ai-input')", "a server with an empty workspace")
    js(HELP)
    ask("a slow one", ".landing")
    page.until("D.uids() === 'ai-g1' && !!D.q('.desk-writing')", "a real server starts an answer")
    before = js("location.hash")
    child.kill()
    child.wait(10)
    page.until("D.text('.agent-badge') === '?'", "a lost connection is unknown until the server returns")
    child, _ = process(port)
    page.until("D.text('.ai-log').includes('connection was interrupted before the answer was finished. What it had put on the desk is kept.') && !D.head('Undo').disabled", "the restarted server reports the interruption")
    check(js("location.hash") == before and js("D.uids() === 'ai-g1' && D.text('#dash-list').includes('Interrupted')"),
          "a crash keeps the address, work and honest state")
    page.call("Page.reload")
    page.until("!window.D && !!window.T?.S?.booted && !!document.querySelector('.ai-ended')", "the interruption survives another reload")
    check(js("document.querySelectorAll('.ai-msg.user').length === 1 && !document.querySelector('.desk-writing')"),
          "the question is never sent again")
    js(HELP)
    press("Undo")
    page.until("!D.item('ai-g1')", "the interrupted answer is still one undo step")
finally:
    page.close()
    child.kill()
    child.wait(10)
done("test_desk_pages")
