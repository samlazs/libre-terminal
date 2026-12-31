"""Pages whose card answers are scripted in the page itself (headers held, 503, 429, empty, late), on the boards of _windows.py. Used by test_page_*."""
import json
import re
import sys

from _browser import find_browser
from _common import check, done

if not find_browser():
    name = sys.argv[0].replace("\\", "/").rsplit("/", 1)[-1][:-3]
    print(f"{name}: skipped: Microsoft Edge / Chrome not found")
    print(f"{name}: 0 checks passed")
    sys.exit(0)  # lt-allow: no browser on this computer; run_all counts the 'skipped' line above as a skip

import _windows  # noqa: E402

WIDGETS = json.loads(json.dumps(_windows.WIDGETS))
WIDGETS["x_one"]["refetchInterval"] = 300000
WIDGETS["x_three"].update(type="chart", refetchInterval=300000, data={"dataKey": "figure"})


class Handler(_windows.Handler):
    def do_GET(self):
        if self.path.split("?", 1)[0] == "/widgets.json":
            return self._json(200, WIDGETS)
        return super().do_GET()


SCRIPTED = r"""
  /** A page whose card answers are scripted: answer[path] = function (url, init) giving {status, json, text, hold} or a promise of it. */
  async function scripted(desk, tab) {
    const f = document.createElement("iframe");
    f.style.cssText = "width:1300px;height:800px";
    await new Promise(resolve => { f.onload = resolve; f.src = "/"; document.body.append(f); });
    const w = f.contentWindow, t = w.T, doc = f.contentDocument;
    await t.bootReady;
    Object.assign(t, {doc, frame: f, said: [], win: w, asked: [], answer: {}, ticks: []});
    t.$ = (q, at) => (at || doc).querySelector(q); t.all = (q, at) => Array.from((at || doc).querySelectorAll(q));
    const real = w.fetch.bind(w), every = w.setInterval.bind(w);
    w.setInterval = (fn, ms) => { if (ms !== 300000) return every(fn, ms); t.ticks.push(fn); return 0; };
    w.fetch = async (url, init) => {
      const path = new URL(url, w.location.href).pathname, plan = t.answer[path];
      if (!plan) return real(url, init);
      const ask = {url: String(url), path, init, aborted: false}; t.asked.push(ask);
      const cancelled = new Promise((_, no) => init && init.signal && init.signal.addEventListener("abort", () => { ask.aborted = true; no(new w.DOMException("aborted", "AbortError")); }));
      const got = await Promise.race([plan(String(url), t.asked.filter(a => a.path === path).length, init || {}), cancelled]);
      if (!got) return real(url, init);                                // the real service answers this one
      if (got.fail) throw new w.TypeError("Failed to fetch");
      return new w.Response(got.status === 204 ? null : got.text != null ? got.text : JSON.stringify(got.json), {status: got.status || 200, headers: got.headers || {}});
    };
    pages.push(t);
    t.go = (d, b) => t.openDashboard(d || "d:semis", b);
    t.card = uid => { const c = t.S.cards.find(x => x.item.uid === uid), q = s => c.node.querySelector(s);
      return {c, q, node: c.node, rows: () => t.all("tbody tr", c.node).map(r => r.cells[0].textContent), foot: () => q(".w-foot").textContent, tv: () => q(".tv"),
        body: () => q(".w-body").textContent, reload: () => t.all(".w-tools button", c.node).find(b => b.title === "Reload").click()}; };
    return t;
  }
  const people = (n, more) => ({json: {results: Array.from({length: n || 40}, (_, i) => ({who: "Person " + String(i).padStart(3, "0"), role: i % 2 ? "director" : "officer"})),
    sources: [{name: "Test source"}], as_of: "2026-12-30", ...more}});
  const refusal = (status, kind, message, extra) => ({status, json: {error: {kind, message, retryable: true, ...extra}, detail: message, sources: [{name: "Test source"}]}});
  const figure = (n, more) => ({json: {figure: {data: ["A", "B"].map(name => ({type: "scatter", name, x: Array.from({length: n}, (_, i) => new Date(Date.UTC(2026, 0, 1 + i)).toISOString().slice(0, 10)), y: Array.from({length: n}, (_, i) => i)})), layout: {}},
    sources: [{name: "Test source"}], ...more}});
  const usual = t => { t.answer["/x/one"] = () => people(); t.answer["/x/two"] = () => people(); t.answer["/x/three"] = () => figure(60); };
  const drawn = (t, uid) => until(() => t.card(uid).rows().length > 5, "the first answer of " + uid);

"""


def run(name, cases, handler=Handler):
    """Every scenario, or the reason why one failed. One check a scenario."""
    _windows.Handler = handler
    result = _windows.run(SCRIPTED + cases)
    check(result.startswith("passed "), "every scenario in the browser: " + result[:3000])
    ran = int(result.split()[1])
    for at, scenario in enumerate(re.findall(r'await scenario\("([^"]+)"', cases)):
        check(at < ran, f"ran in the browser: {scenario} ({ran} did)")
    done(name)
