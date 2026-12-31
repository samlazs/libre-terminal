"""From a card without its key to its figures, in a real page with real keys: the terminal's own key files (in a scratch home), a stand-in
provider that says works, refused, limited or nothing, and a data service that takes keys in only when it restarts. Then Settings as one
place, the shortcut keys as listed, and the report of a wrong number, which sends nothing. No provider is ever asked."""
import contextlib
import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import _cdp  # noqa: F401  (keeps the real home for the browser, before it moves below)
from _browser import find_browser
from _common import TMP_LOCAL, browser_server, check, done

if not find_browser():
    print("test_settings: skipped: Microsoft Edge / Chrome not found")
    print("test_settings: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

SCRATCH_HOME = Path(tempfile.mkdtemp(prefix="home-", dir=TMP_LOCAL))
os.environ["USERPROFILE"] = os.environ["HOME"] = str(SCRATCH_HOME)   # Path.home() -> scratch, never the owner's home
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "127.0.0.1"
os.environ["TERMINAL_WITH_V4"] = "0"
for _k in [k for k in os.environ if k.upper().endswith(("API_KEY", "_TOKEN"))]:
    del os.environ[_k]

import keys_api  # noqa: E402
import local_paths  # noqa: E402
import server  # noqa: E402
import xwidgets  # noqa: E402
from _cdp import CTRL, Page  # noqa: E402
from _search import cards, layouts  # noqa: E402

check(Path.home().resolve() == SCRATCH_HOME.resolve(), "home is the scratch folder")
local_paths.ensure()
ENV = local_paths.KEYS_FILE
check(ENV.resolve().is_relative_to(TMP_LOCAL.resolve()), "the key file is a scratch file")
GOOD, WRONG, NEXT = (t.ljust(40, "z") for t in ("goodMADEUPkey01", "wrongMADEUPkey02", "nextMADEUPkey03"))
said = []                                                  # everything the server answered, printed or logged


# ---- the provider: what it says to a key is set per case
class Provider(BaseHTTPRequestHandler):
    plan, asked = "works", []

    def do_GET(self):
        Provider.asked.append(self.path + self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode())
        code, out = {"works": (200, {"response": {"routes": []}, "categories": [{"id": 0}], "status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": []}}), "refused": (403, {"error": {"code": "API_KEY_INVALID", "message": "no"}}),
                     "limited": (429, {"error": {"code": "OVER_RATE_LIMIT", "message": "slow"}}), "unreachable": (500, {})}[Provider.plan]
        body = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_POST = do_GET

    def log_message(self, *a):
        """Quiet."""


provider = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
threading.Thread(target=provider.serve_forever, daemon=True).start()
for name, url in list(keys_api.TEST_URLS.items()):
    keys_api.TEST_URLS[name] = re.sub(r"^https://[^/]+", f"http://127.0.0.1:{provider.server_port}", url)

# ---- the data service: the keys it knows are those that were in the file when it last started
listening = socket.create_server(("127.0.0.1", 0))
service = {"knows": set(), "seq": 0, "busy": False, "hold": threading.Event(), "fails": False, "late": 0}
service["hold"].set()


def starts(ago=0):
    p = local_paths.RUN_DIR / "v5.json"
    p.write_text(json.dumps({"supervisor": 1, "child": os.getpid(), "port": listening.getsockname()[1], "start": os.urandom(4).hex()}), encoding="utf-8")
    os.utime(p, (time.time() - ago, time.time() - ago))
    env = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    service["knows"] = {m.group(1).lower() for m in re.finditer(r"(?m)^(\w+)=\S+", env)}


def restart():
    service["hold"].wait(30)
    time.sleep(0.3)
    if service["late"]:                       # the restart is over a moment before the service is seen to run
        service["busy"] = False
        time.sleep(service["late"])
    if not service["fails"]:
        starts()
    service["busy"] = False


