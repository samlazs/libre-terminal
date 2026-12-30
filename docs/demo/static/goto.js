/* Company jumps, typed commands, the security picker and keyboard help. */
window.T.gotoCommands = function (page) {
  "use strict";
  var T = window.T;
  var { groupOf, openDashboard, S, el, groupRef, userDashboards,
    templates, resolveDef, STATUS, curTab, setGroup, openDefault,
    showCard, confirmBox, makeCard, paintGroups, paintEmpty, swapChoice,
    $, mergeDashboard, touch } = page;

  /**
   * Company jump buttons (HANDOFF P3-4): Options, Filings, Bonds, News for the company in Symbol, each opening its
   * dashboard with the company in the form that destination needs. /x/company_links decides which destinations can
   * serve the company (a button it leaves out is not drawn). Opening one is navigation, never a layout edit.
   */
  var jumpCache = {};
  T.pinnedCurve = function (item) {
    return /^derivatives_futures_curve_/.test(item.widgetId) && !!(item.params && item.params.symbol) && !groupOf(item, "symbol");
  };
  T.policyCurrency = function (country) {
    if (/^(euro_area|germany|france|italy|spain|netherlands|belgium|austria|portugal|ireland|greece|finland|slovakia|slovenia|estonia|latvia|lithuania|cyprus|malta|luxembourg|croatia)$/.test(country)) return "EUR";
    return new Map([["united_states", "USD"], ["united_kingdom", "GBP"], ["canada", "CAD"], ["australia", "AUD"], ["japan", "JPY"]]).get(country);
  };
  T.fxPair = function (currency) {
    return new Map([["USD", "EURUSD"], ["EUR", "EURUSD"], ["GBP", "GBPUSD"], ["CAD", "USDCAD"], ["JPY", "USDJPY"], ["AUD", "AUDUSD"]]).get(currency);
  };
  T.openFxPair = function (pair) {
    if (!openDashboard("d:fx", "history-reference")) return;
    var chart = S.cards.find(function (c) { return c.def && /^currency_price_historical_/.test(c.def.widgetId) && c.hasParam("symbol"); });
    if (chart) chart.setParamValue("symbol", pair);
    else T.openSecurity(pair + "=X");
  };
  function paintJumps(box) {
    // links in a row where the bar has room, one "Open in" menu where it does not (.tb-l)
    var holder = el("div", { class: "jumps" }), menu = el("button", { class: "btn jump jump-menu", type: "button", "aria-haspopup": "menu", icon: "go" }, "Open in"), items = [];
    menu.addEventListener("click", function () { T.menu(menu, items); });
    function addJump(label, fn, title) {
      items.push({ label: label, onClick: fn });
      holder.insertBefore(el("button", { class: "btn jump", type: "button", title: title || "Open " + label, onclick: fn }, label), menu);
    }
    if (S.cur && /^(d:macro-country|d:rates)$/.test(S.cur.id)) {
      var group = S.cur.groups.find(function (g) { return g.name === "Country"; });
      var country = group && group.value, currency = T.policyCurrency(country);
      var pair = T.fxPair(currency);
      holder.appendChild(menu);
      if (country && S.cur.id === "d:macro-country") addJump("Rates", function () {
        openDashboard("d:rates", "by-country", false, { Country: country });
      });
      if (currency && S.tabId === "by-country") addJump("Policy · " + (currency === "EUR" ? "ECB" : currency === "USD" ? "Fed (EFFR)" : currency), function () {
        openDashboard("d:rates", "policy-expectations");
        S.cards.forEach(function (c) {
          if (c.def && /^x_policy_path(_table)?$/.test(c.def.widgetId)) c.setParamValue("currency", currency);
        });
      });
      if (pair && S.tabId === "by-country") addJump("FX · " + pair, function () { T.openFxPair(pair); });
      if (items.length) box.appendChild(holder);
      return;
    }
    if (!S.cur || S.cur.id !== "d:eq-company") return;
    var g = S.cur.groups.filter(function (x) { return x.paramName === "symbol"; })[0];
    var sym = g && typeof g.value === "string" ? g.value.trim().toUpperCase() : "";
    if (!sym) return;
    box.appendChild(holder);
    function draw(j) {
      if (!holder.isConnected || !j || !(j.results || []).length) return;
      menu.title = "Open this company elsewhere";
      holder.appendChild(menu);
      j.results.forEach(function (l) {
        addJump(l.label, function () {
          var context = groupRef(g);
          if (l.group === "Symbol" && j.listing && j.listing.symbol === sym) {
            context = T.entities.resolve("symbol", sym, { venue: context && context.venue || j.listing.exchange,
              currency: context && context.currency || j.listing.currency, name: j.name });
          }
          jumpTo(l.group === "Symbol" ? Object.assign({}, l, { entity: context }) : l);
        }, "Open " + l.label + " for " + (l.value || sym));
      });
      if (T.fitTopbar) T.fitTopbar();
    }
    if (!jumpCache[sym]) jumpCache[sym] = T.request("/x/company_links?symbol=" + encodeURIComponent(sym), { timeout: 20000 }).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
    jumpCache[sym].then(draw);
  }
  function jumpTo(l) {
    if (l.group) {
      openDashboard(l.dash, l.tab, false, Object.assign({ [l.group]: l.value }, l.groups), null, { [l.group]: l.entity });
      return;
    }
    if (!openDashboard(l.dash, l.tab)) return;
    var hit = false;
    var also = l.also || {};                 // a CUSIP also fills the cards that take one (raw TRACE prices, bond history)
    S.cards.forEach(function (c) {
      if (!c.def) return;
      if (c.hasParam(l.param)) { c.setParamValue(l.param, l.value); hit = true; }
      // not on a card filtered by issuer as well (the raw TRACE card): CUSIP and issuer together would match nothing
      Object.keys(also).forEach(function (k) { if (!c.hasParam(l.param) && !c.hasParam("issuer_name") && c.hasParam(k)) { c.setParamValue(k, also[k]); hit = true; } });
    });
    // a saved layout from before the bond lookup has no card that takes the company: say so instead of doing nothing
    T.toast(hit ? l.label + ": " + l.value : "No card on this tab takes a company (" + l.value + "). If you hid the bond lookup card, search for \"Bond Lookup\" or use \"Reset to default layout\" in the dashboard menu.");
  }
  T.jumpTo = jumpTo;
  /** A 9-character CUSIP with a valid check digit (modulus 10, double-add-double); same rule as terminal/bonds.py. */
  function cusipOk(s) {
    s = String(s || "").trim().toUpperCase();
    if (!/^[0-9A-Z*@#]{8}[0-9]$/.test(s)) return false;
    var total = 0;
    for (var i = 0; i < 8; i++) {
      var ch = s.charAt(i), v = /[0-9]/.test(ch) ? +ch : ch === "*" ? 36 : ch === "@" ? 37 : ch === "#" ? 38 : ch.charCodeAt(0) - 55;
      if (i % 2) v *= 2;
      total += Math.floor(v / 10) + v % 10;
    }
    return (10 - total % 10) % 10 === +s.charAt(8);
  }
  T.cusipOk = cusipOk;
  /**
   * Mnemonic commands in the Go-To box: "<TICKER> <CODE>" (NVDA FA, AAPL ERN, JPM BND) opens that security on the
   * matching dashboard tab; a standalone code (WEI, WIRP, ECO) opens its dashboard tab. Returns a Go-To entry or null.
   */
  var MN_STOP = ("us uk eu in on of to by at or as is no up so my we he it the and for all new old one two top big low high fed gdp cpi pce ppi oil gas tax job pay day net raw sec rate bond real data news list "
    + "corporate compare crypto market central commodity currency country credit equity global world energy yield sector index company federal treasury regional financial economic consumer business earnings options futures housing inflation calendar dividend insider analyst mutual private public gold silver").split(" ");
  var MN_SYM = (function () {
    var out = {};
    function add(codes, dash, tab, group, desc, dest, widgetId) {
      codes.split(" ").forEach(function (c) { out[c] = { dash: dash, tab: tab, group: group, desc: desc, dest: dest, widgetId: widgetId }; });
    }
    add("DES", "d:eq-company", "overview", "Symbol", "Company overview", "Company › Overview");
    add("FG", "d:eq-company", "financials", "Symbol", "Fundamental chart", "Company › Financials", "x_fundamental_chart");
    add("FA", "d:eq-company", "financials", "Symbol", "Financial statements", "Company › Financials");
    add("ERN EE ANR", "d:eq-company", "estimates", "Symbol", "Earnings & estimates", "Company › Estimates");
    add("RV COMP COMPS", "d:eq-company", "price-peers", "Symbol", "Price & comparable peers", "Company › Price & Peers");
    add("VAL MULT GR", "d:eq-company", "growth-ratios", "Symbol", "Valuation bands & ROIC", "Company › Growth & Ratios");
    add("HDS OWN MGMT INS", "d:eq-company", "ownership-insiders", "Symbol", "Ownership & insiders", "Company › Ownership & Insiders");
    add("DVD EVTS CAL", "d:eq-company", "dividends-events", "Symbol", "Dividends & events", "Company › Dividends & Events");
    add("8K KD DEV", "d:eq-company", "dividends-events", "Symbol", "Key developments (SEC 8-K) & events", "Company › Dividends & Events");
    add("SEG KPI", "d:eq-company", "financials", "Symbol", "Financials, segments & KPIs", "Company › Financials");
    add("FIL SEC", "d:eq-company", "filings-sec-data", "Symbol", "Filings & SEC data", "Company › Filings & SEC Data");
    add("SI SHORT FTD", "d:eq-company", "shorts-dark-pool", "Symbol", "Shorts & dark pool", "Company › Shorts & Dark Pool");
    add("OMON OPT", "d:options", "chain", "Symbol", "Option chain", "Options › Chain");
    add("OVME VOL GEX", "d:options", "volatility", "Symbol", "Options volatility & GEX", "Options › Volatility");
    add("G GP CHART", "d:markets", "chart", "Symbol", "Compare chart", "Markets Summary › Chart");
    add("CN NEWS", "d:news", "company", "Symbol", "Company news", "News › Company");
    add("BND DDIS TRACE DEBT", "d:credit", "bond-lookup-trace", "Issuer", "Corporate bonds (TRACE)", "Credit › Bond Lookup");
    add("ETF HOLD", "d:etfs", "etf-profile", "Symbol", "ETF profile & holdings", "ETFs › Profile");
    add("BANK UBPR", "d:banking", "bank-lookup", "Bank", "Bank peer ratios (UBPR)", "Money & Banking › Bank Lookup");
    return out;
  })();
  var MN_ONE = {
    WEI: ["d:indices", "world-indices", "World equity indices", "Indices › World Indices"],
    WIRP: ["d:rates", "policy-expectations", "OIS policy paths", "Rates & Curves › Policy Expectations"],
    YCRV: ["d:rates", "global", "Global sovereign yield curves", "Rates & Curves › Global"],
    ECO: ["d:eq-calendar", "economic", "Economic calendar", "Calendars › Economic"],
    ECAL: ["d:eq-calendar", "corporate", "Corporate & earnings calendar", "Calendars › Corporate"],
    MOST: ["d:eq-screen", "screener-movers", "Market movers", "Screeners › Screener & Movers"],
    EQS: ["d:eq-screen", "screener-movers", "Equity screener", "Screeners › Screener & Movers"],
    TRACE: ["d:credit", "bond-lookup-trace", "Corporate bond lookup (TRACE)", "Credit › Bond Lookup"],
    CDS: ["d:credit", "spreads", "Credit spreads & CDS indices", "Credit › Spreads"],
    COT: ["d:futures", "positioning-cot", "Futures COT positioning", "Futures › Positioning (COT)"],
    WFX: ["d:fx", "board", "Currency boards & strength", "FX › Board"],
    CMDTY: ["d:commodities", "board", "Commodities board", "Commodities › Board"],
    RRG: ["d:factors", "live", "Factor & sector rotation", "Factors › Live"],
    TOP: ["d:news", "markets", "Market news monitor", "News › Markets"],
    MSC: ["d:markets", "equities", "Market scatter", "Markets Summary › Equities", "x_market_scatter"],
    HMAP: ["d:markets", "equities", "Market Heatmap (S&P 500 leaders)", "Markets Summary › Equities"],
    IMAP: ["d:markets", "equities", "Market Heatmap (S&P 500 leaders)", "Markets Summary › Equities"]
  };
  /** The Go-To entry of a government yield: the Compare chart, as a plain level or candle chart. */
  function yieldEntry(text) {
    var y = T.sec.yieldOf(text);
    return y && { kind: "Yield", label: y.label, name: y.name, where: "→ Markets Summary › Chart", cmd: true, dash: "d:markets", tab: "chart", widgetId: "x_chart",
      jump: { label: y.name, dash: "d:markets", tab: "chart", group: "Symbol", value: y.symbol }, remember: y.symbol, yield: y.symbol };
  }
  /** Typed again, a yield starts from the plain chart: forget the view and overlays picked on it earlier. */
  function plainYield(e) {
    var views = S.state.viewsel && S.state.viewsel[e.dash] || {};
    Object.keys(views).forEach(function (uid) { if (views[uid]) delete views[uid]._yield; if (views[uid] && !Object.keys(views[uid]).length) delete views[uid]; });
  }
  T.parseMnemonic = function (q) {
    q = String(q || "").trim();
    if (!q) return null;
    var y = yieldEntry(q.replace(/\s+(G|GP|CHART)$/i, ""));                // DE10Y, YIELD:JP10Y, DE10Y GP
    if (y) return y;
    var one = Object.prototype.hasOwnProperty.call(MN_ONE, q.toUpperCase()) ? MN_ONE[q.toUpperCase()] : null;
    if (one) return { kind: "Command", label: q.toUpperCase(), name: one[2], where: "→ " + one[3], dash: one[0], tab: one[1], widgetId: one[4], cmd: true };
    var m = /^([A-Za-z0-9.^=\-]{1,12})\s+([A-Za-z0-9]{1,6})$/.exec(q);
    if (!m || (m[2].toUpperCase() !== "FG" && MN_STOP.indexOf(m[1].toLowerCase()) >= 0)) return null;
    var code = m[2].toUpperCase(), d = Object.prototype.hasOwnProperty.call(MN_SYM, code) ? MN_SYM[code] : null;
    if (!d || (code === "G" && m[1].length < 2) || T.sec.yieldOf(m[1])) return null;       // DE10Y FA: a yield has no statements
    var sym = m[1].toUpperCase();
    return { kind: "Command", label: sym + " " + code, name: d.desc, where: "→ " + d.dest, cmd: true, dash: d.dash, tab: d.tab, widgetId: d.widgetId,
      jump: { label: d.desc, dash: d.dash, tab: d.tab, group: d.group, value: sym }, remember: sym };
  };
  // Only declared commands can enter through a URL. Check the decoded value before parseMnemonic trims it.
  function linkCommand(value) {
    if (!value || value.length > 48 || !/^[A-Za-z0-9.^= -]+$/.test(value)) return null;
    var entry = T.parseMnemonic(value);
    if (!entry || (entry.jump && !/^\^?[A-Z0-9]+(?:[.-][A-Z0-9]+)*(?:=[A-Z0-9]+)?$/.test(entry.jump.value))) return null;
    return entry;
  }
  T.parseGotoSearch = function (search) {
    var values = new URLSearchParams(search).getAll("goto");
    return values.length === 1 ? linkCommand(values[0]) : null;
  };
  T.researchLink = function (widgetId, symbol) {
    var entry = linkCommand(widgetId === "x_market_scatter" ? "MSC" : (symbol || "") + " FG");
    if (!entry || entry.widgetId !== widgetId) return null;
    return location.origin + location.pathname + "?goto=" + encodeURIComponent(entry.label);
  };
  /** A table cell asked to set `param` elsewhere (click a ticker, a country, a filing…). */
  T.discoveryFrame = function (id) {
    return /^(yfinance_(screener_builder|rrg)|tmx_equity_screener_builder)_obb$/.test(id);
  };
  T.payoffExpiry = function (date) {
    return /^\d{4}-\d{2}-\d{2}$/.test(date) && Number.isFinite(Date.parse(date)) &&
      new Date(date).toISOString().slice(0, 10) === date;
  };

  var certRequest = 0;
  function cancelCert() { ++certRequest; }
  T.insuredBank = async function (cert) {
    var request = ++certRequest, origin = S.cur, tab = S.tabId;
    if (!/^[1-9]\d{0,5}$/.test(cert)) return T.toast("Enter an FDIC certificate number.");
    try {
      var bank = await T.requestJSON("/x/bank_rssd?cert=" + cert);
      if (request !== certRequest || S.cur !== origin || tab !== S.tabId) return;
      if (bank.entity_type !== "insured_bank" || bank.cert !== String(cert) || !/^[1-9]\d*$/.test(bank.rssd_id)) throw Error();
      if (tab !== "bank-lookup" || S.cur.id !== "d:banking") openDashboard("d:banking", "bank-lookup");
      var cards = S.cards.filter(function (c) { return c.def && T.bankReport(c.def.widgetId) && c.hasParam("rssd_id"); });
      if (!cards.length) return T.toast("No insured-bank reports on this tab.");
      cards.forEach(function (c) { c.setParamValue("rssd_id", bank.rssd_id); });
      T.toast("FDIC-insured bank " + bank.name + " · CERT " + cert + " · RSSD " + bank.rssd_id +
        (bank.holding_name ? " · Holding company " + bank.holding_name + " · RSSD " + bank.parent_rssd_id : ""));
    } catch (e) { if (request === certRequest) T.toast("No verified active bank for CERT " + cert); }
  };
  // ---------- "Go to": jump to a ticker, dashboard, tab or widget ----------
  function buildGoto() {
    var out = [], seen = {};
    function secName(d) { var s = S.sections.filter(function (x) { return x.id === d.section; })[0]; return s ? s.name : "My dashboards"; }
    userDashboards().concat(templates()).forEach(function (d) {
      var sn = secName(d);
      out.push({ kind: "Dashboard", label: d.name, where: sn, dash: d.id, hay: (d.name + " " + (d.description || "") + " " + sn).toLowerCase(), rank: 0 });
      if (d.section === "sources") return;
      d.tabs.forEach(function (t) {
        out.push({ kind: "Tab", label: d.name + " › " + t.name, where: sn, dash: d.id, tab: t.id, hay: (d.name + " " + t.name).toLowerCase(), rank: 1 });
        t.items.forEach(function (it) {
          var def = resolveDef(it.backend, it.widgetId);
          if (!def) return;
          var label = it.title || def.name;
          if (!it.title && def.titleParam && it.params && it.params[def.titleParam]) {
            var tp = def.params.filter(function (p) { return p.paramName === def.titleParam; })[0];
            var o = tp && (tp.options || []).filter(function (x) { return String(x.value) === String(it.params[def.titleParam]); })[0];
            if (o) label = (def.titlePrefix || "") + o.label.replace(/^[^·]+ · /, "");
            if (o && def.titleParam2 && it.params[def.titleParam2]) {
              var p2 = def.params.filter(function (p) { return p.paramName === def.titleParam2; })[0];
              var o2 = p2 && (p2.options || []).filter(function (x) { return String(x.value) === String(it.params[def.titleParam2]); })[0];
              if (o2) label += ": " + o2.label;
            }
          }
          var where = sn + " › " + d.name + " › " + t.name, k = label + "|" + where;
          if (seen[k]) return;
          seen[k] = 1;
          var rank = d.source === "user" ? 4 : t.id === STATUS[1] ? 3 : 2;
          if (it.choices && it.choices.length) {
            it.choices.forEach(function (c, ci) {
              var cd = resolveDef(c.b, c.w);
              out.push({ kind: "Data", label: c.l, where: where + " › " + (it.title || "Library"), dash: d.id, tab: t.id, uid: it.uid, choice: ci, rank: rank,
                hay: (c.l + " " + (c.g || "") + " " + where + " " + (it.title || "") + " " + (cd && cd.description || "")).toLowerCase() });
            });
            return;
          }
          out.push({ kind: "Data", label: label, where: where, dash: d.id, tab: t.id, uid: it.uid, rank: rank,
            hay: (label + " " + (def.subCategory || "") + " " + (Array.isArray(def.source) ? def.source.join(" ") : def.source || "") + " " + where + " " + (def.description || "")).toLowerCase() });
        });
      });
    });
    return out;
  }
  /**
   * "AAPL <GO>": a stock opens in Company, an ETF or fund in ETFs & Funds, an index, currency, future or coin in the
   * Markets Summary chart. Already on that dashboard: stay on the current tab if it follows the ticker.
   */
  function openSecurity(sym, type, name, ref) {
    sym = String(sym || "").trim().toUpperCase();
    if (!sym) return;
    if (T.sec.yieldOf(sym)) return goTo(yieldEntry(sym));
    ref = ref || T.entities.resolve("symbol", sym, { name: name });
    if (!S.previewing) T.sec.remember(sym, name, type);
    var kind = T.sec.kind(sym, type);
    var target = kind === "market" ? ["d:markets", "chart", "Symbol"] : type === "mutualfund" ? ["d:etfs", "mutual-funds", "Fund"]
      : kind === "fund" ? ["d:etfs", "etf-profile", "Symbol"] : ["d:eq-company", "overview", "Symbol"];
    if (!S.cur || S.cur.id !== target[0]) return openDashboard(target[0], target[1], false, { [target[2]]: sym }, null, { [target[2]]: ref });
    var g = S.cur.groups.filter(function (x) { return x.name === target[2]; })[0] || S.cur.groups.filter(function (x) { return x.paramName === "symbol"; })[0];
    if (!g) return;
    var tab = curTab();
    if (target[1] && !(tab && tab.items.some(function (it) { return (it.groups || []).indexOf(g.name) >= 0; })))
      return openDashboard(target[0], target[1], false, { [g.name]: sym }, null, { [g.name]: ref });
    setGroup(g, sym, null, false, ref);
  }
  T.openSecurity = openSecurity;
  function goTo(e) {
    // Check overrides before remembering a ticker or resetting dependent groups. Never offer a layout edit here.
    if (e.widgetId) {
      var shipped = S.generated.find(function (d) { return d.id === e.dash; });
      var saved = S.state.dashboards[e.dash];
      var dest = shipped && saved ? mergeDashboard(shipped, saved) : shipped;
      var target = dest && dest.tabs.find(function (t) { return t.id === e.tab; });
      if (!target || !target.items.some(function (it) { return it.widgetId === e.widgetId; })) {
        if (!S.cur) openDefault(true);
        T.toast((e.yield ? "The Compare chart" : e.name) + " is hidden on " + e.where.slice(2) + ".");
        return;
      }
    }
    if (!S.previewing && e.remember && T.sec && T.sec.remember) T.sec.remember(e.remember, e.yield && e.name);
    if (e.yield) plainYield(e);
    if (e.jump) jumpTo(e.jump);
    else if (e.sec) return openSecurity(e.entity ? e.entity.id : e.sec.symbol, e.sec.type, e.sec.name, e.entity);
    else if (e.ticker) return openSecurity(e.ticker, null, null, e.entity);
    else if (!openDashboard(e.dash, e.tab)) return;
    if (e.widgetId) {
      var focused = S.cards.find(function (c) { return c.item.widgetId === e.widgetId; });
      if (focused) showCard(focused);
      return;
    }
    if (!e.uid) return;
    // The index lists the shipped layout. Built-in card ids are positional ("policy-expectations-3"), so in a tab the
    // owner edited before a newer layout the same id can be another card: match on what the card is, not its id.
    var tpl = S.generated.filter(function (x) { return x.id === e.dash; })[0];
    var tt = tpl && tpl.tabs.filter(function (x) { return x.id === e.tab; })[0];
    var src = tt && tt.items.filter(function (x) { return x.uid === e.uid; })[0];
    var card = T.findCardFor(S.cards.map(function (c) { return c.item; }), src || { uid: e.uid }, e.uid);
    card = card && S.cards.filter(function (c) { return c.item === card; })[0];
    if (!card) {
      var tab = curTab();
      if (!src || !tab || !S.cur || S.cur.id !== e.dash || S.tabId !== e.tab) return;
      // the owner's copy of this tab predates the card: say so and let them add it (looking alone changes nothing)
      confirmBox("“" + (e.label || src.title || "This card") + "” is hidden on your “" + tt.name + "” tab. Restore it to this tab?", "Restore").then(function (ok) {
        if (!ok) return;
        var item = JSON.parse(JSON.stringify(src));
        if (tab.items.some(function (x) { return x.uid === item.uid; })) {
          while (tab.items.some(function (x) { return x.uid === item.uid; })) item.uid += "n";
          item.x = 0; item.y = S.grid.bottom();
        }
        tab.items.push(item);
        var c = makeCard(item);
        S.cards.push(c);
        S.grid.add(item, c.node, c.head, c.resize);
        S.grid.layout(true);
        touch(); paintGroups(); paintEmpty();
        showCard(c);
      });
      return;
    }
    if (e.choice != null && card.item.choices) card = swapChoice(card.item, e.choice, true) || card;
    showCard(card);
  }
  /**
   * One box for everything: securities by ticker or company name (looked up as you type, worldwide listings),
   * recent securities, and every dashboard, tab and dataset by name.
   */
  function initGoto() {
    var input = $("goto"), index = null, shown = [], hl = 0, box = null, secRows = [], secFor = null, seq = 0, wantPick = false;
    function close() { if (box) T.closePop(); box = null; }
    function yielded(q) { var m = T.parseMnemonic(q); return !!(m && m.yield); }
    function secEntry(r, kind) {
      var ref = T.entities.resolve("symbol", r.symbol, r);
      return { kind: kind || r.type_label || "Security", label: ref ? ref.id : r.symbol, name: r.name || "",
        where: [ref && T.entities.detail(ref), "→ " + T.sec.where(r.symbol, r.type)].filter(Boolean).join("  "), sec: r, entity: ref };
    }
    function draw() {
      var q = input.value.trim(), ql = q.toLowerCase(), foot;
      if (!q) {
        var rec = T.sec.recent();
        if (!rec.length) return close();
        shown = rec.map(function (r) { return secEntry({ symbol: r.s, name: r.n, type: r.t }, "Recent"); });
        foot = "Recent · type a ticker, a company name, or the name of a dashboard or dataset";
      } else {
        if (!index) index = buildGoto();
        var terms = ql.split(/\s+/);
        var hits = index.filter(function (e) { return terms.every(function (t) { return e.hay.indexOf(t) >= 0; }); });
        var nq = ql.replace(/[-_]+/g, " ");                        // "high yield" finds "High-yield and CCC spreads"
        var at = function (e) { return e.label.toLowerCase().replace(/[-_]+/g, " ").indexOf(nq); };
        hits.sort(function (a, b) {
          var as = at(a), bs = at(b);
          return (as < 0) - (bs < 0) || a.rank - b.rank || (as > 0) - (bs > 0) || a.label.length - b.label.length;
        });
        var secs = !yielded(q) && secFor === q ? secRows.slice(0, 7).map(function (r) { return secEntry(r); }) : [];
        var mn = T.parseMnemonic(q), command = mn || T.entities.lookup(q);
        var direct = command ? [command] : [];
        if (!yielded(q) && secFor === q && !secs.length && /^[A-Za-z0-9.^=\-]{1,12}$/.test(q)) secs = [{ kind: "Ticker", label: q.toUpperCase(), name: "open as typed", where: "→ " + T.sec.where(q), ticker: q.toUpperCase() }];
        // data first when the words clearly name a dashboard or dataset (cpi, sofr, options), securities first otherwise
        // and when no security matched (only the "open as typed" guess: "wasde") or a phrase is in a dataset's name ("high yield")
        var fallbackOnly = secs.length === 1 && !!secs[0].ticker;
        var dataFirst = hits.some(function (e) { var i = at(e); return i === 0 || (i > 0 && /\s/.test(nq)); })
          || (fallbackOnly && hits.length > 0);
        var local = hits.slice(0, secs.length ? 9 : 14);
        // an equity CUSIP is found by the security search too: the listing first, the bond lookup after it
        var equityCusip = direct.length && direct[0].kind === "CUSIP" && secs.length && !fallbackOnly;
        var dataMatchesPhrase = mn && mn.jump && hits.some(function (e) { return at(e) >= 0; });
        shown = equityCusip ? secs.concat(direct, local) : dataMatchesPhrase ? local.concat(direct, secs)
          : direct.concat(dataFirst ? local.concat(secs) : secs.concat(local));
        foot = (yielded(q) ? "" : secFor !== q ? "Looking up securities… · " : secRows.local ? "Companies from the list on this computer · " : "") + hits.length + " dashboards and datasets · ↑↓ move · Enter opens";
      }
      if (hl >= shown.length) hl = 0;
      var list = el("div", { class: "pop-list goto-list" });
      shown.forEach(function (e, i) {
        var row = el("div", { class: "opt" + (i === hl ? " hl" : "") }, [el("span", { class: "tag" + (e.cmd ? " cmd" : e.sec || e.ticker ? " sec" : "") }, e.kind),
          el("span", { class: "gl" + (e.sec || e.ticker || e.cmd ? " mono" : "") }, e.label), e.name != null ? el("span", { class: "gn" }, e.name) : null, el("span", { class: "gw" }, e.where)]);
        row.addEventListener("mousedown", function (ev) { ev.preventDefault(); pick(e); });
        list.appendChild(row);
      });
      if (!shown.length) list.appendChild(el("div", { class: "pop-foot" }, secFor !== q ? "Searching…" : secRows.local && T.starting() ? "Not in the list on this computer. The worldwide search follows as soon as the data service is ready." : "Nothing matches. Try fewer words."));
      var nb = el("div", null, [list, el("div", { class: "pop-foot" }, foot)]);
      T.popover(input, nb, { width: 680, onClose: function () { if (box === nb) box = null; } });
      box = nb;
    }
    function lookup() {
      var q = input.value.trim(), my = ++seq;
      if (!q || yielded(q)) return;                              // DE10Y names a yield: no company search
      T.sec.search(q).then(function (rows) {
        if (my !== seq || input.value.trim() !== q) return;
        secRows = rows; secFor = q;
        if (wantPick) { wantPick = false; draw(); if (shown[0]) pick(shown[0]); return; }
        if (document.activeElement !== input) return;
        draw();
        // not in the list: asked worldwide by itself once the data service is there
        if (rows.local && !rows.length && T.starting()) setTimeout(function () { if (my === seq && document.activeElement === input) lookup(); }, 2000);
      });
    }
    var lookupLater = T.debounce(lookup, 140);
    function pick(e) { close(); input.value = ""; input.blur(); wantPick = false; goTo(e); }
    function moveHl(next) {
      var listEl = box && box.querySelector(".pop-list");
      if (!listEl) { hl = next; return draw(); }
      if (listEl.children[hl]) listEl.children[hl].classList.remove("hl");
      hl = next;
      if (listEl.children[hl]) {
        listEl.children[hl].classList.add("hl");
        if (listEl.children[hl].scrollIntoView) listEl.children[hl].scrollIntoView({ block: "nearest" });
      }
    }
    input.addEventListener("input", function () { hl = 0; wantPick = false; draw(); lookupLater(); });
    input.addEventListener("focus", function () { index = null; T.sec.ready(); draw(); });
    input.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement !== input) { wantPick = false; close(); } }, 120); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" && shown.length) { moveHl(Math.min(hl + 1, shown.length - 1)); e.preventDefault(); }
      else if (e.key === "ArrowUp" && shown.length) { moveHl(Math.max(hl - 1, 0)); e.preventDefault(); }
      else if (e.key === "Enter") {
        e.preventDefault();
        var q = input.value.trim();
        if (!q || secFor === q || (shown[hl] && (shown[hl].jump || shown[hl].cmd || shown[hl].entity))) { if (shown[hl]) pick(shown[hl]); }
        else { wantPick = hl === 0; if (!wantPick && shown[hl]) pick(shown[hl]); else lookup(); }   // wait for the lookup, then take the best match
      }
      else if (e.key === "Escape") { input.value = ""; close(); input.blur(); }
    });
    document.addEventListener("keydown", function (e) { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "g") { e.preventDefault(); input.focus(); input.select(); } });
  }
  /** Short in-app guide (top bar "?", or the ? key). */
  function openHelp() {
    var el = T.el;
    function sec(title, rows) {          // r[1]: text, a node, or a list of text and nodes
      return el("div", { class: "help-sec" }, [el("h3", null, title)].concat(rows.map(function (r) {
        return el("div", { class: "help-row" }, [el("span", { class: "help-k" }, title === "Keyboard" ? keys(r[0]) : r[0]), el("span", null, Array.isArray(r[1]) ? r[1] : [r[1]])]);
      })));
    }
    /** "/ or Ctrl+G": every key as a key cap, the words between them as words */
    function keys(text) { return text.split(/( or |\+| +)/).filter(Boolean).map(function (p) { return /^( or |\+| +)$/.test(p) ? p : el("kbd", null, p); }); }
    function link(href, text) { return el("a", { class: "help-link", href: href, target: "_blank", rel: "noopener" }, text); }
    var box = el("div", { class: "modal help-box" }, [
      T.modalTitle((T.product || "Libre Terminal") + (T.version ? " v" + T.version : "") + ": quick guide", function () { m.close(); }),
      el("div", { class: "help-body" }, [
        sec("Keyboard", [["/ or Ctrl+G", "Go to a ticker, company name, dashboard, tab or dataset"],
          ["s", "Change the Symbol on the current page without jumping to another dashboard"],
          ["Ctrl+K", "Add a widget from the library"],
          ["[  ]", "Previous / next tab. Double-click a tab to rename it, right-click it for more"], ["Esc", "Close a maximized card, menu or dialog"], ["?", "This guide"]]),
    sec("Find things", [["Search", "Try a ticker (AAPL, 7203.T, SHEL.L), a venue and ticker (TSX:RY, XSTO:VOLV B), a company name, an SEC CIK or an equity CUSIP. Search topics like cpi or options to find a card. Prefix a CUSIP with CUSIP: or a US or Canadian ISIN with ISIN: to open TRACE lookup. FRED:DGS10 opens the Compare chart, and so does a government yield by country and maturity (US10Y, DE2Y, YIELD:JP10Y)."],
          ["Mnemonics", "Type <TICKER> <CODE> (NVDA FA, AAPL ERN, MSFT OMON, JPM BND, SAP.DE RV, SPY GP) or standalone codes (WEI, WIRP, YCRV, ECO, MOST, EQS, TRACE, CDS, COT, RRG) to jump straight there."],
          ["Pickers", "Symbol, Country and Bank boxes at the top drive linked cards. Clicking a ticker, country, CUSIP, CRD, RSSD or bill id in a table fills them too."]]),
        sec("Work with cards", [["Source", "Click the source in a card's head to switch providers for the same data or open the source's page."],
          [["Reload", T.icon("reload")], "The one on a card asks its source again, past every saved copy; the one in the top bar does it for all cards on the tab. Restart (foot of the sidebar) restarts the data services if charts or data stop responding."],
          ["Dataset", "Library cards (EIA, BLS, USDA, regional Feds, FFIEC) hold a family of datasets and remember your pick."],
          ["Columns", "Lists open with key columns. More › Columns shows or hides the rest; Default columns resets."],
          [["Export", T.icon("download")], "Copy a table for Excel, download CSV, or save a chart as PNG (exports include source and date; chart PNGs carry a small Libre Terminal footer you can turn off in the same menu)."],
          [["More", T.icon("more")], "Plot a table, flip rows and columns (compact tables up to 60 rows), show settings, or remove the card. Drag header to move, double-click header to maximize, drag corner to resize."]]),
        sec("Desks & comparisons", [["Watchlist & Comps", "Markets Summary › Overview watchlists (click a name to chart); Company › Overview peer comps with peer median."],
          ["Valuation & Risk", "Company › Growth & Ratios (Valuation bands over 3/5/10Y across P/E, EV/EBITDA, EV/Sales, P/S, P/B, plus DuPont ROE & ROIC) and Company › Price & Peers (risk vs peers)."],
          ["Compare chart", "Markets Summary › Chart and Company › Price & Peers: overlay tickers, FRED: series or YIELD: government yields as % change, ratio or spread, with moving averages."],
          ["Credit & Rates", "Credit › Bond Lookup (TRACE by issuer, ticker or CUSIP), Credit › Spreads (CFTC index CDS & OAS), Rates & Curves › Policy Expectations (OIS-implied policy paths)."],
          ["News & Banking", "News › Markets situation room (newest-first monitor & official releases); Money & Banking (credit quality, FDIC failures, FFIEC Bank Lookup); Indices › Valuation (S&P 500 multiples)."]]),
        sec("API keys & services", [["Keyless & free keys", "Runs keyless by default on the main V5 data service. Optional free FRED, BLS, EIA and Congress.gov keys unlock extra cards (Setup-Keys.cmd or local/api_keys.env, then restart)."],
          ["Data status", "Data Explorers › Data status lists configured keys, card counts, sign-up links, runtime fixes, and any source down upstream."],
          ["Libre Chat (experimental)", "The top-bar Chat button opens Libre Chat, off at every launch: a global room, your own named or private rooms, and encrypted direct messages, for Libre Terminal users only. Closed chats download nothing; room messages are permanent and your key stays in local/chat/."]]),
        sec("Python & AI assistants", [["Python", "The same data from scripts: run .venv-v5\\Scripts\\python.exe, then from openbb import obb; obb.equity.price.historical(\"AAPL\", provider=\"yfinance\").to_df()."],
          ["MCP", "Assistants that support MCP can read the terminal's own audited market data through the libre-terminal server (launcher.py mcp): copy config/mcp.example.json into the assistant's MCP settings and set the folder path in it. Scripts can use launcher.py query. OpenBB's own server (openbb-mcp) is installed too but not set up: an assistant connected to it can write files in this folder, call web addresses it is given and use your saved data keys."]]),
        sec("Feedback & issues", [["Wrong number / bug", [link("https://github.com/samlazs/libre-terminal/issues/new?labels=bug&title=Wrong+number%3A+", "Open an issue"), " with the card, symbol and what you expected."]],
          ["Feedback & ideas", [link("https://github.com/samlazs/libre-terminal/discussions", "GitHub Discussions"), " for suggestions and questions."]]])
      ])
    ]);
    var m = T.modal(box);
  }

  return { cancelCert, openSecurity, paintJumps, jumpTo, goTo, initGoto, openHelp };
};
