"""One control system in the two looks (kit.css, tokens.css). Three checks: the style sheets hold no value outside tokens.css;
every kind of button the scripts can make, put into every place of the page, takes a size, corner and weight of the system; and
on the running page everything that can be pressed is 24 px or more and has a name."""

import json
import re
import shutil
import subprocess
import sys
import tempfile

from _browser import browser_error, find_browser, headless
from _common import ROOT, check, done, make_tmp_dir

STATIC = ROOT / "terminal" / "static"
SHEETS = ("app.css", "tokens.css", "glass.css", "kit.css")
text = {name: re.sub(r"/\*.*?\*/", "", (STATIC / name).read_text(encoding="utf-8"), flags=re.S) for name in SHEETS}
SIZES = {"cap": 11, "sm": 12, "body": 13, "title": 14, "page": 17, "show": 22}

# ---- the values of the system stand in one place
tokens = text["tokens.css"]
check(dict((k, int(v)) for k, v in re.findall(r"--t-([\w-]+):\s*(\d+)px", tokens)) == SIZES, "six text sizes")
check(sorted(set(re.findall(r"--(r-[\w-]+|c-r|radius):", tokens))) == ["c-r", "r-full", "r-s", "r-sheet", "radius"], "five corners: mark, control, card, dialog, round")
for name in ("app.css", "glass.css", "kit.css"):
    sheet = text[name]
    odd = [v for v in re.findall(r"font-size:\s*([^;}]+)", sheet) if not re.fullmatch(r"var\(--(t-(?:%s)|c-f)\)|inherit" % "|".join(SIZES), v.strip())]
    odd += [v for v in re.findall(r"[\s;{]font:\s*([^;}]+)", sheet) if not re.match(r"inherit|(\d{3} )?var\(--(t-|c-f)", v.strip())]
    check(not odd, f"{name}: every text size is one of the six: {odd[:4]}")
    odd = [v for v in re.findall(r"border-(?:[a-z]+-)*radius:\s*([^;}]+)", sheet) if re.sub(r"var\(--(r-s|c-r|radius|r-sheet|r-full)\)|\b0\b|\s", "", v)]
    check(not odd, f"{name}: every corner is one of the five: {odd[:4]}")
    plain = re.sub(r"\[[^\]]*\]|url\([^)]*\)", "", re.sub(r"([^{};]*)\{", lambda m: "{" if ":" not in m[1] or "#" in m[1] else m[0], sheet))
    odd = re.findall(r":[^;{}]*?(#[0-9a-fA-F]{3,8}\b|(?:rgba?|hsla?)\([^)]*\))", plain)
    check(not odd, f"{name}: every colour has a name in tokens.css: {odd[:4]}")
    odd = [rule.strip()[:60] for rule, inside in re.findall(r"([^{}]+)\{([^{}]*)", sheet) if "var(--mono)" in inside and not re.search(r"code|pre\b|\.mono|\.copy-text|relay-list|chat-export|npub", rule)]
    check(not odd, f"{name}: the typewriter face is for code, keys and addresses, never for figures or names: {odd[:4]}")

# ---- a control shows a word or an icon of the repository's own set, never a typed sign
SIGN = "✕×⋯↻⚙⤢⤓✎▾▸▴‹›＋☰⧉★☆✓⌕🗑"
kinds = {"", "btn", "icon-btn"}
for file in sorted(STATIC.glob("*.js")):
    code = file.read_text(encoding="utf-8")
    odd = re.findall(r'(?:el\("button"[^\n]{0,400}?|\bbtn\()"([' + SIGN + r'][^"\n]*|[^"\n]* [' + SIGN + r'])"\s*[,)\]]', code)
    check(not odd, f"{file.name}: no typed sign on a button: {odd[:4]}")
    for found in re.findall(r'el\("button",\s*\{[^{}]*?class:\s*"([^"]*)"|el\("button",\s*"([^"]*)"|\bbtn\([^,()]*,\s*"([^"]*)"', code):
        kinds.add("".join(found).replace("hidden", "").strip())
check(len(kinds) > 90, f"the kinds of button were read from the scripts ({len(kinds)})")
icons = set(re.findall(r'^\s*"?([\w-]+)"?:\s*[\'"]<', (STATIC / "md.js").read_text(encoding="utf-8"), flags=re.M))
rows = re.search(r"button:where\(:not\(([^)]*)\)\)", text["kit.css"])
content = [c.strip().lstrip(".") for c in rows[1].split(",")]        # content that can be pressed: a tile, a list line, a word in a sentence

