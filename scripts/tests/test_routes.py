"""Addresses, Back and second windows, in the whole app with real keys and clicks: ten ways out and back to the same row, passage or story, a reload in
the middle, addresses that are wrong or older, two windows on two companies, a refused pop-up, and nothing private in an address, a title or the history.
`--pictures DIR` also keeps pictures."""
import json
import sys
import time

from _browser import find_browser
from _common import check, done

if not find_browser():
    print("test_routes: skipped: Microsoft Edge / Chrome not found")
    print("test_routes: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

from _cdp import Page  # noqa: E402
from _routes import BUILT, HELP, now, serve  # noqa: E402

PICTURES = sys.argv[sys.argv.index("--pictures") + 1] if "--pictures" in sys.argv else None
srv, URL = serve()
page = Page(URL + "#/markets/overview", 1600, 1000)      # without an address a new installation opens the choice of pages: test_pages
SECRET = ["Merger Falcon", "Falcon tab", "Falcon list", "ZZTOP", "falcon note"]
seen_addresses = set()


def ready(p):
    p.until("!!(window.T && T.S && T.S.booted && !document.hidden)", "the page started")
    p.js(HELP)


def said(p=page):
    """The address and title of this moment; also kept for the proof that nothing private was ever in them."""
    got = p.js("[location.href.slice(location.origin.length), document.title, JSON.stringify(history.state)]")
    seen_addresses.update(got)
    return got


def at(p=page):
    return p.js("R.at()")


def go(dash, tab=None, picks=None, p=page):
    p.js(f"T.openDashboard({json.dumps(dash)}, {json.dumps(tab)}, false, {json.dumps(picks or {})}); 1")


def filled(uid, what="tbody tr", p=page):
    p.js(f"R.node('{uid}').scrollIntoView({{block: 'nearest'}}); 1")
    p.until(f"!!(R.node('{uid}') && R.node('{uid}').querySelector({json.dumps(what)}))", f"{uid} is filled")


def mark(code, p=page):
    """Clicks what this expression finds."""
    p.js(f"document.querySelectorAll('#hit').forEach(n => n.removeAttribute('id')); (() => {{ const n = {code}; if (!n) throw new Error('nothing to click'); n.id = 'hit'; n.scrollIntoView({{block: 'nearest'}}); return 1; }})()")
    p.click("#hit")
    p.js("(document.getElementById('hit') || document.body).removeAttribute('id'); 1")


def row(uid, p=page):
    """The first name in sight well inside a table."""
    return f"[...R.tv('{uid}').querySelectorAll('td.click')].find(t => t.getBoundingClientRect().top > R.tv('{uid}').getBoundingClientRect().top + 90)"


def menu(code, has, p=page):
    """Opens the menu of what this expression finds. A card that is still filling moves under the pointer: then once more."""
    there = f"[...document.querySelectorAll('#pop-root [role=menuitem]')].some(b => {has}.test(b.textContent))"
    for _ in range(20):
        mark(code, p)
        if p.js(there):
            return
        time.sleep(0.1)
    raise AssertionError("never: a menu with " + has)


def is_at(want, what, p=page):
    p.until(f"R.at() === {json.dumps(want)}", f"{what}: {want}, not {at(p)}")
    said(p)


def back(want, what, how="browser"):
    if how == "browser":
        page.js("history.back(); 1")
    else:
        page.click("#session-back")
    is_at(want, what)


def table(uid, p=page):
    return p.js(f"R.table('{uid}')")


def same(before, uid, what):
    page.until(f"!!R.node('{uid}') && !!R.node('{uid}').querySelector('tr.came')", f"{what}: the row is marked")
    now = table(uid)
    check(all(now[k] == before[k] for k in ("sort", "filter", "first")) and abs(now["top"] - before["top"]) <= 1 and now["row"] == before["left"] and now["focus"], f"{what}: {before} and then {now}")


def leave(uid, p=page):
    before = table(uid, p)
    before["left"] = p.js(f"{row(uid)}.parentNode.cells[0].textContent")
    mark(row(uid), p)
    return before


def reload(p=page):
    p.until("/^(Saved)?$/.test(document.getElementById('save-status').textContent)", f"the work is saved, not {p.js('document.getElementById(`save-status`).innerText')}")        # else the browser asks first
    p.js("setTimeout(() => location.reload(), 0); 1")
    p.until("!window.R", "the page is new")
    ready(p)


def types(address, p=page):
    """An address put into the bar of this window by hand."""
    p.js(f"location.hash = {json.dumps(address)}; 1")


try:
    ready(page)
    check(said()[:2] == ["/#/markets/overview", "Overview · Markets Summary · Libre Terminal"], f"the first page has an address and a name: {said()}")
    entries = page.js("history.length")

    # ---- 1: a sorted table, scrolled: out by a row, back with the browser
    go("d:markets", "equities")
    is_at("d:markets equities ^GSPC", "a tab")
    check(page.js("history.length") == entries + 1, "one step is one entry of the browser")
    filled("equities-0")
    mark("[...R.node('equities-0').querySelectorAll('th')].find(h => /Last/.test(h.textContent))")
    page.js("R.tv('equities-0').scrollTop = 900; 1")
    was = leave("equities-0")
    page.until("R.at().startsWith('d:markets chart ')", "the row opened its chart")
    out = said()
    check("?Symbol=" in out[0] and out[1].endswith("· Chart · Markets Summary · Libre Terminal"), f"the address and the name say the company: {out}")
    check(page.js("document.activeElement.matches('.tab.active .tab-go')"), "after a jump the keyboard is on the open tab")
    ring = "(() => { const o = n => getComputedStyle(document.querySelector(n)).outlineStyle; return [o('.tab.active'), o('.tab.active .tab-go')]; })()"
    page.js("T.appearance.choose('glass', false); 1")
    check(page.js(ring) == ["none", "none"], f"with the mouse no ring is drawn there: {page.js(ring)}")
    page.press("ArrowRight")
    check(page.js(ring) == ["solid", "none"], f"the next key shows it, around the whole tab: {page.js(ring)}")
    page.js("T.appearance.choose('', false); 1")
    back("d:markets equities ^GSPC", "1: back from a row")
    same(was, "equities-0", "1: sorted and scrolled")

    # ---- 2: the same with a filter, by the button, and a reload in the middle
    go("d:eq-screen", "screener-movers")
    filled("screener-movers-0")
    page.js("R.node('screener-movers-0').querySelector('.w-filter').id = 'flt'; 1")
    page.click("#flt")
    page.type("Company 1")
    page.until("/253 of 300/.test(R.node('screener-movers-0').textContent)", "the table is filtered")
    mark("[...R.node('screener-movers-0').querySelectorAll('th')].find(h => /Volume/.test(h.textContent))")
    page.js("R.tv('screener-movers-0').scrollTop = 500; 1")
    was = leave("screener-movers-0")
    page.until("!R.at().startsWith('d:eq-screen')", "the row opened its company")
    there = at()
    reload()
    is_at(there, "2: a reload stays")
    back("d:eq-screen screener-movers ", "2: back after the reload", "button")
    same(was, "screener-movers-0", "2: sorted and filtered, after a reload")
    page.js("history.forward(); 1")
    is_at(there, "2: and forward")
    page.js("document.getElementById('session-back').click(); T.openDashboard('d:energy'); 1")
    page.until("location.hash === '#/energy/overview'", "a step made while the browser is still going back")
    back("d:eq-screen screener-movers ", "2: and back from it")

    # ---- 3: a passage of an earnings call
    go("d:eq-company", "estimates", {"Symbol": "AAPL"})
    filled("estimates-4", ".tr-find")
    mark("R.node('estimates-4').querySelector('.tr-find')")
    page.type("margin")
    page.until("/^1 of/.test(R.node('estimates-4').querySelector('.tr-count').textContent)", "the word is found")
    for _ in range(3):
        page.press("Enter")
    passage = "(() => { const n = R.node('estimates-4'), l = n && n.querySelector('.tr-list'); return l ? [n.querySelector('.tr-count').textContent, Math.round(l.scrollTop), n.querySelector('.tr-find').value, Math.round(document.getElementById('canvas-wrap').scrollTop)] : null; })()"
    was = page.js(passage)
    page.click("#goto")
    page.type("MSFT")
    page.until("/MSFT/.test((document.querySelector('.goto-list .hl') || {}).textContent)", "the search answers")
    page.press("Enter")
    is_at("d:eq-company estimates MSFT,", "3: another company by the search box")
    back("d:eq-company estimates AAPL,", "3: back to the call")
    page.until(passage, "the call is there")
    page.until(f"JSON.stringify({passage}) === {json.dumps(json.dumps(was, separators=(',', ':')))}", f"3: the same passage {was}, not {page.js(passage)}")
    check(was[0].startswith("4 of") and was[1] > 1000, f"3: a passage of an earnings call: {was}")

    # ---- 4: a story in the news, opened, scrolled to
    go("d:news", "company", {"Symbol": "KO"})
    filled("company-1", ".news-open")
    page.js("R.node('company-1').querySelectorAll('.news-open')[12].scrollIntoView({block: 'center'}); 1")
    mark("R.node('company-1').querySelectorAll('.news-open')[12]")
    story = "(() => { const n = R.node('company-1'), s = n && n.querySelector('.news'); return s ? [Math.round(s.scrollTop), [...n.querySelectorAll('.news-open')].findIndex(b => b.getAttribute('aria-expanded') === 'true')] : null; })()"
    was = page.js(story)
    menu("R.node('company-1').querySelectorAll('.news-item')[12].querySelector('.news-co')", "/^Open /")
    mark("[...document.querySelectorAll('#pop-root [role=menuitem]')].find(b => /^Open /.test(b.textContent))")
    page.until("!R.at().startsWith('d:news')", "the story's company opened")
    back("d:news company KO", "4: back to the news")
    page.until(f"JSON.stringify({story}) === {json.dumps(json.dumps(was, separators=(',', ':')))}", f"4: the same story {was}, not {page.js(story)}")
    check(was[1] == 12, f"4: the story of the news is still open: {was}")

    # ---- 5: a country, 6: a tab by the keyboard, 7: the list on the left
    go("d:macro-country", "country-monitor", {"Country": "japan"})
    check(said()[0] == "/#/macro-country/country-monitor?Country=japan", f"5: a country has an address: {said()}")
    page.js("document.querySelectorAll('.tab .tab-go')[1].focus(); 1")
    page.press("Enter")
    is_at("d:macro-country snapshot japan", "6: a tab by the keyboard")
    mark("[...document.querySelectorAll('.dash-item')].find(b => /^Energy/.test(b.textContent))")
    page.until("R.at().startsWith('d:energy')", "7: a dashboard of the list")
    back("d:macro-country snapshot japan", "7: back from the list")
    back("d:macro-country country-monitor japan", "6: back to the first tab", "button")
    back("d:news company KO", "5: back from the country")

    # ---- 8: a tab the reader hid meanwhile, 9: a dashboard that no longer exists
    go("d:energy", "oil")
    go("d:markets", "chart")
    page.js("T.S.state.dashboards['user:falcon'] = {id: 'user:falcon', name: 'Merger Falcon', source: 'user', tabs: [{id: 'falcontab', name: 'Falcon tab', items: []}], groups: [{name: 'Falcon list', paramName: 'symbol', value: 'ZZTOP'}]}; 1")
    go("user:falcon")
    own = said()
    check(own[:2] == ["/#/own", "Libre Terminal"], f"a dashboard of one's own is in no address and no title: {own}")
    go("d:rates", "global")
    page.js("delete T.S.state.dashboards['user:falcon']; T.S.state.dashboards['d:markets'] = {id: 'd:markets', mode: 'overrides', tabs: [], hiddenTabs: ['chart']}; 1")
    check(page.js("T.S.generated.find(d => d.id === 'd:markets').tabs.length") > 3, "the shipped page is as it came")
    page.js("history.back(); 1")
    page.until("R.at().startsWith('d:energy oil')", f"8 and 9: past what is gone, to the place before, not {at()}")
    check(page.js("/was removed since/.test(document.body.textContent)"), "8 and 9: and it is said")
    page.until("JSON.parse(JSON.stringify(history.state)).n === T.where.pages().n && location.hash === '#/energy/oil'", "the browser stands on the same step")
    types("#/markets/chart?Symbol=NVDA")
    page.until("!T.S.cur", "8: a hidden tab by its address")
    check(page.js("document.getElementById('empty').innerText").startswith("You removed this page"), "8: says that the reader hid it, and opens nothing else")
    mark("[...document.querySelectorAll('#empty button')].find(b => b.textContent === 'Put it back')")
    is_at("d:markets chart ^GSPC", "8: put back by the reader")

    # ---- 10: something lies over the page: Back takes that away first
    page.press("k", 2)
    page.until("!!document.querySelector('.modal')", "a dialog is open")
    n = page.js("T.where.pages().n")
    page.js("history.back(); 1")
    page.until("!document.querySelector('.modal')", "10: Back closes the dialog")
    page.until(f"history.state.n === {n}", "10: and the page stays where it was")
    is_at("d:markets chart ^GSPC", "10: the page behind")

    # ---- addresses: wrong, tampered, older
    kept = page.js("T.serializeState()")
    for address, words in {
        "#/nowhere/at-all": "no page called “nowhere”", "#/eq-company/financialz": "Company has no page called “financialz”", "#/eq-company/financials?Symbol=%3Cimg%20src=x%3E": "which is none",
        "#/eq-company/financials?Symbol=AAPL&Symbol=KO": "twice", "#/eq-company/financials?note=hello": "does not know", "#/macro-country/snapshot?Country=atlantis": "which is none",
        "#/markets/equities?card=x_nothing": "not on this page", "#/%E0%A4%A": "not one of this terminal", "#javascript:alert(1)": "not one of this terminal", "#/own": "never says which one", "#d:nowhere": "no page called “nowhere”",
    }.items():
        types(address)
        page.until(f"!T.S.cur && document.getElementById('empty').innerText.includes({json.dumps(words)})", f"{address} says: {words}; it says {page.js('document.getElementById(`empty`).innerText')} at {at()}")
        check(page.js("document.title === 'Libre Terminal' && !document.querySelector('#empty img') && document.activeElement.closest('#empty') !== null"), f"{address}: no other page, no name, the keyboard on the way out")
    check(page.js("T.serializeState()") == kept, "no wrong address changed saved work")
    if PICTURES:
        page.picture(PICTURES + "/unknown.png")
    # every button of the bar and every key still answers where there is no page
    for button in ("btn-add", "btn-refresh", "btn-more", "btn-keys", "btn-help"):
        page.click("#" + button)
        page.press("Escape")
        page.press("Escape")
    page.js("document.activeElement.blur(); 1")
    for key in "[]?rk":
        page.press(key)
        page.press("Escape")
    page.js("T.lists.changed(); T.saveState(); 1")
    page.press("[", 1)
    check(page.js("!T.S.cur && !!T.S.view"), "a page that says there is none stays until the reader goes on")
    page.until("document.getElementById('save-status').textContent === 'Saved'", "the work is saved")
    kept = page.js("T.serializeState()")
    for address, want in {"#/eq-company/financials?Symbol=NVDA": "d:eq-company financials NVDA,", "#d:rates/global": "d:rates global", "#/energy": "d:energy", "#/markets/chart?Symbol=nvda": "d:markets chart NVDA",
                          "#/eq-company/overview?Symbol=BRK-B": "d:eq-company overview BRK-B,"}.items():
        types(address)
        page.until(f"R.at().startsWith({json.dumps(want)})", f"{address} opens {want}, not {at()}")
        check(page.js("T.serializeState()") == kept, f"{address} only shows: saved work is as it was")
    back("d:markets chart NVDA", "back from an address typed by hand")
    page.call("Page.navigate", url=URL + "?goto=AAPL%20FA")
    time.sleep(0.2)
    ready(page)
    page.until("R.at() === 'd:eq-company financials AAPL,'", f"a link of 1.9 opens its page, not {at()}")
    check(said()[0] == "/#/eq-company/financials?Symbol=AAPL", f"and gets an address of today: {said()}")

    back("d:markets chart NVDA", "back from a link opened over the page")
    page.js("history.forward(); 1")
    page.until("!!window.T && !!T.S && T.S.booted && T.S.tabId === 'financials'", "and forward to it")
    ready(page)

    # ---- the company stays out of the address when the reader wants it so
    page.js("T.setAddressHistory(false); 1")
    page.until("location.hash === '#/eq-company/financials' && !/AAPL/.test(document.title)", "switched off, the address and the title name the page only")
    page.js("T.setAddressHistory(true); 1")
    page.until("location.hash === '#/eq-company/financials?Symbol=AAPL'", "and on again")

    # ---- the open tab is in sight, also in a small window
    go("d:eq-company", "filings-sec-data")
    in_sight = "(() => { const n = document.getElementById('tabs').getBoundingClientRect(), t = document.querySelector('.tab.active').getBoundingClientRect(); return t.left >= n.left - 1 && t.right <= n.right + 1; })()"
    for width in (1600, 700, 1100, 620):
        page.size(width, 900)
        page.until(in_sight, f"the open tab is in sight at {width} px")
    check(page.js(in_sight), "the open tab is in sight at four widths, the narrowest last")
    page.size(1600, 1000)

    # ---- a card in a window of its own; two windows on two companies
    go("d:eq-company", "estimates", {"Symbol": "AAPL"})
    filled("estimates-4", ".tr-list")
    page.js("R.node('estimates-4').querySelector('.tr-list').scrollTop = 2000; 1")
    known = page.windows()
    menu("R.node('estimates-4').querySelector('button[title^=\"More:\"]')", "/new window/")
    mark("[...document.querySelectorAll('#pop-root [role=menuitem]')].find(b => b.textContent === 'Open in a new window')")
    other = page.second(known)
    ready(other)
    other.until("!!R.node('estimates-4').querySelector('.tr-list') && Math.round(R.node('estimates-4').querySelector('.tr-list').scrollTop) === 2000", "the card is where it was, in its own window")
    check(other.js("T.S.cards.length === 1 && document.body.classList.contains('solo') && !document.getElementById('tabs').offsetHeight"), "one card and nothing around it")
    check(said(other)[0] == "/#/eq-company/estimates?Symbol=AAPL&card=x_earnings_transcript", f"it has an address of its own: {said(other)}")
    check(at() == "d:eq-company estimates AAPL," and page.js("R.node('estimates-4').querySelector('.tr-list').scrollTop") == 2000, "the first window stays as it is")
    layout = page.js("JSON.stringify(T.S.state.dashboards)")
    if PICTURES:
        other.picture(PICTURES + "/pop.png")
    other.click("#whole-page")
    other.until("T.S.cards.length > 3 && R.at() === 'd:eq-company estimates AAPL,'", "its whole page")
    go("d:eq-company", "estimates", {"Symbol": "SAP.DE"}, other)
    is_at("d:eq-company estimates SAP.DE,", "the second window takes another company", other)
    other.until("!T.S.saving && (T.S.state.groups['d:eq-company'] || {}).Symbol === 'SAP.DE'", "and keeps it")
    time.sleep(1.5)
    check(at() == "d:eq-company estimates AAPL,", f"the first window keeps its company: {at()}")
    go("d:energy", "oil")
    go("d:eq-company")
    check(at().endswith("AAPL,"), f"also after a way round: {at()}")
    reload()
    check(at().endswith("AAPL,"), f"and after a reload: {at()}")
    reload(other)
    check(at(other) == "d:eq-company estimates SAP.DE,", f"so does the second: {at(other)}")
    check(page.js("JSON.stringify(T.S.state.dashboards)") == layout and other.js("JSON.stringify(T.S.state.dashboards)") == layout, "no layout was touched")
    other.js("window.close(); 1") if False else other.call("Page.close")

    # ---- an address whose page is still to come: said, and opened by itself
    now.update(shown="bundled", dashboards=[d for d in BUILT["dashboards"] if d["id"] != "d:energy"])
    page.call("Page.navigate", url=URL + "?x#/energy/oil")
    page.until("!!window.T && !!T.S && T.S.booted && !window.R", "the page before its set of dashboards")
    page.js(HELP)
    check(page.js("document.getElementById('empty').innerText.startsWith('Not there yet') && !T.S.cur && location.hash === '#/energy/oil'"), f"a page that is still to come says so: {page.js('document.getElementById(`empty`).innerText')}")
    now.update(shown="built", dashboards=BUILT["dashboards"])
    is_at("d:energy oil ", "and opens by itself")
    go("d:eq-company", "estimates", {"Symbol": "AAPL"})

    # ---- a browser that refuses the second window
    page.js("window.open = () => null; T.popOut(); 1")
    check(page.js("/did not open a new window/.test(document.body.textContent) && sessionStorage.getItem('terminal.hand') === null") and at().endswith("AAPL,"), "a refused window is said, and the page stays")

    # ---- nothing private in an address, a title or the history
    page.js("T.S.state.dashboards['user:falcon'] = {id: 'user:falcon', name: 'Merger Falcon', source: 'user', tabs: [{id: 'falcontab', name: 'Falcon tab', items: []}], groups: [{name: 'Falcon list', paramName: 'symbol', value: 'ZZTOP'}]}; T.saveState(); 1")
    go("user:falcon")
    said()
    page.click("#goto")
    page.type("falcon note")
    said()
    page.press("Escape")
    go("d:markets", "overview")
    said()
    back("user:falcon falcontab ZZTOP", "back to a dashboard of one's own")
    reload()
    is_at("user:falcon falcontab ZZTOP", "a reload keeps it, though the address does not name it")
    broken = [e["params"]["exceptionDetails"].get("exception", {}).get("description", "")[:300] for e in page.events if e["method"] == "Runtime.exceptionThrown"]
    check(not broken, f"nothing broke in the page on the way: {broken}")
    entries = page.call("Page.getNavigationHistory")["entries"]
    texts = seen_addresses | {e["url"] for e in entries} | {e["title"] for e in entries} | {e["userTypedURL"] for e in entries}
    bad = [t for t in texts for s in SECRET + ["falcon"] if s.lower().replace(" ", "") in str(t).lower().replace("%20", "").replace("+", "").replace(" ", "")]
    check(len(entries) > 5 and not bad, f"{len(texts)} addresses, titles and entries of the history name nothing private: {bad}")
except BaseException:
    if PICTURES:
        page.picture(PICTURES + "/failed.png")
    raise
finally:
    page.close()
    srv.shutdown()
done("test_routes")
