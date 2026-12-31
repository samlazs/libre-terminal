"""Start, in the whole app with real keys and clicks: what a new installation opens with, each question with its figure, date and source, a question changed
or left while it is asked, an answer that does not come, the way on and back, the opening page, and one's own work for a returning reader.
`--pictures DIR` also keeps pictures."""
import json
import re
import sys
import time
from urllib.parse import parse_qs, urlparse

from _browser import find_browser
from _common import ROOT, check, done

if not find_browser():
    print("test_start_page: skipped: Microsoft Edge / Chrome not found")
    print("test_start_page: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import xwidgets  # noqa: E402
from _cdp import Page  # noqa: E402
from _routes import BUILT, HELP, asked, now, serve  # noqa: E402

PICTURES = sys.argv[sys.argv.index("--pictures") + 1] if "--pictures" in sys.argv else None
SHIPPED = {d["id"]: d for d in BUILT["dashboards"]}


def told(rows, *names, **more):
    return {"results": rows, "sources": [{"name": n, "detail": d, "url": "https://source.example/"} for n, d in names], "status": "ok", "notes": [], **more}


def quote(symbol, name, price, move, unit="", places=2):
    return {"symbol": symbol, "name": name, "price": price, "chg_pct": move, "low52": 50.0, "high52": 120.0, "as_of": "2026-12-29", "_fmt": {"price": {"decimalPlaces": places, "suffix": unit}}}


def board(path):
    if "commodities" in path:
        return 200, told([quote("CL=F", "WTI Crude", 78.49, -0.0056, " $/bbl"), quote("NG=F", "Natural Gas", 2.763, -0.1029, " $/MMBtu", 3)], ("Yahoo Finance", ""), delayed="Delayed prices")
    return 200, told([quote("^GSPC", "S&P 500", 7331.44, -0.0084), quote("^N225", "Nikkei 225", 61060.46, 0.005), quote("^HSI", "Hang Seng", None, None)], ("Yahoo Finance", ""), delayed="Delayed prices")


def financials(path):
    who = parse_qs(urlparse(path).query)["symbol"][0]
    if who == "SAP.DE":
        return 200, told([{"period_ending": "2025-12-31", "total_revenue": None, "operating_revenue": 36.8e9, "net_income": -1.2e9}], ("Yahoo Finance", ""), currency="EUR")
    return 200, told([{"period_ending": "2026-10-25", "is_ltm": True, "total_revenue": 361.8e9, "net_income": 226.3e9}, {"period_ending": "2026-01-25", "total_revenue": 215.9e9, "net_income": None}], ("SEC", ""), currency="USD")


def curve(path):
    paid = 2.77 if "japan" in path else 3.38
    rows = [("1.01Y", 1.01, 13.9), ("9.02Y", 9.02, 14.04)] if "brazil" in path else [("3M", 0.25, 1.0), ("2Y", 2.0, 3.07), ("10Y", 10.0, paid)]
    return 200, told([{"maturity": m, "maturity_years": y, "yield": v, "chg_1m": 4.0 if m == "10Y" else 0.0, "as_of": "2026-12-29", "source": "Bundesbank"} for m, y, v in rows], ("Bundesbank", ""))


MONITOR = told([{"key": "japan", "cpi_yoy": 0.0265, "cpi_m": "2026-11", "gdp_yoy": 0.011, "gdp_q": "2026 Q3", "gdp_series": "OECD QNA", "unemp": 0.024, "unemp_m": "2026-10", "unemp_series": "OECD (monthly)", "policy": None, "y10": 2.77,
                 "rates_as_of": "2026-12-25", "rates_basis": "Japan MoF (par)"}], ("IMF", "Consumer prices"), ("OECD", "Accounts"), notes=["Partial answer: no data from BIS daily policy rates just now"])
CALENDAR = told([{"date": "2001-01-01 08:30", "event": "Long ago", "country": "Japan", "importance": "High"}, {"date": "2999-01-02 08:30", "event": "Small one", "country": "Japan", "importance": "Low"},
                 {"date": "2999-01-02 09:00", "event": "Initial Jobless Claims", "country": "United States", "importance": "High", "consensus": "188K", "previous": "181K"},
                 {"date": "2999-01-05 08:00", "event": "German CPI", "country": "Germany", "importance": "High", "previous": "-0.5%"}], ("Investing.com", ""))
now["answers"].update({"/x/board": board, "/x/financials": financials, "/x/yield_curve_table": curve, "/x/country_monitor": MONITOR, "/x/econ_calendar": CALENDAR})
# question -> what stands in the answer: the figure, its day, who says so, another line
WANT = {"markets": ["-0.84%", "2026-12-29", "Yahoo Finance", "+0.50%"], "company": ["361.8B USD", "2026-10-25", "SEC", "62.5%"], "yield": ["3.38%", "2026-12-29", "Bundesbank", "4 bp more"],
        "commodities": ["78.49 $/bbl", "2026-12-29", "Yahoo Finance", "2.763 $/MMBtu"], "economy": ["2.7%", "2026-11", "IMF", "OECD"], "calendar": ["2999-01-02 09:00", "expected 188K", "Investing.com", "German CPI"]}

srv, URL = serve()
page = Page(URL, 1600, 1000)
panel = "document.querySelector('.st-panel').innerText"


def ready(p=page):
    p.until("!!(window.T && T.S && T.S.booted && !document.hidden)", "the page started")
    p.js(HELP)


def reload(url=None):
    page.until("/^(Saved)?$/.test(document.getElementById('save-status').textContent)", "the work is saved")
    page.js("setTimeout(() => location.reload(), 0); 1" if url is None else f"setTimeout(() => {{ history.replaceState(null, '', {json.dumps(url)}); sessionStorage.clear(); location.reload(); }}, 0); 1")
    page.until("!window.R", "the page is new")
    ready()


def job(name):
    page.click(f"[data-job={name}]")


def answered(what):
    page.until("!!document.querySelector('.st-panel .st-figure, .st-panel .st-none')", what)
    return page.js(panel)


def lines(text):
    return text.split("\n")


def place():
    return page.js("[location.hash, document.title, document.getElementById('dash-title').textContent]")


def jobs_asked():
    return [a for a in asked if a.partition("?")[0] in now["answers"]]


try:
    ready()
    # ---- a new installation
    check(place() == ["#/start", "Start · Libre Terminal", "Start"], f"a new installation opens Start: {place()}")
    check(not jobs_asked() and page.js("!document.querySelector('.st-figure')"), f"nothing is asked before a question is chosen: {jobs_asked()}")
    check("No key or account" in page.js(panel) and page.js("document.querySelectorAll('.st-job').length") == 6, "six questions, and what happens when one is chosen")
    check(page.js("[...document.querySelectorAll('#start button, #start input')].every(n => (n.getAttribute('aria-label') || n.innerText || n.closest('label').innerText).trim())")
          and page.js("[...document.querySelectorAll('#start h1, #start h2')].length") == 2, "everything on it has a name, and it has headings")
    if PICTURES:
        page.picture(PICTURES + "/start-new.png")

    # ---- each question leads to what it says
    jobs = page.js("(() => { const p = T.startPage({}); return p.jobs.map(j => ({ id: j.id, url: j.url(j.pick && j.pick.value), pick: j.pick || null, to: [j.open(j.pick && j.pick.value), j.next(j.pick && j.pick.value)] })); })()")
    own = {w["endpoint"].partition("?")[0].lstrip("/") for w in xwidgets.widgets().values() if w.get("endpoint")}
    check(all(j["url"].partition("?")[0].lstrip("/") in own for j in jobs), f"each asks one of the terminal's own views: {[j['url'] for j in jobs]}")
    lost = [t for j in jobs for t in j["to"] if t[2] not in [x["id"] for x in SHIPPED[t[1]]["tabs"]] or len(t) > 3 and not set(t[3]) <= {g["name"] for g in SHIPPED[t[1]]["groups"]}]
    check(not lost, f"each way on is a page there is: {lost}")
    known = {j["id"]: {o["value"] for g in SHIPPED[j["pick"]["country"]]["groups"] if g["paramName"] == "country" for o in g["options"]} for j in jobs if j["pick"] and j["pick"].get("country")}
    check(all({j["pick"]["value"], *(j["pick"].get("only") or [])} <= known[j["id"]] for j in jobs if j["id"] in known), "each country on offer is one the page behind it has")
    # the same for every other jump written out in the page
    jumps = [(f.name, *m) for f in sorted((ROOT / "terminal/static").glob("*.js")) for m in re.findall(r'dash: "(d:[a-z-]+)", tab: "([a-z-]+)"', f.read_text(encoding="utf-8"))]
    lost = [j for j in jumps if j[1] in SHIPPED and j[2] not in [t["id"] for t in SHIPPED[j[1]]["tabs"]]]
    check(len(jumps) > 3 and not lost, f"{len(jumps)} jumps name a tab there is: {lost}")

    # ---- the answers
    for name, want in WANT.items():
        before = len(jobs_asked())
        job(name)
        text = answered(name)
        check(all(w in text for w in want) and lines(page.js("document.querySelector('.st-figure').innerText"))[0] == want[0], f"{name}: {want} in {text}")
        check(len(jobs_asked()) == before + 1 and page.js(f"document.querySelector('[data-job={name}]').getAttribute('aria-pressed')") == "true" and page.js("document.querySelectorAll('.st-job[aria-pressed=true]').length") == 1,
              f"{name}: one request, and the question is marked")
    check("Long ago" not in text and "Small one" not in text, "the calendar begins now, with the figures that matter")
    job("markets")
    check("Hang Seng" not in answered("markets"), "a row without a price is left out")
    job("commodities")
    check("1 day" not in answered("commodities"), "no move of a day for futures, where a new month looks like one")
    job("economy")
    text = answered("economy")
    check(re.search(r"Central bank rate\s+–\s+no answer just now", text) and "Partial answer" in text, f"what did not come is said: {text}")
    if PICTURES:
        page.picture(PICTURES + "/start-answer.png")

    # ---- another company, another country
    job("company")
    answered("company")
    page.click(".st-panel input")
    page.type("SAP.DE")
    page.until("!!document.querySelector('#pop-root [role=option]')", "companies to pick from")
    page.press("Enter")
    page.until("/36.8B EUR/.test(document.querySelector('.st-panel').innerText)", "the other company")
    text = page.js(panel)
    check("in the fiscal year to 2025-12-31" in text and "lost 1.2B" in text and "Yahoo Finance" in text, f"a company without a sales total, with a loss, in its own currency: {text}")
    page.click(".st-panel input")
    page.type("no such thing at all")
    page.press("Escape")
    page.press("Escape")
    check(page.js("document.querySelector('.st-panel input').value") == "SAP.DE", "words that are no company change nothing")
    now["answers"]["/x/country_monitor"] = told([{"key": "euro_area", "hicp_yoy": 0.037, "hicp_m": "2026-11", "hicp_series": "Eurostat prc_hicp_minr: EA21"}], ("Eurostat", "prices"))
    job("economy")
    answered("economy")
    page.click(".st-panel .dd-btn")
    page.type("Euro area")
    page.press("Enter")
    page.until("/3.7%/.test(document.querySelector('.st-panel').innerText)", "the euro area")
    text = page.js(panel)
    check("2026-11 · Eurostat" in text and re.search(r"Unemployment\s+–\s+none here", text), f"it has the harmonised index alone, and what is not there is said: {text}")
    now["answers"]["/x/country_monitor"] = MONITOR
    page.click(".st-panel .dd-btn")
    page.type("Japan")
    page.press("Enter")
    page.until("/2.7%/.test(document.querySelector('.st-panel').innerText)", "Japan again")
    job("yield")
    answered("yield")
    page.click(".st-panel .dd-btn")
    page.type("Japan")
    page.press("Enter")
    page.until("/2.77%/.test(document.querySelector('.st-panel').innerText)", "the other country")
    check("Japan pays, for 10 years" in page.js(panel), "the answer names the country")
    page.click(".st-panel .dd-btn")
    page.type("Brazil")
    page.press("Enter")
    page.until("/14.04%/.test(document.querySelector('.st-panel').innerText)", "a country without the usual maturities")
    check("Brazil pays, for 9.0 years" in page.js(panel), "the nearest one it has, by its own length")
    page.js("document.activeElement.blur(); 1")

    # ---- the keyboard alone
    page.js("document.querySelector('.st-job').focus(); 1")
    page.press("ArrowDown", times=2)
    check(page.js("document.activeElement.dataset.job") == "yield", "arrows go through the questions")
    page.press("ArrowUp")
    page.js("document.activeElement.click(); 1")
    answered("company by the keyboard")
    check(page.js("document.activeElement.dataset.job") == "company" and page.js("!!document.querySelector('.st-panel [role=status]')"), "the keyboard stays on the question, and the answer is announced")

    # ---- the way on, and back to the answer
    page.js("[...document.querySelectorAll('.st-ways .btn')][0].click(); 1")
    page.until("R.at() === 'd:eq-company financials SAP.DE,'", f"the page behind it: {page.js('R.at()')}")
    check(page.js("document.getElementById('session-back').textContent") == "Back to Start" and not page.js("document.getElementById('start')"), f"the page opens with the company, and Back names Start: {page.js('document.getElementById(`session-back`).textContent')}")
    page.js("history.back(); 1")
    page.until("!!document.getElementById('start') && /36.8B EUR/.test(document.querySelector('.st-panel').innerText)", "back at the answer")
    check(place()[:2] == ["#/start", "Start · Libre Terminal"] and page.js("history.length") < 8, f"the address and the name say Start and nothing else: {place()}")
    check(page.js("document.activeElement.dataset.job") == "company", "the keyboard is on the question again")
    reload()
    page.until("!!document.getElementById('start') && /36.8B EUR/.test(document.querySelector('.st-panel').innerText)", "a reload keeps the question")
    check(place()[0] == "#/start", "and the address")

    # ---- slow, refused, none
    def slow(path):
        time.sleep(1.5)
        return 200, MONITOR
    now["answers"]["/x/country_monitor"] = slow
    job("economy")
    page.until("/Asking/.test(document.querySelector('.st-wait').innerText)", "it says that it asks")
    job("markets")
    answered("markets")
    time.sleep(1.8)
    check("S&P 500" in page.js(panel) and "Japan" not in page.js(panel), "an answer that comes after another choice changes nothing")
    now["answers"]["/x/country_monitor"] = lambda path: (502, {"error": {"kind": "upstream", "message": "The IMF did not answer."}, "detail": "The IMF did not answer.", "sources": []})
    job("economy")
    check("The IMF did not answer." in answered("refused") and page.js("!document.querySelector('.st-figure')"), "a refusal is said in its own words, without a figure")
    now["answers"]["/x/country_monitor"] = MONITOR
    page.js("[...document.querySelectorAll('.st-ways .btn')].find(b => b.innerText === 'Ask again').click(); 1")
    page.until("/2.7%/.test(document.querySelector('.st-panel').innerText)", "asked again")
    now["answers"]["/x/econ_calendar"] = told([], ("Investing.com", ""), as_of_na="Nothing is planned")
    job("calendar")
    check("Nothing is planned" in answered("none"), "no figure, and why")
    job("calendar")
    check("Ask one of these" in page.js(panel) or "Where you were" in page.js(panel), "pressed again, the question closes")

    # ---- a returning reader
    page.js("T.openDashboard('d:rates', 'by-country', false, {Country: 'france'}); T.openSecurity('KO'); T.S.state.dashboards['user:falcon'] = {id: 'user:falcon', name: 'Merger Falcon', source: 'user', tabs: [{id: 'main', name: 'Main', items: []}], groups: []}; T.saveState(); 1")
    page.until("document.getElementById('save-status').textContent === 'Saved'", "saved")
    reload("/")
    check(place()[0] == "#/eq-company/overview?Symbol=KO" and not page.js("document.getElementById('start')"), f"who has work here opens where they left off: {place()}")
    asked.clear()
    page.click("#dash-list .dash-item")
    page.until("!!document.getElementById('start')", "Start from the list on the left")
    text = page.js(panel)
    check("Company › Overview · KO" in text and "Merger Falcon" in text and "KO" in text and "My watchlist" not in text, f"one's own work, and no list that is not one's own: {text}")
    check(not jobs_asked() and "falcon" not in " ".join(place()).lower(), "nothing is asked for it, and nothing of it is in the address")
    if PICTURES:
        page.picture(PICTURES + "/start-returning.png")
    page.js("document.querySelector('.st-last').click(); 1")
    page.until("R.at().startsWith('d:eq-company overview KO')", "one step to where they were")

    # ---- "Saved" only when something was
    page.until("document.getElementById('save-status').textContent === ''", f"going there and back saved nothing: {page.js('document.getElementById(`save-status`).textContent')}")
    page.js("location.hash = '#/nowhere'; 1")
    page.until("!T.S.cur", "a wrong address")
    time.sleep(0.3)
    check(page.js("document.getElementById('save-status').textContent") == "", "and neither did a wrong address")

    # ---- a link to Start only shows it
    before = page.js("JSON.stringify(T.S.state)")
    reload("/#/start")
    check(page.js("!!document.getElementById('start')") and page.js("JSON.stringify(T.S.state)") == before, "a link shows Start and changes nothing that is saved")
    reload("/")
    check(place()[0].startswith("#/eq-company/overview"), "the last page is still the last page")

    # ---- the opening page
    def opening(says):
        page.js("T.settings.open('data'); 1")
        page.until("!!document.querySelector('.modal [aria-label=\"The terminal opens with\"]')", "the setting")
        for _ in range(100):                                     # the pane is still filling and moves the row under the pointer: then once more
            page.click(".modal [aria-label=\"The terminal opens with\"]")
            if page.js("!!document.querySelector('.pop-list .opt')"):
                break
            time.sleep(0.1)
        names = page.js("[...document.querySelectorAll('.pop-list .opt')].map(o => o.innerText.trim())")
        page.type(says)
        if PICTURES:
            page.picture(PICTURES + "/start-setting.png")
        page.press("Enter")
        page.press("Escape")
        page.until("document.getElementById('save-status').textContent === 'Saved'", "the choice is saved")
        return names

    names = opening("Always Company › Overview")
    check(names == ["Where I left off", "Start", "Always Company › Overview"], f"three ways to begin: {names}")
    page.js("T.openDashboard('d:markets', 'equities'); 1")
    reload("/")
    check(place()[0].startswith("#/eq-company/overview"), f"always this page: {place()}")
    opening("Start")
    reload("/")
    check(place()[0] == "#/start" and page.js("document.querySelector('.st-always input').checked"), "always Start, and the tick there says so")
    page.click(".st-always input")
    page.until("document.getElementById('save-status').textContent === 'Saved' && T.S.state.ui.open === 'last'", "the tick is the same setting")
    page.js("T.openDashboard('d:markets', 'equities'); 1")
    reload("/")
    check(place()[0] == "#/markets/equities", f"where the reader left off again: {place()}")

    # ---- a card with a window of its own has no jumps that say no place
    page.js("T.openDashboard('d:eq-company', 'overview', false, {Symbol: 'KO'}); 1")
    page.until("T.S.cards.length > 0", "cards")
    before = page.windows()
    page.call("Runtime.evaluate", expression="T.popOut(T.S.cards[0].item.uid)", userGesture=True)
    other = page.second(before)
    ready(other)
    check(other.js("!!document.getElementById('whole-page') && !document.querySelector('.jumps')"), "the bar of one card names its page and nothing else")
    other.call("Page.close")

    # ---- the service is still starting
    now["v5"] = False
    now["answers"]["/x/board"] = lambda path: board(path) if now["v5"] else (503, {"error": {"kind": "unavailable", "message": "starting"}, "detail": "starting", "sources": []})
    reload("/#/start")
    page.until("T.starting() !== ''", "the service is starting")
    job("markets")
    check("still starting" in answered("waits"), "it says why there is no answer yet")
    now["v5"] = True
    page.until("/-0.84%/.test(document.querySelector('.st-panel').innerText)", "the answer comes by itself", 40)

    # ---- a small window
    page.size(1024, 768)
    job("company")
    answered("company")
    check(page.js("document.getElementById('canvas-wrap').scrollWidth <= document.getElementById('canvas-wrap').clientWidth"), "nothing is cut off at 1024 x 768")
    broken = [e["params"]["exceptionDetails"].get("exception", {}).get("description", "")[:300] for e in page.events if e["method"] == "Runtime.exceptionThrown"]
    check(not broken, f"nothing broke in the page on the way: {broken}")
except BaseException:
    if PICTURES:
        page.picture(PICTURES + "/failed.png")
    raise
finally:
    page.close()
    srv.shutdown()
done("test_start_page")