browser = find_browser()
if not browser:
    print("test_controls: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to run it)")
    print("test_controls: 0 checks passed")
    sys.exit(0)     # lt-allow: as in every browser suite, only outside strict runs; --strict fails when the browser is missing

# ---- every kind of button in every place
PLACES = {"card head": '<div class="w"><div class="w-head"><div class="w-tools">%s</div></div></div>', "card strip": '<div class="w"><div class="w-strip">%s</div></div>',
          "card body": '<div class="w"><div class="w-body">%s</div></div>', "top bar": '<div id="topbar">%s</div>', "line above the cards": '<div class="banner"><div>%s</div></div>', "tabs": '<div id="tabs" class="tabs">%s</div>',
          "sidebar": '<div id="sidebar">%s</div>', "dialog": '<div class="modal">%s</div>', "menu": '<div class="pop">%s</div>',
          "AI drawer": '<div id="ai-drawer">%s</div>', "chat": '<div id="chat-drawer">%s</div>', "agent bar": '<div class="ai-ws"><div class="ai-ws-bar">%s</div></div>'}
FIELDS = '<input type="text" value="Word"><input type="search" value="Word"><input type="number" value="1"><input type="date"><select><option>Word</option></select>'
STATES = {"pointer": " hov", "pressed": " act", "on": " on", "greyed": ""}
REACT = ("btn", "btn sq", "btn danger", "btn primary", "icon-btn", "icon-btn sq", "chip", "")
react = "".join(f'<button class="{kind}" data-react="{kind}|rest">Word</button>' + "".join(f'<button class="{kind}{cls}" data-react="{kind}|{state}"{" disabled" if state == "greyed" else ""}>Word</button>' for state, cls in STATES.items()) for kind in REACT)      # lt-allow: the greyed state is what is measured here
buttons = "".join(f'<button class="{kind}" data-kind="{kind}">Word</button><button class="{kind}" data-kind="{kind}" disabled>Word</button>' for kind in sorted(kinds))      # lt-allow: the greyed state is what is measured here
page = "".join(f'<section data-place="{name}">{place % (buttons + react + FIELDS)}</section>' for name, place in PLACES.items())
script = """
var out = [], states = [];
["pro", "glass"].forEach(function (look) {
  document.documentElement.dataset.style = look;
  document.querySelectorAll("section").forEach(function (s) {
    s.querySelectorAll("button[data-react]").forEach(function (b) {
      var c = getComputedStyle(b); states.push([look, s.dataset.place].concat(b.dataset.react.split("|"), [c.backgroundColor + c.color + c.borderTopColor, /, 0\\)$/.test(c.borderTopColor)]));
    });
    s.querySelectorAll("button:not([data-react]), input, select").forEach(function (b) {
      var c = getComputedStyle(b), r = b.getBoundingClientRect(), more = parseFloat(getComputedStyle(b, "::after").top) || 0, m = c.backgroundColor.match(/[\\d.]+/g).map(Number);
      if (c.display === "none") return;
      out.push([look, s.dataset.place, b.dataset.kind == null ? "field " + b.type : b.dataset.kind, r.height, r.width, more < 0 ? -2 * more : 0, c.fontSize, c.borderTopLeftRadius, c.fontWeight, c.opacity, c.borderTopStyle, b.disabled, (m.length < 4 || m[3] > .5) && m[0] > 100 && m[0] === m[1] && m[1] === m[2]]);
    });
  });
});
document.getElementById("out").textContent = JSON.stringify([out, states]);
"""
# the pointer cannot be moved in a dumped page: the rules for it act on a class instead
css = "\n".join((STATIC / name).read_text(encoding="utf-8") for name in SHEETS).replace(":hover", ".hov").replace(":active", ".act") + "\n* { transition: none !important; }"
loose = "section * { visibility: visible !important; } .w, #sidebar, .modal, .pop, #ai-drawer, #chat-drawer, .ai-ws { position: static !important; width: 4000px !important; height: auto !important; max-height: none !important; }"
tmp = make_tmp_dir("controls-")
(tmp / "page.html").write_text(f"<!doctype html><html><head><meta charset='utf-8'><style>{css}\n{loose}</style></head><body>{page}<pre id='out'>none</pre><script>{script}</script></body></html>", encoding="utf-8")
profile = tempfile.mkdtemp(prefix="terminal-edge-")
cmd = headless(profile, "--dump-dom", (tmp / "page.html").as_uri())
try:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
finally:
    shutil.rmtree(profile, ignore_errors=True)
