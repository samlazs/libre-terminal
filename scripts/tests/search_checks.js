/* Browser-side checks of search.js, run by test_search.py on the real page. Data: window.__search. */
(async function () {
  "use strict";
  var T = window.T, S = T.search, D = window.__search, checks = [], out = { checks: checks, table: [], stats: {} };
  function check(ok, what) { checks.push([what, !!ok]); }
  function same(got, want, what) { check(JSON.stringify(got) === JSON.stringify(want), what + " (got " + JSON.stringify(got) + ")"); }
  try {
    var t0 = performance.now(), text = await S.load(), t1 = performance.now();
    var src = { dashboards: D.dashboards, sections: D.sections, def: function (b, w) { return (D.defs[b] || {})[w] || null; } };
    var places = S.places(src), t2 = performance.now(), companies = S.companies(text), t3 = performance.now(), ix = S.index(places, companies);
    var C = companies;
    function ctx(more) { return Object.assign({ now: Date.UTC(2026, 11, 28), value: function (dash, group) { return dash === "d:eq-company" && group === "Symbol" ? "NVDA" : null; } }, more); }
    function find(q, more) { return S.find(ix, q, ctx(more)); }
    function show(r) { return r ? [r.kind, r.label, r.name, r.about, r.where].filter(Boolean).join(" · ") : ""; }
    function goes(r) { if (!r) return null; var e = S.entry(r); return e.dash ? e.dash + "/" + e.tab : null; }
    if (D.tries) {
      out.tries = D.tries.map(function (q) { var r = find(q); return { q: q, first: r.first, hint: r.hint, rows: r.rows.concat(r.ask ? [r.ask] : []).map(function (x) { return { key: x.key, score: x.score || 0, text: show(x) + (x.choose ? "  {" + x.choose + "}" : "") }; }) }; });
      return;
    }

    // ---------- the 150 queries ----------
    D.queries.forEach(function (c) {
      var res = find(c.q, c.now ? { now: Date.parse(c.now) } : null), top = res.rows[0], bad = "";
      if ((res.first || null) !== c.first) bad = "leads to " + res.first;
      else if (c.first && top.key !== c.first) bad = "the first row is " + top.key;
      else if (c.second && (!res.rows[1] || res.rows[1].key !== c.second)) bad = "second is " + (res.rows[1] && res.rows[1].key) + ", not " + c.second;
      else if (c.opens && goes(top) !== c.opens) bad = "opens " + goes(top) + ", not " + c.opens;
      out.table.push({ id: c.id, q: c.q, ok: !bad, bad: bad, want: c.first, key: res.first, text: show(res.first && top) || res.hint });
    });

    // ---------- the other groups: what Enter opens is right, or it opens nothing ----------
    out.groups = {};
    D.more.forEach(function (c) {
      var r = find(c.q), g = out.groups[c.set] = out.groups[c.set] || { right: 0, waits: 0, wrong: 0, miss: 0 };
      var how = c.ok === null ? (r.first ? "wrong" : "right") : r.first ? (c.ok.indexOf(r.first) >= 0 ? "right" : "wrong") : r.rows.some(function (x) { return c.ok.indexOf(x.key) >= 0; }) ? "waits" : "miss";
      g[how]++;
      if (how === "wrong") check(false, "“" + c.q + "” opens " + r.first + ", not " + (c.ok || "nothing"));
    });

    // ---------- time ----------
    var times = [], stroke = [];
    D.queries.forEach(function (c) { if (c.q.length < 60) for (var n = 1; n <= c.q.length; n++) stroke.push(c.q.slice(0, n)); });
    find("warm up the typo words"); find("zzzz qqqq");
    stroke.forEach(function (q) { var a = performance.now(); find(q); times.push([performance.now() - a, q]); });
    times.sort(function (a, b) { return a[0] - b[0]; });
    function r1(x) { return Math.round(x * 10) / 10; }
    out.stats = { places: places.docs.length, companies: C.n, load: r1(t1 - t0), places_ms: r1(t2 - t1), companies_ms: r1(t3 - t2), keystrokes: times.length, median: r1(times[times.length >> 1][0]),
      p95: r1(times[Math.floor(times.length * 0.95)][0]), max: r1(times[times.length - 1][0]), slowest: times[times.length - 1][1] };
    check(out.stats.p95 < 16, "a keystroke is answered within a frame (95%: " + out.stats.p95 + " ms)");

    // ---------- the word lists point at things that exist ----------
    var W = T.searchWords, gone = [];
    W.topics.forEach(function (t) { t[2].forEach(function (p) { if (!places.at.has(p)) gone.push(t[0] + ": " + p); }); });
    W.company.forEach(function (s) { [s[1], s[2] && s[2].fund, s[2] && s[2].market].forEach(function (p) { if (p && !places.at.has(p)) gone.push(s[0].split("|")[0] + ": " + p); }); });
    W.country.forEach(function (s) { if (!places.at.has(s[1])) gone.push("country " + s[0].split("|")[0] + ": " + s[1]); });
    check(!gone.length, "every place in search_words.js exists: " + gone.join(", "));
    var sigs = new Set(); places.docs.forEach(function (d) { if (d.uid) { var s = d.key.split("#")[1].replace(/~\d+$/, ""); sigs.add(s); sigs.add(s.split("|")[0]); if (s.indexOf("lib|") === 0) sigs.add(s.slice(4)); } });
    gone = Object.keys(W.means).filter(function (k) { return !sigs.has(k); });
    check(!gone.length, "every card with everyday words is placed: " + gone.join(", "));
    var byWord = {}, twice = [];
    W.topics.forEach(function (t) { t[1].split("|").forEach(function (w) { w = S.words(w).join(" "); if (byWord[w] && byWord[w] !== t[0]) twice.push(w); byWord[w] = t[0]; }); });
    check(!twice.length, "no word belongs to two topics: " + twice.join(", "));
    var keys = places.docs.map(function (d) { return d.key; });
    check(new Set(keys).size === keys.length, "every page and card has its own key");
    var again = S.places(src).docs.map(function (d) { return d.key; });
    same(again.join("\n") === keys.join("\n"), true, "keys are the same when the index is built again");

    // ---------- network ----------
    var asked = 0, request = T.request, xhr = window.XMLHttpRequest.prototype.send, beacon = navigator.sendBeacon, fetched = window.fetch, socket = window.WebSocket, source = window.EventSource;
    window.fetch = function () { asked++; return fetched.apply(this, arguments); };
    window.WebSocket = window.EventSource = function () { asked++; };
    T.request = function () { asked++; return request.apply(this, arguments); };
    window.XMLHttpRequest.prototype.send = function () { asked++; return xhr.apply(this, arguments); };
    navigator.sendBeacon = function () { asked++; return true; };
    D.queries.forEach(function (c) { find(c.q); });
    ["Contoso Holdings", "XYZQ", "7203 JP"].forEach(function (q) { find(q); });
    // typed key by key into the box, arrows and pointer included: identifiers and names nobody knows as well
    var typing = S.choice({ find: function (q) { return find(q); } }), strokes = 0;
    D.queries.concat(D.more).map(function (c) { return c.q; }).concat(["US0378331005", "037833100", "Contoso Holdings"]).forEach(function (q) {
      for (var n = 1; n <= Math.min(q.length, 60); n++) { typing.type(q.slice(0, n)); strokes++; }
      typing.move(1); typing.refresh(); typing.hide(); typing.show(); typing.clear();
    });
    check(strokes > 2500, "the words were typed key by key (" + strokes + ")");
    window.fetch = fetched; window.WebSocket = socket; window.EventSource = source;
    T.request = request; window.XMLHttpRequest.prototype.send = xhr; navigator.sendBeacon = beacon;
    same(asked, 0, "looking up asks nobody: no request at all");
    ["US0378331005", "037833100"].forEach(function (q) { var x = find(q).rows[0]; check(x.open.lookup === q && /online/.test(x.where) && /Yahoo Finance/.test(x.where), "the row for " + q + " says that Enter asks Yahoo Finance (" + x.where + ")"); });
    var offer = find("toyota").ask;
    check(offer && offer.key === "ask:wide" && /Yahoo Finance/.test(offer.where), "a worldwide lookup is offered and says where the words go");
    check(find("toyota").rows.every(function (r) { return !r.open.wide; }) && find("toyota").first !== "ask:wide", "the offer is never among the matches or preselected");
    check(!find("private research project x1").first && find("private research project x1").ask, "an unknown phrase leaves nothing for Enter, and the offer");

    // ---------- only a good match is opened ----------
    function size(sym) { return S.rank(C, C.at.get(sym)); }
    function opens(q, more) { var f = find(q, more).first; return f && f.indexOf("sym:") === 0 ? f.slice(4) : null; }
    function list1(text) { return text.split("|").map(function (w) { return w.trim(); }).filter(function (w) { return /^[a-z]{2,}$/.test(w); }); }
    var declared = [], bad = [];
    W.topics.forEach(function (t) { declared = declared.concat(list1(t[1])); });
    Object.keys(W.means).forEach(function (k) { declared = declared.concat(list1(W.means[k])); });
    var asks = []; W.actions.forEach(function (a) { asks = asks.concat(list1(a[3])); }); W.company.forEach(function (a) { asks = asks.concat(list1(a[0])); });
    declared.concat(asks).forEach(function (w) { [w, w.toUpperCase()].forEach(function (q) { var s = opens(q); if (s && size(s) >= 1000) bad.push(q + " " + s); }); });
    check(!bad.length, "no word of the word lists opens a smaller company: " + bad.slice(0, 12).join(", "));
    check(declared.length > 150 && asks.length > 80, "the word lists were read (" + declared.length + ", " + asks.length + ")");
    bad = [];
    declared.forEach(function (w) { var t = w.toUpperCase(); if (C.at.has(t) && size(t) >= 1000) { var r = find(w); if (!r.rows.slice(0, 7).some(function (x) { return x.key === "sym:" + t; })) bad.push(w); } });
    check(!bad.length, "the ticker behind such a word stays on show: " + bad.join(", "));
    bad = [];
    W.terms.concat(W.plain, W.common).forEach(function (w) { if (/^[a-z]{2,}$/.test(w)) { var s = opens(w); if (s && size(s) >= S.BIG) bad.push(w + " " + s); } });
    check(!bad.length, "no everyday or finance word opens a small company: " + bad.slice(0, 12).join(", "));
    ["help", "quit", "pmi"].forEach(function (w) { var x = opens("$" + w); same(x, w.toUpperCase(), "$" + w + " is the ticker"); });
    ["pmi", "beta", "rain"].forEach(function (w) { var t = w.toUpperCase(); same([opens(w, { lists: [t] }), opens(w, { recent: [t] })], [t, t], w + ": a ticker on the reader's list or opened before is meant"); });
    // the start of a word is no match: at every key of every query, a company that Enter would open is there by ticker, by a name people use, or by whole words
    bad = [];
    var seen = {};
    stroke.concat(C.name.slice(0, 400).map(function (n) { return n.slice(0, 5); })).forEach(function (q) {
      if (seen[q]) return; seen[q] = 1;
      var r = find(q), s = r.first && r.first.indexOf("sym:") === 0 && r.first.slice(4), i = s ? C.at.get(s) : null;
      if (r.rows[0] && r.rows[0].weak && r.first) bad.push(q + " (weak)");
      if (i == null || r.hint || /[^A-Za-z ]/.test(q)) return;
      var w = " " + S.words(q).join(" ") + " ";
      if (s !== q.toUpperCase() && s.split(".")[0] !== q.toUpperCase() && s.replace("-", "") !== q.toUpperCase().replace(" ", "").replace("-", "") && s.split(/[.-]/)[0] !== q.toUpperCase().split(" ")[0] && C.text[i].indexOf(w) < 0 && !C.aka.some(function (a) { return a[1] === i && (a[0] === w || a[0].indexOf(w) >= 0); }) && !C.aka.some(function (a) { return a[0] === w; })) bad.push(q + " " + s);
    });
    check(!bad.length, "the start of a word opens no company: " + bad.slice(0, 12).join(", "));
    // nor is it somebody's ticker: every phrase the word lists declare, stopped inside its last word
    var phrases = [], stops = 0; bad = [];
    W.topics.forEach(function (t) { phrases = phrases.concat(t[1].split("|")); });
    W.company.forEach(function (a) { phrases = phrases.concat(a[0].split("|")); });
    Object.keys(W.means).forEach(function (k) { phrases = phrases.concat(W.means[k].split("|")); });
    phrases = phrases.concat(["mutual fund", "price to earnings", "cash flow", "revenue growth", "valuation multiples", "profit margin", "real estate", "bank failures", "debt maturity wall"]);
    phrases.forEach(function (p) {
      for (var n = p.indexOf(" ") + 2; n > 1 && n < p.length; n++) {
        if (p.charAt(n - 1) === " " || p.charAt(n) === " ") continue;
        var k = find(p.slice(0, n)).first; stops++;
        if (k && /^(ask|cmd):/.test(k) && !/^ask:[a-z_]+\//.test(k) && k !== find(p).first) bad.push(p.slice(0, n) + " " + k);
      }
    });
    check(stops > 1500, "the phrases were stopped inside a word (" + stops + ")");
    check(!bad.length, "a word still being typed is nobody's ticker (" + bad.length + "): " + bad.slice(0, 12).join(", "));
    [["price MA", "ask:MA/"], ["margins nvda", "ask:NVDA/"], ["earnings meta", "ask:META/"], ["dividend ko ", "ask:KO/"], ["chart V", "cmd:V CHART"], ["procter & gamble debt", "cmd:PG DEBT"]].forEach(function (x) {
      var k = find(x[0]).first; check(k && k.indexOf(x[1]) === 0, "“" + x[0] + "”: a ticker that can be meant is taken (" + k + ")"); });
    [["procter & g", null], ["procter & ga", null], ["price to", null], ["credit s", null], ["Ast", null], ["amer", null], ["JPM div", null], ["Twitt", null], ["filings k", null], ["> a", null],
      ["export dashboard", "act:export"], ["import dashboard", "act:import"], ["occ", null], ["lien", null], ["sand", null]].forEach(function (x) { same(find(x[0]).first, x[1], "“" + x[0] + "”"); });
    check(/^ask:AAPL\//.test(find("AAPL earn").first) && /^act:restart/.test(find("> resta").first), "the start of the one thing it can be still opens it");
    var card = { key: 1 };
    ["dividend stocks", "supply", "in", "no"].forEach(function (q) { var r = find(q), t = r.rows[0]; check(!r.first || !t.open.dash || t.score >= 400 || t.said, "“" + q + "”: a description, or one word of a title, is not opened (" + r.first + ")"); });
    r = find("coke");
    same([r.first, r.rows[0].key, r.rows[1].key], [null, "sym:KO", "sym:COKE"], "a name people use and another company's ticker: both on top, neither taken");
    check(/Pick one/.test(r.hint), "and it says why (" + r.hint + ")");
    r = find("lng"); check(r.first === null && r.rows[1].key === "sym:LNG" && r.rows[0].open.dash, "a topic and a large company's ticker: the same");
    // a topic word inside a phrase is not a ticker
    bad = [];
    declared.forEach(function (w) { if (C.at.has(w.toUpperCase())) ["figures this", "ism", "bdc"].forEach(function (o) { if (o !== w) [w + " " + o, o + " " + w].forEach(function (q) { var x = find(q).rows.filter(function (y) { return y.key === "sym:" + w.toUpperCase() || y.key.indexOf("ask:" + w.toUpperCase() + "/") === 0; }); if (x.length) bad.push(q); }); }); });
    check(!bad.length, "a topic word in a phrase is never read as a ticker: " + bad.slice(0, 8).join(", "));
    same(find("ism pmi").first, "tab:d:macro-us/business-surveys", "two words of one topic name it");
    same(find("PMI FA").first, "cmd:PMI FA", "a command in capitals still takes its ticker");
    // the figure before its forecast
    r = find("fed funds rate"); check(/effr_federal_reserve/.test(r.rows[0].key) && !/forecast/.test(r.first), "the rate comes before its projections (" + r.first + ")");
    check(/forecast/.test(find("fed funds rate projections").rows[0].key), "unless they are asked for (" + find("fed funds rate projections").rows[0].key + ")");
    bad = [];
    places.docs.forEach(function (d) { if (d.ahead && d.type === 0 && !d.k.length && /projection|forecast|outlook|nowcast/i.test(d.label)) { var q = d.label.replace(/\(.*?\)/g, " ").split(/projection|forecast|outlook|nowcast/i)[0].trim(); if (q.split(" ").length > 1 && q !== d.label) { var x = find(q); if (x.first === d.key && !/minus|versus| vs/i.test(q)) bad.push(q); } } });
    check(!bad.length, "no forecast is opened for the words of the figure alone: " + bad.slice(0, 6).join(", "));

    // ---------- the company list ----------
    check(size("TSM") < 100 && size("TSM") < size("2330.TW"), "a foreign company listed in New York ranks by its size (TSM " + size("TSM") + ")");
    same([size("GOOG") - size("GOOGL"), size("BRK-A") - size("BRK-B")], [1, 1], "a share class ranks with its company");
    same([find("tsmc").first, find("taiwan semiconductor").first], ["sym:TSM", "sym:TSM"], "TSMC is the line listed in New York");
    check(/ETN/.test(C.name[C.at.get("VXX")]) && C.kind[C.at.get("VXX")] === "e", "an exchange-traded note goes by its own name (" + C.name[C.at.get("VXX")] + ")");
    check(/^\d{4}-\d\d-\d\d$/.test(C.day), "the list says the day it was made (" + C.day + ")");
    var stated = S.about(C); check(/20\d\d/.test(stated) && /companies/.test(stated), "and the page can say so: " + stated);
    check(/20\d\d/.test(find("ZZZQ.DE").rows[0].name), "a ticker that is not in it is said with its date (" + find("ZZZQ.DE").rows[0].name + ")");
    var later = find("AAPL", { now: Date.parse(C.day) + 400 * 864e5 }), sooner = find("AAPL", { now: Date.parse(C.day) + 300 * 864e5 });
    check(later.rows.filter(function (x) { return /changed hands/.test(x.name); }).length === 1 && /changed hands/.test(later.rows[0].name), "a list older than a year says once that a ticker may have changed hands (" + later.rows[0].name + ")");
    check(!sooner.rows.some(function (x) { return /changed hands/.test(x.name); }) && later.rows[0].open.name === "Apple Inc.", "a younger one does not, and the name that opens stays clean");

    // ---------- one row per card, and the list with Windows line ends ----------
    var win = S.companies(text.replace(/\r?\n/g, "\r\n"));
    check(win.n === C.n && win.kind.join("") === C.kind.join("") && win.day === C.day && C.kind[C.at.get("JEPI")] === "e", "line ends of Windows leave every kind as it is");
    ["oil", "crypto", "inflation", "yield curve"].forEach(function (q) {
      var names = find(q).rows.filter(function (r) { return r.kind === "Card"; }).map(function (r) { return r.same + " " + r.label + " " + (r.about || ""); });
      check(names.length && new Set(names).size === names.length, "“" + q + "”: a card on several pages is one row (" + names.join(", ") + ")");
    });
    var tanker = find("oil tanker transits").rows.filter(function (r) { return /^Oil tanker transits/.test(r.label); });
    check(tanker.length === 1 && /· also on \d other pages$|· also on /.test(tanker[0].where), "and says where else it is (" + tanker.map(function (r) { return r.where; }) + ")");
    var lib = [["b", "ECB", 9], ["b", "FRED", 1e6], ["b", "Fed", 4]].map(function (x) { return { b: { id: x[0] }, d: { widgetId: x[1], name: "Yield Curve" }, src: x[1], at: x[2], area: null }; });
    same(S.widgets(lib, "yield curve").map(function (r) { return r.entry.src; }), ["Fed", "ECB", "FRED"], "Add widget: among equal names the one the terminal shows first leads");

    // ---------- a company and a request ----------
    function first(q, more) { var r = find(q, more); return r.first; }
    function lead(q, key, opens, about) {
      var r = find(q), top = r.rows[0], e = top && S.entry(top);
      check(r.first === key && (!opens || goes(top) === opens), "“" + q + "”: " + key + (opens ? " on " + opens : "") + " (got " + r.first + " on " + goes(top) + ")");
      if (about) check(e && e.jump && e.jump.value === about, "“" + q + "” opens for " + about + " (got " + (e && e.jump && e.jump.value) + ")");
    }
    var PRICE = "/card:d:eq-company/price-peers#x_chart|pct";
    lead("jpm price", "ask:JPM" + PRICE, "d:eq-company/price-peers", "JPM");
    lead("price jpm", "ask:JPM" + PRICE, "d:eq-company/price-peers", "JPM");
    lead("price of jpm", "ask:JPM" + PRICE, "d:eq-company/price-peers", "JPM");
    lead("jpmorgan price", "ask:JPM" + PRICE, "d:eq-company/price-peers", "JPM");
    lead("chart of jpm price", "ask:JPM" + PRICE, "d:eq-company/price-peers", "JPM");
    lead("apple transcript", "ask:AAPL/card:d:eq-company/estimates#x_earnings_transcript", "d:eq-company/estimates", "AAPL");
    lead("nvidia segments", "ask:NVDA/card:d:eq-company/segments#x_segments", "d:eq-company/segments", "NVDA");
    lead("microsoft balance sheet", "ask:MSFT/card:d:eq-company/financials#x_financials_balance", "d:eq-company/financials", "MSFT");
    lead("brk.b price", "ask:BRK-B" + PRICE, "d:eq-company/price-peers", "BRK-B");
    lead("spy holdings", "ask:SPY/card:d:etfs/etf-profile#etf_holdings_tmx_obb", "d:etfs/etf-profile", "SPY");
    lead("^gspc price", "ask:^GSPC/card:d:markets/chart#x_chart|pct", "d:markets/chart", "^GSPC");
    lead("germany inflation", "ask:germany/card:d:macro-country/snapshot#economy_cpi_oecd_obb", "d:macro-country/snapshot", "germany");
    lead("japanese yield curve", "ask:japan/card:d:rates/by-country#x_yield_curves", "d:rates/by-country", "japan");
    lead("us inflation", "tab:d:macro-us/inflation", "d:macro-us/inflation");
    // the company never changes by itself
    var r = find("jpmorgn price");
    check(r.first === null && r.hint, "a misspelt company with a request opens nothing by itself (got " + r.first + ")");
    r = find("jpm blorp");
    check(r.first === null && r.rows[0] && r.rows[0].key === "sym:JPM" && /blorp/.test(r.hint), "an unknown request keeps the company and says what was not found (" + (r.rows[0] && r.rows[0].key) + ", " + r.hint + ")");
    r = find("shell price");
    check(r.first === null && r.rows.length > 1 && r.rows.slice(0, 2).map(function (x) { return x.open.pick[1]; }).sort().join() === "SHEL,SHEL.L", "two listings of one company are both shown and neither is taken (" + r.rows.slice(0, 2).map(function (x) { return x.key; }) + ")");
    ["gold etf", "corporate debt", "oil news", "gold price", "bank stocks", "global growth", "energy stocks", "world news", "data status", "credit default swaps", "real estate prices"].forEach(function (q) {
      var x = find(q).rows[0];
      check(!x || !/^(cmd|ask):/.test(x.key), "“" + q + "” is not read as a company and a request (got " + (x && x.key) + ")");
    });
    ["jpm price", "nvda segments", "aapl transcript", "germany inflation", "LOW FA"].forEach(function (q) {
      var x = find(q).rows[0], e = S.entry(x);
      check((show(x).indexOf(e.jump.value) >= 0 || /germany/i.test(show(x))), "“" + q + "”: the row names what it opens for (" + show(x) + ")");
    });
    // a card on its own opens with the company the page is on, and says so
    r = find("13f holders").rows[0];
    check(r.about === "NVDA" && r.open.pick[1] === "NVDA", "a company card names the company it will open with (" + r.about + ")");
    r = find("Unknown Corp ABCDE FA");
    check(!r.rows.some(function (x) { return /^cmd:/.test(x.key); }), "a sentence that ends in a code is not a command");
    r = find("abcd fa").rows[0];
    check(r && r.key === "cmd:ABCD FA" && r.guess, "a command for a ticker this computer does not know is marked as such");

    // ---------- tickers ----------
    [["brk.b", "BRK-B"], ["$corn", "CORN"], ["$cash", "CASH"], ["volv b", "VOLV-B.ST"], ["7203", "7203.T"], ["TSX:RY", "RY.TO"], ["LON:SHEL", "SHEL.L"], ["7203 JP", "7203.T"], ["ry.to", "RY.TO"], ["eurusd=x", "EURUSD=X"]].forEach(function (x) {
      same(first(x[0]), "sym:" + x[1], x[0] + " is " + x[1]);
    });
    r = find("ZZZQ.DE");
    check(r.first === "sym:ZZZQ.DE" && r.rows[0].guess && /typed/.test(r.rows[0].name), "a full foreign ticker that is not listed here opens as typed, and says so");
    ["XYZQ", "Blorpex", "xyzq"].forEach(function (q) { check(first(q) === null, "“" + q + "” is not opened as a ticker by itself (got " + first(q) + ")"); });
    check(!find("US0378331009").rows.length && /ISIN/.test(find("US0378331009").hint), "an ISIN with a wrong last digit is refused with the reason");
    check(!find("ZZ10Y").rows.length && find("ZZ10Y").hint, "a yield nobody has is refused with the reason");
    ["constructor", "__proto__", "hasOwnProperty fa", "toString", "valueOf price"].forEach(function (q) { var x = find(q); check(x.first === null || /^(card|tab|sym):/.test(x.first), q + " is only a word"); });
    var long = find(new Array(301).join("x"));
    check(!long.rows.length && !long.ask && long.hint, "a very long text is refused and not offered to anybody");

    // ---------- yields said in words ----------
    [["us 10 year", "US10Y"], ["10 year bund", "DE10Y"], ["germany 2 year yield", "DE2Y"], ["japan 10y", "JP10Y"], ["10 year treasury yield", "US10Y"], ["uk 10 year gilt", "UK10Y"], ["us 30 year bond", "US30Y"], ["10y", "US10Y"]].forEach(function (x) {
      same(first(x[0]), "yld:" + x[1], x[0] + " is " + x[1]);
    });
    check(first("us 10 year inflation") !== "yld:US10Y" && first("30 year mortgage") !== "yld:US30Y", "a maturity with another subject is not a yield");

    // ---------- Congress ----------
    same([S.congress(Date.UTC(2027, 0, 2)).n, S.congress(Date.UTC(2027, 0, 3)).n, S.congress(Date.UTC(2026, 11, 28)).n], [119, 120, 119], "the Congress changes on 3 January of an odd year");
    r = find("H.R. 1", { now: Date.UTC(2027, 0, 20) });
    check(r.rows[0].name.indexOf("119th Congress") === 0 && r.rows[1].name.indexOf("120th Congress") === 0, "both Congresses are named (" + r.rows[0].name + " / " + r.rows[1].name + ")");
    same(first("H.R. 1", { now: Date.UTC(2027, 5, 1) }), "bill:120-hr-1", "after its first months the sitting Congress comes first");
    same(first("H.R. 1", { now: Date.UTC(2027, 0, 20), bills: function (id) { return id === "120-hr-1"; } }), "bill:120-hr-1", "a bill known to exist in the new Congress comes first at once");
    same(first("S. 1"), "bill:119-s-1", "a Senate bill");

    // ---------- order ----------
    same(first("ko", { recent: ["KOF"], lists: ["KOF"] }), "sym:KO", "recent and listed securities never beat an exact ticker");
    var near = find("bank of", { lists: ["BMO"] }).rows.filter(function (x) { return x.open.symbol; })[0];
    same(near && near.open.symbol, "BMO", "among equal matches a security on a list comes first");
    D.queries.forEach(function (c) {
      var x = find(c.q), by = {};
      x.rows.forEach(function (y) { by[y.key] = (by[y.key] || 0) + 1; });
      if (x.rows.length > 12 || Object.keys(by).some(function (k) { return by[k] > 1; })) check(false, "“" + c.q + "”: at most 12 rows, each once (" + x.rows.length + ")");
    });
    check(find("a").rows.length <= 12, "never more than 12 rows");
    var unsaid = [];
    D.queries.forEach(function (c) { find(c.q).rows.forEach(function (x) { if (!x.where || !x.kind || !x.label) unsaid.push(c.q + " " + x.key); }); });
    check(!unsaid.length, "every row says what it is and where it leads: " + unsaid.slice(0, 5).join(", "));

    // ---------- actions ----------
    check(find(">").rows.length >= 10 && find(">").rows.every(function (x) { return x.open.action; }), "> alone lists the actions");
    check(find("> nvda").rows.length === 0 && find("> nvda").hint, "> finds actions only");
    check(S.entry(find("> restart").rows[0]).action === "restart", "an action comes back as its name for the page to run");

    // ---------- another script, and full-width letters ----------
    r = find("ＮＶＤＡ");
    check(r.first === null && r.rows[0] && r.rows[0].key === "sym:NVDA" && /NVDA/.test(r.hint), "full-width letters are read as NVDA and wait for a confirmation");
    same(S.words("Türkiye São Paulo"), ["turkiye", "sao", "paulo"], "Latin accents are ignored");
    check(S.words("ガス")[0] === "ガス", "marks of other scripts are kept (" + S.words("ガス") + ")");

    // ---------- lists ----------
    function list(t) { return S.list(C, t); }
    var L = list("AAPL, msft\nNVDA");
    same(L && L.symbols, ["AAPL", "MSFT", "NVDA"], "commas and lines");
    same(list("AAPL MSFT BRK.B").symbols, ["AAPL", "MSFT", "BRK-B"], "spaces, when all are tickers in capitals");
    L = list("AAPL;AAPL;ZZZZQ;MSFT");
    same([L.symbols, L.repeated, L.unknown], [["AAPL", "MSFT"], 1, ["ZZZZQ"]], "repeats and unknown words are reported");
    L = list("Ticker\tQty\tCost\nAAPL\t500\t182.5\nSHEL.L\t1200\t24.1\nDE\t30\t400");
    same([L.symbols, L.columns, JSON.stringify(L).indexOf("182.5") < 0 && JSON.stringify(L).indexOf("1200") < 0], [["AAPL", "SHEL.L", "DE"], 3, true], "a table gives its ticker column, and nothing of quantities or costs");
    L = list("Name,Symbol,Shares\nApple,AAPL,500\nMicrosoft,MSFT,20");
    same([L && L.symbols, L && L.column], [["AAPL", "MSFT"], 1], "the ticker column need not be the first");
    [["BERKSHIRE HATHAWAY", "a name in capitals"], ["BANK OF CANADA", "a name in capitals with ordinary words"], ["jpm price", "a question"], ["oil, gas and power", "a phrase with a comma"], ["AAPL", "one ticker"], ["Apple Inc., Cupertino", "an address"], ["", "nothing"]].forEach(function (x) {
      check(!list(x[0]), "not a list: " + x[1] + " (" + JSON.stringify(list(x[0])) + ")");
    });
    L = list(C.sym.slice(0, 95).join("\n"));
    same([L.symbols.length, L.over], [95, 15], "more than 80 tickers are counted, not cut in silence");
    r = find("AAPL, MSFT, NVDA");
    check(r.first === "list:AAPL,MSFT,NVDA" && S.entry(r.rows[0]).list.symbols.length === 3, "a pasted list leads to its review (got " + r.first + ")");
    check(!r.ask || r.ask.open.wide === "AAPL, MSFT, NVDA", "a pasted list is sent nowhere by itself");
    same(find("Ticker\tQty\nAAPL\t500\nMSFT\t20").ask, null, "a pasted table is not offered for a lookup elsewhere");

    // ---------- what Enter may open ----------
    function choice(more) { return S.choice({ find: function (q) { return find(q, Object.assign({ empty: [{ key: "sym:KO", kind: "Recent", label: "KO", open: { symbol: "KO" } }] }, more)); } }); }
    function names(m) { return m.all().map(function (x) { return x.key; }); }
    var KEY = { key: "Enter", keyCode: 13 };
    var REMOTE = { early: [{ symbol: "ZZZA", name: "Zed A", exchange: "X", type: "equity" }, { symbol: "ZZZB", name: "Zed B", exchange: "X", type: "equity" }], late: [{ symbol: "AAAA", name: "Other", exchange: "X", type: "equity" }] };
    ["S001", "S022", "S051", "S065", "S083", "S105", "S108", "S119", "S129", "S143"].forEach(function (id) {
      var c = D.queries.filter(function (x) { return x.id === id; })[0];
      [["reply", 0], ["reply after a move", 1], ["failure", 2], ["old reply", 3]].forEach(function (how) {
        var m = choice(), n;
        for (n = 1; n <= c.q.length; n++) m.type(c.q.slice(0, n));
        same(m.key, c.first, id + " " + how[0] + ": the right row is chosen before any reply");
        if (how[1] === 1) m.move(1);
        var before = m.key, was = names(m), token = m.ask();
        if (how[1] === 3) {
          m.type(c.q + "x"); m.type(c.q);
          before = m.key; was = names(m);
          check(m.answer(token, S.found(REMOTE.late)) === false, id + ": an answer to an earlier text is dropped");
        } else check(m.answer(token, how[1] === 2 ? null : S.found(REMOTE.early)) === true, id + " " + how[0] + ": taken");
        same([m.key, names(m).slice(0, was.length)], [before, was], id + " " + how[0] + ": the chosen row and the rows above stay");
        if (how[1] === 2) check(/not available/.test(m.hint) && m.rows.length, id + ": a failed lookup says so and keeps the matches");
        if (before === "ask:wide") return;                          // the only other row there is
        var chosen = m.all().filter(function (x) { return x.key === before; })[0];
        if (chosen.open.lookup) {                                    // an ID that only the lookup can name: answered once, it has nothing more to open
          check(how[1] === 3 || how[1] === 2 ? m.enter(KEY).key === before && m.open : m.enter(KEY) === null && m.open, id + " " + how[0] + ": Enter asks outside once, and again only after a failure");
          return;
        }
        var row = m.enter(KEY);
        if (id === "S143") { check(row === null && m.asking === (how[1] === 1 ? m.asking : before), id + ": the first Enter only asks"); if (how[1] !== 1) row = m.enter(KEY); }
        check(how[1] === 1 && id === "S143" || (row && row.key === before), id + " " + how[0] + ": Enter opens the row that was chosen (" + (row && row.key) + ")");
        check(m.enter(KEY) === null && !m.open, id + ": and only once");
      });
    });
    var m = choice();
    m.type("ZZZQ.DE"); var tk = m.ask(), where = names(m).indexOf("sym:ZZZQ.DE");
    m.answer(tk, S.found([{ symbol: "ZZZQ.DE", name: "Zeta Q AG", exchange: "XETRA", type: "equity" }, { symbol: "ZZZQ.F", name: "Zeta Q AG", exchange: "Frankfurt", type: "equity" }]));
    same([m.all()[where].name, m.key, names(m)[names(m).length - 1]], ["Zeta Q AG", "sym:ZZZQ.DE", "sym:ZZZQ.F"], "a lookup fills in the name of the row that is there, and adds the rest below");
    m = choice(); m.type("US0378331005"); tk = m.ask();
    m.answer(tk, S.found([{ symbol: "AAPL", name: "Apple Inc.", exchange: "NASDAQ", type: "equity" }]));
    same([m.key, m.rows[0].label, m.more.length], ["isin:US0378331005", "AAPL", 0], "an ID that names one security becomes that security, in its place");
    same(S.entry(m.enter(KEY)).sec.symbol, "AAPL", "and Enter opens it");
    m = choice(); m.type("toyota"); tk = m.ask();
    m.answer(tk, S.found(Array.from({ length: 20 }, function (_, i) { return { symbol: "Q" + i + "X", name: "n", type: "equity" }; })));
    check(m.more.length === 7, "a lookup adds at most seven rows");

    m = choice(); m.type("");
    check(m.open && m.rows.length === 1 && m.key === null && m.enter(KEY) === null, "an empty box shows recent places and Enter opens none of them");
    m.move(1); check(m.key === "sym:KO" && m.enter(KEY).key === "sym:KO", "until one is chosen with the arrows");
    m = choice(); m.type("   "); check(m.key === null && m.enter(KEY) === null, "spaces are an empty box");
    m = choice(); m.type("NVDA"); m.type("");
    check(m.enter(KEY) === null, "nothing is left for Enter after the text is deleted");
    m = choice(); m.type("NVDA"); m.clear();
    check(m.enter(KEY) === null && !m.rows.length && !m.open, "nothing is left for Enter after Escape");
    m.move(1); check(m.key === null, "arrows do nothing on a closed list");
    m = choice(); m.type("NVDA"); m.hide();
    check(m.enter(KEY) === null && m.key === null, "a list that lost its place on screen opens nothing");
    m.show(); check(m.key === "sym:NVDA" && m.open, "and is there again when it has room");
    m = choice(); m.type("NVDA"); tk = m.ask(); m.clear();
    check(m.answer(tk, S.found(REMOTE.early)) === false && !m.open && m.enter(KEY) === null, "a late answer does not reopen a closed list");
    m = choice(); m.type("NVDA"); tk = m.ask(); m.hide(); m.show();
    check(m.answer(tk, S.found(REMOTE.early)) === false, "nor one that was closed and opened again");
    m = choice(); m.type("oil"); m.move(1); var kept = m.key; m.type("oil");
    same(m.key, kept, "a stray event with the same text keeps the choice");
    m.refresh(); same(m.key, kept, "a rebuilt index keeps the choice");
    m.type("oils"); check(m.key !== null && m.key === find("oils").first, "a changed text starts with its own first match");
    m = choice(); m.type("oil"); m.point("sym:NOPE"); check(m.key === find("oil").first, "pointing at a row that is not there changes nothing");
    m.point(names(m)[2]); check(m.enter(KEY).key === find("oil").rows[2].key, "a row pointed at is the one that opens");

    // hidden and shown again: the row chosen by hand is still the one
    m = choice(); m.type("oil"); m.move(1); kept = m.key; m.hide(); check(m.key === null && m.enter(KEY) === null, "nothing opens while the list is hidden");
    m.show(); same(m.key, kept, "a row chosen with the arrows is still chosen after hide and show");
    m = choice(); m.type("oil"); m.clear(); m.show(); check(!m.open && !m.rows.length, "show does not bring back a list that was closed");
    var bag = [{ key: "a", label: "a", open: {} }, { key: "b", label: "b", open: {} }, { key: "c", label: "c", open: {} }], tick = 1000;
    function changing() { return S.choice({ clock: function () { return tick; }, find: function () { return { rows: bag.slice(), first: bag[0] ? bag[0].key : null, hint: "", ask: { key: "ask:wide", open: { wide: "x" } } }; } }); }
    m = changing(); m.type("x"); m.move(1); m.hide(); bag = [bag[0], bag[2]]; m.show(); check(m.key === null && m.enter(KEY) === null, "one that is gone is not replaced by another");
    // one search, one answer
    m = choice(); m.type("toyota"); m.point("ask:wide"); check(m.enter(KEY).open.wide === "toyota", "Enter on the worldwide row starts a search");
    tk = m.ask(); check(m.enter(KEY) === null && m.ask() === null, "a second Enter while it runs does nothing");
    check(m.answer(tk, S.found([{ symbol: "DUP1", name: "a" }, { symbol: "DUP1", name: "b" }, { symbol: "TM", name: "t" }])) === true, "its answer is taken");
    same(m.more.map(function (x) { return x.key; }), ["sym:DUP1"], "a symbol that comes twice is one row");
    same([m.answer(tk, S.found(REMOTE.early)), m.more.length], [false, 1], "the same token does not answer twice");
    m = choice(); m.type("toyota"); tk = m.ask(); m.answer(tk, null); m.point("ask:wide"); check(m.enter(KEY), "after a failure it can be tried again");
    var guessed = choice(); guessed.type("ZZZQ.DE"); var before = guessed.rows[0]; guessed.answer(guessed.ask(), S.found([{ symbol: "ZZZQ.DE", name: "Zeta Q AG" }])); check(before !== guessed.rows[0] && /typed/.test(before.name), "a row that gets its name is a new row, so a page that compares rows sees it");
    // rows that arrive late: the company list was still loading
    var A = { key: "a", label: "a", open: {} }, B = { key: "b", label: "b", open: {} }, N = { key: "n", label: "n", open: {} }, X = { key: "x", label: "x", open: {} };
    bag = [A, B]; m = changing(); m.type("x"); m.move(1); bag = [N, X, B, A]; m.refresh();
    same([names(m).slice(0, 2), m.key, names(m).length], [["a", "b"], "b", 5], "the chosen row and those above it stay in place, new ones come after");
    bag = [A, B]; m = changing(); m.type("x"); m.press("b"); bag = [N, A]; m.refresh(); same(names(m).slice(0, 2), ["a", "b"], "so does the row under a finger, also when it no longer matches");
    check(m.tap("b", KEY).key === "b", "and the tap opens that row");
    bag = [A, B]; m = changing(); m.type("x"); m.press("b"); m.leave(); bag = [N, A, B]; m.refresh(); same(names(m)[0], "n", "without a finger or a choice the best row comes first");
    bag = [A]; m = changing(); m.type("x"); bag = [N, A]; m.refresh();
    check(m.tap("a", KEY) === null && m.open && m.key === "a", "a row that slid under the finger a moment ago is marked, not opened");
    check(m.tap("a", KEY).key === "a", "the next tap opens it");
    bag = [A]; m = changing(); m.type("x"); bag = [N, A]; m.refresh(); tick += 1000; check(m.tap("n", KEY).key === "n", "and so does one after a moment");
    bag = []; m = changing(); m.type("x"); check(m.key === null, "nothing to choose before the list is read"); bag = [A]; m.refresh(); check(m.key === "a" && m.enter(KEY).key === "a", "then the first good row is chosen");
    bag = [A]; m = changing(); m.type("x"); bag = [N]; m.refresh(); check(m.key === null, "a chosen row that is gone is not swapped for another");
    m = choice(); m.type("dividend stocks"); check(m.enter(KEY) === null && /arrow/.test(m.hint), "Enter without a chosen row says what to do (" + m.hint + ")");

    // Japanese, Chinese, Korean input: the Enter that commits the text is not an Enter
    m = choice(); m.type("NVDA"); m.compose(true); m.type("NVDAに");
    check(m.key === null && m.enter(KEY) === null && m.enter({ key: "Enter", keyCode: 229 }) === null && m.enter({ key: "Enter", isComposing: true }) === null, "nothing opens while an input method is composing");
    m.move(1); check(m.key === null, "nor do its arrow keys move the choice");
    m.compose(false, "NVDA");
    check(m.enter({ key: "Enter", keyCode: 229 }) === null && m.key === "sym:NVDA", "the Enter that commits the text opens nothing");
    check(m.enter(KEY).key === "sym:NVDA", "the next one does");
    m = choice(); m.compose(true); m.type("東"); m.compose(false, "東京");
    check(m.key === null && m.enter(KEY) === null, "a text with no match opens nothing");
    m = choice(); m.type("> stop");
    check(m.enter(KEY) === null && m.asking === "act:stop" && m.enter(Object.assign({ repeat: true }, KEY)) === null && m.asking === "act:stop", "stop asks first, and a held key is not a second Enter");
    m.move(1); check(m.asking === null, "moving away takes the question back");
    m = choice(); m.type("> stop"); m.enter(KEY); m.type("> stop now"); m.type("> stop");
    check(m.enter(KEY) === null, "so does typing");
    check(m.enter(KEY).open.action === "stop", "the second Enter runs it");
    m = choice(); m.type("toyota"); m.all().forEach(function () { m.move(1); });
    check(m.key === "ask:wide" && m.enter(KEY).open.wide === "toyota" && m.open, "the worldwide row starts a lookup and the list stays open");

    // the Add widget dialog: a filter never changes which card is chosen
    var lib = Object.keys(D.defs.x).map(function (w) { return { b: { id: "x" }, d: Object.assign({ widgetId: w }, D.defs.x[w]), src: "Terminal view" }; })
      .concat(Object.keys(D.defs.v5).map(function (w) { return { b: { id: "v5" }, d: Object.assign({ widgetId: w }, D.defs.v5[w]), src: "OpenBB" }; }));
    var pick = S.choice({ find: function () { return { rows: [], first: null }; } });
    pick.replace(S.widgets(lib, "")); check(pick.key === null && pick.enter(KEY) === null, "the dialog starts with no card chosen");
    pick.point("x:x_bdc_soi"); pick.replace(S.widgets(lib, "bdc")); same(pick.key, "x:x_bdc_soi", "a filter that still shows the card keeps it chosen");
    pick.replace(S.widgets(lib, "gamma exposure")); check(pick.key === null && pick.enter(KEY) === null, "a filter that hides it leaves nothing chosen");
    [["bank failures", "x:x_bank_failures"], ["gamma exposure", "x:x_gex_strike"], ["maturity wall", "x:x_debt_maturity_wall"], ["heat map", "x:x_heatmap"], ["who owns treasuries", "x:x_tic_foreign_holders"]].forEach(function (x) {
      var rows = S.widgets(lib, x[0]); same(rows[0] && rows[0].key, x[1], "Add widget, “" + x[0] + "”");
    });
  } catch (e) {
    out.error = String(e && e.stack || e).slice(0, 900);
  } finally {
    if (window.__fcError) out.error = (out.error || "") + " | page: " + window.__fcError;
    await window.fetch("/__result", { method: "POST", body: JSON.stringify(out) });
  }
})();
