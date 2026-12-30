"""Pinned table cells in the two looks, run in a headless browser with the real style sheets: while a table is scrolled
sideways, down or both, no pinned heading, name or summary cell may be see-through, under the pointer or not."""

import json
import re
import shutil
import subprocess
import sys
import tempfile

from _browser import browser_error, find_browser
from _common import ROOT, check, done, make_tmp_dir

browser = find_browser()
if not browser:
    print("test_look_tables: skipped: Microsoft Edge / Chrome not found (set TERMINAL_TEST_BROWSER to run it)")
    print("test_look_tables: 0 checks passed")
    sys.exit(0)     # lt-allow: as in every browser suite, only outside strict runs; --strict fails when the browser is missing

ROWS = ("", "", "hl", "tot", "sub", "comp-excl", "pinrow pin-first", "pinrow pin-sub", "pinrow pin-one")
STATES = ("", "sx", "sy", "sx sy")     # not scrolled: only a single summary row has other rows under it
# the pointer cannot be moved in a dumped page: the hover rules act on a class instead
css = "\n".join((ROOT / "terminal" / "static" / name).read_text(encoding="utf-8") for name in ("app.css", "tokens.css", "glass.css", "kit.css"))
css = css.replace(":hover", ".hov") + "\n* { transition: none !important; }"
body = "".join(f'<tr class="{row}{hov}"><td class="pin">a</td><td class="pin">b</td><td class="n">1</td></tr>' for row in ROWS for hov in ("", " hov"))
tables = "".join(f'<div class="w"><div class="w-body"><div class="tv {state}" data-state="{state}"><table><thead><tr><th class="pin">a</th><th class="pin">b</th><th class="n">c</th></tr>'
                 f'</thead><tbody><tr class="sec"><td colspan="3">s</td></tr>{body}</tbody></table></div></div></div>' for state in STATES)
script = """
var out = [];
["pro", "glass"].forEach(function (look) {
  document.documentElement.dataset.style = look;
  document.querySelectorAll(".tv").forEach(function (tv) {
    var side = /sx/.test(tv.className);
    tv.querySelectorAll(side ? "th.pin, td.pin, tr.sec td, tr.pin-one td" : /sy/.test(tv.className) ? "th, tr.pin-one td" : "tr.pin-one td").forEach(function (cell) {
      var c = getComputedStyle(cell).backgroundColor, m = /^rgba\\(.*, *([\\d.]+)\\)$/.exec(c) || /\\/ *([\\d.]+)\\)$/.exec(c);
      var solid = Math.min(m ? +m[1] : 1, +getComputedStyle(cell).opacity, +getComputedStyle(cell.parentElement).opacity);
      out.push([look, tv.dataset.state, cell.tagName, cell.parentElement.className, solid]);
    });
  });
});
document.getElementById("out").textContent = JSON.stringify(out);
"""
tmp = make_tmp_dir("look-")
(tmp / "tables.html").write_text(f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body><div id='app'><div id='canvas-wrap'><div id='canvas'>{tables}</div></div></div>"
                                 f"<pre id='out'>none</pre><script>{script}</script></body></html>", encoding="utf-8")
profile = tempfile.mkdtemp(prefix="terminal-edge-")
cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check", "--disable-extensions", f"--user-data-dir={profile}", "--dump-dom", (tmp / "tables.html").as_uri()]
try:
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
finally:
    shutil.rmtree(profile, ignore_errors=True)
m = re.search(r"<pre id=\"out\">([^<]*)</pre>", r.stdout or "")
check(m is not None and m.group(1) != "none", "the browser read the tables: " + (m.group(1)[:80] if m else browser_error(r.stderr)))
cells = json.loads(m.group(1))
for look in ("pro", "glass"):
    for state in STATES:
        seen = [c for c in cells if c[:2] == [look, state]]
        # sideways: 2 headings, 1 section row, 2 names in 18 rows, 2 more cells of the summary row; down only: 3 headings, 6 cells
        check(len(seen) == {"": 6, "sy": 9}.get(state, 41), f"{look}, '{state}': every pinned cell was read ({len(seen)})")
        for tag in ("TH", "TD"):
            thin = sorted({f"tr.{c[3] or 'plain'} {c[4]}" for c in seen if c[2] == tag and c[4] < 1})
            check(not thin, f"{look}, scrolled '{state}': pinned {tag} cells are solid {thin}")
print("CASE browser")
done("test_look_tables")