m = re.search(r"<pre id=\"out\">([^<]*)</pre>", r.stdout or "")
check(m is not None and m.group(1) != "none", "the browser read the buttons: " + (m.group(1)[:80] if m else browser_error(r.stderr)))
seen, states = json.loads(m.group(1).replace("&amp;", "&"))
CORNERS = {"pro": {"0px", "4px", "5px", "6px", "999px"}, "glass": {"0px", "4px", "7px", "12px", "999px"}}
for look in ("pro", "glass"):
    for place in PLACES:
        here = [s for s in seen if s[:2] == [look, place]]
        check(len(here) > 150, f"{look}, {place}: the buttons were drawn ({len(here)})")
        for what, wrong in (
                ("text is one of the six sizes", [s for s in here if s[6] not in {f"{v}px" for v in SIZES.values()}]),
                ("weight is 400, 500 or 600", [s for s in here if s[8] not in ("400", "500", "600")]),
                ("corner is one of the five", [s for s in here if s[7] not in CORNERS[look]]),
                ("height is 24, 26 or 28", [s for s in here if not set(s[2].split()) & set(content) and round(s[3], 2) not in (24, 26, 28)]),
                ("24 px to press at least", [s for s in here if s[3] + s[5] < 24 and not (place == "line above the cards" and set(s[2].split()) & set(content)) and s[2] not in ("link-btn", "rg-btn", "comp-excl-btn", "chat-ticker", "news-n") and not s[2].startswith(("chat-inline-link", "chat-author"))]),
                ("nothing of the browser's own button left", [s for s in here if s[12] or s[10] in ("outset", "inset")]),
                ("greyed by ink, not see-through", [s for s in here if s[11] and s[9] != "1"])):
            check(not wrong, f"{look}, {place}: {what}: {[s[2:9] for s in wrong[:3]]}")

for look in ("pro", "glass"):
    for place in PLACES:
        bare = {tuple(s[2:4]): s[5] for s in states if s[:2] == [look, place]}
        grown = [kind for kind in REACT if kind != "btn primary" and bare[(kind, "rest")] and not bare[(kind, "greyed")]]
        check(not grown, f"{look}, {place}: a greyed button has no edge that it lacks at rest: {grown}")
        looks = {tuple(s[2:4]): s[4] for s in states if s[:2] == [look, place]}
        dead = [(kind, state) for kind in REACT for state in STATES if looks[(kind, state)] == looks[(kind, "rest")] and (kind, state) not in (("btn primary", "pressed"), ("btn primary", "on"))]      # one main action: done, not switched on
        check(len(looks) == len(REACT) * 5 and not dead, f"{look}, {place}: a button answers to the pointer, a press, being on and being greyed: {dead[:6]}")

# ---- the running page: everything that can be pressed has a name and room for a hand
from _windows import run  # noqa: E402  (starts nothing by itself)