starts(60)
BUILT = layouts(set())
V5 = {k: {**d, "type": "table", "endpoint": "v5/" + k, "gridData": {"w": 20, "h": 12}} for k, d in cards().items()}
OWN = xwidgets.widgets()
asked, posted, state = [], [], {"n": 0}


class Handler(server.Handler):
    def _json(self, code, obj, headers=None, **more):
        said.append(json.dumps(obj))
        return super()._json(code, obj, headers, **more) if headers is not None else super()._json(code, obj, **more)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        asked.append(self.path)
        if path == "/api/config":
            return self._json(200, {"product": "Libre Terminal", "version": "2.0.0", "budgets": server.contract.client_budgets(),
                                    "backends": [{"id": "v5", "name": "Main data service", "url": f"http://127.0.0.1:{self.server.server_port}/v5"}, {"id": "x", "name": "Terminal views", "url": ""}]})
        if path == "/api/services":
            return self._json(200, {"v5": {"state": "running", "reachable": not service["busy"], "starting": False}, "dashboards": {"shown": "built"},
                                    "restart": {"seq": service["seq"], "restarting": service["busy"], "last_ok": None if service["busy"] or not service["seq"] else not service["fails"], "error": ""}})
        if path in ("/widgets.json", "/v5/widgets.json"):
            return self._json(200, V5 if path.startswith("/v5") else OWN)
        if path == "/api/dashboards":
            return self._json(200, {"dashboards": BUILT["dashboards"], "sections": BUILT["sections"], "layoutRev": "test"}, {"X-Dashboards": "built"})
        if path == "/v5/":
            return self._json(200, {})
        if path == "/x/macro_chart" and re.search(r"preset=(crude|natgas)_\w+_seasonal", self.path):
            if "eia_api_key" not in service["knows"]:
                return self._json(502, {"error": {"kind": "upstream", "message": "Missing credential 'eia_api_key'. Add the free EIA key.", "retryable": True}, "user_message": True})
            return self._json(200, {"data": [{"x": ["2026-12-18"], "y": [412.5]}], "layout": {}, "results": [{"date": "2026-12-18", "stocks": 412.5}], "as_of": "2026-12-18", "sources": [{"name": "U.S. EIA"}]})
        if path.startswith("/x/"):
            return self._json(200, {"results": [], "empty": "Nothing in this test."})
        if path.startswith("/v5/"):
            need = "fred_api_key" if "_fred_" in path else "bls_api_key" if "_bls_" in path else "eia_api_key"
            return self._json(200, {"results": [{"title": "GDP", "value": 1}]}) if need in service["knows"] else self._json(400, {"detail": f"Missing credential '{need}'. Check the site to get it."})
        return super().do_GET()

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        posted.append(path)
        if path == "/api/services/restart":
            service.update(seq=service["seq"] + 1, busy=True)
            threading.Thread(target=restart, daemon=True).start()
            return self._json(202, {"ok": True, "restart_seq": service["seq"]})
        return super().do_POST()


HELP = r"""
window.L = {
  card(uid) { return T.S.cards.find(c => c.item.uid === uid); },
  body(uid) { const c = L.card(uid); return c ? c.node.querySelector(".w-body").innerText.replace(/\s+/g, " ").trim() : ""; },
  button(text, within) { return [...(within || document).querySelectorAll("button, a.help-link")].filter(b => b.getClientRects().length && b.textContent.trim() === text).at(-1) || null; },
  has(text) { return !!L.button(text, L.top()); },
  top() { return [...document.querySelectorAll(".modal")].at(-1) || document; },
  text() { return L.top().innerText || ""; },
  msg() { return [...document.querySelectorAll(".key-row.open .key-msg")].map(n => n.textContent).join(" ").trim(); },
  row(name) { return document.querySelector(`.key-row[data-key="${name}"]`); },
  mark(node) { document.querySelectorAll("[data-t]").forEach(n => n.removeAttribute("data-t")); if (!node) return false; node.scrollIntoView({block: "nearest"}); node.setAttribute("data-t", ""); return true; },
  go(dash, tab) { document.querySelectorAll(".modal-bg").forEach(x => x.dispatchEvent(new MouseEvent("mousedown", {bubbles: true}))); T.openDashboard(dash, tab); return 1; }
};
1"""

