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
    var asked = 0, request = T.request, xhr = window.XMLHttpRequest.prototype.send, beacon = navigator.sendBeacon;
    T.request = function () { asked++; return request.apply(this, arguments); };
    window.XMLHttpRequest.prototype.send = function () { asked++; return xhr.apply(this, arguments); };
    navigator.sendBeacon = function () { asked++; return true; };
    D.queries.forEach(function (c) { find(c.q); });
    ["Contoso Holdings", "XYZQ", "7203 JP"].forEach(function (q) { find(q); });
    T.request = request; window.XMLHttpRequest.prototype.send = xhr; navigator.sendBeacon = beacon;
    same(asked, 0, "looking up asks nobody: no request at all");
    var offer = find("toyota").ask;
    check(offer && offer.key === "ask:wide" && /Yahoo Finance/.test(offer.where), "a worldwide lookup is offered and says where the words go");
    check(find("toyota").rows.every(function (r) { return !r.open.wide; }) && find("toyota").first !== "ask:wide", "the offer is never among the matches or preselected");
    check(!find("private research project x1").first && find("private research project x1").ask, "an unknown phrase leaves nothing for Enter, and the offer");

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