CASES = r"""
  const NAMELESS = b => !(b.getAttribute("aria-label") || b.textContent.trim() || b.title || (b.labels && b.labels.length) || b.getAttribute("aria-labelledby") || b.placeholder);
  function sweep(t, where) {
    const root = t.doc.querySelector("#pop-root .pop") || t.dialog() || t.doc.body;
    const all = t.all('button, a[href], input, select, textarea, [role="button"], [tabindex="0"]', root).filter(b => { const r = b.getBoundingClientRect(); return r.width && r.height; });
    assert(all.length > 1, where + ": only " + all.length);
    const bad = all.filter(b => {
      const r = b.getBoundingClientRect(), inText = b.matches("a[href], .link-btn, th *, td *, .tv *, [tabindex='0']:not(button)");
      return NAMELESS(b) && !b.matches("[tabindex='0']:not(button, input, select)") || !inText && !b.matches("[type=checkbox], [type=radio]") && (r.width < 24 || r.height < 23.9);
    });
    assert(!bad.length, where + ": " + bad.slice(0, 4).map(b => b.outerHTML.slice(0, 120) + " " + Math.round(b.getBoundingClientRect().width) + "x" + Math.round(b.getBoundingClientRect().height)).join(" ; "));
  }
  for (const look of ["pro", "glass"]) await scenario("names and sizes, " + look, async () => {
    const t = await page(); pages.push(t);
    t.appearance.choose(look, false); await wait(30);
    sweep(t, "page");
    t.$("#btn-more").click(); await wait(20); sweep(t, "menu"); t.closePop();
    t.$("#btn-add").click(); await wait(20); sweep(t, "Add widget"); t.press("Close", t.dialog());
    for (const pane of ["help", "keys", "look", "data"]) { t.settings.open(pane); await wait(60); sweep(t, "Settings, " + pane); }
    t.press("Close", t.dialog()); t.report(); await wait(20); sweep(t, "Report"); t.press("Close", t.dialog());
    t.lists.editWatchlist("alpha"); await wait(20); sweep(t, "Watchlists"); t.press("Close", t.dialog());
    t.$("#tabs .tab.active").dispatchEvent(new t.frame.contentWindow.MouseEvent("dblclick", {bubbles: true})); await wait(20); sweep(t, "Rename");
  });
  const key = (t, node, name, more) => node.dispatchEvent(new t.frame.contentWindow.KeyboardEvent("keydown", {key: name, bubbles: true, cancelable: true, ...more}));
  await scenario("names in a table by keyboard", async () => {
    const t = await page(); pages.push(t); const host = t.doc.createElement("div"), opened = [];
    t.doc.body.append(host);
    const click = {renderFn: "cellOnClick", renderFnParams: {groupBy: {paramName: "symbol", valueField: "s"}}}, web = {renderFn: "cellOnClick", renderFnParams: {groupBy: {paramName: "url", valueField: "u"}}};
    t.table(host, {data: [1, 2, 3].map(n => ({s: "S" + n, name: "Name " + n, u: "https://example.com/" + n, last: n})), colDefs: [{field: "s", ...click}, {field: "name"}, {field: "u", ...web}, {field: "last", cellDataType: "number"}],
      onAction: (p, v) => { opened.push(v); return true; }, opensHere: p => p === "url"});
    const stops = () => t.all('td[tabindex="0"]', host).map(x => x.textContent).join(), at = () => t.doc.activeElement.textContent;
    assert(stops() === "S1" && t.all("td.click", host).length === 6, "one stop a table: " + stops());
    t.$('td[tabindex="0"]', host).focus(); key(t, t.doc.activeElement, "ArrowDown"); assert(at() === "S2" && stops() === "S2", "down: " + at() + " " + stops());
    key(t, t.doc.activeElement, "Enter"); assert(opened.join() === "S2", "Enter opens: " + opened);
    key(t, t.doc.activeElement, "ArrowRight"); assert(at() === "Open", "right, and no arrow on what opens here: " + at());
    key(t, t.doc.activeElement, " "); assert(opened[1] === "https://example.com/2", "so does the space bar: " + opened); host.remove();
  });
  await scenario("the dialog keeps the focus, going back too", async () => {
    const t = await page(); pages.push(t); t.$("#btn-add").click(); await wait(20);
    const box = t.dialog(), first = t.all("button, input", box)[0];
    assert(box.contains(t.doc.activeElement), "starts inside"); first.focus(); key(t, first, "Tab", {shiftKey: true});
    assert(box.contains(t.doc.activeElement) && t.doc.activeElement !== first, "back from the first goes to the last"); key(t, t.doc.activeElement, "Tab");
    assert(t.doc.activeElement === first, "and on to the first again");
  });
  await scenario("what is typed to the AI stays with its desk", async () => {
    const t = await page(); pages.push(t); const field = () => t.$("#ai-drawer .ai-input");
    t.$("#btn-ai").click(); await until(() => field() && field().offsetHeight, "the drawer"); await wait(200);
    field().value = "half a question"; field().dispatchEvent(new t.frame.contentWindow.Event("input", {bubbles: true}));
    t.$("#btn-ai").click(); await wait(50); t.$("#btn-ai").click(); await wait(250);
    assert(field().value === "half a question", "still there after closing: " + field().value);
  });
  await scenario("the dataset picker of a library card is one line of its bar", async () => {
    const t = await page(); pages.push(t); const bar = t.doc.createElement("div"); bar.className = "w-params"; bar.innerHTML = '<div class="p lib"><label>Dataset (7)</label><button class="dd-btn lib-dd" type="button">Prices</button></div>';
    t.doc.body.append(bar); const h = bar.firstChild.offsetHeight; bar.remove(); assert(h > 10 && h < 60, "height " + h);
  });
  await scenario("a sign in a sentence is drawn, and copied as it was", async () => {
    const t = await page(); pages.push(t); const p = t.doc.createElement("p"); p.append(...t.signs("⚠ Refresh failed, or press ↻.")); t.doc.body.append(p);
    assert(p.textContent === "⚠ Refresh failed, or press ↻." && t.all("svg", p).length === 2 && t.all('[role="img"]', p).map(x => x.getAttribute("aria-label")).join() === "Warning,Reload", p.innerHTML); p.remove();
  });
"""
report = run(CASES)
check(report == "passed 7", "the running page in both looks: " + report[:900])
print("CASE browser")
done("test_controls")