srv = browser_server(server.ThreadingHTTPServer, Handler)
server.log = lambda *a: said.append(" ".join(map(str, a)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
page = Page(f"http://127.0.0.1:{srv.server_port}/", 1440, 1000)


def press(text, where="L.top()"):
    page.until(f"L.mark(L.button({json.dumps(text)}, {where}))", f"a button {text!r}")
    page.click("[data-t]")


def open_card(uid, text):
    page.until(f"L.body({json.dumps(uid)}).includes({json.dumps(text)})", f"{uid} says {text}: ")
    press(text, f"L.card({json.dumps(uid)}).node")


def paste(value):
    page.until("document.activeElement.matches('.key-row.open .key-input')", "the field has the cursor")
    page.clear()
    page.call("Input.insertText", text=value)


try:
    page.until("!!(window.T && T.S && T.S.booted)", "the page started")
    page.js("T.bootReady.then(() => 1)")
    page.js(HELP)

    # ---- the card says what it lacks, at once, without asking for figures and without a wheel that turns
    before = len(asked)
    page.js("L.go('d:energy', 'overview')")
    page.until("L.body('overview-5').includes('Needs the free EIA key.')", "the card names its key")
    check(page.js("L.body('overview-5')") == "Needs the free EIA key. Add the EIA key", f"in plain words, with one step ({page.js('L.body(`overview-5`)')})")
    check(page.js("!L.card('overview-5').node.querySelector('.spin')") and not [a for a in asked[before:] if "crude_stocks_seasonal" in a], "nothing turns, nothing was asked in vain")

    # ---- the way there: the right row is open, it names the card, the cursor is in its field
    open_card("overview-5", "Add the EIA key")
    page.until("document.activeElement.matches('.key-row.open .key-input')", "the field has the cursor")
    check(page.js("document.querySelector('.key-row.open').dataset.key") == "EIA_API_KEY" and page.js("document.querySelectorAll('.key-row.open').length") == 1, "the row of that key is open, and only that one")
    check(page.js("/For U.S. commercial crude stocks vs 5-year range on Energy › Overview\\./.test(L.text())"), "it names the card it is for")
    link = page.js("(a => [a.textContent, a.href, a.target, a.rel])(document.querySelector('.key-row.open a'))")
    check(link[0] == "Get the free key at eia.gov ↗" and link[1].startswith("https://www.eia.gov/") and link[2] == "_blank" and "noreferrer" in link[3], f"where to get it ({link})")
    check(page.js("(f => f.type === 'password' && f.value === '' && f.autocomplete === 'off' && f.getAttribute('aria-label') === 'EIA key')(document.activeElement)"), "a hidden, named, empty field")
    check(page.js("/EIA is asked whether the key works, then it is saved on this computer only/.test(L.text())"), "who gets the key is said before it is sent")
    page.press("Enter")
    check(page.js("L.msg()") == "Paste the key first." and "/api/keys" not in posted, "Enter without a key asks for one and sends nothing")

    # ---- refused, limited, unreachable: said in the row, nothing saved, the key stays in the field
    for plan, words in (("refused", "EIA does not accept this key"), ("limited", "too many requests, so this key is not confirmed"), ("unreachable", "no usable answer, so this key is not confirmed")):
        Provider.plan = plan
        paste(WRONG)
        page.press("Enter")
        page.until(f"L.msg().includes({json.dumps(words)})", f"{plan} is said")
        check(page.js("/It is not saved\\.$/.test(L.msg()) && L.has('Save it anyway') && document.querySelector('.key-row.open .key-input').value.length === 40"), f"{plan}: not saved, one may still insist, the key is still there")
        check(not ENV.exists() or WRONG not in ENV.read_text(encoding="utf-8"), f"{plan}: the key file is as it was")
        page.js("document.querySelector('.key-row.open .key-input').focus()")
        page.type("x")
        check(page.js("L.msg() === '' && !L.has('Save it anyway') && L.has('Save and show the card')"), f"{plan}: typing on takes the answer away")
    paste("short")
    asked_before = len(Provider.asked)
    page.press("Enter")
    page.until("/^Too short/.test(L.msg())", "a key cut off is noticed here")
    check(len(Provider.asked) == asked_before and "EIA_API_KEY" not in page.js("L.msg()"), "nobody was asked, and it is said in words for people")

    # ---- it works: saved, the service restarts, the reader is back at the card with its figures
    Provider.plan = "works"
    service["hold"].clear()
    page.js("document.getElementById('canvas-wrap').scrollTop = 0")
    paste(GOOD)
    page.press("Enter")
    page.until("/The data service is restarting/.test(L.text())", "the restart is said")
    check(f"EIA_API_KEY={GOOD}" in ENV.read_text(encoding="utf-8"), "the key is in the file of the terminal")
    check(page.js("!document.querySelector('.key-row.open') && [...document.querySelectorAll('.key-input')].every(i => !i.value)"), "and nowhere on the page any more")
    check(page.js("L.body('overview-5')") == "The data service is restarting. This card loads by itself when it is back.", f"the card says so too ({page.js('L.body(`overview-5`)')})")
    sent = len([a for a in asked if "crude_stocks_seasonal" in a])
    service["hold"].set()
    page.until("!document.querySelector('.modal')", "Settings closes when the card has what it needs")
    page.until("/2026-12-18/.test(L.card('overview-5').node.innerText) && !L.card('overview-5').node.querySelector('.msg')", "the figures are there")
    check(page.js("(r => r.top >= 0 && r.bottom <= innerHeight)(L.card('overview-5').node.getBoundingClientRect())") and page.js("L.card('overview-5').node.contains(document.activeElement)"), "the card is in view and has the cursor")
    check(len([a for a in asked if "crude_stocks_seasonal" in a]) == sent + 1, "it was asked once")
    check(page.js("T.S.cur.id + '/' + T.S.tabId") == "d:energy/overview" and page.js("!/Needs/.test(L.body('overview-6'))"), "on the same page, where the other card has its figures too")

    # ---- Later: saved, not in use; the list names exactly what waits; the card offers the restart
    page.js("L.go('d:explorers', 'fred-bls')")
    open_card("fred-bls-0", "Add the FRED key")
    paste(GOOD)
    press("Save, restart later")
    page.until("/FRED waits for a restart of the main data service\\./.test(L.text())", "what waits is named")
    check(page.js("/Saved, waits for a restart/.test(L.row('FRED_API_KEY').innerText) && !/waits/.test(L.row('EIA_API_KEY').innerText)"), "on its row too, and not on the others")
    check(page.js("!!document.querySelector('.modal')") and posted.count("/api/services/restart") == 1, "nothing restarted")
    press("Change", "L.row('EIA_API_KEY')")
    paste(NEXT)
    press("Save, restart later")
    page.until("/(EIA and FRED|FRED and EIA) wait for a restart/.test(L.text())", "two wait")
    press("Close", "document.querySelector('.modal-title').parentNode") if page.js("L.has('Close')") else page.press("Escape")
    page.until("!document.querySelector('.modal')", "closed")
    check(page.js("L.body('fred-bls-0')") == "The FRED key is saved. Restart now It is used after the data service restarts.", f"the card knows it ({page.js('L.body(`fred-bls-0`)')})")
    check(page.js("L.body('fred-bls-3')") == "Needs the free BLS key. Add the BLS key", "the one with another key still asks for its own")
    press("Restart now", "L.card('fred-bls-0').node")
    page.until("!/key|restart/i.test(L.body('fred-bls-0')) && !/restarting/.test(L.body('fred-bls-3'))", "after the restart it has its rows")
    check(page.js("L.body('fred-bls-3')") == "Needs the free BLS key. Add the BLS key" and page.js("T.keys.waits().length") == 0, "nothing waits any more")

    # ---- the reader goes on during the restart: nobody is pulled back
    service["hold"].clear()
    open_card("fred-bls-3", "Add the BLS key")
    paste(GOOD)
    page.press("Enter")
    page.until("/The data service is restarting/.test(L.text())", "the restart runs")
    page.press("Escape")
    page.js("L.go('d:energy', 'oil')")
    service["hold"].set()
    page.until("!T.S.restarting", "it ends")
    time.sleep(0.4)
    check(page.js("T.S.cur.id + '/' + T.S.tabId + !!document.querySelector('.modal')") == "d:energy/oilfalse", "the reader stays where they went")

    # ---- a restart that fails: said, the key is safe, one may try again
    page.js("T.settings.open('keys')")
    service["fails"] = True
    press("Change", "L.row('EIA_API_KEY')")
    paste(GOOD)
    press("Save and restart")
    page.until("/The key is saved, but the data service did not come back/.test(L.text())", "the failure is said")
    service.update(fails=False, late=3)
    press("Try again")
    page.until("!T.S.restarting && !/did not come back|waits/.test(L.text())", "the second time it works")
    check(page.js("!!document.querySelector('.modal')"), "without a card to go to, Settings stays")

    # ---- a saved key is checked as it stands; a refused replacement leaves the old one
    press("Change", "L.row('EIA_API_KEY')")
    press("Check the saved key")
    page.until("L.msg() === 'EIA accepts this key.'", "the saved key can be checked")
    check(GOOD in Provider.asked[-1] and page.js("document.activeElement.textContent") == "Check the saved key", "with the saved key, at its own provider; the cursor stays")
    page.js("document.querySelector('.key-row.open .key-input').focus()")
    Provider.plan = "refused"
    paste(WRONG)
    page.press("Enter")
    page.until("/not accept/.test(L.msg())", "a wrong replacement is refused")
    check(f"EIA_API_KEY={GOOD}" in ENV.read_text(encoding="utf-8"), "and the old key is still there")

    # ---- the tab pressed again, another tab and back: what is typed stays; closed and opened: gone
    page.js("document.getElementById('set-tab-keys').click(); document.getElementById('set-tab-look').click(); document.getElementById('set-tab-keys').click(); 1")
    check(page.js("document.querySelector('.key-row.open .key-input').value.length") == 40, "a draft survives the tabs")
    page.press("Escape")
    page.js("T.settings.open('keys', {key: 'EIA_API_KEY'})")
    page.until("document.activeElement.matches('.key-row.open .key-input')", "open again")
    check(page.js("document.activeElement.value") == "", "but not the dialog")

    # ---- Clear: what still uses the key, older copies by name, nothing else touched
    (ENV.parent / "api_keys.env.bak").write_text(f"EIA_API_KEY={GOOD}\nMY_OWN=1\n", encoding="utf-8")
    press("Clear")
    page.until("/Clear the EIA key\\? It cannot be shown again/.test(L.text())", "it asks first")
    press("Clear")
    page.until("/^Cleared\\. Still used until the data service restarts\\./.test(L.msg())", "what still uses it is said")
    env = ENV.read_text(encoding="utf-8")
    check(GOOD not in "".join(x for x in env.splitlines() if x.startswith("EIA")) and f"FRED_API_KEY={GOOD}" in env and f"BLS_API_KEY={GOOD}" in env, "only that key left the file")
    check(page.js("/Older copies still hold it: api_keys\\.env\\.bak\\./.test(L.text()) && /Cleared, used until a restart/.test(L.row('EIA_API_KEY').innerText)"), "the older copy is named")
    press("Remove it there too")
    page.until("L.msg() === 'Cleared, also in the older files.'", "it can go from there too")
    check((ENV.parent / "api_keys.env.bak").read_text(encoding="utf-8").strip().endswith("MY_OWN=1") and GOOD not in (ENV.parent / "api_keys.env.bak").read_text(encoding="utf-8"), "and the rest of that file stays")
    press("Restart now")
    page.until("!T.S.restarting && !T.keys.waits().length", "restarted")
    page.press("Escape")
    page.js("L.go('d:energy', 'overview')")
    page.until("L.body('overview-5') === 'Needs the free EIA key. Add the EIA key'", "the card asks for its key again, also where the service itself had to say so")

    # ---- one place, by keyboard
    page.js("document.activeElement.blur()")
    page.press("?")
    page.until("!!document.querySelector('#set-help:not([hidden])')", "? opens the list")
    listed = page.js("T.shortcuts().map(s => s.on.join(' '))")
    check(page.js("document.activeElement.id") == "set-tab-help" and page.js("[...document.querySelectorAll('.keys-list .help-row')].length") == len(listed), "all of them stand in it")
    page.press("ArrowLeft")
    check(page.js("document.activeElement.id === 'set-tab-data' && !document.getElementById('set-data').hidden && document.getElementById('set-help').hidden"), "the arrow keys go through the tabs")
    check(page.js("T.settings.open('look'); document.activeElement.id") == "set-tab-look", "a pane opened from within Settings takes the cursor along")
    page.js("T.settings.open('data'); 1")
    names = page.js("[...document.querySelectorAll('.ai-settings .ai-tab')].map(b => b.textContent)")
    check(names == ["Keys", "Look", "AI", "Data", "Help"], f"keys, look, AI, data, help ({names})")
    for tab in ("keys", "look", "data", "help"):
        page.js(f"T.settings.open('{tab}')")
        page.until(f"document.getElementById('set-{tab}').innerText.length > 40", tab)
        page.press("Tab")
        bad = page.js("[...document.querySelectorAll('.ai-settings button, .ai-settings input, .ai-settings a, .ai-settings summary')].filter(n => n.getClientRects().length && !(n.getAttribute('aria-label') || n.textContent).trim()).length")
        wide = page.js("(b => b.scrollWidth - b.clientWidth)(document.querySelector('.set-body'))")
        check(bad == 0 and wide <= 0, f"{tab}: everything has a name and fits ({bad}, {wide})")
    page.press("Escape")

    # ---- the keys do what the list says
    def does(key, code, what, mod=0):
        page.js("document.activeElement.blur(); 1")
        page.press(key, mod)
        page.until(code, f"{key} ({what})")
        page.press("Escape")
        page.press("Escape")
        page.until("!document.querySelector('.modal')", "Escape closes it")

    does("/", "document.activeElement.id === 'goto'", "search")
    does("g", "document.activeElement.id === 'goto'", "search", CTRL)
    does("k", "/Add widget/.test(L.text())", "Add widget", CTRL)
    tab = page.js("T.S.tabId")
    does("]", f"T.S.tabId !== {json.dumps(tab)}", "tab to the right")
    does("[", f"T.S.tabId === {json.dumps(tab)}", "tab to the left")
    page.js("""document.body.dispatchEvent(Object.defineProperty(new KeyboardEvent("keydown", {key: "]", ctrlKey: true, altKey: true, bubbles: true, cancelable: true}), "getModifierState", {value: k => k === "AltGraph"})); 1""")
    check(page.js(f"T.S.tabId !== {json.dumps(tab)}"), "also where ] needs AltGr")
    page.js("L.go('d:eq-company', 'overview')")
    does("s", "document.activeElement.matches('#groups input[data-group-param=symbol]')", "Symbol")
    page.js("document.getElementById('goto').focus()")
    page.type("s?/]")
    check(page.js("document.getElementById('goto').value === 's?/]' && !document.querySelector('.modal')"), "in a field they are letters")
    page.press("Escape")
    page.js("L.card(T.S.cards[0].item.uid).head.dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    page.until("!!document.querySelector('.w.max')", "a double click on the head maximizes")
    does("Escape", "!document.querySelector('.w.max')", "back")
    answered = {"/ mod+g", "mod+k", "?", "s", "[", "]", "Esc", "mod+shift+a", "mod+z", "↑ ↓", "Enter", "Double-click", "Right-click"}
    check(set(listed) == answered, f"nothing is listed that no test presses ({set(listed) ^ answered})")

    # ---- a wrong number: the text on the page is the text that is copied, and nothing leaves by itself
    page.js("L.go('d:energy', 'overview')")
    page.until("L.body('overview-5').length > 5", "the card")
    page.js("(c => { c.item.title = 'My secret name'; T.report(c.facts()); })(L.card('overview-5'))")
    text = page.js("document.querySelector('.report-text').value")
    check(text.startswith("Card: U.S. commercial crude stocks vs 5-year range\nPage: Energy › Overview\nCard id: x_macro, d:energy/overview/overview-5") and "Source: U.S. EIA" in text and "Libre Terminal 2.0.0" in text, f"what it is about ({text})")
    check("secret" not in text and "Symbol" not in text, "no name of the reader's own")
    page.press("Escape")
    page.js("L.go('d:eq-company', 'overview')")
    page.until("T.S.cards.some(c => c.facts && c.facts().symbol)", "a card with a symbol")
    page.js("T.report(T.S.cards.find(c => c.facts && c.facts().symbol).facts()); 1")
    symbol = page.js("T.S.cards.find(c => c.facts && c.facts().symbol).facts().symbol")
    check(f"Symbol: {symbol}" not in page.js("document.querySelector('.report-text').value"), "the symbol only when it is ticked")
    page.click(".report-box input[type=checkbox]")
    page.js("document.querySelector('.report-text').focus()")
    page.type("Hm")
    page.js("window.__copied = null; Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: t => { window.__copied = t; return Promise.resolve(); }}})")
    before = len(posted), len(asked)
    press("Copy text")
    page.until("/^Copied/.test(document.querySelector('.report-box .key-msg').textContent)", "copied is said")
    check(page.js("window.__copied === document.querySelector('.report-text').value && /^Symbol: /m.test(window.__copied) && /Hm/.test(window.__copied)"), "what is copied is what is on the page, to the letter")
    href = page.js("[...document.querySelectorAll('.report-box a')].map(a => a.href)")
    check(all(h.startswith("https://github.com/samlazs/libre-terminal/issues") and symbol not in h and "body" not in h and "title" not in h for h in href) and (len(posted), len(asked)) == before, f"the links carry nothing, and nothing was sent ({href})")
    page.js("Object.defineProperty(navigator, 'clipboard', {configurable: true, value: {writeText: () => Promise.reject(new Error('denied'))}}); getSelection().removeAllRanges()")
    press("Copy text")
    page.until("/refused to copy/.test(document.querySelector('.report-box .key-msg').textContent)", "a refusal is said")
    check(page.js("(t => document.activeElement === t && t.selectionStart === 0 && t.selectionEnd === t.value.length)(document.querySelector('.report-text'))"), "and the text is selected")
    page.press("Escape")
    page.click("#side-report")
    page.until("/^Card or page: /.test(document.querySelector('.report-text').value)", "it also opens without a card")
    page.press("Escape")

    # ---- no key on the way anywhere
    everything = "\n".join(said + asked) + page.js("document.documentElement.outerHTML + JSON.stringify(Object.assign({}, localStorage)) + JSON.stringify(T.S.state)")
    check(not [k for k in (GOOD, WRONG, NEXT) if k in everything], "no key in an answer, a log, an address, the page or the saved work")
    check(all("key" in a for a in Provider.asked) and len(Provider.asked) >= 7, "keys went to the stand-in provider only")
finally:
    page.close()
    for s in (srv, provider):
        with contextlib.suppress(OSError):
            s.shutdown()

done("test_settings")
