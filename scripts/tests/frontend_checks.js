/*
 * Offline checks for the browser-side helpers (error classifier, redaction, relative dates, CSV cells, layout merge).
 * test_frontend.py runs it in headless Edge (part of `launcher.py test`); it can also be pasted into the console of an
 * open Libre Terminal page (it swaps T.S.state briefly for the view-preference checks and puts it back; nothing is saved).
 * It prints "frontend checks: N passed" or throws on the first failure.
 */
window.__fcPromise = (async function (T) {
  "use strict";
  await T.bootReady;
  var n = 0;
  function ok(cond, what) { if (!cond) throw new Error("FAILED: " + what); n++; }
  if (location.pathname === "/__checks.html")
    ok(window.__earlyReads.length === 0, "scripts read T members before definition: " + window.__earlyReads.join(", "));
  // A real queue against a deterministic server. Each client owns a different live document.
  await (async function () {
    var oldReq = T.request, choose = T.choose, prompts = [], clients = [], writes = 0, lose = false, reject = false;
    var clone = function (v) { return JSON.parse(JSON.stringify(v)); };
    var disk = { v: 4, _rev: 1, ui: { addr: true }, groups: { D: { Symbol: "A" } },
      dashboards: { D: { id: "D", tabs: [{ id: "a", name: "One" }, { id: "b", name: "Two" }] } },
      private: { v: 1, watchlists: [{ id: "a", name: "Alpha", symbols: [] }, { id: "b", name: "Beta", symbols: [] }] } };
    var scope = T.newStateId();
    function tag() { return scope + "." + disk._rev; }
    function response(code, body) { return new Response(JSON.stringify(body), { status: code, headers: { "X-State-Base": tag() } }); }
    function client() {
      var S = { state: clone(disk), dashboardsShown: "built" }, status = document.createElement("div");
      var q = T.stateWriter({ S: S, status: status, serialize: function () {
        if (S.fail) throw Error("serialization");
        return JSON.stringify(S.state);
      }, adopt: function (st) { S.state = st; }, notice: function () {} });
      q.start(S.state, tag()); clients.push(q);
      return { S: S, q: q, status: status };
    }
    try {
      T.choose = async function (msg) { prompts.push(msg); return "mine"; };
      T.request = async function (url, options) {
        if (url !== "/api/state") return oldReq(url, options);
        if (options.method !== "PUT") return response(200, disk);
        if (reject) return response(500, {});
        var obj = JSON.parse(options.body);
        if (options.headers["X-State-Base"] !== tag()) return response(409, { state: disk });
        obj._op = options.headers["X-State-Op"]; obj._rev++; disk = obj; writes++;
        if (lose) { lose = false; throw Error("lost response"); }
        return response(200, { ok: true, rev: disk._rev, op: obj._op });
      };
      for (var phase of ["missing", "bundled", "earlier"]) {
        var preview = client(); preview.S.dashboardsShown = phase; preview.q.mark();
        ok(!await preview.q.flush() && !await preview.q.commit(clone(disk), tag(), "import") && !writes,
          "provisional dashboards refuse saves and imports: " + phase);
        preview.q.close();
      }
      var a = client(), b = client();
      a.S.state.ui.addr = false; b.S.state.ui.density = "compact";
      a.S.state.private.watchlists[0].symbols.push("ONE"); b.S.state.private.watchlists[1].symbols.push("TWO");
      a.S.state.dashboards.D.tabs[0].name = "First"; b.S.state.dashboards.D.tabs[1].name = "Second";
      a.S.state.groups.D.Symbol = "B"; b.S.state.groups.D.Country = "CA";
      a.S.state.dashboards.A = { id: "A" }; b.S.state.dashboards.B = { id: "B" };
      a.q.mark(); b.q.mark(); await a.q.flush(); await b.q.flush(); await b.q.flush();
      ok(!prompts.length && writes === 2 && !disk.ui.addr && disk.ui.density === "compact" &&
        disk.private.watchlists.map(function (l) { return l.symbols[0]; }).join() === "ONE,TWO" &&
        disk.dashboards.D.tabs.map(function (t) { return t.name; }).join() === "First,Second" &&
        disk.dashboards.A && disk.dashboards.B && disk.groups.D.Symbol === "B" && disk.groups.D.Country === "CA",
        "two stale windows retain independent settings, groups, tabs, lists and dashboards");
      a = client(); b = client();
      a.S.state.private.watchlists[1].symbols.push("A"); b.S.state.private.watchlists[1].symbols.push("B");
      a.q.mark(); b.q.mark(); await a.q.flush(); await b.q.flush(); await b.q.flush();
      ok(!prompts.length && writes === 4 && disk.private.watchlists[1].symbols.join() === "TWO,A,B", "both symbols stay, without a question");
      a = client(); b = client();
      a.S.state.private.watchlists[1].name = "Beta A"; b.S.state.private.watchlists[1].name = "Beta B";
      a.q.mark(); b.q.mark(); await a.q.flush(); await b.q.flush(); writes -= 2;
      ok(prompts.length === 1 && prompts[0].includes("“Beta B” here, “Beta A” in the other window") && disk.private.watchlists[1].name === "Beta B",
        "one list renamed twice asks once, with both names");
      b.S.fail = true; b.q.mark(); await b.q.flush();
      ok(b.q.pending() && writes === 4 && /retrying/.test(b.status.textContent), "throw cannot latch saving");
      b.S.fail = false; lose = true; await b.q.flush(); await b.q.flush();
      ok(!b.q.pending() && writes === 5, "lost receipt does not apply twice");
      var change = clone(disk); change.ui.badImport = true;
      reject = true;
      ok(!await b.q.commit(change, tag(), "import"), "failed import never acknowledged");
      reject = false; b.S.state.ui.preference = true; b.q.mark(); await b.q.flush();
      ok(!disk.ui.badImport && disk.ui.preference && !client().S.state.ui.badImport && !client().S.state.ui.badImport,
        "preference and two reopens exclude rejected import");
      b.q.mark(); var early = b.q.flush(); await Promise.resolve();
      b.S.state.ui.more = true; b.q.mark(); await early;
      ok(b.q.pending() && b.status.textContent === "Saving", "old acknowledgement cannot claim latest edit");
      await b.q.flush();
      ok(disk.ui.more && b.status.textContent === "Saved", "latest receipt releases pending state");
    } finally {
      clients.forEach(function (q) { q.close(); });
      T.request = oldReq; T.choose = choose;
    }
  })();

  var slot = T.screenId("desk-a", "screen-a");
  ok(slot === T.screenId("desk-a", "screen-a") && slot !== T.screenId("desk-b", "screen-a") &&
    slot !== T.screenId("desk-a", "screen-b"), "screen slots are independent across desks and stable per card");
  ok(T.discoveryFrame("yfinance_rrg_obb") && T.discoveryFrame("tmx_equity_screener_builder_obb") &&
    !T.discoveryFrame("unknown_obb"), "only discovery frames offer shortlist actions");
  ok(T.payoffExpiry("2027-01-15") && !T.payoffExpiry("2027-02-29") && !T.payoffExpiry("monthly"), "payoff uses real expiry dates");
  ok(T.bankReport("ffiec_ubpr_federal_reserve_obb") && !T.bankReport("ffiec_bhcpr_federal_reserve_obb"), "CERT never drives holding reports");
  ok(T.policyCurrency("germany") === "EUR" && T.policyCurrency("united_states") === "USD" &&
    !T.policyCurrency("sweden"), "only covered OIS currencies, Germany maps to the ECB");
  ok(T.pinnedCurve({ widgetId: "derivatives_futures_curve_yfinance_obb", params: { symbol: "CL" } }), "fixed WTI curve stays independent");
  var billPdf = "https://www.govinfo.gov/content/pkg/BILLS-119hr1enr/pdf/BILLS-119hr1enr.pdf";
  ok(T.billDocument("119-hr-1", billPdf) && !T.billDocument("119-hr-2", billPdf) &&
    !T.billDocument("119-hr-1", billPdf.replace(".gov/", ".gov.example/")), "bill PDF must match package, bill ID and origin");
  // a bill number as people write it, and ids in plain words
  var now = T.billId("H.R. 1").split("-")[0];
  ok(/^1[12]\d$/.test(now) && T.billId("hr1") === now + "-hr-1" && T.billId("s. 5") === now + "-s-5" && T.billId("H.J. Res. 12") === now + "-hjres-12" &&
    T.billId("118-hr-2") === "118-hr-2" && T.billId("119th H.R. 7") === "119-hr-7", "a typed bill number becomes the id the cards use");
  ok(["", null, "farm", "HR", "hr 0", "1", "H.R. 1 farm", "118-xx-2"].every(function (x) { return T.billId(x) === null; }), "words are not a bill number");
  ok(T.billLabel(now + "-hr-1") === "H.R. 1" && T.billLabel("108-sconres-4") === "S.Con.Res. 4 (108th)" && T.billLabel("tariff") === null, "a bill of an earlier Congress says which");
  ok(T.idLabel("vote_id", "119-s-2-340") === "Senate vote 340" && T.idLabel("law_id", "119-162") === "Public Law 119-162" && T.idLabel("amendment_id", "119-samdt-7149") === "S.Amdt. 7149" &&
    T.idLabel("bioguide_id", "R000122") === "" && T.idLabel("symbol", "AAPL") === "AAPL", "ids in card titles read as words, or are left out");
  Object.keys(T.psdCrops).forEach(function (crop, n) {
    var code = ["US", "BR", "AR"][n], place = ["United States", "Brazil", "Argentina"][n];
    var balance = ["Domestic Consumption", "Exports", "Ending Stocks"].map(function (attr, i) {
      return { commodity: T.psdCrops[crop], country: place, attribute: attr, unit: "1000 MT",
        "2024/2025": [80, 20, 10][i], "2025/2026": i === 1 ? null : 10, "2023/2024": 0, "2024": 2 };
    });
    var ratio = T.psdBalance(balance, crop, code)[3];
    ok(ratio.country === place && ratio["2024/2025"] === 10 && ratio["2025/2026"] == null && ratio["2023/2024"] == null && ratio["2024"] == null,
      crop + " stock/use needs complete, matching marketing years and positive total use");
    ok(T.psdBalance(balance, crop, ["BR", "AR", "US"][n]) === balance && T.psdBalance(balance, crop, "00") === balance, "no ratio under another country's name, none for the world");
    balance[0].unit = "MT";
    ok(T.psdBalance(balance, crop, code) === balance, "no mixed-unit ratio for " + crop);
  });
  ok(T.fxPair(T.policyCurrency("germany")) === "EURUSD" && T.fxPair("JPY") === "USDJPY" && !T.fxPair("SOFR"),
    "policy to FX uses the selected currency, never a rate index");
  function cls(msg, ctx) { return T.classifyError(msg, 500, ctx || { source: "FMP", provider: "fmp" }); }

  // ---- redaction (H2)
  ok(T.redact("https://x.com/a?apikey=abcd1234efgh&b=1").indexOf("abcd1234efgh") < 0, "apikey in URL is redacted");
  ok(T.redact('{"api_key": "abcd1234efgh"}').indexOf("abcd1234efgh") < 0, "api_key in JSON is redacted");
  ok(T.redact("token=zzzzzzzzzz") === "token=REDACTED", "token= is redacted");
  ok(T.redact("monkey=banana") === "monkey=banana", "words ending in 'key' are left alone");

  // ---- classifier: one message per category, never raw text
  ok(cls("Missing credential 'benzinga_api_key'. Check https://www.benzinga.com").cls === "key", "missing key");
  ok(/paid Benzinga/.test(cls("Missing credential 'benzinga_api_key'.").text), "paid-only provider says paid");
  ok(/free FRED/.test(cls("Missing credential 'fred_api_key'.").text), "free key says free");
  ok(cls("Unauthorized FMP request -> 402 -> Premium Query Parameter").cls === "paid", "402 is a paid plan");
  ok(cls("cusip: Field required").cls === "input", "pydantic missing field asks for input");
  ok(/Enter Symbol/.test(cls("Error: Symbol is a required field for yFinance.").text), "'X is a required field' asks for X");
  ok(cls("OECD rate limit reached (HTTP 429)").cls === "ratelimit", "429 is a rate limit");
  ok(cls("404 Client Error: Not Found for url: https://mba.tuck.dartmouth.edu/x.zip", { source: "Fama-French" }).cls === "upstream", "upstream 404 is source down, not 'not covered'");
  ok(cls("('Connection aborted.', ConnectionResetError(10054, 'reset'))").cls === "upstream", "connection reset is source down");
  ok(cls("EIA is slow to answer the first request for this dataset. It keeps loading in the background").cls === "slow", "bounded EIA wait");
  ok(cls("No options found for SU.TO", { source: "Cboe", symbol: "SU.TO" }).cls === "covered", "not covered");
  ok(cls("Error: 403", { source: "TreasuryDirect" }).cls === "denied", "403 is access denied");
  ok(cls("Token Required", { source: "IMF", provider: "imf" }).cls !== "key", "keyless provider never invents imf_api_key from Token Required");
  ok(cls("IMF PortWatch upstream server is not answering properly right now (ArcGIS error 499: upstream dataset is restricted)", { source: "IMF", provider: "imf" }).cls === "upstream", "ArcGIS 499 classifies as upstream");
  var bug = cls("KeyError -> 'SIC Code'", { source: "SEC" });
  ok(bug.cls === "bug" && /ref [a-z0-9]{1,6}/.test(bug.text) && bug.text.indexOf("KeyError") < 0, "our bug shows a short ref, not the exception");
  ok(cls("Type a second symbol in 'Compare with'", { userMessage: true }).cls === "message", "terminal views explain themselves");
  ["Missing credential 'x_api_key'", "HTTPError -> 402 for url: https://a.b/c?apikey=SECRETSECRET", "KeyError -> 'x'", "404 Client Error: Not Found for url: https://a.b/c"].forEach(function (m) {
    var c = cls(m);
    ok(!/https?:\/\//.test(c.text + (c.hint || "")), "no URL on a card: " + m);
    ok(!/SECRETSECRET/.test(c.text + (c.hint || "")), "no key on a card: " + m);
  });

  // ---- relative dates in defaults (CFTC last business day, bounded Treasury ranges)
  ok(T.resolveParam("@bday:-1", "2026-11-15T17:00:00Z") === "2026-11-13", "Sunday -> previous Friday");
  ok(T.resolveParam("@bday:-1", "2026-11-17T17:00:00Z") === "2026-11-16", "Tuesday -> Monday");
  (function () {   // review B3: the bulletin's file list asks the provider the card uses (usda), not the widget's stale literal
    var q = T.optionsQuery({ year: "$year", provider: "government_us" }, { year: 2026, provider: "usda" });
    ok(q.year === 2026 && q.provider === "usda", "options query: fixed provider follows the card's provider (B3)");
    var q2 = T.optionsQuery({ symbol: "$symbol", provider: "sec" }, { symbol: "AAPL" });
    ok(q2.symbol === "AAPL" && q2.provider === "sec", "options query: fixed provider kept when the card has none");
  })();
  ok(T.resolveParam("@days:-90", "2026-11-15T17:00:00Z") === "2026-08-17", "90 days back");
  ok(T.resolveParam("AAPL") === "AAPL", "plain values untouched");
  // the sources behind relative dates are U.S. (Treasury, CFTC, Nasdaq calendars): days follow New York, not the PC clock (audit C1)
  ok(T.resolveParam("@bday:-1", "2026-11-17T03:00:00Z") === "2026-11-13", "22:00 Monday in New York (03:00 UTC Tuesday) -> Friday");
  ok(T.resolveParam("@days:0", "2026-11-17T03:00:00Z") === "2026-11-16", "today = New York's date");
  ok(T.resolveParam("@days:0", "2026-07-01T03:30:00Z") === "2026-06-30" && T.marketDate("2026-11-17T05:30:00Z") === "2026-11-17", "summer and winter time");

  // ---- CSV formula injection (L1)
  ok(T.csvCell("=HYPERLINK(1)", ",") === "'=HYPERLINK(1)", "formula text is neutralised");
  ok(T.csvCell("-0.52", ",") === "-0.52" && T.csvCell(-0.52, ",") === "-0.52", "numbers stay numbers");
  ok(T.csvCell("@SUM(A1)", ",") === "'@SUM(A1)", "@ formulas neutralised");

  // ---- layout merge (M7): edited tabs survive a rename via tpl.renamed; unknown edited tabs are kept, marked
  var tpl = { id: "d:x", tabs: [{ id: "oil-gas", name: "Oil & Gas", items: [] }, { id: "power", name: "Power", items: [] }], groups: [], renamed: { oil: "oil-gas" } };
  var saved = { id: "d:x", tabs: [{ id: "oil", name: "Oil", items: [{ uid: "wabc123", x: 0 }], edited: true }, { id: "gone", name: "Gone", items: [{ uid: "wq" }], edited: true },
    { id: "u-k3j2", name: "Mine", items: [], edited: true }], groups: [] };
  var d = T.mergeDashboard(tpl, saved);
  ok(d.tabs[0].id === "oil-gas" && d.tabs[0].items.length === 1, "renamed tab keeps the user's edits");
  ok(d.tabs.some(function (t) { return /from an older layout/.test(t.name); }), "orphaned edited tab is kept and marked");
  ok(d.tabs.some(function (t) { return t.id === "u-k3j2"; }), "user tab kept");
  ok(d.tabs.filter(function (t) { return t.id === "power"; }).length === 1, "untouched template tab present once");

  // ---- sources (package 2): plain provider names, compact header label, one source line for charts and exports
  ok(T.providerName({ params: [{ paramName: "provider", value: "yfinance" }], source: ["yFinance"] }) === "Yahoo Finance", "yfinance shows as Yahoo Finance");
  ok(T.providerName({ params: [], source: ["UN Global Platform; [IMF PortWatch](portwatch.imf.org)"] }) === "IMF PortWatch", "markdown and prefixes stripped");
  ok(T.providerName({ params: [], source: ["Custom"], endpoint: "/api/v1/fred/economy/release_table" }) === "FRED", "'Custom' falls back to the route's namespace");
  ok(T.sourceLabel([{ name: "FRED" }, { name: "FRED" }, { name: "U.S. EIA" }]) === "FRED · U.S. EIA", "header label: distinct names");
  ok(T.sourceLabel([{ name: "A" }, { name: "B" }, { name: "C" }, { name: "D" }]) === "A · B +2", "header label: long lists shortened");
  ok(T.sourceLine([{ name: "FRED", detail: "UNRATE: Unemployment Rate" }, { name: "FRED", detail: "U6RATE" }]) === "Source: FRED (UNRATE, U6RATE)", "source line lists series ids");
  // ---- market routing (options, ETF holdings, short interest)
  ok(T.marketOf("AAPL") === "us" && T.marketOf("BRK.B") === "us" && T.marketOf("SU.TO") === "ca" && T.marketOf("BTC-USD") === "crypto" && T.marketOf("SAP.DE") === "other", "markets");
  // any coin quoted against a currency or a coin is crypto, not a U.S. listing routed to Cboe/SEC (audit C3); share classes stay U.S.
  ok(T.marketOf("LTC-USD") === "crypto" && T.marketOf("ETH-EUR") === "crypto" && T.marketOf("AVAX-USDC") === "crypto" && T.marketOf("ETH") === "crypto", "crypto pairs beyond the major coins");
  ok(T.marketOf("BRK-B") === "us" && T.marketOf("BF-B") === "us" && T.marketOf("MOG-A") === "us" && T.marketOf("SPY") === "us", "share classes and plain tickers stay U.S.");
  ok(T.symbolFor("RY.TO", "tmx") === "RY" && T.symbolFor("VOLV-B.ST", "nordic") === "VOLV B" && T.symbolFor("NOKIA.HE", "nordic") === "NOKIA" && T.symbolFor("BTC-USD", "crypto_base") === "BTC" && T.symbolFor("AAPL") === "AAPL", "symbol as each source wants it");

  // ---- package 3: column formats, default columns, merged tabs
  function settled(field, vals) { var c = { field: field, type: "number", def: { field: field } }; T.settleColumn(c, vals.map(function (v) { var r = {}; r[field] = v; return r; })); return c.def; }
  // units are declared (terminal/columns.py UNITS), never guessed from the day's values (audit A1)
  function declared(field, f, vals) { var c = { field: field, type: "number", def: Object.assign({ field: field }, f) }; T.settleColumn(c, vals.map(function (v) { var r = {}; r[field] = v; return r; })); return c.def; }
  var frac = declared("ytd_return", { formatterFn: "normalizedPercent", decimalPlaces: 2 }, [2.0762, 0.7874]);
  ok(T.fmtNum(2.0762, frac) === "207.62%" && T.fmtNum(0.7874, frac) === "78.74%", "declared fraction: 2.0762 reads 207.62%, 0.7874 reads 78.74%");
  ok(T.fmtNum(2.08, frac) === "208.00%" && T.fmtNum(0.79, frac) === "79.00%", "declared fraction above 150% stays a percent");
  var usd = declared("eps_surprise", { decimalPlaces: 2 }, [-0.05, 0.25]);
  ok(T.fmtNum(-0.05, usd) === "-0.05" && T.fmtNum(0.25, usd) === "0.25", "EPS surprise in dollars: no % sign");
  var pct = declared("percent_change", { formatterFn: "percent", decimalPlaces: 2 }, [0.3, 15.21]);
  ok(T.fmtNum(0.3, pct) === "0.30%" && T.fmtNum(15.21, pct) === "15.21%", "declared percent: 0.3 reads 0.30%");
  var dayA = settled("ytd_return", [2.0762, 1.9598, 1.5704]), dayB = settled("ytd_return", [0.45, 0.31, -0.12]);
  ok(!dayA.formatterFn && !dayB.formatterFn && T.fmtNum(2.0762, dayA) === "2.08" && T.fmtNum(0.45, dayB) === "0.4500", "undeclared column: same unit (raw) whatever the values");
  ok(T.fmtNum(-0.05, settled("eps_surprise", [-0.05, 0.25, -0.06])).indexOf("%") < 0, "undeclared surprise is never a percent");
  ok(T.fmtNum(-0.18, settled("revenue_growth", [-0.18, 0.0253, 0.31])) === "-0.1800", "undeclared growth: raw number, no % sign");
  ok(!settled("high_yield", [8.66, 8.71]).suffix && T.fmtNum(8.71, settled("high_yield", [8.66, 8.71])) === "8.71", "undeclared yield: no % added from the values");
  // a hidden column marked showIfAny appears only when some row fills it (board "Last trade" for stale rows, audit A17)
  var sdefs = [{ field: "a", cellDataType: "number" }, { field: "stale", cellDataType: "text", hide: true, showIfAny: true }, { field: "note", cellDataType: "text", hide: true }];
  var quiet = T.table(document.createElement("div"), { data: [{ a: 1, note: "x" }, { a: 2 }], colDefs: sdefs, curated: true });
  var loud = T.table(document.createElement("div"), { data: [{ a: 1, stale: "2026-10-20", note: "x" }, { a: 2 }], colDefs: sdefs, curated: true });
  ok(quiet.shownFields().indexOf("stale") < 0 && loud.shownFields().indexOf("stale") >= 0, "showIfAny: shown only when a row has a value");
  ok(loud.shownFields().indexOf("note") < 0, "a plain hidden column stays hidden");
  // Stage 3 T1-2: a calendar with nothing from today on keeps its past rows but says the source has not moved on
  var calDefs = [{ field: "auction_date", cellDataType: "date" }, { field: "security_term", cellDataType: "text" }], lastSeen = null, upSeen = null;
  T.table(document.createElement("div"), { data: [{ auction_date: "2020-10-22", security_term: "4-Week" }, { auction_date: "2020-10-29", security_term: "7-Year" }],
    colDefs: calDefs, calendar: true, onNoUpcoming: function (d) { lastSeen = d; } });
  T.table(document.createElement("div"), { data: [{ auction_date: "2020-10-22", security_term: "4-Week" }, { auction_date: "2999-01-01", security_term: "7-Year" }],
    colDefs: calDefs, calendar: true, onNoUpcoming: function (d) { upSeen = d; } });
  ok(lastSeen === "2020-10-29" && upSeen === null, "calendar with no upcoming row reports the latest listed date; one with an upcoming row does not");
  // review A3: TMX statements start with a "Reported Currency: CAD" row; the year column is still amounts, in one scale
  var stDiv = document.createElement("div");
  T.table(stDiv, { data: [{ Item: "Reported Currency", "2024-12-31": "CAD" }, { Item: "Net Income", "2024-12-31": 375000000 },
    { Item: "Depreciation", "2024-12-31": 5041000000 }, { Item: "Capex", "2024-12-31": -4581000000 }] });
  var stText = stDiv.textContent;
  ok(stText.indexOf("0.38B") >= 0 && stText.indexOf("5.04B") >= 0 && stText.indexOf("375,000,000") < 0 && stText.indexOf("CAD") >= 0,
    "statement column with a currency row: one scale (0.38B beside 5.04B), currency text kept");
  // review A5: OECD states the unit per row (y/y fraction x100 vs index level)
  var oDiv = document.createElement("div");
  T.table(oDiv, { data: [{ date: "2025-11-01", value: 0.009, unit: "Year-over-year (YOY) percent change", unit_multiplier: 100 },
    { date: "2025-12-01", value: 0.007919967, unit: "Year-over-year (YOY) percent change", unit_multiplier: 100 }] });
  ok(oDiv.textContent.indexOf("0.79%") >= 0 && oDiv.textContent.indexOf("0.0079") < 0, "OECD y/y row: 0.0079 shown as 0.79%");
  var iDiv = document.createElement("div");
  T.table(iDiv, { data: [{ date: "2025-12-01", value: 121.4451, unit: "Index", unit_multiplier: 1 }] });
  ok(iDiv.textContent.indexOf("121.45") >= 0 && iDiv.textContent.indexOf("%") < 0, "OECD index row: a level, no percent");
  var big = settled("market_cap", [3.2e8, 1.57e9, 2.4e9, 9e9]);
  ok(T.fmtNum(3.2e8, big) === "0.32B" && T.fmtNum(1.57e9, big) === "1.57B", "one unit per column (bn)");
  ok(T.fmtNum(1558059, settled("eventid", [1558059, 1558060])) === "1558059", "ids without separators");
  ok(T.fmtNum(-0.18, settled("change", [-0.18, 11.5, 0.63])) === "-0.18", "price changes at 2 decimals");
  var penny = settled("price", [0.0134, 0.21, 12.5, 88.1, 0.0002]);
  ok([0.0134, 0.21, 12.5, 0.0002].map(function (v) { return T.fmtNum(v, penny); }).join() === "0.0134,0.21,12.50,0.0002", "a penny price keeps the digits it trades in, a bid of 0.21 stays 0.21");
  ok(["soft_commodities", "new_york", "most_active_share_volume", "district_of_columbia", "5_factors", "stocks", "etf", "annual_return"].map(function (v) { return T.sayWord(v, "asset_class"); }).join("|") ===
    "Soft Commodities|New York|Most Active Share Volume|District of Columbia|5 Factors|Stocks|ETF|Annual Return", "a code word is read out as words");
  ok(["AAPL", "A sentence.", "1d", "10-K", "", "FY"].every(function (v) { return T.sayWord(v, "x") === ""; }) && T.sayWord("usde", "currency") === "" && T.sayWord("cbo", "exchange") === "", "a code is not read out");
  var told = { paramName: "transform", description: "Transformation\n   pch = Percent Change\n   log = Natural Log", options: [{ label: "pch", value: "pch" }, { label: "Own", value: "log" }] };
  T.sayOptions(told);
  ok(told.options[0].label === "Percent Change" && told.options[0].value === "pch" && told.options[1].label === "Own", "a choice is named by the source's own list of codes, its value stays");
  var periods = T.buildColumns([{ item: "Cash", "2024-12-31": 1.2e12, "2025-12-31": 2.5e9 }, { item: "Debt", "2024-12-31": 2.4e12, "2025-12-31": 3.5e9 }], null).filter(function (c) { return /^20/.test(c.field); });
  var score = { field: "large_specs_score", type: "number", def: { field: "large_specs_score", formatterFn: "none", decimalPlaces: 1 } };
  T.settleColumn(score, [{ large_specs_score: 34.8 }, { large_specs_score: 100 }]);
  ok(T.fmtNum(100, score.def) === "100.0" && T.fmtNum(34.8, score.def) === "34.8", "a score of 100 beside 34.8 reads 100.0");
  var moves = T.buildColumns([{ price: 340.24, change: 0.2592, funding_to_date: 189069705216, fund: "N/A" }, { price: 0.0389, change: 0.0058, funding_to_date: 25551167488, fund: "N/A" }], null);
  var by = {}; moves.forEach(function (c) { by[c.field] = c.def; });
  ok(by.change.decimalPlaces === 2 && by.change.byPrice === "price" && by.funding_to_date.scaleUnit === "B" && !by.fund, "a change is written like its price, funding to date is an amount, a column of N/A is left out");
  var report = T.buildColumns([{ label: "Net income", "2026-09-30": 26.88e9 }, { label: "Return", "2026-09-30": 2.59 }, { label: "Margin", "2026-09-30": 1.77 }], null)[1].def;
  ok(T.fmtNum(26.88e9, report) === "26.88B" && T.fmtNum(2.59, report) === "2.59", "amounts and ratios in one report column: 26.88B above 2.59");
  var twin = { yaxis: {}, yaxis2: { overlaying: "y", showgrid: false }, yaxis3: { overlaying: "y", tickmode: "sync" } }; T.ownTicks(twin);
  ok(twin.yaxis2.tickmode === "auto" && twin.yaxis2.nticks === 5 && !twin.yaxis.tickmode && twin.yaxis3.tickmode === "sync", "a second scale has round figures of its own");
  ok(periods.length === 2 && periods.every(function (c) { return c.def.scaleUnit === "B"; }), "the periods of one statement share one unit");
  ok(T.prettyField("percent_change") === "Change %" && T.prettyField("ma_200") === "200-day MA" && T.prettyField("year_10") === "10Y", "readable headers");
  var rows = []; for (var i = 0; i < 12; i++) rows.push({ date: "2026-01-" + (10 + i), symbol: "X", a: i, b: i * 2, c: i, d: i, e: i, f: i, g: i, h: i, k: i, l: i, url: "https://x.com/" + i });
  var tv = T.table(document.createElement("div"), { data: rows });
  ok(tv.shownFields().length === 10 && tv.shownFields().indexOf("symbol") < 0 && tv.shownFields().indexOf("url") < 0, "generic list: ten columns, no constant or link columns");
  ok(tv.toCSV(",").split("\r\n")[1].indexOf("2026-01-21") === 0, "dated list opens newest first");
  tv.setColumns(["date", "url"]); ok(tv.shownFields().join() === "date,url", "user column pick");
  var crv = T.table(document.createElement("div"), { data: [{ expiration: "2027-03", price: 3 }, { expiration: "2026-12", price: 1 }, { expiration: "2027-01", price: 2 }] });
  ok(crv.toCSV(",").split("\r\n")[1].indexOf("2026-12") === 0, "curve opens by expiry, nearest first");
  // ---- a column whose rows carry different units (board: returns in %, yield rows in bp; audit C1)
  var BPF = { formatterFn: "int", suffix: " bp", decimalPlaces: null, heatScale: 25 };
  var bdefs = [{ field: "name", headerName: "Name", cellDataType: "text" }, { field: "m1", headerName: "1M", cellDataType: "number", formatterFn: "normalizedPercent", renderFn: "heat" },
    { field: "chg", headerName: "Chg", cellDataType: "number" }];
  var brows = [{ name: "S&P 500", m1: -0.042, chg: -60.1 }, { name: "US 10Y", m1: 12, chg: 3, _fmt: { m1: BPF, chg: BPF } },
    { name: "Gold", m1: 0.031, chg: 12.5 }, { name: "US 2Y", m1: -30, chg: -1, _fmt: { m1: BPF, chg: BPF } }, { name: "Oil", m1: null, chg: 0.4 }];
  function names(tv) { return tv.toCSV(",").split("\r\n").slice(1).map(function (l) { return l.split(",")[0]; }).join("|"); }
  var bdesc = T.table(document.createElement("div"), { data: brows, colDefs: bdefs, curated: true, sort: "m1:desc" });
  ok(names(bdesc) === "Gold|S&P 500|US 10Y|US 2Y|Oil", "sort desc: percent rows ranked together, then the bp rows, empties last (was 10Y +12 bp above Gold +3.1%)");
  ok(names(T.table(document.createElement("div"), { data: brows, colDefs: bdefs, curated: true, sort: "m1:asc" })) === "S&P 500|Gold|US 2Y|US 10Y|Oil", "sort asc keeps the unit groups");
  var mb = ["tips_gt_6_years_lt_11_years", "tips_gt_11_years", "coupons_lte_2_years", "tips_lt_2_years"].map(T.prettyField).join("|");
  ok(mb === "TIPS 6-11Y|TIPS >11Y|Coupons <=2Y|TIPS <2Y", "dealer maturity buckets: " + mb);
  // USDA farm households: a farm count, dollars and percent under the same years. One scale per column read $94,227 as "0.09M"
  var fdefs = [{ field: "item", headerName: "Item", cellDataType: "text" }];
  var frows = [["Number of family farms", 1808509], ["Median income (dollars)", 94227], ["Mean income (dollars)", 175307], ["Net worth (dollars)", 2980676], ["Farm income (dollars)", -1275], ["Share (percent)", 6.5]].map(function (r) { return { item: r[0], "2025": r[1] }; });
  function cells(spec) {
    var host = document.createElement("div"); T.table(host, { data: frows, colDefs: fdefs, spec: spec });
    return [].map.call(host.querySelectorAll("tbody tr"), function (tr) { return tr.lastElementChild.textContent; }).join("|");
  }
  ok(cells({ mixed: true }) === "1,808,509|94,227|175,307|2,980,676|-1,275|6.50", "rows with their own units keep their digits: " + cells({ mixed: true }));
  ok(cells(null).indexOf("1.81M") === 0, "without it a column has one scale, as before: " + cells(null));
  // USDA vegetables: the declared columns are keys (year, commodity, end use), every figure comes undeclared
  var vdefs = [{ field: "year", headerName: "Year", cellDataType: "text" }, { field: "commodity", cellDataType: "text" }, { field: "location", cellDataType: "text" }, { field: "end_use", cellDataType: "text", hide: true }];
  var vrows = [2025, 2024, 2023, 2022].map(function (y, i) { return { year: y, commodity: "Potatoes", location: "United States", end_use: "Fresh", "Production (Million pounds)": 9755.8 - i, "Imports (Million pounds)": 1065 + i }; });
  var vhost = document.createElement("div"); T.table(vhost, { data: vrows, colDefs: vdefs });
  ok(/Production/.test(vhost.textContent) && /9,755\.80/.test(vhost.textContent) && /1,065/.test(vhost.textContent), "a year alone is no data: the figures open with it");
  var ohost = document.createElement("div"); T.table(ohost, { data: vrows.map(function (r, i) { return { year: r.year, commodity: "Artichokes", location: ["Algeria", "Chile", "Egypt", "Peru"][i], "Production (Million hundredweight)": 2.5 + i }; }), colDefs: vdefs });
  ok(/Production/.test(ohost.querySelector("thead").textContent) && /Algeria/.test(ohost.textContent), "a single figure opens too (world production): " + ohost.querySelector("thead").textContent);
  var shead = document.createElement("div");
  T.table(shead, { data: [1, 2, 3, 4, 5].map(function (i) { return { item: "Item " + i, "Survey year": "2025", "Small Farms": i, "All Farms": 9 + i }; }), colDefs: fdefs, spec: { mixed: true } });
  ok(/Survey year/.test(shead.querySelector("thead").textContent), "the year of a survey shows although every row has the same");
  var mdefs = [{ field: "period", headerName: "Period", cellDataType: "text" }];
  var periods = ["2026 Jan-Oct", "2026 Oct", "2026 Sep", "2026 Aug", "2026 Mar", "2025 Dec", "2025 Jan-Oct", "2025 Oct", "2025 Sep"];
  var byPeriod = T.table(document.createElement("div"), { data: periods.slice().sort().map(function (p, i) { return { period: p, Beef: i }; }), colDefs: mdefs, sort: "period:desc" })
    .toCSV(",").split("\r\n").slice(1).map(function (l) { return l.split(",")[0]; }).join("|");
  ok(byPeriod === periods.join("|"), "a year to date stands beside its last month, the months in order: " + byPeriod);
  // review H1: two-key default sort (EFA: newest month first, largest holders first within it)
  var hdefs = [{ field: "date", headerName: "Date", cellDataType: "date" }, { field: "country", headerName: "Country", cellDataType: "text" }, { field: "h", headerName: "Holdings", cellDataType: "number" }];
  var hrows = [{ date: "2026-08-01", country: "Japan", h: 9 }, { date: "2026-09-01", country: "Belgium", h: 2 }, { date: "2026-09-01", country: "Japan", h: 10 }, { date: "2026-09-01", country: "China", h: 7 }];
  var hcsv = T.table(document.createElement("div"), { data: hrows, colDefs: hdefs, sort: "date:desc,h:desc" }).toCSV(",").split("\r\n").slice(1).map(function (l) { return l.split(",")[1]; }).join("|");
  ok(hcsv === "Japan|China|Belgium|Japan", "two-key sort: newest date, then holdings desc: " + hcsv);
  var bcsv = bdesc.toCSV(",").split("\r\n");
  ok(bcsv[0] === "Name,1M (%),Chg", "CSV header names a column's unit");
  ok(bcsv[1] === "Gold,3.1,12.5" && bcsv[3] === "US 10Y,12 bp,3 bp" && bcsv[4] === "US 2Y,'-30 bp,'-1 bp", "CSV: a cell in another unit than its column says so");
  ok(T.table(document.createElement("div"), { data: [{ a: "x", s: 25 }], colDefs: [{ field: "a", cellDataType: "text" }, { field: "s", headerName: "Spread (bp)", cellDataType: "number", suffix: " bp" }] })
    .toCSV(",").split("\r\n")[0].split(",")[1] === "Spread (bp)", "unit already in the header is not repeated");
  var allbp = T.table(document.createElement("div"), { data: [{ name: "US 10Y", m1: 7, _fmt: { m1: BPF } }, { name: "US 2Y", m1: -3, _fmt: { m1: BPF } }], colDefs: bdefs.slice(0, 2), curated: true });
  var abc = allbp.toCSV(",").split("\r\n");
  ok(abc[0] === "Name,1M (bp)" && abc[1] === "US 10Y,7" && abc[2] === "US 2Y,-3", "a column whose every row is in bp (U.S. rates board) exports as a bp column");
  var abp = T.chartPlan(allbp.cols, allbp.baseRows, { x: "name", ys: ["m1"], split: "", type: "bar" });
  ok(abp.units.join() === "bp" && abp.series[0].y.join() === "-3,7" && !abp.msg && abp.series[0].name === "1M (bp)", "... and charts on a bp axis, nothing left out");
  var bp1 = T.chartPlan(bdesc.cols, brows, { x: "name", ys: ["m1"], split: "", type: "bar" });
  var by = bp1.series[0].y;      // x sorted by name: Gold, Oil, S&P 500, US 10Y, US 2Y
  ok(Math.abs(by[0] - 3.1) < 1e-9 && by[1] === null && Math.abs(by[2] + 4.2) < 1e-9 && by[3] === null && by[4] === null, "quick chart: fraction drawn in percent, bp rows left out");
  ok(bp1.units.join() === "%" && /2 rows/.test(bp1.msg) && /bp/.test(bp1.msg) && bp1.series[0].name === "1M (%)", "quick chart: the left-out rows are named in the note, unit in the series name");
  var mt = T.table(document.createElement("div"), { data: [{ d: "2026-01-02", ret: 0.05, cp: 5, px: 101.5, sp: 30 }, { d: "2026-01-05", ret: -0.01, cp: -1, px: 99, sp: 31 }],
    colDefs: [{ field: "d", cellDataType: "date" }, { field: "ret", headerName: "Return", cellDataType: "number", formatterFn: "normalizedPercent" },
      { field: "cp", headerName: "Change %", cellDataType: "number", formatterFn: "percent" }, { field: "px", headerName: "Price", cellDataType: "number" },
      { field: "sp", headerName: "Spread", cellDataType: "number", formatterFn: "int", suffix: " bp" }] });
  var mp = T.chartPlan(mt.cols, mt.baseRows, { x: "d", ys: ["ret", "cp"], split: "", type: "line" });
  ok(Math.abs(mp.series[0].y[0] - 5) < 1e-9 && Math.abs(mp.series[0].y[1] + 1) < 1e-9 && mp.series[1].y[0] === 5, "fraction and percent columns on one percent axis (were 0.05 vs 5)");
  ok(mp.units.join() === "%" && mp.series.every(function (s) { return s.yaxis === "y"; }) && mp.series[1].name === "Change %", "one axis for one unit; '%' already in the name");
  var mp2 = T.chartPlan(mt.cols, mt.baseRows, { x: "d", ys: ["ret", "px", "sp"], split: "", type: "line" });
  ok(mp2.units.join() === "%," && mp2.series.length === 2 && mp2.series[1].yaxis === "y2" && /Spread/.test(mp2.msg), "a second unit takes the right axis, a third is left out with a note");
  ["overrides", "legacy"].forEach(function (mode) {
    var old = { mode: mode, hiddenTabs: ["news-calendar", "old"], tabs: [] };
    var template = { id: "d:markets", renamed: { "news-calendar": "overview", old: "new" },
      tabs: ["overview", "new"].map(function (id) { return { id: id, items: [] }; }) };
    var visible = T.mergeDashboard(template, old).tabs;
    ok(visible.length === 1 && visible[0].id === "overview", "merge never hides target but rename follows source " + mode);
  });
  var tplM = { id: "d:y", tabs: [{ id: "big", name: "Big", items: [{ uid: "big-0", widgetId: "w1", params: {}, x: 0, y: 0, w: 20, h: 4 }, { uid: "big-1", widgetId: "w2", params: {}, x: 0, y: 4, w: 20, h: 4 }] }], groups: [], renamed: { small: "big" } };
  var savedM = { id: "d:y", tabs: [{ id: "big", name: "Big", edited: true, items: [{ uid: "big-0", widgetId: "w1", params: {}, x: 0, y: 0, w: 20, h: 6 }] }], groups: [] };
  var dm = T.mergeDashboard(tplM, savedM);
  ok(dm.tabs[0].items.length === 2 && dm.tabs[0].items[0].h === 6 && dm.tabs[0].items[1].uid === "big-1", "migrated tab keeps resize and inherits newly shipped card");
  dm.tabs[0].items = dm.tabs[0].items.slice(0, 1);
  var ovM = T.diffDashboard(tplM, dm);
  ok(ovM.overrides.big.cards["big-1"] && ovM.overrides.big.cards["big-1"].hidden === true, "removing a card records a per-card hidden override");
  var tplM2 = { id: "d:y", tabs: [{ id: "big", name: "Big", items: tplM.tabs[0].items.concat([{ uid: "big-2", widgetId: "w3", params: {}, x: 0, y: 8, w: 20, h: 4 }]) }], groups: [], renamed: { small: "big" } };
  var dm2 = T.mergeDashboard(tplM2, ovM);
  ok(dm2.tabs[0].items.length === 2 && dm2.tabs[0].items[0].h === 6 && dm2.tabs[0].items[1].uid === "big-2", "hidden card stays hidden while newly shipped card flows in");
  // review H3: a split with more than 8 series keeps the 8 largest (generation by fuel: wind and solar, not storage types)
  var fcols = [{ field: "date", type: "date", name: "Date" }, { field: "fuel", type: "text", name: "Fuel" }, { field: "v", type: "number", name: "V", def: {} }];
  var frows = []; ["a", "b", "c", "d", "e", "f", "g", "h", "Wind", "Solar"].forEach(function (k, i) { frows.push({ date: "2026-11-19", fuel: k, v: k === "Wind" ? 900 : k === "Solar" ? 800 : i + 1 }); });
  var fplan = T.chartPlan(fcols, frows, { x: "date", ys: ["v"], split: "fuel" });
  var fnames = fplan.series.map(function (s) { return s.name; }).join(",");
  ok(fplan.series.length === 8 && /Wind/.test(fnames) && /Solar/.test(fnames) && !/(^|,)a(,|$)/.test(fnames) && !/(^|,)b(,|$)/.test(fnames), "8 largest series kept: " + fnames);
  // owner 2026-11-19: search found "FOMC documents" but scrolled to the policy path: in an older edited tab the same
  // positional id is another card. The card is matched by widget/preset; none -> null (the app offers to add it).
  var owned = [{ uid: "pe-3", widgetId: "policy_path_x_obb", params: { preset: "fed" } }, { uid: "pe-7", widgetId: "sep_federal_reserve_obb", params: {} }];
  var fomc = { uid: "pe-3", widgetId: "federal_reserve_fomc_documents_download_federal_reserve_obb", params: {} };
  ok(T.findCardFor(owned, fomc, "pe-3") === null, "same id, other card: not taken for the searched card");
  ok(T.findCardFor(owned, { uid: "pe-1", widgetId: "sep_federal_reserve_obb", params: {} }, "pe-1") === owned[1], "found by what it is when its id moved");
  ok(T.findCardFor(owned, { uid: "pe-3" }, "pe-3") === owned[0], "user cards (no shipped widget): by id");

  // ---- audit 2026-11-16: financial statements (line order, visibility, periods, units)
  var yf = [
    { period_ending: "2025-09-30", tax_provision: 20, total_revenue: 400e9, operating_revenue: 400e9, gross_profit: 180e9, cost_of_revenue: 220e9, net_income: 100e9,
      diluted_earnings_per_share: 6.1, weighted_average_diluted_shares_outstanding: 15.1e9, interest_income: 3e9, interest_income_non_operating: 3e9,
      some_new_line: 5e9, normalized_income: 99e9, empty_line: null, total_pre_tax_income: 120e9, operating_income: 125e9 },
    { period_ending: "2026-09-30", tax_provision: 27, total_revenue: 478e9, operating_revenue: 478e9, gross_profit: 233e9, cost_of_revenue: 245e9, net_income: 132e9,
      diluted_earnings_per_share: 8.98, weighted_average_diluted_shares_outstanding: 14.7e9, interest_income: null, interest_income_non_operating: null,
      some_new_line: -2e9, normalized_income: 132e9, empty_line: null, total_pre_tax_income: 159e9, operating_income: 158e9 }];
  var L = T.statementLines("income", "yfinance", yf, []), f = L.map(function (l) { return l.field; });
  ok(f.indexOf("operating_revenue") < f.indexOf("total_revenue") && f.indexOf("total_revenue") < f.indexOf("cost_of_revenue") && f.indexOf("gross_profit") < f.indexOf("operating_income") &&
    f.indexOf("operating_income") < f.indexOf("total_pre_tax_income") && f.indexOf("total_pre_tax_income") < f.indexOf("net_income"), "yfinance lines in statement order whatever the field order sent");
  ok(f.indexOf("empty_line") < 0, "a line without data in any period is not shown");
  ok(f.indexOf("interest_income") < 0 && f.indexOf("interest_income_non_operating") >= 0, "a line repeated under another name is shown once");
  ok(f[f.length - 1] === "some_new_line" && L[L.length - 1].section === "Other items", "lines the map does not know are kept, under Other items");
  ok(L.filter(function (l) { return l.field === "total_revenue"; })[0].em === "tot" && L.filter(function (l) { return l.field === "operating_revenue"; })[0].ind, "totals emphasised, details indented");
  ok(L.filter(function (l) { return l.field === "diluted_earnings_per_share"; })[0].kind === "eps" && L.filter(function (l) { return l.field === "weighted_average_diluted_shares_outstanding"; })[0].kind === "shares", "per-share and share-count lines");
  var sec = [{ period_ending: "2026-09-26", fiscal_year: 2026, fiscal_period: "FY", reported_currency: "USD", net_income: 1, net_income_continuing: 1, net_cash_from_operating_activities: 2 }];
  var SL = T.statementLines("cash", "sec", sec, []).map(function (l) { return l.field; });
  ok(SL.join() === "net_income,net_cash_from_operating_activities", "SEC: a continuing-operations line only next to a discontinued one; keys are not lines");
  var nd = T.statementLines("income", "nasdaq", [{ period_ending: "2026-06-30", revenue: 5, gross_profit: 2, net_income: 1, extra: 3 }], ["period_ending", "revenue", "gross_profit", "net_income"]);
  ok(nd.map(function (l) { return l.field; }).join() === "revenue,gross_profit,net_income,extra", "a source without a map keeps its declared order, then the rest");
  var P = T.statementPeriods(yf, "annual");
  ok(P[0].label === "FY2026" && P[1].label === "FY2025", "annual periods newest first, FY labels");
  ok(T.statementPeriods([{ period_ending: "2026-06-27", fiscal_period: "Q3", fiscal_year: 2026 }, { period_ending: "2026-03-28" }], "quarterly").map(function (p) { return p.label; }).join() === "Q3 2026,Mar 2026", "quarterly labels");
  // audit B6: SEC's fiscal_year is the filing's year (ORCL's FY ending 2024-05-31 carries 2026): SEC columns are labelled from the period end
  ok(T.statementPeriods([{ period_ending: "2024-05-31", fiscal_period: "FY", fiscal_year: 2026 }], "annual", "sec")[0].label === "FY2024", "SEC annual: FY from the period end");
  ok(T.statementPeriods([{ period_ending: "2024-08-31", fiscal_period: "Q1", fiscal_year: 2026 }], "quarterly", "sec")[0].label === "Aug 2024", "SEC quarterly: month of the period end");
  // audit B7: a rate's unit comes from the source, never from the value (an effective tax rate of 130% is 1.3 as a fraction)
  var rates = [{ period_ending: "2026-09-30", tax_rate_for_calcs: 1.3, net_income: 5 }, { period_ending: "2025-09-30", tax_rate_for_calcs: 0.21, net_income: 4 }];
  var rv = T.statement(document.createElement("div"), { data: rates, kind: "income", provider: "yfinance", period: "annual" });
  var rrow = rv.baseRows.filter(function (r) { return /tax rate/i.test(r.line || ""); })[0];
  ok(rrow && rrow._fmt.p0.formatterFn === "normalizedPercent" && rrow._fmt.p1.formatterFn === "normalizedPercent" && T.fmtNum(1.3, rrow._fmt.p0) === "130.0%",
     "Yahoo tax rate: a fraction in every period (1.3 reads 130.0%, not 1.3%)");
  var rx = T.statement(document.createElement("div"), { data: rates, kind: "income", provider: "intrinio", period: "annual" });
  var xrow = rx.baseRows.filter(function (r) { return /tax rate/i.test(r.line || ""); })[0];
  ok(xrow && !xrow._fmt.p1.formatterFn && T.fmtNum(0.21, xrow._fmt.p1).indexOf("%") < 0, "a source whose rate unit is not known: the number as delivered, no % sign");
  ok(T.statementUnit(478e9).label === "mn" && T.statementUnit(478e9).dp === 0 && T.statementUnit(5e6).dp === 1, "one money unit per statement");
  ok(T.fmtNum(-1234e6, { scale: 1e6, scaleUnit: "", decimalPlaces: 0, paren: true }) === "(1,234)", "negatives in brackets");
  var host = document.createElement("div"), stv = T.statement(host, { data: yf, kind: "income", provider: "yfinance", period: "annual", periodOptions: [{ value: "annual" }, { value: "quarter" }] });
  var csv = stv.toCSV(",").split("\r\n");
  ok(stv.statement && csv[0] === "mn (reporting currency),FY2026,FY2025", "statement header: unit once, periods across");
  ok(csv[1].indexOf("Operating revenue,478000000000,400000000000") === 0, "first line, newest period first, raw values in exports");
  ok(host.querySelectorAll(".stmt-bar > .chip").length === 2 && host.querySelector(".stmt-bar .chip.on").textContent === "Annual", "Annual / Quarterly switch");
  ok(!stv.canTranspose, "a statement is not flipped");
  var many = []; for (var qq = 0; qq < 30; qq++) many.push({ period_ending: (2000 + qq) + "-12-31", fiscal_year: 2000 + qq, net_income: qq });
  var mhost = document.createElement("div"), mtv = T.statement(mhost, { data: many, kind: "income", provider: "sec", period: "annual" });
  ok(mtv.periods.length === 10 && mtv.periods[0].label === "FY2029" && mtv.lines.map(function (l) { return l.field; }).join() === "net_income", "latest 10 years first; fiscal year is not a line");
  [].filter.call(mhost.querySelectorAll(".chip"), function (c) { return /All 30/.test(c.textContent); })[0].click();
  ok(mtv.periods.length === 30 && mtv.toCSV(",").split("\r\n")[0].split(",").length === 31, "All periods on request, same table object");
  [].filter.call(mhost.querySelectorAll(".chip"), function (c) { return /Latest/.test(c.textContent); })[0].click();
  ok(mtv.periods.length === 10, "and back to the latest");
  // Stage 3 8c: common size and YoY (hand-computed: 30/200 = 15%; revenue 200/160 = +25%; base -10 or current -10 = n/m)
  var cs = [{ period_ending: "2026-12-31", total_revenue: 200, net_income: 30, diluted_earnings_per_share: 2 },
            { period_ending: "2025-12-31", total_revenue: 160, net_income: -10, diluted_earnings_per_share: -1 },
            { period_ending: "2024-12-31", total_revenue: 100, net_income: 20, diluted_earnings_per_share: 1.5 }];
  function lineOf(tv, re) { return tv.baseRows.filter(function (r) { return re.test(r.line || ""); })[0] || {}; }
  var shown = null, chost = document.createElement("div");
  var ctv = T.statement(chost, { data: cs, kind: "income", provider: "yfinance", period: "annual", show: "common", onShow: function (v) { shown = v; } });
  ok(ctv.show === "common" && Math.abs(lineOf(ctv, /^Net income$/).p0 - 15) < 1e-9 && Math.abs(lineOf(ctv, /^Total revenue$/).p0 - 100) < 1e-9, "common size: net income 30 of revenue 200 = 15%");
  ok(lineOf(ctv, /earnings per share/i).p0 == null && ctv.toCSV(",").split(String.fromCharCode(13, 10))[0].indexOf("% of revenue") === 0, "per-share lines blank in common size; header names the base");
  var ytv = T.statement(document.createElement("div"), { data: cs, kind: "income", provider: "yfinance", period: "annual", show: "yoy" });
  var rv = lineOf(ytv, /^Total revenue$/), ni = lineOf(ytv, /^Net income$/);
  ok(Math.abs(rv.p0 - 25) < 1e-9 && Math.abs(rv.p1 - 60) < 1e-9 && rv.p2 == null, "YoY revenue +25%, +60%, oldest blank");
  ok(ni.p0 === "n/m" && ni.p1 === "n/m", "YoY n/m when the base is negative or the sign flips");
  [].filter.call(chost.querySelectorAll(".chip"), function (c) { return /YoY/.test(c.textContent); })[0].click();
  ok(shown === "yoy", "view chip reports the choice to the card");
  var btv = T.statement(document.createElement("div"), { data: [{ period_ending: "2026-12-31", cash_and_cash_equivalents: 5 }], kind: "balance", provider: "yfinance", period: "annual", show: "common" });
  ok(btv.show === "values", "no total assets: common size falls back to values (chip disabled)");
  ok(T.statementBase("income", { net_interest_income: 60, total_noninterest_income: 40 }) === 100 && T.statementBase("income", { net_interest_income: 60 }) == null,
    "bank base: net interest + non-interest income only when both exist");
  ok(T.statementBase("cash", { total_revenue: 100, operating_cash_flow: 20 }) == null, "cash flow: no common-size base");
  ok(T.statementYearAgo(T.statementPeriods([{ period_ending: "2026-09-30" }, { period_ending: "2026-06-30" }, { period_ending: "2025-09-27" }], "quarter"), { period_ending: "2026-09-30" }).period_ending === "2025-09-27",
    "quarterly YoY: four quarters back by date, not the previous column");

  // ---- tables: declared key columns only -> the data columns are shown; ids without separators; narrow boards
  var wide = [], dk = {}; for (var q = 0; q < 5; q++) { var rr = { period_ending: "2026-0" + (q + 1) + "-01", fiscal_period: "Q" + q, fiscal_year: 2026 }; for (var z = 0; z < 12; z++) rr["item_" + z] = q * z + 1; wide.push(rr); }
  var dtv = T.table(document.createElement("div"), { data: wide, colDefs: [{ field: "period_ending" }, { field: "fiscal_period" }, { field: "fiscal_year" }] });
  ok(dtv.shownFields().filter(function (x) { return /^item_/.test(x); }).length >= 5, "declared period keys alone do not hide the line items");
  ok(T.fmtNum(334111, settled("naics", [334111, 334112])) === "334111" && T.NO_GROUP.test("isin") && T.NO_GROUP.test("orderbook_id") && T.NO_GROUP.test("uuid"), "ids without thousands separators");
  var brd = []; for (var b = 0; b < 4; b++) brd.push({ name: "N" + b, price: 1 + b, spark: [1, 2, 3], m1: 0.1, m3: 0.2, ytd: 0.3, symbol: "S" + b });
  var btv = T.table(document.createElement("div"), { data: brd, colDefs: [{ field: "name" }, { field: "price" }, { field: "spark", renderFn: "sparkline" }, { field: "m1" }, { field: "m3" }, { field: "ytd" }, { field: "symbol" }], curated: true });
  ok(btv.shownNow().indexOf("m3") >= 0, "wide board shows 3M");
  btv.setNarrow(true); ok(btv.shownNow().indexOf("m3") < 0 && btv.shownNow().indexOf("symbol") < 0 && btv.shownNow().indexOf("ytd") >= 0, "narrow board drops 3M and the ticker");

  // ---- sources: no "TMX (TMX)"; readable names in "Data used"
  ok(T.sourceLine([{ name: "TMX", detail: "TMX Equity Quote" }]) === "Source: TMX", "provider name is not taken for a series id");
  var ds = T.defSources({ params: [{ paramName: "provider", value: "tmx" }], endpoint: "/api/v1/equity/price/quote", name: "" }, { id: "v5" })[0];
  ok(ds.detail === "equity › price › quote" && ds.route === "equity/price/quote", "Data used shows a readable name; the route only as a tooltip");

  // ---- refresh: one card's forced reload forgets only its own cached answer
  T._dataCache.set("u:a", { t: Date.now(), json: 1 }); T._dataCache.set("u:b", { t: Date.now(), json: 2 });
  T.dropCached("u:a");
  ok(!T._dataCache.has("u:a") && T._dataCache.has("u:b"), "only that card's cache entry is dropped");
  T._dataCache.delete("u:b");

  // ---- view preferences are not layout edits; one-time release of tabs edited only by flips / views / settings bar
  var keepS = T.S.state, keepG = T.S.generated;
  try {
    var gtpl = { id: "d:t", name: "T", tabs: [{ id: "a", name: "A", items: [{ uid: "a-0", widgetId: "w1", backend: "v5", x: 0, y: 0, w: 10, h: 5, params: {}, compact: true }] },
      { id: "b", name: "B", items: [{ uid: "b-0", widgetId: "w2", backend: "v5", x: 0, y: 0, w: 10, h: 5, params: {} }] }], groups: [] };
    T.S.generated = [gtpl];
    T.S.state = { v: 2, dashboards: { "d:t": { id: "d:t", tabs: [
      { id: "a", name: "A", edited: true, items: [{ uid: "a-0", widgetId: "w1", backend: "v5", x: 0, y: 0, w: 10, h: 5, params: {}, compact: false, flip: true }] },
      { id: "b", name: "B", edited: true, items: [{ uid: "b-0", widgetId: "w2", backend: "v5", x: 0, y: 0, w: 12, h: 5, params: {} }] }], groups: [] } }, groups: {} };
    var mg = T.migrateViewPrefs();
    ok(mg.released.join() === "T › A" && mg.kept.join() === "T › B", "tab with only view changes released, tab with a resized card kept");
    ok(T.S.state.cardview["d:t"]["a-0"].flip === true && T.S.state.cardview["d:t"]["a-0"].compact === false, "its view choices moved to state.cardview");
    ok(!T.S.state.dashboards["d:t"].tabs[0].edited && T.S.state.v === 3, "released tab no longer edited; runs once");
    ok(T.migrateViewPrefs().released.length === 0, "second run does nothing");
    var it = { uid: "a-0", widgetId: "w1", view: "chart", flip: true, _vbase: { view: undefined, flip: undefined, compact: true } };
    var sv = T.savedItem(it);
    ok(sv.view === undefined && sv.flip === undefined && sv.compact === true, "saved layout keeps the shipped view settings, not the preference");
  } finally { T.S.state = keepS; T.S.generated = keepG; }

  // ---- concept source switching when one widget serves multiple concepts (e.g. Nasdaq / TMX movers)
  var keepC = T.S.concepts, keepW = T.S.widgets, keepEp = T.S.epIndex, keepCIx = T.S.conceptIx, keepBe = T.S.backends;
  try {
    var mkW = function (id, ep, ps) {
      return { widgetId: id, endpoint: ep, params: (ps || []).map(function (p) { return { paramName: p }; }), source: ["Test"] };
    };
    T.S.backends = [{ id: "v4", name: "V4" }, { id: "v5", name: "V5" }];
    T.S.widgets = {
      v4: {
        equity_discovery_gainers_yfinance_obb: mkW("equity_discovery_gainers_yfinance_obb", "/api/v1/equity/discovery/gainers", ["limit"]),
        equity_discovery_losers_yfinance_obb: mkW("equity_discovery_losers_yfinance_obb", "/api/v1/equity/discovery/losers", ["limit"]),
        equity_discovery_active_yfinance_obb: mkW("equity_discovery_active_yfinance_obb", "/api/v1/equity/discovery/active", ["limit"])
      },
      v5: {
        nasdaq_markets_movers_nasdaq_obb: mkW("nasdaq_markets_movers_nasdaq_obb", "/api/v1/nasdaq/markets/movers", ["category", "limit"]),
        tmx_markets_movers_tmx_obb: mkW("tmx_markets_movers_tmx_obb", "/api/v1/tmx/markets/movers", ["category", "exchange", "limit"])
      }
    };
    T.S.epIndex = null; T.S.conceptIx = null;
    T.S.concepts = {
      "movers.gainers": { title: "Top gainers", members: [
        { b: "v4", w: "equity_discovery_gainers_yfinance_obb", l: "Yahoo Finance (U.S.)" },
        { b: "v5", w: "nasdaq_markets_movers_nasdaq_obb", l: "Nasdaq (most advanced)", p: { category: "most_advanced" } },
        { b: "v5", w: "tmx_markets_movers_tmx_obb", l: "TMX (Toronto)", p: { category: "gainers", exchange: "tsx" } }
      ] },
      "movers.losers": { title: "Top losers", members: [
        { b: "v4", w: "equity_discovery_losers_yfinance_obb", l: "Yahoo Finance (U.S.)" },
        { b: "v5", w: "nasdaq_markets_movers_nasdaq_obb", l: "Nasdaq (most declined)", p: { category: "most_declined" } },
        { b: "v5", w: "tmx_markets_movers_tmx_obb", l: "TMX (Toronto)", p: { category: "losers", exchange: "tsx" } }
      ] },
      "movers.active": { title: "Most active", members: [
        { b: "v4", w: "equity_discovery_active_yfinance_obb", l: "Yahoo Finance (U.S.)" },
        { b: "v5", w: "nasdaq_markets_movers_nasdaq_obb", l: "Nasdaq (most active, shares)", p: { category: "most_active_share_volume" } }
      ] }
    };
    var loserIt = { uid: "movers-1", backend: "v4", widgetId: "equity_discovery_losers_yfinance_obb", params: {}, sort: "percent_change:asc" };
    ok(T.applySource(loserIt, "v5:nasdaq_markets_movers_nasdaq_obb") && loserIt.params.category === "most_declined" &&
      T.memberOf(loserIt).id === "movers.losers", "switching Top losers to Nasdaq keeps movers.losers and sets most_declined");
    var alts = T.alternatives(loserIt, T.S.widgets.v5.nasdaq_markets_movers_nasdaq_obb, loserIt.params);
    ok(alts.some(function (a) { return a.value === "v4:equity_discovery_losers_yfinance_obb"; }) &&
      !alts.some(function (a) { return a.value === "v4:equity_discovery_gainers_yfinance_obb"; }), "alternatives on switched Top losers stay on losers");
    ok(T.applySource(loserIt, "v5:tmx_markets_movers_tmx_obb") && loserIt.params.category === "losers" &&
      T.memberOf(loserIt).id === "movers.losers", "switching Top losers to TMX keeps movers.losers and sets losers");
    ok(T.applySource(loserIt, "v4:equity_discovery_losers_yfinance_obb") && loserIt.widgetId === "equity_discovery_losers_yfinance_obb" &&
      T.memberOf(loserIt).id === "movers.losers", "switching back returns to Yahoo Finance losers");

    var activeIt = { uid: "movers-2", backend: "v4", widgetId: "equity_discovery_active_yfinance_obb", params: {} };
    ok(T.applySource(activeIt, "v5:nasdaq_markets_movers_nasdaq_obb") && activeIt.params.category === "most_active_share_volume" &&
      T.memberOf(activeIt).id === "movers.active", "switching Most active to Nasdaq keeps movers.active");

    ok(T.memberOf({ backend: "v5", widgetId: "tmx_markets_movers_tmx_obb", params: { category: "losers" } }).id === "movers.losers",
      "direct multi-concept widget resolves concept from pinned params");

    T.S.generated = [{ id: "d:eq-screen", name: "Screeners & Movers", groups: [], tabs: [{ id: "movers", name: "Movers", items: [
      { uid: "movers-0", backend: "v4", widgetId: "equity_discovery_gainers_yfinance_obb", params: {}, sort: "percent_change:desc" },
      { uid: "movers-1", backend: "v4", widgetId: "equity_discovery_losers_yfinance_obb", params: {}, sort: "percent_change:asc" }
    ] }] }];
    T.S.state = { v: 3, dashboards: {}, groups: {}, srcsel: { "d:eq-screen": { "movers-1": "v5:nasdaq_markets_movers_nasdaq_obb" } } };
    var fd1 = T.findDashboard("d:eq-screen");
    ok(fd1.tabs[0].items[1].params.category === "most_declined" && T.memberOf(fd1.tabs[0].items[1]).id === "movers.losers",
      "findDashboard restores Nasdaq losers cleanly");
    T.S.state = { v: 3, dashboards: {}, groups: {}, srcsel: { "d:eq-screen": { "movers-1": "v4:equity_discovery_gainers_yfinance_obb" } } };
    var fd2 = T.findDashboard("d:eq-screen");
    ok(fd2.tabs[0].items[1].widgetId === "equity_discovery_losers_yfinance_obb" && !T.S.state.srcsel["d:eq-screen"]["movers-1"],
      "findDashboard rejects stale cross-concept srcsel entry");

    var mv = T.table(document.createElement("div"), { data: [{ symbol: "A", change_percent: 0.1 }, { symbol: "B", change_percent: -0.2 }], sort: "percent_change:asc" });
    ok(mv.toCSV(",").split("\r\n")[1].indexOf("B,") === 0, "percent_change sort falls back to change_percent on Nasdaq/TMX movers");
  } finally {
    T.S.concepts = keepC; T.S.widgets = keepW; T.S.epIndex = keepEp; T.S.conceptIx = keepCIx; T.S.backends = keepBe;
    T.S.state = keepS; T.S.generated = keepG;
  }

  (function () {
    var E = T.entities, origin = { uid: "row-1" };
    var bond = E.resolve("cusip", "037833100", { isin: "US0378331005", issuer_cik: "0000320193", rssd_id: 123 }, origin);
    ok(bond.sourceCard === origin.uid && bond.ids.isin === "US0378331005" && Object.keys(bond.ids).length === 2 &&
      bond.edges[0].relation === "issued_by" && bond.edges[0].target.namespace === "cik", "verified embedded ID only, issuer stays an edge");
    ok(!E.resolve("cusip", "594918104", { isin: "US0378331005" }).ids.isin &&
      !E.lookup("ISIN:US0378331006") && !E.lookup("CUSIP:037833101"), "mismatched identities and bad check digits rejected");
    ok(E.lookup("ISIN:US0378331005").jump.groups.Bond === "037833100" &&
      E.lookup("CUSIP:037833CJ7").jump.group === "Issuer", "typed Go-To opens TRACE with both groups");
    ok(E.lookup("fred:dgs10").ticker === "FRED:DGS10" && !E.lookup("FRED:BAD?") && !E.lookup("FRED:"), "Go-To FRED contract");
    ok(E.lookup("TSXV:ABC").ticker === "ABC.V" && E.lookup("XSTO:VOLV B").ticker === "VOLV-B.ST", "venue-qualified Go-To retains share class");
    var bank = E.resolve("rssd_id", 123, { parent_rssd_id: 456, cert: 789 });
    ok(bank.edges[0].target.id === "456" && Object.keys(bank.ids).length === 1, "holding company and subsidiary are distinct");
    ok(E.resolve("symbol", "SAP.DE", { adr_symbol: "SAP" }).edges[0].relation === "adr" &&
      E.resolve("symbol", "BTC-USD", { perp_symbol: "BTC-PERP" }).edges[0].target.kind === "perpetual", "ADR and perpetual are relationships");
    var selected = [], savedOpen = T.openSecurity, savedMenu = T.menu, menu;
    try {
      T.openSecurity = function (s, type, name, ref) { selected.push(ref); };
      T.menu = function (_, actions) { menu = actions; };
      E.point("__open", { symbol: "NOVO B", exchange: "XCSE", currency: "DKK" }, function (p, v, r) { T.broadcast(origin, p, v, r); });
      ok(selected[0].id === "NOVO-B.CO" && selected[0].currency === "DKK" && selected[0].venue === "XCSE", "Plotly object retains Nordic venue and quote currency");
      E.point("cusip", ["037833CJ7", 95], function (p, v) { ok(p === "cusip" && v === "037833CJ7", "Plotly first element stays the ID"); });
      var host = document.createElement("div"), ids = [];
      T.table(host, { sourceCard: origin, data: [{ symbol: "BBD.B", exchange: "TSX", currency: "CAD", rssd_id: 1039502 }],
        colDefs: ["symbol", "rssd_id"].map(function (f) { return { field: f, renderFn: "cellOnClick", renderFnParams: { groupByParamName: f } }; }),
        onAction: function (p, v) { ids.push([p, v]); return true; } });
      var cells = host.querySelectorAll("td.click");
      cells[0].dispatchEvent(new MouseEvent("contextmenu", { cancelable: true }));
      menu[0].onClick();
      ok(selected[1].id === "BBD-B.TO" && selected[1].currency === "CAD" && selected[1].sourceCard === origin.uid, "table menu preserves Canadian listing");
      cells[1].click();
      ok(ids[0].join() === "rssd_id,1039502", "numeric RSSD click preserves agency identifier");
    } finally { T.openSecurity = savedOpen; T.menu = savedMenu; }
  })();

  // ---- SEC filings: clickable URL columns, broadcast url -> document_url, fileSelector isolation, ticker clear, non-US & XML errors
  var longSecUrl = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/" + "a".repeat(90) + ".htm";
  var fDefs = [{ field: "filing_date", cellDataType: "dateString" }, { field: "report_type" }, { field: "c1" }, { field: "c2" },
    { field: "c3" }, { field: "c4" }, { field: "c5" }, { field: "c6" }, { field: "c7" }, { field: "c8" }, { field: "c9" },
    { field: "filing_detail_url" },
    { field: "report_url", headerName: "Document", renderFn: "cellOnClick", renderFnParams: { actionType: "groupBy", groupBy: { paramName: "url", valueField: "report_url" } } }];
  var fRows = [];
  for (var fi = 0; fi < 5; fi++) {
    fRows.push({ filing_date: "2026-10-0" + (fi + 1), report_type: "10-K", c1: fi, c2: fi, c3: fi, c4: fi, c5: fi, c6: fi, c7: fi, c8: fi, c9: fi,
      filing_detail_url: "https://www.sec.gov/detail/" + fi, report_url: longSecUrl });
  }
  var clicked = [];
  var ftvHost = document.createElement("div");
  var ftv = T.table(ftvHost, { data: fRows, colDefs: fDefs, onAction: function (p, v) { clicked.push([p, v]); return true; } });
  ok(ftv.shownFields().indexOf("report_url") >= 0 && ftv.shownFields().indexOf("filing_detail_url") < 0,
    "cellOnClick url column survives ID_HIDE, constant/length checks and 10-col cap; non-clickable link stays hidden");
  var clickCell = ftvHost.querySelector("td.click");
  ok(clickCell && clickCell.textContent === "Open ↗", "cellOnClick URL renders as Open link");
  clickCell.click();
  ok(clicked.length === 1 && clicked[0][0] === "url" && clicked[0][1] === longSecUrl, "clicking cellOnClick row fires onAction with url");

  var hDefs = [{ field: "sequence" }, { field: "type" }, { field: "filename" }, { field: "description" }, { field: "content" },
    { field: "url", headerName: "Document", renderFn: "cellOnClick", renderFnParams: { actionType: "groupBy", groupBy: { paramName: "document_url", valueField: "url" } } }];
  var hHost = document.createElement("div");
  var hActions = [];
  var htv = T.table(hHost, { data: [{ sequence: 1, type: "144", filename: "primary_doc.xml", description: "Form 144", content: "XML", url: "https://www.sec.gov/Archives/edgar/data/1/1/primary_doc.xml" }],
    colDefs: hDefs, onAction: function (p, v) { hActions.push([p, v]); return true; } });
  ok(htv.isTransposed() && hHost.querySelector("td.click"), "transposed single-row Filing Headers keeps cellOnClick cell");
  hHost.querySelector("td.click").click();
  ok(hActions.length === 1 && hActions[0][0] === "document_url" && /primary_doc\.xml$/.test(hActions[0][1]), "transposed Filing Headers click fires document_url");

  // P4-04: /x/ errors render from error.kind; under the whole fault matrix no card text shows a URL, a traceback,
  // "Error:" or a Python exception name.
  (function () {
    var FORBID = /Traceback|Error:|https?:\/\/|\b[A-Z][A-Za-z]*(?:Error|Exception)\b/;
    var MSGS = [
      "OpenBB V5 backend is not reachable (<urlopen error [WinError 10061] No connection could be made because the target machine actively refused it>).",
      "OpenBB V5 backend did not answer in time.", "HTTP 503 from http://127.0.0.1:6900/api/v1/equity/price/quote",
      "Too many requests", "not found", "OpenBB V5 backend answered with an HTML page instead of data.",
      "Traceback (most recent call last):\n  File \"x.py\", line 1\nKeyError: 'close'", "ValueError: could not convert string to float: 'n/a'",
      "Internal error in the terminal (ref a1b2c3; details in local/logs/ui.log).", "SHEL.L was not found in the Cboe options directory (see https://www.cboe.com/).",
      "Click a bond's CUSIP in the table or the curve above (or type a CUSIP in the settings)."];
    var KINDS = ["input", "not_covered", "upstream", "rate_limited", "timeout", "unavailable", "internal"];
    var seen = 0;
    KINDS.forEach(function (k) {
      MSGS.forEach(function (m) {
        [true, false].forEach(function (um) {
          var c = T.classifyKind(k, m, { source: "Yahoo Finance", symbol: "SAP.DE", userMessage: um }, { retryAfter: 30 });
          var shown = (c.text || "") + " " + (c.hint || "");
          ok(c.text && !FORBID.test(shown), "kind " + k + " never shows technical text: " + shown.slice(0, 120));
          seen++;
        });
      });
    });
    ok(seen === KINDS.length * MSGS.length * 2, "fault matrix covered (" + seen + ")");
    ok(T.classifyKind("rate_limited", "Too many requests", { source: "Nasdaq" }, { retryAfter: 30 }).hint === "Try again in about 30 seconds (press Reload).", "Retry-After 30 s reaches the hint");
    ok(/about 3 minutes/.test(T.classifyKind("rate_limited", "x", { source: "Nasdaq" }, { retryAfter: 150 }).hint), "Retry-After 150 s -> about 3 minutes");
    ok(/about 10 minutes/.test(T.classifyKind("rate_limited", "OECD limit", { source: "OECD" }, {}).hint), "no Retry-After from OECD -> 10 minutes");
    var ic = T.classifyKind("internal", MSGS[8], {}, {});
    ok(ic.cls === "bug" && ic.kind === "err" && ic.ref === "a1b2c3" && /ref a1b2c3/.test(ic.text), "internal keeps the server's ref");
    var inp = T.classifyKind("input", MSGS[10], { userMessage: true }, {});
    ok(inp.cls === "input" && inp.text === MSGS[10], "input shows the view's prompt as written");
    var nc = T.classifyKind("not_covered", MSGS[9], { source: "Cboe", symbol: "SHEL.L" }, {});
    ok(nc.cls === "covered" && nc.text === "SHEL.L was not found in the Cboe options directory.", "not covered keeps the message, drops the URL");
    var up = T.classifyKind("upstream", MSGS[0], { source: "Yahoo Finance", userMessage: true }, {});
    ok(up.cls === "upstream" && up.text === "Yahoo Finance is not answering properly right now.", "an unreachable source gets the plain upstream text");
    var own = T.classifyKind("upstream", "Yahoo Finance has no bid/ask quotes for SPX right now, so strategies cannot be priced.", { source: "Cboe", userMessage: true }, {});
    ok(own.cls === "message" && /no bid\/ask quotes/.test(own.text), "a view's own clean explanation is shown as is");
    ok(T.classifyKind("timeout", "V5 is slow to answer the first request for this dataset. It keeps loading in the background", {}, {}).cls === "slow", "slow first request keeps its auto-retry class");
    var wait = T.classifyKind("timeout", "The data service is starting; this card keeps loading in the background.", { source: "Yahoo Finance", userMessage: true }, { userMessage: true });
    ok(wait.cls === "slow" && wait.text === "The data service is starting." && !/Yahoo/.test(wait.text + wait.hint), "a card that waits for the data service names it, not the source, and asks again by itself");
    ok(T.cleanMessage("Traceback (most recent call last)") === null && T.cleanMessage("x (HTTPError 503)") === "x", "cleanMessage drops technical tails or refuses");
  })();

  // P4-06: one error renderer for every card type, fed the server's own error envelopes for each fault kind
  (function () {
    var FORBID = /Traceback|Error:|https?:\/\/|\b[A-Z][A-Za-z]*(?:Error|Exception)\b/;
    var src = [{ name: "Yahoo Finance", detail: "quotes", url: "https://finance.yahoo.com/" }];
    function env(kind, msg, status, extra) {
      return [status, JSON.stringify(Object.assign({ error: { kind: kind, message: msg, retryable: kind !== "input" && kind !== "not_covered" && kind !== "internal" }, detail: msg, sources: src, user_message: true }, extra || {}))];
    }
    var FAULTS = {
      timeout: env("timeout", "OpenBB V5 backend did not answer in time.", 504),
      refused: env("upstream", "OpenBB V5 backend is not reachable (<urlopen error [WinError 10061] No connection could be made>).", 502),
      http429: env("rate_limited", "Too many requests", 429, { error: { kind: "rate_limited", message: "Too many requests", retryable: true, retry_after: 30 } }),
      http5xx: env("upstream", "HTTP 503 from http://127.0.0.1:6900/api/v1/equity/price/quote", 502),
      http404: env("not_covered", "Yahoo Finance has nothing for 'ZZZZQ9'. Check the ticker.", 404),
      html_body: env("upstream", "OpenBB V5 backend answered with an HTML page instead of data.", 502),
      internal: env("internal", "Internal error in the terminal (ref q1w2e3; details in local/logs/ui.log).", 500),
      raw_html: [502, "<!DOCTYPE html><html><body>Bad Gateway</body></html>"]
    };
    var TYPES = ["chart", "table", "news", "frame", "statements"], drawn = 0;
    TYPES.forEach(function (ty) {
      Object.keys(FAULTS).forEach(function (fk) {
        var err = T.httpError(FAULTS[fk][0], FAULTS[fk][1]);
        var box = document.createElement("div");
        var c = T.renderError(box, err, { source: "Yahoo Finance", symbol: "SAP.DE", userMessage: err.userMessage, cardType: ty });
        ok(box.textContent && !FORBID.test(box.textContent), ty + "/" + fk + ": no raw text in the card (" + box.textContent.slice(0, 100) + ")");
        if (fk !== "raw_html") ok(box.firstChild.getAttribute("data-error-kind") === JSON.parse(FAULTS[fk][1]).error.kind, ty + "/" + fk + ": drawn by error.kind");
        ok(c && c.text, ty + "/" + fk + ": classification returned");
        if (fk === "http404" || fk === "http5xx") ok(box.firstChild.dataset.empty === (fk === "http404" ? "covered" : "upstream"),
          ty + " distinguishes coverage from outage");
        drawn++;
      });
    });
    ok(drawn === TYPES.length * Object.keys(FAULTS).length, "every card type x fault kind drawn (" + drawn + ")");
    var e429 = T.httpError(429, FAULTS.http429[1]);
    ok(e429.errorKind === "rate_limited" && e429.retryAfter === 30 && e429.sources.length === 1 && e429.userMessage, "httpError reads kind, retry_after, sources");
    ok(T.httpError(502, "<html>").rawBackend === true && !T.httpError(502, "<html>").errorKind, "a raw non-envelope answer is marked rawBackend");
    ok(!FORBID.test(T.userText(T.httpError(500, FAULTS.internal[1]))) && /ref q1w2e3/.test(T.userText(T.httpError(500, FAULTS.internal[1]))), "userText keeps the ref, no raw text");
    var tE = new Error("x"); tE.timedOut = true;
    ok(T.classifyFailure(tE, { source: "SEC" }).text === "SEC did not answer in time.", "a client-side timeout reads as timeout");
    ok(T.classifyFailure(new TypeError("Failed to fetch"), {}).text === "The terminal is busy or restarting.", "a dropped connection reads as unavailable");
    var starting = { errorKind: "unavailable", userMessage: true, message: "The data services are starting; this card retries shortly." };
    ok(T.classifyFailure(starting, {}).text === "The data services are starting; this card retries shortly.", "a starting data service says so on the card");
    ok(T.classifyFailure(Object.assign({}, starting, { userMessage: false }), {}).text === "The terminal is busy or restarting.", "an unmarked 503 keeps the generic text");

    // footer: data as-of from the envelope, generic notes and status
    ok(T.asOfText({ as_of: "2026-01-05" }, "10:00").text === "data as of 2026-01-05", "as_of date in the footer");
    ok(T.asOfText({ as_of: "2026-02-03T15:30:00Z" }, "10:00").text === "data as of 2026-02-03 15:30 UTC", "as_of datetime in UTC");
    ok(T.asOfText({ as_of: "2026-12-14T10:30-05:00" }, "10:00").text === "data as of 2026-12-14 15:30 UTC", "offset converted to UTC");
    ok(T.asOfText({ as_of: "2026-01-01 00:15:00+0530" }, "10:00").text === "data as of 2025-12-31 18:45 UTC", "UTC conversion crosses year boundary");
    ok(T.asOfText({ as_of: "2026-01-01 00:15" }, "10:00").text === "data as of 2026-01-01 00:15", "no timezone invented");
    var provenance = T.provenance({ as_of: "2026-12-14T10:30-05:00", sources: [{ name: "FRED", detail: "DGS10" }],
      status: "partial", unit: "bp", notes: ["one leg missing"], convention: "Par yield" }, "2026-12-14T15:31:00Z");
    var line = T.provenanceLine(provenance);
    ok(provenance.asOf === "2026-12-14 15:30 UTC" && /FRED .DGS10./.test(line) && /Fetched 2026-12-14T15:31:00Z/.test(line)
      && /bp/.test(line) && /Par yield/.test(line) && /partial/.test(line) && /one leg missing/.test(line), "provenance carries both dates, units, source and warning");
    var noDate = T.provenance({ as_of_na: "No observations" }, "2026-12-14T15:31:00Z");
    ok(noDate.asOf === null && /No observations/.test(T.provenanceLine(noDate)), "no observation date invented from fetch time");
    var na = T.asOfText({ as_of_na: "This answer has no dated data points." }, "10:00");
    ok(na.text === "updated 10:00" && /no dated/.test(na.title), "as_of_na: fetch time, with the reason as the title");
    ok(T.asOfText(null, "10:00").text === "updated 10:00", "a raw backend answer keeps the fetch time");
    var f1 = document.createElement("div");
    T.renderTrust(f1, { stale: "Old copy", notes: ["Old copy", "Euro area rate substituted for Germany"], status: "stale" });
    var c1 = f1.querySelector(".notes-chip");
    ok(c1 && /notes-chip warn/.test(c1.className) && c1.textContent === "+1" && f1.querySelector(".stale-note").textContent === "⚠ Old copy"
      && (c1.title.match(/Old copy/g) || []).length === 1 && /ⓘ Euro area rate substituted for Germany/.test(c1.title) && !f1.querySelector(".info-note"),
      "a warning and a note: the warning in words, the rest counted (+1), each note once in the list");
    ok(f1.getAttribute("tabindex") === "0" && f1.getAttribute("role") === "button", "the footer is reachable by keyboard");
    c1.click();
    var pop1 = document.querySelector("#pop-root .notes-pop");
    ok(pop1 && pop1.querySelectorAll(".notes-item").length === 2 && pop1.querySelector(".notes-item.warn") && /Euro area rate/.test(pop1.textContent),
      "the footer opens the full list, warnings marked");
    c1.click();
    ok(!document.querySelector("#pop-root .notes-pop"), "a second click closes the details");
    f1.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
    ok(document.querySelector("#pop-root .notes-pop"), "Enter opens the details");
    if (T.closePop) T.closePop();
    var fU = document.createElement("div");
    T.renderFooter(fU, {}, { conv: "x" }, { sources: [{ name: "Bad", url: "javascript:alert(1)" }] });
    fU.click();
    ok(!document.querySelector("#pop-root .notes-pop a"), "a source URL that is not http(s) is never a link");
    if (T.closePop) T.closePop();
    var f1b = document.createElement("div");
    T.renderTrust(f1b, { notes: ["Q Sep 2026 left out: already reported on 2026-11-05.", "Yahoo skips Q Dec 2026, Nasdaq's current quarter."] });
    ok(f1b.querySelector(".notes-chip") && f1b.querySelector(".notes-chip").textContent === "ⓘ 2 notes" && !/warn/.test(f1b.querySelector(".notes-chip").className),
      "plain notes only: a calm chip, not a warning");
    // the whole footer: units, a filtered count, the date; sources, counts and the full text only in the details panel
    var f1d = document.createElement("div");
    T.renderFooter(f1d, { convention: "unused", notes: ["Yahoo skips Q Dec 2026, Nasdaq's current quarter."] },
      { conv: "EPS per share in USD", count: "4 of 21 rows", details: ["4 of 21 rows · 9 of 10 columns", "Source: Nasdaq"], latest: "2026-11-30" },
      { asOf: { text: "updated 14:39", title: "" }, sources: [{ name: "Nasdaq", detail: "Zacks consensus", url: "https://www.nasdaq.com/" }] });
    ok(/^ⓘ Yahoo skips/.test(f1d.children[0].textContent) && f1d.querySelector(".conv-note").textContent === "EPS per share in USD"
      && f1d.querySelector(".count-note").textContent === "4 of 21 rows" && f1d.querySelector(".as-of").textContent === "latest 2026-11-30"
      && !/Source|columns/.test(f1d.textContent), "footer line: note, units, filtered count, latest date; no source or column counts");
    f1d.click();
    var pop2 = document.querySelector("#pop-root .notes-pop");
    ok(pop2 && /9 of 10 columns/.test(pop2.textContent) && /Source: Nasdaq/.test(pop2.textContent) && pop2.querySelector("a[href='https://www.nasdaq.com/']")
      && /Units and conventions/.test(pop2.textContent), "clicking the footer opens the details: counts, sources linked, units");
    if (T.closePop) T.closePop();
    var f1c = document.createElement("div");
    T.renderTrust(f1c, { notes: ["Yahoo skips Q Dec 2026, Nasdaq's current quarter."] });
    ok(f1c.querySelector(".info-note") && /^ⓘ Yahoo skips/.test(f1c.textContent) && !f1c.querySelector(".stale-note"), "one plain note: shown as it is, calm colour");
    var f2 = document.createElement("div");
    T.renderTrust(f2, { status: "partial" });
    ok(/partial answer/.test(f2.textContent), "status partial without a note gets a badge");
    var f3 = document.createElement("div");
    T.renderTrust(f3, { status: "ok", notes: [] });
    ok(f3.textContent === "", "status ok draws nothing");
    // P2-03: what dispatch answers for a substituted, partial and stale answer: every note drawn once
    var f4 = document.createElement("div");
    T.renderTrust(f4, { status: "partial", stale: "Source not answering: showing the copy saved 2026-11-20 12:00 (30 h old)",
      notes: ["Partial answer: no data from FRED DGS2 just now (asked again within a minute)", "FRED's public download used instead: no FRED key is set",
              "Source not answering: showing the copy saved 2026-11-20 12:00 (30 h old)"] });
    var t4 = (f4.querySelector(".notes-chip") || {}).title || "";
    ok(/no data from FRED DGS2/.test(t4) && /public download used instead: no FRED key is set/.test(t4)
      && (t4.match(/copy saved 2026-11-20/g) || []).length === 1 && f4.querySelector(".notes-chip").textContent === "+2"
      && /^⚠ Source not answering/.test(f4.querySelector(".stale-note").textContent),
      "stale, partial and substitute: the first warning readable, the others counted, all listed once");
    var f5 = document.createElement("div");
    T.renderTrust(f5, { status: "fallback", notes: ["the last daily close used instead: the options chain has no underlying price"] });
    ok(/last daily close used instead/.test(f5.textContent) && !/substitute source/.test(f5.textContent), "fallback with its note: the note, not a bare badge");
    ok(f5.querySelector(".stale-note") && /^⚠ /.test(f5.textContent), "a substituted answer's own note is a warning, not a calm note");
  })();

  ok(T.classifyError("CIK not found for symbol SAP.DE", 400, { source: "SEC", provider: "sec", symbol: "SAP.DE" }).cls === "covered", "CIK not found classifies as not covered");
  var xmlErr = T.classifyError("Invalid URL. Please a SEC URL that directs specifically to a HTM or HTML file.", 400, { source: "SEC", provider: "sec" });
  ok(xmlErr.cls === "input" && xmlErr.kind === "info", "sec/htm_file XML rejection classifies as input info, not bug");
  ok(/SEC covers U\.S\.-listed/.test(T.nonUSNote({ endpoint: "/api/v1/sec/standardized_statement", source: null, params: [] }, "SAP.DE", "CIK not found for symbol SAP.DE", false) || ""),
    "nonUSNote falls back to providerName when def.source is null");
  ok(/Nasdaq covers U\.S\.-listed/.test(T.nonUSNote({ endpoint: "/api/v1/nasdaq/equity/filings_viewer", source: ["Custom"], params: [] }, "SAP.DE", "No documents available for these settings.", false) || ""),
    "nonUSNote resolves Custom source via endpoint namespace");
  ok(T.nonUSNote({ endpoint: "/api/v1/sec/company_filings", source: ["SEC"], params: [] }, "BRK.B", "No data", false) === null, "U.S. share class BRK.B is not flagged non-US");
  var fundNote = T.nonUSNote({ endpoint: "/api/v1/sec/nport_fund_metrics", source: ["SEC"], params: [] }, "DFEN.DE", "No data", false) || "";
  ok(/U\.S\.-listed funds/.test(fundNote) && /ETF Profile and Mutual Funds/.test(fundNote) && !/Overview, Financials/.test(fundNote),
    "nonUSNote on fund endpoint points to ETF Profile and Mutual Funds, not Company tabs");

  var keepCur = T.S.cur, keepTab = T.S.tabId, keepCards = T.S.cards, keepSt = T.S.state, keepBroken = T.S.stateBroken;
  var grpBox = document.getElementById("groups"), keepGrpNodes = grpBox ? Array.prototype.slice.call(grpBox.childNodes) : [];
  var secStage = document.createElement("div");
  secStage.style.cssText = "width:900px;height:700px;overflow:auto;";
  document.body.appendChild(secStage);
  try {
    T.S.stateBroken = true;
    T.S.state = { v: 3, dashboards: {}, groups: {}, ui: { collapsed: {} } };
    var symG = { name: "Symbol", paramName: "symbol", value: "AAPL" };
    var filingsIt = { uid: "sec-0", widgetId: "sec_company_filings_sec_obb", backend: "v5", params: {}, groups: ["Symbol"] };
    var headersIt = { uid: "sec-1", widgetId: "sec_filing_headers_sec_obb", backend: "v5", params: {}, groups: [], require: ["url"] };
    var viewerIt = { uid: "sec-2", widgetId: "sec_filing_viewer_sec_obb", backend: "v5", params: {}, groups: [], require: ["document_url"] };
    var nasdaqIt = { uid: "sec-3", widgetId: "nasdaq_equity_filings_viewer_custom_obb", backend: "v5", params: { document_url: ["https://pdf.example/aapl.pdf"] }, groups: ["Symbol"] };
    T.S.cur = { id: "d:test-sec", name: "Test SEC", groups: [symG], tabs: [{ id: "t", name: "Filings", items: [filingsIt, headersIt, viewerIt, nasdaqIt] }] };
    T.S.tabId = "t";
    function linkCard(id, param) {
      return { item: { widgetId: id }, def: { widgetId: id }, node: document.createElement("div"),
        hasParam: function (n) { return n === param; }, setParamValue: function (_, v) { this.value = v; } };
    }
    var spill = linkCard("imf_portwatch_disruption_sankey_imf_obb", "event_id");
    var volume = linkCard("economy_shipping_port_volume_imf_obb", "port_code");
    var awards = linkCard("ustreasury_recipient_awards_us_treasury_obb", "recipient_id");
    var detail = linkCard("ustreasury_award_info_us_treasury_obb", "award_id");
    T.S.cards = [spill, volume, awards, detail];
    T.broadcast({}, "eventid", 324);
    T.broadcast({}, "eventid", "LATEST");
    ok(spill.value === "324", "spillover preserves the event and refuses a silent latest");
    T.broadcast({}, "port_code", "port1114");
    T.broadcast({}, "port_code", "Port of Singapore");
    ok(volume.value === "port1114", "port selection uses the source identifier only");
    var awardId = "CONT_IDV_15F06724A0000314_1549", recipientId = "ab4b0d9e-2a56-a67b-1fb7-b54a68b680ed-P";
    T.broadcast({}, "award_id", awardId);
    ok(detail.value === awardId, "USAspending award ID reaches detail");
    T.broadcast({}, "recipient_id", recipientId);
    ok(awards.value === recipientId && detail.value === null, "new recipient clears previous award");
    var wCtx = function (it, def) {
      return {
        item: it, def: def, backend: { id: "v5", name: "Test", url: "" }, scroller: secStage,
        groupOf: function (item, p) { return (item.groups || []).indexOf("Symbol") >= 0 && p === "symbol" ? symG : null; },
        groupsOf: function (item) { return (item.groups || []).indexOf("Symbol") >= 0 ? [symG] : []; },
        setGroup: T.setGroup, broadcast: T.broadcast, siblings: function () { return []; },
        onChange: function () {}, onRemove: function () {}, relayout: function () {}
      };
    };
    var oldAwardRequest = T.request;
    var awardCard = T.widget(wCtx({ widgetId: detail.def.widgetId, params: { award_id: awardId }, groups: [] },
      { widgetId: detail.def.widgetId, name: "Award summary", type: "html", endpoint: "/__award",
        params: [{ paramName: "award_id", type: "text" }] }));
    try {
      awardCard.node.classList.add("max");
      T.request = async function () { return { ok: false, status: 400, text: async function () { return "bad award"; } }; };
      await awardCard.refresh(true);
      ok(awardCard.node.textContent.includes("USAspending rejected") && !awardCard.node.querySelector("iframe"), "award 400 points to Award detail");
      T.request = async function () { return { ok: true, text: async function () { return "<p>Summary</p>"; } }; };
      await awardCard.refresh(true);
      var awardFrame = awardCard.node.querySelector("iframe");
      ok(awardFrame && awardFrame.srcdoc.includes("Summary") && !awardFrame.sandbox.contains("allow-same-origin"), "HTML award summary is isolated");
    } finally { T.request = oldAwardRequest; awardCard.destroy(); awardCard.node.remove(); }
    // A newer after-hours spot cannot price the regular-session chain. Replay the raw V5 response.
    var sessionRequest = T.request;
    // Answer only the card's own route: the page behind it still loads catalogs and status.
    var onlyRoute = function (route, reply) {
      return async function (u) { return String(u).split("?")[0] === route ? reply() : sessionRequest.apply(T, arguments); };
    };
    for (var strategy of ["straddle", "strangle", "spreads"]) {
      var sessionId = "cboe_options_" + strategy + "_custom_obb", sessionRoute = "/api/v1/cboe/options/" + strategy;
      var sessionCard = T.widget(wCtx({ widgetId: sessionId, params: { symbol: "ANT" }, groups: [] },
        { widgetId: sessionId, name: strategy, type: "table", endpoint: sessionRoute,
          params: [{ paramName: "symbol", type: "text" }], source: ["Cboe"] }));
      try {
        sessionCard.node.classList.add("max");
        T.request = onlyRoute(sessionRoute, function () {
          return new Response(JSON.stringify({ detail: "Options closed 16:00 ET · Spot AH. Live strategy prices unavailable." }),
            { status: 400, headers: { "X-Terminal-Source": "Yahoo Finance" } });
        });
        await sessionCard.refresh(true);
        var notice = sessionCard.node.querySelector(".msg.center");
        ok(notice && /strategy prices.*after hours/i.test(notice.textContent) && notice.textContent.includes("regular-session quote was at 16:00 ET")
          && !/closed/i.test(notice.textContent) && !sessionCard.node.querySelector(".msg.err"), strategy + " explains the session mismatch without a bug reference");
        T.request = onlyRoute(sessionRoute, function () { return new Response(JSON.stringify({ results: [{ strike: 150 }] })); });
        await sessionCard.refresh(true);
        ok(!sessionCard.node.querySelector(".msg") && sessionCard.node.textContent.includes("150"),
          strategy + " displays new quotes on the next successful refresh");
      } finally { T.request = sessionRequest; sessionCard.destroy(); sessionCard.node.remove(); }
    }
    // The payoff route answers the same mismatch with 404 instead of 400.
    var payoffCard = T.widget(wCtx({ widgetId: "cboe_options_payoff_custom_obb", params: { symbol: "ANT" }, groups: [] },
      { widgetId: "cboe_options_payoff_custom_obb", name: "Trade Optimizer Payoff", type: "chart", endpoint: "/api/v1/cboe/options/payoff",
        params: [{ paramName: "symbol", type: "text" }], source: ["Cboe"] }));
    try {
      payoffCard.node.classList.add("max");
      T.request = onlyRoute("/api/v1/cboe/options/payoff", function () {
        return new Response(JSON.stringify({ detail: "Regular spot 16:00 ET · Spot AH. Live payoff marks unavailable." }),
          { status: 404, headers: { "X-Terminal-Source": "Yahoo Finance" } });
      });
      await payoffCard.refresh(true);
      var payoffNotice = payoffCard.node.querySelector(".msg.center");
      ok(payoffNotice && /payoff marks.*after hours/i.test(payoffNotice.textContent) && payoffNotice.textContent.includes("16:00 ET")
        && !payoffCard.node.querySelector(".msg.err"), "payoff 404 explains the session mismatch without a bug reference");
    } finally { T.request = sessionRequest; payoffCard.destroy(); payoffCard.node.remove(); }
    ["strategy prices", "payoff marks", "Greeks"].forEach(function (metric) {
      ["Options closed", "Regular spot"].forEach(function (label) {
        var result = T.classifyError(label + " 15:52 ET · Spot AH. Live " + metric + " unavailable.", 400, { symbol: "SPY" });
        ok(result.kind === "info" && !result.ref && result.text.includes(metric)
          && result.hint.includes("last regular-session quote was at 15:52 ET") && !/closed/i.test(result.hint),
          metric + " (" + label + ") gives the regular quote time without claiming an options close");
      });
    });
    [["Live strategy prices unavailable.", 400], ["Live payoff marks unavailable.", 404],
      ["Regular spot 16:00 ET · Spot AH. Live strategy prices unavailable.", 404],
      ["Regular spot 16:00 ET · Spot AH. Live Greeks unavailable.", 404],
      ["Regular spot 16:00 ET · Spot AH. Live payoff marks unavailable.", 500],
      ["Payoff: Regular spot 16:00 ET · Spot AH. Live payoff marks unavailable.", 404],
      ["Regular spot 16:00 ET · Spot AH. Live payoff marks unavailable. KeyError", 404]].forEach(function (c) {
      ok(T.classifyError(c[0], c[1], {}).cls === "bug", "unrelated failure remains reportable: " + c[1] + " " + c[0]);
    });
    var filingsDef = { widgetId: "sec_company_filings_sec_obb", name: "Company Filings", type: "table", endpoint: "/__test_filings",
      params: [{ paramName: "symbol", type: "text", show: true }], source: ["SEC"] };
    var headersDef = { widgetId: "sec_filing_headers_sec_obb", name: "Filing Headers", type: "table", endpoint: "/__test_headers",
      params: [{ paramName: "url", type: "text", label: "Filing URL", show: true, optional: true }, { paramName: "document_url", type: "text", show: false, optional: true }], source: ["SEC"] };
    var viewerDef = { widgetId: "sec_filing_viewer_sec_obb", name: "Filing Viewer", type: "iframe", endpoint: "/__test_viewer",
      params: [{ paramName: "document_url", type: "text", label: "Document URL", show: true, optional: true }], source: ["SEC"] };
    var fixedDefs = T.fixDefs({
      sec_filing_viewer_sec_obb: { params: [{ paramName: "document_url", optional: true }] },
      sec_filing_headers_sec_obb: { params: [{ paramName: "url", optional: true }, { paramName: "use_cache", optional: true }] },
      regulators_sec_filing_headers_sec_obb: { params: [{ paramName: "url", optional: true }] },
      sec_htm_file_sec_obb: { params: [{ paramName: "url", optional: true }] },
      regulators_sec_htm_file_sec_obb: { params: [{ paramName: "url", optional: true }] },
      equity_fundamental_filings_tmx_obb: { params: [{ paramName: "provider", value: "tmx" }], data: { table: { columnsDefs: [{ field: "filing_date" }, { field: "report_url" }] } } },
      equity_fundamental_filings_yfinance_obb: { params: [{ paramName: "symbol" }], data: { table: { columnsDefs: [{ field: "report_url" }] } } },
      commodity_psd_report_usda_obb: { params: [{ paramName: "provider", value: "usda", show: false }] }
    });
    var psdUrls = fixedDefs.commodity_psd_report_usda_obb.params[0];
    ok(psdUrls.paramName === "urls" && (psdUrls.roles || []).indexOf("fileSelector") >= 0 && psdUrls.optionsEndpoint === "/api/v1/usda/psd_report_urls" && fixedDefs.commodity_psd_report_usda_obb.params.length === 2,
      "USDA PSD circulars get their required picker (B3)");
    ok(fixedDefs.sec_filing_viewer_sec_obb.params[0].optional === false &&
      fixedDefs.sec_filing_headers_sec_obb.params[0].optional === false &&
      fixedDefs.sec_filing_headers_sec_obb.params[1].optional === true &&
      fixedDefs.regulators_sec_filing_headers_sec_obb.params[0].optional === false &&
      fixedDefs.sec_htm_file_sec_obb.params[0].optional === false &&
      fixedDefs.regulators_sec_htm_file_sec_obb.params[0].optional === false,
      "fixDefs marks SEC filing viewer/headers/htm URL params non-optional");
    ok(fixedDefs.equity_fundamental_filings_tmx_obb.params[0].paramName === "symbol" &&
      fixedDefs.equity_fundamental_filings_tmx_obb.data.table.columnsDefs[1].renderFn === "cellOnClick" &&
      fixedDefs.equity_fundamental_filings_tmx_obb.data.table.columnsDefs[1].renderFnParams.groupBy.paramName === "url" &&
      fixedDefs.equity_fundamental_filings_yfinance_obb.data.table.columnsDefs[0].renderFn === "cellOnClick",
      "fixDefs adds symbol & clickable report_url to TMX/Yahoo company filings");
    T.fixDefs({ sec_filing_viewer_sec_obb: viewerDef });
    var noReqViewerIt = { uid: "sec-2b", widgetId: "sec_filing_viewer_sec_obb", backend: "v5", params: {}, groups: [] };
    var noReqViewerCard = T.widget(wCtx(noReqViewerIt, viewerDef));
    noReqViewerCard.node.classList.add("max");
    secStage.appendChild(noReqViewerCard.node);
    noReqViewerCard.check();
    ok(!noReqViewerCard.node.querySelector("iframe") && /Pick a filing/.test((noReqViewerCard.node.querySelector(".msg") || {}).textContent || ""),
      "fixDefs-processed Filing Viewer blocks iframe with no item.require (saved edited tab / + Widget)");
    noReqViewerCard.destroy();
    noReqViewerCard.node.remove();
    var nasdaqDef = { widgetId: "nasdaq_equity_filings_viewer_custom_obb", name: "Nasdaq SEC Filings", type: "multi_file_viewer", endpoint: "/__test_nasdaq",
      params: [{ paramName: "symbol", type: "text", value: "AAPL" }, { paramName: "document_url", type: "endpoint", show: false, roles: ["fileSelector"], optionsParams: { symbol: "$symbol" } }], source: ["Custom"] };
    var filingsCard = T.widget(wCtx(filingsIt, filingsDef));
    var headersCard = T.widget(wCtx(headersIt, headersDef));
    var viewerCard = T.widget(wCtx(viewerIt, viewerDef));
    var nasdaqCard = T.widget(wCtx(nasdaqIt, nasdaqDef));
    viewerCard.node.classList.add("max");
    secStage.appendChild(headersCard.node);
    secStage.appendChild(viewerCard.node);
    secStage.appendChild(nasdaqCard.node);
    viewerCard.check();
    var initMsg = viewerCard.node.querySelector(".msg") ? viewerCard.node.querySelector(".msg").textContent : "";
    ok(initMsg.indexOf("Pick a filing in a list on this tab") >= 0 && initMsg.indexOf("field above") >= 0 && initMsg.indexOf("⚙") < 0 && !viewerCard.node.querySelector("iframe"),
      "Filing Viewer waits for selection with field-above hint and loads no default Apple Form 4");
    var tmxIt = { uid: "sec-4", widgetId: "tmx_equity_filings_viewer_obb", backend: "v5", params: {}, groups: ["Symbol"] };
    var tmxDef = { widgetId: "tmx_equity_filings_viewer_obb", name: "TMX Company Filings", type: "multi_file_viewer", endpoint: "/__test_tmx_view",
      params: [{ paramName: "url", type: "endpoint", show: false, multiSelect: true, roles: ["fileSelector"], optionsParams: { symbol: "$symbol" } }, { paramName: "symbol", type: "text", value: "AC" }], source: ["TMX"] };
    var tmxCard = T.widget(wCtx(tmxIt, tmxDef));
    var tmxUpdates = [];
    var origTmxSet = tmxCard.setParamValue;
    tmxCard.setParamValue = function (p, v) { tmxUpdates.push([p, v]); return origTmxSet(p, v); };
    ok(!nasdaqCard.hasParam("document_url") && viewerCard.hasParam("document_url") && headersCard.hasParam("url") && tmxCard.hasParam("url"), "hasParam excludes fileSelector except TMX viewer url");

    var nasdaqUpdates = [];
    var origNasdaqSet = nasdaqCard.setParamValue;
    nasdaqCard.setParamValue = function (p, v) { nasdaqUpdates.push([p, v]); return origNasdaqSet(p, v); };
    T.S.cards = [filingsCard, headersCard, viewerCard, nasdaqCard, tmxCard];

    var filingUrl = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-10k.htm";
    ok(T.broadcast(filingsIt, "url", filingUrl), "broadcasting filing url succeeds");
    ok(headersCard.node.querySelector(".w-params input").value === filingUrl, "Filing Headers receives url in Filing URL param");
    var ifr1 = viewerCard.node.querySelector("iframe");
    ok(ifr1 && ifr1.getAttribute("src").indexOf("document_url=" + encodeURIComponent(filingUrl)) >= 0, "Filing Viewer iframe loads clicked filing via document_url");
    ok(nasdaqUpdates.length === 0 && tmxUpdates.length === 0, "SEC filing url does not touch Nasdaq or TMX viewers");

    var sedarUrl = "https://app.quotemedia.com/quotetools/getFilingPDF.go?webmasterId=101020&fid=12345";
    ok(T.broadcast({ uid: "tmx-fil", widgetId: "equity_fundamental_filings_tmx_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "url", sedarUrl), "broadcasting TMX SEDAR url succeeds");
    ok(tmxUpdates.length === 1 && tmxUpdates[0][0] === "url" && tmxUpdates[0][1] === sedarUrl, "TMX SEDAR viewer receives clicked SEDAR PDF url");
    ok(headersCard.node.querySelector(".w-params input").value === filingUrl && viewerCard.node.querySelector("iframe").getAttribute("src").indexOf(encodeURIComponent(filingUrl)) >= 0,
      "TMX SEDAR url broadcast does not corrupt SEC Filing Headers or SEC Filing Viewer");

    var exhibitUrl = "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/ex21.htm";
    ok(T.broadcast(headersIt, "document_url", exhibitUrl), "broadcasting Filing Headers document_url succeeds");
    ok(headersCard.node.querySelector(".w-params input").value === filingUrl, "Filing Headers is not overwritten by its own broadcast");
    var ifr2 = viewerCard.node.querySelector("iframe");
    ok(ifr2 && ifr2.getAttribute("src").indexOf("document_url=" + encodeURIComponent(exhibitUrl)) >= 0, "Filing Viewer iframe updates to clicked exhibit document_url");
    ok(nasdaqUpdates.length === 0, "Nasdaq SEC Filings fileSelector is untouched by document_url broadcast");

    viewerCard.node.classList.remove("max");
    secStage.style.display = "none";   // simulate off-screen cards when ticker switches
    T.setGroup(symG, "NVDA");
    ok(!viewerCard.node.querySelector("iframe") && /Pick a filing/.test(viewerCard.node.querySelector(".msg").textContent),
      "switching ticker clears off-screen Filing Viewer iframe back to prompt");
    ok(headersCard.node.querySelector(".w-params input").value === "" && /Pick a filing/.test(headersCard.node.querySelector(".msg").textContent),
      "switching ticker clears live selection and prompt on non-grouped Filing Headers");
    ok(Array.isArray(nasdaqIt.params.document_url) && nasdaqIt.params.document_url[0] === "https://pdf.example/aapl.pdf" && nasdaqCard.effParams().symbol === "NVDA" &&
      (nasdaqCard.effParams().document_url == null || nasdaqCard.effParams().document_url === ""),
      "switching ticker hides the old ticker's filing pick on Nasdaq SEC Filings for this view, without deleting it from the layout (P3-06)");
    ok(!T.S.cur.tabs[0].edited, "viewing filings and switching tickers does not mark tab edited");

    // Manual source pick to out-of-market provider (e.g., picking TMX on dual-listed ENB) must stick, attach Symbol, and survive tab open;
    // changing ticker across markets (RY.TO -> AAPL) auto-routes back to SEC.
    var keepW = T.S.widgets.v5, keepC = T.S.concepts, keepGrid = T.S.grid, keepEp = T.S.epIndex;
    try {
      T.S.widgets.v5 = {
        sec_company_filings_sec_obb: filingsDef,
        equity_fundamental_filings_tmx_obb: { widgetId: "equity_fundamental_filings_tmx_obb", name: "TMX Filings", type: "table", endpoint: "/__test_tmx_fil", params: [{ paramName: "symbol", type: "text" }, { paramName: "provider", value: "tmx" }], source: ["TMX"] },
        sec_filing_viewer_sec_obb: viewerDef,
        tmx_equity_filings_viewer_obb: tmxDef
      };
      T.S.concepts = {
        "company.filings": { label: "Company filings", members: [
          { b: "v5", w: "sec_company_filings_sec_obb", l: "SEC (EDGAR)", mk: ["us"] },
          { b: "v5", w: "equity_fundamental_filings_tmx_obb", l: "TMX (SEDAR+ Canada)", mk: ["ca"], sym: "tmx" }
        ] },
        "company.filing_viewer": { label: "Filing viewer", members: [
          { b: "v5", w: "sec_filing_viewer_sec_obb", l: "SEC (EDGAR)", mk: ["us"] },
          { b: "v5", w: "tmx_equity_filings_viewer_obb", l: "TMX (SEDAR+)", mk: ["ca"], sym: "tmx", alt: true }
        ] }
      };
      T.S.epIndex = null;
      T.S.grid = { replace: function () {} };
      symG.value = "ENB";
      var manFil = { uid: "m-fil", widgetId: "sec_company_filings_sec_obb", backend: "v5", params: {}, groups: ["Symbol"] };
      var manView = { uid: "m-view", widgetId: "sec_filing_viewer_sec_obb", backend: "v5", params: {}, groups: [] };
      T.S.cur = { id: "d:test-sec", name: "Test SEC", groups: [symG], tabs: [{ id: "t", name: "Filings", items: [manFil, manView] }] };
      T.S.cards = [
        { item: manFil, def: filingsDef, destroy: function () {} },
        { item: manView, def: viewerDef, destroy: function () {} }
      ];
      T.pickSource(manFil, { value: "v5:equity_fundamental_filings_tmx_obb", label: "TMX (SEDAR+ Canada)" });
      ok(manFil.widgetId === "equity_fundamental_filings_tmx_obb" && !T.routeItem(manFil), "picking TMX on ENB does not snap back to SEC and survives tab reopen");
      T.pickSource(manView, { value: "v5:tmx_equity_filings_viewer_obb", label: "TMX (SEDAR+)" });
      ok(manView.widgetId === "tmx_equity_filings_viewer_obb" && manView.groups.indexOf("Symbol") >= 0 && !T.routeItem(manView), "picking TMX viewer on ENB attaches Symbol group and persists");
      T.setGroup(symG, "RY.TO");
      ok(manFil.widgetId === "equity_fundamental_filings_tmx_obb" && manView.widgetId === "tmx_equity_filings_viewer_obb", "switching ENB -> RY.TO keeps TMX selection");
      T.setGroup(symG, "AAPL");
      ok(manFil.widgetId === "sec_company_filings_sec_obb" && manView.widgetId === "sec_filing_viewer_sec_obb", "switching RY.TO -> AAPL clears stale TMX pick and routes back to SEC");
    } finally {
      T.S.widgets.v5 = keepW; T.S.concepts = keepC; T.S.grid = keepGrid; T.S.epIndex = keepEp;
    }
  } finally {
    secStage.remove();
    if (grpBox) { grpBox.textContent = ""; keepGrpNodes.forEach(function (n) { grpBox.appendChild(n); }); }
    T.S.cur = keepCur; T.S.tabId = keepTab; T.S.cards = keepCards; T.S.state = keepSt; T.S.stateBroken = keepBroken;
  }

  // Multi-symbol-group dashboard (d:etfs: Symbol + Fund): routing Symbol-bound card must not append Fund or show Fund input,
  // and clicking a stock holding opens the stock instead of setting Symbol, while TMX ETF search normalizes to .TO.
  (function () {
    var keepCurE = T.S.cur, keepTabE = T.S.tabId, keepCardsE = T.S.cards, keepStE = T.S.state, keepBrokenE = T.S.stateBroken;
    var keepWE = T.S.widgets.v5, keepCE = T.S.concepts, keepEpE = T.S.epIndex;
    var grpBoxE = document.getElementById("groups"), keepGrpE = grpBoxE ? [].slice.call(grpBoxE.childNodes) : [];
    var tabsBoxE = document.getElementById("tabs"), keepTabsE = tabsBoxE ? [].slice.call(tabsBoxE.childNodes) : [];
    try {
      T.S.stateBroken = true;
      T.S.state = { v: 4, dashboards: {}, groups: {}, ui: { collapsed: {} } };
      var etfSymG = { name: "Symbol", paramName: "symbol", value: "SPY" };
      var etfFundG = { name: "Fund", paramName: "symbol", value: "VFIAX" };
      var etfHoldIt = { uid: "etf-profile-2", widgetId: "etf_holdings_tmx_obb", backend: "v5", x: 0, y: 0, w: 20, h: 14, params: {}, groups: ["Symbol"] };
      var mutInfoIt = { uid: "mutual-funds-3", widgetId: "yfinance_funds_info_yfinance_obb", backend: "v5", x: 0, y: 0, w: 20, h: 14, params: {}, groups: ["Fund"] };
      var tmxHoldDef = { widgetId: "etf_holdings_tmx_obb", name: "TMX Holdings", type: "table", endpoint: "/api/v1/etf/holdings", params: [{ paramName: "symbol", type: "text", show: true }, { paramName: "provider", value: "tmx" }], source: ["TMX"] };
      var yfHoldDef = { widgetId: "yfinance_funds_holdings_yfinance_obb", name: "Yahoo Holdings", type: "table", endpoint: "/api/v1/yfinance/funds/holdings", params: [{ paramName: "symbol", type: "text", show: true }], source: ["yFinance"] };
      var yfInfoDef = { widgetId: "yfinance_funds_info_yfinance_obb", name: "Fund Profile", type: "table", endpoint: "/api/v1/yfinance/funds/info", params: [{ paramName: "symbol", type: "text", show: true }], source: ["yFinance"] };
      T.S.widgets.v5 = Object.assign({}, keepWE || {}, {
        etf_holdings_tmx_obb: tmxHoldDef,
        yfinance_funds_holdings_yfinance_obb: yfHoldDef,
        yfinance_funds_info_yfinance_obb: yfInfoDef
      });
      T.S.concepts = Object.assign({}, keepCE || {}, {
        "fund.holdings": { label: "Fund holdings", members: [
          { b: "v5", w: "etf_holdings_tmx_obb", l: "TMX", mk: ["ca"], sym: "tmx" },
          { b: "v5", w: "yfinance_funds_holdings_yfinance_obb", l: "Yahoo Finance (top holdings)", mk: ["us", "other", "nordic", "ca"] }
        ] }
      });
      T.S.epIndex = null;
      T.S.cur = {
        id: "d:etfs", name: "ETFs & Mutual Funds", groups: [etfSymG, etfFundG],
        tabs: [
          { id: "etf-profile", name: "ETF Profile", items: [etfHoldIt] },
          { id: "etf-search-movers", name: "ETF Search & Movers", items: [] },
          { id: "mutual-funds", name: "Mutual Funds", items: [mutInfoIt] }
        ]
      };
      T.S.tabId = "etf-profile";
      T.S.cards = [
        { item: etfHoldIt, def: tmxHoldDef, destroy: function () {}, redrawParams: function () {}, refresh: function () {} },
        { item: mutInfoIt, def: yfInfoDef, destroy: function () {}, redrawParams: function () {}, refresh: function () {} }
      ];
      ok(T.routeItem(etfHoldIt, false) && etfHoldIt.widgetId === "yfinance_funds_holdings_yfinance_obb", "d:etfs holds routes SPY to Yahoo Finance");
      ok(etfHoldIt.groups.length === 1 && etfHoldIt.groups[0] === "Symbol", "applySource keeps Symbol group only and does not attach Fund (" + JSON.stringify(etfHoldIt.groups) + ")");
      T.paintGroups();
      var etfGroupLabels = Array.prototype.map.call(document.querySelectorAll("#groups .group label"), function (n) { return n.textContent; });
      ok(etfGroupLabels.join(",") === "Symbol", "ETF Profile shows only Symbol input, not Fund (" + etfGroupLabels.join(",") + ")");
      T.setGroup(etfSymG, "XIU.TO");
      ok(etfHoldIt.widgetId === "etf_holdings_tmx_obb" && etfHoldIt.groups.join(",") === "Symbol" && mutInfoIt.groups.join(",") === "Fund" && etfFundG.value === "VFIAX",
        "switching Symbol to XIU.TO routes ETF card to TMX without disturbing Fund group");
      var etfGroupLabels2 = Array.prototype.map.call(document.querySelectorAll("#groups .group label"), function (n) { return n.textContent; });
      ok(etfGroupLabels2.join(",") === "Symbol", "ETF Profile still shows only Symbol input after setGroup routing (" + etfGroupLabels2.join(",") + ")");
      T.setGroup(etfSymG, "SPY");
      var origOpenSec = T.openSecurity, openedSecs = [];
      T.openSecurity = function (sym) { openedSecs.push(sym); };
      try {
        T.broadcast({ uid: "etf-profile-2", widgetId: "yfinance_funds_holdings_yfinance_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "symbol", "PLTR");
        T.broadcast({ uid: "etf-profile-2", widgetId: "etf_holdings_tmx_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "symbol", "RY", { exchange: "TSX", country: "CA" });
        T.broadcast({ uid: "etf-profile-2", widgetId: "etf_holdings_tmx_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "symbol", "BBD.B", { exchange: "TSX", country: "CA" });
        T.broadcast({ uid: "etf-profile-2", widgetId: "etf_holdings_tmx_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "symbol", "VOO:US", { exchange: "ARCA", country: "US" });
        T.broadcast({ uid: "etf-profile-2", widgetId: "etf_holdings_tmx_obb", backend: "v5", params: {}, groups: ["Symbol"] }, "symbol", "FOO", { exchange: "TSXV", country: "CA" });
        ok(openedSecs.join(",") === "PLTR,RY.TO,BBD-B.TO,VOO,FOO.V" && etfSymG.value === "SPY",
          "clicking holdings routes Yahoo/TMX tickers cleanly without overwriting Symbol (" + openedSecs.join(",") + ")");
      } finally {
        T.openSecurity = origOpenSec;
      }
      T.S.tabId = "etf-search-movers";
      T.S.cards = [];
      T.broadcast({ uid: "etf-search-movers-2", widgetId: "etf_search_tmx_obb", backend: "v5", params: {}, groups: [] }, "symbol", "AMHE.U");
      ok(etfSymG.value === "AMHE-U.TO" && T.S.tabId === "etf-profile", "clicking TMX ETF search AMHE.U normalizes to AMHE-U.TO and switches to ETF Profile (" + etfSymG.value + ")");
      T.S.tabId = "etf-search-movers";
      T.broadcast({ uid: "etf-search-movers-2", widgetId: "etf_search_tmx_obb", backend: "v5", params: {}, groups: [] }, "symbol", "XIU");
      ok(etfSymG.value === "XIU.TO" && T.S.tabId === "etf-profile", "clicking TMX ETF search XIU normalizes to XIU.TO (" + etfSymG.value + ")");
    } finally {
      (T.S.cards || []).forEach(function (c) { try { if (c.destroy) c.destroy(); } catch (e) { /* ignore */ } });
      if (T.S.grid && T.S.grid.clear) T.S.grid.clear();
      if (grpBoxE) { grpBoxE.textContent = ""; keepGrpE.forEach(function (n) { grpBoxE.appendChild(n); }); }
      if (tabsBoxE) { tabsBoxE.textContent = ""; keepTabsE.forEach(function (n) { tabsBoxE.appendChild(n); }); }
      T.S.widgets.v5 = keepWE; T.S.concepts = keepCE; T.S.epIndex = keepEpE;
      T.S.cur = keepCurE; T.S.tabId = keepTabE; T.S.cards = keepCardsE; T.S.state = keepStE; T.S.stateBroken = keepBrokenE;
    }
  })();

  // ---- P4: readable month sort, bounded per-card timeouts, and 3-tier board widths at 1440 px
  ok(T.monthKey("Nov 2026") === 202611 && T.monthKey("Oct 2026") < T.monthKey("Nov 2026"), "readable recommendation months sort chronologically");
  ok(T.boardTier(1200) === 0 && T.boardTier(700) === 1 && T.boardTier(520) === 2 && T.boardTier(400) === 3 && T.boardTier(0) === 0,
    "board width tiers step cleanly");

  var brdFull = [{ name: "N1", quote: "Q1", price: 10, chg: 1, chg_pct: 0.1, spark: [1, 2, 3], w1: 0.02, m1: 0.05, m3: 0.1, ytd: 0.2, y1: 0.3, range52: 50, symbol: "S1" }];
  var bDefs = [
    { field: "name" }, { field: "quote" }, { field: "price" }, { field: "chg" }, { field: "chg_pct" },
    { field: "spark", renderFn: "sparkline" }, { field: "w1" }, { field: "m1" }, { field: "m3" }, { field: "ytd" }, { field: "y1" },
    { field: "range52", renderFn: "range" }, { field: "symbol" }
  ];
  var tFull = T.table(document.createElement("div"), { data: brdFull, colDefs: bDefs, curated: true, narrow: 0 });
  ok(tFull.shownNow().length === 13, "tier 0 keeps all 13 board columns");
  tFull.setNarrow(1);
  ok(tFull.shownNow().join(",") === "name,price,chg_pct,spark,w1,m1,ytd,y1,range52", "tier 1 drops quote/chg/m3/symbol");
  tFull.setNarrow(2);
  ok(tFull.shownNow().join(",") === "name,price,chg_pct,spark,ytd,y1", "tier 2 drops w1/m1/range52 too");
  tFull.setNarrow(3);
  ok(tFull.shownNow().join(",") === "name,price,chg_pct,w1,ytd", "tier 3 fits tight 1440 px slot with 5 columns");

  var brdYield = [{ name: "US 10Y", price: 4.2, chg: 5, chg_pct: 0.01, spark: [4.1, 4.2], w1: 2, m1: -3, m3: 10, ytd: 25, y1: 30, range52: 60, symbol: "TNX", _fmt: { chg: { suffix: " bp" } } }];
  var tYield = T.table(document.createElement("div"), { data: brdYield, colDefs: bDefs, curated: true, narrow: 3 });
  ok(tYield.shownNow().join(",") === "name,price,chg,chg_pct,ytd", "tier 3 yield board keeps bp chg");
  var tColsOverride = T.table(document.createElement("div"), { data: brdFull, colDefs: bDefs, curated: true, narrow: 3, cols: ["name", "price", "m3"] });
  ok(tColsOverride.shownNow().join(",") === "name,price,m3", "explicit cols override ignores width tier");
  var tQuote = T.table(document.createElement("div"), { data: [{ symbol: "AAPL", name: "Apple", price: 1, currency: "USD", ytd: 2 }, { symbol: "SHEL.L", name: "Shell", price: 2, currency: "GBp", ytd: 3 }],
    colDefs: [{ field: "symbol" }, { field: "name" }, { field: "price" }, { field: "currency" }, { field: "ytd" }], narrow: 3 });
  ok(tQuote.shownNow().indexOf("currency") >= 0, "tier 3 leaves a non-board table's currency column");

  // ---- UX fixes: TradingView FRED guard, FX/Auction newest-first sort, Nordics Market -> Company click-through
  var tvFred = T.frameUnsupported({ endpoint: "/api/v1/yfinance/tv_widget/view" }, { symbol: "FRED:DGS10" });
  ok(tvFred && /market tickers only/i.test(tvFred.text) && /FRED:DGS10/.test(tvFred.hint), "TradingView FRED id shows clear notice");
  ok(T.frameUnsupported({ endpoint: "/api/v1/yfinance/tv_widget/view" }, { symbol: "AAPL" }) === null, "TradingView AAPL allowed");
  ok(T.frameUnsupported({ endpoint: "/api/v1/sec/filing_viewer_app" }, { symbol: "FRED:DGS10" }) === null, "other frames untouched");

  var fxRows = [
    { execution_timestamp: "2026-08-25T10:00:00Z", pair: "EURUSD", expiration_date: "2099-09-01", strike: 1.1 },
    { execution_timestamp: "2026-11-20T12:00:00Z", pair: "EURUSD", expiration_date: "2099-12-01", strike: 1.12 }
  ];
  var fxTv = T.table(document.createElement("div"), { data: fxRows, colDefs: [{ field: "execution_timestamp", cellDataType: "date" }, { field: "pair" }, { field: "expiration_date", cellDataType: "date" }, { field: "strike" }] });
  ok(fxTv.toCSV(",").split("\r\n")[1].indexOf("2026-11-20") === 0, "trade log leading with execution_timestamp sorts newest first despite future expiration_date");
  var crvRows = [{ expiration_date: "2099-12-01", strike: 100 }, { expiration_date: "2099-09-01", strike: 95 }];
  var crvTv = T.table(document.createElement("div"), { data: crvRows, colDefs: [{ field: "expiration_date", cellDataType: "date" }, { field: "strike" }] });
  ok(crvTv.toCSV(",").split("\r\n")[1].indexOf("2099-09-01") === 0, "curve leading with expiration_date still sorts soonest first");

  var keepCur2 = T.S.cur, keepTab2 = T.S.tabId, keepCards2 = T.S.cards, keepSt2 = T.S.state, keepOpenSec = T.openSecurity, keepG2 = T.S.generated;
  var grpBox2 = document.getElementById("groups"), keepGrp2 = grpBox2 ? [].slice.call(grpBox2.childNodes) : [];
  try {
    var nSymG = { name: "Symbol", paramName: "symbol", type: "symbol", value: "VOLV B" };
    var nTabM = { id: "market", name: "Market", items: [{ uid: "m-0", widgetId: "x_board", backend: "x", params: {}, groups: [] }] };
    var nTabC = { id: "company", name: "Company", items: [{ uid: "c-0", widgetId: "nasdaq_nordic_info_nasdaq_obb", backend: "v5", params: {}, groups: ["Symbol"] }] };
    var nDash = { id: "d:eq-nordic", name: "Nordics", groups: [nSymG], tabs: [nTabM, nTabC] };
    T.S.generated = [nDash];
    T.S.state = { v: 2, dashboards: {}, groups: {} };
    T.S.cur = nDash; T.S.tabId = "market"; T.S.cards = [];
    var secOpened = [];
    T.openSecurity = function (s) { secOpened.push(s); };
    T.broadcast(null, "symbol", "NOVO-B.CO");
    ok(nSymG.value === "NOVO B" && T.S.tabId === "company", "Nordics Market click on NOVO-B.CO switches to Company tab with NOVO B");
    T.S.tabId = "market";
    T.broadcast(null, "symbol", "MAERSK A");
    ok(nSymG.value === "MAERSK A" && T.S.tabId === "company", "Nordics Market click on MAERSK A switches to Company tab");
    T.S.tabId = "market";
    T.broadcast(null, "symbol", "^OMX");
    ok(secOpened[0] === "^OMX" && T.S.tabId === "market", "Nordics Market click on index ^OMX stays on openSecurity");
  } finally {
    T.S.cur = keepCur2; T.S.tabId = keepTab2; T.S.cards = keepCards2; T.S.state = keepSt2; T.openSecurity = keepOpenSec; T.S.generated = keepG2;
    if (grpBox2) { grpBox2.textContent = ""; keepGrp2.forEach(function (n) { grpBox2.appendChild(n); }); }
  }

  // ---- W11: request limiting, grid compaction, formatting & CSV edge cases
  (function () {
    var rs = T._reqSlots, host = "http://127.0.0.1:59999";
    delete rs.slots[host];
    for (var ri = 0; ri < rs.max; ri++) rs.acquire(host);
    ok(rs.slots[host].n === 5 && rs.slots[host].q.length === 0, "request limiter fills up to MAX_PARALLEL (5)");
    var ac = new AbortController();
    var pQueued = rs.acquire(host), pAborted = rs.acquire(host, ac.signal);
    pAborted.catch(function () {});
    ok(rs.slots[host].q.length === 2, "6th and 7th requests queue");
    ac.abort();
    ok(rs.slots[host].q.length === 1 && rs.slots[host].n === 5, "aborting a queued request drops it without leaking a slot");
    rs.release(host);
    ok(rs.slots[host].n === 5 && rs.slots[host].q.length === 0, "release hands the slot directly to the queued waiter");
    for (var rj = 0; rj < rs.max; rj++) rs.release(host);
    ok(rs.slots[host].n === 0, "all slots released back to 0");
    delete rs.slots[host];
    ok(rs.isRateLimited("/api/v1/oecd/gdp?country=US") && !rs.isRateLimited("/api/v1/economy/gdp/nominal?provider=fred"), "OECD is rate-limited, FRED is not");
    ok(rs.isRateLimited("/api/v1/economy/calendar?provider=nasdaq") && rs.isRateLimited("/api/v1/nasdaq/markets/movers")
      && rs.rateLimitKey("/api/v1/oecd/gdp?country=US") === "oecd"
      && rs.rateLimitKey("/api/v1/economy/calendar?provider=nasdaq") === "nasdaq"
      && rs.rateLimitKey("/api/v1/nasdaq/markets/movers") === "nasdaq"
      && rs.rateLimitKey("/api/v1/economy/gdp/nominal?provider=fred") === "",
      "isRateLimited matches Nasdaq and rateLimitKey separates oecd vs nasdaq");
    var foNorm = rs.fetchOptions(false, ac.signal), foForce = rs.fetchOptions(true, ac.signal);
    ok(!rs.fetchOptions(true, ac.signal, true).headers, "scheduled card reloads leave provider TTLs in place");
    ok(rs.keepFor === undefined && !foNorm.headers && foForce.headers && foForce.headers["X-Terminal-Refresh"] === "1",
      "browser Cache API retired (no keepFor); forced refresh sends X-Terminal-Refresh: 1 while normal fetches send no extra header");

    var gItems = [
      { uid: "g0", x: 0, y: 10, w: 20, h: 4 },
      { uid: "g1", x: 0, y: 10, w: 20, h: 4 },
      { uid: "g2", x: 35, y: 2, w: 20, h: 5 }
    ];
    var canvas = document.createElement("div"), node = document.createElement("div"), grip = document.createElement("div");
    var title = document.createElement("div"), changed = 0, rect = { x: 0, y: 0, w: 10, h: 12 };
    canvas.style.width = "1600px"; document.body.appendChild(canvas);
    node.append(title, grip);
    var testGrid = T.grid(canvas, canvas, { onChange: function () { changed++; } });
    testGrid.add(rect, node, title, grip); testGrid.layout(false);
    function gesture(start, end) {
      start.dispatchEvent(new PointerEvent("pointerdown", { pointerId: 5, clientX: 10, clientY: 10 }));
      document.dispatchEvent(new PointerEvent("pointermove", { pointerId: 5, clientX: 160, clientY: 110 }));
      document.dispatchEvent(new PointerEvent(end, { pointerId: 5 }));
    }
    gesture(title, "pointercancel"); gesture(grip, "pointercancel");
    ok(!changed && rect.x === 0 && rect.h === 12 && rect.w === 10, "cancel drag and resize without committing");
    gesture(title, "pointerup"); gesture(grip, "pointerup");
    ok(changed === 2 && rect.x > 0 && rect.h > 12, "release commits drag and resize once each");
    testGrid.clear(); canvas.remove();
    T.grid.compact(gItems, gItems[1]);
    ok(gItems[1].y === 0 && gItems[0].y === 4 && gItems[2].x === 20 && gItems[2].y === 0, "grid.compact packs gaps, lets first win ties, clamps x to 40 cols");

    ok(T.fmtNum(null) === "null" && T.fmtNum(NaN) === "NaN" && T.fmtNum(Infinity) === "Infinity", "fmtNum handles non-finite inputs");
    ok(T.fmtNum(1.5e12, null, 1e9) === "1.50T" && T.fmtNum(2.4e9, null, 1e9) === "2.40B" && T.fmtNum(3.5e6, null, 1e6) === "3.50M", "fmtNum abbreviates T/B/M");
    ok(T.fmtNum(-120, { decimalPlaces: 0, paren: true, prefix: "$", suffix: "x" }) === "(120)", "fmtNum accounting parens");
    ok(T.csvCell("+CMD()", ",") === "'+CMD()" && T.csvCell("-cmd", ",") === "'-cmd" && T.csvCell("\t1+1", ",") === "'\t1+1", "csvCell neutralizes + / - / tab formulas");
    ok(T.csvCell('a, "b"', ",") === '"a, ""b"""' && T.csvCell({ value: 42, footnote: "x" }, ",") === "42", "csvCell quotes commas/quotes and unwraps footnote cell");
  })();

  // ---- W6: per-card state overrides, diff/merge round-trip & v3 -> v4 migration
  (function () {
    var keepS = T.S.state, keepG = T.S.generated, keepCur3 = T.S.cur, keepTab3 = T.S.tabId, keepBroken3 = T.S.stateBroken, keepCards3 = T.S.cards;
    try {
      T.S.stateBroken = true;
      var tplW = {
        id: "d:w6test", name: "W6 Test",
        groups: [{ name: "Symbol", paramName: "symbol", value: "AAPL" }],
        renamed: { "old-tab": "main" },
        tabs: [
          { id: "main", name: "Main", items: [
            { uid: "main-0", widgetId: "x_compare", backend: "x", x: 0, y: 0, w: 20, h: 10, params: { group: "hyperscalers", fact: "capex", period: "ttm" } },
            { uid: "main-1", widgetId: "x_compare", backend: "x", x: 20, y: 0, w: 20, h: 10, params: { group: "hyperscalers", fact: "debt" } },
            { uid: "main-2", widgetId: "derivatives_futures_curve_yfinance_obb", backend: "v5", x: 0, y: 12, w: 20, h: 12, params: { symbol: "CL" }, title: "WTI" },
            { uid: "main-3", widgetId: "derivatives_futures_curve_yfinance_obb", backend: "v5", x: 20, y: 12, w: 20, h: 12, params: { symbol: "GC" }, title: "Gold" }
          ] },
          { id: "sec", name: "Second", items: [
            { uid: "sec-0", widgetId: "w_sec", backend: "v5", x: 0, y: 5, w: 40, h: 10, params: { a: 1 } }
          ] }
        ]
      };
      ok(T.cardSig(tplW.tabs[0].items[0]) !== T.cardSig(tplW.tabs[0].items[1]), "cardSig distinguishes x_compare cards by group/fact");
      ok(T.cardSig(tplW.tabs[0].items[2]) !== T.cardSig(tplW.tabs[0].items[3]), "cardSig distinguishes futures curves by symbol");

      // Unopened/uncompacted tab produces zero overrides
      var curUnopened = T.mergeDashboard(tplW, null);
      ok(T.diffDashboard(tplW, curUnopened) === null, "unmodified dashboard (even with y=5 gap on sec-0) diffs to null");

      // Resize main-0 pushing down main-2: only main-0 gets h override (no spurious y override on main-2)
      var curResized = T.mergeDashboard(tplW, null);
      curResized.tabs[0].items[0].h = 16;
      curResized.tabs[0].items[2].y = 16;
      var ovResize = T.diffDashboard(tplW, curResized);
      ok(ovResize.overrides.main.cards["main-0"].h === 16 && !ovResize.overrides.main.cards["main-2"], "resizing main-0 does not create spurious y override on pushed-down main-2");

      // Reorder main-2 above main-0 round-trips cleanly
      var curSwap = T.mergeDashboard(tplW, null);
      curSwap.tabs[0].items[2].y = 0; curSwap.tabs[0].items[0].y = 12;
      var ovSwap = T.diffDashboard(tplW, curSwap);
      var reSwap = T.mergeDashboard(tplW, ovSwap);
      ok(reSwap.tabs[0].items[2].y === 0 && reSwap.tabs[0].items[0].y === 12, "vertical reorder round-trips via diff/merge");

      // Param delta + newly shipped param flow-through + explicit null clear + revert
      var curParam = T.mergeDashboard(tplW, null);
      curParam.tabs[0].items[0].params.period = "annual";
      curParam.tabs[0].items[0].params.group = null;
      curParam.tabs[0].items[0].title = "Custom Title";
      curParam.tabs[0].items[1].chart = { x: "date", ys: ["v"], type: "line" };
      curParam.tabs[0].items[2].chart = { x: "exp", ys: ["p"], type: "line" };
      curParam.tabs[0].items[2]._guessedChart = true;
      var ovParam = T.diffDashboard(tplW, curParam);
      ok(!ovParam.overrides.main.cards["main-2"], "auto-guessed table plot (_guessedChart) is not saved as layout edit");
      ok(ovParam.overrides.main.cards["main-0"].params.period === "annual" && ovParam.overrides.main.cards["main-0"].params.group === null && !("fact" in ovParam.overrides.main.cards["main-0"].params), "diffParams stores only changed/cleared keys");
      var tplWNew = JSON.parse(JSON.stringify(tplW));
      tplWNew.tabs[0].items[0].params.currency = "USD";
      var mergedNew = T.mergeDashboard(tplWNew, ovParam);
      ok(mergedNew.tabs[0].items[0].params.period === "annual" && mergedNew.tabs[0].items[0].params.group === null && mergedNew.tabs[0].items[0].params.currency === "USD" && mergedNew.tabs[0].items[0].title === "Custom Title" && mergedNew.tabs[0].items[1].chart.type === "line", "newly shipped params flow through alongside user param/title/chart overrides");

      // Shifted uids: inserting a new card at index 0 preserves overrides & hidden by sig without applying stale x/y
      var tplShift = JSON.parse(JSON.stringify(tplW));
      tplShift.tabs[0].items.unshift({ uid: "main-0", widgetId: "new_intro", backend: "x", x: 0, y: 0, w: 40, h: 6, params: {} });
      tplShift.tabs[0].items[1].uid = "main-1"; tplShift.tabs[0].items[2].uid = "main-2"; tplShift.tabs[0].items[3].uid = "main-3"; tplShift.tabs[0].items[4].uid = "main-4";
      var mergedShift = T.mergeDashboard(tplShift, ovParam);
      ok(mergedShift.tabs[0].items[0].widgetId === "new_intro" && !mergedShift.tabs[0].items[0].title && mergedShift.tabs[0].items[1].params.period === "annual" && mergedShift.tabs[0].items[1].title === "Custom Title", "override follows card by sig when template shifts uids, leaving new card untouched");

      // Tab rename, user tab deletion (not hiddenTabs), built-in tab deletion (hiddenTabs), added card, and libsel/srcsel non-leak
      var curTabs = T.mergeDashboard(tplW, null);
      curTabs.tabs[0].name = "Renamed Main";
      curTabs.tabs[0].items.push({ uid: "wuser123", widgetId: "custom_w", backend: "x", x: 0, y: 24, w: 20, h: 10, params: {} });
      curTabs.tabs[0].items[0]._orig = { widgetId: "x_compare", backend: "x", params: { group: "hyperscalers", fact: "capex", period: "ttm" } };
      curTabs.tabs[0].items[0].widgetId = "alt_compare";
      curTabs.tabs[0].items[1]._origLib = { widgetId: "x_compare", backend: "x", params: { group: "hyperscalers", fact: "debt" }, chart: undefined };
      curTabs.tabs[0].items[1]._choiceBase = { params: { ds: "a" } };
      curTabs.tabs[0].items[1].widgetId = "lib_choice_a"; curTabs.tabs[0].items[1].params = { ds: "a" };
      curTabs.tabs.push({ id: "u-custom1", name: "Mine", items: [], edited: true });
      curTabs.tabs = curTabs.tabs.filter(function (t) { return t.id !== "sec"; });
      var ovTabs = T.diffDashboard(tplW, curTabs);
      ok(ovTabs.overrides.main.name === "Renamed Main" && ovTabs.overrides.main.added.length === 1 && !ovTabs.overrides.main.cards, "srcsel/libsel wrappers do not leak into diffDashboard; added card and tab rename kept");
      ok(ovTabs.hiddenTabs.join() === "sec" && ovTabs.tabs.length === 1 && ovTabs.tabs[0].id === "u-custom1", "hidden built-in tab and user tab preserved");
      var reTabs = T.mergeDashboard(tplW, ovTabs);
      ok(reTabs.tabs.length === 2 && reTabs.tabs[0].name === "Renamed Main" && reTabs.tabs[0].items.length === 5 && reTabs.tabs[1].id === "u-custom1", "merged dashboard reflects renamed tab, added card, user tab and hidden built-in tab");
      reTabs.tabs = reTabs.tabs.filter(function (t) { return t.id !== "u-custom1"; });
      var ovNoUserTab = T.diffDashboard(tplW, reTabs);
      ok(!ovNoUserTab.tabs && ovNoUserTab.hiddenTabs.join() === "sec", "deleting a user tab drops it without adding to hiddenTabs");
      curParam.tabs[0].items[0].params.period = "ttm"; curParam.tabs[0].items[0].params.group = "hyperscalers";
      delete curParam.tabs[0].items[0].title; curParam.tabs[0].items[0].title = undefined;
      delete curParam.tabs[0].items[1].chart;
      ok(T.diffDashboard(tplW, curParam) === null, "reverting all edits returns null override record");
      var orphanMerge = T.mergeDashboard(tplW, { id: "d:w6test", mode: "overrides", overrides: { "removed-tab": { name: "Old", added: [{ uid: "wabc1234", widgetId: "x", backend: "x" }] } } });
      ok(orphanMerge.tabs.some(function (t) { return /from an older layout/.test(t.name) && t.items.length === 1; }), "added cards on a removed built-in tab survive as (from an older layout)");

      // touch() + setGroup() never overwrite override record with live S.cur
      T.S.generated = [tplW];
      T.S.state = { v: 4, dashboards: {}, groups: {}, ui: { collapsed: {} } };
      T.S.cur = T.mergeDashboard(tplW, null);
      T.S.tabId = "main";
      T.S.cards = [];
      T.S.cur.tabs[0].items[0].params.period = "annual";
      T.touch();
      ok(T.S.state.dashboards["d:w6test"].mode === "overrides" && T.S.state.dashboards["d:w6test"].overrides.main.cards["main-0"].params.period === "annual", "touch() saves compact override record for d:*");
      T.setGroup(T.S.cur.groups[0], "MSFT");
      ok(T.S.state.dashboards["d:w6test"].mode === "overrides" && T.S.state.groups["d:w6test"].Symbol === "MSFT", "setGroup() keeps override record intact instead of overwriting with S.cur");
      var ser = JSON.parse(T.serializeState());
      ok(ser.dashboards["d:w6test"].mode === "overrides" && !ser.dashboards["d:w6test"].groups, "serializeState emits compact v4 override record");

      // v3 -> v4 migration: restructured bond-lookup-trace + policy-expectations + viewPrefs + pref uid remap + app:* cleanup + idempotency
      var tplCredit = {
        id: "d:credit", name: "Credit", groups: [],
        tabs: [{ id: "bond-lookup-trace", name: "Bond Lookup (TRACE)", items: [
          { uid: "bond-lookup-trace-0", widgetId: "x_bond_lookup", backend: "x", x: 0, y: 0, w: 24, h: 18, params: {} },
          { uid: "bond-lookup-trace-1", widgetId: "x_bond_curve", backend: "x", x: 24, y: 0, w: 16, h: 18, params: {} },
          { uid: "bond-lookup-trace-2", widgetId: "finra_fixedincome_bond_historical_finra_obb", backend: "v5", x: 0, y: 18, w: 20, h: 16, params: {}, view: "chart", chart: { x: "date", ys: ["price"], type: "line" } },
          { uid: "bond-lookup-trace-3", widgetId: "fixedincome_corporate_bond_prices_finra_obb", backend: "v5", x: 20, y: 18, w: 20, h: 16, params: { issuer_name: "APPLE INC", limit: 1000 } }
        ] }]
      };
      var tplRates = {
        id: "d:rates", name: "Rates", groups: [],
        tabs: [{ id: "policy-expectations", name: "Policy Expectations", items: [
          { uid: "policy-expectations-0", widgetId: "x_policy_path", backend: "x", x: 0, y: 0, w: 20, h: 16, params: {} },
          { uid: "policy-expectations-1", widgetId: "economy_fomc_documents_federal_reserve_obb", backend: "v5", x: 20, y: 0, w: 20, h: 16, params: {} },
          { uid: "policy-expectations-2", widgetId: "sf_term_premium_federal_reserve_obb", backend: "v5", x: 0, y: 16, w: 20, h: 16, params: { start_date: "2015-01-01" }, view: "chart" }
        ] }]
      };
      T.S.generated = [tplCredit, tplRates];
      T.S.state = {
        v: 3,
        dashboards: {
          "d:credit": { id: "d:credit", edited: true, groups: [{ name: "G", value: "V1" }], tabs: [{ id: "bond-lookup-trace", name: "Bond Lookup (TRACE)", edited: true, items: [
            { uid: "bond-lookup-trace-0", widgetId: "fixedincome_corporate_bond_prices_finra_obb", backend: "v5", x: 0, y: 0, w: 40, h: 18, params: { issuer_name: "Take Two Interactive", limit: 1000 }, title: "Old Title" },
            { uid: "bond-lookup-trace-1", widgetId: "finra_fixedincome_bond_historical_finra_obb", backend: "v5", x: 0, y: 18, w: 40, h: 16, params: {}, flip: true }
          ] }] },
          "d:rates": { id: "d:rates", edited: true, tabs: [{ id: "policy-expectations", name: "Policy Expectations", edited: true, items: [
            { uid: "policy-expectations-0", widgetId: "x_policy_path", backend: "x", x: 0, y: 0, w: 20, h: 16, params: { currency: ["USD"] } },
            { uid: "policy-expectations-1", widgetId: "sf_term_premium_federal_reserve_obb", backend: "v5", x: 0, y: 16, w: 20, h: 16, params: { start_date: "2015-01-01" } },
            { uid: "policy-expectations-1n", widgetId: "economy_fomc_documents_federal_reserve_obb", backend: "v5", x: 0, y: 32, w: 40, h: 20, params: {} }
          ] }] },
          "app:v5:TMX": { id: "app:v5:TMX", source: "app", groups: [{ name: "Symbol", value: "RY" }], tabs: [{ id: "overview", items: [] }] },
          "user:mine": { id: "user:mine", source: "user", tabs: [{ id: "main", items: [{ uid: "u1" }] }] }
        },
        cardview: { "d:credit": { "bond-lookup-trace-0": { compact: true } } },
        colsel: { "d:credit": { "bond-lookup-trace-1": ["date", "price"] } }
      };
      var m1 = T.migrateOverrides();
      ok(T.S.state.v === 4 && m1.migrated.length === 2 && !T.S.state.dashboards["app:v5:TMX"] && T.S.state.groups["app:v5:TMX"].Symbol === "RY" && T.S.state.dashboards["user:mine"],
        "v3->v4 migration converts built-in dashboards, drops untouched app:* keeping groups, preserves user:*");
      var crM = T.mergeDashboard(tplCredit, T.S.state.dashboards["d:credit"]);
      ok(crM.tabs[0].items.length === 4 && crM.tabs[0].items[0].widgetId === "x_bond_lookup" && crM.tabs[0].items[2].view === "chart" && crM.tabs[0].items[2].chart.ys[0] === "price" && crM.tabs[0].items[3].params.issuer_name === "Take Two Interactive" && crM.tabs[0].items[3].title !== "Old Title",
        "migrated d:credit inherits new bond lookup/curve + chart view while keeping issuer_name");
      ok(T.S.state.cardview["d:credit"]["bond-lookup-trace-2"].flip === true && T.S.state.cardview["d:credit"]["bond-lookup-trace-2"].view === undefined && T.S.state.colsel["d:credit"]["bond-lookup-trace-2"].join() === "date,price",
        "migrated viewPrefs/colsel remap to shifted uid without suppressing newly shipped view:chart");
      var raM = T.mergeDashboard(tplRates, T.S.state.dashboards["d:rates"]);
      ok(raM.tabs[0].items.length === 3 && raM.tabs[0].items.filter(function (x) { return x.widgetId === "economy_fomc_documents_federal_reserve_obb"; }).length === 1 && raM.tabs[0].items[0].params.currency[0] === "USD",
        "migrated d:rates deduplicates manually added FOMC 1n against shipped card and keeps currency param");
      var m2 = T.migrateOverrides();
      ok(m2.migrated.length === 0 && m2.released.length === 0, "migrateOverrides is idempotent");
      var corruptOk = T.mergeDashboard(tplCredit, { id: "d:credit", mode: "overrides", overrides: { "gone-tab": { cards: {} } } });
      ok(corruptOk.tabs[0].items.length === 4, "partial/unknown override tab merges cleanly without throwing");
    } finally {
      T.S.state = keepS; T.S.generated = keepG; T.S.cur = keepCur3; T.S.tabId = keepTab3; T.S.stateBroken = keepBroken3; T.S.cards = keepCards3;
    }
  })();

  // ---- D2 / D3: derived RSSD group, paintGroups visibility, transitive clearDepParams, iframe .frame-wait lifecycle
  (function () {
    var bankGroups = [
      { name: "Bank", paramName: "symbol", value: "JPM" },
      { name: "RSSD", paramName: "rssd_id", value: "1039502", syncFrom: "Bank", syncUrl: "/x/bank_rssd" }
    ];
    var bhcprIt = { uid: "b1", params: {}, groups: [] };
    T.assignGroups(bhcprIt, { params: [{ paramName: "rssd_id", type: "text" }, { paramName: "section", type: "endpoint" }] }, bankGroups);
    ok(bhcprIt.groups.join() === "RSSD", "assignGroups binds RSSD to rssd_id-only card");
    var callIt = { uid: "b2", params: {}, groups: [] };
    T.assignGroups(callIt, { params: [{ paramName: "symbol", type: "text" }, { paramName: "rssd_id", type: "text" }] }, bankGroups);
    ok(callIt.groups.join() === "Bank", "assignGroups prefers primary Bank group when card accepts symbol");
    var bankTpl = {
      id: "d:banking", name: "Money & Banking", groups: bankGroups,
      tabs: [{ id: "regulators-reports", name: "Regulators & Reports", items: [{ uid: "regulators-reports-3", widgetId: "ffiec_bhcpr_federal_reserve_obb", backend: "v5", params: {}, groups: ["RSSD"] }] }]
    };
    var bankOld = {
      id: "d:banking", edited: true,
      tabs: [{ id: "regulators-reports", name: "Regulators & Reports", edited: true, items: [{ uid: "fed-banks-3", widgetId: "ffiec_bhcpr_federal_reserve_obb", backend: "v5", params: { rssd_id: "1039502" } }] }]
    };
    ok(!T.mergeDashboard(bankTpl, bankOld).edited, "legacy default param now driven by a new group (RSSD=1039502) releases tab cleanly");

    var keepCur4 = T.S.cur, keepTab4 = T.S.tabId;
    var grpBox4 = document.getElementById("groups"), keepGrp4 = grpBox4 ? [].slice.call(grpBox4.childNodes) : [];
    try {
      T.S.cur = { id: "d:banking", name: "Money & Banking", groups: bankGroups, tabs: [{ id: "reg", name: "Reg", items: [bhcprIt] }] };
      T.S.tabId = "reg";
      T.paintGroups();
      var labels = [].map.call(grpBox4.querySelectorAll(".group label"), function (l) { return l.textContent; });
      ok(labels.indexOf("Bank") >= 0 && labels.indexOf("RSSD") >= 0, "paintGroups shows both Bank and derived RSSD when tab uses RSSD");
    } finally {
      T.S.cur = keepCur4; T.S.tabId = keepTab4;
      if (grpBox4) { grpBox4.textContent = ""; keepGrp4.forEach(function (n) { grpBox4.appendChild(n); }); }
    }

    var stage4 = document.createElement("div");
    stage4.style.cssText = "width:600px;height:400px;overflow:auto;";
    document.body.appendChild(stage4);
    try {
      var depIt = { uid: "d-dep", widgetId: "ffiec_fin_rep", backend: "v5", params: { report_type: "FR Y-9C", section: "HI", period: "20251231" }, groups: ["RSSD"] };
      var depDef = {
        widgetId: "ffiec_fin_rep", name: "FFIEC Financial Report", type: "table", endpoint: "/__test_ffiec",
        params: [
          { paramName: "rssd_id", type: "text" },
          { paramName: "report_type", type: "endpoint", optionsEndpoint: "/__rt", optionsParams: { rssd_id: "$rssd_id" } },
          { paramName: "section", type: "endpoint", optionsEndpoint: "/__sec", optionsParams: { rssd_id: "$rssd_id", report_type: "$report_type" } },
          { paramName: "period", type: "endpoint", optionsEndpoint: "/__per", optionsParams: { report_type: "$report_type" } }
        ]
      };
      var rssdG = { name: "RSSD", paramName: "rssd_id", value: "1039502" };
      var depCard = T.widget({
        item: depIt, def: depDef, backend: { id: "v5", name: "Test", url: "" }, scroller: stage4,
        groupOf: function (it, p) { return p === "rssd_id" ? rssdG : null; },
        groupsOf: function () { return [rssdG]; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; },
        onChange: function () {}, onRemove: function () {}, relayout: function () {}
      });
      var depEff = depCard.effParams();
      ok(depEff.report_type === "FR Y-9C" && depEff.section === "HI" && depEff.period === "20251231", "saved picks apply for the bank the card was built with");
      rssdG.value = "1068025";
      depCard.redrawParams("rssd_id");
      depEff = depCard.effParams();
      ok(depIt.params.report_type === "FR Y-9C" && depIt.params.section === "HI" && depIt.params.period === "20251231" &&
        depEff.rssd_id === "1068025" && depEff.report_type == null && depEff.section == null && depEff.period == null,
        "another bank (rssd_id) hides report_type, section and period transitively for this view, without editing the layout (P3-06)");
      rssdG.value = "1039502";
      depCard.redrawParams("rssd_id");
      depEff = depCard.effParams();
      ok(depEff.report_type === "FR Y-9C" && depEff.section === "HI" && depEff.period === "20251231", "back on the first bank, its saved picks apply again");
      // P3-06: a strike or target price belongs to its ticker. Another dashboard ticker hides it for this view (no +611,011%
      // rows, review B5), never deletes it from the layout, and never calls onChange (which would mark the tab edited).
      var pxG = { name: "Symbol", paramName: "symbol", value: "AAPL" }, pxChanges = 0;
      var pxIt = { uid: "px-1", widgetId: "px_target", backend: "v5", params: { target_price: 250, strike: 240 }, groups: ["Symbol"] };
      var pxCard = T.widget({
        item: pxIt, def: { widgetId: "px_target", name: "Price target", type: "table", endpoint: "/__test_px",
          params: [{ paramName: "symbol", type: "text", value: "AAPL" }, { paramName: "target_price", type: "number" }, { paramName: "strike", type: "number" }] },
        backend: { id: "v5", name: "Test", url: "" }, scroller: stage4,
        groupOf: function (it, p) { return p === "symbol" ? pxG : null; }, groupsOf: function () { return [pxG]; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; },
        onChange: function () { pxChanges++; }, onRemove: function () {}, relayout: function () {}
      });
      ok(pxCard.effParams().target_price === 250 && pxCard.effParams().strike === 240, "saved target price and strike apply to their ticker");
      pxG.value = "^SPX";
      pxCard.redrawParams("symbol");
      ok(pxIt.params.target_price === 250 && pxIt.params.strike === 240 && pxCard.effParams().target_price == null && pxCard.effParams().strike == null && pxChanges === 0,
        "another ticker hides target price and strike for this view, keeps them in the layout, and does not call onChange");
      pxG.value = "AAPL";
      pxCard.redrawParams("symbol");
      ok(pxCard.effParams().target_price === 250 && pxCard.effParams().strike === 240 && pxChanges === 0, "back on AAPL, its target price and strike apply again");
      pxCard.destroy();
      var bond = { name: "Bond", paramName: "cusip", value: "037833100", resetWith: "Issuer" };
      var scenario = { cusip: bond.value, price: 95, ytm: 5.25, settlement: "2026-12-21" };
      var pricer = T.widget({
        item: { uid: "pricing", widgetId: "x_bond_pricer", params: scenario, groups: ["Bond"] },
        def: { widgetId: "x_bond_pricer", name: "Bond pricer", type: "markdown", endpoint: "/__test_pricer",
          params: ["cusip", "price", "ytm", "settlement"].map(function (n) { return { paramName: n, type: "text" }; }) },
        groupOf: function (_, n) { return n === "cusip" ? bond : null; }, groupsOf: function () { return [bond]; },
        backend: { id: "x", name: "Test", url: "" }, scroller: stage4, siblings: function () { return []; },
        onChange: function () {}, onRemove: function () {}, relayout: function () {}
      });
      ok(pricer.effParams().price === 95 && pricer.effParams().ytm === 5.25, "scenario matches saved bond");
      bond.value = "594918104";
      pricer.redrawParams("cusip");
      ok(pricer.effParams().price == null && pricer.effParams().ytm == null && pricer.effParams().settlement === scenario.settlement && scenario.price === 95 &&
        pricer.head.textContent.includes(bond.value), "new CUSIP uses TRACE sale and retitles without editing saved scenario");
      bond.value = null;
      pricer.redrawParams("cusip");
      ok(pricer.effParams().cusip == null, "issuer reset never revives saved CUSIP");
      pricer.destroy();
      [["expiry", "strike"], ["crop", "contract"], ["country", "sovereign"], ["country", "central_bank"],
        ["rssd_id", "cert"], ["eventid", "spillover"]].forEach(function (pair) {
        var child = { name: "child", paramName: pair[1], value: "old" };
        var groups = [{ name: "parent", paramName: pair[0], value: "old" }, child];
        ok(T.selection.changes(groups, { parent: "new" }).get(child) === null &&
          T.selection.changes(groups, { parent: "new", child: "paired" }).get(child) === "paired", "atomic reset " + pair.join(" → "));
      });
      depCard.destroy();

      var frIt = { uid: "fr-1", widgetId: "tmx_equity_asset_info_obb", backend: "v5", params: { symbol: "RY", theme: "dark" }, groups: [] };
      var frDef = { widgetId: "tmx_equity_asset_info_obb", name: "TMX Asset Info", type: "iframe", endpoint: "/__test_tmx_frame", params: [{ paramName: "symbol", type: "text" }], source: ["TMX"] };
      var frCard = T.widget({
        item: frIt, def: frDef, backend: { id: "v5", name: "Test", url: "" }, scroller: stage4,
        groupOf: function () { return null; }, groupsOf: function () { return []; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; },
        onChange: function () {}, onRemove: function () {}, relayout: function () {}
      });
      frCard.node.classList.add("max");
      stage4.appendChild(frCard.node);
      frCard.check();
      var waitEl = frCard.node.querySelector(".frame-wait"), ifrEl = frCard.node.querySelector("iframe");
      ok(!!waitEl && !!ifrEl && ifrEl.style.visibility === "hidden", "iframe mounts with .frame-wait overlay and hidden visibility");
      ifrEl.dispatchEvent(new Event("load"));
      ok(!frCard.node.querySelector(".frame-wait") && ifrEl.style.visibility === "", "iframe load event removes .frame-wait and reveals iframe");
      frCard.refresh(true);
      var ifrErr = frCard.node.querySelector("iframe");
      ifrErr.dispatchEvent(new Event("error"));
      ok(!frCard.node.querySelector(".frame-wait") && /did not load/i.test((frCard.node.querySelector(".msg.err") || {}).textContent || ""), "iframe error event removes wait overlay and shows error message");
      frCard.destroy();

      // ---- Phase 3A: SWR footer vs failed-fetch stale, E1 honest alternative copy, and ? Help modal accuracy
      var footSwr = document.createElement("div");
      T.renderTrust(footSwr, { results: [1], cached: "Cached 2026-11-21 19:50 (10 min old) · refreshing", delayed: "Delayed prices from Yahoo Finance" });
      ok(footSwr.querySelector(".cache-note") && footSwr.querySelector(".cache-note").textContent === "cached · refreshing"
        && /Cached .* · refreshing/.test(footSwr.querySelector(".cache-note").title)
        && !footSwr.querySelector(".stale-note") && footSwr.textContent.indexOf("Source not answering") < 0 && footSwr.textContent.indexOf("⚠") < 0,
        "SWR cached note renders calmly without warning or 'Source not answering'");
      var footStale = document.createElement("div");
      T.renderTrust(footStale, { results: [1], stale: "Source not answering: showing the copy saved 2026-11-20 12:00 (30 h old)" });
      ok(footStale.querySelector(".stale-note") && /⚠ Source not answering: showing the copy saved/.test(footStale.querySelector(".stale-note").textContent)
        && !footStale.querySelector(".cache-note"),
        "failed-fetch stale note renders warning without .cache-note");

      // a substituted source is named on the card, list answers included (Cboe 403, 2026-11-21)
      var subList = [{ strike: 100 }]; subList.fallback = "Cboe refused its feed. Yahoo chain";
      var footSub = document.createElement("div");
      T.renderTrust(footSub, subList);
      ok(footSub.textContent.indexOf("Yahoo chain") >= 0, "a list answer shows its substitute note");
      var subSrc = T.substituteSources("Cboe, Yahoo Finance", "note");
      ok(T.sourceLabel(subSrc) === "Cboe · Yahoo Finance" && subSrc[1].url === "https://finance.yahoo.com/", "substitute sources are named and linked");
      var subQuote = T.classifyError("Yahoo Finance has no bid/ask quotes for SPX right now, so strategies cannot be priced.", 400, { source: "Cboe" });
      ok(subQuote.cls === "message" && /no bid\/ask/.test(subQuote.text), "missing live quotes is explained, not reported as a bug");

      var e1NoFree = T.classifyError("Missing credential 'eia_api_key'", 400, { source: "U.S. EIA", provider: "eia", hasFreeOnTab: false });
      var e1WithFree = T.classifyError("Missing credential 'eia_api_key'", 400, { source: "U.S. EIA", provider: "eia", hasFreeOnTab: true });
      var e1PaidNoFree = T.classifyError("402 Payment Required", 402, { source: "FMP", provider: "fmp", hasFreeOnTab: false });
      var e1PaidWithFree = T.classifyError("402 Payment Required", 402, { source: "FMP", provider: "fmp", hasFreeOnTab: true });
      ok(e1NoFree.hint.indexOf("Other cards") < 0 && e1PaidNoFree.hint.indexOf("Other cards") < 0,
        "E1: no 'Other cards on this tab' promise when tab has no free card");
      ok(/Other cards on this tab work without one\./.test(e1WithFree.hint) && /Other cards on this tab work without a paid plan\./.test(e1PaidWithFree.hint)
        && e1WithFree.hint.indexOf("cover the same data") < 0 && e1PaidWithFree.hint.indexOf("cover the same data") < 0,
        "E1: honest alternative copy only when tab has free cards, never 'cover the same data'");
      ok(T.classifyError("No options found for SAP.DE", 400, { source: "Cboe", provider: "cboe", symbol: "SAP.DE" }).hint.indexOf("selector at the top") < 0,
        "covered error omits source selector promise when no alternative exists");
      ok(T.classifyError("No answer after 45 seconds. The source is slow or not responding.", 0, { source: "OECD" }).cls === "upstream",
        "client request timeout classifies as upstream, never 'our bug'");

      // needsKey card names a free source when there is one, even before scrolling into view
      var nkIt = { uid: "nk-1", widgetId: "eia_test", backend: "v5", params: {}, groups: [], needsKey: "eia_api_key" };
      var nkDef = { widgetId: "eia_test", name: "EIA Test", type: "table", endpoint: "/__eia", params: [], source: ["U.S. EIA"] };
      var hasFree = false;
      var nkCard = T.widget({
        item: nkIt, def: nkDef, backend: { id: "v5", name: "Test", url: "" }, scroller: stage4,
        groupOf: function () { return null; }, groupsOf: function () { return []; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; },
        alternatives: function () { return [{ label: "U.S. EIA", value: "v5:eia_test", current: true }, { label: "Cboe (needs a key)", value: "v5:x", current: false }].concat(hasFree ? [{ label: "FRED", value: "v5:y", current: false }] : []); },
        onChange: function () {}, onRemove: function () {}, relayout: function () {}
      });
      stage4.appendChild(nkCard.node);
      nkCard.check();
      ok(!!nkCard.node.querySelector('[data-empty="key"]'), "missing optional key gets its own empty state");
      ok(!nkCard.node.querySelector(".spin") && /Needs the free EIA key\.Add the EIA key/.test(nkCard.node.textContent || ""),
        "needsKey card renders immediately on check() without waiting on spinner when off-screen");
      var nkHint1 = (nkCard.node.querySelector(".msg .hint") || {}).textContent || "";
      ok(!nkHint1, "needsKey card promises no other source when there is none without a key: " + nkHint1);
      hasFree = true;
      nkCard.refresh(true);
      var nkHint2 = (nkCard.node.querySelector(".msg .hint") || {}).textContent || "";
      ok(/^Switch to a free source with the selector/.test(nkHint2), "needsKey card says that another source has the same without a key: " + nkHint2);
      nkCard.destroy();

      // Help: the shortcut keys first, then how things are found, what the parts of a card are, and where faults go
      var helpBtn = document.getElementById("btn-help");
      ok(!!helpBtn, "help button present");
      helpBtn.click();
      var helpPane = document.getElementById("set-help"), helpText = helpPane.textContent;
      ok(!helpPane.hidden && helpPane.querySelectorAll(".keys-list .help-row").length === T.shortcuts().length && T.shortcuts().length > 10, "help lists every shortcut key there is");
      ok(/CUSIP/.test(helpText) && /FRED:/.test(helpText) && /TRACE/.test(helpText) && /CDS/.test(helpText) && /Reload/.test(helpText) && /60 rows/.test(helpText) && /as of/.test(helpText) && /MCP/.test(helpText),
        "and says how to search, what the tools of a card do, and how scripts and assistants get the data");
      ok(!/Setup-Keys|api_keys\.env/.test(document.body.textContent), "nobody is sent to a script or a file for a key");
      document.querySelector(".ai-settings .modal-x").click();

      // v0.6.0 UX checks: Stage 3 requestTimeout 70s, / focuses goto, double-click header maximizes, chart footer note helper
      // (the Stage 3 70 s requestTimeout check runs after boot, with the per-route table)
      ok(T.chartFooterNote({ warning: "Test warning", convention: "5Y window" }) === "⚠ Test warning · 5Y window"
        && T.chartFooterNote({ convention: "5Y window" }) === "5Y window"
        && T.chartFooterNote({ convention: "5Y window", layout: { annotations: [{ text: "5Y window" }] } }) === ""
        && T.chartFooterNote({ warning: "Test warning", convention: "5Y window", layout: { annotations: [{ text: "5Y window" }] } }) === "⚠ Test warning"
        && T.chartFooterNote({}) === "", "chartFooterNote formats warning + convention without duplicating in-chart annotations");

      var gotoEl = document.getElementById("goto");
      if (gotoEl) {
        gotoEl.blur();
        document.dispatchEvent(new KeyboardEvent("keydown", { key: "/", bubbles: true, cancelable: true }));
        ok(document.activeElement === gotoEl, "/ shortcut focuses #goto search bar");
        gotoEl.blur();
      }
      var keepGrpS = T.S.cur, keepTabS = T.S.tabId, grpBoxS = document.getElementById("groups");
      var savedGrpChildrenS = grpBoxS ? [].slice.call(grpBoxS.childNodes) : [];
      try {
        var symGroup = { name: "Symbol", paramName: "symbol", value: "AAPL" };
        T.S.cur = { id: "d:test-s", name: "Test S", groups: [symGroup], tabs: [{ id: "t1", name: "T1", items: [{ uid: "ts1", widgetId: "w1", backend: "x", params: {}, groups: ["Symbol"] }] }] };
        T.S.tabId = "t1";
        T.paintGroups();
        var symIn = document.querySelector('#groups input[data-group-param="symbol"]');
        if (symIn) {
          var maxGuard = document.createElement("div");
          maxGuard.className = "w max";
          document.body.appendChild(maxGuard);
          try {
            symIn.blur();
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "s", bubbles: true, cancelable: true }));
            ok(document.activeElement === symIn && document.activeElement !== gotoEl, "s shortcut focuses #groups Symbol input without jumping to #goto");
            symIn.value = "NVDA";
            symIn.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
            ok(symIn.value === "AAPL" && document.activeElement !== symIn && maxGuard.classList.contains("max"),
              "Escape in Symbol input restores previous ticker, blurs, and keeps maximized card intact");
            if (gotoEl) {
              gotoEl.focus();
              gotoEl.dispatchEvent(new KeyboardEvent("keydown", { key: "s", bubbles: true, cancelable: true }));
              ok(document.activeElement === gotoEl, "s while typing inside an input does not steal focus");
              gotoEl.blur();
            }
          } finally {
            maxGuard.remove();
            T.closePop();
          }
        } else {
          ok(false, "Symbol input rendered for s shortcut check");
        }
        var ctryGroup = { name: "Country", paramName: "country", value: "US" };
        T.S.cur = { id: "d:test-ns", name: "Test Non-Sym", groups: [ctryGroup], tabs: [{ id: "t1", name: "T1", items: [{ uid: "tns1", widgetId: "w1", backend: "x", params: {}, groups: ["Country"] }] }] };
        T.S.tabId = "t1";
        T.paintGroups();
        var ctryIn = document.querySelector('#groups input[data-group-param="country"]');
        if (ctryIn) {
          ctryIn.blur();
          document.dispatchEvent(new KeyboardEvent("keydown", { key: "s", bubbles: true, cancelable: true }));
          ok(document.activeElement !== ctryIn, "s does not focus a non-symbol #groups input (Country)");
        } else {
          ok(false, "Country input rendered for non-symbol s guard check");
        }
      } finally {
        T.S.cur = keepGrpS; T.S.tabId = keepTabS;
        if (grpBoxS) { grpBoxS.textContent = ""; savedGrpChildrenS.forEach(function (n) { grpBoxS.appendChild(n); }); }
      }

      var chartDef = {
        widgetId: "x_test_chart_foot", name: "Test chart", endpoint: "/x/test_chart_foot",
        type: "chart", params: [], source: ["SEC"], raw: true, refetch: 0
      };
      var chartItem = { uid: "tc1", backend: "x", widgetId: "x_test_chart_foot", x: 0, y: 0, w: 6, h: 6, params: {} };
      var relaid = 0;
      var chartCard = T.widget({
        item: chartItem, def: chartDef, backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: stage4,
        groupOf: function () { return null; }, groupsOf: function () { return []; }, overrides: function () { return {}; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; }, alternatives: function () { return []; },
        hasFreeOnTab: function () { return true; }, onChange: function () {}, onRemove: function () {}, relayout: function () { relaid++; }
      });
      stage4.appendChild(chartCard.node);
      var hd = chartCard.node.querySelector(".w-head");
      ok(!chartCard.node.classList.contains("max"), "card not maximized initially");
      hd.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      ok(chartCard.node.classList.contains("max") && relaid === 1, "double-clicking .w-head maximizes card");
      hd.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      ok(!chartCard.node.classList.contains("max") && relaid === 2, "double-clicking .w-head restores card");
      var subEl = chartCard.node.querySelector(".w-sub");
      subEl.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      ok(!chartCard.node.classList.contains("max") && relaid === 2, "double-clicking .w-sub source label does not maximize card");
      chartCard.destroy();
    } finally {
      stage4.remove();
    }
  })();

  // ---- UX pre-warm banner, slow-source retry backoff & non-disruptive backend arrival
  (function () {
    ok(Array.isArray(T.SLOW_RETRY_DELAYS) && T.SLOW_RETRY_DELAYS.length >= 3 && T.SLOW_RETRY_DELAYS[0] >= 10, "slow-source auto-retry schedule exported");
    ok(/15 s/.test(T.slowRetryMessage(15)), "slowRetryMessage formats countdown clearly");

    var keepWarm = T.S.warm;
    var wBan = document.getElementById("warm-banner"), wSt = document.getElementById("warm-status");
    try {
      T.paintWarm({ phase: "landing", done: 2, total: 4, current: "Market news" });
      ok(wBan && wBan.classList.contains("hidden") && wSt && !wSt.classList.contains("hidden") && /2\/4/.test(wSt.textContent), "paintWarm says in the sidebar only how far the first data is");
      T.paintWarm({ phase: "background", bg_done: 1, bg_total: 4 });
      ok(wBan.classList.contains("hidden") && !wSt.classList.contains("hidden") && /1\/4/.test(wSt.textContent), "paintWarm goes on in the sidebar while more data is loaded");
      T.paintWarm({ phase: "ready" });
      ok(wBan.classList.contains("hidden") && wSt.classList.contains("hidden"), "paintWarm clears indicators when ready");
      T.paintWarm({ phase: "idle" });
      ok(wBan.classList.contains("hidden") && wSt.classList.contains("hidden"), "paintWarm clears indicators when idle");
    } finally {
      T.paintWarm(keepWarm || null);
    }

    var canvasEl = document.getElementById("canvas");
    var keepCurW = T.S.cur, keepTabW = T.S.tabId, keepCardsW = T.S.cards, keepWidgetsW = T.S.widgets,
      keepStateW = T.S.state, keepByIdW = T.S.byId, keepGridW = T.S.grid;
    var keepCanvasChildren = canvasEl ? [].slice.call(canvasEl.childNodes) : [];
    try {
      var missingItem = { uid: "m1", backend: "v5", widgetId: "w_rec", x: 0, y: 0, w: 6, h: 6, manual: "Click to load", params: {} };
      var healthyItem = { uid: "h1", backend: "v5", widgetId: "w_ok", x: 6, y: 0, w: 6, h: 6, params: {} };
      var missingCard = T.missingWidget(missingItem, function () {}, { id: "v5", name: "V5", up: false });
      var healthyNode = document.createElement("div");
      healthyNode.className = "w";
      var healthyRetried = 0;
      var replacedUids = [];
      var healthyCard = {
        node: healthyNode, item: healthyItem, def: null, missing: false, backend: "v5",
        retryIfFailed: function () { healthyRetried++; }, destroy: function () {}
      };
      canvasEl.appendChild(missingCard.node);
      canvasEl.appendChild(healthyNode);
      T.S.cur = { id: "d:test", name: "Test", groups: [], tabs: [{ id: "t1", name: "T1", items: [missingItem, healthyItem] }] };
      T.S.tabId = "t1";
      T.S.state = { v: 4, dashboards: {}, groups: {}, view: {}, libsel: {}, srcsel: {}, colsel: {}, cardview: {}, ui: {} };
      T.S.byId = Object.assign({}, keepByIdW, { v5: { id: "v5", name: "V5", url: "http://127.0.0.1:6900", up: true } });
      T.S.grid = {
        replace: function (it, node) {
          replacedUids.push(it.uid);
          if (missingCard.node.parentNode) missingCard.node.parentNode.replaceChild(node, missingCard.node);
        },
        remove: function () {},
        layout: function () {}
      };
      T.S.cards = [missingCard, healthyCard];
      T.S.widgets = Object.assign({}, keepWidgetsW, {
        v5: { w_rec: { widgetId: "w_rec", name: "Recovered", endpoint: "/api/v1/none", type: "table", params: [] } }
      });
      T.applyBackendArrival({ id: "v5", name: "V5", up: true });
      var replacedMissing = T.S.cards.filter(function (c) { return c.item && c.item.uid === "m1"; })[0];
      ok(replacedUids.join() === "m1" && replacedMissing && !replacedMissing.missing, "applyBackendArrival replaces only previously missing card");
      ok(healthyNode.parentNode === canvasEl && healthyRetried === 1, "applyBackendArrival preserves healthy card DOM without tearing it down");
    } finally {
      (T.S.cards || []).forEach(function (c) { if (c && c.destroy) try { c.destroy(); } catch (e) {} });
      T.S.cur = keepCurW; T.S.tabId = keepTabW; T.S.cards = keepCardsW; T.S.widgets = keepWidgetsW;
      T.S.state = keepStateW; T.S.byId = keepByIdW; T.S.grid = keepGridW;
      if (canvasEl) { canvasEl.textContent = ""; keepCanvasChildren.forEach(function (n) { canvasEl.appendChild(n); }); }
    }
  })();

  // ---- v0.7.0 checks: 3-state text sort, transposed filter, sparkline zero safety, arrival routing & instant _stmtview
  (function () {
    var sortBox = document.createElement("div");
    T.table(sortBox, {
      data: [{ name: "Banana", v: 2 }, { name: "Apple", v: 1 }, { name: "Cherry", v: 3 }],
      colDefs: [{ field: "name", headerName: "Name", cellDataType: "text" }, { field: "v", headerName: "Val", cellDataType: "number" }]
    });
    var th0 = function () { return sortBox.querySelector("th"); };
    var firstCell = function () { return sortBox.querySelector("tbody td").textContent; };
    ok(firstCell() === "Banana" && th0().getAttribute("aria-sort") === "none", "text column starts unsorted");
    th0().click();
    ok(firstCell() === "Apple" && th0().getAttribute("aria-sort") === "ascending", "1st click sorts text ascending");
    th0().click();
    ok(firstCell() === "Cherry" && th0().getAttribute("aria-sort") === "descending", "2nd click sorts text descending");
    th0().click();
    ok(firstCell() === "Banana" && th0().getAttribute("aria-sort") === "none", "3rd click restores original order (3-state text sort)");

    var tfBox = document.createElement("div"), tfCount = "";
    var tfTbl = T.table(tfBox, {
      data: [{ price: 10, eps: 2, margin: 0.2 }],
      colDefs: [
        { field: "price", headerName: "Price", cellDataType: "number" },
        { field: "eps", headerName: "EPS", cellDataType: "number" },
        { field: "margin", headerName: "Operating Margin", cellDataType: "number" }
      ],
      onCount: function (c) { tfCount = c; }
    });
    tfTbl.setTranspose(true);
    tfTbl.setFilter("margin");
    ok(tfBox.querySelectorAll("tbody tr").length === 1 && /1 of 3 fields/.test(tfCount), "transposed table filters fields cleanly");

    var spBox = document.createElement("div");
    T.table(spBox, {
      data: [{ s: "ZERO", hist: [0, 5, 10] }],
      colDefs: [{ field: "s", cellDataType: "text" }, { field: "hist", renderFn: "sparkline" }]
    });
    var spTip = spBox.querySelector("td.spark title");
    ok(spTip && !/Infinity|NaN/.test(spTip.textContent) && /\(–\)/.test(spTip.textContent), "sparkline zero base handles tooltip without Infinity/NaN");

    var canvasEl = document.getElementById("canvas");
    var keepCurR = T.S.cur, keepTabR = T.S.tabId, keepCardsR = T.S.cards, keepWidgetsR = T.S.widgets,
      keepStateR = T.S.state, keepByIdR = T.S.byId, keepGridR = T.S.grid, keepConceptsR = T.S.concepts;
    var keepChildrenR = canvasEl ? [].slice.call(canvasEl.childNodes) : [];
    try {
      T.S.concepts = Object.assign({}, keepConceptsR, {
        "company.overview": {
          label: "Company overview",
          members: [
            { b: "v5", w: "sec_company_overview_sec_obb", l: "SEC", mk: ["us"] },
            { b: "v5", w: "tmx_equity_asset_info_obb", l: "TMX", mk: ["ca"], sym: "tmx" }
          ]
        }
      });
      var caItem = { uid: "ca1", backend: "v5", widgetId: "sec_company_overview_sec_obb", x: 0, y: 0, w: 6, h: 6, params: {}, groups: ["Symbol"] };
      var caMissing = T.missingWidget(caItem, function () {}, { id: "v5", name: "V5", up: false });
      canvasEl.appendChild(caMissing.node);
      T.S.cur = { id: "d:route-test", name: "Route", groups: [{ name: "Symbol", paramName: "symbol", value: "SU.TO" }], tabs: [{ id: "t1", name: "T1", items: [caItem] }] };
      T.S.tabId = "t1";
      T.S.state = { v: 4, dashboards: {}, groups: {}, view: {}, libsel: {}, srcsel: {}, colsel: {}, cardview: {}, ui: {} };
      T.S.byId = Object.assign({}, keepByIdR, { v5: { id: "v5", name: "V5", url: "http://127.0.0.1:6900", up: true } });
      T.S.grid = { replace: function () {}, remove: function () {}, layout: function () {} };
      T.S.cards = [caMissing];
      T.S.widgets = Object.assign({}, keepWidgetsR, {
        v5: {
          sec_company_overview_sec_obb: { widgetId: "sec_company_overview_sec_obb", name: "SEC Overview", endpoint: "/api/v1/sec", type: "table", params: [{ paramName: "symbol" }] },
          tmx_equity_asset_info_obb: { widgetId: "tmx_equity_asset_info_obb", name: "TMX Overview", endpoint: "/api/v1/tmx", type: "table", params: [{ paramName: "symbol" }] }
        }
      });
      T.applyBackendArrival({ id: "v5", name: "V5", up: true });
      ok(caItem.widgetId === "tmx_equity_asset_info_obb", "applyBackendArrival routes missing Canadian card to TMX on backend recovery");
    } finally {
      (T.S.cards || []).forEach(function (c) { if (c && c.destroy) try { c.destroy(); } catch (e) {} });
      T.S.cur = keepCurR; T.S.tabId = keepTabR; T.S.cards = keepCardsR; T.S.widgets = keepWidgetsR;
      T.S.state = keepStateR; T.S.byId = keepByIdR; T.S.grid = keepGridR; T.S.concepts = keepConceptsR;
      if (canvasEl) { canvasEl.textContent = ""; keepChildrenR.forEach(function (n) { canvasEl.appendChild(n); }); }
    }
  })();

  // ---- reliability hardening: exports, empty plotFigure, frame arrival & postMessage origin, hidden resize, awaited getJSON & restartServices
  ok(typeof T.clearAllCaches === "function", "T.clearAllCaches is exported");
  ok(typeof T.getJSON === "function", "T.getJSON is exported");
  ok(document.getElementById("btn-restart") !== null, "index.html contains #btn-restart");
  ok(typeof T.restartServices === "function", "app.js defines and exposes restartServices for #btn-restart");
  ok(document.getElementById("btn-stop") !== null && typeof T.stopTerminal === "function", "index.html has #btn-stop and app.js exposes stopTerminal");

  (function () {
    var pfNode = document.createElement("div");
    T.plotFigure(pfNode, { data: [], layout: {} });
    ok(/No chart data returned/.test(pfNode.textContent || ""), "plotFigure renders clear message for empty data: []");

    var stageF = document.createElement("div");
    stageF.style.cssText = "position:fixed;left:-9999px;top:0;width:600px;height:400px";
    document.body.appendChild(stageF);
    try {
      var makeStubCtx = function (def) {
        return {
          item: { uid: "f_" + def.widgetId, backend: "v5", widgetId: def.widgetId, params: {} },
          def: def, backend: { id: "v5", url: "http://127.0.0.1:6900" }, scroller: stageF,
          groupOf: function () { return null; }, groupsOf: function () { return []; }, overrides: function () { return {}; },
          setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; }, alternatives: function () { return []; },
          hasFreeOnTab: function () { return false; }, onChange: function () {}, onRemove: function () {}, relayout: function () {}
        };
      };
      var wIframe = T.widget(makeStubCtx({ widgetId: "tv_i", name: "TV Iframe", endpoint: "/api/v1/tv_i", type: "iframe", params: [] }));
      var wHtml = T.widget(makeStubCtx({ widgetId: "tv_h", name: "TV Html", endpoint: "/api/v1/tv_h", type: "html", params: [] }));
      var wTable = T.widget(makeStubCtx({ widgetId: "tbl_i", name: "Tbl", endpoint: "/api/v1/tbl", type: "table", params: [] }));
      ok(wIframe.isFrame === true && wHtml.isFrame === true && wTable.isFrame === false, "T.widget exposes isFrame for iframe/html cards only");

      // postMessage origin check & cleanup on destroy()
      stageF.appendChild(wIframe.node);
      wIframe.refresh(true);
      var fr2 = wIframe.node.querySelector("iframe");
      ok(wIframe.ownsFrame(fr2.contentWindow, new URL(fr2.src).origin) && !wIframe.ownsFrame(window, new URL(fr2.src).origin) &&
        !wIframe.ownsFrame(fr2.contentWindow, "https://untrusted.invalid"), "frame selection requires both ownership and the exact origin");
      ok(fr2 && wIframe.node.querySelector(".frame-wait") !== null, "iframe card renders loading waitBox before ready message");
      window.dispatchEvent(new MessageEvent("message", { data: { type: "openbb-chart-ready" }, origin: "http://evil.example", source: fr2.contentWindow }));
      ok(wIframe.node.querySelector(".frame-wait") !== null, "onChartMsg rejects postMessage from unexpected origin");
      window.dispatchEvent(new MessageEvent("message", { data: { type: "openbb-chart-ready" }, origin: "http://127.0.0.1:6900", source: fr2.contentWindow }));
      ok(wIframe.node.querySelector(".frame-wait") === null && fr2.style.visibility === "", "onChartMsg accepts postMessage from iframe origin and reveals chart");

      stageF.appendChild(wHtml.node);
      wHtml.refresh(true);
      var frH = wHtml.node.querySelector("iframe");
      var frHWin = frH && frH.contentWindow;
      wHtml.destroy();
      window.dispatchEvent(new MessageEvent("message", { data: { type: "openbb-chart-ready" }, origin: "http://127.0.0.1:6900", source: frHWin }));
      ok(wHtml.node.querySelector(".frame-wait") === null, "destroy() cleans up frame body and chart message listener cleanly");

      wIframe.destroy();
      wTable.destroy();
    } finally {
      stageF.remove();
    }

    // applyBackendArrival refreshes iframe/html cards with force=true and calls retryIfFailed on data cards
    var canvasEl = document.getElementById("canvas");
    var keepCurF = T.S.cur, keepTabF = T.S.tabId, keepCardsF = T.S.cards, keepWidgetsF = T.S.widgets,
      keepStateF = T.S.state, keepByIdF = T.S.byId, keepGridF = T.S.grid;
    try {
      var refIframe = [], refHtml = [], refTbl = 0, retriedTbl = 0;
      var itIf = { uid: "if1", backend: "v5", widgetId: "w_if", params: {} };
      var itHt = { uid: "ht1", backend: "v5", widgetId: "w_ht", params: {} };
      var itTb = { uid: "tb1", backend: "v5", widgetId: "w_tb", params: {} };
      T.S.cur = { id: "d:frame-arr", name: "FrameArr", groups: [], tabs: [{ id: "t1", name: "T1", items: [itIf, itHt, itTb] }] };
      T.S.tabId = "t1";
      T.S.state = { v: 4, dashboards: {}, groups: {}, view: {}, libsel: {}, srcsel: {}, colsel: {}, cardview: {}, ui: {} };
      T.S.byId = Object.assign({}, keepByIdF, { v5: { id: "v5", name: "V5", url: "http://127.0.0.1:6900", up: true } });
      T.S.grid = { replace: function () {}, remove: function () {}, layout: function () {} };
      T.S.widgets = Object.assign({}, keepWidgetsF, {
        v5: {
          w_if: { widgetId: "w_if", endpoint: "/api/v1/if", type: "iframe", params: [] },
          w_ht: { widgetId: "w_ht", endpoint: "/api/v1/ht", type: "html", params: [] },
          w_tb: { widgetId: "w_tb", endpoint: "/api/v1/tb", type: "table", params: [] }
        }
      });
      T.S.cards = [
        { item: itIf, def: T.S.widgets.v5.w_if, isFrame: true, backend: "v5", refresh: function (f) { refIframe.push(f); }, retryIfFailed: function () {}, destroy: function () {} },
        { item: itHt, def: T.S.widgets.v5.w_ht, isFrame: false, backend: "v5", refresh: function (f) { refHtml.push(f); }, retryIfFailed: function () {}, destroy: function () {} },
        { item: itTb, def: T.S.widgets.v5.w_tb, isFrame: false, backend: "v5", refresh: function () { refTbl++; }, retryIfFailed: function () { retriedTbl++; }, destroy: function () {} }
      ];
      T.applyBackendArrival({ id: "v5", name: "V5", up: true });
      ok(refIframe.length === 1 && refIframe[0] === true && refHtml.length === 1 && refHtml[0] === true
        && refTbl === 0 && retriedTbl === 1,
        "applyBackendArrival calls refresh(true) on iframe and html cards and retryIfFailed() on data cards");
    } finally {
      T.S.cur = keepCurF; T.S.tabId = keepTabF; T.S.cards = keepCardsF; T.S.widgets = keepWidgetsF;
      T.S.state = keepStateF; T.S.byId = keepByIdF; T.S.grid = keepGridF;
    }
  })();

  // Wait for initial UI boot() before running awaited fetch-stubbed integration checks
  for (var bw = 0; bw < 80 && !T.S.booted; bw++) {
    await new Promise(function (r) { setTimeout(r, 50); });
  }
  ok(!!T.S.booted, "UI booted before async integration checks");
  // per-route timeouts: the table /api/config served at boot
  ok(T.requestTimeout("/x/valuation_bands?symbol=TTWO") === 70000
    && T.requestTimeout("/x/roic_dupont?symbol=AMZN") === 70000
    && T.requestTimeout("/x/gex_strike?symbol=SPY") === 70000, "Stage 3 composite routes get 70s requestTimeout");
  ok(T.requestTimeout("/x/board?preset=us_equity", false) === 30000
    && T.requestTimeout("/api/v1/yfinance/estimates/recommendations?symbol=AAPL", false) === 30000
    && T.requestTimeout("/x/chart?symbol=AAPL", false) === 60000
    && T.requestTimeout("/api/v1/cboe/options/surface?symbol=SPX", false) === 70000
    && T.requestTimeout("/api/v1/derivatives/options/chains?provider=cboe&symbol=SPX", false) === 70000
    && T.requestTimeout("/x/policy_path?currency=USD", false) === 70000
    && T.requestTimeout("/x/global_yields?countries=g10", false) === 70000
    && T.requestTimeout("/api/v1/oecd/gdp?country=US", false) === 70000
    && T.requestTimeout("/api/v1/sec/filing_headers", true) === 70000
    && T.requestTimeout("/api/v1/custom/endpoint", false) === 45000,
    "bounded per-card timeouts by route/provider");
  // the table is the server's (/api/config budgets): a different table changes the answer; a bad pattern is skipped
  var servedBudgets = T.budgetTable;
  T.setBudgets({ default_ms: 11000, files_ms: 12000, views: { board: 13000 }, patterns: [["(", 1], ["provider=oecd", 14000]] });
  ok(T.requestTimeout("/x/board?preset=fx", false) === 13000 && T.requestTimeout("/api/v1/x?provider=oecd", false) === 14000
    && T.requestTimeout("/x/chart?symbol=A", false) === 11000 && T.requestTimeout("/api/v1/sec/a", true) === 12000,
    "per-route timeouts come from the served table");
  T.setBudgets(servedBudgets);

  // P4-06: T.request bounds every wait and relays the caller's abort
  await (async function () {
    var saved = window.fetch;
    window.fetch = function (u, init) {
      return new Promise(function (res, rej) { init.signal.addEventListener("abort", function () { var a = new Error("aborted"); a.name = "AbortError"; rej(a); }); });
    };
    try {
      var te = null;
      try { await T.request("/never", { timeout: 40 }); } catch (e) { te = e; }
      ok(te && te.timedOut && te.name === "TimeoutError" && te.errorKind === "timeout", "T.request times out with a typed error");
      var outer = new AbortController(), ae = null;
      var pr = T.request("/never", { timeout: 0, signal: outer.signal });
      outer.abort();
      try { await pr; } catch (e) { ae = e; }
      ok(ae && ae.name === "AbortError" && !ae.timedOut, "the caller's abort is relayed, not reported as a timeout");
    } finally {
      window.fetch = saved;
    }
  })();


  // Awaited getJSON retry, non-OK preservation, OECD no-retry & hidden-tab needPlotResize checks
  var origFetch = window.fetch;
  try {
    T.clearAllCaches();
    var calls503 = 0;
    window.fetch = async function (u, opts) {
      if (String(u).indexOf("/api/v1/test_503_") >= 0) {
        calls503++;
        if (calls503 === 1) return { ok: false, status: 503, headers: new Headers(), text: async function () { return "Service Unavailable"; } };
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"ok":true}'; } };
      }
      return origFetch(u, opts);
    };
    var res503 = await T.getJSON("http://127.0.0.1:6950/api/v1/test_503_" + Date.now(), true);
    ok(calls503 === 2 && res503 && res503.ok === true, "getJSON retries once on HTTP 503");

    var callsTrunc = 0;
    window.fetch = async function (u, opts) {
      if (String(u).indexOf("/api/v1/test_trunc_") >= 0) {
        callsTrunc++;
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"broken":'; } };
      }
      return origFetch(u, opts);
    };
    var truncErr = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/test_trunc_" + Date.now(), true); } catch (e) { truncErr = e; }
    ok(callsTrunc === 2 && truncErr && /incomplete response/i.test(truncErr.message), "getJSON retries once on truncated JSON before failing cleanly");
    ok(T.classifyError(truncErr.message, 200, { source: "Yahoo Finance" }).cls === "upstream", "incomplete response classifies as upstream (not bug)");

    // Empty-body retry returning HTTP 500 throws HTTP error instead of returning null
    var callsYfErr = 0;
    window.fetch = async function (u, opts) {
      if (String(u).indexOf("/api/v1/yfinance/test_empty_500") >= 0) {
        callsYfErr++;
        if (callsYfErr === 1) return { ok: true, status: 200, headers: new Headers(), text: async function () { return ""; } };
        return { ok: false, status: 500, headers: new Headers(), text: async function () { return JSON.stringify({ detail: "Yahoo upstream failed" }); } };
      }
      return origFetch(u, opts);
    };
    var yfErr = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/yfinance/test_empty_500", true); } catch (e) { yfErr = e; }
    ok(callsYfErr === 2 && yfErr && yfErr.status === 500 && /Yahoo upstream failed/.test(yfErr.message), "getJSON throws HTTP 500 after empty-body retry instead of returning null");

    // Truncated-JSON retry returning HTTP 502 throws HTTP error instead of incomplete-response
    var callsTrunc502 = 0;
    window.fetch = async function (u, opts) {
      if (String(u).indexOf("/api/v1/test_trunc_502") >= 0) {
        callsTrunc502++;
        if (callsTrunc502 === 1) return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"broken":'; } };
        return { ok: false, status: 502, headers: new Headers(), text: async function () { return JSON.stringify({ detail: "Bad Gateway" }); } };
      }
      return origFetch(u, opts);
    };
    var trunc502Err = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/test_trunc_502", true); } catch (e) { trunc502Err = e; }
    ok(callsTrunc502 === 2 && trunc502Err && trunc502Err.status === 502 && /Bad Gateway/.test(trunc502Err.message), "getJSON throws HTTP 502 after truncated-JSON retry");

    // OECD URLs never retry on 503 or truncated JSON, and 429 arms limitedUntil
    var callsOecd503 = 0, callsOecdTrunc = 0, callsOecd429 = 0;
    window.fetch = async function (u, opts) {
      var su = String(u);
      if (su.indexOf("test_oecd_503") >= 0) {
        callsOecd503++;
        return { ok: false, status: 503, headers: new Headers(), text: async function () { return "Service Unavailable"; } };
      }
      if (su.indexOf("/api/v1/oecd/test_trunc") >= 0) {
        callsOecdTrunc++;
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"broken":'; } };
      }
      if (su.indexOf("/api/v1/oecd/test_429") >= 0) {
        callsOecd429++;
        if (callsOecd429 === 1) return { ok: false, status: 429, headers: new Headers(), text: async function () { return JSON.stringify({ detail: "Too Many Requests" }); } };
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"ok":true}'; } };
      }
      return origFetch(u, opts);
    };
    var oecdErr503 = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/economy/gdp?provider=oecd&t=test_oecd_503", true); } catch (e) { oecdErr503 = e; }
    ok(callsOecd503 === 1 && oecdErr503 && oecdErr503.status === 503, "getJSON never retries OECD URL on 503");

    var oecdErrTrunc = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/oecd/test_trunc", true); } catch (e) { oecdErrTrunc = e; }
    ok(callsOecdTrunc === 1 && oecdErrTrunc && /incomplete response/i.test(oecdErrTrunc.message), "getJSON never retries OECD URL on truncated JSON");

    var oecdErr429a = null, oecdErr429b = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/oecd/test_429", true); } catch (e) { oecdErr429a = e; }
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/oecd/test_429", true); } catch (e) { oecdErr429b = e; }
    ok(callsOecd429 === 1 && oecdErr429a && oecdErr429b && /Too Many Requests/i.test(oecdErr429b.message),
      "OECD 429 sets limitedUntil cooldown so next call skips fetch");
    T.clearAllCaches();
    var oecdOk = await T.getJSON("http://127.0.0.1:6950/api/v1/oecd/test_429", true);
    ok(callsOecd429 === 2 && oecdOk && oecdOk.ok === true, "T.clearAllCaches clears OECD limitedUntil cooldown");

    // Nasdaq URLs never retry on 503 or truncated JSON, and per-provider cooldown does not block OECD
    var callsNasdaq503 = 0, callsNasdaqTrunc = 0, callsNasdaq400 = 0, callsNasdaq429 = 0, callsOecdWhileNasdaq = 0, callsNasdaqOther = 0;
    window.fetch = async function (u, opts) {
      var su = String(u);
      if (su.indexOf("test_nasdaq_503") >= 0) {
        callsNasdaq503++;
        return { ok: false, status: 503, headers: new Headers(), text: async function () { return "Service Unavailable"; } };
      }
      if (su.indexOf("/api/v1/nasdaq/test_trunc") >= 0) {
        callsNasdaqTrunc++;
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"broken":'; } };
      }
      if (su.indexOf("/api/v1/nasdaq/test_400_rl") >= 0) {
        callsNasdaq400++;
        if (callsNasdaq400 === 1) return { ok: false, status: 400, headers: new Headers(), text: async function () { return JSON.stringify({ detail: "Nasdaq rate limit reached" }); } };
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"ok":true}'; } };
      }
      if (su.indexOf("/api/v1/nasdaq/test_429") >= 0) {
        callsNasdaq429++;
        if (callsNasdaq429 === 1) return { ok: false, status: 429, headers: new Headers(), text: async function () { return JSON.stringify({ detail: "Too Many Requests" }); } };
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"ok":true}'; } };
      }
      if (su.indexOf("/api/v1/nasdaq/test_other_card") >= 0) {
        callsNasdaqOther++;
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"other":true}'; } };
      }
      if (su.indexOf("/api/v1/oecd/test_unblocked") >= 0) {
        callsOecdWhileNasdaq++;
        return { ok: true, status: 200, headers: new Headers(), text: async function () { return '{"oecd":true}'; } };
      }
      return origFetch(u, opts);
    };
    var nasdaqErr503 = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/economy/calendar?provider=nasdaq&t=test_nasdaq_503", true); } catch (e) { nasdaqErr503 = e; }
    ok(callsNasdaq503 === 1 && nasdaqErr503 && nasdaqErr503.status === 503, "getJSON never retries Nasdaq URL on 503");

    var nasdaqErrTrunc = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_trunc", true); } catch (e) { nasdaqErrTrunc = e; }
    ok(callsNasdaqTrunc === 1 && nasdaqErrTrunc && /incomplete response/i.test(nasdaqErrTrunc.message), "getJSON never retries Nasdaq URL on truncated JSON");

    var nasdaqErr400a = null, nasdaqErr400b = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_400_rl", true); } catch (e) { nasdaqErr400a = e; }
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_400_rl", true); } catch (e) { nasdaqErr400b = e; }
    var oecdUnblocked = await T.getJSON("http://127.0.0.1:6950/api/v1/oecd/test_unblocked", true);
    ok(callsNasdaq400 === 1 && nasdaqErr400a && nasdaqErr400b && /Nasdaq rate limit/i.test(nasdaqErr400b.message)
      && callsOecdWhileNasdaq === 1 && oecdUnblocked && oecdUnblocked.oecd === true,
      "Nasdaq 400 rate limit arms Nasdaq cooldown without blocking OECD URLs");

    T.clearAllCaches();
    var nasdaqErr429a = null, nasdaqErr429b = null;
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_429", true); } catch (e) { nasdaqErr429a = e; }
    try { await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_429", true); } catch (e) { nasdaqErr429b = e; }
    ok(callsNasdaq429 === 1 && nasdaqErr429a && nasdaqErr429b && /Too Many Requests/i.test(nasdaqErr429b.message),
      "Nasdaq 429 arms Nasdaq cooldown so next call skips fetch");
    var nasdaqOther = await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_other_card", true);
    ok(callsNasdaqOther === 1 && nasdaqOther && nasdaqOther.other === true,
      "Nasdaq cooldown covers only the failed URL; other Nasdaq cards still reach the backend (its cache serves them)");
    T.clearAllCaches();
    var nasdaqOk = await T.getJSON("http://127.0.0.1:6950/api/v1/nasdaq/test_429", true);
    ok(callsNasdaq429 === 2 && nasdaqOk && nasdaqOk.ok === true, "T.clearAllCaches clears Nasdaq cooldown");
    ok(T.classifyError("Nasdaq rate limit reached (temporarily blocked). Cooling down for ~120s.", 400, { source: "Nasdaq", provider: "nasdaq" }).cls === "ratelimit"
      && T.classifyError("Nasdaq rate limit reached (HTTP 403).", 400, { source: "Nasdaq", provider: "nasdaq" }).cls === "ratelimit",
      "Nasdaq rate-limit and temporary-block errors classify as ratelimit (never missing Nasdaq Data Link key)");
    ok(/about 8 minutes/.test(T.classifyError("Nasdaq rate limit active (HTTP 429). Cooling down for ~480s.", 400, { source: "Nasdaq", provider: "nasdaq" }).hint)
      && /about 45 seconds/.test(T.classifyError("Nasdaq rate limit active (HTTP 429). Cooling down for ~45s.", 400, { source: "Nasdaq", provider: "nasdaq" }).hint)
      && /about 2 minutes/.test(T.classifyError("Too Many Requests", 429, { source: "Nasdaq", provider: "nasdaq" }).hint),
      "rate-limit hint uses the backend's ~Ns cooldown when given (480s -> 8 minutes, 45s -> 45 seconds)");

    // A chart follows its own box: nothing while it is 0x0, one resize when it is seen again with another size, none when the size is the same
    var rsStage = document.createElement("div");
    rsStage.style.cssText = "position:fixed;left:0;top:0;width:520px;height:360px;visibility:hidden";
    document.body.appendChild(rsStage);
    var origPlotResize = window.Plotly && window.Plotly.Plots && window.Plotly.Plots.resize;
    var rsCalls = 0;
    try {
      window.fetch = async function (u, opts) {
        if (String(u).indexOf("/__plot_resize_test") >= 0) {
          return {
            ok: true, status: 200, headers: new Headers(),
            text: async function () { return JSON.stringify({ data: [{ type: "scatter", x: ["2026-01-01", "2026-01-02"], y: [10, 11] }], layout: {} }); }
          };
        }
        return origFetch(u, opts);
      };
      var rsCard = T.widget({
        item: { uid: "rs1", backend: "x", widgetId: "x_rs", params: {} },
        def: { widgetId: "x_rs", name: "RS Chart", endpoint: "/__plot_resize_test", type: "chart", params: [] },
        backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: rsStage,
        groupOf: function () { return null; }, groupsOf: function () { return []; }, overrides: function () { return {}; },
        setGroup: function () {}, broadcast: function () {}, siblings: function () { return []; }, alternatives: function () { return []; },
        hasFreeOnTab: function () { return false; }, onChange: function () {}, onRemove: function () {}, relayout: function () {}
      });
      rsStage.appendChild(rsCard.node);
      rsCard.node.style.cssText += ";width:100%;height:300px";        // a box of its own; else it is as wide as what is in it
      rsCard.check();
      await new Promise(function (r) { setTimeout(r, 80); });
      var plotEl = rsCard.node.querySelector(".plot");
      ok(plotEl && plotEl.data && plotEl.data.length === 1, "chart rendered for hidden-tab resize test");
      ok(!plotEl._responsiveChartHandler, "a chart leaves no listener on the window");
      if (window.Plotly && window.Plotly.Plots) {
        window.Plotly.Plots.resize = function (gd) { rsCalls++; return origPlotResize.call(window.Plotly.Plots, gd); };
      }
      // An observer speaks only after the browser has drawn a frame, and virtual time can run past a frame that a slow
      // computer has not drawn yet. Requests hold virtual time, so wait with them until a second observer has seen 0x0.
      var rsBox = async function (width) {                           // hidden (0) or this wide; the resizes it made
        var n = rsCalls, there = false, look = new ResizeObserver(function (seen) { there = (seen[seen.length - 1].contentRect.width > 0) === (width > 0); });
        rsStage.style.display = width ? "" : "none";
        if (width) rsStage.style.width = width + "px";
        look.observe(rsCard.node);
        for (var i = 0; !there && i < 1000; i++) await (await origFetch("/api/config", { cache: "no-store" })).text();
        look.disconnect();
        ok(there, "the browser reported the card as " + (width ? "in front" : "0x0"));
        await new Promise(function (r) { setTimeout(r, 400); });     // the observer waits 120 ms, Plotly another 100
        return rsCalls - n;
      };
      var callsWhileHidden = await rsBox(0), rsWide = await rsBox(700);
      var rsSame = await rsBox(0) + await rsBox(700);
      ok(callsWhileHidden === 0 && rsWide === 1 && rsSame === 0, "a hidden chart is fitted once when it is seen in another size, and not when nothing changed: " + [callsWhileHidden, rsWide, rsSame]);
      ok(Math.abs(plotEl._fullLayout.width - plotEl.clientWidth) <= 1, "and fills its box: " + plotEl._fullLayout.width + " of " + plotEl.clientWidth);
      rsCard.destroy();
    } finally {
      if (window.Plotly && window.Plotly.Plots && origPlotResize) window.Plotly.Plots.resize = origPlotResize;
      rsStage.remove();
    }

    // restartServices() UI flow: error detail, failed restart, offline backend probe, and recovery with missingWidget + /x/ reload
    var canvasEl2 = document.getElementById("canvas");
    var keepBackends = T.S.backends, keepByIdS = T.S.byId, keepWidgetsS = T.S.widgets, keepCardsS = T.S.cards,
      keepCurS = T.S.cur, keepTabS = T.S.tabId, keepStateS = T.S.state, keepGridS = T.S.grid,
      keepRestarting = T.S.restarting, keepBooted = T.S.booted, keepToast = T.toast;
    var keepCanvas2 = canvasEl2 ? [].slice.call(canvasEl2.childNodes) : [];
    var btnRst = document.getElementById("btn-restart");
    var toasts = [];
    T.toast = function (msg, isErr) { toasts.push({ msg: String(msg), err: !!isErr }); };
    try {
      T.S.booted = true;
      var fakeV5 = { id: "v5", name: "Main data service", url: "http://127.0.0.1:6900", up: true, count: 0 };
      var fakeX = { id: "x", name: "Terminal views", url: "", up: true, count: 1 };
      T.S.backends = [fakeV5, fakeX];
      T.S.byId = { v5: fakeV5, x: fakeX };
      T.S.widgets = { x: { x_test: { widgetId: "x_test", name: "X", endpoint: "/x/test", type: "table", params: [] } } };
      T.S.cards = [];
      T.S.cur = null;

      // Case 1: 400 with {"detail": ...}
      window.fetch = async function (u, opts) {
        if (String(u) === "/api/services/restart") {
          return { ok: false, status: 400, headers: new Headers(), json: async function () { return { detail: "Legacy V4 backend is not active." }; } };
        }
        return origFetch(u, opts);
      };
      await T.restartServices();
      ok(!T.S.restarting && !btnRst.disabled && toasts.some(function (t) { return t.err && /Legacy V4 backend is not active/.test(t.msg); }),
        "restartServices surfaces server JSON detail on error and restores button");

      // Case 2: restart worker reports last_ok: false -> error toast, no 'restarted' toast
      toasts.length = 0;
      window.fetch = async function (u, opts) {
        var su = String(u);
        if (su === "/api/services/restart") return { ok: true, status: 202, headers: new Headers(), json: async function () { return { ok: true, restart_seq: 1 }; } };
        if (su === "/api/services") return { ok: true, status: 200, headers: new Headers(), json: async function () { return { v5: { state: "stopped" }, restart: { restarting: false, seq: 1, last_ok: false, error: "boom restart" } }; } };
        return origFetch(u, opts);
      };
      await T.restartServices();
      ok(!T.S.restarting && !btnRst.disabled && toasts.some(function (t) { return t.err && /boom restart/.test(t.msg); })
        && !toasts.some(function (t) { return /reloading widgets/i.test(t.msg); }),
        "restartServices aborts cleanly with error toast when restart worker fails");

      // Case 3: backend probe fails after restart -> never toasts 'Data services restarted'
      toasts.length = 0;
      window.fetch = async function (u, opts) {
        var su = String(u);
        if (su === "/api/services/restart") return { ok: true, status: 202, headers: new Headers(), json: async function () { return { ok: true, restart_seq: 2 }; } };
        if (su === "/api/services") return { ok: true, status: 200, headers: new Headers(), json: async function () { return { v5: { state: "running", reachable: true }, restart: { restarting: false, seq: 2, last_ok: true, error: "" } }; } };
        if (su === "http://127.0.0.1:6900/") throw new Error("offline");
        return origFetch(u, opts);
      };
      await T.restartServices();
      ok(!T.S.restarting && !toasts.some(function (t) { return /Data services restarted/i.test(t.msg); })
        && toasts.some(function (t) { return t.err && /offline|waiting/i.test(t.msg); }),
        "restartServices never toasts success when backend probe fails");

      // Case 4: successful recovery when S.widgets.v5 is empty -> loadBackend recovers missingWidget and reloads /x/ card once
      toasts.length = 0;
      var xRefreshes = 0;
      var replacedRestartUids = [];
      var mRstItem = { uid: "mr1", backend: "v5", widgetId: "w_rec", x: 0, y: 0, w: 6, h: 6, manual: "Click", params: {} };
      var xRstItem = { uid: "xr1", backend: "x", widgetId: "x_test", x: 6, y: 0, w: 6, h: 6, params: {} };
      var mRstCard = T.missingWidget(mRstItem, function () {}, { id: "v5", name: "Main data service", up: false });
      var xRstCard = { node: document.createElement("div"), item: xRstItem, def: T.S.widgets.x.x_test, missing: false, backend: "x", refresh: function () { xRefreshes++; }, retryIfFailed: function () {}, destroy: function () {} };
      canvasEl2.appendChild(mRstCard.node);
      canvasEl2.appendChild(xRstCard.node);
      T.S.cur = { id: "d:rst", name: "Rst", groups: [], tabs: [{ id: "t1", name: "T1", items: [mRstItem, xRstItem] }] };
      T.S.tabId = "t1";
      T.S.state = { v: 4, dashboards: {}, groups: {}, view: {}, libsel: {}, srcsel: {}, colsel: {}, cardview: {}, ui: {} };
      T.S.grid = {
        replace: function (it, node) { replacedRestartUids.push(it.uid); if (mRstCard.node.parentNode) mRstCard.node.parentNode.replaceChild(node, mRstCard.node); },
        remove: function () {}, layout: function () {}
      };
      T.S.cards = [mRstCard, xRstCard];
      fakeV5.watching = false; fakeV5._watchGen = 0;
      window.fetch = async function (u, opts) {
        var su = String(u);
        if (su === "/api/services/restart") return { ok: true, status: 202, headers: new Headers(), json: async function () { return { ok: true, restart_seq: 3 }; } };
        if (su === "/api/services") return { ok: true, status: 200, headers: new Headers(), json: async function () { return { v5: { state: "running", reachable: true }, restart: { restarting: false, seq: 3, last_ok: true, error: "" } }; } };
        if (su === "http://127.0.0.1:6900/") return { ok: true, status: 200, headers: new Headers(), text: async function () { return "ok"; } };
        if (su === "http://127.0.0.1:6900/widgets.json") return { ok: true, status: 200, headers: new Headers(), json: async function () { return { w_rec: { widgetId: "w_rec", name: "Recovered", endpoint: "/api/v1/none", type: "table", params: [] } }; } };
        if (su === "http://127.0.0.1:6900/apps.json") return { ok: true, status: 200, headers: new Headers(), json: async function () { return []; } };
        return origFetch(u, opts);
      };
      await T.restartServices();
      await new Promise(function (r) { setTimeout(r, 320); });
      var recCardNow = T.S.cards.filter(function (c) { return c.item && c.item.uid === "mr1"; })[0];
      ok(!T.S.restarting && !btnRst.disabled && fakeV5.up === true
        && replacedRestartUids.join() === "mr1" && recCardNow && !recCardNow.missing
        && xRefreshes === 1 && toasts.some(function (t) { return !t.err && /Data services restarted/i.test(t.msg); }),
        "restartServices loads missing backend defs, recovers missingWidget, and reloads /x/ cards once");
    } finally {
      (T.S.cards || []).forEach(function (c) { if (c && c.destroy) try { c.destroy(); } catch (e) {} });
      T.S.backends = keepBackends; T.S.byId = keepByIdS; T.S.widgets = keepWidgetsS; T.S.cards = keepCardsS;
      T.S.cur = keepCurS; T.S.tabId = keepTabS; T.S.state = keepStateS; T.S.grid = keepGridS;
      T.S.restarting = keepRestarting; T.S.booted = keepBooted; T.toast = keepToast;
      if (btnRst) { btnRst.classList.remove("busy"); btnRst.disabled = false; btnRst.querySelector(".lbl").textContent = "Restart"; }
      if (canvasEl2) { canvasEl2.textContent = ""; keepCanvas2.forEach(function (n) { canvasEl2.appendChild(n); }); }
    }
  } finally {
    window.fetch = origFetch;
  }

  // ---- long session (P1-09): 200 tab switches through the real tab bar leave no window/document listener, interval
  // or DOM growth; the browser heap after 200 switches is within 20% of the value after 20; the popover anchor check
  // runs only while a popover is open and the page is visible
  await (async function () {
    var proto = EventTarget.prototype, addL = proto.addEventListener, remL = proto.removeEventListener;
    var setI = window.setInterval, clrI = window.clearInterval, origFetch = window.fetch;
    var entries = [], live = new Set();
    function capOf(o) { return typeof o === "boolean" ? o : !!(o && o.capture); }
    function find(t, type, fn, c) {
      for (var i = 0; i < entries.length; i++) { var e = entries[i]; if (e.t === t && e.type === type && e.fn === fn && e.c === c) return i; }
      return -1;
    }
    function drop(t, type, fn, c) { var i = find(t, type, fn, c); if (i >= 0) entries.splice(i, 1); }
    var keepCurId = T.S.cur && T.S.cur.id, keepTab = T.S.tabId, keepDefs = T.S.widgets.x;
    var tabsEl = document.getElementById("tabs");
    try {
      proto.addEventListener = function (type, fn, o) {
        var t = this, c = capOf(o);
        if ((t === window || t === document) && fn && !(o && o.once) && find(t, type, fn, c) < 0) {
          entries.push({ t: t, type: type, fn: fn, c: c });
          if (o && o.signal) addL.call(o.signal, "abort", function () { drop(t, type, fn, c); });
        }
        return addL.apply(this, arguments);
      };
      proto.removeEventListener = function (type, fn, o) {
        if (this === window || this === document) drop(this, type, fn, capOf(o));
        return remL.apply(this, arguments);
      };
      window.setInterval = function () { var id = setI.apply(window, arguments); live.add(id); return id; };
      window.clearInterval = function (id) { live.delete(id); return clrI.apply(window, arguments); };
      var probe = function () {};
      window.addEventListener("resize", probe);
      var counted = entries.length;
      window.removeEventListener("resize", probe);
      ok(counted === 1 && entries.length === 0, "the listener count sees a window listener come and go");

      // the popover anchor check: no interval while nothing is open or the page is hidden
      var anchor = document.createElement("button");
      document.body.appendChild(anchor);
      var before = live.size;
      T.popover(anchor, document.createElement("div"));
      ok(live.size === before + 1, "an open popover runs one anchor check");
      Object.defineProperty(document, "hidden", { configurable: true, get: function () { return true; } });
      document.dispatchEvent(new Event("visibilitychange"));
      ok(live.size === before, "the anchor check pauses while the page is hidden");
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
      ok(live.size === before + 1, "it resumes when the page is visible again with the popover still open");
      anchor.remove();
      document.dispatchEvent(new Event("visibilitychange"));
      ok(!document.querySelector("#pop-root .pop") && live.size === before, "a popover whose anchor is gone closes and its check stops");
      T.closePop();
      ok(live.size === before, "closing a popover leaves no interval");
      var keepPopCur = T.S.cur, keepPopTab = T.S.tabId, keepSearchFn = T.sec.search;
      var grpBoxPop = document.getElementById("groups"), keepGrpPop = grpBoxPop ? [].slice.call(grpBoxPop.childNodes) : [];
      var maxGuardPop = document.createElement("div");
      maxGuardPop.className = "w max";
      document.body.appendChild(maxGuardPop);
      try {
        T.S.cur = { id: "d:test-pop-esc", name: "Test Pop Esc", groups: [{ name: "Symbol", paramName: "symbol", value: "AAPL" }], tabs: [{ id: "t", name: "T", items: [{ uid: "pop1", params: {}, groups: ["Symbol"] }] }] };
        T.S.tabId = "t";
        T.paintGroups();
        var popSymIn = document.querySelector('#groups input[data-group-param="symbol"]');
        ok(!!popSymIn, "paintGroups renders Symbol group input for suggest Escape check");
        if (popSymIn) {
          T.sec.search = function () { throw new Error("typing asked elsewhere"); };
          popSymIn.focus();
          popSymIn.value = "NVD";
          popSymIn.dispatchEvent(new Event("input", { bubbles: true }));
          for (var pw = 0; pw < 10 && !document.querySelector("#pop-root .pop"); pw++) {
            await new Promise(function (r) { setTimeout(r, 50); });
          }
          ok(!!document.querySelector("#pop-root .pop"), "suggest popover opened while typing in Symbol input");
          popSymIn.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
          ok(!document.querySelector("#pop-root .pop") && popSymIn.value === "AAPL" && document.activeElement !== popSymIn && maxGuardPop.classList.contains("max"),
            "Escape with open suggest popover closes popover, restores ticker, blurs, and keeps maximized card intact");
        }
      } finally {
        T.sec.search = keepSearchFn;
        T.S.cur = keepPopCur;
        T.S.tabId = keepPopTab;
        if (grpBoxPop) { grpBoxPop.textContent = ""; keepGrpPop.forEach(function (n) { grpBoxPop.appendChild(n); }); }
        maxGuardPop.remove();
        T.closePop();
      }

      // a dashboard with four identical tabs of real cards: two tables (one with auto-refresh) and one failing source
      T.S.widgets.x = Object.assign({}, keepDefs, {
        x_soak_a: { widgetId: "x_soak_a", name: "Soak A", endpoint: "/x/soak_a", type: "table", params: [], source: ["SEC"], refetchInterval: 60000 },
        x_soak_b: { widgetId: "x_soak_b", name: "Soak B", endpoint: "/x/soak_b", type: "table", params: [], source: ["FRED"] },
        x_soak_c: { widgetId: "x_soak_c", name: "Soak C", endpoint: "/x/soak_c", type: "table", params: [], source: ["ECB"] }
      });
      var rows = JSON.stringify([{ date: "2026-11-20", value: 1.5 }, { date: "2026-11-21", value: 1.6 }]);
      window.fetch = async function (u, opts) {
        var su = String(u);
        if (su.indexOf("/x/soak_c") >= 0) return { ok: false, status: 502, headers: new Headers({ "Content-Type": "application/json" }), text: async function () { return JSON.stringify({ error: { kind: "upstream", message: "ECB did not answer" }, sources: ["ECB"] }); } };
        if (su.indexOf("/x/soak_") >= 0) return { ok: true, status: 200, headers: new Headers({ "Content-Type": "application/json" }), text: async function () { return rows; } };
        return origFetch(u, opts);
      };
      var tabs = [0, 1, 2, 3].map(function (i) {
        return { id: "s" + i, name: "S" + i, items: ["a", "b", "c"].map(function (k, j) { return { uid: "s" + i + k, backend: "x", widgetId: "x_soak_" + k, x: j * 4, y: 0, w: 4, h: 6, params: {} }; }) };
      });
      T.S.state.dashboards["user:soak"] = { id: "user:soak", name: "Soak", description: "", source: "user", groups: [], tabs: tabs };
      ok(T.openDashboard("user:soak", "s0"), "the long-session dashboard opens");
      var settle = function (ms) { return new Promise(function (r) { setTimeout(r, ms); }); };
      var heap = function () {
        if (window.gc) { window.gc(); window.gc(); }
        return performance.memory ? performance.memory.usedJSHeapSize : null;
      };
      var measure = function () {
        return { listeners: entries.length, intervals: live.size, nodes: document.getElementsByTagName("*").length, heap: heap() };
      };
      var first = null, at20 = null;
      for (var k = 1; k <= 200; k++) {
        var tabNodes = [].slice.call(tabsEl.querySelectorAll(".tab:not(.add)"));
        tabNodes[k % 4].dispatchEvent(new MouseEvent("click", { bubbles: true }));
        await settle(k === 1 || k === 20 || k === 200 ? 60 : 4);
        if (k === 1) first = measure();
        if (k === 20) at20 = measure();
      }
      // switch 200 lands on tab 0 and switch 1 on tab 1: one more switch compares the same tab
      [].slice.call(tabsEl.querySelectorAll(".tab:not(.add)"))[1].dispatchEvent(new MouseEvent("click", { bubbles: true }));
      await settle(60);
      var last = measure();
      ok(T.S.tabId === "s1" && T.S.cards.length === 3 && document.querySelectorAll("#canvas .w").length >= 3, "the cards of the last tab are on the page (" + T.S.cards.length + ")");
      ok(last.listeners === first.listeners, "window/document listeners after 200 switches equal those after the first (" + first.listeners + " -> " + last.listeners + ")");
      ok(last.intervals === first.intervals && first.intervals >= 1, "live intervals after 200 switches equal those after the first (" + first.intervals + " -> " + last.intervals + ")");
      ok(last.nodes === first.nodes, "DOM nodes after 200 switches equal those after the first (" + first.nodes + " -> " + last.nodes + ")");
      ok(!!performance.memory && at20.heap > 0, "the browser reports its heap");
      var growth = (last.heap - at20.heap) / at20.heap;
      ok(growth <= 0.2, "heap after 200 switches within 20% of the value after 20 (" + at20.heap + " -> " + last.heap + ")");
      window.__fcNotes = (window.__fcNotes || []).concat(["long session: listeners " + first.listeners + "->" + last.listeners + ", intervals " + first.intervals + "->" + last.intervals
        + ", DOM nodes " + first.nodes + "->" + last.nodes + ", heap after 20 " + (at20.heap / 1048576).toFixed(2) + " MB, after 200 " + (last.heap / 1048576).toFixed(2)
        + " MB (" + (growth >= 0 ? "+" : "") + (growth * 100).toFixed(1) + "%)" + (window.gc ? "" : ", no forced GC")]);
    } finally {
      proto.addEventListener = addL; proto.removeEventListener = remL;
      window.setInterval = setI; window.clearInterval = clrI; window.fetch = origFetch;
      delete T.S.state.dashboards["user:soak"];
      T.S.widgets.x = keepDefs;
      if (keepCurId && T.openDashboard(keepCurId, keepTab)) { /* back where the checks started */ }
      else { (T.S.cards || []).forEach(function (c) { try { c.destroy(); } catch (e) { /* already gone */ } }); }
    }
  })();

  // ---- government yields: DE10Y in the command box opens the Compare chart as a plain level chart
  await (async function () {
    [["DE10Y", "YIELD:DE10Y"], [" us2y ", "YIELD:US2Y"], ["YIELD:JP10Y", "YIELD:JP10Y"], ["yield:de10y gp", "YIELD:DE10Y"], ["DE10Y CHART", "YIELD:DE10Y"]].forEach(function (c) {
      var m = T.parseMnemonic(c[0]);
      ok(m && m.kind === "Yield" && m.cmd && m.widgetId === "x_chart" && m.jump.dash === "d:markets" && m.jump.tab === "chart" && m.jump.group === "Symbol" && m.jump.value === c[1],
        "yield command " + c[0] + " -> " + c[1]);
    });
    ["US4Y", "YIELD:US4Y", "ZZ10Y", "DE10", "10Y", "DE10Y FA", "YIELD:FRED", "constructor"].forEach(function (q) { ok(T.parseMnemonic(q) === null, "not a yield command: " + q); });
    ok(T.parseMnemonic("AAPL GP").kind === "Command" && T.sec.kind("AAPL") === "company", "a share keeps its own route");
    ok(T.sec.kind("YIELD:DE10Y") === "market" && T.sec.where("YIELD:DE10Y") === "Markets chart", "a yield belongs to the markets chart");
    ok(T.parseGotoSearch("?goto=DE10Y") === null && T.parseGotoSearch("?goto=YIELD%3ADE10Y") === null, "yields are typed, not linked");
    var frame = T.frameUnsupported({ endpoint: "/api/v1/yfinance/tv_widget/view" }, { symbol: "YIELD:DE10Y" });
    ok(frame && /not government yields/.test(frame.text) && /YIELD:DE10Y/.test(frame.hint), "no TradingView frame for a yield");

    var S = T.S, keep = {}, box = document.getElementById("goto"), urls = [];
    ["state", "generated", "cur", "tabId", "cards", "widgets", "byId"].forEach(function (k) { keep[k] = S[k]; });
    var keepRequest = T.request, keepSave = T.saveState;
    function opts(s) { return s.split(",").map(function (v) { return { label: v, value: v }; }); }
    var chart = { widgetId: "x_chart", type: "chart", name: "Chart", endpoint: "/x/chart", raw: true, strip: [{ param: "period", kind: "param" }, { param: "view", kind: "param" }],
      sourceParam: { param: "source", onlyFor: "YIELD:", options: opts("auto,official") },
      params: [{ paramName: "symbol", value: "^GSPC" }, { paramName: "compare", value: null, multiple: true }, { paramName: "view", value: "price", options: opts("price,pct,spread") },
        { paramName: "period", value: "1Y", options: opts("1Y,2Y") }, { paramName: "source", value: "auto", show: false }, { paramName: "studies", value: "candles,volume,ma50,ma200", multiSelect: true, options: opts("candles,volume,ma50,ma200") }] };
    function card() { return S.cards.filter(function (c) { return c.item.widgetId === "x_chart"; })[0]; }
    function shown() { var p = card().effParams(); return [p.symbol, p.compare || "", p.view, p.studies].join("|"); }
    function chip(label) { Array.from(card().node.querySelectorAll(".w-strip button")).filter(function (b) { return b.textContent === label; })[0].click(); }
    function type(q) {
      box.value = q; box.dispatchEvent(new Event("input"));
      box.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    }
    try {
      T.saveState = function () {};
      T.request = function (u) { urls.push(u); return Promise.resolve({ ok: /api.state/.test(u), status: 503, json: function () { return Promise.resolve({}); }, text: function () { return Promise.resolve("{}"); } }); };
      S.state = { v: 4, dashboards: {}, groups: {}, viewsel: { "d:markets": { "c-0": { view: "spread" } } } };
      S.widgets = Object.assign({}, S.widgets, { x: { x_chart: chart } });
      S.byId = Object.assign({}, S.byId, { x: { id: "x", url: "", up: true, name: "Terminal" } });
      S.generated = [{ id: "d:markets", name: "Markets Summary", section: "overview", groups: [{ name: "Symbol", paramName: "symbol", value: "^GSPC" }],
        tabs: [{ id: "overview", name: "Overview", items: [] }, { id: "chart", name: "Chart", items: [{ uid: "c-0", backend: "x", widgetId: "x_chart", title: "Compare chart",
          groups: ["Symbol"], params: { compare: "^NDX,^RUT", view: "pct", studies: "ma50,ma200" }, x: 0, y: 0, w: 28, h: 22 }] }] },
        { id: "d:eq-company", name: "Company", section: "equities", groups: [{ name: "Symbol", paramName: "symbol", value: "MSFT" }], tabs: [{ id: "overview", name: "Overview", items: [] }] }];
      T.openDashboard("d:markets", "overview");
      type("DE10Y");
      ok(S.tabId === "chart" && shown() === "YIELD:DE10Y||price|candles,ma50,ma200", "DE10Y opens a plain level chart without the layout's share overlays (" + shown() + ")");
      ok(!urls.some(function (u) { return /\/x\/search/.test(u); }), "no company search for a yield");
      ok(T.sec.recent()[0].s === "YIELD:DE10Y" && /Germany 10-year/.test(T.sec.recent()[0].n), "the yield is remembered by name");
      ok(T.alternatives(card().item, chart, card().effParams()).map(function (o) { return o.value; }).join() === "param:auto,param:official", "market or official yields can be picked");
      chip("pct");
      ok(shown() === "YIELD:DE10Y||pct|candles,ma50,ma200", "a view picked on the yield applies (" + shown() + ")");
      chip("2Y");
      ok(card().effParams().period === "2Y" && S.state.viewsel["d:markets"]["c-0"].view === "spread", "the range applies and the view picked for shares is kept");
      ok(!S.state.dashboards["d:markets"], "nothing here edits the layout");
      T.setGroup(S.cur.groups[0], "YIELD:JP10Y");
      ok(shown() === "YIELD:JP10Y||price|candles,ma50,ma200", "picks on one yield do not follow to the next");
      T.setGroup(S.cur.groups[0], "^GSPC");
      ok(shown() === "^GSPC|^NDX,^RUT|spread|ma50,ma200", "an index gets its overlays and view back (" + shown() + ")");
      ok(!T.alternatives(card().item, chart, card().effParams()).length, "no yield source choice on an index");
      T.setGroup(S.cur.groups[0], "YIELD:DE10Y");
      chip("spread");
      type("YIELD:DE10Y");
      ok(shown() === "YIELD:DE10Y||price|candles,ma50,ma200", "typed again, the yield starts from the plain chart");
      T.openSecurity("AAPL");
      ok(S.cur.id === "d:eq-company" && S.cur.groups[0].value === "AAPL", "AAPL opens Company afterwards");
      T.openSecurity("us10y");
      ok(S.cur.id === "d:markets" && shown().indexOf("YIELD:US10Y||price") === 0, "a yield opened from anywhere reaches the chart");
      await new Promise(function (r) { setTimeout(r, 750); });                   // let the picks' delayed save land here
    } finally {
      T.request = keepRequest; T.saveState = keepSave; T.closePop();
      S.cards.forEach(function (c) { c.destroy(); c.node.remove(); });
      Object.keys(keep).forEach(function (k) { S[k] = keep[k]; });
      box.value = "";
    }
  })();

  // ---- mnemonic commands in the Go-To box: <TICKER> <CODE> and standalone codes
  await (async function () {                    // two choices of a reader are two events, so the page draws breath between them
    var at = function (q, dash, tab, group, value) {
      var m = T.parseMnemonic(q);
      ok(m && m.cmd === true && m.jump && m.jump.dash === dash && m.jump.tab === tab && m.jump.group === group && m.jump.value === value && m.remember === value,
        "mnemonic " + q + " -> " + dash + " / " + tab + " / " + group + " = " + value);
    };
    at("NVDA FG", "d:eq-company", "financials", "Symbol", "NVDA");
    at("SAP.DE FG", "d:eq-company", "financials", "Symbol", "SAP.DE");
    at("NVDA FA", "d:eq-company", "financials", "Symbol", "NVDA");
    at("aapl ern", "d:eq-company", "estimates", "Symbol", "AAPL");
    at("SAP.DE rv", "d:eq-company", "price-peers", "Symbol", "SAP.DE");
    at("BRK-B OMON", "d:options", "chain", "Symbol", "BRK-B");
    at("JPM BND", "d:credit", "bond-lookup-trace", "Issuer", "JPM");
    at("SPY G", "d:markets", "chart", "Symbol", "SPY");
    at("BTC-USD G", "d:markets", "chart", "Symbol", "BTC-USD");
    at("7203.T val", "d:eq-company", "growth-ratios", "Symbol", "7203.T");
    at("JPM BANK", "d:banking", "bank-lookup", "Bank", "JPM");
    ok(T.parseMnemonic("NVDA FA").label === "NVDA FA" && T.parseMnemonic("NVDA FA").kind === "Command", "mnemonic label and kind");
    var one = function (q, dash, tab) {
      var m = T.parseMnemonic(q);
      ok(m && m.cmd === true && !m.jump && m.dash === dash && m.tab === tab && m.label === q.toUpperCase(), "standalone " + q + " -> " + dash + " / " + tab);
    };
    one("MSC", "d:markets", "equities");
    one("WIRP", "d:rates", "policy-expectations");
    one("wei", "d:indices", "world-indices");
    one("TRACE", "d:credit", "bond-lookup-trace");
    one("COT", "d:futures", "positioning-cot");
    one("MOST", "d:eq-screen", "screener-movers");
    one("ECO", "d:eq-calendar", "economic");
    one("EQS", "d:eq-screen", "screener-movers");
    one("CDS", "d:credit", "spreads");
    one("YCRV", "d:rates", "global");
    ["us news", "high yield", "a g", "AAPL", "AAPL NOPE", "", "fed rate",
      "corporate debt", "compare chart", "crypto news", "central bank", "gold etf", "NRG"].forEach(function (q) {
      ok(T.parseMnemonic(q) === null, "not a mnemonic: \"" + q + "\"");
    });
    // jumping into d:banking from another dashboard triggers Bank -> RSSD sync even when Bank was written before openDashboard
    var keepS = T.S.state, keepG = T.S.generated, keepCur = T.S.cur, keepTab = T.S.tabId, keepCards = T.S.cards;
    var keepReq = T.request, keepSave = T.saveState, reqUrls = [];
    try {
      T.S.state = { v: 4, dashboards: {}, groups: { "d:banking": { Bank: "JPM", RSSD: "1039502" } } };
      T.S.generated = [{
        id: "d:banking", name: "Money & Banking", section: "macro",
        groups: [
          { name: "Bank", paramName: "symbol", value: "JPM" },
          { name: "RSSD", paramName: "rssd_id", value: "1039502", syncFrom: "Bank", syncUrl: "/x/bank_rssd" }
        ],
        tabs: [{ id: "bank-lookup", name: "Bank Lookup", items: [] }]
      }, { id: "d:other", name: "Other", section: "macro", groups: [], tabs: [{ id: "main", name: "Main", items: [] }] }];   // Back leads only to what is there
      T.S.cur = T.S.generated[1];
      T.S.tabId = "main";
      T.saveState = function () {};
      var syncSignals = [];
      T.request = function (u, opts) { reqUrls.push(u); syncSignals.push(opts.signal); return Promise.resolve({ ok: false }); };
      T.jumpTo(T.parseMnemonic("BAC BANK").jump);
      ok(reqUrls.indexOf("/x/bank_rssd?symbol=BAC") >= 0, "jumpTo triggers dependent RSSD sync for BAC BANK");
      var back = document.getElementById("session-back");
      ok(T.S.cur.groups[1].value == null && back.textContent.includes("Back to Other"), "bank jump masks old RSSD before lookup");
      await Promise.resolve();
      T.setGroup(T.S.cur.groups[0], "C");
      await Promise.resolve();
      T.setGroup(T.S.cur.groups[0], "C");
      ok(syncSignals.length === 2 && syncSignals[0].aborted && !syncSignals[1].aborted, "new bank aborts obsolete RSSD lookup");
      back.click();
      ok(T.S.cur.groups[0].value === "BAC" && back.textContent.includes("Back to Other"), "one Back per entity jump, no duplicate for same bank (" + T.S.cur.id + " " + T.S.cur.groups[0].value + ", " + back.textContent + ")");
      var opened, savedOpen = T.openSecurity;
      try {
        T.openSecurity = function (v) { opened = v; };
        T.S.cur.groups = [];
        T.S.cards = ["ZS", "KC"].map(function (symbol) {
          return { item: { params: { symbol: symbol } }, def: {}, hasParam: function () { return true; },
            setParamValue: function (_, v) { this.item.params.symbol = v; } };
        });
        T.broadcast({}, "symbol", "ZC=F");
        ok(opened === "ZC=F" && T.S.cards.map(function (c) { return c.item.params.symbol; }).join() === "ZS,KC", "corn opens separately from pinned soybean and coffee");
      } finally { T.openSecurity = savedOpen; T.S.cards = []; }
    } finally {
      T.request = keepReq; T.saveState = keepSave;
      T.S.state = keepS; T.S.generated = keepG; T.S.cur = keepCur; T.S.tabId = keepTab; T.S.cards = keepCards;
      if (keepCur && keepCur.id) T.openDashboard(keepCur.id, keepTab);
    }
  })();

  // ---- chart PNG export: source (left) and an optional product footer (right) under the chart
  (function () {
    var keepProduct = T.product;
    T.product = "Libre Terminal";              // the page under test may carry another product name
    try {
    var gd = { data: [], layout: { margin: { l: 52, r: 16, b: 30, t: 10 } }, _fullLayout: { _size: { b: 40 } }, offsetWidth: 1000, offsetHeight: 500 };
    var foot = function (lay) { return (lay.annotations || []).filter(function (a) { return a.xref === "paper" && a.y === 0 && a.yanchor === "top"; }); };
    [undefined, { attribution: true }].forEach(function (opts) {
      var p = T.pngExportLayout(gd, "Title", "Source: FRED", opts), a = foot(p.layout);
      ok(a.length === 2 && a[0].x === 0 && a[0].xanchor === "left" && /FRED/.test(a[0].text) && a[1].x === 1 && a[1].xanchor === "right" && a[1].text === "Libre Terminal",
        "PNG footer: source left and product right (" + JSON.stringify(opts) + ")");
      ok(p.layout.margin.b === 40 + 26 && p.height === 500 + 36 + 26, "PNG footer reserves room under the chart");
    });
    var off = T.pngExportLayout(gd, "Title", "Source: FRED", { attribution: false }), ao = foot(off.layout);
    ok(ao.length === 1 && /FRED/.test(ao[0].text) && !ao.some(function (x) { return x.text === "Libre Terminal"; }), "PNG footer off: source only");
    var none = T.pngExportLayout(gd, "Title", "", { attribution: false });
    ok(foot(none.layout).length === 0 && none.layout.margin.b === 30 && none.height === 500 + 36, "PNG footer off and no source: nothing added under the chart");
    var brand = T.pngExportLayout(gd, "Title", "", { attribution: true }), ab = foot(brand.layout);
    ok(ab.length === 1 && ab[0].x === 1 && ab[0].text === "Libre Terminal" && brand.layout.margin.b === 40 + 26, "PNG footer on without a source: product footer only");
    ok(!gd.layout.annotations && gd.layout.margin.b === 30, "PNG export leaves the chart's own layout alone");
    ok(foot(T.pngExportLayout(gd, "Title", "", { brand: "Other" }).layout)[0].text === "Other", "PNG footer takes a brand override");
    } finally { T.product = keepProduct; }
  })();

  // ---- the PNG footer toggle is a look preference (state.ui), never a layout edit
  (function () {
    var keepS = T.S.state, keepBroken = T.S.stateBroken, keepSave = T.saveState, saveCalls = 0;
    try {
      T.S.stateBroken = true;
      T.saveState = function () { saveCalls++; };     // no debounced PUT /api/state scheduled in a live console
      T.S.state = { v: 4, dashboards: { "d:t": { id: "d:t", tabs: [{ id: "a", name: "A", items: [] }], groups: [] } }, groups: {}, ui: { collapsed: {} } };
      ok(T.pngAttribution() === true, "PNG footer is on by default");
      T.setPngAttribution(false);
      ok(T.S.state.ui.pngAttribution === false && T.pngAttribution() === false, "PNG footer can be turned off");
      ok(!T.S.state.dashboards["d:t"].tabs[0].edited && !T.S.state.dashboards["d:t"].edited, "turning the PNG footer off edits no tab");
      T.setPngAttribution(true);
      ok(T.pngAttribution() === true && saveCalls === 2, "PNG footer can be turned back on via saveState");
      T.S.state = { v: 4, dashboards: {}, groups: {} };
      ok(T.pngAttribution() === true, "PNG footer is on with no ui state");
    } finally { T.S.state = keepS; T.S.stateBroken = keepBroken; T.saveState = keepSave; }
  })();

  // ---- a release that moves or drops built-in cards: saved per-card preferences follow the card or are dropped
  (function () {
    var keepSt = T.S.state, keepGen = T.S.generated, keepRev = T.S.layoutRev;
    function tab(id, n) { var items = []; for (var i = 0; i < n; i++) items.push({ uid: id + "-" + i, widgetId: "w" + i, backend: "x", params: {} }); return { id: id, name: id, items: items }; }
    try {
      T.S.layoutRev = "1.3";
      T.S.generated = [
        { id: "d:a", tabs: [tab("t1", 6), tab("t2", 1)], moved: [["1.3", { "t1-0": "t1-1", "t1-1": "t1-0", "t1-2": null, "t1-3": "t2-0", "t1-4": null }]] },
        { id: "d:b", tabs: [tab("x", 2)], moved: [["1.3", { "x-0": "x-1" }]] },
        { id: "app:v5:demo", tabs: [tab("y", 2)], moved: [["1.3", { "y-0": "y-1" }]] }
      ];
      var fresh = function () {
        return { v: 4, groups: {}, ui: { collapsed: {} },
          srcsel: { "d:a": { "t1-0": "A", "t1-1": "B", "t1-2": "C", "t1-3": "D", "t1-4": "added", "t1-5": "keep" }, "d:b": { "x-0": "old", "x-1": "stay" },
                    "app:v5:demo": { "y-0": "app" }, "u-k1": { "y-0": "user" } },
          cardview: { "d:a": { "t1-3": { view: "chart" } } },
          libsel: { "d:a": { "t1-2": "gone" } },
          dashboards: { "d:a": { id: "d:a", mode: "overrides", overrides: {
            t1: { hidden: ["t1-3", "t1-2"], cards: { "t1-0": { sig: "w0|", w: 10, x: 1, y: 2 }, "t1-3": { sig: "w3|", h: 9, x: 4, y: 5 } }, added: [{ uid: "t1-4", widgetId: "z" }] } } } } };
      };
      T.S.state = fresh();
      var r = T.applyUidMoves(false), st = T.S.state;
      ok(r.applied.join() === "1.3" && r.save && st.uidrev === "1.3", "uid moves: a state from before 1.3 gets the 1.3 moves and records the release");
      ok(st.srcsel["d:a"]["t1-1"] === "A" && st.srcsel["d:a"]["t1-0"] === "B", "uid moves: swap A<->B moves both picks at once");
      ok(st.srcsel["d:a"]["t2-0"] === "D" && !("t1-3" in st.srcsel["d:a"]) && st.cardview["d:a"]["t2-0"].view === "chart", "uid moves: a card moved to another tab takes its picks along");
      ok(!("t1-2" in st.srcsel["d:a"]) && !st.libsel["d:a"], "uid moves: a removed card's picks are dropped (empty bag removed)");
      ok(st.srcsel["d:a"]["t1-4"] === "added" && st.srcsel["d:a"]["t1-5"] === "keep", "uid moves: user-added card ids and unmoved cards are untouched");
      ok(st.srcsel["d:b"]["x-1"] === "stay" && !("x-0" in st.srcsel["d:b"]), "uid moves: never overwrite a target that already holds a pick");
      ok(st.srcsel["app:v5:demo"]["y-0"] === "app" && st.srcsel["u-k1"]["y-0"] === "user", "uid moves: only built-in d:* dashboards are remapped");
      var ov = st.dashboards["d:a"].overrides;
      ok(!ov.t1.hidden && ov.t2 && ov.t2.hidden.join() === "t2-0", "uid moves: hidden marks follow the card to its new tab, dropped with a removed card");
      ok(ov.t1.cards["t1-1"] && ov.t1.cards["t1-1"].w === 10 && ov.t1.cards["t1-1"].x === 1 && !ov.t1.cards["t1-0"], "uid moves: a card override follows a same-tab move");
      ok(ov.t2.cards["t2-0"].h === 9 && ov.t2.cards["t2-0"].x === undefined && !ov.t1.cards["t1-3"], "uid moves: an override moved to another tab drops its place");
      ok(ov.t1.added.length === 1 && ov.t1.added[0].uid === "t1-4", "uid moves: added cards stay");
      ok(JSON.stringify(st).indexOf("edited") < 0, "uid moves: nothing is marked edited");
      var snap = JSON.stringify(st), r2 = T.applyUidMoves(false);
      ok(!r2.applied.length && !r2.save && JSON.stringify(T.S.state) === snap, "uid moves: a second run changes nothing");

      T.S.state = fresh(); T.S.state.uidrev = "1.3";
      ok(!T.applyUidMoves(false).applied.length && T.S.state.srcsel["d:a"]["t1-0"] === "A", "uid moves: a state already at the release is left alone");
      T.S.state = fresh(); T.S.state.uidrev = "1.4";
      ok(!T.applyUidMoves(false).applied.length && T.S.state.uidrev === "1.4", "uid moves: a state from a newer release is left alone");
      T.S.state = fresh();
      var rm = T.applyUidMoves({ "d:a": 1 });
      ok(rm.applied.join() === "1.3" && T.S.state.uidrev === "1.3" && T.S.state.srcsel["d:a"]["t1-0"] === "A" && T.S.state.srcsel["d:a"]["t1-3"] === "D"
        && T.S.state.srcsel["d:b"]["x-1"] === "stay" && !("x-0" in T.S.state.srcsel["d:b"]),
        "uid moves: a dashboard rebuilt by the v3 move keeps its picks; the others still get the release's moves");
      T.S.state = fresh(); delete T.S.state.srcsel["d:b"]["x-1"];
      T.applyUidMoves({ "d:a": 1 });
      ok(T.S.state.srcsel["d:a"]["t1-0"] === "A" && T.S.state.srcsel["d:b"]["x-1"] === "old" && !("x-0" in T.S.state.srcsel["d:b"]), "uid moves: an unedited dashboard of a v3 state is remapped");

      // a move onto an id a user-added card holds drops the pick; a place-only override moved to another tab leaves no edit
      T.S.generated = [{ id: "d:c", tabs: [tab("p", 3), tab("q", 2)], moved: [["1.3", { "p-0": "p-2", "p-1": "q-1", "p-2": "p-0" }]] }];
      T.S.state = { v: 4, groups: {}, srcsel: { "d:c": { "p-0": "A" } }, dashboards: { "d:c": { id: "d:c", mode: "overrides", overrides: {
        p: { added: [{ uid: "p-2", widgetId: "z" }], cards: { "p-1": { sig: "w1|", x: 3, y: 4 } } } } } } };
      T.applyUidMoves(null);
      var oc = T.S.state.dashboards["d:c"] && T.S.state.dashboards["d:c"].overrides;
      ok(!T.S.state.srcsel["d:c"] && oc && oc.p.added.length === 1, "uid moves: a pick whose target is a user-added card's id is dropped, the added card stays");
      ok(!oc.q && !(oc.p.cards && oc.p.cards["p-1"]), "uid moves: a place-only override moved to another tab is dropped (no edit on that tab)");
      // chain inside one release: A -> B, B -> C, C -> A
      T.S.generated = [{ id: "d:e", tabs: [tab("r", 3)], moved: [["1.3", { "r-0": "r-1", "r-1": "r-2", "r-2": "r-0" }]] }];
      T.S.state = { v: 4, dashboards: {}, srcsel: { "d:e": { "r-0": "A", "r-1": "B", "r-2": "C" } } };
      T.applyUidMoves(null);
      ok(JSON.stringify(T.S.state.srcsel["d:e"]) === JSON.stringify({ "r-1": "A", "r-2": "B", "r-0": "C" }), "uid moves: a rotation inside one release moves every pick once");
      T.S.generated = [
        { id: "d:a", tabs: [tab("t1", 6), tab("t2", 1)], moved: [["1.3", { "t1-0": "t1-1", "t1-1": "t1-0", "t1-2": null, "t1-3": "t2-0", "t1-4": null }]] },
        { id: "d:b", tabs: [tab("x", 2)], moved: [["1.3", { "x-0": "x-1" }]] }
      ];
      T.S.state = { v: 4, dashboards: {}, groups: {}, ui: { collapsed: {} } };
      var rf = T.applyUidMoves(false);
      ok(!rf.applied.length && !rf.save && T.S.state.uidrev === "1.3", "uid moves: a new state starts at the current release without a save");

      // two releases, applied in order: 1.3 moves t1-0 -> t1-1, 1.4 moves t1-1 -> t1-2
      T.S.layoutRev = "1.4";
      T.S.generated = [{ id: "d:a", tabs: [tab("t1", 3)], moved: [["1.3", { "t1-0": "t1-1", "t1-1": null }], ["1.4", { "t1-1": "t1-2" }]] }];
      T.S.state = { v: 4, dashboards: {}, srcsel: { "d:a": { "t1-0": "A", "t1-1": "B" } } };
      var rr = T.applyUidMoves(false);
      ok(rr.applied.join() === "1.3,1.4" && JSON.stringify(T.S.state.srcsel["d:a"]) === '{"t1-2":"A"}' && T.S.state.uidrev === "1.4", "uid moves: releases apply in order");
      T.S.state = { v: 4, dashboards: {}, uidrev: "1.3", srcsel: { "d:a": { "t1-0": "A", "t1-1": "B" } } };
      ok(T.applyUidMoves(false).applied.join() === "1.4" && JSON.stringify(T.S.state.srcsel["d:a"]) === '{"t1-0":"A","t1-2":"B"}', "uid moves: only releases after the recorded one apply");
      T.S.state = { v: 4, dashboards: {}, private: { v: 1, wlsel: { "d:a:t1-0": "mine" } } };
      ok(T.applyUidMoves(false).applied.join() === "1.3,1.4" && JSON.stringify(T.S.state.private.wlsel) === '{"d:a:t1-2":"mine"}', "uid moves: a watchlist pinned to a card follows it, also as the only saved pick");
      T.S.layoutRev = "";
      T.S.state = { v: 4, dashboards: {}, srcsel: { "d:a": { "t1-0": "A" } } };
      ok(!T.applyUidMoves(false).save && T.S.state.uidrev === undefined, "uid moves: dashboards without a layout release change nothing");
    } finally { T.S.state = keepSt; T.S.generated = keepGen; T.S.layoutRev = keepRev; }
  })();

  // the real layouts: a state saved by the last release, and one saved by a build that ran since, both end on the right cards
  (function () {
    var real = window.__uidMoves;
    if (!real) return;                                      // no recorded catalog yet
    var keepSt = T.S.state, keepGen = T.S.generated, keepRev = T.S.layoutRev;
    var bags = ["cardview", "srcsel", "viewsel", "colsel", "libsel"], tabOf = function (u) { return u.replace(/-\d+$/, ""); };
    try {
      T.S.generated = real.dashboards; T.S.layoutRev = real.rev;
      real.states.forEach(function (from) {
        var st = { v: 4, uidrev: from.rev, dashboards: {}, groups: {}, ui: { collapsed: {} } }, total = 0, moved = 0;
        bags.forEach(function (b) { st[b] = {}; });
        st.private = { v: 1, wlsel: { "mine:t-0": "other" } };
        Object.keys(from.cards).forEach(function (did) {
          var ovs = {};
          Object.keys(from.cards[did]).forEach(function (u) {
            bags.forEach(function (b) { (st[b][did] = st[b][did] || {})[u] = "pick of " + u; });
            st.private.wlsel[did + ":" + u] = "pick of " + u;
            var t = ovs[tabOf(u)] = ovs[tabOf(u)] || { hidden: [], cards: {} };
            t.hidden.push(u); t.cards[u] = { sig: "s", title: "title of " + u };
          });
          st.dashboards[did] = { id: did, mode: "overrides", overrides: ovs };
        });
        T.S.state = JSON.parse(JSON.stringify(st));
        T.applyUidMoves({});
        var now = T.S.state, bad = [], pins = now.private.wlsel;
        if (pins["mine:t-0"] !== "other") bad.push("a pin on a dashboard of the user");
        Object.keys(from.cards).forEach(function (did) {
          var want = {}, ovs = (now.dashboards[did] || {}).overrides || {};
          Object.keys(from.cards[did]).forEach(function (u) { var to = from.cards[did][u]; total++; if (to) want[to] = u; if (to !== u) moved++; });
          bags.forEach(function (b) {
            var got = now[b][did] || {};
            if (Object.keys(got).sort().join() !== Object.keys(want).sort().join() || Object.keys(want).some(function (t) { return got[t] !== "pick of " + want[t]; })) bad.push(did + " " + b);
          });
          var held = Object.keys(pins).filter(function (k) { return k.indexOf(did + ":") === 0; }).map(function (k) { return k.slice(did.length + 1); });
          if (held.sort().join() !== Object.keys(want).sort().join() || Object.keys(want).some(function (t) { return pins[did + ":" + t] !== "pick of " + want[t]; })) bad.push(did + " pinned lists");
          var hid = [], titles = {};
          Object.keys(ovs).forEach(function (tid) {
            (ovs[tid].hidden || []).forEach(function (u) { hid.push(u); if (tabOf(u) !== tid) bad.push(did + " " + u + " hidden under " + tid); });
            Object.keys(ovs[tid].cards || {}).forEach(function (u) { titles[u] = ovs[tid].cards[u].title; });
          });
          if (hid.sort().join() !== Object.keys(want).sort().join()) bad.push(did + " hidden");
          if (Object.keys(want).some(function (t) { return titles[t] !== "title of " + want[t]; })) bad.push(did + " own titles");
        });
        ok(total > 500 && (from.unchanged ? moved === 0 : moved > (from.rev === "1.9.2" ? 0 : 20)) && !bad.length && now.uidrev === real.rev,
          "uid moves: every pick, hidden mark and own title of a state from " + from.rev + " is on the right card (" + total + " cards, " + moved + " moved or gone; " + bad.slice(0, 6).join(", ") + ")");
      });
      var g = real.golden, desk = "d:eq-company";
      ["state_1.8.2", "state_1.9.0"].forEach(function (name, index) {
        if (!index) {
          T.S.state = JSON.parse(JSON.stringify(g[name]));          // its card is a choice of the records card since 2.0: no other card gets its picks
          T.applyUidMoves({});
          ok(!JSON.stringify(T.S.state).match(/price-peers-\d/), "golden picks of a card that is gone land on no other card");
        }
        T.S.state = JSON.parse(JSON.stringify(g[name]).replace(/price-peers-2/g, "price-peers-1"));
        T.applyUidMoves({});
        var st = T.S.state, uid = index ? "segments-0" : "price-peers-2";
        ok(st.cardview[desk][uid].compact && st.colsel[desk][uid][0] === "Revenue" &&
          st.srcsel[desk][uid] === "source" && st.private.wlsel[desk + ":" + uid] === "list-a" &&
          st.dashboards[desk].overrides[uid.replace(/-\d+$/, "")].hidden[0] === uid &&
          !T.applyUidMoves({}).applied.length, "golden picks follow the card exactly once " + name);
      });
      var unversioned = T.validateLayoutImport(JSON.stringify(g["export_1.9.0_no_uidrev"]));
      var previous = T.S.state, prepared = T.migrateCandidate(unversioned.data);
      ok(prepared.uidrev === real.rev && prepared.cardview[desk]["segments-0"].compact && previous === T.S.state &&
        !unversioned.data.uidrev, "segments exports migrate independently from the shipped 1.9.2 generation");
      var unknown = { dashboards: { "d:test": { id: "d:test", mode: "overrides", overrides: {
        old: { cards: { "old-0": { sig: "exact|", title: "Kept" } } } } } }, srcsel: { "d:test": { "old-0": "old" } } };
      var targets = [{ uid: "next-1", widgetId: "exact" }];
      T.S.generated = [{ id: "d:test", tabs: [{ id: "next", items: targets }] }];
      ok(T.migrateCandidate(unknown).srcsel["d:test"]["next-1"] === "old", "unversioned exact unique signature");
      targets.push({ uid: "next-2", widgetId: "exact" });
      var rejected = false;
      try { T.migrateCandidate(unknown); } catch (_) { rejected = true; }
      ok(rejected && T.S.state === previous, "ambiguous unversioned pick cannot attach to a different card");
      T.S.generated = real.dashboards;
      T.S.state = JSON.parse(JSON.stringify(g["state_2.0_ai_blocks"]));
      T.applyUidMoves({});
      ok(T.portableLayouts().dashboards["user:brief"].aiBlocks[0].text === "Synthetic brief", "golden captured brief survives");
      if (real.states.length) window.__fcNotes = (window.__fcNotes || []).concat(["migration ran " + real.states.map(function (s) { return s.rev; }).join(",")]);
    } finally { T.S.state = keepSt; T.S.generated = keepGen; T.S.layoutRev = keepRev; }
  })();

  // ---- feedback and report-a-wrong-number links in the sidebar
  (function () {
    var links = [].slice.call(document.querySelectorAll("#sidebar .side-foot .side-links a"));
    var bug = document.querySelector("#sidebar .side-foot .side-links button#side-report");
    var fb = links.filter(function (a) { return /github\.com\/samlazs\/libre-terminal\/discussions/.test(a.href); })[0];
    ok(bug && fb, "sidebar has report-a-wrong-number and feedback links");
    ok(links.every(function (a) { return a.getAttribute("target") === "_blank" && /noopener/.test(a.getAttribute("rel") || ""); }), "sidebar links open in a new tab with noopener");
  })();

  // ---- 3-row schedule stays untransposed, transposed period headers & alignment, future end_date not as-of, controls strip fallback & error cleanup
  await (async function () {
    var cHost = document.createElement("div"), cMeta = null;
    var cRows = [
      { period: "Q Mar 2027 (+1q)", eps: 2.31, eps_n: 9, eps_growth: 8.22, eps_chg_30d: null, rev: 2e9, end_date: "2027-03-31", note: "Trend unreliable" },
      { period: "FY Mar 2027 (0y)", eps: 2.61, eps_n: 14, eps_growth: 2.61, eps_chg_30d: 0.52, rev: 9.2e9, end_date: "2027-03-31", note: null },
      { period: "FY Mar 2028 (+1y)", eps: 6.49, eps_n: 15, eps_growth: 1.49, eps_chg_30d: 0.15, rev: 9.2e9, end_date: "2028-03-31", note: null }
    ];
    var cDefs = [
      { field: "period", headerName: "Period", cellDataType: "text", pinned: "left" },
      { field: "eps", headerName: "EPS", cellDataType: "number" },
      { field: "eps_n", headerName: "Analysts", cellDataType: "number" },
      { field: "eps_growth", headerName: "EPS y/y", cellDataType: "number", formatterFn: "normalizedPercent" },
      { field: "eps_chg_30d", headerName: "EPS 30d", cellDataType: "number", formatterFn: "normalizedPercent" },
      { field: "rev", headerName: "Revenue", cellDataType: "number" },
      { field: "end_date", headerName: "Period end", cellDataType: "dateString" },
      { field: "note", headerName: "Note", cellDataType: "text" }
    ];
    var ctv = T.table(cHost, { data: cRows, colDefs: cDefs, onCount: function (_t, m) { cMeta = m; } });
    ok(!ctv.isTransposed() && cHost.querySelectorAll("tbody tr").length === 3, "3-row consensus schedule opens horizontal (never auto-transposed)");
    ok(cMeta && !cMeta.latest, "future forecast end_date (2028-03-31) is not reported as latest as-of date");
    var firstNull = cHost.querySelector("tbody tr:first-child td.null");
    ok(firstNull && /\bn\b/.test(firstNull.className), "blank cell in numeric column keeps right alignment (n null)");
    ctv.setTranspose(true);
    var ths = [].map.call(cHost.querySelectorAll("thead th"), function (th) { return th.textContent; });
    ok(ths.join("|") === "Period|Q Mar 2027 (+1q)|FY Mar 2027 (0y)|FY Mar 2028 (+1y)", "flipped period table uses period names as headers, not #1/#2/#3");
    ok(/\bn\b/.test(cHost.querySelectorAll("thead th")[1].className), "numeric-majority flipped table right-aligns value headers");
    var tNull = cHost.querySelector("tbody td.null");
    ok(tNull && /\bn\b/.test(tNull.className), "flipped numeric row right-aligns blank cells");
    var pHost = document.createElement("div");
    var ptv = T.table(pHost, { data: [{ name: "Acme", sector: "Tech", industry: "Software", country: "US", ceo: "Jane Doe", website: "acme.test" }] });
    ok(ptv.isTransposed() && !/\bn\b/.test(pHost.querySelectorAll("thead th")[1].className), "single-row text record still auto-transposes with left-aligned Value header");

    // controls-driven strip (EPS basis) reflects the rendered basis on fallback and clears on error
    var origFetch = window.fetch, failNext = false;
    window.fetch = function (u, o) {
      if (String(u).indexOf("/__consensus_strip_test") < 0) return origFetch(u, o);
      if (failNext) return Promise.resolve({ ok: false, status: 400, headers: new Headers({ "content-type": "application/json" }),
        text: function () { return Promise.resolve(JSON.stringify({ detail: "U.S. listings only", user_message: true, error: { kind: "not_covered", message: "U.S. listings only" } })); } });
      return Promise.resolve({ ok: true, status: 200, headers: new Headers({ "content-type": "application/json" }),
        text: function () { return Promise.resolve(JSON.stringify({
          results: [{ period: "Q Dec 2026 (0q)", eps: 100 }], controls: { basis: "gaap" },
          notes: ["No Non-GAAP estimates on Yahoo for 7203.T: showing GAAP."], sources: [{ name: "Yahoo Finance" }]
        })); } });
    };
    var cardDef = {
      widgetId: "x_consensus_test", name: "Consensus", type: "table", endpoint: "/__consensus_strip_test",
      params: [
        { paramName: "symbol", value: "7203.T", type: "text" },
        { paramName: "source", value: "yahoo", type: "text", show: false, options: [{ label: "Yahoo", value: "yahoo" }, { label: "Nasdaq", value: "nasdaq" }] },
        { paramName: "basis", value: "", type: "text", show: false, options: [{ label: "GAAP", value: "gaap" }, { label: "Non-GAAP", value: "nongaap" }] }
      ],
      strip: [{ param: "source", kind: "param" }, { param: "basis", kind: "param", controls: true }]
    };
    var cardStage = document.createElement("div");
    document.body.appendChild(cardStage);
    var cCard = T.widget({
      item: { uid: "ct-0", widgetId: "x_consensus_test", backend: "x", params: {} },
      def: cardDef, backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: cardStage,
      groupOf: function () { return null; }, groupsOf: function () { return []; },
      overrides: function () { return { basis: "nongaap" }; },
      setGroup: function () {}, broadcast: function () { return false; }, siblings: function () { return []; },
      alternatives: function () { return []; }, hasFreeOnTab: function () { return false; },
      onChange: function () {}, onRemove: function () {}, relayout: function () {}
    });
    cardStage.appendChild(cCard.node);
    try {
      cCard.refresh(true);
      await new Promise(function (r) { setTimeout(r, 40); });
      var onBtns = [].map.call(cCard.node.querySelectorAll(".w-strip button.on"), function (b) { return b.textContent; });
      ok(onBtns.indexOf("GAAP") >= 0 && onBtns.indexOf("Non-GAAP") < 0, "controls-driven basis strip highlights server-rendered GAAP on fallback, not stale override");
      failNext = true;
      cCard.refresh(true);
      await new Promise(function (r) { setTimeout(r, 40); });
      var allBtns = [].map.call(cCard.node.querySelectorAll(".w-strip button"), function (b) { return b.textContent; });
      ok(allBtns.indexOf("GAAP") >= 0 && /Refresh failed/.test(cCard.node.textContent), "a refresh that fails keeps the answer and the pills it drives");
      cCard.item.params.symbol = "8306.T"; failNext = true;
      cCard.refresh(true);
      await new Promise(function (r) { setTimeout(r, 40); });
      allBtns = [].map.call(cCard.node.querySelectorAll(".w-strip button"), function (b) { return b.textContent; });
      ok(allBtns.indexOf("GAAP") < 0 && allBtns.indexOf("Non-GAAP") < 0, "a failed fetch for another choice clears stale controls-driven strip pills");
    } finally {
      cCard.destroy(); cardStage.remove(); window.fetch = origFetch;
    }

    // RANGE_STRIP highlights server-returned default controls.range when no user override exists, while preserving "Since YYYY"
    var origFetchR = window.fetch, rangeReply = "5Y";
    window.fetch = function (u, o) {
      if (String(u).indexOf("/__range_strip_test") < 0) return origFetchR(u, o);
      return Promise.resolve({ ok: true, status: 200, headers: new Headers({ "content-type": "application/json" }),
        text: function () { return Promise.resolve(JSON.stringify({
          results: [{ date: "2026-12-08", value: 1 }],
          controls: { freq: "daily", ranges: ["1Y", "3Y", "5Y"], range: rangeReply },
          sources: [{ name: "FRED" }]
        })); } });
    };
    var rStage = document.createElement("div");
    document.body.appendChild(rStage);
    var rCard = T.widget({
      item: { uid: "rt-0", widgetId: "x_range_strip_test", backend: "x", params: {} },
      def: {
        widgetId: "x_range_strip_test", name: "Range strip", type: "table", endpoint: "/__range_strip_test",
        params: [{ paramName: "since", value: "2015", type: "text" }],
        strip: [{ param: "range", kind: "range" }]
      },
      backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: rStage,
      groupOf: function () { return null; }, groupsOf: function () { return []; },
      overrides: function () { return {}; },
      setGroup: function () {}, broadcast: function () { return false; }, siblings: function () { return []; },
      alternatives: function () { return []; }, hasFreeOnTab: function () { return false; },
      onChange: function () {}, onRemove: function () {}, relayout: function () {}
    });
    rStage.appendChild(rCard.node);
    try {
      rCard.refresh(true);
      await new Promise(function (r) { setTimeout(r, 40); });
      var rOn = [].map.call(rCard.node.querySelectorAll(".w-strip button.on"), function (b) { return b.textContent; });
      ok(rOn.indexOf("5Y") >= 0 && rOn.indexOf("Since 2015") < 0, "RANGE_STRIP highlights controls.range (5Y) when no override is set");
      rangeReply = null;
      rCard.refresh(true);
      await new Promise(function (r) { setTimeout(r, 40); });
      var rSince = [].map.call(rCard.node.querySelectorAll(".w-strip button.on"), function (b) { return b.textContent; });
      ok(rSince.indexOf("Since 2015") >= 0, "RANGE_STRIP falls back to Since YYYY when controls.range is null");
    } finally {
      rCard.destroy(); rStage.remove(); window.fetch = origFetchR;
    }
  })();

  // ---- economic calendar card: coloured text cells, Days chips and a day picker that are view choices (never edits)
  await (async function () {
    var eDefs = [{ field: "date", cellDataType: "dateString" },
      { field: "event", cellDataType: "text", renderFn: "textClass", renderFnParams: { field: "importance", classes: { High: "strong" } } },
      { field: "importance", cellDataType: "text", renderFn: "textClass", renderFnParams: { classes: { High: "imp-high", Medium: "imp-med", Low: "imp-low", Holiday: "imp-hol" } } },
      { field: "actual", cellDataType: "text", renderFn: "textClass", renderFnParams: { field: "vs_consensus", classes: { Better: "pos", Worse: "neg" } } },
      { field: "vs_consensus", cellDataType: "text", hide: true }];
    var eHost = document.createElement("div");
    T.table(eHost, { data: [
      { date: "2026-12-04 08:30", event: "Nonfarm Payrolls (Nov)", importance: "High", actual: "-6K", vs_consensus: "Worse" },
      { date: "2026-12-04 10:00", event: "Factory Orders", importance: "Medium", actual: "1.0%", vs_consensus: "Better" },
      { date: "2026-12-05", event: "Russia - Non Trading Day", importance: "Holiday", actual: "", vs_consensus: "" },
      { date: "2026-12-07 09:00", event: "Odd", importance: "<b>", actual: "1", vs_consensus: "Same" }], colDefs: eDefs, sort: "date:asc" });
    var eRows = [].map.call(eHost.querySelectorAll("tbody tr"), function (tr) { return [].map.call(tr.children, function (td) { return td.className; }); });
    ok(/\bimp-high\b/.test(eRows[0][2]) && /\bstrong\b/.test(eRows[0][1]) && /\bneg\b/.test(eRows[0][3]), "calendar: high importance red, its event bold, a worse actual red");
    ok(/\bimp-med\b/.test(eRows[1][2]) && !/\bstrong\b/.test(eRows[1][1]) && /\bpos\b/.test(eRows[1][3]), "calendar: medium amber, a better actual green");
    ok(/\bimp-hol\b/.test(eRows[2][2]) && /\bnull\b/.test(eRows[2][3]), "calendar: holiday coloured, a blank actual stays blank");
    ok(!/imp-|pos|neg|strong/.test(eRows[3].join(" ")), "calendar: values outside the map add no class");
    // earnings calendar: a reported figure (a number) green / red by its row's beat-miss rating
    var kHost = document.createElement("div");
    T.table(kHost, { data: [
      { report_date: "2026-12-10", symbol: "COST", eps_actual: 5.66, eps_result: "Beat" },
      { report_date: "2026-12-10", symbol: "CIEN", eps_actual: 1.89, eps_result: "Miss" },
      { report_date: "2026-12-10", symbol: "MITK", eps_actual: 0.19, eps_result: "In line" },
      { report_date: "2026-12-15", symbol: "HEI", eps_actual: null, eps_result: "" }],
      colDefs: [{ field: "report_date", cellDataType: "dateString" }, { field: "symbol", cellDataType: "text" },
        { field: "eps_actual", cellDataType: "number", renderFn: "textClass", renderFnParams: { field: "eps_result", classes: { Beat: "pos", Miss: "neg" } } },
        { field: "eps_result", cellDataType: "text", hide: true }], sort: "report_date:asc" });
    var kCells = [].map.call(kHost.querySelectorAll("tbody tr"), function (tr) { return tr.children[2]; });
    ok(/\bpos\b/.test(kCells[0].className) && kCells[0].textContent === "5.66" && /\bneg\b/.test(kCells[1].className),
      "earnings calendar: a beat figure green, a miss red, the number as formatted");
    ok(!/\b(pos|neg)\b/.test(kCells[2].className) && /\bnull\b/.test(kCells[3].className), "earnings calendar: in line uncoloured, no figure blank");

    var origFetch = window.fetch, served = [];
    window.fetch = function (u, o) {
      if (String(u).indexOf("/__econcal_strip_test") < 0) return origFetch(u, o);
      served.push(String(u));
      var day = /[?&]day=([0-9-]+)/.exec(String(u)), win = /[?&]window=(\w+)/.exec(String(u));
      return Promise.resolve({ ok: true, status: 200, headers: new Headers({ "content-type": "application/json" }),
        text: function () { return Promise.resolve(JSON.stringify({ results: [{ date: "2026-12-04 08:30", event: "Payrolls" }, { date: "2026-12-04 10:00", event: "Orders" }],
          controls: { window: day ? "day" : (win ? win[1] : "upcoming"), day: day ? day[1] : "" }, sources: [{ name: "Investing.com", detail: "", url: "" }], as_of: "2026-12-04T08:30" })); } });
    };
    var view = {}, edits = 0;
    var cardDef = {
      widgetId: "x_econcal_test", name: "Economic Calendar", type: "table", endpoint: "/__econcal_strip_test",
      params: [{ paramName: "window", value: "upcoming", type: "text", show: false, options: [{ label: "Today", value: "today" }, { label: "Next 7 days", value: "upcoming" }, { label: "Last week", value: "last_week" }] },
        { paramName: "day", value: null, type: "date", show: false }],
      strip: [{ param: "window", kind: "param", controls: true, clears: ["day"] }, { param: "day", kind: "date", controls: true, clears: ["window"] }]
    };
    var stage = document.createElement("div");
    document.body.appendChild(stage);
    var card;
    var setView = function (it, p, v, also) {
      if (v == null) delete view[p]; else view[p] = v;
      Object.keys(also || {}).forEach(function (k) { if (also[k] == null) delete view[k]; else view[k] = also[k]; });
      card.redrawParams(); card.refresh(false);
    };
    card = T.widget({
      item: { uid: "ec-0", widgetId: "x_econcal_test", backend: "x", params: {} },
      def: cardDef, backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: stage,
      groupOf: function () { return null; }, groupsOf: function () { return []; },
      overrides: function () { return Object.assign({}, view); }, setView: setView,
      setGroup: function () {}, broadcast: function () { return false; }, siblings: function () { return []; },
      alternatives: function () { return []; }, hasFreeOnTab: function () { return false; },
      onChange: function () { edits++; }, onRemove: function () {}, relayout: function () {}
    });
    stage.appendChild(card.node);
    var wait = function () { return new Promise(function (r) { setTimeout(r, 40); }); };
    var lit = function () { return [].map.call(card.node.querySelectorAll(".w-strip button.on"), function (b) { return b.textContent; }); };
    try {
      card.refresh(true);
      await wait();
      var din = card.node.querySelector(".w-strip input.strip-date");
      ok(din && lit().join() === "Next 7 days" && din.value === "", "calendar card: Days chips and an empty day picker; Next 7 days lit");
      din.value = "2026-11-20";
      din.dispatchEvent(new Event("change"));
      await wait();
      ok(view.day === "2026-11-20" && !("window" in view) && /[?&]day=2026-11-20/.test(served[served.length - 1]) && lit().length === 0
         && card.node.querySelector(".w-strip input.strip-date").value === "2026-11-20", "picking a day: asked for that day, no Days chip lit");
      [].filter.call(card.node.querySelectorAll(".w-strip button"), function (b) { return b.textContent === "Last week"; })[0].click();
      await wait();
      ok(view.window === "last_week" && !("day" in view) && !/[?&]day=/.test(served[served.length - 1]) && lit().join() === "Last week"
         && card.node.querySelector(".w-strip input.strip-date").value === "", "a Days chip clears the picked day");
      ok(edits === 0, "looking at other days never edits the card");
    } finally {
      card.destroy(); stage.remove(); window.fetch = origFetch;
    }
  })();

  await T.writer.flush();
  ok(!T.writer.pending(), "earlier layout edits settled before chat opens");
  // ---- Libre Chat drawer: off until enabled, lands on the chat list, open/closed chats, rooms and invite codes, never
  // edits the layout, renders untrusted text inertly, failure states read clean.
  // T.request is stubbed for the whole block (no relay or chat call leaves the page) and restored in finally.
  await (async function () {
    var chatBtn = document.getElementById("btn-chat");
    ok(chatBtn && document.getElementById("chat-badge") && T.chat && typeof T.chat.open === "function", "chat: #btn-chat, #chat-badge and T.chat exist");
    var origReq = T.request, keepStatus = T.chat.state(), keepOpenSec = T.openSecurity, keepConfirm = window.confirm;
    var seen = [], posts = [], statusNow = { enabled: false, identity: null, relays: [], unread: { room: 0, dm: 0 }, cursor: 0, dm_relays: [] }, sendReply = null;
    var ME = "a".repeat(64), BOB = "b".repeat(64), GID = "f0".repeat(32), NAMED = "ab".repeat(32), PRIV = "cd".repeat(32), PRIV2 = "ce".repeat(32);
    var HID = "9".repeat(64), mutesNow = [{ type: "pubkey", target: BOB, reason: "", updated_at: 3, pubkey: BOB, name: "<b>bob</b>" },
      { type: "event", target: HID, reason: "", updated_at: 2, pubkey: BOB, name: "bob", preview: "buy <img src=x onerror=window.__muteXss=1> now" }];
    var inviteHold = null, INVITE = "ltroom1" + "qpzry9x8".repeat(8), XSSNAME = '<img src=x onerror="window.__roomXss=1">';
    var R = ["wss://r1.example", "wss://r2.example", "wss://r3.example", "wss://r4.example"];
    function relays(upCount) { return R.map(function (u, i) { return { url: u, state: i < upCount ? "connected" : "down", connected: i < upCount, last_error: i < upCount ? "" : "connection refused" }; }); }
    function room(id, kind, name, extra) { return Object.assign({ id: id, kind: kind, name: name, open: true, notify_closed: "none", removable: kind !== "global", locked: false, unread: 0, mentions: 0 }, extra || {}); }
    function st(extra) { return Object.assign({ enabled: true, identity: { pubkey: ME, npub: "npub1test", name: "me", locked: false, exists: true }, rooms: [room(GID, "global", "global")], dms_open: true, dms_notify_closed: "none", relays: relays(4), unread: { room: 0, dm: 0 }, unread_mentions: 0, cursor: 0, pow_min: 0, dm_relays: [] }, extra || {}); }
    function apply(s) { T.chat.applyState(JSON.parse(JSON.stringify(s))); }
    function resp(code, obj) { return Promise.resolve(new Response(JSON.stringify(obj), { status: code, headers: { "content-type": "application/json" } })); }
    function tick(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }
    function drawer() { return document.getElementById("chat-drawer"); }
    function q(sel) { var d = drawer(); return d ? d.querySelector(sel) : null; }
    function qa(sel) { var d = drawer(); return d ? [].slice.call(d.querySelectorAll(sel)) : []; }
    function row(id) { return q('.chat-row[data-chat="' + id + '"]'); }
    function composeOff() { var t = q(".chat-compose textarea"); return !t || t.disabled; }
    function shown(el) { return !!el && !el.classList.contains("hidden") && el.getClientRects().length > 0; }
    function feedsFor(id) { return seen.filter(function (s) { return /\/api\/chat\/feed/.test(s) && s.indexOf("room_id=" + id) >= 0; }); }
    function lastPost(url) { var p = posts.filter(function (x) { return x.url === url; }); return p.length ? p[p.length - 1].body : null; }
    function submit(form) { form.dispatchEvent(new Event("submit", { cancelable: true })); }
    function ev(id, content, extra) { return Object.assign({ seq: 0, id: id, kind: 42, pubkey: BOB, created_at: 1764000000, scope: "room", peer: GID, reply_to: null, content: content, tags: [], deleted: false }, extra || {}); }
    var keyRace = null;
    function roomsPost(b) {
      var rs = (statusNow.rooms || []).slice(), a = b.action, hit = rs.filter(function (r) { return r.id === b.room_id; })[0], out = null;
      if (a === "invite_code") return inviteHold ? inviteHold.then(function () { return resp(200, { code: INVITE }); }) : resp(200, { code: INVITE });
      if (a === "members") return resp(200, { ok: true, room_id: b.room_id, owner: ME, is_owner: true, members: [{ pubkey: BOB, npub: "npub1bob", name: "bob", last_ts: 1764000000 }] });
      if (a === "join_name") { out = room(NAMED, "named", String(b.name)); rs.push(out); }
      else if (a === "create_private" || a === "join_invite") { out = room(PRIV, "private", b.name || "Desk"); rs = rs.filter(function (r) { return r.id !== PRIV; }).concat([out]); }
      else if (!hit) return resp(404, { detail: "Unknown room.", code: "unknown_room" });
      else if (a === "remove_member") {
        rs = rs.map(function (r) { return r.id === hit.id ? Object.assign({}, r, { read_only: true, moved_to: PRIV2 }) : r; });
        out = room(PRIV2, "private", hit.name, { is_owner: true });
        rs.push(out);
      } else if (a === "leave" || a === "leave_delete") {
        if (hit.kind === "global") return resp(400, { detail: "The global room cannot be left; close it instead.", code: "not_removable" });
        rs = rs.filter(function (r) { return r.id !== hit.id; });
      } else {
        out = Object.assign({}, hit, a === "notify" ? { notify_closed: b.notify_closed } : { open: a === "open" });
        rs = rs.map(function (r) { return r.id === hit.id ? out : r; });
      }
      statusNow = Object.assign({}, statusNow, { rooms: rs });
      return resp(200, { ok: true, room: out, rooms: rs, failed: [] });
    }
    T.request = function (url, opts) {
      url = String(url); seen.push(((opts && opts.method) || "GET") + " " + url);
      if (url.indexOf("/api/chat/") !== 0) return origReq(url, opts);    // the page's own requests are not the chat's
      var body = opts && opts.body ? JSON.parse(opts.body) : null;
      if (body) posts.push({ url: url, body: body });
      if (url === "/api/chat/status") return resp(200, statusNow);
      if (url === "/api/chat/enable") { statusNow = body.enabled ? st() : { enabled: false, identity: null, relays: [] }; return resp(200, statusNow); }
      if (url.indexOf("/api/chat/feed") === 0 && /wait=25/.test(url)) {
        return new Promise(function (res, rej) {
          var s = opts && opts.signal;
          if (s) s.addEventListener("abort", function () { var e = new Error("aborted"); e.name = "AbortError"; rej(e); });
        });
      }
      if (url.indexOf("/api/chat/feed") === 0) return resp(200, { cursor: 0, events: [], profiles: {}, relays: statusNow.relays || [], errors: [] });
      if (url === "/api/chat/dms") return resp(200, { threads: [], decrypt_failed: 0 });
      if (url === "/api/chat/send") return resp(200, sendReply);
      if (url === "/api/chat/read") return resp(200, { ok: true, unread: { room: 0, dm: 0 }, unread_mentions: 0, rooms: statusNow.rooms || [] });
      if (url === "/api/chat/rooms") return roomsPost(body);
      if (url === "/api/chat/identity") {
        if (body && body.action === "generate" && keyRace) {        // another window made a key meanwhile
          statusNow = Object.assign({}, statusNow, { identity: keyRace.identity });
          return resp(409, { detail: keyRace.detail, code: keyRace.code });
        }
        if (body && body.action === "profile") statusNow = Object.assign({}, statusNow, { identity: Object.assign({}, statusNow.identity, { name: body.name }) });
        return resp(200, { ok: true });
      }
      if (url === "/api/chat/mutes") return resp(200, { mutes: mutesNow });
      if (url === "/api/chat/mute") {
        var mk = body.pubkey ? ["pubkey", body.pubkey] : body.event_id ? ["event", body.event_id] : ["word", String(body.word || "").toLowerCase()];
        mutesNow = mutesNow.filter(function (m) { return !(m.type === mk[0] && m.target === mk[1]); });
        if (body.action !== "unmute") mutesNow.unshift({ type: mk[0], target: mk[1], reason: "", updated_at: 1 });
        return resp(200, { ok: true, mutes: [] });
      }
      if (url === "/api/chat/settings") {
        var patch = {};
        ["dms_open", "dms_notify_closed", "pow_min"].forEach(function (k) { if (k in body) patch[k] = body[k]; });
        if ("sync_devices" in body && statusNow.identity) {
          patch.identity = Object.assign({}, statusNow.identity, { sync_devices: !!body.sync_devices });
        }
        statusNow = Object.assign({}, statusNow, patch);
        return resp(200, statusNow);
      }
      return resp(404, { detail: "Unknown chat route.", code: "not_found" });
    };
    try {
      // a. open / close never touches the layout state and never schedules a save
      var before = JSON.stringify(T.S.state), editedBefore = JSON.stringify(T.S.cur && T.S.cur.tabs ? T.S.cur.tabs.map(function (t) { return !!t.edited; }) : []);
      apply(statusNow);
      chatBtn.click();
      await tick(20);
      ok(T.chat.isOpen() && drawer() && drawer().classList.contains("open"), "chat: #btn-chat opens #chat-drawer");
      ok(chatBtn.getAttribute("aria-expanded") === "true" && chatBtn.querySelector("svg[data-icon=chat]") && chatBtn.querySelector(".chat-btn-label").textContent === "Chat"
        && document.getElementById("chat-live").classList.contains("hidden") && /off/.test(chatBtn.title), "chat: the Chat button has an icon, says expanded when open, and shows no live dot while chat is off");
      // b. disabled view: explanation, standing notice and one Enable button, no feed polling
      ok(qa(".chat-enable").length === 1 && shown(q(".chat-notice-block")) && /public and permanent/.test(q(".chat-notice-block").textContent)
        && /regulated firms/.test(q(".chat-notice-block").textContent), "chat: disabled view shows the standing compliance notice and one Enable Chat button");
      ok(!seen.some(function (s) { return /\/api\/chat\/feed/.test(s); }), "chat: disabled chat never polls /api/chat/feed");
      chatBtn.click();
      await tick(800);
      ok(!T.chat.isOpen() && !drawer().classList.contains("open"), "chat: #btn-chat closes the drawer again");
      ok(chatBtn.getAttribute("aria-expanded") === "false", "chat: the Chat button says collapsed when closed");
      ok(JSON.stringify(T.S.state) === before && !seen.some(function (s) { return /\/api\/state/.test(s); }), "chat: opening and closing the drawer leaves S.state untouched and saves nothing");
      ok(JSON.stringify(T.S.cur && T.S.cur.tabs ? T.S.cur.tabs.map(function (t) { return !!t.edited; }) : []) === editedBefore, "chat: opening and closing marks no tab edited");

      // c. Enable lands on the chat list (global room + direct messages), never inside the global room
      T.chat.open();
      await tick(20);
      q(".chat-enable").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/enable")) === JSON.stringify({ enabled: true }), "chat: Enable posts {enabled: true}");
      ok(T.chat.view().tab === "list" && q(".chat-rows") && row(GID) && q(".chat-quick") && !q(".chat-list") && !q(".chat-compose"), "chat: after Enable the drawer lands on the chat list, not inside a room");
      ok(/Global room/.test(row(GID).querySelector(".chat-row-label").textContent) && /^PeopleNo conversations yet/.test(q(".chat-switch").textContent) && /Rooms/.test(q(".chat-switch").textContent)
        && !q(".chat-row-toggle") && !q("select.chat-notify") && !q(".chat-join-name") && q(".chat-to-settings"), "chat: the Chats tab is a switchboard (quick box, People first, then Rooms); management lives in Settings");
      ok(!row(GID).querySelector(".chat-leave") && !q(".chat-leave"), "chat: the global room has no Leave in the list");
      ok(feedsFor(GID).length === 0 && !seen.some(function (s) { return /feed\?scope=dm/.test(s); }), "chat: landing on the list fetches no chat's history");
      q(".chat-to-settings").click();
      await tick(10);
      ok(q(".chat-sect-chats").open && !q(".chat-sect-add").open && !q(".chat-sect-muted").open && !q(".chat-sect-key").open && !q(".chat-sect-relays").open
        && q(".chat-sect-add .chat-join-name") && q(".chat-sect-key .chat-npub-copy") && !q(".chat-settings .chat-name-input") && q(".chat-sect-relays .chat-relay-list") && q(".chat-disable"),
        "chat: Settings groups Chats (open), Add a room, Muted, Your key, Relays (collapsed) with Disable Chat below; no name field");
      q(".chat-sect-muted").open = true;
      q(".chat-sect-muted").dispatchEvent(new Event("toggle"));
      T.chat.setTab("list"); await tick(5); T.chat.setTab("settings"); await tick(10);
      ok(q(".chat-sect-muted").open && q(".chat-sect-muted .chat-sect-meta").textContent === "2", "chat: a section stays open across tab switches and Muted shows its count");
      ok(T.chat.view().tab === "settings" && row(GID).querySelector(".chat-row-toggle").textContent === "Open" && row(GID).querySelector(".chat-row-toggle").classList.contains("is-open")
        && !row(GID).querySelector(".chat-leave"), "chat: Settings lists each chat with an Open state switch; the global room has no Leave");
      var sel = row(GID).querySelector("select.chat-notify");
      ok(sel && [].map.call(sel.options, function (o) { return o.value + ":" + o.textContent; }).join(",") === "none:None,mentions:Mentions,all:All"
        && /Notify when closed/.test(q(".chat-mhead").textContent) && /Notify while closed/.test(row(GID).querySelector("select.chat-notify").getAttribute("aria-label")) && row("dms").querySelector("select.chat-notify"),
        "chat: every chat row has a Notify while closed select (None / Mentions / All)");
      ok(q(".chat-notify-note") && q(".chat-notify-note").textContent === "Notifications for a closed chat still download its messages.", "chat: Settings states that notifications download a closed chat's messages");
      T.chat.setTab("list");
      await tick(10);
      ok(shown(q(".chat-notice")) && q(".chat-notice").textContent === T.chat.notice, "chat: standing notice stays pinned in the open panel");
      ok(!document.getElementById("chat-live").classList.contains("hidden") && /connected/.test(chatBtn.title) && !/not connected/.test(chatBtn.title), "chat: the Chat button shows the green live dot once relays are up");
      ok(q(".chat-dot.ok") && /4\/4 relays/.test(q(".chat-rel-text").textContent) && /r1\.example/.test(q(".chat-relays").title), "chat: all relays up shows a green 4/4 indicator with the URLs");

      // d. entering the global room: its history by room_id, read marker by room_id, Close but never Leave
      row(GID).querySelector(".chat-row-name").click();
      await tick(30);
      ok(T.chat.view().tab === "room" && T.chat.view().room_id === GID && feedsFor(GID).length === 1 && /scope=room&room_id=/.test(feedsFor(GID)[0]),
        "chat: entering the global room fetches its feed by room_id");
      var rd = lastPost("/api/chat/read");
      ok(rd && rd.scope === "room" && rd.room_id === GID, "chat: entering a room marks it read by room_id");
      ok(q(".chat-room-close") && !q(".chat-leave") && !q(".chat-leave-delete") && !q(".chat-invite-btn"), "chat: the global room offers Close, never Leave");
      ok(!composeOff(), "chat: compose is enabled with an unlocked key and relays up");

      // e. markup in a message stays text
      T.chat.renderMessages([ev("1".repeat(64), '<img src=x onerror="window.__chatXss=1"> hi')], {});
      await tick(20);
      ok(window.__chatXss === undefined && drawer().querySelectorAll("img").length === 0 && /<img src=x/.test(q(".chat-msg .chat-text").textContent), "chat: HTML in a message renders as literal text (no <img>, no script)");
      // image URL becomes a plain link
      T.chat.renderMessages([ev("2".repeat(64), "look https://example.com/pic.png.", { created_at: 1764000001 })], {});
      var link = q('a[href="https://example.com/pic.png"]');
      ok(link && link.rel === "noopener noreferrer" && link.target === "_blank" && link.textContent === "https://example.com/pic.png" && drawer().querySelectorAll("img").length === 0,
        "chat: image URL renders as a noopener link, never an <img>");
      // $TICKER opens the security
      var opened = [];
      T.openSecurity = function (s) { opened.push(s); };
      T.chat.renderMessages([ev("3".repeat(64), "Watch $AAPL closely, also $BRK.B and $7203.T but not $100", { created_at: 1764000002 })], {});
      var tks = [].map.call(drawer().querySelectorAll(".chat-ticker"), function (b) { return b.textContent; });
      ok(tks.join(",") === "$AAPL,$BRK.B,$7203.T", "chat: $TICKER tokens render as .chat-ticker buttons ($100 stays text)");
      drawer().querySelector(".chat-ticker").click();
      ok(opened.length === 1 && opened[0] === "AAPL", "chat: clicking $AAPL calls T.openSecurity(\"AAPL\")");
      var frag = document.createElement("div");
      frag.appendChild(T.chat.formatMessageNodes("x <b>y</b> $MSFT"));
      ok(!frag.querySelector("b") && frag.querySelector(".chat-ticker") && frag.querySelector(".chat-ticker").tagName === "BUTTON", "chat: formatMessageNodes builds text, links and ticker buttons only");
      T.chat.renderMessages([ev("c".repeat(64), "another room's text", { peer: NAMED, created_at: 1764000002 })], {});
      ok(drawer().textContent.indexOf("another room's text") < 0, "chat: a room shows only its own messages (and a chat not in the list is never kept)");

      // f1. partial relays down: amber, compose stays on
      apply(st({ relays: relays(3) }));
      ok(q(".chat-dot.warn") && /3\/4 relays/.test(q(".chat-rel-text").textContent) && /connection refused/.test(q(".chat-relays").title)
        && !shown(q(".chat-banner")) && !composeOff(), "chat: partial relay outage shows amber 3/4 with errors and keeps compose enabled");
      // f2. every relay down: red banner, compose off
      apply(st({ relays: relays(0) }));
      ok(q(".chat-dot.bad") && /0\/4 relays/.test(q(".chat-rel-text").textContent) && shown(q(".chat-banner"))
        && /Disconnected from all relays/.test(q(".chat-banner").textContent) && composeOff(), "chat: all relays down shows the red banner and disables compose");
      // f3. publish rejected everywhere: error badge + Retry; partially: warning badge only; both carry room_id
      apply(st());
      var mineId = "4".repeat(64);
      sendReply = { id: mineId, seq: 9, relays: {}, relay_details: { "wss://r1.example": { status: "rejected", message: "blocked: spam" }, "wss://r2.example": { status: "rejected", message: "pow: difficulty 20 needed" } } };
      await T.chat.send("buy the dip");
      var sb = lastPost("/api/chat/send");
      ok(sb && sb.scope === "room" && sb.room_id === GID && sb.content === "buy the dip" && !("peer" in sb), "chat: send posts the room's room_id");
      T.chat.renderMessages([ev(mineId, "buy the dip", { pubkey: ME, created_at: 1764000003, seq: 9 })], {});
      var mineRow = q('.chat-msg[data-id="' + mineId + '"]');
      var rej = mineRow ? [].map.call(mineRow.querySelectorAll(".chat-reject.err"), function (b) { return b.textContent; }) : [];
      ok(rej.some(function (t) { return /r1\.example/.test(t) && /blocked: spam/.test(t); }) && rej.some(function (t) { return /pow:/.test(t); })
        && mineRow.querySelector(".chat-retry"), "chat: a publish every relay refused shows the NIP-01 reasons as error badges and a Retry button");
      var partId = "5".repeat(64);
      sendReply = { id: partId, seq: 10, relays: {}, relay_details: { "wss://r1.example": { status: "ok", message: "" }, "wss://r2.example": { status: "rejected", message: "rate-limited: slow down" } } };
      await T.chat.send("second");
      T.chat.renderMessages([ev(partId, "second", { pubkey: ME, created_at: 1764000004, seq: 10 })], {});
      var partRow = q('.chat-msg[data-id="' + partId + '"]');
      ok(partRow && partRow.querySelector(".chat-reject.warn") && /rate-limited:/.test(partRow.querySelector(".chat-reject.warn").textContent)
        && !partRow.querySelector(".chat-retry") && !partRow.querySelector(".chat-reject.err"), "chat: a partly refused publish shows a warning badge, no Retry");
      // f4. decrypt failure and deletion rows; the feed keeps going
      T.chat.renderMessages([ev("6".repeat(64), "", { kind: 1059, tags: [["decrypt-failed"]], created_at: 1764000005 }),
        ev("7".repeat(64), "", { deleted: true, created_at: 1764000006 }), ev("8".repeat(64), "after", { created_at: 1764000007 })], {});
      var texts = [].map.call(drawer().querySelectorAll(".chat-msg .chat-text"), function (x) { return x.textContent; });
      ok(texts.indexOf("Unable to decrypt message") >= 0 && texts.indexOf("Message deleted") >= 0 && texts.indexOf("after") >= 0, "chat: decrypt-failure and deleted rows read cleanly and the feed continues");

      // g. join a room by name (its name stays text), close it: a closed chat is never fetched or entered
      q(".chat-back").click();
      await tick(10);
      ok(T.chat.view().tab === "list" && row(GID), "chat: back returns to the chat list");
      T.chat.setTab("settings");
      await tick(10);
      q(".chat-join-name").value = XSSNAME;
      submit(q(".chat-join-name-form"));
      await tick(30);
      var jn = lastPost("/api/chat/rooms");
      ok(jn && jn.action === "join_name" && jn.name === XSSNAME && row(NAMED) && row(NAMED).querySelector(".chat-row-label").textContent === XSSNAME
        && drawer().querySelectorAll("img").length === 0 && window.__roomXss === undefined, "chat: Join by name adds the room; its name renders as text");
      row(NAMED).querySelector(".chat-row-toggle").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "close", room_id: NAMED }) && row(NAMED).classList.contains("closed")
        && row(NAMED).querySelector(".chat-row-toggle").textContent === "Closed" && row(NAMED).querySelector(".chat-row-toggle").classList.contains("is-closed"),
        "chat: the switch posts {action: close} and the row then reads Closed");
      ok(T.chat.openRoom(NAMED) === false && T.chat.view().tab === "list", "chat: a closed room cannot be entered programmatically");
      T.chat.setTab("settings");
      await tick(10);
      var ns = row(NAMED).querySelector("select.chat-notify");
      ns.value = "mentions";
      ns.dispatchEvent(new Event("change"));
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "notify", room_id: NAMED, notify_closed: "mentions" })
        && row(NAMED).querySelector("select.chat-notify").value === "mentions", "chat: the notify select posts {action: notify, room_id, notify_closed}");
      ok(feedsFor(NAMED).length === 0, "chat: a closed chat issues no feed request");
      T.chat.setTab("list");
      await tick(10);
      ok(row(NAMED).classList.contains("closed") && row(NAMED).querySelector(".chat-row-state").textContent === "closed" && !row(NAMED).querySelector(".chat-row-name").disabled,
        "chat: a closed chat is marked closed in the Chats tab and stays clickable");
      row(NAMED).querySelector(".chat-row-name").click();
      await tick(40);
      ok(JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "open", room_id: NAMED }) && T.chat.view().tab === "room" && T.chat.view().room_id === NAMED
        && feedsFor(NAMED).length === 1, "chat: clicking a closed chat opens it and enters it");
      q(".chat-back").click();
      await tick(10);
      T.chat.setTab("settings");
      await tick(10);
      // h. direct messages closed: no thread opens, nothing is fetched
      row("dms").querySelector(".chat-row-toggle").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/settings")) === JSON.stringify({ dms_open: false }) && row("dms").querySelector(".chat-row-toggle").textContent === "Closed",
        "chat: closing direct messages posts {dms_open: false}");
      ok(T.chat.openThread(BOB) === false && !seen.some(function (s) { return /feed\?scope=dm/.test(s); }), "chat: closed direct messages open no thread and fetch nothing");
      T.chat.setTab("settings");
      await tick(10);
      row("dms").querySelector(".chat-row-toggle").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/settings")) === JSON.stringify({ dms_open: true }) && row("dms").querySelector(".chat-row-toggle").textContent === "Open", "chat: the switch turns direct messages back on");
      // h2. a named room can be deleted from Settings without leaving Settings
      var askedDel = "", origConfirm = window.confirm;
      window.confirm = function (m) { askedDel = String(m); return true; };
      row(NAMED).querySelector(".chat-leave-delete").click();
      await tick(30);
      window.confirm = origConfirm;
      ok(/delete its history/.test(askedDel) && JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "leave_delete", room_id: NAMED })
        && T.chat.view().tab === "settings" && !row(NAMED) && row(GID), "chat: Delete in Settings confirms, posts leave_delete and drops the room while staying in Settings");

      // i. private rooms: the invite code is shown once on create, fetched on demand in the room, and never kept
      q(".chat-create-name").value = "Desk";
      submit(q(".chat-create-form"));
      await tick(40);
      var acts = posts.filter(function (p) { return p.url === "/api/chat/rooms"; }).slice(-2).map(function (p) { return p.body.action; }).join(",");
      ok(acts === "create_private,invite_code" && q(".chat-invite-code") && q(".chat-invite-code").textContent === INVITE && q(".chat-invite-copy"),
        "chat: Create private room shows its invite code with Copy");
      ok(row(PRIV) && row(PRIV).querySelector(".chat-row-kind").textContent === "private", "chat: the private room joins the list");
      q(".chat-invite-done").click();
      ok(drawer().innerHTML.indexOf(INVITE) < 0, "chat: Done removes the invite code from the page");
      var ci = q(".chat-invite-input");
      ok(ci && ci.type === "password", "chat: the invite code input is a password field");
      ci.value = INVITE;
      submit(q(".chat-join-invite-form"));
      ok(ci.value === "", "chat: the invite code input is cleared on submit");
      await tick(30);
      ok(lastPost("/api/chat/rooms").action === "join_invite" && lastPost("/api/chat/rooms").code === INVITE && drawer().innerHTML.indexOf(INVITE) < 0,
        "chat: Join with invite code posts the code and keeps it nowhere on the page");
      ok(T.chat.openRoom(PRIV) === true && q(".chat-invite-btn") && q(".chat-leave") && q(".chat-leave-delete"), "chat: a private room offers Invite code, Leave and Leave and delete history");
      q(".chat-invite-btn").click();
      await tick(30);
      ok(q(".chat-invite-room .chat-invite-code") && q(".chat-invite-room .chat-invite-code").textContent === INVITE, "chat: Invite code fetches and shows the code on demand");
      q(".chat-back").click();
      await tick(10);
      ok(drawer().innerHTML.indexOf(INVITE) < 0, "chat: leaving the room panel removes the invite code from the page");
      T.chat.openRoom(PRIV);
      q(".chat-invite-btn").click();
      await tick(30);
      T.chat.close();
      ok(drawer().innerHTML.indexOf(INVITE) < 0, "chat: closing the drawer removes the invite code from the page");
      T.chat.open();
      await tick(20);
      var releaseInvite = null;                         // an answer that arrives after the drawer closed is dropped
      inviteHold = new Promise(function (r) { releaseInvite = r; });
      T.chat.openRoom(PRIV);
      q(".chat-invite-btn").click();
      T.chat.close();
      releaseInvite();
      await tick(30);
      inviteHold = null;
      ok(drawer().innerHTML.indexOf(INVITE) < 0, "chat: an invite code answering after the drawer closed is never rendered");
      T.chat.open();
      await tick(20);
      T.chat.openRoom(PRIV);
      await tick(10);
      var asked = "";
      window.confirm = function (m) { asked = String(m); return true; };
      q(".chat-leave-delete").click();
      await tick(30);
      ok(/delete its history/.test(asked) && JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "leave_delete", room_id: PRIV })
        && T.chat.view().tab === "list" && !row(PRIV), "chat: Leave and delete history confirms, posts leave_delete and drops the room from the list");
      ok(!T.chat.rooms().filter(function (r) { return r.id === GID; })[0].removable && posts.every(function (p) { return !(p.body.room_id === GID && /^leave/.test(p.body.action || "")); }),
        "chat: the global room is never left");

      // i2. private room owner: Members / Remove UI (non-owner has no Members; removal moves others and marks old room read-only)
      statusNow = st({ rooms: [room(GID, "global", "global"), room(PRIV, "private", "Desk", { is_owner: false })] });
      apply(statusNow);
      T.chat.openRoom(PRIV);
      await tick(10);
      ok(!q(".chat-members-btn"), "chat: non-owner private room hides Members button");
      T.chat.showList();
      statusNow = st({ rooms: [room(GID, "global", "global"), room(PRIV, "private", "Desk", { is_owner: true })] });
      apply(statusNow);
      T.chat.openRoom(PRIV);
      await tick(10);
      ok(q(".chat-members-btn"), "chat: owner private room shows Members button");
      q(".chat-members-btn").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "members", room_id: PRIV })
        && q(".chat-members .chat-member-remove") && q(".chat-members .chat-member-seen"), "chat: Members fetches and lists members with last posted and Remove");
      q(".chat-members-btn").click();
      await tick(10);
      ok(!q(".chat-members"), "chat: clicking Members again toggles the panel closed");
      q(".chat-members-btn").click();
      await tick(30);
      var rmAsked = "";
      window.confirm = function (m) { rmAsked = String(m); return true; };
      q(".chat-member-remove").click();
      await tick(30);
      window.confirm = keepConfirm;
      ok(/Remove /.test(rmAsked)
        && JSON.stringify(lastPost("/api/chat/rooms")) === JSON.stringify({ action: "remove_member", room_id: PRIV, pubkey: BOB })
        && T.chat.view().room_id === PRIV2, "chat: Remove confirms, posts remove_member and opens the new room");
      T.chat.openRoom(PRIV);
      await tick(10);
      ok(q(".chat-read-only") && q(".chat-moved-btn") && q(".chat-readonly-banner") && q(".chat-moved-inline") && !q(".chat-invite-btn") && !q(".chat-members-btn"),
        "chat: old private room becomes read-only with banner and Go to the new room");
      T.chat.showList();
      await tick(10);
      ok(row(PRIV) && row(PRIV).querySelector(".chat-row-readonly"), "chat: room list marks read-only room");
      statusNow = st();

      // j. badges: the top-bar total and per-chat counts come from status
      apply(st({ rooms: [room(GID, "global", "global", { unread: 3, mentions: 1 })], unread: { room: 3, dm: 2 }, unread_mentions: 1 }));
      await tick(10);
      var badge = document.getElementById("chat-badge");
      ok(badge.textContent === "5" && !badge.classList.contains("hidden") && badge.classList.contains("has-mention"), "chat: #chat-badge shows the total unread from status, with the mention colour");
      ok(row(GID).querySelector(".chat-row-unread").textContent === "3" && row(GID).querySelector(".chat-mention-badge").textContent === "@1"
        && q('.chat-tab[data-tab="list"] .chat-mention-badge'), "chat: a chat row shows its unread and @mention badges");

      // k. identity missing / locked: compose off, onboarding / unlock shown
      apply(st({ identity: null }));
      ok(q(".chat-generate") && q(".chat-import") && shown(q(".chat-notice-block")) && composeOff(), "chat: no identity shows Generate / Import with the notice and compose disabled");
      ok(qa(".chat-onboard-name").length === 2 && qa(".chat-onboard-name").every(function (i) { return i.type === "text" && i.maxLength === 64; }), "chat: Generate and Import each take an optional name");
      ok(!q(".chat-foreign"), "chat: no word of another system without its key file");
      statusNow = st({ identity: null }); apply(statusNow);
      keyRace = { identity: null, detail: "Another Libre Terminal window is changing the identity.", code: "busy" };
      q(".chat-onboard-name").value = "Typed";
      q(".chat-generate").click();
      await tick(20);
      ok(q(".chat-generate") && q(".chat-onboard-name").value === "Typed" && /Another Libre Terminal window/.test(q(".chat-note").textContent),
        "chat: a refused key says why and keeps the form while there is still no key");
      keyRace = { identity: { pubkey: ME, npub: "npub1test", name: "", locked: false, exists: true }, detail: "An identity already exists; replace it explicitly.", code: "identity_exists" };
      q(".chat-generate").click();
      await tick(20);
      ok(!q(".chat-generate") && q(".chat-me") && shown(q(".chat-note")) && /already saved/.test(q(".chat-note").textContent) && !q(".chat-note").classList.contains("bad"),
        "chat: a key made in another window ends the onboarding and is shown, with the reason");
      keyRace = null;
      posts = posts.filter(function (p) { return p.url !== "/api/chat/identity"; });
      apply(st({ identity: null, foreign_identity: "windows" }));
      ok(q(".chat-generate") && /made on Windows/.test(q(".chat-foreign").textContent) && /identity\.dpapi/.test(q(".chat-foreign").textContent), "chat: a folder with a Windows key says so and what to do");
      apply(st({ foreign_identity: "mac_linux", identity: { pubkey: ME, npub: "npub1test", name: "", locked: true, exists: true } }));
      ok(q(".chat-unlock-btn") && /Mac or Linux/.test(q(".chat-foreign").textContent), "chat: a key made on a Mac or Linux computer says its passphrase opens it here");
      apply(st({ identity: { pubkey: ME, npub: "npub1test", name: "", locked: true, exists: true } }));
      ok(q(".chat-unlock-btn") && q('.chat-unlock input[type="password"]') && composeOff(), "chat: a locked identity shows the unlock form with compose disabled");
      ok(T.chat.peerHex("npub180cvv07tjdrrgpa0j7j7tmnyl2yr6yr7l8j4s3evf6u64th6gkwsyjh6w6") === "3bf0c63fcb93463407af97a5e5ee64fa883d107ef9e558472c4eb9aaaefa459d"
        && T.chat.peerHex("B".repeat(64)) === BOB && T.chat.peerHex("npub1xyz") === "", "chat: start-DM accepts npub or 64-hex and rejects junk");
      // l. your name lives in a bar under the header (not in Settings); unnamed, its editor opens until saved or "Not now"
      var keepNow = statusNow;
      try { localStorage.removeItem("lt-chat-name-asked"); } catch (e) { /* storage blocked */ }
      statusNow = st(); apply(statusNow);
      T.chat.setTab("settings");
      await tick(20);
      ok(!q(".chat-settings .chat-name-input") && q(".chat-sect-key .chat-npub").textContent === "npub1test" && q(".chat-npub-copy") && !/moderator/i.test(q(".chat-settings").textContent)
        && !qa(".chat-settings input").some(function (i) { return (i.type === "checkbox" && !i.closest(".chat-sync")) || /about/i.test(i.placeholder); }), "chat: Settings keeps only Your key (npub + Copy) for the identity, no name, moderator or About field");
      var syncCb = q('.chat-sync input[type="checkbox"]');
      ok(syncCb && syncCb.checked === true, "chat: sync_devices starts checked in Settings > Your key");
      syncCb.checked = false;
      syncCb.dispatchEvent(new Event("change", { bubbles: true }));
      await tick(20);
      ok(JSON.stringify(lastPost("/api/chat/settings")) === JSON.stringify({ sync_devices: false })
        && q('.chat-sync input[type="checkbox"]').checked === false
        && !q('.chat-sync input[type="checkbox"]').disabled,
        "chat: toggling sync_devices posts {sync_devices: false}, updates checkbox and keeps it enabled");
      q('.chat-sync input[type="checkbox"]').checked = true;
      q('.chat-sync input[type="checkbox"]').dispatchEvent(new Event("change", { bubbles: true }));
      await tick(20);
      ok(JSON.stringify(lastPost("/api/chat/settings")) === JSON.stringify({ sync_devices: true })
        && q('.chat-sync input[type="checkbox"]').checked === true
        && !q('.chat-sync input[type="checkbox"]').disabled,
        "chat: toggling sync_devices back to true posts {sync_devices: true} and keeps checkbox enabled");
      ok(shown(q(".chat-me")) && /^You are me/.test(q(".chat-me").textContent) && q(".chat-me-edit").textContent === "Change name" && !q(".chat-me").classList.contains("unnamed"),
        "chat: the bar under the header says who others see and offers Change name");
      q(".chat-me-edit").click();
      await tick(10);
      ok(q(".chat-name-input") && q(".chat-name-input").value === "me" && document.activeElement === q(".chat-name-input") && /only to Libre Terminal users/.test(q(".chat-name-note").textContent),
        "chat: Change name opens the editor in place, focused, with the note on where the name shows");
      q(".chat-name-input").value = "  ";
      submit(q(".chat-me form"));
      await tick(10);
      ok(shown(q(".chat-name-err")) && /1 to 64/.test(q(".chat-name-err").textContent) && !lastPost("/api/chat/identity"), "chat: an empty name is refused inline in the editor and nothing is posted");
      q(".chat-name-input").value = "Trader";
      submit(q(".chat-me form"));
      await tick(40);
      ok(JSON.stringify(lastPost("/api/chat/identity")) === JSON.stringify({ action: "profile", name: "Trader" }) && /^You are Trader/.test(q(".chat-me").textContent) && !q(".chat-name-input"),
        "chat: saving posts the name only and the bar shows the new name");
      statusNow = st({ identity: { pubkey: "c".repeat(64), npub: "npub1new", name: "", locked: false, exists: true } }); apply(statusNow);   // another, unnamed key
      await tick(10);
      ok(q(".chat-me").classList.contains("unnamed") && q(".chat-name-input") && q(".chat-name-cancel").textContent === "Not now", "chat: with no name the name editor opens by itself (Save / Not now)");
      q(".chat-name-cancel").focus();
      q(".chat-name-cancel").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      await tick(10);
      ok(T.chat.isOpen() && !q(".chat-name-input") && /others see you as cccccccc/.test(q(".chat-me").textContent) && q(".chat-me-edit.primary"),
        "chat: Esc in the name editor (even on its buttons) closes only the editor; the bar keeps a Set your name button");
      ok(document.activeElement === q(".chat-me-edit"), "chat: closing the name editor puts the focus on Set your name");
      apply(statusNow);
      await tick(10);
      ok(!q(".chat-name-input"), "chat: after Not now the name editor does not reopen by itself");
      statusNow = keepNow; apply(st());
      await tick(10);
      try { localStorage.removeItem("lt-chat-name-asked"); } catch (e) { /* storage blocked */ }
      q(".chat-settings-save").click();
      await tick(20);
      var sp = lastPost("/api/chat/settings");
      ok(sp && Array.isArray(sp.relays) && !("use_moderator" in sp) && "pow_min" in sp, "chat: Save settings posts relays and PoW, no moderator flag");
      // l2. Muted: lists users and hidden messages (as text), unmutes, mutes and unmutes words
      function muteRow(type, target) { return q('.chat-mute[data-type="' + type + '"][data-target="' + target + '"]'); }
      ok(seen.some(function (s) { return s === "GET /api/chat/mutes"; }) && muteRow("pubkey", BOB) && muteRow("event", HID)
        && muteRow("pubkey", BOB).querySelector(".chat-mute-text").textContent === "<b>bob</b>" && /^bob: buy <img/.test(muteRow("event", HID).querySelector(".chat-mute-text").textContent)
        && !drawer().querySelector(".chat-muted img, .chat-muted b") && window.__muteXss === undefined
        && muteRow("pubkey", BOB).querySelector(".chat-unmute").textContent === "Unmute" && muteRow("event", HID).querySelector(".chat-unmute").textContent === "Unhide",
        "chat: Settings > Muted lists muted users and hidden messages as plain text with Unmute / Unhide");
      muteRow("event", HID).querySelector(".chat-unmute").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/mute")) === JSON.stringify({ action: "unmute", event_id: HID }) && !muteRow("event", HID) && muteRow("pubkey", BOB),
        "chat: Unhide posts {action: unmute, event_id} and the message leaves the list");
      muteRow("pubkey", BOB).querySelector(".chat-unmute").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/mute")) === JSON.stringify({ action: "unmute", pubkey: BOB }) && !muteRow("pubkey", BOB) && /Nothing muted/.test(q(".chat-mute-list").textContent),
        "chat: Unmute posts {action: unmute, pubkey}; an empty list says Nothing muted");
      q(".chat-mute-word").value = "  Scam ";
      submit(q(".chat-mute-word-form"));
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/mute")) === JSON.stringify({ action: "mute", word: "scam" }) && q(".chat-mute-word").value === ""
        && muteRow("word", "scam") && muteRow("word", "scam").querySelector(".chat-mute-text").textContent === "“scam”", "chat: Mute word posts the trimmed lower-case word and lists it");
      muteRow("word", "scam").querySelector(".chat-unmute").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/mute")) === JSON.stringify({ action: "unmute", word: "scam" }) && !muteRow("word", "scam"), "chat: a muted word can be unmuted");
      apply(st({ relays: [], relay_urls: ["wss://saved.example"], rooms: [room(GID, "global", "global", { open: false })], dms_open: false }));
      T.chat.setTab("list");
      await tick(10);
      T.chat.setTab("settings");
      await tick(20);
      q(".chat-settings-save").click();
      await tick(20);
      ok(JSON.stringify(lastPost("/api/chat/settings").relays) === JSON.stringify(["wss://saved.example"]),
        "chat: with every chat closed, Save settings keeps the saved relays (not the empty live list)");
      ok(!shown(q(".chat-banner")), "chat: every chat closed is not shown as disconnected");
      // m. window: docked (default; the left edge widens it) or floating (move, resize, kept inside); remembered in localStorage
      try { localStorage.removeItem("lt-chat-layout"); } catch (e) { /* storage blocked */ }
      T.chat.setMode("dock"); T.chat.close(); T.chat.open();
      await tick(10);
      function drag(node, dx, dy) {
        var r = node.getBoundingClientRect(), x = Math.round(r.left + r.width / 2), y = Math.round(r.top + Math.min(r.height / 2, 8));
        var o = { bubbles: true, cancelable: true, pointerId: 7, button: 0, isPrimary: true };
        node.dispatchEvent(new PointerEvent("pointerdown", Object.assign({ clientX: x, clientY: y }, o)));
        node.dispatchEvent(new PointerEvent("pointermove", Object.assign({ clientX: x + dx, clientY: y + dy }, o)));
        node.dispatchEvent(new PointerEvent("pointerup", Object.assign({ clientX: x + dx, clientY: y + dy }, o)));
      }
      var d0 = T.chat.layout().dockW, w0 = drawer().getBoundingClientRect().width;
      ok(window.innerWidth >= 700 && T.chat.layout().mode === "dock" && drawer().classList.contains("dock") && /Pop out/.test(q(".chat-mode").title), "chat: the chat opens docked on the right by default, with a Pop out button");
      drag(q(".chat-grip-dock"), -100, 0);
      ok(T.chat.layout().dockW === d0 + 100 && Math.round(drawer().getBoundingClientRect().width - w0) === 100 && !document.body.classList.contains("chat-dragging"), "chat: dragging the docked chat's left edge widens it");
      q(".chat-mode").click();
      await tick(10);
      var L1 = T.chat.layout(), r1 = drawer().getBoundingClientRect();
      ok(L1.mode === "float" && drawer().classList.contains("float") && Math.round(r1.left) === Math.round(L1.x) && r1.right <= window.innerWidth && r1.bottom <= window.innerHeight && /Dock/.test(q(".chat-mode").title),
        "chat: Pop out floats the chat inside the window, with a Dock button");
      var sv0 = null;
      try { sv0 = JSON.parse(localStorage.getItem("lt-chat-layout") || "null"); } catch (e) { sv0 = null; }
      ok(sv0 && sv0.mode === "float" && sv0.x === null && sv0.y === null, "chat: a window never moved is saved without a position (it opens at its default place next time)");
      drag(q(".chat-grip-nw"), 5000, 5000);
      var L2 = T.chat.layout();
      ok(L2.w === 320 && L2.h === 360 && L2.x + L2.w === L1.x + L1.w && L2.y + L2.h === L1.y + L1.h, "chat: resizing stops at 320 x 360 and keeps the opposite corner");
      drag(q(".chat-head .chat-title"), -50, -40);
      var L3 = T.chat.layout();
      ok(L3.x === L2.x - 50 && L3.y === L2.y - 40 && Math.round(drawer().getBoundingClientRect().top) === Math.round(L3.y), "chat: dragging the title bar moves the floating chat");
      drag(q(".chat-head .chat-close"), -30, -30);
      ok(T.chat.layout().x === L3.x && T.chat.isOpen(), "chat: pressing a header button never starts a move");
      drag(q(".chat-grip-se"), 30, 20);
      var L4 = T.chat.layout();
      ok(L4.w === 350 && L4.h === 380 && L4.x === L3.x && L4.y === L3.y, "chat: the bottom-right corner resizes it");
      drag(q(".chat-head .chat-title"), -99999, -99999);
      ok(T.chat.layout().x === 0 && T.chat.layout().y === 0, "chat: it cannot be dragged out of the window");
      var saved = null;
      try { saved = JSON.parse(localStorage.getItem("lt-chat-layout") || "null"); } catch (e) { saved = null; }
      ok(saved && saved.mode === "float" && saved.x === 0 && saved.w === 350 && saved.h === 380 && saved.dockW === d0 + 100, "chat: mode, position, size and dock width are kept in this browser");
      T.chat.close(); T.chat.open();
      await tick(10);
      ok(drawer().classList.contains("float") && T.chat.layout().x === 0 && drawer().style.width === "350px", "chat: it reopens where and as large as it was left");
      var hd = q(".chat-head"), hr = hd.getBoundingClientRect(), po = { bubbles: true, cancelable: true, pointerId: 9, button: 0, isPrimary: true, clientX: Math.round(hr.left + 40), clientY: Math.round(hr.top + 8) };
      q(".chat-title").dispatchEvent(new PointerEvent("pointerdown", po));
      ok(document.body.classList.contains("chat-dragging"), "chat: a move in progress marks the page as dragging");
      T.chat.close();
      ok(!document.body.classList.contains("chat-dragging") && !drawer().classList.contains("moving"), "chat: closing mid-move ends the drag (charts and frames take the pointer again)");
      q(".chat-title").dispatchEvent(new PointerEvent("pointermove", Object.assign({}, po, { clientX: po.clientX + 200 })));
      ok(T.chat.layout().x === 0, "chat: after the drag ended, moving the pointer no longer moves the chat");
      T.chat.open();
      await tick(10);
      q(".chat-head").dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      ok(T.chat.layout().mode === "dock" && drawer().classList.contains("dock") && drawer().style.left === "" && drawer().style.width === (d0 + 100) + "px", "chat: double-clicking the title bar docks it again at its docked width");
      q(".chat-grip-dock").dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
      ok(T.chat.layout().dockW === 400 && drawer().style.width === "400px", "chat: double-clicking the docked edge restores the default width");
      T.chat.setMode("dock");
      try { localStorage.removeItem("lt-chat-layout"); } catch (e) { /* storage blocked */ }
      ok(JSON.stringify(T.S.state) === before && !seen.some(function (s) { return /\/api\/state/.test(s); }), "chat: using the drawer never touches S.state or saves");
      ok(!seen.some(function (s) { return /wss?:|relay/i.test(s.split(" ")[1]) && !/^\/api\/chat\//.test(s.split(" ")[1]); }), "chat: no request outside /api/chat/* came from the drawer");
    } finally {
      T.chat.close();
      T.chat.reset();
      T.chat.applyState({ enabled: false, identity: null, relays: [] });   // aborts the stubbed long poll
      T.request = origReq; T.openSecurity = keepOpenSec; window.confirm = keepConfirm;
      if (keepStatus) T.chat.applyState(keepStatus);
    }
  })();

  // ---- Shared cards in the chat: a tag opens only a card the server and this page both know; the rest is inert text.
  await (async function () {
    var origReq = T.request, keepStatus = T.chat.state(), keepSetGroup = T.setGroup, keepGen = T.S.generated;
    var prevDash = T.S.cur && T.S.cur.id, prevTab = T.S.tabId, sent = [];
    var ME = "a".repeat(64), BOB = "b".repeat(64), GID = "f0".repeat(32);
    function resp(code, obj) { return Promise.resolve(new Response(JSON.stringify(obj), { status: code, headers: { "content-type": "application/json" } })); }
    function tick(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }
    function drawer() { return document.getElementById("chat-drawer"); }
    function edited() { return T.S.cur ? T.S.cur.id + ":" + !!T.S.cur.edited + JSON.stringify((T.S.cur.tabs || []).map(function (t) { return !!t.edited; })) : ""; }
    function ev(id, tags, cards, extra) { return Object.assign({ seq: 0, id: id, kind: 42, pubkey: BOB, created_at: 1765000000, scope: "room", peer: GID, reply_to: null, content: "see card", tags: tags, cards: cards, deleted: false }, extra || {}); }
    var st = { enabled: true, identity: { pubkey: ME, npub: "npub1test", name: "me", locked: false, exists: true }, relays: [{ url: "wss://r1.example", state: "connected", connected: true, last_error: "" }],
      rooms: [{ id: GID, kind: "global", name: "global", open: true, notify_closed: "none", removable: false, locked: false, unread: 0, mentions: 0 }], dms_open: true, dms_notify_closed: "none",
      unread: { room: 0, dm: 0 }, unread_mentions: 0, cursor: 0, pow_min: 0, dm_relays: [] };
    T.request = function (url, opts) {
      url = String(url);
      if (url.indexOf("/api/chat/") !== 0) return origReq(url, opts);
      if (url === "/api/chat/status") return resp(200, st);
      if (url.indexOf("/api/chat/feed") === 0 && /wait=25/.test(url)) {
        return new Promise(function (res, rej) {
          var s = opts && opts.signal;
          if (s) s.addEventListener("abort", function () { var e = new Error("aborted"); e.name = "AbortError"; rej(e); });
        });
      }
      if (url.indexOf("/api/chat/feed") === 0) return resp(200, { cursor: 0, events: [], profiles: {}, relays: st.relays, errors: [] });
      if (url === "/api/chat/send") { sent.push(JSON.parse(opts.body)); return resp(200, { id: "f".repeat(64), seq: 1, relays: {}, relay_details: {} }); }
      return resp(200, { threads: [] });
    };
    // a built-in dashboard (fixture) with a Symbol group: tab "one" holds a card in that group, tab "two" a plain card
    var fxG = { name: "Symbol", paramName: "symbol", type: "symbol", value: "SPY" };
    var fxOne = { id: "one", name: "One", items: [{ uid: "cc-0", widgetId: "x_chat_card_a", backend: "x", params: {}, groups: ["Symbol"], name: "Card A", x: 0, y: 0, w: 6, h: 6 },
      { uid: "cc-1", widgetId: "x_chat_card_b", backend: "x", params: {}, groups: [], name: "Card B", x: 6, y: 0, w: 6, h: 6 }] };
    var fxTwo = { id: "two", name: "Two", items: [{ uid: "cc-2", widgetId: "x_chat_card_c", backend: "x", params: {}, groups: [], name: "Card C", x: 0, y: 0, w: 6, h: 6 }] };
    var fxDash = { id: "d:chat-cards-test", name: "Card Test", section: "overview", source: "app", groups: [fxG], tabs: [fxOne, fxTwo] };
    T.S.generated = (keepGen || []).concat([fxDash]);
    var pick = { d: fxDash, t: fxOne, it: fxOne.items[0], g: fxG }, other = fxTwo, plainIt = fxTwo.items[0];
    function srv(dash, card, ticker, extra) { return Object.assign({ valid: true, dashboard_id: dash, dashboard_name: pick.d.name, tab_id: pick.t.id, tab_name: pick.t.name, card_id: card, title: "x", ticker: ticker || "", symbol_group: pick.g.name }, extra || {}); }
    T.openDashboard(pick.d.id, other.id);                 // start elsewhere on the card's dashboard
    await tick(20);
    var stateBefore = JSON.stringify(T.S.state), editedBefore = edited();
    var groupsSet = [];
    T.setGroup = function (g, v) { groupsSet.push([g && g.name, v]); };
    try {
      T.chat.reset();
      T.chat.applyState(st);
      T.chat.open();
      await tick(20);
      ok(T.chat.openRoom(GID) === true && T.chat.view().room_id === GID, "chat cards: the global room opens from the list");
      await tick(10);
      var tkTag = ["lt-card", pick.d.id, pick.it.uid, "ZZQT.B"], bareTag = ["lt-card", pick.d.id, plainIt.uid];
      ok(T.chat.resolveCard(tkTag, { cards: [srv(pick.d.id, pick.it.uid, "ZZQT.B")] }).tab_id === pick.t.id, "chat cards: resolveCard finds the card's tab in T.S.generated");
      ok(T.chat.resolveCard(tkTag, { cards: [] }) === null && T.chat.resolveCard(tkTag, {}) === null, "chat cards: a card the server did not confirm does not resolve");
      ok(T.chat.resolveCard(tkTag, { cards: [srv(pick.d.id, pick.it.uid, "OTHER")] }) === null, "chat cards: the server's ticker must match the tag's");
      T.chat.renderMessages([
        ev("1".repeat(64), [tkTag], [srv(pick.d.id, pick.it.uid, "ZZQT.B")], { created_at: 1765000001 }),
        ev("2".repeat(64), [bareTag], [srv(pick.d.id, plainIt.uid, "")], { created_at: 1765000002 }),
        ev("3".repeat(64), [["lt-card", "d:no-such-dash", pick.it.uid]], [srv("d:no-such-dash", pick.it.uid, "")], { created_at: 1765000003 }),
        ev("4".repeat(64), [["lt-card", pick.d.id, "no-such-card-9"]], [{ valid: false, text: "Card: x" }], { created_at: 1765000004 }),
        ev("5".repeat(64), [["lt-card", pick.d.id, pick.it.uid, '<img src=x onerror="window.__cardXss=1">']], [srv(pick.d.id, pick.it.uid, '<img src=x onerror="window.__cardXss=1">')], { created_at: 1765000005 }),
        ev("6".repeat(64), [["lt-card", pick.d.id, pick.it.uid, "-BAD"]], [srv(pick.d.id, pick.it.uid, "-BAD")], { created_at: 1765000006 }),
        ev("7".repeat(64), [["lt-card", pick.d.id, pick.it.uid, "AA PL"]], [srv(pick.d.id, pick.it.uid, "AA PL")], { created_at: 1765000007 })
      ], {});
      await tick(10);
      function rowOf(c) { return drawer().querySelector('.chat-msg[data-id="' + c.repeat(64) + '"]'); }
      var b1 = rowOf("1").querySelector(".chat-card-btn"), b2 = rowOf("2").querySelector(".chat-card-btn");
      ok(b1 && b1.tagName === "BUTTON" && b1.type === "button" && b1.textContent.indexOf("Open: " + pick.d.name + " › ") === 0 && / \(\$ZZQT\.B\)$/.test(b1.textContent),
        "chat cards: a valid card with a ticker renders an Open button naming dashboard, card and ticker");
      ok(b2 && !/\(\$/.test(b2.textContent) && b2.textContent.indexOf("Open: " + pick.d.name + " › ") === 0, "chat cards: a valid card without a ticker renders an Open button");
      ["3", "4", "5", "6", "7"].forEach(function (c) {
        var r = rowOf(c), inert = r && r.querySelector(".chat-card");
        ok(inert && inert.tagName === "DIV" && !r.querySelector(".chat-card-btn") && !r.querySelector(".chat-card button") && /^Card: /.test(inert.textContent),
          "chat cards: message " + c + " (unknown dashboard / unknown card / bad ticker) renders as inert text, not a button");
      });
      ok(window.__cardXss === undefined && drawer().querySelectorAll("img").length === 0 && /<img src=x/.test(rowOf("5").querySelector(".chat-card").textContent),
        "chat cards: an HTML ticker stays literal text (no <img>, no script)");
      b1.click();
      await tick(20);
      ok(T.S.cur && T.S.cur.id === pick.d.id && T.S.tabId === pick.t.id, "chat cards: clicking opens the card's dashboard and tab");
      ok(groupsSet.length === 1 && groupsSet[0][0] === pick.g.name && groupsSet[0][1] === "ZZQT.B", "chat cards: clicking sets the ticker on the dashboard's Symbol group");
      groupsSet.length = 0;
      rowOf("2").querySelector(".chat-card-btn").click();
      await tick(20);
      ok(T.S.cur.id === pick.d.id && T.S.tabId === other.id && groupsSet.length === 0, "chat cards: a card without a ticker opens its tab and leaves the groups alone");
      ok(JSON.stringify(T.S.state) === stateBefore && edited() === editedBefore, "chat cards: opening a shared card changes no saved state and marks no tab edited");

      // compose: + Card attaches a card of the open tab, the pill removes it, send carries it and then clears it
      T.openDashboard(pick.d.id, pick.t.id);
      await tick(20);
      T.chat.open();
      await tick(10);
      var add = drawer().querySelector(".chat-card-add");
      ok(add && add.tagName === "BUTTON" && !add.disabled, "chat cards: the compose bar has an enabled + Card button");
      add.click();
      var sel = drawer().querySelector(".chat-card-pick");
      if (sel) { sel.value = pick.it.uid; sel.dispatchEvent(new Event("change")); }
      var att = T.chat.attached(), pill = drawer().querySelector(".chat-attach");
      var curSym = (T.S.cur.groups || []).filter(function (x) { return x.name === pick.g.name; })[0];
      var wantTk = curSym && /^[A-Za-z0-9^][A-Za-z0-9.^=_-]{0,23}$/.test(String(curSym.value || "").toUpperCase()) ? String(curSym.value).toUpperCase() : "";
      ok(att && att.dashboard_id === pick.d.id && att.card_id === pick.it.uid && att.ticker === wantTk && pill && pill.querySelector(".chat-attach-x"),
        "chat cards: + Card attaches the chosen card of the open tab with its Symbol value, shown as a removable pill");
      pill.querySelector(".chat-attach-x").click();
      ok(T.chat.attached() === null && !drawer().querySelector(".chat-attach"), "chat cards: the pill's × removes the attachment");
      add = drawer().querySelector(".chat-card-add");
      add.click();
      sel = drawer().querySelector(".chat-card-pick");
      if (sel) { sel.value = pick.it.uid; sel.dispatchEvent(new Event("change")); }
      await T.chat.send("have a look");
      var last = sent[sent.length - 1];
      ok(last && last.room_id === GID && last.card && last.card.dashboard_id === pick.d.id && last.card.card_id === pick.it.uid && (last.card.ticker || "") === wantTk,
        "chat cards: send posts the attached card to /api/chat/send");
      ok(T.chat.attached() === null, "chat cards: the attachment clears after a send");
      await T.chat.send("no card now");
      ok(sent.length === 2 && !("card" in sent[1]), "chat cards: the next message carries no card");
      ok(JSON.stringify(T.S.state) === stateBefore && edited() === editedBefore, "chat cards: attaching and sending a card changes no saved state");
    } finally {
      T.setGroup = keepSetGroup;
      T.chat.close();
      T.chat.reset();
      T.chat.applyState({ enabled: false, identity: null, relays: [] });
      T.request = origReq;
      if (keepStatus) T.chat.applyState(keepStatus);
      T.S.generated = keepGen;
      if (prevDash) T.openDashboard(prevDash, prevTab);
    }
  })();

  // ---- Chat basics: local contacts and nicknames, look-alike warning, @mentions, local search and export.
  // T.request is stubbed for the whole block (no chat call leaves the page); nothing here touches S.state or a tab.
  await (async function () {
    var origReq = T.request, keepStatus = T.chat.state(), keepCreate = URL.createObjectURL, keepRevoke = URL.revokeObjectURL;
    var ME = "a".repeat(64), BOB = "b".repeat(64), EVE = "e".repeat(64), CAROL = "c".repeat(64), DAVE = "d".repeat(64), GID = "f0".repeat(32);
    var XSS = '<img src=x onerror="window.__r2Xss=1">';
    var seen = [], sent = [], posted = [], downloads = [];
    var contactsNow = [{ pubkey: BOB, npub: "npub1bobtest", nickname: "Bob <b>B</b>", note: XSS + " met at a conference", updated_at: 1, profile_name: "bobby" }];
    var st = { enabled: true, identity: { pubkey: ME, npub: "npub1test", name: "me", locked: false, exists: true }, relays: [{ url: "wss://r1.example", state: "connected", connected: true, last_error: "" }],
      rooms: [gRoom()], dms_open: true, dms_notify_closed: "none", unread: { room: 0, dm: 0 }, unread_mentions: 0, cursor: 0, pow_min: 0, dm_relays: [] };
    function gRoom(extra) { return Object.assign({ id: GID, kind: "global", name: "global", open: true, notify_closed: "none", removable: false, locked: false, unread: 0, mentions: 0 }, extra || {}); }
    function resp(code, obj, headers) { return Promise.resolve(new Response(typeof obj === "string" ? obj : JSON.stringify(obj), { status: code, headers: headers || { "content-type": "application/json" } })); }
    function tick(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }
    function drawer() { return document.getElementById("chat-drawer"); }
    function q(sel) { var d = drawer(); return d ? d.querySelector(sel) : null; }
    function qa(sel) { var d = drawer(); return d ? [].slice.call(d.querySelectorAll(sel)) : []; }
    function rowOf(c) { return q('.chat-msg[data-id="' + c.repeat(64) + '"]'); }
    function tabBtn(t) { return q('.chat-tab[data-tab="' + t + '"]'); }
    function key(el, k) { el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })); }
    function edited() { return T.S.cur ? T.S.cur.id + ":" + !!T.S.cur.edited + JSON.stringify((T.S.cur.tabs || []).map(function (t) { return !!t.edited; })) : ""; }
    function ev(id, content, extra) { return Object.assign({ seq: 0, id: id.repeat(64), kind: 42, pubkey: BOB, created_at: 1766000000, scope: "room", peer: GID, reply_to: null, content: content, tags: [], deleted: false }, extra || {}); }
    var searchReply = { query: "<img", events: [ev("9", XSS + " found in history", { pubkey: DAVE, created_at: 1765000000 })], profiles: {}, contacts: {} };
    function blockDownload(e) { var a = e.target; if (a && a.tagName === "A" && a.hasAttribute("download")) { downloads.push(a.download); e.preventDefault(); } }
    T.request = function (url, opts) {
      url = String(url); seen.push(((opts && opts.method) || "GET") + " " + url);
      if (url.indexOf("/api/chat/") !== 0) return origReq(url, opts);
      if (url === "/api/chat/status") return resp(200, st);
      if (url.indexOf("/api/chat/feed") === 0 && /wait=25/.test(url)) {
        return new Promise(function (res, rej) {
          var s = opts && opts.signal;
          if (s) s.addEventListener("abort", function () { var e = new Error("aborted"); e.name = "AbortError"; rej(e); });
        });
      }
      if (url.indexOf("/api/chat/feed") === 0) return resp(200, { cursor: 0, events: [], profiles: {}, relays: st.relays, errors: [] });
      if (url === "/api/chat/dms") return resp(200, { threads: [], decrypt_failed: 0 });
      if (url === "/api/chat/contacts" && (!opts || !opts.method || opts.method === "GET")) return resp(200, { contacts: contactsNow });
      if (url === "/api/chat/contacts") {
        var b = JSON.parse(opts.body); posted.push(b);
        contactsNow = contactsNow.filter(function (c) { return c.pubkey !== b.pubkey; });
        if (b.action === "set") contactsNow.push({ pubkey: b.pubkey, npub: "npub1x", nickname: b.nickname, note: b.note || "", updated_at: 2, profile_name: "" });
        return resp(200, { ok: true, contacts: contactsNow });
      }
      if (url.indexOf("/api/chat/search?") === 0) return resp(200, searchReply);
      if (url.indexOf("/api/chat/export?") === 0) {
        var fmt = /format=json/.test(url) ? "json" : "csv";
        return resp(200, fmt === "csv" ? "timestamp,scope\n" : "{}", { "content-type": fmt === "csv" ? "text/csv; charset=utf-8" : "application/json; charset=utf-8",
          "content-disposition": 'attachment; filename="libre-terminal-chat-room.' + fmt + '"' });
      }
      if (url === "/api/chat/send") { sent.push(JSON.parse(opts.body)); return resp(200, { id: "f".repeat(64), seq: 1, relays: {}, relay_details: {} }); }
      if (url === "/api/chat/read") { return resp(200, { ok: true, unread: { room: 0, dm: 0 }, unread_mentions: 0, rooms: [gRoom()] }); }
      return resp(404, { detail: "Unknown chat route.", code: "not_found" });
    };
    URL.createObjectURL = function () { return "blob:chat-export-test"; };
    URL.revokeObjectURL = function () {};
    document.addEventListener("click", blockDownload, true);
    var stateBefore = JSON.stringify(T.S.state), editedBefore = edited();
    try {
      T.chat.reset();
      T.chat.applyState(st);
      T.chat.open();
      await tick(40);
      T.chat.openRoom(GID);
      await tick(20);
      ok(seen.indexOf("GET /api/chat/contacts") >= 0 && T.chat.contacts()[BOB] && T.chat.contacts()[BOB].nickname === "Bob <b>B</b>", "chat r2: local contacts load from /api/chat/contacts");
      ok(qa(".chat-tab").map(function (b) { return b.dataset.tab; }).join(",") === "list,contacts,settings", "chat r2: tabs are Chats, Contacts, Settings");

      // a. a local nickname beats the key's own kind-0 name; a look-alike gets a warning badge
      T.chat.renderMessages([ev("1", "hello from bob"), ev("2", "trust me, I am bob", { pubkey: EVE, created_at: 1766000001 }),
        ev("3", "I am the owner", { pubkey: CAROL, created_at: 1766000002 })], (function () { var p = {}; p[BOB] = { name: "Mallory" }; p[EVE] = { name: " bob <B>b</B> " }; p[CAROL] = { name: "ME" }; return p; })());
      await tick(10);
      var a1 = rowOf("1").querySelector(".chat-author"), a2 = rowOf("2").querySelector(".chat-author");
      ok(a1.textContent === "Bob <b>B</b>" && a1.classList.contains("contact") && /^Saved contact · bbbbbbbb/.test(a1.title) && !rowOf("1").querySelector(".chat-impersonation"),
        "chat r2: a saved contact shows its local nickname (not its kind-0 name), marked as a contact");
      var w2 = rowOf("2").querySelector(".chat-impersonation"), w3 = rowOf("3").querySelector(".chat-impersonation");
      ok(a2.textContent === " bob <B>b</B> ".slice(0, 64) && !a2.classList.contains("contact") && w2 && w2.textContent === "unverified · eeeeeeee…" && /impersonation/.test(w2.title),
        "chat r2: an unsaved key using a saved contact's nickname gets an 'unverified' warning");
      ok(w3 && /^unverified · cccccccc/.test(w3.textContent), "chat r2: an unsaved key using the owner's own name gets the warning too");
      ok(!drawer().querySelector(".chat-author b") && drawer().querySelectorAll("img").length === 0 && window.__r2Xss === undefined, "chat r2: HTML in nicknames and profile names stays text");
      ok(rowOf("2").querySelector(".chat-act-contact") && rowOf("2").querySelector(".chat-act-dm"), "chat r2: room messages of others offer Contact and DM");

      // b. Contacts tab: inert note, profile name, DM / Edit / Remove
      tabBtn("contacts").click();
      await tick(20);
      var crow = q('.chat-contact[data-pubkey="' + BOB + '"]');
      ok(crow && crow.querySelector(".chat-contact-name").textContent === "Bob <b>B</b>" && crow.querySelector(".chat-contact-notes").textContent.indexOf(XSS) === 0
        && /profile: bobby/.test(crow.querySelector(".chat-contact-profile").textContent) && drawer().querySelectorAll("img").length === 0 && window.__r2Xss === undefined,
        "chat r2: the Contacts tab lists the nickname, the note as inert text and the differing profile name");
      crow.querySelector(".chat-contact-edit").click();
      await tick(10);
      ok(q(".chat-contact-key").value === BOB && q(".chat-contact-nick").value === "Bob <b>B</b>", "chat r2: Edit prefills the contact form");
      q(".chat-contact-nick").value = "Robert";
      q(".chat-contact-form").dispatchEvent(new Event("submit", { cancelable: true }));
      await tick(20);
      ok(posted.length === 1 && posted[0].action === "set" && posted[0].pubkey === BOB && posted[0].nickname === "Robert"
        && q('.chat-contact[data-pubkey="' + BOB + '"] .chat-contact-name').textContent === "Robert", "chat r2: saving the form posts the contact and redraws the list");
      q(".chat-contact-key").value = "npub1junk";
      q(".chat-contact-nick").value = "x";
      q(".chat-contact-form").dispatchEvent(new Event("submit", { cancelable: true }));
      await tick(10);
      ok(posted.length === 1 && /Not a valid npub/.test(q(".chat-note").textContent), "chat r2: a bad key is refused before any request");
      q('.chat-contact[data-pubkey="' + BOB + '"] .chat-contact-dm').click();
      await tick(20);
      ok(T.chat.view().tab === "dms" && T.chat.view().peer === BOB && q(".chat-thread-bar .chat-thread-name").textContent === "Robert"
        && seen.some(function (s) { return s.indexOf("GET /api/chat/feed?scope=dm&peer=" + BOB) === 0; }), "chat r2: DM on a contact opens that thread");

      // c. @mention rendering
      var frag = document.createElement("div");
      frag.appendChild(T.chat.formatMessageNodes("hi @alice, mail foo@bar.com or see https://x.example/@bob ok"));
      var ms = [].map.call(frag.querySelectorAll(".chat-mention"), function (x) { return x.textContent; });
      ok(ms.join(",") === "@alice" && frag.querySelector(".chat-mention").tagName === "SPAN" && /foo@bar\.com/.test(frag.textContent)
        && frag.querySelector('a[href="https://x.example/@bob"]'), "chat r2: @alice renders as .chat-mention; emails and URLs stay untouched");

      // d. autocomplete: contacts first, then profiles; Enter inserts, send carries the key
      T.chat.renderMessages([], (function () { var p = {}; p[CAROL] = { name: "roberta" }; p[ME] = { name: "me" }; return p; })());
      var cands = T.chat.mentionCandidates("rob");
      ok(cands.length >= 2 && cands[0].pubkey === BOB && cands[0].contact === true && cands.some(function (c) { return c.pubkey === CAROL && !c.contact; })
        && !cands.some(function (c) { return c.pubkey === ME; }), "chat r2: mention candidates list contacts first, then profiles, never the owner");
      T.chat.openRoom(GID);
      await tick(20);
      var ta = q(".chat-compose textarea");
      ta.focus();
      ta.value = "hey @rob"; ta.setSelectionRange(ta.value.length, ta.value.length);
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      var menu = q(".chat-mention-menu");
      ok(menu && !menu.classList.contains("hidden") && menu.querySelectorAll(".chat-mention-item").length >= 2
        && menu.querySelector(".chat-mention-item.on .chat-mention-label").textContent === "Robert", "chat r2: typing @rob opens the mention menu with the contact first");
      key(ta, "ArrowDown"); key(ta, "ArrowUp"); key(ta, "Enter");
      ok(ta.value === "hey @Robert " && menu.classList.contains("hidden") && sent.length === 0, "chat r2: Enter inserts @handle and does not send");
      ta.value += "look at this"; ta.dispatchEvent(new Event("input", { bubbles: true }));
      await T.chat.send();
      var last = sent[sent.length - 1];
      ok(last && last.content === "hey @Robert look at this" && JSON.stringify(last.mentions) === JSON.stringify([BOB]), "chat r2: send carries mentions: [pubkey] for a picked @handle");
      ta = q(".chat-compose textarea");
      ta.value = "@ro"; ta.setSelectionRange(3, 3); ta.dispatchEvent(new Event("input", { bubbles: true }));
      ok(!q(".chat-mention-menu").classList.contains("hidden"), "chat r2: the menu opens again");
      key(ta, "Escape");
      ok(q(".chat-mention-menu").classList.contains("hidden") && T.chat.isOpen(), "chat r2: Escape closes the menu, not the drawer");
      ta.value = ""; ta.dispatchEvent(new Event("input", { bubbles: true }));
      await T.chat.send("plain words");
      ok(!("mentions" in sent[sent.length - 1]), "chat r2: a message without picked mentions carries none");

      // e. an incoming mention while elsewhere: the server's counts raise the @ badge on the Chats tab and the room's row;
      // the message is highlighted in the room and entering it clears the badges
      tabBtn("contacts").click();
      await tick(10);
      T.chat.renderMessages([ev("4", "ping", { tags: [["p", ME, ""]], created_at: 1766000004 }), ev("5", "my own @me", { pubkey: ME, tags: [["p", ME, ""]], created_at: 1766000005 })], {});
      T.chat.applyState(Object.assign({}, st, { rooms: [gRoom({ unread: 1, mentions: 1 })], unread: { room: 1, dm: 0 }, unread_mentions: 1 }));
      await tick(10);
      var mb = q('.chat-tab[data-tab="list"] .chat-mention-badge');
      ok(T.chat.unreadMentions() === 1 && mb && mb.textContent === "@1" && document.getElementById("chat-badge").classList.contains("has-mention"),
        "chat r2: an unread mention raises the @ badge on the Chats tab");
      tabBtn("list").click();
      await tick(10);
      var rmb = q('.chat-row[data-chat="' + GID + '"] .chat-mention-badge');
      ok(rmb && rmb.textContent === "@1", "chat r2: the room's row shows its @ badge");
      q('.chat-row[data-chat="' + GID + '"] .chat-row-name').click();
      await tick(20);
      ok(rowOf("4").classList.contains("mentioned") && !rowOf("5").classList.contains("mentioned") && !rowOf("1").classList.contains("mentioned"),
        "chat r2: the mention is highlighted; own messages and others are not");
      ok(T.chat.unreadMentions() === 0 && !q(".chat-mention-badge") && !document.getElementById("chat-badge").classList.contains("has-mention"), "chat r2: opening the room clears the @ badge");

      // f. local search: inert results, Clear back to the live feed
      var si = q(".chat-search");
      ok(si && q(".chat-toolbar") && q(".chat-toolbar").nextElementSibling === q(".chat-list") && qa(".chat-export-btn").length === 2, "chat r2: the room has a search and export toolbar above the list");
      si.value = "<img";
      key(si, "Enter");
      await tick(20);
      ok(seen.indexOf("GET /api/chat/search?q=%3Cimg&scope=room&room_id=" + GID) >= 0, "chat r2: search queries /api/chat/search with the room scope and room_id");
      ok(/^1 local match/.test(q(".chat-search-banner").textContent) && rowOf("9") && rowOf("9").querySelector(".chat-text").textContent.indexOf(XSS) === 0
        && !rowOf("1") && drawer().querySelectorAll("img").length === 0 && window.__r2Xss === undefined, "chat r2: search results render as inert text with a count banner");
      q(".chat-search-banner .chat-search-clear").click();
      await tick(10);
      ok(!q(".chat-search-banner") && rowOf("1") && !rowOf("9") && T.chat.searchResults() === null && q(".chat-search").value === "", "chat r2: Clear returns to the live feed");

      // g. export buttons download through /api/chat/export
      qa(".chat-export-btn")[0].click();
      await tick(30);
      qa(".chat-export-btn")[1].click();
      await tick(30);
      ok(seen.indexOf("GET /api/chat/export?format=csv&scope=room&room_id=" + GID) >= 0 && seen.indexOf("GET /api/chat/export?format=json&scope=room&room_id=" + GID) >= 0,
        "chat r2: CSV and JSON buttons request /api/chat/export for the room");
      ok(downloads.join(",") === "libre-terminal-chat-room.csv,libre-terminal-chat-room.json", "chat r2: the exports are saved under the server's file names (got " + downloads.join(",") + ")");
      T.chat.openThread(BOB);
      await tick(20);
      ok(q(".chat-toolbar .chat-search") && qa(".chat-export-btn").length === 2, "chat r2: a DM thread has the toolbar too");
      qa(".chat-export-btn")[0].click();
      await tick(30);
      ok(seen.indexOf("GET /api/chat/export?format=csv&scope=dm&peer=" + BOB) >= 0, "chat r2: a thread exports its own messages only");

      ok(JSON.stringify(T.S.state) === stateBefore && edited() === editedBefore && !seen.some(function (s) { return /\/api\/state/.test(s); }),
        "chat r2: contacts, mentions, search and export leave S.state untouched and mark no tab edited");
    } finally {
      document.removeEventListener("click", blockDownload, true);
      URL.createObjectURL = keepCreate; URL.revokeObjectURL = keepRevoke;
      T.chat.close();
      T.chat.reset();
      T.chat.applyState({ enabled: false, identity: null, relays: [] });
      T.request = origReq;
      if (keepStatus) T.chat.applyState(keepStatus);
    }
  })();

  // ---- Contacts-first chat: switchboard (People, Requests, Rooms), quick box, message requests, DM edit / unsend,
  // contact card QR and the strangers setting. T.request is stubbed for the whole block; nothing touches S.state.
  await (async function () {
    var origReq = T.request, keepStatus = T.chat.state(), keepConfirm = window.confirm;
    var ME = "a".repeat(64), BOB = "b".repeat(64), MAL = "e".repeat(64), GID = "f0".repeat(32);
    var XSS = '<img src=x onerror="window.__r3Xss=1">', CARD = "ltcontact1" + "qpzry9x8".repeat(6);
    var seen = [], posts = [];
    var reqNow = [{ peer: MAL, npub: "npub1mal", name: "mal", count: 2, last_ts: 1766000100, preview: "click https://evil.example now " + XSS }];
    var threadsNow = [{ peer: BOB, npub: "npub1bob", name: "bobby", last_ts: 1766000200, unread: 2, has_inbox: true, nickname: "Bob", contact: true, origin: "card", preview: "see you at 9", last_mine: false }];
    var contactsNow = [{ pubkey: BOB, npub: "npub1bob", nickname: "Bob", note: "", updated_at: 1, profile_name: "bobby", origin: "card" }];
    var st = { enabled: true, identity: { pubkey: ME, npub: "npub1test", name: "me", locked: false, exists: true }, relays: [{ url: "wss://r1.example", state: "connected", connected: true, last_error: "" }],
      rooms: [{ id: GID, kind: "global", name: "global", open: true, notify_closed: "none", removable: false, locked: false, unread: 0, mentions: 0 }],
      dms_open: true, dms_notify_closed: "none", unread: { room: 0, dm: 2 }, unread_mentions: 0, cursor: 0, pow_min: 0, dm_relays: [], requests: 1, dm_strangers: "requests" };
    function m(c, extra) { return Object.assign({ seq: 1, id: c.repeat(64), kind: 14, pubkey: BOB, created_at: 1766000000, scope: "dm", peer: BOB, reply_to: null, content: "", tags: [], deleted: false, edited_at: 0 }, extra); }
    var bobFeed = [m("1", { pubkey: ME, content: "price 101" }), m("2", { seq: 2, content: "see you at 9" }),
      m("3", { seq: 3, pubkey: ME, scope: "dmctl", content: "price 102", created_at: 1766000050, tags: [["lt-edit", "1".repeat(64)]] }),
      m("4", { seq: 4, pubkey: BOB, scope: "dmctl", content: "forged", created_at: 1766000060, tags: [["lt-edit", "1".repeat(64)]] })];
    var malFeed = [m("5", { seq: 5, pubkey: MAL, peer: MAL, scope: "dmreq", content: "click https://evil.example now $AAPL " + XSS, tags: [["lt-card", "d", "c"]] })];
    var qrRows = []; for (var i = 0; i < 21; i++) qrRows.push(i % 2 ? "101010101010101010101" : "010101010101010101010");
    function resp(code, obj) { return Promise.resolve(new Response(JSON.stringify(obj), { status: code, headers: { "content-type": "application/json" } })); }
    function tick(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }
    function drawer() { return document.getElementById("chat-drawer"); }
    function q(sel) { var d = drawer(); return d ? d.querySelector(sel) : null; }
    function qa(sel) { var d = drawer(); return d ? [].slice.call(d.querySelectorAll(sel)) : []; }
    function msg(c) { return q('.chat-msg[data-id="' + c.repeat(64) + '"]'); }
    function lastPost(url) { var p = posts.filter(function (x) { return x.url === url; }); return p.length ? p[p.length - 1].body : null; }
    function submit(form) { form.dispatchEvent(new Event("submit", { cancelable: true })); }
    T.request = function (url, opts) {
      url = String(url); seen.push(((opts && opts.method) || "GET") + " " + url);
      if (url.indexOf("/api/chat/") !== 0) return origReq(url, opts);
      var body = opts && opts.body ? JSON.parse(opts.body) : null;
      if (body) posts.push({ url: url, body: body });
      if (url === "/api/chat/status") return resp(200, st);
      if (url.indexOf("/api/chat/feed") === 0 && /wait=25/.test(url)) {
        return new Promise(function (res, rej) {
          var s = opts && opts.signal;
          if (s) s.addEventListener("abort", function () { var e = new Error("aborted"); e.name = "AbortError"; rej(e); });
        });
      }
      if (url.indexOf("/api/chat/feed?scope=dm&peer=" + BOB + "&cursor=0") === 0) return resp(200, { cursor: 4, events: bobFeed, profiles: {}, relays: st.relays, errors: [] });
      if (url.indexOf("/api/chat/feed?scope=dmreq&peer=" + MAL + "&cursor=0") === 0) return resp(200, { cursor: 5, events: malFeed, profiles: {}, relays: st.relays, errors: [] });
      if (url.indexOf("/api/chat/feed") === 0) return resp(200, { cursor: 0, events: [], profiles: {}, relays: st.relays, errors: [] });
      if (url === "/api/chat/dms") return resp(200, { threads: threadsNow, requests: reqNow, decrypt_failed: 0 });
      if (url === "/api/chat/contacts") return resp(200, { contacts: contactsNow });
      if (url === "/api/chat/requests") {
        if (body.action === "accept") {
          reqNow = [];
          threadsNow = threadsNow.concat([{ peer: MAL, npub: "npub1mal", name: "mal", last_ts: 1766000100, unread: 1, nickname: "mal", contact: true, origin: "accepted", preview: "hi", last_mine: false }]);
          contactsNow = contactsNow.concat([{ pubkey: MAL, npub: "npub1mal", nickname: "mal", note: "", updated_at: 2, profile_name: "mal", origin: "accepted" }]);
          st = Object.assign({}, st, { requests: 0 });
        }
        return resp(200, { ok: true, threads: threadsNow, requests: reqNow, contacts: contactsNow });
      }
      if (url === "/api/chat/card" && !body) return resp(200, { code: CARD, qr: qrRows, npub: "npub1test", name: "me", relays: [] });
      if (url === "/api/chat/card" && body.action === "read") return resp(200, { pubkey: "c".repeat(64), npub: "npub1carol", name: "Carol <b>", relays: [], has_intro: true, is_me: false, is_contact: false, nickname: "" });
      if (url === "/api/chat/card" && body.action === "add") return resp(200, { ok: true, contact: { pubkey: "c".repeat(64), nickname: body.nickname, origin: "card" }, hello: { sent: true }, contacts: contactsNow });
      if (url === "/api/chat/send") return resp(200, { id: "6".repeat(64), seq: 6, relays: {}, relay_details: {} });
      if (url === "/api/chat/delete") return resp(200, { id: body.id, deletion_id: "7".repeat(64), relays: {} });
      if (url === "/api/chat/read") return resp(200, { ok: true, unread: { room: 0, dm: 0 }, unread_mentions: 0, rooms: st.rooms });
      if (url === "/api/chat/settings") { st = Object.assign({}, st, body); return resp(200, st); }
      return resp(404, { detail: "Unknown chat route.", code: "not_found" });
    };
    var stateBefore = JSON.stringify(T.S.state);
    try {
      T.chat.reset();
      T.chat.applyState(st);
      T.chat.open();
      await tick(60);
      var sw = q(".chat-switch"), bobRow = q('.chat-person[data-peer="' + BOB + '"]');
      ok(q(".chat-quick") && sw && /^People/.test(sw.textContent) && sw.textContent.indexOf("Rooms") > sw.textContent.indexOf("Bob"), "chat r3: the Chats tab is a switchboard: quick box, People first, Rooms after");
      ok(bobRow && bobRow.querySelector(".chat-row-label").textContent === "Bob" && bobRow.querySelector(".chat-verified") && bobRow.querySelector(".chat-row-unread").textContent === "2"
        && bobRow.querySelector(".chat-row-preview").textContent === "see you at 9", "chat r3: a contact's row shows the nickname, the card mark, unread count and the last message");
      ok(q(".chat-requests-row") && q(".chat-requests-count").textContent === "1" && !q(".chat-requests-row .chat-badge"), "chat r3: Message requests is a quiet row (count, no badge)");
      ok(document.getElementById("chat-badge").textContent === "2", "chat r3: requests never add to the Chat button badge");
      ok(/lobby/.test(q('.chat-row[data-chat="' + GID + '"] .chat-row-kind').textContent), "chat r3: the global room is labelled the lobby");

      // quick box: filter, Enter opens the first match
      var qi = q(".chat-quick");
      qi.value = "zz"; qi.dispatchEvent(new Event("input"));
      ok(!q('.chat-person[data-peer="' + BOB + '"]') && q('.chat-row[data-chat="' + GID + '"]').classList.contains("hidden"), "chat r3: the quick box filters people and rooms");
      qi = q(".chat-quick"); qi.value = "bo"; qi.dispatchEvent(new Event("input"));
      ok(q('.chat-person[data-peer="' + BOB + '"]'), "chat r3: a matching name stays");
      submit(q(".chat-quick-form"));
      await tick(40);
      ok(T.chat.view().tab === "dms" && T.chat.view().peer === BOB && q(".chat-thread-bar .chat-verified"), "chat r3: Enter in the quick box opens the first match (with the card mark in the header)");

      // edits and unsends
      var m1 = msg("1");
      ok(m1 && m1.querySelector(".chat-text").textContent === "price 102" && m1.querySelector(".chat-edited") && !qa(".chat-msg").some(function (r) { return /forged/.test(r.textContent); }),
        "chat r3: the author's edit applies; a control naming someone else's message is ignored");
      ok(m1.querySelector(".chat-act-edit") && m1.querySelector(".chat-act-unsend") && !msg("2").querySelector(".chat-act-edit"), "chat r3: Edit and Unsend on own DMs only");
      ok(!msg("3") && !msg("4"), "chat r3: control rows are never shown as messages");
      m1.querySelector(".chat-act-edit").click();
      await tick(5);
      ok(/Editing your message/.test(q(".chat-replybar").textContent) && !q(".chat-replybar").classList.contains("hidden") && q(".chat-compose textarea").value === "price 102", "chat r3: Edit fills the composer and says so");
      q(".chat-compose textarea").value = "price 103";
      q(".chat-send").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/send")) === JSON.stringify({ scope: "dm", content: "price 103", peer: BOB, edit: "1".repeat(64) }) && msg("1").querySelector(".chat-text").textContent === "price 103"
        && q(".chat-replybar").classList.contains("hidden"), "chat r3: sending an edit posts {edit: id} and updates the row");
      window.confirm = function () { return true; };
      msg("1").querySelector(".chat-act-unsend").click();
      await tick(30);
      ok(JSON.stringify(lastPost("/api/chat/delete")) === JSON.stringify({ id: "1".repeat(64) }) && /Message unsent/.test(msg("1").textContent) && /Best effort/.test(q(".chat-note").textContent),
        "chat r3: Unsend posts /api/chat/delete, shows the message unsent and says it is best effort");

      // message requests
      T.chat.openRequests();
      await tick(40);
      var rq = q('.chat-request[data-peer="' + MAL + '"]');
      ok(rq && /evil\.example/.test(rq.querySelector(".chat-row-preview").textContent) && drawer().querySelectorAll("img").length === 0, "chat r3: the requests list shows each request as text");
      window.confirm = function () { return false; };
      rq.querySelector(".chat-req-block").click();
      await tick(10);
      ok(!lastPost("/api/chat/requests"), "chat r3: Block asks first; a cancelled confirm posts nothing");
      rq.querySelector(".chat-row-name").click();
      await tick(40);
      ok(T.chat.view().tab === "dms" && T.chat.view().peer === MAL && seen.some(function (s) { return s.indexOf("GET /api/chat/feed?scope=dmreq&peer=" + MAL) === 0; }), "chat r3: opening a request reads its messages (scope dmreq)");
      var rm = msg("5");
      ok(rm && /https:\/\/evil\.example/.test(rm.textContent) && !rm.querySelector("a") && !rm.querySelector(".chat-ticker") && !rm.querySelector(".chat-card") && !rm.querySelector(".chat-actions"),
        "chat r3: a request's text is inert: no link, ticker, card or action");
      ok(!q(".chat-compose") && q(".chat-req-banner .chat-req-accept") && !seen.some(function (s) { return /POST \/api\/chat\/read/.test(s) && /dmreq/.test(s); }), "chat r3: no composer in a request, only Accept / Ignore / Block");
      q(".chat-req-banner .chat-req-accept").click();
      await tick(50);
      ok(JSON.stringify(lastPost("/api/chat/requests")) === JSON.stringify({ action: "accept", peer: MAL }) && T.chat.view().tab === "dms" && T.chat.view().peer === MAL && q(".chat-compose"),
        "chat r3: Accept posts the request action and opens the conversation with a composer");

      // my card and adding from a card
      T.chat.setTab("contacts");
      await tick(20);
      q(".chat-card-show").click();
      await tick(30);
      var svg = q("svg.chat-qr");
      ok(svg && svg.querySelector("path").getAttribute("d").length > 100 && svg.getAttribute("viewBox") === "0 0 29 29" && q(".chat-card-code").value === CARD && drawer().querySelectorAll("img").length === 0,
        "chat r3: Show my card draws the QR as inline SVG (quiet zone included) next to the card link");
      T.chat.close();
      T.chat.open();
      await tick(30);
      T.chat.setTab("contacts");
      await tick(20);
      ok(!q("svg.chat-qr") && q(".chat-card-show"), "chat r3: the card is not kept once the drawer closes");
      T.chat.setTab("list");
      await tick(20);
      T.chat.quick("  " + CARD.toUpperCase() + " ".trim());
      await tick(30);
      ok(lastPost("/api/chat/card").action === "read" && q(".chat-card-peek") && q(".chat-card-peek .chat-card-name").textContent === "Carol <b>" && q(".chat-card-hello input").checked,
        "chat r3: a card pasted in the quick box is read first: who it is, hello on by default");
      submit(q(".chat-card-peek"));
      await tick(40);
      ok(JSON.stringify(lastPost("/api/chat/card")) === JSON.stringify({ action: "add", code: CARD.toUpperCase(), nickname: "Carol <b>", hello: true }), "chat r3: Add posts the card, the nickname and hello");

      // strangers setting
      T.chat.setTab("settings");
      await tick(20);
      var sel = q("select.chat-strangers");
      ok(sel && sel.value === "requests", "chat r3: Settings shows what happens to strangers' messages (requests)");
      sel.value = "drop"; sel.dispatchEvent(new Event("change"));
      await tick(20);
      ok(JSON.stringify(lastPost("/api/chat/settings")) === JSON.stringify({ dm_strangers: "drop" }), "chat r3: changing it posts dm_strangers");
      ok(window.__r3Xss === undefined && JSON.stringify(T.S.state) === stateBefore && !seen.some(function (s) { return /\/api\/state/.test(s); }),
        "chat r3: nothing ran from untrusted text and S.state is untouched");
    } finally {
      window.confirm = keepConfirm;
      T.chat.close();
      T.chat.reset();
      T.chat.applyState({ enabled: false, identity: null, relays: [] });
      T.request = origReq;
      if (keepStatus) T.chat.applyState(keepStatus);
    }
  })();

  // ---- comps: leave a peer out of the summary rows (median, mean, high, low); a view choice, never a layout edit
  (function () {
    var stateBefore = JSON.stringify(T.S.state);
    var host = document.createElement("div");
    document.body.appendChild(host);
    try {
      var tv = T.table(host, { curated: true, data: [
        { name: "Subject", symbol: "SUBJ", pe: 50, _hl: true },
        { name: "Peer one", symbol: "P1", pe: 10 }, { name: "Peer two", symbol: "P2", pe: 20 }, { name: "Peer three", symbol: "P3", pe: 60 },
        { name: "Peer median", symbol: "", pe: 20, _pin: true, _stat: "median" }, { name: "Peer mean", symbol: "", pe: 30, _pin: true, _stat: "mean" },
        { name: "Peer high", symbol: "", pe: 60, _pin: true, _stat: "high" }, { name: "Peer low", symbol: "", pe: 10, _pin: true, _stat: "low" }] });
      var stat = function (k) { return tv.baseRows.filter(function (r) { return r._stat === k; })[0]; };
      var pes = function () { return ["median", "mean", "high", "low"].map(function (k) { return stat(k).pe; }).join(","); };
      var rowOf = function (txt) { return Array.prototype.filter.call(host.querySelectorAll("tbody tr"), function (tr) { return tr.textContent.indexOf(txt) >= 0; })[0]; };
      ok(pes() === "20,30,60,10" && host.querySelectorAll(".comp-excl-btn").length === 3 && !rowOf("Subject").querySelector(".comp-excl-btn") && !rowOf("Peer mean").querySelector(".comp-excl-btn"),
        "comps: one exclude toggle per peer (not the subject, not the summary rows); summary as sent");
      var b3 = rowOf("Peer three").querySelector(".comp-excl-btn");
      ok(b3.getAttribute("aria-pressed") === "false" && b3.parentNode === rowOf("Peer three").firstChild, "comps: the toggle sits at the start of the first cell, not pressed");
      var navigated = false; host.addEventListener("click", function () { navigated = true; });
      b3.click();
      ok(!navigated, "comps: the toggle never reaches the row or cell click (no navigation)");
      ok(pes() === "15,15,20,10" && stat("median").name === "Peer median (2/3)" && rowOf("Peer median (2/3)") && rowOf("Peer three").classList.contains("comp-excl")
        && rowOf("Peer three").querySelector(".comp-excl-btn").getAttribute("aria-pressed") === "true", "comps: excluding a peer recomputes median 15, mean 15, high 20, low 10 and says (2/3)");
      ok(/Peer median \(2\/3\)[^\r\n]*,15(,|$|\r)/m.test(tv.toCSV(",")) && /Peer high[^\r\n]*,20(,|$|\r)/m.test(tv.toCSV(",")), "comps: CSV writes the recomputed values");
      rowOf("Peer one").querySelector(".comp-excl-btn").click();
      rowOf("Peer two").querySelector(".comp-excl-btn").click();
      var cells = Array.prototype.map.call(rowOf("Peer median (0/3)").querySelectorAll("td"), function (td) { return td.textContent; }).join("|");
      ok(stat("median").pe === null && stat("mean").pe === null && stat("high").pe === null && stat("low").pe === null && !/NaN|Infinity/.test(host.textContent + tv.toCSV(","))
        && /–/.test(cells), "comps: with every peer out the summary cells are blank, never NaN");
      ["Peer one", "Peer two", "Peer three"].forEach(function (t) { rowOf(t).querySelector(".comp-excl-btn").click(); });
      ok(pes() === "20,30,60,10" && stat("median").name === "Peer median" && !host.querySelector("tr.comp-excl"), "comps: including the peers again restores the summary exactly");
      ok(JSON.stringify(T.S.state) === stateBefore, "comps: excluding peers never touches the saved state (no tab edit)");
      var old = T.table(document.createElement("div"), { curated: true, data: [{ name: "S", symbol: "S", pe: 9, _hl: true }, { name: "A", symbol: "A", pe: 4 }, { name: "B", symbol: "B", pe: 8 },
        { name: "Peer median", symbol: "", pe: 6, _pin: true }] });
      ok(old.el.querySelectorAll(".comp-excl-btn").length === 2, "comps: a Peer median row without _stat still gets the toggles");
      // 20% trimmed mean: peers 10, 12, 14, 16, 100 -> drop one at each end -> 14; leave the 100 out -> four values, none cut -> 13
      var trHost = document.createElement("div");
      var tr = T.table(trHost, { curated: true, data: [{ name: "S", symbol: "S", pe: 9, _hl: true }].concat([10, 12, 14, 16, 100].map(function (v, i) {
        return { name: "Q" + i, symbol: "Q" + i, pe: v }; }), [{ name: "Peer trimmed mean (20%)", symbol: "", pe: 14, _pin: true, _stat: "trimmed" }]) });
      var trRow = function () { return tr.baseRows.filter(function (r) { return r._stat === "trimmed"; })[0]; };
      Array.prototype.filter.call(trHost.querySelectorAll("tbody tr"), function (r) { return r.textContent.indexOf("Q4") >= 0; })[0].querySelector(".comp-excl-btn").click();
      ok(trRow().pe === 13, "comps: the trimmed-mean row is recomputed when a peer is left out (10, 12, 14, 16 -> 13)");

      // a filed name read in words ("_text"): on the screen and in the filter; the click, the export and the sort keep the filed one
      var nameHost = document.createElement("div"), clicked = [];
      var nameTable = T.table(nameHost, { curated: true, onAction: function (p, v) { clicked.push(p + "=" + v); return true; },
        colDefs: [{ field: "insider", headerName: "Insider", cellDataType: "text", renderFn: "cellOnClick", renderFnParams: { groupBy: { paramName: "insider", valueField: "cik" } } },
          { field: "firm", headerName: "Firm", cellDataType: "text" }, { field: "shares", headerName: "Shares", cellDataType: "number" }, { field: "cik", headerName: "CIK", cellDataType: "text", hide: true }],
        data: [{ insider: "Su Lisa T", firm: "STATE STREET CORP", shares: 0, cik: "7", _text: { insider: "Lisa T. Su", firm: "State Street Corp", shares: "none" } }, { insider: "Hu Jean", firm: "FMR LLC", shares: 5, cik: "8" }] });
      var nameCells = function () { return Array.prototype.map.call(nameHost.querySelectorAll("tbody td"), function (c) { return c.textContent; }).join("|"); };
      var filedCell = nameHost.querySelector("tbody td");
      ok(nameCells() === "Lisa T. Su|State Street Corp|none|Hu Jean|FMR LLC|5" && filedCell.title === "Filed as Su Lisa T", "table: a filed name reads in words, the filed one on hover (" + nameCells() + ")");
      filedCell.click();
      ok(clicked.join() === "insider=7" && /Su Lisa T,STATE STREET CORP,0/.test(nameTable.toCSV()), "table: the click and the export keep what was filed (" + clicked.join() + ")");
      nameTable.setFilter("state su lisa");
      var byFiled = nameCells();
      nameTable.setFilter("lisa t. su");
      ok(/^Lisa T\. Su\|/.test(byFiled) && nameCells() === byFiled && byFiled.indexOf("Hu Jean") < 0, "table: the filter finds a name written either way");
      var fundName = function (h) { return (T.rowUnits({ holder: h, percent_held: 0.01 })._text || {}).holder; };
      ok(fundName("VANGUARD INDEX FUNDS-Vanguard Growth Index Fund") === "Vanguard Growth Index Fund" && fundName("SELECT SECTOR SPDR TRT-State Street Technology Select Sector SPDR ETF") === "State Street Technology Select Sector SPDR ETF"
        && fundName("GROWTH FUND OF AMERICA-Growth Fund of America") === "Growth Fund of America" && fundName("CAUSEWAY INTERNATIONAL VALUE FUND") === "Causeway International Value Fund" && fundName("DFA EQUITY FUND") === "DFA Equity Fund" && !fundName("Invesco QQQ Trust, Series 1") && !fundName("Multi-Manager Growth Fund") && !T.rowUnits({ holder: "X TRUST-Y Z" })._text,
        "table: a fund reads without the trust it is part of");

      // UI polish: linkLabel ("EDGAR ↗"), tipField on numeric & null cells, and pin-first / pin-sub on multi-row pinned footers
      var uiHost = document.createElement("div");
      T.table(uiHost, {
        curated: true,
        colDefs: [
          { field: "name", headerName: "Name", cellDataType: "text" },
          { field: "ytw", headerName: "YTW", cellDataType: "number", suffix: "%", decimalPlaces: 2, tipField: "ytw_basis" },
          { field: "ytw_basis", headerName: "YTW basis", cellDataType: "text", hide: true },
          { field: "document_url", headerName: "Filing", cellDataType: "text", linkLabel: "EDGAR" }
        ],
        data: [
          { name: "Bond A", ytw: 4.25, ytw_basis: "to the 2027-01-15 call at 100", document_url: "https://www.sec.gov/Archives/edgar/data/1/0001-26-000001-index.htm" },
          { name: "Bond B", ytw: null, ytw_basis: "not computed: no call date", document_url: "https://www.sec.gov/Archives/edgar/data/1/0001-26-000002-index.htm" },
          { name: "Peer median", ytw: 4.25, _pin: true, _stat: "median" },
          { name: "Peer trimmed mean (20%)", ytw: 4.25, _pin: true, _stat: "trimmed" },
          { name: "Peer mean", ytw: 4.25, _pin: true, _stat: "mean" },
          { name: "Peer high", ytw: 4.25, _pin: true, _stat: "high" },
          { name: "Peer low", ytw: 4.25, _pin: true, _stat: "low" }
        ]
      });
      var uiRows = uiHost.querySelectorAll("tbody tr");
      var linkA = uiRows[0].querySelector("a"), tipCell0 = uiRows[0].querySelectorAll("td")[1], tipCell1 = uiRows[1].querySelectorAll("td")[1];
      ok(linkA && linkA.textContent === "EDGAR ↗", "table: linkLabel formats Filing URL link as EDGAR ↗");
      ok(tipCell0.classList.contains("has-tip") && /2027-01-15 call/.test(tipCell0.title)
        && tipCell1.classList.contains("has-tip") && /no call date/.test(tipCell1.title),
        "table: tipField attaches basis tooltips to both numeric and blank cells");
      ok(uiRows[2].classList.contains("pin-first") && !uiRows[2].classList.contains("pin-sub")
        && !uiRows[3].classList.contains("pin-first") && !uiRows[3].classList.contains("pin-sub")
        && uiRows[4].classList.contains("pin-sub") && uiRows[5].classList.contains("pin-sub") && uiRows[6].classList.contains("pin-sub"),
        "table: multi-row pinned comps rows mark first with pin-first and mean/high/low with pin-sub");
    } finally { host.remove(); }
  })();

  // ---- "My list": rows of the active watchlist only; and the calendar as .ics (what is shown)
  (function () {
    var stateBefore = JSON.stringify(T.S.state), last = null;
    var rows = [{ report_date: "2026-12-10", symbol: "AAPL", name: "Apple", eps_consensus: 1.5 }, { report_date: "2026-12-11", symbol: "MSFT", name: "Microsoft" },
      { report_date: "2026-12-12", symbol: "XOM", name: "Exxon" }, { report_date: "2026-12-13", symbol: "JPM", name: "JPMorgan" }];
    var tv = T.table(document.createElement("div"), { data: rows, onCount: function (t, m) { last = m; } });
    var dataRows = function () { return Array.prototype.filter.call(tv.el.querySelectorAll("tbody tr"), function (tr) { return !tr.classList.contains("wl-empty"); }).length; };
    ok(tv.hasSymbolCol() && !T.table(document.createElement("div"), { data: [{ date: "2026-01-01", value: 1 }] }).hasSymbolCol(), "My list: a table knows whether it has a symbol column");
    tv.setWatchlistFilter(["aapl", " Msft "]);
    ok(dataRows() === 2 && last.countText === "2 of 4 rows · My list" && last.partial && tv.filteredRows().length === 2, "My list: only the watchlist's symbols, case-insensitive, with the count");
    var ics = tv.toICS("Earnings");
    ok(/SUMMARY:AAPL Earnings/.test(ics) && /SUMMARY:MSFT Earnings/.test(ics) && !/XOM|JPM/.test(ics), "ics: the export holds only the rows shown (My list)");
    tv.setWatchlistFilter(["ZZZZ"]);
    ok(dataRows() === 0 && tv.el.querySelector("tr.wl-empty") && /No rows match your active watchlist/.test(tv.el.textContent), "My list: no match says so in the table");
    tv.setWatchlistFilter(null);
    ok(dataRows() === 4 && !tv.el.querySelector("tr.wl-empty") && last.countText === "4 rows" && !last.partial, "My list: off shows every row again");
    ok(tv.canExportICS() && !T.table(document.createElement("div"), { data: [{ symbol: "A", value: 1 }] }).canExportICS(), "ics: offered on calendars only");
    ok(JSON.stringify(T.S.state) === stateBefore, "My list: toggling never touches the saved state (no tab edit)");
  })();

  // ---- News watchlists filter the loaded stories, including exports, without saving card preferences.
  await (async function () {
    T.sec.learn("MSFT", "Microsoft Corporation");
    T.sec.learn("ONON", "On Holding AG");
    ok(!T.newsForList([{ title: "On the move" }], ["ONON"]).length, "news list: a two-letter company name never matches prose");
    var symbols = ["aapl", "MSFT", "RY.TO", "A", "NVDA"];
    var rows = [{ date: "2026-11-29", title: "$AAPL beats estimates" }, { date: "2026-12-01", headline: "microsoft raises its dividend" }, { title: "Oil slips" },
      { title: "A rally in small caps" }, { title: "Bank earnings", summary: "RY shares rise" },
      { title: "Instrument update", symbols: ["a"] }, { title: "MSFTX fund launch" }];
    var matched = T.newsForList(rows, symbols);
    ok(matched.length === 2 && matched.every(function (r, i) { return r === rows[[0, 5][i]]; }),
      "news list: a cashtag and a provider tag count; a name in another case, a Toronto ticker without its exchange, prose A and MSFTX do not");
    ok(!T.newsForList(rows, []).length && !T.newsForList([], symbols).length, "news list: empty feed or list");
    var tagged = [{ symbol: "nvda" }, { tickers: ["aaPL"] }, { symbol: "RY" }, { title: "aapl and $A" }, { title: "Microsoftish" }];
    var exact = T.newsForList(tagged, symbols);
    ok(exact.length === 3 && exact[0] === tagged[0] && exact[1] === tagged[1] && exact[2] === tagged[3], "news list: exact structured symbols, and a cashtag for a one-letter ticker");
    var classes = ["BRK.B rises", "BRK-B rises", "B", "BRK", "BRK.A rises", "BF-B gains", "BF falls", "SAP rallies", "SHEL rallies"];
    var hits = T.newsForList(classes.map(function (title) { return { title: title }; }), ["BRK.B", "BF.B", "SAP.DE", "SHEL.L"]);
    ok(hits.map(function (r) { return r.title; }).join("|") === "BRK.B rises|BRK-B rises|BF-B gains",
      "news list: share classes match with either separator; a foreign listing never takes the U.S. ticker of the same letters");
    function about(title, syms) { return T.newsForList([{ title: title }], syms).length === 1; }
    var words = ["Stocks to watch ON Monday", "WHAT'S ON THE FED'S MIND", "IT spending slows", "AI chip rules tighten", "artificial intelligence (AI) boom", "Ontario (ON) budget",
      "Core CPI rises 0.3%", "Target price raised at two banks", "Rayonier names a new CEO", "Telus rival T rises", "ALL ABOUT NVDA AND OPEN HOUSES"];
    T.sec.learn("CORZ", "Core Scientific, Inc."); T.sec.learn("TGT", "Target Corporation"); T.sec.learn("SAP.DE", "SAP SE"); T.sec.learn("IT", "Gartner, Inc.");
    T.sec.learn("NVDA", "NVIDIA Corporation"); T.sec.learn("NKE", "NIKE, Inc."); T.sec.learn("WM", "Waste Management, Inc."); T.sec.learn("QUBT", "Quantum Computing Inc."); T.sec.learn("FSLR", "First Solar, Inc."); T.sec.learn("TOST", "Toast, Inc.");
    T.sec.learn("BILL", "BILL Holdings, Inc."); T.sec.learn("WFC", "Wells Fargo & Company"); T.sec.learn("LLY", "Eli Lilly and Company");
    T.sec.learn("DOW", "Dow Inc.");
    ok(!about("Dow ends up 220 points", ["DOW"]) && !about("Bill Ackman buys stake", ["BILL"]) && about("Wells Fargo cuts 1,000 jobs", ["WFC"]) && about("Eli Lilly wins approval", ["LLY"]), "news: Bill is not BILL Holdings; Wells Fargo & Company is Wells Fargo");
    ok(about("Nvidia hits a record", ["NVDA"]) && about("NVIDIA HITS A RECORD", ["NVDA"]) && about("Nike cuts its outlook", ["NKE"]) && about("Waste Management raises its dividend", ["WM"]) && about("First Solar cuts its forecast", ["FSLR"]),
      "news list: a name the source writes in capitals is found as the press writes it");
    ok(["Cities rethink waste management", "Quantum computing slides", "Quantum Computing Stocks Slide", "Where to see the first solar eclipse", "Toast to the new year"].every(function (w) { return !about(w, ["WM", "QUBT", "FSLR", "TOST"]); }),
      "news list: a company named with ordinary words needs its capitals");
    ok(words.every(function (w) { return !about(w, ["ON", "IT", "AI", "CORZ", "TGT", "RY.TO", "T.TO", "OPEN"]); }), "news list: ordinary words are never a company");
    ok(about("$ON jumps on its outlook", ["ON"]) && about("Onsemi (NASDAQ: ON) guides lower", ["ON"]) && about("Lenders gain (TSX: RY)", ["RY.TO"]) && about("RY.TO ex-dividend", ["RY.TO"])
      && !about("$RY rises", ["RY.TO"]) && about("core scientific signs a lease", ["CORZ"]) && about("CORZ up 5%", ["CORZ"]) && about("SAP rallies", ["SAP.DE"]) && about("Gartner cuts its forecast", ["IT"]),
      "news list: a cashtag, an exchange, a four-letter ticker or the company's name is one");

    var saved = { cards: T.S.cards, all: T.lists.all, fetch: window.fetch, menu: T.menu, copy: T.copyText, download: T.download };
    var requests = 0, card, menu, copied, csv, prefs = [];
    // the switch, the filters and the chosen list are kept (cardview, wlsel); no symbol and no list name ever is
    function kept() { return JSON.stringify(Object.assign({}, T.S.state, { private: Object.assign({}, T.S.state.private, { wlsel: null }), _rev: 0 })); }
    function setPref(it, key, value) { prefs.push([key, value]); if (value === undefined) delete it[key]; else it[key] = value; }
    var before = kept(), picks = JSON.stringify(T.S.state.private.wlsel || null);
    var lists = [{ id: "core", name: "Core", symbols: symbols }, { id: "chips", name: "Chips", symbols: ["NVDA"] }];
    var feed = { results: rows, order: "rank", sources: [{ name: "Fixture" }], as_of: "2026-12-01" };
    var stage = T.el("div", { style: { position: "fixed", width: "640px", height: "420px", top: "0" } });
    function q(sel) { return card.node.querySelector(sel); }
    function shown() { return Array.from(card.node.querySelectorAll(".news-item:not([hidden]) .t"), function (e) { return e.textContent; }); }
    function checkExports() {
      csv = copied = null;
      q('button[title^="Export:"]').click();
      menu.find(function (x) { return x.label === "Copy headlines"; }).onClick();
      menu.find(function (x) { return x.label === "Download headlines (CSV)"; }).onClick();
      function titles(text, sep) {
        var lines = text.split("\r\n\r\n")[0].split("\r\n"), col = lines.shift().split(sep).indexOf("Title");
        return lines.map(function (line) { return line.split(sep)[col]; });
      }
      ok(JSON.stringify(titles(csv, ",")) === JSON.stringify(shown()) && JSON.stringify(titles(copied, "\t")) === JSON.stringify(shown()),
        "news list: CSV and clipboard have exactly the visible headlines in order");
      var tip = q(".as-of").title;
      ok(/Source: Fixture · Data as of 2026-12-01 · Fetched .*Z/.test(tip) && csv.includes(tip) && copied.includes(tip),
        "CSV and clipboard share the displayed answer's original provenance");
    }
    async function reload() { card.refresh(true); await new Promise(function (resolve) { setTimeout(resolve, 40); }); }
    try {
      document.body.appendChild(stage);
      T.lists.all = function () { return lists; };
      window.fetch = function (url, opts) {
        if (String(url).indexOf("/__news_list_test") < 0) return saved.fetch(url, opts);
        requests++;
        return Promise.resolve(new Response(JSON.stringify(feed), { headers: { "Content-Type": "application/json" } }));
      };
      T.menu = function (_, items) { menu = items; };
      T.copyText = function (s) { copied = s; };
      T.download = function (_, s) { csv = s; };
      card = T.widget({
        item: { uid: "news-test", params: {} }, backend: { id: "x", url: "" }, scroller: stage,
        def: { widgetId: "news_test", type: "newsfeed", name: "News", endpoint: "/__news_list_test", params: [], data: { dataKey: "results" } },
        setPref: setPref, groupOf: function () {}, overrides: function () { return {}; }, onChange: function () { throw new Error("a news filter edited the layout"); }
      });
      T.S.cards = [card];
      card.node.style.cssText = "width:640px;height:420px";
      stage.appendChild(card.node);
      await reload();
      var toggle = q(".wl-filter-btn"), select = q(".news-wl-select");
      ok(toggle && toggle.getAttribute("aria-pressed") === "false" && select.selectedOptions[0].textContent === "Core" && shown().length === 7,
        "news list: named chooser and all headlines initially");
      toggle.click();
      ok(toggle.classList.contains("on") && toggle.getAttribute("aria-pressed") === "true" && q(".news-wl-count").textContent === "2/7 stories" && shown().length === 2,
        "news list: toggle shows matched and total stories");
      ok(Array.from(card.node.querySelectorAll(".news-match:not([hidden])"), function (b) { return b.textContent + ":" + /provider tag/.test(b.title); }).join() === "AAPL:false,A:true",
        "news list: each story names the listed symbols it is about, and whether the provider tagged them");
      checkExports();
      select.value = "chips"; select.dispatchEvent(new Event("change"));
      ok(q(".news-item.news-wl-empty") && !shown().length && q(".news-wl-count").textContent === "0/7 stories" && requests === 1,
        "news list: switching to Chips shows an empty filter without a request");
      checkExports();
      feed.results = rows.concat({ title: "NVDA report" }); feed.order = "time";
      card.redrawParams();
      await reload();
      ok(q(".news-wl-select").value === "chips" && q(".wl-filter-btn.on") && shown().join() === "NVDA report" && !q(".news-wl-empty"),
        "news list: refresh reapplies the selected list to new data");
      checkExports();
      feed.results.forEach(function (r) { if (r.headline) r.headline = r.headline.replace("microsoft", "Microsoft"); });
      await reload();
      lists[1].symbols = ["MSFT"]; lists[1].name = "Software";
      lists.push({ id: "banks", name: "Banks", symbols: ["RY.TO"] });
      T.lists.changed();
      ok(shown().join() === rows[1].headline && q(".news-wl-select").options.length === 3 && q(".news-wl-select").selectedOptions[0].textContent === "Software",
        "news list: symbol edits, renames and new lists update in place");
      checkExports();
      lists.splice(1, 1); T.lists.changed();
      ok(q(".news-wl-select").value === "core" && shown().length === 4, "news list: deleting the chosen list falls back to the first");
      q(".wl-filter-btn").click();
      ok(!q(".wl-filter-btn.on") && !q(".news-wl-count").textContent && shown().length === 8 && shown()[0] === rows[1].headline,
        "news list: off restores all stories in the refreshed feed's chronological order");
      checkExports();
      await new Promise(function (resolve) { setTimeout(resolve, 0); });
      ok(requests === 3, "news list: only explicit refreshes request data");
      q(".wl-filter-btn").click();
      feed.results = []; feed.empty = "Provider returned no stories";
      await reload();
      ok(!q(".news-wl-empty") && q(".msg").textContent === feed.empty, "news list: provider empty message survives an active filter");
      ok(q(".wl-filter-btn.on") && q(".news-wl-select").options.length === 2 && !q(".news-wl-count").textContent, "news list: an empty feed keeps the switch and the list chooser");
      ok(kept() === before && prefs.length && prefs.every(function (p) { return p[0] === "news" && (p[1] === undefined || JSON.stringify(p[1]) === '{"list":true}'); }),
        "news list: the card remembers that the list is on, never its symbols or name");
      card.destroy(); card.node.remove();

      // ---- the terminal's own news asks this computer for the list, by POST, and drops a late answer about another list
      var sent = [], held = [], hold = false, asked = [];
      var plain = { results: [{ title: "Fed holds rates", date: "2026-12-01", source: "Reuters", author: "Reuters", event_type: "Policy", stage: "reported", sources_n: 1 }],
        order: "rank", subject: "the market", as_of: "2026-12-01", sources: [{ name: "Fixture" }] };
      function listAnswer(symbols) {
        var one = symbols.split(",")[0];
        return { results: [
          { title: one + " to report results", date: "2026-12-02", source: "CNBC +2", author: "CNBC +2", excerpt: "Also: NY Post, Fox Business", sources_n: 3, event_type: "Results", stage: "preview",
            matched_symbols: symbols.split(",").slice(0, 6), match_kind: "name", url: "https://x.test/1" },
          { title: "Filing", date: "2026-12-01", source: "SEC", author: "SEC", tag: "Official", sources_n: 1, event_type: "", stage: "reported", matched_symbols: [one], match_kind: "exact" }],
          order: "rank", subject: "My list", as_of: "2026-12-02", sources: [{ name: "Fixture" }], partial: true, status: "ok", window_hours: 48,
          coverage: { symbols: 30, followed: 23, own_feeds: 8, waiting: 15, with_news: 2, over_limit: 5, without_news_source: ["^GSPC"] } };
      }
      window.fetch = function (url, opts) {
        url = String(url);
        if (!/\/x\/news|list-view/.test(url)) return saved.fetch(url, opts);
        if (/list-view\/moves$/.test(url)) {
          asked.push(JSON.parse(opts.body).symbols);
          return Promise.resolve(new Response(JSON.stringify({ results: [{ symbol: "AAPL", chg_pct: 0.0213, chg_bp: null, since: null, as_of: "2026-12-02" }] }), { headers: { "Content-Type": "application/json" } }));
        }
        sent.push({ url: url, method: (opts && opts.method) || "GET", body: opts && opts.body ? JSON.parse(opts.body) : null });
        function answer() { return new Response(JSON.stringify(opts && opts.body ? listAnswer(JSON.parse(opts.body).symbols) : plain), { headers: { "Content-Type": "application/json" } }); }
        // held answers ignore the abort: the card itself must refuse them
        return hold ? new Promise(function (resolve) { held.push(function () { resolve(answer()); }); }) : Promise.resolve(answer());
      };
      function settle() { return new Promise(function (resolve) { setTimeout(resolve, 40); }); }
      lists.splice(0, lists.length, { id: "core", name: "Secret plan", symbols: ["AAPL", "MSFT", "NVDA", "RY.TO", "ON", "IT"] }, { id: "chips", name: "Chips", symbols: ["NVDA"] }, { id: "none", name: "Empty", symbols: [] });
      function param(name, value) { return { paramName: name, value: value, type: "text" }; }
      card = T.widget({
        item: { uid: "news-list-test", params: { mode: "top", feeds: "wires", hours: 72 } }, backend: { id: "x", url: "" }, scroller: stage,
        def: { widgetId: "x_news", type: "newsfeed", name: "News", endpoint: "/x/news", params: [param("symbol", "TSLA"), param("mode", "top"), param("feeds", "all"), param("hours", "")], data: { dataKey: "results" } },
        setPref: setPref, groupOf: function () {}, overrides: function () { return {}; }, onChange: function () { throw new Error("a news filter edited the layout"); }
      });
      T.S.cards = [card]; card.node.style.cssText = "width:640px;height:420px"; stage.appendChild(card.node);
      T.clearAllCaches();
      ok(q(".wl-filter-btn") && q(".news-wl-select").options.length === 3, "my list news: the switch is there before the first answer");
      await reload();
      ok(sent.length === 1 && sent[0].method === "GET" && shown().join() === "Fed holds rates" && q(".news-event").textContent === "Policy" && !q(".news-n"), "my list news: off, the card shows its own subject with a clean event badge");
      q(".wl-filter-btn").click(); await settle();
      ok(sent.length === 2 && sent[1].method === "POST" && sent[1].url === "/api/list-view/news"
        && JSON.stringify(sent[1].body) === JSON.stringify({ symbols: "AAPL,MSFT,NVDA,RY.TO,ON,IT", mode: "top", feeds: "all", hours: "72" }),
        "my list news: on, one POST with the symbols, the view and the window, never the list's name");
      ok(shown().join() === "AAPL to report results,Filing" && q(".news-event").textContent === "Results preview" && q(".news-n").textContent === "3 sources" && !/CNBC \+2/.test(q(".news-item .m").textContent),
        "my list news: a preview says so, and the publishers are counted once");
      var pills = Array.from(card.node.querySelectorAll(".news-item:first-child .news-match"), function (b) { return b.textContent; });
      ok(pills.join() === "AAPL,MSFT,NVDA,RY.TO" && q(".news-more").textContent === "+2" && q(".news-more").title === "ON, IT", "my list news: four symbols a story, the others counted and named on hover");
      ok(q(".news-wl-count").textContent === "2 stories · 2/30 symbols" && /first 25 of 30/.test(q(".news-cover").textContent) && /15 companies' own feeds/.test(q(".news-cover").textContent) && /\^GSPC/.test(q(".news-cover").textContent),
        "my list news: what the answer leaves out is said");
      ok(asked.length === 1 && /AAPL/.test(asked[0]) && q(".news-item .news-mv").textContent === "+2.1%" && q(".news-strip .news-co").textContent.indexOf("AAPL+2.1%2") === 0,
        "my list news: one request for the moves; each company shows its move and its number of stories, the largest move first");
      ok(!/TSLA|Secret/.test(q(".w-title").textContent), "my list news: the title names neither the dashboard's symbol nor the list");
      checkListExport();
      hold = true;
      var chooser = q(".news-wl-select"); chooser.value = "chips"; chooser.dispatchEvent(new Event("change")); await settle();
      ok(!shown().length && sent.length === 3 && sent[2].body.symbols === "NVDA", "my list news: another list clears the card and asks at once");
      chooser.value = "core"; chooser.dispatchEvent(new Event("change")); await settle();
      held[1](); await settle();
      held[0](); await settle();
      ok(shown()[0] === "AAPL to report results", "my list news: a late answer about the previous list is dropped");
      held.length = 0; card.refresh(true); await settle(); q(".wl-filter-btn").click(); hold = false; await settle();
      held[0](); await settle();
      ok(shown().join() === "Fed holds rates" && !q(".wl-filter-btn.on") && !q(".news-cover") && !q(".news-wl-count").textContent && !q(".news-match"), "my list news: off again, a late list answer never replaces the subject's news");
      q(".wl-filter-btn").click(); await settle();
      var n = sent.length;
      lists[0].name = "Renamed"; T.lists.changed(); await settle();
      ok(sent.length === n && q(".news-wl-select").selectedOptions[0].textContent === "Renamed", "my list news: a new name asks for nothing");
      lists[0].symbols = ["MSFT"]; T.lists.changed(); await settle();
      ok(sent.length === n + 1 && sent[n].body.symbols === "MSFT" && shown()[0] === "MSFT to report results", "my list news: an edited list is asked again");
      chooser.value = "none"; chooser.dispatchEvent(new Event("change")); await settle();
      ok(sent.length === n + 1 && /no symbols yet/.test(q(".msg").textContent) && q(".news-wl-select").value === "none", "my list news: an empty list says so without a request");
      window.fetch = function (url, opts) { return /list-view/.test(String(url)) ? Promise.resolve(new Response(JSON.stringify({ detail: "bad", user_message: true }), { status: 400 })) : saved.fetch(url, opts); };
      chooser.value = "chips"; chooser.dispatchEvent(new Event("change")); await settle();
      ok(q(".msg") && q(".wl-filter-btn.on") && !q(".wl-filter-btn").disabled && q(".news-wl-select").options.length === 3, "my list news: a failed answer keeps the switch and the chooser");
      ok(!Array.from(T._dataCache.keys()).some(function (k) { return /list-view|MSFT/.test(k); }), "my list news: list answers stay out of the page's memory cache");
      ok(kept() === before && !/MSFT|NVDA|Secret|Renamed/.test(JSON.stringify(prefs)), "my list news: only the switch is saved");
      function checkListExport() {
        copied = null; q('button[title^="Export:"]').click();
        menu.find(function (x) { return x.label === "Copy headlines"; }).onClick();
        ok(/AAPL to report results/.test(copied) && /Filing/.test(copied) && !/Secret|TSLA/.test(copied), "my list news: exports hold the stories, not the list's name");
      }
      card.destroy(); card.node.remove();

      // ---- filters, themes, sources and where a story leads
      var ago = function (min) { return new Date(Date.now() - min * 60000).toISOString().replace(/\.\d+Z$/, "Z"); };
      var stories = [
        { title: "Oil jumps as OPEC <img src=x onerror=alert(1)> cuts", url: "https://a.test/1", date: ago(34), first_seen: ago(34), kind: "press", themes: ["energy"], section: "energy", sources_n: 2, source: "Reuters +1", author: "Reuters +1",
          publishers: [{ name: "Reuters", title: "Oil jumps", url: "https://a.test/1", date: ago(34) }, { name: "Blog", title: "Oil <b>up</b>", url: "javascript:alert(1)", date: ago(20) }],
          companies: [{ symbol: "XOM", name: "ExxonMobil" }, { symbol: "BP", name: "BP" }], summary: "A short summary the source gives.", time_known: true },
        { title: "Turmoil in bonds as Fed raises rates", url: "javascript:alert(2)", date: ago(200), first_seen: ago(200), kind: "press", themes: ["rates"], section: "rates", sources_n: 1, source: "Bloomberg", publishers: [], companies: [] },
        { title: "Minutes of the meeting", url: "https://a.test/3", date: "2026-12-21T23:00:00Z", first_seen: "2026-12-21T23:00:00Z", day: "2026-12-22", time_known: false, kind: "official", tag: "Official", themes: ["rates"], section: "rates", sources_n: 1, source: "SNB", publishers: [], companies: [] },
        { title: "XOM · Results · 8-K", url: "https://www.sec.gov/i", document: "https://www.sec.gov/Archives/d.htm", date: ago(60 * 30), first_seen: ago(60 * 30), kind: "filing", themes: [], section: "companies", sources_n: 1, source: "SEC EDGAR (8-K)", publishers: [],
          companies: [{ symbol: "XOM", name: "ExxonMobil" }] }];
      var wide = { results: stories, order: "theme", subject: "The market", as_of: "2026-12-23", sources: [{ name: "Fixture" }],
        sections: [{ key: "markets", name: "Stocks & markets", watch: [] }, { key: "companies", name: "Companies & deals", watch: [] }, { key: "rates", name: "Rates", watch: [{ symbol: "^TNX", name: "U.S. 10Y" }] }, { key: "energy", name: "Energy", watch: [] }] };
      var item = { uid: "news-theme-test", params: {} }, urls = [], jumps = [], places = null, jump = T.jumpTo;
      T.jumpTo = function (l) { jumps.push(l); };
      window.fetch = function (url, opts) {
        url = String(url);
        if (/list-view\/moves$/.test(url)) return Promise.resolve(new Response(JSON.stringify({ results: [{ symbol: "^TNX", chg_bp: 1.4, chg_pct: null, as_of: "2026-12-23" }] }), { headers: { "Content-Type": "application/json" } }));
        if (!/\/x\/news|list-view\/news/.test(url)) return saved.fetch(url, opts);
        urls.push(url);
        return Promise.resolve(new Response(JSON.stringify(wide), { headers: { "Content-Type": "application/json" } }));
      };
      localStorage.setItem("terminal.news.seen", JSON.stringify({ last: Date.now() - 100 * 60000, before: 0 }));
      function make() {
        if (card) { card.destroy(); card.node.remove(); }
        T.clearAllCaches();
        card = T.widget({ item: item, backend: { id: "x", url: "" }, scroller: stage, setPref: setPref, initialPlace: places,
          def: { widgetId: "x_news", type: "newsfeed", name: "News", endpoint: "/x/news", params: [param("symbol", ""), param("mode", "themes"), param("hours", ""), param("day", "")], data: { dataKey: "results" } },
          groupOf: function () {}, overrides: function () { return {}; }, onChange: function () { throw new Error("a news filter edited the layout"); } });
        T.S.cards = [card]; card.node.style.cssText = "width:1100px;height:420px"; stage.appendChild(card.node);
        return reload();
      }
      function shownIn(name) { var h = Array.from(card.node.querySelectorAll(".news-sec")).find(function (x) { return x.querySelector("h4").textContent === name; }); return h ? h.querySelectorAll(".news-item").length : 0; }
      await make();
      ok(shown().length === 4 && shownIn("Rates") === 2 && shownIn("Energy") === 1 && !shownIn("Stocks & markets") && !card.node.querySelector("img"), "news: stories stand under their theme; markup in a headline is text; an empty theme is not drawn");
      ok(q(".news-watch .news-mv").textContent === "+1.4 bp" && /Since the previous close/.test(q(".news-watch .news-mv").title), "news: a yield moves in basis points");
      var first = Array.from(card.node.querySelectorAll(".news-item")).find(function (n) { return /Oil jumps/.test(n.textContent); });
      ok(first.querySelector(".t").href === "https://a.test/1" && first.querySelector(".t").rel === "noopener noreferrer" && first.querySelector(".news-age").textContent === "34 min" && /\bET$/.test(first.querySelector(".news-age").title), "news: the title opens the article; age, and the time on hover");
      var bad = Array.from(card.node.querySelectorAll(".news-item")).find(function (n) { return /Turmoil/.test(n.textContent); });
      ok(!bad.querySelector("a") && !/javascript:/.test(card.node.innerHTML), "news: a link that is not http(s) is no link");
      var dated = Array.from(card.node.querySelectorAll(".news-item")).find(function (n) { return /Minutes/.test(n.textContent); });
      ok(dated.querySelector(".news-age").textContent === "12-22" && /no time/.test(dated.querySelector(".news-age").title), "news: a story without a time shows its date and says so");
      first.querySelector(".news-n").click();
      var pubs = first.querySelectorAll(".news-pubs > div");
      ok(pubs.length === 2 && pubs[0].querySelector("a").href === "https://a.test/1" && !pubs[1].querySelector("a") && pubs[1].textContent.indexOf("Oil up") >= 0 && /A short summary/.test(first.textContent), "news: a repeated story opens to its sources and the source's summary");
      first.querySelector(".news-co").click();
      ok(menu.filter(Boolean).map(function (x) { return x.label; }).join("|").indexOf("Price and news that day|Filings|Open XOM") === 0 && first.querySelectorAll(".news-co").length === 2, "news: each company named leads on");
      menu[0].onClick();
      ok(jumps[0].dash === "d:news" && jumps[0].value === "XOM" && card.liveParams().day === "XOM@" + stories[0].first_seen, "news: to its price and news on the day of the story");
      card.setParamValue("day", ""); await settle();

      // new since the last visit, a hundred minutes ago
      ok(q(".news-new").textContent === "1 new" && card.node.querySelectorAll(".is-new").length === 1, "news: what came since the last visit is counted and marked");
      q(".news-new").click();
      ok(shown().length === 1 && /new only — 1 of 4 stories shown/.test(q(".news-hid").textContent), "news: and can be read alone");
      q(".news-new").click();

      // filters: kept, and never silent
      var n0 = urls.length;
      q(".news-filter").click();
      var form = document.querySelector(".news-form"), word = form.querySelectorAll("input[type=text]");
      word[0].value = "oil"; word[0].dispatchEvent(new Event("input")); await new Promise(function (resolve) { setTimeout(resolve, 300); });
      ok(shown().length === 1 && /Filtered: with oil — 1 of 4/.test(q(".news-hid").textContent) && q(".news-filter.on"), "news: whole words only (oil, not turmoil), and the card says what it hides");
      T.closePop();
      await make();
      ok(shown().length === 1 && /with oil/.test(q(".news-hid").textContent) && JSON.stringify(item.news) === '{"words":"oil"}', "news: a filter survives a reload");
      q(".news-hid .btn").click();
      ok(shown().length === 4 && !q(".news-hid") && item.news === undefined && urls.length === n0 + 1, "news: clearing it needs no new request and leaves nothing behind");
      item.news = { types: ["filing"], themes: ["nonsense", 4], age: "9999", company: "<b>", list: "yes" };
      await make();
      ok(shown().join() === "XOM · Results · 8-K" && /Company filings/.test(q(".news-hid").textContent), "news: a saved filter is read as data; what is not a choice is ignored");
      q(".news-open").click();
      Array.from(card.node.querySelectorAll(".news-acts button")).find(function (b) { return /Read the filing/.test(b.textContent); }).click();
      ok(jumps[jumps.length - 1].param === "url" && jumps[jumps.length - 1].value === stories[3].document, "news: a filing opens in the terminal's reader");
      places = card.place(); delete item.news;
      await make();
      ok(card.node.querySelectorAll(".news-more-box").length === 1 && places.news.open.length === 1, "news: back again, the story that was open is open");
      places = null; item.news = { age: "12" };
      await make();
      ok(/hours=12/.test(urls[urls.length - 1]) && shown().length === 2, "news: an age also asks for that many hours; an undated or older story is not in it");
      delete item.news;
      wide = { results: [], empty: "No news or filing found for X between these two closes.", as_of_na: "none", sources: [{ name: "Fixture" }], day: { symbol: "XOM", day: "2026-12-21", chg_pct: 0.05, since: null, city: "New York" } };
      await make();
      ok(/No news or filing found/.test(q(".msg").textContent) && /XOM \+5\.0% that day/.test(q(".news-day").textContent) && /not a cause/.test(q(".news-day").textContent), "news: an empty day says so and keeps the way back");

      // a card that opens on the reader's list (the News page): switched off, it stays off
      wide = { results: stories, order: "rank", sources: [{ name: "Fixture" }] };
      item._vbase = { news: { list: true } }; item.news = { list: true };
      await make();
      ok(/· my list$/.test(q(".w-title, .title").textContent.trim()) && q(".wl-filter-btn").getAttribute("aria-pressed") === "true", "news: a card can open on the reader's own list, and its title says so");
      q(".wl-filter-btn").click(); await settle();
      ok(JSON.stringify(item.news) === "{}" && !/my list/.test(q(".w-title, .title").textContent), "news: switched off, the choice is kept as one");
      delete item._vbase; delete item.news;

      // every theme shows three stories; what room is left goes round
      var many = [];
      ["markets", "companies", "rates", "energy"].forEach(function (s) { for (var i = 0; i < 9; i++) many.push({ title: s + " story " + i, url: "https://a.test/" + s + i, date: ago(5), kind: "press", section: s, themes: [], publishers: [], companies: [] }); });
      wide = { results: many, order: "theme", sources: [{ name: "Fixture" }], sections: ["markets", "companies", "rates", "energy"].map(function (s) { return { key: s, name: s, watch: [] }; }) };
      await make();
      for (var wait = 0; wait < 40 && (q(".news").scrollHeight > q(".news").clientHeight || wait < 2); wait++) await new Promise(function (resolve) { setTimeout(resolve, 50); });      // the footer takes its place a moment later
      var list = q(".news"), per = Array.from(card.node.querySelectorAll(".news-sec")).map(function (s) { return Array.from(s.querySelectorAll(".news-item")).filter(function (x) { return x.offsetParent; }).length; });
      ok(per.every(function (n) { return n >= 3 && n < 9; }) && Math.max.apply(null, per) > 3 && list.scrollHeight <= list.clientHeight, "news: the themes fill the card and no more (" + per + "; " + list.scrollHeight + " of " + list.clientHeight + ")");
      ok(new RegExp("^" + (9 - per[0]) + " more on markets$").test(q(".news-rest").textContent), "news: and each says how many are left");
      q(".news-rest").click();
      ok(Array.from(card.node.querySelector(".news-sec").querySelectorAll(".news-item")).filter(function (x) { return x.offsetParent; }).length === 9 && q(".news-rest").textContent === "Fewer", "news: one click shows them");

      // one day's stories: a saved age does not empty it, and a story dated without a time is not said to come before the close
      item.news = { age: "24" };
      wide = { results: [{ title: "After hours", url: "https://a.test/9", date: "2026-11-02T08:00:00Z", day: "2026-11-02", time_known: false, undated: true, kind: "press", publishers: [], companies: [] },
        { title: "At noon", url: "https://a.test/8", date: "2026-11-02T17:00:00Z", time_known: true, kind: "press", publishers: [], companies: [] }], order: "rank", sources: [{ name: "Fixture" }],
        day: { symbol: "XOM", day: "2026-11-02", chg_pct: -0.018, since: null, city: "New York" } };
      await make();
      ok(shown().join() === "At noon,After hours" && !q(".news-hid") && /without a time/.test(q(".news-undated").textContent) && q(".news-undated").nextSibling.textContent.indexOf("After hours") >= 0, "news: a day's stories with no time stand apart, whatever age is saved");

      // D-S3: tiny moves (< 0.05%) display neutral 0.0% without minus sign or red/green color
      wide = { results: [{ title: "Quiet day", url: "https://a.test/10", date: "2026-11-02T17:00:00Z", time_known: true, kind: "press", publishers: [], companies: [] }], order: "rank", sources: [{ name: "Fixture" }],
        day: { symbol: "XOM", day: "2026-11-02", chg_pct: -0.0002, since: null, city: "New York" } };
      await make();
      var mvSpan = q(".news-day span");
      ok(mvSpan && mvSpan.textContent.indexOf("XOM 0.0%") >= 0 && mvSpan.textContent.indexOf("-0.0%") < 0 && !mvSpan.classList.contains("down") && !mvSpan.classList.contains("up"), "news: dayLine renders tiny moves as neutral 0.0%");

      // D-S1 & D-S2: nested Source dropdown inside News Filter popover stays attached and card scrolling does not close Filter
      wide = { results: Array.from({ length: 30 }, function (_, i) {
        return { title: "Story " + i, url: "https://a.test/s" + i, date: ago(i + 1), kind: "press", themes: ["macro"], publishers: [{ name: i % 2 ? "Reuters" : "Bloomberg", url: "https://a.test/s" + i, title: "Story " + i, date: ago(i + 1) }], companies: [] };
      }), order: "rank", sources: [{ name: "Fixture" }] };
      await make();
      q(".news").scrollTop = 120;
      q(".news-filter").click();
      var nf = document.querySelector(".news-form");
      ok(!!nf, "news: Filter popover opens");
      q(".news").dispatchEvent(new Event("scroll"));
      ok(document.querySelector(".news-form") === nf, "news: card body scroll does not close Filter popover");
      var srcBtn = nf.querySelector(".dd-btn");
      ok(!!srcBtn, "news: Source dropdown button present in Filter popover");
      srcBtn.click();
      ok(document.querySelector(".news-form") === nf && document.querySelectorAll("#pop-root .pop").length === 2, "news: opening Source dropdown keeps parent Filter popover open");
      T.closePop(document.createElement("div"));
      ok(document.querySelectorAll("#pop-root .pop").length === 2, "controls: T.closePop(unknownNode) leaves unrelated popovers open");
      T.closePop();

      // Modal Escape with and without a popover inside it (no openPop ReferenceError; Escape closes popover first, then modal)
      var modalClosed = 0;
      var m1 = T.modal(T.el("div", { class: "modal-box" }, "Standalone"), function () { modalClosed++; });
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      ok(modalClosed === 1 && !m1.el.isConnected, "controls: Escape closes a standalone T.modal cleanly");
      var m2Closed = 0;
      var m2Btn = T.el("button", { type: "button" }, "Open");
      var m2 = T.modal(T.el("div", { class: "modal-box" }, m2Btn), function () { m2Closed++; });
      var popBox = T.el("div", {}, "Menu");
      T.popover(m2Btn, popBox);
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      ok(m2Closed === 0 && m2.el.isConnected && document.querySelectorAll("#pop-root .pop").length === 0, "controls: Escape inside a modal with a popover closes only the popover");
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      ok(m2Closed === 1 && !m2.el.isConnected, "controls: a second Escape then closes the modal");

      delete item.news;
      T.jumpTo = jump; localStorage.removeItem("terminal.news.seen");
    } finally {
      if (card) card.destroy();
      if (jump) T.jumpTo = jump;
      T.closePop(); if (JSON.parse(picks)) T.S.state.private.wlsel = JSON.parse(picks); else delete T.S.state.private.wlsel;
      stage.remove(); T.S.cards = saved.cards; T.lists.all = saved.all; window.fetch = saved.fetch;
      await T.writer.flush();
      T.menu = saved.menu; T.copyText = saved.copy; T.download = saved.download;
    }
  })();

  // Boot links exercise the same Go-To path as the command bar. Use inert cards with unrelated positional ids.
  await (async function () {
    var S = T.S, company = "d:eq-company", markets = "d:markets", fg = "x_fundamental_chart", sc = "x_market_scatter";
    var saved = { state: S.state, generated: S.generated, stateBroken: S.stateBroken, lastSeen: S.lastSeen };
    var dash = S.cur && S.cur.id, tab = S.tabId, last = localStorage.getItem("terminal.last");
    var remember = T.sec.remember, toast = T.toast, save = T.saveState, recent = [], message, saves = 0;
    function fixture(id, tid, wid) {
      function item(uid, widgetId, y) {
        return { uid: uid, backend: "fixture", widgetId: widgetId, params: {}, groups: [], x: 0, y: y, w: 20, h: 10 };
      }
      return { id: id, name: id, section: "markets", groups: id === company ? [
        { name: "Symbol", paramName: "symbol", value: "AAPL" },
        { name: "Report", paramName: "report", resetWith: "Symbol", value: null }
      ] : [], tabs: [{ id: "home", name: "Home", items: [] },
        { id: tid, name: tid, items: [item("first", "other", 0), item("second", wid, 10)] }] };
    }
    function snapshot() {
      return JSON.stringify([S.state, S.lastSeen, localStorage.getItem("terminal.last"), recent, saves, S.generated]);
    }
    function route(search, id, tid, wid, ticker) {
      var entry = T.parseGotoSearch(search), count = recent.length;
      ok(entry && entry.dash === id && entry.tab === tid && entry.widgetId === wid && entry.remember === ticker, "parse " + search);
      T.openInitialView(search);
      ok(S.cur.id === id && S.tabId === tid && (!ticker || S.cur.groups[0].value === ticker) &&
        recent.length === count + (ticker ? 1 : 0) && (!ticker || recent[count] === ticker), "navigate " + search);
      var focus = S.cards.filter(function (c) { return c.node.classList.contains("flash"); });
      ok(wid ? focus.length === 1 && focus[0].item.widgetId === wid : !focus.length, "focus only the declared card " + search);
    }
    try {
      S.stateBroken = true;
      S.generated = [fixture(company, "financials", fg), fixture(markets, "equities", sc)];
      S.state = { v: 4, dashboards: {}, groups: { "d:eq-company": { Symbol: "AAPL", Report: "prior" } }, last: { id: markets, tab: "home" } };
      T.sec.remember = function (s) { recent.push(s); };
      T.toast = function (s) { message = s; };
      T.saveState = function () { saves++; };
      var priorPreview = snapshot();
      T.previewInitial("?goto=NVDA%20FG");
      ok(S.cur.id === company && S.cur.groups[0].value === "NVDA" && snapshot() === priorPreview &&
        JSON.parse(T.serializeState()).groups[company].Symbol === "AAPL", "link preview is absent from later serialization and Recents");
      S.cur = null;
      route("?goto=NVDA%20FG", company, "financials", fg, "NVDA");
      ok(S.state.groups[company].Report === null, "FG resets dependent groups when changing ticker");
      route("?goto=SAP.DE%20FG", company, "financials", fg, "SAP.DE");
      route("?goto=MSC", markets, "equities", sc);
      route("?goto=NVDA%20FA", company, "financials", undefined, "NVDA");
      route("?goto=HMAP", markets, "equities");
      S.lastSeen = S.state.last;
      ["https://evil.example", "%3Cscript%3E", "MSC%0A", "%00MSC", "MSC&goto=HMAP", "MSC&%67oto=MSC",
        "MSC" + "%20".repeat(46), "UNKNOWN", "", "...%20FG", "A..B%20FA", "NVDA%20FG%20extra"].forEach(function (value) {
        var search = "?goto=" + value, before = snapshot();
        S.cur = null;
        T.openInitialView(search);
        ok(!T.parseGotoSearch(search) && S.cur.id === markets && S.tabId === "home" && before === snapshot(),
          "invalid goto restores default without changing groups, history or layout: " + search);
      });
      ["SAP.DE%20FG", "MSC"].forEach(function (value, i) {
        var d = S.generated[i], tid = d.tabs[1].id, ov = {};
        ov[tid] = { hidden: ["second"] };
        S.state.dashboards[d.id] = { id: d.id, mode: "overrides", overrides: ov };
        var before = snapshot();
        message = ""; S.cur = null;
        T.openInitialView("?goto=" + value);
        ok(/hidden/.test(message) && before === snapshot() && S.cur && S.tabId === "home" &&
          T.mergeDashboard(d, S.state.dashboards[d.id]).tabs[1].items.length === 1, "hidden card stays hidden, no edits: " + value);
      });
    } finally {
      // Drain the dependent group's debounced save while state writes are still disabled.
      await new Promise(function (resolve) { setTimeout(resolve, 750); });
      T.sec.remember = remember; T.toast = toast; T.saveState = save;
      Object.assign(S, saved);
      if (dash) T.openDashboard(dash, tab);
      S.lastSeen = saved.lastSeen;
      if (last == null) localStorage.removeItem("terminal.last"); else localStorage.setItem("terminal.last", last);
    }
  })();

  // Research charts: test the real controls, preference boundary and portable layout format together.
  await (async function () {
    var saved = T.requestJSON, filing = "https://www.sec.gov/Archives/edgar/data/19617/000001961726000500/";
    async function press(answer) {
      T.requestJSON = async function () { if (answer instanceof Error) throw answer; return answer; };
      var host = document.createElement("div");
      host.appendChild(T.research.exhibit({ exhibit: "Find exhibit 99", primary_url: filing + "main.htm" }));
      host.firstChild.click();
      await new Promise(function (r) { setTimeout(r, 0); });
      return host.firstChild;
    }
    try {
      var deck = await press({ url: filing + "deck.htm", type: "EX-99" });
      ok(deck.tagName === "A" && deck.textContent === "EX-99 \u2197" && deck.getAttribute("href") === filing + "deck.htm", "exhibit button: a bare EX-99 is not labelled EX-99.1");
      ok((await press({ url: filing + "pr.htm", type: "EX-99.1" })).textContent === "EX-99.1 \u2197", "exhibit button: an EX-99.1 keeps its name");
      ok((await press({ url: null, type: null })).textContent === "No verified EX-99.1 / EX-99", "exhibit button: no exhibit");
      ok((await press(new Error("down"))).textContent === "Retry exhibit 99", "exhibit button: a source failure offers a retry");
    } finally { T.requestJSON = saved; }
  })();

  await (async function () {
    var fg = "x_fundamental_chart", sc = "x_market_scatter", id = "d:research";
    var future = { v: 99, active: { period: "quarter" }, opaque: [1, 2] };
    var injected = { period: "quarter", metrics: ["revenue", "net_income"], limit: "12", symbol: "PRIVATE", symbols: "PRIVATE",
      listId: "PRIVATE", positions: ["PRIVATE"], url: "PRIVATE", snapshot: { arbitrary: "PRIVATE" }, universe: "semis" };
    var templates = [" One ", "ONE", "", "x".repeat(41), "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"]
      .map(function (name) { return { name: name, settings: injected, extra: "PRIVATE" }; });
    var raw = { v: 0, active: injected, templates: templates, extra: "PRIVATE" }, before = JSON.stringify(raw);
    var clean = T.researchChartPref(fg, raw);
    ok(clean.v === 1 && clean.templates.map(function (t) { return t.name; }).join() === "One,Two,Three,Four,Five,Six,Seven,Eight" &&
      clean.active.limit === 12 && !/PRIVATE|universe/.test(JSON.stringify(clean)) && before === JSON.stringify(raw),
      "research: legacy migration is pure and enforces names, limits and the fundamental allow-list");
    ok(T.researchChartPref(sc, injected).active.universe === "semis" &&
      JSON.stringify(T.researchChartPref(fg, { metrics: ["revenue", "revenue"], source: "bogus", period: "day", limit: 20.5, include_ltm: true }).active) === "{}" &&
      JSON.stringify(T.researchChartPref(sc, { x: "y5", y: "revenue", universe: "mine", symbols: "PRIVATE" }).active) === "{}" &&
      !T.researchChartPref(fg, future).active.period && !T.researchChartPref(fg, { v: 1, active: [], templates: [null, {}] }).templates.length,
      "research: unversioned fields, malformed inputs and unsupported versions render safely");
    var saved = { state: T.S.state, cur: T.S.cur, cards: T.S.cards, tabId: T.S.tabId, generated: T.S.generated, stateBroken: T.S.stateBroken };
    var fetch = window.fetch, ask = T.ask, confirm = T.confirm, toast = T.toast, requests = [], card, item, name, notice;
    var group = { name: "Symbol", paramName: "symbol", value: "AAPL" };
    var layout = { id: id, name: "Research", tabs: [{ id: "main", name: "Main", items: [
      { uid: "f", widgetId: fg, backend: "x", params: { limit: "6" }, groups: ["Symbol"] },
      { uid: "s", widgetId: sc, backend: "x", params: {} }
    ] }], groups: [group] };
    var stage = T.el("div", { style: { position: "fixed", width: "760px", height: "400px", top: "0" } });
    function opts(values) { return values.split(",").map(function (value) { return { label: value, value: value }; }); }
    function param(key, value, options) { return { paramName: key, value: value, options: options && opts(options) }; }
    function build(wid) {
      if (card) { card.destroy(); card.node.remove(); }
      var fundamental = wid === fg;
      item = JSON.parse(JSON.stringify(layout.tabs[0].items[fundamental ? 0 : 1]));
      T.applyPrefs(item);
      var def = { widgetId: wid, type: "chart", name: wid, endpoint: "/__research_test/" + wid,
        strip: [{ param: fundamental ? "period" : "x", kind: "param" }],
        params: fundamental ? [param("symbol", "MSFT"), param("period", "annual", "annual,quarter"),
          Object.assign(param("metrics", "revenue,op_margin", "revenue,op_margin,net_income,revenue_yoy,net_margin,operating_income"), { multiSelect: true }),
          param("limit", "10"), param("include_ltm", "yes", "yes,no"), { paramName: "source", value: "auto", show: false }]
          : [param("universe", "megacaps", "megacaps,semis"), param("symbols", ""), param("x", "m3", "m1,m3"), param("y", "pe", "pe,roe")] };
      if (fundamental) def.sourceParam = { options: opts("auto,sec,yfinance") };
      function fail() { throw new Error("A research control edited the layout or used a separate preference"); }
      card = T.widget({ item: item, def: def, scroller: stage, backend: { id: "x", url: "" },
        groupOf: function (_, key) { if (key === "symbol") return group; },
        setPref: T.setPref, alternatives: fundamental ? T.alternatives : null, onChange: fail, setView: fail, pickSource: fail });
      T.S.cards = [card];
      card.node.style.cssText = "width:760px;height:400px";
      stage.appendChild(card.node);
    }
    function q(sel) { return card.node.querySelector(sel); }
    function pref() { return T.S.state.cardview[id][item.uid].researchChart; }
    function copyLink(expected) {
      var copy = T.copyText, copied;
      try {
        T.copyText = function (value) { copied = value; };
        q(".w-tools button[title^='More:']").click();
        Array.from(document.querySelectorAll("#pop-root .menu .opt")).find(function (row) { return row.textContent === "Copy link"; }).click();
        ok(copied === location.origin + location.pathname + "?goto=" + expected, "Copy link includes only the canonical command " + expected);
      } finally { T.copyText = copy; }
    }
    function press(sel, label) {
      var row = Array.from(document.querySelectorAll(sel)).find(function (e) { return e.title === label || e.textContent === label; });
      row.dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
    }
    function change(value) {
      var input = q(".w-params input");
      input.value = value; input.dispatchEvent(new Event("change"));
    }
    async function menu(label) {
      q(".template-btn").click();
      Array.from(document.querySelectorAll(".chart-templates button")).find(function (b) { return b.textContent === label; }).click();
      await Promise.resolve();
    }
    function tick() { return new Promise(function (resolve) { setTimeout(resolve, 40); }); }
    try {
      document.body.appendChild(stage);
      T.S.generated = [layout]; T.S.cur = layout; T.S.tabId = "main"; T.S.stateBroken = true;
      var imported = T.validateLayoutImport(JSON.stringify({ cardview: { "d:research": {
        f: { researchChart: raw, flip: true }, s: { researchChart: { v: 1, active: injected, templates: templates } },
        other: { researchChart: future }, broken: { researchChart: "bad", compact: true }
      } } })).data.cardview[id];
      ok(JSON.stringify(imported.f.researchChart) === JSON.stringify(clean) && imported.f.flip &&
        imported.s.researchChart.active.universe === "semis" && !/PRIVATE|period/.test(JSON.stringify(imported.s)) &&
        JSON.stringify(imported.other.researchChart) === JSON.stringify(future) && !imported.broken.researchChart && imported.broken.compact,
        "research: import sanitizes by card type and keeps opaque future payloads and adjacent preferences");
      var state = T.S.state = { v: 4, dashboards: { "d:research": { id: id, mode: "overrides", overrides: {
        main: { hidden: ["hidden"], cards: { other: { x: 2, sig: "unrelated" } } } } } },
        cardview: { "d:research": { f: { flip: true, compact: false }, s: { view: "chart" } } } };
      var original = JSON.stringify(state);
      window.fetch = function (url, cfg) {
        if (String(url).indexOf("/__research_test/") < 0 && url !== "/api/list-view/market_scatter") return fetch(url, cfg);
        requests.push(String(url));
        return Promise.resolve(new Response(JSON.stringify({ results: [], empty: "No fixture rows" }), { headers: { "Content-Type": "application/json" } }));
      };
      T.ask = function () { return Promise.resolve(name); };
      T.confirm = function () { return Promise.resolve(true); };
      T.toast = function (msg) { notice = msg; };
      build(fg); card.refresh(true); await tick();
      ok(requests.length === 1 && JSON.stringify(state) === original && card.effParams().symbol === "AAPL", "research: opening a v4 card writes nothing");
      q(".chart-metrics .dd-btn").click();
      function metric(key) { press("#pop-root .opt", key); }
      metric("op_margin");
      ok(q(".metric-apply").disabled && /2–4/.test(q(".metric-feedback").textContent), "research: one metric cannot be applied");
      ["net_income", "net_margin", "revenue_yoy", "operating_income"].forEach(metric);
      ok(q(".metric-apply").disabled && /5 selected/.test(q(".metric-feedback").textContent) && requests.length === 1 && !pref(),
        "research: five metrics show feedback without saving or fetching");
      metric("operating_income");
      q(".metric-apply").click(); await tick();
      ok(requests.length === 2 && pref().active.metrics.length === 4 && !q(".metric-feedback").textContent &&
        new URL(requests[1], location.href).searchParams.get("metrics") === pref().active.metrics.join(), "research: Apply makes one request for the staged metrics");
      q(".w-strip .ptabs button:last-child").click(); change("12");
      q(".w-src").click(); press(".src-pop .opt", "sec");
      name = " Quality "; await menu("Save current…");
      var first = pref(), settings = first.templates[0].settings;
      ok(settings.source === "sec" && settings.period === "quarter" && settings.limit === 12 && !/symbol|AAPL/.test(JSON.stringify(first)),
        "research: source, period and limit live with the template, without the group ticker");
      state.watchlists = [{ symbols: ["PRIVATE"] }]; state.positions = [{ symbol: "PRIVATE" }];
      group.value = "nvda"; copyLink("NVDA%20FG");
      group.value = "SAP.DE"; copyLink("SAP.DE%20FG");
      group.value = "AAPL";
      delete state.watchlists; delete state.positions;
      name = "QUALITY"; await menu("Save current…");
      ok(pref().templates.length === 1 && /unique/.test(notice), "research: duplicate names rejected on save");
      name = "a".repeat(41); await menu("Save current…");
      ok(pref().templates.length === 1, "research: oversize name rejected");
      change("15");
      ok(first.active.limit === 12 && pref().active.limit === 15, "research: editing never mutates an earlier preference");
      build(fg); group.value = "SAP.DE"; card.redrawParams("symbol");
      item.researchChart.active.metrics.pop();
      ok(pref().active.metrics.length === 4 && card.effParams().symbol === "SAP.DE" && card.effParams().limit === 15 &&
        !T.savedItem(item).researchChart && !T.savedItem({ researchChart: first }).researchChart && !item._vbase.researchChart && !/Quality/.test(JSON.stringify(item)),
        "research: detached preference survives a rebuild and ticker change without leaking into saved items");
      await tick();
      var count = requests.length;
      await menu("Quality"); await tick();
      ok(requests.length === count + 1 && card.effParams().limit === 12 && card.effParams().symbol === "SAP.DE" &&
        !/Quality|metrics|quarter/.test(JSON.stringify(T.getScreenContext())), "research: applying refreshes once and screen context excludes preferences");
      change("19"); await menu("Replace");
      ok(pref().templates[0].settings.limit === 19, "research: Replace captures the applied settings");
      await menu("Delete");
      ok(!pref().templates.length && pref().active.limit === 19, "research: Delete keeps the active settings");
      await menu("Reset defaults");
      ok(!pref() && String(card.effParams().limit) === "6" && JSON.stringify(state) === original, "research: Reset restores layout defaults and only removes researchChart");
      state.cardview[id].f.researchChart = { v: 0, period: "quarter", metrics: "revenue,net_income", symbol: "PRIVATE" };
      build(fg); change("16");
      ok(pref().v === 1 && pref().active.period === "quarter" && pref().active.metrics.join() === "revenue,net_income" && !/PRIVATE/.test(JSON.stringify(pref())),
        "research: first edit upgrades legacy fields to v1 without copying a saved symbol");
      state.cardview[id].f.researchChart = future;
      build(fg);
      ok(card.effParams().period === "annual" && pref() === future, "research: future preferences stay untouched on open");
      change("17");
      ok(pref() === future && card.effParams().limit === 17, "research: future versions remain intact during temporary edits");
      await menu("Reset defaults");
      build(sc); change("PRIVATE,XYZ"); q(".w-strip .ptabs button:first-child").click();
      name = "Leaders"; await menu("Save current…");
      ok(pref().active.x === "m1" && !/PRIVATE|symbols/.test(JSON.stringify(state) + JSON.stringify(T.getScreenContext())) &&
        card.effParams().symbols === "PRIVATE,XYZ" && !requests.some(function (url) { return url.includes("PRIVATE"); }),
        "research: custom scatter symbols stay local to the live card and out of URLs");
      copyLink("MSC");
      change("OTHER,SAMPLE"); await menu("Leaders");
      ok(card.effParams().symbols === "OTHER,SAMPLE", "research: applying a template cannot replace the current custom sample");
      build(sc); await menu("Leaders");
      ok(!card.effParams().symbols && card.effParams().x === "m1", "research: a template never restores a custom sample");
      await menu("Reset defaults");
      ok(JSON.stringify(state) === original, "research: all operations preserve hidden cards, overrides and other view choices");
    } finally {
      T.closePop(); if (card) card.destroy();
      stage.remove(); Object.assign(T.S, saved);
      window.fetch = fetch; T.ask = ask; T.confirm = confirm; T.toast = toast;
    }
  })();

  // ---- T.calendarToICS: RFC 5545 text
  (function () {
    var stamp = "2026-12-01T12:00:00Z";
    var ics = T.calendarToICS([
      { report_date: "2026-12-31", symbol: "acme", name: "Acme, Inc; Holdings", reporting_time: "bmo", eps_consensus: 1.25, period_ending: "2026-09-30" },
      { ex_dividend_date: "2026-12-15", symbol: "KO", amount: 0.51 },
      { date: "2026-12-10 08:30", country: "United States", event: "CPI, m/m", importance: "High", consensus: "0.3%", previous: "0.2%", actual: null },
      { date: "2026-12-11", event: "Holiday\\Closed" },
      { date: "soon", event: "Nothing" }, { report_date: "2026-02-30", symbol: "BAD" }, { _pin: true, date: "2026-12-01", event: "pinned" }
    ], { stamp: stamp, name: "Test" });
    var lines = ics.split("\r\n");
    ok(ics.indexOf("BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Libre Terminal//Calendar//EN\r\n") === 0 && /END:VCALENDAR\r\n$/.test(ics) && !/[^\r]\n/.test(ics),
      "ics: VCALENDAR header, CRLF line endings only");
    ok(lines.every(function (l) { return unescape(encodeURIComponent(l)).length <= 75; }), "ics: lines folded at 75 octets");
    var unf = ics.replace(/\r\n /g, "");
    ok(/DTSTART;VALUE=DATE:20261231\r\nDTEND;VALUE=DATE:20270101\r\n/.test(unf) && unf.indexOf("SUMMARY:ACME Earnings (Acme\\, Inc\\; Holdings)") >= 0
      && unf.indexOf("DESCRIPTION:Reporting time: bmo\\nEPS consensus: 1.25\\nPeriod ending: 2026-09-30") >= 0, "ics: earnings all-day, escaped commas and semicolons, details");
    ok(/DTSTART;VALUE=DATE:20261215\r\n/.test(unf) && unf.indexOf("SUMMARY:KO Ex-Dividend (0.51)") >= 0, "ics: ex-dividend all-day with the amount");
    ok(T.calendarToICS([{ ex_dividend_date: "2026-12-15", symbol: "RY", amount: 1.42, currency: "CAD" }], { stamp: stamp }).indexOf("SUMMARY:RY Ex-Dividend (CAD 1.42)") >= 0,
      "ics: ex-dividend includes declared currency when present");
    ok(unf.indexOf("DTSTART;TZID=America/New_York:20261210T083000\r\nDTEND;TZID=America/New_York:20261210T090000") >= 0 && unf.indexOf("SUMMARY:United States: CPI\\, m/m") >= 0
      && unf.indexOf("DESCRIPTION:Importance: High\\nConsensus: 0.3%\\nPrevious: 0.2%") >= 0 && unf.indexOf("BEGIN:VTIMEZONE\r\nTZID:America/New_York") >= 0, "ics: timed economic event in New York time, 30 minutes");
    ok(/DTSTART;VALUE=DATE:20261211\r\n/.test(unf) && unf.indexOf("SUMMARY:Holiday\\\\Closed") >= 0, "ics: undated-time economic event is all-day; backslash escaped");
    ok((unf.match(/BEGIN:VEVENT/g) || []).length === 4 && !/Nothing|BAD|pinned/.test(unf), "ics: rows without a valid date (or summary rows) are skipped");
    ok(/DTSTAMP:20261201T120000Z/.test(unf) && T.calendarToICS([{ report_date: "2026-12-31", symbol: "ACME" }], { stamp: stamp }).match(/UID:[^\r]+/)[0] === unf.match(/UID:[^\r]+/)[0],
      "ics: DTSTAMP from the export time; UID stable for the same event");
    ok(T.calendarToICS([{ symbol: "A", value: 1 }]) === "", "ics: nothing to export gives empty text");
  })();

  await (async function () {
    var S = T.S, saved = S.state, save = T.saveState, liveWriter = T.writer, allow;
    var first = { id: "a", name: "Twin", symbols: ["A", "B"] };
    var p = { v: 1, watchlists: [first, { id: "b", name: "Twin", symbols: ["B"] }] };
    function button(text) { return Array.from(document.querySelectorAll(".le button")).find(function (b) { return b.textContent === text; }); }
    function enter(input) { input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); }
    try {
      S.state = { private: p }; T.saveState = function () {};
      T.writer = { pending: function () { return false; }, settled: function () { return new Promise(function (r) { allow = r; }); } };
      T.lists.editWatchlist("b");
      var add = document.querySelector(".le-add");
      add.value = "X,Y"; button("New list").click(); enter(add);
      ok(add.disabled && p.watchlists[1].symbols.join() === "B", "naming blocks previous list membership changes");
      button("Cancel").click();
      ok(add.value === "X,Y" && !add.disabled, "cancel keeps earlier draft on original ID");
      button("New list").click();
      var name = document.querySelector(".le-new"); name.value = "Pending"; enter(name); enter(add);
      ok(add.disabled && !p.watchlists[2].symbols.length, "create waits for matching receipt");
      allow(true); await Promise.resolve();
      ok(!add.disabled && !add.value && document.activeElement === add, "fresh membership input after create");
      await T.sec.ready(); add.value = "KO,PEP"; add.dispatchEvent(new Event("input")); enter(add);
      ok(p.watchlists[2].symbols.join() === "KO,PEP" && first.symbols.join() === "A,B", "new symbols go only to the new list");
      var remove = document.querySelector('.le button[title="Remove PEP"]');
      S.state = { private: { v: 1, watchlists: [first] } };
      remove.click();
      ok(first.symbols.join() === "A,B", "old editor cannot mutate a fallback list");
    } finally {
      T.writer = liveWriter; T.saveState = save;
      var bg = document.querySelector(".modal-bg"); if (bg) bg.dispatchEvent(new MouseEvent("mousedown"));
      S.state = saved;
    }
  })();
  (function () {
    var doc = { dashboards: { "user:a": {}, "user:b": {} }, groups: { "user:a": { Symbol: "ME" }, "user:b": {} },
      order: ["user:a", "user:b"], private: { wlsel: { "user:a:u": "z", "user:b:u": "z" } },
      cardview: { "user:a": { u: {} }, "d:x": {} }, last: { id: "user:a" } };
    T.pruneDesk(doc, "user:a");
    ok(!JSON.stringify(doc).includes("user:a") && doc.groups["user:b"] && doc.cardview["d:x"] &&
      doc.private.wlsel["user:b:u"] === "z", "delete only exact desk associations");
  })();

  // ---- layout import: validated before it touches the saved state
  (function () {
    var good = { _rev: 7, v: 4, last: "d:x", dashboards: { "user:a": { id: "user:a", source: "user", name: "Mine", tabs: [] }, "d:markets": { id: "d:markets", mode: "overrides", tabs: [] } },
      watchlists: [{ id: "w1", name: "Tech", symbols: ["AAPL", "MSFT"] }], ui: { collapsed: { a: true } }, peers: { AAPL: ["MSFT"] } };
    var r = T.validateLayoutImport(JSON.stringify(good));
    ok(r.ok && JSON.stringify(r.summary) === JSON.stringify({ customDashboards: 1, overrides: 1, watchlists: 1 }) && !("_rev" in r.data) && !("last" in r.data) && !("v" in r.data)
      && !("peers" in r.data) && r.data.private.peers.AAPL[0] === "MSFT", "import: valid legacy counts and peers isolated from layout (no _rev)");
    ok(!T.validateLayoutImport("{oops").ok && /JSON/.test(T.validateLayoutImport("{oops").error), "import: malformed JSON is refused");
    ok(!T.validateLayoutImport('{"dashboards":{"__proto__":{"polluted":1}}}').ok && ({}).polluted === undefined, "import: a __proto__ key is refused");
    var bp = T.validateLayoutImport('{"ui":{"__proto__":{"polluted":1}}}');
    ok(!bp.ok && /forbidden key.*__proto__/i.test(bp.error), "import: __proto__ is caught by the key walk itself");
    ok(!T.validateLayoutImport('{"watchlist":123}').ok, "import: watchlist must be a string");
    ok(!T.validateLayoutImport('{"ui":{"a":{"constructor":{"prototype":{"x":1}}}}}').ok, "import: constructor / prototype keys anywhere are refused");
    ok(!T.validateLayoutImport("[1,2]").ok && !T.validateLayoutImport('"x"').ok && !T.validateLayoutImport('{"foo":1}').ok, "import: non-object root or no layout data is refused");
    ok(!T.validateLayoutImport('{"dashboards":{"user:b":{"id":"user:b","source":"user","tabs":[]}}}').ok, "import: a custom dashboard needs a name and tabs");
    ok(!T.validateLayoutImport('{"watchlists":[{"id":"w","name":"W","symbols":[1]}]}').ok, "import: watchlist symbols must be text");
    ok(!T.validateLayoutImport("{" + new Array(5 * 1024 * 1024).join(" ") + "}").ok, "import: more than 5 MB is refused");
    var st = { _rev: 42, dashboards: { "user:z": { id: "user:z" } }, watchlists: [{ id: "w1", name: "Old", symbols: [] }, { id: "w2", name: "Keep", symbols: [] }], ui: { collapsed: {} } };
    var imported = { private: { v: 1, watchlist: "w1", watchlists: r.data.private.watchlists, wlsel: { card: "w1" } } };
    var both = T.importPlan(st, imported, true).state.private;
    ok(both.watchlists.length === 3 && both.watchlist !== "w1" && both.watchlist === both.wlsel.card &&
      both.watchlists[0].name === "Old" && st.watchlists.length === 2, "keep both remaps only incoming list references");
    ok(!T.validateLayoutImport('{"groups":{"a":{"holdings":[1]}}}').ok &&
      !T.validateLayoutImport('{"groups":{"a":{"apiKey":"SECRET"}}}').ok &&
      !("addr" in T.validateLayoutImport('{"ui":{"addr":true}}').data.ui), "import cannot change history or carry holdings or keys");
    T.mergeLayoutImport(st, r.data);
    ok(st._rev === 42 && st.dashboards["user:z"] && st.dashboards["user:a"] && !st.watchlists && st.private.watchlists.length === 2 && st.private.watchlists[0].name === "Tech" && st.ui.collapsed.a === true,
      "import: merge keeps _rev and other entries, replaces same-id watchlists");
  })();

  // A mixed legacy file, a private backup and a portable layout have different trust boundaries.
  await (async function () {
    var S = T.S, saved = { state: S.state, cur: S.cur, cards: S.cards, tabId: S.tabId };
    var fetch = window.fetch, download = T.download, menu = T.menu, calls = [], card, actions, filename;
    var stage = T.el("div", { style: { position: "fixed", width: "640px", height: "420px", top: "0" } });
    var checkpoint = { reviewed_at_utc: "2031-09-17T11:22:33.123Z", reviewed_symbols: ["ANCHOR"] };
    var legacy = { v: 3, _rev: 9, dashboards: { "user:a": { id: "user:a", source: "user", name: "Mine", tabs: [] } },
      watchlist: "CANARY", watchlists: [{ id: "CANARY", name: "SECRET", symbols: ["XLIST"] }], wlsel: { "d:x:w": "CANARY" },
      peers: { IBM: ["XPEER"] }, recent: [{ s: "RECENT", n: "Hidden", t: "stock" }], notes: { A: "NOTE" }, checkpoint: checkpoint };
    var leak = /CANARY|SECRET|ANCHOR|2031-09|XLIST|XPEER|RECENT|NOTE|reviewed_|checkpoint|watchlists|wlsel/;
    try {
      S.state = legacy;
      var mixed = T.validateLayoutImport(JSON.stringify(legacy)), restoredLegacy = { dashboards: {}, _rev: 11 };
      T.mergeLayoutImport(restoredLegacy, mixed.data);
      var p = T.migratePrivateState(legacy), once = JSON.stringify(legacy);
      ok(restoredLegacy._rev === 11 && restoredLegacy.dashboards["user:a"].name === "Mine" &&
        JSON.stringify(restoredLegacy.private) === JSON.stringify(p), "private: mixed legacy import round-trips the complete private payload");
      ok(p.v === 1 && legacy.v === 3 && legacy._rev === 9 && !legacy.watchlists && T.migratePrivateState(legacy) === p &&
        JSON.stringify(legacy) === once && T.sec.recent()[0].s === "RECENT", "private: idempotent migration preserves layout version, revision and recent symbols");
      legacy.unknown = "SECRET";
      var local = JSON.parse(T.serializeState());
      ok(!local.unknown && local.private.notes.A === "NOTE" && local.private.checkpoint.reviewed_symbols[0] === "ANCHOR" &&
        local.private.watchlists[0].symbols[0] === "XLIST", "private: local save projects all private sections and drops unknown root fields");
      legacy.ui = { collapsed: { research: true }, private: { checkpoint: checkpoint } };
      legacy.cardview = { "d:x": { w: { flip: true, checkpoint: checkpoint } } };
      var portable = JSON.stringify(T.portableLayouts()), backup = JSON.stringify(T.privateBackup());
      var layout = T.validateLayoutImport(portable), restore = T.validateLayoutImport(backup, true);
      ok(!leak.test(portable) && layout.ok && layout.data.ui.collapsed.research && layout.data.cardview["d:x"].w.flip && !layout.data.private && !layout.data._rev && restore.ok && !restore.data.dashboards &&
        !T.validateLayoutImport(backup).ok && !T.validateLayoutImport(portable, true).ok, "private: exports are disjoint and require matching import actions");
      var target = { _rev: 17, dashboards: {}, private: { v: 1, notes: { B: "keep" } } };
      T.mergeLayoutImport(target, layout.data);
      ok(target.dashboards["user:a"].name === "Mine" && target.private.notes.B === "keep" && !target.private.watchlists,
        "private: portable import leaves local data alone");
      T.mergeLayoutImport(target, restore.data);
      var merged = JSON.stringify(target);
      T.mergeLayoutImport(target, restore.data);
      ok(merged === JSON.stringify(target) && target._rev === 17 && target.private.notes.B === "keep" &&
        Object.keys(p).every(function (k) { return k === "notes" ? target.private.notes.A === p.notes.A : JSON.stringify(target.private[k]) === JSON.stringify(p[k]); }),
        "private: repeat restore round-trips every section, replaces whole checkpoint and retains unrelated entries");
      ok(!T.validateLayoutImport(JSON.stringify({ ui: legacy.ui })).ok &&
        !T.validateLayoutImport(JSON.stringify({ format: JSON.parse(portable).format, dashboards: {}, notes: {} })).ok &&
        !T.validateLayoutImport(backup.replace('"v":1', '"v":9'), true).ok &&
        !T.validateLayoutImport(backup.replace('"ANCHOR"', '3'), true).ok &&
        !T.validateLayoutImport(backup.replace("2031-09-17", "2031-02-31"), true).ok,
        "private: reject misplaced fields, unknown versions and malformed review anchors");
      S.cur = { id: "d:x", name: "Fixture", groups: [], tabs: [{ id: "main", items: [] }] }; S.tabId = "main";
      document.body.appendChild(stage);
      window.fetch = function (url, opts) {
        if (!/watchlist/.test(String(url))) return fetch(url, opts);
        calls.push({ url: String(url), method: opts.method, body: opts.body });
        return Promise.resolve(new Response(JSON.stringify({ results: [{ symbol: "XLIST", price: 10 }] }), { headers: { "Content-Type": "application/json" } }));
      };
      T.menu = function (_, items) { actions = items; };
      T.download = function (name) { filename = name; };
      card = T.widget({ item: { uid: "w", widgetId: "x_watchlist", backend: "x", params: {} }, backend: { id: "x", url: "" }, scroller: stage,
        def: { widgetId: "x_watchlist", type: "table", name: "Watchlist", endpoint: "/x/watchlist", params: [], symbolList: "watchlist", data: { dataKey: "results" } },
        groupOf: function () {}, overrides: function () { return {}; }, onChange: function () { throw new Error("list saved a change"); } });
      S.cards = [card]; card.node.style.cssText = "width:640px;height:420px"; stage.appendChild(card.node);
      card.refresh(true); await new Promise(function (resolve) { setTimeout(resolve, 60); });
      ok(calls.length === 1 && calls[0].url === "/api/list-view/watchlist" && calls[0].method === "POST" &&
        calls[0].body === '{"symbols":"XLIST"}' && card.node.textContent.includes("SECRET"), "private: quote card keeps name local and sends only symbols by same-origin POST");
      var peers = T.lists.request({ symbolList: "peers", widgetId: "x_comps" }, {}, { symbol: "IBM", notes: "NOTE" });
      ok(peers.url === "/api/list-view/comps" && JSON.stringify(peers.body) === '{"symbol":"IBM","peers":"XPEER"}',
        "private: comparison request includes only subject and selected peer symbols");
      ok(!leak.test(JSON.stringify([card.effParams(), T.getScreenContext(), T.getScreenContext({ mode: "cards", cardIds: ["w"] }),
        T.researchLink("x_fundamental_chart", "IBM")])), "private: no list data in reusable parameters, screen, tagged AI context or Go-To");
      card.node.querySelector('button[title^="Export:"]').click();
      actions.find(function (a) { return a.label === "Download CSV"; }).onClick();
      ok(filename && !leak.test(filename), "private: CSV filename never contains the personal list name");
    } finally {
      if (card) card.destroy();
      stage.remove(); Object.assign(S, saved); window.fetch = fetch; T.menu = menu; T.download = download;
    }
  })();

  // ---- new mnemonics
  (function () {
    ["HMAP", "imap"].forEach(function (q) {
      var m = T.parseMnemonic(q);
      ok(m && m.cmd && m.dash === "d:markets" && m.tab === "equities" && m.label === q.toUpperCase(), "mnemonic " + q + " -> Markets Summary › Equities");
    });
    ["AAPL 8K", "aapl kd", "AAPL DEV"].forEach(function (q) {
      var m = T.parseMnemonic(q);
      ok(m && m.jump && m.jump.dash === "d:eq-company" && m.jump.tab === "dividends-events" && m.jump.value === "AAPL" && m.label === q.toUpperCase(), "mnemonic " + q + " -> Company › Dividends & Events");
    });
  })();

  // ---- the Terminal's own statements (/x/financials): kind per card, LTM / MRQ leftmost, standard, currency and as-of badge
  (function () {
    ok(T.statementKind({ endpoint: "/x/financials", widgetId: "x_any", params: [{ paramName: "statement", value: "income" }] }) === "income"
      && T.statementKind({ endpoint: "/x/financials", widgetId: "x_financials_balance", params: [] }) === "balance"
      && T.statementKind({ endpoint: "/x/financials", widgetId: "x_financials_cash", params: [] }) === "cash", "/x/financials: statement kind from the card or its statement parameter");
    function row(end, fp, fy, extra) { return Object.assign({ period_ending: end, fiscal_period: fp, fiscal_year: fy, accounting_standard: "US GAAP", reported_currency: "USD" }, extra); }
    var inc = [row("2024-09-28", "FY", 2024, { total_revenue: 391e9, net_income: 94e9 }), row("2025-09-27", "FY", 2025, { total_revenue: 416e9, net_income: 112e9 }),
      row("2025-12-27", "LTM", 2026, { total_revenue: 435e9, net_income: 117e9, is_ltm: true, ltm_formula: "FY2025 + Q1 2026 - Q1 2025" })];
    var h = document.createElement("div"), tv = T.statement(h, { data: inc, kind: "income", provider: "sec", period: "annual" });
    ok(tv.periods[0].label === "LTM (Dec 2025)" && tv.periods[1].label === "FY2025" && tv.periods[2].label === "FY2024", "LTM pinned leftmost, then fiscal years newest first");
    var std = h.querySelector(".stmt-bar .stmt-meta .stmt-std"), meta = h.querySelector(".stmt-meta");
    ok(std && std.textContent === "US GAAP" && /USD/.test(meta.textContent) && /as of 2025-12-27/.test(meta.textContent), "statement badge: US GAAP · USD · as of the latest period end");
    var bal = [row("2025-09-27", "FY", 2025, { total_assets: 360e9 }), row("2025-12-27", "MRQ", 2026, { total_assets: 380e9 })];
    var bh = document.createElement("div"), bv = T.statement(bh, { data: bal, kind: "balance", provider: "sec", period: "annual" });
    ok(/^MRQ \(Dec 2025\)$/.test(bv.periods[0].label) && bv.periods[1].label === "FY2025", "balance sheet: MRQ pinned leftmost");
    // the original filing behind each column: a safe link in the heading, never on LTM, and no extra line
    var flRows = [row("2025-12-27", "LTM", 2026, { net_income: 5, filing_url: "https://www.sec.gov/ltm" }), row("2025-09-27", "FY", 2025, { net_income: 4, filing_url: "https://www.sec.gov/a-index.htm", filing_form: "10-K", filing_date: "2025-10-31" }),
      row("2024-09-28", "FY", 2024, { net_income: 3, filing_url: "javascript:alert(1)" })];
    var lh = document.createElement("div"), lv = T.statement(lh, { data: flRows, kind: "income", provider: "sec", period: "annual" });
    var links = lh.querySelectorAll("thead a"), ths = lh.querySelectorAll("thead th");
    ok(links.length === 1 && links[0].href === "https://www.sec.gov/a-index.htm" && links[0].parentNode === ths[2] && /^Original filing/.test(links[0].textContent)
      && links[0].rel === "noopener noreferrer" && links[0].target === "_blank", "statement columns link their original filing: FY2025 only, not LTM, not an unsafe address");
    ok(/^10-K for the period to 2025-09-27, filed 2025-10-31/.test(links[0].title) && lv.lines.length === 1, "the link names the form, the period and the day it was filed");
    // shown in another currency: the unit is the one shown, the one reported is named, each column gives its rate
    var fxRows = [2025, 2024].map(function (y) {
      return row(y + "-12-31", "FY", y, { total_revenue: 42e9, reported_currency: "EUR", currency: "USD", presentation_currency: "USD", fx_note: "1 EUR = 1.15 USD, average of " + y });
    });
    var fh = document.createElement("div"), fv = T.statement(fh, { data: fxRows, kind: "income", provider: "yfinance", period: "annual" });
    ok(/USD mn/.test(fh.querySelector(".stmt-meta").textContent) && /USD mn · translated from EUR/.test(fh.querySelector(".stmt-note").textContent)
      && !/EUR mn/.test(fh.textContent) && fv.lines.length === 1, "translated statement: USD everywhere, EUR named as the reporting currency, no extra lines");
    ok(/1 EUR = 1\.15 USD, average of 2025/.test(fv.periods[0].tip) && !/translated/.test(h.querySelector(".stmt-note").textContent), "each translated column names its rate; a reported statement says nothing");
    var plain = document.createElement("div");
    T.statement(plain, { data: [{ period_ending: "2025-12-31", net_income: 5 }], kind: "income", provider: "yfinance", period: "annual" });
    ok(!plain.querySelector(".stmt-meta"), "statements that declare no standard show no badge");
  })();

  // ---- financial ratios (/x/ratios): the grid, its trends, the history under a row, the forward multiples
  (function () {
    ok(T.statementKind({ endpoint: "/x/ratios", widgetId: "x_ratios", params: [] }) === "ratios", "/x/ratios draws as the ratio grid");
    function metric(key, section, label, unit) { return { key: key, section: section, label: label, unit: unit, formula: label + " worked out" }; }
    function row(period, end, o) { return Object.assign({ period: period, period_ending: end, nm: [], price_date: end, close: 50, price_currency: "USD", figures_to: "2025-09-30" }, o); }
    var answer = { currency: "EUR", accounting_standard: "US GAAP", as_of: "2026-09-26", period: "annual",
      metrics: [metric("pe", "Valuation", "P/E", "x"), metric("revenue_yoy", "Growth", "Revenue YoY", "pct"), metric("net_margin", "Profitability", "Net margin", "pct"), metric("roic", "Capital efficiency", "ROIC", "pct"),
        metric("debt_equity", "Financial health", "Debt / equity", "x"), metric("eps", "Cash flow and per share", "Diluted EPS", "ccy")],
      results: [row("LTM", "2026-09-26", { pe: 38.037, net_margin: 28, roic: 90, debt_equity: 0.7, eps: 8.98, close: 341.54, price_date: "2026-12-22" }), row("FY", "2026-09-26", { pe: 35, net_margin: 28, roic: 90, debt_equity: 0.7, eps: 8.98 }),
        row("FY", "2025-09-27", { pe: null, nm: ["pe"], net_margin: 27, roic: null, debt_equity: 1.3, eps: 7.46 }), row("FY", "2024-09-28", { pe: 30, net_margin: 24, roic: 60, debt_equity: 1.9, eps: 6.08 })],
      forward: { basis: "GAAP", columns: [{ key: "FY+1E", period_ending: "2027-09-30", eps_analysts: 40, revenue_analysts: 35, thin: false }, { key: "FY+2E", period_ending: "2028-09-30", eps_analysts: 2, revenue_analysts: null, thin: true }],
        rows: [{ key: "forward_pe", label: "P/E", unit: "x", formula: "f", values: [36.2, "NM"] }, { key: "forward_ev_sales", label: "EV / Sales", unit: "x", formula: "f", values: [9.59, null] }] } };
    var memo = {}, picked = null, count = "";
    function draw() {
      var h = document.createElement("div");
      document.body.appendChild(h);
      var g = T.statement(h, { kind: "ratios", answer: answer, data: answer.results, period: "annual", memo: memo, periodOptions: [{ value: "annual" }, { value: "quarter" }], onPeriod: function (v) { picked = v; }, onCount: function (t) { count = t; } });
      return { host: h, tv: g, names: function () { return [].map.call(h.querySelectorAll("tr.rg-row .rg-btn"), function (b) { return b.lastChild.textContent; }).join(); },
        button: function (k) { return [].filter.call(h.querySelectorAll(".rg-btn"), function (b) { return b.getAttribute("data-key") === k; })[0]; } };
    }
    var g = draw(), heads = [].map.call(g.host.querySelector(".tv > table > thead").querySelectorAll("th"), function (t) { return t.textContent; }).join();
    ok(g.tv.statement && heads === "Ratio,Trend,LTM (Sep 2026),FY2026,FY2025,FY2024" && count === "6 ratios · 4 periods", "ratio grid: a ratio a row, the periods across, newest first: " + heads);
    ok(g.names() === "P/E,Revenue YoY,Net margin" && g.host.querySelectorAll("tr.rg-sec").length === 6 && g.button("group:Growth").getAttribute("aria-expanded") === "true"
      && g.button("group:Capital efficiency").getAttribute("aria-expanded") === "false", "the first three groups are open, the others folded: " + g.names());
    ok(/close of 2026-12-22, 341.54 USD, over the figures to 2025-09-30/.test(g.tv.periods[0].tip), "a column names the price behind its multiples");
    var pe = g.host.querySelector("tr.rg-row"), cells = [].map.call(pe.querySelectorAll("td"), function (t) { return t.textContent; });
    ok(cells[2] === "38.04x" && cells[4] === "NM" && /^Not meaningful/.test(pe.querySelectorAll("td")[4].title) && pe.querySelectorAll("td")[4].classList.contains("n"), "NM where the denominator is no measure, in line with the figures: " + cells.join("|"));
    ok(pe.firstChild.title === "P/E worked out", "the formula is on the name");
    // trends: oldest to newest, gaps kept, the latest twelve months once
    var margin = T.ratioHistory(answer.metrics[2], g.tv.periods), pes = T.ratioHistory(answer.metrics[0], g.tv.periods);
    ok(margin.map(function (h) { return h.value; }).join() === "24,27,28" && pes.map(function (h) { return h.nm ? "NM" : h.value; }).join() === "30,NM,35,38.037", "trend oldest first; twelve months that repeat the year count once, today's multiple stays");
    var line = T.historyLine([30, null, 35, 38], { labels: ["FY2024", "FY2025 (NM)", "FY2026", "LTM"], fmt: { decimalPlaces: 0, suffix: "x" }, better: null });
    ok(line.querySelectorAll("polyline").length === 2 && line.getAttribute("data-tone") === "flat" && /^FY2024: 30x → LTM: 38x · no figure: FY2025 \(NM\)$/.test(line.querySelector("title").textContent), "a gap is no line, a multiple has no better side: " + line.querySelector("title").textContent);
    ok(T.historyLine([1.9, 1.3, 0.7], { better: "down" }).getAttribute("data-tone") === "good" && T.historyLine([0.7, 1.9], { better: "down" }).getAttribute("data-tone") === "bad" && T.historyLine([24, 28], { better: "up" }).getAttribute("data-tone") === "good"
      && T.historyLine([5, 5], { better: "up" }).getAttribute("data-tone") === "flat" && !T.historyLine([null, 5], {}).querySelector("polyline"), "less debt is better, more margin is better; one figure is no trend");
    ok(g.host.querySelectorAll("tr.rg-row")[2].querySelector("svg:not(.ic)").getAttribute("data-tone") === "good" && pe.querySelector("svg:not(.ic)").getAttribute("data-tone") === "flat" && g.host.querySelectorAll("tr.rg-row")[1].querySelector("svg:not(.ic)") === null, "in the grid too; a ratio without figures has no trend");
    // forward multiples: a table of their own in the Valuation group
    var fw = g.host.querySelector(".rg-fwd");
    ok(fw && [].map.call(fw.querySelectorAll("th"), function (t) { return t.textContent; }).join() === "At the latest price,FY+1E (Sep 2027),FY+2E (Sep 2028),Analysts,Basis"
      && [].map.call(fw.tBodies[0].rows, function (r) { return [].map.call(r.children, function (t) { return t.textContent; }).join(); }).join(";") === "Forward P/E,36.20x,NM,40 / 2,Consensus EPS, GAAP;Forward EV / Sales,9.59x,–,35 / –,Consensus revenue", "forward multiples: " + (fw && [].map.call(fw.querySelectorAll("th, td"), function (t) { return t.textContent; }).join("|")));
    // a click opens the history under the row, a second one closes it; nothing is asked
    var asked = 0, realFetch = window.fetch;
    window.fetch = function () { asked++; return realFetch.apply(window, arguments); };
    g.button("pe").click();
    var chart = g.host.querySelector(".rg-chart"), at = chart && chart.closest("tr").previousSibling;
    ok(chart && at.querySelector(".rg-btn").getAttribute("data-key") === "pe" && g.button("pe").getAttribute("aria-expanded") === "true" && document.activeElement === g.button("pe"), "history under its row, the focus stays");
    ok([].map.call(chart.querySelectorAll(".rg-slot"), function (s) { return s.title; }).join("; ") === "FY2024: 30.00x; FY2025: not meaningful; FY2026: 35.00x; LTM (Sep 2026): 38.04x" && chart.querySelectorAll(".rg-bar").length === 3, "one column a period, none for NM: " + chart.getAttribute("aria-label"));
    g.button("net_margin").click();
    ok(g.host.querySelectorAll(".rg-chart").length === 1 && /^Net margin/.test(g.host.querySelector(".rg-cap").textContent), "one history at a time");
    g.host.remove();
    g = draw();
    ok(g.host.querySelectorAll(".rg-chart").length === 1, "a reload keeps what was open");
    g.host.querySelectorAll("tr.rg-row")[2].children[3].click();
    ok(!g.host.querySelector(".rg-chart") && asked === 0, "a click anywhere on the row closes it; no request was made");
    window.fetch = realFetch;
    g.button("group:Valuation").click();
    ok(!g.host.querySelector(".rg-fwd") && g.names() === "Revenue YoY,Net margin", "a folded group hides its rows and the forward table");
    var chip = [].filter.call(g.host.querySelectorAll(".stmt-bar .chip"), function (c) { return /all$/.test(c.textContent); })[0];
    chip.click();
    ok(chip.textContent === "Collapse all" && g.names() === "P/E,Revenue YoY,Net margin,ROIC,Debt / equity,Diluted EPS (EUR)", "Expand all, a figure per share names its currency");
    chip.click();
    ok(chip.textContent === "Expand all" && g.names() === "", "Collapse all");
    // exports hold every ratio whatever is folded, figures as numbers and their unit apart
    var csv = g.tv.toCSV(",").split("\r\n");
    ok(csv[0] === "Group,Ratio,Unit,LTM (Sep 2026),FY2026,FY2025,FY2024" && csv[1] === "Valuation,P/E,x,38.037,35,NM,30" && csv[6] === "Cash flow and per share,Diluted EPS,EUR,8.98,8.98,7.46,6.08" && csv[8] === "Group,Ratio,Unit,FY+1E (Sep 2027),FY+2E (Sep 2028),Analysts FY+1E,Analysts FY+2E,Basis" && csv[9] === 'Forward,Forward P/E,x,36.2,NM,40,2,"Consensus EPS, GAAP"' && csv[10] === "Forward,Forward EV / Sales,x,9.59,,35,,Consensus revenue" && csv.length === 11, "ratio CSV: " + csv.join(" | "));
    // fail-closed blank debt cells export as empty strings (never 0/NaN) and keep plain-English hover reasons
    var fh = document.createElement("div"), fwhy = "Debt left open: a second source (Yahoo Finance) reports materially higher debt for the same period.";
    document.body.appendChild(fh);
    var fa = { currency: "USD", accounting_standard: "US GAAP", as_of: "2026-09-26", period: "annual",
      metrics: [metric("ev_ebitda", "Valuation", "EV / EBITDA", "x"), metric("roic", "Capital efficiency", "ROIC", "pct"), metric("roe", "Capital efficiency", "ROE", "pct"), metric("debt_equity", "Financial health", "Debt / equity", "x")],
      results: [row("FY", "2026-09-26", { ev_ebitda: null, roic: null, roe: 25, debt_equity: null, why: { ev_ebitda: fwhy, roic: fwhy, debt_equity: fwhy } })],
      forward: { basis: "GAAP", columns: [{ key: "FY+1E", period_ending: "2027-09-30", eps_analysts: 10, revenue_analysts: 10, thin: false }],
        rows: [{ key: "forward_ev_sales", label: "EV / Sales", unit: "x", formula: "f", values: [null] }] } };
    var fg = T.statement(fh, { kind: "ratios", answer: fa, data: fa.results, period: "annual", memo: {} });
    var fcsv = fg.toCSV(",").split("\r\n");
    ok(fcsv[1] === "Valuation,EV / EBITDA,x," && fcsv[2] === "Capital efficiency,ROIC,%," && fcsv[3] === "Capital efficiency,ROE,%,25" && fcsv[4] === "Financial health,Debt / equity,x," && fcsv[7] === "Forward,Forward EV / Sales,x,,10,Consensus revenue",
      "fail-closed blank debt ratios export empty cells, never 0: " + fcsv.join(" | "));
    var evTd = fh.querySelector("tr.rg-row").querySelectorAll("td")[1];
    ok(evTd && evTd.textContent === "–" && evTd.title === fwhy, "blank debt cell shows dash and carries plain-English reason: " + (evTd && (evTd.textContent + "|" + evTd.title)));
    fh.remove();
    g.tv.setFilter("equity");
    ok(g.names() === "Debt / equity", "a filter finds folded ratios");
    g.button("debt_equity").click();
    ok(g.host.querySelectorAll(".rg-chart").length === 1 && !g.host.querySelector(".rg-fwd"), "and their history opens under the filter");
    g.button("debt_equity").click();
    g.tv.setFilter("");
    [].filter.call(g.host.querySelectorAll(".stmt-bar .chip"), function (c) { return c.textContent === "Quarterly"; })[0].click();
    ok(picked === "quarter", "Annual / Quarterly");
    g.host.remove();
    // quarters: the twelve months stay a column of their own, never a point beside single quarters
    var qp = T.ratioPeriods([{ period: "LTM", period_ending: "2026-09-26", pe: 38 }, { period: "Q", period_ending: "2026-09-26", pe: 35, net_margin: 28 }, { period: "Q", period_ending: "2026-06-27", pe: 34, net_margin: 27 }], "quarter");
    ok(qp.map(function (p) { return p.label; }).join() === "LTM (Sep 2026),Sep 2026,Jun 2026" && T.ratioHistory(answer.metrics[2], qp).map(function (h) { return h.value; }).join() === "27,28", "quarterly: twelve months, then the quarters");
    var qh = document.createElement("div"), qa = Object.assign({}, answer, { period: "quarter", results: answer.results.map(function (r) { return Object.assign({}, r, { period: r.period === "LTM" ? "LTM" : "Q" }); }) });
    var qg = T.statement(qh, { kind: "ratios", answer: qa, data: qa.results, period: "quarter", memo: {} });
    function toneOf(k) { return qg.baseRows.filter(function (r) { return r._metric && r._metric.key === k; })[0]._fmt.trend.hist.better; }
    ok(toneOf("net_margin") === null && toneOf("eps") === null && toneOf("roic") === "up" && toneOf("debt_equity") === "down", "a quarter against another season has no better side; returns over twelve months and debt do");
    ok(T.historyLine([4, 5, null], { better: "down" }).getAttribute("data-tone") === "flat", "no verdict when the newest period has no figure");
    // no multiple of the past (BRK-B): the forward P/E is shown all the same
    var bh = document.createElement("div"), ba = Object.assign({}, answer, { metrics: answer.metrics.slice(1) });
    T.statement(bh, { kind: "ratios", answer: ba, data: ba.results, period: "annual", memo: {} });
    ok(bh.querySelector("tr.rg-sec .rg-btn").lastChild.textContent === "Valuation" && !!bh.querySelector(".rg-fwd"), "forward multiples without a trailing one");
    ok(T.statement(document.createElement("div"), { kind: "ratios", answer: {}, data: [] }).baseRows.length === 0, "an empty answer draws nothing");
  })();

  // ---- the earnings call reader (transcript.js): what is asked for, what is shown, what is exported
  await (async function () {
    function row(turn, section, speaker, speech, more) { return Object.assign({ turn: turn, section: section, speaker: speaker, speech: speech }, more); }
    var yahoo = { symbol: "TST", company: "Testco", call: { key: "2026Q4 2026-11-02", title: "Q4 FY2026", date: "2026-11-02", from: "yahoo" }, as_of: "2026-11-02", status: "ok",
      sources: [{ name: "Yahoo Finance", detail: "earnings call transcript (Quartr)", url: "https://finance.yahoo.com/x" }], notes: ["Q4 FY2026 call of 2026-11-02."],
      quarters: ["2026Q4 2026-11-02", "2026Q2 2026-04-30"], quarters_missing: ["2026Q3 2026-07-30 Post Call"],
      listen: [{ name: "Yahoo Finance", url: "https://finance.yahoo.com/quote/TST/earnings-calls/" }, { name: "Bad", url: "javascript:alert(1)" }],
      results: [row(1, "Prepared remarks", "Olga Operator", "Welcome to the call.", { role: null, company: null, at: "0:00:00" }),
        row(2, "Prepared remarks", "Ada Chief", "The margin rose. <img src=x onerror=alert(1)>", { role: "CEO", company: "Testco", at: "0:01:01" }),
        row(2, "Prepared remarks", "Ada Chief", "=SUM(1) it\u2019s a second margin.", { role: "CEO", company: "Testco", at: null }),
        row(3, "Q&A", "Ann Question", "What about the MARGIN?", { role: "Analyst", company: "Broker", at: "0:09:00" }),
        row(4, "Q&A", "Ada Chief", "Fine.", { role: "CEO", company: "Testco", at: "0:09:30" })] };
    var archive = { symbol: "TST", company: "Testco", call: { key: "2026Q2 2026-04-30", title: "Q2 FY2026", date: "2026-04-30", from: "archive" }, as_of: "2026-04-30", status: "ok",
      sources: [{ name: "DefeatBeta" }], notes: [], quarters: yahoo.quarters, quarters_missing: yahoo.quarters_missing, listen: [],
      results: [row(1, null, null, "Hello."), row(2, null, "Ada Chief", "Bye.")] };
    var gap = { symbol: "TST", call: { key: "2026Q3 2026-07-30 Post Call", title: "Q3 FY2026 (Post Call)", date: "2026-07-30", from: null }, as_of_na: "No transcript", sources: [], notes: ["No text of the Q3 call."],
      quarters: yahoo.quarters, quarters_missing: yahoo.quarters_missing, listen: yahoo.listen, results: [] };

    var names = T.transcriptCalls(yahoo).map(function (o) { return o.label; });
    ok(names.join("|") === "Q4 FY2026 · 2026-11-02|Q3 FY2026 · 2026-07-30 · Post Call · no text|Q2 FY2026 · 2026-04-30", "the picker lists every call by date and marks the ones without text (" + names.join("|") + ")");
    var pick = { symbol: "TST", report: "", call: "2026Q2 2026-04-30" };
    ok(T.transcriptReport(pick, { symbol: "tst", report: "" }) === pick.call && T.transcriptReport(pick, { symbol: "OTH", report: "" }) === "" &&
      T.transcriptReport(pick, { symbol: "TST", report: "2026-07-30" }) === "2026-07-30" && T.transcriptReport("odd", { symbol: "TST", report: "" }) === "" && T.transcriptReport(null, { symbol: "TST" }) === undefined,
      "a call picked in the card gives way to another company and to a report picked for the tab");

    var host = document.createElement("div"), keep = {}, picked = [], counts = [];
    host.style.cssText = "position:fixed;left:0;top:0;width:900px;height:240px;display:flex";
    document.body.appendChild(host);
    function open(env) { host.textContent = ""; return T.transcript(host, { env: env, symbol: "TST", keep: keep, onPick: function (v) { picked.push(v); }, onCount: function (t) { counts.push(t); } }); }
    function click(text) { Array.prototype.filter.call(host.querySelectorAll("button"), function (b) { return b.textContent === text; })[0].click(); }
    function speech() { return Array.prototype.map.call(host.querySelectorAll(".tr-turn p"), function (p) { return p.textContent; }); }
    try {
      var view = open(yahoo);
      ok(speech().length === 5 && !host.querySelector("img") && /<img src=x/.test(host.textContent), "every paragraph, as text and never as HTML");
      ok(host.querySelectorAll(".tr-turn").length === 4 && Array.prototype.map.call(host.querySelectorAll("h4"), function (h) { return h.textContent; }).join() === "Prepared remarks,Questions and answers", "one block per turn, one heading per part");
      ok(/CEO · Testco/.test(host.textContent) && host.querySelectorAll("time").length === 4, "role, company and time where the source gives them");
      ok(host.querySelector(".tr-src").textContent === "Yahoo / Quartr" && host.querySelectorAll(".tr-listen a").length === 1 && host.querySelector(".tr-listen a").rel === "noopener noreferrer", "source badge, and only web links to listen");
      click("Q&A");
      ok(speech().join("|") === "What about the MARGIN?|Fine." && counts[counts.length - 1] === "2 of 5 paragraphs" && /Ann Question/.test(view.toText()) && !/Olga/.test(view.toText()), "one part, on the page and in the export");
      click("All");
      var find = host.querySelector(".tr-find"), press = function (shift) { find.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", shiftKey: !!shift, cancelable: true, bubbles: true })); };
      find.value = "margin"; press();
      var count = host.querySelector(".tr-count");
      ok(host.querySelectorAll("mark").length === 3 && count.textContent === "1 of 3" && host.querySelector("mark.on").textContent === "margin", "matches in any case, the first one current (" + count.textContent + ")");
      press(true);
      ok(count.textContent === "3 of 3" && host.querySelector("mark.on").textContent === "MARGIN", "Shift+Enter goes back, around the end");
      host.querySelector('button[title^="Next match"]').click();
      ok(count.textContent === "1 of 3" && host.querySelectorAll("mark.on").length === 1, "and the button forward");
      find.value = "it's a  second"; press();
      ok(host.querySelectorAll("mark").length === 1, "straight or curly quotes, any spacing");
      find.value = "(.*"; press();
      ok(host.querySelectorAll("mark").length === 0 && count.textContent === "No match", "what is typed is never a pattern");
      find.value = ""; press();
      ok(!host.querySelector("mark") && count.textContent === "" && speech().length === 5, "an empty search shows the call as it was");
      var csv = view.toCSV(",").split("\r\n");
      ok(csv[0] === "turn,section,speaker,role,company,at,speech" && csv.length === 6 && /,'=SUM\(1\)/.test(csv[3]), "CSV: every column the source has, and no formula runs");
      ok(/^Testco Q4 FY2026 earnings call 2026-11-02/.test(view.toText()) && /Ada Chief, CEO, Testco \[0:01:01\]:/.test(view.toText()), "text: the call, then who speaks");
      var speaker = host.querySelectorAll(".tr-bar .dd-btn")[1];
      speaker.click();
      var opts = document.querySelectorAll("#pop-root .opt");
      ok(opts.length === 4 && /Ada Chief, CEO/.test(opts[1].textContent), "speakers by how much they say");
      opts[1].dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
      ok(speech().length === 3 && keep.speaker === "Ada Chief", "one speaker");

      keep.q = "margin"; open(yahoo); keep.speaker = ""; open(yahoo); host.querySelector(".tr-search button").click();
      ok(host.querySelector(".tr-count").textContent === "3 of 3", "back from no match is the last one"); keep.q = "";
      var tab = Array.prototype.filter.call(host.querySelectorAll(".ptabs button"), function (b) { return b.textContent === "Q&A"; })[0];
      tab.focus(); tab.click();
      ok(document.activeElement === tab && tab.getAttribute("aria-pressed") === "true", "the part pressed keeps the focus"); click("All");
      keep.speaker = "Ada Chief"; keep.part = "Q&A"; open(Object.assign({}, yahoo, { symbol: "OTH" }));
      ok(!keep.speaker && !keep.part && speech().length === 5, "a speaker or a part does not follow to another company with the same quarter and day");

      open(yahoo); keep.speaker = "Ada B. Chief"; open(yahoo);
      ok(!keep.speaker && speech().length === 5, "nor does a name the answer no longer has empty the page");
      keep.speaker = "Olga Operator"; keep.part = "Q&A"; open(yahoo);
      ok(!keep.speaker && speech().length === 2, "nor a speaker without a word in the part shown"); keep.part = "";
      open(yahoo); keep.speaker = "Ada Chief"; open(Object.assign({}, yahoo, { results: [row(1, null, null, "Hello."), row(2, null, "Ada Chief", "Bye.")] }));
      ok(!keep.speaker && speech().length === 2, "nor one speaker where there is no choice of speakers");
      view = open(archive);
      ok(!keep.speaker && !host.querySelector(".ptabs") && !host.querySelector("time") && host.querySelector(".tr-src").textContent === "DefeatBeta" && /Speaker not named/.test(host.textContent),
        "another call starts with everyone; an archive call shows no role, time or part it does not have");
      ok(view.toCSV(",").split("\r\n")[0] === "turn,speaker,speech", "nor in its CSV");
      view = open(gap);
      ok(!view.rows().length && /No text of the Q3 call/.test(host.textContent) && host.querySelector(".tr-listen a") && !host.querySelector(".tr-find") && !host.querySelector(".tr-src"), "a call without text says so and keeps the links");
      var pickerBtn = host.querySelector(".tr-bar .dd-btn");
      pickerBtn.click();
      document.querySelectorAll("#pop-root .opt")[2].dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true }));
      ok(picked[0] === "2026Q2 2026-04-30", "a pick names the call");
    } finally { T.closePop(); host.remove(); }

    // in a card: the pick is a view preference, a failure keeps the links, a newer call ends the pick
    var saved = window.fetch, asked = [], answer = yahoo, status = 200, report = { name: "Report", paramName: "report", value: "", resetWith: "Symbol" };
    var stage = document.createElement("div");
    stage.style.cssText = "position:fixed;left:0;top:0;width:900px;height:500px";
    document.body.appendChild(stage);
    var it = { uid: "tr-1", widgetId: "x_earnings_transcript", backend: "x", params: { symbol: "TST" }, groups: ["Report"] }, prefs = [];
    var def = { widgetId: "x_earnings_transcript", name: "Earnings call transcript", type: "table", endpoint: "/x/earnings_transcript", reader: "transcript", dynamicSource: true, source: ["Yahoo Finance"], refetchInterval: 3600000,
      data: { dataKey: "results" }, params: [{ paramName: "symbol", type: "text", value: "AAPL" }, { paramName: "report", type: "text", value: "" }] };
    var ctx = { item: it, def: def, backend: { id: "x", url: "", name: "x" }, scroller: document.body, groupOf: function (_, n) { return n === "report" ? report : null; }, groupsOf: function () { return [report]; },
      setGroup: function () {}, broadcast: function () {}, relayout: function () {}, onChange: function () { throw new Error("a pick is not an edit"); }, onRemove: function () {},
      setPref: function (item, k, v) { prefs.push(v); item[k] = v; } };
    window.fetch = async function (u, o) {
      if (String(u).indexOf("/x/earnings_transcript") < 0) return saved(u, o);
      asked.push(new URL(u, location.href).searchParams.get("report"));
      return { ok: status === 200, status: status, headers: new Headers(), text: async function () { return JSON.stringify(answer); } };
    };
    async function until(fn) { for (var i = 0; i < 100 && !fn(); i++) await new Promise(function (r) { setTimeout(r, 20); }); return fn(); }
    var hourly = null, pref0 = null, waits = [], every = window.setInterval;
    window.setInterval = function (fn, ms) { if (ms === 3600000) { hourly = fn; return 0; } return every.apply(window, arguments); };
    try { var card = T.widget(ctx); } finally { window.setInterval = every; }
    async function hour() { var n = asked.length; hourly(); await until(function () { return asked.length > n; }); await new Promise(function (r) { setTimeout(r, 60); }); }
    function choose(i) { card.node.querySelector(".tr-bar .dd-btn").click(); document.querySelectorAll("#pop-root .opt")[i].dispatchEvent(new MouseEvent("mousedown", { bubbles: true, cancelable: true })); }
    try {
      card.node.classList.add("max");
      stage.appendChild(card.node);
      card.check();
      ok(await until(function () { return card.node.querySelector(".tr-turn"); }) && asked[0] === null, "the newest call first");
      ok(!Array.prototype.some.call(card.node.querySelectorAll(".w-tools .w-filter"), Boolean), "the reader's search is the only one");
      answer = archive;
      choose(2);
      ok(await until(function () { return /Bye/.test(card.node.textContent); }) && asked[1] === "2026Q2 2026-04-30" && prefs[0].symbol === "TST" && prefs[0].newest === "2026Q4 2026-11-02", "a pick is asked for and kept as a view preference");
      answer = yahoo;
      choose(0);
      ok(await until(function () { return /Welcome/.test(card.node.textContent); }) && prefs[1].call === "2026Q4 2026-11-02" && asked[2] === "2026Q4 2026-11-02", "any call of the list can be picked, of two on one day too");
      var turn = card.node.querySelector(".tr-turn"), warned = function () { return /Auto-refresh failed/.test(card.node.textContent); };
      status = 500; await hour(); await hour();
      ok(warned() && card.node.querySelector(".tr-turn") === turn, "an hourly refresh that fails says so and leaves the page");
      Array.prototype.filter.call(card.node.querySelectorAll(".ptabs button"), function (b) { return b.textContent === "Q&A"; })[0].click();
      ok(warned() && !/Welcome/.test(card.node.textContent), "one part of the call: the warning stays with what is shown");
      turn = card.node.querySelector(".tr-turn");
      status = 200; await hour();
      ok(!warned() && card.node.querySelector(".tr-turn") === turn, "the next one that works takes the warning away, not the page");
      pref0 = it.call; it.call = null;                // nothing picked: the card is on the newest call
      answer = Object.assign({}, yahoo, { call: { key: "2027Q1 2027-02-01", title: "Q1 FY2027", date: "2027-02-01", from: "yahoo" }, quarters: ["2027Q1 2027-02-01"].concat(yahoo.quarters), results: [row(1, null, "Zed", "Brand new.")] });
      await hour();
      ok(card.node.querySelector(".tr-turn") === turn && /Another call can be read now/.test(card.node.textContent) && !warned(), "a new call never replaces the one being read: the footer says it is there");
      answer = gap; await hour();
      ok(card.node.querySelector(".tr-turn") === turn && warned(), "nor does an answer without the words");
      answer = yahoo; await hour();
      ok(card.node.querySelector(".tr-turn") === turn && !warned() && !/Another call can/.test(card.node.textContent), "and nothing is left to say when it is the same call again");
      it.call = pref0;
      answer = Object.assign({}, archive, { quarters: ["2026Q5 2026-12-20"].concat(archive.quarters) }); T.clearAllCaches(); choose(2);
      ok(await until(function () { return /Bye/.test(card.node.textContent); }) && it.call && it.call.newest === "2026Q5 2026-12-20", "a pick stands when its own answer lists a newer call than the card knew");
      answer = Object.assign({}, archive, { quarters: ["2027Q1 2027-02-01"].concat(archive.quarters) }); T.clearAllCaches(); await hour();
      ok(/Bye/.test(card.node.textContent) && it.call.call === "2026Q2 2026-04-30" && asked[asked.length - 1] === "2026Q2 2026-04-30", "a newer call found by the hourly refresh does not take away the call being read");
      ok(/Another call can be read now/.test(card.node.textContent), "and the footer says it is there, for a picked call too");
      answer = Object.assign({}, archive, { call: Object.assign({}, archive.call, { key: "2026Q3 2026-05-01", date: "2026-05-01" }) }); await hour();
      ok(/Bye/.test(card.node.textContent) && !/Another call can/.test(card.node.textContent) && !warned(), "the same call under another source's quarter and day is not another call, nor a failure");
      answer = Object.assign({}, answer, { quarters: ["2027Q1 2027-02-01", "2026Q3 2026-05-01"] }); it.call.newest = "2026Q4 2026-11-02"; await hour();
      ok(/Bye/.test(card.node.textContent) && /Another call can/.test(card.node.textContent), "a newer call beside it is still announced");
      var both = { key: "2026Q2 2026-04-30 Main", title: "Q2 FY2026", date: "2026-04-30", from: "archive" };
      answer = Object.assign({}, archive, { call: both, quarters: [both.key].concat(archive.quarters) }); await hour();
      ok(/Bye/.test(card.node.textContent) && /Another call can/.test(card.node.textContent), "two calls of one day that one answer lists are two");
      both = { key: "2026Q2 2026-04-29", title: "Q2 FY2026", date: "2026-04-29", from: "archive" };
      answer = Object.assign({}, archive, { call: both, quarters: archive.quarters.concat(both.key) }); await hour();
      ok(/Another call can/.test(card.node.textContent) && !warned(), "the main call of the day before, listed beside the one shown, is another call and no failure");
      answer = archive; await hour();
      turn = card.node.querySelector(".tr-turn"); it.call.newest = "2026Q4 2026-11-02";
      answer = Object.assign({}, archive, { quarters: ["2026Q4 2026-11-03 Post Call"].concat(archive.quarters) }); await hour(); await hour();
      ok(card.node.querySelector(".tr-turn") === turn && /Another call can be read now: choose it in the list/.test(card.node.textContent), "a second call of the newest report: the footer says to choose it, the page stays");
      card.node.querySelector(".tr-bar .dd-btn").click();
      ok(/Post Call(?! · no text)/.test(document.querySelector("#pop-root .opt").textContent), "and the list has it"); T.closePop();
      T.clearAllCaches(); card.refresh(true); await new Promise(function (r) { setTimeout(r, 100); });
      ok(it.call && it.call.call === "2026Q2 2026-04-30" && /Bye/.test(card.node.textContent) && !/Another call can/.test(card.node.textContent), "it does not end the pick, and is known from then on");
      answer = Object.assign({}, archive, { quarters: ["2027Q1 2026-11-03", "2026Q2 2026-04-30"] }); await hour();
      ok(!/Another call can/.test(card.node.textContent), "the newest call filed a day later is not a newer one");
      T.clearAllCaches(); card.refresh(true); await new Promise(function (r) { setTimeout(r, 100); });
      ok(it.call && it.call.call === "2026Q2 2026-04-30" && /Bye/.test(card.node.textContent), "and does not end the pick");
      answer = archive; await hour();
      var free = null, slow = window.fetch, n = asked.length; T.clearAllCaches();
      window.fetch = async function (u, o) { var r = await slow(u, o); if (String(u).indexOf("/x/earnings_transcript") >= 0) await new Promise(function (go) { free = go; }); return r; };
      card.refresh(true); await until(function () { return free; }); hourly();
      ok(asked.length === n + 1, "the hourly refresh does not cut into a load the user waits for");
      window.fetch = slow; free();
      ok(await until(function () { return /Bye/.test(card.node.textContent); }), "which ends as usual");
      var plain = ctx.setPref;                         // beside a desk a preference draws the card again at once
      ctx.setPref = function (item, k, v) { plain(item, k, v); card.rerender(); };
      report.value = "2026-04-30"; answer = archive; card.refresh(true);
      ok(await until(function () { return it.call === null; }) && card.node.querySelectorAll(".tr").length === 1, "one reader in the card");
      ctx.setPref = plain; it.call = { symbol: "TST", report: "", call: "2026Q2 2026-04-30", newest: "2026Q4 2026-11-02" };
      card.refresh(true);
      ok(await until(function () { return it.call === null && /Bye/.test(card.node.textContent); }) && asked[asked.length - 1] === "2026-04-30", "the report picked for the tab");   // the words stay while they are asked again
      ok(it.call === null, "which ends the pick");
      report.value = ""; it.call = { symbol: "TST", report: "", call: "2026Q2 2026-04-30", newest: "2026Q2 2026-04-30" }; asked.length = 0; answer = yahoo;
      card.refresh(true);
      ok(await until(function () { return it.call === null && /Welcome/.test(card.node.textContent); }) && asked[0] === "2026Q2 2026-04-30", "a call newer than any at the time of the pick ends the pick");
      await until(function () { return card.node.querySelector(".tr-turn"); });
      // a call without words yet: they come with an hourly refresh, and the call shown is never "another" one
      waits = [null, { symbol: "TST", report: "", call: "2026Q4 2026-11-02", newest: "2026Q2 2026-04-30" }];
      for (var w = 0; w < waits.length; w++) {
        it.call = waits[w]; T.clearAllCaches();
        answer = Object.assign({}, yahoo, { results: [], quarters: ["2026Q2 2026-04-30"], quarters_missing: ["2026Q4 2026-11-02"], notes: ["No text yet."] });
        card.refresh(true);
        await until(function () { return /No text yet/.test(card.node.querySelector(".tr-list") ? card.node.querySelector(".tr-list").textContent : ""); });
        answer = yahoo; await hour(); await hour();
        ok(/Welcome/.test(card.node.textContent) && !/Another call can/.test(card.node.textContent), "words that come later are shown, and not announced as another call (" + w + ")");
      }
      it.call = null; answer = yahoo; T.clearAllCaches(); card.refresh(true); await until(function () { return card.node.querySelector(".tr-turn"); });
      turn = card.node.querySelector(".tr-turn");
      var label = function () { return card.node.querySelector(".tr-bar .dd-btn").textContent; }, before = label();
      answer = Object.assign({}, yahoo, { results: [row(1, null, "Zed", "Corrected words.")] }); await hour();
      ok(card.node.querySelector(".tr-turn") === turn && /A revised text of this call can be read now/.test(card.node.textContent) && !/Another call can/.test(card.node.textContent), "corrected words of the same call wait for the reader");
      var corrected = answer; answer = null; await hour();
      ok(card.node.querySelector(".tr-turn") === turn && warned(), "an answer with nothing in it is a refresh that failed");
      answer = corrected; T.clearAllCaches(); card.refresh(true);
      ok(await until(function () { return /Corrected words/.test(card.node.textContent); }) && !/revised text/.test(card.node.textContent), "and are shown on a reload");
      // a second call of the day, listed without words at first, which the server then opens rather than this one
      answer = Object.assign({}, yahoo, { quarters_missing: ["2026Q4 2026-11-02 Main"] }); T.clearAllCaches(); card.refresh(true); await until(function () { return /Welcome/.test(card.node.textContent); });
      turn = card.node.querySelector(".tr-turn");
      answer = Object.assign({}, yahoo, { call: { key: "2026Q4 2026-11-02 Main", title: "Q4 FY2026 (Main)", date: "2026-11-02", from: "archive" }, quarters: ["2026Q4 2026-11-02 Main"].concat(yahoo.quarters), quarters_missing: [], results: [row(1, null, "Zed", "Main words.")] });
      await hour(); await hour();
      ok(card.node.querySelector(".tr-turn") === turn && /choose it in the list/.test(card.node.textContent) && label() === before, "a second call the server would open first: the page and the call named in the picker stay");
      card.node.querySelector(".tr-bar .dd-btn").click();
      ok(Array.prototype.some.call(document.querySelectorAll("#pop-root .opt"), function (o) { return /Main$/.test(o.textContent); }), "and the list no longer says it has no text"); T.closePop();
      // the newest call has no text: the one before is shown, and says so until the text is there
      var late = ["The newest call, Q1 FY2027 on 2027-02-01, has no text yet.", "Where the questions start is worked out here."], newer = { key: "2027Q1 2027-02-01", title: "Q1 FY2027", date: "2027-02-01", from: "yahoo" };
      answer = Object.assign({}, yahoo, { notes: late, quarters_missing: [newer.key] }); T.clearAllCaches(); card.refresh(true); await until(function () { return /has no text yet/.test(card.node.textContent); });
      answer = Object.assign({}, yahoo, { call: newer, quarters: [newer.key].concat(yahoo.quarters), quarters_missing: [], results: [row(1, null, "Zed", "Brand new.")] }); await hour();
      ok(/opens it/.test(card.node.textContent) && !/has no text yet/.test(card.node.textContent) && card.node.querySelector(".tr-note").textContent === late[1], "a note that the newest call has no text goes when it has, the others stay");
      T.clearAllCaches(); card.refresh(true); await until(function () { return /Brand new/.test(card.node.textContent); });
      answer = Object.assign({}, yahoo, { quarters_missing: [newer.key] }); await hour();
      card.node.querySelector(".tr-bar .dd-btn").click();
      ok(warned() && /Brand new/.test(card.node.textContent) && !/no text/.test(document.querySelector("#pop-root .opt").textContent), "an answer with an earlier report only does not mark the call on the page as without text"); T.closePop();
      var none = Object.assign({}, yahoo, { results: [], quarters: ["2026Q2 2026-04-30"], quarters_missing: ["2026Q4 2026-11-02"], notes: ["No text yet."] }), post = "2026Q4 2026-11-02 Post Call";
      function wordless() { return /No text yet/.test((card.node.querySelector(".tr-list") || {}).textContent || ""); }
      function opened() { return document.querySelectorAll("#pop-root .opt").length; }
      async function settle() { await new Promise(function (r) { setTimeout(r, 550); }); }                 // a list whose button is gone closes within 400 ms
      it.call = { symbol: "TST", report: "", call: "2026Q4 2026-11-02", newest: "2026Q2 2026-04-30" };
      answer = none; T.clearAllCaches(); card.refresh(true); await until(wordless);
      ok(!Array.prototype.some.call(card.node.querySelectorAll(".w-tools button"), function (b) { return b.getAttribute("aria-label") === "Export"; }), "nothing to export without words");
      card.node.querySelector(".tr-bar .dd-btn").click(); await hour(); await settle();
      ok(opened() === 2, "an hourly refresh leaves the list open on a call without words"); T.closePop();
      answer = Object.assign({}, yahoo, { quarters: [post, "2026Q4 2026-11-02", "2026Q2 2026-04-30"] }); await hour();
      ok(/Welcome/.test(card.node.textContent) && /choose it in the list/.test(card.node.textContent), "words that come together with a second call: both are told");
      await hour(); ok(/choose it in the list/.test(card.node.textContent), "and still an hour later");
      it.call = waits[1]; answer = none; T.clearAllCaches(); card.refresh(true); await until(wordless);
      answer = Object.assign({}, none, { quarters: ["2027Q1 2027-02-01", "2026Q2 2026-04-30"] }); await hour();
      ok(wordless() && /\u21bb opens it/.test(card.node.textContent), "a newer report beside a picked call that still has no words");
      it.call = null; answer = yahoo; T.clearAllCaches(); card.refresh(true); await until(function () { return card.node.querySelector(".tr-turn"); });
      turn = card.node.querySelector(".tr-turn");
      card.node.querySelector(".tr-bar .dd-btn").click();
      answer = Object.assign({}, yahoo, { notes: ["Which call this is cannot be told."], quarters: [post].concat(yahoo.quarters) }); await hour(); await settle();
      ok(card.node.querySelector(".tr-turn") === turn && card.node.querySelector(".tr-note").textContent === "Which call this is cannot be told.", "a note that comes later is shown above the same page");
      ok(opened() === 4, "and an open list of calls stays open, with the new call in it"); T.closePop();
      status = 404; answer = { error: { kind: "not_covered", message: "No earnings call transcript for TST." }, sources: [] };
      card.refresh(true);
      ok(await until(function () { return /Refresh failed/.test(card.node.textContent); }) && card.node.querySelector(".tr-turn"), "a refusal by hand leaves the call that is being read");
      report.value = "2026-04-30"; card.refresh(true);              // another report: there is no answer to keep
      ok(await until(function () { return card.node.querySelector(".msg .tr-listen a"); }) && card.node.querySelectorAll(".msg .tr-listen a").length === 2 && /No earnings call transcript/.test(card.node.textContent), "without an answer, the links to listen stay");
      ok(!card.node.querySelector(".msg .btn"), "nothing to go back to without a pick");
      report.value = ""; it.call = { symbol: "TST", report: "", call: "abc" }; card.refresh(true);
      ok(await until(function () { return card.node.querySelector(".msg .btn"); }), "a pick that fails offers the way back");
      status = 200; answer = yahoo; T.clearAllCaches();
      card.node.querySelector(".msg .btn").click();
      ok(await until(function () { return card.node.querySelector(".tr-turn"); }) && it.call === null, "and it works");
    } finally { window.fetch = saved; T.closePop(); card.destroy(); stage.remove(); }
  })();

  // ---- the filing reader (filing.js): contents, parts, search over sections, late answers, markup as text
  await (async function () {
    var AT = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/";
    function answer(section, find) {
      var said = { "0": [{ n: 1, kind: "h", level: 1, text: "Item 1. Business" }, { n: 2, kind: "p", text: "We make <b>pumps</b> under tariffs." }],
        "1": [{ n: 1, kind: "h", level: 1, text: "Item 7. Results" }, { n: 2, kind: "p", text: "Tariffs and more tariffs." },
          { n: 3, kind: "table", text: "x", rows: [{ c: ["", "2026", "2025"], b: true }, { c: ["Sales", "$1,234", "(56)"] }, { c: ["Total", "12", "7%"], b: true }] }] }[section || "1"];
      return { filing: { company: "Example Corp", form: "10-K", what: "Annual report", filed: "2026-11-03", period: "2026-09-26", index: AT + "i.htm" }, document: AT + "a.htm",
        documents: [{ value: AT + "a.htm", label: "Report" }, { value: AT + "e.htm", label: "Exhibit 21: Subsidiaries" }], sections: [{ value: "0", label: "Item 1. Business", chars: 9 }, { value: "1", label: "Item 7. Results", chars: 9 }],
        section: section || "1", quick: [{ value: "1", label: "Results explained", part: "mda" }, { value: "0", label: "Business", part: "business" }], results: said,
        found: find ? { q: find, hits: /tariffs/i.test(find) ? [{ section: "0", n: 1 }, { section: "1", n: 2 }] : [] } : null };
    }
    var host = document.createElement("div"), keep = {}, asked = [], hold = null, shown = [];
    host.style.cssText = "position:fixed;left:0;top:0;width:1200px;height:500px;display:flex;flex-direction:column";
    document.body.appendChild(host);
    function open(params) { host.textContent = ""; return T.filing(host, { env: answer(), params: params || { symbol: "EXC" }, keep: keep, onCount: function () {}, onShown: function (j) { shown.push(j.section); },
      load: async function (more) { asked.push(more); var j = answer(more.section, more.find); if (hold) await hold; return j; } }); }
    function text() { return host.querySelector(".fil-text").textContent; }
    function count() { return host.querySelector(".tr-count").textContent; }
    async function tick() { await new Promise(function (r) { setTimeout(r, 0); }); }
    try {
      var view = open(), nav = host.querySelectorAll(".fil-nav button");
      ok(nav.length === 2 && nav[1].getAttribute("aria-current") === "true" && /Item 7/.test(text()) && /Example Corp · 10-K/.test(host.textContent) && /filed 2026-11-03/.test(host.textContent), "the filing, its contents and the section shown");
      var cells = Array.prototype.map.call(host.querySelectorAll("tr"), function (r) { return r.className + ":" + Array.prototype.map.call(r.children, function (c) { return c.tagName + (c.className ? "." + c.className : ""); }).join(","); });
      ok(cells.join("|") === "head:TH,TH.num,TH.num|:TD,TD.num,TD.num|sum:TD,TD.num,TD.num", "years head a table, figures stand right, totals stand out: " + cells.join("|"));
      nav[0].click(); await tick();
      ok(asked[0].section === "0" && /under tariffs/.test(text()) && !host.querySelector(".fil-text b") && /<b>pumps<\/b>/.test(text()), "another section; markup in a filing stays text");
      ok(document.activeElement === host.querySelector(".fil-nav .on"), "the contents keep the focus for the keyboard");
      ok(T.filingAsk(keep, { symbol: "EXC" }).section === "0" && T.filingAsk(keep, { symbol: "OTH" }).section === undefined && T.filingAsk(keep, { symbol: "EXC", url: AT + "b.htm" }).section === undefined,
        "the section is remembered for this company's report, not for another company or filing");
      var find = host.querySelector(".tr-find");
      function enter(shift) { find.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", shiftKey: !!shift, bubbles: true, cancelable: true })); }
      find.value = "Tariffs"; enter(); await tick();
      ok(asked[1].find === "Tariffs" && asked[1].section === "0" && count() === "1 of 3" && host.querySelectorAll("mark.on").length === 1, "a search starts in the section being read: " + count());
      enter(); await tick();
      ok(asked[2].section === "1" && count() === "2 of 3" && /Item 7/.test(text()), "Enter goes on into the next section: " + count());
      enter(); ok(count() === "3 of 3" && asked.length === 3, "and within it without asking");
      enter(true); enter(true); await tick(); ok(count() === "1 of 3" && /Item 1/.test(text()), "Shift+Enter goes back: " + count());
      find.value = "zebra"; enter(); await tick(); ok(count() === "No match" && !host.querySelector("mark") && host.querySelector(".tr-search .icon-btn").disabled, "nothing found is said");
      find.value = ""; enter(); await tick();
      var free; hold = new Promise(function (r) { free = r; });
      host.querySelectorAll(".fil-nav button")[1].click(); host.querySelectorAll(".fil-nav button")[0].click();
      var n = shown.length; free(); hold = null; await tick(); await tick();
      ok(shown.length === n + 1 && /Item 1/.test(text()), "of two picks in a row the later one counts");
      ok(/^Example Corp 10-K filed 2026-11-03\r\nItem 1\. Business\r\nhttps:/.test(view.toText()), "the copied text says what it is and where it is from");
      host.textContent = "";
      var none = T.filing(host, { env: { results: [], notes: ["Keine AG does not file with the SEC."] }, params: { symbol: "NONE.SW" }, keep: {}, load: function () {}, onCount: function () {}, onShown: function () {} });
      ok(none.empty && /does not file/.test(host.textContent) && !host.querySelector("input"), "a company that does not file: one sentence, no empty tools");
    } finally { host.remove(); }
  })();

  // ---- AI: lazy ai.js, DOM-only markdown, the panel and desks that never edit the saved layout,
  // Save as dashboard as the one explicit save, Settings with masked keys. Every /api/ai and /api/keys call is answered here.
  await (async function () {
    ok(!T.ai && !document.querySelector('script[src*="/static/ai.js"]'), "cold start: ai.js is not loaded and has no script tag");
    var aiBtn = document.getElementById("btn-ai"), keysBtn = document.getElementById("btn-keys");
    ok(aiBtn && keysBtn && T.desks && aiBtn.getAttribute("aria-expanded") === "false" && typeof T.loadAI === "function" && typeof T.getScreenContext === "function" && typeof T.getContextTargets === "function", "top bar: AI Chat and Keys buttons, lazy loader; desks are part of the page");
    function tick(ms) { return new Promise(function (r) { setTimeout(r, ms || 0); }); }
    async function until(fn, ms) { for (var w = 0; w < (ms || 2000) / 20; w++) { if (fn()) return true; await tick(20); } return !!fn(); }
    var origFetch = window.fetch, calls = [], posts = {}, statePuts = 0, keepCur = T.S.cur && T.S.cur.id, keepTab = T.S.tabId, keepConfirm = T.confirm;
    var MD = "## Apple\nRevenue was **$391.0B** and gross margin 46.2% per [SEC](https://www.sec.gov/edgar).";
    var at = MD.indexOf("46.2%");
    var brief = { id: "b1", kind: "brief", markdown: MD, verification: { verified: ["$391.0B"], unverified: [{ raw: "46.2%", start: at, end: at + 5, value: 46.2 }], checked: 2 },
      allowed_urls: ["https://www.sec.gov/edgar"], x: 0, y: 0, w: 20, h: 8 };
    var chart = { id: "g1", kind: "chart", title: "Revenue <b>bold</b>", chart_type: "bar", x_field: "year", y_fields: ["revenue"], rows: [{ year: "2024", revenue: 391 }, { year: "2025", revenue: 416 }],
      source_tool: "financials", tool_call_id: "t1", sources: [{ name: "SEC", detail: "10-K" }], as_of: "2025-09-27", currency: "USD", x: 0, y: 8, w: 20, h: 10 };
    var table = { id: "t1", kind: "table", title: "Margins", columns: ["year", "gross_margin"], rows: [{ year: "2024", gross_margin: 46.2 }, { year: "2025", gross_margin: -1.5 }],
      sources: [{ name: "SEC" }], as_of: "2025-09-27", currency: "USD", x: 20, y: 12, w: 20, h: 8 };
    var card = { id: "c1", kind: "card", backend: "x", widgetId: "x_snapshot", params: { symbol: "AAPL" }, title: "Snapshot", coverage: "ok", x: 20, y: 0, w: 20, h: 12 };
    var ws = { id: "ws1", v: 1, title: "Apple check", created: 1, updated: 2, can_undo: false, can_redo: false, cards: 1, chat: [], items: [brief, card, chart, table] };
    function wsCopy() { return JSON.parse(JSON.stringify(ws)); }
    var STATUS = { config: { mode: "local", cli: "tool-a", cli_model: "", cli_effort: "", saved_models: { "acp:tool-b": { cli_model: "gpt-gone", cli_effort: "" } }, local_provider: "ollama", local_endpoint: "", local_model: "", private_only: true, byok_provider: "openrouter", byok_model: "", byok_base_url: "", cloud_notice_accepted: false, allowed_providers: ["local:ollama"] },
      connected: true, active_provider: "local:ollama",
      modes: ["acp", "local", "byok"], clis: [{ id: "tool-a", label: "Tool A", available: true, state: "checking", version: "", models: [], next: {}, command: "tool-a", note: "print mode" },
        { id: "tool-b", label: "Tool B", available: false, state: "checking", version: "", models: [], next: {}, command: "tool-b", note: "app-server" }], cli_efforts: ["", "low", "high"], byok_providers: ["openrouter", "groq", "custom"],
      local_providers: ["ollama", "lmstudio"], cloud_notice: "Questions go to the provider.", local_note: "Runs on this computer.", active_turns: [],
      limits: { cards: 8, items: 16, steps: 10, tool_calls: 30, timeout_s: 180 }, keys: [{ provider: "openrouter", label: "OpenRouter", configured: true, last4: "9876" }] };
    var KEYS = { keys: [
      { id: "fred", env_name: "FRED_API_KEY", label: "FRED", description: "Free key", signup_url: "https://fred.stlouisfed.org/docs/api/api_key.html", tier: "free", is_secret: true, configured: true, last4: "1234", needs_restart: false },
      { id: "bad", env_name: "X_API_KEY", label: "X data", description: "", signup_url: "javascript:alert(1)", tier: "paid", is_secret: true, configured: false, last4: "", needs_restart: true },
      { id: "tt", env_name: "TRADIER_ACCOUNT_TYPE", label: "Tradier account type", description: "", signup_url: "", tier: "paid", is_secret: false, configured: true, last4: "", value: "sandbox", needs_restart: false }],
      ai_keys: [{ provider: "openrouter", label: "OpenRouter", configured: true, last4: "9876" }, { provider: "groq", label: "Groq", configured: false, last4: "" }], restart_needed: true };
    var TOOLS = [{ id: "tool-a", label: "Tool A", available: true, state: "ready", version: "2.1.357", where: "the tool's own installer", next: {}, command: "tool-a", note: "",
        models: [{ id: "default", name: "Default", hint: "Best for most work", efforts: ["low", "high"], "default": true }, { id: "opus", name: "Opus 9", hint: "Deep work", efforts: ["low", "high", "newlevel"], "default": false },
          { id: "haiku", name: "Haiku 9", hint: "", efforts: [], "default": false }] },
      { id: "tool-b", label: "Tool B", available: false, state: "signed_out", version: "0.180.0", where: "the copy inside the desktop app", command: "tool-b", note: "", models: [],
        next: { text: "Sign in with your own account.", command: "tool-b login", action: "signin" } }];
    var EXPORT_ID = "user:apple-check-ab12", SAVED_ID = null;
    var finalText = "Revenue rose to $416.2B, margin 99.9%. See [docs](https://evil.example/q).";
    var fAt = finalText.indexOf("99.9%");
    var chatTurn = 0, holdConfig = null;
    function sse() {
      chatTurn++;
      if (chatTurn === 2) {
        var acpText = "event: turn\ndata: " + JSON.stringify({ turn_id: "turn-2", workspace_id: "ws1", mode: "acp" }) + "\n\n"
          + "event: tool\ndata: " + JSON.stringify({ name: "Run mcp_libre-terminal_market_board", status: "pending", tool_call_id: "acp-1" }) + "\n\n"
          + "event: tool\ndata: " + JSON.stringify({ name: "market_board", status: "running" }) + "\n\n"
          + "event: tool\ndata: " + JSON.stringify({ name: "market_board", status: "done", tool_call_id: "t1" }) + "\n\n"
          + "event: tool\ndata: " + JSON.stringify({ name: "Run mcp_libre-terminal_market_board", status: "completed", tool_call_id: "acp-1" }) + "\n\n"
          + "event: notice\ndata: " + JSON.stringify({ message: "The saved model “old” is not available any more." }) + "\n\n"
          + "event: final\ndata: " + JSON.stringify({ text: "Market board checked.", verification: { verified: [], unverified: [], checked: 0 },
            allowed_urls: [], links_removed: 0, sources: [], tool_calls: 1, stopped: null }) + "\n\n"
          + "event: done\ndata: " + JSON.stringify({ turn_id: "turn-2", cancelled: false }) + "\n\n";
        var b2 = new TextEncoder().encode(acpText), p2 = 0;
        return new ReadableStream({ pull: function (c) { if (p2 >= b2.length) { c.close(); return; } c.enqueue(b2.slice(p2, p2 + 13)); p2 += 13; } });
      }
      var added = wsCopy(); added.v = 2; added.items.push({ id: "b2", kind: "brief", markdown: "Second brief — ok", verification: { verified: [], unverified: [], checked: 0 }, allowed_urls: [], x: 0, y: 18, w: 40, h: 4 });
      var text = ": stream open\n\nevent: turn\ndata: " + JSON.stringify({ turn_id: "turn-1", workspace_id: "ws1", mode: "local" }) + "\n\n"
        + "event: tool\ndata: " + JSON.stringify({ name: "Run mcp__libre-terminal__get_financials", status: "in_progress", tool_call_id: "c-1" }) + "\n\n: ping\n\n"
        + "event: tool\r\ndata: " + JSON.stringify({ name: "mcp__libre-terminal__get_financials", status: "completed", tool_call_id: "c-1" }) + "\r\n\r\n"
        + "event: tool\ndata: " + JSON.stringify({ name: "get_snapshot", status: "running", tool_call_id: "c-2" }) + "\n\n"
        + "event: workspace\ndata: " + JSON.stringify({ workspace: added }) + "\n\n"
        + "event: text\ndata: " + JSON.stringify({ delta: "Revenue rose — " }) + "\n\n"
        + "event: final\ndata: " + JSON.stringify({ text: finalText, verification: { verified: ["$416.2B"], unverified: [{ raw: "99.9%", start: fAt, end: fAt + 5, value: 99.9 }], checked: 2 },
          allowed_urls: [], links_removed: 0, sources: [{ name: "SEC", detail: "10-K" }], tool_calls: 2, stopped: null, workspace: added }) + "\n\n"
        + "event: done\ndata: " + JSON.stringify({ turn_id: "turn-1", cancelled: false }) + "\n\n";
      var bytes = new TextEncoder().encode(text), pos = 0;
      return new ReadableStream({ pull: function (c) { if (pos >= bytes.length) { c.close(); return; } c.enqueue(bytes.slice(pos, pos + 7)); pos += 7; } });
    }
    function json(obj, code) { return Promise.resolve(new Response(JSON.stringify(obj), { status: code || 200, headers: { "Content-Type": "application/json" } })); }
    window.fetch = function (u, opts) {
      var su = String(u), m = (opts && opts.method) || "GET", body = opts && typeof opts.body === "string" ? opts.body : null;
      calls.push(m + " " + su);
      if (body) posts[su] = body;
      if (m === "PUT" && su.indexOf("/api/state") === 0) { statePuts++; return json({ rev: T.S.state._rev }); }        // counted, never written
      if (su.indexOf("/x/snapshot") >= 0) return json("Apple Inc. snapshot");
      if (su === "/api/ai/status") return json(STATUS);
      if (su === "/api/ai/tools") return json({ clis: TOOLS });
      if (su === "/api/ai/config" && holdConfig) {
        var held = holdConfig, conf = JSON.parse(body).config;
        return new Promise(function (res) { held.answer = function () { res(json({ ok: true, config: conf, connected: false })); }; });
      }
      if (su === "/api/ai/tools/report") return json({ report: "Tool B: installed, not signed in" });
      if (su === "/api/ai/tools/window") return json({ ok: true, opened: true });
      if (su === "/api/ai/tools/path") return json({ error: { message: "There is no file at that path." } }, 400);
      if (su === "/api/ai/models") return json(JSON.parse(body).mode === "local" ? { state: "listed", message: "", models: [{ id: "m-small", name: "m-small" }, { id: "m-large", name: "m-large" }] }
        : { state: "no_key", message: "Add the key first.", models: [] });
      if (su === "/api/ai/workspaces" && m === "GET") return json({ workspaces: [{ id: "ws1", title: ws.title, updated: 2, items: ws.items.length }] });
      if (su === "/api/ai/workspaces/ws1") return json({ workspace: wsCopy() });
      if (su === "/api/ai/workspaces/ws1/update") {
        var b = JSON.parse(body || "{}");
        ws.items = ws.items.filter(function (it) { return (b.remove || []).indexOf(it.id) < 0; }); ws.v++; ws.can_undo = true;
        if (b.title) ws.title = b.title;
        return json({ ok: true, workspace: wsCopy() });
      }
      if (su === "/api/ai/workspaces/ws1/to_dashboard") return json({ ok: true, id: EXPORT_ID, dashboard: { id: EXPORT_ID, name: "Apple check", description: "", source: "user",
        tabs: [{ id: "main", name: "Workspace", items: [{ uid: "ai-c1", widgetId: "x_snapshot", backend: "x", params: { symbol: "AAPL" }, title: "Snapshot", x: 0, y: 0, w: 20, h: 12, groups: [] }]
          .concat([brief, chart].map(function (b) { return { uid: "ai-" + b.id, widgetId: "ai_block", backend: "ai", title: b.title || "Summary", params: {}, groups: [], block: b, x: b.x, y: b.y + 12, w: b.w, h: b.h }; })) }],
        groups: [], aiWorkspace: "ws1" }, left: [], thinned: [] });
      if (su === "/api/ai/workspaces/ws-dcf1") return json({ workspace: { id: "ws-dcf1", v: 1, title: "AAPL DCF", created: 3, updated: 4, can_undo: false, can_redo: false, cards: 0, chat: [], items: [] } });
      if (su === "/api/ai/workspaces/ws-dcf2") return json({ workspace: { id: "ws-dcf2", v: 1, title: "MSFT DCF", created: 5, updated: 6, can_undo: false, can_redo: false, cards: 0, chat: [], items: [] } });
      if (su === "/api/ai/context-preview") return json({ preview_id: "projected", destination: { provider: "local:ollama" },
        history: [], screen: JSON.parse(body).context, evidence: JSON.parse(body).context ? "Card selection" : "", desk: "Current desk" });
      if (su === "/api/ai/chat") {
        var reqBody = {};
        try { reqBody = JSON.parse(body || "{}"); } catch (e) {}
        if (reqBody.message === "trigger-429") return json({ error: { message: "Too many active turns" } }, 429);
        if (reqBody.message === "dcf-1") {
          var enc = new TextEncoder();
          var dcf1Stream = new ReadableStream({ start: function (c) {
            c.enqueue(enc.encode("event: turn\ndata: " + JSON.stringify({ turn_id: "t-dcf1", workspace_id: "ws-dcf1", mode: "local" }) + "\n\n"));
            window._finishDcf1 = function () {
              c.enqueue(enc.encode("event: final\ndata: " + JSON.stringify({ text: "AAPL DCF complete.", verification: { verified: [], unverified: [], checked: 0 }, allowed_urls: [], links_removed: 0, sources: [], tool_calls: 0, stopped: null,
                workspace: { id: "ws-dcf1", v: 2, title: "AAPL DCF", created: 3, updated: 7, can_undo: false, can_redo: false, cards: 0, chat: [], items: [] } }) + "\n\n"));
              c.enqueue(enc.encode("event: done\ndata: " + JSON.stringify({ turn_id: "t-dcf1", cancelled: false }) + "\n\n"));
              c.close();
            };
          } });
          return Promise.resolve(new Response(dcf1Stream, { status: 200, headers: { "Content-Type": "text/event-stream" } }));
        }
        if (reqBody.message === "dcf-2") {
          var enc2 = new TextEncoder();
          var t2 = "event: turn\ndata: " + JSON.stringify({ turn_id: "t-dcf2", workspace_id: "ws-dcf2", mode: "local" }) + "\n\n"
            + "event: final\ndata: " + JSON.stringify({ text: "MSFT DCF complete.", verification: { verified: [], unverified: [], checked: 0 }, allowed_urls: [], links_removed: 0, sources: [], tool_calls: 0, stopped: null,
              workspace: { id: "ws-dcf2", v: 2, title: "MSFT DCF", created: 5, updated: 8, can_undo: false, can_redo: false, cards: 0, chat: [], items: [] } }) + "\n\n"
            + "event: done\ndata: " + JSON.stringify({ turn_id: "t-dcf2", cancelled: false }) + "\n\n";
          return Promise.resolve(new Response(new ReadableStream({ start: function (c) { c.enqueue(enc2.encode(t2)); c.close(); } }), { status: 200, headers: { "Content-Type": "text/event-stream" } }));
        }
        return Promise.resolve(new Response(sse(), { status: 200, headers: { "Content-Type": "text/event-stream" } }));
      }
      if (su === "/api/ai/cancel") return json({ ok: true, cancelled: true });
      if (su === "/api/keys") return json(m === "POST" ? Object.assign({ ok: true, changed: ["FRED_API_KEY"], ai_changed: [], needs_restart: true }, KEYS) : KEYS);
      return origFetch(u, opts);
    };
    var TEST_CARD_DASH = "user:ai-card-test";
    try {
      T.S.state.dashboards[TEST_CARD_DASH] = { id: TEST_CARD_DASH, name: "AI Card Test", description: "", source: "user", groups: [],
        tabs: [{ id: "main", name: "Main", items: [{ uid: "live-c1", widgetId: "x_snapshot", backend: "x", params: { symbol: "AAPL" }, title: "Apple Snapshot", x: 0, y: 0, w: 20, h: 10, groups: [] }] }] };
      T.openDashboard(TEST_CARD_DASH, "main");
      await tick(800);                                 // a save scheduled by an earlier check has gone out
      statePuts = 0;
      var before = JSON.stringify(T.S.state), cardsBefore = T.S.cards.length;
      aiBtn.click();
      ok(await until(function () { return !!(T.ai && document.getElementById("ai-drawer")); }, 4000), "the AI button loads ai.js on demand and opens the drawer");
      ok(document.querySelectorAll('script[src*="/static/ai.js"]').length === 1 && aiBtn.getAttribute("aria-expanded") === "true", "one script tag after the click; button marked open");
      var drawer = document.getElementById("ai-drawer");
      ok(drawer.parentElement === document.getElementById("app") && !!drawer.querySelector(".ai-grip-dock"), "drawer: mounted inside #app (push layout, not overlay) with resize grip");
      ok(await until(function () { return /Open the desk \(4\)/.test(drawer.querySelector(".ai-preview").textContent); }), "drawer: a way to the desk it writes to, with its number of blocks");

      // DOM-only markdown: hostile input stays text, links only on the allowlist, unverified figures flagged
      var hostile = "<script>alert(1)</script>\n<img src=x onerror=alert(1)>\n[x](javascript:alert(1))\n![exfil](https://evil.example/a.png)\n[link](https://evil.example/q)\n"
        + "<iframe src=https://evil.example></iframe>\n[SEC](https://www.sec.gov/edgar) shows 12.5% growth";
      var ua = hostile.indexOf("12.5%");
      var node = T.ai.renderMarkdownSafe(hostile, { unverified: [{ raw: "12.5%", start: ua, end: ua + 5 }] }, ["https://www.sec.gov/edgar"]);
      var links = [].slice.call(node.querySelectorAll("a"));
      ok(!node.querySelector("script, img, iframe, object, embed, svg"), "markdown: no script, img, iframe, object, embed or svg element");
      ok(links.length === 1 && links[0].href === "https://www.sec.gov/edgar" && links[0].target === "_blank" && links[0].rel === "noopener noreferrer", "markdown: only the allowlisted https link is a link");
      ok(!links.some(function (a) { return /^javascript:|evil\.example/.test(a.getAttribute("href")); }) && !/evil\.example/.test(links.map(function (a) { return a.href; }).join()), "markdown: no javascript: or untrusted host links");
      ok(/<script>alert\(1\)<\/script>/.test(node.textContent) && node.querySelector(".ai-unverified").textContent === "12.5%" && /1 old figure flag/.test(node.textContent), "markdown: tags shown as text; unverified figure highlighted and counted");
      var md2 = T.ai.renderMarkdownSafe("# Title\n- one **bold**\n- two *it* `code`\n1. first\n\nPara", null, null);
      ok(md2.querySelector("h3") && md2.querySelectorAll("ul li").length === 2 && md2.querySelector("ol li") && md2.querySelector("strong") && md2.querySelector("em") && md2.querySelector("code") && md2.querySelector("p"), "markdown: headings, lists, bold, italic, code, paragraphs");
      ok(T.ai._test.safeUrl("http://www.sec.gov/") === null && T.ai._test.safeUrl("https://user:pw@www.sec.gov/") === null && T.ai._test.safeUrl("https://evil.example/", ["https://evil.example/"]) === "https://evil.example/", "safe URL: https only, no credentials, turn allowlist honoured");
      var evs = [], sp = T.ai._test.sseParser(function (n, d) { evs.push(n + "=" + d); });
      sp.push("event: a\nda"); sp.push("ta: {\"x\":1}\n\n: ping\n\nevent: b\r"); sp.push("\ndata: 1\r\ndata: 2\r\n\r\n"); sp.end();
      ok(evs.join("|") === "a={\"x\":1}|b=1\n2", "SSE parser: split chunks, CRLF, comments and multi-line data");
      function kept(w) { T.desks.take(Object.assign({ rev: 1, title: "Kept", updated: 1 }, w), false, true); }
      kept({ id: "ws-reload", chat: [
        { role: "user", text: "Check revenue", context_label: "Card: Financials" },
        { role: "assistant", text: "Revenue was $999bn.", unverified: ["$999bn"] }
      ], items: [] });
      T.ai._test.state().wsId = "ws-reload"; delete T.ai._test.state().chats["ws-reload"];
      T.ai._test.state().panels.forEach(function (p) { p.paintChat(); });
      ok(drawer.querySelector(".ai-msg.bot .ai-unverified") && drawer.querySelector(".ai-msg.bot .ai-unverified").textContent === "$999bn",
        "reloaded chat keeps unverified highlight from raw array");
      ok(drawer.querySelector(".ai-msg.user .ai-msg-ctx-pill") && drawer.querySelector(".ai-msg.user .ai-msg-ctx-pill").textContent === "Card: Financials" && !/\[Tagged/.test(drawer.querySelector(".ai-msg.user").textContent),
        "reloaded user message renders clean context_label pill without raw tagged text");

      // rich markdown: GFM table (alignment, exact unverified offsets inside a cell, copy as TSV, hostile cells inert)
      var TBL = "Peers:\n\n| Ticker | Name | Margin | P/E |\n| :--- | :---: | ---: | --- |\n| **AAPL** | Apple `a\\|b` | 46.2% | 31.5x |\n"
        + "| <script>alert(1)</script> | [x](javascript:alert(1)) | 12.5% | 24.0x |\n\nAfter.";
      var tAt = TBL.indexOf("12.5%");
      var tn = T.ai.renderMarkdownSafe(TBL, { unverified: [{ raw: "12.5%", start: tAt, end: tAt + 5 }] }, null);
      var tw = tn.querySelector(".ai-md-table-wrap"), mths = tn.querySelectorAll("th"), mtds = tn.querySelectorAll("tbody td");
      ok(tw && tw.querySelector(".ai-md-table-scroll table") && mths.length === 4 && mtds.length === 8 && mths[0].classList.contains("al-left") && mths[1].classList.contains("al-center")
        && mths[2].classList.contains("al-right") && mths[3].classList.contains("al-right") && tn.querySelectorAll("p").length === 2, "markdown table: header, cells and :--- / :---: / ---: alignment (numeric column auto-right)");
      ok(mtds[0].querySelector("strong") && mtds[0].textContent === "AAPL" && mtds[1].querySelector("code") && mtds[1].querySelector("code").textContent === "a|b" && mtds[2].classList.contains("num"),
        "markdown table: inline formatting, escaped pipe inside code, numeric cells tabular");
      var mflag = mtds[6].querySelector(".ai-unverified");
      ok(mflag && mflag.textContent === "12.5%" && tn.querySelectorAll(".ai-unverified").length === 1 && /1 old figure flag/.test(tn.textContent), "markdown table: the unverified figure is flagged at its exact offset inside its cell");
      ok(!tn.querySelector("script, img, a") && mtds[4].textContent === "<script>alert(1)</script>" && /^x\)?$/.test(mtds[5].textContent), "markdown table: script and javascript: cells stay inert text");
      var clip = [];
      Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: function (s) { clip.push(s); return Promise.resolve(); } } });
      try {
        var tcopy = tw.querySelector(".ai-md-copy");
        tcopy.click();
        await tick(20);
        var tsv = String(clip[0] || "").split("\n");
        ok(tsv.length === 3 && tsv[0] === "Ticker\tName\tMargin\tP/E" && tsv[1] === "AAPL\tApple a|b\t46.2%\t31.5x" && tcopy.textContent === "Copied", "markdown table: Copy table puts clean TSV on the clipboard");
        // blockquote, nested lists, strikethrough, h6, code block, bare URLs
        var RICH = "> Quoted **view** 7.5%\n> second line\n\n- top\n  - child ~~old~~ new\n    1. deep\n- next\n\n#### Small\n\n```python\nprint('<b>')\n```\n"
          + "See https://www.sec.gov/edgar/x. and https://evil.example/y";
        var qAt = RICH.indexOf("7.5%");
        var rn = T.ai.renderMarkdownSafe(RICH, { unverified: [{ raw: "7.5%", start: qAt, end: qAt + 4 }] }, null);
        ok(rn.querySelector("blockquote strong") && rn.querySelector("blockquote .ai-unverified") && rn.querySelector("blockquote .ai-unverified").textContent === "7.5%"
          && rn.querySelectorAll("blockquote br").length === 1 && /second line/.test(rn.querySelector("blockquote").textContent), "markdown: blockquote groups > lines with inline formatting and exact highlight");
        var topUl = rn.querySelector(".ai-md > ul");
        ok(topUl && topUl.children.length === 2 && topUl.children[0].querySelector(":scope > ul > li > ol > li") && topUl.children[0].querySelector(":scope > ul > li > ol > li").textContent === "deep"
          && topUl.children[0].querySelector("del").textContent === "old" && topUl.children[1].textContent === "next", "markdown: nested bullet and ordered lists, strikethrough");
        var cblock = rn.querySelector(".ai-code-block");
        ok(rn.querySelector("h6") && cblock && cblock.querySelector(".ai-code-lang").textContent === "python" && cblock.querySelector("pre code").textContent === "print('<b>')" && !cblock.querySelector("b"),
          "markdown: h6, fenced code block with a safe language label and code as text");
        cblock.querySelector(".ai-code-copy").click();
        await tick(20);
        ok(clip[clip.length - 1] === "print('<b>')" && cblock.querySelector(".ai-code-copy").textContent === "Copied", "markdown: code block Copy button");
        var bareLinks = rn.querySelectorAll("a");
        ok(bareLinks.length === 1 && bareLinks[0].href === "https://www.sec.gov/edgar/x" && bareLinks[0].rel === "noopener noreferrer" && /evil\.example\/y/.test(rn.textContent),
          "markdown: bare https URLs link only when safe; others stay text");
        var nest = T.ai.renderMarkdownSafe("[see https://www.sec.gov/a and **b**](https://www.sec.gov/edgar) then [](https://www.sec.gov/edgar)", null, null);
        var nLinks = nest.querySelectorAll("a");
        ok(nLinks.length === 2 && !nest.querySelector("a a") && nLinks[0].href === "https://www.sec.gov/edgar" && nLinks[0].textContent === "see https://www.sec.gov/a and b"
          && nLinks[0].querySelector("strong") && nLinks[1].href === "https://www.sec.gov/edgar" && nLinks[1].textContent === "https://www.sec.gov/edgar",
          "markdown: bare URLs and links inside a link label stay text (no nested <a>); an empty label shows the href itself");

        // live streaming markdown, smart auto-scroll, collapsible tool trace
        var A0 = T.ai._test.state(), chatLog = drawer.querySelector(".ai-log"), jumpBtn = drawer.querySelector(".ai-jump");
        var sMsgs = A0.chats["ws-reload"];
        for (var q = 0; q < 30; q++) sMsgs.push({ role: "user", text: "Question " + q + "\nline two\nline three", tools: [] });
        var liveMsg = { role: "assistant", text: "**Bold** start\n- item", tools: [{ id: "c1", ids: ["c1"], name: "company_financials", status: "running", detail: "AAPL · income", ms: null }], live: true };
        sMsgs.push(liveMsg);
        A0.panels.forEach(function (p) { p.paintChat(); });
        var liveNode = [].slice.call(drawer.querySelectorAll(".ai-msg.bot")).pop();
        ok(liveNode.querySelector(".ai-md.streaming strong") && liveNode.querySelector(".ai-md li") && liveNode.querySelector(".ai-stream-dot") && liveNode.querySelector(".ai-tool-chip.running")
          && /company financials · AAPL · income/.test(liveNode.querySelector(".ai-live-status").textContent), "streaming: live markdown with a pulsing status of the active tool and its detail");
        ok(chatLog.scrollHeight > chatLog.clientHeight + 100 && chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 60 && jumpBtn.classList.contains("hidden"), "auto-scroll: a long chat opens at the bottom");
        chatLog.scrollTop = 0;
        chatLog.dispatchEvent(new Event("scroll"));
        liveMsg.text += "\n\nMore streamed text " + new Array(60).join("word ");
        T.ai._test.paintLast("ws-reload"); T.ai._test.paintLast("ws-reload");
        ok(!/More streamed/.test(drawer.textContent), "streaming: repaints are coalesced");
        await tick(150);
        ok(/More streamed/.test(drawer.textContent) && chatLog.scrollTop < 5 && !jumpBtn.classList.contains("hidden"), "auto-scroll: reading earlier output is not interrupted; a Latest button appears");
        jumpBtn.click();
        ok(chatLog.scrollHeight - chatLog.scrollTop - chatLog.clientHeight < 60 && jumpBtn.classList.contains("hidden"), "auto-scroll: Latest jumps to the bottom");
        liveMsg.live = false; liveMsg.tools[0].status = "done"; liveMsg.tools[0].ms = 1200;
        liveMsg.tools.push({ name: "get_quote", status: "error", detail: "MSFT", ms: 600, message: "Upstream timeout" });
        liveMsg.final = { text: liveMsg.text, verification: null, allowed_urls: [], sources: [] };
        T.ai._test.paintLast("ws-reload", true);
        var finNode = [].slice.call(drawer.querySelectorAll(".ai-msg.bot")).pop(), trTog = finNode.querySelector(".ai-trace-toggle"), trBody = finNode.querySelector(".ai-trace-body");
        ok(trTog && /^2 tools · 1\.8s · 1 failed/.test(trTog.textContent) && trBody.classList.contains("hidden") && !finNode.querySelector(".ai-live-status, .ai-md.streaming"), "trace: a finished turn collapses to '2 tools · 1.8s'");
        trTog.click();
        var trRows = trBody.querySelectorAll(".ai-trace-row");
        ok(!trBody.classList.contains("hidden") && trRows.length === 2 && trRows[0].querySelector(".ai-trace-detail").textContent === "AAPL · income" && trRows[0].querySelector(".ai-trace-ms").textContent === "1.2s"
          && trRows[1].classList.contains("error") && trRows[1].querySelector(".ai-trace-ms").textContent === "600 ms" && trRows[1].querySelector(".ai-trace-err").textContent === "Upstream timeout", "trace: expands to status, name, detail, duration and error");
        var cpy = finNode.querySelector(".ai-copy-btn");
        cpy.click();
        await tick(20);
        ok(cpy.textContent === "Copied" && /More streamed/.test(clip[clip.length - 1]), "message actions: Copy shows a Copied confirmation");
        var errNode = T.ai._test.messageNode({ role: "assistant", text: "", tools: [], error: "Provider failed" }, { onRetry: function () {} });
        ok(errNode.querySelector(".ai-retry-btn") && !T.ai._test.messageNode({ role: "assistant", text: "ok", tools: [], final: { text: "ok" } }, { onRetry: function () {} }).querySelector(".ai-retry-btn"),
          "message actions: Retry only on an errored or cancelled answer");
        ok(T.ai._test.messageNode({ role: "assistant", text: "x", tools: [], final: { text: "x", verification: { checked: 3, verified_n: 3, unverified: [] } } }).querySelector(".ai-pill").title === "Old check recorded 3 of 3 figures",
          "verification pill counts verified_n");
        // a saved chat: tools, sources, allowed_urls and verification ({checked, verified_n, unverified: [raw]}) come back
        kept({ id: "ws-hyd", chat: [
          { role: "user", text: "Margins?" },
          { role: "assistant", text: "Gross margin was 46.2% and revenue $1.0B per https://www.sec.gov/a.", tools: [{ id: "t9", name: "mcp__libre-terminal__company_financials", detail: "AAPL · income", ms: 900, error: false },
            { id: "t10", name: "calc", detail: "2 calcs", ms: 300, error: true }], sources: [{ name: "SEC", detail: "10-K" }], allowed_urls: ["https://www.sec.gov/a"],
            unverified: ["$1.0B"], verification: { checked: 3, verified_n: 2, unverified: ["$1.0B"] } }
        ], items: [] });
        A0.wsId = "ws-hyd"; delete A0.chats["ws-hyd"];
        A0.panels.forEach(function (p) { p.paintChat(); });
        var hyd = [].slice.call(drawer.querySelectorAll(".ai-msg.bot")).pop();
        ok(hyd && hyd.querySelector(".ai-unverified") && hyd.querySelector(".ai-unverified").textContent === "$1.0B" && /^No figure evidence saved. Old flags: 1$/.test(hyd.querySelector(".ai-pill.warn").textContent)
          && /2 of 3/.test(hyd.querySelector(".ai-pill.warn").title) && hyd.querySelector(".ai-src-pill") && hyd.querySelector("a[href='https://www.sec.gov/a']")
          && /^2 tools · 1\.2s · 1 failed/.test(hyd.querySelector(".ai-trace-toggle").textContent) && hyd.querySelectorAll(".ai-trace-row").length === 2
          && /company financials/.test(hyd.querySelector(".ai-trace-row").textContent), "hydrated chat: saved tools, sources, links and verification render like a live answer");
      } finally {
        delete navigator.clipboard;
      }
      delete T.ai._test.state().chats["ws-hyd"]; delete T.ai._test.state().chats["ws-reload"];

      // canvas blocks: KPI strip, formatted and sortable table, upgraded charts (renderItem and saved blocks)
      var F = T.aiBlocks._test.fmtValue;
      ok(F(3440, "bn_usd") === "$3,440.0B" && F(391035, "mn_usd") === "$391,035M" && F(391035000000, "usd_compact") === "$391.0B" && F(3.44e12, "usd_compact") === "$3.44T"
        && F(450.2e6, "usd_compact") === "$450.2M" && F(12400, "usd_compact") === "$12.4K" && F(-1234.5, "usd") === "-$1,234.50" && F(15.3, "percent") === "15.3%"
        && F(0.153, "fraction_pct") === "15.3%" && F(-25, "bp") === "-25 bp" && F(24.5, "multiple") === "24.5x" && F(5.2, "delta_pct") === "+5.2%" && F(-25, "delta_bp") === "-25 bp"
        && F(0.012, "delta_fraction_pct") === "+1.2%" && F(12.5, "currency", "EUR") === "€12.50" && F(1234.4, "int") === "1,234" && F(null, "usd") === "—", "fmtValue: declared units, never guessed");
      var KPI = { id: "k1", kind: "kpi", title: "Apple KPIs", tiles: [
        { label: "Market cap", value: 3440, format: "bn_usd" },
        { label: "Revenue", value: 391035000000, format: "usd_compact", delta: 5.2, delta_format: "delta_pct", sub: "FY2024" },
        { label: "Gross margin", value: 0.25, format: "fraction_pct", delta: -0.012, delta_format: "delta_fraction_pct" },
        { label: "Dividend", value: null, note: "Not reported in the bound answer." }],
        sources: [{ name: "SEC" }], as_of: "2025-09-27", x: 0, y: 0, w: 40, h: 4 };
      var kr = T.aiBlocks._test.bodyOf(KPI);
      var kvals = [].map.call(kr.node.querySelectorAll(".ai-kpi-value"), function (e) { return e.textContent; }).join("|");
      ok(kr.node.classList.contains("ai-kpi-strip") && kvals === "$3,440.0B|$391.0B|25.0%|—" && kr.node.querySelector(".ai-kpi-delta.pos").textContent === "+5.2%"
        && kr.node.querySelector(".ai-kpi-delta.neg").textContent === "-1.2%" && /FY2024/.test(kr.node.textContent) && /Not reported/.test(kr.node.textContent),
        "kpi strip: declared formats, signed colored deltas, missing value as —");
      var KCUR = { id: "k2", kind: "kpi", title: "Mixed", currency: "USD", tiles: [
        { label: "SAP price", value: 12.5, format: "currency", currency: "EUR", delta: 1.5, delta_format: "currency", delta_currency: "GBP" },
        { label: "Siemens price", value: 3, format: "currency", currency: "EUR", delta: -2, delta_format: "currency" },
        { label: "Fallback", value: 7, format: "currency", delta: 1, delta_format: "currency" }], sources: [], x: 0, y: 0, w: 40, h: 4 };
      var kcr = T.aiBlocks._test.bodyOf(KCUR);
      var kcv = [].map.call(kcr.node.querySelectorAll(".ai-kpi-value"), function (e) { return e.textContent; }).join("|");
      var kcd = [].map.call(kcr.node.querySelectorAll(".ai-kpi-delta"), function (e) { return e.textContent; }).join("|");
      ok(kcv === "€12.50|€3.00|$7.00" && kcd === "+£1.50|-€2.00|+$1.00", "kpi strip: per-tile currency and delta_currency win over the strip currency (" + kcv + " / " + kcd + ")");
      var TB = { id: "t2", kind: "table", title: "Peers", columns: ["ticker", "pe", "chg"], column_labels: { pe: "P/E" }, column_formats: { pe: "multiple", chg: "delta_pct" },
        rows: [{ ticker: "MSFT", pe: 35.1, chg: 1.2 }, { ticker: "AAPL", pe: 31.5, chg: -0.8 }, { ticker: "GOOGL", pe: 22.4, chg: 0.5 }, { ticker: "Peer median", pe: 31.5, chg: 0.5, _pin: true }],
        sort_by: "pe", sort_dir: "desc", sources: [{ name: "SEC" }], as_of: "2025-09-27" };
      var trr = T.aiBlocks._test.bodyOf(TB), tths = trr.node.querySelectorAll("th");
      function firstCol() { return [].map.call(trr.node.querySelectorAll("tbody tr"), function (r) { return r.firstChild.textContent; }).join(","); }
      ok(tths.length === 3 && tths[1].querySelector(".ai-th-label").textContent === "P/E" && tths[1].classList.contains("sorted") && /▼/.test(tths[1].textContent)
        && trr.node.querySelector("tbody td:nth-child(2)").textContent === "35.1x" && trr.node.querySelector("td.pos").textContent === "+1.2%" && trr.node.querySelector("td.neg").textContent === "-0.8%"
        && firstCol() === "MSFT,AAPL,GOOGL,Peer median" && trr.node.querySelector("tbody tr:last-child").classList.contains("pin"), "table: column labels, declared formats, delta colors, stored sort shown");
      tths[1].click();
      ok(firstCol() === "GOOGL,AAPL,MSFT,Peer median" && /▲/.test(tths[1].textContent), "table: a header click sorts; the pinned peer row stays last");
      tths[0].click();
      ok(firstCol() === "AAPL,GOOGL,MSFT,Peer median" && !/[▲▼]/.test(tths[1].textContent), "table: text column sort keeps the pinned row at the bottom");
      var CS = T.aiBlocks._test.chartSpec;
      var combo = CS({ kind: "chart", chart_type: "combo", x_field: "year", y_fields: ["revenue"], y2_fields: ["margin"],
        rows: [{ year: "2023", revenue: 383, margin: 0.44 }, { year: "2024", revenue: 391, margin: 0.46 }], y_format: "bn_usd", y2_format: "fraction_pct", y_label: "Revenue <i>", y2_label: "Margin",
        extra_series: [{ label: "Peer <b>avg</b>", axis: "y2", series_type: "line", points: [["2023", 0.4], ["2024", 0.41]] }],
        ref_lines: [{ value: 0.45, label: "Target <script>", axis: "y2" }, { value: 385, label: "Median", axis: "y1" }] });
      ok(combo.data[0].type === "bar" && !combo.data[0].yaxis && combo.data[1].type === "scatter" && combo.data[1].mode === "lines" && combo.data[1].yaxis === "y2"
        && combo.layout.yaxis2 && combo.layout.yaxis2.side === "right" && combo.layout.yaxis2.overlaying === "y" && combo.layout.yaxis2.tickformat === ".1~%" && combo.layout.yaxis.ticksuffix === "B",
        "chart combo: bars on y1, lines on a right y2 axis with declared tick formats");
      var exTr = combo.data[2];
      ok(exTr && exTr.name === "Peer bavg/b" && exTr.yaxis === "y2" && exTr.x.join() === "2023,2024" && exTr.y.join() === "0.4,0.41", "chart: extra_series points on their axis; label without tags");
      var annTxt = combo.layout.annotations.map(function (a) { return a.text; }).join("|");
      ok(combo.layout.shapes.length === 2 && combo.layout.shapes[0].yref === "y2" && combo.layout.shapes[0].line.dash === "dash" && combo.layout.shapes[1].yref === "y" && combo.layout.annotations[0].yref === "y2"
        && combo.layout.annotations[0].x === 1 && !/[<>]/.test(annTxt + combo.layout.yaxis.title.text) && /^Target script · 45\.0%\|Median · \$385\.0B$/.test(annTxt), "chart: ref_lines as dashed shapes with right-edge labels, no tags");
      var stacked = CS({ chart_type: "stacked_bar", x_field: "q", y_fields: ["a", "b"], rows: [{ q: "Q1", a: 1, b: 2 }] });
      ok(stacked.layout.barmode === "stack" && stacked.data.length === 2 && stacked.data.every(function (t) { return t.type === "bar"; }) && !stacked.layout.yaxis2, "chart: stacked_bar stacks bars");
      var scat = CS({ chart_type: "scatter", x_field: "pe", y_fields: ["growth"], label_field: "ticker", size_field: "cap", rows: [{ pe: 30, growth: 5, ticker: "AAPL", cap: 3400 }, { pe: 25, growth: 9, ticker: "<b>X</b>", cap: 100 }] });
      ok(scat.data[0].mode === "markers+text" && scat.data[0].text.join() === "AAPL,bX/b" && Array.isArray(scat.data[0].marker.size) && scat.data[0].marker.size[0] > scat.data[0].marker.size[1] && scat.layout.hovermode === "closest",
        "chart: scatter with point labels and bubble sizes");
      var fiscal = CS({ chart_type: "bar", x_field: "d", y_fields: ["v"], rows: [{ d: "2023-12-30", v: 1 }, { d: "2024-12-28", v: 2 }] }).layout.xaxis;
      ok(fiscal.ticktext.join() === "Dec 2023,Dec 2024" && fiscal.tickvals.join() === "2023-12-30,2024-12-28", "chart: bars of periods are named by the month the period ends in");
      ok(!CS({ chart_type: "line", x_field: "d", y_fields: ["v"], rows: [{ d: "2023-12-30", v: 1 }, { d: "2024-12-28", v: 2 }] }).layout.xaxis.tickvals
        && !CS({ chart_type: "bar", x_field: "d", y_fields: ["v"], rows: [{ d: "2024-12-27", v: 1 }, { d: "2024-12-28", v: 2 }] }).layout.xaxis.tickvals, "chart: lines and bars of days keep the usual axis");
      // a text says which of the blocks it was written from show something else now
      var sText = { uid: "ai-b9", block: { kind: "brief", basis: { g9: { sig: "a", title: "Sales" }, c9: { params: { symbol: "AAPL", n: 5 }, title: "Snapshot" } } } }, sChart = { uid: "ai-g9", block: { kind: "chart", sig: "a" } },
        sCard = { uid: "ai-c9", widgetId: "x_snapshot", backend: "x", params: { n: "5", symbol: "AAPL", extra: "" }, groups: [] };
      ok(!T.deskStale(sText, [sText, sChart, sCard]).length, "basis: the same figures and settings, written another way, are not a change");
      sChart.block.sig = "b"; ok(T.deskStale(sText, [sText, sChart, sCard]).map(function (x) { return x.title + x.gone; }).join() === "Salesfalse", "basis: a chart with other data is named");
      sCard.params.symbol = "MSFT"; ok(T.deskStale(sText, [sText, sCard]).map(function (x) { return x.title + x.gone; }).join() === "Salestrue,Snapshotfalse", "basis: a removed chart and a card on another company are named");
      ok(!T.deskStale({ uid: "ai-b1", block: { kind: "brief" } }, []).length, "basis: a text of 1.9 claims nothing");
      var sbox = document.createElement("div");
      var sview = T.aiBlocks.renderSavedBlocks(sbox, [KPI, TB, chart], null);
      ok(sbox.querySelector(".ai-grid.saved .ai-kpi .ai-kpi-value").textContent === "$3,440.0B" && sbox.querySelector(".ai-table th.sorted") && sbox.querySelector(".ai-chart") && /Source: SEC · as of 2025-09-27/.test(sbox.querySelector(".ai-kpi .ai-foot").textContent), "saved blocks: KPI strip, table and chart render from a saved dashboard");
      sview.destroy();
      T.ai._test.state().wsId = "ws1"; T.ai._test.state().panels.forEach(function (p) { p.paint(); });

      // card-level context tagging: default off, card-header tag button, direct card click in pick mode, structured context payload
      ok(document.body.classList.contains("ai-drawer-open"), "drawer open sets body.ai-drawer-open");
      ok(T.getScreenContext().dashboard && T.getScreenContext().mode === "screen" && JSON.stringify(T.getScreenContext()).search(/api_?key|token/i) < 0, "screen context: dashboard and cards, no secrets");
      var targets = T.getContextTargets();
      ok(targets && targets.dashboard && targets.tab && Array.isArray(targets.cards) && targets.cards.length >= 1, "context targets: lists live cards on the active tab");
      var firstCard = targets.cards.filter(function (c) { return c.node && c.node.querySelector(".w-ai-tag"); })[0] || targets.cards[0];
      var cardCtx = T.getScreenContext({ mode: "cards", cardIds: [firstCard.uid] });
      ok(cardCtx.mode === "cards" && cardCtx.cards.length === 1 && cardCtx.cards[0].uid === firstCard.uid && !cardCtx.cards[0].node, "card-scoped context returns only the tagged card spec without DOM nodes");
      var fsPill = drawer.querySelector(".ai-ctx-pill");
      ok(fsPill && /Full screen/.test(fsPill.textContent) && !fsPill.classList.contains("on"), "context defaults to off (no context overdose)");
      // card-header tag button toggles card context & .ai-tagged class
      var tagBtn = firstCard.node && firstCard.node.querySelector(".w-ai-tag");
      ok(!!tagBtn && firstCard.node.dataset.uid === String(firstCard.uid), "live card exposes data-uid and header .w-ai-tag button");
      tagBtn.click();
      ok(firstCard.node.classList.contains("ai-tagged") && tagBtn.classList.contains("on") && T.ai._test.state().ctxMode === "cards", "clicking .w-ai-tag tags card and sets .ai-tagged");
      // direct card click in pick mode untags then re-tags, Escape exits pick mode
      var pickBtn = drawer.querySelector(".ai-pick-btn");
      pickBtn.click();
      ok(document.body.classList.contains("ai-picking") && !drawer.querySelector(".ai-pick-hint").classList.contains("hidden"), "Pick cards enters pick mode with hint");
      firstCard.node.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
      ok(!firstCard.node.classList.contains("ai-tagged") && T.ai._test.state().ctxMode === "none", "direct card click in pick mode untags a tagged card");
      firstCard.node.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true }));
      ok(firstCard.node.classList.contains("ai-tagged") && T.ai._test.state().ctxMode === "cards", "direct card click in pick mode tags a card");
      document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      ok(!document.body.classList.contains("ai-picking"), "Escape exits pick mode cleanly");
      drawer.querySelector(".ai-input").value = "How is Apple doing?";
      drawer.querySelector(".ai-compose .btn.primary").click();
      ok(await until(function () { return document.querySelector(".ai-share .primary"); }) && !posts["/api/ai/chat"], "first send waits for review");
      document.querySelector(".ai-share .primary").click();
      ok(await until(function () { return !T.ai._test.state().turn && /Open the desk \(5\)/.test(drawer.querySelector(".ai-preview").textContent); }, 4000), "chat: the turn completes and the desk's new block arrives live");
      var sent = JSON.parse(posts["/api/ai/chat"] || "{}");
      ok(sent.preview_id === "projected" && sent.workspace_id === "ws1" && sent.message === "How is Apple doing?" && sent.context && sent.context.mode === "cards" && sent.context.cards.length === 1 && sent.context.cards[0].uid === firstCard.uid,
        "chat: sends clean message and structured card context separately");
      var bot = [].slice.call(drawer.querySelectorAll(".ai-msg.bot")).pop();
      var doneChips = bot ? bot.querySelectorAll(".ai-tool-chip.done") : [];
      var stuckChips = bot ? bot.querySelectorAll(".ai-tool-chip.running, .ai-tool-chip.pending") : [];
      ok(bot && doneChips.length === 2 && stuckChips.length === 0 && /get financials/.test(doneChips[0].textContent) && !/mcp__/.test(doneChips[0].textContent),
        "chat: tool chips normalize completed/in_progress, strip prefixes, and finalize stuck running chips");
      ok(T.ai._test.normToolStatus("failed") === "error" && T.ai._test.normToolStatus("denied") === "error" && T.ai._test.normToolStatus("completed") === "done",
        "tool status normalization maps failed/denied to error and completed to done");
      ok(bot && bot.querySelector(".ai-unverified").textContent === "99.9%" && bot.querySelector(".ai-pill.warn") && bot.querySelector(".ai-src-pill") && bot.querySelector(".ai-copy-btn"),
        "chat: unverified figure, verification pill, sources and copy button");
      ok(!bot.querySelector("a"), "chat: a link off the allowlist is plain text");

      // ACP + bridge 4-event sequence deduplicates into 1 tool chip
      drawer.querySelector(".ai-input").value = "Check market board";
      drawer.querySelector(".ai-compose .btn.primary").click();
      ok(await until(function () { return !T.ai._test.state().turn && drawer.querySelectorAll(".ai-msg.bot").length >= 2; }, 4000), "chat: second ACP turn completes");
      var bot2 = [].slice.call(drawer.querySelectorAll(".ai-msg.bot")).pop();
      var chips2 = bot2 ? bot2.querySelectorAll(".ai-tool-chip") : [];
      ok(chips2.length === 1 && chips2[0].classList.contains("done") && /market board/.test(chips2[0].textContent),
        "ACP + bridge 4-event sequence produces exactly 1 done chip (no duplicate)");
      ok(bot2 && /“old” is not available any more/.test((bot2.querySelector(".ai-model-note") || {}).textContent || ""), "a model that was replaced is said above the answer");

      // the desk as a page of the terminal: four kinds of block, the live card is the real one
      var away = [T.S.cur.id, T.S.tabId], main = document.getElementById("canvas");
      function blockNode(uid) { var c = T.S.cards.find(function (x) { return x.item.uid === uid; }); return c && c.node; }
      function head(words) { return [].filter.call(document.querySelectorAll("#topbar button"), function (b) { return b.textContent === words || b.getAttribute("aria-label") === words; })[0]; }
      await T.desks.open("ws1");
      ok(await until(function () { return T.S.cards.length === 5 && blockNode("ai-b1").querySelector(".ai-md") && blockNode("ai-g1").querySelector(".ai-plot"); }), "desk: every block is a card of the page");
      ok(blockNode("ai-b1").querySelector(".ai-unverified") && blockNode("ai-b1").querySelector("a[href='https://www.sec.gov/edgar']"), "desk: a text with its unverified figure and allowlisted source link");
      ok(blockNode("ai-c1").querySelector(".w-title") && T.resolveDef("x", "x_snapshot"), "desk: a live card is the terminal's own card");
      ok(blockNode("ai-t1").querySelector("td.num.neg") && /SEC.*data as of 2025-09-27.*USD/.test(blockNode("ai-t1").querySelector(".w-foot").textContent), "desk: table with right-aligned numbers and its source, date and currency");
      var plot = blockNode("ai-g1").querySelector(".ai-plot");
      ok(plot && (!window.Plotly || (plot.data && plot.data[0].type === "bar")) && blockNode("ai-g1").querySelector(".w-title").textContent === "Revenue <b>bold</b>", "desk: data-bound bar chart; title as text");
      ok(/^#\/desk\/ws1/.test(location.hash) && document.querySelector(".desk-item[data-desk='ws1']").getAttribute("aria-current") === "page", "desk: its own address and place in the list");
      ok(blockNode("ai-b1").querySelector(".w-ai-change") && blockNode("ai-c1").querySelector(".w-ai-tag"), "desk: every block can be named in a question");
      T.desks.remove(T.S.cur.tabs[0].items.find(function (it) { return it.uid === "ai-t1"; }));
      ok(await until(function () { return !blockNode("ai-t1"); }), "desk: removing a block goes through the server");
      ok(JSON.parse(posts["/api/ai/workspaces/ws1/update"]).remove[0] === "t1", "desk: remove sends the block's id");
      ok(T.desks.stepWords({ by: "answer", added: ["g1", "g2"], changed: ["b1"] }) === "the last answer (2 blocks added, 1 block changed)" && T.desks.stepWords({ by: "hand", moved: ["g1"] }) === "your last change (blocks moved)", "desk: a step is described by what it did");
      ok(head("Undo").disabled && head("Undo").title === "Nothing to undo" && head("Redo").disabled, "desk: with no step kept there is nothing to undo");
      var find = document.getElementById("dash-filter") || document.querySelector("#sidebar input");
      find.value = "zzz"; find.dispatchEvent(new Event("input", { bubbles: true }));
      ok(await until(function () { return !document.querySelector(".desk-item"); }), "desk: the filter over the list goes for desks too");
      find.value = ""; find.dispatchEvent(new Event("input", { bubbles: true }));
      ok(await until(function () { return document.querySelector(".desk-item[data-desk='ws1']"); }), "desk: and gives them back");
      // several questions at once: each has its page, one that ends in the background does not take over
      T.desks.open(null);
      ok(await until(function () { return location.hash === "#/desk/new" && main.parentNode.querySelector(".ai-starter.landing"); }), "a new desk asks for a question");
      ok(document.querySelectorAll(".ai-starter").length === 1 && !document.getElementById("ai-drawer"), "an empty desk has one question box");
      T.ai._test.send("dcf-1", false);
      ok(await until(function () { return document.querySelector(".ai-share .primary"); }), "changed selection gets a new review");
      document.querySelector(".ai-share .primary").click();
      ok(await until(function () { return T.desks.key() === "ws-dcf1"; }), "the first question gets its page");
      await T.desks.open(null);
      T.ai._test.send("dcf-2", false);
      ok(await until(function () { return T.desks.key() === "ws-dcf2" && !T.ai._test.state().turns["ws-dcf2"]; }), "the second one gets another and is answered on its own");
      if (window._finishDcf1) window._finishDcf1();
      ok(await until(function () { return !T.ai._test.state().turns["ws-dcf1"] && !!T.ai._test.state().unread["ws-dcf1"]; }), "an answer that ends in the background is marked as new");
      ok(T.desks.key() === "ws-dcf2" && document.querySelector(".desk-item[data-desk='ws-dcf1'] .desk-dot.unread"), "and does not change the page");
      await T.desks.open(null);
      var draftBefore429 = T.ai._test.state()._draftKey;
      T.ai._test.send("trigger-429", false);
      ok(await until(function () { return !T.ai._test.state().turns[draftBefore429] && !!document.querySelector(".ai-error"); }), "a question that is refused says why");
      ok(T.ai._test.state()._draftKey === draftBefore429 && !T.ai._test.state().wsId && T.desks.key() === draftBefore429, "and stays where it was asked");
      T.openDashboard(away[0], away[1]);
      await tick(800);
      ok(JSON.stringify(T.S.state.dashboards) === JSON.stringify(JSON.parse(before).dashboards) && T.S.cards.length === cardsBefore, "the panel, answers and desks leave the saved layout untouched");

      // Save as dashboard: the one explicit save
      await T.desks.open("ws1");
      var putsBefore = statePuts;
      ok(await until(function () { return head("Save as dashboard"); }), "a desk with blocks can be saved");
      head("Save as dashboard").click();
      function made() { return Object.keys(T.S.state.dashboards).map(function (k) { return T.S.state.dashboards[k]; }).find(function (d) { return d.aiWorkspace === "ws1"; }); }
      ok(await until(function () { return made(); }) && made().source === "user" && made().tabs[0].items.length === 3, "Save as dashboard makes one with the same blocks");
      SAVED_ID = made().id;
      ok(await until(function () { return statePuts > putsBefore; }), "Save as dashboard writes the layout");
      // a dashboard of 1.9 keeps its blocks above the cards
      T.S.state.dashboards[EXPORT_ID] = { id: EXPORT_ID, name: "Apple check", description: "", source: "user", groups: [], aiBlocks: [brief, chart, table], aiWorkspace: "ws1",
        tabs: [{ id: "main", name: "Workspace", items: [{ uid: "ai-c1", widgetId: "x_snapshot", backend: "x", params: { symbol: "AAPL" }, title: "Snapshot", x: 0, y: 0, w: 20, h: 12, groups: [] }] }] };
      T.openDashboard(EXPORT_ID, "main");
      var box = document.getElementById("ai-blocks");
      ok(await until(function () { return box && !box.classList.contains("hidden") && box.querySelector(".ai-brief .ai-unverified") && box.querySelector(".ai-chart") && box.querySelector(".ai-table"); }), "#ai-blocks shows the saved brief, chart and table");
      ok(box.querySelector(".ai-saved-head .btn") && document.getElementById("empty").classList.contains("hidden"), "saved blocks: a button to their desk; the tab is not empty");

      // Settings: masked keys, never pre-filled, restart banner, AI connection modes
      T.settings.open("keys");
      var modal = document.querySelector(".ai-settings");
      ok(await until(function () { return modal.querySelectorAll(".key-row").length === 5; }), "settings: data and AI key rows");
      function rowOf(name) { return modal.querySelector('.key-row[data-key="' + name + '"]'); }
      ok(/Saved ••••1234/.test(modal.textContent) && /Not set/.test(modal.textContent), "settings: saved keys show only the last four characters");
      ok(!modal.querySelector("input"), "settings: no field until a row is opened");
      var links = 0;
      ["FRED_API_KEY", "FMP_API_KEY", "ai:openrouter"].concat([].map.call(modal.querySelectorAll(".key-row"), function (n) { return n.dataset.key; })).filter(function (n, i, all) { return rowOf(n) && all.indexOf(n) === i; }).forEach(function (n) {
        rowOf(n).querySelector(".key-line .btn").click();
        var f = rowOf(n).querySelector(".key-edit .key-input"), a = rowOf(n).querySelectorAll("a");
        ok(modal.querySelectorAll(".key-row.open").length === 1 && (f.tagName === "SELECT" || f.type === "password" && f.value === "" && f.getAttribute("autocomplete") === "off"), "settings: one row open, its field masked and empty (" + n + ")");
        if (f.tagName === "SELECT") ok(f.value === "sandbox", "settings: the account type is a sandbox / live choice");
        [].forEach.call(a, function (x) { links++; ok(/^https:/.test(x.href), "settings: a sign-up link is https: " + x.href); });
      });
      ok(links >= 1, "settings: where to get a key");
      if (!rowOf("FRED_API_KEY").classList.contains("open")) rowOf("FRED_API_KEY").querySelector(".key-line .btn").click();
      rowOf("FRED_API_KEY").querySelector(".key-input").value = "abcd";
      [].filter.call(rowOf("FRED_API_KEY").querySelectorAll(".key-foot .btn"), function (b) { return /^Save/.test(b.textContent) && !b.classList.contains("primary") || b.textContent === "Save"; })[0].click();
      ok(await until(function () { return posts["/api/keys"]; }) && JSON.parse(posts["/api/keys"]).updates.FRED_API_KEY === "abcd", "settings: Save posts only that key");
      ok(await until(function () { return !modal.querySelector(".key-row.open") && !modal.querySelector(".key-input"); }), "settings: after saving, the value is not on the page any more");
      document.getElementById("set-tab-ai").click();
      ok(await until(function () { return modal.querySelectorAll(".ai-mode").length === 3; }), "AI connection: three modes rendered");
      ok(calls.indexOf("POST /api/ai/tools") < 0 && modal.querySelector(".ai-check input").checked, "AI connection: no tool is started while another mode is chosen; local-only private mode on");
      ok(await until(function () { return /m-large/.test(modal.textContent); }), "AI connection: the allowed local server's models are listed without a click");
      function field(name) { return modal.querySelector(".ai-mode-body [aria-label='" + name + "']"); }
      function pick(node, v) { node.value = v; node.dispatchEvent(new Event("change", { bubbles: true })); }
      function button(re) { return [].filter.call(modal.querySelectorAll(".ai-mode-body button"), function (b) { return re.test(b.textContent); })[0]; }
      modal.querySelector(".ai-mode input[value=acp]").click();
      ok(await until(function () { return /Ready/.test(modal.textContent) && /Not signed in/.test(modal.textContent) && /2\.1\.357/.test(modal.textContent); }), "AI connection: each tool shows its own state and version");
      ok([].map.call(field("Model").options, function (o) { return o.value; }).join() === ",opus,haiku, type", "the models are the tool's own list, its default and a typed name");
      pick(field("Model"), "opus");
      ok([].map.call(field("Thinking level").options, function (o) { return o.value; }).join() === ",low,high,newlevel" && /Deep work/.test(modal.textContent), "the levels are those of the chosen model, a new one included");
      pick(field("Thinking level"), "newlevel");
      pick(field("Model"), "haiku");
      ok(/does not offer the saved level “newlevel”/.test(modal.textContent), "a level the model does not offer is said, not dropped in silence");
      pick(field("Model"), " type");
      ok(!field("Model name").classList.contains("hidden") && document.activeElement === field("Model name"), "a model's name can be typed");
      modal.querySelector("input[name=ai-cli][value=tool-b]").click();
      ok(field("Model").value === "gpt-gone" && /tool-b login/.test(modal.textContent) && /Sign in with your own account/.test(modal.textContent), "another tool brings its own saved model back and shows its one next step");
      modal.querySelector("input[name=ai-cli][value=tool-a]").click();
      ok(field("Model").value === "haiku", "and the first tool keeps the model chosen for it");
      modal.querySelector("input[name=ai-cli][value=tool-b]").click();
      button(/^Sign in$/).click();
      ok(await until(function () { return posts["/api/ai/tools/window"]; }) && posts["/api/ai/tools/window"] === JSON.stringify({ cli: "tool-b", action: "signin" }), "Sign in sends only the tool and the action");
      button(/Set path manually/).click();
      field("Path of the program").value = "C:\\nowhere\\tool-b.exe";
      field("Path of the program").dispatchEvent(new Event("input", { bubbles: true }));
      button(/Check and save/).click();
      ok(await until(function () { return /There is no file at that path/.test(modal.textContent); }) && field("Path of the program").value === "C:\\nowhere\\tool-b.exe", "a wrong path is refused beside the field, and stays to be corrected");
      button(/Detection report/).click();
      ok(await until(function () { return /installed, not signed in/.test((modal.querySelector(".cli-report pre") || {}).textContent || "") && button(/Copy report/); }), "the report can be read and copied");
      TOOLS[1] = Object.assign({}, TOOLS[1], { state: "ready", available: true, next: {}, models: [{ id: "gpt-9", name: "GPT-9", hint: "", efforts: ["low"], "default": true }] });
      button(/Check again/).click();
      ok(await until(function () { return /“gpt-gone” is not in the list Tool B gives now/.test(modal.textContent); }) && JSON.parse(posts["/api/ai/tools"]).force === true, "after signing in: ready, and a saved model that has gone is named");
      // an answer that comes in while a name is typed waits, and is painted afterwards
      pick(field("Model"), " type");
      var typed = field("Model name");
      typed.value = "my-mo"; typed.dispatchEvent(new Event("input", { bubbles: true }));
      TOOLS[1] = Object.assign({}, TOOLS[1], { version: "0.999.0" });
      button(/Check again/).click();
      typed = field("Model name"); typed.classList.remove("hidden"); typed.focus();
      await tick(700);
      ok(field("Model name") === typed && document.activeElement === typed && !/0\.999\.0/.test(modal.textContent), "an answer does not close a half-typed name");
      typed.blur();
      ok(await until(function () { return /0\.999\.0/.test(modal.textContent); }), "and it is shown as soon as the field is left");
      pick(field("Model"), "gpt-gone");
      // the same under an open list (a script cannot open one: the page is told that it is)
      var openList = field("Model"), realMatches = openList.matches;
      openList.focus();
      openList.matches = function (q) { return q === ":open" ? true : realMatches.call(this, q); };
      TOOLS[1] = Object.assign({}, TOOLS[1], { version: "0.999.1" });
      T.ai._test.askTools();
      await tick(900);
      ok(field("Model") === openList && !/0\.999\.1/.test(modal.textContent), "an answer does not close an open list");
      delete openList.matches;
      ok(await until(function () { return /0\.999\.1/.test(modal.textContent); }), "and it is shown once the list is closed, with the field still in use");
      // another tool chosen while Save is on its way
      var late = holdConfig = {};
      [].filter.call(modal.querySelectorAll(".ai-save-row .btn"), function (b) { return b.textContent === "Save"; })[0].click();
      ok(await until(function () { return late.answer; }), "Save is on its way");
      modal.querySelector("input[name=ai-cli][value=tool-a]").click();
      late.answer(); holdConfig = null; delete posts["/api/ai/config"];
      await tick(300);
      ok(modal.querySelector("input[name=ai-cli][value=tool-a]").checked, "another tool chosen while Save runs stays chosen");
      modal.querySelector("input[name=ai-cli][value=tool-b]").click();
      ok(/now GPT-9/.test(field("Model").options[0].textContent), "the tool's default is shown by name");
      modal.querySelector(".ai-mode input[value=local]").click();
      modal.querySelector(".ai-check input").click();
      await until(function () { return button(/models/); });
      button(/models/).click();
      ok(/Private Mode was changed here but not saved/.test(modal.textContent), "a list under an unsaved Private Mode change asks to save first");
      modal.querySelector(".ai-check input").click();
      modal.querySelector(".ai-mode input[value=byok]").click();
      ok(await until(function () { return /Cloud Privacy Notice/.test(modal.textContent) && /••••9876/.test(modal.textContent); }), "AI connection: cloud notice and saved-key status for BYOK");
      ok(JSON.parse(posts["/api/ai/models"]).mode === "local" && button(/Fetch models/), "a cloud provider that is not allowed yet is asked only on a click");
      modal.querySelector(".ai-save-row .btn.primary").click();
      ok(!modal.querySelector(".ai-error").classList.contains("hidden") && !posts["/api/ai/config"], "AI connection: BYOK needs the notice accepted before connecting");
      document.querySelector(".modal-bg").dispatchEvent(new MouseEvent("mousedown", { bubbles: true }));
      ok(!document.querySelector(".ai-settings"), "settings: closes on a backdrop click");
    } finally {
      window.fetch = origFetch; T.confirm = keepConfirm;
      if (T.ai) T.ai._test.reset();
      [].forEach.call(document.querySelectorAll(".toast"), function (t) { t.remove(); });     // Tab goes to what they offer, also from a dialog
      delete T.S.state.dashboards[EXPORT_ID]; delete T.S.state.dashboards[SAVED_ID];
      delete T.S.state.dashboards[TEST_CARD_DASH];
      if (!(keepCur && T.openDashboard(keepCur, keepTab))) {       // the page was on a check's temporary dashboard: an empty one of the same kind
        T.S.state.dashboards["user:ai-cleanup"] = { id: "user:ai-cleanup", name: "Cleanup", description: "", source: "user", groups: [], tabs: [{ id: "main", name: "Main", items: [] }] };
        T.openDashboard("user:ai-cleanup");
        delete T.S.state.dashboards["user:ai-cleanup"];
      }
    }
    var aib = document.getElementById("ai-blocks");
    ok(!document.getElementById("ai-drawer") && aiBtn.getAttribute("aria-expanded") === "false" && (!aib || aib.classList.contains("hidden")),
      "cleanup: drawer closed, saved blocks hidden elsewhere");
  })();

  // figures that round to zero carry no sign or colour; percent rows, as-filed periods and the ticker column of a table
  (function () {
    ok(T.fmtNum(-0.0234, { decimalPlaces: 1, suffix: " pp" }) === "0.0 pp" && T.fmtNum(-0.06, { decimalPlaces: 1 }) === "-0.1" && T.fmtNum(-0.00001, { formatterFn: "normalizedPercent" }) === "0.00%" &&
      T.fmtNum(-0.4, { paren: true, decimalPlaces: 0 }) === "0" && T.fmtNum(-3, { paren: true, decimalPlaces: 0 }) === "(3)" && T.fmtNum(-10, { decimalPlaces: 0 }) === "-10", "a figure that rounds to zero has no minus sign");
    function table(rows, defs, opts) { var h = document.createElement("div"); T.table(h, Object.assign({ data: rows, colDefs: defs }, opts)); return h; }
    function heads(h) { return [].map.call(h.querySelectorAll("th"), function (t) { return t.textContent.trim().replace(/[▲▼\s]+$/, ""); }); }
    var pp = table([{ a: "x", d: -0.0002 }, { a: "y", d: -0.02 }], [{ field: "a", cellDataType: "text" }, { field: "d", cellDataType: "number", formatterFn: "normalizedPercent", decimalPlaces: 1, renderFn: "greenRed" }], { curated: true });
    var cells = pp.querySelectorAll("tbody td.n");
    ok(cells[0].textContent === "0.0%" && !/neg|pos/.test(cells[0].className) && cells[1].textContent === "-2.0%" && /neg/.test(cells[1].className), "0.0% is neither red nor green");
    var signed = table([{ a: "x", d: 0.02, p: 0.00002 }, { a: "y", d: -0.02, p: -0.00002 }, { a: "z", d: 1.5, p: 0.02 }], [{ field: "a", cellDataType: "text" },
      { field: "d", cellDataType: "number", decimalPlaces: 1, signed: true }, { field: "p", cellDataType: "number", formatterFn: "normalizedPercent", renderFn: "heat" }], {});
    var seen = [].map.call(signed.querySelectorAll("tbody td.n"), function (c) { return c.textContent + (c.style.background ? "*" : ""); });
    ok(seen.join() === "0.0,0.00%,0.0,0.00%,+1.5,+2.00%*", "signed and heat columns: a figure shown as zero has no plus and no colour (" + seen.join() + ")");
    ok(T.fmtNum(-0, { decimalPlaces: 1, suffix: " bp" }) === "0.0 bp", "a negative zero has no sign");
    var hourly = ["2026-12-22T23:00:00Z", "2026-12-23T00:00:00Z", "2026-12-23T01:00:00Z"].map(function (d, i) { return { date: d, apr: i + 0.5 }; });
    var hourDefs = [{ field: "date", cellDataType: "date" }, { field: "apr", cellDataType: "number" }];
    ok([].map.call(table(hourly, hourDefs, {}).querySelectorAll("tbody td:first-child"), function (c) { return c.textContent; }).sort().join() ===
      "2026-12-22 18:00,2026-12-22 19:00,2026-12-22 20:00", "midnight UTC among hourly rows is a time of the day, not the next date");
    var px = T.chartPlan([{ field: "date", type: "date" }, { field: "apr", type: "number", name: "APR" }], hourly, { x: "date", ys: ["apr"], split: "" }).series[0].x;
    // yearly figures dated 31 December, and the expiries of a futures curve (months as text)
    var host = document.createElement("div"); document.body.appendChild(host);
    var years = T.quickChart(host, T.table(document.createElement("div"), { data: [2008, 2009, 2010].map(function (y) { return { date: y + "-12-31", value: y - 2009.5 }; }),
      colDefs: [{ field: "date", cellDataType: "date" }, { field: "value", cellDataType: "number" }] }), { x: "date", ys: ["value"], split: "", type: "line" });
    ok(years.plot.data[0].x.join() === "2008-01-01,2009-01-01,2010-01-01", "a yearly figure stands at its own year (" + years.plot.data[0].x.join() + ")");
    var curve = T.quickChart(host, T.table(document.createElement("div"), { data: ["2027-01", "2027-02", "2030-06"].map(function (m, i) { return { expiration: m, price: 80 - i }; }),
      colDefs: [{ field: "expiration", cellDataType: "text" }, { field: "price", cellDataType: "number" }] }), { x: "expiration", ys: ["price"], split: "", type: "line" });
    ok(curve.plot.layout.xaxis.type === "date", "expiries stand at their distance in time");
    host.remove();
    // a chart drawn by the data service: card-sized type, no frame, the volume axis without its crushed labels
    var fig = document.createElement("div"); fig.style.cssText = "width:640px;height:330px"; document.body.appendChild(fig);
    T.plotFigure(fig, { data: [{ type: "candlestick", x: ["2026-01-02", "2026-01-05"], open: [1, 2], high: [2, 3], low: [1, 1], close: [2, 2] },
      { type: "bar", name: "Volume", x: ["2026-01-02", "2026-01-05"], y: [5, 6], yaxis: "y2" }],
      layout: { template: { layout: { xaxis: { mirror: true, showline: true } } }, title: { text: "Historical Prices" }, font: { size: 18 }, yaxis: { tickfont: { size: 16 } }, yaxis2: { overlaying: "y" } } });
    ok(fig.layout.font.size === 11 && fig.layout.yaxis.tickfont.size === 11 && fig.layout.title.font.size === 12 && fig.layout.xaxis.mirror === false &&
      fig.layout.yaxis2.showticklabels === false && fig.layout.yaxis.showticklabels !== false, "a chart of the data service fits a card");
    T.plotFigure(fig, { data: [{ type: "scatter", x: [1, 2], y: [1, 2] }], layout: { template: {}, title: { text: "Buy Call Spread for $4.20<br>Buy 250 Call, Sell 260 Call" } } });
    var two = fig.layout.margin.t, box = fig.querySelector(".gtitle").getBoundingClientRect(), top = box.top - fig.getBoundingClientRect().top;
    ok(top >= 0 && top + box.height <= two && box.height > 20, "both lines of a title stand inside a low card, above the plot (" + [top, top + box.height] + ")");
    T.plotFigure(fig, { data: [{ type: "scatter", x: [1, 2], y: [1, 2] }], layout: { template: {}, title: "One line", annotations: [{ text: "Source: IMF", xref: "paper", yref: "paper", x: 0, y: 1 }, { text: "Spot", x: 1, y: 1, bgcolor: "white", opacity: 0.8 }] } });
    ok(fig.layout.annotations[1].bgcolor === "#1a1a19" && !fig.layout.annotations[0].bgcolor, "a label in a white box takes the card's ground");
    ok(two === 45 && fig.layout.margin.t === 46, "room for a second title line and for a source line above the plot (" + [two, fig.layout.margin.t] + ")");
    fig.remove();
    var flip = T.table(document.createElement("div"), { data: hourly.map(function (r) { return { date: r.date, apr: r.apr, b: 1, c: 2 }; }),
      colDefs: hourDefs.concat([{ field: "b", cellDataType: "number" }, { field: "c", cellDataType: "number" }]) });
    flip.setTranspose(true);
    ok(flip.isTransposed() && /2026-12-22 19:00/.test(flip.toCSV().split(/\r\n/)[0]), "a flipped hourly table names every hour (" + flip.toCSV().split(/\r\n/)[0] + ")");
    ok(px[0] < px[1] && px[1] < px[2] && T.toMtl("2026-12-23T00:00:00Z") === "2026-12-23", "an hourly line never runs back in time (" + px.join() + ")");
    ok(["united_states", "isle_of_man", "us", "usa", "oecd", "g20", "all", "Japan"].map(T.placeName).join() === "United States,Isle of Man,US,USA,OECD,G20,All,Japan", "a title names a country, and writes codes and groups in capitals");
    var insiders = T.rowUnits({ category: "% Buy Shares", shares: 0.003 });
    ok(insiders._fmt && T.fmtNum(insiders.shares, insiders._fmt.shares) === "0.3%" && !T.rowUnits({ category: "Purchases", shares: 5 })._fmt, "a '% ...' row of insider purchases is a percent, the share counts stay counts");
    var P = "2026-09-26 -- 12 Months Ended", Q = "2025-09-27 -- 12 Months Ended", filed = [1, 2, 3, 4, 5].map(function (i) { var r = { order: i, label: "Line " + i, unit: "USD" }; r[P] = i * 1e9; r[Q] = i * 9e8; return r; });
    var shown = heads(table(filed, [{ field: "order", cellDataType: "number" }, { field: "label", cellDataType: "text" }, { field: "unit", cellDataType: "text" }], {}));
    ok(shown.length === 5 && shown.some(function (s) { return /2026-09-26/.test(s); }) && shown.some(function (s) { return /2025-09-27/.test(s); }), "an as-filed statement opens with its periods (" + shown.join(" | ") + ")");
    var own = [1, 2, 3, 4].map(function (i) { return { symbol: "AAPL", holder: "H" + i, pct: i, value: i * 2 }; });
    var defs = [{ field: "symbol", headerName: "Symbol", cellDataType: "text", renderFn: "cellOnClick" }, { field: "holder", headerName: "Holder", cellDataType: "text" }, { field: "pct", headerName: "Pct", cellDataType: "number" }, { field: "value", headerName: "Value", cellDataType: "number" }];
    ok(heads(table(own, defs, { subject: "aapl" })).indexOf("Symbol") < 0 && heads(table(own, defs, {})).indexOf("Symbol") >= 0 &&
      heads(table(own.concat([{ symbol: "MSFT", holder: "H", pct: 1, value: 1 }]), defs, { subject: "AAPL" })).indexOf("Symbol") >= 0 &&
      T.table(document.createElement("div"), { data: own, colDefs: defs, subject: "AAPL" }).toCSV().split(/\r\n/)[1].split(",")[0] === "AAPL" &&
      heads(table(own, defs, { subject: "AAPL", cols: ["symbol", "holder", "pct"] })).indexOf("Symbol") >= 0, "the ticker in the card's title is not repeated on every row, unless picked or with other tickers");
  })();

  // Congress: names and numbers in the source's own tables open the bill, the member and the law; nothing to open is plain text
  (function () {
    var host = document.createElement("div"), got = [];
    var text = function (f) { return { field: f, headerName: f, cellDataType: "text" }; };
    T.table(host, { data: [{ bill_id: "118-hr-2", title: "Secure the Border Act", name: null }, { bill_id: null, title: "A nomination", name: "Jack Reed", bioguide_id: "R000122" }],
      colDefs: ["bill_id", "title", "name"].map(text), sourceCard: { widgetId: "uscongress_member_votes_congress_gov_obb" }, onAction: function (p, v) { got.push(p + "=" + v); } });
    var cells = [].slice.call(host.querySelectorAll("tbody td"));
    ok(cells[0].textContent === "H.R. 2 (118th)", "a bill id reads as people write it (" + cells[0].textContent + ")");
    cells.forEach(function (td) { if (td.classList.contains("click")) td.click(); });
    ok(got.join(" ") === "bill_id=118-hr-2 bill_id=118-hr-2 bioguide_id=R000122", "names and titles open their subject, an empty id opens nothing (" + got.join(" ") + ")");
    got = []; host = document.createElement("div");
    var pick = { renderFn: "cellOnClick", renderFnParams: { actionType: "groupBy", groupBy: { paramName: "bill_id", valueField: "bill_id" } } };
    T.table(host, { data: [{ bill: "H.R. 2", bill_id: "118-hr-2" }, { bill: "Nomination", bill_id: null }], colDefs: [Object.assign(text("bill"), pick)], sourceCard: { widgetId: "x_congress_votes" }, onAction: function (p, v) { got.push(v); } });
    ok(host.querySelectorAll("tbody td.click").length === 1, "a row with nothing behind it is not shown as a link");
  })();

  // Federal Spending: an award opens with its own recipient; the source's own lists open an agency, a recipient and an award by name
  await (async function () {
    var keepCur = T.S.cur, keepTab = T.S.tabId, rid = function (n) { return "0000000" + n + "-0000-0000-0000-000000000000-C"; }, got = [], host = document.createElement("div");
    T.S.state.dashboards["user:award"] = { id: "user:award", name: "Award", source: "user", tabs: [{ id: "main", name: "Main", items: [] }],
      groups: [{ name: "Recipient", paramName: "recipient_id", value: rid(1) }, { name: "Award", paramName: "award_id", value: "CONT_AWD_1", optionsParams: { recipient_id: "$recipient_id" } }] };
    try {
      T.openDashboard("user:award", null, true);
      await Promise.resolve();
      var vals = function () { return T.S.cur.groups.map(function (g) { return g.value; }).join(); };
      T.broadcast({}, "award_id", "CONT_AWD_2", { recipient_id: rid(2), award: "X2" });
      ok(vals() === rid(2) + ",CONT_AWD_2", "an award of someone else brings its recipient along (" + vals() + ")");
      var kept = (T.S.state.groups || {})["user:award"] || {};
      ok(kept.Recipient === rid(2) && kept.Award === "CONT_AWD_2", "both are kept for the next visit (" + JSON.stringify(kept) + ")");
      document.getElementById("session-back").click();
      ok(vals() === rid(1) + ",CONT_AWD_1", "Back returns to the recipient and the award from before the click (" + vals() + ")");
      T.broadcast({}, "recipient_id", rid(3), { recipient_id: rid(3), recipient: "Three" });
      ok(vals() === rid(3) + ",", "a new recipient clears the award of the one before (" + vals() + ")");
    } finally {
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:award"];
    }
    var col = function (f) { return { field: f, headerName: f, cellDataType: "text" }; }, on = function (p, v) { got.push(p + "=" + v); };
    T.table(host, { data: [{ name: "Department of Energy", code: "089" }, { name: "Unreported Data", code: null }], colDefs: [col("name"), col("code")],
      sourceCard: { widgetId: "ustreasury_spending_explorer_us_treasury_obb", params: { explorer_type: "agency" } }, onAction: on });
    host.querySelectorAll("td.click").forEach(function (td) { td.click(); });
    host = document.createElement("div");
    T.table(host, { data: [{ recipient_name: "ACME", recipient_id: rid(1), description: "Yard", award_id: "CONT_AWD_1" }], colDefs: ["recipient_name", "description"].map(col),
      sourceCard: { widgetId: "ustreasury_award_search_us_treasury_obb" }, onAction: on });
    host.querySelectorAll("td.click").forEach(function (td) { td.click(); });
    ok(got.filter(function (g, i) { return got.indexOf(g) === i; }).join(" ") === "agency=Department of Energy recipient_id=" + rid(1) + " award_id=CONT_AWD_1", "the source's lists open what they name (" + got.join(" ") + ")");
  })();

  // a card that searches: its words are typed on the card, asked for once, kept in the box and cleared again
  await (async function () {
    var keepFetch = window.fetch, asked = [], view = {}, card, stage = document.createElement("div");
    window.fetch = function (u) {
      if (String(u).indexOf("/__words") < 0) return keepFetch.apply(window, arguments);
      asked.push(String(u));
      return Promise.resolve({ ok: true, status: 200, headers: new Headers({ "content-type": "application/json" }), text: function () { return Promise.resolve(JSON.stringify({ results: [{ a: 1 }] })); } });
    };
    document.body.appendChild(stage);
    card = T.widget({ item: { uid: "w-0", widgetId: "x_words", backend: "x", params: {} },
      def: { widgetId: "x_words", name: "Words", type: "table", endpoint: "/__words", params: [{ paramName: "q", value: "", type: "text" }], strip: [{ param: "q", kind: "text", label: "Topic, then Enter" }] },
      backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: stage, groupOf: function () { return null; }, groupsOf: function () { return []; }, overrides: function () { return Object.assign({}, view); },
      setView: function (it, p, v) { if (v == null) delete view[p]; else view[p] = v; card.redrawParams(); card.refresh(false); }, setGroup: function () {}, broadcast: function () { return false; },
      siblings: function () { return []; }, alternatives: function () { return []; }, hasFreeOnTab: function () { return false; }, onChange: function () {}, onRemove: function () {}, relayout: function () {} });
    stage.appendChild(card.node);
    var wait = function () { return new Promise(function (r) { setTimeout(r, 40); }); }, box = function () { return card.node.querySelector(".w-strip input.strip-text"); };
    try {
      card.refresh(true); await wait();
      ok(box() && box().placeholder === "Topic, then Enter" && !/[?&]q=/.test(asked[0]), "a search card shows its box and starts without words");
      box().value = " farm "; box().dispatchEvent(new Event("change")); await wait();
      ok(view.q === "farm" && /[?&]q=farm/.test(asked[asked.length - 1]) && box().value === "farm" && asked.length === 2, "the words are asked for once and stay in the box");
      box().value = ""; box().dispatchEvent(new Event("change")); await wait();
      ok(!("q" in view) && box().value === "", "an emptied box shows the start again");
    } finally { card.destroy(); stage.remove(); window.fetch = keepFetch; }
  })();

  // pickers that open on what the terminal names: one request, never saved, never over a pick; a part that was missing is asked again
  await (async function () {
    var keepCur = T.S.cur, keepTab = T.S.tabId, keepReq = T.request, keepTimer = window.setTimeout, asked = 0, again = [];
    var group = function (name, param, value) { return { name: name, paramName: param, value: value, startUrl: "/x/__start" }; };
    T.S.state.dashboards["user:start"] = { id: "user:start", name: "Start", source: "user", tabs: [{ id: "main", name: "Main", items: [] }],
      groups: [group("Bill", "bill_id", null), group("Member", "bioguide_id", null), group("Vote", "vote_id", "119-h-2-1")] };
    try {
      T.request = function (url) {
        if (url !== "/x/__start") return keepReq.apply(T, arguments);
        asked++;
        return Promise.resolve({ ok: true, json: function () { return Promise.resolve(asked === 1 ? { bill_id: "119-hr-8481", vote_id: "119-h-2-383" } : { bill_id: "119-hr-9", bioguide_id: "H001098" }); } });
      };
      window.setTimeout = function (fn, ms) { if (ms === 8000) { again.push(fn); return 0; } return keepTimer.apply(window, arguments); };
      T.openDashboard("user:start", null, true);
      for (var i = 0; i < 8; i++) await Promise.resolve();
      var vals = function () { return T.S.cur.groups.map(function (g) { return g.value; }).join(); };
      ok(asked === 1 && vals() === "119-hr-8481,,119-h-2-1" && again.length === 1, "empty pickers start on the terminal's choice with one request, a pick stays (" + [asked, vals(), again.length] + ")");
      again[0]();
      for (i = 0; i < 8; i++) await Promise.resolve();
      ok(asked === 2 && vals() === "119-hr-8481,H001098,119-h-2-1", "what the first answer lacked is asked again (" + vals() + ")");
      ok(!(T.S.state.groups || {})["user:start"], "opening a dashboard saves no pick");
    } finally {
      T.request = keepReq; window.setTimeout = keepTimer;
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:start"];
    }
  })();

  // a start award belongs to the start recipient: beside a recipient kept from last time it would be someone else's
  await (async function () {
    var keepCur = T.S.cur, keepTab = T.S.tabId, keepReq = T.request, keepTimer = window.setTimeout, again = 0;
    var open = async function (recipient) {
      T.where.forget("user:own");                         // made anew below, so nothing chosen on the one before is left
      T.S.state.dashboards["user:own"] = { id: "user:own", name: "Own", source: "user", tabs: [{ id: "main", name: "Main", items: [] }],
        groups: [{ name: "Recipient", paramName: "recipient_id", value: recipient, startUrl: "/x/__own" }, { name: "Award", paramName: "award_id", value: null, startUrl: "/x/__own", optionsParams: { recipient_id: "$recipient_id", award_id: "$award_id" } }] };
      T.openDashboard("user:own", null, true);
      for (var i = 0; i < 8; i++) await Promise.resolve();
      return T.S.cur.groups.map(function (g) { return g.value; }).join();
    };
    try {
      T.request = function (url) { return url === "/x/__own" ? Promise.resolve({ ok: true, json: function () { return Promise.resolve({ recipient_id: "r-start", award_id: "a-start" }); } }) : keepReq.apply(T, arguments); };
      window.setTimeout = function (fn, ms) { if (ms === 8000) { again++; return 0; } return keepTimer.apply(window, arguments); };
      var own = await open("r-kept"), both = await open(null);
      ok(own === "r-kept," && !again, "a kept recipient opens without the start's award, which is someone else's (" + own + ")");
      ok(both === "r-start,a-start", "with nothing kept both open together (" + both + ")");
      // what the dashboard opened on is not a pick; an award picked beside it is, and takes its recipient along
      var kept = function () { return (T.S.state.groups || {})["user:own"] || {}; };
      T.broadcast({}, "award_id", "CONT_AWD_9", { recipient_id: "r-start", award: "X" });
      ok(kept().Award === "CONT_AWD_9" && kept().Recipient === "r-start", "an award of the recipient shown at the start is kept with that recipient (" + JSON.stringify(kept()) + ")");
      delete T.S.state.groups["user:own"];
      await open(null);
      T.setGroup(T.S.cur.groups[1], "a-listed");
      ok(kept().Award === "a-listed" && kept().Recipient === "r-start", "also when it is taken from the list at the top (" + JSON.stringify(kept()) + ")");
      document.getElementById("session-back").click();
      ok(!("Recipient" in kept()) && !("Award" in kept()), "Back from that award keeps neither as a pick (" + JSON.stringify(kept()) + ")");
      T.S.state.groups["user:own"] = { Award: "a-kept" };
      var alone = await open(null);
      ok(alone === ",a-kept", "a kept award is never cleared by the start of its recipient (" + alone + ")");
      delete T.S.state.groups["user:own"];
      await open(null);
      T.openDashboard(keepCur.id, keepTab, true);
      document.getElementById("session-back").click();
      ok(T.S.cur.id === "user:own" && T.S.cur.groups[0].value === "r-start" && !Object.keys(kept()).length, "Back to what a dashboard opened on keeps nothing as a pick (" + JSON.stringify(kept()) + ")");
      // an award of an owner's list belongs to one of its units: the page stays with the owner
      var own1 = "00000001-0000-0000-0000-000000000000-P";
      var item = { uid: "own-list", widgetId: "x", groups: ["Recipient"] }, card = { item: item, node: document.createElement("div"), effParams: function () { return { recipient_id: own1 }; }, destroy: function () {} };
      T.broadcast({}, "recipient_id", own1, { recipient_id: own1, recipient: "Owner" });
      T.S.cards.push(card);
      T.broadcast(item, "award_id", "CONT_AWD_8", { recipient_id: "r-unit", award: "U" });
      T.S.cards.splice(T.S.cards.indexOf(card), 1);
      ok(T.S.cur.groups.map(function (g) { return g.value; }).join() === own1 + ",CONT_AWD_8", "an award from the owner's own list leaves the owner in place (" + T.S.cur.groups.map(function (g) { return g.value; }).join() + ")");
    } finally {
      T.request = keepReq; window.setTimeout = keepTimer;
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:own"];
      if (T.S.state.groups) delete T.S.state.groups["user:own"];
    }
  })();

  // a law and an amendment are written as people write them, in the pickers too
  (function () {
    var keepCur = T.S.cur, keepTab = T.S.tabId;
    T.S.state.dashboards["user:law"] = { id: "user:law", name: "Law", source: "user", tabs: [{ id: "main", name: "Main", items: [{ uid: "n1", type: "note", x: 0, y: 0, w: 10, h: 5, groups: ["Law", "Amendment"] }] }],
      groups: [{ name: "Law", paramName: "law_id", value: "119-162", startUrl: "/x/__none" }, { name: "Amendment", paramName: "amendment_id", value: "119-samdt-7124", startUrl: "/x/__none" }] };
    try {
      T.openDashboard("user:law", null, true);
      var box = function (p) { return document.querySelector('[data-group-param="' + p + '"]'); };
      ok(box("law_id").value === "Public Law 119-162" && box("amendment_id").value === "S.Amdt. 7124", "names, not codes (" + box("law_id").value + ", " + box("amendment_id").value + ")");
      var type = function (p, v) { box(p).value = v; box(p).dispatchEvent(new Event("change")); return T.S.cur.groups.filter(function (g) { return g.paramName === p; })[0].value; };
      ok(type("law_id", "Public Law 119-21") === "119-21" && type("law_id", "119-20") === "119-20" && type("law_id", "farm") === "119-20" && box("law_id").value === "Public Law 119-20", "a typed law is found, other words change nothing");
      ok(type("amendment_id", "118-hamdt-3") === "118-hamdt-3" && /^\d{3}-samdt-12$/.test(type("amendment_id", "S.Amdt. 12")), "a typed amendment too");
    } finally {
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:law"];
    }
  })();

  // Company > Ownership & Insiders: summary tiles, cards of another market folded away, a click on a manager or an insider
  await (async function () {          // the strip of the markets and the company card
    var keepCur = T.S.cur, keepTab = T.S.tabId, origFetch = window.fetch;
    function answer(o) { return Promise.resolve(new Response(JSON.stringify(Object.assign({ sources: [] }, o)), { status: 200, headers: { "Content-Type": "application/json" } })); }
    window.fetch = function (u, opts) {
      var s = String(u && u.url || u);
      if (/\/x\/board/.test(s)) return answer({ as_of: "2026-12-31", results: [{ name: "S&P 500", symbol: "^GSPC", price: 7331.44, chg: -61.96, chg_pct: -0.00838, as_of: "2026-12-30" },
        { name: "U.S. 10-year yield", symbol: "^TNX", price: 5.06, chg: 2, chg_pct: null, as_of: "2026-12-31", _fmt: { price: { suffix: "%", decimalPlaces: 2 }, chg: { suffix: " bp", decimalPlaces: 0 } } },
        { name: "Still", symbol: "ES=F", price: 10, chg: 0, chg_pct: 0, as_of: "2026-12-31" }, { name: "Unknown", symbol: "CL=F", price: 70, chg: null, chg_pct: null, as_of: "2026-12-31" }] });
      if (/\/x\/snapshot/.test(s)) return answer({ as_of: "2026-12-30", content: "text", results: [], card: { name: "Test <b>Co</b>", symbol: "TST", price: "100.00 EUR", change: "-1.00%", facts: ["Xetra"], url: "javascript:alert(1)", about: "", note: "",
        groups: [{ title: "Valuation", rows: [["P/E", "20.0x"], ["EV / Sales", "–"]] }] } });
      return origFetch(u, opts);
    };
    T.S.state.dashboards["user:first"] = { id: "user:first", name: "First", description: "", source: "user", groups: [], tabs: [{ id: "main", name: "Main", items: [
      { uid: "a", widgetId: "x_board", backend: "x", params: { preset: "glance" }, x: 0, y: 0, w: 40, h: 5, groups: [] }, { uid: "b", widgetId: "x_snapshot", backend: "x", params: { symbol: "TST" }, x: 0, y: 5, w: 40, h: 12, groups: [] }] }] };
    try {
      ok(T.openDashboard("user:first", "main", true), "the strip and the company card open");
      var node = function (i) { return T.S.cards[i].node; }, t0 = Date.now();
      while (Date.now() - t0 < 4000 && !(node(0).querySelector(".glance") && node(1).querySelector(".pf"))) await new Promise(function (done) { setTimeout(done, 30); });
      var tiles = [].slice.call(node(0).querySelectorAll("button.own-t")), move = tiles.map(function (t) { return t.querySelector(".own-m").textContent; });
      ok(tiles.length === 4 && move[0] === "-0.84%" && /^\+2(\.0)? bp$/.test(move[1]) && !/^\+/.test(move[2]) && move[3] === "–", "each quote with its own move: percent, basis points, none, not known (" + move + ")");
      ok(tiles[0].classList.contains("down") && tiles[1].classList.contains("up") && !/ (up|down)/.test(tiles[2].className + tiles[3].className), "a colour only where something moved");
      ok(tiles[0].querySelector(".own-d").textContent === "30 Dec" && tiles[1].querySelector(".own-d").textContent === "31 Dec" && /change on the day -0\.84%, 30 Dec/.test(tiles[0].getAttribute("aria-label")), "and its own day, read out too");
      var pf = node(1).querySelector(".pf");
      ok(pf.querySelector("h3").textContent === "Test <b>Co</b>" && !pf.querySelector("a") && /no description/.test(pf.textContent), "the company card: text from the source stays text, an unsafe address is no link, a missing text says so");
      ok(getComputedStyle(pf.querySelector("header .neg")).color !== getComputedStyle(pf.querySelector(".pf-px")).color && pf.querySelectorAll("dd.na").length === 1, "a fall is coloured, a blank is muted");
    } finally {
      window.fetch = origFetch;
      delete T.S.state.dashboards["user:first"];
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
    }
  })();
  await (async function () {
    ok(T.fmtNum(-3170925, { formatterFn: "int", prefix: "$" }) === "-$3,170,925" && T.fmtNum(5, { formatterFn: "int", prefix: "$" }) === "$5", "the minus stands before the currency sign");
    var keepCur = T.S.cur, keepTab = T.S.tabId, origFetch = window.fetch, asked = [];
    function answer(o) { return Promise.resolve(new Response(JSON.stringify(o), { status: 200, headers: { "Content-Type": "application/json" } })); }
    window.fetch = function (u, opts) {
      var s = String(u && u.url || u);
      if (/\/x\/(ownership|insider_|top_holders|filer_13f)/.test(s)) asked.push(s);
      if (/\/x\/ownership/.test(s)) return answer({ content: "text", results: [], sources: [], tiles: [{ question: "Who owns it?", value: "70%", label: "of the shares", lines: ["<b>Largest</b>"], as_of: "Sep 30", tone: "flat", card: "x_insider_trades" },
        { question: "Insiders?", value: "Net selling", label: "", lines: [], as_of: "", tone: "down", card: null }] });
      if (/insider_trades.*MSFT/.test(s)) return answer({ results: [], sources: [], as_of_na: "No insider filing about MSFT since 2025." });
      if (/\/x\/(insider_|top_holders|filer_13f)/.test(s)) return answer({ results: [{ holder: "BIG FUND", cik: "0000000042", insider: "DOE JANE", owner_cik: "0000000007" }], sources: [], as_of: "2026-09-30" });
      return origFetch(u, opts);
    };
    function item(uid, w, x, y, wide, h, mk) { return Object.assign({ uid: uid, widgetId: w, backend: "x", params: {}, x: x, y: y, w: wide, h: h, groups: ["Symbol"] }, mk ? { mk: mk } : {}); }
    var items = [item("a", "x_ownership", 0, 0, 40, 8), item("b", "x_top_holders", 0, 8, 24, 10), item("c", "x_insider_people", 24, 8, 16, 10, ["us"]), item("d", "x_insider_trades", 0, 18, 20, 10)];
    T.S.state.dashboards["user:own"] = { id: "user:own", name: "Own", description: "", source: "user", groups: [{ name: "Symbol", paramName: "symbol", value: "AMD" }], tabs: [{ id: "main", name: "Main", items: items }] };
    var hadScreen = T.S.state.dashboards["d:eq-screen"];
    try {
      ok(T.openDashboard("user:own", "main", true), "the ownership tab opens");
      function card(w) { return T.S.cards.find(function (c) { return c.def && c.def.widgetId === w; }); }
      function wait(f) { return new Promise(function (done) { var t0 = Date.now(); (function go() { if (f() || Date.now() - t0 > 4000) return done(f()); setTimeout(go, 30); })(); }); }
      await wait(function () { return card("x_ownership").node.querySelectorAll(".own-t").length === 2; });
      var tiles = card("x_ownership").node.querySelectorAll(".own-t");
      ok(tiles.length === 2 && tiles[0].tagName === "BUTTON" && tiles[1].tagName === "DIV" && tiles[1].classList.contains("down") && !tiles[0].querySelector(".own-l b") && /<b>Largest/.test(tiles[0].textContent), "one tile a question; text from the source stays text");
      ok(T.showCard("x_insider_trades") && !T.showCard("x_nothing"), "a tile goes to the card behind it");
      ok(!document.getElementById("fold-note") && card("x_insider_people").node.offsetWidth > 0, "a U.S. ticker: every card");
      var before = JSON.stringify(items.map(function (i) { return [i.x, i.y, i.w, i.h]; })), n0 = asked.length;
      T.setGroup(T.S.cur.groups[0], "SAP.DE");
      ok(!card("x_insider_people").node.offsetWidth && /1 card reads.*hidden for SAP\.DE/.test(document.getElementById("fold-note").textContent), "a German one: the card on U.S. filings folds away, with a line that says so");
      ok(!asked.slice(n0).some(function (u) { return /insider_people/.test(u); }), "and asks for nothing");
      var a = card("x_top_holders").node.getBoundingClientRect(), b = card("x_insider_trades").node.getBoundingClientRect(), all = document.getElementById("canvas").getBoundingClientRect();
      ok(document.getElementById("canvas").clientWidth < 1000 || (Math.abs(a.top - b.top) < 2 && b.right > all.right - 8), "the others close up and fill the row (" + [a.top, b.top, b.right, all.right] + ")");
      ok(JSON.stringify(items.map(function (i) { return [i.x, i.y, i.w, i.h]; })) === before, "the layout itself is not changed");
      document.querySelector("#fold-note button").click();
      ok(card("x_insider_people").node.offsetWidth > 0 && /Hide them/.test(document.getElementById("fold-note").textContent), "one click brings them back");
      document.querySelector("#fold-note button").click();
      document.querySelector("#fold-note button").click();
      T.setGroup(T.S.cur.groups[0], "BMW.DE");
      ok(!card("x_insider_people").node.offsetWidth && /hidden for BMW\.DE/.test(document.getElementById("fold-note").textContent), "shown for that ticker only: the next one folds them again");
      T.setGroup(T.S.cur.groups[0], "AMD");
      ok(card("x_insider_people").node.offsetWidth > 0 && !document.getElementById("fold-note"), "and a U.S. ticker needs no line");
      T.broadcast(card("x_insider_people").item, "insider", "0000000007", { insider: "DOE JANE" });
      ok(card("x_insider_trades").effParams().insider === "0000000007", "a click on an insider shows that person's transactions");
      T.setGroup(T.S.cur.groups[0], "MSFT");
      ok(!card("x_insider_trades").effParams().insider, "another company: everyone again");
      ok(await wait(function () { return /No insider filing about MSFT/.test(card("x_insider_trades").node.textContent); }), "an empty view says why, in its own words");
      T.S.state.dashboards["d:eq-screen"] = { id: "d:eq-screen", name: "Screener", description: "", source: "user", groups: [], tabs: [{ id: "lookup-reference", name: "Lookup", items: [Object.assign(item("f", "x_filer_13f", 0, 0, 40, 12), { groups: [] })] }] };
      T.broadcast(card("x_top_holders").item, "manager_cik", "0000000042", { holder: "BIG FUND" });
      var book = card("x_filer_13f");
      ok(T.S.cur.id === "d:eq-screen" && book.effParams().filer === "0000000042" && book.def.params.some(function (p) { return p.paramName === "filer" && p.options.some(function (o) { return o.label === "BIG FUND"; }); }),
        "a click on a manager opens everything it holds, under its name");
      book.def.params.forEach(function (p) { if (p.paramName === "filer") p.options = p.options.filter(function (o) { return o.label !== "BIG FUND"; }); });
      document.getElementById("session-back").click();
      ok(T.S.cur.id === "user:own" && T.S.cur.groups[0].value === "MSFT", "Back to: the company again");
    } finally {
      window.fetch = origFetch;
      if (hadScreen) T.S.state.dashboards["d:eq-screen"] = hadScreen; else delete T.S.state.dashboards["d:eq-screen"];
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:own"];
    }
  })();

  // the top bar fits its own width with every control reachable (2560, 1920, 1440 and 1024 px windows beside the sidebar)
  (function () {
    var bar = document.getElementById("topbar"), back = document.getElementById("session-back"), stop = document.getElementById("btn-stop"), side = document.getElementById("sidebar"), keepSide = side.className;
    var keepCur = T.S.cur, keepTab = T.S.tabId, keepStyle = bar.getAttribute("style"), keepBack = back.className, keepText = back.textContent;
    T.S.state.dashboards["user:bar"] = { id: "user:bar", name: "Economy by Country and Region", description: "", source: "user", groups: [], tabs: [{ id: "main", name: "Main", items: [] }] };
    try {
      T.openDashboard("user:bar", null, true);
      var groups = document.getElementById("groups"), title = document.getElementById("dash-title");
      function cut() {
        var right = bar.getBoundingClientRect().right + 1;
        return [].filter.call(bar.querySelectorAll("button, input"), function (b) { return b.offsetParent && b.getBoundingClientRect().right > right; }).map(function (b) { return b.id || b.textContent; });
      }
      // the real links of a country: buttons on a wide bar, one menu on a narrow one, and the menu works from the keyboard
      var keepId = T.S.cur.id;
      T.S.cur.id = "d:macro-country"; T.S.cur.groups = [{ name: "Country", paramName: "country", value: "japan" }];
      bar.style.cssText = "width:2312px;flex:none;box-sizing:border-box";
      T.paintGroups();
      var links = groups.querySelectorAll(".btn.jump");
      ok(links.length === 2 && /Rates/.test(links[0].textContent) && links[0].offsetParent && !links[1].offsetParent, "country links stand on a wide bar");
      bar.style.width = "1192px"; T.fitTopbar();
      ok(!links[0].offsetParent && links[1].offsetParent && links[1].getAttribute("aria-haspopup") === "menu", "one Open in menu on a narrow bar");
      links[1].click();
      var opt = document.querySelector("#pop-root .menu .opt"), went = "";
      ok(opt && opt.getAttribute("role") === "menuitem" && opt.tabIndex === 0 && opt.textContent === "Rates", "the menu has the same links, each reachable with Tab");
      T.menu(links[1], ["one", "two"].map(function (l) { return { label: l, onClick: function () { went += l; } }; }));
      document.querySelector("#pop-root .menu .opt").focus();
      ["ArrowDown", "Enter"].forEach(function (k) { document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })); });
      ok(went === "two" && !document.querySelector("#pop-root .menu"), "arrows move in a menu and Enter picks (" + went + ")");
      // a menu opened from a menu goes on from the keyboard, and Escape gives the focus back to the button
      links[1].focus({ focusVisible: true });
      T.menu(links[1], [{ label: "more", onClick: function () { T.menu(links[1], [{ label: "inner", onClick: function () { went = "inner"; } }]); } }]);
      document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      ok(document.activeElement.textContent === "inner", "a nested menu takes the focus (" + document.activeElement.textContent + ")");
      document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      ok(document.activeElement === links[1] && !document.querySelector("#pop-root .menu"), "Escape returns to the button");
      T.S.cur.id = keepId; T.S.cur.groups = [];
      groups.innerHTML = '<div class="group"><label>Symbol</label><input type="text" value="AAPL"></div><div class="jumps">' +
        ["Options", "Filings", "Bonds", "News"].map(function (l) { return '<button class="btn jump">' + l + " ↗</button>"; }).join("") + '<button class="btn jump jump-menu">Open in ▾</button></div>';
      back.className = "btn"; back.innerHTML = '←<span class="tb-lbl"> Back to</span> Economy by Country › Country Monitor';
      [[2312, ""], [1672, "tb-l"], [1192, "tb-l tb-m"], [776, "tb-l tb-m tb-s"]].forEach(function (c) {
        bar.style.cssText = "width:" + c[0] + "px;flex:none;box-sizing:border-box";
        T.fitTopbar();
        links = groups.querySelectorAll(".btn.jump");
        ok(bar.className === c[1] && !cut().length && title.offsetWidth >= 100, "top bar fits " + c[0] + " px with its title (" + [bar.className, bar.scrollWidth, title.offsetWidth, cut()] + ")");
        ok(!!links[0].offsetParent === !c[1] && !!links[4].offsetParent === !!c[1], "top bar at " + c[0] + " px: links or their menu");
        [false, true].forEach(function (closed) {
          side.classList.toggle("collapsed", closed);
          document.getElementById("btn-more").click();
          var menu = document.getElementById("pop-root").textContent;
          ok(!!stop.offsetParent === !closed && /Stop Libre Terminal/.test(menu) === closed && /Restart the data services/.test(menu) === closed,
            "Restart and Stop stand in the sidebar, and in the menu of the bar while it is closed (" + c[0] + " px, " + closed + ")");
          T.closePop();
        });
      });
      // a second group with a long name (Company > Estimates with a report picked) takes the next step instead of pushing buttons out
      groups.insertAdjacentHTML("afterbegin", '<div class="group"><label>Report</label><button class="dd-btn group-dd">2026-11-02 after the close, quarter ended Sep 2026</button><span>Nasdaq · USD</span></div>');
      [2312, 1880, 1879, 1672, 1580, 1579, 1192, 1080, 1079, 776, 560].forEach(function (w) {
        bar.style.width = w + "px"; T.fitTopbar();
        ok(!cut().length && bar.scrollWidth <= bar.clientWidth, "top bar with two groups cuts nothing at " + w + " px (" + [bar.className, bar.scrollWidth, cut()] + ")");
      });
      // the venue and currency at the end of a box stand clear of its rounded edge, in every look
      var look = document.documentElement.getAttribute("data-style");
      try {
        [null, "pro", "glass"].forEach(function (style) {
          if (style) document.documentElement.setAttribute("data-style", style); else document.documentElement.removeAttribute("data-style");
          var said = document.createRange(), box = groups.querySelector(".group"); said.selectNodeContents(box.querySelector("span"));
          var room = box.getBoundingClientRect().right - said.getBoundingClientRect().right;
          ok(room >= 6, "currency stays inside its box, look " + (style || "standard") + " (" + room.toFixed(1) + " px)");
        });
      } finally { if (look == null) document.documentElement.removeAttribute("data-style"); else document.documentElement.setAttribute("data-style", look); }
    } finally {
      if (keepStyle == null) bar.removeAttribute("style"); else bar.setAttribute("style", keepStyle);
      side.className = keepSide;
      T.fitTopbar();
      if (keepCur) T.openDashboard(keepCur.id, keepTab, true);
      delete T.S.state.dashboards["user:bar"];
      back.className = keepBack; back.textContent = keepText;
    }
  })();

  // ---- what is shown is readable and true: captions, late columns, trades, "latest", codes in words, policy rates, cut figures, dialogs
  await (async function () {
    var stage = document.createElement("div"), tick = function (ms) { return new Promise(function (r) { setTimeout(r, ms || 30); }); };
    stage.style.cssText = "position:fixed;left:0;top:0;width:700px;height:420px;display:flex;flex-direction:column;background:#1a1a19;z-index:1";
    document.body.appendChild(stage);
    var all = function (sel, host) { return [].slice.call((host || stage).querySelectorAll(sel)); };
    var clear = function () { stage.textContent = ""; };
    var key = function (k, o) { var e = new KeyboardEvent("keydown", Object.assign({ key: k, bubbles: true, cancelable: true }, o)); (document.activeElement || document.body).dispatchEvent(e); return e; };
    try {
      // a caption leaves the plot; a note tied to a date, a panel or a band of its own stays
      var long = "10Y Treasury par yield, constant maturity, percent · to 2026-12-28 &amp; before<br>Second <b>line</b> of the caption", plot = document.createElement("div");
      plot.className = "plot"; stage.appendChild(plot);
      var fig = { data: [{ type: "scatter", x: ["2026-01-02", "2026-01-05"], y: [4.1, 4.2] }], layout: { annotations: [
        { name: "caption", text: long, xref: "paper", yref: "paper", x: 1, y: 0, showarrow: false },
        { name: "date", text: "4:1 split", xref: "x", yref: "paper", x: "2026-01-02", y: 1, showarrow: false }, { name: "panel", text: "Z", xref: "paper", yref: "paper", x: 1, y: 0.34, showarrow: false }] } };
      T.plotFigure(plot, fig);
      var cap = plot.nextElementSibling;
      ok(cap && cap.className === "plot-cap" && cap.children.length === 2 && cap.children[0].textContent === "10Y Treasury par yield, constant maturity, percent · to 2026-12-28 & before" && cap.children[1].textContent === "Second line of the caption",
        "chart: the caption is printed in lines under the plot, as plain text");
      ok(plot.layout.annotations.map(function (a) { return a.name; }).join() === "date,panel" && fig.layout.annotations.length === 3, "chart: only the caption leaves the plot, and the answer itself is not changed");
      ok(getComputedStyle(cap).whiteSpace === "normal" && cap.getBoundingClientRect().top >= plot.getBoundingClientRect().bottom - 1, "chart: the caption wraps, below the plot");
      ok(T.chartFooterInfo({ convention: "Said", layout: fig.layout }).conv === "" && T.chartFooterInfo({ convention: "Said", layout: {} }).conv === "Said", "chart: a caption still counts for the footer");
      stage.style.width = "320px"; await tick(80);
      ok(cap.scrollWidth <= cap.clientWidth, "chart: a long caption is never cut in a narrow card");
      stage.style.width = "700px";
      T.plotFigure(plot, fig);
      ok(all(".plot-cap").length === 1, "chart: drawn again, one caption");
      var png = T.pngExportLayout(plot, "Title", "Source: FRED", { attribution: true }), foot = png.layout.annotations.filter(function (a) { return a.yanchor === "top" && a.y === 0; });
      ok(foot.length === 3 && /constant maturity/.test(foot[0].text) && /&amp; before/.test(foot[0].text) && /FRED/.test(foot[1].text) && foot[1].yshift < foot[0].yshift - 25 && png.layout.margin.b >= -foot[1].yshift + 14,
        "PNG: the caption under the chart, the source below it, room for both");
      var many = Array(60).join("caption words "), wide = { data: [], layout: {}, _caption: [many], offsetWidth: 900, offsetHeight: 400 }, w1 = T.pngExportLayout(wide, "T", "", { attribution: false });
      ok(w1.layout.annotations.length === 1 && w1.layout.annotations[0].text.split("<br>").length > 3 && w1.layout.annotations[0].text.replace(/<br>/g, " ") === many.trim() && w1.height >= 436 + 4 * 15, "PNG: a long caption is broken into lines, no word lost");
      T.plotFigure(plot, { data: fig.data, layout: {} });
      ok(!all(".plot-cap").length, "chart: no caption, no line");
      T.plotFigure(plot, fig); T.plotFigure(plot, { data: [] });
      ok(!all(".plot-cap").length && /No chart data/.test(plot.textContent), "chart: an answer without a chart takes the old caption away");
      ok(T.figureCaption({ annotations: [{ name: "caption", xref: "paper", yref: "paper", text: "the Fed&#39;s range &mdash; 5 &lt; 6" }] })[0] === "the Fed's range \u2014 5 < 6", "chart: a caption reads its characters, not their codes");
      clear();

      // the 2-year yield starts after 3,600 empty rows
      var hist = [];
      for (var i = 0; i < 5000; i++) hist.push({ date: new Date(Date.UTC(1962, 0, 2 + i)).toISOString().slice(0, 10), DGS10: 4 + (i % 9) / 100, DGS2: i < 3600 ? null : 3.5 + (i % 7) / 100, GONE: null });
      var late = T.table(stage, { data: hist });
      ok(late.shownFields().join() === "date,DGS10,DGS2" && !late.cols.some(function (c) { return c.field === "GONE"; }) && /\d\.\d\d/.test(all("tbody tr:first-child td")[2].textContent),
        "table: a column that starts late is shown and typed as numbers; one with no figure at all is not (" + late.shownFields().join() + ")");
      clear();
      var big = []; for (i = 0; i < 60000; i++) { var br = { date: "2026-01-02", n: i }; for (var j = 0; j < 12; j++) br["e" + j] = null; big.push(br); }
      var t0 = performance.now(); T.table(stage, { data: big }); var took = performance.now() - t0;
      ok(took < 1500, "table: 60,000 rows with twelve empty columns open quickly (" + Math.round(took) + " ms)");
      clear();
      var mid = []; for (i = 0; i < 6000; i++) mid.push(i > 2900 && i < 3100 ? { date: "2026-01-02", n: i, halted: -1.5 } : { date: "2026-01-02", n: i });
      ok(T.table(stage, { data: mid }).cols.some(function (c) { return c.field === "halted" && c.type === "number"; }), "table: a field only the middle rows have is a column too");
      clear();

      // trades of one minute at one price
      var deal = function (v, s) { return { date: "2026-12-29T16:00:00-05:00", symbol: "RY", price: 264.31, volume: v, exchange: "TSX", seller_name: s }; };
      var trades = T.table(stage, { data: [deal(1, "A"), deal(2, "B"), deal(3, "C"), deal(4, "D")] }).shownFields();
      ok(trades.join() === "date,price,volume,seller_name", "table: a price and a time that are the same on every row stay; symbol and exchange still go (" + trades.join() + ")");
      clear();

      // "latest" is a day of the figures
      var said = function (row, more) { var m = null, d = document.createElement("div"); T.table(d, Object.assign({ data: [Object.assign({ name: "A", v: 1 }, row), Object.assign({ name: "B", v: 2 }, row)], onCount: function (_, x) { m = x; } }, more)); return m.latest; };
      ["end_date", "period_end", "start_date", "inception_date", "launch_date", "listing_date", "issue_date", "ipo_date", "expiry_date", "period_beginning", "established_date", "first_stock_price_date", "first_fundamental_date"].forEach(function (f) { var r = {}; r[f] = "2019-05-01"; ok(said(r) === "", "table: " + f + " is not the day of the figures"); });
      ok(said({ launch_date: "2019-05-01", date: "2026-01-05" }) === "2026-01-05" && said({ period_ending: "2025-12-31" }) === "2025-12-31", "table: the data's own day is still named");

      // a code in words, for the eye only
      var LAB = { f: { recommendation: { labels: { strong_buy: "Strong buy", underperform: "Underperform" } } } };
      var rec = T.table(stage, { spec: LAB, data: [{ symbol: "A", recommendation: "strong_buy", n: 3 }, { symbol: "B", recommendation: "underperform", n: 4 }, { symbol: "C", recommendation: "odd_code", n: 4 }] });
      var words = all("tbody tr").map(function (r) { return r.cells[1].textContent; }).join();
      ok(words === "Strong buy,Underperform,odd_code" && /A,strong_buy,3/.test(rec.toCSV()), "table: strong_buy reads Strong buy, a file keeps the code (" + words + ")");
      rec.setFilter("strong buy"); ok(all("tbody tr").length === 1, "table: the filter finds the words");
      rec.setFilter(""); rec.setTranspose(true); ok(/Strong buy/.test(stage.textContent), "table: the words also in a flipped record");
      clear();

      // policy rates: one rule, 4.125 never 4.13
      var RATE = { field: "rate", headerName: "Policy rate", cellDataType: "number", decimalPlaces: 2, maxDecimals: 3, suffix: "%", word: { field: "code", is: "US", text: "midpoint" } };
      var pol = T.table(stage, { curated: true, colDefs: [{ field: "country", headerName: "Bank", cellDataType: "text" }, RATE, { field: "code", hide: true }],
        data: [["United States", "US", 4.125], ["A", "A", 3.875], ["B", "B", 5.375], ["C", "C", 5.125], ["Euro area", "XM", 2.75], ["D", "D", 2]].map(function (r) { return { country: r[0], code: r[1], rate: r[2] }; }) });
      words = all("tbody tr").map(function (r) { return r.cells[1].textContent; }).join();
      ok(words === "midpoint 4.125%,3.875%,5.375%,5.125%,2.75%,2.00%" && /^Bank,Policy rate \(%\),Policy rate basis\r\nUnited States,4\.125,midpoint\r\nA,3\.875,\r/.test(pol.toCSV()), "policy rates: three decimals where the figure has them, the Fed's says midpoint, a copy keeps the number (" + words + ")");
      var small = T.el("div", { class: "w narrow xs", style: { width: "300px", height: "200px", position: "relative" } }); stage.appendChild(small); small.appendChild(pol.el);
      var fedCell = pol.el.querySelector("tbody tr td:nth-child(2)");
      ok(fedCell.scrollWidth <= fedCell.clientWidth && getComputedStyle(fedCell.querySelector(".cw")).display === "block" && fedCell.textContent === "midpoint 4.125%", "policy rates: in the narrowest card the word stands above the figure, and neither is cut");
      clear();

      // scrolled sideways, no figure loses its minus sign
      var cut = function () { return all("td.cut").map(function (c) { return c.textContent; }).join(); };
      var move = function (tv, x) { tv.el.scrollLeft = x; tv.el.dispatchEvent(new Event("scroll")); };
      var half = function (tv, pins) {                       // every figure on screen is whole, or hidden whole
        var edge = Math.max.apply(null, all("thead th.pin", tv.el).slice(0, pins).map(function (t) { return t.getBoundingClientRect().right; }));
        return all("tbody td.n:not(.pin):not(.cut)", tv.el).filter(function (td) { var r = document.createRange(); r.selectNodeContents(td); var b = r.getBoundingClientRect(); return b.left < edge - 0.5 && b.right > edge + 0.5; }).length;
      };
      var wideRow = function (n) { var r = { name: "Company number " + n, symbol: "SYM" + n }; for (var k = 0; k < 14; k++) r["chg_" + k] = k % 2 ? 1234.5 : -88.88; return r; };
      stage.style.width = "420px";
      var one = T.table(stage, { data: [1, 2, 3].map(wideRow) }), seenCut = 0, left = 0;
      for (var x = 0; x <= 600; x += 7) { move(one, x); left += half(one, 1); if (cut()) seenCut++; }
      ok(all("th.pin").length === 1 && left === 0 && seenCut > 10, "table: one pinned column, at no scroll position is part of a figure left without its sign (" + left + " of 86 positions; hidden whole at " + seenCut + ")");
      var hid = all("td.cut")[0] || (move(one, 40), all("td.cut")[0]);
      for (x = 1; !hid && x < 200; x += 5) { move(one, x); hid = all("td.cut")[0]; }
      ok(hid && getComputedStyle(hid).color === "rgba(0, 0, 0, 0)" && getComputedStyle(hid, "::after").content.indexOf("‹") >= 0 && hid.title, "table: a hidden figure leaves a mark and its hover text");
      move(one, 0); ok(!all("td.cut").length, "table: scrolled back, every figure is there");
      clear();
      var two = T.table(stage, { curated: true, colDefs: [{ field: "date", headerName: "Date", cellDataType: "text", pinned: "left" }, { field: "symbol", headerName: "Symbol", cellDataType: "text", pinned: "left" }].concat(
        Array.apply(null, Array(12)).map(function (_, k) { return { field: "chg_" + k, headerName: "Chg " + k, cellDataType: "number", decimalPlaces: 2 }; })), data: [1, 2, 3].map(function (n) { return Object.assign(wideRow(n), { date: "2026-12-29" }); }) });
      left = 0; var over = 0;
      for (x = 0; x <= 500; x += 9) { move(two, x); left += half(two, 2); var p = all("tbody tr:first-child td.pin").map(function (t) { return t.getBoundingClientRect(); }); if (p[1].left < p[0].right - 0.5) over++; }
      ok(left === 0 && over === 0, "table: Date and Symbol pinned side by side, no overlap and no lost sign (" + left + ", " + over + ")");
      ok(all("tbody td.pin").every(function (t) { return !/rgba\(.*, 0(\.\d+)?\)|transparent/.test(getComputedStyle(t).backgroundColor); }), "table: pinned cells are opaque");
      clear();

      // the same for figures sent as text (the economic calendar prints each with its own unit), and the mark never hides what can be read
      var BASE = "Upper bound of the range", textCol = function (f) { return { field: f, headerName: f, cellDataType: "text", tipField: "convention", word: { field: "convention", is: BASE, text: "upper bound" } }; };
      var card = function (w) { var c = T.el("div", { class: "w narrow", style: { width: w + "px", height: "440px", flex: "none", position: "relative", display: "flex", flexDirection: "column" } }); stage.appendChild(c); return c; };
      var glyphs = function (td) { var l = Infinity, r = -Infinity, w = document.createTreeWalker(td, NodeFilter.SHOW_TEXT), t; while ((t = w.nextNode())) { var g = document.createRange(); g.selectNodeContents(t); [].forEach.call(g.getClientRects(), function (b) { if (b.width) { l = Math.min(l, b.left); r = Math.max(r, b.right); } }); } return { left: l, right: r }; };
      // over every scroll position: figures shown without their start, and cells hidden though all of their text can be read
      var sweep = function (tv, pick, to) {
        var out = { lost: 0, wrong: 0, cut: 0 };
        for (var s = 0; s <= to; s++) {
          move(tv, s);
          var edge = Math.max.apply(null, all("thead th.pin", tv.el).map(function (t) { return t.getBoundingClientRect().right; }));
          all("tbody td:not(.pin)", tv.el).filter(pick).forEach(function (td) {
            var g = glyphs(td), hid = td.classList.contains("cut");
            if (hid) out.cut++;
            if (!hid && g.left < edge - 0.5 && g.right > edge + 0.5) out.lost++;
            if (hid && g.left >= edge) out.wrong++;
          });
        }
        return out;
      };
      var prints = ["-31.0", "-1.1%", "-0.40%", "\u22122.389B", "(5.2%)", "-$17.2B", "$-3.1", "+0.3%", "1,204K", "4.25%", "<0.1", "<-0.1", ">5.0%", "\u2265 2.5x"];
      var calCols = [{ field: "date", headerName: "Date", cellDataType: "text", pinned: "left" }, { field: "event", headerName: "Event", cellDataType: "text" }].concat(["actual", "consensus", "previous"].map(textCol), { field: "tail", headerName: "A last column wide enough to scroll all the others away", cellDataType: "text" }, { field: "convention", headerName: "Basis", cellDataType: "text", hide: true });
      var cal = T.table(card(300), { curated: true, colDefs: calCols, data: prints.map(function (p, k) { return { date: "2026-12-2" + k % 9, event: "10-Year Note, release number " + k, actual: p, consensus: p, previous: p, tail: "t", convention: k === 9 ? BASE : "" }; }) });
      var got = sweep(cal, function (td) { return td.cellIndex > 1 && td.cellIndex < 5; }, cal.el.scrollWidth - cal.el.clientWidth);
      ok(got.lost === 0 && got.wrong === 0 && got.cut > 50, "table: a figure in a text column is whole or hidden whole at every scroll position (" + JSON.stringify(got) + ")");
      // what counts as a figure: text that still reads as a number, another one, once its first characters are covered
      var FIGS = ["-0.40%", "-31.0", "-2.389B", "(1.2)", "(5.2%)", "\u22125", "\u20135.1", "+0.3%", "-5", "$-3.1", "-$17.2B", "$1,234.5", "US$ 12", "USD -5.1", "1,204K", "51.9", "12.29", ".5", "0.25%", "3.5x", "25 bp", "-3 bps", "+1.5pp", "1.2bn", "3.4Bn", "5.2B USD",
        "5%", "7", "12M", "-1M", "1.5M", "<0.1", "<-0.1", ">5.0%", "< 0.1", "<=0.5%", "\u22642", "\u22652.5", "~3.1%", "\u22483", "\u00b10.5", "2.5% (Q3)", "-0.4% y/y", "4.00\u20134.25%", "-1.2% to 3%", "4.00%-4.25%", "4.00-4.25"];
      var WORDS = ["12.29.2026", "2026.12.29", "2026-12-29", "2026-12", "10-12", "12/29/2026", "Dec 29", "MAY 5", "Q4 2026", "2025\u20132026", "...", "\u2026", ".", "-", "\u2013", "<", "", "-2 days", "+1 day", "- 2 days late", "1M", "3M", "6M", "3m", "1Y", "10Y", "2s10s", "10-K", "8-K", "144A", "3M Company", "10-Year Note Auction",
        "4:15 p.m.", "16:30", "192.168.1.1", "1.2.3", "N/A", "<none>", "> all", "-foo", "H.15", "5 of 7", "+1 416 555 0100"];
      var badFig = FIGS.filter(function (t) { return !T.isFigure(t); }), badWord = WORDS.filter(function (t) { return T.isFigure(t); });
      ok(!badFig.length, "table: read as figures (not: " + badFig.join(" | ") + ")"); ok(!badWord.length, "table: not read as figures (yet: " + badWord.join(" | ") + ")");
      var other = T.table(card(300), { curated: true, colDefs: [{ field: "date", headerName: "Date", cellDataType: "text", pinned: "left" }].concat(["w1", "w2", "w3", "w4"].map(function (f) { return { field: f, headerName: f + " words", cellDataType: "text" }; })), data: WORDS.filter(Boolean).slice(0, 14).map(function (t) { return { date: "2026-12-21 10:00", w1: t, w2: t, w3: t, w4: t }; }) });
      got = sweep(other, function () { return true; }, other.el.scrollWidth - other.el.clientWidth);
      ok(other.el.scrollWidth > other.el.clientWidth + 40 && got.cut === 0, "table: dates, tenors and words are never hidden (" + JSON.stringify(got) + ")");
      got = sweep(cal, function (td) { return td.cellIndex === 1; }, 200);
      ok(got.cut === 0 && got.lost > 0, "table: words may pass under the pinned column, they are not hidden (" + JSON.stringify(got) + ")");
      move(cal, 0);
      var fed = all("tbody tr")[9].cells[2], plainRow = all("tbody tr")[8].cells[2];
      // a file has no hover and no words beside a figure: what explains a figure goes with it, the figures stay raw
      var lines = cal.toCSV().split("\r\n");
      ok(/,Basis$/.test(lines[0]) && lines[10] === "2026-12-20,\"10-Year Note, release number 9\",4.25%,4.25%,4.25%,t," + BASE && /,-31\.0,t,$/.test(lines[1]), "copy: a hidden basis is written beside the raw figures (" + lines[0] + " | " + lines[10] + " | " + lines[1] + ")");
      ok(cal.toCSV("\t").split("\r\n")[10].split("\t")[6] === BASE, "copy: the same in what is pasted into a sheet");
      cal.setFilter("number 3"); ok(!/Basis/.test(cal.toCSV()), "copy: no basis column when no exported row has one"); cal.setFilter("");
      cal.setColumns(["date", "event"]); ok(!/Basis/.test(cal.toCSV()), "copy: nor when the figures it explains are not shown"); cal.setColumns(["date", "actual", "convention"]); ok(cal.toCSV().split("\r\n")[0].match(/Basis/g).length === 1, "copy: a basis on screen is not written twice"); cal.setColumns(null);
      var noted = T.table(document.createElement("div"), { curated: true, colDefs: [{ field: "n", headerName: "Name", cellDataType: "text" }, { field: "gdp", headerName: "GDP", cellDataType: "number" }, { field: "v", headerName: "V", cellDataType: "number" }, { field: "src", headerName: "Series", cellDataType: "text", hide: true, explains: ["gdp"] }, { field: "id", headerName: "ID", cellDataType: "text", hide: true }], data: [{ n: "A", gdp: 1, v: 2, src: "namq", id: "x1" }, { n: "B", gdp: 3, v: 4, src: "", id: "x2" }] });
      ok(noted.toCSV() === "Name,GDP,V,Series\r\nA,1,2,namq\r\nB,3,4,", "copy: a column that says what it explains goes too, a hidden key does not (" + noted.toCSV() + ")");
      noted.setTranspose(true); ok(/\r\nSeries,namq,?$/.test(noted.toCSV()) && !/x1/.test(noted.toCSV()), "copy: also from a flipped record (" + noted.toCSV() + ")");
      ok(fed.textContent === "upper bound 4.25%" && fed.querySelector(".cw") && /Upper bound of the range/.test(fed.title) && fed.classList.contains("has-tip") && plainRow.textContent === "1,204K" && !plainRow.classList.contains("has-tip"),
        "table: the basis of a figure stands beside it, in full on hover, and only on its own row (" + fed.textContent + " | " + fed.title + ")");
      clear();
      // the policy rate of a narrow card: its word stands above the figure, which is right-aligned
      var bank = T.table(card(340), { curated: true, colDefs: [{ field: "country", headerName: "Central bank", cellDataType: "text", pinned: "left" }, Object.assign({}, RATE, { headerName: "Policy rate, percent a year" })].concat(
        [1, 2, 3, 4, 5].map(function (k) { return { field: "x" + k, headerName: "Moved on " + k, cellDataType: "text" }; })), data: [["United States", "US", 4.125], ["Euro area", "XM", 2.75]].map(function (r) { return { country: r[0], code: r[1], rate: r[2], x1: "2026-12-10", x2: "2026-12-10", x3: "a", x4: "b", x5: "c" }; }) });
      got = sweep(bank, function (td) { return td.cellIndex === 1; }, bank.el.scrollWidth - bank.el.clientWidth);
      ok(got.lost === 0 && got.wrong === 0 && got.cut > 0, "policy rates: a narrow card hides the figure only while part of its text is covered (" + JSON.stringify(got) + ")");
      bank.setTranspose(true); ok(/midpoint 4\.125%/.test(stage.textContent) && !/midpoint 2\.75%/.test(stage.textContent), "policy rates: the flipped record says midpoint too");
      clear();
      // a third pinned column scrolls with the rest, and is held to the same rule
      var three = T.table(stage, { curated: true, colDefs: ["a", "b", "c"].map(function (f) { return { field: f, headerName: f, cellDataType: f === "c" ? "number" : "text", pinned: "left" }; }).concat([1, 2, 3, 4, 5, 6, 7, 8].map(function (k) { return { field: "d" + k, headerName: "Change " + k, cellDataType: "number" }; })),
        data: [1, 2].map(function () { var r = { a: "Name", b: "SYM", c: -1234.56 }; for (var k = 1; k < 9; k++) r["d" + k] = -88.88; return r; }) });
      var third = 0; for (x = 0; x <= 80; x++) { move(three, x); third += all("tbody td.cut").filter(function (t) { return t.cellIndex === 2; }).length; }
      ok(third > 0, "table: the third pinned column loses no sign either (" + third + ")");
      clear(); stage.style.width = "700px";

      // pinned cells hide what passes behind them, whatever the state of the row
      var states = T.table(stage, { curated: true, colDefs: [{ field: "name", headerName: "Name", cellDataType: "text", pinned: "left" }, { field: "pe", headerName: "P/E", cellDataType: "number" }], data: [{ name: "Subject", pe: 5, _hl: true }, { name: "One", symbol: "ZZ01", pe: 10 }, { name: "Two", symbol: "ZZ02", pe: 20 }, { name: "Peer median", pe: 15, _pin: true, _stat: "median" }] });
      all(".comp-excl-btn")[0].click();
      var solid = function (td) { var s = getComputedStyle(td); return s.opacity === "1" && !/^rgba\(|transparent|\/ /.test(s.backgroundColor); };
      var clearPins = all("tbody td.pin").filter(function (t) { return !solid(t); }).map(function (t) { return t.parentNode.className; });
      var outRow = all("tr.comp-excl")[0], inRow = all("tbody tr").filter(function (r) { return r.cells[0].textContent.indexOf("Two") >= 0; })[0];
      ok(outRow && !clearPins.length, "table: the pinned name is opaque in every row, also of a peer left out (" + clearPins.join() + ")");
      ok(getComputedStyle(outRow.cells[0]).color !== getComputedStyle(inRow.cells[0]).color && /line-through/.test(getComputedStyle(outRow.cells[0]).textDecorationLine), "peers: a peer left out still looks left out");
      ["hl", "pinrow", "tot", "sub", "comp-excl", "comp-excl hl", "comp-excl tot", "node"].forEach(function (k) { inRow.className = k; ok(solid(inRow.cells[0]), "table: pinned cell opaque in a row marked " + k); });
      // no look is on here: the hover rules of Pro and Glass are checked with their look on, in test_look_tables.py
      [].slice.call(document.styleSheets).forEach(function (sh) { var rules = []; try { rules = [].slice.call(sh.cssRules); } catch (e) { rules = []; } rules.filter(function (r) { return /\.tv tr[^,]*:hover/.test(r.selectorText || "") && !/\[data-style/.test(r.selectorText) && !/td\.heat/.test(r.selectorText); }).forEach(function (r) {      // lt-allow: a stylesheet of another origin has no readable rules, so there is none to check
        inRow.className = ""; inRow.cells[0].style.cssText = r.style.cssText; ok(solid(inRow.cells[0]), "table: pinned cell opaque under the pointer (" + r.selectorText + ")"); inRow.cells[0].style.cssText = ""; }); });
      clear();

      // who the peer summary is made of
      var comps = T.table(stage, { curated: true, data: [{ name: "Subject", symbol: "SUBJ", pe: 50, _hl: true }, { name: "One", symbol: "ZZ01", pe: 10 }, { name: "Two", symbol: "ZZ02", pe: 20 }, { name: "Three", symbol: "ZZ03", pe: 60 },
        { name: "Peer median", symbol: "", pe: 20, _pin: true, _stat: "median" }] });
      var note = function () { return (all(".comp-pop")[0] || { textContent: "" }).textContent; }, btn = function (s) { return all(".comp-excl-btn").filter(function (b) { return b.getAttribute("aria-label").indexOf(s) >= 0; })[0]; };
      ok(btn("ZZ01").getAttribute("aria-label") === "Exclude ZZ01 from summaries" && note() === "" && !/In summary/.test(comps.toCSV()), "peers: each toggle names its peer; with all in, nothing to say");
      btn("ZZ01").focus(); btn("ZZ01").click();
      ok(document.activeElement === btn("ZZ01") && btn("ZZ01").getAttribute("aria-label") === "Include ZZ01 in summaries" && note() === "Summary uses 2 of 3 peers", "peers: the toggle keeps the focus, the line counts who is in (" + note() + ")");
      comps.setFilter("Three");
      var csv = comps.toCSV().split("\r\n");
      ok(note() === "Summary uses 2 of 3 peers · 2 hidden by filter" && csv[0] === "Name,Symbol,Pe,In summary".replace("Pe", comps.cols[2].name) && /^Three,ZZ03,60,yes$/.test(csv[1]) && /In the summary: ZZ02 ZZ03\. Left out: ZZ01\. Hidden by filter: ZZ01 ZZ02/.test(csv[csv.length - 1]),
        "peers: a filter changes no summary, and a filtered copy names every peer (" + note() + " | " + csv.join(" / ") + ")");
      comps.setFilter(""); ok(/One,ZZ01,10,no/.test(comps.toCSV()), "peers: a copy marks who is left out");
      btn("ZZ01").click(); ok(note() === "", "peers: all in again");
      clear();

      // dialogs from the keyboard
      var opener = document.createElement("button"), behind = document.createElement("textarea"), closed = 0;
      opener.textContent = "Open"; behind.value = "private list"; stage.appendChild(opener); stage.appendChild(behind); opener.focus();
      var a = T.el("button", {}, "First"), b = T.el("button", {}, "Last"), box = T.el("div", { class: "modal" }, [T.el("b", null, "My dialog"), a, T.el("button", { disabled: true }, "Off"), b]);
      var m = T.modal(box, function () { closed++; });
      ok(box.getAttribute("role") === "dialog" && box.getAttribute("aria-modal") === "true" && document.getElementById(box.getAttribute("aria-labelledby")).textContent === "My dialog" && document.activeElement === a, "dialog: role, modal, name, and the focus moves in");
      ok(stage.inert && document.getElementById("app").inert && !document.getElementById("pop-root").inert, "dialog: everything behind is inert, its popovers are not");
      behind.focus(); ok(box.contains(document.activeElement), "dialog: the page behind cannot take the focus");
      b.focus(); var fwd = key("Tab"); ok(fwd.defaultPrevented && document.activeElement === a, "dialog: Tab from the last button goes to the first");
      var bk = key("Tab", { shiftKey: true }); ok(bk.defaultPrevented && document.activeElement === b, "dialog: Shift+Tab from the first goes to the last");
      ok(!key("Tab", { shiftKey: true }).defaultPrevented, "dialog: in between, the browser's own order");
      var own = T.el("input", { "data-own-esc": "1" }), m2 = T.modal(T.el("div", { class: "modal" }, [T.el("b", null, "Second"), own]), null, "Named");
      ok(m2.el.firstChild.getAttribute("aria-label") === "Named" && m.el.inert && document.activeElement === own, "dialog: one over another, the lower one is inert");
      key("Escape"); ok(m2.el.isConnected && m.el.isConnected, "dialog: a field that cancels itself keeps Escape");
      own.removeAttribute("data-own-esc"); key("Escape");
      ok(!m2.el.isConnected && m.el.isConnected && !m.el.inert && stage.inert && document.activeElement === b && closed === 0, "dialog: Escape closes the top one only, and gives back the focus");
      key("Escape");
      ok(closed === 1 && !stage.inert && !document.getElementById("app").inert && document.activeElement === opener, "dialog: closed, the page is live again and its opener has the focus");

      // the clipboard refused: the text alone in a field
      var clipWas = Object.getOwnPropertyDescriptor(navigator, "clipboard"), execWas = document.execCommand;
      Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: function () { return Promise.reject(new Error("no")); } } });
      document.execCommand = function () { return false; };
      try {
        opener.focus(); m = T.modal(T.el("div", { class: "modal" }, [T.el("b", null, "Report"), T.el("button", {}, "Copy")]));
        var res = await T.copyText("a\tb\n<1> & 2", "Report"), field = document.activeElement;
        ok(res === false && field.tagName === "TEXTAREA" && field.readOnly && field.value === "a\tb\n<1> & 2" && field.getAttribute("aria-label") === "Report to copy" && field.closest("[role=dialog]") && field.selectionStart === 0 && field.selectionEnd === field.value.length,
          "copy refused: the exact text, selected, in a labelled read-only field of a dialog");
        ok(m.el.inert && stage.inert && !document.querySelector(".copy-ta"), "copy refused: nothing behind can be selected");
        key("Escape"); ok(m.el.isConnected && document.activeElement.textContent === "Copy", "copy refused: Escape goes back to the button");
        Object.defineProperty(navigator, "clipboard", { configurable: true, value: { writeText: function () { throw new Error("no"); } } });
        try { res = await T.copyText("again", "Report"); } catch (e) { res = "threw"; } ok(res === false && document.activeElement.value === "again", "copy refused at once: the same field"); key("Escape"); m.close();
      } finally { delete navigator.clipboard; if (clipWas) Object.defineProperty(navigator, "clipboard", clipWas); delete document.execCommand; if (document.execCommand !== execWas) document.execCommand = execWas; }

      // the list editor keeps the place
      var keepAll = T.lists.all, PS = T.privateState(), keepLists = PS.watchlists, keepActive = PS.watchlist, saveFn = T.saveState, changed = T.lists.changed, saveWas = JSON.stringify(PS);
      T.lists.changed = T.saveState = function () {};
      PS.watchlists = [{ id: "main", name: "Mine", symbols: ["AAPL", "RY.TO", "MSFT"].concat(Array.apply(null, Array(40)).map(function (_, k) { return "S" + k; })) }]; PS.watchlist = "main";
      try {
        T.lists.editWatchlist("main");
        var dlg = document.querySelector(".modal.le"), act = function (n) { var hit = all("button", dlg).filter(function (x) { return x.getAttribute("aria-label") === n; })[0]; ok(hit, "list: a button named " + n + " among " + all("button", dlg).slice(0, 12).map(function (x) { return x.getAttribute("aria-label"); }).join()); return hit; }, now = function () { return document.activeElement.getAttribute("aria-label"); };
        act("Move RY.TO down").focus(); document.activeElement.click();
        ok(now() === "Move RY.TO down" && PS.watchlists[0].symbols.slice(0, 3).join() === "AAPL,MSFT,RY.TO", "list: a moved symbol keeps the focus on the same button");
        act("Remove RY.TO").focus(); document.activeElement.click(); ok(now() === "Remove S0", "list: after a removal the next symbol has the focus (" + now() + ")");
        act("Remove S39").focus(); var rowsBox = dlg.querySelector(".le-rows"); rowsBox.scrollTop = 500; var at = rowsBox.scrollTop; document.activeElement.click();
        ok(now() === "Remove S38" && (at === 0 || rowsBox.scrollTop > 0), "list: the last one removed, the one before; the list stays where it was");
        PS.watchlists[0].symbols = ["AAPL"]; act("Remove S38").click(); act("Remove AAPL") && (act("Remove AAPL").focus(), document.activeElement.click());
        ok(document.activeElement.classList.contains("le-add"), "list: empty, the add box has the focus");
        key("Escape");
      } finally { PS.watchlists = keepLists; PS.watchlist = keepActive; if (keepLists === undefined) delete PS.watchlists; if (keepActive === undefined) delete PS.watchlist; T.lists.changed = changed; T.saveState = saveFn; T.lists.all = keepAll; }
      ok(JSON.stringify(PS) === saveWas, "list: the check leaves the saved state as it was");

      // a list opened low on a short page goes above its box, never over it
      var low = T.el("input", { style: { position: "fixed", left: "20px", top: (window.innerHeight - 150) + "px", height: "24px" } });
      stage.appendChild(low);
      T.popover(low, T.el("div", null, T.el("div", { class: "pop-list" }, Array.apply(null, Array(60)).map(function (_, k) { return T.el("div", { class: "opt" }, "Row " + k); }))), { width: 300 });
      var pr = document.querySelector("#pop-root .pop").getBoundingClientRect(), ir = low.getBoundingClientRect();
      ok((pr.bottom <= ir.top || pr.top >= ir.bottom) && pr.top >= 8 && pr.bottom <= window.innerHeight - 7, "popover: beside its box and inside the window (" + [pr.top, pr.bottom, ir.top].map(Math.round).join() + ")");
      T.closePop();
    } finally {
      T.closePop(); stage.remove();
      all(".modal-bg", document).forEach(function (x) { x.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); });
    }
  })();

  // ---- a chart follows its columns, a series box takes series, trades name their currency, a surprise can be n.m.
  await (async function () {
    var keepFetch = window.fetch, keepReq = T.request, stage = document.createElement("div"), card, tick = function (ms) { return new Promise(function (r) { setTimeout(r, ms || 40); }); };
    stage.style.cssText = "position:fixed;left:0;top:0;width:900px;height:420px;display:flex;flex-direction:column;background:#1a1a19;z-index:1";
    document.body.appendChild(stage);
    var days = ["2026-12-22", "2026-12-23", "2026-12-24"], item = { uid: "f-0", widgetId: "x_fredlike", backend: "x", params: { symbol: "DGS10,DGS2" }, view: "chart" };
    window.fetch = function (u) {
      var m = /\/__fredlike.*[?&]symbol=([^&]*)/.exec(String(u));
      if (!m) return keepFetch.apply(window, arguments);
      var rows = days.map(function (d, i) { var r = { date: d }; decodeURIComponent(m[1]).split(",").forEach(function (s, k) { r[s] = 4 + k + i / 100; }); return r; });
      return Promise.resolve({ ok: true, status: 200, headers: new Headers({ "content-type": "application/json" }), text: function () { return Promise.resolve(JSON.stringify({ results: rows })); } });
    };
    try {
      card = T.widget({ item: item, def: { widgetId: "x_fredlike", name: "Series", type: "table", endpoint: "/__fredlike", params: [{ paramName: "symbol", value: "", type: "text", show: true }], data: { table: { columnsDefs: [{ field: "date", headerName: "Date", cellDataType: "date" }] } } },
        backend: { id: "x", url: "http://127.0.0.1:6950" }, scroller: stage, groupOf: function () { return null; }, groupsOf: function () { return []; }, overrides: function () { return {}; }, setView: function () {}, setGroup: function () {},
        broadcast: function () { return false; }, siblings: function () { return []; }, alternatives: function () { return []; }, hasFreeOnTab: function () { return false; }, onChange: function () {}, onRemove: function () {}, relayout: function () {} });
      stage.appendChild(card.node);
      var said = function () { var b = card.node.querySelector(".chart-cfg-fold"); return b ? b.textContent : ""; };
      var lines = function () { var p = card.node.querySelector(".plot"); return ((p && p.data) || []).map(function (t) { return t.name + ":" + t.y.filter(function (v) { return v != null; }).length; }).join(); };
      var show = async function (ids) { card.setParamValue("symbol", ids); await tick(60); return said() + " | " + lines(); };
      card.refresh(true); await tick(60);
      ok(said() === "DGS10 by Date" && lines() === "DGS10:3", "chart mode: the first series is drawn (" + said() + " | " + lines() + ")");
      var now = await show("DGS2");
      ok(now === "DGS2 by Date | DGS2:3", "chart mode: the chart follows the series that is there (" + now + ")");
      ok(card.node.querySelector(".w-foot .as-of").textContent === "latest 2026-12-24", "chart mode: the footer has the date of the newest point, not only the time it was fetched (" + card.node.querySelector(".w-foot").textContent + ")");
      now = await show("DGS10,DGS2");
      ok(now === "DGS10 by Date | DGS10:3", "chart mode: and back (" + now + ")");
      item.chart = { x: "date", ys: ["DGS2"], split: "", type: "bar" }; delete item._guessedChart;
      now = await show("DGS2,DGS30");
      ok(now === "DGS2 by Date | DGS2:3", "chart mode: the reader's own column is kept while it is there (" + now + ")");
      now = await show("DGS30");
      ok(now === "DGS30 by Date | DGS30:3" && /DGS2 is not in this answer/.test(card.node.querySelector(".chart-cfg").textContent) && item.chart.ys.join() === "DGS2" && card.node.querySelector(".plot").data[0].type === "bar",
        "chart mode: gone, another one is drawn and the card says so; the choice itself is not touched (" + now + ")");
      now = await show("DGS2,DGS30");
      ok(now === "DGS2 by Date | DGS2:3" && !/not in this answer/.test(card.node.querySelector(".chart-cfg").textContent), "chart mode: the choice is back with its column (" + now + ")");
    } finally { if (card) card.destroy(); window.fetch = keepFetch; stage.textContent = ""; }
    var guess = T.chartFor({ x: "day", ys: ["a"], split: "who", type: "bar" }, [{ field: "date", type: "date", name: "Date" }, { field: "a", type: "number", name: "A" }], [{ date: "2026-12-24", a: 1 }]);
    ok(guess.x === "date" && guess.ys.join() === "a" && guess.split === "" && guess.type === "bar" && !guess.missing, "chart mode: an axis or a split that is gone is replaced, the rest stays");

    // the box of a dashboard whose cards take FRED IDs
    ok(T.sec.boxKind(["economy_fred_search_fred_obb", "economy_fred_series_fred_obb", "fred_economy_release_table_custom_obb"]) === "fred" && T.sec.boxKind(["economy_survey_bls_series_bls_obb"]) === "code" && T.sec.boxKind(["ecb_indicators_ecb_obb"]) === "code"
      && T.sec.boxKind(["deribit_market_ticker_deribit_obb", "derivatives_options_chains_deribit_obb", "derivatives_futures_info_deribit_obb"]) === "code" && T.sec.boxKind(["x_chart", "economy_fred_series_fred_obb"]) === "" && T.sec.boxKind(["ffiec_ubpr_federal_reserve_obb"]) === "" && T.sec.boxKind([]) === "",
      "box: series and exchange codes take IDs; a box that also drives a security card, a bank's ticker or nothing takes securities");
    var keepCur = T.S.cur, keepTab = T.S.tabId, asked = [], hold = null, group = { name: "Series", paramName: "symbol", value: "RSAFS" };
    T.request = function (url) {
      var m = /^\/x\/(search|series_search)\?query=(.*)$/.exec(url);
      if (!m) return keepReq.apply(T, arguments);
      asked.push(m[1]);
      var rows = m[1] === "search" ? [{ symbol: "DGS2B.NX", name: "Turbo", type: "equity", type_label: "Equity", exchange: "ENX" }]
        : /^dgs2$/.test(decodeURIComponent(m[2])) ? [{ symbol: "DGS2", name: "2-Year Constant Maturity", type_label: "Daily", exchange: "%" }, { symbol: "DGS20", name: "20-Year", type_label: "Daily", exchange: "%" }]
          : /treasury/.test(m[2]) ? [{ symbol: "DGS2", name: "2-Year Constant Maturity", type_label: "Daily", exchange: "%" }] : [{ symbol: "DGS2MO", name: "2-Month", type_label: "Daily", exchange: "%" }];
      var answer = { ok: true, status: 200, json: function () { return Promise.resolve({ results: rows }); }, text: function () { return Promise.resolve(JSON.stringify({ results: rows })); } };
      return hold ? hold.then(function () { return answer; }) : Promise.resolve(answer);
    };
    // This dashboard exists only here. A save would rightly drop what refers to it and draw the page again.
    var keepSave = T.saveState;
    await T.writer.flush(); T.saveState = function () {};
    var open = function (g, ids) { T.S.cur = { id: "user:box", name: "Box", source: "user", groups: [g], tabs: [{ id: "t", name: "T", items: ids.map(function (w, i) { return { uid: "b" + i, widgetId: w, backend: "v5", params: {}, groups: [g.name] }; }) }] }; T.S.tabId = "t"; T.paintGroups(); };
    var box = function () { return document.querySelector('#groups input[data-group-param="symbol"]'); };
    var type = async function (v, ms) { box().focus(); box().value = v; box().dispatchEvent(new Event("input", { bubbles: true })); await tick(ms || 180); };
    var press = function (k) { box().dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })); };
    var opts = function () { return [].map.call(document.querySelectorAll("#pop-root .goto-list .opt .gl"), function (o) { return o.textContent; }).join(); };
    try {
      open(group, ["economy_fred_search_fred_obb", "economy_fred_series_fred_obb"]);
      await type("DGS2");
      ok(opts() === "DGS2,Search FRED for “DGS2”" && !asked.length, "series box: typing asks nobody (" + opts() + " asked " + asked.join() + ")");
      press("Enter"); await tick();
      ok(group.value === "DGS2" && box().value === "DGS2", "series box: Enter keeps what was typed (" + group.value + ")");
      await type("DGS2"); press("ArrowDown"); press("Enter"); await tick();
      ok(opts() === "DGS2,DGS20" && asked.indexOf("search") < 0 && group.value === "DGS2", "series box: asked for, FRED's series follow, never listings, and the list stays (" + opts() + " asked " + asked.join() + ")");
      press("ArrowDown"); press("Enter"); await tick();
      ok(group.value === "DGS20", "series box: a suggestion chosen by hand is taken (" + group.value + ")");
      await type("NEWID"); ok(/^NEWID,/.test(opts()), "series box: an ID nobody suggests stands first (" + opts() + ")"); press("Enter"); await tick();
      ok(group.value === "NEWID", "series box: and is taken as typed (" + group.value + ")");
      hold = new Promise(function () {}); await type("SLOWID", 10); press("ArrowDown"); press("Enter"); press("ArrowUp"); press("Enter"); await tick(); hold = null;
      ok(group.value === "SLOWID", "series box: Enter does not wait for the search (" + group.value + ")");
      await type("DGS10, dgs2"); ok(opts() === "DGS10,DGS2" || /DGS10,DGS2/.test(opts()), "series box: several IDs are one entry (" + opts() + ")"); press("Enter"); await tick();
      ok(group.value === "DGS10,DGS2", "series box: several IDs as typed (" + group.value + ")");
      await type("2-year treasury"); press("Enter"); await tick();
      ok(opts() === "DGS2" && group.value === "DGS10,DGS2", "series box: words are looked up at FRED, and set nothing by themselves (" + opts() + ")"); press("ArrowDown"); press("Enter"); await tick();
      ok(group.value === "DGS2", "series box: what FRED found is taken (" + group.value + ")");
      await type("two words"); box().blur(); box().dispatchEvent(new Event("change")); await tick();
      ok(group.value === "DGS2" && box().value === "DGS2", "series box: words left behind are no ID, the last one stays (" + group.value + ")");
      await type("DE10Y"); press("Enter"); await tick();
      ok(group.value === "DE10Y" && T.S.cur.id === "user:box", "series box: a government yield's name does not leave the page (" + group.value + ")");
      group.value = "BTC-PERPETUAL"; asked = [];
      open(group, ["deribit_market_ticker_deribit_obb"]);
      await type("eth-perpetual"); press("Enter"); await tick();
      ok(group.value === "ETH-PERPETUAL" && !asked.length, "code box: taken as typed, nothing searched (" + group.value + " " + asked.join() + ")");
      group.value = "AAPL";
      open(group, ["x_chart", "economy_fred_series_fred_obb"]);
      await type("DGS2 turbo"); press("Enter"); await tick();
      ok(!asked.length, "security box: typing asks nobody, nor Enter with nothing chosen (" + asked.join() + ")");
      press("ArrowUp"); press("Enter"); await tick();
      ok(asked.join() === "search" && /DGS2B\.NX$/.test(opts()), "security box: still searches securities when asked (" + asked.join() + " " + opts() + ")");
      press("Escape");
      // the other ID boxes have no suggestions at all: Enter keeps the entry
      var cusip = { name: "Bond", paramName: "cusip", value: "037833EH9" }, rssd = { name: "Bank", paramName: "rssd_id", value: "852218" }; asked = [];
      [[cusip, "finra_fixedincome_bond_historical_finra_obb", "037833DU1"], [rssd, "ffiec_bhcpr_federal_reserve_obb", "1039502"]].forEach(function (x) {
        open(x[0], [x[1]]);
        var b = document.querySelector('#groups input[data-group-param="' + x[0].paramName + '"]');
        b.focus(); b.value = x[2]; b.dispatchEvent(new Event("input", { bubbles: true })); b.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true })); b.dispatchEvent(new Event("change"));
        ok(x[0].value === x[2] && !asked.length, x[0].name + " box: keeps what was typed, nothing searched (" + x[0].value + ")");
      });
    } finally { T.closePop(); T.request = keepReq; T.S.cur = keepCur; T.S.tabId = keepTab; T.paintGroups(); delete (T.S.state.groups || {})["user:box"]; T.saveState = keepSave; }

    // trades: the currency from the listing, time and price in view
    var trade = function (s, x) { return { date: "2026-12-29T16:00:00-05:00", symbol: s, price: 264.31, volume: 46, exchange: x || "TSX", buyer_name: "Citadel Securities Canada ULC", seller_name: "Morgan Stanley Canada Limited" }; };
    var spec = { show: ["date", "price", "volume", "buyer_name", "seller_name"], h: { date: "Time (ET)" }, f: { date: { pinned: "left" }, price: { pinned: "left", ccyOf: "tmx" } } };
    var defs = ["date", "symbol", "price", "volume", "exchange", "buyer_name", "seller_name"].map(function (f) { return { field: f, headerName: f, cellDataType: f === "date" ? "date" : /price|volume/.test(f) ? "number" : "text" }; });
    var heads = function (rows) { stage.textContent = ""; T.table(stage, { data: rows, colDefs: defs, spec: spec }); return [].map.call(stage.querySelectorAll("thead tr:first-child th"), function (h) { return h.textContent.replace(/[^\w() ]/g, "").trim() + (h.classList.contains("pin") ? "*" : ""); }).slice(0, 3).join(); };
    try {
      stage.style.width = "420px";
      var h1 = heads([trade("RY"), trade("RY")]);
      ok(h1 === "Time (ET)*,price (CAD)*,volume", "trades: zone and currency in the header, time and price pinned (" + h1 + ")");
      var wrap = stage.querySelector("tbody").closest("table").parentNode; wrap.scrollLeft = 200; wrap.dispatchEvent(new Event("scroll")); await tick(60);
      var cells = stage.querySelectorAll("tbody tr:first-child td"), a = cells[0].getBoundingClientRect(), b = cells[1].getBoundingClientRect();
      ok(wrap.scrollLeft > 0 && Math.abs(b.left - a.right) < 2 && a.left >= stage.getBoundingClientRect().left - 1, "trades: scrolled sideways, the price stands beside the time (" + [a.left, a.right, b.left].map(Math.round).join() + ")");
      ok(/price \(USD\)/.test(heads([trade("DLR.U")])) && !/price \(/.test(heads([trade("DLR.U"), trade("RY")])) && !/price \(/.test(heads([trade("AAPL", "NYSE")])), "trades: a .U line is in U.S. dollars; mixed or unknown, no currency is claimed");
      stage.textContent = ""; stage.style.width = "900px";
      T.table(stage, { data: [{ name: "HUCK", est: 0.006, eps: 7.95, surprise: null, _text: { surprise: "n.m." }, _why: { surprise: "the estimate is close to zero" } }, { name: "COST", est: 4.92, eps: 5.66, surprise: 0.150407 }, { name: "SOON", est: 1.5, eps: null, surprise: null }],
        colDefs: [{ field: "name", headerName: "Name", cellDataType: "text" }, { field: "est", headerName: "Est.", cellDataType: "number", decimalPlaces: 2, maxDecimals: 4 }, { field: "eps", headerName: "EPS", cellDataType: "number", decimalPlaces: 2, maxDecimals: 4 }, { field: "surprise", headerName: "Surprise", cellDataType: "number", formatterFn: "normalizedPercent" }] });
      var rowOf = function (i) { return [].map.call(stage.querySelectorAll("tbody tr")[i].cells, function (td) { return td.textContent; }).join("|"); };
      ok(rowOf(0) === "HUCK|0.006|7.95|n.m." && rowOf(1) === "COST|4.92|5.66|15.04%" && rowOf(2) === "SOON|1.50|–|–" && /close to zero/.test(stage.querySelector("tbody tr").cells[3].title),
        "surprise: small estimates keep their digits, a percentage that means nothing says n.m. and why (" + [0, 1, 2].map(rowOf).join(" ; ") + ")");
    } finally { stage.remove(); }

    // add a widget: nothing found, nothing to add
    try {
      T.S.cur = { id: "user:lib", name: "Lib", source: "user", groups: [], tabs: [{ id: "t", name: "T", items: [] }] }; T.S.tabId = "t";
      T.openLibrary();
      var find = document.querySelector(".modal input[type=search]"), foot = document.querySelector(".modal .modal-foot");
      find.value = "zzqxv"; find.dispatchEvent(new Event("input"));
      ok(/^0 matching widgets/.test(foot.textContent) && !/Enter adds/.test(foot.textContent), "add a widget: with no match, Enter adds nothing and the line does not say it does (" + foot.textContent + ")");
    } finally { T.S.cur = keepCur; T.S.tabId = keepTab; [].forEach.call(document.querySelectorAll(".modal-bg"), function (x) { x.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })); }); }
  })();

  console.log("frontend checks: " + n + " passed");
  return n;
})(window.T);
