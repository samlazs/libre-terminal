"""My pages, in the whole app with real keys and clicks: which pages a person sees after each starting point, from the first open to the first page; that every page
is described and stays reachable; ticks of one's own, skip and show all; two windows, saved work from before, what an update brings, and that no answer leaves the
saved state. `--pictures DIR` also keeps pictures."""
import json
import re
import sys
import time

from _browser import find_browser
from _common import ROOT, TMP_LOCAL, check, done

if not find_browser():
    print("test_pages: skipped: Microsoft Edge / Chrome not found")
    print("test_pages: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import server  # noqa: E402
from _cdp import Page  # noqa: E402
from _routes import BUILT, HELP, asked, now, serve  # noqa: E402

PICTURES = sys.argv[sys.argv.index("--pictures") + 1] if "--pictures" in sys.argv else None
SHIPPED = {d["id"]: d for d in BUILT["dashboards"]}
TABS = [f"{d}/{t['id']}" for d in SHIPPED for t in SHIPPED[d]["tabs"] if d.startswith("d:")]
GUIDE = BUILT["guide"]
OLD = json.loads((ROOT / "scripts/tests/fixtures/state_1.9.0.json").read_text(encoding="utf-8"))
# which page each starting point opens with, a dashboard it must have and one it must not
CARDS = {"new": ("d:markets/overview", "d:etfs", "d:credit"), "invest": ("d:markets/overview", "d:etfs", "d:options"), "trade": ("d:eq-screen/screener-movers", "d:news", "d:options"),
         "options": ("d:options/chain", "d:eq-company", "d:etfs"), "crypto": ("d:crypto/board", "d:markets", "d:eq-company"), "goods": ("d:commodities/board", "d:energy", "d:etfs"),
         "analyse": ("d:eq-company/overview", "d:filings", "d:agri"), "bonds": ("d:rates/global", "d:credit", "d:crypto"), "cross": ("d:markets/overview", "d:fx", "d:congress"),
         "study": ("d:macro-country/country-monitor", "d:explorers", "d:options")}

srv, URL = serve()
page = Page(URL + "#/markets/overview", 1440, 900)
AGENT = page.js("navigator.userAgent")
turn = [0]


def computer(language, zone):
    """Where it stands and what its browser speaks, from the next page on."""
    page.call("Emulation.setUserAgentOverride", userAgent=AGENT, acceptLanguage=language)
    page.call("Emulation.setTimezoneOverride", timezoneId=zone)


computer("en-US", "America/New_York")


def ready(p=page):
    p.until("!!(window.T && T.S && T.S.booted && !document.hidden)", "the page started")
    p.js(HELP)


def saved(p=page):
    p.until("!T.writer.pending() && /^(Saved)?$/.test(document.getElementById('save-status').textContent)", "the work is saved")


def reload(url=None, p=page):
    saved(p)
    p.js(f"setTimeout(() => {{ {'' if url is None else 'history.replaceState(null, ``, %s); sessionStorage.clear();' % json.dumps(url)} location.reload(); }}, 0); 1")
    p.until("!window.R", "the page is new")
    ready(p)


def begin(state=None, url="/"):
    """A computer of its own: nothing saved on it, or this state."""
    saved()
    turn[0] += 1
    server.STATE_DIR = TMP_LOCAL / f"home{turn[0]}" / "state"
    server.STATE_FILE = server.STATE_DIR / "state.json"
    server.STATE_DIR.mkdir(parents=True)
    if state is not None:
        server.STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    page.js("localStorage.clear(); sessionStorage.clear(); 1")
    reload(url)


def on_disk():
    saved()
    return json.loads(server.STATE_FILE.read_text(encoding="utf-8"))


def setup():
    return on_disk().get("ui", {}).get("setup")


def side(p=page):
    """The dashboards in the list on the left."""
    return p.js("[...document.querySelectorAll('#dash-list .dash-item:not(.desk-item, .desk-first) .nm')].map(n => n.textContent)")


def tabs(p=page):
    return p.js("[...document.querySelectorAll('#tabs .tab .tab-go')].map(n => n.textContent.trim())")


def text(selector, p=page):
    return p.js(f"(document.querySelector({json.dumps(selector)}) || {{innerText: ''}}).innerText")


def choice(card=None):
    """What this card shows, by the rules: {"d:rates/global", ...}."""
    return set(page.js("(() => { const R = T.pageRules, n = %s, out = []; Object.keys(T.S.guide).forEach(d => Object.keys(T.S.guide[d]).forEach(t => { if (R.wants(n, T.S.guide[d][t])) out.push(d + '/' + t); })); return out; })()"
                       % (f"R.clean(R.filled(['{card}']))" if card else "R.clean(T.S.state.ui.setup)")))


def names(keys):
    return [d["name"] for d in BUILT["dashboards"] if any(k.startswith(d["id"] + "/") for k in keys)]


def press(label):
    page.js("(() => { const b = [...document.querySelectorAll('#pages .btn, #page-choice button, #page-line button')].find(x => !x.hidden && (x.innerText || x.getAttribute('aria-label')).startsWith(%s)); b.scrollIntoView({block: 'nearest'}); window.HIT = b; b.id = 'hit'; })()" % json.dumps(label))
    page.click("#hit")
    page.js("window.HIT && window.HIT.removeAttribute('id'); 1")


def place():
    return page.js("[location.hash, document.title, document.getElementById('dash-title').textContent]")


def picture(name):
    if PICTURES:
        page.picture(f"{PICTURES}/{name}.png")


try:
    ready()
    # ---- every page says what it is about
    missing = [k for k in TABS if k.split("/")[1] not in GUIDE.get(k.split("/")[0], {})]
    check(not missing and len(TABS) > 100, f"every tab the program ships is described: {missing}")
    rest = [f"{d}/{t}" for d in GUIDE for t, a in GUIDE[d].items() if a.get("rest")]
    check(not rest, f"a tab without about= in its D() has no words of its own: {rest}")
    check(not [f"{d}/{t}" for d in GUIDE for t in GUIDE[d] if f"{d}/{t}" not in TABS], "and nothing is described that is not there")
    lines = [a["line"] for d in GUIDE.values() for a in d.values()]
    check(all(re.fullmatch(r"[A-Z].{12,95}\.", x) for x in lines) and len(set(lines)) == len(lines), f"each in one short sentence of its own: {[x for x in lines if not re.fullmatch(r'[A-Z].{12,95}[.]', x)]}")
    check(not [x for x in lines if re.search(r"\b(buy|sell|should|recommend|best|tip)\b", x) and "managers buy and sell" not in x and "buy homes" not in x and "sell each other" not in x], "none gives advice")

    # ---- a new installation
    begin()
    check(place() == ["#/pages", "My pages · Libre Terminal", "My pages"], f"a new installation opens with the choice: {place()}")
    check(page.js("document.querySelectorAll('#pages .pg-cards .pg-card').length") == 10 and page.js("document.querySelectorAll('#pages .pg-ask h1, #pages .pg-ask .seg').length") == 2, "one set of ten cards and two rows to adjust")
    check(not [a for a in asked if a.startswith("/x/") and "setup" in a], "nothing is asked of a source for it")
    check(page.js("document.querySelector('.pg-go').disabled") and page.js("(() => { const a = document.querySelector('.pg-all').getBoundingClientRect(), b = document.querySelector('.pg-cards').getBoundingClientRect(); return a.bottom <= b.top && a.width > 250; })()") and len(side()) == 28, "until a choice is made everything is listed, and a card above the others keeps it so")
    fits = "(() => { const w = document.getElementById('canvas-wrap'), f = document.querySelector('.pg-foot').getBoundingClientRect(); return w.scrollHeight <= w.clientHeight && f.bottom <= innerHeight && w.scrollWidth <= w.clientWidth; })()"
    whole = "(() => { const f = document.querySelector('.pg-foot').getBoundingClientRect(), s = document.querySelector('.pg .seg').getBoundingClientRect(); return f.bottom <= innerHeight && s.bottom <= f.top + 1 && document.getElementById('canvas-wrap').scrollWidth <= document.getElementById('canvas-wrap').clientWidth; })()"
    for look in ("", "pro", "glass"):
        page.js(f"document.documentElement.{'dataset.style = `' + look + '`' if look else 'removeAttribute(`data-style`)'}; 1")
        check(page.until(fits, f"fits in {look}"), f"everything on one screen at 1440 x 900 without scrolling: {look or 'standard'}")
        page.size(1024, 768)
        check(page.until(whole, f"fits a small window in {look}"), f"all three questions and both buttons in sight at 1024 x 768: {look or 'standard'}")
        page.size(1440, 900)
    page.js("document.documentElement.removeAttribute('data-style'); 1")

    # ---- each starting point: two clicks from the first open to the first page
    reached = set()
    for card, (first, has, lacks) in CARDS.items():
        begin()
        page.click(f"[data-card={card}]")
        page.until("!document.querySelector('.pg-go').disabled", "ready after one choice")
        keys = choice()
        reached |= keys
        told = text(".pg-seen")
        check(all(n in told for n in names(keys)) and f"{len(names(keys))} of 28 dashboards" in told and f"{len(keys)} of {len(TABS)} pages" in told, f"{card}: the result stands beside it")
        page.click(".pg-go")
        page.until("!!T.S.cur && T.S.cards.length > 0", f"{card}: a page with cards")
        at = page.js("T.S.cur.id + '/' + T.S.tabId")
        here = {k.partition("/")[2] for k in keys if k.startswith(at.partition("/")[0] + "/")}
        check(at == first, f"{card} begins with {first}: {at}")
        check(sorted(side()) == sorted(names(keys)) and SHIPPED[has]["name"] in side() and SHIPPED[lacks]["name"] not in side(), f"{card}: the list on the left holds these dashboards: {side()}")
        check(tabs() == [t["name"] for t in SHIPPED[at.partition("/")[0]]["tabs"] if t["id"] in here], f"{card}: and the row of tabs these pages: {tabs()}")
        if card == "trade":
            check(side()[0] == "Screeners & Movers" and side().index("News") < side().index("Indices"), f"movers and news are in front: {side()}")
        check(setup()["who"] == [card] and 4 <= len(side()) <= 21, f"{card}: kept")
    # ---- the markets follow the browser and the clock, and are asked of nobody
    for language, zone, markets in (("en-US", "America/New_York", ["us"]), ("en-CA", "America/New_York", ["us", "canada"]), ("de-DE", "America/New_York", ["us", "euro"]), ("sv-SE", "Europe/Stockholm", ["us", "nordic"]),
                                    ("en-US", "America/Toronto", ["us", "canada"]), ("fr", "America/Toronto", ["us", "canada"]), ("de", "Europe/Berlin", ["us", "euro"]), ("ja,en-JP", "Asia/Tokyo", ["us", "world"]), ("en", "UTC", ["us"])):
        computer(language, zone)
        begin()
        page.click("[data-card=trade]")
        page.until("!document.querySelector('.pg-go').disabled", "chosen")
        lit = page.js("[...document.querySelectorAll('.pg-chips[aria-label=Markets] [aria-pressed=true]')].map(b => b.dataset.id)")
        check(lit == markets == setup()["where"], f"{language} in {zone} starts with {markets}: {lit}")
        reached |= choice("trade") | choice("bonds") | choice("analyse")
        if markets[-1] == "canada":
            check({k for k in choice("invest") if "canada" in k} == {k for k in TABS if "canada" in k} and SHIPPED["d:eq-canada"]["name"] in side(), "with the Canadian pages from the start")
    check(sorted(set(TABS) - reached) == [], f"every page belongs to at least one starting point: {sorted(set(TABS) - reached)}")
    computer("en-US", "America/New_York")
    jumps = [(f.name, *m) for f in sorted((ROOT / "terminal/static").glob("*.js")) for m in re.findall(r'dash: "(d:[a-z-]+)", tab: "([a-z-]+)"', f.read_text(encoding="utf-8"))]
    lost = [j for j in jumps if j[1] in SHIPPED and j[2] not in [t["id"] for t in SHIPPED[j[1]]["tabs"]]]
    check(len(jumps) > 3 and not lost, f"{len(jumps)} jumps name a tab there is: {lost}")
    firsts = page.js("T.pageRules.CARDS.concat(T.pageRules.TOPICS).map(c => c.first.join('/'))")
    check(not set(firsts) - set(TABS), f"and so does every first page: {set(firsts) - set(TABS)}")

    # ---- only what is in force looks chosen, and everything can be answered without a card
    lit = "[...document.querySelectorAll('#pages [aria-pressed=true]')].map(b => b.innerText.split(String.fromCharCode(10))[0])"
    ground = "['.pg-all', '[data-card=new]'].map(q => getComputedStyle(document.querySelector(q)).backgroundColor)"
    begin()
    check(page.js(lit) == [] and len(set(page.js(ground))) == 1, f"nothing looks chosen before anything is: {page.js(lit)} {page.js(ground)}")
    page.click("[data-card=options]")
    page.until("!document.querySelector('.pg-go').disabled", "chosen")
    check(page.js(lit) == ["Options trader", "Shares", "Options", "United States", "More"] and "Show everything" in text(".pg-all"), f"a card and what comes with it, and no other: {page.js(lit)}")
    page.js("T.openDashboard('d:options', 'chain'); T.showEveryPage(); T.openPages(); 1")
    check(page.js(lit) == ["Show everything"], f"everything, and nothing else: {page.js(lit)}")
    begin()
    page.click("[data-id=crypto]")
    page.until("!document.querySelector('.pg-go').disabled", "a topic alone is an answer")
    check("Crypto" in side() and "Company" not in side() and setup()["where"] == ["us"], f"and brings its pages: {side()}")
    begin()
    page.click("[data-much='1']")
    page.until("!document.querySelector('.pg-go').disabled", "so is how much")
    check({"Company", "Rates & Curves", "Crypto", "U.S. Economy"} <= set(side()) and len(choice()) < 40, f"the essentials of everything: {len(choice())}")

    # ---- each question has an effect of its own
    begin()
    page.click("[data-card=trade]")
    page.until("!document.querySelector('.pg-go').disabled", "chosen")
    before = side()
    page.click("[data-id=options]")
    page.until("document.querySelector('[data-id=options]').getAttribute('aria-pressed') === 'true'", "options")
    check("Equity Options" in side() and "Equity Options" not in before, "a topic ticked brings its pages")
    page.click("[data-id=options]")
    page.until("document.querySelector('[data-id=options]').getAttribute('aria-pressed') === 'false'", "no options")
    check(side() == before, "and unticked takes them away")
    page.click("[data-id=nordic]")
    page.until("/Nordics/.test(document.getElementById('dash-list').innerText)", "a market brings its pages")
    page.click("[data-id=nordic]")
    size = []
    for much in (1, 2, 3):
        page.click(f"[data-much='{much}']")
        page.until(f"T.S.state.ui.setup.much === {much}", "how much")
        size.append(len(choice()))
    check(size[0] < size[1] < size[2], f"essentials, more and all details differ: {size}")
    page.click(".pg-also[aria-label='Also Crypto']")
    page.until("T.S.state.ui.setup.who.length === 2", "a second card")
    check(side().count("Crypto") == 1 and "Screeners & Movers" in side() and page.js("[...document.querySelectorAll('.pg-card[aria-pressed=true]')].map(b => b.dataset.card)") == ["trade", "crypto"], "a second card adds its pages to the first")
    page.click("[data-card=bonds]")
    page.until("T.S.state.ui.setup.who.join() === 'bonds'", "another card")
    check(setup()["follow"] == ["bonds", "economy"] and "Crypto" not in side(), "another card starts from its own answers")

    # ---- a beginner reads what a page is for, others do not
    begin()
    page.click("[data-card=new]")
    page.click(".pg-go")
    page.until("!!T.S.cur", "in")
    check(text("#page-line").strip() == GUIDE["d:markets"]["overview"]["line"], f"with the essentials one line says what the page is for: {text('#page-line')}")
    page.js("T.openPages(); 1")
    page.click("[data-much='2']")
    page.until("T.S.state.ui.setup.much === 2", "more")
    page.js("T.openDashboard('d:markets', 'overview'); 1")
    page.until("!!T.S.cur", "back")
    check(page.js("document.getElementById('page-line').classList.contains('hidden')"), "with more there is no such line")

    # ---- skipped, and left without an answer
    begin()
    page.click(".pg-all")
    page.until("!!T.S.cur", "in with everything")
    check(len(side()) == 28 and setup()["all"] is True and page.js("T.S.cur.id") == "d:markets", "Show everything opens the terminal with every page")
    begin()
    page.click("#dash-list .dash-item:not(.desk-item, .desk-first)")
    page.until("!!T.S.cur", "a dashboard from the list")
    check(len(side()) == 28 and setup()["all"] is True, "who goes past the question has everything")
    page.js("T.openPages(); 1")
    page.until("!!document.getElementById('pages')", "the same page, later")
    check("All 28 dashboards" in text(".pg-sum"), "and finds it again")

    # ---- the keyboard alone
    begin()
    page.js("document.querySelector('.pg-cards .pg-card').focus(); 1")
    page.press("ArrowDown", times=2)
    check(page.js("document.activeElement.dataset.card") == "crypto", "arrows go through the cards")
    page.press("Enter")
    page.until("!document.querySelector('.pg-go').disabled", "chosen by the keyboard")
    check(page.js("document.activeElement.dataset.card") == "crypto" and page.js("document.querySelector('.pg-sum').getAttribute('role')") == "status", "the keyboard stays there, and the result is announced")
    check(page.js("[...document.querySelectorAll('#pages button, #pages input')].every(n => (n.getAttribute('aria-label') || n.innerText || (n.closest('label') || n).innerText || n.hidden).toString().trim())")
          and page.js("[...document.querySelectorAll('#pages [role=group]')].every(n => n.getAttribute('aria-label'))"), "everything on it has a name")
    page.js("document.querySelector('.pg-go').focus(); 1")
    page.press("Enter")
    page.until("!!T.S.cur && T.S.cur.id === 'd:crypto'", "in, without a mouse")

    # ---- ticks of one's own
    page.js("T.openPages(); 1")
    page.until("!!document.querySelector('.pg-ticks')", "later it is the page to tick pages on")
    reach = "(() => [...document.querySelectorAll('.pg-ask button')].filter(b => !b.hidden && b.offsetParent).filter(b => { const r = b.getBoundingClientRect(), at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2); return !b.contains(at); }).map(b => b.innerText || b.ariaLabel))()"
    check(page.js(reach) == [], f"every answer beside it can be pressed, none is covered: {page.js(reach)}")
    line = GUIDE["d:rates"]["global"]["line"]
    check(page.js("document.querySelectorAll('.pg-ticks input[data-key*=\"/\"]').length") == len(TABS) and line in text(".pg-ticks"), "every page with its tick and what it is for")
    page.js("document.querySelector('[data-key=\"d:rates/global\"]').scrollIntoView({block: 'center'}); 1")
    page.click("[data-key='d:rates/global']")
    page.until("/Rates & Curves/.test(document.getElementById('dash-list').innerText)", "one page more")
    check(page.js("document.activeElement.dataset.key") == "d:rates/global" and page.js("document.querySelector('[data-key=\"d:rates\"]').indeterminate"), "the keyboard stays, the dashboard is ticked in part")
    page.js("document.querySelector('[data-key=\"d:crypto\"]').scrollIntoView({block: 'center'}); 1")
    page.js("document.querySelector('[data-key=\"d:crypto/market-deribit\"]').click(); 1")
    page.until("T.S.state.ui.setup.own['d:crypto/market-deribit'] === 0", "one page less")
    page.js("document.querySelector('[data-card=analyse]').scrollIntoView({block: 'center'}); 1")
    page.click("[data-card=analyse]")
    page.until("T.S.state.ui.setup.who.join() === 'analyse'", "another answer")
    check("Rates & Curves" in side() and "Company" in side() and setup()["own"] == {"d:rates/global": 1, "d:crypto/market-deribit": 0}, "one's own ticks win over new answers")
    reload()
    check("Rates & Curves" in side() and "Crypto" not in side(), "and are there after a reload")
    page.js("T.openDashboard('d:rates', 'global'); 1")
    check(tabs() == ["Global"] and text(".tab-more") == "6 more", f"the tabs too, with the way to the rest: {tabs()} {text('.tab-more')}")
    press("Show all")
    page.until("T.S.state.ui.setup.all === true", "all")
    check(len(side()) == 28 and len(tabs()) == 7, "Show all shows all")
    page.js("T.openPages(); 1")
    press("Use my answers again")
    page.until("!T.S.state.ui.setup.all", "as it was")
    check(setup()["own"] == {"d:rates/global": 1, "d:crypto/market-deribit": 0} and "Crypto" not in side(), "and the way back has the answers and the ticks as they were")
    press("Undo my 2 ticks")
    page.until("!Object.keys(T.S.state.ui.setup.own).length", "no ticks")
    check(side() == [n for n in side() if n in names(choice())], "without them the answers alone decide")

    # ---- what is not in the list is never lost
    reload("/#/crypto/options-deribit")
    check(place()[0].startswith("#/crypto/options-deribit") and "not in your list" in text("#page-line") and "Crypto" in side(), f"an address opens a page that is not in the list and says so: {place()}")
    page.click("#dash-filter")
    page.type("congress")
    page.until("/Not in your list/i.test(document.getElementById('dash-list').innerText)", "the filter finds the others")
    check("U.S. Congress" in side(), "by name")
    page.clear()
    check(text(".tab-more") == "3 more", "of a dashboard that is not in the list only the open tab stands there")
    page.click(".tab-more")
    page.until("!!document.querySelector('#pop-root .menu-item, #pop-root [role=menuitem]')", "the rest")
    check(all(n in text("#pop-root") for n in ("Board", "Market (Deribit)", "Indices & Reference", "Choose pages")), "one step away")
    page.press("Escape")
    press("Keep it")
    page.until("T.S.state.ui.setup.own['d:crypto/options-deribit'] === 1", "kept")
    check(page.js("document.getElementById('page-line').classList.contains('hidden')"), "one click keeps it")
    page.js("T.openDashboard('d:congress', 'votes'); 1")
    page.until("T.S.cur.id === 'd:congress'", "a jump to a page that is not in the list")
    page.js("history.back(); 1")
    page.until("T.S.cur.id === 'd:crypto'", "and Back")
    page.js("history.forward(); 1")
    page.until("T.S.cur.id === 'd:congress'", "and forward")
    everything = page.js("(() => { const out = []; for (const k of %s) { const [d, t] = k.split('/'); T.openDashboard(d, t); if (T.S.cur.id !== d || T.S.tabId !== t) out.push(k); } return out; })()" % json.dumps(TABS[::9]))
    check(not everything, f"any page opens when asked for: {everything}")

    page.click("#goto")
    page.type("federal spending")
    page.until("/Federal Spending/.test((document.querySelector('#pop-root') || {}).innerText)", "the search finds what is not in the list")
    page.press("Enter")
    page.until("T.S.cur.id === 'd:spending'", "and opens it")

    # ---- the answers stay in the saved state
    state = on_disk()
    words = [w for w in ("analyse", "Company analyst") if w in " ".join(place()) or w in page.js("document.getElementById('dash-title').title + localStorage.getItem('lt.ui.style')")]
    check(not words and not [a for a in asked if "analyse" in a or "setup" in a.lower()], f"no answer in an address, a title or a question to a source: {words}")
    context = page.js("(() => { const f = T.aiContext || (T.ai && T.ai.context); return typeof f === 'function' ? JSON.stringify(f()) : ''; })()")
    ai = "".join(f.read_text(encoding="utf-8") for f in (ROOT / "terminal").glob("ai*.py")) + "".join(f.read_text(encoding="utf-8") for f in (ROOT / "terminal/static").glob("ai*.js"))
    check("analyse" not in (context or "") and not re.search(r"ui\.setup|pageRules|\"setup\"", ai), "nor in what an AI is told")
    check(page.js("'setup' in T.portableLayouts().ui") is False, "nor in a layout to give away")
    check(not list(server.STATE_DIR.parent.rglob("*.log")) or not any("analyse" in f.read_text(encoding="utf-8", errors="replace") for f in server.STATE_DIR.parent.rglob("*.log")), "nor in a log")
    # what the service takes
    good, takes = state["ui"]["setup"], lambda s, **more: server.validate_state({"v": 4, "ui": {"setup": s}}, **more) is None
    bad = [{**good, "income": 5}, {**good, "who": "me"}, {**good, "who": ["A Person"]}, {**good, "own": {"d:rates": 2}}, {**good, "much": 9}, [1]]
    check(takes(good) and not [b for b in bad if takes(b)], "the service keeps only words of the program")
    check(takes(bad[0], stored=True), "a file from a later version still opens")

    # ---- a layout brought in, and an older copy brought back, leave the choice alone
    mine = setup()
    for action in ("import", "restore"):
        done_ = page.js("""(async () => {
          const file = T.validateLayoutImport(JSON.stringify({ format: T.portableLayouts().format, ui: { collapsed: { a: true }, setup: { v: 1, who: ['crypto'] } } }));
          const plan = T.importPlan(T.writer.accepted(), file.data, false, false).state;
          return file.ok && !file.data.ui.setup && await T.writer.commit(plan, T.writer.version(), '%s'); })()""" % action)
        check(done_ and setup() == mine and page.js("T.S.state.ui.setup.who.join()") == "analyse", f"{action}: the choice is as it was, whatever the file says")

    # ---- two windows
    page.js("T.openPages(); 1")
    before = page.windows()
    page.call("Runtime.evaluate", expression="window.open(location.origin + '/#/pages')", userGesture=True)
    other = page.second(before)
    ready(other)
    other.until("!!document.getElementById('pages')", "the choice in a second window")
    page.js("document.querySelector('[data-key=\"d:congress\"]').click(); 1")
    page.until("T.S.state.ui.setup.own['d:congress'] === 1", "ticked in one")
    saved()
    other.until("/U.S. Congress/.test(document.getElementById('dash-list').innerText) && document.querySelector('[data-key=\"d:congress\"]').checked", "seen in the other", 40)
    other.js("document.querySelector('[data-key=\"d:spending\"]').click(); 1")
    saved(other)
    page.until("/Federal Spending/.test(document.getElementById('dash-list').innerText)", "and the other way", 40)
    check(setup()["own"]["d:congress"] == 1 and setup()["own"]["d:spending"] == 1, "both ticks are kept")
    other.call("Page.close")

    # ---- a page a person changed or deleted
    begin()
    page.click("[data-card=crypto]")
    page.click(".pg-go")
    page.until("!!T.S.cur", "in")
    page.js("T.openDashboard('d:fx', 'board'); T.S.cur.tabs[0].name = 'My board'; T.touch(); T.openDashboard('d:crypto', 'board'); 1")
    saved()
    check("Currencies" in side(), "a page changed by hand stays in the list, whatever the answers")
    page.js("""T.S.state.dashboards['user:mine'] = {id: 'user:mine', name: 'Mine', source: 'user', tabs: [{id: 'main', name: 'Main', items: []}], groups: []}; T.saveState(); T.openDashboard('user:mine'); 1""")
    check("Mine" in side(), "one's own dashboards are always there")
    mine = on_disk()["dashboards"]
    page.js("T.S.state.dashboards['d:crypto'] = Object.assign({id: 'd:crypto', mode: 'overrides', overrides: {}}, T.S.state.dashboards['d:crypto'], {hiddenTabs: ['market-deribit']}); T.saveState(); 1")
    reload("/#/crypto/board")
    check("Market (Deribit)" not in tabs(), "a deleted tab is gone")
    press("Show all")
    page.until("T.S.state.ui.setup.all === true", "all")
    check("Market (Deribit)" not in tabs() and on_disk()["dashboards"].get("user:mine") == mine["user:mine"] and on_disk()["dashboards"].get("d:fx") == mine["d:fx"], "Show all does not bring it back, and changes nothing one made")
    page.js("T.openPages(); 1")
    page.js("[...document.querySelectorAll('.pg-top .btn')].find(b => /Tick/.test(b.innerText))?.click(); 1")
    check("you deleted this tab" in text(".pg-ticks"), "the list of ticks says so")
    press("Put it back")
    page.until("!/you deleted this tab/.test(document.querySelector('.pg-ticks').innerText)", "put back")
    check(not (on_disk()["dashboards"].get("d:crypto") or {}).get("hiddenTabs"), "and puts it back when asked")

    # ---- saved work from 1.9
    begin(OLD)
    check(place()[0] != "#/pages" and len(side()) == 28 and "New: show only the pages you need" in text("#page-choice"), f"who has work here sees every page, is not stopped, and is told once: {place()}")
    press("No, thanks")
    page.until("!/New:/.test(document.getElementById('page-choice').innerText)", "put away")
    kept = on_disk()
    check(kept["dashboards"] == OLD["dashboards"] and kept["ui"]["setup"]["all"] is True, "with the work as it was")
    reload()
    check("New:" not in text("#page-choice") and len(side()) == 28, "and never again")
    begin(OLD)
    press("Choose")
    page.until("!!document.getElementById('pages')", "or the choice")
    page.click("[data-card=bonds]")
    page.until("T.S.state.ui.setup.who.join() === 'bonds'", "chosen")
    check("Company" in side() and on_disk()["dashboards"] == OLD["dashboards"], "which leaves the changed page in the list and the work alone")

    # ---- what an update brings
    begin()
    page.click("[data-card=bonds]")
    page.click(".pg-go")
    page.until("!!T.S.cur", "in")
    known = [k for k in setup()["known"] if k not in ("d:credit/spreads", "d:congress/votes")]
    state = on_disk()
    state["ui"]["setup"]["known"] = known
    server.STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    page.js("sessionStorage.clear(); 1")
    reload("/")
    note = text("#page-choice")
    check("Credit › Spreads" in note and "Votes" not in note, f"a new page that fits is in the list and named, one that does not is not: {note}")
    page.js("T.openDashboard('d:credit', 'spreads'); 1")
    page.until("!/New among/.test(document.getElementById('page-choice').innerText)", "once opened it is not new")
    reload()
    check("New among" not in text("#page-choice"), "named once")

    # ---- the way in later, and the opening page
    page.js("T.openDashboard('d:rates', 'global'); T.settings.open('data'); 1")
    page.until("!!document.querySelector('.modal [aria-label=\"The terminal opens with\"]')", "the setting")
    for _ in range(100):                                     # the pane is still filling and moves the row under the pointer: then once more
        page.click(".modal [aria-label=\"The terminal opens with\"]")
        if page.js("!!document.querySelector('.pop-list .opt')"):
            break
        time.sleep(0.1)
    ways = page.js("[...document.querySelectorAll('.pop-list .opt')].map(o => o.innerText.trim())")
    check(ways == ["Where I left off", "Always Rates & Curves › Global"], f"two ways to begin: {ways}")
    page.type("Always")
    page.press("Enter")
    page.press("Escape")
    page.js("T.openDashboard('d:markets', 'overview'); 1")
    reload("/")
    check(place()[0].startswith("#/rates/global"), f"always this page: {place()}")
    page.until("document.getElementById('save-status').textContent === ''", "opening saved nothing")
    page.js("location.hash = '#/nowhere'; 1")
    page.until("!T.S.cur", "a wrong address")
    time.sleep(0.3)
    check(page.js("document.getElementById('save-status').textContent") == "", "and neither did a wrong address")
    before = page.js("JSON.stringify(T.S.state)")
    reload("/#/pages")
    check(page.js("!!document.getElementById('pages')") and page.js("JSON.stringify(T.S.state)") == before, "a link shows the page and changes nothing")
    page.js("T.openDashboard('d:eq-company', 'overview', false, {Symbol: 'KO'}); 1")
    page.until("T.S.cards.length > 0", "cards")
    before = page.windows()
    page.call("Runtime.evaluate", expression="T.popOut(T.S.cards[0].item.uid)", userGesture=True)
    other = page.second(before)
    ready(other)
    check(other.js("!!document.getElementById('whole-page') && !document.querySelector('.jumps') && document.getElementById('page-line').classList.contains('hidden')"), "the window of one card names its page and nothing else")
    other.call("Page.close")

    # ---- the page the terminal opens with, in Settings
    def opening(says):
        page.js("T.settings.open('data'); 1")
        page.until("!!document.querySelector('.modal [aria-label=\"The terminal opens with\"]')", "the setting")
        for _ in range(100):                                     # the pane is still filling and moves the row under the pointer: then once more
            page.click(".modal [aria-label=\"The terminal opens with\"]")
            if page.js("!!document.querySelector('.pop-list .opt')"):
                break
            time.sleep(0.1)
        ways = page.js("[...document.querySelectorAll('.pop-list .opt')].map(o => o.innerText.trim())")
        page.type(says)
        page.press("Enter")
        page.press("Escape")
        saved()
        return ways

    ways = opening("Always Company › Overview")            # the last page, the first page of the card chosen, this page
    page.js("T.openDashboard('d:markets', 'equities'); 1")
    reload("/")
    check(len(ways) == 3 and page.js("location.hash").startswith("#/eq-company/overview"), f"always this page: {ways}, {page.js('location.hash')}")
    opening("Where I left off")
    page.js("T.openDashboard('d:markets', 'equities'); 1")
    reload("/")
    check(page.js("location.hash").startswith("#/markets/equities"), f"where the reader left off again: {page.js('location.hash')}")

    # ---- before the data service is up
    now["v5"] = False
    page.size(1440, 700)                                    # a small window, so that the button is out of sight
    begin()
    check(page.js("!!document.getElementById('pages')"), "the choice is there while the service starts")
    page.click("[data-card=invest]")
    page.click(".pg-go")
    page.until("!!T.S.cur", "and leads on")
    check(len(side()) == len(names(choice())) == len(names(choice("invest"))), "with the pages chosen")
    now["v5"] = True
    broken = [e["params"]["exceptionDetails"].get("exception", {}).get("description", "")[:300] for e in page.events if e["method"] == "Runtime.exceptionThrown"]
    check(not broken, f"nothing broke in the page on the way: {broken}")
except BaseException:
    if PICTURES:
        page.picture(PICTURES + "/failed.png")
    raise
finally:
    page.close()
    srv.shutdown()
done("test_pages")
